"""The hub: one port (--port, 44100 by default) for every preview on the machine.

Each preview still runs in its own process, with its own latexmk, terminal and port (from --port + 1);
the one holding HUB_LOCK also serves the hub, which forwards /p/<paper id>/<doc>/... to that preview.
When it exits, another preview takes over the lock and the same port within a second (once the port is
free; it waits while another program holds it), so viewer URLs keep working; the last one to exit closes
it."""

import contextlib
import fcntl
import html
import http.client
import json
import os
import re
import shutil
import time
import urllib.parse
import urllib.request

from . import config
from .auth import load_token
from .instances import instances, is_live_instance, stop_instance
from .web import (
    BaseHandler, DualStackServer, LoopbackServer, POST_LIMIT, POST_LIMITS, content_length, frame_policy,
    taken_port_advice)


def papers_page(server, host):
    """/papers: every running preview on this machine in the same mode (local or token), with links to their
    viewers: through the hub (one port for all) where an instance has a paper id and a hub runs in that mode,
    else on its own port."""
    hostname = urllib.parse.urlsplit(f"//{host}").hostname or "localhost"
    hostname = f"[{hostname}]" if ":" in hostname else hostname  # (IPv6)
    hub = hub_port()
    rows = []
    for e in instances():
        if bool(e.get("local")) != config.LOCAL:
            continue
        viewer = f"viewer.html?file={urllib.parse.quote(e['doc'])}.pdf"
        if not server and e.get("id"):  # (the hub's own page: same origin, whatever port it is forwarded to)
            url = f"{hub_path(e['id'], e['doc'])}{viewer}"
        elif hub and e.get("id"):
            url = f"//{hostname}:{hub}{hub_path(e['id'], e['doc'])}{viewer}"
        else:
            url = f"//{hostname}:{e['port']}/{viewer}"
        here = " (this one)" if server and e["pid"] == os.getpid() else ""
        rows.append(f"<tr><td title='{html.escape(e['root'])}'>{html.escape(os.path.basename(e['root']))}</td>"
                    f"<td><a href='{html.escape(url)}'>{html.escape(e['doc'])}.tex</a>{here}</td>"
                    f"<td>{html.escape(e.get('version', ''))}</td></tr>")
    return f"""<!doctype html><meta charset="utf-8"><title>latex-workbench: previews</title>
<style>body {{ font: 14px system-ui, sans-serif; background: #323639; color: #eee; margin: 2em; }} a {{ color: #9cf; }}
td, th {{ padding: 4px 14px 4px 0; text-align: left; }} th {{ opacity: 0.7; font-weight: normal; }}</style>
<h2>Running previews</h2>
<table><tr><th>Paper</th><th>Document</th><th>Version</th></tr>{"".join(rows)}</table>"""


def hub_path(id_, doc):
    return f"/p/{urllib.parse.quote(id_)}/{urllib.parse.quote(doc)}/"


def read_hub():
    """HUB_FILE: {port, pid} of the preview serving the hub, if that process is alive; else {}."""
    try:
        with open(config.HUB_FILE) as f:
            hub = json.load(f)
    except (OSError, ValueError):
        return {}
    return hub if is_live_instance(hub.get("pid")) else {}


def hub_port(local=None):
    """The hub's port, if a live preview serves it in the given mode (default: this process's config.LOCAL)."""
    want = config.LOCAL if local is None else bool(local)
    hub = read_hub()
    return hub.get("port") if hub and bool(hub.get("local")) == want else None


def hub_conflict():
    """If a live preview holds HUB_LOCK in the opposite mode (local vs token), return its hub record; else None."""
    hub = read_hub()
    if hub and hub["pid"] != os.getpid() and hub_lock_held() and bool(hub.get("local")) != config.LOCAL:
        return hub
    return None


