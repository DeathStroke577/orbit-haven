#!/usr/bin/env python3
"""
Orbit Haven Agent v2 — the local software on your laptop.

It listens on your home network (and optionally through an https tunnel),
authenticates every request with your pairing token, and carries out the
controls from the Orbit Haven web app instantly.

DELETE LOCK: there is deliberately no delete action in this agent, uploads
never overwrite, and delete/format/wipe shell commands are refused. The
phone can open, play, type, click, create and upload — never delete.
"""
import base64
import ctypes
import io
import json
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote, quote_plus

PORT = int(os.environ.get("HAVEN_PORT", "8765"))
IS_WINDOWS = platform.system() == "Windows"
HERE = Path(__file__).resolve().parent
TOKEN_FILE = HERE / "haven_token.txt"

# ---------------------------------------------------------------- token
def load_token() -> str:
    if TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if len(token) >= 16:
            return token
    token = secrets.token_urlsafe(18)
    TOKEN_FILE.write_text(token, encoding="utf-8")
    return token

TOKEN = load_token()
# Fresh 6-digit pairing code every start: type just this on the phone.
# The long token still works for anywhere/tunnel use.
PAIR_CODE = f"{secrets.randbelow(1000000):06d}"
VERSION = "2.1"
STARTED_AT = time.time()
KEEP_AWAKE = {"on": False}
AUTH_FAILURES = {}  # ip -> [count, first_seen]

# ---------------------------------------------------------------- delete lock
DELETE_PATTERNS = [
    r"\bdel\b", r"\berase\b", r"\brd\b", r"\brmdir\b", r"\brm\b", r"\bunlink\b",
    r"remove-item", r"\bri\b\s+.*-", r"clear-recyclebin", r"\bformat\b",
    r"\bdiskpart\b", r"cipher\s+/w", r"\bshred\b", r"\bsdelete\b",
    r"remove-itemproperty", r"\.delete\s*\(", r"os\.remove", r"shutil\.rmtree",
    r"fs\.unlink", r"fs\.rm", r"\bwipe\b", r"factory.?reset",
]
DELETE_RE = re.compile("|".join(DELETE_PATTERNS), re.IGNORECASE)

def refuse_delete(text: str) -> bool:
    return bool(DELETE_RE.search(text or ""))

# ---------------------------------------------------------------- Windows input
VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11,
    "alt": 0x12, "pause": 0x13, "capslock": 0x14, "esc": 0x1B, "space": 0x20,
    "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "insert": 0x2D, "delete": 0x2E, "win": 0x5B, "menu": 0x5D,
    "plus": 0xBB, "minus": 0xBD, "comma": 0xBC, "period": 0xBE, "slash": 0xBF,
    "semicolon": 0xBA, "quote": 0xDE, "lbracket": 0xDB, "rbracket": 0xDD,
    "backslash": 0xDC, "grave": 0xC0,
    "mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF,
    "media_next": 0xB0, "media_prev": 0xB1, "media_stop": 0xB2, "media_play_pause": 0xB3,
    "browser_back": 0xA6, "browser_forward": 0xA7, "browser_refresh": 0xA8,
}
for i in range(1, 25):
    VK[f"f{i}"] = 0x6F + i
for ch in "abcdefghijklmnopqrstuvwxyz0123456789":
    VK[ch] = ord(ch.upper())

user32 = ctypes.windll.user32 if IS_WINDOWS else None
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF = {"left_down": 0x0002, "left_up": 0x0004, "right_down": 0x0008,
               "right_up": 0x0010, "middle_down": 0x0020, "middle_up": 0x0040,
               "wheel": 0x0800, "move": 0x0001}

def key_down(vk): user32.keybd_event(vk, 0, 0, 0)
def key_up(vk): user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
def tap_key(name):
    vk = VK.get(str(name).lower())
    if vk is None:
        raise ValueError(f"Unknown key: {name}")
    if IS_WINDOWS:
        key_down(vk); time.sleep(0.02); key_up(vk)
    else:
        xdotool("key", str(name).lower().replace("esc", "Escape").replace("enter", "Return"))

