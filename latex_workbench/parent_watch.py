#!/usr/bin/env python3
"""Parent-death supervisor for latexmk on platforms without Linux's PR_SET_PDEATHSIG (macOS).

live.py creates a pipe whose write end stays open (O_CLOEXEC) only in live.py, and runs this script
as `python3 -I latex_workbench/parent_watch.py <r_fd> <cmd...>` with the read end passed in. When live.py
exits — including after kill -9 — the kernel closes the write end, the read end hits EOF, and this
supervisor stops the entire process group of the child it started.

This file imports nothing from latex_workbench, so build.py runs it under Python's isolated mode (-I)."""

import contextlib
import errno
import os
import select
import signal
import subprocess
import sys
import time


def _can_waitid():
    """Whether os.waitid with WNOWAIT is available to check child exit without reaping."""
    return hasattr(os, "waitid") and hasattr(os, "WNOWAIT")


def _child_exited_unreaped(pid):
    """Whether child pid has exited, without reaping it (so its pid and process group cannot be reused)."""
    if _can_waitid():
        try:
            return os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
        except OSError:
            return True
    return False


def stop_group(child, kq, r_fd, wake_r, exited, grace=8):
    """Stop child and every process in its process group without reaping child before the final SIGKILL,
    so the kernel cannot reuse child.pid (or its process group id) before killpg runs."""
    pgid = child.pid
    temp_kq = None
    try:
        with contextlib.suppress(OSError):
            os.killpg(pgid, signal.SIGTERM)
        with contextlib.suppress(OSError):  # (resume any stopped member so it handles SIGTERM)
            os.killpg(pgid, signal.SIGCONT)
        if not exited:
            end = time.monotonic() + grace
            if kq is None and hasattr(select, "kqueue") and hasattr(select, "KQ_FILTER_PROC") and hasattr(select, "KQ_NOTE_EXIT"):
                with contextlib.suppress(OSError):
                    temp_kq = select.kqueue()
            use_kq = kq if kq is not None else temp_kq
            if use_kq is not None:
                if kq is not None:  # (only the caller's kqueue has r_fd/wake_r registered)
                    for fd in (r_fd, wake_r):
                        if fd is not None and fd >= 0:
                            with contextlib.suppress(OSError):
                                use_kq.control([select.kevent(fd, filter=select.KQ_FILTER_READ, flags=select.KQ_EV_DELETE)], 0, 0)
                try:  # (re-arm in case KQ_NOTE_EXIT was already consumed; ESRCH means already exited)
                    use_kq.control([select.kevent(pgid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD, fflags=select.KQ_NOTE_EXIT)], 0, 0)
                except OSError as e:
                    if e.errno == errno.ESRCH:
                        exited = True
                while not exited and (remaining := end - time.monotonic()) > 0:
                    try:
                        fired = use_kq.control(None, 2, remaining)
                    except OSError:
                        break
                    if any(ev.filter == select.KQ_FILTER_PROC for ev in fired):
                        exited = True
                        break
            elif _can_waitid():
                while time.monotonic() < end:
                    if _child_exited_unreaped(pgid):
                        exited = True
                        break
                    time.sleep(0.02)
            else:
                # Neither kqueue nor waitid(WNOWAIT): wait briefly without reaping so SIGKILL still precedes wait().
                time.sleep(min(grace, 1.0))
    finally:
        if temp_kq is not None:
            with contextlib.suppress(OSError):
                temp_kq.close()
        # child is never reaped before this point, so pgid cannot have been reused.
        with contextlib.suppress(OSError):
            os.killpg(pgid, signal.SIGKILL)
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            child.wait(2)


def main():
    r_fd, cmd = int(sys.argv[1]), sys.argv[2:]
    child = kq = None
    wake_r, wake_w = os.pipe()
    os.set_blocking(wake_r, False)
    os.set_blocking(wake_w, False)
    state = {"stopping": False, "teardown": False, "exited": False}

    # Non-raising handler + wakeup pipe: signals wake kqueue/select immediately without interrupting Popen or waits.
    def on_sig(*_):
        state["stopping"] = True

    signal.set_wakeup_fd(wake_w, warn_on_full_buffer=False)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, on_sig)

    try:
        if not state["stopping"] and not select.select([r_fd], [], [], 0)[0]:
            # Create kqueue before Popen so teardown always has it even if a stop signal arrives during Popen.
            kq = select.kqueue() if hasattr(select, "kqueue") else None
            if kq is not None:
                try:
                    kq.control([
                        select.kevent(r_fd, filter=select.KQ_FILTER_READ, flags=select.KQ_EV_ADD),
                        select.kevent(wake_r, filter=select.KQ_FILTER_READ, flags=select.KQ_EV_ADD),
                    ], 0, 0)
                except OSError:
                    with contextlib.suppress(OSError):
                        kq.close()
                    kq = None
            child = subprocess.Popen(cmd, start_new_session=True)
            if state["stopping"]:
                state["teardown"] = True
            else:
                if kq is not None and hasattr(select, "KQ_FILTER_PROC") and hasattr(select, "KQ_NOTE_EXIT"):
                    try:
                        kq.control([select.kevent(child.pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD,
                                                  fflags=select.KQ_NOTE_EXIT)], 0, 0)
                    except OSError as e:
                        if e.errno == errno.ESRCH:  # (child exited before registration, still unreaped: keep kq)
                            state["exited"] = True
                        else:
                            with contextlib.suppress(OSError):
                                kq.close()
                            kq = None
                while not state["stopping"] and not state["exited"]:
                    if kq is not None:
                        fired = kq.control(None, 3, 1.0)
                        if any(ev.filter == select.KQ_FILTER_PROC for ev in fired):
                            state["exited"] = True
                        if any(ev.filter == select.KQ_FILTER_READ for ev in fired):
                            state["teardown"] = True
                        if state["exited"] or state["teardown"]:
                            break
                    elif _can_waitid():
                        if _child_exited_unreaped(child.pid):
                            state["exited"] = True
                            break
                        if select.select([r_fd, wake_r], [], [], 0.25)[0]:
                            state["teardown"] = True
                            break
                    else:
                        # Neither kqueue nor waitid(WNOWAIT) can watch child without reaping it: tear down rather than poll().
                        state["teardown"] = True
                        break
                if state["stopping"]:
                    state["teardown"] = True
    except BaseException:
        state["teardown"] = True
        raise
    finally:
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, signal.SIG_IGN)
        with contextlib.suppress(OSError, ValueError):
            signal.set_wakeup_fd(-1)
        if child is not None:
            if state["teardown"] or not state["exited"]:
                stop_group(child, kq, r_fd, wake_r, state["exited"])
            else:
                # Leader exited on its own while still unreaped: clean up any stray group member, then reap.
                with contextlib.suppress(OSError):
                    os.killpg(child.pid, signal.SIGKILL)
                with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                    child.wait(2)
        if kq is not None:
            with contextlib.suppress(OSError):
                kq.close()
        for fd in (r_fd, wake_r, wake_w):
            with contextlib.suppress(OSError):
                os.close(fd)
    code = None if child is None else child.returncode
    if code is None:
        return 0
    return 128 - code if code < 0 else code


if __name__ == "__main__":
    sys.exit(main())
