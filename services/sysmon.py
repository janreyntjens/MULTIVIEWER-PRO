"""
System Monitor Plugin - Live CPU/GPU/RAM/Network dashboard
"""
import json, socket, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

_SYSMON_PORT_START = 9240
_SYSMON_PORT_END   = 9249

_DASHBOARD_HTML = r"""<!DOCTYPE html>
<html><head>
<meta charset="UTF-8">
<style>
  *{margin:0;padding:0;box-sizing:border-box;}
  body{background:#0b0b0b;color:#eee;font-family:'Segoe UI',sans-serif;padding:12px;overflow:auto;min-height:100vh;}
  h3{font-size:10px;color:#555;text-transform:uppercase;letter-spacing:1px;margin:10px 0 5px;}
  h3:first-child{margin-top:0;}
  .row{display:flex;align-items:center;gap:8px;margin-bottom:4px;}
  .lbl{font-size:11px;color:#aaa;min-width:90px;white-space:nowrap;}
  .track{flex:1;background:#1a1a1a;border-radius:3px;height:14px;overflow:hidden;}
  .fill{height:100%;border-radius:3px;transition:width .6s ease;}
  .val{font-size:11px;color:#ccc;min-width:38px;text-align:right;font-variant-numeric:tabular-nums;}
  .cpu-fill{background:linear-gradient(90deg,#0066cc,#00d5ff);}
  .gpu-fill{background:linear-gradient(90deg,#006633,#00ff88);}
  .ram-fill{background:linear-gradient(90deg,#663300,#ff9500);}
  .in-fill {background:linear-gradient(90deg,#4a0066,#c880ff);}
  .out-fill{background:linear-gradient(90deg,#660033,#ff3366);}
  .sep{border:none;border-top:1px solid #1a1a1a;margin:8px 0;}
  #status{font-size:10px;color:#333;margin-top:8px;}
</style>
</head><body>
  <div id="dash">Loading...</div>
  <div id="status"></div>
<script>
let built = false;
const MAX_NET_MBPS = 1000; // 1 Gbps reference

function barHTML(id, cssClass){
  return '<div class="track"><div id="'+id+'-bar" class="fill '+cssClass+'" style="width:0%"></div></div>';
}
function rowHTML(id, label, cssClass){
  return '<div class="row">'
    + '<div class="lbl">'+label+'</div>'
    + barHTML(id, cssClass)
    + '<div id="'+id+'-val" class="val">-</div>'
  + '</div>';
}
function setBar(id, pct, valStr){
  const b = document.getElementById(id+'-bar');
  const v = document.getElementById(id+'-val');
  if(b) b.style.width = Math.min(100,Math.max(0,pct)) + '%';
  if(v) v.textContent = valStr;
}
function fmt(mbps){ return mbps >= 1000 ? (mbps/1000).toFixed(2)+'G' : mbps.toFixed(1)+'M'; }

function buildDash(d){
  let html = '';
  // CPU (totaal alleen)
  html += '<h3>CPU</h3>' + rowHTML('cpu','Total','cpu-fill');
  // GPU
  html += '<h3>GPU</h3>';
  (d.gpus||[]).forEach((g,i)=>{
    html += rowHTML('gpu'+i, g.name.substring(0,16), 'gpu-fill');
    if(g.mem_total>0) html += rowHTML('vram'+i,'VRAM','gpu-fill');
  });
  if(!(d.gpus||[]).length) html += '<div style="color:#555;font-size:11px;margin-bottom:4px">GPU not available</div>';
  // RAM
  html += '<h3>Memory</h3>' + rowHTML('ram','RAM','ram-fill');
  // Network
  html += '<h3>Network</h3>';
  (d.net||[]).forEach((n,i)=>{
    html += rowHTML('ni'+i, n.name+' \u2193', 'in-fill');
    html += rowHTML('no'+i, n.name+' \u2191', 'out-fill');
  });
  document.getElementById('dash').innerHTML = html;
  built = true;
}

function updateDash(d){
  if(!built){ buildDash(d); return; }
  if(d.cpu_total!==undefined) setBar('cpu', d.cpu_total, d.cpu_total.toFixed(0)+'%');
  (d.gpus||[]).forEach((g,i)=>{
    setBar('gpu'+i, g.load, g.load.toFixed(0)+'%');
    if(g.mem_total>0) setBar('vram'+i, g.mem_used/g.mem_total*100, g.mem_used+'/'+ g.mem_total+'M');
  });
  if(d.ram) setBar('ram', d.ram.pct, (d.ram.used/1024).toFixed(1)+'/'+(d.ram.total/1024).toFixed(1)+'GB');
  (d.net||[]).forEach((n,i)=>{
    setBar('ni'+i, n.recv_mbps/MAX_NET_MBPS*100, fmt(n.recv_mbps)+'bps');
    setBar('no'+i, n.sent_mbps/MAX_NET_MBPS*100, fmt(n.sent_mbps)+'bps');
  });
  document.getElementById('status').textContent = new Date().toLocaleTimeString();
}

async function refresh(){
  try{
    const r = await fetch('/stats');
    const d = await r.json();
    if(!built) buildDash(d); else updateDash(d);
  } catch(e){ document.getElementById('status').textContent = 'Error: '+e; }
}
refresh();
setInterval(refresh, 1000);
</script>
</body></html>"""


