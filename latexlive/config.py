"""Settings: where latex-live and its state are, the build directory, and shared mode's settings,
from the environment (LATEX_LIVE_*), plus the bounds on reading what TeX writes.

Other modules read these as config.NAME at the time of use, never through `from .config import`:
main changes BUILD and PUBLISH (--build-dir) after the import, and check.py changes SHARED, INSTANCE and
the bounds to test with."""

import os
import re
import secrets
import sys
import urllib.parse


# The checkout (live.py, latexmkrc, tex-exec, the viewer), whatever path latex-live runs through (a symbolic link too).
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if HERE not in sys.path:  # (latex_report.py, which the downloads, the baselines, the checks and shared mode import)
    sys.path.insert(0, HERE)
# The TeX Live image that TeX runs in (LATEX_LIVE_IMAGE, e.g. a smaller one with what the papers use).
DEFAULT_IMAGE = "docker.io/minidocks/texlive:2024-full"
TEXLIVE_IMAGE = os.environ.get("LATEX_LIVE_IMAGE", "").strip() or DEFAULT_IMAGE
IMAGE_MISSING = f"{TEXLIVE_IMAGE} is not pulled (to fix: podman pull {TEXLIVE_IMAGE})"
# Build directory, relative to the paper root (--build-dir; LATEX_LIVE_BUILD for latexmkrc,
# latex_report.py, and forward.py). With a non-default one, <doc>.pdf is published there too,
# so a second instance can run beside the usual build without touching its files.
BUILD = os.environ.get("LATEX_LIVE_BUILD", "build")
PUBLISH = "" if BUILD == "build" else BUILD
# Local mode (--local / LATEX_LIVE_LOCAL=1, or auto-on on macOS outside SSH/shared/named-host):
# localhost only, no token, opens the browser; main sets this before serving.
LOCAL = False
# Per-user state, shared by every checkout (a pinned version and a development one see the same
# token and the same instances): the token, and one <pid>.json per running instance (record_port).
# (Absolute: main changes into the paper root.)
DEFAULT_STATE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "latex-live")
STATE = os.path.abspath(os.environ.get("LATEX_LIVE_STATE") or DEFAULT_STATE)
TOKEN_FILE = os.path.join(STATE, "token")
INSTANCES = os.path.join(STATE, "instances")
HUB_LOCK, HUB_FILE = os.path.join(STATE, "hub.lock"), os.path.join(STATE, "hub.json")  # (hub_watch)
with open(os.path.join(HERE, "VERSION")) as f:
    VERSION = f.read().strip()  # (tagged v<VERSION> on release)


def default_port():
    """The hub's port when --port isn't given: $LATEX_LIVE_PORT, else STATE/port, else 44100. A
    setting every preview reads (e.g. when another program holds 44100), so that whichever one
    serves the hub binds the same port."""
    for value in (os.environ.get("LATEX_LIVE_PORT"), read_text(os.path.join(STATE, "port"))):
        if value and value.strip().isdigit():
            return int(value)
    return 44100


def flag(name, default, strict=False, invalid=None):
    """An on/off setting: 1 is on, 0 off, unset (or empty) default. Another value gives invalid (default unless given)
    with a warning, or with strict in shared mode, a problem that stops it (SHARED_PROBLEMS)."""
    value = os.environ.get(name, "").strip()
    if value in ("", "0", "1"):
        return default if value == "" else value == "1"
    result = default if invalid is None else invalid
    message = f"{name} must be 1 (or 0), not {value!r}"
    if strict and SHARED:
        SHARED_PROBLEMS.append(message)
    else:  # (warn, not exit: forward.py imports this module too)
        print(f"=== latex-live: {message}: taken as {'on' if result else 'off'}", file=sys.stderr, flush=True)
    return result


