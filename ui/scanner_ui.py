from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, 
    QProgressBar, QListWidget, QListWidgetItem, QAbstractItemView
)
from PySide6.QtCore import Qt, QPoint, QRect, QMimeData
from PySide6.QtGui import QDrag, QPixmap, QPainter, QColor

from services.scanner import NetworkScannerWorker, RTSP_BRANDS

from ui.widgets import ScanListWidget

class ScannerTab(QWidget):
    def __init__(self, parent_app):
        super().__init__()
        self.parent_app = parent_app
        self.worker = None
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 10, 5, 5)
        layout.setSpacing(10)

        # 1. Top Section: Input + Scan Button
        top_container = QWidget()
        top_layout = QVBoxLayout(top_container)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(5)

        lbl = QLabel("Network Range:")
        lbl.setStyleSheet("color: #aaa; font-size: 11px; font-weight: bold;")
        top_layout.addWidget(lbl)

        input_row = QHBoxLayout()
        input_row.setSpacing(5)
        input_row.setContentsMargins(0, 0, 0, 0)

        local_ip = self.parent_app.get_local_ip()
        base_range = ".".join(local_ip.split('.')[:3]) + ".1-254"

        self.inp_range = QLineEdit(base_range)
        self.inp_range.setFixedHeight(32)
        self.inp_range.setPlaceholderText("e.g. 192.168.1.1-254")
        self.inp_range.setStyleSheet("background: #000; color: #00ff00; border: 1px solid #444; padding: 4px; border-radius: 4px;")
        
        self.btn_scan = QPushButton("SCAN")
        self.btn_scan.setFixedSize(60, 32)
        self.btn_scan.setStyleSheet("""
            QPushButton { background-color: rgba(0,213,255,25); color: white; border: 1px solid rgba(0,213,255,60); font-weight: bold; border-radius: 4px; }
            QPushButton:hover { background-color: rgba(0,213,255,40); border: 1px solid rgba(0,213,255,100); }
            QPushButton:pressed { background-color: rgba(0,213,255,55); }
        """)
        self.btn_scan.clicked.connect(self.toggle_scan)

        input_row.addWidget(self.inp_range)
        input_row.addWidget(self.btn_scan)
        top_layout.addLayout(input_row)

        lbl_ports = QLabel("Ports:")
        lbl_ports.setStyleSheet("color: #888; font-size: 10px; font-weight: bold;")
        top_layout.addWidget(lbl_ports)

        self.port_checks = {}
        row1 = QHBoxLayout()
        row1.setSpacing(6)
        row1.setContentsMargins(0, 0, 0, 0)
        row2 = QHBoxLayout()
        row2.setSpacing(6)
        row2.setContentsMargins(0, 0, 0, 0)

        chip_style = (
            "QPushButton { background: #131313; border: 1px solid #333; color: #bbb; "
            "padding: 3px 10px; border-radius: 12px; font-size: 11px; }"
            "QPushButton:hover { border-color: #00d5ff; color: #fff; }"
            "QPushButton:checked { background: rgba(0,213,255,35); border: 1px solid #00d5ff; color: #fff; }"
        )

        port_rows = [
            (row1, [80, 443, 554, 8554]),
            (row2, [8000, 8080, 8081, 8090, 8443, 8888]),
        ]
        for row, ports in port_rows:
            for port in ports:
                btn = QPushButton(str(port))
                btn.setCheckable(True)
                btn.setChecked(port == 80)
                btn.setStyleSheet(chip_style)
                self.port_checks[port] = btn
                row.addWidget(btn)
            row.addStretch()
            top_layout.addLayout(row)

        self.progress = QProgressBar()
        self.progress.setFixedHeight(4)
        self.progress.setTextVisible(False)
        self.progress.setStyleSheet("""
            QProgressBar { border: none; background: #333; border-radius: 2px; }
            QProgressBar::chunk { background-color: #00d5ff; border-radius: 2px; }
        """)
        self.progress.setValue(0)
        self.progress.hide()
        top_layout.addWidget(self.progress)

        layout.addWidget(top_container)

        # 2. Middle Section: Results List
        lbl_res = QLabel("Found Devices:")
        lbl_res.setStyleSheet("color: #eee; font-weight: bold; margin-top: 5px;")
        layout.addWidget(lbl_res)

        self.list_results = ScanListWidget()
        # AANGEPAST: Vaste hoogte voor ongeveer 6 items (6 * ~38px)
        self.list_results.setFixedHeight(230) 
        self.list_results.setStyleSheet("""
            QListWidget { background: rgba(0,0,0,0.3); border: 1px solid #333; border-radius: 4px; outline: 0; }
            QListWidget::item { 
                background: #1a1a1a; 
                border-radius: 4px; 
                margin: 2px 0px; 
                border: 1px solid #2a2a2a; 
                padding: 0px; 
            }
            QListWidget::item:hover { border-color: #00d5ff; background: #222; }
            QListWidget::item:selected { background: #1f3a4d; border: 1px solid #00d5ff; }
            QListWidget::item:focus { outline: none; border: 1px solid #00d5ff; }
            QScrollBar:vertical { width: 8px; background: #111; }
            QScrollBar::handle:vertical { background: #444; border-radius: 4px; }
        """)
        layout.addWidget(self.list_results) # Geen stretch factor meer, want hij is fixed height

        # 3. Bottom Section: Action Buttons
        bot_layout = QVBoxLayout()
        bot_layout.setSpacing(6)

        # AANGEPAST: Standaard donkere knop stijl
        common_btn_style = """
            QPushButton { background-color: #1f1f1f; border: 1px solid #444; color: #ccc; font-weight: bold; border-radius: 4px; }
            QPushButton:hover { background-color: #2a2a2a; border-color: #666; color: #fff; }
        """

        self.btn_add_sel = QPushButton("+ Add Selected to Sources")
        self.btn_add_sel.setFixedHeight(34)
        self.btn_add_sel.setStyleSheet(common_btn_style)
        self.btn_add_sel.clicked.connect(self.add_selected)
        bot_layout.addWidget(self.btn_add_sel)

        hbox_bot = QHBoxLayout()
        hbox_bot.setSpacing(6)
        
        self.btn_add_all = QPushButton("++ All")
        self.btn_add_all.setFixedHeight(34)
        self.btn_add_all.setStyleSheet(common_btn_style)
        self.btn_add_all.clicked.connect(self.add_all_sources)
        
        self.btn_pop_grid = QPushButton("⚡ Auto-Grid")
        self.btn_pop_grid.setFixedHeight(34)
        self.btn_pop_grid.setStyleSheet(common_btn_style)
        self.btn_pop_grid.clicked.connect(self.populate_grid)
        
        hbox_bot.addWidget(self.btn_add_all)
        hbox_bot.addWidget(self.btn_pop_grid)
        bot_layout.addLayout(hbox_bot)

        layout.addLayout(bot_layout)
        layout.addStretch() # Duwt alles netjes naar boven

    def toggle_scan(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait()
            self.btn_scan.setText("SCAN")
            self.btn_scan.setStyleSheet("""
                QPushButton { background-color: rgba(0,213,255,25); color: white; border: 1px solid rgba(0,213,255,60); font-weight: bold; border-radius: 4px; }
                QPushButton:hover { background-color: rgba(0,213,255,40); border: 1px solid rgba(0,213,255,100); }
                QPushButton:pressed { background-color: rgba(0,213,255,55); }
            """)
            self.progress.hide()
        else:
            self.list_results.clear()
            self.progress.setValue(0)
            self.progress.show()
            self.btn_scan.setText("STOP")
            self.btn_scan.setStyleSheet("""
                QPushButton { background-color: rgba(255,80,80,25); color: white; border: 1px solid rgba(255,80,80,60); font-weight: bold; border-radius: 4px; }
                QPushButton:hover { background-color: rgba(255,80,80,40); border: 1px solid rgba(255,80,80,100); }
                QPushButton:pressed { background-color: rgba(255,80,80,55); }
            """)
            ip_range = self.inp_range.text().strip()
            ports = self._get_selected_ports()
            self.worker = NetworkScannerWorker(ip_range, ports=ports)
            self.worker.found_signal.connect(self.add_result)
            self.worker.progress_signal.connect(self.progress.setValue)
            self.worker.finished_signal.connect(self.on_scan_finished)
            self.worker.start()

    def add_result(self, ip, title, url, port, brand=""):
        item = QListWidgetItem()
        widget = QWidget()
        
        l = QHBoxLayout(widget)
        l.setContentsMargins(10, 8, 10, 8) 
        l.setSpacing(10)
        
        lbl_title = QLabel(title)
        lbl_title.setStyleSheet("color: #fff; font-weight: bold; font-size: 13px; border: none; background: transparent;")
        
        scheme = self._get_scheme_label(url, port)
        lbl_tag = QLabel(scheme)
        lbl_tag.setStyleSheet("color: #ffcc00; font-weight: bold; font-size: 11px; border: 1px solid #5a4a00; background: #1a1400; padding: 1px 6px; border-radius: 3px;")

        lbl_ip = QLabel(f"{ip}:{port}")
        lbl_ip.setStyleSheet("color: #00d5ff; font-family: Consolas, monospace; font-size: 12px; border: none; background: transparent;")
        lbl_ip.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        
        l.addWidget(lbl_title)
        l.addWidget(lbl_tag)
        l.addStretch() 
        l.addWidget(lbl_ip)
        
        item.setSizeHint(widget.sizeHint())
        self.list_results.addItem(item)
        self.list_results.setItemWidget(item, widget)
        
        item.setData(Qt.UserRole, url)
        item.setData(Qt.UserRole + 1, title)
        item.setData(Qt.UserRole + 2, brand)  # Cameramerk voor credential dialog

    def _parse_ports(self, text):
        if not text:
            return None
        ports = []
        for part in text.split(','):
            part = part.strip()
            if not part:
                continue
            if '-' in part:
                try:
                    start, end = part.split('-', 1)
                    start = int(start)
                    end = int(end)
                except ValueError:
                    continue
                if start > end:
                    start, end = end, start
                for p in range(start, end + 1):
                    if 1 <= p <= 65535:
                        ports.append(p)
            else:
                try:
                    p = int(part)
                except ValueError:
                    continue
                if 1 <= p <= 65535:
                    ports.append(p)
        return sorted(set(ports)) or None

    def _get_selected_ports(self):
        ports = [port for port, btn in self.port_checks.items() if btn.isChecked()]
        return sorted(ports) or None

    def _get_scheme_label(self, url, port):
        if url.startswith("https://"):
            return "HTTPS"
        if url.startswith("http://"):
            return "HTTP"
        if url.startswith("rtsp://"):
            return "RTSP"
        if port == 554:
            return "RTSP"
        return "PORT"

    def on_scan_finished(self):
        self.btn_scan.setText("SCAN")
        self.btn_scan.setStyleSheet("""
            QPushButton { background-color: rgba(0,213,255,25); color: white; border: 1px solid rgba(0,213,255,60); font-weight: bold; border-radius: 4px; }
            QPushButton:hover { background-color: rgba(0,213,255,40); border: 1px solid rgba(0,213,255,100); }
            QPushButton:pressed { background-color: rgba(0,213,255,55); }
        """)
        self.progress.hide()
        if self.list_results.count() == 0:
            item = QListWidgetItem("No devices found")
            item.setFlags(Qt.NoItemFlags)
            self.list_results.addItem(item)

    def add_selected(self):
        items = self.list_results.selectedItems()
        if not items: return
        count = 0
        for item in items:
            title = item.data(Qt.UserRole + 1)
            url = item.data(Qt.UserRole)
            brand = item.data(Qt.UserRole + 2) or ""
            if url:
                url, title = self._resolve_rtsp_url(url, title, brand)
                if url:
                    self.parent_app.add_tile(url, title)
                    count += 1
        self.parent_app.update_status(f"Added {count} sources to list")

    def add_all_sources(self):
        count = self.list_results.count()
        added = 0
        for i in range(count):
            item = self.list_results.item(i)
            if item.flags() & Qt.ItemIsEnabled:
                url = item.data(Qt.UserRole)
                title = item.data(Qt.UserRole + 1)
                brand = item.data(Qt.UserRole + 2) or ""
                if url:
                    url, title = self._resolve_rtsp_url(url, title, brand)
                    if url:
                        self.parent_app.add_tile(url, title)
                        added += 1
        self.parent_app.update_status(f"Added {added} sources to list")

    def _resolve_rtsp_url(self, url, title, brand):
        """
        Als de URL een kale RTSP URL is (geen credentials/pad), toon dan de
        credential dialog. Geeft (url, title) terug, of (None, None) bij annuleren.
        """
        import re
        if not url.lower().startswith("rtsp://"):
            return url, title
        # Kale URL = geen @ (geen credentials) of geen / na de poort
        is_bare = not re.search(r"rtsp://[^@]+@", url)
        if not is_bare:
            return url, title  # Al geconfigureerd
        # Toon credential dialog
        from ui.rtsp_dialog import RtspCredentialDialog
        from PySide6.QtWidgets import QDialog
        import re as _re
        m = _re.search(r"rtsp://(\d+\.\d+\.\d+\.\d+):?(\d*)", url)
        ip = m.group(1) if m else ""
        port = int(m.group(2)) if m and m.group(2) else 554
        dlg = RtspCredentialDialog(ip, port, brand, title, parent=self)
        if dlg.exec() == QDialog.Accepted:
            return dlg.get_url(), dlg.get_label()
        return None, None

    def populate_grid(self):
        targets = []
        selected = self.list_results.selectedItems()
        if selected:
            for item in selected:
                targets.append((item.data(Qt.UserRole), item.data(Qt.UserRole + 1)))
        else:
            count = self.list_results.count()
            for i in range(count):
                item = self.list_results.item(i)
                if item.flags() & Qt.ItemIsEnabled:
                    targets.append((item.data(Qt.UserRole), item.data(Qt.UserRole + 1)))
        if not targets: return
        self.parent_app.smart_fill_grid(targets)
