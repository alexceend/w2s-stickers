"""Does this computer have what w2s-stickers needs? Signal Desktop, Firefox and the W2S add-on.

Only looks at files (never starts or touches Signal/Firefox). Used by the app's "Requisitos" panel.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ADDON_ID = "w2s-stickers@alexceend.github.io"
URL_SIGNAL = "https://signal.org/download/"
URL_FIREFOX = "https://www.mozilla.org/firefox/new/"
URL_RELEASES = "https://github.com/alexceend/w2s-stickers/releases/latest"


def find_firefox():
    """Command (list) that starts Firefox, or None."""
    w = shutil.which("firefox")
    if w:
        return [w]
    cands = []
    if sys.platform == "win32":
        for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            if os.environ.get(env):
                cands.append(Path(os.environ[env]) / "Mozilla Firefox" / "firefox.exe")
    elif sys.platform == "darwin":
        cands.append(Path("/Applications/Firefox.app/Contents/MacOS/firefox"))
    for c in cands:
        if c.is_file():
            return [str(c)]
    home = Path.home()
    for base in (Path("/var/lib/flatpak/app"), home / ".local/share/flatpak/app"):
        if (base / "org.mozilla.firefox").is_dir() and shutil.which("flatpak"):
            return ["flatpak", "run", "org.mozilla.firefox"]
    return None


def find_chromium():
    """A Chrome-family browser (Chrome, Chromium, Edge, Brave), or None."""
    for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave", "brave-browser",
              "microsoft-edge", "microsoft-edge-stable"):
        w = shutil.which(n)
        if w:
            return w
    cands = []
    if sys.platform == "win32":
        for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            b = os.environ.get(env)
            if b:
                cands += [Path(b) / "Google/Chrome/Application/chrome.exe", Path(b) / "Microsoft/Edge/Application/msedge.exe",
                          Path(b) / "BraveSoftware/Brave-Browser/Application/brave.exe"]
    elif sys.platform == "darwin":
        cands += [Path("/Applications/Google Chrome.app"), Path("/Applications/Microsoft Edge.app"),
                  Path("/Applications/Brave Browser.app")]
    for c in cands:
        if c.exists():
            return str(c)
    return None


def _profile_bases():
    home = Path.home()
    if sys.platform == "win32":
        return [Path(os.environ.get("APPDATA", str(home))) / "Mozilla" / "Firefox" / "Profiles"]
    if sys.platform == "darwin":
        return [home / "Library" / "Application Support" / "Firefox" / "Profiles"]
    xdg = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    return [xdg / "mozilla" / "firefox", home / ".mozilla" / "firefox", home / "snap" / "firefox" / "common" / ".mozilla" / "firefox",
            home / ".var" / "app" / "org.mozilla.firefox" / ".mozilla" / "firefox"]


def firefox_has_profile(bases=None):
    return any(b.is_dir() for b in (bases or _profile_bases()))


def addon_installed(bases=None):
    """True if the W2S add-on is installed and enabled in any Firefox profile (reads each profile's extensions.json)."""
    for base in (bases or _profile_bases()):
        if not base.is_dir():
            continue
        for f in base.glob("*/extensions.json"):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for a in data.get("addons", []) if isinstance(data, dict) else []:
                if isinstance(a, dict) and a.get("id") == ADDON_ID and a.get("active") and not a.get("userDisabled"):
                    return True
    return False


def find_xpi(dirs=None):
    """The add-on file shipped next to the app (release zip), or None."""
    if dirs is None:
        here = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
        dirs = [here, here.parent, here.parent.parent]
    for d in dirs:
        for f in sorted(Path(d).glob("*.xpi")):
            if f.is_file():
                return str(f)
    return None


def install_addon(xpi, firefox_cmd):
    """Ask Firefox to open the .xpi (it shows its own 'Add' prompt). Starts Firefox if needed; never kills it."""
    subprocess.Popen(firefox_cmd + [xpi], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0)


def check_all(signal_finder=None):
    """-> dict of booleans: signal, firefox, addon, xpi (path or None)."""
    if signal_finder is None:
        import signal_import
        signal_finder = signal_import.find_signal
    ff = find_firefox()
    return {"signal": bool(signal_finder()), "firefox": bool(ff or firefox_has_profile()), "chromium": bool(find_chromium()),
            "firefox_cmd": ff, "addon": addon_installed(), "xpi": find_xpi()}