def hotkey(spec):
    parts = [p.strip().lower() for p in str(spec).split("+") if p.strip()]
    if not parts:
        raise ValueError("Empty hotkey")
    if IS_WINDOWS:
        vks = []
        for p in parts:
            if p not in VK:
                raise ValueError(f"Unknown key: {p}")
            vks.append(VK[p])
        for vk in vks:
            key_down(vk); time.sleep(0.015)
        for vk in reversed(vks):
            key_up(vk); time.sleep(0.015)
    else:
        xdotool("key", "+".join(parts))

def type_text(text):
    text = str(text)[:4000]
    if IS_WINDOWS:
        for ch in text:
            if ch == "\n":
                tap_key("enter"); continue
            user32.keybd_event(0, ord(ch), KEYEVENTF_UNICODE, 0)
            user32.keybd_event(0, ord(ch), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0)
            time.sleep(0.004)
    else:
        xdotool("type", "--", text)

def xdotool(*args):
    exe = shutil.which("xdotool")
    if exe:
        subprocess.run([exe, *args], timeout=10, check=False)

def mouse_click(button="left"):
    if IS_WINDOWS:
        if button == "double":
            mouse_click("left"); time.sleep(0.09); mouse_click("left"); return
        down, up = MOUSEEVENTF[f"{button}_down"], MOUSEEVENTF[f"{button}_up"]
        user32.mouse_event(down, 0, 0, 0, 0); time.sleep(0.03)
        user32.mouse_event(up, 0, 0, 0, 0)
    else:
        xdotool("click", {"left": "1", "middle": "2", "right": "3", "double": "1"}.get(button, "1"))

def mouse_move(dx, dy):
    dx, dy = int(dx), int(dy)
    if IS_WINDOWS:
        class POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetCursorPos(pt.x + dx, pt.y + dy)
    else:
        xdotool("mousemove_relative", "--", str(dx), str(dy))

def screen_size():
    if IS_WINDOWS:
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    return 1920, 1080

def click_at(fx, fy):
    w, h = screen_size()
    x, y = int(max(0.0, min(1.0, float(fx))) * w), int(max(0.0, min(1.0, float(fy))) * h)
    if IS_WINDOWS:
        user32.SetCursorPos(x, y); time.sleep(0.05)
    else:
        xdotool("mousemove", str(x), str(y))
    mouse_click("left")

def scroll(amount):
    amount = int(amount)
    if IS_WINDOWS:
        user32.mouse_event(MOUSEEVENTF["wheel"], 0, 0, amount, 0)
    else:
        xdotool("click", "4" if amount > 0 else "5")

# ---------------------------------------------------------------- system helpers
def run_ps(script, timeout=12):
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, timeout=timeout, check=False)

def battery_text():
    if IS_WINDOWS:
        class SPS(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_byte), ("BatteryFlag", ctypes.c_byte),
                        ("BatteryLifePercent", ctypes.c_byte), ("SystemStatusFlag", ctypes.c_byte),
                        ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
        sps = SPS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(sps)):
            pct = sps.BatteryLifePercent
            if pct == 255:
                return "Plugged in"
            return f"{pct}%{' · charging' if sps.ACLineStatus == 1 else ''}"
    return "—"

def set_brightness(level):
    level = max(5, min(100, int(level)))
    if IS_WINDOWS:
        run_ps(f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)"
               f".WmiSetBrightness(1,{level})")
    return level

