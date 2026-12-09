"""
System Monitor Plugin
Serveert een lokale HTTP-dashboard met live CPU, GPU, RAM en netwerk-statistieken.
Ontworpen voor monitoring van NDI-belasting.
"""

import json
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

_SYSMON_PORT_START = 9240
_SYSMON_PORT_END   = 9249
_UPDATE_INTERVAL   = 1.0  # seconden

_DASHBOARD_HTML = r"""<!DOCTYPE html>
<html><head>
<meta charset="UTF-8">
<style>
  *{margin:0;padding:0;box-sizing:border-box;}
  body{background:#0b0b0b;color:#eee;font-family:'Segoe UI',sans-serif;
       padding:12px;overflow:auto;min-height:100vh;}
  h3{font-size:11px;color:#555;text-transform:uppercase;letter-spacing:1px;
     margin-bottom:6px;margin-top:12px;}
  h3:first-child{margin-top:0;}
  .bar-row{display:flex;align-items:center;gap:8px;margin-bottom:4px;}
  .bar-label{font-size:11px;color:#aaa;min-width:90px;white-space:nowrap;overflow:hidden;}
  .bar-track{flex:1;background:#1a1a1a;border-radius:3px;height:14px;overflow:hidden;}
  .bar-fill{height:100%;border-radius:3px;transition:width .4s;}
  .bar-val{font-size:11px;color:#ccc;min-width:38px;text-align:right;font-variant-numeric:tabular-nums;}
  .cpu-fill{background:linear-gradient(90deg,#0066cc,#00d5ff);}
  .gpu-fill{background:linear-gradient(90deg,#006633,#00ff88);}
  .ram-fill{background:linear-gradient(90deg,#663300,#ff9500);}
  .net-in{background:linear-gradient(90deg,#4a0066,#c880ff);}
  .net-out{background:linear-gradient(90deg,#660033,#ff3366);}
  .sep{border:none;border-top:1px solid #1a1a1a;margin:10px 0;}
  .badge{display:inline-block;padding:1px 6px;border-radius:3px;font-size:10px;
         background:#1a1a2a;border:1px solid #333;color:#666;margin-right:4px;}
  #status{font-size:10px;color:#444;margin-top:8px;}
</style>
</head><body>
  <h3>CPU</h3>
  <div id="cpu-rows"></div>
  <hr class="sep">
  <h3>GPU</h3>
  <div id="gpu-rows"></div>
  <hr class="sep">
  <h3>Memory</h3>
  <div id="ram-rows"></div>
  <hr class="sep">
  <h3>Network</h3>
  <div id="net-rows"></div>
  <div id="status">Connecting...</div>

<script>
function bar(label, pct, cssClass, valStr){
  pct = Math.min(100, Math.max(0, pct));
  return '<div class="bar-row">'
    + '<div class="bar-label">' + label + '</div>'
    + '<div class="bar-track"><div class="bar-fill ' + cssClass + '" style="width:' + pct + '%"></div></div>'
    + '<div class="bar-val">' + valStr + '</div>'
    + '</div>';
}
function fmt(mbps){ return mbps >= 1000 ? (mbps/1000).toFixed(1)+'Gbps' : mbps.toFixed(1)+'Mbps'; }

async function refresh(){
  try{
    const r = await fetch('/stats');
    const d = await r.json();
    
    // CPU
    let cpuHtml = '';
    if(d.cpu_total !== undefined)
      cpuHtml += bar('Total', d.cpu_total, 'cpu-fill', d.cpu_total.toFixed(0)+'%');
    (d.cpu_cores||[]).forEach((v,i)=>{
      cpuHtml += bar('Core '+i, v, 'cpu-fill', v.toFixed(0)+'%');
    });
    document.getElementById('cpu-rows').innerHTML = cpuHtml;
    
    // GPU
    let gpuHtml = '';
    (d.gpus||[]).forEach(g=>{
      gpuHtml += bar(g.name.substring(0,18), g.load, 'gpu-fill', g.load.toFixed(0)+'%');
      if(g.mem_total>0){
        const mp = g.mem_used/g.mem_total*100;
        gpuHtml += bar('VRAM', mp, 'gpu-fill', g.mem_used+'/'+ g.mem_total+'MB');
      }
    });
    if(!gpuHtml) gpuHtml = '<div class="bar-row" style="color:#555;font-size:11px">GPU info niet beschikbaar</div>';
    document.getElementById('gpu-rows').innerHTML = gpuHtml;
    
    // RAM
    let ramHtml = '';
    if(d.ram) ramHtml = bar('RAM', d.ram.pct, 'ram-fill',
        (d.ram.used/1024).toFixed(1)+'/'+(d.ram.total/1024).toFixed(1)+'GB');
    document.getElementById('ram-rows').innerHTML = ramHtml;
    
    // Network
    let netHtml = '';
    (d.net||[]).forEach(n=>{
      netHtml += bar(n.name+' ↓', Math.min(100, n.recv_mbps/10*100), 'net-in', fmt(n.recv_mbps));
      netHtml += bar(n.name+' ↑', Math.min(100, n.sent_mbps/10*100), 'net-out', fmt(n.sent_mbps));
    });
    if(!netHtml) netHtml = '<div style="color:#555;font-size:11px">Geen netwerkverkeer</div>';
    document.getElementById('net-rows').innerHTML = netHtml;
    
    document.getElementById('status').textContent = 'Updated: '+new Date().toLocaleTimeString();
  }catch(e){
    document.getElementById('status').textContent = 'Error: '+e;
  }
}
refresh();
setInterval(refresh, 1000);
</script>
</body></html>"""


