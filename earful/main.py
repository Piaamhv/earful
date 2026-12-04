"""Starts Earful: the local server, then a native Mac window (or your browser as a fallback)."""
from __future__ import annotations

import argparse
import socket
import threading
import time
import webbrowser

from .server import TOKEN, app


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    parser = argparse.ArgumentParser(prog="earful", description="Turn any topic into a podcast.")
    parser.add_argument("--browser", action="store_true", help="open in your web browser instead of a window")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()

    port = args.port or free_port()
    url = f"http://127.0.0.1:{port}/#t={TOKEN}"
    server = threading.Thread(target=lambda: app.run(host="127.0.0.1", port=port, threaded=True, use_reloader=False), daemon=True)
    server.start()
    time.sleep(0.6)

    if not args.browser:
        try:
            import webview  # pywebview: a real macOS window using the system's WebKit

            window = webview.create_window("Earful", url, width=1120, height=820, min_size=(820, 600))

            def on_closing():
                # Closing the window quits Earful, which would throw away an episode in progress.
                from .episodes import busy

                if not busy():
                    return True
                try:
                    return bool(window.create_confirmation_dialog(
                        "An episode is still being made", "If you quit now, it will be lost. Quit anyway?"))
                except Exception:
                    return True

            window.events.closing += on_closing
            webview.start()
            return
        except Exception as exc:  # no pywebview, or no display: fall back to the browser
            print(f"(Native window unavailable: {exc}. Opening your browser instead.)")
    print(f"Earful is running at {url}\nPress Ctrl+C to quit.")
    webbrowser.open(url)
    try:
        server.join()
    except KeyboardInterrupt:
        pass