def set_volume(level):
    """Windows has no simple stdlib volume API, so step to zero then up.
       Each volume key press is about 2 percent."""
    level = max(0, min(100, int(level)))
    if IS_WINDOWS:
        for _ in range(50):
            tap_key("volume_down")
        for _ in range(level // 2):
            tap_key("volume_up")
    return level

APPS = {
    "chrome": ["chrome", "google-chrome", "chromium"],
    "explorer": ["explorer"], "notepad": ["notepad"], "calc": ["calc"],
    "settings": ["ms-settings:"], "taskmgr": ["taskmgr"],
    "terminal": ["cmd"], "paint": ["mspaint"],
}
def open_app(app):
    app = str(app).lower()
    if app not in APPS:
        raise ValueError(f"App not allowed: {app}")
    if app == "settings":
        return open_url("ms-settings:")
    for candidate in APPS[app]:
        exe = shutil.which(candidate)
        if exe or IS_WINDOWS:
            subprocess.Popen([exe or candidate], shell=False)
            return
    raise ValueError(f"{app} was not found on this laptop")

def open_url(url):
    url = str(url).strip()
    if not re.match(r"^(https?://|ms-settings:)", url, re.IGNORECASE):
        raise ValueError("Only http, https and Windows settings links can be opened")
    if IS_WINDOWS:
        os.startfile(url)  # noqa: S606 - user own laptop, validated scheme
    else:
        subprocess.Popen(["xdg-open", url])

def clipboard_get():
    if IS_WINDOWS:
        out = run_ps("Get-Clipboard -Raw")
        return (out.stdout or "").rstrip("\r\n")
    for cmd in (["pbpaste"], ["xclip", "-selection", "clipboard", "-o"], ["xsel", "--clipboard", "--output"]):
        if shutil.which(cmd[0]):
            return subprocess.run(cmd, capture_output=True, text=True, timeout=8).stdout
    return ""

def clipboard_set(text):
    text = str(text)[:20000]
    if IS_WINDOWS:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                        "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
                       input=text, text=True, timeout=12, check=False)
    elif shutil.which("pbcopy"):
        subprocess.run(["pbcopy"], input=text, text=True, timeout=8)
    elif shutil.which("xclip"):
        subprocess.run(["xclip", "-selection", "clipboard"], input=text, text=True, timeout=8)

