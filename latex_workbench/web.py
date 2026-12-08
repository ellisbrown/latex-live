"""HTTP plumbing shared by the instances and the hub: the servers, request body limits, the pages
for a browser without access, and BaseHandler, which checks who is asking and sends answers."""

import base64
import errno
import hashlib
import html
import http.cookies
import http.server
import io
import json
import os
import re
import shutil
import socket
import socketserver
import sys
import threading
import time

from . import config
from .auth import (
    ORIGIN_RE, USER_ID_RE, b64, host_kinds, is_loopback, new_session, owner_name, owner_principal, peer_uid, principal,
    same_secret, session_mac, session_subject, unb64, users)
from .files import open_output
from .instances import is_live_instance


# Bytes of a POST body: the browser editor saves whole files, the Files tab uploads a figure of up to 10 MB
# (sources.ASSET_SIZE) as base64, and the agent hook takes a selection and its paragraph (agent.PARAGRAPH_LIMIT
# characters, up to 4 bytes each in UTF-8).
POST_LIMIT, POST_LIMITS = 100_000, {"/file": 8_000_000, "/file/upload": 14_000_000, "/agent/revise": 256_000}


def content_length(headers, limit):
    """(n, None) for a request body of n bytes (its Content-Length; none: 0), else (None, the status to
    answer): 411 if Transfer-Encoding is sent (chunked bodies are not read), 400 unless Content-Length is
    a single plain number, 413 if it is over limit."""
    if headers.get_all("Transfer-Encoding"):
        return None, 411
    values = headers.get_all("Content-Length") or ["0"]
    if len({v.strip() for v in values}) != 1 or not re.fullmatch(r"[0-9]{1,15}", values[0].strip()):
        return None, 400
    n = int(values[0].strip())
    return (n, None) if n <= limit else (None, 413)


class DualStackServer(http.server.ThreadingHTTPServer):
    """Every server's (an instance's, the hub's): on every interface, IPv4 too, with at most CONNECTIONS connections
    at once (each holds a thread until it ends or times out, sending its request line and headers within
    BaseHandler.HEADER_DEADLINE seconds): past that, it drops new ones, which anything that
    reaches the port (a tunnel, a page in a browser) could otherwise open without end. A viewer takes a few at a
    time (a poll, a PDF, a module)."""
    address_family = socket.AF_INET6
    CONNECTIONS = 64
    request_queue_size = 128  # (connections waiting to be taken: socketserver's 5 resets a burst where the system says so)

    def server_bind(self):
        host, port = self.server_address[:2]
        if not sys.platform.startswith("linux") and host in ("", "::") and port:
            # Best-effort guard against macOS/BSD SO_REUSEADDR letting a wildcard bind (::) succeed
            # alongside another listener on 0.0.0.0, 127.0.0.1 or ::1 (e.g. a forwarded port), which then
            # steals loopback connections; a race between probe and bind remains. Re-raise only EADDRINUSE
            # so a missing address such as ::1 (EADDRNOTAVAIL) does not make every port look taken.
            for family, addr, v6only in (
                (socket.AF_INET, ("0.0.0.0", port), False),
                (socket.AF_INET, ("127.0.0.1", port), False),
                (socket.AF_INET6, ("::1", port), True),
            ):
                try:
                    with socket.socket(family, socket.SOCK_STREAM) as probe:
                        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                        if v6only:
                            probe.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                        probe.bind(addr)
                except OSError as e:
                    if e.errno == errno.EADDRINUSE:
                        raise
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)  # accept IPv4 too
        # (not HTTPServer's, which looks the address's name up (socket.getfqdn) for nothing: on macOS that can take a
        # minute, before the server takes its first request)
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def server_activate(self):
        self.slots, self.holding, self.slots_lock = threading.BoundedSemaphore(self.CONNECTIONS), set(), threading.Lock()
        super().server_activate()

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            return self.shutdown_request(request)
        with self.slots_lock:
            self.holding.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        super().shutdown_request(request)
        with self.slots_lock:
            held = request in self.holding
            self.holding.discard(request)
        if held:
            self.slots.release()

    def handle_error(self, request, client_address):
        """Print what went wrong in a request, unless the client just left mid-answer (a reload cuts a
        download short): that is no error, and its traceback would only clutter the log."""
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            super().handle_error(request, client_address)


