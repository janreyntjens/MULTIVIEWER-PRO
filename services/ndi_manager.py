"""
NDI Manager
Beheert NDI bronontdekking en frame-proxy voor Multiviewer tiles.
"""

import io
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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


def ndi_available():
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
        # Placeholder: stuur zwarte JPEG zolang NDI nog niet verbonden is.
        # Dit voorkomt dat de browser eindeloos wacht → geen grijs vlak meer.
        placeholder = proxy.get_placeholder_jpeg()
        while not proxy._stopping:
            frame_bytes = proxy.get_frame_jpeg()
            if frame_bytes is None:
                frame_bytes = placeholder  # Stuur placeholder i.p.v. niets
            try:
                self.wfile.write(
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n"
                    + frame_bytes + b"\r\n"
                )
                if proxy.get_frame_jpeg() is None:
                    time.sleep(0.1)  # Trager pollen zolang geen echte frames
            except (BrokenPipeError, ConnectionResetError, OSError):
                break


class NdiProxy:
    """
    Ontvangt NDI frames en serveert ze als MJPEG via HTTP.
    Gebruikt ThreadingHTTPServer zodat meerdere connecties tegelijk kunnen.
    """

    def __init__(self, source_name, port):
        self.source_name = source_name
        self.port = port
        self.proxy_url = "http://127.0.0.1:" + str(port) + "/"
        self._stopping = False
        self._server = None
        self._receiver = None
        self._latest_jpeg = None
        self._placeholder_jpeg = None
        self._lock = threading.Lock()
        self._init_placeholder()

    def _init_placeholder(self):
        """Genereer een zwart placeholder JPEG voor tijdens het verbinden."""
        try:
            img = Image.new("RGB", (640, 360), color=(17, 17, 17))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=50)
            self._placeholder_jpeg = buf.getvalue()
        except Exception:
            self._placeholder_jpeg = None

    def get_placeholder_jpeg(self):
        return self._placeholder_jpeg or b""

    def start(self):
        proxy_self = self

        class Handler(_NdiMjpegHandler):
            proxy = proxy_self

        # ThreadingHTTPServer: elke request krijgt zijn eigen thread
        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        threading.Thread(target=self._receive_loop, daemon=True).start()

    def _receive_loop(self):
        if not HAS_NDI:
            return

        ndi.initialize()
        finder = ndi.find_create_v2()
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
            print("[NdiProxy] Bron niet gevonden: " + self.source_name)
            ndi.find_destroy(finder)
            return

        recv_desc = ndi.RecvCreateV3()
        recv_desc.color_format = ndi.RECV_COLOR_FORMAT_RGBX_RGBA
        self._receiver = ndi.recv_create_v3(recv_desc)
        ndi.recv_connect(self._receiver, source)
        ndi.find_destroy(finder)
        print("[NdiProxy] Verbonden met " + self.source_name)

        while not self._stopping:
            frame_type, video, audio, metadata = ndi.recv_capture_v3(self._receiver, 100)
            if frame_type == ndi.FRAME_TYPE_VIDEO and video is not None:
                try:
                    arr = np.copy(video.data)
                    ndi.recv_free_video_v2(self._receiver, video)
                    rgb = arr[:, :, :3]
                    img = Image.fromarray(rgb, "RGB")
                    buf = io.BytesIO()
                    img.save(buf, format="JPEG", quality=80)
                    with self._lock:
                        self._latest_jpeg = buf.getvalue()
                except Exception as e:
                    print("[NdiProxy] Frame fout:", e)
            elif frame_type == ndi.FRAME_TYPE_NONE:
                time.sleep(0.01)

        if self._receiver:
            ndi.recv_destroy(self._receiver)
            self._receiver = None

    def get_frame_jpeg(self):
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


