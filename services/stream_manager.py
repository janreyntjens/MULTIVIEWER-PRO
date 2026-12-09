"""
Stream Manager
Transcodeert RTSP-streams naar MJPEG via FFmpeg en serveert ze lokaal via HTTP,
zodat QWebEngineView ze kan tonen als gewone browser-tiles.

Architectuur:
  rtsp://ip/stream -> FFmpeg (MJPEG pipe) -> HTTP :91XX -> QWebEngineView
"""

import os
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
  body { background:#111; width:100vw; height:100vh; overflow:hidden;
         display:flex; align-items:center; justify-content:center; }
  #stream { max-width:100%; max-height:100%; object-fit:contain; display:none; }
  #msg { color:#aaa; font-family:sans-serif; font-size:14px; text-align:center; }
</style>
</head><body>
  <img id="stream" src="/stream"
       onload="this.style.display='block';document.getElementById('msg').style.display='none';"
       onerror="setTimeout(()=>{ this.src='/stream?t='+Date.now(); },2000);">
  <div id="msg">&#9654; Connecting to stream...</div>
</body></html>"""


class _MjpegHandler(BaseHTTPRequestHandler):
    proxy = None

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/?"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(_VIEWER_HTML)
        elif self.path.startswith("/stream"):
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self._serve_mjpeg()
        else:
            self.send_response(404)
            self.end_headers()

    def _serve_mjpeg(self):
        proxy = type(self).proxy
        if not proxy:
            return
        buf = b""
        while True:
            chunk = proxy.read_chunk(4096)
            if chunk is None:
                break
            buf += chunk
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
    """RTSP -> MJPEG proxy voor een stream-URL."""

    def __init__(self, rtsp_url, port, ffmpeg_path):
        self.rtsp_url  = rtsp_url
        self.port      = port
        self.proxy_url = f"http://127.0.0.1:{port}/"
        self._ffmpeg_path = ffmpeg_path
        self._ffmpeg   = None
        self._server   = None
        self._stopping = False

    def start(self):
        proxy_self = self

        class Handler(_MjpegHandler):
            proxy = proxy_self

        self._server = HTTPServer(("127.0.0.1", self.port), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        # FFmpeg in eigen thread zodat de UI niet blokkeert
        threading.Thread(target=self._start_ffmpeg, daemon=True).start()

    def _start_ffmpeg(self):
        cmd = [
            self._ffmpeg_path,
            "-loglevel", "quiet",
            "-rtsp_transport", "tcp",
            "-hwaccel", "none",
            "-i", self.rtsp_url,
            "-vf", "fps=15",
            "-f", "mjpeg",
            "-q:v", "5",
            "pipe:1",
        ]
        try:
            self._ffmpeg = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except Exception as e:
            print(f"[StreamManager] FFmpeg start mislukt: {e}")

    def read_chunk(self, size):
        if self._stopping or not self._ffmpeg or not self._ffmpeg.stdout:
            return None
        try:
            data = self._ffmpeg.stdout.read(size)
            return data if data else None
        except Exception:
            return None

    def stop(self):
        self._stopping = True  # Signaleer read_chunk om te stoppen

        # 1. Sluit FFmpeg stdout → read_chunk returnt None → HTTP handler loop stopt
        if self._ffmpeg:
            try:
                self._ffmpeg.stdout.close()
            except Exception:
                pass
            if self._ffmpeg.poll() is None:
                self._ffmpeg.terminate()
                try:
                    self._ffmpeg.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self._ffmpeg.kill()
        self._ffmpeg = None

        # 2. Nu de handler gestopt is, shutdown de server zonder deadlock
        if self._server:
            try:
                self._server.shutdown()
            except Exception:
                pass
        self._server = None


class StreamManager(QObject):
    """
    Beheert RTSP -> MJPEG proxy instanties.
    Gebruik get_proxy_url(rtsp_url) om een lokale HTTP URL te krijgen.
    """

    def __init__(self, ffmpeg_path="ffmpeg"):
        super().__init__()
        self._ffmpeg_path = ffmpeg_path
        self._proxies = {}

    def get_proxy_url(self, rtsp_url):
        """Geeft de lokale HTTP URL, start proxy indien nodig."""
        if rtsp_url in self._proxies:
            return self._proxies[rtsp_url].proxy_url

        port = self._find_free_port()
        if port is None:
            print(f"[StreamManager] Geen vrije port voor {rtsp_url}")
            return rtsp_url

        proxy = RtspProxy(rtsp_url, port, self._ffmpeg_path)
        proxy.start()
        self._proxies[rtsp_url] = proxy
        print(f"[StreamManager] RTSP proxy: {rtsp_url} -> http://127.0.0.1:{port}/")
        return proxy.proxy_url

    def stop_all(self):
        for proxy in list(self._proxies.values()):
            proxy.stop()
        self._proxies.clear()

    def _find_free_port(self):
        for port in range(_PORT_START, _PORT_END + 1):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    continue
        return None

