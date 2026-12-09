import socket
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import QThread, Signal

DEFAULT_PORTS = [80, 443, 554, 8000, 8080, 8081, 8443, 8888]

# ----- RTSP brand fingerprinting -----

RTSP_BRANDS = {
    "dahua":     {"label": "Dahua",      "path": "/cam/realmonitor?channel=1&subtype=0"},
    "hikvision": {"label": "Hikvision",  "path": "/Streaming/Channels/101"},
    "panasonic": {"label": "Panasonic",  "path": "/MediaInput/h264/stream_1"},
    "axis":      {"label": "Axis",       "path": "/axis-media/media.amp"},
    "reolink":   {"label": "Reolink",    "path": "/h264Preview_01_main"},
    "uniview":   {"label": "Uniview",    "path": "/unicast/c1/s0/live"},
    "hanwha":    {"label": "Hanwha",     "path": "/profile1/media.smp"},
    "sony":      {"label": "Sony",       "path": "/media/video1"},
    "bosch":     {"label": "Bosch",      "path": "/rtsp_tunnel"},
    "unknown":   {"label": "Generic",    "path": "/stream1"},
}


def probe_rtsp_brand(ip: str, port: int = 554, timeout: float = 1.5) -> str:
    """
    Stuur een RTSP OPTIONS request en identificeer het cameramerk via de response headers.
    Geeft een sleutel terug uit RTSP_BRANDS, e.g. "dahua" of "unknown".
    """
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((ip, port))
        req = (
            f"OPTIONS rtsp://{ip}:{port}/ RTSP/1.0\r\n"
            f"CSeq: 1\r\n"
            f"User-Agent: MultiviewerScanner\r\n\r\n"
        )
        s.sendall(req.encode())
        resp = s.recv(2048).decode("utf-8", errors="ignore").lower()
        s.close()

        if "dahua" in resp or "dh-" in resp or "dhop" in resp:
            return "dahua"
        if "hikvision" in resp or "hik-pc-server" in resp or "hik_" in resp:
            return "hikvision"
        if "panasonic" in resp:
            return "panasonic"
        if "axis" in resp:
            return "axis"
        if "reolink" in resp:
            return "reolink"
        if "uniview" in resp or "univideo" in resp:
            return "uniview"
        if "hanwha" in resp or "wisenet" in resp:
            return "hanwha"
        if "sony" in resp:
            return "sony"
        if "bosch" in resp:
            return "bosch"
    except Exception:
        pass

    # Fallback: HTTP endpoint fingerprinting (detecteert merken die RTSP headers verbergen)
    return _probe_http_brand(ip)


# Merk-specifieke HTTP endpoints: antwoord 401 = endpoint bestaat → merk herkend
_HTTP_BRAND_ENDPOINTS = [
    ("/cgi-bin/global.login",             "dahua"),     # Dahua CGI login
    ("/ISAPI/System/deviceInfo",          "hikvision"),  # Hikvision ISAPI
    ("/axis-cgi/param.cgi",               "axis"),       # Axis VAPIX
    ("/vapix/",                           "axis"),
    ("/cgi-bin/ptz.cgi",                  "panasonic"),  # Panasonic i-PRO
    ("/live/0/h264.sdp",                  "reolink"),    # Reolink
    ("/stw-cgi/system.cgi",               "hanwha"),     # Hanwha/Samsung
    ("/bosch/",                           "bosch"),
]


def _probe_http_brand(ip: str, timeout: float = 1.0) -> str:
    """
    Probeer merk te identificeren via merk-specifieke HTTP endpoints.
    Een 401-response betekent: endpoint bestaat → merk geïdentificeerd.
    """
    for path, brand in _HTTP_BRAND_ENDPOINTS:
        try:
            urllib.request.urlopen(f"http://{ip}{path}", timeout=timeout)
            return brand  # 200 OK = definitief dit merk
        except urllib.error.HTTPError as e:
            if e.code == 401:
                return brand  # 401 = endpoint bestaat, merk herkend
        except Exception:
            pass
    return "unknown"


class NetworkScannerWorker(QThread):
    found_signal = Signal(str, str, str, int, str)  # ip, title, url, port, brand
    progress_signal = Signal(int)
    finished_signal = Signal()

    def __init__(self, ip_range, ports=None):
        super().__init__()
        self.ip_range = ip_range
        self.ports = ports or DEFAULT_PORTS
        self.is_running = True

    def get_page_title(self, url):
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                html = response.read().decode('utf-8', errors='ignore')
                title_search = re.search('<title>(.*?)</title>', html, re.IGNORECASE)
                if title_search:
                    return title_search.group(1).strip()
        except: pass
        return "Web Device"

    def scan_host(self, ip):
        if not self.is_running: return
        for port in self.ports:
            if not self.is_running:
                return
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.3)
            try:
                result = s.connect_ex((ip, port))
                s.close()
                if result == 0:
                    url, title, brand = self.build_result(ip, port)
                    self.found_signal.emit(ip, title, url, port, brand)
            except:
                pass

    def build_result(self, ip, port):
        if port in (443, 8443):
            url = f"https://{ip}"
            if port != 443:
                url = f"https://{ip}:{port}"
            return url, self.get_page_title(url), ""
        if port in (80, 8000, 8080, 8081, 8888):
            url = f"http://{ip}"
            if port != 80:
                url = f"http://{ip}:{port}"
            return url, self.get_page_title(url), ""
        if port == 554:
            brand = probe_rtsp_brand(ip, port)
            brand_label = RTSP_BRANDS.get(brand, RTSP_BRANDS["unknown"])["label"]
            title = f"RTSP Device" if brand == "unknown" else f"{brand_label} Camera"
            return f"rtsp://{ip}:{port}", title, brand
        return f"{ip}:{port}", f"Port {port} open", ""

    def run(self):
        try:
            parts = self.ip_range.split('.')
            if len(parts) == 4:
                base_ip = ".".join(parts[:3])
                last_part = parts[-1]
                if '-' in last_part:
                    start, end = map(int, last_part.split('-'))
                else:
                    start, end = 1, 254
                
                total = end - start + 1
                current = 0
                
                with ThreadPoolExecutor(max_workers=30) as executor:
                    for i in range(start, end + 1):
                        if not self.is_running: break
                        ip = f"{base_ip}.{i}"
                        executor.submit(self.scan_host, ip)
                        current += 1
                        if current % 5 == 0: 
                            self.progress_signal.emit(int((current / total) * 100))
        except Exception as e:
            print(f"Scan error: {e}")
        
        self.finished_signal.emit()

    def stop(self):
        self.is_running = False
