"""
Stream Manager - RTSP -> MJPEG proxy met PTZ overlay
"""
import os, re, socket, subprocess, threading
import urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, Optional
from urllib.parse import parse_qs, urlparse
from PySide6.QtCore import QObject

_PORT_START = 9150
_PORT_END   = 9199
_PTZ_SPEED  = 1

_VIEWER_HTML = b"""<!DOCTYPE html>
<html><head>
<style>
  *{margin:0;padding:0;box-sizing:border-box;}
  body{background:#111;width:100vw;height:100vh;overflow:hidden;
       display:flex;align-items:center;justify-content:center;}
  #stream{max-width:100%;max-height:100%;object-fit:contain;display:none;pointer-events:none;}
  #msg{color:#aaa;font-family:sans-serif;font-size:14px;text-align:center;}
  #ptz{position:fixed;bottom:10px;left:10px;background:rgba(0,0,0,.82);
       border-radius:8px;padding:8px;opacity:0;pointer-events:none;
       transition:opacity .2s;z-index:999999;}
  #ptz.visible{opacity:1;pointer-events:all;}
  .pg{display:grid;grid-template-columns:repeat(3,36px);gap:3px;margin-bottom:5px;}
  .pf{display:flex;gap:4px;margin-top:3px;}
  .pb{background:rgba(255,255,255,.13);color:#eee;border:1px solid rgba(255,255,255,.25);
      border-radius:5px;width:36px;height:32px;cursor:pointer;font-size:14px;
      display:flex;align-items:center;justify-content:center;user-select:none;}
  .pb:hover{background:rgba(0,213,255,.4);border-color:#00d5ff;color:#fff;}
  .pb:active{background:rgba(0,213,255,.65);}
  .pb.lbl{font-size:9px;color:#888;background:transparent;border:none;cursor:default;}
  .pf-grp{flex:1;display:flex;flex-direction:column;gap:2px;align-items:center;}
  .pf-lbl{font-size:9px;color:#888;}
  .pf-row{display:flex;gap:3px;}
</style>
</head><body>
  <img id="stream" src="/stream"
       onload="this.style.display='block';document.getElementById('msg').style.display='none';"
       onerror="setTimeout(()=>{this.src='/stream?t='+Date.now();},2000);">
  <div id="msg">&#9654; Connecting to stream...</div>
  <div id="ptz">
    <div class="pg">
      <div></div><div class="pb" data-code="Up">&#9650;</div><div></div>
      <div class="pb" data-code="Left">&#9664;</div>
      <div class="pb lbl">PTZ</div>
      <div class="pb" data-code="Right">&#9654;</div>
      <div></div><div class="pb" data-code="Down">&#9660;</div><div></div>
    </div>
    <div class="pf">
      <div class="pf-grp"><div class="pf-lbl">Zoom</div>
        <div class="pf-row">
          <div class="pb" data-code="ZoomTele" style="width:30px">Z+</div>
          <div class="pb" data-code="ZoomWide" style="width:30px">Z-</div>
        </div></div>
      <div class="pf-grp"><div class="pf-lbl">Focus</div>
        <div class="pf-row">
          <div class="pb" data-code="FocusFar"  style="width:30px">F+</div>
          <div class="pb" data-code="FocusNear" style="width:30px">F-</div>
        </div></div>
      <div class="pf-grp"><div class="pf-lbl">Iris</div>
        <div class="pf-row">
          <div class="pb" data-code="IrisOpen"  style="width:30px">I+</div>
          <div class="pb" data-code="IrisClose" style="width:30px">I-</div>
        </div></div>
    </div>
  </div>
  <script>
    const overlay = document.getElementById('ptz');
    let activeCode = null, hideTimer = null;
    function showOverlay(){
      overlay.classList.add('visible');
      clearTimeout(hideTimer);
      hideTimer = setTimeout(hideOverlay, 3000);
    }
    function hideOverlay(){
      if(activeCode) return;
      overlay.classList.remove('visible');
    }
    document.addEventListener('mousemove', showOverlay);
    document.addEventListener('mouseleave', ()=>{ clearTimeout(hideTimer); hideOverlay(); stopPtz(); });
    // Zoom/Focus/Iris: pulse mode (auto-stop na 150ms voor nauwkeurige controle)
    const PULSE_CODES = ['ZoomTele','ZoomWide','FocusFar','FocusNear','IrisOpen','IrisClose'];
    let pulseTimer = null;

    document.querySelectorAll('.pb[data-code]').forEach(btn=>{
      btn.addEventListener('mousedown', e=>{
        activeCode = btn.dataset.code;
        clearTimeout(hideTimer);
        if(PULSE_CODES.includes(activeCode)){
          // Pulse: start, automatisch stop na 150ms
          fetch('/ptz?action=start&code='+activeCode).catch(()=>{});
          clearTimeout(pulseTimer);
          pulseTimer = setTimeout(()=>{
            fetch('/ptz?action=stop&code='+activeCode).catch(()=>{});
            activeCode = null;
            hideTimer = setTimeout(hideOverlay, 2000);
          }, 150);
        } else {
          // Pan/Tilt: continu zolang ingedrukt
          fetch('/ptz?action=start&code='+activeCode).catch(()=>{});
        }
        e.preventDefault();
      });
      btn.addEventListener('mouseup', ()=>{
        if(!PULSE_CODES.includes(btn.dataset.code)) stopPtz();
      });
      btn.addEventListener('mouseleave', ()=>{
        if(!PULSE_CODES.includes(btn.dataset.code) && activeCode===btn.dataset.code) stopPtz();
      });
    });
    document.addEventListener('mouseup', ()=>stopPtz());
    function stopPtz(){
      if(!activeCode) return;
      clearTimeout(pulseTimer);
      fetch('/ptz?action=stop&code='+activeCode).catch(()=>{});
      activeCode = null;
      hideTimer = setTimeout(hideOverlay, 2000);
    }
  </script>
</body></html>"""


