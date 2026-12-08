"""
Plugin Tab
Toont ontdekte plugins en laat ze met één klik openen als bron in Multiviewer.
"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QSizePolicy, QFrame
)
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor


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
    Sidebar-tab die alle plugins uit de plugins/ map toont.
    Klik '+ Open in Multiviewer' → plugin start → bron verschijnt in de sidebar.
    """

    def __init__(self, parent_app):
        super().__init__()
        self.parent_app = parent_app
        self.plugin_manager = parent_app.plugin_manager
        self._workers = []  # Bewaar referenties zodat QThread niet GC'd wordt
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

        lbl = QLabel("Plugins:")
        lbl.setStyleSheet("color: #eee; font-weight: bold; margin-top: 5px;")
        layout.addWidget(lbl)

        self.list_plugins = QListWidget()
        self.list_plugins.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_plugins.setStyleSheet("""
            QListWidget {
                background: rgba(0,0,0,0.3); border: 1px solid #333;
                border-radius: 4px; outline: 0;
            }
            QListWidget::item { background: transparent; border: none; padding: 0; margin: 2px 0; }
            QListWidget::item:selected { background: transparent; }
        """)
        layout.addWidget(self.list_plugins, 1)

    def _connect_signals(self):
        self.plugin_manager.plugins_discovered.connect(self._populate_list)
        self.plugin_manager.plugin_started.connect(self._refresh_item)
        self.plugin_manager.plugin_stopped.connect(self._refresh_item)

    # ------------------------------------------------------------------
    # Lijst populeren
    # ------------------------------------------------------------------

    def _populate_list(self, plugins):
        self.list_plugins.clear()
        if not plugins:
            item = QListWidgetItem("Geen plugins gevonden in plugins/ map")
            item.setForeground(QColor("#888"))
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.list_plugins.addItem(item)
            return
        for plugin_dict in plugins:
            self._add_plugin_item(plugin_dict)

    def _add_plugin_item(self, plugin_dict):
        item = QListWidgetItem()
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
        item.setData(Qt.UserRole, plugin_dict["id"])
        widget = self._make_plugin_widget(plugin_dict)
        item.setSizeHint(widget.sizeHint())
        self.list_plugins.addItem(item)
        self.list_plugins.setItemWidget(item, widget)

    def _make_plugin_widget(self, plugin_dict: dict) -> QFrame:
        plugin_id = plugin_dict["id"]
        is_running = plugin_dict.get("is_running", False)

        frame = QFrame()
        frame.setStyleSheet("""
            QFrame {
                background: #1a1a1a; border-radius: 4px; border: 1px solid #2a2a2a;
            }
        """)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        # Bovenste rij: icoon + naam + versie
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

        # Onderste rij: status dot + knop
        bot_row = QHBoxLayout()
        status_color = "#00ff88" if is_running else "#555"
        status_text = "Actief" if is_running else "Gestopt"
        lbl_status = QLabel(f"● {status_text}")
        lbl_status.setStyleSheet(
            f"color:{status_color}; font-size:10px; border:none; background:transparent;"
        )

        btn = QPushButton("+ Open in Multiviewer")
        btn.setFixedHeight(26)
        btn.setStyleSheet("""
            QPushButton {
                background:#1f3a4d; color:#00d5ff;
                border:1px solid #00d5ff; border-radius:3px;
                font-size:11px; font-weight:bold; padding:0 8px;
            }
            QPushButton:hover { background:#005bb5; color:white; }
            QPushButton:pressed { background:#004a99; }
            QPushButton:disabled { background:#111; color:#444; border-color:#333; }
        """)
        btn.clicked.connect(lambda _, pid=plugin_id: self._open_plugin(pid))

        bot_row.addWidget(lbl_status)
        bot_row.addStretch()
        bot_row.addWidget(btn)
        layout.addLayout(bot_row)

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

        if plugin.display_mode == "window" and plugin.hwnd:
            # Embed het applicatievenster direct in een Multiviewer tile
            self.parent_app.add_tile(f"native://{plugin.hwnd}", label, plugin.launch.get("script", ""))
        else:
            # Open als browser-tile (web_server of web-modus)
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