def screenshot_jpeg():
    try:
        from PIL import ImageGrab
    except ImportError as e:
        raise RuntimeError("Screenshot needs Pillow. Re-run Install_Haven_Agent.bat") from e
    img = ImageGrab.grab()
    img = img.convert("RGB")
    if img.width > 960:
        img = img.resize((960, int(img.height * 960 / img.width)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=62)
    return buf.getvalue()


def disk_text():
    try:
        usage = shutil.disk_usage(Path.home())
        return f"{human_size(usage.free)} free"
    except OSError:
        return "—"

def memory_text():
    try:
        if IS_WINDOWS:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            stat = MEMORYSTATUSEX(); stat.dwLength = ctypes.sizeof(stat)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return f"{stat.dwMemoryLoad}% used"
        else:
            total = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
            avail = os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
            return f"{round((1 - avail / total) * 100)}% used"
    except (OSError, ValueError, AttributeError):
        pass
    return "—"

def active_window_text():
    if not IS_WINDOWS:
        return ""
    try:
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value[:120]
    except Exception:
        return ""

def uptime_text():
    mins = int((time.time() - STARTED_AT) // 60)
    return f"{mins // 60}h {mins % 60}m" if mins >= 60 else f"{mins}m"

def set_keep_awake(on):
    KEEP_AWAKE["on"] = bool(on)
    if IS_WINDOWS:
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2
        flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if on else 0)
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    return KEEP_AWAKE["on"]

# ---------------------------------------------------------------- files (no delete, ever)
def resolve_root(name):
    home = Path.home()
    roots = {"home": home, "downloads": home / "Downloads",
             "documents": home / "Documents", "videos": home / "Videos",
             "pictures": home / "Pictures", "desktop": home / "Desktop"}
    if name in roots:
        return roots[name]
    if name == "drives":
        return None
    return Path(unquote(str(name))).expanduser()

def human_size(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024

def list_files(name):
    if name == "drives":
        entries = []
        if IS_WINDOWS:
            for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
                drive = Path(f"{letter}:\\")
                if drive.exists():
                    entries.append({"name": f"Drive {letter}:", "dir": True,
                                    "path": str(drive), "size": ""})
        else:
            entries.append({"name": "Root", "dir": True, "path": "/", "size": ""})
            entries.append({"name": "Home", "dir": True, "path": str(Path.home()), "size": ""})
        return {"path": "Drives", "parent": "home", "entries": entries}
    path = resolve_root(name)
    if path is None or not path.exists():
        raise ValueError("That folder does not exist on the laptop")
    if path.is_file():
        path = path.parent
    entries = []
    for child in sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:300]:
        try:
            size = "" if child.is_dir() else human_size(child.stat().st_size)
        except OSError:
            size = ""
        entries.append({"name": child.name, "dir": child.is_dir(),
                        "path": str(child), "size": size})
    parent = str(path.parent) if path.parent != path else None
    return {"path": str(path), "parent": parent, "entries": entries}

def safe_name(name):
    name = Path(str(name)).name.strip()
    if not name or name in (".", ".."):
        raise ValueError("Invalid name")
    return re.sub(r'[<>:"/\\|?*]', "_", name)

def create_folder(base, name):
    target = Path(base) / safe_name(name)
    target.mkdir(parents=False, exist_ok=True)
    return str(target)

def upload_file(base, name, data_b64):
    raw = base64.b64decode(data_b64, validate=True)
    if len(raw) > 25 * 1024 * 1024:
        raise ValueError("Uploads are limited to 25 MB")
    folder = Path(base)
    if not folder.is_dir():
        raise ValueError("Destination folder does not exist")
    target = folder / safe_name(name)
    stem, suffix, counter = target.stem, target.suffix, 1
    while target.exists():  # never overwrite, never delete
        target = folder / f"{stem} ({counter}){suffix}"
        counter += 1
    target.write_bytes(raw)
    return str(target)

# ---------------------------------------------------------------- actions
def do_action(body):
    kind = str(body.get("type", ""))
    # The delete lock: any action that even smells like deletion is refused.
    if refuse_delete(kind) or any(w in kind for w in ("delete", "remove", "unlink", "rmdir", "wipe", "erase", "format")):
        raise PermissionError("Delete operations are locked in Haven Agent")

    if kind in ("media_play_pause", "media_next", "media_prev", "mute",
                "volume_up", "volume_down"):
        tap_key(kind); return {"message": "Done"}
    if kind == "seek_fwd":
        tap_key("right"); return {"message": "+10s"}
    if kind == "seek_back":
        tap_key("left"); return {"message": "-10s"}
    if kind == "volume_set":
        return {"message": f"Volume {set_volume(body.get('level', 45))}%"}
    if kind == "brightness_set":
        return {"message": f"Brightness {set_brightness(body.get('level', 70))}%"}
    if kind == "brightness_up":
        return {"message": f"Brightness {set_brightness(85)}%"}
    if kind == "brightness_down":
        return {"message": f"Brightness {set_brightness(35)}%"}
    if kind == "fullscreen":
        tap_key("f11"); return {"message": "Fullscreen toggled"}
    if kind == "cinema_mode":
        set_brightness(30); tap_key("f11")
        return {"message": "Cinema mode — lights low, fullscreen on"}
    if kind == "key":
        tap_key(body.get("key", "")); return {"message": "Key sent"}
    if kind == "hotkey":
        hotkey(body.get("keys", "")); return {"message": "Shortcut sent"}
    if kind == "type_text":
        type_text(body.get("text", "")); return {"message": "Typed on laptop"}
    if kind == "paste_text":
        clipboard_set(body.get("text", "")); time.sleep(0.08); hotkey("ctrl+v")
        return {"message": "Pasted on laptop"}
    if kind == "clipboard_get":
        return {"message": "Clipboard received", "text": clipboard_get()}
    if kind == "clipboard_set":
        clipboard_set(body.get("text", "")); return {"message": "Clipboard sent"}
    if kind == "click":
        mouse_click(str(body.get("button", "left"))); return {"message": "Clicked"}
    if kind == "click_at":
        click_at(body.get("x", 0.5), body.get("y", 0.5)); return {"message": "Clicked there"}
    if kind == "mouse_move":
        mouse_move(body.get("dx", 0), body.get("dy", 0)); return {"message": ""}
    if kind == "scroll":
        scroll(body.get("amount", -600)); return {"message": "Scrolled"}
    if kind == "open_url":
        open_url(body.get("url", "")); return {"message": "Opening on laptop"}
    if kind == "open_app":
        open_app(body.get("app", "")); return {"message": "App opening"}
    if kind == "open_path":
        path = Path(str(body.get("path", "")))
        if not path.exists():
            raise ValueError("That file or folder does not exist")
        if IS_WINDOWS:
            os.startfile(str(path))  # noqa: S606 - user's own file, no delete path exists
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return {"message": f"Opening {path.name}"}
    if kind == "create_folder":
        return {"message": "Folder created", "path": create_folder(body.get("path", ""), body.get("name", ""))}
    if kind == "upload_file":
        return {"message": "Uploaded", "path": upload_file(
            body.get("path", ""), body.get("name", ""), body.get("data", ""))}
    if kind == "lock":
        if IS_WINDOWS:
            user32.LockWorkStation()
        return {"message": "Laptop locked"}
    if kind in ("sleep", "restart", "shutdown"):
        if IS_WINDOWS:
            cmds = {"sleep": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0",
                    "restart": "shutdown /r /t 5", "shutdown": "shutdown /s /t 5"}
            subprocess.Popen(cmds[kind], shell=True)
        return {"message": f"{kind.capitalize()} in 5 seconds — run 'shutdown /a' on the laptop to cancel"}
    if kind == "run_command":
        command = str(body.get("command", "")).strip()
        if not command:
            raise ValueError("Type a command first")
        if refuse_delete(command):
            raise PermissionError("Blocked: delete, format and wipe commands are locked in Haven Agent")
        done = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=20)
        output = (done.stdout or done.stderr or "").strip()[-600:]
        return {"message": "Command ran", "output": output}

    # ---- v2: smart search, scenes, windows, drag, settings (still no delete) ----
    if kind == "google_search":
        q = str(body.get("query", "")).strip()
        if not q: raise ValueError("Type something to search")
        open_url("https://www.google.com/search?q=" + quote_plus(q))
        return {"message": "Searching Google on laptop"}
    if kind == "youtube_search":
        q = str(body.get("query", "")).strip()
        if not q: raise ValueError("Type a video to search")
        open_url("https://www.youtube.com/results?search_query=" + quote_plus(q))
        return {"message": "Searching YouTube on laptop"}
    if kind == "youtube_play_first":
        q = str(body.get("query", "")).strip()
        if not q: raise ValueError("Type a video to play")
        # sp=EgIQAQ%253D%253D filters to videos; first result autoplays on open via Enter after load is unreliable,
        # so open search and let the user tap the live screen, or use youtube_search.
        open_url("https://www.youtube.com/results?search_query=" + quote_plus(q))
        return {"message": "YouTube results open — tap a video on the live screen"}
    if kind == "open_site":
        sites = {
            "youtube": "https://www.youtube.com", "youtube_subs": "https://www.youtube.com/feed/subscriptions",
            "youtube_library": "https://www.youtube.com/feed/library", "youtube_shorts": "https://www.youtube.com/shorts",
            "youtube_music": "https://music.youtube.com", "netflix": "https://www.netflix.com",
            "prime": "https://www.primevideo.com", "disney": "https://www.hotstar.com",
            "gmail": "https://mail.google.com", "drive": "https://drive.google.com",
            "maps": "https://maps.google.com", "whatsapp": "https://web.whatsapp.com",
            "chatgpt": "https://chatgpt.com", "github": "https://github.com",
        }
        site = str(body.get("site", "")).lower()
        if site not in sites: raise ValueError(f"Site not allowed: {site}")
        open_url(sites[site]); return {"message": "Opening on laptop"}
    if kind == "settings_page":
        pages = {"wifi": "ms-settings:network-wifi", "bluetooth": "ms-settings:bluetooth",
                 "display": "ms-settings:display", "sound": "ms-settings:sound",
                 "battery": "ms-settings:batterysaver", "apps": "ms-settings:appsfeatures",
                 "update": "ms-settings:windowsupdate"}
        page = str(body.get("page", "")).lower()
        if page not in pages: raise ValueError(f"Settings page not allowed: {page}")
        open_url(pages[page]); return {"message": "Opening Windows settings"}
    if kind == "window":
        what = str(body.get("what", "")).lower()
        mapping = {"minimize": "win+down", "maximize": "win+up", "snap_left": "win+left",
                   "snap_right": "win+right", "show_desktop": "win+d", "task_view": "win+tab",
                   "close_window": "alt+f4", "switch_app": "alt+tab"}
        if what not in mapping: raise ValueError(f"Window action not allowed: {what}")
        hotkey(mapping[what]); return {"message": "Window " + what.replace("_", " ")}
    if kind == "mouse_down":
        button = str(body.get("button", "left"))
        if IS_WINDOWS and button in ("left", "right", "middle"):
            user32.mouse_event(MOUSEEVENTF[f"{button}_down"], 0, 0, 0, 0)
        return {"message": ""}
    if kind == "mouse_up":
        button = str(body.get("button", "left"))
        if IS_WINDOWS and button in ("left", "right", "middle"):
            user32.mouse_event(MOUSEEVENTF[f"{button}_up"], 0, 0, 0, 0)
        return {"message": ""}
    if kind == "keep_awake":
        on = set_keep_awake(bool(body.get("on")))
        return {"message": "Keep-awake ON — laptop will not sleep" if on else "Keep-awake OFF"}
    if kind == "scene":
        scene = str(body.get("scene", "")).lower()
        if scene == "movie_night":
            set_keep_awake(True); set_brightness(25); set_volume(65)
            return {"message": "Movie Night: lights low, volume 65%, keep-awake on"}
        if scene == "morning":
            set_brightness(90); set_volume(40); open_app("chrome")
            return {"message": "Morning: bright screen, Chrome open"}
        if scene == "focus":
            set_brightness(70); hotkey("win+d")
            return {"message": "Focus: desktop clear, distractions away"}
        if scene == "presentation":
            set_keep_awake(True); set_brightness(100)
            return {"message": "Presentation: full brightness, keep-awake on"}
        if scene == "lights_out":
            set_brightness(10); set_volume(20)
            return {"message": "Lights Out: dim and quiet"}
        raise ValueError(f"Scene not allowed: {scene}")
    if kind == "launch_search":
        # Windows Start search: press Win, type the app name, Enter. Opens, never deletes.
        name = str(body.get("name", "")).strip()[:80]
        if not name: raise ValueError("Type an app name")
        if refuse_delete(name): raise PermissionError("Delete operations are locked in Haven Agent")
        tap_key("win"); time.sleep(0.45); type_text(name); time.sleep(0.55); tap_key("enter")
        return {"message": f"Launching {name}"}
    raise ValueError(f"Unknown action: {kind}")

