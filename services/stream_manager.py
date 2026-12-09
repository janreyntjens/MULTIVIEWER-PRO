"""
Stream Manager
Transcodeert RTSP-streams naar MJPEG via FFmpeg en serveert ze lokaal via HTTP.
Bevat ook een PTZ-control overlay voor ondersteunde camera-merken.
"""

import os
import re
import socket
import subprocess
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, Optional
from urllib.parse import parse_qs, urlparse

from PySide6.QtCore import QObject

_PORT_START = 9150
_PORT_END   = 9199

# --- PTZ snelheid (0-8 voor Dahua) ---
_PTZ_SPEED = 4

_VIEWER_HTML = b"""<!DOCTYPE html>
<html><head>
<style>
  *{margin:0;padding:0;box-sizing:border-box;}
  body{background:#111;width:100vw;height:100vh;overflow:hidden;
       display:flex;align-items:center;justify-content:center;}
  #stream{max-width:100%;max-height:100%;object-fit:contain;display:none;}
  #msg{color:#aaa;font-family:sans-serif;font-size:14px;text-align:center;}

  /* PTZ overlay */
  #ptz{
    position:fixed;bottom:10px;left:10px;
    background:rgba(0,0,0,.78);border-radius:8px;
    padding:8px;opacity:0;pointer-events:none;
    transition:opacity .25s;z-index:9999;
  }
  body:hover #ptz{opacity:1;pointer-events:all;}
  .pg{display:grid;grid-template-columns:repeat(3,34px);gap:2px;margin-bottom:4px;}
  .pf{display:flex;gap:2px;margin-top:2px;}
  .pb{
    background:rgba(255,255,255,.12);color:#eee;border:1px solid rgba(255,255,255,.2);
    border-radius:4px;width:34px;height:30px;cursor:pointer;font-size:13px;
    display:flex;align-items:center;justify-content:center;user-select:none;
  }
  .pb:hover{background:rgba(0,213,255,.35);border-color:#00d5ff;}
  .pb:active{background:rgba(0,213,255,.55);}
  .pb.lbl{font-size:9px;color:#aaa;background:transparent;border:none;cursor:default;width:34px;}
  .pf-grp{flex:1;display:flex;flex-direction:column;gap:2px;}
  .pf-lbl{font-size:9px;color:#888;text-align:center;margin-bottom:1px;}
  .pf-row{display:flex;gap:2px;}
</style>
</head><body>
  <img id="stream" src="/stream"
       onload="this.style.display='block';document.getElementById('msg').style.display='none';"
       onerror="setTimeout(()=>{this.src='/stream?t='+Date.now();},2000);">
  <div id="msg">&#9654; Connecting to stream...</div>

  <div id="ptz">
    <!-- D-pad -->
    <div class="pg">
      <div></div>
      <div class="pb" data-code="Up"    data-type="pt">&#9650;</div>
      <div></div>
      <div class="pb" data-code="Left"  data-type="pt">&#9664;</div>
      <div class="pb lbl">PTZ</div>
      <div class="pb" data-code="Right" data-type="pt">&#9654;</div>
      <div></div>
      <div class="pb" data-code="Down"  data-type="pt">&#9660;</div>
      <div></div>
    </div>
    <!-- Zoom / Focus / Iris -->
    <div class="pf">
      <div class="pf-grp">
        <div class="pf-lbl">Zoom</div>
        <div class="pf-row">
          <div class="pb" data-code="ZoomTele" data-type="zfi" style="flex:1">Z+</div>
          <div class="pb" data-code="ZoomWide" data-type="zfi" style="flex:1">Z-</div>
        </div>
      </div>
      <div class="pf-grp" style="margin-left:4px;">
        <div class="pf-lbl">Focus</div>
        <div class="pf-row">
          <div class="pb" data-code="FocusFar"  data-type="zfi" style="flex:1">F+</div>
          <div class="pb" data-code="FocusNear" data-type="zfi" style="flex:1">F-</div>
        </div>
      </div>
      <div class="pf-grp" style="margin-left:4px;">
        <div class="pf-lbl">Iris</div>
        <div class="pf-row">
          <div class="pb" data-code="IrisOpen"  data-type="zfi" style="flex:1">I+</div>
          <div class="pb" data-code="IrisClose" data-type="zfi" style="flex:1">I-</div>
        </div>
      </div>
    </div>
  </div>

  <script>
    let activeCode = null;
    document.querySelectorAll('.pb[data-code]').forEach(btn => {
      btn.addEventListener('mousedown', e => {
        activeCode = btn.dataset.code;
        fetch('/ptz?action=start&code=' + activeCode).catch(()=>{});
        e.preventDefault();
      });
      btn.addEventListener('mouseup', () => stopPtz());
      btn.addEventListener('mouseleave', () => { if(activeCode===btn.dataset.code) stopPtz(); });
    });
    document.addEventListener('mouseup', () => stopPtz());
    document.body.addEventListener('mouseleave', () => stopPtz());
    function stopPtz(){
      if(!activeCode) return;
      fetch('/ptz?action=stop&code=' + activeCode).catch(()=>{});
      activeCode = null;
    }
  </script>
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
        elif self.path.startswith("/ptz"):
            self._handle_ptz()
        else:
            self.send_response(404)
            self.end_headers()

    def _serve_mjpeg(self):
        proxy = type(self).proxy
        if not proxy:
            return
        # Lees FFmpeg bytes, zoek JPEG boundaries en stuur frames
        buf = b""
        sent_placeholder = False
        while not proxy._stopping:
            chunk = proxy.read_chunk(4096)
            if chunk is None:
                # FFmpeg verbindt nog — stuur placeholder (eenmalig)
                if not sent_placeholder:
                    ph = proxy.get_placeholder_jpeg()
                    if ph:
                        try:
                            self.wfile.write(
                                b"--frame\r\n"
                                b"Content-Type: image/jpeg\r\n\r\n"
                                + ph + b"\r\n"
                            )
                            sent_placeholder = True
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            break
                import time as _t; _t.sleep(0.05)
                continue
            sent_placeholder = False
            buf += chunk
            start = buf.find(b"\xff\xd8")
            end   = buf.find(b"\xff\xd9", start if start != -1 else 0)
            if start != -1 and end != -1 and end > start:
                frame = buf[start:end + 2]
                buf   = buf[end + 2:]
                try:
                    self.wfile.write(
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n\r\n"
                        + frame + b"\r\n"
                    )
                except (BrokenPipeError, ConnectionResetError, OSError):
                    break

    def _handle_ptz(self):
        """Verwerk PTZ commando en stuur door naar camera."""
        parsed = urlparse("http://dummy" + self.path)
        params = parse_qs(parsed.query)
        action = params.get("action", ["start"])[0]
        code   = params.get("code",   [""])[0]

        proxy = type(self).proxy
        ok = False
        if proxy and code:
            ok = proxy.send_ptz(action, code)

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(b'{"ok":true}' if ok else b'{"ok":false}')


class RtspProxy:
    """RTSP -> MJPEG proxy met PTZ-ondersteuning."""

    def __init__(self, rtsp_url: str, port: int, ffmpeg_path: str):
        self.rtsp_url     = rtsp_url
        self.port         = port
        self.proxy_url    = f"http://127.0.0.1:{port}/"
        self._ffmpeg_path = ffmpeg_path
        self._stopping    = False
        self._server      = None
        self._ffmpeg      = None
        self._latest_jpeg = None
        self._placeholder = None
        self._lock        = threading.Lock()
        self._ptz_opener  = None   # urllib opener met Digest auth (lazy init)
        self._ptz_lock    = threading.Lock()
        self._init_placeholder()
        self._parse_camera_info()

    def _init_placeholder(self):
        try:
            from PIL import Image
            import io
            img = Image.new("RGB", (640, 360), color=(17, 17, 17))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=50)
            self._placeholder = buf.getvalue()
        except Exception:
            self._placeholder = None

    def _parse_camera_info(self):
        """Haal user, password, ip, brand uit de RTSP URL."""
        m = re.match(r"rtsp://([^:@]+):([^@]+)@(\d+\.\d+\.\d+\.\d+)", self.rtsp_url)
        self._cam_user = m.group(1) if m else ""
        self._cam_pass = m.group(2) if m else ""
        self._cam_ip   = m.group(3) if m else ""
        # Brand op basis van URL-pad
        url_lower = self.rtsp_url.lower()
        if "realmonitor" in url_lower:
            self._cam_brand = "dahua"
        elif "streaming/channels" in url_lower:
            self._cam_brand = "hikvision"
        elif "axis-media" in url_lower or "axis-cgi" in url_lower:
            self._cam_brand = "axis"
        else:
            self._cam_brand = "generic"

    # ------------------------------------------------------------------
    # PTZ
    # ------------------------------------------------------------------

    def send_ptz(self, action: str, code: str) -> bool:
        """Stuur PTZ commando naar camera via merk-specifieke API."""
        if not self._cam_ip or not self._cam_user:
            return False
        try:
            if self._cam_brand == "dahua":
                return self._ptz_dahua(action, code)
            elif self._cam_brand == "hikvision":
                return self._ptz_hikvision(action, code)
            else:
                return self._ptz_dahua(action, code)  # Dahua als generieke fallback
        except Exception as e:
            print(f"[PTZ] {self._cam_brand} error: {e}")
            return False

    def _get_ptz_opener(self):
        """Lazy-init urllib opener met Digest auth voor deze camera."""
        with self._ptz_lock:
            if self._ptz_opener is None:
                pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
                pm.add_password(None, f"http://{self._cam_ip}/", self._cam_user, self._cam_pass)
                self._ptz_opener = urllib.request.build_opener(
                    urllib.request.HTTPDigestAuthHandler(pm)
                )
            return self._ptz_opener

    def _ptz_dahua(self, action: str, code: str) -> bool:
        """Dahua HTTP CGI PTZ — gebruikt Digest authentication."""
        url = (
            f"http://{self._cam_ip}/cgi-bin/ptz.cgi"
            f"?action={action}&channel=1&code={code}"
            f"&arg1=0&arg2={_PTZ_SPEED}&arg3=0"
        )
        opener = self._get_ptz_opener()
        try:
            opener.open(url, timeout=1.5)
            return True
        except urllib.error.HTTPError as e:
            print(f"[PTZ Dahua] HTTP {e.code}: {url}")
            return False

    def _ptz_hikvision(self, action: str, code: str) -> bool:
        """Hikvision ISAPI PTZ via XML/PUT."""
        # Map codes naar Hikvision pan/tilt/zoom waarden
        speed = _PTZ_SPEED * 10  # 0-80
        mapping = {
            "Up":        {"pan": 0,      "tilt": speed,  "zoom": 0},
            "Down":      {"pan": 0,      "tilt": -speed, "zoom": 0},
            "Left":      {"pan": -speed, "tilt": 0,      "zoom": 0},
            "Right":     {"pan": speed,  "tilt": 0,      "zoom": 0},
            "ZoomTele":  {"pan": 0,      "tilt": 0,      "zoom": speed},
            "ZoomWide":  {"pan": 0,      "tilt": 0,      "zoom": -speed},
            "FocusFar":  {"pan": 0,      "tilt": 0,      "zoom": 0},
            "FocusNear": {"pan": 0,      "tilt": 0,      "zoom": 0},
        }
        vals = mapping.get(code, {"pan": 0, "tilt": 0, "zoom": 0})
        if action == "stop":
            vals = {"pan": 0, "tilt": 0, "zoom": 0}

        import base64
        url  = f"http://{self._cam_ip}/ISAPI/PTZ/channels/1/continuous"
        body = (
            f'<PTZData><pan>{vals["pan"]}</pan>'
            f'<tilt>{vals["tilt"]}</tilt>'
            f'<zoom>{vals["zoom"]}</zoom></PTZData>'
        ).encode()
        creds = base64.b64encode(f"{self._cam_user}:{self._cam_pass}".encode()).decode()
        req = urllib.request.Request(url, data=body, method="PUT")
        req.add_header("Authorization", f"Basic {creds}")
        req.add_header("Content-Type", "application/xml")
        try:
            urllib.request.urlopen(req, timeout=1.5)
            return True
        except Exception as e:
            print(f"[PTZ Hikvision] {e}")
            return False

    # ------------------------------------------------------------------
    # HTTP server + FFmpeg
    # ------------------------------------------------------------------

    def start(self):
        proxy_self = self

        class Handler(_MjpegHandler):
            proxy = proxy_self

        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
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

    def get_frame_jpeg(self):
        with self._lock:
            return self._latest_jpeg

    def get_placeholder_jpeg(self):
        return self._placeholder or b""

    def read_chunk(self, size: int):
        if self._stopping or not self._ffmpeg or not self._ffmpeg.stdout:
            return None
        try:
            data = self._ffmpeg.stdout.read(size)
            return data if data else None
        except Exception:
            return None

    def stop(self):
        self._stopping = True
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
        if self._server:
            try:
                self._server.shutdown()
            except Exception:
                pass
        self._server = None


class StreamManager(QObject):
    """Beheert RTSP -> MJPEG proxy instanties."""

    def __init__(self, ffmpeg_path: str = "ffmpeg"):
        super().__init__()
        self._ffmpeg_path = ffmpeg_path
        self._proxies: Dict[str, RtspProxy] = {}

    def get_proxy_url(self, rtsp_url: str) -> str:
        if rtsp_url in self._proxies:
            return self._proxies[rtsp_url].proxy_url
        port = self._find_free_port()
        if port is None:
            return ""
        proxy = RtspProxy(rtsp_url, port, self._ffmpeg_path)
        proxy.start()
        self._proxies[rtsp_url] = proxy
        print(f"[StreamManager] RTSP proxy: {rtsp_url.split('@')[-1]} -> http://127.0.0.1:{port}/")
        return proxy.proxy_url

    def stop_proxy(self, rtsp_url: str) -> None:
        proxy = self._proxies.pop(rtsp_url, None)
        if proxy:
            proxy.stop()

    def stop_all(self) -> None:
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
