#!/usr/bin/env python3
"""Parent-death supervisor for latexmk on platforms without Linux's PR_SET_PDEATHSIG (macOS).

live.py creates a pipe whose write end stays open (O_CLOEXEC) only in live.py, and runs this script
as `python3 -I latexlive/parent_watch.py <r_fd> <cmd...>` with the read end passed in. When live.py
exits — including after kill -9 — the kernel closes the write end, the read end hits EOF, and this
supervisor stops the entire process group of the child it started.

This file imports nothing from latexlive, so build.py runs it under Python's isolated mode (-I)."""

import contextlib
import errno
import os
import select
import signal
import subprocess
import sys
import time


class _Stop(BaseException):
    """Wakes a blocking kqueue or select wait immediately on SIGTERM, SIGINT or SIGHUP."""


def _child_exited_unreaped(pid):
    """Whether child pid has exited, without reaping it (so its pid and process group cannot be reused)."""
    if hasattr(os, "waitid") and hasattr(os, "WNOWAIT"):
        try:
            return os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
        except OSError:
            return True
    return False


def stop_group(child, kq, r_fd, exited, reaped, grace=8):
    """Stop child and every process in its process group without reaping child before the final SIGKILL,
    so the kernel cannot reuse child.pid (or its process group id) before killpg runs."""
    if reaped:  # (no-kqueue/no-waitid fallback already reaped child: its pid may have been reused)
        return
    pgid = child.pid
    with contextlib.suppress(OSError):
        os.killpg(pgid, signal.SIGTERM)
    with contextlib.suppress(OSError):  # (resume any stopped member so it handles SIGTERM)
        os.killpg(pgid, signal.SIGCONT)
    if not exited:
        end = time.monotonic() + grace
        if kq is not None:
            with contextlib.suppress(OSError):
                kq.control([select.kevent(r_fd, filter=select.KQ_FILTER_READ, flags=select.KQ_EV_DELETE)], 0, 0)
            try:  # (re-arm in case a signal interrupted right after KQ_NOTE_EXIT fired; ESRCH means already exited)
                kq.control([select.kevent(pgid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD, fflags=select.KQ_NOTE_EXIT)], 0, 0)
            except OSError as e:
                if e.errno == errno.ESRCH:
                    exited = True
            while not exited and (remaining := end - time.monotonic()) > 0:
                try:
                    fired = kq.control(None, 2, remaining)
                except OSError:
                    break
                if any(ev.filter == select.KQ_FILTER_PROC for ev in fired):
                    exited = True
                    break
        elif hasattr(os, "waitid") and hasattr(os, "WNOWAIT"):
            while time.monotonic() < end:
                if _child_exited_unreaped(pgid):
                    exited = True
                    break
                time.sleep(0.02)
        else:
            with contextlib.suppress(subprocess.TimeoutExpired):
                child.wait(grace)
                exited = reaped = True
    # child is still unreaped here (unless fallback wait reaped it), so pgid cannot have been reused.
    if not reaped:
        with contextlib.suppress(OSError):
            os.killpg(pgid, signal.SIGKILL)
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            child.wait(2)


def main():
    r_fd, cmd = int(sys.argv[1]), sys.argv[2:]
    child = kq = None
    state = {"stopping": False, "waiting": False, "teardown": False, "exited": False, "reaped": False}

    def on_sig(*_):
        state["stopping"] = True
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(s, signal.SIG_IGN)
        if state["waiting"]:
            raise _Stop()

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, on_sig)

    try:
        if state["stopping"] or select.select([r_fd], [], [], 0)[0]:
            return 0
        child = subprocess.Popen(cmd, start_new_session=True)
        if state["stopping"]:  # (a signal arrived during Popen, before entering the wait loop)
            state["teardown"] = True
            return 0
        kq = select.kqueue() if hasattr(select, "kqueue") else None
        if kq is not None:
            evs = [select.kevent(r_fd, filter=select.KQ_FILTER_READ, flags=select.KQ_EV_ADD)]
            if hasattr(select, "KQ_FILTER_PROC") and hasattr(select, "KQ_NOTE_EXIT"):
                evs.append(select.kevent(child.pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD, fflags=select.KQ_NOTE_EXIT))
            try:
                kq.control(evs, 0, 0)
            except OSError:
                with contextlib.suppress(OSError):
                    kq.close()
                kq = None
        while not state["stopping"] and not state["exited"]:
            state["waiting"] = True
            try:
                if state["stopping"]:
                    break
                if kq is not None:
                    fired = kq.control(None, 2, 1.0)
                    if any(ev.filter == select.KQ_FILTER_PROC for ev in fired):
                        state["exited"] = True
                        break
                    if any(ev.filter == select.KQ_FILTER_READ for ev in fired):
                        state["teardown"] = True
                        break
                else:
                    if _child_exited_unreaped(child.pid):
                        state["exited"] = True
                        break
                    if select.select([r_fd], [], [], 0.25)[0]:
                        state["teardown"] = True
                        break
                    if not (hasattr(os, "waitid") and hasattr(os, "WNOWAIT")) and child.poll() is not None:
                        state["exited"] = state["reaped"] = True
                        break
            finally:
                state["waiting"] = False
        if state["stopping"]:
            state["teardown"] = True
    except _Stop:
        state["teardown"] = True
    except BaseException:
        state["teardown"] = True
        raise
    finally:
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, signal.SIG_IGN)
        if child is not None:
            if state["teardown"] or not state["exited"]:
                stop_group(child, kq, r_fd, state["exited"], state["reaped"])
            elif not state["reaped"]:
                # Leader exited on its own while still unreaped: clean up any stray group member, then reap.
                with contextlib.suppress(OSError):
                    os.killpg(child.pid, signal.SIGKILL)
                with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                    child.wait(2)
        if kq is not None:
            with contextlib.suppress(OSError):
                kq.close()
        with contextlib.suppress(OSError):
            os.close(r_fd)
    code = None if child is None else child.returncode
    if code is None:
        return 0
    return 128 - code if code < 0 else code


if __name__ == "__main__":
    sys.exit(main())