class NdiSender(QObject):
    """
    Vangt frames van een Qt-widget en stuurt ze als NDI-stream uit.
    Draait op de main thread via QTimer (widget.grab() vereist main thread).
    """

    def __init__(self, stream_name: str, parent=None):
        super().__init__(parent)
        self.stream_name = stream_name
        self._sender     = None
        self._widget     = None
        self._timer      = QTimer(self)
        self._timer.timeout.connect(self._capture_and_send)
        self.is_running  = False

    def start(self, widget) -> bool:
        if not HAS_NDI:
            return False
        self._widget = widget
        ndi.initialize()
        send_desc = ndi.SendCreate()
        send_desc.ndi_name = self.stream_name
        self._sender = ndi.send_create(send_desc)
        if not self._sender:
            return False
        self.is_running = True
        self._timer.start(40)   # 25 fps
        print(f"[NDI Sender] Start: {self.stream_name}")
        return True

    def stop(self):
        self.is_running = False
        self._timer.stop()
        if self._sender:
            try:
                ndi.send_destroy(self._sender)
            except Exception:
                pass
            self._sender = None
        self._widget = None
        print(f"[NDI Sender] Stop: {self.stream_name}")

    def _capture_and_send(self):
        if not self.is_running or not self._widget or not self._sender:
            return
        try:
            from PySide6.QtGui import QImage
            pixmap = self._widget.grab()
            if pixmap.isNull():
                return
            # Converteer naar ARGB32 — op x86 little-endian = bytes [B,G,R,A] = BGRA
            image = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32)
            w, h  = image.width(), image.height()
            ptr   = image.constBits()
            arr   = np.frombuffer(ptr, dtype=np.uint8).reshape(h, w, 4)
            bgra  = np.ascontiguousarray(arr)   # Al BGRA op x86

            video_frame = ndi.VideoFrameV2()
            video_frame.xres          = w
            video_frame.yres          = h
            video_frame.FourCC        = ndi.FOURCC_VIDEO_TYPE_BGRA
            video_frame.frame_rate_N  = 25
            video_frame.frame_rate_D  = 1
            video_frame.data          = bgra
            ndi.send_send_video_v2(self._sender, video_frame)
        except Exception as e:
            print(f"[NDI Sender] Frame fout: {e}")


class PresetNdiCompositor(QObject):
    """
    Compositeert tiles van een opgeslagen preset in een 1920×1080 frame
    en stuurt dit uit als NDI stream — onafhankelijk van de actieve preset.

    Bronnen per tile (prioriteit):
      1. RTSP tile  → proxy._latest_jpeg  (altijd live)
      2. Tile op grid → widget.grab()
      3. Fallback    → donker zwart vlak
    """

    OUTPUT_W = 1920
    OUTPUT_H = 1080

    def __init__(self, preset_key: str, preset_data: dict,
                 parent_app, stream_name: str, parent=None):
        super().__init__(parent)
        self.preset_key  = preset_key
        self.preset_data = preset_data
        self.parent_app  = parent_app
        self.stream_name = stream_name
        self._sender     = None
        self._timer      = QTimer(self)
        self._timer.timeout.connect(self._send_frame)
        self.is_running  = False

    def start(self) -> bool:
        if not HAS_NDI:
            return False
        ndi.initialize()
        desc = ndi.SendCreate()
        desc.ndi_name = self.stream_name
        self._sender = ndi.send_create(desc)
        if not self._sender:
            return False
        self.is_running = True
        self._timer.start(40)   # 25 fps
        print(f"[PresetNDI] Start: {self.stream_name}")
        return True

    def stop(self):
        self.is_running = False
        self._timer.stop()
        if self._sender:
            try:
                ndi.send_destroy(self._sender)
            except Exception:
                pass
            self._sender = None
        print(f"[PresetNDI] Stop: {self.stream_name}")

    def update_preset_data(self, new_data: dict):
        """Ververs preset data na een save."""
        self.preset_data = new_data

    def _send_frame(self):
        if not self.is_running or not self._sender:
            return
        try:
            from PySide6.QtGui import QImage
            img = self._compose()
            if img is None:
                return
            image = img.convertToFormat(QImage.Format.Format_ARGB32)
            w, h  = image.width(), image.height()
            ptr   = image.constBits()
            arr   = np.frombuffer(ptr, dtype=np.uint8).reshape(h, w, 4)
            vf = ndi.VideoFrameV2()
            vf.xres = w; vf.yres = h
            vf.FourCC = ndi.FOURCC_VIDEO_TYPE_BGRA
            vf.frame_rate_N = 25; vf.frame_rate_D = 1
            vf.data = np.ascontiguousarray(arr)
            ndi.send_send_video_v2(self._sender, vf)
        except Exception as e:
            print(f"[PresetNDI] Frame fout: {e}")

    def _compose(self):
        from PySide6.QtGui import QImage, QPainter, QColor
        from PySide6.QtCore import QRect

        rows = self.preset_data.get("layout_rows", 3)
        cols = self.preset_data.get("layout_cols", 3)
        tw   = self.OUTPUT_W // cols
        th   = self.OUTPUT_H // rows

        out = QImage(self.OUTPUT_W, self.OUTPUT_H, QImage.Format.Format_ARGB32)
        out.fill(QColor("#111111"))
        p = QPainter(out)

        for tile in self.preset_data.get("tiles", []):
            slot = tile.get("slot", -1)
            if slot < 0:
                continue
            sr = tile.get("span_rows", 1)
            sc = tile.get("span_cols", 1)
            row, col = slot // cols, slot % cols
            x, y = col * tw, row * th
            w, h  = tw * sc, th * sr
            url   = tile.get("url", "")

            frame = self._frame_for_tile(url, tile)
            if frame and not frame.isNull():
                p.drawImage(QRect(x, y, w, h), frame)
            else:
                p.fillRect(x, y, w, h, QColor("#1a1a1a"))

        p.end()
        return out

    def _frame_for_tile(self, url: str, tile_data: dict):
        from PySide6.QtGui import QImage

        # 1. RTSP → proxy buffer (altijd live, geen QWebEngineView nodig)
        if url.lower().startswith("rtsp://"):
            sm = getattr(self.parent_app, "stream_manager", None)
            if sm:
                proxy = sm._proxies.get(url)
                if proxy and proxy._latest_jpeg:
                    img = QImage()
                    img.loadFromData(proxy._latest_jpeg)
                    return img

        # 2. Tile staat op de main grid → grab widget
        cfg_tiles = self.parent_app.cfg.get("tiles", [])
        tile_inst = getattr(self.parent_app, "tile_instances", [])
        label = tile_data.get("label", "")
        for i, ct in enumerate(cfg_tiles):
            if ct.get("url") == url and ct.get("label") == label and ct.get("slot", -1) >= 0:
                if i < len(tile_inst):
                    px = tile_inst[i].grab()
                    return px.toImage()

        return None


