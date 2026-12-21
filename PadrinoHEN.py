#!/usr/bin/env python3
"""Padrino HEN — PS5 14.00 HEN server.

Serves the existing User's Guide exploit page and automatically sends the
source-rebuilt AniketosHEN bootstrapper to the console as soon as probe757
reports success.  One command, one browser-free copy/paste for testers.

Usage (typical LAN use; ports 443 and 53 need root):
    python PadrinoHEN.py --ip 192.168.1.50

Remote testers can use a public IP with UDP/53 + TCP/443 forwarded to this
machine.  The console connects back to TCP/9021 on the IP seen by the server;
for testers behind NAT, forward TCP/9021 on their router to the PS5.

The default view is the Padrino HEN CyberDeck TUI (press ? for shortcuts);
pass --no-tui for the old one-line-per-event text mode.
"""

import argparse
import collections
import functools
import hashlib
import http.server
import io
import os
import re
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import unicodedata
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import host as base_host  # noqa: E402

# --------------------------------------------------------------------------- #
# Padrino HEN — design kit (visual only; lifted from padrino.py, zero logic).
# Colours turn themselves off when output is redirected or NO_COLOR is set,
# so logs written to files stay byte-identical to the plain server.
# --------------------------------------------------------------------------- #
ANSI = {
    "reset": "\x1b[0m",
    "dim": "\x1b[2m",
    "bold": "\x1b[1m",
    "clear": "\x1b[2J\x1b[H",
    "hide": "\x1b[?25l",
    "show": "\x1b[?25h",
    "up": "\x1b[A",
    "home": "\x1b[H",
    "alt_on": "\x1b[?1049h",
    "alt_off": "\x1b[?1049l",
}

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

# CyberDeck v2 — PS5 Midnight Aura truecolor palette (R, G, B)
_PAL = {
    "bg_dark":   (8, 10, 16),
    "dim":       (75, 87, 109),
    "muted":     (140, 155, 181),
    "txt":       (216, 225, 240),
    "white":     (248, 250, 252),
    "cyan":      (34, 211, 238),
    "sky":       (56, 189, 248),
    "blue":      (59, 130, 246),
    "indigo":    (129, 140, 248),
    "violet":    (167, 139, 250),
    "purple":    (192, 132, 252),
    "magenta":   (244, 114, 182),
    "green":     (52, 211, 153),
    "yellow":    (251, 191, 36),
    "coral":     (251, 113, 133),
    "red":       (248, 113, 113),
    "b_frame":   (43, 69, 107),
    "b_hi":      (14, 165, 233),
    "b_cyan":    (14, 165, 233),
    "b_violet":  (109, 74, 255),
    "b_sep":     (31, 43, 61),
    "b_slate":   (51, 65, 85),
    "b_err":     (225, 29, 72),
    "bg_ps5":    (0, 82, 163),
    "bg_green":  (11, 53, 44),
    "bg_ok_s":   (15, 76, 58),
    "bg_red":    (66, 23, 34),
    "bg_err_s":  (82, 20, 32),
    "bg_cyan":   (11, 51, 64),
    "bg_blue":   (12, 44, 82),
    "bg_purple": (38, 27, 71),
    "bg_amber":  (59, 42, 12),
    "bg_slate":  (23, 32, 48),
    "key_cyan":  (0, 112, 209),
    "key_vio":   (91, 33, 182),
    "key_slate": (30, 41, 59),
}

_COLOR = (
    (sys.stdout.isatty() and not os.environ.get("NO_COLOR"))
    or bool(os.environ.get("FORCE_COLOR"))
)

VERSION = "0.1.0"
SUPPORTED_FW = ("14.00", "14.10")

# Set to the live EventBus right before the TUI starts; while it is set,
# say() publishes instead of printing (the TUI is the only renderer).
_BUS = None
_STATE = None


def enable_vt_mode() -> None:
    """Enable ANSI/VT100 escape sequences on Windows PowerShell/CMD."""
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:  # noqa: BLE001
        pass


def rgb_fg(text: str, rgb: tuple, bold: bool = False) -> str:
    if not _COLOR:
        return text
    r, g, b = rgb
    prefix = "\x1b[1;" if bold else "\x1b["
    return f"{prefix}38;2;{r};{g};{b}m{text}{ANSI['reset']}"


def rgb_pill(text: str, fg: tuple, bg: tuple, bold: bool = True) -> str:
    if not _COLOR:
        return text
    fr, fgc, fb = fg
    br, bgc, bb = bg
    prefix = "\x1b[1;" if bold else "\x1b["
    return (f"{prefix}38;2;{fr};{fgc};{fb};48;2;{br};{bgc};{bb}m"
            f"{text}{ANSI['reset']}")


def gradient_text(text: str, start: tuple, end: tuple, bold: bool = True) -> str:
    if not _COLOR:
        return text
    n = len(text)
    if n <= 1:
        return rgb_fg(text, start, bold=bold)
    parts: list[str] = []
    sr, sg, sb = start
    er, eg, eb = end
    style = "1;" if bold else ""
    for i, ch in enumerate(text):
        if ch == " ":
            parts.append(" ")
            continue
        ratio = i / (n - 1)
        r = int(sr + (er - sr) * ratio)
        g = int(sg + (eg - sg) * ratio)
        b = int(sb + (eb - sb) * ratio)
        parts.append(f"\x1b[{style}38;2;{r};{g};{b}m{ch}")
    parts.append(ANSI["reset"])
    return "".join(parts)


def dim(text: str) -> str:
    if not _COLOR:
        return text
    return f"{ANSI['dim']}{text}{ANSI['reset']}"


# semantic shortcuts (plain text when colours are off)
def c_ok(text: str) -> str:
    return rgb_fg(text, _PAL["green"], bold=True)


def c_red(text: str) -> str:
    return rgb_fg(text, _PAL["coral"])


def c_yellow(text: str) -> str:
    return rgb_fg(text, _PAL["yellow"])


def c_sky(text: str) -> str:
    return rgb_fg(text, _PAL["sky"])


def c_violet(text: str) -> str:
    return rgb_fg(text, _PAL["violet"])


def c_cyan(text: str) -> str:
    return rgb_fg(text, _PAL["cyan"])


# --------------------------------------------------------------------------- #
# layout helpers (ANSI-safe boxes, copied from padrino.py)
# --------------------------------------------------------------------------- #
def term_size() -> tuple[int, int]:
    try:
        cols, rows = os.get_terminal_size()
        return cols, rows
    except OSError:
        return 80, 24


def _char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def vis_len(text: str) -> int:
    """Display column width ignoring ANSI codes and respecting CJK wide chars."""
    plain = ANSI_RE.sub("", text)
    return sum(_char_width(ch) for ch in plain)


def fit(text: str, width: int) -> str:
    """Truncate to `width` terminal columns (ANSI-safe & CJK-safe)."""
    if width <= 0:
        return ""
    if vis_len(text) <= width:
        return text
    limit = max(0, width - 1)
    out: list[str] = []
    seen = 0
    pos = 0
    has_ansi = False
    for m in ANSI_RE.finditer(text):
        chunk = text[pos:m.start()]
        for ch in chunk:
            cw = _char_width(ch)
            if seen + cw > limit:
                out.append("…")
                if has_ansi:
                    out.append(ANSI["reset"])
                return "".join(out)
            out.append(ch)
            seen += cw
        out.append(m.group(0))
        has_ansi = True
        pos = m.end()
    for ch in text[pos:]:
        cw = _char_width(ch)
        if seen + cw > limit:
            break
        out.append(ch)
        seen += cw
    out.append("…")
    if has_ansi:
        out.append(ANSI["reset"])
    return "".join(out)


def pad(text: str, width: int) -> str:
    return text + " " * max(0, width - vis_len(text))


def box_top(
    width: int,
    title: str = "",
    border_rgb: tuple = _PAL["b_cyan"],
    title_rgb: tuple = _PAL["cyan"],
    extra: str = "",
) -> str:
    inner = max(0, width - 2)
    if not title:
        return rgb_fg("╭" + "─" * inner + "╮", border_rgb)
    label = f" {title} "
    extra_part = f"{extra} " if extra else ""
    label_vis = vis_len(label) + vis_len(extra_part)
    rem = max(0, inner - 1 - label_vis)
    return (
        rgb_fg("╭─", border_rgb)
        + rgb_fg(label, title_rgb, bold=True)
        + extra_part
        + rgb_fg("─" * rem + "╮", border_rgb)
    )


def box_div(
    width: int,
    title: str = "",
    border_rgb: tuple = _PAL["b_cyan"],
    title_rgb: tuple = _PAL["yellow"],
) -> str:
    inner = max(0, width - 2)
    if not title:
        return rgb_fg("├" + "─" * inner + "┤", border_rgb)
    label = f" {title} "
    rem = max(0, inner - 1 - vis_len(label))
    return (
        rgb_fg("├─", border_rgb)
        + rgb_fg(label, title_rgb, bold=True)
        + rgb_fg("─" * rem + "┤", border_rgb)
    )


def box_row(content: str, width: int, border_rgb: tuple = _PAL["b_cyan"]) -> str:
    inner = max(0, width - 4)
    cell = pad(fit(content, inner), inner)
    side = rgb_fg("│", border_rgb)
    return f"{side} {cell} {side}"


def box_bot(width: int, border_rgb: tuple = _PAL["b_cyan"]) -> str:
    inner = max(0, width - 2)
    return rgb_fg("╰" + "─" * inner + "╯", border_rgb)


