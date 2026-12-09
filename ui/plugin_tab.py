"""
Plugin Tab
Toont ontdekte plugins en laat ze met één klik of via drag-and-drop openen.
Plugins zijn draggable naar het grid, net zoals SCAN en APPS.
"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QSizePolicy, QFrame, QAbstractItemView
)
from PySide6.QtCore import Qt, QThread, Signal, QPoint, QRect, QMimeData
from PySide6.QtGui import QColor, QDrag, QPixmap, QPainter, QFont

from ui.widgets import ScanListWidget


class PluginDragListWidget(QListWidget):
    """QListWidget met drag support voor plugin-items → grid."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)

    def startDrag(self, supportedActions):
        items = self.selectedItems()
        if not items:
            return
        item = items[0]
        plugin_id = item.data(Qt.UserRole)
        label    = item.data(Qt.UserRole + 1) or plugin_id or "Plugin"
        if not plugin_id:
            return

        payload = f"plugin://{plugin_id}|{label}"
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData("application/x-multiviewer-new-url", payload.encode("utf-8"))
        drag.setMimeData(mime)

        px = QPixmap(160, 30)
        px.fill(Qt.transparent)
        p = QPainter(px)
        p.setBrush(QColor("#1f3a4d"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(0, 0, 160, 30, 4, 4)
        p.setPen(QColor("#00d5ff"))
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        p.drawText(QRect(0, 0, 160, 30), Qt.AlignCenter, label)
        p.end()

        drag.setPixmap(px)
        drag.setHotSpot(QPoint(80, 15))
        drag.exec(Qt.DropAction.CopyAction)


class _PluginStartWorker(QThread):
    """Achtergrond-thread zodat de UI niet blokkeert tijdens het wachten op een plugin-server."""

    succeeded = Signal(str)   # plugin_id
    failed = Signal(str, str) # plugin_id, foutmelding

    def __init__(self, manager, plugin_id: str):
        super().__init__()
        self._manager = manager
        self._plugin_id = plugin_id

    def run(self):
        ok = self._manager.start_plugin(self._plugin_id)
        if ok:
            self.succeeded.emit(self._plugin_id)
        else:
            plugin = self._manager.get_plugin(self._plugin_id)
            self.failed.emit(self._plugin_id, f"Kon '{plugin.name if plugin else self._plugin_id}' niet starten")


class PluginTab(QWidget):
    """
    Sidebar-tab die alle plugins toont.
    - Externe plugins (Helios, LED Logger): klik of sleep naar grid
    - NDI Monitor: sleep naar grid → rechtermuisklik om stream te kiezen
    - NDI Sources: sleep direct naar grid
    """

    def __init__(self, parent_app):
        super().__init__()
        self.parent_app = parent_app
        self.plugin_manager = parent_app.plugin_manager
        self._workers = []
        self._init_ui()
        self._connect_signals()
        self.plugin_manager.discover()

    # ------------------------------------------------------------------
    # UI opbouw
    # ------------------------------------------------------------------

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 10, 5, 5)
        layout.setSpacing(10)

        btn_refresh = QPushButton("⟳ Rescan Plugins")
        btn_refresh.setFixedHeight(32)
        btn_refresh.setStyleSheet("""
            QPushButton {
                background-color: rgba(0,213,255,25); color: white;
                border: 1px solid rgba(0,213,255,60); font-weight: bold; border-radius: 4px;
            }
            QPushButton:hover { background-color: rgba(0,213,255,40); border: 1px solid rgba(0,213,255,100); }
            QPushButton:pressed { background-color: rgba(0,213,255,55); }
        """)
        btn_refresh.clicked.connect(self.plugin_manager.discover)
        layout.addWidget(btn_refresh)

        # PluginDragListWidget: items zijn draggable naar het grid
        self.list_plugins = PluginDragListWidget()
        self.list_plugins.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_plugins.setStyleSheet("""
            QListWidget {
                background: rgba(0,0,0,0.3); border: 1px solid #333;
                border-radius: 4px; outline: 0;
            }
            QListWidget::item { background: transparent; border: none; padding: 0; margin: 2px 0; }
            QListWidget::item:selected { background: transparent; }
        """)
        self.list_plugins.currentItemChanged.connect(self._on_item_selection_changed)
        layout.addWidget(self.list_plugins, 1)

    def _on_item_selection_changed(self, current, previous):
        """Update frame stijl bij selectieverandering zodat alle items cyaan worden."""
        _NORMAL = "QFrame { background:#1a1a1a; border-radius:4px; border:1px solid #2a2a2a; }"
        _SELECTED = "QFrame { background:#1f3a4d; border-radius:4px; border:1px solid #00d5ff; }"
        if previous:
            w = self.list_plugins.itemWidget(previous)
            if w:
                w.setStyleSheet(_NORMAL)
        if current:
            w = self.list_plugins.itemWidget(current)
            if w:
                w.setStyleSheet(_SELECTED)

    def _connect_signals(self):
        self.plugin_manager.plugins_discovered.connect(self._populate_list)
        self.plugin_manager.plugin_started.connect(self._refresh_item)
        self.plugin_manager.plugin_stopped.connect(self._refresh_item)

    # ------------------------------------------------------------------
    # Lijst populeren
    # ------------------------------------------------------------------

    def _populate_list(self, plugins):
        self.list_plugins.clear()

        # NDI Monitor als eerste item
        from services.ndi_manager import ndi_available
        if ndi_available():
            ndi_item = QListWidgetItem()
            ndi_item.setData(Qt.UserRole, "__ndi_monitor__")
            ndi_item.setData(Qt.UserRole + 1, "NDI Monitor")
            ndi_widget = self._make_ndi_monitor_widget()
            ndi_item.setSizeHint(ndi_widget.sizeHint())
            self.list_plugins.addItem(ndi_item)
            self.list_plugins.setItemWidget(ndi_item, ndi_widget)

        # System Monitor altijd tonen
        sysmon_item = QListWidgetItem()
        sysmon_item.setData(Qt.UserRole, "__sysmon__")
        sysmon_item.setData(Qt.UserRole + 1, "System Monitor")
        sysmon_widget = self._make_sysmon_widget()
        sysmon_item.setSizeHint(sysmon_widget.sizeHint())
        self.list_plugins.addItem(sysmon_item)
        self.list_plugins.setItemWidget(sysmon_item, sysmon_widget)

        if not plugins:
            item = QListWidgetItem("No plugins found in plugins/ folder")
            item.setForeground(QColor("#888"))
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.list_plugins.addItem(item)
            return
        for plugin_dict in plugins:
            self._add_plugin_item(plugin_dict)

    def _make_ndi_monitor_widget(self) -> QFrame:
        frame = QFrame()
        frame.setStyleSheet("QFrame { background:#1a1a1a; border-radius:4px; border:1px solid #2a2a2a; }")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)
        top_row = QHBoxLayout()
        lbl_name = QLabel("📡  NDI Monitor")
        lbl_name.setStyleSheet("color:#fff; font-weight:bold; font-size:12px; border:none; background:transparent;")
        lbl_ver = QLabel("Built-in")
        lbl_ver.setStyleSheet("color:#666; font-size:10px; border:none; background:transparent;")
        top_row.addWidget(lbl_name); top_row.addStretch(); top_row.addWidget(lbl_ver)
        layout.addLayout(top_row)
        lbl_status = QLabel("● Ready")
        lbl_status.setStyleSheet("color:#9b59b6; font-size:10px; border:none; background:transparent;")
        layout.addWidget(lbl_status)
        return frame

    def _make_sysmon_widget(self) -> QFrame:
        frame = QFrame()
        frame.setStyleSheet("QFrame { background:#1a1a1a; border-radius:4px; border:1px solid #2a2a2a; }")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)
        top_row = QHBoxLayout()
        lbl_name = QLabel("📊  System Monitor")
        lbl_name.setStyleSheet("color:#fff; font-weight:bold; font-size:12px; border:none; background:transparent;")
        lbl_ver = QLabel("Built-in")
        lbl_ver.setStyleSheet("color:#666; font-size:10px; border:none; background:transparent;")
        top_row.addWidget(lbl_name); top_row.addStretch(); top_row.addWidget(lbl_ver)
        layout.addLayout(top_row)
        lbl_status = QLabel("● CPU · GPU · RAM · Network")
        lbl_status.setStyleSheet("color:#00d5ff; font-size:10px; border:none; background:transparent;")
        layout.addWidget(lbl_status)
        return frame

    def _add_plugin_item(self, plugin_dict):
        item = QListWidgetItem()
        item.setData(Qt.UserRole, plugin_dict["id"])
        item.setData(Qt.UserRole + 1, plugin_dict.get("tile_label") or plugin_dict["name"])
        widget = self._make_plugin_widget(plugin_dict)
        item.setSizeHint(widget.sizeHint())
        self.list_plugins.addItem(item)
        self.list_plugins.setItemWidget(item, widget)

    def _make_plugin_widget(self, plugin_dict: dict) -> QFrame:
        plugin_id = plugin_dict["id"]
        is_running = plugin_dict.get("is_running", False)

        frame = QFrame()
        frame.setStyleSheet("""
            QFrame { background: #1a1a1a; border-radius: 4px; border: 1px solid #2a2a2a; }
        """)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)

        # Naam + versie
        top_row = QHBoxLayout()
        icon = "🌐" if plugin_dict["type"] == "web_server" else "🖥"
        lbl_name = QLabel(f"{icon}  {plugin_dict['name']}")
        lbl_name.setStyleSheet("color:#fff; font-weight:bold; font-size:12px; border:none; background:transparent;")
        lbl_ver = QLabel(f"v{plugin_dict['version']}")
        lbl_ver.setStyleSheet("color:#666; font-size:10px; border:none; background:transparent;")
        top_row.addWidget(lbl_name)
        top_row.addStretch()
        top_row.addWidget(lbl_ver)
        layout.addLayout(top_row)

        # Status (English)
        status_color = "#00ff88" if is_running else "#555"
        status_text = "Active" if is_running else "Stopped"
        lbl_status = QLabel(f"● {status_text}")
        lbl_status.setStyleSheet(
            f"color:{status_color}; font-size:10px; border:none; background:transparent;"
        )
        layout.addWidget(lbl_status)

        return frame

    # ------------------------------------------------------------------
    # Plugin starten
    # ------------------------------------------------------------------

    def _open_plugin(self, plugin_id: str):
        """Start de plugin in een thread en voeg hem toe als bron zodra hij klaar is."""
        plugin = self.plugin_manager.get_plugin(plugin_id)
        if not plugin:
            return

        self._set_button_state(plugin_id, enabled=False, text="⏳ Omgeving instellen...")

        worker = _PluginStartWorker(self.plugin_manager, plugin_id)
        worker.succeeded.connect(self._on_plugin_ready)
        worker.failed.connect(self._on_plugin_failed)
        worker.finished.connect(lambda: self._workers.remove(worker) if worker in self._workers else None)
        self._workers.append(worker)
        worker.start()

    def _on_plugin_ready(self, plugin_id: str):
        plugin = self.plugin_manager.get_plugin(plugin_id)
        if not plugin:
            return

        label = plugin.multiviewer.get("tile_label", plugin.name)

        if plugin.display_mode == "window":
            # native://0 = ongeldig HWND → tile toont "Searching..." en vindt
            # het venster automatisch via de ingebouwde watchdog (zoekt op windowtitel = label)
            self.parent_app.add_tile("native://0", label, "")
        else:
            self.parent_app.add_tile(plugin.url, label)

        self.parent_app.update_status(f"Plugin '{plugin.name}' geopend als bron")
        self._refresh_item(plugin_id)

    def _on_plugin_failed(self, plugin_id: str, message: str):
        self.parent_app.update_status(f"[Plugin] {message}")
        self._set_button_state(plugin_id, enabled=True, text="+ Open in Multiviewer")

    # ------------------------------------------------------------------
    # Hulpfuncties
    # ------------------------------------------------------------------

    def _refresh_item(self, plugin_id: str):
        """Herteken het widget voor één plugin (na start/stop)."""
        for i in range(self.list_plugins.count()):
            item = self.list_plugins.item(i)
            if item and item.data(Qt.UserRole) == plugin_id:
                plugin = self.plugin_manager.get_plugin(plugin_id)
                if plugin:
                    widget = self._make_plugin_widget(plugin.to_dict())
                    item.setSizeHint(widget.sizeHint())
                    self.list_plugins.setItemWidget(item, widget)
                break

    def _set_button_state(self, plugin_id: str, enabled: bool, text: str):
        for i in range(self.list_plugins.count()):
            item = self.list_plugins.item(i)
            if item and item.data(Qt.UserRole) == plugin_id:
                widget = self.list_plugins.itemWidget(item)
                if widget:
                    for btn in widget.findChildren(QPushButton):
                        btn.setEnabled(enabled)
                        btn.setText(text)
                break

    # ------------------------------------------------------------------
    # NDI hulpmethodes
    # ------------------------------------------------------------------

    def _update_ndi_list(self, source_names: list):
        if not hasattr(self, "list_ndi"):
            return
        self.list_ndi.clear()
        if not source_names:
            item = QListWidgetItem("🔍 Zoeken naar NDI bronnen...")
            item.setForeground(QColor("#555"))
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.list_ndi.addItem(item)
            return
        for name in source_names:
            item = QListWidgetItem(f"📡  {name}")
            # ScanListWidget verwacht url in UserRole, label in UserRole+1
            item.setData(Qt.UserRole, f"ndi://{name}")
            item.setData(Qt.UserRole + 1, name)
            self.list_ndi.addItem(item)

    def _add_ndi_source(self):
        if not hasattr(self, "list_ndi"):
            return
        selected = self.list_ndi.selectedItems()
        if not selected:
            return
        source_name = selected[0].data(Qt.UserRole)
        if not source_name:
            return
        ndi_mgr = getattr(self.parent_app, "ndi_manager", None)
        if ndi_mgr:
            # Sla op als ndi:// URL zodat de tile na herstart de proxy herstart
            ndi_mgr.get_proxy_url(source_name)  # start proxy alvast
            self.parent_app.add_tile(f"ndi://{source_name}", source_name)
            self.parent_app.update_status(f"NDI bron '{source_name}' toegevoegd")