class LoopbackServer(DualStackServer):
    """A shared instance's server: on every interface, like the others (so 127.0.0.1 and [::1] both
    work), but it drops a connection from another machine before reading anything: coauthors come
    through the proxy, which runs here."""

    def verify_request(self, request, client_address):
        return is_loopback(client_address[0])


def ephemeral_ports():
    """The ports this machine gives outgoing connections, as (first, last, the ranges in it that it never gives).
    A connection holds its port while it lasts, so a server that needs one exact port does best outside them:
    on a busy machine, one of the many connections may hold it just when the server starts. Linux's are in
    /proc (ip_local_port_range, less ip_local_reserved_ports); elsewhere, the IANA range that macOS uses."""
    def read(name):
        try:
            with open(f"/proc/sys/net/ipv4/{name}") as f:
                return f.read()
        except OSError:
            return ""
    bounds = re.findall(r"\d+", read("ip_local_port_range"))
    first, last = (int(bounds[0]), int(bounds[1])) if len(bounds) == 2 else (49152, 65535)
    reserved = [(int(a), int(b or a)) for a, b in re.findall(r"(\d+)(?:-(\d+))?", read("ip_local_reserved_ports"))]
    return first, last, reserved


def ephemeral(port):
    """Whether an outgoing connection may hold port (ephemeral_ports)."""
    first, last, reserved = ephemeral_ports()
    return first <= port <= last and not any(a <= port <= b for a, b in reserved)