class NdiManager(QObject):
    """Beheert NDI bronontdekking, NdiProxy instanties en PresetNdiCompositors."""

    sources_updated = Signal(list)

    def __init__(self):
        super().__init__()
        self._proxies = {}
        self._senders: Dict[str, NdiSender] = {}
        self._compositors: Dict[str, PresetNdiCompositor] = {}  # preset_key → compositor
        self._sources = []
        self._finder = None
        self._initialized = False

        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_sources)
        self._refresh_timer.start(3000)
        self._refresh_sources()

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
                time.sleep(1.5)

            sources = ndi.find_get_current_sources(self._finder)
            names = [s.ndi_name for s in sources]

            if names != self._sources:
                self._sources = names
                self.sources_updated.emit(names)
        except Exception as e:
            print("[NdiManager] Refresh fout:", e)

    def get_sources(self):
        return list(self._sources)

    def get_proxy_url(self, source_name):
        # Als proxy al draait en niet gestopt is, geef bestaande URL
        if source_name in self._proxies:
            proxy = self._proxies[source_name]
            if not proxy._stopping:
                return proxy.proxy_url
            del self._proxies[source_name]

        port = self._find_free_port()
        if port is None:
            return ""

        proxy = NdiProxy(source_name, port)
        proxy.start()
        self._proxies[source_name] = proxy
        print("[NdiManager] NDI proxy gestart:", source_name)
        return proxy.proxy_url

    def toggle_preset_ndi(self, preset_key: str, preset_data: dict,
                          parent_app, enable: bool) -> bool:
        """Start of stop NDI output van een preset via PresetNdiCompositor."""
        if not enable:
            comp = self._compositors.pop(preset_key, None)
            if comp:
                comp.stop()
            return False

        if preset_key in self._compositors:
            # Ververs preset data (bijv. na save)
            self._compositors[preset_key].update_preset_data(preset_data)
            return True

        name = f"MULTIVIEWER: Preset {preset_data.get('name', preset_key)}"
        comp = PresetNdiCompositor(preset_key, preset_data, parent_app, name, parent=self)
        if comp.start():
            self._compositors[preset_key] = comp
            return True
        return False

    def is_preset_ndi_active(self, preset_key: str) -> bool:
        return preset_key in self._compositors and self._compositors[preset_key].is_running

    def toggle_sender(self, name: str, widget) -> bool:
        """
        Start of stop een NDI output stream voor het opgegeven widget.
        Returns True als de sender nu actief is, False als gestopt.
        """
        if name in self._senders:
            self._senders.pop(name).stop()
            return False
        sender = NdiSender(name, parent=self)
        if sender.start(widget):
            self._senders[name] = sender
            return True
        return False

    def is_sending(self, name: str) -> bool:
        return name in self._senders and self._senders[name].is_running

    def stop_all(self):
        self._refresh_timer.stop()
        for proxy in list(self._proxies.values()):
            proxy.stop()
        self._proxies.clear()
        # Stop alle actieve NDI senders
        for sender in list(self._senders.values()):
            sender.stop()
        self._senders.clear()
        # Stop alle preset compositors
        for comp in list(self._compositors.values()):
            comp.stop()
        self._compositors.clear()
        if self._finder and HAS_NDI:
            try:
                ndi.find_destroy(self._finder)
                ndi.destroy()
            except Exception:
                pass

    def _find_free_port(self):
        for port in range(_PORT_START, _PORT_END + 1):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    continue
        return None