class HubHandler(BaseHandler):
    """The hub's requests: /p/<id>/<doc>/<path> goes to <path> on that preview's port, with the
    token, so the viewer works there unchanged (its URLs are relative), after the same checks of
    the Host, the session and a POST's Origin as the preview's own (BaseHandler). /papers lists the
    previews; / and /viewer.html?file=X (old bookmarks) go to the only matching preview."""

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def route(self, method):
        if config.SHARED:  # (a shared instance never starts or joins the hub: main; this keeps it so)
            return self.send_error(500, "a shared instance has no hub")
        url = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(url.query)
        self.principal = self.authorize(query if method == "GET" else {})
        if not self.principal:
            return self.deny()
        if method == "POST" and not self.origin_allowed():  # (before the body is read; the preview checks again)
            length, error = content_length(self.headers, 1 << 16)
            if not error and length:  # (a small body is read still, so that the answer isn't lost to a reset)
                with contextlib.suppress(OSError):
                    self.rfile.read(length)
            return self.send_error(403, "not from this preview's own page (Origin)")
        if m := re.match(r"^/p/([^/]+)/([^/]+)(/.*)?$", url.path):
            id_, doc = urllib.parse.unquote(m[1]), urllib.parse.unquote(m[2])
            if not m[3]:
                return self.redirect(hub_path(id_, doc))
            if method == "POST" and m[3] == "/logout":  # (the cookie is the hub's: it drops the previews' Set-Cookie)
                return self.logout()
            return self.forward(method, id_, doc, m[3] + (f"?{url.query}" if url.query else ""))
        if url.path == "/hub/ping":
            return self.send_json(200, {"pid": os.getpid()})
        if url.path == "/papers":
            return self.send_html(papers_page(None, self.headers.get("Host", "localhost")))
        if url.path in ("/", "/viewer.html"):
            want = (query.get("file", [""])[0])[:-4]
            found = [e for e in self.server.table() if not want or e["doc"] == want]
            if len(found) == 1:
                return self.redirect(f"{hub_path(found[0]['id'], found[0]['doc'])}viewer.html?file="
                                     f"{urllib.parse.quote(found[0]['doc'])}.pdf")
            return self.redirect("/papers")
        self.send_error(404)

    def redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.end_headers()

    def forward(self, method, id_, doc, path):
        """Send the request on to the preview of doc in paper id_, and its answer back. The
        preview checks that it is that paper (X-Latex-Live-Paper): a port that its preview gave
        up and another paper's took since the last look answers 421, and the hub looks again."""
        target_path = urllib.parse.unquote(urllib.parse.urlsplit(path).path)
        length, error = content_length(self.headers, POST_LIMITS.get(target_path, POST_LIMIT))  # (the previews' own limits)
        if error:
            return self.send_error(error)
        body = self.rfile.read(length) if length else None
        # (the browser's Host, Origin and Sec-Fetch-* headers too, which the preview checks as the hub did)
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() in ("content-type", "range", "if-range", "host", "origin",
                                    "sec-fetch-site", "sec-fetch-mode", "sec-fetch-dest")}
        # (these headers and the cookie keep their names from before 0.5.0: a preview of either version may be behind the hub)
        headers["X-Latex-Live-Paper"] = id_
        headers["X-Latex-Live-Local"] = "1" if config.LOCAL else "0"
        if not config.LOCAL:
            headers["Cookie"] = f"latex_live={self.server.token}"
        for fresh in (False, True):  # (fresh: after a 421 or a refused connection, look again now)
            target = self.server.find(id_, doc, fresh)
            if not target:
                return self.send_json(404, {"error": f"no preview of {doc}.tex in {id_} is running"})
            conn = http.client.HTTPConnection("127.0.0.1", target["port"], timeout=120)
            try:
                conn.request(method, path, body, headers)
                resp = conn.getresponse()
            except (OSError, http.client.HTTPException) as e:
                conn.close()
                # Try again only if the request can't have been acted on: a POST that reached a
                # preview (e.g. a note written, then the answer lost) must not be sent twice.
                if fresh or (method != "GET" and not isinstance(e, ConnectionRefusedError)):
                    return self.send_json(502, {"error": f"the preview of {doc}.tex is not answering ({e})"})
                continue
            if resp.status != 421:
                break
            conn.close()
        else:
            return self.send_json(502, {"error": f"no preview of {doc}.tex in {id_} answers"})
        self.send_response(resp.status)
        csps = []
        for key, value in resp.getheaders():
            low = key.lower()
            if low in ("set-cookie", "connection", "transfer-encoding", "server", "date",
                       "x-content-type-options", "cross-origin-resource-policy", "x-frame-options", "referrer-policy"):
                continue
            if low == "content-security-policy":
                csps.append(value)
                continue
            if low == "location" and value.startswith("/"):
                value = hub_path(id_, doc).rstrip("/") + value
            self.send_header(key, value)
        self.csp_override = ", ".join(csps) if csps else frame_policy()  # (preserve cumulative upstream CSPs without duplicating headers)
        self.end_headers()
        try:
            shutil.copyfileobj(resp, self.wfile)
        except (OSError, http.client.HTTPException):  # (either side went away mid-answer)
            pass
        finally:
            conn.close()


