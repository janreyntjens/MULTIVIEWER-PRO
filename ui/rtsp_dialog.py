"""
RTSP Credential Dialog
Vraagt login en wachtwoord voor een RTSP-camera en bouwt de volledige stream-URL.
Toont het gedetecteerde cameramerk en laat het pad aanpassen.
"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QComboBox, QFrame
)
from PySide6.QtCore import Qt

from services.scanner import RTSP_BRANDS


class RtspCredentialDialog(QDialog):
    """
    Modal dialog voor RTSP camera credentials.

    Toont:
     - Gedetecteerd merk (dropdown om te wijzigen)
     - Gebruikersnaam / wachtwoord
     - Live URL preview
    """

    def __init__(self, ip: str, port: int, brand: str, title: str = "RTSP Device", parent=None):
        super().__init__(parent)
        self.ip    = ip
        self.port  = port
        self.brand = brand if brand in RTSP_BRANDS else "unknown"
        self._label = title

        self.setWindowTitle("RTSP Camera Setup")
        self.setFixedWidth(460)
        self.setStyleSheet("""
            QDialog  { background: #1a1a1a; color: #eee; }
            QLabel   { color: #eee; }
            QLineEdit, QComboBox {
                background: #111; color: #eee; border: 1px solid #444;
                padding: 6px; border-radius: 4px;
            }
            QLineEdit:focus, QComboBox:focus { border-color: #00d5ff; }
            QComboBox::drop-down { border: none; }
        """)
        self._build_ui()
        self._update_preview()

    # ------------------------------------------------------------------

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(14)
        lay.setContentsMargins(20, 20, 20, 20)

        # Header
        lbl_ip = QLabel(f"<b>Camera:</b>  {self.ip}:{self.port}")
        lbl_ip.setStyleSheet("color:#00d5ff; font-size:13px;")
        lay.addWidget(lbl_ip)

        # Brand
        row_brand = QHBoxLayout()
        row_brand.addWidget(QLabel("Brand:                "))
        self.cmb_brand = QComboBox()
        for key, info in RTSP_BRANDS.items():
            self.cmb_brand.addItem(info["label"], key)
        self.cmb_brand.setCurrentIndex(
            list(RTSP_BRANDS.keys()).index(self.brand)
        )
        self.cmb_brand.currentIndexChanged.connect(self._on_brand_changed)
        row_brand.addWidget(self.cmb_brand, 1)
        lay.addLayout(row_brand)

        # Name
        row_name = QHBoxLayout()
        row_name.addWidget(QLabel("Name:                "))
        self.inp_name = QLineEdit(self._label)
        self.inp_name.setPlaceholderText("e.g. STAGE LEFT, CAM 1")
        row_name.addWidget(self.inp_name, 1)
        lay.addLayout(row_name)

        # Credentials
        row_user = QHBoxLayout()
        row_user.addWidget(QLabel("Username:          "))
        self.inp_user = QLineEdit()
        self.inp_user.setPlaceholderText("admin")
        self.inp_user.textChanged.connect(self._update_preview)
        row_user.addWidget(self.inp_user, 1)
        lay.addLayout(row_user)

        row_pass = QHBoxLayout()
        row_pass.addWidget(QLabel("Password:           "))
        self.inp_pass = QLineEdit()
        self.inp_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.inp_pass.setPlaceholderText("password")
        self.inp_pass.textChanged.connect(self._update_preview)
        self.inp_pass.returnPressed.connect(self.accept)  # Enter = Add
        row_pass.addWidget(self.inp_pass, 1)
        lay.addLayout(row_pass)

        # Quality
        row_qual = QHBoxLayout()
        row_qual.addWidget(QLabel("Quality:               "))
        self.cmb_qual = QComboBox()
        self.cmb_qual.addItems(["Main stream (high quality)", "Sub stream (lower quality)"])
        self.cmb_qual.currentIndexChanged.connect(self._update_preview)
        row_qual.addWidget(self.cmb_qual, 1)
        lay.addLayout(row_qual)

        # URL preview
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #333;")
        lay.addWidget(sep)

        lay.addWidget(QLabel("Stream URL:"))
        self.lbl_preview = QLabel()
        self.lbl_preview.setWordWrap(True)
        self.lbl_preview.setStyleSheet(
            "color:#00ff88; font-family:Consolas,monospace; font-size:11px;"
            "background:#111; padding:8px; border-radius:4px; border:1px solid #333;"
        )
        lay.addWidget(self.lbl_preview)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.setStyleSheet(
            "QPushButton { background:#222; color:#aaa; border:1px solid #444; padding:8px 20px; border-radius:4px; }"
            "QPushButton:hover { background:#333; color:#fff; }"
        )
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("Add")
        btn_ok.setDefault(True)  # Enter triggert deze knop
        btn_ok.setStyleSheet(
            "QPushButton { background:#1f3a4d; color:#00d5ff; border:1px solid #00d5ff; padding:8px 20px; border-radius:4px; font-weight:bold; }"
            "QPushButton:hover { background:#005bb5; color:white; }"
        )
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        lay.addLayout(btn_row)

    # ------------------------------------------------------------------

    def _on_brand_changed(self):
        self.brand = self.cmb_brand.currentData()
        self._update_preview()

    def _build_path(self) -> str:
        brand_info = RTSP_BRANDS.get(self.brand, RTSP_BRANDS["unknown"])
        path = brand_info["path"]
        # Dahua sub-stream: vervang subtype=0 door subtype=1
        if self.brand == "dahua" and self.cmb_qual.currentIndex() == 1:
            path = path.replace("subtype=0", "subtype=1")
        # Hikvision sub-stream: 101 → 102
        if self.brand == "hikvision" and self.cmb_qual.currentIndex() == 1:
            path = path.replace("/101", "/102")
        return path

    def _update_preview(self):
        url = self._make_url()
        # Verberg wachtwoord in preview
        display = url.replace(self.inp_pass.text(), "●●●●") if self.inp_pass.text() else url
        self.lbl_preview.setText(display)

    def _make_url(self) -> str:
        user = self.inp_user.text().strip()
        pwd  = self.inp_pass.text()
        path = self._build_path()
        if user:
            creds = f"{user}:{pwd}@" if pwd else f"{user}@"
        else:
            creds = ""
        return f"rtsp://{creds}{self.ip}:{self.port}{path}"

    def get_url(self) -> str:
        return self._make_url()

    def get_label(self) -> str:
        name = self.inp_name.text().strip()
        if not name:
            brand_info = RTSP_BRANDS.get(self.brand, RTSP_BRANDS["unknown"])
            name = f"{brand_info['label']} Camera"
        qual = "Main" if self.cmb_qual.currentIndex() == 0 else "Sub"
        return f"{name} ({qual})"