def resolve_local(cli_local=False, cli_token=False):
    """Whether local mode (connections from this machine only, no token, open browser) is on, and any startup error.

    Precedence: --token turns it off; --local turns it on; else LATEX_LIVE_LOCAL (1/0; invalid values fail closed
    to token mode); else auto-on on macOS when not in shared mode, without LATEX_LIVE_HOST or
    LATEX_LIVE_ALLOWED_HOSTS, and outside SSH. Never allowed in shared mode or with non-loopback host names."""
    auto = (sys.platform == "darwin" and not SHARED and not NAMED_HOSTS
            and not any(os.environ.get(v) for v in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY")))
    if cli_token:
        local = False
    elif cli_local:
        local = True
    else:
        local = flag("LATEX_LIVE_LOCAL", auto, invalid=False)
    if local and SHARED:
        return False, "local mode (--local / LATEX_LIVE_LOCAL=1) cannot be used in shared mode (LATEX_LIVE_USERS)"
    if local and NAMED_HOSTS:
        return False, ("local mode (--local / LATEX_LIVE_LOCAL=1) answers only to localhost, not LATEX_LIVE_HOST or"
                       " LATEX_LIVE_ALLOWED_HOSTS (pass --token or unset them)")
    return local, None


def read_text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


# Shared mode (LATEX_LIVE_USERS, a users file: load_users): this instance serves one paper to its
# coauthors, each with a role (ROLES), who reach it through an authenticating reverse proxy on this
# machine that names them in LATEX_LIVE_IDENTITY_HEADER, or with a personal link (their token). It
# answers on this machine only (LoopbackServer), takes no part in the hub, serves exactly --port, and
# builds without latexmk, each TeX run in a container of the TeX Live image (shared_build, tex-exec with
# LATEX_LIVE_SANDBOX). It needs a state folder of its own (LATEX_LIVE_STATE), and on Linux, with the
# identity header, the proxy's uid. Optional settings:
# - LATEX_LIVE_PUBLIC_URL: the origin browsers use, e.g. https://paper.example.org or
#   http://host.example:8443; POSTs must come from it, its host is allowed, and it is printed;
# - LATEX_LIVE_PROXY_HOST: the exact Host the proxy sends (host or host:port); identity-header
#   requests must carry it;
# - LATEX_LIVE_PROXY_UID: trust the identity header only on connections from a socket of this uid;
# - LATEX_LIVE_COMMIT=1: commit each user's saves and notes to git as theirs (commit_loop), once
#   they have been quiet for LATEX_LIVE_COMMIT_IDLE seconds (60 by default).
USERS_FILE = os.path.abspath(os.environ["LATEX_LIVE_USERS"]) if os.environ.get("LATEX_LIVE_USERS") else None  # (main changes into the paper root)
SHARED = bool(USERS_FILE)
PUBLIC_URL = os.environ.get("LATEX_LIVE_PUBLIC_URL", "").strip()
IDENTITY_HEADER = os.environ.get("LATEX_LIVE_IDENTITY_HEADER", "").strip()
PROXY_HOST = os.environ.get("LATEX_LIVE_PROXY_HOST", "").strip()
HOST_RE = re.compile(r"(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9._-]+)(?::([0-9]{1,5}))?")  # a Host header's value (name, port)


def host_entries(text, setting):
    """The host names in a setting (LATEX_LIVE_HOST, LATEX_LIVE_ALLOWED_HOSTS: separated by commas or spaces), as
    [(name in lower case, without brackets; port or None)]: a name alone is allowed on the instance's and the hub's
    ports, name:port on that port only (host_kinds). One that is not a host name is left out, with a warning."""
    found = []
    for entry in re.split(r"[\s,]+", text.strip()):
        m = HOST_RE.fullmatch(entry)
        if entry and m:
            found.append((m.group(1).lower().strip("[]"), int(m.group(2)) if m.group(2) else None))
        elif entry:  # (warn, not exit: forward.py imports this module too)
            print(f"=== latex-live: ignoring {entry!r} in {setting}, not a host name (or host:port)", file=sys.stderr, flush=True)
    return found


# The names besides localhost that a browser may reach the previews under (the Host allowlist: host_kinds), each on
# the instance's and the hub's ports unless it names a port: LATEX_LIVE_HOST (the name a tunnel or the network gives
# this machine, which also gets a direct viewer URL printed; not in shared mode, which answers this machine only) and
# LATEX_LIVE_ALLOWED_HOSTS (more of them, e.g. paper.example.org:443 for a reverse proxy on this machine).
HOST = os.environ.get("LATEX_LIVE_HOST", "").strip()
NAMED_HOSTS = (([] if SHARED else host_entries(HOST, "LATEX_LIVE_HOST")[:1])
               + host_entries(os.environ.get("LATEX_LIVE_ALLOWED_HOSTS", ""), "LATEX_LIVE_ALLOWED_HOSTS"))

# A browser's session: the cookie that a link's token (?t=) is exchanged for, signed with that token, so it works only
# as long as the token does (auth.new_session). It lasts SESSION_AGE seconds (as long as the cookies before sessions),
# and a request with one older than SESSION_RENEW gets a new one, so a browser in use keeps its sign-in.
SESSION_AGE, SESSION_RENEW = 365 * 86400, 86400


def public_origin(url):
    """(origin, host name) of LATEX_LIVE_PUBLIC_URL, the origin as browsers send it (scheme://host,
    plus :port unless it is the scheme's default); ValueError unless url is a bare http(s) origin."""
    try:
        parts = urllib.parse.urlsplit(url[:-1] if url.endswith("/") else url)
        port = parts.port
    except ValueError:
        parts = None
    if (not parts or parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc
            or parts.path or parts.query or parts.fragment):
        raise ValueError(f"LATEX_LIVE_PUBLIC_URL must be an origin such as https://paper.example.org, not {url!r}")
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    default = {"http": 80, "https": 443}[parts.scheme]
    return f"{parts.scheme}://{host}" + (f":{port}" if port and port != default else ""), parts.hostname


SHARED_PROBLEMS = []  # (main stops on these in shared mode; forward.py imports this module, so not here)
try:
    PUBLIC_ORIGIN, PUBLIC_HOST = public_origin(PUBLIC_URL) if PUBLIC_URL else (None, None)
except ValueError as e:
    PUBLIC_ORIGIN = PUBLIC_HOST = None
    SHARED_PROBLEMS.append(str(e))
PROXY_UID = os.environ.get("LATEX_LIVE_PROXY_UID", "").strip() or None
if PROXY_UID is not None and re.fullmatch(r"[0-9]{1,10}", PROXY_UID):
    PROXY_UID = int(PROXY_UID)
elif PROXY_UID is not None:
    SHARED_PROBLEMS.append(f"LATEX_LIVE_PROXY_UID must be the number of the user the proxy runs as, not {PROXY_UID!r}")
    PROXY_UID = None
if PROXY_HOST and not HOST_RE.fullmatch(PROXY_HOST):
    SHARED_PROBLEMS.append(f"LATEX_LIVE_PROXY_HOST must be a Host header's value (host or host:port), not {PROXY_HOST!r}")
if IDENTITY_HEADER and not re.fullmatch(r"[A-Za-z0-9_-]+", IDENTITY_HEADER):
    SHARED_PROBLEMS.append(f"LATEX_LIVE_IDENTITY_HEADER must be a header name, e.g. x-remote-user, not {IDENTITY_HEADER!r}")
COMMIT = SHARED and flag("LATEX_LIVE_COMMIT", False, strict=True)
COMMIT_IDLE = os.environ.get("LATEX_LIVE_COMMIT_IDLE", "").strip() or "60"
if re.fullmatch(r"[0-9]{1,6}(\.[0-9]+)?", COMMIT_IDLE):
    COMMIT_IDLE = float(COMMIT_IDLE)
else:
    SHARED_PROBLEMS.append(f"LATEX_LIVE_COMMIT_IDLE must be a number of seconds, not {COMMIT_IDLE!r}")
    COMMIT_IDLE = 60.0
BUILD_LIMIT = os.environ.get("LATEX_LIVE_BUILD_LIMIT", "").strip() or "2048"  # (MB: watch_build_size)
if re.fullmatch(r"[0-9]{1,7}", BUILD_LIMIT) and int(BUILD_LIMIT) > 0:
    BUILD_LIMIT = int(BUILD_LIMIT) * 1_000_000
else:
    SHARED_PROBLEMS.append(f"LATEX_LIVE_BUILD_LIMIT must be a number of MB, not {BUILD_LIMIT!r}")
    BUILD_LIMIT = 2048 * 1_000_000
INSTANCE = f"{os.getpid()}-{secrets.token_hex(4)}"  # (tex-exec labels a shared instance's containers with it)


# The warm standby (standby.py): a pdflatex run that has read the preamble already and waits for the next pass
# of the live build. On unless LATEX_LIVE_STANDBY=0; never in shared mode, which builds without latexmk.
STANDBY = flag("LATEX_LIVE_STANDBY", True)
# And a second one for the pass without notes (latex_report.py notes_free_pass): on with STANDBY, unless
# LATEX_LIVE_CLEAN_STANDBY=0.
CLEAN_STANDBY = flag("LATEX_LIVE_CLEAN_STANDBY", True) and STANDBY

# LATEX_LIVE_TIMING=1: print when each phase of each build happened, from the save to the published PDFs, and have
# the viewer log when it noticed, fetched, parsed and drew each new PDF in the browser's console (timing).
TIMING = flag("LATEX_LIVE_TIMING", False)


# LATEX_LIVE_LOOKUPS: whether the Refs panel may look references up online (bib: an arXiv ID on export.arxiv.org, a
# DOI on api.crossref.org, and the check of the bibliography, which sends its entries' titles and DOIs to Crossref).
# These are the only requests latex-live sends out, and only on a click. On by default in a preview of your own, where
# only you can click; off by default in shared mode, where its owner turns them on for the coauthors with
# LATEX_LIVE_LOOKUPS=1; 0 turns them off in either.
LOOKUPS = flag("LATEX_LIVE_LOOKUPS", not SHARED, strict=True, invalid=False)


# LATEX_LIVE_PROTECTED, a regular expression, marks text that must stay as written, e.g.
# r"\\eb\{as written\}" at the end of a paragraph or inside a caption: a note written from the viewer
# goes after the paragraph or caption it marks, and the marker itself can't be changed there (note_writer).
try:
    PROTECTED_RE = re.compile(os.environ["LATEX_LIVE_PROTECTED"]) if os.environ.get("LATEX_LIVE_PROTECTED") else None
except re.error as e:  # (warn, not exit: forward.py imports this module too)
    print(f"=== latex-live: ignoring LATEX_LIVE_PROTECTED, not a regular expression ({e})", file=sys.stderr, flush=True)
    PROTECTED_RE = None


# LATEX_LIVE_PRIVATE_TERMS, a regular expression: codenames and other internal names, which the arXiv source check looks
# for (arxiv). One that is not a regular expression is ignored, and the check says why.
PRIVATE_TERMS = os.environ.get("LATEX_LIVE_PRIVATE_TERMS", "").strip()
PRIVATE_TERMS_PROBLEM = None
try:
    re.compile(PRIVATE_TERMS)
except re.error as e:
    PRIVATE_TERMS_PROBLEM = f"LATEX_LIVE_PRIVATE_TERMS is not a regular expression ({e})"
    PRIVATE_TERMS = ""

# LATEX_LIVE_EDITOR: the editor command that a double-click opens the source in (navigation.editor_cli), e.g. cursor;
# else VS Code's `code`, in a VS Code terminal.
EDITOR = os.environ.get("LATEX_LIVE_EDITOR", "").strip()


# LATEX_LIVE_ANON_TERMS, a regular expression (alternatives separated by |), e.g. r"\bNYU\b|New York University":
# affiliations and other terms that identify the authors, which the anonymity check looks for (checks). One that
# is not a regular expression (or not one that works after other alternatives) is ignored, and the check says why.
ANON_TERMS = os.environ.get("LATEX_LIVE_ANON_TERMS", "").strip()
ANON_TERMS_PROBLEM = None
try:
    re.compile(f"x|(?:{ANON_TERMS})")  # (as the check uses it: after the authors' names)
except re.error as e:  # (warn, not exit: forward.py imports this module too)
    ANON_TERMS_PROBLEM = f"LATEX_LIVE_ANON_TERMS is not a regular expression ({e}); it is ignored"
    print(f"=== latex-live: {ANON_TERMS_PROBLEM}", file=sys.stderr, flush=True)
    ANON_TERMS = ""


# LATEX_LIVE_AGENT_CMD: a plugin that the source pane asks to revise a selection (agent; docs/agent-plugins.md), a
# command split as a shell would split it but never run through one; the owner's only, and never in shared mode.
# LATEX_LIVE_AGENT_ENV: the names of the variables it gets besides a minimal environment (agent.plugin_env), separated
# by commas or spaces, e.g. an API key's. AGENT_TIMEOUT: its time for one revision, in seconds (below the hub's 120).
AGENT_CMD = os.environ.get("LATEX_LIVE_AGENT_CMD", "").strip()
AGENT_ENV = [name for name in re.split(r"[\s,]+", os.environ.get("LATEX_LIVE_AGENT_ENV", "")) if name]
AGENT_TIMEOUT = 90
if AGENT_CMD and SHARED:  # (warn, not exit: forward.py imports this module too)
    print("=== latex-live: ignoring LATEX_LIVE_AGENT_CMD, which shared mode never runs", file=sys.stderr, flush=True)
if any(name.startswith("LATEX_LIVE_") for name in AGENT_ENV):
    print("=== latex-live: LATEX_LIVE_AGENT_ENV never passes latex-live's own settings (LATEX_LIVE_*) on",
          file=sys.stderr, flush=True)


# Sizes are in decimal units throughout (a MB is 1,000,000 bytes), as the docs and the viewer give them.
# What the server reads of a file that TeX (or BibTeX, Biber) wrote: the paper's TeX decides how big it is,
# so every read is bounded. READ_LIMIT for one file (an .aux, an .fls), AUX_BUDGET for the .aux files one
# reads (\@input), JSON_LIMIT for a small JSON file, RECORD_LIMIT for the records parsed from one.
READ_LIMIT, AUX_BUDGET, JSON_LIMIT, RECORD_LIMIT = 16_000_000, 64_000_000, 1_000_000, 2_000_000
# The most of TeX's output that the downloads read: of a log, an .aux or a .bbl, which they read whole, and of a
# SyncTeX file, uncompressed (synctex_pages, whose records take about ten times that in memory). The paper decides
# how much TeX writes (in shared mode, an editor's paper): past these, a download fails and says so, rather than
# the server's memory growing with it. A 50-page paper's log is a few hundred KB, and its SyncTeX 3 MB.
OUTPUT_LIMIT, SYNCTEX_LIMIT = 64_000_000, 32_000_000