class HubServer(DualStackServer):
    daemon_threads = True
    found, found_at = [], -9.0  # (table)

    def __init__(self, *args):
        super().__init__(*args)
        self.misses = {}  # (id, doc) -> when a lookup last missed (find)

    def table(self):
        """The running previews (instances) in this hub's mode (local or token), looked up at most every 2 s."""
        if time.monotonic() - self.found_at > 2:
            self.found, self.found_at = [e for e in instances() if e.get("id") and bool(e.get("local")) == config.LOCAL], time.monotonic()
        return self.found

    def find(self, id_, doc, fresh=False):
        """The preview building doc in paper id_ (looked up again at once if fresh, or on a miss,
        e.g. a preview just started or switched to doc, unless that route missed in the last 0.5 s:
        a viewer of a stopped preview keeps asking); else one that switched away from doc (its
        viewers follow it, info.doc); else the paper's only one."""
        exact = lambda: next((e for e in self.table() if e["id"] == id_ and e["doc"] == doc), None)
        if fresh:
            self.found_at = -9.0
        found = exact()
        if not found and time.monotonic() - self.misses.get((id_, doc), -9) > 0.5:
            self.misses = {k: t for k, t in self.misses.items() if time.monotonic() - t < 60}
            self.misses[(id_, doc)] = time.monotonic()
            self.found_at = -9.0
            found = exact()
        if found:
            return found
        same = [e for e in self.found if e["id"] == id_]
        switched = [e for e in same if doc in e.get("was", [])]
        return switched[-1] if switched else same[0] if len(same) == 1 else None


class LocalHubServer(LoopbackServer, HubServer):
    """The hub in local mode: loopback peers only, never forwarding to token-mode previews."""


def hub_watch(port):
    """Serve the hub on port once this process holds HUB_LOCK (a thread: it waits while another
    preview serves it). Only that port, so the hub's address never changes: while something else
    holds it, the previews' own ports still work, and the hub keeps trying."""
    os.makedirs(config.STATE, mode=0o700, exist_ok=True)
    lock = open(config.HUB_LOCK, "a+")
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            time.sleep(1)
    told = False
    server_cls = LocalHubServer if config.LOCAL else HubServer
    while True:
        try:
            hub = server_cls(("::", port), HubHandler)
            break
        except OSError:
            if not told:
                advice = taken_port_advice(port)
                print(f"=== latex-workbench: port {port} is taken, so the hub waits for it; meanwhile each viewer works on its own"
                      " preview's port (a preview from before 0.2 may hold it: restart it)." + advice
                      + (f" To move every preview, write the port in {os.path.join(config.STATE, 'port')}." if advice else ""),
                      flush=True)
                told = True
            time.sleep(2)
    if told:
        print(f"=== latex-workbench: the hub is on port {port} now", flush=True)
    hub.token = load_token()
    with open(config.HUB_FILE, "w") as f:
        json.dump({"port": port, "pid": os.getpid(), "local": config.LOCAL}, f)
    hub.serve_forever()


def answers(port, path):
    """Whether latex-workbench answers path on port (within a few seconds)."""
    try:
        suffix = "" if config.LOCAL else f"?t={load_token()}"
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}{suffix}", timeout=3) as r:
            return r.status == 200
    except (OSError, ValueError, http.client.HTTPException):
        return False


def hub_lock_held():
    """Whether some process holds HUB_LOCK (HUB_FILE outlives its writer)."""
    try:
        with open(config.HUB_LOCK, "a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(lock, fcntl.LOCK_UN)
            return False
    except BlockingIOError:
        return True
    except OSError:
        return False


def replace_stuck_hub():
    """Before starting: stop the preview serving the hub if it holds the hub's lock but has not
    answered for a while (three tries over about 10 s, so that a busy machine doesn't cost another
    paper its preview), as with a document's lock (take_lock), so the hub doesn't stay down."""
    hub = read_hub()
    if not hub or hub["pid"] == os.getpid() or not hub_lock_held() or bool(hub.get("local")) != config.LOCAL:
        return
    for i in range(3):
        if answers(hub["port"], "/hub/ping"):
            return
        time.sleep(2)
    if read_hub() != hub or not hub_lock_held():  # (it changed hands, or went, meanwhile)
        return
    print(f"=== latex-workbench: stopping process {hub['pid']}, which serves the hub but is not answering", flush=True)
    stop_instance(hub["pid"])
