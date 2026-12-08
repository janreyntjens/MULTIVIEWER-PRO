"""
NDI Manager
Beheert NDI bronontdekking en frame-proxy voor Multiviewer tiles.

Architectuur (input):
  NDI bron op netwerk  →  NdiProxy (frames → JPEG)  →  HTTP :91XX  →  QWebEngineView

NDI bronnen worden ontdekt via ndi.find_* en bijgehouden in NdiManager.
"""

import io
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Dict, List, Optional

from PySide6.QtCore import QObject, QTimer, Signal

try:
    import NDIlib as ndi
    import numpy as np
    from PIL import Image
    HAS_NDI = True
except ImportError:
    HAS_NDI = False

_PORT_START = 9200
_PORT_END   = 9249


def ndi_available() -> bool:
    return HAS_NDI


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
       onerror="setTimeout(()=>{ this.src='/stream?t='+Date.now(); },1000);">
  <div id="msg">&#9654; NDI stream verbinden...</div>
</body></html>"""


class _NdiMjpegHandler(BaseHTTPRequestHandler):
    proxy: "NdiProxy" = None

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
        proxy: "NdiProxy" = type(self).proxy
        if not proxy:
            return
        while not proxy._stopping:
            frame_bytes = proxy.get_frame_jpeg()
            if frame_bytes is None:
                time.sleep(0.05)
                continue
            try:
                self.wfile.write(
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n"
                    + frame_bytes
                    + b"\r\n"
                )
            except (BrokenPipeError, ConnectionResetError, OSError):
                break


class NdiProxy:
    """
    Ontvangt frames van één NDI bron en serveert ze als MJPEG via HTTP.
    """

    def __init__(self, source_name: str, port: int):
        self.source_name = source_name
        self.port = port
        self.proxy_url = f"http://127.0.0.1:{port}/"
        self._stopping = False
        self._server: Optional[HTTPServer] = None
        self._receiver = None
        self._latest_jpeg: Optional[bytes] = None
        self._lock = threading.Lock()

    def start(self):
        proxy_self = self

        class Handler(_NdiMjpegHandler):
            proxy = proxy_self

        self._server = HTTPServer(("127.0.0.1", self.port), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        threading.Thread(target=self._receive_loop, daemon=True).start()

    def _receive_loop(self):
        """Leest NDI frames in een achtergrond-thread en zet ze om naar JPEG."""
        if not HAS_NDI:
            return

        ndi.initialize()
        finder = ndi.find_create_v2()

        # Stap 1: zoek de bron op naam (finder blijft ACTIEF tijdens verbinden)
        source = None
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and not self._stopping:
            sources = ndi.find_get_current_sources(finder)
            for s in sources:
                if s.ndi_name == self.source_name:
                    source = s
                    break
            if source:
                break
            time.sleep(0.5)

        if not source or self._stopping:
            print(f"[NdiProxy] Bron niet gevonden: {self.source_name}")
            ndi.find_destroy(finder)
            return

        # Stap 2: maak receiver aan en verbind VOORDAT finder vernietigd wordt
        recv_desc = ndi.RecvCreateV3()
        recv_desc.color_format = ndi.RECV_COLOR_FORMAT_BGRX_BGRA
        self._receiver = ndi.recv_create_v3(recv_desc)
        ndi.recv_connect(self._receiver, source)
        print(f"[NdiProxy] Verbonden met '{self.source_name}'")

        # Stap 3: nu pas finder vrijgeven (source struct gekopieerd door recv_connect)
        ndi.find_destroy(finder)

        # Stap 4: frame loop
        while not self._stopping:
            frame_type, video, audio, metadata = ndi.recv_capture_v3(self._receiver, 100)

            if frame_type == ndi.FRAME_TYPE_VIDEO and video is not None:
                try:
                    arr = np.copy(video.data)
                    ndi.recv_free_video_v2(self._receiver, video)

                    # BGRX → RGB voor PIL
                    rgb = arr[:, :, [2, 1, 0]]
                    img = Image.fromarray(rgb, "RGB")

                    buf = io.BytesIO()
                    img.save(buf, format="JPEG", quality=80)
                    with self._lock:
                        self._latest_jpeg = buf.getvalue()
                except Exception as e:
                    print(f"[NdiProxy] Frame fout: {e}")
            elif frame_type == ndi.FRAME_TYPE_NONE:
                time.sleep(0.01)

        # Opruimen
        if self._receiver:
            ndi.recv_destroy(self._receiver)
            self._receiver = None

    def get_frame_jpeg(self) -> Optional[bytes]:
        with self._lock:
            return self._latest_jpeg

    def stop(self):
        self._stopping = True
        if self._server:
            try:
                self._server.shutdown()
            except Exception:
                pass
        self._server = None


class NdiManager(QObject):
    """
    Beheert NDI bronontdekking en NdiProxy instanties.

    Gebruik:
        sources = ndi_manager.get_sources()   → lijst van NDI bronnamen
        url = ndi_manager.get_proxy_url(name) → lokale HTTP URL voor tile
    """

    sources_updated = Signal(list)   # lijst van bron-namen (str)

    def __init__(self):
        super().__init__()
        self._proxies: Dict[str, NdiProxy] = {}
        self._sources: List[str] = []
        self._finder = None
        self._initialized = False

        # Vernieuw NDI bronnen elke 3 seconden
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_sources)
        self._refresh_timer.start(3000)
        self._refresh_sources()

    # ------------------------------------------------------------------
    # Bronontdekking
    # ------------------------------------------------------------------

    def _refresh_sources(self):
        if not HAS_NDI:
            return
        threading.Thread(target=self._do_refresh, daemon=True).start()

    def _do_refresh(self):
        try:
            if not self._initialized:
                ndi.initialize()
                self._initialized = True
                self._finder = ndi.find_create_v2()

            sources = ndi.find_get_current_sources(self._finder)
            names = [s.ndi_name for s in sources]
            if names != self._sources:
                self._sources = names
                self.sources_updated.emit(names)
        except Exception as e:
            print(f"[NdiManager] Refresh fout: {e}")

    def get_sources(self) -> List[str]:
        """Geeft de huidige lijst van gevonden NDI bronnamen."""
        return list(self._sources)

    # ------------------------------------------------------------------
    # Proxy beheer
    # ------------------------------------------------------------------

    def get_proxy_url(self, source_name: str) -> str:
        """Geeft de lokale HTTP URL voor een NDI bron, start proxy indien nodig."""
        if source_name in self._proxies:
            return self._proxies[source_name].proxy_url

        port = self._find_free_port()
        if port is None:
            print(f"[NdiManager] Geen vrije port voor {source_name}")
            return ""

        proxy = NdiProxy(source_name, port)
        proxy.start()
        self._proxies[source_name] = proxy
        print(f"[NdiManager] NDI proxy: {source_name} → http://127.0.0.1:{port}/")
        return proxy.proxy_url

    def stop_all(self):
        """Stop alle NDI proxies. Aanroepen bij afsluiten van Multiviewer."""
        self._refresh_timer.stop()
        for proxy in list(self._proxies.values()):
            proxy.stop()
        self._proxies.clear()
        if self._finder and HAS_NDI:
            try:
                ndi.find_destroy(self._finder)
                ndi.destroy()
            except Exception:
                pass

    def _find_free_port(self) -> Optional[int]:
        for port in range(_PORT_START, _PORT_END + 1):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    continue
        return None