class _MjpegHandler(BaseHTTPRequestHandler):
    proxy = None
    def log_message(self, *args): pass

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/?"):
            self.send_response(200); self.send_header("Content-Type","text/html"); self.end_headers()
            self.wfile.write(_VIEWER_HTML)
        elif self.path.startswith("/stream"):
            self.send_response(200)
            self.send_header("Content-Type","multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control","no-cache"); self.end_headers()
            self._serve_mjpeg()
        elif self.path.startswith("/ptz"):
            self._handle_ptz()
        else:
            self.send_response(404); self.end_headers()

    def _serve_mjpeg(self):
        proxy = type(self).proxy
        if not proxy: return
        buf = b""; sent_placeholder = False
        while not proxy._stopping:
            chunk = proxy.read_chunk(4096)
            if chunk is None:
                if not sent_placeholder:
                    ph = proxy.get_placeholder_jpeg()
                    if ph:
                        try:
                            self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + ph + b"\r\n")
                            sent_placeholder = True
                        except (BrokenPipeError, ConnectionResetError, OSError): break
                import time as _t; _t.sleep(0.05)
                continue
            sent_placeholder = False
            buf += chunk
            start = buf.find(b"\xff\xd8")
            end   = buf.find(b"\xff\xd9", start if start != -1 else 0)
            if start != -1 and end != -1 and end > start:
                frame = buf[start:end+2]; buf = buf[end+2:]
                # Buffer laatste frame voor PresetNdiCompositor
                type(self).proxy._latest_jpeg = frame
                try:
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n")
                except (BrokenPipeError, ConnectionResetError, OSError): break

    def _handle_ptz(self):
        parsed = urlparse("http://dummy" + self.path)
        params = parse_qs(parsed.query)
        action = params.get("action", ["start"])[0]
        code   = params.get("code",   [""])[0]
        ok = type(self).proxy.send_ptz(action, code) if type(self).proxy and code else False
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Access-Control-Allow-Origin","*"); self.end_headers()
        self.wfile.write(b'{"ok":true}' if ok else b'{"ok":false}')