class _SysmonHandler(BaseHTTPRequestHandler):
    monitor: "SysmonServer" = None

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/?"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(_DASHBOARD_HTML.encode("utf-8"))
        elif self.path == "/stats":
            stats = type(self).monitor.get_stats() if type(self).monitor else {}
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(json.dumps(stats).encode())
        else:
            self.send_response(404)
            self.end_headers()


class SysmonServer:
    """
    Serveert een live systeem-monitor dashboard als lokale webpagina.
    Gebruik: url = sysmon.start()  →  laad in een Multiviewer tile.
    """

    def __init__(self):
        self.proxy_url: str = ""
        self._server: Optional[ThreadingHTTPServer] = None
        self._last_net_bytes: dict = {}
        self._last_net_time: float = 0.0

    def start(self) -> str:
        port = self._find_free_port()
        if port is None:
            return ""
        monitor_self = self

        class Handler(_SysmonHandler):
            monitor = monitor_self

        self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.proxy_url = f"http://127.0.0.1:{port}/"
        print(f"[SysmonServer] Dashboard: {self.proxy_url}")
        return self.proxy_url

    def stop(self):
        if self._server:
            try:
                self._server.shutdown()
            except Exception:
                pass
        self._server = None

    def get_stats(self) -> dict:
        stats: dict = {}
        if not HAS_PSUTIL:
            return {"error": "psutil not installed"}

        # CPU
        stats["cpu_total"] = psutil.cpu_percent(interval=None)
        stats["cpu_cores"] = psutil.cpu_percent(percpu=True)

        # RAM
        m = psutil.virtual_memory()
        stats["ram"] = {
            "pct":   m.percent,
            "used":  round(m.used / 1024 / 1024),
            "total": round(m.total / 1024 / 1024),
        }

        # GPU via nvidia-smi
        stats["gpus"] = self._get_gpu_stats()

        # Netwerk bandbreedte
        stats["net"] = self._get_net_stats()

        return stats

    def _get_gpu_stats(self) -> list:
        try:
            r = subprocess.run(
                ["nvidia-smi",
                 "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2
            )
            if r.returncode != 0:
                return []
            gpus = []
            for line in r.stdout.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) == 4:
                    gpus.append({
                        "name":      parts[0],
                        "load":      float(parts[1]),
                        "mem_used":  int(parts[2]),
                        "mem_total": int(parts[3]),
                    })
            return gpus
        except Exception:
            return []

    def _get_net_stats(self) -> list:
        """Bereken Mbps per actieve netwerkinterface op basis van delta."""
        try:
            now = time.monotonic()
            counters = psutil.net_io_counters(pernic=True)
            dt = now - self._last_net_time if self._last_net_time else 1.0
            result = []

            for nic, stats in counters.items():
                # Sla loopback en inactieve adapters over
                if nic.lower() in ("lo", "loopback") or stats.bytes_sent + stats.bytes_recv == 0:
                    continue
                prev = self._last_net_bytes.get(nic)
                if prev and dt > 0:
                    sent_mbps = (stats.bytes_sent - prev[0]) / dt / 125_000
                    recv_mbps = (stats.bytes_recv - prev[1]) / dt / 125_000
                    if sent_mbps > 0.01 or recv_mbps > 0.01:
                        result.append({
                            "name":      nic[:12],
                            "sent_mbps": round(max(0, sent_mbps), 2),
                            "recv_mbps": round(max(0, recv_mbps), 2),
                        })
                self._last_net_bytes[nic] = (stats.bytes_sent, stats.bytes_recv)

            self._last_net_time = now
            return result
        except Exception:
            return []

    def _find_free_port(self) -> Optional[int]:
        for port in range(_SYSMON_PORT_START, _SYSMON_PORT_END + 1):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    continue
        return None