def port_below_ephemeral(port):
    """A port like port (the same last three digits) a few thousand below the ephemeral ports, or None when
    they start too low for one."""
    base = (ephemeral_ports()[0] // 1000 - 4) * 1000
    return base + port % 1000 if base >= 2000 else None


def taken_port_advice(port):
    """For a message that port is taken: when an outgoing connection may hold it, a sentence that says so and
    which port to choose instead; else ""."""
    if not ephemeral(port):
        return ""
    first, last, _ = ephemeral_ports()
    instead = port_below_ephemeral(port)
    return (f" Port {port} is among the ports this machine gives outgoing connections ({first}-{last}), so any of them may hold"
            f" it for a while: choose a port below {first}" + (f", e.g. {instead}." if instead else "."))


class HeaderDeadline(socket.SocketIO):
    """A connection's reads, which while deadline (a time.monotonic() value) is set end there, however the bytes
    trickle in: the socket's timeout bounds each read only, so a client sending a byte now and then would hold its
    connection, and its slot (DualStackServer.CONNECTIONS), for ever."""
    deadline, idle = None, None

    def readinto(self, b):
        if self.deadline is not None:
            left = self.deadline - time.monotonic()
            if left <= 0:  # (never settimeout(0), which would make the socket non-blocking)
                raise socket.timeout("the request line and headers took too long")
            self._sock.settimeout(min(left, self.idle))
        return super().readinto(b)


FRAME_ANCESTORS = "frame-ancestors 'self' vscode-webview: vscode-file:"  # (the owner's previews: VS Code's Simple Browser)
INLINE_SCRIPT_RE = re.compile(rb"<script\b(?![^>]*\bsrc\s*=)[^>]*>(.*?)</script\s*>", re.S | re.I)


def frame_policy():
    """Who may frame a page of this server: no one in shared mode; the owner's own pages and VS Code's Simple Browser
    (a webview) outside it. Modern browsers follow frame-ancestors and ignore X-Frame-Options then."""
    return "frame-ancestors 'none'" if config.SHARED else FRAME_ANCESTORS


def page_policy(page=b""):
    """The Content-Security-Policy of a response: frame_policy, scripts only from this server's own files (and the
    WebAssembly that PDF.js's worker compiles) and the inline scripts of page (an HTML page's bytes, as sent: the
    viewer's import map), each by its hash, no plugins, and no <base> that would move where the page's relative URLs
    lead. Nothing else is restricted: the viewer sets styles inline. page is latex-workbench's own (never made from a
    request: its scripts would run), and its line ends are hashed as a browser reads them."""
    hashes = ""
    for m in INLINE_SCRIPT_RE.finditer(page):
        text = re.sub(rb"\r\n?", b"\n", m.group(1))
        hashes += f" 'sha256-{base64.b64encode(hashlib.sha256(text).digest()).decode()}'"
    return f"{frame_policy()}; script-src 'self' 'wasm-unsafe-eval'{hashes}; object-src 'none'; base-uri 'none'"


def serving_hub_port(cache={}):
    """The port of the hub serving now (HUB_FILE, if its process is alive), looked up at most every 2 s."""
    if time.monotonic() - cache.get("at", -9) > 2:
        try:
            with open(config.HUB_FILE) as f:
                hub = json.load(f)
        except (OSError, ValueError):
            hub = {}
        port = hub.get("port") if isinstance(hub, dict) and bool(hub.get("local")) == config.LOCAL else None
        cache["port"] = port if isinstance(port, int) and is_live_instance(hub.get("pid")) else None
        cache["at"] = time.monotonic()
    return cache["port"]


class BaseHandler(http.server.SimpleHTTPRequestHandler):
    """What every request of an instance and of the hub goes through: who is asking (authorize), and
    sending the answer. Without a route of its own (Handler, HubHandler), it answers nothing."""
    timeout = 60  # (a client that stops sending mid-request frees its thread)
    HEADER_DEADLINE = 10  # seconds for the request line and headers together, sent before anything is known of the client
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".mjs": "text/javascript", ".js": "text/javascript",
                      ".css": "text/css"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=config.HERE, **kwargs)

    def setup(self):
        """The connection, read through HeaderDeadline: the request line and headers must come within
        HEADER_DEADLINE seconds (handle_one_request), the body and the answer only without a pause of timeout."""
        super().setup()
        self.rfile.close()
        self.reader = HeaderDeadline(self.connection, "rb")
        self.reader.idle = self.timeout
        self.rfile = io.BufferedReader(self.reader)

    def handle_one_request(self):
        self.reader.deadline = time.monotonic() + self.HEADER_DEADLINE
        self.parsed = self.answered = False
        self.set_cookie = None  # (the last request's on this connection: authorize sets this one's)
        try:
            super().handle_one_request()
        except Exception as e:
            self.answer_failure(e)
            raise  # (handle_error prints it)
        finally:
            self.headers_read()

    def parse_request(self):
        try:
            self.parsed = super().parse_request()
            return self.parsed
        finally:
            self.headers_read()

    def send_response_only(self, code, message=None):
        self.answered = self.answered or code >= 200  # (not 100 Continue, which comes before the handler runs)
        super().send_response_only(code, message)

    def answer_failure(self, error):
        """Answer 500, with a message, a request whose handler failed before it began its answer, rather than close the
        connection without one, which the hub and the viewer take for a preview they can't reach. Not once an answer
        has begun (nor to a client that has left: writing to it fails). The message doesn't say what failed: in shared
        mode, that could name the paper's folders to a coauthor; the preview's terminal shows it."""
        self.close_connection = True
        if not self.parsed or self.answered:
            return
        self.csp_override = None  # (a session the request began is still sent: it was signed in)
        try:
            self.send_json(500, {"error": "the preview failed to answer this request (its terminal says why)"})
            self.wfile.flush()
        except OSError:
            pass

    def headers_read(self):
        """Once the headers are in (or the request failed): reads and writes again only bounded by timeout."""
        if self.reader.deadline is not None:
            self.reader.deadline = None
            try:
                self.connection.settimeout(self.timeout)
            except OSError:
                pass

    def allowed_ports(self):
        """The ports that a loopback name in Host or Origin may have here (host_kinds): this server's own, and the
        hub's (server.hub_port: the port the hub forwards from, for an instance; the hub is its own), plus the port
        of the hub serving now, should another preview hold it on another port."""
        ports = {self.server.server_address[1]}
        if getattr(self.server, "hub_port", None):
            ports.add(self.server.hub_port)
            ports.add(serving_hub_port())
        return ports - {None}

    def authorize(self, query):
        """Who is asking (a principal), or None, with self.denial saying why (deny). The Host must be one of this
        server's names (host_kinds: loopback ones on its ports, LATEX_WORKBENCH_HOST's and LATEX_WORKBENCH_ALLOWED_HOSTS', and
        in shared mode the public and the proxy's). Every client needs ?t=TOKEN once, which is exchanged for a session
        cookie (new_session; forwarded traffic arrives via loopback too). In shared mode, a user's own token works the
        same way, or the trusted proxy names the user (proxy_user)."""
        self.set_cookie, self.hosts = None, set()
        self.denial = (403, f"open the URL with ?t=<token> from {config.TOKEN_FILE}", None)
        if config.SHARED:  # (a browser with an old or revoked personal link, or none, gets a page that says what to do)
            self.denial = (403, "open your link again (the one with ?t= in it)", lambda: bad_link_page(owner_name(self.server)))
        if "signed-out" in query:  # (the viewer, after signing out: say so, rather than that the link is bad)
            self.denial = (403, "signed out: open your link again (the one with ?t= in it) to sign in", signed_out_page)
        hosts = self.headers.get_all("Host") or []
        self.hosts = host_kinds(hosts[0], self.allowed_ports()) if len(hosts) == 1 else set()
        if not self.hosts or (config.LOCAL and "loopback" not in self.hosts):
            name = hosts[0].strip() if len(hosts) == 1 and config.HOST_RE.fullmatch(hosts[0].strip()) else "that host name"
            self.denial = (403, f"this preview does not answer to {name}" + ("" if config.SHARED or config.LOCAL else
                           " (LATEX_WORKBENCH_HOST or LATEX_WORKBENCH_ALLOWED_HOSTS adds a name; see latex-workbench's setup guide)"), None)
            return None
        if config.LOCAL:
            # Defend against cross-site browser requests (missing Sec-Fetch-Site is allowed only because Host is loopback).
            # Allow cross-site iframe navigation GETs so VS Code's Simple Browser (vscode-webview:) can load the viewer;
            # frame-ancestors still blocks every other origin from framing it, and nothing acts on a GET.
            sites = [v.strip().lower() for v in (self.headers.get_all("Sec-Fetch-Site") or [])]
            if sites and not all(s in ("same-origin", "same-site", "none") for s in sites):
                mode = [v.strip().lower() for v in (self.headers.get_all("Sec-Fetch-Mode") or [])]
                dest = [v.strip().lower() for v in (self.headers.get_all("Sec-Fetch-Dest") or [])]
                if not (self.command == "GET" and sites == ["cross-site"] and mode == ["navigate"] and dest == ["iframe"]):
                    self.denial = (403, "cross-site requests are refused in local mode (Sec-Fetch-Site)", None)
                    return None
            return owner_principal("local")
        if config.SHARED and config.IDENTITY_HEADER and self.headers.get_all(config.IDENTITY_HEADER) is not None:
            return self.proxy_user()  # (never by token or cookie: they stay out of the proxy's traffic)
        cookie = http.cookies.SimpleCookie(self.headers.get("Cookie", "")).get("latex_workbench")  # (also the hub's: hub.py)
        cookie = cookie.value if cookie else ""
        presented = self.token_user(query.get("t", [""])[0])  # (a link: always a new session, whatever the cookie)
        if presented:
            user, key, subject = presented
            self.set_cookie = new_session(key, subject)
            return user
        if session := self.session_user(cookie):
            user, key, subject, issued = session
            if time.time() - issued > config.SESSION_RENEW:  # (a browser in use keeps its sign-in)
                self.set_cookie = new_session(key, subject)
            return user
        if presented := self.token_user(cookie):  # (the token itself as the cookie: from before sessions, or from the hub)
            user, key, subject = presented
            if not self.headers.get("X-Latex-Workbench-Paper"):  # (the hub keeps its own cookie, and drops a preview's)
                self.set_cookie = new_session(key, subject)
            return user
        return None

    def token_user(self, value):
        """(principal, token, session subject) for a token: the owner (the instance's token), or in shared mode the
        user whose personal link it is; else None."""
        if not value:
            return None
        if same_secret(value, self.server.token):  # (never with an empty token: same_secret refuses one, as load_token does)
            return owner_principal("owner-token"), self.server.token, "o"
        for entry in users().values() if config.SHARED else ():
            if entry["token"] and same_secret(value, entry["token"]):
                return principal(entry, "token"), entry["token"], "u" + b64(entry["id"].encode())
        return None

    def session_user(self, value):
        """(principal, token, subject, when it was issued) for a session cookie (new_session) that this server
        issued for a token that still works, within SESSION_AGE; else None."""
        found = session_subject(value) if value else None
        if not found:
            return None
        issued, subject, payload, mac = found
        if not -300 < time.time() - issued < config.SESSION_AGE:  # (a few minutes' grace for the clock)
            return None
        if subject == "o":
            user, key = owner_principal("owner-token"), self.server.token
        else:
            entry = users().get(unb64(subject[1:]) or "") if config.SHARED and subject.startswith("u") else None
            if not entry or not entry["token"]:
                return None
            user, key = principal(entry, "token"), entry["token"]
        return (user, key, subject, issued) if same_secret(mac, session_mac(key, payload)) else None

    def origin_allowed(self):
        """Whether a POST comes from the viewer's own page, so that no other site can make a browser act: the
        Origin is the public one (shared mode) when the Host is the public or the proxy's, else one of this server's
        own names of the same kind as the Host (host_kinds: a loopback one on its port or the hub's when the Host is
        loopback, a LATEX_WORKBENCH_HOST or LATEX_WORKBENCH_ALLOWED_HOSTS name when the Host is one). Without Origin (browsers
        send one with every POST), only from a program with a token (curl, check.py), at one of its own names."""
        origins = self.headers.get_all("Origin") or []
        if not origins:
            return not config.LOCAL and bool(self.hosts & {"loopback", "named"}) and self.principal["via"] != "proxy"
        origin = origins[0].strip() if len(origins) == 1 else ""
        if self.hosts & {"public", "proxy"} and config.PUBLIC_ORIGIN and origin == config.PUBLIC_ORIGIN:
            return True
        m = ORIGIN_RE.fullmatch(origin)
        return bool(m and host_kinds(m.group(2), self.allowed_ports(), m.group(1)) & self.hosts & {"loopback", "named"})

    def logout(self):
        """POST logout: forget this browser's session, by a cookie that expires at once. The cookie is the host's,
        whatever the port, so every preview on this host name forgets it; the link's token still works. Signed in
        by the proxy, or in local mode, there is nothing to forget here."""
        if self.principal["via"] == "proxy":
            return self.send_json(200, {"proxy": True})
        if self.principal["via"] == "local":
            return self.send_json(200, {"local": True})
        self.set_cookie = ""
        self.send_json(200, {"signedOut": True})

    def proxy_user(self):
        """The user the trusted proxy names in IDENTITY_HEADER (exactly once), or None. Any program on
        this machine can connect and send that header, so it counts only with the proxy's Host
        (LATEX_WORKBENCH_PROXY_HOST) and from a socket of the proxy's uid (LATEX_WORKBENCH_PROXY_UID), where set."""
        values = self.headers.get_all(config.IDENTITY_HEADER)
        name = values[0].strip() if len(values) == 1 else ""
        entry = None
        if not USER_ID_RE.fullmatch(name):
            self.denial = (403, f"expected one user name in {config.IDENTITY_HEADER}", None)
        elif config.PROXY_HOST and "proxy" not in self.hosts:
            self.denial = (403, f"{config.IDENTITY_HEADER} counts only from the proxy (its Host)", None)
        elif config.PROXY_UID is not None and peer_uid(self.client_address, self.connection.getsockname()) != config.PROXY_UID:
            self.denial = (403, f"{config.IDENTITY_HEADER} counts only from the proxy (its uid)", None)
        elif not (entry := users().get(name)):
            owner = owner_name(self.server)
            text = f"You are signed in as {name}, but this preview isn't shared with you. Ask {owner} to add you."
            self.denial = (403, text, unshared_page(name, owner))
        return entry and principal(entry, "proxy")

    def deny(self):
        """Answer a request that authorize turned down: 403, as a page for a browser where there is one
        (made only now, if it is a function), else as text."""
        status, text, page = self.denial
        page = page() if callable(page) else page
        if page and "text/html" in self.headers.get("Accept", ""):
            return self.send_html(page, status)
        if page:
            return self.send_text(status, text)
        self.send_error(status, text)

    def do_HEAD(self):  # (not served: SimpleHTTPRequestHandler's would skip the token)
        self.send_error(405)

    def end_headers(self):
        if getattr(self, "set_cookie", None) is not None:  # (Secure where the browser reaches it over https: shared mode's public URL)
            secure = "; Secure" if config.SHARED and (config.PUBLIC_ORIGIN or "").startswith("https:") and "loopback" not in getattr(self, "hosts", ()) else ""
            age = config.SESSION_AGE if self.set_cookie else 0  # ("": the logout's, which expires at once)
            self.send_header("Set-Cookie", f"latex_workbench={self.set_cookie}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}{secure}")
        if self.path.startswith(("/viewer.html", "/viewer/")):  # revalidate, so an update shows on the next reload
            self.send_header("Cache-Control", "no-cache")
        # No other site may frame the viewer, read its resources (CORP), nor learn its URL (frame_policy), and its
        # pages run only this server's scripts (page_policy; a response may set its own, csp_override).
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY" if config.SHARED else "SAMEORIGIN")
        csp, self.csp_override = getattr(self, "csp_override", None), None  # (this response's only, not the next one's)
        self.send_header("Content-Security-Policy", csp or page_policy())
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def send_json(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)

    def send_pdf(self, pdf, content_type="application/pdf"):
        """A PDF (or another download: the arXiv package), streamed from its file (open_output: in shared mode
        never through a link), in parts of 256 KB."""
        f = open_output(pdf)
        if f is None:
            return self.send_error(404)
        with f:
            self.send_response(200)
            if content_type == "application/pdf":  # (opened in a tab, Chrome shows it with a plugin: object-src)
                self.csp_override = frame_policy()
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                shutil.copyfileobj(f, self.wfile, 1 << 18)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

    def write_body(self, body):
        """Write a response body in parts of 256 KB: the socket timeout bounds each part's write, not a
        whole PDF or source file on a slow link. A client that leaves meanwhile (a reload cuts a PDF's
        download short) just stops it."""
        view = memoryview(body)
        try:
            for i in range(0, len(body), 1 << 18):
                self.wfile.write(view[i:i + (1 << 18)])
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def send_html(self, text, status=200):
        body = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)

    def send_text(self, status, text):
        body = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.write_body(body)

    def log_message(self, *args):  # the viewer polls twice a second; keep the terminal clean
        pass