class _SysmonHandler(BaseHTTPRequestHandler):
    monitor = None
    def log_message(self, *args): pass
    def do_GET(self):
        if self.path == "/" or self.path.startswith("/?"):
            self.send_response(200); self.send_header("Content-Type","text/html;charset=utf-8"); self.end_headers()
            self.wfile.write(_DASHBOARD_HTML.encode("utf-8"))
        elif self.path == "/stats":
            stats = type(self).monitor.get_stats() if type(self).monitor else {}
            self.send_response(200); self.send_header("Content-Type","application/json")
            self.send_header("Cache-Control","no-cache"); self.end_headers()
            self.wfile.write(json.dumps(stats).encode())
        else:
            self.send_response(404); self.end_headers()


class SysmonServer:
    def __init__(self):
        self.proxy_url = ""
        self._server = None
        self._last_net = {}
        self._last_net_time = 0.0
        self._stable_nics = []   # Vaste lijst van actieve adapters

    def start(self) -> str:
        port = self._find_free_port()
        if port is None: return ""
        monitor_self = self
        class Handler(_SysmonHandler): monitor = monitor_self
        self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.proxy_url = f"http://127.0.0.1:{port}/"
        # Initialiseer vaste adapterlijst eenmalig
        self._stable_nics = self._detect_active_nics()
        print(f"[SysmonServer] {self.proxy_url} | NICs: {self._stable_nics}")
        return self.proxy_url

    def stop(self):
        if self._server:
            try: self._server.shutdown()
            except Exception: pass
        self._server = None

    def _detect_active_nics(self):
        """Vaste lijst van adapters met een IPv4 adres (eenmalig bij startup)."""
        if not HAS_PSUTIL: return []
        addrs = psutil.net_if_addrs()
        result = []
        for nic, addr_list in sorted(addrs.items()):
            for addr in addr_list:
                if addr.family == socket.AF_INET and not addr.address.startswith("127."):
                    result.append(nic)
                    break
        return result

    def get_stats(self) -> dict:
        if not HAS_PSUTIL: return {"error": "psutil not installed"}
        stats = {}
        # CPU (totaal only)
        stats["cpu_total"] = psutil.cpu_percent(interval=None)
        # RAM
        m = psutil.virtual_memory()
        stats["ram"] = {"pct": m.percent, "used": round(m.used/1024/1024), "total": round(m.total/1024/1024)}
        # GPU
        stats["gpus"] = self._get_gpu_stats()
        # Network (stabiele lijst — geen verschijnen/verdwijnen)
        stats["net"] = self._get_net_stats()
        return stats

    def _get_gpu_stats(self):
        try:
            r = subprocess.run(["nvidia-smi","--query-gpu=name,utilization.gpu,memory.used,memory.total",
                                "--format=csv,noheader,nounits"],capture_output=True,text=True,timeout=2)
            if r.returncode != 0: return []
            gpus = []
            for line in r.stdout.strip().splitlines():
                p = [x.strip() for x in line.split(",")]
                if len(p)==4:
                    gpus.append({"name":p[0],"load":float(p[1]),"mem_used":int(p[2]),"mem_total":int(p[3])})
            return gpus
        except Exception: return []

    def _get_net_stats(self):
        if not self._stable_nics: return []
        try:
            now = time.monotonic()
            counters = psutil.net_io_counters(pernic=True)
            dt = max(0.1, now - self._last_net_time) if self._last_net_time else 1.0
            result = []
            for nic in self._stable_nics:
                s = counters.get(nic)
                if not s: continue
                prev = self._last_net.get(nic)
                sent_mbps = max(0, (s.bytes_sent - prev[0]) / dt / 125_000) if prev else 0
                recv_mbps = max(0, (s.bytes_recv - prev[1]) / dt / 125_000) if prev else 0
                self._last_net[nic] = (s.bytes_sent, s.bytes_recv)
                result.append({"name": nic[:12], "sent_mbps": round(sent_mbps,2), "recv_mbps": round(recv_mbps,2)})
            self._last_net_time = now
            return result
        except Exception: return []

    def _find_free_port(self):
        for port in range(_SYSMON_PORT_START, _SYSMON_PORT_END+1):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try: s.bind(("127.0.0.1", port)); return port
                except OSError: continue
        return None
