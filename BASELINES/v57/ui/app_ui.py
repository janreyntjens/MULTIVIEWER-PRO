from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, 
    QListWidget, QListWidgetItem, QSizePolicy
)
import ctypes
from PySide6.QtCore import Qt, QTimer
from ui.widgets import ScanListWidget, ElidedLabel
import os

try:
    import win32gui
    import win32process
    import win32api
    import win32con
    HAS_PYWIN32 = True
except ImportError:
    HAS_PYWIN32 = False

class AppTab(QWidget):
    def __init__(self, parent_app):
        super().__init__()
        self.parent_app = parent_app
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 10, 5, 5)
        layout.setSpacing(10)

        # 1. Top Button: Refresh
        self.btn_refresh = QPushButton("⟳ Refresh Windows")
        self.btn_refresh.setFixedHeight(32)
        self.btn_refresh.setStyleSheet("""
            QPushButton { background-color: rgba(0,213,255,25); color: white; border: 1px solid rgba(0,213,255,60); font-weight: bold; border-radius: 4px; }
            QPushButton:hover { background-color: rgba(0,213,255,40); border: 1px solid rgba(0,213,255,100); }
            QPushButton:pressed { background-color: rgba(0,213,255,55); }
        """)
        self.btn_refresh.clicked.connect(self.refresh_apps)
        layout.addWidget(self.btn_refresh)

        # 2. List of Apps
        lbl_res = QLabel("Applications:")
        lbl_res.setStyleSheet("color: #eee; font-weight: bold; margin-top: 5px;")
        layout.addWidget(lbl_res)

        self.list_apps = ScanListWidget()
        # Forceer horizontale scrollbar UIT
        self.list_apps.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        
        self.list_apps.setStyleSheet("""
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
        """)
        layout.addWidget(self.list_apps, 1) # Stretch factor 1

        # 3. Bottom Actions
        bot_layout = QVBoxLayout()
        bot_layout.setSpacing(6)
        bot_layout.setContentsMargins(0, 0, 0, 0)
        
        common_btn_style = """
            QPushButton { background-color: #1f1f1f; border: 1px solid #444; color: #ccc; font-weight: bold; border-radius: 4px; }
            QPushButton:hover { background-color: #2a2a2a; border-color: #666; color: #fff; }
        """

        self.btn_add_sel = QPushButton("+ Add Selected to Sources")
        self.btn_add_sel.setFixedHeight(34)
        self.btn_add_sel.setStyleSheet(common_btn_style)
        self.btn_add_sel.clicked.connect(self.add_selected)
        bot_layout.addWidget(self.btn_add_sel)

        layout.addLayout(bot_layout)

        QTimer.singleShot(500, self.refresh_apps)

    def refresh_apps(self):
        self.list_apps.clear()
        
        if not HAS_PYWIN32:
            item = QListWidgetItem("Error: pywin32 not installed")
            self.list_apps.addItem(item)
            return

        window_list = []

        def enum_handler(hwnd, ctx):
            include = self._is_user_app_window(hwnd)

            if include:
                title = win32gui.GetWindowText(hwnd)
                if title and title != "Program Manager":
                    process_name = ""
                    try:
                        _, pid = win32process.GetWindowThreadProcessId(hwnd)
                        if pid:
                            handle = win32api.OpenProcess(
                                win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ,
                                False,
                                pid
                            )
                            if handle:
                                exe_path = win32process.GetModuleFileNameEx(handle, 0)
                                win32api.CloseHandle(handle)
                                if exe_path:
                                    process_name = exe_path.split('\\')[-1]
                    except Exception:
                        process_name = ""

                    if process_name.lower() == "taskmgr.exe":
                        return

                    ctx.append((title, hwnd, process_name))

        win32gui.EnumWindows(enum_handler, window_list)
        window_list.sort(key=lambda x: x[0].lower())
        for title, hwnd, process_name in window_list:
            item = QListWidgetItem()
            widget = QWidget()
            
            # Layout van het item
            l = QHBoxLayout(widget)
            l.setContentsMargins(10, 8, 10, 8)
            l.setSpacing(10)
            
            lbl_icon = QLabel("⊞") 
            lbl_icon.setStyleSheet("color: #00d5ff; font-size: 14px;")
            # Zorg dat icoon niet krimpt
            lbl_icon.setFixedSize(20, 20) 
            
            # AANGEPAST: Gebruik nu ElidedLabel i.p.v. QLabel
            lbl_title = ElidedLabel(title)
            lbl_title.setStyleSheet("color: #fff; font-weight: bold; font-size: 12px; border: none; background: transparent;")
            # BELANGRIJK: Ignored zorgt dat hij niet de breedte forceert (geen scrollbar triggers)
            lbl_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            l.addWidget(lbl_title)
            
            # Omdat ElidedLabel al 'Ignored' is, hebben we geen addStretch() meer nodig 
            # om hem naar links te duwen, hij vult de ruimte, maar we kunnen hem wel gebruiken.
            l.setStretch(1, 1) # Geef de titel alle ruimte
            
            item.setSizeHint(widget.sizeHint())
            self.list_apps.addItem(item)
            self.list_apps.setItemWidget(item, widget)
            
            item.setData(Qt.UserRole, f"native://{hwnd}") 
            item.setData(Qt.UserRole + 1, title)
            item.setData(Qt.UserRole + 2, process_name)

    def _is_user_app_window(self, hwnd):
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == os.getpid():
                return False
        except Exception:
            pass

        if not win32gui.IsWindowVisible(hwnd):
            return False

        title = win32gui.GetWindowText(hwnd)
        if not title:
            return False

        style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
        ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)

        if style & win32con.WS_CHILD:
            return False

        if ex_style & win32con.WS_EX_TOOLWINDOW:
            return False

        if win32gui.GetWindow(hwnd, win32con.GW_OWNER):
            return False

        if self._is_cloaked(hwnd):
            return False

        return True

    def _is_cloaked(self, hwnd):
        try:
            DWMWA_CLOAKED = 14
            cloaked = ctypes.c_int(0)
            ctypes.windll.dwmapi.DwmGetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_uint(DWMWA_CLOAKED),
                ctypes.byref(cloaked),
                ctypes.sizeof(cloaked)
            )
            return cloaked.value != 0
        except Exception:
            return False

    def add_selected(self):
        items = self.list_apps.selectedItems()
        if not items: return
        count = 0
        for item in items:
            title = item.data(Qt.UserRole + 1)
            process_name = item.data(Qt.UserRole + 2) or ""
            connection_string = item.data(Qt.UserRole)
            if connection_string:
                self.parent_app.add_tile(connection_string, title, process_name)
                count += 1
        self.parent_app.update_status(f"Added {count} sources to list")