def hstack(left: list[str], right: list[str], left_w: int, gap: int = 1) -> list[str]:
    height = max(len(left), len(right))
    blank_l = " " * left_w
    spacer = " " * gap
    out: list[str] = []
    for i in range(height):
        l_line = pad(left[i], left_w) if i < len(left) else blank_l
        r_line = right[i] if i < len(right) else ""
        out.append(l_line + spacer + r_line)
    return out


def fmt_age(ts: float, now: float) -> str:
    delta = int(now - ts)
    if delta < 0:
        return "now"
    if delta < 60:
        return f"{delta}s"
    if delta < 3600:
        return f"{delta // 60}m{delta % 60:02d}s"
    return f"{delta // 3600}h{(delta % 3600) // 60:02d}m"


def make_bar(ratio: float, width: int, fill_rgb: tuple,
             empty_rgb: tuple = _PAL["b_slate"]) -> str:
    clamped = max(0.0, min(1.0, ratio))
    filled = int(round(clamped * width))
    empty = max(0, width - filled)
    return rgb_fg("█" * filled, fill_rgb) + rgb_fg("░" * empty, empty_rgb)


def is_admin() -> bool:
    if os.name == "nt":
        try:
            import ctypes

            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:  # noqa: BLE001
            return False
    try:
        return os.geteuid() == 0
    except Exception:  # noqa: BLE001
        return False


class KeyReader:
    """Non-blocking keyboard input, portable across Windows and POSIX."""

    def __init__(self):
        self._fd = None
        self._old = None
        self._is_windows = os.name == "nt"

    def __enter__(self):
        if self._is_windows:
            return self
        try:
            import termios
            import tty

            self._fd = sys.stdin.fileno()
            self._old = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)
        except Exception:  # noqa: BLE001
            self._fd = None
        return self

    def __exit__(self, *_exc):
        if not self._is_windows and self._fd is not None and self._old is not None:
            try:
                import termios

                termios.tcsetattr(self._fd, termios.TCSADRAIN, self._old)
            except Exception:  # noqa: BLE001
                pass

    def read(self):
        try:
            if self._is_windows:
                import msvcrt

                if not msvcrt.kbhit():
                    return None
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0"):
                    msvcrt.getwch()
                    return None
                return ch.lower()
            if self._fd is None:
                return None
            import select

            ready, _, _ = select.select([self._fd], [], [], 0)
            if not ready:
                return None
            data = os.read(self._fd, 1)
            return data.decode("utf-8", "replace").lower() if data else None
        except Exception:  # noqa: BLE001
            return None


DEFAULT_BOOTSTRAPPER = os.path.join(
    ROOT, "artifacts", "aniketoshen-1400", "bootstrapper.elf"
)
LOG_DIR = os.path.join(ROOT, "logs")


def timestamp():
    return datetime.now().strftime("%H:%M:%S")


def _classify(msg):
    """Turn a human log line into an (EVENT_TAG, payload) pair for the TUI."""
    low = msg.lower()
    if low.startswith("exploit ok"):
        return "EXPLOIT", msg
    if low.startswith("exploit missed") or "entry failed" in low:
        return "EXPLOIT_ERR", msg
    if low.startswith("exploit "):
        return "EXPLOIT", msg
    if low.startswith("verdict"):
        return "VERDICT", msg
    if "hen ready" in low:
        return "HEN_READY", msg
    if low.startswith("boot |"):
        return "BOOT", msg
    if low.startswith(("sending bootstrapper", "sent in", "waiting for tcp")):
        return "PUSH", msg
    if low.startswith(("failed", "error")) or "error" in low or "closed" in low:
        return "ERROR", msg
    if low.startswith(("beacon", "console")):
        return "BEACON", msg
    if low.startswith(("https", "bootstrapper:", "auto-send")):
        return "INFO", msg
    return "LOG", msg


def _paint(msg):
    """Colour a log line by keyword. Text is never changed, only styled."""
    if not _COLOR:
        return msg
    low = msg.lower()
    if low.startswith("exploit ok") or "hen ready" in low:
        return c_ok(msg)
    if (low.startswith("failed") or "error" in low or "missed" in low
            or "closed" in low):
        return c_red(msg)
    if low.startswith("verdict"):
        return c_violet(msg)
    if (low.startswith("boot |") or low.startswith("sending bootstrapper")
            or low.startswith("sent in") or low.startswith("waiting for tcp")
            or low.startswith("exploit ")):
        return c_sky(msg)
    if low.startswith("auto-send disabled"):
        return c_yellow(msg)
    return msg


def say(msg):
    if _BUS is not None:
        tag, data = _classify(msg)
        _BUS.publish(tag, data)
        return
    print("%s %s" % (dim("[" + timestamp() + "]"), _paint(msg)), flush=True)


def fields(data):
    """Parse probe757's key=value|key=value beacon payload."""
    return dict(re.findall(r"([A-Za-z0-9_]+)=([^|]+)", data))


def port_open(ip, port, timeout=0.5):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


# --------------------------------------------------------------------------- #
# EventBus / State — the TUI's read model (same shapes as padrino.py)
# --------------------------------------------------------------------------- #
class EventBus:
    """Thread-safe ring buffer of events. The TUI drains it; nobody else draws."""

    def __init__(self, maxlen: int = 2000):
        self._q = collections.deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self.dropped = 0

    def publish(self, tag: str, data: str = "", ip: str = "") -> None:
        with self._lock:
            if len(self._q) == self._q.maxlen:
                self.dropped += 1
            self._q.append((time.time(), tag, data, ip))

    def drain(self, limit: int = 200):
        out = []
        with self._lock:
            while self._q and len(out) < limit:
                out.append(self._q.popleft())
        return out

    def __len__(self):
        with self._lock:
            return len(self._q)


class State:
    """Counters and per-console view. All mutation happens under the lock."""

    COUNTER_KEYS = (
        "page_loads", "beacons", "attempts",
        "stage_ready", "setter_return", "verdicts", "successes", "errors",
        "root_ok", "verify_ok", "match_ok",
        "root_final", "code_exec", "home_ret", "entry_ok",
        "tail_misses", "candidate_misses",
        "bootstrapper_pulls", "hen_confirmed", "hen_pushed",
    )

    # Ordered stages of one boot. A console only ever moves forward, except
    # when a fresh attempt resets it.
    STAGE_RANK = {
        "connecting": 0,
        "page loaded": 1,
        "loading": 2,
        "stage find": 3,
        "stage ready": 4,
        "verdict": 8,
        "HEN ready": 9,
    }

    def __init__(self, bus: EventBus):
        self.lock = threading.Lock()
        self.bus = bus
        self.started = time.time()
        self.counters = {k: 0 for k in self.COUNTER_KEYS}
        self.consoles = {}
        # Human-readable problems detected at startup (manual DNS, ...).
        self.hints = []

    def bump(self, key: str, n: int = 1) -> None:
        with self.lock:
            self.counters[key] = self.counters.get(key, 0) + n

    def _new_entry(self, ip: str) -> dict:
        return {
            "ip": ip, "pid": "", "probe": "probe757",
            "status": "page loaded", "rank": 1, "last": time.time(),
            # 1 once verifyOk+rootFinal were both seen: the LOAD2 debug-flag
            # page was written and read back, so ★Debug Settings is unlocked.
            "dbg": 0,
        }

    def note(self, ip: str) -> dict:
        """Get (creating if needed) the console row. Page loads are counted
        by on_page_load(), not here — a beacon from an unknown IP is not
        proof that a page was served in this session."""
        with self.lock:
            entry = self.consoles.get(ip)
            if entry is None:
                entry = self._new_entry(ip)
                self.consoles[ip] = entry
            entry["last"] = time.time()
            return entry

    def on_page_load(self, ip: str) -> None:
        """A console opened the exploit page: count it and create/refresh
        the row immediately (same semantics as padrino.py)."""
        with self.lock:
            self.counters["page_loads"] += 1
            entry = self.consoles.get(ip)
            if entry is None:
                entry = self._new_entry(ip)
                self.consoles[ip] = entry
            if entry["rank"] <= 1:
                entry["status"] = "page loaded"
                entry["rank"] = 1
            entry["last"] = time.time()

    def advance(self, entry: dict, status: str, rank) -> None:
        """Move the stage forward only; never let a late tag downgrade it."""
        with self.lock:
            if rank is None:
                if entry["rank"] <= self.STAGE_RANK["page loaded"]:
                    entry["status"] = status
                return
            if rank >= entry["rank"]:
                entry["status"] = status
                entry["rank"] = rank

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "uptime": round(time.time() - self.started, 1),
                "counters": dict(self.counters),
                "consoles": [dict(v) for v in self.consoles.values()],
                "dropped": self.bus.dropped,
            }


class PushStatus:
    """What the HEN PIPELINE rail renders (waiting→sending→live/failed)."""

    def __init__(self):
        self.status = "waiting"
        self.status_ip = ""
        self.port = 9021
        self.detail = ""
        self.boot_lines = []


