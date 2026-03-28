import socket
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import QThread, Signal

DEFAULT_PORTS = [80, 443, 554, 8000, 8080, 8081, 8443, 8888]

class NetworkScannerWorker(QThread):
    found_signal = Signal(str, str, str, int) # ip, title, url, port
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
                    url, title = self.build_result(ip, port)
                    self.found_signal.emit(ip, title, url, port)
            except:
                pass

    def build_result(self, ip, port):
        if port in (443, 8443):
            url = f"https://{ip}"
            if port != 443:
                url = f"https://{ip}:{port}"
            title = self.get_page_title(url)
            return url, title
        if port in (80, 8000, 8080, 8081, 8888):
            url = f"http://{ip}"
            if port != 80:
                url = f"http://{ip}:{port}"
            title = self.get_page_title(url)
            return url, title
        if port == 554:
            return f"rtsp://{ip}:{port}", "RTSP Device"
        return f"{ip}:{port}", f"Port {port} open"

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
