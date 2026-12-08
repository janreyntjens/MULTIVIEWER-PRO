"""
Stream Manager
Transcodeert RTSP-streams naar MJPEG via FFmpeg en serveert ze lokaal via HTTP,
zodat QWebEngineView ze kan tonen als gewone browser-tiles.

Architectuur:
  rtsp://ip/stream  →  FFmpeg (MJPEG pipe)  →  HTTP :91XX  →  QWebEngineView
"""

import os
import shutil
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Dict, Optional

from PySide6.QtCore import QObject

_PORT_START = 9150
_PORT_END   = 9199

_VIEWER_HTML = b"""<!DOCTYPE html>
<html><head>
<style>
  * { margin:0; padding:0; box-sizing:border-box; }
  body { background:#000; width:100vw; height:100vh; overflow:hidden;
         display:flex; align-items:center; justify-content:center; }
  img { max-width:100%; max-height:100%; object-fit:contain; }
</style>
</head><body>
  <img src="/stream">
</body></html>"""


class _MjpegHandler(BaseHTTPRequestHandler):
    proxy: "RtspProxy" = None

    def log_message(self, *args):
        pass  # Onderdruk HTTP logging

    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(_VIEWER_HTML)
        elif self.path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self._serve_mjpeg()
        else:
            self.send_response(404)
            self.end_headers()

    def _serve_mjpeg(self):
        proxy: "RtspProxy" = type(self).proxy
        if not proxy:
            return
        buf = b""
        while True:
            chunk = proxy.read_chunk(4096)
            if chunk is None:
                break
            buf += chunk
            # JPEG frames beginnen met FF D8 en eindigen met FF D9
            start = buf.find(b"\xff\xd8")
            end   = buf.find(b"\xff\xd9", start if start != -1 else 0)
            if start != -1 and end != -1 and end > start:
                frame = buf[start : end + 2]
                buf   = buf[end + 2 :]
                try:
                    self.wfile.write(
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n\r\n"
                        + frame
                        + b"\r\n"
                    )
                except (BrokenPipeError, ConnectionResetError, OSError):
                    break


class RtspProxy:
    """
    Eén RTSP → MJPEG proxy voor één stream-URL.
    FFmpeg leest de RTSP stream en schrijft JPEG frames naar stdout.
    De HTTP server serveert die frames als multipart/x-mixed-replace.
    """

    def __init__(self, rtsp_url: str, port: int, ffmpeg_path: str):
        self.rtsp_url  = rtsp_url
        self.port      = port
        self.proxy_url = f"http://127.0.0.1:{port}/"
        self._ffmpeg_path = ffmpeg_path
        self._ffmpeg: Optional[subprocess.Popen] = None
        self._server: Optional[HTTPServer] = None

    def start(self):
        cmd = [
            self._ffmpeg_path,
            "-loglevel", "quiet",
            "-rtsp_transport", "tcp",
            "-i", self.rtsp_url,
            "-vf", "fps=15",   # 15fps is ruim voldoende voor monitoring
            "-f", "mjpeg",
            "-q:v", "5",       # JPEG kwaliteit (1=best, 31=worst)
            "pipe:1",
        ]
        self._ffmpeg = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )

        proxy_self = self

        class Handler(_MjpegHandler):
            proxy = proxy_self

        self._server = HTTPServer(("127.0.0.1", self.port), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def read_chunk(self, size: int) -> Optional[bytes]:
        if not self._ffmpeg or not self._ffmpeg.stdout:
            return None
        try:
            data = self._ffmpeg.stdout.read(size)
            return data if data else None
        except Exception:
            return None

    def stop(self):
        if self._server:
            try:
                self._server.shutdown()
            except Exception:
                pass
        if self._ffmpeg and self._ffmpeg.poll() is None:
            self._ffmpeg.terminate()
            try:
                self._ffmpeg.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._ffmpeg.kill()
        self._ffmpeg = None
        self._server = None


class StreamManager(QObject):
    """
    Beheert RTSP → MJPEG proxy instanties.

    Gebruik:
        proxy_url = stream_manager.get_proxy_url("rtsp://192.168.1.x/stream")
        # Laad proxy_url in QWebEngineView

    De proxy draait zolang de app open is.
    Roep stop_all() aan bij afsluiten.
    """

    def __init__(self, ffmpeg_path: str = "ffmpeg"):
        super().__init__()
        self._ffmpeg_path = ffmpeg_path
        self._proxies: Dict[str, RtspProxy] = {}

    def get_proxy_url(self, rtsp_url: str) -> str:
        """
        Geeft de lokale HTTP URL voor een RTSP stream.
        Start de proxy automatisch als die nog niet draait.
        """
        if rtsp_url in self._proxies:
            return self._proxies[rtsp_url].proxy_url

        port = self._find_free_port()
        if port is None:
            print(f"[StreamManager] Geen vrije port beschikbaar voor {rtsp_url}")
            return rtsp_url  # fallback: geef originele URL terug

        proxy = RtspProxy(rtsp_url, port, self._ffmpeg_path)
        proxy.start()
        self._proxies[rtsp_url] = proxy
        print(f"[StreamManager] RTSP proxy: {rtsp_url} → {proxy.proxy_url}")
        return proxy.proxy_url

    def stop_proxy(self, rtsp_url: str) -> None:
        """Stop een specifieke proxy."""
        proxy = self._proxies.pop(rtsp_url, None)
        if proxy:
            proxy.stop()

    def stop_all(self) -> None:
        """Stop alle proxies. Aanroepen bij afsluiten van Multiviewer."""
        for proxy in list(self._proxies.values()):
            proxy.stop()
        self._proxies.clear()

    def _find_free_port(self) -> Optional[int]:
        for port in range(_PORT_START, _PORT_END + 1):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    continue
        return None