# --------------------------------------------------------------------------- #
# server
# --------------------------------------------------------------------------- #
class EasyServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, addr, handler, bootstrapper_path, auto_send=True,
                 verbose=False):
        super().__init__(addr, handler)
        self.auto_send = auto_send
        self.verbose = verbose
        self.bootstrapper_path = bootstrapper_path
        self.bootstrapper = b""
        self.bootstrapper_sha = ""
        if auto_send:
            with open(bootstrapper_path, "rb") as f:
                self.bootstrapper = f.read()
            self.bootstrapper_sha = hashlib.sha256(self.bootstrapper).hexdigest()
        self._lock = threading.Lock()
        self._sending = set()
        # Wired by run_tui(); absent in --no-tui mode.
        self.state = None
        self.bus = None
        self.pusher = None

    def handle_error(self, request, client_address):
        """Route server errors into the bus; silence benign disconnects."""
        if _BUS is not None:
            exc = sys.exc_info()[1]
            # Client hung up mid-response or TLS handshake noise: normal.
            if isinstance(exc, (ConnectionResetError, BrokenPipeError,
                                ConnectionAbortedError, ssl.SSLError)):
                return
            _BUS.publish("ERROR", "%s: %s" % (type(exc).__name__, exc),
                         ip=str(client_address[0]) if client_address else "")
        else:
            super().handle_error(request, client_address)

    # ---- TUI model updates (no-ops when self.state is None) ---------------- #
    def _note(self, ip, tag, data):
        st = self.state
        if st is None:
            return None
        st.bump("beacons")
        entry = st.note(ip)
        f = fields(data) if data else {}
        if tag == "P756JX" and f.get("step") == "entry":
            if f.get("entryOk") == "1":
                st.bump("stage_ready")
                st.advance(entry, "stage ready", 4)
            else:
                st.advance(entry, "entry fail", None)
        elif tag in ("P756$", "P1410$"):
            st.bump("attempts")
            entry["pid"] = f.get("pid", entry["pid"])
            if f.get("entryOk") == "1":
                st.bump("successes")
                if f.get("rootOk") == "1":
                    st.bump("root_ok")
                if f.get("match") == "1":
                    st.bump("match_ok")
                if f.get("verifyOk") == "1" and not entry.get("_v"):
                    entry["_v"] = 1
                    st.bump("verify_ok")
                if (f.get("verifyOk") == "1" and f.get("rootFinal") == "1"
                        and not entry.get("_d")):
                    entry["_d"] = 1
                    st.bump("root_final")
                    entry["dbg"] = 1
                st.advance(entry, "verdict", 8)
            else:
                st.bump("errors")
                st.bump("tail_misses")
                st.advance(entry, "miss", None)
        elif tag == "VERDICT":
            st.bump("verdicts")
            if data.strip().isdigit():
                st.advance(entry, "verdict", 8)
        elif tag in ("POC_ERR", "POC_ERRNO", "POC_DONE_ERR",
                     "POC_FINISH_ERR", "POC_PREP_ERR", "POC_LOAD_RETRY"):
            st.bump("errors")
            st.advance(entry, "probe err", None)
        return entry

    def on_beacon(self, tag, data, ip):
        if self.verbose:
            say("beacon %s %s %s" % (ip, tag, data))

        entry = self._note(ip, tag, data)

        if tag == "P756JX":
            f = fields(data)
            if f.get("step") == "entry":
                ok = f.get("entryOk") == "1"
                say("exploit %s on %s (entryOut=%s)" % (
                    "entry OK" if ok else "entry failed",
                    ip, f.get("out", "?")))
            elif f.get("step") == "unknown" or f.get("err") not in (None, "0"):
                say("beacon P756JX %s %s" % (ip, data[:240]))
        elif tag == "P756$":
            f = fields(data)
            ok = f.get("entryOk") == "1"
            pid = f.get("pid", "?")
            if ok:
                say("EXPLOIT OK on %s (pid=%s) — sending bootstrapper..." % (
                    ip, pid))
                self.start_send(ip)
            else:
                say("exploit missed on %s (pid=%s, hit=%s) — close/reopen "
                    "User's Guide to retry" % (ip, pid, f.get("hit", "?")))
        elif tag == "VERDICT":
            say("verdict %s from %s" % (data, ip))
        elif tag == "POC_DONE":
            say("exploit rounds finished on %s (%s)" % (ip, data))
        elif tag in ("POC_ERR", "POC_PREP_ERR", "POC_FINISH_ERR", "POC_LOAD_RETRY"):
            say("%s %s %s" % (tag, ip, data[:240]))
        elif tag == "LOG" and (data.startswith("[-]") or self.verbose):
            say("console %s %s" % (ip, data[:300]))
        if entry is not None and self.verbose:
            pass  # entry kept for future use; counters already updated

    def start_send(self, ip):
        if not self.auto_send:
            say("auto-send disabled; send %s manually to %s:9021" % (
                self.bootstrapper_path, ip))
            return
        with self._lock:
            if ip in self._sending:
                return
            self._sending.add(ip)
        st, p = self.state, self.pusher
        if st is not None:
            st.bump("bootstrapper_pulls")
        if p is not None:
            p.status = "waiting"
            p.status_ip = ip
            p.detail = ""
            p.boot_lines = []
        t = threading.Thread(target=self._send_worker, args=(ip,),
                             name="hen-send-" + ip, daemon=True)
        t.start()

    def _send_worker(self, ip):
        os.makedirs(LOG_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        log_path = os.path.join(LOG_DIR, "padrino-%s-%s.log" % (ip, stamp))
        logf = open(log_path, "w", encoding="utf-8")
        st, p = self.state, self.pusher

        def log(msg):
            say(msg)
            logf.write("[%s] %s\n" % (timestamp(), msg))
            logf.flush()

        def push(status, detail=None, boot_line=None):
            if p is None:
                return
            p.status = status
            if detail is not None:
                p.detail = detail
            if boot_line is not None:
                p.boot_lines = (p.boot_lines + [boot_line])[-10:]

        sock = None
        try:
            log("waiting for TCP 9021 on %s..." % ip)
            push("waiting", "9021")
            deadline = time.time() + 30.0
            last_err = None
            while time.time() < deadline:
                try:
                    sock = socket.create_connection((ip, 9021), timeout=2.0)
                    break
                except OSError as e:
                    last_err = e
                    time.sleep(0.25)
            if sock is None:
                push("failed", "sin 9021")
                log("FAILED: TCP 9021 did not open on %s (%s)" % (ip, last_err))
                return

            push("sending", "%d B" % len(self.bootstrapper))
            log("sending bootstrapper (%d bytes, sha256 %s) to %s:9021" % (
                len(self.bootstrapper), self.bootstrapper_sha[:16], ip))
            sock.settimeout(90.0)
            t0 = time.time()
            sock.sendall(self.bootstrapper)
            if st is not None:
                st.bump("hen_pushed")
            push("sent", "%.1f s" % (time.time() - t0))
            log("sent in %.2f s; reading bootstrapper output..." % (
                time.time() - t0))

            sock.settimeout(1.0)
            saw_done = False
            saw_toolbox = False
            buf = b""
            idle_deadline = time.time() + 240.0
            while time.time() < idle_deadline:
                try:
                    chunk = sock.recv(4096)
                except socket.timeout:
                    continue
                except OSError as e:
                    log("socket read error: %r" % (e,))
                    break
                if not chunk:
                    log("bootstrapper socket closed")
                    break
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    line = raw.decode("utf-8", "replace").rstrip("\r")
                    if not line:
                        continue
                    log("boot | " + line)
                    push("booting", boot_line=line)
                    if "boot step: done" in line:
                        saw_done = True
                    if "Toolbox online" in line or "welcome to AniketosHEN" in line:
                        saw_toolbox = True
                if saw_done:
                    # One short grace read lets the remaining boot lines arrive.
                    pass
            if buf.strip():
                line = buf.decode("utf-8", "replace").strip()
                log("boot | " + line)
                push("booting", boot_line=line)
                if "boot step: done" in line:
                    saw_done = True

            open_9048 = port_open(ip, 9048, timeout=1.0)
            if open_9048:
                try:
                    sock.close()
                except OSError:
                    pass
                sock = None
                open_9048 = port_open(ip, 9048, timeout=1.0)
            if saw_done or saw_toolbox or open_9048:
                extra = " (9048 open)" if open_9048 else \
                        " (9048 not visible from server — open on a LAN, or forward it for remote testers)"
                push("live", "9048 open" if open_9048 else "boot ok")
                if st is not None:
                    st.bump("hen_confirmed")
                    entry = st.note(ip)
                    st.advance(entry, "HEN ready", 9)
                log("HEN READY on %s%s" % (ip, extra))
            else:
                push("failed", "sin 'boot step: done'")
                log("bootstrapper finished without 'boot step: done' on %s — "
                    "open User's Guide again to retry" % ip)
            log("log saved to %s" % log_path)
        except Exception as e:
            push("failed", "error")
            log("AUTO-SEND ERROR for %s: %r" % (ip, e))
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            logf.close()
            with self._lock:
                self._sending.discard(ip)


class EasyHandler(base_host.RequestHandler):
    # Serialises stdout redirects during do_POST so concurrent requests
    # can't clobber each other's sys.stdout swap.
    _post_stdout_lock = threading.Lock()

    def beacon(self):
        tag = self.path[len("/beacon/"):]
        length = int(self.headers.get("Content-Length", 0))
        data = self.rfile.read(length).decode("utf-8", "replace")
        self.send_response(204)
        self.end_headers()
        self.server.on_beacon(tag, data, self.client_address[0])

    def do_GET(self):
        # Opening the bare IP:port shows the exploit page, not a file listing.
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if path in ("/", "/index.html", "/index.htm"):
            self.send_response(302)
            self.send_header("Location", "/document/en/ps5/index.html")
            self.end_headers()
            return
        # Detect exploit-page load *before* serving so the TUI can count it.
        is_page = ("/ps5/index.html" in path
                   or path.rstrip("/").endswith("/ps5"))
        super().do_GET()
        if is_page and _BUS is not None:
            ip = self.client_address[0]
            if _STATE is not None:
                _STATE.on_page_load(ip)
            _BUS.publish("PAGE", "exploit page → %s" % ip, ip=ip)

    def do_POST(self):
        if _BUS is None:
            super().do_POST()
            return
        if self.path.startswith("/beacon/"):
            return self.beacon()
        # Non-beacon POST: surface it on the bus and suppress host.py's
        # raw !POST! prints so they don't corrupt the TUI frame.
        cl = self.headers.get("Content-Length", "?")
        _BUS.publish("POST", "%s (%s bytes)" % (self.path, cl),
                     ip=self.client_address[0])
        with self._post_stdout_lock:
            old = sys.stdout
            sys.stdout = io.StringIO()
            try:
                super().do_POST()
            finally:
                sys.stdout = old

    def handle_one_request(self):
        """A client that hangs up mid-response is normal, not a crash."""
        try:
            super().handle_one_request()
        except (ConnectionResetError, BrokenPipeError, ssl.SSLError):
            self.close_connection = True

    def log_request(self, code="-", size="-"):
        if _BUS is not None:
            if self.path.startswith("/beacon/"):
                return  # beacons are tracked via on_beacon
            if self.command == "POST":
                return  # POST events are published by do_POST
            _BUS.publish("HTTP", "%s %s %s" % (self.command, self.path, code),
                         ip=self.client_address[0])
        else:
            super().log_request(code, size)

    def log_error(self, fmt, *args):
        if _BUS is not None:
            msg = fmt % args if args else fmt
            _BUS.publish("HTTP_ERR", msg, ip=self.client_address[0])
        else:
            super().log_error(fmt, *args)


def start_dns_capture(ip, port, bus):
    """Spawn fakedns.py with stdout piped into the event bus (TUI mode).

    Every line the DNS child prints becomes a DNS / DNS_ERR event instead
    of raw bytes scrolling over the TUI frame.
    """
    os.makedirs(base_host.CONFIG_DIR, exist_ok=True)
    with open(base_host.DNS_CONF, "w") as f:
        f.write("A manuals.playstation.net %s\n" % ip)

    process = subprocess.Popen(
        [sys.executable, "-u", base_host.DNS_SCRIPT,
         "-c", base_host.DNS_CONF, "-p", str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, errors="replace",
    )

    def _reader():
        try:
            for line in process.stdout:
                line = line.rstrip("\r\n")
                if not line:
                    continue
                if (line.startswith("[!]") or line.startswith("!!")
                        or "Could not" in line):
                    bus.publish("DNS_ERR", line)
                else:
                    bus.publish("DNS", line)
        except (ValueError, OSError):
            pass  # pipe closed during shutdown

    threading.Thread(target=_reader, daemon=True, name="dns-reader").start()
    time.sleep(1)
    if process.poll() is not None:
        return None
    return process


def banner(https_port, dns_port):
    """Padrino HEN launch banner (--no-tui mode, visual only)."""
    logo_l = (
        "█▀▀█ █▀▀█ █▀▀▄ █▀▀█ ▀█▀ █▄  █ █▀▀█",
        "█▄▄█ █▄▄█ █  █ █▄▄▀  █  █ █ █ █  █",
        "▀    ▀  ▀ ▀▀▀  ▀ ▀▀ ▀▀▀ ▀  ▀ ▀▀▀▀",
    )
    logo_r = (
        "┌─ JAILBREAK ─┐",
        "│ PS5  14.00+ │",
        "└─────────────┘",
    )
    lc = (
        (_PAL["cyan"], _PAL["sky"]),
        (_PAL["sky"], _PAL["indigo"]),
        (_PAL["violet"], _PAL["purple"]),
    )
    rc = (
        (_PAL["blue"], _PAL["indigo"]),
        (_PAL["indigo"], _PAL["violet"]),
        (_PAL["purple"], _PAL["magenta"]),
    )
    for i in range(3):
        print(f"  {gradient_text(logo_l[i], *lc[i])}  {gradient_text(logo_r[i], *rc[i])}")
    print()
    print(f"  {gradient_text('PADRINO HEN', _PAL['cyan'], _PAL['violet'])}"
          f"{dim('  ·  HEN server  ·  PS5 14.00')}")
    print()
    print(f"  {rgb_pill(f' HTTPS:{https_port} ', _PAL['cyan'], _PAL['bg_cyan'])}"
          f"  {rgb_pill(f' DNS:{dns_port} ', _PAL['sky'], _PAL['bg_blue'])}")


# --------------------------------------------------------------------------- #
# CyberDeck v2 TUI (design ported from padrino.py)
# --------------------------------------------------------------------------- #
class Tui:
    """CyberDeck v2 (PS5 Midnight Aura) — locked 2-column cockpit dashboard."""

    FPS = 10
    SPINNER = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
    SPARK_GLYPHS = "▁▂▃▄▅▆▇█"
    SPARK_WINDOW = 28

    # Banner ASCII: PADRINO + placa JAILBREAK / PS5 14.00+
    LOGO_LEFT = (
        "█▀▀█ █▀▀█ █▀▀▄ █▀▀█ ▀█▀ █▄  █ █▀▀█",
        "█▄▄█ █▄▄█ █  █ █▄▄▀  █  █ █ █ █  █",
        "▀    ▀  ▀ ▀▀▀  ▀ ▀▀ ▀▀▀ ▀  ▀ ▀▀▀▀",
    )
    LOGO_RIGHT = (
        "┌─ JAILBREAK ─┐",
        "│ PS5  14.00+ │",
        "└─────────────┘",
    )
    LOGO_L_COLORS = (
        (_PAL["cyan"],   _PAL["sky"]),
        (_PAL["sky"],    _PAL["indigo"]),
        (_PAL["violet"], _PAL["purple"]),
    )
    LOGO_R_COLORS = (
        (_PAL["blue"],   _PAL["indigo"]),
        (_PAL["indigo"], _PAL["violet"]),
        (_PAL["purple"], _PAL["magenta"]),
    )

    def __init__(self, state, bus, services):
        self.state = state
        self.bus = bus
        self.services = services
        self.verbose = False
        self.paused = False
        self.show_help = False
        self.show_info = False
        self._lines = []
        self._ev_times = collections.deque(maxlen=2000)
        self._stop = threading.Event()
        self._dirty = True
        self._frame_idx = 0
        self._last_size = (0, 0)
        self._is_admin = is_admin()

    def stop(self):
        self._stop.set()

    # ---- service / event styling ------------------------------------------ #
    def _svc_state(self, svc):
        if svc is None:
            return "off"
        if getattr(svc, "error", None):
            return "err"
        if (
            getattr(svc, "ready", False)
            or getattr(svc, "socket", None) is not None
            or getattr(svc, "_sock", None) is not None
        ):
            return "ok"
        return "wait"

    def _svc_inline(self, name, port, svc):
        st = self._svc_state(svc)
        if st == "ok":
            dot = rgb_fg("●", _PAL["green"], bold=True)
            p_c = _PAL["white"]
        elif st == "err":
            dot = rgb_fg("✖", _PAL["red"], bold=True)
            p_c = _PAL["red"]
        elif st == "off":
            dot = rgb_fg("○", _PAL["dim"])
            p_c = _PAL["dim"]
        else:
            dot = rgb_fg("·", _PAL["yellow"], bold=True)
            p_c = _PAL["yellow"]
        return f"{dot} {rgb_fg(name, _PAL['muted'])}{rgb_fg(':', _PAL['dim'])}{rgb_fg(str(port), p_c, bold=True)}"

    def _event_style(self, tag, data):
        up = tag.upper()
        if up == "VERDICT":
            return ((_PAL["green"], _PAL["bg_green"]) if data.strip().isdigit()
                    else (_PAL["coral"], _PAL["bg_red"]))
        if up == "HEN_READY":
            return _PAL["green"], _PAL["bg_green"]
        if up == "EXPLOIT":
            return _PAL["cyan"], _PAL["bg_cyan"]
        if tag.endswith("$") or up == "PROBE_RESULT":
            f = fields(data)
            is_ok = (
                f.get("entryOk") == "1"
                or f.get("ok") == "1"
                or (f.get("rootOk") == "1" and f.get("verifyOk") == "1")
            )
            return ((_PAL["green"], _PAL["bg_green"]) if is_ok
                    else (_PAL["coral"], _PAL["bg_red"]))
        if "ERR" in up or "FAIL" in up:
            return _PAL["coral"], _PAL["bg_red"]
        if up in ("RETRY", "HINT", "DNS_ERR", "POST"):
            return _PAL["yellow"], _PAL["bg_amber"]
        if up in ("PUSH", "BOOT"):
            return _PAL["cyan"], _PAL["bg_cyan"]
        if up == "DNS":
            return _PAL["violet"], _PAL["bg_purple"]
        if up == "PAGE":
            return _PAL["sky"], _PAL["bg_blue"]
        if up in ("INFO", "BEACON", "LOG"):
            return _PAL["muted"], _PAL["bg_slate"]
        return _PAL["muted"], _PAL["bg_slate"]

    def _tag_pill(self, tag, data):
        fg, bg = self._event_style(tag, data)
        label = f" {tag:<14}"[:15] + " "
        return rgb_pill(label, fg, bg, bold=(bg != _PAL["bg_slate"]))

    def _fmt_payload(self, tag, data):
        if not data:
            return ""
        text = data.replace("\n", " ").replace("\r", "").strip()
        if tag == "VERDICT" and text.isdigit():
            return (rgb_fg(text, _PAL["green"], bold=True)
                    + rgb_fg(" (éxito · HEN listo)", _PAL["dim"]))
        if "=" in text and "|" in text:
            parts = []
            for seg in text.split("|"):
                if "=" in seg:
                    k, v = seg.split("=", 1)
                    k_s, v_s = k.strip(), v.strip()
                    if k_s in ("rootOk", "verifyOk", "match", "retOk", "entryOk",
                               "ok", "done", "welcome") and v_s == "1":
                        parts.append(rgb_fg(f"{k_s}={v_s}", _PAL["green"], bold=True))
                    elif k_s in ("miss", "err", "error") or (k_s == "hit" and v_s in ("0", "-1")):
                        parts.append(rgb_fg(f"{k_s}={v_s}", _PAL["coral"], bold=True))
                    elif k_s in ("pid", "size", "try", "base", "sp"):
                        parts.append(rgb_fg(f"{k_s}=", _PAL["dim"]) + rgb_fg(v_s, _PAL["white"], bold=True))
                    elif k_s == "probe":
                        parts.append(rgb_fg(f"{k_s}=", _PAL["dim"]) + rgb_fg(v_s, _PAL["yellow"]))
                    elif k_s == "fw":
                        parts.append(rgb_fg(f"{k_s}=", _PAL["dim"]) + rgb_fg(v_s, _PAL["sky"]))
                    else:
                        parts.append(rgb_fg(f"{k_s}=", _PAL["dim"]) + rgb_fg(v_s, _PAL["muted"]))
                else:
                    parts.append(rgb_fg(seg, _PAL["muted"]))
            return rgb_fg(" · ", _PAL["dim"]).join(parts)
        return rgb_fg(text, _PAL["txt"])

    def _sparkline(self, now, width):
        buckets = [0] * width
        cutoff = now - width
        for ts in reversed(self._ev_times):
            if ts < cutoff:
                break
            idx = width - 1 - int(now - ts)
            if 0 <= idx < width:
                buckets[idx] += 1
        peak = max(buckets) if buckets else 0
        avg = sum(buckets) / max(1, width)
        last_s = buckets[-1] if buckets else 0
        if peak <= 0:
            return rgb_fg("▁" * width, _PAL["dim"]), 0, 0.0, 0
        chars = []
        g_len = len(self.SPARK_GLYPHS) - 1
        for val in buckets:
            if val == 0:
                chars.append(rgb_fg("▁", _PAL["dim"]))
            else:
                level = min(g_len, max(1, int(round((val / peak) * g_len))))
                col = _PAL["green"] if level >= 6 else (_PAL["cyan"] if level >= 3 else _PAL["sky"])
                chars.append(rgb_fg(self.SPARK_GLYPHS[level], col))
        return "".join(chars), peak, avg, last_s

    # ---- panels ------------------------------------------------------------ #
    def _draw_header(self, cols, ip, pd, ph, uptime):
        sp = self.SPINNER[self._frame_idx % len(self.SPINNER)]
        probe = self.services.get("probe") or "probe757"
        hen_mode = self.services.get("hen_mode") or "push"
        upstream = self.services.get("upstream") or "manual"
        has_err = any(self._svc_state(self.services.get(k)) == "err"
                      for k in ("dns", "https"))

        status_pill = (
            rgb_pill(" ▲ DEGRADED ", _PAL["coral"], _PAL["bg_err_s"])
            if has_err else
            rgb_pill(" ● ONLINE ", _PAL["green"], _PAL["bg_ok_s"])
        )
        admin_pill = (
            rgb_pill(" ADMIN ", _PAL["sky"], _PAL["bg_blue"])
            if self._is_admin else
            rgb_pill(" NO-ADMIN ", _PAL["yellow"], _PAL["bg_amber"])
        )
        ver_pill = rgb_pill(f" v{VERSION} ", _PAL["white"], _PAL["bg_ps5"])
        loc_pill = rgb_pill(" EN ", _PAL["muted"], _PAL["bg_slate"], bold=False)

        bf = _PAL["b_frame"]
        sep = rgb_fg("│", _PAL["b_sep"])
        svc_rail = (
            f" {self._svc_inline('DNS', pd, self.services.get('dns'))}"
            f"   {self._svc_inline('HTTPS', ph, self.services.get('https'))}"
            f"   {sep}   {rgb_fg('DNS Manual PS5', _PAL['muted'])} "
            f"{rgb_fg(f'→ {ip}', _PAL['sky'], bold=True)}"
            f"   {sep}   {rgb_fg('URL', _PAL['muted'])} "
            f"{rgb_fg(f'https://{ip}:{ph}/', _PAL['dim'])}"
        )

        out = [box_top(cols, "", bf)]
        if cols >= 100:
            inner = cols - 4
            right_rows = (
                f"{ver_pill}  {loc_pill}  {status_pill}  {admin_pill}",
                f"{rgb_fg('PS5 HOST', _PAL['dim'])}    {rgb_fg(sp, _PAL['cyan'], bold=True)} {rgb_fg(uptime, _PAL['white'], bold=True)}  {rgb_fg('·', _PAL['dim'])}  {rgb_fg('up', _PAL['muted'])} {rgb_fg(upstream, _PAL['white'])}",
                f"{rgb_fg('·'.join(SUPPORTED_FW), _PAL['dim'])}   {rgb_fg('probe', _PAL['muted'])} {rgb_fg(probe, _PAL['yellow'], bold=True)} {rgb_fg('·', _PAL['dim'])} {rgb_fg(hen_mode, _PAL['violet'])}",
            )
            for i in range(3):
                l_art = gradient_text(self.LOGO_LEFT[i], *self.LOGO_L_COLORS[i])
                r_art = gradient_text(self.LOGO_RIGHT[i], *self.LOGO_R_COLORS[i])
                left = f" {l_art}   {r_art}"
                right = right_rows[i]
                gap = max(2, inner - vis_len(left) - vis_len(right))
                out.append(box_row(left + " " * gap + right, cols, bf))
        else:
            brand = gradient_text(" PADRINO HEN ", _PAL["cyan"], _PAL["purple"])
            left = f"{brand} {ver_pill} {loc_pill}"
            right = f"{status_pill}  {rgb_fg(sp, _PAL['cyan'], bold=True)} {rgb_fg(uptime, _PAL['white'], bold=True)}"
            gap = max(1, (cols - 4) - vis_len(left) - vis_len(right))
            out.append(box_row(left + " " * gap + right, cols, bf))

        out.append(box_div(cols, "", bf))
        out.append(box_row(svc_rail, cols, bf))
        out.append(box_row(self._hen_rail(cols, sep), cols, bf))
        out.append(box_bot(cols, bf))
        return out

    def _hen_rail(self, cols, sep):
        """Full-width HEN pipeline row: goal, push state, target, boot line."""
        inner = max(0, cols - 4)
        goal = str(self.services.get("goal") or "hen")
        mode = str(self.services.get("hen_mode") or "push")
        pusher = self.services.get("hen_pusher")

        goal_pill = rgb_pill(f" {goal} ", _PAL["violet"], _PAL["bg_purple"], bold=False)

        if mode == "off":
            fg, bg, txt = _PAL["muted"], _PAL["bg_slate"], "off"
        elif pusher is None:
            fg, bg, txt = _PAL["coral"], _PAL["bg_red"], "bootstrapper.elf no encontrado"
        else:
            status = str(getattr(pusher, "status", "off"))
            txt = {
                "waiting": "ESPERANDO PS5", "sending": "ENVIANDO",
                "sent": "ENVIADO", "booting": "ARRANCANDO",
                "live": "EN VIVO", "failed": "FALLO",
            }.get(status, "off")
            fg, bg = {
                "live": (_PAL["green"], _PAL["bg_green"]),
                "failed": (_PAL["coral"], _PAL["bg_red"]),
                "waiting": (_PAL["yellow"], _PAL["bg_amber"]),
            }.get(status, (_PAL["cyan"], _PAL["bg_cyan"]))
        st_pill = rgb_pill(f" {txt} ", fg, bg)

        parts = [
            rgb_fg("HEN PIPELINE", _PAL["muted"]),
            goal_pill,
            st_pill,
        ]
        if pusher is not None and mode != "off":
            ip_s = str(getattr(pusher, "status_ip", "") or "—")
            port = getattr(pusher, "port", 9021)
            parts += [
                sep,
                rgb_fg("→", _PAL["dim"]),
                rgb_fg(f"{ip_s}:{port}", _PAL["white"], bold=ip_s != "—"),
            ]
            detail = str(getattr(pusher, "detail", "") or "")
            if detail:
                parts.append(rgb_fg(detail[:28], _PAL["dim"]))

        head = "  " + "  ".join(parts)
        if vis_len(head) > inner:
            return fit(head, inner)

        # The live boot line is the most valuable part, so it is appended only
        # when it actually fits — a truncated log line would be useless anyway.
        boots = list(getattr(pusher, "boot_lines", None) or []) if pusher else []
        if boots:
            tail = f"  {rgb_fg('·', _PAL['dim'])} {rgb_fg('boot | ' + boots[-1], _PAL['sky'])}"
            if vis_len(head + tail) <= inner:
                head += tail
        return head

    def _draw_hints(self, cols):
        hints = self.state.hints
        if not hints:
            return []
        w = max(40, cols)
        lines = [box_top(w, "! ACCIÓN REQUERIDA", _PAL["b_err"], _PAL["coral"])]
        shown = hints[:6]
        for hint in shown:
            stripped = hint.strip()
            if stripped.startswith(("solución", "Solución")):
                styled = rgb_fg(stripped, _PAL["yellow"], bold=True)
            elif stripped.startswith(("causa", "por qué", "firewall")):
                styled = rgb_fg(stripped, _PAL["muted"])
            elif "python " in stripped or "netsh " in stripped or "sudo " in stripped:
                styled = rgb_fg("  " + stripped, _PAL["cyan"])
            else:
                styled = rgb_fg(stripped, _PAL["white"], bold=True)
            lines.append(box_row(styled, w, _PAL["b_err"]))
        if len(hints) > len(shown):
            lines.append(box_row(
                rgb_fg(f"+{len(hints) - len(shown)} línea(s) más (relanza con --no-tui para verlas todas)",
                       _PAL["yellow"]),
                w, _PAL["b_err"],
            ))
        lines.append(box_bot(w, _PAL["b_err"]))
        return lines

    def _draw_left_column(self, width, c, dropped, now, target_height):
        bc = _PAL["b_hi"]
        lines = [box_top(width, "TELEMETRÍA", bc, _PAL["sky"])]

        def kpi_row(c1, l1, v1, vc1, c2, l2, v2, vc2):
            return (
                f"{rgb_fg('▌', c1)}{pad(rgb_fg(l1, _PAL['muted']), 8)}{rgb_fg(f'{v1:>4}', vc1, bold=True)}"
                f"   "
                f"{rgb_fg('▌', c2)}{pad(rgb_fg(l2, _PAL['muted']), 8)}{rgb_fg(f'{v2:>4}', vc2, bold=True)}"
            )

        lines.append(box_row(kpi_row(
            _PAL["sky"], "BOOT", str(c["attempts"]), _PAL["white"],
            _PAL["blue"], "STAGE", str(c["stage_ready"]), _PAL["white"],
        ), width, bc))
        lines.append(box_row(kpi_row(
            _PAL["green"], "ÉXITOS", str(c["successes"]),
            _PAL["green"] if c["successes"] else _PAL["dim"],
            _PAL["coral"], "ERRORES", str(c["errors"]),
            _PAL["coral"] if c["errors"] else _PAL["dim"],
        ), width, bc))
        lines.append(box_row(rgb_fg("─" * max(0, width - 4), _PAL["b_sep"]), width, bc))
        lines.append(box_row(
            f"{rgb_fg('Beacons', _PAL['muted'])} {rgb_fg(str(c['beacons']), _PAL['cyan'], bold=True)}"
            f"  {rgb_fg('Pág', _PAL['muted'])} {rgb_fg(str(c['page_loads']), _PAL['white'], bold=True)}"
            f"  {rgb_fg('Miss', _PAL['muted'])} {rgb_fg(str(c['tail_misses']), _PAL['yellow'] if c['tail_misses'] else _PAL['dim'])}"
            f"{rgb_fg('/', _PAL['dim'])}{rgb_fg(str(c['candidate_misses']), _PAL['yellow'] if c['candidate_misses'] else _PAL['dim'])}",
            width, bc,
        ))
        lines.append(box_row(
            f"{rgb_fg('HEN', _PAL['muted'])} {rgb_fg(str(c['bootstrapper_pulls']), _PAL['sky'] if c['bootstrapper_pulls'] else _PAL['dim'], bold=bool(c['bootstrapper_pulls']))}"
            f"{rgb_fg('/', _PAL['dim'])}{rgb_fg(str(c['hen_pushed']), _PAL['violet'] if c['hen_pushed'] else _PAL['dim'], bold=bool(c['hen_pushed']))}"
            f"  {rgb_fg('OK', _PAL['muted'])} {rgb_fg(str(c['hen_confirmed']), _PAL['green'] if c['hen_confirmed'] else _PAL['dim'], bold=bool(c['hen_confirmed']))}"
            f"  {rgb_fg('Drop', _PAL['muted'])} {rgb_fg(str(dropped), _PAL['coral'] if dropped else _PAL['dim'], bold=bool(dropped))}",
            width, bc,
        ))

        # ★Debug Settings: verifyOk + rootFinal read back from the LOAD2
        # debug-flag page. This is the milestone the whole chain exists for, so
        # it gets its own always-visible row instead of hiding behind a counter.
        verify_ok = int(c.get("verify_ok", 0))
        root_final = int(c.get("root_final", 0))
        dbg_open = verify_ok > 0 and root_final > 0
        dbg_pill = rgb_pill(
            f" {'UNLOCKED' if dbg_open else 'LOCKED'} ",
            _PAL["green"] if dbg_open else _PAL["dim"],
            _PAL["bg_green"] if dbg_open else _PAL["bg_slate"],
            bold=dbg_open,
        )
        lines.append(box_row(
            f"{rgb_fg('▌', _PAL['violet'])}"
            f"{pad(rgb_fg('DEBUG SET', _PAL['muted']), 10)}"
            f"{dbg_pill}"
            f"  {rgb_fg(str(verify_ok), _PAL['cyan'] if verify_ok else _PAL['dim'], bold=bool(verify_ok))}"
            f"{rgb_fg('/', _PAL['dim'])}"
            f"{rgb_fg(str(root_final), _PAL['green'] if root_final else _PAL['dim'], bold=bool(root_final))}",
            width, bc,
        ))

        lines.append(box_div(width, "CADENA PS5", bc, _PAL["violet"]))
        base = max(1, c["attempts"])
        a_page = min(1.0, c["page_loads"] / base)
        a_entry = min(1.0, c["entry_ok"] / base)
        a_root = (int(c["root_ok"] > 0) + int(c["verify_ok"] > 0)
                  + int(c["match_ok"] > 0)) / 3.0
        a_hen = min(1.0, c["hen_confirmed"] / base)

        stages = (
            (c["page_loads"] > 0, c["page_loads"] > 0, "PAGE",
             a_page, str(c["page_loads"]), _PAL["sky"]),
            (c["entry_ok"] > 0, c["entry_ok"] > 0, "ENTRY",
             a_entry, str(c["entry_ok"]), _PAL["green"]),
            (a_root >= 1.0, a_root > 0, "ROOT/VERIFY", a_root,
             f"{c['root_ok']}/{c['verify_ok']}/{c['match_ok']}", _PAL["green"]),
            (c["hen_confirmed"] > 0, c["hen_confirmed"] > 0, "HEN",
             a_hen, f"{c['entry_ok']}/{c['hen_confirmed']}", _PAL["violet"]),
        )
        for idx, (full, active, label, ratio, val, col) in enumerate(stages):
            if full:
                node = rgb_fg("●", _PAL["green"], bold=True)
                l_c, b_c, v_c = _PAL["white"], _PAL["green"], _PAL["green"]
            elif active:
                node = rgb_fg("◉", _PAL["cyan"], bold=True)
                l_c, b_c, v_c = _PAL["white"], col, _PAL["white"]
            else:
                node = rgb_fg("○", _PAL["dim"])
                l_c, b_c, v_c = _PAL["muted"], _PAL["b_slate"], _PAL["dim"]
            bar = make_bar(ratio, 8, b_c)
            lines.append(box_row(f"{node} {rgb_fg(f'{label:<12}', l_c)} {bar}  {rgb_fg(val, v_c, bold=active)}", width, bc))
            if idx < len(stages) - 1:
                pipe_c = _PAL["green"] if full else (_PAL["sky"] if active else _PAL["dim"])
                lines.append(box_row(rgb_fg("│", pipe_c), width, bc))

        lines.append(box_div(width, f"ACTIVIDAD {self.SPARK_WINDOW}s", bc, _PAL["cyan"]))
        spark_w = max(12, width - 13)
        spark, peak, avg, now_s = self._sparkline(now, spark_w)
        lines.append(box_row(f"{spark} {rgb_fg('pk', _PAL['dim'])} {rgb_fg(str(peak), _PAL['white'], bold=peak > 0)}", width, bc))
        total_res = c["successes"] + c["errors"]
        rate_str = f"{int(round((c['successes'] / total_res) * 100))}%" if total_res else "—"
        rate_c = _PAL["green"] if total_res and c["successes"] >= c["errors"] else (_PAL["coral"] if total_res else _PAL["dim"])
        lines.append(box_row(
            f"{rgb_fg('avg', _PAL['muted'])} {rgb_fg(f'{avg:.1f}', _PAL['cyan'])}{rgb_fg('/s', _PAL['dim'])}"
            f" · {rgb_fg('now', _PAL['muted'])} {rgb_fg(str(now_s), _PAL['green'] if now_s else _PAL['dim'], bold=now_s > 0)}{rgb_fg('/s', _PAL['dim'])}"
            f" · {rgb_fg('rate', _PAL['muted'])} {rgb_fg(rate_str, rate_c, bold=bool(total_res))}",
            width, bc,
        ))

        while len(lines) + 1 < target_height:
            lines.append(box_row("", width, bc))
        lines.append(box_bot(width, bc))
        return lines

    def _draw_consoles_card(self, width, consoles, now, max_rows):
        bc = _PAL["b_violet"]
        extra = rgb_fg(f"({len(consoles)})", _PAL["dim"])
        lines = [box_top(width, "CONSOLAS", bc, _PAL["violet"], extra=extra)]
        if not consoles:
            lines.append(box_row(rgb_fg("esperando conexión desde la PS5.", _PAL["dim"]), width, bc))
        else:
            sorted_c = sorted(consoles, key=lambda r: r.get("last", 0), reverse=True)
            for entry in sorted_c[: max(1, max_rows)]:
                ip_s = entry.get("ip", "-")
                probe_s = entry.get("probe") or "-"
                pid_s = entry.get("pid") or "-"
                last_ts = entry.get("last", now)
                delta = now - last_ts
                age_s = fmt_age(last_ts, now)
                status = str(entry.get("status", ""))
                rank = int(entry.get("rank", 0))
                low = status.lower()

                live_dot = rgb_fg("●", _PAL["green"], bold=True) if delta < 8 else (
                    rgb_fg("●", _PAL["yellow"]) if delta < 40 else rgb_fg("○", _PAL["dim"]))
                if any(k in low for k in ("ok", "ready", "pivot", "verdict", "home")):
                    st_fg, st_bg = _PAL["green"], _PAL["bg_green"]
                elif any(k in low for k in ("miss", "fail", "err")):
                    st_fg, st_bg = _PAL["coral"], _PAL["bg_red"]
                else:
                    st_fg, st_bg = _PAL["sky"], _PAL["bg_blue"]

                filled = max(0, min(9, rank))
                seg_bar = rgb_fg("━" * filled, st_fg) + rgb_fg("─" * (9 - filled), _PAL["dim"])
                probe_chip = rgb_pill(f" {probe_s} ", _PAL["muted"], _PAL["bg_slate"], bold=False)
                st_pill = rgb_pill(f" {status[:12]:<12} ", st_fg, st_bg)
                row = (
                    f"{live_dot} {rgb_fg(f'{ip_s:<15}', _PAL['white'], bold=True)} "
                    f"{probe_chip}  "
                    f"{rgb_fg('pid', _PAL['dim'])} {rgb_fg(f'{pid_s:<4}', _PAL['white'], bold=pid_s != '-')} "
                    f"{rgb_fg(f'{age_s:<4}', _PAL['dim'])} "
                    f"{seg_bar} {st_pill} {rgb_fg(f'{rank}/9', _PAL['muted'])}"
                    # ★ = verifyOk+rootFinal were both seen on this console.
                    + (rgb_fg(" ★", _PAL["green"], bold=True) if entry.get("dbg") else "")
                )
                lines.append(box_row(row, width, bc))
            if len(sorted_c) > max_rows:
                lines.append(box_row(rgb_fg(f"+{len(sorted_c) - max_rows} consola(s) más", _PAL["dim"]), width, bc))
        lines.append(box_bot(width, bc))
        return lines

    def _draw_events_card(self, width, c, max_rows):
        bc = _PAL["b_hi"]
        mode_str = "verbose" if self.verbose else "normal"
        extra = rgb_fg(f"· {mode_str} · {c['beacons']} beacons",
                       _PAL["yellow"] if self.verbose else _PAL["dim"])
        lines = [box_top(width, "EVENTOS EN VIVO", bc, _PAL["cyan"], extra=extra)]

        pool = self._lines if self.verbose else [ev for ev in self._lines if ev[1] != "HTTP"]
        visible = pool[-max(1, max_rows):]
        if not visible:
            lines.append(box_row(rgb_fg("(sin eventos todavía)", _PAL["dim"]), width, bc))
        else:
            for ts, tag, data, ev_ip in visible:
                fg, _bg = self._event_style(tag, data)
                accent = rgb_fg("┃", fg)
                stamp = rgb_fg(time.strftime("%H:%M:%S", time.localtime(ts)), _PAL["dim"])
                pill = self._tag_pill(tag, data)
                payload = self._fmt_payload(tag, data)
                who = rgb_fg(f" [{ev_ip}]", _PAL["dim"]) if ev_ip and self.verbose else ""
                lines.append(box_row(f"{accent} {stamp} {pill} {payload}{who}", width, bc))

        while len(lines) - 1 < max(1, max_rows):
            lines.append(box_row("", width, bc))
        lines.append(box_bot(width, bc))
        return lines

    def _draw_footer(self, cols, dropped):
        def kc(key, label, bg=_PAL["key_slate"]):
            return f"{rgb_pill(f' {key} ', _PAL['white'], bg)} {rgb_fg(label, _PAL['muted'])}"

        parts = [
            kc("Q", "Salir", _PAL["key_cyan"]),
            kc("V", "Verbose"),
            kc("P", "Pausa"),
            kc("I", "Guía PS5"),
            kc("?", "Ayuda", _PAL["key_vio"]),
        ]
        left = "  " + "  ".join(parts)
        if self.paused:
            left += "  " + rgb_pill(" PAUSA ", _PAL["yellow"], _PAL["bg_amber"])
        if self.verbose:
            left += "  " + rgb_pill(" VERBOSE ", _PAL["cyan"], _PAL["bg_cyan"])

        log_name = self.services.get("log_name") or "events.log"
        right = rgb_fg(f"logs/{log_name} · ring {dropped} drop ", _PAL["dim"])
        gap = cols - vis_len(left) - vis_len(right)
        if gap >= 2:
            return left + " " * gap + right
        return fit(left, cols)

    def _draw(self):
        cols, rows = term_size()
        now = time.time()
        snap = self.state.snapshot()
        c = snap["counters"]

        ip = self.services.get("ip", "127.0.0.1")
        ports = self.services.get("ports") or {"dns": 53, "https": 443}
        pd, ph = ports["dns"], ports["https"]
        uptime = fmt_age(self.state.started, now)

        for ts, tag, data, ev_ip in self.bus.drain(limit=200):
            self._lines.append((ts, tag, data, ev_ip))
            self._ev_times.append(ts)
        self._lines = self._lines[-400:]

        out = []
        out.extend(self._draw_header(cols, ip, pd, ph, uptime))

        hint_lines = self._draw_hints(cols)
        if hint_lines:
            out.extend(hint_lines)

        overlay_lines = []
        if self.show_info:
            overlay_lines.append(box_top(cols, "INSTRUCCIONES PS5 - PASO A PASO", _PAL["green"], _PAL["green"]))
            for line in (
                "1) Ajustes > Red > Configurar conexión > Personalizada > DNS manual",
                f"   DNS primario   : {ip}",
                f"   DNS secundario : {ip}   (si lo deja vacío, pon 0.0.0.0)",
                f"2) Ajustes > Guía del usuario > Manual de usuario  (o https://{ip}:{ph}/)",
                "3) Mantén la página abierta ~20-30 s; HEN aparece en Inicio",
                "4) cuando la terminal diga EXPLOIT OK, el bootstrapper viaja solo por TCP 9021",
                "5) instala los items desde el menú HEN cuando aparezca",
            ):
                overlay_lines.append(box_row(rgb_fg(line, _PAL["white"]), cols, _PAL["green"]))
            overlay_lines.append(box_bot(cols, _PAL["green"]))
        if self.show_help:
            overlay_lines.append(box_top(cols, "ATAJOS DE TECLADO", _PAL["yellow"], _PAL["yellow"]))
            for k, desc in (
                ("Q", "Salir limpiamente"),
                ("V", "Verbose (beacons y HTTP)"),
                ("P", "Pausa la pantalla"),
                ("I", "Guía paso a paso para la PS5"),
                ("?", "Esta ayuda"),
            ):
                overlay_lines.append(box_row(
                    f"{rgb_pill(f' {k} ', _PAL['white'], _PAL['key_slate'])}  {rgb_fg(desc, _PAL['muted'])}",
                    cols, _PAL["yellow"],
                ))
            overlay_lines.append(box_bot(cols, _PAL["yellow"]))

        used_h = len(out) + len(overlay_lines) + 2
        avail_h = max(12, rows - used_h)

        if cols >= 96:
            left_w = 38
            right_w = max(44, cols - left_w - 1)
            max_consoles = 3 if (avail_h >= 18 and len(snap["consoles"]) >= 3) else max(1, min(2, len(snap["consoles"])))
            consoles_card = self._draw_consoles_card(right_w, snap["consoles"], now, max_consoles)
            min_left_h = 20
            total_h = max(avail_h, min_left_h)
            ev_rows = max(4, total_h - len(consoles_card) - 2)
            events_card = self._draw_events_card(right_w, c, ev_rows)
            right_col = consoles_card + events_card
            left_col = self._draw_left_column(left_w, c, snap["dropped"], now, len(right_col))
            out.extend(hstack(left_col, right_col, left_w, gap=1))
        else:
            w = max(40, cols)
            out.extend(self._draw_left_column(w, c, snap["dropped"], now, 0))
            c_rows = min(3, max(1, len(snap["consoles"])))
            out.extend(self._draw_consoles_card(w, snap["consoles"], now, c_rows))
            ev_rows = max(4, rows - len(out) - len(overlay_lines) - 4)
            out.extend(self._draw_events_card(w, c, min(14, ev_rows)))

        if overlay_lines:
            out.extend(overlay_lines)

        out.append("")
        out.append(self._draw_footer(cols, snap["dropped"]))
        return "\n".join(out)

    def run(self, keys):
        enable_vt_mode()
        interval = 1.0 / self.FPS
        last_key_poll = 0.0
        last_tick = 0.0

        out = sys.stdout
        out.write(ANSI["alt_on"] + ANSI["hide"] + ANSI["clear"])
        out.flush()

        try:
            while not self._stop.is_set():
                loop_start = time.time()

                if loop_start - last_key_poll > 0.033:
                    last_key_poll = loop_start
                    key = keys.read()
                    if key:
                        self._on_key(key)

                sz = term_size()
                if sz != self._last_size:
                    self._last_size = sz
                    self._dirty = True

                if not self.paused and (loop_start - last_tick >= 0.25):
                    last_tick = loop_start
                    self._frame_idx += 1
                    self._dirty = True

                if not self.paused and (self._dirty or len(self.bus) > 0):
                    self._dirty = False
                    frame = self._draw()
                    out.write(ANSI["home"] + frame + "\x1b[J")
                    out.flush()

                elapsed = time.time() - loop_start
                time.sleep(max(0.0, interval - elapsed))
        finally:
            out.write(ANSI["reset"] + ANSI["show"] + ANSI["alt_off"] + "\n")
            out.flush()

    def _on_key(self, key):
        if key == "q":
            self.stop()
        elif key == "v":
            self.verbose = not self.verbose
            # Also flip the server's verbose so raw beacons / HTTP lines
            # actually appear (footer promises this).
            https = self.services.get("https")
            if https is not None:
                https.verbose = self.verbose
            self._dirty = True
        elif key == "p":
            self.paused = not self.paused
            self._dirty = True
        elif key == "?":
            self.show_help = not self.show_help
            self._dirty = True
        elif key == "i":
            self.show_info = not self.show_info
            self._dirty = True


# --------------------------------------------------------------------------- #
# TUI mode: server on a daemon thread, dashboard on the main thread
# --------------------------------------------------------------------------- #
def run_tui(httpd, dns_process, args, ip, port, dns_port, auto_send):
    global _BUS, _STATE

    bus = EventBus()
    state = State(bus)
    pusher = PushStatus() if auto_send else None
    httpd.state = state
    httpd.bus = bus
    httpd.pusher = pusher
    _BUS, _STATE = bus, state

    # Start DNS with bus capture when main() deferred it (TUI mode).
    if not args.no_dns and dns_process is None:
        dns_process = start_dns_capture(ip, dns_port, bus)
        if dns_process is None:
            state.hints.append(
                "DNS falló en el puerto %d (prueba sudo o --no-dns)" % dns_port
            )

    if args.no_dns:
        state.hints.append(
            f"DNS apagado (--no-dns): pon la IP {ip} como DNS manual en la PS5"
        )
    if not auto_send:
        state.hints.append(
            f"auto-send OFF: envía {args.bootstrapper} a la consola a mano (TCP 9021)"
        )

    say("HTTPS https://%s:%d/  DNS %s -> %s" % (
        ip, port, "manuals.playstation.net", ip))
    if auto_send:
        say("bootstrapper: %s (%d bytes, sha256 %s)" % (
            args.bootstrapper, len(httpd.bootstrapper),
            httpd.bootstrapper_sha[:16]))
    else:
        say("auto-send: OFF")

    services = {
        "ip": ip,
        "ports": {"dns": dns_port, "https": port},
        "dns": type("Svc", (), {"ready": True})() if dns_process is not None else None,
        "https": httpd,
        "probe": "probe757",
        "hen_mode": "push" if auto_send else "off",
        "upstream": "manual",
        "goal": "hen",
        "hen_pusher": pusher,
        "log_name": "padrino-%s.log" % datetime.now().strftime("%Y%m%d-%H%M%S"),
        "rebind_cb": None,
    }

    serve_thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.2},
        name="https-serve", daemon=True,
    )
    serve_thread.start()

    tui = Tui(state, bus, services)
    tui.verbose = bool(args.verbose)
    try:
        with KeyReader() as keys:
            tui.run(keys)
    except KeyboardInterrupt:
        pass
    finally:
        _BUS = _STATE = None
        try:
            httpd.shutdown()
        except Exception:  # noqa: BLE001
            pass
        httpd.server_close()
        if dns_process is not None:
            dns_process.terminate()
            try:
                dns_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                dns_process.kill()
        snap = state.snapshot()
        c = snap["counters"]
        print("===== Padrino HEN resumen =====")
        print("uptime    : %.1f s" % snap["uptime"])
        print("consolas  : %d   beacons : %d   páginas : %d" % (
            len(snap["consoles"]), c["beacons"], c["page_loads"]))
        print("éxitos    : %d   errores : %d   boots   : %d" % (
            c["successes"], c["errors"], c["attempts"]))
        print("HEN push  : %d   HEN OK  : %d   ★debug : %s" % (
            c["hen_pushed"], c["hen_confirmed"],
            "UNLOCKED" if c["verify_ok"] and c["root_final"] else "LOCKED"))
        print("=" * 31)
        print("DNS stopped" if dns_process is not None else "done")
    return 0


