"""System Monitor Plugin - Live dashboard met sparklines"""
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
  body{background:#0b0b0b;color:#eee;font-family:'Segoe UI',sans-serif;padding:12px;overflow:auto;}
  h3{font-size:10px;color:#555;text-transform:uppercase;letter-spacing:1px;margin:10px 0 5px;}
  h3:first-child{margin-top:0;}
  .row{display:flex;align-items:center;gap:8px;margin-bottom:3px;cursor:pointer;}
  .row:hover .lbl{color:#fff;}
  .lbl{font-size:11px;color:#aaa;min-width:90px;white-space:nowrap;transition:color .2s;}
  .track{flex:1;background:#1a1a1a;border-radius:3px;height:14px;overflow:hidden;}
  .fill{height:100%;border-radius:3px;transition:width .6s ease;}
  .val{font-size:11px;color:#ccc;min-width:60px;text-align:right;font-variant-numeric:tabular-nums;}
  .cpu-fill{background:linear-gradient(90deg,#0066cc,#00d5ff);}
  .gpu-fill{background:linear-gradient(90deg,#006633,#00ff88);}
  .ram-fill{background:linear-gradient(90deg,#663300,#ff9500);}
  .in-fill {background:linear-gradient(90deg,#4a0066,#c880ff);}
  .out-fill{background:linear-gradient(90deg,#660033,#ff3366);}
  .sep{border:none;border-top:1px solid #1a1a1a;margin:8px 0;}
  .spark-wrap{display:none;margin-bottom:6px;padding:4px 0 0 90px;}
  .spark-wrap.open{display:block;}
  canvas{width:100%;height:40px;background:#111;border-radius:3px;}
  #status{font-size:10px;color:#333;margin-top:8px;}
  #ctrl{display:flex;gap:6px;margin-bottom:10px;}
  .cbtn{background:#1a1a1a;border:1px solid #333;color:#888;border-radius:4px;
        padding:3px 10px;font-size:10px;cursor:pointer;}
  .cbtn:hover{border-color:#00d5ff;color:#fff;}
</style>
</head><body>
  <div id="ctrl">
    <button class="cbtn" onclick="expandAll()">Expand All</button>
    <button class="cbtn" onclick="collapseAll()">Collapse All</button>
  </div>
  <div id="dash">Loading...</div>
  <div id="status"></div>
<script>
const HIST = 60;
const hist = {};

function getH(key){ if(!hist[key]){hist[key]=[];} return hist[key]; }
function pushH(key, v){ const h=getH(key); h.push(v); if(h.length>HIST) h.shift(); }

function sparkId(id){ return 'spark-'+id; }

function drawSpark(canvasId, key, color){
  const c = document.getElementById(canvasId);
  if(!c) return;
  const ctx = c.getContext('2d');
  const W = c.offsetWidth||200, H = 40;
  c.width = W; c.height = H;
  ctx.clearRect(0,0,W,H);
  const data = getH(key);
  if(data.length<2) return;
  const mx = Math.max(...data, 1);
  ctx.beginPath();
  ctx.strokeStyle = color; ctx.lineWidth = 1.5;
  ctx.shadowColor = color; ctx.shadowBlur = 4;
  data.forEach((v,i)=>{
    const x = i/(data.length-1)*W;
    const y = H - v/mx*(H-2) - 1;
    i===0 ? ctx.moveTo(x,y) : ctx.lineTo(x,y);
  });
  ctx.stroke();
  // Fill area
  ctx.lineTo((data.length-1)/(data.length-1)*W, H);
  ctx.lineTo(0, H);
  ctx.closePath();
  ctx.shadowBlur = 0;
  ctx.fillStyle = color+'22';
  ctx.fill();
}

function row(id, label, cssClass, sparkKey, sparkColor){
  return '<div class="row" onclick="toggle(\''+id+'\')">'
    + '<div class="lbl">'+label+'</div>'
    + '<div class="track"><div id="'+id+'-bar" class="fill '+cssClass+'" style="width:0%"></div></div>'
    + '<div id="'+id+'-val" class="val">-</div>'
  + '</div>'
  + '<div id="'+sparkId(id)+'" class="spark-wrap">'
    + '<canvas id="canvas-'+id+'"></canvas>'
  + '</div>';
}

function toggle(id){
  const sw = document.getElementById(sparkId(id));
  if(!sw) return;
  if(sw.classList.toggle('open')){
    // Find sparkKey and color from row
    const bar = document.getElementById(id+'-bar');
    if(bar){
      const cls = bar.className;
      let color = '#00d5ff';
      if(cls.includes('gpu')) color = '#00ff88';
      else if(cls.includes('ram')) color = '#ff9500';
      else if(cls.includes('in-')) color = '#c880ff';
      else if(cls.includes('out-')) color = '#ff3366';
      drawSpark('canvas-'+id, id, color);
    }
  }
}

function setBar(id, pct, valStr, histKey){
  const b = document.getElementById(id+'-bar');
  const v = document.getElementById(id+'-val');
  if(b) b.style.width = Math.min(100,Math.max(0,pct)) + '%';
  if(v) v.textContent = valStr;
  if(histKey!==undefined) pushH(histKey||id, pct);
  else pushH(id, pct);
  // Redraw open sparklines
  const sw = document.getElementById(sparkId(id));
  if(sw && sw.classList.contains('open')){
    const bar = document.getElementById(id+'-bar');
    let color = '#00d5ff';
    if(bar){
      const cls = bar.className;
      if(cls.includes('gpu')) color = '#00ff88';
      else if(cls.includes('ram')) color = '#ff9500';
      else if(cls.includes('in-')) color = '#c880ff';
      else if(cls.includes('out-')) color = '#ff3366';
    }
    drawSpark('canvas-'+id, id, color);
  }
}

function fmt(mbps){ return mbps >= 1000 ? (mbps/1000).toFixed(2)+'G' : mbps.toFixed(1)+'M'; }

let built = false;
function buildDash(d){
  let html = '';
  html += '<h3>CPU</h3>' + row('cpu','Total','cpu-fill');
  html += '<h3>GPU</h3>';
  (d.gpus||[]).forEach((g,i)=>{
    html += row('gpu'+i, g.name.substring(0,16), 'gpu-fill');
    if(g.mem_total>0) html += row('vram'+i,'VRAM','gpu-fill');
  });
  if(!(d.gpus||[]).length) html += '<div style="color:#555;font-size:11px;margin-bottom:4px">No GPU data</div>';
  html += '<h3>Memory</h3>' + row('ram','RAM','ram-fill');
  html += '<h3>Network</h3>';
  (d.net||[]).forEach((n,i)=>{
    const spd = n.speed_mbps ? ' / '+fmt(n.speed_mbps)+'bps' : '';
    html += row('ni'+i, n.name+' \u2193', 'in-fill');
    html += row('no'+i, n.name+' \u2191'+spd, 'out-fill');
  });
  document.getElementById('dash').innerHTML = html;
  built = true;
}

function updateDash(d){
  if(!built){ buildDash(d); return; }
  if(d.cpu_total!==undefined) setBar('cpu', d.cpu_total, d.cpu_total.toFixed(0)+'%');
  (d.gpus||[]).forEach((g,i)=>{
    setBar('gpu'+i, g.load_ok ? g.load : 0,
           g.load_ok ? g.load.toFixed(0)+'%' : 'N/A');
    if(g.mem_total>0) setBar('vram'+i, g.mem_used/g.mem_total*100, g.mem_used+'/'+ g.mem_total+'M');
  });
  if(d.ram) setBar('ram', d.ram.pct, (d.ram.used/1024).toFixed(1)+'/'+(d.ram.total/1024).toFixed(1)+'GB');
  (d.net||[]).forEach((n,i)=>{
    const spd = n.speed_mbps || 1000;  // max capaciteit adaptor
    setBar('ni'+i, n.recv_mbps/spd*100, fmt(n.recv_mbps)+'bps');
    setBar('no'+i, n.sent_mbps/spd*100, fmt(n.sent_mbps)+'bps');
  });
  document.getElementById('status').textContent = new Date().toLocaleTimeString();
}

function expandAll(){
  document.querySelectorAll('.spark-wrap').forEach(sw => {
    if(!sw.classList.contains('open')){
      sw.classList.add('open');
      const canvas = sw.querySelector('canvas');
      if(canvas){
        const id = canvas.id.replace('canvas-','');
        const bar = document.getElementById(id+'-bar');
        let color = '#00d5ff';
        if(bar){
          const cls = bar.className;
          if(cls.includes('gpu')) color = '#00ff88';
          else if(cls.includes('ram')) color = '#ff9500';
          else if(cls.includes('in-')) color = '#c880ff';
          else if(cls.includes('out-')) color = '#ff3366';
        }
        drawSpark(canvas.id, id, color);
      }
    }
  });
}

function collapseAll(){
  document.querySelectorAll('.spark-wrap.open').forEach(sw => sw.classList.remove('open'));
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
        self._stable_nics = []

    def start(self) -> str:
        port = self._find_free_port()
        if port is None: return ""
        monitor_self = self
        class Handler(_SysmonHandler): monitor = monitor_self
        self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.proxy_url = f"http://127.0.0.1:{port}/"
        self._stable_nics = self._detect_active_nics()
        print(f"[SysmonServer] {self.proxy_url} | NICs: {self._stable_nics}")
        return self.proxy_url

    def stop(self):
        if self._server:
            try: self._server.shutdown()
            except Exception: pass
        self._server = None

    def _detect_active_nics(self):
        """Detecteer actieve adapters — sla virtuele (met *) over."""
        if not HAS_PSUTIL: return []
        addrs = psutil.net_if_addrs()
        result = []
        for nic, addr_list in sorted(addrs.items()):
            if '*' in nic: continue  # Windows virtuele adapters overslaan
            for addr in addr_list:
                if addr.family == socket.AF_INET and not addr.address.startswith("127."):
                    result.append(nic)
                    break
        return result

    def get_stats(self) -> dict:
        if not HAS_PSUTIL: return {"error": "psutil not installed"}
        stats = {}
        stats["cpu_total"] = psutil.cpu_percent(interval=None)
        m = psutil.virtual_memory()
        stats["ram"] = {"pct": m.percent, "used": round(m.used/1024/1024), "total": round(m.total/1024/1024)}
        stats["gpus"] = self._get_gpu_stats()
        stats["net"] = self._get_net_stats()
        return stats

    def _get_gpu_stats(self):
        """
        Detecteer alle GPU's op de machine — werkt voor NVIDIA, AMD, Intel.
        1. WMIC: lijst van alle fysieke GPU's (naam + VRAM)
        2. nvidia-smi: nauwkeurige load/VRAM voor NVIDIA
        3. typeperf: GPU Engine load voor alle andere vendors (AMD, Intel)
        """
        # Stap 1: alle GPU's via WMIC
        wmic_gpus = self._get_wmic_gpus()

        # Stap 2: NVIDIA data (nauwkeurig)
        nvidia_data = {}
        try:
            r = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2
            )
            if r.returncode == 0:
                for line in r.stdout.strip().splitlines():
                    p = [x.strip() for x in line.split(",")]
                    if len(p) == 4:
                        nvidia_data[p[0].lower()] = {
                            "load": float(p[1]), "mem_used": int(p[2]), "mem_total": int(p[3])
                        }
        except Exception:
            pass

        # Stap 3: typeperf load per GPU-index (phys_N) voor niet-NVIDIA
        tp_loads = self._get_typeperf_gpu_loads()

        result = []
        for phys_idx, (name, vram_mb) in enumerate(wmic_gpus):
            name_lower = name.lower()
            is_nvidia = any(kw in name_lower for kw in ("nvidia", "geforce", "rtx", "gtx", "quadro", "tesla"))

            if is_nvidia:
                nd = None
                for nn, nd_data in nvidia_data.items():
                    if nn in name_lower or name_lower[:15] in nn:
                        nd = nd_data
                        break
                if nd:
                    result.append({"name": name[:20], "load": nd["load"], "load_ok": True,
                                   "mem_used": nd["mem_used"], "mem_total": nd["mem_total"]})
                    continue

            # Niet-NVIDIA: probeer typeperf (werkt als er actieve 3D-processen zijn)
            load = tp_loads.get(phys_idx, None)
            result.append({
                "name":     name[:20],
                "load":     round(load, 1) if load is not None else 0,
                "load_ok":  load is not None,  # False = geen data via standaard API
                "mem_used": 0,
                "mem_total": vram_mb,
            })

        # Fallback: als WMIC niets gaf maar nvidia-smi wel
        if not result and nvidia_data:
            for nd in nvidia_data.values():
                result.append(nd)

        return result

    def _get_wmic_gpus(self):
        """Haal alle fysieke GPU's op via WMIC (Windows), filter virtuele devices."""
        try:
            r = subprocess.run(
                ["wmic", "path", "win32_VideoController", "get", "Name,AdapterRAM"],
                capture_output=True, text=True, timeout=3
            )
            gpus = []
            skip_kw = ("idd device", "remote", "virtual", "vmware", "basic display",
                       "microsoft", "projector", "indirect")
            for line in r.stdout.splitlines()[1:]:
                line = line.strip()
                if not line:
                    continue
                parts = line.split()
                if len(parts) >= 2:
                    try:
                        ram = int(parts[0])
                        name = " ".join(parts[1:])
                    except ValueError:
                        name = line
                        ram = 0
                    if any(kw in name.lower() for kw in skip_kw):
                        continue
                    vram_mb = max(0, round(ram / 1024 / 1024))
                    gpus.append((name.strip(), vram_mb))
            return gpus
        except Exception:
            return []

    def _get_typeperf_gpu_loads(self):
        """GPU load per phys_N index via Windows Performance Counters (alle vendors)."""
        try:
            # Beschikbare 3D counters ophalen
            r = subprocess.run(["typeperf", "-qx", "GPU Engine"],
                               capture_output=True, text=True, timeout=3)
            if r.returncode != 0:
                return {}

            counters_3d = []
            for line in r.stdout.splitlines():
                if "engtype_3D" in line and "Utilization Percentage" in line:
                    import re as _re
                    m = _re.search(r"phys_(\d+)", line)
                    if m:
                        counters_3d.append((line.strip(), int(m.group(1))))

            if not counters_3d:
                return {}

            # Sample 1 keer
            r2 = subprocess.run(
                ["typeperf"] + [c[0] for c in counters_3d] + ["-sc", "1"],
                capture_output=True, text=True, timeout=5
            )
            lines = [l for l in r2.stdout.splitlines() if l and not l.startswith("(")]
            if len(lines) < 2:
                return {}

            values = lines[-1].split(",")
            phys_loads: dict = {}
            for i, (_, phys_idx) in enumerate(counters_3d):
                try:
                    val = float(values[i + 1].strip().strip('"'))
                    phys_loads.setdefault(phys_idx, []).append(val)
                except (ValueError, IndexError):
                    pass

            return {idx: min(100.0, sum(v)) for idx, v in phys_loads.items()}
        except Exception:
            return {}

    def _get_net_stats(self):
        if not self._stable_nics: return []
        try:
            now = time.monotonic()
            counters  = psutil.net_io_counters(pernic=True)
            if_stats  = psutil.net_if_stats()   # bevat .speed in Mbps per adapter
            dt = max(0.1, now - self._last_net_time) if self._last_net_time else 1.0
            result = []
            for nic in self._stable_nics:
                s = counters.get(nic)
                if not s: continue
                prev = self._last_net.get(nic)
                sent_mbps = max(0, (s.bytes_sent - prev[0]) / dt / 125_000) if prev else 0
                recv_mbps = max(0, (s.bytes_recv - prev[1]) / dt / 125_000) if prev else 0
                self._last_net[nic] = (s.bytes_sent, s.bytes_recv)

                # Werkelijke adaptersnelheid als balkmaximum (0 = onbekend → gebruik 1000)
                nic_stat   = if_stats.get(nic)
                speed_mbps = nic_stat.speed if (nic_stat and nic_stat.speed > 0) else 1000

                result.append({
                    "name":       nic[:12],
                    "sent_mbps":  round(sent_mbps, 3),
                    "recv_mbps":  round(recv_mbps, 3),
                    "speed_mbps": speed_mbps,     # max capaciteit van de adapter
                })
            self._last_net_time = now
            return result
        except Exception: return []

    def _find_free_port(self):
        for port in range(_SYSMON_PORT_START, _SYSMON_PORT_END+1):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try: s.bind(("127.0.0.1", port)); return port
                except OSError: continue
        return None
