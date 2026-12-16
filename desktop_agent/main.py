"""Entry point for Printer of A's Windows Print Shop Agent (Tray + Native App Window)."""

import os
import sys
import time
import shutil
import socket
import argparse
import json
import threading
import subprocess
import urllib.request
import webbrowser

# Ensure workspace root is on sys.path when invoked directly or bundled
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from PIL import Image, ImageDraw
from desktop_agent import __version__ as AGENT_VERSION
from desktop_agent.local_store import LocalStore
from desktop_agent.agent_core import PrintAgentController
from desktop_agent.local_ui import create_ui_server


def _is_port_open(host, port):
    try:
        with socket.create_connection((host, port), timeout=0.6):
            return True
    except OSError:
        return False


def _running_agent_version(host, port):
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/version", timeout=0.8) as r:
            return str(json.loads(r.read().decode("utf-8")).get("version") or "")
    except Exception:
        return None


def _terminate_stale_agent(host, port):
    try:
        req = urllib.request.Request(f"http://{host}:{port}/api/shutdown", data=b"{}", method="POST")
        urllib.request.urlopen(req, timeout=0.8)
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", "PrinterOfAs-Agent.exe", "/FI", f"PID ne {os.getpid()}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
        except Exception:
            pass
    for _ in range(30):
        if not _is_port_open(host, port):
            return True
        time.sleep(0.1)
    return not _is_port_open(host, port)


def open_desktop_window(url):
    """Opens the Operator Console in a standalone Edge/Chrome --app window if available."""
    candidates = []
    if sys.platform == "win32":
        for pf in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""), os.environ.get("LOCALAPPDATA", "")):
            if pf:
                candidates.append(os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"))
                candidates.append(os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"))
    elif sys.platform == "darwin":
        candidates.append("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        candidates.append("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")
    else:
        for b in ("google-chrome", "chromium", "microsoft-edge"):
            found = shutil.which(b)
            if found:
                candidates.append(found)

    for exe in candidates:
        if exe and os.path.exists(exe):
            try:
                subprocess.Popen([exe, f"--app={url}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except Exception:
                pass
    webbrowser.open(url)


def _make_tray_icon():
    img = Image.new("RGBA", (64, 64), (16, 185, 129, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([14, 10, 50, 22], fill=(255, 255, 255, 255))
    draw.rectangle([8, 22, 56, 44], fill=(17, 24, 39, 255))
    draw.rectangle([16, 38, 48, 54], fill=(255, 255, 255, 255))
    return img


def main():
    parser = argparse.ArgumentParser(description="Printer of A's — Windows Shop Print Agent")
    parser.add_argument("--port", type=int, default=8765, help="Local UI HTTP port")
    parser.add_argument("--no-browser", action="store_true", help="Run headless without opening window")
    parser.add_argument("--no-tray", action="store_true", help="Disable system tray icon")
    args = parser.parse_args()

    url = f"http://127.0.0.1:{args.port}"
    if _is_port_open("127.0.0.1", args.port):
        running_ver = _running_agent_version("127.0.0.1", args.port)
        if running_ver == AGENT_VERSION:
            if not args.no_browser:
                open_desktop_window(url)
            return
        _terminate_stale_agent("127.0.0.1", args.port)

    store = LocalStore()
    controller = PrintAgentController(store)
    controller.start()

    server = create_ui_server(controller, host="127.0.0.1", port=args.port)
    threading.Thread(target=server.serve_forever, daemon=True, name="AgentUIServer").start()

    if not args.no_browser:
        open_desktop_window(url)

    use_tray = not args.no_tray
    if use_tray:
        try:
            import pystray
            icon = pystray.Icon(
                "PrinterOfAsAgent",
                _make_tray_icon(),
                "Printer of A's — Shop Print Agent",
                menu=pystray.Menu(
                    pystray.MenuItem("Open Print Console", lambda: open_desktop_window(url), default=True),
                    pystray.MenuItem(
                        "Toggle Auto-Print",
                        lambda: controller.store.update_settings({"auto_print": not controller.store.get_settings()["auto_print"]}),
                    ),
                    pystray.MenuItem("Quit Agent", lambda ic: (controller.stop(), server.shutdown(), ic.stop())),
                ),
            )
            icon.run()
            return
        except Exception:
            pass

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        controller.stop()
        server.shutdown()


if __name__ == "__main__":
    main()