class RtspProxy:
    def __init__(self, rtsp_url, port, ffmpeg_path):
        self.rtsp_url = rtsp_url; self.port = port
        self.proxy_url = f"http://127.0.0.1:{port}/"
        self._ffmpeg_path = ffmpeg_path
        self._stopping = False; self._server = None; self._ffmpeg = None
        self._latest_jpeg = None; self._placeholder = None
        self._lock = threading.Lock(); self._ptz_opener = None; self._ptz_lock = threading.Lock()
        self._init_placeholder(); self._parse_camera_info()

    def _init_placeholder(self):
        try:
            from PIL import Image; import io
            img = Image.new("RGB", (640,360), (17,17,17))
            buf = io.BytesIO(); img.save(buf, format="JPEG", quality=50)
            self._placeholder = buf.getvalue()
        except Exception: pass

    def _parse_camera_info(self):
        m = re.match(r"rtsp://([^:@]+):([^@]+)@(\d+\.\d+\.\d+\.\d+)", self.rtsp_url)
        self._cam_user = m.group(1) if m else ""
        self._cam_pass = m.group(2) if m else ""
        self._cam_ip   = m.group(3) if m else ""
        u = self.rtsp_url.lower()
        if "realmonitor" in u: self._cam_brand = "dahua"
        elif "streaming/channels" in u: self._cam_brand = "hikvision"
        elif "axis-media" in u: self._cam_brand = "axis"
        else: self._cam_brand = "dahua"  # Dahua als generieke fallback

    def send_ptz(self, action, code):
        if not self._cam_ip or not self._cam_user: return False
        try:
            if self._cam_brand in ("dahua","generic","axis"):
                return self._ptz_dahua(action, code)
            elif self._cam_brand == "hikvision":
                return self._ptz_hikvision(action, code)
        except Exception as e:
            print(f"[PTZ] {e}"); return False
        return False

    def _get_ptz_opener(self):
        with self._ptz_lock:
            if self._ptz_opener is None:
                pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
                pm.add_password(None, f"http://{self._cam_ip}/", self._cam_user, self._cam_pass)
                self._ptz_opener = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(pm))
            return self._ptz_opener

    def _ptz_dahua(self, action, code):
        url = f"http://{self._cam_ip}/cgi-bin/ptz.cgi?action={action}&channel=1&code={code}&arg1=0&arg2={_PTZ_SPEED}&arg3=0"
        try: self._get_ptz_opener().open(url, timeout=1.5); return True
        except Exception as e: print(f"[PTZ Dahua] {e}"); return False

    def _ptz_hikvision(self, action, code):
        import base64
        spd = _PTZ_SPEED * 10
        mp = {"Up":(0,spd,0),"Down":(0,-spd,0),"Left":(-spd,0,0),"Right":(spd,0,0),
              "ZoomTele":(0,0,spd),"ZoomWide":(0,0,-spd)}
        p,t,z = mp.get(code,(0,0,0)) if action=="start" else (0,0,0)
        body = f"<PTZData><pan>{p}</pan><tilt>{t}</tilt><zoom>{z}</zoom></PTZData>".encode()
        creds = base64.b64encode(f"{self._cam_user}:{self._cam_pass}".encode()).decode()
        req = urllib.request.Request(f"http://{self._cam_ip}/ISAPI/PTZ/channels/1/continuous", data=body, method="PUT")
        req.add_header("Authorization", f"Basic {creds}"); req.add_header("Content-Type","application/xml")
        try: urllib.request.urlopen(req, timeout=1.5); return True
        except Exception as e: print(f"[PTZ Hikvision] {e}"); return False

    def start(self):
        proxy_self = self
        class Handler(_MjpegHandler): proxy = proxy_self
        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        threading.Thread(target=self._start_ffmpeg, daemon=True).start()

    def _start_ffmpeg(self):
        cmd = [self._ffmpeg_path,"-loglevel","quiet","-rtsp_transport","tcp","-hwaccel","none",
               "-i",self.rtsp_url,"-vf","fps=15","-f","mjpeg","-q:v","5","pipe:1"]
        try:
            self._ffmpeg = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)
        except Exception as e: print(f"[StreamManager] FFmpeg: {e}")

    def get_frame_jpeg(self): 
        with self._lock: return self._latest_jpeg

    def get_placeholder_jpeg(self): 
        return self._placeholder or b""

    def read_chunk(self, size):
        if self._stopping or not self._ffmpeg or not self._ffmpeg.stdout: return None
        try:
            data = self._ffmpeg.stdout.read(size); return data if data else None
        except Exception: return None

    def stop(self):
        self._stopping = True
        if self._ffmpeg:
            try: self._ffmpeg.stdout.close()
            except Exception: pass
            if self._ffmpeg.poll() is None:
                self._ffmpeg.terminate()
                try: self._ffmpeg.wait(timeout=2)
                except subprocess.TimeoutExpired: self._ffmpeg.kill()
        self._ffmpeg = None
        if self._server:
            try: self._server.shutdown()
            except Exception: pass
        self._server = None


class StreamManager(QObject):
    def __init__(self, ffmpeg_path="ffmpeg"):
        super().__init__()
        self._ffmpeg_path = ffmpeg_path
        self._proxies: Dict[str, RtspProxy] = {}

    def get_proxy_url(self, rtsp_url):
        if rtsp_url in self._proxies: return self._proxies[rtsp_url].proxy_url
        port = self._find_free_port()
        if port is None: return ""
        proxy = RtspProxy(rtsp_url, port, self._ffmpeg_path)
        proxy.start()
        self._proxies[rtsp_url] = proxy
        print(f"[StreamManager] RTSP: {rtsp_url.split('@')[-1]} -> http://127.0.0.1:{port}/")
        return proxy.proxy_url

    def stop_proxy(self, rtsp_url):
        p = self._proxies.pop(rtsp_url, None)
        if p: p.stop()

    def stop_all(self):
        for p in list(self._proxies.values()): p.stop()
        self._proxies.clear()

    def _find_free_port(self):
        for port in range(_PORT_START, _PORT_END+1):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try: s.bind(("127.0.0.1", port)); return port
                except OSError: continue
        return None