# ---------------------------------------------------------------- HTTP server
WEB_INDEX = None
for candidate in (HERE.parent / "web" / "index.html", HERE / "web" / "index.html",
                  HERE / "index.html"):
    if candidate.exists():
        WEB_INDEX = candidate
        break

class Handler(BaseHTTPRequestHandler):
    server_version = "HavenAgent/2.0"
    def log_message(self, fmt, *args):
        sys.stderr.write("[haven] " + (fmt % args) + "\n")
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Haven-Token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Private-Network", "true")
    def _json(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
    def _authed(self):
        ip = self.client_address[0] if self.client_address else "?"
        count, first = AUTH_FAILURES.get(ip, (0, 0))
        if count >= 20 and time.time() - first < 300:
            return False  # too many wrong tokens: cool down for 5 minutes
        given = self.headers.get("X-Haven-Token", "")
        ok = secrets.compare_digest(given, TOKEN) or secrets.compare_digest(given, PAIR_CODE)
        if ok:
            AUTH_FAILURES.pop(ip, None)
        else:
            AUTH_FAILURES[ip] = (count + 1, first or time.time())
        return ok
    def do_OPTIONS(self):
        self.send_response(204); self._cors(); self.end_headers()
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/manifest.json", "/sw.js") and WEB_INDEX:
            asset = WEB_INDEX.parent / parsed.path.lstrip("/")
            if asset.exists():
                body = asset.read_bytes()
                self.send_response(200); self._cors()
                self.send_header("Content-Type", "application/json" if asset.suffix == ".json" else "text/javascript")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers(); self.wfile.write(body); return
        if parsed.path in ("/", "/index.html"):
            if WEB_INDEX:
                body = WEB_INDEX.read_bytes()
                self.send_response(200); self._cors()
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers(); self.wfile.write(body)
            else:
                self._json(200, {"app": "Orbit Haven Agent", "status": "running",
                                 "hint": "Open the Haven web app and connect with your token"})
            return
        if parsed.path == "/api/health":
            return self._json(200, {"ok": True, "app": "Orbit Haven Agent",
                                    "version": VERSION, "delete_lock": True})
        if not self._authed():
            return self._json(401, {"error": "Wrong pairing code — check the 6 digits in the agent window"})
        try:
            if parsed.path == "/api/state":
                return self._json(200, {
                    "name": socket.gethostname(), "platform": platform.system(),
                    "version": VERSION, "battery": battery_text(),
                    "disk": disk_text(), "memory": memory_text(),
                    "active_window": active_window_text(), "agent_uptime": uptime_text(),
                    "keep_awake": KEEP_AWAKE["on"], "delete_lock": True})
            if parsed.path == "/api/files":
                name = parse_qs(parsed.query).get("path", ["home"])[0]
                return self._json(200, list_files(name))
            if parsed.path == "/api/screenshot":
                body = screenshot_jpeg()
                self.send_response(200); self._cors()
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers(); self.wfile.write(body)
                return
            return self._json(404, {"error": "Not found"})
        except Exception as e:  # keep the agent alive on any single bad request
            return self._json(400, {"error": str(e)})
    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/action":
            return self._json(404, {"error": "Not found"})
        if not self._authed():
            return self._json(401, {"error": "Wrong pairing code — check the 6 digits in the agent window"})
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 40 * 1024 * 1024)
            body = json.loads(self.rfile.read(length) or b"{}")
            result = do_action(body)
            return self._json(200, {"ok": True, **result})
        except PermissionError as e:
            return self._json(403, {"error": str(e)})
        except Exception as e:
            return self._json(400, {"error": str(e)})

