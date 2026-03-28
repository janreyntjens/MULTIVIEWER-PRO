import socket
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import QThread, Signal

class NetworkScannerWorker(QThread):
    found_signal = Signal(str, str) # ip, title
    progress_signal = Signal(int)
    finished_signal = Signal()

    def __init__(self, ip_range):
        super().__init__()
        self.ip_range = ip_range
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
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.3) 
        try:
            result = s.connect_ex((ip, 80))
            s.close()
            if result == 0:
                title = self.get_page_title(f"http://{ip}")
                self.found_signal.emit(ip, title)
        except: pass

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