PAGE_STYLE = "<style>body { font: 15px system-ui, sans-serif; background: #323639; color: #eee; margin: 3em; max-width: 40em; }</style>"


def unshared_page(name, owner):
    """The page for someone the proxy signed in whom the users file doesn't list."""
    return f"""<!doctype html><meta charset="utf-8"><title>latex-workbench: not shared with you</title>
{PAGE_STYLE}
<h2>This preview isn't shared with you</h2>
<p>You are signed in as <b>{html.escape(name)}</b>, but this preview isn't shared with you. Ask {html.escape(owner)} to add you.</p>"""


def signed_out_page():
    """The page for a browser that signed out (the viewer reloads with ?signed-out=1)."""
    return f"""<!doctype html><meta charset="utf-8"><title>latex-workbench: signed out</title>
{PAGE_STYLE}
<h2>Signed out</h2>
<p>This browser no longer opens the previews on this address. To sign in again, open your link (the one with
<code>?t=</code> in it).</p>"""


def bad_link_page(owner):
    """The page for a browser in shared mode without a link that works: an old or revoked personal link,
    or none (it says nothing about the link itself, nor where anything is)."""
    return f"""<!doctype html><meta charset="utf-8"><title>latex-workbench: this link doesn't work</title>
{PAGE_STYLE}
<h2>This link doesn't work</h2>
<p>It may be old, or your access may have ended. Ask {html.escape(owner)} for a new one.</p>"""