def main():
    # enable colour early so the banner renders correctly on Windows consoles
    if _COLOR:
        enable_vt_mode()
    parser = argparse.ArgumentParser(description="Padrino HEN — PS5 14.00 HEN server")
    parser.add_argument("--port", default=os.environ.get("PS5_HOST_PORT", "443"))
    parser.add_argument("--dns-port", default=os.environ.get("PS5_DNS_PORT", "53"))
    parser.add_argument("--ip", default=os.environ.get("PS5_IP", ""),
                        help="IP the console should use for manuals.playstation.net")
    parser.add_argument("--no-dns", action="store_true",
                        help="serve HTTPS only; configure DNS manually/elsewhere")
    parser.add_argument("--no-autosend", action="store_true",
                        help="do not send bootstrapper over TCP 9021")
    parser.add_argument("--bootstrapper", default=DEFAULT_BOOTSTRAPPER)
    parser.add_argument("--verbose", action="store_true",
                        help="log every beacon and HTTP request")
    parser.add_argument("--no-tui", action="store_true",
                        help="one line per event instead of the CyberDeck TUI "
                             "(CI / piping / old behaviour)")
    args = parser.parse_args()

    try:
        port = int(args.port)
        dns_port = int(args.dns_port)
    except ValueError:
        say("ERROR: invalid --port/--dns-port")
        return 1

    auto_send = not args.no_autosend
    if auto_send and not os.path.isfile(args.bootstrapper):
        say("ERROR: bootstrapper not found: %s" % args.bootstrapper)
        say("Pass --bootstrapper /path/to/bootstrapper.elf")
        return 1

    ip = args.ip or base_host.local_ip()
    if not ip:
        say("ERROR: cannot detect local IP, pass --ip <server-ip>")
        return 1

    if not base_host.ensure_cert():
        say("ERROR: failed to prepare TLS certificate")
        return 1

    use_tui = (
        not args.no_tui
        and (sys.stdout.isatty() or bool(os.environ.get("FORCE_COLOR")))
    )

    dns_process = None
    if not args.no_dns and not use_tui:
        # TUI mode starts DNS inside run_tui() with bus capture instead.
        dns_process = base_host.start_dns(ip, dns_port)
        if dns_process is None:
            say("ERROR: DNS failed on port %d (try sudo, or --no-dns)" % dns_port)
            return 1

    os.makedirs(base_host.DUMP_DIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)

    handler = functools.partial(EasyHandler, directory=ROOT)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certfile=base_host.CERT)
    try:
        httpd = EasyServer(("0.0.0.0", port), handler, args.bootstrapper,
                           auto_send=auto_send, verbose=args.verbose)
    except OSError as e:
        say("ERROR: cannot bind HTTPS port %d: %s (try sudo)" % (port, e))
        if dns_process is not None:
            dns_process.terminate()
        return 1

    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)

    def stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)

    if use_tui:
        try:
            return run_tui(httpd, dns_process, args, ip, port, dns_port, auto_send)
        except KeyboardInterrupt:
            return 130

    # ---- --no-tui: original one-line-per-event behaviour ------------------- #
    print("")
    banner(port, dns_port)
    say("HTTPS https://%s:%d/  DNS %s -> %s" % (
        ip, port, "manuals.playstation.net", ip))
    if auto_send:
        say("bootstrapper: %s (%d bytes, sha256 %s)" % (
            args.bootstrapper, len(httpd.bootstrapper),
            httpd.bootstrapper_sha[:16]))
    else:
        say("auto-send: OFF")
    print("")
    print(dim("ON THE PS5 (14.00):"))
    print(f"  {c_cyan('1.')} Settings > Network > Settings > Set Up Internet Connection")
    print(f"  {c_cyan('2.')} Select your network > Options > Advanced Settings")
    print(f"  {c_cyan('3.')} DNS Settings: Manual  |  Primary DNS: %s  |  Secondary: blank" % ip)
    print(f"  {c_cyan('4.')} Save, then open User's Guide from the Guide & Tips card.")
    print(f"  {c_cyan('5.')} Keep the page open ~20-30 s. HEN should appear on Home.")
    print(f"     {dim('If it misses, close and reopen User\'s Guide once.')}")
    print("")
    print(dim("Server log (Ctrl-C to stop):"))
    sys.stdout.flush()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        if dns_process is not None:
            dns_process.terminate()
            try:
                dns_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                dns_process.kill()
            say("DNS stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