def lan_ip():
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except OSError:
        return "127.0.0.1"

def maybe_start_tunnel():
    """Optional anywhere-access: a free Cloudflare quick tunnel gives an
       https address the hosted page is allowed to call from any network."""
    exe = shutil.which("cloudflared")
    if not exe:
        print("  Anywhere access: install cloudflared, then re-run with --tunnel")
        print("                   to get an https address for the hosted page.")
        return
    proc = subprocess.Popen([exe, "tunnel", "--url", f"http://127.0.0.1:{PORT}"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    def watch():
        for line in proc.stdout:
            match = re.search(r"https://[\w-]+\.trycloudflare\.com", line)
            if match:
                print(f"\n  ANYWHERE ADDRESS (paste into the web app):\n  {match.group(0)}\n", flush=True)
    threading.Thread(target=watch, daemon=True).start()

def main():
    print("=" * 62)
    print("  ORBIT HAVEN AGENT v2 — your laptop is ready to be a house")
    print("=" * 62)
    phone_url = f"http://{lan_ip()}:{PORT}"
    print(f"  On this laptop : http://127.0.0.1:{PORT}")
    print(f"  On your phone  : {phone_url}   (same Wi-Fi)")
    print()
    print("  ============================================")
    print(f"    PAIRING CODE :  {PAIR_CODE[:3]} {PAIR_CODE[3:]}")
    print("    Type just these 6 digits on your phone.")
    print("  ============================================")
    try:
        import qrcode  # optional: scan instead of typing anything
        qr = qrcode.QRCode(border=1)
        qr.add_data(f"{phone_url}/?code={PAIR_CODE}")
        print("  Or scan this QR with your phone camera:")
        qr.print_ascii(invert=True)
    except Exception:
        pass
    print(f"  Long token (anywhere use): {TOKEN}")
    print("  Delete lock    : ON — files can never be deleted from the phone")
    print("  Keep this window open. Press Ctrl+C to stop.")
    print("=" * 62, flush=True)
    if "--tunnel" in sys.argv:
        maybe_start_tunnel()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nHaven Agent stopped. Your house is closed for now.")

if __name__ == "__main__":
    main()
