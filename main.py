import sys
import os
import json
import threading
import socket
import re
import urllib.request
import ctypes
import subprocess
import shutil
from ctypes import byref, c_int, wintypes
from flask import Flask, jsonify, Response, send_file, request
from functools import wraps
import logging
import copy
from concurrent.futures import ThreadPoolExecutor

# --- NEW IMPORTS FOR WINDOWS ---
try:
    import win32gui
    import win32con
    HAS_PYWIN32 = True
except ImportError:
    HAS_PYWIN32 = False
    print("CRITICAL: 'pywin32' not installed. Run 'pip install pywin32'")

# --- Import services ---
try:
    from services.window_manager import NativeWindowManager
    from services.config_manager import ConfigManager
    from services.web_server import WebServerThread
    from utils.helpers import (
        resource_path, set_dark_title_bar, 
        embed_external_window, release_external_window
    )
    from ui.widgets import ElidedLabel, NoScrollSlider, ScanListWidget, DraggableButton, PresetButton
    from ui.tile import TileWidget, EmptyGridSlot, GridOverlay
    from ui.scanner_ui import ScannerTab
    from ui.app_ui import AppTab
    from ui.plugin_tab import PluginTab
    from services.scanner import NetworkScannerWorker
    from services.plugin_manager import PluginManager
    from services.stream_manager import StreamManager
    HAS_WINDOW_MANAGER = True
except ImportError as e:
    print(f"DEBUG: First import failed: {e}")
    try:
        # Fallback: probeer relatieve import
        from .services.window_manager import NativeWindowManager
        from .services.config_manager import ConfigManager
        from .services.web_server import WebServerThread
        from .utils.helpers import (
            resource_path, set_dark_title_bar,
            embed_external_window, release_external_window
        )
        from .ui.widgets import ElidedLabel, NoScrollSlider, ScanListWidget
        HAS_WINDOW_MANAGER = True
        print("DEBUG: Fallback relative import succeeded")
    except ImportError as e2:
        print(f"DEBUG: Both imports failed: {e}, {e2}")
        HAS_WINDOW_MANAGER = False
        # Define dummy implementations
        from PySide6.QtWidgets import QLabel, QSlider, QListWidget
        from PySide6.QtCore import Qt
        
        class NativeWindowManager: pass
        class ConfigManager: 
            def __init__(self): self.data = {}
            def __getitem__(self, key): return self.data.get(key)
            def __setitem__(self, key, val): self.data[key] = val
            def __contains__(self, key): return key in self.data
            def get(self, key, default=None): return self.data.get(key, default)
        class WebServerThread: pass
        def resource_path(p): return p
        def set_dark_title_bar(w): pass
        def embed_external_window(p, c): pass
        def release_external_window(c): pass
        class ElidedLabel(QLabel): pass
        class NoScrollSlider(QSlider): pass
        class ScanListWidget(QListWidget): pass
        
        print(f"WARNING: Using dummy implementations. Errors: {e}, {e2}")
# -------------------------------

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
    QGridLayout, QFrame, QLabel, QPushButton, QLineEdit, QScrollArea, 
    QStackedWidget, QSizePolicy, QFileDialog, QSlider, QMessageBox,
    QInputDialog, QTabWidget, QMenu, QCheckBox, QProgressBar, QListWidget, QListWidgetItem,
    QAbstractItemView, QComboBox, QToolButton
)

# ... rest of your imports (PySide6.QtCore, QtGui, WebEngine, etc) ...
# FIX: QPalette toegevoegd aan imports
from PySide6.QtCore import Qt, QUrl, QEvent, QTimer, QMimeData, QPoint, QRect, QSize, QThread, Signal
from PySide6.QtGui import (
    QKeySequence, QShortcut, QDesktopServices, QCloseEvent, 
    QIcon, QPixmap, QPainter, QAction, QCursor, QDrag, QColor, QPen, QFont,
    QPalette, QFontMetrics, QGuiApplication
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings

# ==========================================
# WINDOWS API DEFINITIES (VERBETERD)
# ==========================================
GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_POPUP = 0x80000000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000

SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
# --- Helper functies zijn nu in utils/helpers.py ---


# 2. Network Scanner Logic
# ==========================================

# NetworkScannerWorker moved to services/scanner.py

# ==========================================
# 3. Configuration Management
# ==========================================



# Moved classes (ResizeHandle...TileWidget) removed

class TileEditorWidget(QFrame):
    """Editor widget for tile configuration in sidebar"""
    def __init__(self, index, data, parent_app):
        super().__init__()
        self.index = index
        self.data = data
        self.parent_app = parent_app
        self.is_dirty = False
        self.collapsed = data.get("collapsed", False)
        self.setObjectName("TileEditor")
        self.setStyleSheet("""
            QFrame#TileEditor { background-color: #1a1a1a; border: 1px solid #333; border-radius: 4px; margin: 2px 0px; }
        """)
        
        # Highlight timer for auto-fade
        self.highlight_timer = QTimer(self)
        self.highlight_timer.setSingleShot(True)
        self.highlight_timer.timeout.connect(self.clear_highlight)
        
        # Enable drag and drop
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(4)
        
        # Header with collapse button, title and delete button
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(4)
        
        # Collapse button
        self.btn_collapse = QPushButton("▼" if not self.collapsed else "▶")
        self.btn_collapse.setFixedSize(20, 20)
        self.btn_collapse.setStyleSheet("QPushButton { background: transparent; border: none; color: #00d5ff; font-weight: bold; padding: 0px; }")
        self.btn_collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_collapse.clicked.connect(self.toggle_collapse)
        header.addWidget(self.btn_collapse)
        
        # Draggable header label
        self.lbl_header = ElidedLabel(data.get("label", "New Tile"))
        header_font = self.lbl_header.font()
        header_font.setPointSize(10)
        header_font.setBold(True)
        self.lbl_header.setFont(header_font)
        self.lbl_header.setStyleSheet("color: #00d5ff; padding: 0px; margin: 0px;")
        self.lbl_header.setMouseTracking(True)
        self.lbl_header.setFixedWidth(150)
        self.lbl_header.setContentsMargins(0, 0, 0, 0)
        # Let mouse events pass through to parent for consistent click behavior
        self.lbl_header.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.lbl_header.installEventFilter(self)
        
        self.btn_delete = QPushButton("✕")
        self.btn_delete.setFixedSize(20, 20)
        self.btn_delete.setStyleSheet("QPushButton { background-color: #7a1b1b; color: white; border: 1px solid #ff4d4d; border-radius: 2px; font-weight: bold; font-size: 10px; padding: 0px; } QPushButton:hover { background-color: #a01a1a; }")
        print(f"[TILE WIDGET] Created delete button for index {self.index}, connecting signal...")
        self.btn_delete.clicked.connect(self.delete_tile)
        print(f"[TILE WIDGET] Delete button signal connected")
        self.btn_delete.setEnabled(True)
        self.btn_delete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_focus = QPushButton("⌖")
        self.btn_focus.setFixedSize(20, 20)
        self.btn_focus.setCheckable(True)
        self.btn_focus.setToolTip("Focus")
        self.btn_focus.setStyleSheet(
            "QPushButton { background-color: #2a2a2a; color: #d0d0d0; border: 1px solid #555; border-radius: 2px; font-weight: bold; font-size: 16px; padding: 0px; } "
            "QPushButton:hover { background-color: #3a3a3a; } "
            "QPushButton:checked { background-color: #184a2a; color: #5fff8f; border: 1px solid #5fff8f; }"
        )
        self.btn_focus.clicked.connect(self.on_focus_clicked)
        self.btn_focus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_detach = QPushButton("↗")
        self.btn_detach.setFixedSize(20, 20)
        self.btn_detach.setStyleSheet("QPushButton { background-color: #1a3a5a; color: #00d5ff; border: 1px solid #00d5ff; border-radius: 2px; font-weight: bold; font-size: 10px; padding: 0px; } QPushButton:hover { background-color: #254a7a; }")
        self.btn_detach.clicked.connect(self.toggle_detach)
        self.btn_detach.setCursor(Qt.CursorShape.PointingHandCursor)
        
        header.addWidget(self.lbl_header, 0)
        header.addStretch(1)
        header.addSpacing(4)
        header.addWidget(self.btn_focus)
        header.addSpacing(4)
        header.addWidget(self.btn_detach)
        header.addSpacing(4)
        header.addWidget(self.btn_delete)
        layout.addLayout(header)
        
        # Content widget (collapsible)
        self.content = QWidget()
        content_layout = QVBoxLayout(self.content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(2)
        
        # Label input
        self.inp_label = QLineEdit()
        self.inp_label.setPlaceholderText("Label")
        self.inp_label.setText(data.get("label", ""))
        self.inp_label.textChanged.connect(self.on_label_changed)
        self.inp_label.setStyleSheet("QLineEdit { background-color: #0a0a0a; border: 1px solid #444; border-radius: 2px; color: #ccc; padding: 3px; font-size: 12px; }")
        self.inp_label.setFixedHeight(24)
        content_layout.addWidget(self.inp_label)
        
        # URL input
        self.inp_url = QLineEdit()
        self.inp_url.setPlaceholderText("URL")
        self.inp_url.setText(data.get("url", ""))
        self.inp_url.textChanged.connect(self.on_url_changed)
        self.inp_url.returnPressed.connect(self.apply_url_to_grid)
        self.inp_url.setStyleSheet("QLineEdit { background-color: #0a0a0a; border: 1px solid #444; border-radius: 2px; color: #ccc; padding: 3px; font-size: 12px; }")
        self.inp_url.setFixedHeight(24)
        content_layout.addWidget(self.inp_url)
        
        # Zoom slider with percentage display
        self.slider_zoom = NoScrollSlider(Qt.Orientation.Horizontal)
        self.slider_zoom.setMinimum(25)
        self.slider_zoom.setMaximum(200)
        self.slider_zoom.setValue(int(data.get("zoom", 1.0) * 100))
        self.slider_zoom.valueChanged.connect(self.on_zoom_changed)
        
        self.lbl_zoom = QLabel("100%")
        self.lbl_zoom.setFixedWidth(45)
        self.lbl_zoom.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_zoom.setStyleSheet("color: #00d5ff; font-weight: bold; font-size: 10px;")
        
        zoom_row = QHBoxLayout()
        zoom_row.setContentsMargins(0, 0, 0, 0)
        zoom_row.setSpacing(3)
        zoom_row.addWidget(self.slider_zoom)
        zoom_row.addWidget(self.lbl_zoom)
        content_layout.addLayout(zoom_row)
        
        layout.addWidget(self.content)
        self.update_collapse_state()
    
    def mousePressEvent(self, event):
        """Handle mouse press - start drag or highlight"""
        if event.button() == Qt.MouseButton.LeftButton:
            # Store position for potential drag
            self.drag_start_pos = event.pos()
            
            # Clear all previous highlights
            if self.parent_app:
                # Clear all tiles
                for tile in self.parent_app.tile_instances:
                    if tile:
                        tile.setStyleSheet("")
                        if hasattr(tile, 'highlight_timer'):
                            tile.highlight_timer.stop()
                
                # Clear all editors
                for editor in self.parent_app.editor_widgets:
                    editor.setStyleSheet("""
                        QFrame#TileEditor { background-color: #1a1a1a; border: 1px solid #333; border-radius: 4px; margin: 4px 0px; }
                    """)
                    if hasattr(editor, 'highlight_timer'):
                        editor.highlight_timer.stop()
                
                # Highlight this editor
                self.setStyleSheet("""
                    QFrame#TileEditor { background-color: #1a1a1a; border: 2px solid #00d5ff; border-radius: 4px; margin: 4px 0px; }
                """)
                
                # Start auto-fade timer for this editor (10 seconds)
                if hasattr(self, 'highlight_timer'):
                    self.highlight_timer.start(10000)
                
                # Find and highlight corresponding tile in grid by index
                # Get the index of this editor in the editor_widgets list
                try:
                    editor_index = self.parent_app.editor_widgets.index(self)
                    if editor_index < len(self.parent_app.tile_instances):
                        self.parent_app.set_focused_tile_index(editor_index)
                        matching_tile = self.parent_app.tile_instances[editor_index]
                        if matching_tile:
                            matching_tile.setStyleSheet("""
                                QFrame#TileWidget { border: 2px solid #00d5ff; border-radius: 4px; }
                            """)
                            # Start auto-fade timer (10 seconds)
                            if hasattr(matching_tile, 'highlight_timer'):
                                matching_tile.highlight_timer.start(10000)
                except (ValueError, IndexError):
                    pass  # Editor or tile not found
        
        super().mousePressEvent(event)
    
    def mouseMoveEvent(self, event):
        """Handle mouse move - start drag if moved far enough"""
        if event.buttons() == Qt.MouseButton.LeftButton and hasattr(self, 'drag_start_pos'):
            if (event.pos() - self.drag_start_pos).manhattanLength() >= 10:
                # Start drag
                mime_data = QMimeData()
                mime_data.setData("application/x-multiviewer-editor-index", str(self.index).encode())
                
                drag = QDrag(self)
                drag.setMimeData(mime_data)
                drag.exec(Qt.DropAction.MoveAction)
        
        super().mouseMoveEvent(event)
    
    def toggle_collapse(self):
        """Toggle collapsed state"""
        self.collapsed = not self.collapsed
        self.data['collapsed'] = self.collapsed
        self.update_collapse_state()
        self.mark_dirty_state()

    def on_focus_clicked(self):
        if not self.parent_app:
            return
        if self.parent_app.stack.currentIndex() == 1 and self.parent_app.focused_index == self.index:
            self.parent_app.restore_grid()
        else:
            self.parent_app.enter_focus_mode(self.index)
        self.parent_app.sync_focus_buttons()

    def update_focus_button(self, focused: bool):
        self.btn_focus.blockSignals(True)
        self.btn_focus.setChecked(focused)
        self.btn_focus.blockSignals(False)
    
    def update_collapse_state(self):
        """Update UI based on collapsed state"""
        self.content.setVisible(not self.collapsed)
        self.btn_collapse.setText("▶" if self.collapsed else "▼")
    
    def clear_highlight(self):
        """Clear the highlight from this editor"""
        self.setStyleSheet("""
            QFrame#TileEditor { background-color: #1a1a1a; border: 1px solid #333; border-radius: 4px; margin: 4px 0px; }
        """)
    
    def set_collapsed(self, collapsed):
        """Set collapsed state"""
        self.collapsed = collapsed
        self.data['collapsed'] = collapsed
        self.update_collapse_state()
    
    def on_label_changed(self, text):
        """Handle label change"""
        self.data['label'] = text
        self.lbl_header.setText(text)
        
        # Update the corresponding grid tile label
        if self.index < len(self.parent_app.tile_instances):
            tile = self.parent_app.tile_instances[self.index]
            if tile and hasattr(tile, 'lbl_name'):
                tile.lbl_name.setText(text)
        
        self.mark_dirty_state()
    
    def on_url_changed(self, text):
        """Handle URL change"""
        self.data['url'] = text
        # Clear any stale live_url so new input takes effect
        if 'live_url' in self.data:
            self.data['live_url'] = ""
        self.update_ui_for_type()
        self.mark_dirty_state()
    
    def on_zoom_changed(self, value):
        """Handle zoom change"""
        self.data['zoom'] = value / 100.0
        self.lbl_zoom.setText(f"{value}%")
        self.mark_dirty_state()
        
        # Apply zoom immediately to webview if it exists
        if hasattr(self, 'webview') and self.webview:
            self.webview.setZoomFactor(self.data['zoom'])
        
        # Also update grid tile if already on grid - only this specific tile
        if self.parent_app and self.data.get('slot', -1) >= 0:
            if self.index < len(self.parent_app.tile_instances):
                tile_widget = self.parent_app.tile_instances[self.index]
                tile_widget.data = self.data
                tile_widget.update_visuals()
    
    def save_changes(self):
        """Auto-save when URL changes - called by returnPressed"""
        self.apply_url_to_grid()
    
    def apply_url_to_grid(self):
        """Apply the URL and place tile on grid"""
        if not self.parent_app:
            return
        
        # Check if tile is already on grid
        if self.data.get('slot', -1) >= 0:
            # Already on grid - just update this specific tile instance
            self.parent_app.mark_dirty()
            # Only update the specific tile widget that changed
            if self.index < len(self.parent_app.tile_instances):
                tile_widget = self.parent_app.tile_instances[self.index]
                tile_widget.data = self.data
                tile_widget.update_visuals()
                # Reload the content with the new URL
                tile_widget.load_content()
            self.parent_app.update_status(f"Updated: {self.data.get('label')}")
        else:
            # Not on grid - find first empty slot
            layout_rows = self.parent_app.layout_rows if hasattr(self.parent_app, 'layout_rows') else 3
            layout_cols = self.parent_app.layout_cols if hasattr(self.parent_app, 'layout_cols') else 3
            total_slots = layout_rows * layout_cols
            
            occupied_slots = set()
            for tile in self.parent_app.cfg['tiles']:
                slot = tile.get('slot', -1)
                if slot < 0:
                    continue
                t_span = tile.get('span', 1)
                t_span_rows = tile.get('span_rows', t_span)
                t_span_cols = tile.get('span_cols', t_span)
                t_row = slot // layout_cols
                t_col = slot % layout_cols
                for r in range(t_row, t_row + t_span_rows):
                    for c in range(t_col, t_col + t_span_cols):
                        if 0 <= r < layout_rows and 0 <= c < layout_cols:
                            occupied_slots.add(r * layout_cols + c)
            
            span = self.data.get('span', 1)
            span_rows = self.data.get('span_rows', span)
            span_cols = self.data.get('span_cols', span)
            
            # Find first free slot that fits the span
            for slot_id in range(total_slots):
                row = slot_id // layout_cols
                col = slot_id % layout_cols
                if (row + span_rows > layout_rows) or (col + span_cols > layout_cols):
                    continue
                is_free = True
                for r in range(row, row + span_rows):
                    for c in range(col, col + span_cols):
                        if (r * layout_cols + c) in occupied_slots:
                            is_free = False
                            break
                    if not is_free:
                        break
                if is_free:
                    self.data['slot'] = slot_id
                    self.parent_app.mark_dirty()
                    self.parent_app.sync_tile_instances()
                    self.parent_app.load_grid()
                    self.parent_app.update_status(f"Placed '{self.data.get('label')}' on grid")
                    break
    
    def mark_dirty_state(self):
        """Mark this editor as having unsaved changes"""
        self.is_dirty = True
    
    def clear_dirty_state(self):
        """Clear dirty state"""
        self.is_dirty = False
    
    def update_ui_for_type(self):
        """Update UI based on URL type (web vs native)"""
        url = self.data.get("url", "")
        if url.startswith("native://"):
            self.slider_zoom.setVisible(False)
            self.lbl_zoom.setVisible(False)
            self.inp_url.setStyleSheet("background-color: #1a1a2e;")
        else:
            self.slider_zoom.setVisible(True)
            self.lbl_zoom.setVisible(True)
            self.inp_url.setStyleSheet("")
    
    def move_up(self):
        """Move this tile up in the sources list"""
        if not self.parent_app or self.index <= 0:
            return
        
        # Swap with previous tile in cfg
        tiles = self.parent_app.cfg['tiles']
        if self.index < len(tiles):
            tiles[self.index - 1], tiles[self.index] = tiles[self.index], tiles[self.index - 1]
            self.parent_app.mark_dirty()
            self.parent_app.refresh_editors()
    
    def move_down(self):
        """Move this tile down in the sources list"""
        if not self.parent_app or self.index >= len(self.parent_app.cfg['tiles']) - 1:
            return
        
        # Swap with next tile in cfg
        tiles = self.parent_app.cfg['tiles']
        if self.index < len(tiles) - 1:
            tiles[self.index], tiles[self.index + 1] = tiles[self.index + 1], tiles[self.index]
            self.parent_app.mark_dirty()
            self.parent_app.refresh_editors()
    
    def add_to_grid(self):
        """Add this tile to the grid (find first empty slot and assign)"""
        if not self.parent_app:
            return
        
        # Find first empty slot
        layout_rows = self.parent_app.layout_rows if hasattr(self.parent_app, 'layout_rows') else 3
        layout_cols = self.parent_app.layout_cols if hasattr(self.parent_app, 'layout_cols') else 3
        total_slots = layout_rows * layout_cols
        
        occupied_slots = set()
        for tile in self.parent_app.cfg['tiles']:
            slot = tile.get('slot', -1)
            if slot < 0:
                continue
            t_span = tile.get('span', 1)
            t_span_rows = tile.get('span_rows', t_span)
            t_span_cols = tile.get('span_cols', t_span)
            t_row = slot // layout_cols
            t_col = slot % layout_cols
            for r in range(t_row, t_row + t_span_rows):
                for c in range(t_col, t_col + t_span_cols):
                    if 0 <= r < layout_rows and 0 <= c < layout_cols:
                        occupied_slots.add(r * layout_cols + c)
        
        span = self.data.get('span', 1)
        span_rows = self.data.get('span_rows', span)
        span_cols = self.data.get('span_cols', span)
        
        # Find first free slot that fits the span
        for slot_id in range(total_slots):
            row = slot_id // layout_cols
            col = slot_id % layout_cols
            if (row + span_rows > layout_rows) or (col + span_cols > layout_cols):
                continue
            is_free = True
            for r in range(row, row + span_rows):
                for c in range(col, col + span_cols):
                    if (r * layout_cols + c) in occupied_slots:
                        is_free = False
                        break
                if not is_free:
                    break
            if is_free:
                self.data['slot'] = slot_id
                self.parent_app.mark_dirty()
                self.parent_app.sync_tile_instances()
                self.parent_app.refresh_grid_layout()
                self.parent_app.update_status(f"Moved '{self.data.get('label')}' to grid slot {slot_id}")
                break
    
    def delete_tile(self):
        """Delete this tile from sources"""
        print(f"[DELETE TILE EDITOR] Button clicked, parent_app={self.parent_app}, index={self.index}")
        if not self.parent_app:
            print("[DELETE TILE EDITOR] No parent_app, returning")
            return
        
        try:
            print(f"[DELETE TILE EDITOR] Calling parent_app.delete_tile({self.index})")
            # Call the main app's delete_tile which handles everything including release_window
            self.parent_app.delete_tile(self.index)
        except Exception as e:
            print(f"[DELETE TILE EDITOR] Delete error: {e}")
            import traceback
            traceback.print_exc()
    
    def update_detach_button(self, detached: bool):
        """Update the detach button to reflect native attach/detach state."""
        if detached:
            self.btn_detach.setText("↙")
            self.btn_detach.setStyleSheet("QPushButton { background-color: #1a4a2a; color: #5fff8f; border: 1px solid #5fff8f; border-radius: 2px; font-weight: bold; font-size: 10px; padding: 0px; } QPushButton:hover { background-color: #256a3a; }")
        else:
            self.btn_detach.setText("↗")
            self.btn_detach.setStyleSheet("QPushButton { background-color: #1a3a5a; color: #00d5ff; border: 1px solid #00d5ff; border-radius: 2px; font-weight: bold; font-size: 10px; padding: 0px; } QPushButton:hover { background-color: #254a7a; }")
    
    def toggle_detach(self):
        """Toggle detach button - forward to grid tile"""
        if not self.parent_app:
            return
        if not hasattr(self.parent_app, 'tile_instances'):
            return

        if self.index >= len(self.parent_app.tile_instances):
            return

        tile_widget = self.parent_app.tile_instances[self.index]
        if tile_widget and hasattr(tile_widget, 'open_live_url'):
            tile_widget.open_live_url()
            # Update sidebar button to match grid tile state
            if hasattr(tile_widget, 'native_detached'):
                self.update_detach_button(tile_widget.native_detached)

    def eventFilter(self, obj, event):
        """Handle events on header label for dragging"""
        if obj == self.lbl_header:
            if event.type() == event.Type.MouseButtonPress:
                if event.button() == Qt.MouseButton.LeftButton:
                    self.start_drag()
                    return True
        return super().eventFilter(obj, event)
    
    def start_drag(self):
        """Start drag operation from sources/tiles editor to grid"""
        url = self.data.get('url', '')
        label = self.data.get('label', 'New Tile')
        
        # Create drag object
        drag = QDrag(self)
        
        # Create MIME data FIRST
        mime_data = QMimeData()
        
        # Use the EXISTING tile format - NOT "new-url" format
        # This tells EmptyGridSlot that it's an EXISTING tile being moved, not a new one
        mime_data.setData("application/x-multiviewer-editor-index", str(self.index).encode('utf-8'))
        mime_data.setText(label)
        
        # Set MIME data on drag
        drag.setMimeData(mime_data)
        
        # Create visual feedback
        try:
            pixmap = QPixmap(200, 30)
            pixmap.fill(QColor(26, 26, 26, 200))
            painter = QPainter(pixmap)
            painter.setPen(QColor(0, 213, 255))
            painter.drawText(10, 20, label[:30])
            painter.end()
            drag.setPixmap(pixmap)
            drag.setHotSpot(QPoint(100, 15))
        except:
            pass  # If pixmap creation fails, drag still works
        
        # Execute drag
        drag.exec(Qt.DropAction.MoveAction)
    
    def dragEnterEvent(self, event):
        """Allow drag enter"""
        if event.mimeData().hasFormat("application/x-multiviewer-editor-index"):
            event.acceptProposedAction()
            self.drop_indicator_position = "top"  # Default to top
    
    def dragMoveEvent(self, event):
        """Handle drag move - determine drop position (top or bottom)"""
        if event.mimeData().hasFormat("application/x-multiviewer-editor-index"):
            event.acceptProposedAction()
            # Single insert line based on cursor position in the list (match new-source drop)
            pos_in_container = self.mapToParent(event.position().toPoint())
            if hasattr(self.parent_app, "editor_container") and hasattr(self.parent_app.editor_container, "_update_drop_indicator"):
                self.parent_app.editor_container._update_drop_indicator(pos_in_container)

            for editor in self.parent_app.editor_widgets:
                editor.drop_indicator_position = None
                editor.update()
    
    def dragLeaveEvent(self, event):
        """Handle drag leave - remove visual indicator"""
        if hasattr(self.parent_app, "editor_container"):
            self.parent_app.editor_container.drop_indicator_y = None
            self.parent_app.editor_container.update()

        for editor in self.parent_app.editor_widgets:
            editor.drop_indicator_position = None
            editor.update()
    
    def paintEvent(self, event):
        """Draw drop indicator line"""
        super().paintEvent(event)
    
    def dropEvent(self, event):
        """Handle drop - reorder tiles"""
        if event.mimeData().hasFormat("application/x-multiviewer-editor-index"):
            event.acceptProposedAction()
            byte_array = event.mimeData().data("application/x-multiviewer-editor-index")
            source_index = int(bytes(byte_array).decode())
            target_index = len(self.parent_app.editor_widgets)
            pos_in_container = self.mapToParent(event.position().toPoint())
            for i, editor in enumerate(self.parent_app.editor_widgets):
                rect = editor.geometry()
                if pos_in_container.y() < rect.center().y():
                    target_index = i
                    break
            
            if source_index != target_index and self.parent_app:
                print(f"[EDITOR DROP] Moving tile from index {source_index} to {target_index}")
                
                # Reorder in cfg
                tiles = self.parent_app.cfg['tiles']
                
                # ALSO reorder the active tile_instances to maintain identity!
                instances = self.parent_app.tile_instances
                
                if 0 <= source_index < len(tiles):
                    # Remove from source
                    tile_data = tiles.pop(source_index)
                    if source_index < len(instances):
                        tile_widget = instances.pop(source_index)
                    else:
                        tile_widget = None

                    # Adjust target if source was before target
                    if source_index < target_index:
                        target_index -= 1
                    
                    # Insert at target
                    target_index = max(0, min(target_index, len(tiles)))
                    tiles.insert(target_index, tile_data)
                    
                    if tile_widget:
                        # Insert widget at same position to stay in sync
                        # Note: instances might be shorter than tiles if synchronization is pending,
                        # but typically they are 1:1.
                        safe_tgt = max(0, min(target_index, len(instances)))
                        instances.insert(safe_tgt, tile_widget)

                    # Refresh UI and save
                    self.parent_app.mark_dirty()
                    self.parent_app.refresh_editors()
                    self.parent_app.sync_tile_instances() # This will now align correctly
            # Clear indicator
            if hasattr(self.parent_app, "editor_container"):
                self.parent_app.editor_container.drop_indicator_y = None
                self.parent_app.editor_container.update()

            for editor in self.parent_app.editor_widgets:
                editor.drop_indicator_position = None
                editor.update()

    def update_visuals(self):
        """Update visuals based on data changes (header, labels, zoom)"""
        if hasattr(self, 'lbl_header'):
            new_label = self.data.get("label", "New Tile")
            self.lbl_header.setText(new_label)
        if hasattr(self, 'inp_label'):
            self.inp_label.setText(self.data.get("label", ""))
        if hasattr(self, 'inp_url'):
            self.inp_url.setText(self.data.get("url", ""))
        if hasattr(self, 'slider_zoom'):
            val = int(self.data.get("zoom", 1.0) * 100)
            self.slider_zoom.blockSignals(True)
            self.slider_zoom.setValue(val)
            self.slider_zoom.blockSignals(False)
            if hasattr(self, 'lbl_zoom'):
                self.lbl_zoom.setText(f"{val}%")


class SourcesDropContainer(QWidget):
    def __init__(self, parent_app):
        super().__init__()
        self.parent_app = parent_app
        self.setAcceptDrops(True)
        self.drop_indicator_y = None

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat("application/x-multiviewer-new-url") or \
           event.mimeData().hasFormat("application/x-multiviewer-editor-index"):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat("application/x-multiviewer-new-url") or \
           event.mimeData().hasFormat("application/x-multiviewer-editor-index"):
            self._update_drop_indicator(event.position().toPoint())
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dragLeaveEvent(self, event):
        if self.drop_indicator_y is not None:
            self.drop_indicator_y = None
            self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        if not event.mimeData().hasFormat("application/x-multiviewer-new-url") and \
           not event.mimeData().hasFormat("application/x-multiviewer-editor-index"):
            super().dropEvent(event)
            return

        is_new_source = event.mimeData().hasFormat("application/x-multiviewer-new-url")
        is_reorder = event.mimeData().hasFormat("application/x-multiviewer-editor-index")

        insert_index = self._find_insert_index(event.position().toPoint())
        if self.parent_app:
            if is_new_source:
                try:
                    payload = bytes(event.mimeData().data("application/x-multiviewer-new-url")).decode("utf-8")
                except Exception:
                    payload = ""

                parts = payload.split("|", 1)
                url = parts[0] if parts else ""
                label = parts[1] if len(parts) > 1 and parts[1] else "New Source"
                self.parent_app.insert_tile_at(insert_index, url, label, collapsed=False)
                event.acceptProposedAction()
            elif is_reorder:
                try:
                    byte_array = event.mimeData().data("application/x-multiviewer-editor-index")
                    source_index = int(bytes(byte_array).decode())
                except Exception:
                    source_index = -1

                if source_index != -1:
                    self.parent_app.reorder_sidebar_tiles(source_index, insert_index)
                    event.acceptProposedAction()
                else:
                    event.ignore()
        else:
            event.ignore()

        if self.drop_indicator_y is not None:
            self.drop_indicator_y = None
            self.update()

    def _find_insert_index(self, pos):
        if not self.parent_app or not getattr(self.parent_app, "editor_widgets", None):
            return 0

        for idx, editor in enumerate(self.parent_app.editor_widgets):
            rect = editor.geometry()
            if pos.y() < rect.center().y():
                return idx

        return len(self.parent_app.editor_widgets)

    def _update_drop_indicator(self, pos):
        if not self.parent_app or not getattr(self.parent_app, "editor_widgets", None):
            new_y = 2
        else:
            new_y = None
            for editor in self.parent_app.editor_widgets:
                rect = editor.geometry()
                if pos.y() < rect.center().y():
                    new_y = rect.top() - 3
                    break
            if new_y is None:
                last_rect = self.parent_app.editor_widgets[-1].geometry()
                new_y = last_rect.bottom() - 3

        if self.drop_indicator_y != new_y:
            self.drop_indicator_y = new_y
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.drop_indicator_y is None:
            return
        painter = QPainter(self)
        painter.setPen(QPen(QColor(0, 213, 255), 3))
        painter.drawLine(0, self.drop_indicator_y, self.width(), self.drop_indicator_y)
        painter.end()

# Moved AppTab removed

class MultiViewerApp(QMainWindow):
    def __init__(self):
        super().__init__()
        
        # Initialize debug log
        self.debug_log_file = None
        try:
            import tempfile
            temp_dir = tempfile.gettempdir()
            self.debug_log_file = os.path.join(temp_dir, "multiviewer_debug.log")
            with open(self.debug_log_file, "w") as f:
                f.write("=== Multiviewer Debug Log ===\n")
        except Exception as e:
            print(f"Failed to set up debug log: {e}")
        
        self.config_manager = ConfigManager()
        self.cfg = self.config_manager.load()
        self.ensure_config_consistency()

        # Initialize NativeWindowManager
        self.window_manager = None
        if HAS_WINDOW_MANAGER:
            self.window_manager = NativeWindowManager()
            self.window_manager.state_changed.connect(self.on_window_state_changed)
            self.window_manager.embed_success.connect(self.on_embed_success)
            self.window_manager.embed_failed.connect(self.on_embed_failed)
            self.window_manager.start()
            logging.info("NativeWindowManager started")

        # Initialize PluginManager
        self.plugin_manager = PluginManager()

        # Initialize StreamManager (RTSP -> MJPEG proxies)
        # Zoek gebundelde ffmpeg (controleer of het bestand ook echt bestaat)
        import shutil as _shutil
        def _find_ffmpeg():
            for candidate in [
                _shutil.which("ffmpeg"),
                resource_path("ffmpeg.exe"),
                resource_path("_resources/ffmpeg.exe"),
            ]:
                if candidate and os.path.exists(candidate):
                    return candidate
            return "ffmpeg"
        self.stream_manager = StreamManager(ffmpeg_path=_find_ffmpeg())

        # Initialize NdiManager (NDI bron ontdekking + proxy)
        from services.ndi_manager import NdiManager, ndi_available
        self.ndi_manager = NdiManager() if ndi_available() else None

        # Initialize SysmonServer (System Monitor dashboard)
        from services.sysmon import SysmonServer
        self.sysmon = SysmonServer()
        self._sysmon_url = self.sysmon.start()
        
        self.navigation_context = 'grid'
        self.preset_action_mode = None 
        self.dirty_presets = set()
        self.active_preset_id = None

        self.preset_input_buffer = ""
        self.preset_input_timer = QTimer(self)
        self.preset_input_timer.setInterval(800)
        self.preset_input_timer.setSingleShot(True)
        self.preset_input_timer.timeout.connect(self.execute_buffered_preset)

        # Blink-timer voor NDI-actieve preset bolletjes (500ms)
        self._web_ndi_dots = {}       # key → (QLabel dot, base_color)
        self._ndi_blink_state = False
        self._ndi_blink_timer = QTimer(self)
        self._ndi_blink_timer.setInterval(500)
        self._ndi_blink_timer.timeout.connect(self._tick_ndi_blink)
        self._ndi_blink_timer.start()
        
        self.layout_rows = int(self.cfg.get("layout_rows") or self.cfg.get("layout") or 3)
        self.layout_cols = int(self.cfg.get("layout_cols") or self.cfg.get("layout") or 3)
        self.custom_layout_cols = 6
        self.custom_layout_rows = 3
        self.focused_index = None
        self.selected_index = None
        self.is_dirty = False
        self.is_kiosk = False
        self.was_maximized = True 
        self.was_in_f11 = False
        self.all_collapsed = False 
        self.is_minimized = False  # Track if window is minimized
        self.has_ever_used_native_apps = False  # Track if native apps have ever been used
        self._highlighted_empty_slots = set()
        self._last_grid_rows = self.layout_rows
        self._last_grid_cols = self.layout_cols
        self.last_capture_path = None
        self.last_capture_label = None
        self.recent_captures = []

        # Grid recording state
        self.is_grid_recording = False
        self.grid_recording_timer = QTimer(self)
        self.grid_recording_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.grid_recording_timer.setInterval(33)  # ~30 fps
        self.grid_recording_timer.timeout.connect(self._capture_grid_frame)
        self.grid_recording_frames = []
        self.grid_recording_start_time = None
        self.grid_recording_frame_count = 0
        self.grid_recording_filepath = ""
        self.grid_recording_proc = None
        self.grid_recording_width = 0
        self.grid_recording_height = 0
        
        self.tile_instances = [] 
        self.editor_widgets = [] 
        self.preset_btns = [] 
        
        self.init_ui()
        self.apply_stylesheet()

        win_icon_path = resource_path("logo.ico")
        if os.path.exists(win_icon_path):
            self.setWindowIcon(QIcon(win_icon_path))
        
        self.sync_tile_instances()
        self.load_grid()
        self.refresh_editors() # FILL SIDEBAR ON STARTUP

        self.selection_timer = QTimer(self)
        self.selection_timer.setSingleShot(True)
        self.selection_timer.timeout.connect(self.deselect_all)
        
        self.refresh_preset_buttons()

        self.web_thread = WebServerThread(self, port=8080)
        self.web_thread.preset_signal.connect(self.handle_remote_preset_command)
        self.web_thread.start()
        self.refresh_web_tab_ui()

        if self.tile_instances:
            self.set_focused_tile_index(0)
        
        # Add default browser tile on grid to avoid first-time glitches
        # Only if grid is empty
        if not self.cfg.get("tiles"):
            QTimer.singleShot(500, self.add_default_grid_tile)

    def add_default_grid_tile(self):
        """Voegt een default browser tile toe die direct op de grid staat.
        Dit voorkomt first-time glitches bij het plaatsen van de eerste tile."""
        if self.cfg.get('tiles'):  # Guard: only add if still empty
            return
        self.cfg['tiles'].append({ 
            "label": "New Browser", 
            "url": "", 
            "native_process": "",
            "zoom": 1.0, 
            "collapsed": False, 
            "slot": 0,  # Direct op de grid plaatsen
            "span": 1 
        })
        
        self.sync_tile_instances()
        self.load_grid()
        self.mark_dirty()
        # Don't save on startup - just mark as dirty

    def _capture_grid_pixmap(self):
        """Capture the visible grid area as a pixmap (includes native apps)."""
        try:
            screen = QGuiApplication.primaryScreen()
            if screen and hasattr(self, 'grid_page') and self.grid_page:
                rect = self.grid_page.rect()
                top_left = self.grid_page.mapToGlobal(rect.topLeft())
                width = rect.width()
                height = rect.height()
                if width > 0 and height > 0:
                    pix = screen.grabWindow(0, top_left.x(), top_left.y(), width, height)
                    if not pix.isNull():
                        return pix
        except Exception:
            pass
        return self.grid_page.grab()

    def _set_grid_highlight(self, color: str, width: int = 3):
        if hasattr(self, 'grid_page') and self.grid_page:
            self.grid_page.setStyleSheet(f"QWidget#GridPage {{ border: {width}px solid {color}; }}")

    def _restore_grid_highlight(self):
        if self.is_grid_recording:
            self._set_grid_highlight("#ff3b3b", 3)
        else:
            if hasattr(self, 'grid_page') and self.grid_page:
                self.grid_page.setStyleSheet(self._grid_default_stylesheet)

    def toggle_grid_ndi(self):
        """Start of stop NDI output van het volledige grid."""
        ndi_mgr = getattr(self, "ndi_manager", None)
        if not ndi_mgr:
            self.update_status("NDI niet beschikbaar")
            return
        name = "MULTIVIEWER: Grid"
        active = ndi_mgr.toggle_sender(name, self.grid_page)
        if active:
            self.btn_grid_ndi.setText("📡 NDI ●")
            self.btn_grid_ndi.setStyleSheet(
                "QPushButton { border: 1px solid #9b59b6; border-radius: 2px; "
                "background-color: #2a0a3a; color: #c880ff; padding: 2px 8px; font-weight: bold; } "
                "QPushButton:hover { background-color: #3a1a4a; }"
            )
            self.update_status(f"NDI Grid output gestart: '{name}'")
        else:
            self.btn_grid_ndi.setText("📡 NDI")
            self.btn_grid_ndi.setStyleSheet(
                "QPushButton { border: 1px solid #555; border-radius: 2px; "
                "background-color: #2a2a2a; padding: 2px 8px; } "
                "QPushButton:hover { background-color: #3a3a3a; }"
            )
            self.update_status("NDI Grid output gestopt")

    def take_grid_snapshot(self):
        """Take a snapshot of the full grid area."""
        try:
            from datetime import datetime
            import ctypes
            from ctypes import wintypes

            CSIDL_MYPICTURES = 0x27
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_MYPICTURES, None, 0, buf)
            pictures_folder = buf.value

            screenshots_dir = os.path.join(pictures_folder, "Multiviewer Screenshots")
            os.makedirs(screenshots_dir, exist_ok=True)

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"GRID_{timestamp}.png"
            filepath = os.path.join(screenshots_dir, filename)

            pixmap = self._capture_grid_pixmap()
            pixmap.save(filepath, "PNG")

            self.update_status(f"Grid snapshot saved: {filepath}")
            self.set_last_capture(filepath, "Snapshot")

            # Flash green border for snapshot
            self._set_grid_highlight("#00ff00", 3)
            QTimer.singleShot(200, self._restore_grid_highlight)
        except Exception as e:
            self.update_status(f"Grid snapshot failed: {str(e)}")

    def toggle_grid_recording(self):
        if not self.is_grid_recording:
            self.start_grid_recording()
        else:
            self.stop_grid_recording()

    def _log_debug(self, message):
        """Log debug message to file."""
        try:
            if self.debug_log_file and os.path.exists(os.path.dirname(self.debug_log_file)):
                with open(self.debug_log_file, "a") as f:
                    from datetime import datetime
                    f.write(f"{datetime.now().isoformat()} - {message}\n")
        except Exception:
            pass

    def start_grid_recording(self):
        from datetime import datetime
        import ctypes
        from ctypes import wintypes

        # Get Windows Videos folder and create directory upfront
        CSIDL_MYVIDEO = 0x0e
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_MYVIDEO, None, 0, buf)
        videos_folder = buf.value

        self.grid_recordings_dir = os.path.join(videos_folder, "Multiviewer Recordings")
        os.makedirs(self.grid_recordings_dir, exist_ok=True)

        self.is_grid_recording = True
        self.grid_recording_frames = []
        self.grid_recording_start_time = datetime.now()
        self.grid_recording_frame_count = 0
        self.grid_recording_filepath = os.path.join(
            self.grid_recordings_dir,
            f"GRID_{self.grid_recording_start_time.strftime('%Y%m%d_%H%M%S')}.mp4"
        )

        first_pixmap = self._capture_grid_pixmap()
        if not first_pixmap or first_pixmap.isNull():
            self.is_grid_recording = False
            self.update_status("Grid recording start failed: no capture source")
            return

        border = 3
        w = first_pixmap.width()
        h = first_pixmap.height()
        if w > border * 2 and h > border * 2:
            first_pixmap = first_pixmap.copy(border, border, w - (border * 2), h - (border * 2))
        first_pixmap = self._fit_pixmap_for_recording(first_pixmap)

        ffmpeg_path = self._resolve_ffmpeg_path()
        if not ffmpeg_path:
            self.is_grid_recording = False
            self.update_status("Grid recording start failed: ffmpeg not found")
            return

        # Show recording state immediately, before ffmpeg setup, to avoid UI lag in exe mode.
        self.btn_grid_record.setText("Stop")
        self.btn_grid_record.setStyleSheet(
            "QPushButton { border: 1px solid #660000; border-radius: 2px; background-color: #3a0000; padding: 2px 8px; } "
            "QPushButton:hover { background-color: #4a0000; }"
        )
        self._set_grid_highlight("#ff3b3b", 3)
        QApplication.processEvents()

        if not self._start_grid_ffmpeg(first_pixmap.width(), first_pixmap.height(), ffmpeg_path):
            self.is_grid_recording = False
            self.btn_grid_record.setText("Record")
            self.btn_grid_record.setStyleSheet(
                "QPushButton { border: 1px solid #555; border-radius: 2px; background-color: #2a2a2a; padding: 2px 8px; } "
                "QPushButton:hover { background-color: #3a3a3a; }"
            )
            self._restore_grid_highlight()
            self.update_status("Grid recording start failed: ffmpeg pipe init failed")
            return

        # Write the first frame immediately so output is never header-only.
        self._write_grid_frame(first_pixmap)

        self.grid_recording_timer.start()
        QTimer.singleShot(0, self._capture_grid_frame)
        self.update_status(f"Grid recording started... (saving to: {self.grid_recordings_dir})")

    def _resolve_ffmpeg_path(self):
        candidates = [
            shutil.which("ffmpeg"),
            resource_path("ffmpeg.exe"),
            resource_path("_resources/ffmpeg.exe"),
            os.path.join(os.path.dirname(sys.executable), "ffmpeg.exe"),
            os.path.join(os.path.dirname(sys.executable), "_resources", "ffmpeg.exe"),
        ]

        for path in candidates:
            if path and os.path.isfile(path):
                return path

        try:
            import imageio_ffmpeg
            path = imageio_ffmpeg.get_ffmpeg_exe()
            if path and os.path.isfile(path):
                return path
        except Exception:
            pass

        return None

    def _start_grid_ffmpeg(self, width, height, ffmpeg_path):
        self.grid_recording_width = int(width)
        self.grid_recording_height = int(height)
        cmd = [
            ffmpeg_path,
            "-y",
            "-f", "rawvideo",
            "-pix_fmt", "rgb24",
            "-s", f"{width}x{height}",
            "-r", "30",
            "-i", "-",
            "-an",
            "-c:v", "mpeg4",
            "-pix_fmt", "yuv420p",
            self.grid_recording_filepath,
        ]
        try:
            self.grid_recording_proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return self.grid_recording_proc.stdin is not None
        except Exception as e:
            print(f"[GRID RECORDING] ffmpeg start failed: {e}")
            self.grid_recording_proc = None
            return False

    def _fit_pixmap_for_recording(self, pixmap):
        if not pixmap or pixmap.isNull():
            return pixmap

        target_w = self.grid_recording_width or pixmap.width()
        target_h = self.grid_recording_height or pixmap.height()
        target_w = max(2, target_w - (target_w % 2))
        target_h = max(2, target_h - (target_h % 2))

        if self.grid_recording_width == 0 or self.grid_recording_height == 0:
            self.grid_recording_width = target_w
            self.grid_recording_height = target_h

        if pixmap.width() != target_w or pixmap.height() != target_h:
            pixmap = pixmap.scaled(target_w, target_h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
        return pixmap

    def _write_grid_frame(self, pixmap):
        if not (self.grid_recording_proc and self.grid_recording_proc.stdin):
            return
        if not pixmap or pixmap.isNull():
            return

        fitted = self._fit_pixmap_for_recording(pixmap)
        frame_bytes = self._pixmap_to_rgb_bytes(fitted)
        self.grid_recording_proc.stdin.write(frame_bytes)
        self.grid_recording_frame_count += 1

    def stop_grid_recording(self):
        msg = f"[GRID RECORDING] Stop requested, frames captured: {len(self.grid_recording_frames)}"
        print(msg)
        self._log_debug(msg)
        
        self.is_grid_recording = False
        self.grid_recording_timer.stop()

        self.btn_grid_record.setText("Record")
        self.btn_grid_record.setStyleSheet(
            "QPushButton { border: 1px solid #555; border-radius: 2px; background-color: #2a2a2a; padding: 2px 8px; } "
            "QPushButton:hover { background-color: #3a3a3a; }"
        )

        # Clear recording highlight
        self._restore_grid_highlight()

        if self.grid_recording_proc is not None:
            ret_code = None
            try:
                if self.grid_recording_proc.stdin:
                    self.grid_recording_proc.stdin.close()
                ret_code = self.grid_recording_proc.wait(timeout=8)
            except Exception:
                pass
            finally:
                self.grid_recording_proc = None

            if ret_code not in (0, None):
                self.update_status(f"Grid recording failed (ffmpeg code {ret_code})")

        if self.grid_recording_frame_count <= 0:
            msg = "[GRID RECORDING] No frames, capturing one more frame before save..."
            print(msg)
            self._log_debug(msg)
            self._capture_grid_frame()

        if self.grid_recording_frame_count > 0:
            msg = f"[GRID RECORDING] Calling _save_grid_recording with {self.grid_recording_frame_count} frames"
            print(msg)
            self._log_debug(msg)
            
            if self.grid_recording_start_time is None:
                from datetime import datetime
                self.grid_recording_start_time = datetime.now()
            self._save_grid_recording()
            
            msg = "[GRID RECORDING] _save_grid_recording completed"
            print(msg)
            self._log_debug(msg)
        else:
            msg = "Grid recording stopped (no frames captured)"
            print(msg)
            self._log_debug(msg)
            self.update_status(msg)

        self.update_status("Grid recording stopped")

    def _capture_grid_frame(self):
        if self.is_grid_recording:
            try:
                pixmap = self._capture_grid_pixmap()
                border = 3
                if pixmap and not pixmap.isNull():
                    w = pixmap.width()
                    h = pixmap.height()
                    if w > border * 2 and h > border * 2:
                        pixmap = pixmap.copy(border, border, w - (border * 2), h - (border * 2))
                    self._write_grid_frame(pixmap)

                    if self.grid_recording_frame_count % 30 == 1:  # Log every ~1 second at 30fps
                        msg = f"[GRID RECORDING] Captured {self.grid_recording_frame_count} frames"
                        print(msg)
                        self._log_debug(msg)
                else:
                    msg = f"[GRID RECORDING] Failed to capture pixmap - pixmap is None: {pixmap is None}, isNull: {pixmap.isNull() if pixmap else 'N/A'}"
                    print(msg)
                    self._log_debug(msg)
            except Exception as e:
                msg = f"[GRID RECORDING] Error in _capture_grid_frame: {type(e).__name__}: {str(e)}"
                print(msg)
                self._log_debug(msg)

    def _pixmap_to_rgb_bytes(self, pixmap):
        image = pixmap.toImage().convertToFormat(pixmap.toImage().Format.Format_RGB888)
        width = image.width()
        height = image.height()
        bytes_per_line = image.bytesPerLine()

        ptr = image.constBits()
        if hasattr(ptr, 'setsize'):
            ptr.setsize(bytes_per_line * height)
            raw = bytes(ptr)
        else:
            raw = ptr.tobytes()

        if bytes_per_line == width * 3:
            return raw

        row_size = width * 3
        packed = bytearray(row_size * height)
        for y in range(height):
            src_start = y * bytes_per_line
            src_end = src_start + row_size
            dst_start = y * row_size
            packed[dst_start:dst_start + row_size] = raw[src_start:src_end]
        return bytes(packed)

    def _save_grid_recording(self):
        """Finalize grid recording status after ffmpeg streaming."""
        try:
            if not hasattr(self, 'grid_recordings_dir'):
                return

            filepath = self.grid_recording_filepath
            if filepath and os.path.exists(filepath) and os.path.getsize(filepath) > 0:
                msg = f"[GRID RECORDING] MP4 saved successfully: {filepath}"
                print(msg)
                self._log_debug(msg)
                self.update_status(f"Grid MP4 saved: {filepath}")
                self.set_last_capture(filepath, "Recording")
            else:
                self.update_status("Grid recording save failed: empty output")

        except Exception as e:
            msg = f"[GRID RECORDING] Fatal error: {type(e).__name__}: {str(e)}"
            print(msg)
            self._log_debug(msg)
            self.update_status(f"Grid recording error: {str(e)}")
        finally:
            msg = f"[GRID RECORDING] Cleanup: {len(self.grid_recording_frames)} frames, clearing..."
            self._log_debug(msg)
            self.grid_recording_frames = []

    def trigger_apps_refresh(self):
        """Ververst de APPS tab na een korte vertraging."""
        if hasattr(self, 'tab_apps'):
            # Wacht 200ms zodat Windows tijd heeft om de 'SetParent' te verwerken
            QTimer.singleShot(200, self.tab_apps.refresh_apps)

    # Signal handlers voor NativeWindowManager
    def on_window_state_changed(self, tile_id: str, state):
        """Handle window state changes"""
        logging.debug(f"[{tile_id}] State changed: {state.value}")
    
    def on_embed_success(self, tile_id: str, hwnd: int):
        """Handle successful embedding"""
        logging.info(f"[{tile_id}] Embedded HWND {hwnd}")
        # Find tile en update UI
        for tile in self.tile_instances:
            if hasattr(tile, 'list_index') and tile.list_index == int(tile_id):
                tile.on_embed_success(hwnd)
    
    def on_embed_failed(self, tile_id: str, reason: str):
        """Handle embedding failure"""
        logging.warning(f"[{tile_id}] Embed failed: {reason}")
        # Find tile en update UI
        for tile in self.tile_instances:
            if hasattr(tile, 'list_index') and tile.list_index == int(tile_id):
                tile.on_embed_failed(reason)

    def changeEvent(self, event):
        """Handle window state changes - minimize/restore"""
        if event.type() == QEvent.WindowStateChange:
            if self.windowState() & Qt.WindowState.WindowMinimized:
                # Window is being minimized - disable webview updates
                self.is_minimized = True
                for tile in self.tile_instances:
                    if hasattr(tile, 'web_view'):
                        tile.web_view.setUpdatesEnabled(False)
            else:
                # Window is being restored - re-enable webview updates
                if self.is_minimized:
                    self.is_minimized = False
                    for tile in self.tile_instances:
                        if hasattr(tile, 'web_view'):
                            tile.web_view.setUpdatesEnabled(True)
        super().changeEvent(event)

    def ensure_config_consistency(self):
        used_slots = set()
        for i, tile in enumerate(self.cfg.get("tiles", [])):
            if "slot" not in tile: tile["slot"] = -1
            if "span" not in tile: tile["span"] = 1
            used_slots.add(tile["slot"])

    def get_local_ip(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(('8.8.8.8', 80))
            ip = s.getsockname()[0]
        except Exception:
            ip = '127.0.0.1'
        finally:
            s.close()
        return ip

    def get_available_ips(self):
        """Haalt alle IPv4 adressen op van de lokale netwerkadapters."""
        ip_list = []
        # Methode 1: Via socket connectie (vindt de primaire interface)
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(('8.8.8.8', 80))
            ip = s.getsockname()[0]
            ip_list.append(ip)
            s.close()
        except Exception: pass

        # Methode 2: Hostname resolutie (vindt overige adapters zoals WiFi/VPN)
        try:
            hostname = socket.gethostname()
            _, _, ips = socket.gethostbyname_ex(hostname)
            for ip in ips:
                if not ip.startswith("127.") and ip not in ip_list:
                    ip_list.append(ip)
        except Exception: pass

        if not ip_list: ip_list = ['127.0.0.1']
        return sorted(list(set(ip_list)))

    def update_web_credentials(self):
        user = self.inp_web_user.text().strip()
        pwd = self.inp_web_pass.text().strip()
        
        # Update config live
        self.cfg["web_auth_user"] = user if user else "admin"
        self.cfg["web_auth_pass"] = pwd if pwd else "1234"
        self.mark_dirty()
        
        # Update meteen de URL displays (zodat API link klopt)
        self.update_web_url_display()

    def update_web_url_display(self):
        selected_ip = self.combo_ips.currentText()
        port = 8080

        # Viewer URL (Blijft hetzelfde)
        new_web_url = f"http://{selected_ip}:{port}"
        html = f'<a href="{new_web_url}" style="color: #00d5ff; text-decoration: none;">{new_web_url}</a>'
        # Only update if changed to prevent flicker
        if not hasattr(self, 'current_web_url') or self.current_web_url != new_web_url:
            self.current_web_url = new_web_url
            self.lbl_url_display.setText(html)

        # API URL (Nu MET dynamische user:pass)
        user = self.cfg.get("web_auth_user", "admin")
        pw = self.cfg.get("web_auth_pass", "1234")
        new_api_url = f"http://{user}:{pw}@{selected_ip}:{port}/api/load_preset/1"
        if not hasattr(self, 'current_api_url') or self.current_api_url != new_api_url:
            self.current_api_url = new_api_url
            self.lbl_api_display.setText(self.current_api_url)

    def copy_web_url(self):
        clipboard = QApplication.clipboard()
        url = getattr(self, 'current_web_url', "")
        clipboard.setText(url)
        self.update_status("Viewer URL copied!")

    def copy_api_url(self):
        clipboard = QApplication.clipboard()
        url = getattr(self, 'current_api_url', "")
        clipboard.setText(url)
        self.update_status("API Command copied!")

    def init_ui(self):
        self.setWindowTitle("Multiviewer Pro")
        self.resize(1500, 950)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(0,0,0,0)
        main_layout.setSpacing(0)

        # Top Bar
        self.topbar = QFrame()
        self.topbar.setObjectName("TopBar")
        self.topbar.setFixedHeight(50)
        
        # De hoofdlayout voor de knoppen (links en rechts)
        top_layout = QHBoxLayout(self.topbar)
        top_layout.setContentsMargins(10, 0, 10, 0)

        # 1. LINKER KANT
        self.btn_toggle_sidebar = QPushButton("<")
        self.btn_toggle_sidebar.setFixedSize(30, 30)
        self.btn_toggle_sidebar.clicked.connect(self.toggle_sidebar)
        
        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("StatusLabel")
        
        top_layout.addWidget(self.btn_toggle_sidebar)
        top_layout.addWidget(self.status_label)
        
        # HIER DE STRETCH: Dit duwt alles wat hierna komt naar de uiterste rechterkant
        top_layout.addStretch(1) 

        # 2. MIDDEN (DE TITEL) - OVERLAY POSITIONING (PERFECT CENTER)
        self.lbl_brand = QLabel("Multiviewer Pro", self.topbar)
        self.lbl_brand.setObjectName("BrandTitle")
        self.lbl_brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_brand.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.lbl_brand.raise_()

        # 3. RECHTER KANT
        btn_grid = QPushButton("Grid")
        btn_grid.clicked.connect(self.restore_grid)
        btn_reload = QPushButton("Reload")
        btn_reload.clicked.connect(self.reload_grid_tiles)
        btn_kiosk = QPushButton("Kiosk")
        btn_kiosk.clicked.connect(self.toggle_kiosk)

        self.btn_grid_snapshot = QPushButton("Snapshot")
        self.btn_grid_snapshot.clicked.connect(self.take_grid_snapshot)

        self.btn_grid_record = QPushButton("Record")
        self.btn_grid_record.clicked.connect(self.toggle_grid_recording)

        self.btn_grid_ndi = QPushButton("📡 NDI")
        self.btn_grid_ndi.clicked.connect(self.toggle_grid_ndi)
        self.btn_grid_ndi.setToolTip("Start/Stop NDI output van volledige grid")

        self.btn_open_last_capture = QToolButton()
        self.btn_open_last_capture.setText("Open Last")
        self.btn_open_last_capture.setEnabled(False)
        self.btn_open_last_capture.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)

        self.capture_menu = QMenu(self)
        self.capture_menu.aboutToShow.connect(self._update_capture_menu)

        self.open_last_action = QAction("Open Last", self)
        self.open_last_action.triggered.connect(self.open_last_capture)
        self.btn_open_last_capture.setDefaultAction(self.open_last_action)
        self.btn_open_last_capture.setMenu(self.capture_menu)

        topbar_buttons = [
            btn_grid,
            btn_reload,
            btn_kiosk,
            self.btn_grid_snapshot,
            self.btn_grid_record,
            self.btn_grid_ndi,
            self.btn_open_last_capture,
        ]
        for b in topbar_buttons:
            b.setFixedHeight(24)
            b.setStyleSheet(
                "QPushButton, QToolButton { border: 1px solid #555; border-radius: 2px; background-color: #2a2a2a; padding: 2px 8px; } "
                "QPushButton:hover, QToolButton:hover { background-color: #3a3a3a; } "
                "QToolButton { padding: 2px 18px 2px 8px; } "
                "QToolButton::menu-indicator { subcontrol-origin: padding; subcontrol-position: right center; width: 12px; }"
            )

        top_layout.addWidget(btn_grid)
        top_layout.addWidget(btn_reload)
        top_layout.addWidget(btn_kiosk)
        top_layout.addWidget(self.btn_grid_snapshot)
        top_layout.addWidget(self.btn_grid_record)
        top_layout.addWidget(self.btn_grid_ndi)
        top_layout.addWidget(self.btn_open_last_capture)
        
        main_layout.addWidget(self.topbar)

        # Body
        body_container = QWidget()
        body_layout = QHBoxLayout(body_container)
        body_layout.setContentsMargins(0,0,0,0)
        body_layout.setSpacing(0)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(340) 
        self.sidebar.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        sidebar_layout = QVBoxLayout(self.sidebar)

        # Tabs
        self.tabs_sidebar = QTabWidget()
        self.tabs_sidebar.setObjectName("SidebarTabs")
        self.tabs_sidebar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        
        self.tab_grids = QWidget()
        layout_grids = QVBoxLayout(self.tab_grids)
        layout_grids.setContentsMargins(5, 10, 5, 5)
        self.layout_btns = []
        btn_grid_layout = QGridLayout()
        btn_grid_layout.setSpacing(8)
        
        for i in range(1, 7):
            btn = QPushButton(f"{i}×{i}")
            btn.setCheckable(True)
            btn.setMinimumHeight(30)
            btn.setObjectName("LayoutBtn")
            btn.clicked.connect(lambda checked, n=i: self.change_layout(n))
            self.layout_btns.append(btn)
            idx = i - 1
            row = idx // 3
            col = idx % 3
            btn_grid_layout.addWidget(btn, row, col)

        self.btn_custom_layout = QPushButton("Custom")
        self.btn_custom_layout.setCheckable(True)
        self.btn_custom_layout.setMinimumHeight(30)
        self.btn_custom_layout.setObjectName("LayoutBtn")
        self.btn_custom_layout.clicked.connect(self.open_custom_layout_dialog)
        btn_grid_layout.addWidget(self.btn_custom_layout, 2, 0, 1, 3)

        layout_grids.addLayout(btn_grid_layout)
        layout_grids.addStretch()

        # ---------------------------------------------------------
        # TAB 2: PRESETS (60 knoppen, max 9 zichtbaar + scroll)
        # ---------------------------------------------------------
        self.tab_presets = QWidget()
        layout_presets = QVBoxLayout(self.tab_presets)
        layout_presets.setContentsMargins(5, 10, 5, 5)
        
        # 1. De Actie-knoppen (Save/Rename/Clear)
        action_layout = QHBoxLayout()
        action_layout.setSpacing(2)
        
        self.btn_mode_save = QPushButton("Save")
        self.btn_mode_save.setCheckable(True)
        self.btn_mode_save.setFixedHeight(28)
        self.btn_mode_save.clicked.connect(lambda: self.set_preset_action_mode('save'))
        
        self.btn_mode_rename = QPushButton("Rename")
        self.btn_mode_rename.setCheckable(True)
        self.btn_mode_rename.setFixedHeight(28)
        self.btn_mode_rename.clicked.connect(lambda: self.set_preset_action_mode('rename'))
        
        self.btn_mode_clear = QPushButton("Clear")
        self.btn_mode_clear.setCheckable(True)
        self.btn_mode_clear.setFixedHeight(28)
        self.btn_mode_clear.clicked.connect(lambda: self.set_preset_action_mode('clear'))
        
        action_layout.addWidget(self.btn_mode_save)
        action_layout.addWidget(self.btn_mode_rename)
        action_layout.addWidget(self.btn_mode_clear)
        layout_presets.addLayout(action_layout)
        layout_presets.addSpacing(5)

        # 2. De Scroll Area voor de 60 knoppen
        self.preset_scroll = QScrollArea()
        self.preset_scroll.setWidgetResizable(True)
        # Horizontaal uit, Verticaal automatisch aan als het nodig is
        self.preset_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.preset_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.preset_scroll.setStyleSheet("background: transparent; border: none;")
        
        # Container widget IN de scroll area
        self.preset_container = QWidget()
        self.preset_grid_layout = QGridLayout(self.preset_container)
        self.preset_grid_layout.setSpacing(4)
        self.preset_grid_layout.setContentsMargins(0, 0, 0, 0)
        
        self.preset_btns = []
        
        # LOOP TOT 60 (range stopt voor 61)
        for i in range(1, 61):
            btn = PresetButton(f"{i}")
            btn.setMinimumHeight(35)
            btn.setObjectName("PresetBtn")
            btn.setProperty("slot_id", i)
            btn.clicked.connect(lambda _, n=i: self.handle_preset_click(n))
            
            # Grid berekening: 3 kolommen breed
            row = (i - 1) // 3
            col = (i - 1) % 3
            
            self.preset_grid_layout.addWidget(btn, row, col)
            self.preset_btns.append(btn)
            
        self.preset_scroll.setWidget(self.preset_container)
        
        # AANPASSING: Hoogte vastzetten op +/- 125px (genoeg voor 3 rijen van 35px + spacing)
        self.preset_scroll.setFixedHeight(125)
        
        layout_presets.addWidget(self.preset_scroll)
        
        # AANPASSING: Duw de lege ruimte naar onderen
        layout_presets.addStretch()

        # --- BEGIN VERVANGEND BLOK VOOR WEB TAB ---
        self.tab_web = QWidget()
        layout_web = QVBoxLayout(self.tab_web)
        layout_web.setContentsMargins(10, 15, 10, 10)
        layout_web.setSpacing(10)

        info_card = QFrame()
        info_card.setObjectName("WebInfoCard")
        # Styling voor het kaartje
        info_card.setStyleSheet("""
            QFrame#WebInfoCard { background-color: #1a1a1a; border: 1px solid #333; border-radius: 6px; }
            QLabel { border: none; background: transparent; }
            QComboBox { 
                background-color: #0b0b0b; border: 1px solid #444; 
                color: #00d5ff; padding: 4px; border-radius: 4px; min-height: 20px;
            }
        """)

        card_layout = QVBoxLayout(info_card)
        card_layout.setContentsMargins(10, 10, 10, 10)
        card_layout.setSpacing(8)

        # === NIEUW: SECURITY SECTIE ===
        lbl_sec = QLabel("Security Settings 🔒")
        lbl_sec.setStyleSheet("color: #888; font-weight: bold; font-size: 11px; text-transform: uppercase;")
        card_layout.addWidget(lbl_sec)

        sec_row = QHBoxLayout()
        sec_row.setSpacing(5)
        
        self.inp_web_user = QLineEdit()
        self.inp_web_user.setPlaceholderText("User")
        self.inp_web_user.setText(self.cfg.get("web_auth_user", "admin"))
        self.inp_web_user.textChanged.connect(self.update_web_credentials)

        self.inp_web_pass = QLineEdit()
        self.inp_web_pass.setPlaceholderText("Pass")
        self.inp_web_pass.setText(self.cfg.get("web_auth_pass", "1234"))
        self.inp_web_pass.textChanged.connect(self.update_web_credentials)
        
        sec_row.addWidget(QLabel("User:"))
        sec_row.addWidget(self.inp_web_user)
        sec_row.addWidget(QLabel("Pass:"))
        sec_row.addWidget(self.inp_web_pass)
        
        card_layout.addLayout(sec_row)

        # Lijntje eronder
        line_sep0 = QFrame()
        line_sep0.setFrameShape(QFrame.Shape.HLine)
        line_sep0.setStyleSheet("background-color: #333; margin-top: 5px; margin-bottom: 5px;")
        card_layout.addWidget(line_sep0)
        # ==============================
        
        # --- DEEL 1: VIEWER ---
        lbl_title = QLabel("LAN Viewer Access 🌐")
        lbl_title.setStyleSheet("color: #888; font-weight: bold; font-size: 11px; text-transform: uppercase;")
        card_layout.addWidget(lbl_title)
        
        self.combo_ips = QComboBox()
        ips = self.get_available_ips()
        self.combo_ips.addItems(ips)
        
        default_ip = self.get_local_ip()
        idx = self.combo_ips.findText(default_ip)
        if idx >= 0: self.combo_ips.setCurrentIndex(idx)
        
        self.combo_ips.currentIndexChanged.connect(self.update_web_url_display)
        card_layout.addWidget(self.combo_ips)

        self.lbl_url_display = QLabel()
        self.lbl_url_display.setOpenExternalLinks(True) 
        self.lbl_url_display.setStyleSheet("font-size: 14px; margin-top: 2px; font-weight: bold;")
        card_layout.addWidget(self.lbl_url_display)

        btn_copy_url = QPushButton("Copy Viewer Link")
        btn_copy_url.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_copy_url.setStyleSheet("""
            QPushButton { background-color: #252525; border: 1px solid #444; color: #ccc; border-radius: 4px; padding: 4px 10px; font-size: 11px; }
            QPushButton:hover { background-color: #333; color: #fff; border-color: #555; }
        """)
        btn_copy_url.clicked.connect(self.copy_web_url)
        card_layout.addWidget(btn_copy_url)

        # --- LIJNTJE TUSSEN VIEWER EN API ---
        line_sep = QFrame()
        line_sep.setFrameShape(QFrame.Shape.HLine)
        line_sep.setStyleSheet("background-color: #333; margin-top: 5px; margin-bottom: 5px;")
        card_layout.addWidget(line_sep)

        # --- DEEL 2: API (NIEUW) ---
        lbl_api_title = QLabel("Remote Control API 🎛️")
        lbl_api_title.setStyleSheet("color: #888; font-weight: bold; font-size: 11px; text-transform: uppercase;")
        card_layout.addWidget(lbl_api_title)

        self.lbl_api_display = QLabel()
        self.lbl_api_display.setWordWrap(True)
        self.lbl_api_display.setStyleSheet("color: #00d5ff; font-family: Consolas, monospace; font-size: 11px; margin-top: 2px;")
        card_layout.addWidget(self.lbl_api_display)
        
        lbl_api_hint = QLabel("Use this URL in Stream Deck / Companion (Generic HTTP)")
        lbl_api_hint.setStyleSheet("color: #666; font-size: 10px; font-style: italic;")
        card_layout.addWidget(lbl_api_hint)

        btn_copy_api = QPushButton("Copy Preset 1 Command")
        btn_copy_api.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_copy_api.setStyleSheet("""
            QPushButton { background-color: #252525; border: 1px solid #444; color: #ccc; border-radius: 4px; padding: 4px 10px; font-size: 11px; }
            QPushButton:hover { background-color: #333; color: #fff; border-color: #555; }
        """)
        btn_copy_api.clicked.connect(self.copy_api_url)
        card_layout.addWidget(btn_copy_api)
        
        layout_web.addWidget(info_card)
        
        self.update_web_url_display()
        # --- EINDE VERVANGEND BLOK ---
        
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        line.setStyleSheet("border: none; background-color: #333; max-height: 1px;")
        layout_web.addWidget(line)

        lbl_web_info = QLabel("Visible Presets:")
        lbl_web_info.setStyleSheet("color: #eee; font-size: 13px; font-weight: bold; margin-top: 5px;")
        layout_web.addWidget(lbl_web_info)

        self.web_scroll_area = QScrollArea()
        self.web_scroll_area.setWidgetResizable(True) 
        self.web_scroll_area.setStyleSheet("background: transparent; border: none;")
        self.web_scroll_area.setMaximumHeight(400) # Stel een limiet in, bijv. 400px
        # BROWSERS: Geen scrollbars - ze passen zich zelf aan via CSS/responsive design
        self.web_scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.web_scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.web_list_container = QWidget()
        self.web_list_layout = QVBoxLayout(self.web_list_container)
        self.web_list_layout.setSpacing(2)
        self.web_list_layout.setContentsMargins(0,0,0,0)
        self.web_list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.web_scroll_area.setWidget(self.web_list_container)
        layout_web.addWidget(self.web_scroll_area)

        # --- SCANNER TAB ---
        self.tab_scanner = ScannerTab(self)
        self.tab_apps = AppTab(self)
        self.tab_plugins = PluginTab(self)
        
        self.tabs_sidebar.addTab(self.tab_grids, "Grids")
        self.tabs_sidebar.addTab(self.tab_presets, "Presets")
        self.tabs_sidebar.addTab(self.tab_web, "WEB")
        self.tabs_sidebar.addTab(self.tab_scanner, "SCAN")
        self.tabs_sidebar.addTab(self.tab_apps, "APPS")
        self.tabs_sidebar.addTab(self.tab_plugins, "PLUGINS")
        
        self.tabs_sidebar.currentChanged.connect(self.adjust_sidebar_height)
        sidebar_layout.addWidget(self.tabs_sidebar)
        sidebar_layout.addSpacing(5)

        sidebar_layout.addSpacing(10)
        action_row = QHBoxLayout()
        btn_add = DraggableButton("+ Add Browser")
        btn_add.setMinimumHeight(35)
        btn_add.clicked.connect(self.add_tile)
        self.btn_save = QPushButton("Save Config")
        self.btn_save.setMinimumHeight(35)
        self.btn_save.clicked.connect(self.save_config)
        action_row.addWidget(btn_add)
        action_row.addWidget(self.btn_save)
        sidebar_layout.addLayout(action_row)
        
        file_row = QHBoxLayout()
        btn_load_file = QPushButton("📂 Load")
        btn_load_file.clicked.connect(self.load_config_file)
        btn_save_file = QPushButton("💾 Save As")
        btn_save_file.clicked.connect(self.save_config_file)
        file_row.addWidget(btn_load_file)
        file_row.addWidget(btn_save_file)
        sidebar_layout.addLayout(file_row)

        sidebar_layout.addSpacing(15)
        tiles_header_row = QHBoxLayout()
        lbl_tiles = QLabel("Sources")
        lbl_tiles.setStyleSheet("font-weight: bold; font-size: 14px;")
        self.btn_collapse_all = QPushButton("⌃") 
        self.btn_collapse_all.setFixedSize(30, 30)
        self.btn_collapse_all.clicked.connect(self.toggle_collapse_all)
        tiles_header_row.addWidget(lbl_tiles)
        tiles_header_row.addStretch()
        tiles_header_row.addWidget(self.btn_collapse_all)
        sidebar_layout.addLayout(tiles_header_row)

        # Zoom All slider
        zoom_all_layout = QHBoxLayout()
        zoom_all_layout.setContentsMargins(0, 0, 0, 0)
        zoom_all_layout.setSpacing(5)
        
        lbl_zoom_all = QLabel("Zoom All:")
        lbl_zoom_all.setStyleSheet("color: #00d5ff; font-weight: bold; font-size: 11px;")
        lbl_zoom_all.setFixedWidth(65)
        
        self.slider_zoom_all = NoScrollSlider(Qt.Orientation.Horizontal)
        self.slider_zoom_all.setMinimum(25)
        self.slider_zoom_all.setMaximum(200)
        self.slider_zoom_all.setValue(100)
        self.slider_zoom_all.valueChanged.connect(self.on_zoom_all_changed)
        
        self.lbl_zoom_all_value = QLabel("100%")
        self.lbl_zoom_all_value.setFixedWidth(45)
        self.lbl_zoom_all_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_zoom_all_value.setStyleSheet("color: #00d5ff; font-weight: bold; font-size: 10px;")
        
        zoom_all_layout.addWidget(lbl_zoom_all)
        zoom_all_layout.addWidget(self.slider_zoom_all)
        zoom_all_layout.addWidget(self.lbl_zoom_all_value)
        
        sidebar_layout.addSpacing(5)
        sidebar_layout.addLayout(zoom_all_layout)
        sidebar_layout.addSpacing(5)

        self.editor_scroll = QScrollArea()
        self.editor_scroll.setWidgetResizable(True)
        self.editor_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.editor_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.editor_scroll.setObjectName("ScrollArea")
        self.editor_container = SourcesDropContainer(self)
        self.editor_layout = QVBoxLayout(self.editor_container)
        self.editor_layout.setContentsMargins(0,5,0,0)
        self.editor_layout.addStretch() 
        self.editor_scroll.setWidget(self.editor_container)
        sidebar_layout.addWidget(self.editor_scroll)

        bottom_row = QHBoxLayout()
        btn_about = QPushButton("About ℹ")
        btn_about.setObjectName("BtnSubtle")
        btn_about.setFixedWidth(70)
        btn_about.clicked.connect(self.show_about_dialog)
        bottom_row.addWidget(btn_about)
        bottom_row.addStretch()
        btn_shortcuts = QPushButton("Shortcuts ⌨") 
        btn_shortcuts.setObjectName("BtnSubtle")
        btn_shortcuts.setFixedWidth(90)
        btn_shortcuts.clicked.connect(self.show_shortcuts_dialog)
        bottom_row.addWidget(btn_shortcuts)
        sidebar_layout.addLayout(bottom_row)

        content_area = QFrame()
        content_layout = QVBoxLayout(content_area)
        content_layout.setContentsMargins(0,0,0,0)

        self.stack = QStackedWidget()
        self.grid_page = QWidget()
        self.grid_page.setObjectName("GridPage")
        self._grid_default_stylesheet = "QWidget#GridPage { border: 0px solid transparent; }"
        self.grid_page.setStyleSheet(self._grid_default_stylesheet)
        self.grid_layout = QGridLayout(self.grid_page)
        self.grid_layout.setContentsMargins(5,5,5,5) 
        self.grid_layout.setSpacing(4)
        self.stack.addWidget(self.grid_page)

        self.grid_overlay = GridOverlay(self.grid_page)
        self.grid_overlay.hide()

        self.focus_page = QWidget()
        self.focus_layout = QVBoxLayout(self.focus_page)
        self.focus_layout.setContentsMargins(0,0,0,0)
        self.stack.addWidget(self.focus_page)
        self.stack.currentChanged.connect(lambda _: self.sync_focus_buttons())

        content_layout.addWidget(self.stack)
        body_layout.addWidget(self.sidebar)
        body_layout.addWidget(content_area)
        main_layout.addWidget(body_container)

        self.setup_shortcuts()
        QTimer.singleShot(0, self.adjust_sidebar_height)

    # Voeg dit toe in de class MultiViewerApp
    def closeEvent(self, event):
        # 1. Loop door alle tegels en geef vensters terug aan Windows
        for tile in self.tile_instances:
            if getattr(tile, 'embedded_hwnd', None):
                tile.release_window()
        
        # 2. Shutdown NativeWindowManager
        if self.window_manager:
            self.window_manager.stop()
        
        # 3. Stop alle plugins
        if hasattr(self, 'plugin_manager'):
            self.plugin_manager.stop_all()

        # 4. Stop alle stream proxies
        if hasattr(self, 'stream_manager'):
            self.stream_manager.stop_all()

        # 5. Stop NDI manager
        if hasattr(self, 'ndi_manager') and self.ndi_manager:
            self.ndi_manager.stop_all()

        # 6. Stop System Monitor
        if hasattr(self, 'sysmon') and self.sysmon:
            self.sysmon.stop()

        # 4. Stop de scanners en servers
        if hasattr(self, 'web_thread'):
            self.web_thread.terminate()
            self.web_thread.wait()
            
        event.accept()

    def resizeEvent(self, event):
        if hasattr(self, 'grid_overlay'):
            self.grid_overlay.setGeometry(self.grid_page.rect())
        
        if hasattr(self, 'lbl_brand') and hasattr(self, 'topbar'):
            # Brand label perfect gecentreerd over volledige topbar breedte
            self.lbl_brand.setGeometry(0, 0, self.topbar.width(), 50)
            
        if self.has_ever_used_native_apps:
            self.schedule_native_refresh()

        if hasattr(self, 'tabs_sidebar'):
            self.adjust_sidebar_height()

        super().resizeEvent(event)
    
    def showEvent(self, event):
        # Bij eerste keer tonen: zet label geometrie correct
        if hasattr(self, 'lbl_brand') and hasattr(self, 'topbar'):
            self.lbl_brand.setGeometry(0, 0, self.topbar.width(), 50)
        super().showEvent(event)

    def adjust_sidebar_height(self):
        current_widget = self.tabs_sidebar.currentWidget()
        if not current_widget: return

        current_widget.layout().activate()
        
        # Bereken de benodigde hoogte
        content_height = current_widget.sizeHint().height()
        tab_bar_height = self.tabs_sidebar.tabBar().height()
        
        total_needed = content_height + tab_bar_height + 10
        
        # Dynamische cap op basis van actuele vensterhoogte,
        # zodat onderliggende controls (About/Shortcuts) altijd zichtbaar blijven.
        dynamic_cap = max(260, self.height() - 300)
        final_height = min(total_needed, 680, dynamic_cap)

        # Gebruik GEEN fixed height: anders kan WEB-tab de volledige sidebar oprekken.
        # Met max-height blijft de tabs-sectie flexibel en blijven knoppen onderaan zichtbaar.
        self.tabs_sidebar.setMinimumHeight(0)
        self.tabs_sidebar.setMaximumHeight(final_height)
        self.tabs_sidebar.updateGeometry()
        
        # Forceer de layout van de zijbalk om alles weer op zijn plek te zetten
        if hasattr(self, 'sidebar'):
            self.sidebar.layout().activate()

    def update_drop_highlight(self, slot_id, span, span_rows=None, span_cols=None, dragging_list_index=-1):
        # Handle backward compatibility: if span_rows/span_cols not provided, use span
        if span_rows is None:
            span_rows = span
        if span_cols is None:
            span_cols = span
            
        # Use per-slot highlights when native apps are on grid or were used before
        has_native_on_grid = any(
            (t.get('slot', -1) >= 0) and (t.get('url', '') or '').strip().startswith('native://')
            for t in self.cfg.get('tiles', [])
        )
        use_slot_highlight = has_native_on_grid or self.has_ever_used_native_apps
        
        if use_slot_highlight:
            self.grid_overlay.hide()
        else:
            self._clear_empty_slot_highlights()
            self.grid_overlay.show()
            self.grid_overlay.raise_()
        
        row = slot_id // self.layout_cols
        col = slot_id % self.layout_cols
        
        if (row + span_rows > self.layout_rows) or (col + span_cols > self.layout_cols):
            if use_slot_highlight:
                self._set_empty_slot_highlights(slot_id, span_rows, False, span_cols)
            else:
                item = self.grid_layout.itemAtPosition(row, col)
                if item and item.widget():
                    self.grid_overlay.set_highlight(item.widget().geometry(), False)
            return

        is_valid = True
        needed_slots = set()
        for r in range(row, row + span_rows):
            for c in range(col, col + span_cols):
                needed_slots.add(r * self.layout_cols + c)

        # Check if we're dragging from sidebar (source not on grid yet)
        dragging_from_sidebar = False
        if dragging_list_index >= 0 and dragging_list_index < len(self.cfg['tiles']):
            if self.cfg['tiles'][dragging_list_index].get('slot', -1) == -1:
                dragging_from_sidebar = True

        for idx, tile in enumerate(self.cfg['tiles']):
            # Skip the tile currently being dragged
            if dragging_list_index >= 0 and idx == dragging_list_index:
                continue
                
            if tile.get('slot', -1) == -1: continue
            
            t_row = tile['slot'] // self.layout_cols
            t_col = tile['slot'] % self.layout_cols
            t_span = tile.get('span', 1)
            t_span_rows = tile.get('span_rows', t_span)
            t_span_cols = tile.get('span_cols', t_span)
            
            intersects = False
            for r in range(t_row, t_row + t_span_rows):
                for c in range(t_col, t_col + t_span_cols):
                    s_idx = r * self.layout_cols + c
                    if s_idx in needed_slots:
                        intersects = True
                        break
            
            if intersects:
                # Als we van de sidebar slepen (niet op grid), sta REPLACE toe (1x1 op 1x1)
                if dragging_from_sidebar and span_rows == 1 and span_cols == 1 and t_span_rows == 1 and t_span_cols == 1:
                    is_valid = True
                # Als beide tiles 1x1 zijn, sta swap/replace toe
                elif span_rows == 1 and span_cols == 1 and t_span_rows == 1 and t_span_cols == 1: 
                    is_valid = True 
                else: 
                    is_valid = False
                break

        if use_slot_highlight:
            self._set_empty_slot_highlights(slot_id, span_rows, is_valid, span_cols)
            return

        tl_item = self.grid_layout.itemAtPosition(row, col)
        br_item = self.grid_layout.itemAtPosition(row + span_rows - 1, col + span_cols - 1)
        
        if tl_item and br_item:
            tl_rect = tl_item.widget().geometry()
            br_rect = br_item.widget().geometry()
            full_rect = tl_rect.united(br_rect)
            self.grid_overlay.set_highlight(full_rect, is_valid)

    def clear_drop_highlight(self):
        if hasattr(self, 'grid_overlay'):
            self.grid_overlay.hide()
        self._clear_empty_slot_highlights()

    def _clear_empty_slot_highlights(self):
        if not self._highlighted_empty_slots:
            return
        for widget in list(self._highlighted_empty_slots):
            try:
                widget.set_drop_highlight(False)
            except Exception:
                pass
        self._highlighted_empty_slots.clear()

    def _set_empty_slot_highlights(self, slot_id, span_rows, is_valid, span_cols=None):
        # Backward compatibility: if span_cols not provided, use span_rows (square)
        if span_cols is None:
            span_cols = span_rows
            
        self._clear_empty_slot_highlights()
        if slot_id < 0:
            return
        total_slots = self.layout_rows * self.layout_cols
        if slot_id >= total_slots:
            return

        row = slot_id // self.layout_cols
        col = slot_id % self.layout_cols
        if (row + span_rows > self.layout_rows) or (col + span_cols > self.layout_cols):
            span_rows = 1
            span_cols = 1

        for r in range(row, row + span_rows):
            for c in range(col, col + span_cols):
                item = self.grid_layout.itemAtPosition(r, c)
                if item and isinstance(item.widget(), EmptyGridSlot):
                    widget = item.widget()
                    widget.set_drop_highlight(True, is_valid)
                    self._highlighted_empty_slots.add(widget)
    
    def get_slot_from_global_pos(self, global_pos):
        grid_pos = self.grid_page.mapFromGlobal(global_pos)
        width = self.grid_page.width()
        height = self.grid_page.height()
        if width == 0 or height == 0: return -1
        cell_w = width / self.layout_cols
        cell_h = height / self.layout_rows
        col = int(grid_pos.x() / cell_w)
        row = int(grid_pos.y() / cell_h)
        col = max(0, min(col, self.layout_cols - 1))
        row = max(0, min(row, self.layout_rows - 1))
        return row * self.layout_cols + col

    def start_tile_resize(self, tile_widget, handle_loc, global_pos):
        self.resizing_tile = tile_widget
        self.resize_handle_loc = handle_loc
        self.resize_start_slot = tile_widget.data.get('slot', tile_widget.slot_id)  # Get CURRENT slot, not original
        self.resize_start_pos = global_pos  # Track start position to detect actual movement
        self.resize_has_moved = False  # Flag to track if user actually moved
        
        # Clear any existing overlay from previous operations
        self.clear_drop_highlight()
        
        pixmap = tile_widget.grab()
        ghost_pix = QPixmap(pixmap.size())
        ghost_pix.fill(Qt.transparent)
        painter = QPainter(ghost_pix)
        painter.setOpacity(0.6)
        painter.drawPixmap(0, 0, pixmap)
        painter.end()
        
        self.resize_ghost = QLabel(self.grid_page)
        self.resize_ghost.setPixmap(ghost_pix)
        self.resize_ghost.setScaledContents(True)
        self.resize_ghost.setGeometry(tile_widget.geometry())
        self.resize_ghost.show()

        self.orig_row = self.resize_start_slot // self.layout_cols
        self.orig_col = self.resize_start_slot % self.layout_cols
        self.orig_span = tile_widget.data.get('span', 1)  # Get CURRENT span, not original
        self.orig_span_rows = tile_widget.data.get('span_rows', self.orig_span)
        self.orig_span_cols = tile_widget.data.get('span_cols', self.orig_span)
        
        tile_widget.data['slot'] = -1
        tile_widget.hide()
        
        self.refresh_grid_layout() 
        self.resize_ghost.raise_()

        QApplication.processEvents()
        self.update_status(f"Resizing tile... ({handle_loc})")

    def update_tile_resize(self, global_pos):
        if not hasattr(self, 'resizing_tile') or not self.resizing_tile: return

        # Check if user has actually moved (at least 5 pixels)
        if hasattr(self, 'resize_start_pos') and self.resize_start_pos:
            distance = (global_pos - self.resize_start_pos).manhattanLength()
            if distance > 5:
                self.resize_has_moved = True

        current_hover_slot = self.get_slot_from_global_pos(global_pos)
        cur_row = current_hover_slot // self.layout_cols
        cur_col = current_hover_slot % self.layout_cols
        
        # Resize modes:
        # - Corner resize: tegenovergestelde hoek VAST, onafhankelijke row/col scaling
        # - Edge resize: tegenovergestelde edge VAST, alleen die richting schalen
        
        orig_top = self.orig_row
        orig_bottom = self.orig_row + self.orig_span_rows - 1
        orig_left = self.orig_col
        orig_right = self.orig_col + self.orig_span_cols - 1
        
        # Bepaal nieuwe grenzen gebaseerd op welke handle wordt gesleept
        if self.resize_handle_loc == 'tl':
            # TL beweegt, BR VAST
            new_top = cur_row
            new_bottom = orig_bottom
            new_left = cur_col
            new_right = orig_right
        elif self.resize_handle_loc == 'tr':
            # TR beweegt, BL VAST
            new_top = cur_row
            new_bottom = orig_bottom
            new_left = orig_left
            new_right = cur_col
        elif self.resize_handle_loc == 'bl':
            # BL beweegt, TR VAST
            new_top = orig_top
            new_bottom = cur_row
            new_left = cur_col
            new_right = orig_right
        elif self.resize_handle_loc == 'br':
            # BR beweegt, TL VAST
            new_top = orig_top
            new_bottom = cur_row
            new_left = orig_left
            new_right = cur_col
        elif self.resize_handle_loc == 'top':
            # Top edge beweegt, bottom VAST
            new_top = cur_row
            new_bottom = orig_bottom
            new_left = orig_left
            new_right = orig_right
        elif self.resize_handle_loc == 'bottom':
            # Bottom edge beweegt, top VAST
            new_top = orig_top
            new_bottom = cur_row
            new_left = orig_left
            new_right = orig_right
        elif self.resize_handle_loc == 'left':
            # Left edge beweegt, right VAST
            new_top = orig_top
            new_bottom = orig_bottom
            new_left = cur_col
            new_right = orig_right
        elif self.resize_handle_loc == 'right':
            # Right edge beweegt, left VAST
            new_top = orig_top
            new_bottom = orig_bottom
            new_left = orig_left
            new_right = cur_col
        else:
            return
        
        # Normalize - zorg dat min/max correct is
        r1 = min(new_top, new_bottom)
        r2 = max(new_top, new_bottom)
        c1 = min(new_left, new_right)
        c2 = max(new_left, new_right)
        
        # Bereken ECHTE span (onafhankelijk in beide richtingen!)
        span_h = r2 - r1 + 1
        span_w = c2 - c1 + 1
        
        # Zorg dat het niet groter wordt dan grid
        if r1 + span_h > self.layout_rows: span_h = self.layout_rows - r1
        if c1 + span_w > self.layout_cols: span_w = self.layout_cols - c1
        
        # Minimale grootte: 1x1
        span_h = max(1, span_h)
        span_w = max(1, span_w)
        
        # Hoeken EN edges gebruiken onafhankelijke row/col spans.
        # Dit voorkomt ongewenste square-snapping bij diagonaal resizen.
        new_span_rows = span_h
        new_span_cols = span_w
        new_span = max(span_h, span_w)  # Backward compatibility met oude 'span'
        
        # Boundary checks
        if r1 + new_span_rows > self.layout_rows: new_span_rows = self.layout_rows - r1
        if c1 + new_span_cols > self.layout_cols: new_span_cols = self.layout_cols - c1
        
        # KRITIEK: Bereken slot gebaseerd op WELKE hoek/edge VAST is!
        # Dit zorgt dat de vaste hoek/edge niet verschuift
        if self.resize_handle_loc == 'tl':
            # BR is VAST op (orig_bottom, orig_right)
            new_row = max(0, orig_bottom - new_span_rows + 1)
            new_col = max(0, orig_right - new_span_cols + 1)
            if new_row + new_span_rows > self.layout_rows: new_row = self.layout_rows - new_span_rows
            if new_col + new_span_cols > self.layout_cols: new_col = self.layout_cols - new_span_cols
        elif self.resize_handle_loc == 'tr':
            # BL is VAST op (orig_bottom, orig_left)
            new_row = max(0, orig_bottom - new_span_rows + 1)
            new_col = orig_left
            if new_row + new_span_rows > self.layout_rows: new_row = self.layout_rows - new_span_rows
            if new_col + new_span_cols > self.layout_cols: new_col = self.layout_cols - new_span_cols
        elif self.resize_handle_loc == 'bl':
            # TR is VAST op (orig_top, orig_right)
            new_row = orig_top
            new_col = max(0, orig_right - new_span_cols + 1)
            if new_row + new_span_rows > self.layout_rows: new_row = self.layout_rows - new_span_rows
            if new_col + new_span_cols > self.layout_cols: new_col = self.layout_cols - new_span_cols
        elif self.resize_handle_loc == 'br':
            # TL is VAST op (orig_top, orig_left)
            new_row = orig_top
            new_col = orig_left
        elif self.resize_handle_loc == 'top':
            # Bottom edge is VAST op orig_bottom
            new_row = max(0, orig_bottom - new_span_rows + 1)
            new_col = orig_left
            if new_row + new_span_rows > self.layout_rows: new_row = self.layout_rows - new_span_rows
        elif self.resize_handle_loc == 'bottom':
            # Top edge is VAST op orig_top
            new_row = orig_top
            new_col = orig_left
        elif self.resize_handle_loc == 'left':
            # Right edge is VAST op orig_right
            new_row = orig_top
            new_col = max(0, orig_right - new_span_cols + 1)
            if new_col + new_span_cols > self.layout_cols: new_col = self.layout_cols - new_span_cols
        elif self.resize_handle_loc == 'right':
            # Left edge is VAST op orig_left
            new_row = orig_top
            new_col = orig_left

        self.resize_preview = { 
            'slot': new_row * self.layout_cols + new_col, 
            'span': new_span,
            'span_rows': new_span_rows,
            'span_cols': new_span_cols
        }
        # Don't show overlay during resize - only show ghost preview
        self.clear_drop_highlight()

        cell_w = self.grid_page.width() / self.layout_cols
        cell_h = self.grid_page.height() / self.layout_rows
        ghost_x = new_col * cell_w
        ghost_y = new_row * cell_h
        ghost_w = new_span_cols * cell_w
        ghost_h = new_span_rows * cell_h
        self.resize_ghost.setGeometry(int(ghost_x), int(ghost_y), int(ghost_w), int(ghost_h))

    def finish_tile_resize(self):
        if not hasattr(self, 'resizing_tile') or not self.resizing_tile: return
        
        # Immediately remove ghost image
        if hasattr(self, 'resize_ghost') and self.resize_ghost:
            self.resize_ghost.hide()
            self.resize_ghost.deleteLater()
            self.resize_ghost = None
            QApplication.processEvents()  # Force immediate processing

        new_slot = self.resize_preview['slot']
        new_span = self.resize_preview['span']
        new_span_rows = self.resize_preview.get('span_rows', new_span)
        new_span_cols = self.resize_preview.get('span_cols', new_span)
        
        valid = True
        needed_slots = set()
        row = new_slot // self.layout_cols
        col = new_slot % self.layout_cols
        for r in range(row, row + new_span_rows):
            for c in range(col, col + new_span_cols):
                needed_slots.add(r * self.layout_cols + c)

        for t in self.cfg['tiles']:
            if t is self.resizing_tile.data: continue 
            if t.get('slot', -1) == -1: continue
            
            t_row = t['slot'] // self.layout_cols
            t_col = t['slot'] % self.layout_cols
            t_span_rows = t.get('span_rows', t.get('span', 1))
            t_span_cols = t.get('span_cols', t.get('span', 1))
            
            for r_t in range(t_row, t_row + t_span_rows):
                for c_t in range(t_col, t_col + t_span_cols):
                    s_idx = r_t * self.layout_cols + c_t
                    if s_idx in needed_slots:
                        valid = False
                        break
            if not valid: break

        self.clear_drop_highlight()
        
        # If user didn't actually move, just restore without changing position
        if not hasattr(self, 'resize_has_moved') or not self.resize_has_moved:
            # Restore the slot that was saved at start_tile_resize
            self.resizing_tile.data['slot'] = self.resize_start_slot
            self.resizing_tile.show()
            self.refresh_grid_layout()
        else:
            # User actually moved, check if valid
            if valid:
                self.resizing_tile.data['slot'] = new_slot
                self.resizing_tile.data['span'] = new_span
                self.resizing_tile.data['span_rows'] = new_span_rows
                self.resizing_tile.data['span_cols'] = new_span_cols
                self.resizing_tile.data['_dirty'] = True
                self.mark_dirty()
                self.sync_tile_instances()
                self.load_grid()
                if new_span_rows == new_span_cols:
                    self.update_status(f"Resized to {new_span_rows}x{new_span_cols}")
                else:
                    self.update_status(f"Resized to {new_span_cols}(w) x {new_span_rows}(h)")
            else:
                self.resizing_tile.data['slot'] = self.resize_start_slot
                self.resizing_tile.show()
                self.refresh_grid_layout()
                self.update_status("Resize failed: Overlap with existing tile")
        
        # Clear resizing flag ALWAYS
        if self.resizing_tile:
            self.resizing_tile.is_resizing = False
        self.resizing_tile = None

    def update_tile_instance(self, index):
        if 0 <= index < len(self.tile_instances):
            widget = self.tile_instances[index]
            widget.data = self.cfg['tiles'][index]
            widget.update_visuals()

    def sync_sidebar_button_state(self, index, is_detached):
        if 0 <= index < len(self.editor_widgets):
            self.editor_widgets[index].update_external_btn_state(is_detached)

    def request_tile_resize(self, list_index, new_span):
        if list_index < 0 or list_index >= len(self.cfg['tiles']): return
        tile_data = self.cfg['tiles'][list_index]
        current_slot = tile_data.get('slot', -1)
        if current_slot < 0: return 

        row = current_slot // self.layout_cols
        col = current_slot % self.layout_cols
        
        if (row + new_span) > self.layout_rows or (col + new_span) > self.layout_cols:
            self.update_status(f"Cannot expand: Hits grid border.")
            return

        needed_slots = []
        for r in range(row, row + new_span):
            for c in range(col, col + new_span):
                needed_slots.append(r * self.layout_cols + c)
        
        for i, other_tile in enumerate(self.cfg['tiles']):
            if i == list_index: continue 
            other_slot = other_tile.get('slot', -1)
            if other_slot < 0: continue
            other_span = other_tile.get('span', 1)
            other_row = other_slot // self.layout_cols
            other_col = other_slot % self.layout_cols
            
            for r in range(other_row, other_row + other_span):
                for c in range(other_col, other_col + other_span):
                    occupied_slot = r * self.layout_cols + c
                    if occupied_slot in needed_slots:
                        self.update_status(f"Cannot expand: Overlaps '{other_tile.get('label', 'Tile')}'")
                        return

        tile_data['span'] = new_span
        self.mark_dirty()
        self.sync_tile_instances()
        self.load_grid()
        self.update_status(f"Resized Tile to {new_span}x{new_span}")

    def reorder_sidebar_tiles(self, source_idx, target_idx):
        if source_idx == target_idx: return
        if source_idx < target_idx: target_idx -= 1
        if target_idx < 0: target_idx = 0
        if target_idx >= len(self.cfg['tiles']): target_idx = len(self.cfg['tiles']) - 1
        item = self.cfg['tiles'].pop(source_idx)
        self.cfg['tiles'].insert(target_idx, item)
        w_item = self.tile_instances.pop(source_idx)
        self.tile_instances.insert(target_idx, w_item)
        for i, w in enumerate(self.tile_instances): w.list_index = i
        self.mark_dirty()
        self.refresh_editors()

    def smart_fill_grid(self, targets):
        occupied = set()
        total_slots = self.layout_rows * self.layout_cols
        
        for t in self.cfg['tiles']:
            s = t.get('slot', -1)
            if s >= 0:
                span = t.get('span', 1)
                row = s // self.layout_cols
                col = s % self.layout_cols
                for r in range(row, row + span):
                    for c in range(col, col + span):
                        occupied.add(r * self.layout_cols + c)

        empty_slots = []
        for i in range(total_slots):
            if i not in occupied:
                empty_slots.append(i)

        if not empty_slots:
            self.update_status("Grid is full! Cannot auto-fill.")
            return

        added_count = 0
        for i, (url, title) in enumerate(targets):
            if i >= len(empty_slots): break # Geen plek meer
            
            slot = empty_slots[i]
            
            self.cfg['tiles'].append({ 
                "label": title, 
                "url": url, 
                "zoom": 1.0, 
                "collapsed": False, 
                "slot": slot, 
                "span": 1 
            })
            added_count += 1

        if added_count > 0:
            self.sync_tile_instances()
            self.mark_dirty()
            self.load_grid()
            self.update_status(f"Auto-filled {added_count} screens to grid")
        else:
            self.update_status("No targets to add.")

    def create_tile_from_drop(self, url, label, slot_id):
        # Bare RTSP URL → toon credential dialog NA de drag via QTimer
        import re as _re
        if url and url.lower().startswith("rtsp://") and not _re.search(r"rtsp://[^@]+@", url):
            m = _re.search(r"rtsp://(\d+\.\d+\.\d+\.\d+):?(\d*)", url)
            ip   = m.group(1) if m else ""
            port = int(m.group(2)) if m and m.group(2) else 554
            parent_app = self

            def _show():
                try:
                    from ui.rtsp_dialog import RtspCredentialDialog
                    from PySide6.QtWidgets import QDialog
                    dlg = RtspCredentialDialog(ip, port, "unknown", label, parent=parent_app)
                    dlg.raise_()
                    dlg.activateWindow()
                    if dlg.exec() == QDialog.DialogCode.Accepted:
                        parent_app.create_tile_from_drop(dlg.get_url(), dlg.get_label(), slot_id)
                except Exception as e:
                    print(f"[RTSP Dialog] {e}")

            from PySide6.QtCore import QTimer
            QTimer.singleShot(50, _show)
            return
        is_occupied = False
        for t in self.cfg['tiles']:
            t_slot = t.get('slot', -1)
            if t_slot < 0:
                continue
            t_row = t_slot // self.layout_cols
            t_col = t_slot % self.layout_cols
            t_span = t.get('span', 1)
            t_span_rows = t.get('span_rows', t_span)
            t_span_cols = t.get('span_cols', t_span)
            for r in range(t_row, t_row + t_span_rows):
                for c in range(t_col, t_col + t_span_cols):
                    if (r * self.layout_cols + c) == slot_id:
                        is_occupied = True
                        break
                if is_occupied:
                    break
        
        if is_occupied:
            self.update_status("Cannot drop: Slot occupied.")
            return

        self.cfg['tiles'].append({ 
            "label": label, 
            "url": url, 
            "zoom": 1.0, 
            # AANGEPAST: collapsed=True zodat hij geminimaliseerd in de lijst komt
            "collapsed": False, 
            "slot": slot_id, 
            "span": 1 
        })
        
        self.sync_tile_instances()
        self.mark_dirty()
        self.load_grid() 
        self.update_status(f"Dropped new Source: {label}")

        if self.editor_widgets:
            last_editor = self.editor_widgets[-1]
            last_editor.inp_label.setFocus()
            last_editor.inp_label.selectAll()

    # In class MultiViewerApp

    def handle_grid_drop(self, source_list_index, target_slot_id, from_sidebar=False):
        # Controleer of index geldig is
        if not (0 <= source_list_index < len(self.cfg['tiles'])): return
        
        # FIX: Hier miste het haakje ']' in jouw versie
        source_data = self.cfg['tiles'][source_list_index]
        
        # Als de sleepactie uit de zijbalk komt, reset de live status
        if from_sidebar and 'live_url' in source_data:
            del source_data['live_url']

        old_slot = source_data.get('slot', -1)
        current_span = source_data.get('span', 1)
        current_span_rows = source_data.get('span_rows', current_span)
        current_span_cols = source_data.get('span_cols', current_span)
        
        row = target_slot_id // self.layout_cols
        col = target_slot_id % self.layout_cols
        
        # Check of tegel binnen het rooster past (gebruik span_rows en span_cols)
        if (row + current_span_rows > self.layout_rows) or (col + current_span_cols > self.layout_cols):
            self.update_status("Drop invalid: Tile too big for this edge.")
            return

        needed_slots = []
        for r in range(row, row + current_span_rows):
            for c in range(col, col + current_span_cols):
                needed_slots.append(r * self.layout_cols + c)

        occupied_data = None
        for t in self.cfg['tiles']:
            if t is source_data: continue
            if t.get('slot', -1) == -1: continue
            t_row = t['slot'] // self.layout_cols
            t_col = t['slot'] % self.layout_cols
            t_span = t.get('span', 1)
            t_span_rows = t.get('span_rows', t_span)
            t_span_cols = t.get('span_cols', t_span)
            for r_t in range(t_row, t_row + t_span_rows):
                for c_t in range(t_col, t_col + t_span_cols):
                    s_idx = r_t * self.layout_cols + c_t
                    if s_idx in needed_slots:
                        if t['slot'] == target_slot_id and current_span == 1 and t_span == 1:
                            occupied_data = t
                        else:
                            self.update_status("Cannot drop: overlaps another tile.")
                            return

        if occupied_data:
            # Verwijder de oude tile van het grid (in plaats van swappen)
            occupied_data['slot'] = -1
            source_data['slot'] = target_slot_id
            self.update_status(f"Replaced Tile at Slot {target_slot_id+1}")
        else:
            source_data['slot'] = target_slot_id
            self.update_status(f"Moved Tile to Slot {target_slot_id+1}")
        
        self.mark_dirty()
        # Ensure tile_instances are synchronized with cfg
        self.sync_tile_instances()
        # Only refresh grid layout without reloading tile content
        self.refresh_grid_layout()
    
    def move_tile_to_slot(self, source_list_index, target_slot_id):
        """Move a tile from grid to an empty slot"""
        if not (0 <= source_list_index < len(self.cfg['tiles'])):
            return
        
        source_data = self.cfg['tiles'][source_list_index]
        current_span = source_data.get('span', 1)
        current_span_rows = source_data.get('span_rows', current_span)
        current_span_cols = source_data.get('span_cols', current_span)
        
        # Check if target slot is valid
        row = target_slot_id // self.layout_cols
        col = target_slot_id % self.layout_cols
        
        if (row + current_span_rows > self.layout_rows) or (col + current_span_cols > self.layout_cols):
            self.update_status("Drop invalid: Tile too big for this position.")
            return
        
        # Check if all needed slots are empty
        needed_slots = []
        for r in range(row, row + current_span_rows):
            for c in range(col, col + current_span_cols):
                needed_slots.append(r * self.layout_cols + c)
        
        # Verify slots are empty (except source tile)
        for t in self.cfg['tiles']:
            if t is source_data:
                continue
            if t.get('slot', -1) == -1:
                continue
            
            t_row = t['slot'] // self.layout_cols
            t_col = t['slot'] % self.layout_cols
            t_span = t.get('span', 1)
            t_span_rows = t.get('span_rows', t_span)
            t_span_cols = t.get('span_cols', t_span)
            
            for r_t in range(t_row, t_row + t_span_rows):
                for c_t in range(t_col, t_col + t_span_cols):
                    s_idx = r_t * self.layout_cols + c_t
                    if s_idx in needed_slots:
                        self.update_status("Cannot drop: slot already occupied.")
                        return
        
        # Move tile to new slot
        source_data['slot'] = target_slot_id
        self.update_status(f"Moved Tile to Slot {target_slot_id+1}")
        
        self.mark_dirty()
        # Only refresh grid layout without reloading tile content
        self.refresh_grid_layout()
    
    def swap_tiles(self, source_list_index, target_list_index):
        """Swap two tiles in the grid"""
        if not (0 <= source_list_index < len(self.cfg['tiles'])) or \
           not (0 <= target_list_index < len(self.cfg['tiles'])):
            return
        
        source_data = self.cfg['tiles'][source_list_index]
        target_data = self.cfg['tiles'][target_list_index]
        
        # Swap slots
        source_slot = source_data.get('slot', -1)
        target_slot = target_data.get('slot', -1)
        
        source_data['slot'] = target_slot
        target_data['slot'] = source_slot
        
        self.update_status(f"Swapped tiles")
        
        self.mark_dirty()
        # Only refresh grid layout without reloading tile content
        self.refresh_grid_layout()

    def unassign_tile(self, index):
        if 0 <= index < len(self.cfg['tiles']):
            if self.stack.currentIndex() == 1 and self.focused_index == index:
                self.restore_grid()
            
            # Reset de positie EN de grootte
            self.cfg['tiles'][index]['slot'] = -1
            self.cfg['tiles'][index]['span'] = 1
            self.cfg['tiles'][index]['span_rows'] = 1
            self.cfg['tiles'][index]['span_cols'] = 1
            
            self.mark_dirty()
            # Only refresh grid layout without reloading tile content
            self.refresh_grid_layout()
            self.update_status(f"Removed Tile from Grid & reset scaling")

    def sync_tile_instances(self):
        """Synchroniseer TileWidget instances met cfg['tiles'].
        
        Belangrijk: We behouden bestaande widgets waar mogelijk, zodat hun state
        (webview content, zoom, etc.) niet opnieuw laadt.
        """
        # Maak widgets aan voor tiles die nog geen widget hebben
        while len(self.tile_instances) < len(self.cfg['tiles']):
            idx = len(self.tile_instances)
            data = self.cfg['tiles'][idx]
            w = TileWidget(idx, data, self)
            self.tile_instances.append(w)
        
        # Verwijder widgets voor tiles die niet meer bestaan
        while len(self.tile_instances) > len(self.cfg['tiles']):
            w = self.tile_instances.pop()
            w.deleteLater() 
        
        # Zorg ervoor dat elke widget de juiste data referentie heeft
        # Dit is CRUCAAL: als data hernummerd of hergesorteerd is, moet de widget
        # naar de juiste cfg['tiles'] entry wijzen
        for i, w in enumerate(self.tile_instances):
            w.list_index = i
            # BELANGRIJK: Direct de juiste data object toewijzen
            w.data = self.cfg['tiles'][i]
            w.slot_id = w.data.get('slot', -1)
            w.span = w.data.get('span', 1)
            w.span_rows = w.data.get('span_rows', w.span)
            w.span_cols = w.data.get('span_cols', w.span)
            # Zorg ervoor dat visuals up-to-date zijn
            w.update_visuals()

    def refresh_grid_layout(self):
        """Efficiently update grid layout - only move/add/remove widgets when needed"""
        # Skip refresh if window is minimized - prevents unnecessary updates
        if self.is_minimized:
            return
        
        # Track if native apps have ever been used
        has_native_on_grid = any(
            (t.get('slot', -1) >= 0) and (t.get('url', '') or '').strip().startswith('native://')
            for t in self.cfg.get('tiles', [])
        )
        if has_native_on_grid:
            self.has_ever_used_native_apps = True

        # Avoid disabling updates after native apps were ever used (prevents black flash)
        if not self.has_ever_used_native_apps:
            self.grid_page.setUpdatesEnabled(False)
        try:
            total_slots = self.layout_rows * self.layout_cols
            
            # Clear old empty slots and tiles that shouldn't be here anymore
            items_to_process = []
            for i in range(self.grid_layout.count()):
                item = self.grid_layout.itemAt(i)
                if item:
                    items_to_process.append(item.widget())
            
            # Remove widgets that shouldn't be in the grid anymore
            for widget in items_to_process:
                if widget and isinstance(widget, TileWidget):
                    # Check if this tile is still on the grid
                    list_idx = widget.list_index
                    if list_idx < len(self.cfg['tiles']):
                        tile_data = self.cfg['tiles'][list_idx]
                        if tile_data.get('slot', -1) < 0:
                            # This tile is no longer on the grid, remove it
                            self.grid_layout.removeWidget(widget)
                            widget.hide()
                elif widget and isinstance(widget, EmptyGridSlot):
                    # Will be recreated as needed
                    self.grid_layout.removeWidget(widget)
                    widget.deleteLater()
            
            # Now place tiles on the grid
            placed_slots = set()
            
            for list_idx, tile_data in enumerate(self.cfg['tiles']):
                slot_id = tile_data.get('slot', -1)
                span = tile_data.get('span', 1)
                span_rows = tile_data.get('span_rows', span)
                span_cols = tile_data.get('span_cols', span)
                
                if 0 <= slot_id < total_slots and list_idx < len(self.tile_instances):
                    widget = self.tile_instances[list_idx]
                    row = slot_id // self.layout_cols
                    col = slot_id % self.layout_cols
                    # Check current layout placement (row/col/span)
                    current_index = self.grid_layout.indexOf(widget)
                    if current_index != -1:
                        cur_row, cur_col, cur_row_span, cur_col_span = self.grid_layout.getItemPosition(current_index)
                    else:
                        cur_row = cur_col = cur_row_span = cur_col_span = None
                    
                    # Check if widget is already in correct position
                    current_item = self.grid_layout.itemAtPosition(row, col)
                    if current_item and current_item.widget() is widget:
                        # If layout position/span changed, re-add widget with new spans
                        if (cur_row, cur_col, cur_row_span, cur_col_span) != (row, col, span_rows, span_cols):
                            widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                            self.grid_layout.addWidget(widget, row, col, span_rows, span_cols)
                            widget.show()
                    else:
                        # Need to add/move widget
                        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                        self.grid_layout.addWidget(widget, row, col, span_rows, span_cols)
                        widget.show()
                    # Keep widget state in sync for future comparisons
                    widget.slot_id = slot_id
                    widget.span = span
                    widget.span_rows = span_rows
                    widget.span_cols = span_cols
                    
                    # Mark these slots as occupied
                    for r in range(row, row + span_rows):
                        for c in range(col, col + span_cols):
                            placed_slots.add(r * self.layout_cols + c)
            
            # Fill remaining empty slots
            for slot_id in range(total_slots):
                if slot_id not in placed_slots:
                    row = slot_id // self.layout_cols
                    col = slot_id % self.layout_cols
                    
                    # Check if there's already an empty slot here
                    current_item = self.grid_layout.itemAtPosition(row, col)
                    if not (current_item and isinstance(current_item.widget(), EmptyGridSlot)):
                        # Need to add empty slot
                        empty_slot = EmptyGridSlot(slot_id, self)
                        empty_slot.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                        self.grid_layout.addWidget(empty_slot, row, col, 1, 1)
            
            # Set grid stretches
            max_rows = max(10, self.layout_rows, self._last_grid_rows)
            max_cols = max(10, self.layout_cols, self._last_grid_cols)
            for i in range(max(max_rows, max_cols)):
                row_stretch = 1 if i < self.layout_rows else 0
                col_stretch = 1 if i < self.layout_cols else 0
                self.grid_layout.setRowStretch(i, row_stretch)
                self.grid_layout.setColumnStretch(i, col_stretch)
            self._last_grid_rows = self.layout_rows
            self._last_grid_cols = self.layout_cols
            self.highlight_layout_button()
            if hasattr(self, 'grid_overlay'):
                self.grid_overlay.setGeometry(self.grid_page.rect())
                self.grid_overlay.raise_()
        finally:
            if not self.has_ever_used_native_apps:
                self.grid_page.setUpdatesEnabled(True)
            else:
                self.schedule_native_refresh()

    def add_tile(self, url="", label="New Browser", native_process=""):
        try:
            if isinstance(url, bool):
                url = ""

            self.cfg['tiles'].append({ 
                "label": label, 
                "url": url, 
                "native_process": native_process or "",
                "zoom": 1.0, 
                "collapsed": False, 
                "slot": -1, 
                "span": 1 
            })
            
            # Only create the new tile widget, don't update existing ones
            idx = len(self.tile_instances)
            data = self.cfg['tiles'][idx]
            from ui.tile import TileWidget
            w = TileWidget(idx, data, self)
            self.tile_instances.append(w)
            
            self.mark_dirty()
            
            # Only add the new editor widget, don't refresh all editors
            idx_editor = len(self.editor_widgets)
            tile_data = self.cfg['tiles'][idx_editor]
            editor = TileEditorWidget(idx_editor, tile_data, self)
            self.editor_layout.insertWidget(idx_editor, editor)
            self.editor_widgets.append(editor)
            
            # --- NIEUW STUKJE VOOR FOCUS ---
            if hasattr(editor, 'inp_label'):
                editor.inp_label.setFocus()
                editor.inp_label.selectAll()
            # -------------------------------

            self.update_status(f"Added Tile: {label}")
        except Exception as e:
            print(f"Error adding tile: {e}")
            import traceback
            traceback.print_exc()
            QMessageBox.critical(self, "Error Adding Tile", f"Could not add tile:\n{str(e)}")

    def duplicate_selected_source(self):
        tiles = self.cfg.get("tiles", [])
        if not tiles:
            return

        index = self.selected_index if self.selected_index is not None else self.focused_index
        if index is None:
            f_widget = QApplication.focusWidget()
            current = f_widget
            while current is not None:
                if isinstance(current, TileEditorWidget):
                    try:
                        index = self.editor_widgets.index(current)
                    except ValueError:
                        index = getattr(current, "index", None)
                    break
                current = current.parentWidget()

        if index is None or index < 0 or index >= len(tiles):
            return

        source = tiles[index]
        new_tile = copy.deepcopy(source)
        new_tile["slot"] = -1
        new_tile["span"] = 1
        new_tile["span_rows"] = 1
        new_tile["span_cols"] = 1
        new_tile.pop("_saved_pos", None)
        new_tile.pop("_saved_span", None)
        new_tile.pop("live_url", None)
        new_tile["collapsed"] = False

        base_label = (new_tile.get("label") or "New Browser").strip()
        if base_label.lower().endswith("(copy)"):
            base_label = base_label[:-6].strip()
        match = re.match(r"^(.*?)(?:\s+(\d+))?$", base_label)
        if match:
            name_part = (match.group(1) or "").strip()
            if not name_part:
                name_part = "New Browser"

            max_num = 1
            for t in tiles:
                label = (t.get("label") or "").strip()
                if label.lower().endswith("(copy)"):
                    label = label[:-6].strip()
                m = re.match(r"^(.*?)(?:\s+(\d+))?$", label)
                if not m:
                    continue
                t_name = (m.group(1) or "").strip()
                t_num = m.group(2)
                if t_name == name_part:
                    num_val = int(t_num) if t_num else 1
                    if num_val > max_num:
                        max_num = num_val

            new_tile["label"] = f"{name_part} {max_num + 1}".strip()
        else:
            new_tile["label"] = "New Browser 2"
        new_tile.setdefault("url", "")
        new_tile.setdefault("native_process", "")
        new_tile.setdefault("zoom", 1.0)
        new_tile["span"] = 1
        new_tile["span_rows"] = 1
        new_tile["span_cols"] = 1

        insert_index = index + 1
        if insert_index > len(self.cfg["tiles"]):
            insert_index = len(self.cfg["tiles"])
        self.cfg["tiles"].insert(insert_index, new_tile)

        new_widget = TileWidget(insert_index, new_tile, self)
        self.tile_instances.insert(insert_index, new_widget)
        for i, w in enumerate(self.tile_instances):
            w.list_index = i

        self.mark_dirty()
        self.refresh_editors()
        self.refresh_grid_layout()

        if 0 <= insert_index < len(self.editor_widgets):
            target_editor = self.editor_widgets[insert_index]
            target_editor.set_collapsed(False)
            if hasattr(target_editor, "inp_label"):
                target_editor.inp_label.setFocus()
                target_editor.inp_label.selectAll()

        self.update_status(f"Duplicated Source: {new_tile['label']}")

    def insert_tile_at(self, index, url, label, collapsed=False):
        # 1. Correctie voor index grenzen
        if index < 0: index = 0
        if index > len(self.cfg['tiles']): index = len(self.cfg['tiles'])

        # 2. Nieuwe data aanmaken (gebruik nu de 'collapsed' parameter)
        new_tile = { 
            "label": label, 
            "url": url, 
            "zoom": 1.0, 
            "collapsed": collapsed, 
            "slot": -1, 
            "span": 1 
        }

        # 3. Data invoegen in de configuratie
        self.cfg['tiles'].insert(index, new_tile)
        
        # 4. Widget aanmaken en invoegen
        # We voegen de widget toe aan de lijst, maar refreshen daarna de editors
        new_widget = TileWidget(index, new_tile, self)
        self.tile_instances.insert(index, new_widget)
        
        # 5. Werk de interne index-nummers bij van alle tiles
        for i, w in enumerate(self.tile_instances):
            w.list_index = i

        # 6. Update de interface
        self.mark_dirty()
        self.refresh_editors()
        self.refresh_grid_layout()

        # --- NIEUW STUKJE VOOR FOCUS ---
        # We gebruiken 'index' om de juiste editor te vinden
        if 0 <= index < len(self.editor_widgets):
            target_editor = self.editor_widgets[index]
            # Omdat hij bij drag-drop vaak 'collapsed' is, openen we hem eerst
            if collapsed:
                target_editor.set_collapsed(False)
            
            target_editor.inp_label.setFocus()
            target_editor.inp_label.selectAll()
        # -------------------------------
        
        self.update_status(f"Inserted Source: {label}")

    def toggle_collapse_all(self):
        self.all_collapsed = not self.all_collapsed
        self.btn_collapse_all.setText("⌄" if self.all_collapsed else "⌃")
        for editor in self.editor_widgets: editor.set_collapsed(self.all_collapsed)

    def on_zoom_all_changed(self, value):
        """Zoom alle tiles tegelijk naar dezelfde zoom waarde"""
        zoom_factor = value / 100.0
        self.lbl_zoom_all_value.setText(f"{value}%")
        
        # Update alle tile configs en widgets
        for i, tile_data in enumerate(self.cfg.get('tiles', [])):
            tile_data['zoom'] = zoom_factor
            
            # Update editor widget slider (zonder signal om loop te voorkomen)
            if i < len(self.editor_widgets):
                editor = self.editor_widgets[i]
                if hasattr(editor, 'slider_zoom'):
                    editor.slider_zoom.blockSignals(True)
                    editor.slider_zoom.setValue(value)
                    editor.lbl_zoom.setText(f"{value}%")
                    editor.slider_zoom.blockSignals(False)
            
            # Update grid tile webview
            if i < len(self.tile_instances):
                tile = self.tile_instances[i]
                if hasattr(tile, 'webview') and tile.webview:
                    tile.webview.setZoomFactor(zoom_factor)
        
        self.mark_dirty()

    def change_layout(self, n):
        self.apply_layout(n, n)

    def open_custom_layout_dialog(self):
        cols, ok = QInputDialog.getInt(self, "Custom Grid", "Columns", self.custom_layout_cols, 1, 9)
        if not ok:
            return
        rows, ok = QInputDialog.getInt(self, "Custom Grid", "Rows", self.custom_layout_rows, 1, 9)
        if not ok:
            return
        self.custom_layout_cols = cols
        self.custom_layout_rows = rows
        self.apply_layout(rows, cols)

    def apply_layout(self, rows, cols):
        old_rows = self.layout_rows
        old_cols = self.layout_cols
        new_rows = rows
        new_cols = cols

        if old_rows != new_rows or old_cols != new_cols:
            for tile in self.cfg['tiles']:
                row, col = -1, -1

                # STAP 1: Bepaal waar de tegel 'eigenlijk' hoort te staan
                if '_saved_pos' in tile:
                    row, col = tile['_saved_pos']
                elif tile.get('slot', -1) != -1:
                    row = tile['slot'] // old_cols
                    col = tile['slot'] % old_cols
                else:
                    continue

                span = tile.get('span', 1)
                span_rows = tile.get('span_rows', span)
                span_cols = tile.get('span_cols', span)

                desired_span_rows, desired_span_cols = span_rows, span_cols
                if '_saved_span' in tile:
                    desired_span_rows, desired_span_cols = tile['_saved_span']

                # STAP 2: Check of deze positie past in het NIEUWE grid
                if row >= new_rows or col >= new_cols:
                    tile['slot'] = -1
                    tile['_saved_pos'] = [row, col]
                    tile['_saved_span'] = [desired_span_rows, desired_span_cols]
                elif (row + desired_span_rows) <= new_rows and (col + desired_span_cols) <= new_cols:
                    tile['slot'] = row * new_cols + col
                    tile['span_rows'] = desired_span_rows
                    tile['span_cols'] = desired_span_cols
                    tile['span'] = max(desired_span_rows, desired_span_cols)
                    if '_saved_pos' in tile:
                        del tile['_saved_pos']
                    if '_saved_span' in tile:
                        del tile['_saved_span']
                else:
                    # Clamp within new grid while preserving desired position/span for later restore
                    tile['_saved_pos'] = [row, col]
                    tile['_saved_span'] = [desired_span_rows, desired_span_cols]

                    clamped_row = max(0, min(row, new_rows - 1))
                    clamped_col = max(0, min(col, new_cols - 1))
                    clamped_span_rows = max(1, min(desired_span_rows, new_rows - clamped_row))
                    clamped_span_cols = max(1, min(desired_span_cols, new_cols - clamped_col))

                    tile['slot'] = clamped_row * new_cols + clamped_col
                    tile['span_rows'] = clamped_span_rows
                    tile['span_cols'] = clamped_span_cols
                    tile['span'] = max(clamped_span_rows, clamped_span_cols)

            self.mark_dirty()

        self.layout_rows = new_rows
        self.layout_cols = new_cols
        self.cfg['layout_rows'] = new_rows
        self.cfg['layout_cols'] = new_cols
        if new_rows == new_cols:
            self.cfg['layout'] = new_rows

        self.restore_grid()
        self.sync_tile_instances()
        self.refresh_grid_layout()
        # Force a geometry/layout refresh (fixes vertical stretch until F11)
        try:
            self.grid_layout.invalidate()
            self.grid_page.updateGeometry()
            if self.grid_page.layout():
                self.grid_page.layout().activate()
            if self.centralWidget() and self.centralWidget().layout():
                self.centralWidget().layout().activate()
        except Exception:
            pass
        QTimer.singleShot(0, lambda: self.resize(self.width(), self.height()))
        self.update_status(f"Grid: {new_cols}×{new_rows}")

    def highlight_layout_button(self):
        for btn in self.layout_btns:
            btn.setChecked(btn.text() == f"{self.layout_cols}×{self.layout_rows}" and self.layout_rows == self.layout_cols)
        if hasattr(self, 'btn_custom_layout'):
            is_standard_square = self.layout_rows == self.layout_cols and 1 <= self.layout_rows <= 6
            self.btn_custom_layout.setChecked(not is_standard_square)

    def delete_tile(self, index):
        if 0 <= index < len(self.cfg['tiles']):
            # 1. Als we in focus mode zitten op deze tegel, ga eerst terug naar grid
            if self.stack.currentIndex() == 1 and self.focused_index == index:
                self.restore_grid()

            # 2. Pak de widget instantie VOORDAT we de data verwijderen
            if index < len(self.tile_instances):
                widget_to_remove = self.tile_instances[index]
                widget_to_remove.release_window()
                # Remove the tile widget
                self.tile_instances.pop(index)
                widget_to_remove.deleteLater()
            
            # 3. Remove the editor widget
            if index < len(self.editor_widgets):
                editor_to_remove = self.editor_widgets.pop(index)
                editor_to_remove.deleteLater()

            # 4. Nu pas de data verwijderen
            del self.cfg['tiles'][index]
            
            # 5. Update list_index for remaining widgets
            for i, w in enumerate(self.tile_instances):
                w.list_index = i
                w.data = self.cfg['tiles'][i]
            
            for i, editor in enumerate(self.editor_widgets):
                editor.index = i
                editor.data = self.cfg['tiles'][i]
            
            # Reset selecties
            self.focused_index = None 
            self.selected_index = None

            # 6. Only refresh grid layout and editors visually
            self.mark_dirty()
            self.refresh_grid_layout()
            self.update_status(f"Deleted source and released window")

            # UPDATE: Ververs lijst omdat app weer terug is in Windows
            self.trigger_apps_refresh()

    def load_grid(self):
        self.refresh_editors()
        self.refresh_grid_layout()

    def refresh_editors(self):
        self.editor_container.setUpdatesEnabled(False)
        v_scroll = self.editor_scroll.verticalScrollBar().value()
        try:
            # Maak widgets aan als ze ontbreken
            while len(self.editor_widgets) < len(self.cfg['tiles']):
                idx = len(self.editor_widgets)
                tile_data = self.cfg['tiles'][idx]
                editor = TileEditorWidget(idx, tile_data, self)
                self.editor_layout.insertWidget(idx, editor)
                self.editor_widgets.append(editor)
            
            # Verwijder widgets als er te veel zijn
            while len(self.editor_widgets) > len(self.cfg['tiles']):
                editor = self.editor_widgets.pop()
                editor.deleteLater()
            
            # Synchroniseer alle widgets
            for i, editor in enumerate(self.editor_widgets):
                data = self.cfg['tiles'][i]
                editor.index = i
                editor.data = data
                
                # Zorg dat de UI (zoom etc.) klopt voor het type URL
                editor.update_ui_for_type()

                if editor.inp_label.text() != data.get("label", ""):
                    editor.inp_label.blockSignals(True)
                    editor.inp_label.setText(data.get("label", ""))
                    editor.inp_label.blockSignals(False)
                
                if editor.inp_url.text() != data.get("url", ""):
                    editor.inp_url.blockSignals(True)
                    editor.inp_url.setText(data.get("url", ""))
                    editor.inp_url.blockSignals(False)
                
                val = int(data.get("zoom", 1.0) * 100)
                if editor.slider_zoom.value() != val:
                    editor.slider_zoom.blockSignals(True)
                    editor.slider_zoom.setValue(val)
                    editor.slider_zoom.blockSignals(False)
                    editor.lbl_zoom.setText(f"{val}%")
                
                if data.get('_dirty', False): editor.mark_dirty_state()
                else: editor.clear_dirty_state()
                
                editor.set_collapsed(data.get("collapsed", False))
                
                # Update visuals including header label (for drag-reorder sync)
                editor.update_visuals()
                
                is_sel = (i == self.selected_index)
                if editor.property("selected") != is_sel:
                    editor.setProperty("selected", is_sel)
                    editor.style().unpolish(editor)
                    editor.style().polish(editor)
        except Exception as e:
            print(f"Refresh Editors Error: {e}")
            import traceback
            traceback.print_exc()
            QMessageBox.critical(self, "Error Refreshing Editors", f"An error occurred while refreshing the sidebar:\n{str(e)}")
        finally:
            self.editor_container.setUpdatesEnabled(True)
            self.editor_scroll.verticalScrollBar().setValue(v_scroll)

    def set_preset_action_mode(self, mode):
        if self.preset_action_mode == mode: self.preset_action_mode = None
        else: self.preset_action_mode = mode
        self.btn_mode_save.setChecked(self.preset_action_mode == 'save')
        self.btn_mode_rename.setChecked(self.preset_action_mode == 'rename')
        self.btn_mode_clear.setChecked(self.preset_action_mode == 'clear')
        self.update_preset_action_styles()

    def update_preset_action_styles(self):
        base = "QPushButton { border: 1px solid #444; border-radius: 3px; background-color: #1f1f1f; color: #ccc; }"
        self.btn_mode_save.setStyleSheet("background-color: #005bb5; color: white; border: 1px solid #0077ea;" if self.preset_action_mode == 'save' else base)
        self.btn_mode_rename.setStyleSheet("background-color: #b56b00; color: white; border: 1px solid #ea8f00;" if self.preset_action_mode == 'rename' else base)
        self.btn_mode_clear.setStyleSheet("background-color: #7a1b1b; color: white; border: 1px solid #ff4d4d;" if self.preset_action_mode == 'clear' else base)

    def handle_preset_click(self, slot_index):
        if self.preset_action_mode == 'save':
            self.save_preset(slot_index)
            self.set_preset_action_mode(None)
        elif self.preset_action_mode == 'rename':
            self.start_inline_rename(slot_index)
        elif self.preset_action_mode == 'clear':
            self.clear_preset(slot_index)
            self.set_preset_action_mode(None)
        else:
            self.load_preset(slot_index)

    # In class MultiViewerApp

    def save_preset(self, slot_index):
        if "presets" not in self.cfg: self.cfg["presets"] = {}
        key = str(slot_index)
        
        # 1. Save grid layout by tile INDEX (not by URL/content matching)
        # This allows duplicates with same URL to be restored correctly
        grid_layout = []
        for i, tile in enumerate(self.cfg["tiles"]):
            slot = tile.get("slot", -1)
            if slot >= 0:  # On grid
                span = int(tile.get("span", 1))
                span_rows = int(tile.get("span_rows", span))
                span_cols = int(tile.get("span_cols", span))
                grid_layout.append({
                    "tile_index": i,
                    "slot": slot,
                    "span": span,
                    "span_rows": span_rows,
                    "span_cols": span_cols,
                    "row_offset": tile.get("row_offset", 0),
                    "col_offset": tile.get("col_offset", 0)
                })

        # 2. Maak een snapshot van alle tiles
        tiles_snapshot = json.loads(json.dumps(self.cfg["tiles"]))

        # 3. Injecteer de LIVE URL's in een APART veld ('live_url')
        # BELANGRIJK: We loopen door ALLE tiles, niet alleen die op het grid staan
        for i, tile_data in enumerate(tiles_snapshot):
            # Zorg dat er altijd een tile_instance is (via sync_tile_instances)
            if i >= len(self.tile_instances):
                continue
                
            widget = self.tile_instances[i]
            
            # Check of het een website is (niet native://)
            original_url = tile_data.get("url", "")
            if not original_url.startswith("native://"):
                # Get the webview to check the current navigated URL
                if hasattr(widget, 'webview') and widget.webview:
                    qurl = widget.webview.url()
                    if qurl.isValid():
                        live_url = qurl.toString()
                        # Als we een geldige URL hebben die anders is dan leeg
                        if live_url and live_url != "about:blank":
                            # Sla de LIVE (huidige navigatie) URL op in 'live_url'
                            tile_data['live_url'] = live_url

        # 4. Bestaande instellingen ophalen
        current_name = f"Preset {slot_index}"
        was_visible = False
        was_interactive = False
        
        if key in self.cfg["presets"]:
            current_name = self.cfg["presets"][key].get("name", current_name)
            was_visible = self.cfg["presets"][key].get("web_visible", False)
            was_interactive = self.cfg["presets"][key].get("web_interactive", False)

        # 5. Opslaan
        self.cfg["presets"][key] = {
            "name": current_name,
            "layout": self.layout_rows if self.layout_rows == self.layout_cols else None,
            "layout_rows": self.layout_rows,
            "layout_cols": self.layout_cols,
            "tiles": tiles_snapshot,
            "grid_layout": grid_layout,
            "web_visible": was_visible,
            "web_interactive": was_interactive,
            "ndi_enabled": self.cfg["presets"].get(key, {}).get("ndi_enabled", False) if key in self.cfg.get("presets", {}) else False,
        }
        
        self.active_preset_id = key
        self.dirty_presets.add(key)
        self.mark_dirty()
        self.refresh_preset_buttons()
        self.update_status(f"Saved: {current_name} (URLs + State saved)")

    def clear_preset(self, slot_index):
        key = str(slot_index)
        if "presets" in self.cfg and key in self.cfg["presets"]:
            del self.cfg["presets"][key]
            if self.active_preset_id == key:
                self.active_preset_id = None
            self.dirty_presets.add(key)
            self.mark_dirty()
            self.refresh_preset_buttons()
            self.update_status(f"Cleared Preset {slot_index}")

    def start_inline_rename(self, slot_index):
        key = str(slot_index)
        if "presets" not in self.cfg or key not in self.cfg["presets"]:
            self.set_preset_action_mode(None)
            return
        current_name = self.cfg["presets"][key].get("name", "")
        btn = self.preset_btns[slot_index - 1]
        self.inline_editor = QLineEdit(current_name)
        self.inline_editor.setStyleSheet("background: #000; color: #fff; border: 1px solid #b56b00; padding: 4px;")
        self.inline_editor.setFixedHeight(35)
        self.inline_editor.returnPressed.connect(lambda: self.finish_inline_rename(slot_index))
        self.preset_grid_layout.replaceWidget(btn, self.inline_editor)
        btn.hide()
        self.inline_editor.show()
        self.inline_editor.setFocus()
        self.inline_editor.selectAll()

    def finish_inline_rename(self, slot_index):
        if not hasattr(self, 'inline_editor') or not self.inline_editor.isVisible(): return
        new_name = self.inline_editor.text().strip() or f"Preset {slot_index}"
        key = str(slot_index)
        if key in self.cfg["presets"]:
            self.cfg["presets"][key]["name"] = new_name
            self.dirty_presets.add(key)
            self.mark_dirty()
        btn = self.preset_btns[slot_index - 1]
        self.preset_grid_layout.replaceWidget(self.inline_editor, btn)
        self.inline_editor.deleteLater()
        btn.show()
        self.refresh_preset_buttons()
        self.set_preset_action_mode(None)

    def load_preset(self, slot_index):
        presets = self.cfg.get("presets", {})
        key = str(slot_index)
        if key not in presets: return
        self.active_preset_id = key
        data = presets[key]
        rows = int(data.get("layout_rows") or data.get("layout") or 3)
        cols = int(data.get("layout_cols") or data.get("layout") or 3)
        self.layout_rows = rows
        self.layout_cols = cols
        
        # BUGFIX for duplicates: Use grid_layout indices for exact restoration
        # This preserves sources and correctly handles duplicate URLs
        
        # Step 1: Reset all tiles to not on grid
        for tile in self.cfg["tiles"]:
            tile["slot"] = -1
            tile["row_offset"] = 0
            tile["col_offset"] = 0
        
        # Step 2: Restore grid positions by tile INDEX (from grid_layout if available)
        grid_layout = data.get("grid_layout", [])
        if grid_layout:
            preset_tiles = data.get("tiles", [])
            # New format: use tile indices
            for layout_entry in grid_layout:
                tile_index = layout_entry.get("tile_index")
                if tile_index is not None and 0 <= tile_index < len(self.cfg["tiles"]):
                    tile = self.cfg["tiles"][tile_index]
                    tile["slot"] = layout_entry.get("slot", -1)
                    # Restore tile sizing from preset layout (or preset tile snapshot for older entries)
                    entry_span = layout_entry.get("span")
                    entry_span_rows = layout_entry.get("span_rows")
                    entry_span_cols = layout_entry.get("span_cols")
                    if tile_index < len(preset_tiles):
                        preset_tile = preset_tiles[tile_index]
                        fallback_span = int(preset_tile.get("span", tile.get("span", 1)))
                        fallback_span_rows = int(preset_tile.get("span_rows", fallback_span))
                        fallback_span_cols = int(preset_tile.get("span_cols", fallback_span))
                    else:
                        fallback_span = int(tile.get("span", 1))
                        fallback_span_rows = int(tile.get("span_rows", fallback_span))
                        fallback_span_cols = int(tile.get("span_cols", fallback_span))

                    tile["span"] = int(entry_span) if entry_span is not None else fallback_span
                    tile["span_rows"] = int(entry_span_rows) if entry_span_rows is not None else fallback_span_rows
                    tile["span_cols"] = int(entry_span_cols) if entry_span_cols is not None else fallback_span_cols
                    tile["row_offset"] = layout_entry.get("row_offset", 0)
                    tile["col_offset"] = layout_entry.get("col_offset", 0)
                    
                    # Restore live_url if it existed in the preset tile
                    if tile_index < len(preset_tiles):
                        if "live_url" in preset_tiles[tile_index]:
                            tile["live_url"] = preset_tiles[tile_index]["live_url"]
        else:
            # Fallback for old presets: match by URL (with limitations for duplicates)
            preset_tiles = json.loads(json.dumps(data.get("tiles", [])))
            for preset_tile in preset_tiles:
                preset_url = (preset_tile.get('url', '') or '').strip()
                preset_label = (preset_tile.get('label', '') or '').strip()
                preset_slot = preset_tile.get("slot", -1)
                
                if preset_slot >= 0:  # Only process tiles that were on grid
                    # Find matching tile in current sources by URL match
                    for current_tile in self.cfg["tiles"]:
                        current_url = (current_tile.get('url', '') or '').strip()
                        current_slot = current_tile.get("slot", -1)
                        
                        # Match by URL and check if not already assigned
                        if current_url and current_url == preset_url and current_slot < 0:
                            current_tile["slot"] = preset_slot
                            preset_span = int(preset_tile.get("span", current_tile.get("span", 1)))
                            current_tile["span"] = preset_span
                            current_tile["span_rows"] = int(preset_tile.get("span_rows", preset_span))
                            current_tile["span_cols"] = int(preset_tile.get("span_cols", preset_span))
                            current_tile["row_offset"] = preset_tile.get("row_offset", 0)
                            current_tile["col_offset"] = preset_tile.get("col_offset", 0)
                            if "live_url" in preset_tile:
                                current_tile["live_url"] = preset_tile["live_url"]
                            break
        
        self.config_manager._normalize_tiles(self.cfg["tiles"])
        self.sync_tile_instances()
        self.load_grid()

        # Force navigation for tiles whose target URL differs from current webview URL
        for i, tile in enumerate(self.cfg["tiles"]):
            if i >= len(self.tile_instances):
                continue

            widget = self.tile_instances[i]
            base_url = (tile.get('url', '') or '').strip()
            live_url = (tile.get('live_url', '') or '').strip()
            target_url = live_url if live_url else base_url

            # Only reload web tiles that are on the grid
            if target_url and not target_url.startswith("native://") and tile.get('slot', -1) >= 0:
                if hasattr(widget, 'webview') and widget.webview:
                    current_url = widget.webview.url().toString() if widget.webview.url().isValid() else ""
                    if current_url != target_url:
                        # Normalize URL for faster navigation
                        nav_url = target_url
                        if not nav_url.startswith("http") and not nav_url.startswith("about:"):
                            nav_url = "http://" + nav_url
                        widget.webview.setUrl(QUrl(nav_url))
                        # Keep live_url in sync with the navigated URL
                        if live_url and tile.get('live_url') != target_url:
                            tile['live_url'] = target_url
        
        # Update the editor widgets to show the SOURCE URLs (base)
        for i, tile in enumerate(self.cfg["tiles"]):
            if i < len(self.editor_widgets):
                self.editor_widgets[i].inp_url.setText(tile.get('url', ''))

        self.highlight_layout_button()
        self.refresh_preset_buttons()
        self.update_status(f"Loaded: {data.get('name', str(slot_index))}")

    def handle_remote_preset_command(self, preset_id):
        # We checken eerst of deze preset wel bestaat
        if str(preset_id) in self.cfg.get("presets", {}):
            self.load_preset(preset_id)
            self.update_status(f"API: Loaded Preset {preset_id}")
        else:
            print(f"API Error: Preset {preset_id} not found")

    def refresh_web_tab_ui(self):
        # 1. Eerst de oude lijst leegmaken
        self._web_ndi_dots = {}  # key → (QLabel, base_color)
        while self.web_list_layout.count():
            item = self.web_list_layout.takeAt(0)
            if item.widget(): item.widget().deleteLater()
            
        presets = self.cfg.get("presets", {})
        
        # 2. Headers toevoegen
        header_row = QWidget()
        header_layout = QHBoxLayout(header_row)
        header_layout.setContentsMargins(5, 2, 5, 2)
        header_layout.setSpacing(10)  # Zelfde spacing als data-rijen

        lbl_vis = QLabel("Vis.")
        lbl_vis.setFixedWidth(30)
        lbl_vis.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_vis.setStyleSheet("font-size: 10px; color: #888;")
        
        lbl_int = QLabel("Inter.")
        lbl_int.setFixedWidth(35)
        lbl_int.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_int.setStyleSheet("font-size: 10px; color: #888;")

        lbl_ndi = QLabel("NDI")
        lbl_ndi.setFixedWidth(30)
        lbl_ndi.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_ndi.setStyleSheet("font-size: 10px; color: #888;")

        header_layout.addWidget(lbl_vis)
        header_layout.addWidget(lbl_int)
        header_layout.addWidget(lbl_ndi)
        # Gebruik een placeholder widget van dezelfde grootte als het statusbolletje
        # zodat "Status / Preset" exact uitlijnt met de tekst in de rijen eronder
        dot_ph = QLabel()
        dot_ph.setFixedSize(10, 10)
        header_layout.addWidget(dot_ph)
        header_layout.addWidget(QLabel("Status / Preset"))
        header_layout.addStretch()
        self.web_list_layout.addWidget(header_row)

        # 3. Loop door alle 60 presets (range stopt voor 61)
        for i in range(1, 61):
            key = str(i)
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(5, 2, 5, 2)
            row_layout.setSpacing(10)
            
            cb_visible = QCheckBox()
            cb_visible.setFixedWidth(30)
            
            cb_interact = QCheckBox()
            cb_interact.setFixedWidth(35)
            cb_interact.setToolTip("Enable interaction (scrolling/clicking)")

            cb_ndi = QCheckBox()
            cb_ndi.setFixedWidth(30)
            cb_ndi.setToolTip("📡 NDI output — sends this preset as NDI stream continuously")
            
            # HET BOLLETJE
            lbl_status = QLabel()
            lbl_status.setFixedSize(10, 10)
            # Standaard grijs (uit)
            status_color = "#333" 
            
            if key in presets:
                is_vis = presets[key].get("web_visible", False)
                is_int = presets[key].get("web_interactive", False)
                
                # Checkbox status zetten
                cb_visible.setChecked(is_vis)
                cb_visible.toggled.connect(lambda checked, k=key: self.toggle_web_visibility(k, checked))
                
                cb_interact.setChecked(is_int)
                cb_interact.toggled.connect(lambda checked, k=key: self.toggle_web_interactive(k, checked))

                is_ndi = presets[key].get("ndi_enabled", False)
                cb_ndi.setChecked(is_ndi)
                cb_ndi.toggled.connect(lambda checked, k=key: self.toggle_preset_ndi(k, checked))
                
                # KLEUR BEPALEN — originele logica behouden
                if is_vis and is_int:
                    status_color = "#ffcc00"   # GEEL — Visible + Interactive
                elif is_vis:
                    status_color = "#00ff00"   # GROEN — Visible
                
                name = presets[key].get("name", f"Preset {key}")
                lbl_text = QLabel(f"<b>{key}:</b> {name}")
            else:
                cb_visible.setEnabled(False)
                cb_interact.setEnabled(False)
                cb_ndi.setEnabled(False)
                lbl_text = QLabel(f"{key}: (Empty)")
                lbl_text.setStyleSheet("color: #555;")
            
            # Hoofd-statusbolletje (groen/geel/grijs)
            lbl_status.setStyleSheet(f"background-color: {status_color}; border-radius: 5px; border: 1px solid #444;")

            row_layout.addWidget(cb_visible)
            row_layout.addWidget(cb_interact)
            row_layout.addWidget(cb_ndi)
            row_layout.addWidget(lbl_status)
            row_layout.addWidget(lbl_text)
            row_layout.addStretch()

            # Bewaar dot-referentie voor blink-animatie
            self._web_ndi_dots[key] = (lbl_status, status_color)

            self.web_list_layout.addWidget(row)

    # NIEUWE FUNCTIE (plaats deze direct onder refresh_web_tab_ui)
    def _tick_ndi_blink(self):
        """Toggle paars/normaal op alle NDI-actieve preset bolletjes."""
        self._ndi_blink_state = not self._ndi_blink_state
        presets = self.cfg.get("presets", {})

        # WEB tab dots
        for key, (lbl, base_color) in list(self._web_ndi_dots.items()):
            is_ndi = presets.get(key, {}).get("ndi_enabled", False)
            if not is_ndi:
                continue
            try:
                color = "#9b59b6" if self._ndi_blink_state else base_color
                lbl.setStyleSheet(f"background-color:{color}; border-radius:5px; border:1px solid #444;")
            except RuntimeError:
                pass  # Widget verwijderd (UI rebuild)

        # Preset knoppen in de sidebar
        for slot_idx, btn in enumerate(self.preset_btns):
            key = str(slot_idx + 1)
            if key not in presets:
                continue
            if not presets[key].get("ndi_enabled", False):
                continue
            is_vis = presets[key].get("web_visible", False)
            is_int = presets[key].get("web_interactive", False)
            if self._ndi_blink_state:
                btn.set_web_status_ndi_blink(True)
            else:
                btn.set_web_status(is_vis, is_int)

    def toggle_preset_ndi(self, key: str, checked: bool):
        """Start of stop NDI output voor een preset via PresetNdiCompositor."""
        ndi_mgr = getattr(self, "ndi_manager", None)
        if not ndi_mgr:
            self.update_status("NDI niet beschikbaar")
            return
        if key not in self.cfg.get("presets", {}):
            return
        preset_data = self.cfg["presets"][key]
        preset_data["ndi_enabled"] = checked
        self.mark_dirty()
        active = ndi_mgr.toggle_preset_ndi(key, preset_data, self, checked)
        preset_name = preset_data.get("name", f"Preset {key}")
        if active:
            self.update_status(f"📡 NDI Preset '{preset_name}' — stream gestart")
        else:
            self.update_status(f"NDI Preset '{preset_name}' — stream gestopt")

    def toggle_web_interactive(self, key, checked):
        if "presets" in self.cfg and key in self.cfg["presets"]:
            # 1. Update de data
            self.cfg["presets"][key]["web_interactive"] = checked
            self.mark_dirty()
            
            # 2. Update DIRECT de knop in de linker zijbalk (LIVE)
            try:
                idx = int(key) - 1
                if 0 <= idx < len(self.preset_btns):
                    # We hebben de 'visible' status ook nodig
                    is_vis = self.cfg["presets"][key].get("web_visible", False)
                    self.preset_btns[idx].set_web_status(is_vis, checked)
            except ValueError: pass
            
            # 3. Ververs de Web Tab lijst zelf
            self.refresh_web_tab_ui()

    def toggle_web_visibility(self, key, checked):
        if "presets" in self.cfg and key in self.cfg["presets"]:
            # 1. Update de data
            self.cfg["presets"][key]["web_visible"] = checked
            self.mark_dirty()
            
            # 2. Update DIRECT de knop in de linker zijbalk (LIVE)
            try:
                idx = int(key) - 1
                if 0 <= idx < len(self.preset_btns):
                    # We hebben de 'interactive' status ook nodig voor de kleur
                    is_int = self.cfg["presets"][key].get("web_interactive", False)
                    self.preset_btns[idx].set_web_status(checked, is_int)
            except ValueError: pass
            
            # 3. Ververs de Web Tab lijst zelf
            self.refresh_web_tab_ui()

    def refresh_preset_buttons(self):
        presets = self.cfg.get("presets", {})
        for btn in self.preset_btns:
            slot_id = btn.property("slot_id")
            key = str(slot_id)
            
            # Is dit de actieve preset?
            is_active = (key == str(self.active_preset_id))
            
            exists = key in presets
            
            # --- TEKST INSTELLEN ---
            if exists and "name" in presets[key] and presets[key]["name"]:
                btn.setText(f"{slot_id}: {presets[key]['name']}")
                # Haal web status op voor de bolletjes
                is_vis = presets[key].get("web_visible", False)
                is_int = presets[key].get("web_interactive", False)
                btn.set_web_status(is_vis, is_int)
            else:
                btn.setText(f"{slot_id}  (Empty)")
                btn.set_web_status(False, False)

            # --- STIJL INSTELLEN ---
            base_style = "text-align: left; padding-left: 8px;"
            
            if is_active:
                # CYAAN (Actief, overlay-stijl)
                style = f"{base_style} background-color: rgba(0,213,255,25); color: #eaeaea; font-weight: bold; border: 1px solid #00d5ff;"
            
            elif exists:
                # GRIJS (Bestaat, maar niet actief)
                style = f"{base_style} background-color: #2a2a2a; color: #fff; font-weight: bold;"
            
            else:
                # DONKER/LEEG
                style = f"{base_style} color: #555;"

            btn.setStyleSheet(style)
                
            btn.set_dirty(key in getattr(self, 'dirty_presets', set()))
            
        self.refresh_web_tab_ui()

    def show_shortcuts_dialog(self):
        msg = QMessageBox(self)
        msg.setWindowTitle("Keyboard Shortcuts")
        # We maken de lijst iets langer met de nieuwe functies
        msg.setText(
            "F11: Fullscreen\n"
            "Esc: Exit Fullscreen/Grid\n"
            "Ctrl+S: Save Config\n"
            "Ctrl+B: Add Browser\n"
            "Ctrl+D: Duplicate Source\n"
            "Ctrl+K: Toggle Kiosk Mode\n"
            "Ctrl+0-9: Load Preset (Buffer enabled)"
        )
        msg.setIcon(QMessageBox.Icon.Information)
        set_dark_title_bar(msg)
        msg.exec()

    def show_about_dialog(self):
        msg = QMessageBox(self)
        msg.setWindowTitle("About Multiviewer Pro")
        
        # Bovenste deel: Professioneel
        # Onderste deel: Humoristisch
        text = (
            "<h3 style='margin:0; color: #00d5ff;'>Multiviewer Pro</h3>"
            "<p style='margin-top:0; color:#ccc;'>Version 1.0.5</p>"
            "<p>Developed by <b>Jan Reyntjens</b><br>"
            "Copyright &copy; 2026. All rights reserved.</p>"
            "<hr>"
            "<p style='font-size: 11px; color: #888;'>"
            "<b>DISCLAIMER</b><br>"
            "This software is provided &quot;as is&quot;. If it breaks, you get to keep both pieces. "
            "The author is not responsible for lost data, burnt toast, minor explosions, "
            "or the sudden realization that you&#39;ve been staring at screens for too long. "
            "<br><br>"
            "Use at your own risk (and enjoyment)."
            "</p>"
            "<hr>"
            "<p style='font-size: 11px; color: #888;'>"
            "Support this project: "
            "<a href='https://paypal.me/janreyntjens'>PayPal</a> · "
            "<a href='https://buymeacoffee.com/janreyntjet'>Buy Me a Coffee</a>"
            "</p>"
        )
        
        msg.setText(text)
        msg.setTextFormat(Qt.TextFormat.RichText)
        msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        for label in msg.findChildren(QLabel):
            label.setOpenExternalLinks(True)
        msg.setIcon(QMessageBox.Icon.Information)
        set_dark_title_bar(msg)
        msg.exec()

    def setup_shortcuts(self):
        QShortcut(QKeySequence("Ctrl+S"), self).activated.connect(self.save_config)
        QShortcut(QKeySequence("Esc"), self).activated.connect(self.restore_grid)
        QShortcut(QKeySequence("Ctrl+R"), self).activated.connect(self.reload_focused)
        QShortcut(QKeySequence("F11"), self).activated.connect(self.toggle_fullscreen)
        QShortcut(QKeySequence("Ctrl+O"), self).activated.connect(self.open_tile_external)
        QShortcut(QKeySequence("Ctrl+B"), self).activated.connect(self.add_tile)
        QShortcut(QKeySequence("Ctrl+D"), self).activated.connect(self.duplicate_selected_source)
        QShortcut(QKeySequence(Qt.Key.Key_Delete), self).activated.connect(self.request_delete_tile)
        QShortcut(QKeySequence("Ctrl+K"), self).activated.connect(self.toggle_kiosk)
        
        # --- AANGEPAST: Shortcuts voor Presets (0-9) met buffer ---
        # We lussen van 0 tot 9. (Ctrl+0, Ctrl+1, ... Ctrl+9)
        for i in range(10):
            # We gebruiken een lambda met n=i om de waarde vast te houden
            QShortcut(QKeySequence(f"Ctrl+{i}"), self).activated.connect(lambda n=i: self.handle_preset_digit(n))
        # ----------------------------------------------------------

    # --- NIEUWE LOGICA VOOR PRESET TYPEN ---
    def handle_preset_digit(self, digit):
        # 1. Stop de timer als die al liep (we zijn nog aan het typen)
        self.preset_input_timer.stop()
        
        # 2. Voeg cijfer toe aan buffer
        self.preset_input_buffer += str(digit)
        
        # 3. Update statusbalk zodat je ziet wat je doet
        self.update_status(f"Preset input: {self.preset_input_buffer}...")
        
        # 4. Start de timer. Als je niks meer typt, wordt de preset geladen.
        self.preset_input_timer.start()

    def execute_buffered_preset(self):
        if not self.preset_input_buffer: return
        
        try:
            # Converteer buffer naar nummer
            preset_id = int(self.preset_input_buffer)
            
            # Reset de buffer voor de volgende keer
            self.preset_input_buffer = ""
            
            # Check of preset bestaat (of 0 is, wat meestal niet bestaat in jouw lijst van 1-60)
            if preset_id == 0:
                self.update_status("Preset 0 does not exist")
                return

            # Probeer te laden
            if str(preset_id) in self.cfg.get("presets", {}):
                self.load_preset(preset_id)
            else:
                self.update_status(f"Preset {preset_id} is empty/not defined")
                
        except ValueError:
            self.preset_input_buffer = ""
    # ---------------------------------------

    def request_delete_tile(self):
        f_widget = QApplication.focusWidget()
        if isinstance(f_widget, QLineEdit): return
        index = self.selected_index if self.selected_index is not None else self.focused_index
        if index is None or index < 0 or index >= len(self.cfg.get("tiles", [])): return
        msg = QMessageBox(self)
        msg.setWindowTitle("Delete Tile")
        msg.setText(f"Delete selected tile?")
        msg.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if msg.exec() == QMessageBox.StandardButton.Yes: self.delete_tile(index)

    def enter_focus_mode(self, index):
        if index < 0 or index >= len(self.tile_instances): return
        self.set_focused_tile_index(index)
        self.update_status(f"Focus: Tile {index+1}")
        self.clear_focus_layout()
        widget = self.tile_instances[index]
        self.focus_layout.addWidget(widget)
        widget.show()
        self.stack.setCurrentIndex(1)
        self.setFocus()
        self.sync_focus_buttons()
        if hasattr(widget, "refresh_native_layout"):
            QTimer.singleShot(0, widget.refresh_native_layout)
            QTimer.singleShot(120, widget.refresh_native_layout)

    def restore_grid(self):
        if self.stack.currentIndex() == 1:
            self.stack.setCurrentIndex(0)
            self.clear_focus_layout()
            self.refresh_grid_layout()
            self.setFocus() 
            if self.focused_index is not None: self.set_focused_tile_index(self.focused_index)
            self.sync_focus_buttons()
            self.schedule_native_refresh()
            return
        if self.is_kiosk: self.toggle_kiosk()

    def clear_focus_layout(self):
        while self.focus_layout.count():
            item = self.focus_layout.takeAt(0)
            if item and item.widget():
                item.widget().setParent(None)

    def toggle_sidebar(self):
        if self.sidebar.isVisible():
            self.sidebar.hide()
            self.btn_toggle_sidebar.setText(">")
        else:
            self.sidebar.show()
            self.btn_toggle_sidebar.setText("<")

    def toggle_kiosk(self):
        if not self.is_kiosk:
            self.was_in_f11 = self.isFullScreen()
            if not self.was_in_f11: self.was_maximized = self.isMaximized()
            self.is_kiosk = True
            self.sidebar.hide()
            self.topbar.hide()
            self.showFullScreen()
        else:
            self.is_kiosk = False
            self.sidebar.show()
            self.topbar.show()
            self.btn_toggle_sidebar.setText("◀")
            if self.was_in_f11: self.showFullScreen()
            elif self.was_maximized: self.showMaximized()
            else: self.showNormal()

        self.schedule_native_refresh()

    def toggle_fullscreen(self):
        if self.isFullScreen():
            if getattr(self, 'was_maximized', True): self.showMaximized()
            else: self.showNormal()
        else:
            self.was_maximized = self.isMaximized()
            self.showFullScreen()

        self.schedule_native_refresh()

    def schedule_native_refresh(self):
        for delay in (0, 100, 250, 500, 900):
            QTimer.singleShot(delay, self.refresh_native_tiles)

    def refresh_native_tiles(self):
        for tile in self.tile_instances:
            if hasattr(tile, "refresh_native_layout"):
                tile.refresh_native_layout()

    def mark_dirty(self):
        self.is_dirty = True
        self.btn_save.setText("Save ●")
        self.btn_save.setStyleSheet("background-color: #502020; color: #ff9999; border: 1px solid #ff4d4d;")

    def save_config(self):
        if self.config_manager.is_default_path(): self.save_config_file()
        else:
            self.cfg['layout_rows'] = self.layout_rows
            self.cfg['layout_cols'] = self.layout_cols
            if self.layout_rows == self.layout_cols:
                self.cfg['layout'] = self.layout_rows
            self.config_manager.save(self.cfg)
            self._on_saved()

    def save_config_file(self):
        fname, _ = QFileDialog.getSaveFileName(self, "Save Config", "", "JSON Files (*.json)")
        if fname:
            try:
                self.cfg['layout_rows'] = self.layout_rows
                self.cfg['layout_cols'] = self.layout_cols
                if self.layout_rows == self.layout_cols:
                    self.cfg['layout'] = self.layout_rows
                with open(fname, 'w', encoding='utf-8') as f: json.dump(self.cfg, f, indent=2)
                self.config_manager.config_path = fname
                self._on_saved()
            except Exception as e: self.update_status(f"Error saving: {e}")

    def load_config_file(self):
        fname, _ = QFileDialog.getOpenFileName(self, "Open Config", "", "JSON Files (*.json)")
        if fname:
            try:
                with open(fname, 'r', encoding='utf-8') as f: self.cfg = json.load(f)
                self.config_manager.config_path = fname
                self.layout_rows = int(self.cfg.get("layout_rows") or self.cfg.get("layout") or 3)
                self.layout_cols = int(self.cfg.get("layout_cols") or self.cfg.get("layout") or 3)
                self.ensure_config_consistency()
                for w in self.tile_instances: w.deleteLater()
                self.tile_instances = []
                self.sync_tile_instances()
                self.load_grid()
                self.refresh_preset_buttons()
                self._on_saved()
            except Exception as e: self.update_status(f"Error loading: {e}")

    def _on_saved(self):
        self.is_dirty = False
        self.btn_save.setText("Save Config")
        self.btn_save.setStyleSheet("")
        for editor in self.editor_widgets: editor.clear_dirty_state()
        self.dirty_presets.clear()
        self.refresh_preset_buttons()
        self.update_status("Saved ✔")
    
    def deselect_all(self):
        self.selected_index = None
        self.selection_timer.stop()
        for tile in self.tile_instances:
            tile.setProperty("selected", False)
            tile.style().unpolish(tile)
            tile.style().polish(tile)
        for editor in self.editor_widgets:
            editor.setProperty("selected", False)
            editor.style().unpolish(editor)
            editor.style().polish(editor)

    def toggle_selection(self, index):
        if self.selected_index == index: self.deselect_all()
        else: self.set_focused_tile_index(index)

    def set_focused_tile_index(self, index):
        if index is None or index < 0 or index >= len(self.cfg.get("tiles", [])): return
        self.focused_index = index
        self.selected_index = index
        self.selection_timer.start(10000)
        for i, tile in enumerate(self.tile_instances):
            is_sel = (i == index)
            tile.setProperty("selected", is_sel)
            tile.style().unpolish(tile)
            tile.style().polish(tile)
        for i, editor in enumerate(self.editor_widgets):
            is_sel = (i == index)
            editor.setProperty("selected", is_sel)
            editor.style().unpolish(editor)
            editor.style().polish(editor)
        if hasattr(self, "editor_scroll") and 0 <= index < len(self.editor_widgets):
            target = self.editor_widgets[index]
            QTimer.singleShot(0, lambda t=target: self.editor_scroll.ensureWidgetVisible(t, 20, 20))

    def sync_focus_buttons(self):
        is_focus_mode = self.stack.currentIndex() == 1
        for i, editor in enumerate(self.editor_widgets):
            if hasattr(editor, "update_focus_button"):
                editor.update_focus_button(is_focus_mode and i == self.focused_index)

    def toggle_focus_from_sidebar(self, index):
        if self.stack.currentIndex() == 1 and self.focused_index == index: self.restore_grid()
        else: self.enter_focus_mode(index)

    def toggle_maximize_tile(self, index):
        """Toggle focus (1x1 view) for a tile from the grid header double-click."""
        if index is None or index < 0 or index >= len(self.tile_instances):
            return
        if self.stack.currentIndex() == 1 and self.focused_index == index:
            self.restore_grid()
        else:
            self.enter_focus_mode(index)
    
    def reload_focused(self):
        if self.focused_index is not None:
            widget = self.tile_instances[self.focused_index]
            if hasattr(widget, "handle_reload"):
                widget.handle_reload()
        else:
            for w in self.tile_instances:
                if hasattr(w, "handle_reload"):
                    w.handle_reload()

    def reload_grid_tiles(self):
        tiles = self.cfg.get("tiles", [])
        for i, tile in enumerate(tiles):
            if tile.get("slot", -1) < 0:
                continue
            if i >= len(self.tile_instances):
                continue
            widget = self.tile_instances[i]
            if hasattr(widget, "handle_reload"):
                widget.handle_reload()

    def open_tile_external(self, index=None):
        # Bepaal de juiste index
        if index is None: 
            index = self.selected_index if self.selected_index is not None else self.focused_index
        
        tiles = self.cfg.get("tiles", [])
        if index is None or index < 0 or index >= len(tiles): return

        # Haal de data op
        url_str = (tiles[index].get("url", "") or "").strip()
        
        # --- AANGEPAST: Native Apps via de TileWidget laten lopen ---
        if url_str.startswith("native://"):
            # Als de tegel bestaat (op het grid staat of in geheugen zit),
            # gebruik dan ZIJN logica (zodat release/catch werkt).
            if index < len(self.tile_instances):
                self.tile_instances[index].open_live_url()
            return
        # -----------------------------------------------------------

        # Standaard Web gedrag (voor als het een website is)
        if not url_str: return
        if not url_str.startswith("http") and not url_str.startswith("about:"): 
            url_str = "http://" + url_str
        QDesktopServices.openUrl(QUrl(url_str))

    def update_status(self, text):
        self.status_label.setText(text)

    def set_last_capture(self, filepath, label):
        self.last_capture_path = filepath
        self.last_capture_label = label

        if hasattr(self, "btn_open_last_capture"):
            filename = os.path.basename(filepath)
            self.btn_open_last_capture.setToolTip(f"Open {filename}")
            self.btn_open_last_capture.setEnabled(True)

    def open_last_capture(self):
        if not self.last_capture_path:
            self.update_status("No capture available")
            return
        if not os.path.exists(self.last_capture_path):
            self.update_status("Capture file not found")
            if hasattr(self, "btn_open_last_capture"):
                self.btn_open_last_capture.setEnabled(False)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_capture_path))

    def _update_capture_menu(self):
        if not hasattr(self, "capture_menu"):
            return
        self.capture_menu.clear()

        open_shots = QAction("Open Screenshots", self)
        open_shots.triggered.connect(self.open_screenshots_folder)
        self.capture_menu.addAction(open_shots)

        open_recs = QAction("Open Recordings", self)
        open_recs.triggered.connect(self.open_recordings_folder)
        self.capture_menu.addAction(open_recs)

    def _get_known_folder(self, csidl_id):
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            ctypes.windll.shell32.SHGetFolderPathW(None, csidl_id, None, 0, buf)
            return buf.value
        except Exception:
            return ""

    def open_screenshots_folder(self):
        pictures_folder = self._get_known_folder(0x27)
        if not pictures_folder:
            self.update_status("Screenshots folder not found")
            return
        screenshots_dir = os.path.join(pictures_folder, "Multiviewer Screenshots")
        if not os.path.isdir(screenshots_dir):
            self.update_status("Screenshots folder not found")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(screenshots_dir))

    def open_recordings_folder(self):
        videos_folder = self._get_known_folder(0x0e)
        if not videos_folder:
            self.update_status("Recordings folder not found")
            return
        recordings_dir = os.path.join(videos_folder, "Multiviewer Recordings")
        if not os.path.isdir(recordings_dir):
            self.update_status("Recordings folder not found")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(recordings_dir))

    def apply_stylesheet(self):
        style = """
        QMainWindow { background-color: #0b0b0b; color: #eaeaea; }
        QWidget { color: #eaeaea; font-family: Segoe UI, Arial; font-size: 14px; }
        QMessageBox { background-color: #1a1a1a; border: 1px solid #333; }
        QMessageBox QLabel { color: #eaeaea; }
        QFrame#Sidebar { background-color: #111; border-right: 1px solid #262626; }
        QLabel#BrandTitle { font-size: 18px; font-weight: bold; color: #fff; }
        
        /* Algemene Buttons */
        QPushButton { background-color: #1f1f1f; border: 1px solid #333; border-radius: 4px; padding: 4px 8px; color: #eaeaea; }
        QPushButton:hover { background-color: #2a2a2a; border-color: #555; }
        QPushButton:checked { background-color: #005bb5; border-color: #0077ea; color: white; }
        QToolButton { background-color: #1f1f1f; border: 1px solid #333; border-radius: 4px; padding: 4px 18px 4px 8px; color: #eaeaea; }
        QToolButton:hover { background-color: #2a2a2a; border-color: #555; }
        QToolButton::menu-indicator { subcontrol-origin: padding; subcontrol-position: right center; width: 12px; }
        QToolButton::menu-button { border-left: 1px solid #555; }

        /* Preset Buttons (selected = cyan) */
        QPushButton#PresetBtn:checked { background-color: #00d5ff; border-color: #00d5ff; color: #0b0b0b; }

        /* Grid Layout Buttons (selected = cyan overlay) */
        QPushButton#LayoutBtn:checked { background-color: rgba(0,213,255,25); border-color: #00d5ff; color: #eaeaea; }
        
        /* Subtle Buttons */
        QPushButton#BtnSubtle { border: none; color: #666; background: transparent; font-size: 12px; }
        QPushButton#BtnSubtle:hover { color: #aaa; }
        
        /* Tile Widget Buttons */
        QPushButton#BtnOpenExt { border: none; background: transparent; color: rgba(255,255,255,0.7); font-size: 12px; padding: 0px; }
        QPushButton#BtnOpenExt:hover { color: rgba(255,255,255,0.95); }
        QPushButton#BtnReload { border: none; background: transparent; color: rgba(255,255,255,0.7); font-size: 12px; padding: 0px; }
        QPushButton#BtnReload:hover { color: rgba(255,255,255,0.95); }
        QPushButton#BtnCloseTile { border: none; background: transparent; color: #aa5555; font-weight: bold; font-size: 14px; }
        QPushButton#BtnCloseTile:hover { background-color: #3f1a1a; color: #ff5555; border-radius: 2px; }
        
        QLineEdit { background-color: #0b0b0b; border: 1px solid #333; border-radius: 4px; padding: 5px; color: white; }
        QFrame#TopBar { background-color: #2d2d2d; border-bottom: 1px solid #262626; }
        QFrame#TileHeader { background-color: #050505; }
        
        /* Grid Tile Widget */
        QFrame#TileWidget { border: 1px solid #222; }
        QFrame#TileWidget[selected="true"] { border: 2px solid #00d5ff; border-radius: 4px; }
        
        /* TILE EDITOR STYLES (SIDEBAR) */
        QFrame#TileEditor { background-color: #161616; border: 1px solid #262626; border-radius: 6px; margin-bottom: 6px; padding: 0px; }
        QFrame#TileEditor[collapsed="true"] { background-color: #1a1a1a; border: 1px solid #2a2a2a; border-radius: 4px; margin-bottom: 2px; margin-top: 2px; }
        QFrame#TileEditor[selected="true"] { border: 1px solid #00d5ff; }
        QFrame#TileEditor[collapsed="true"][selected="true"] { border: 1px solid #00d5ff; background-color: #1f3a4d; }

        /* Web Tab Checkbox Styling (FIX MET GEFORCEERD WIT VINKJE) */
        QCheckBox::indicator {
            width: 18px;
            height: 18px;
            border: 1px solid #555;
            border-radius: 3px;
            background-color: #1a1a1a;
        }

        QCheckBox::indicator:hover {
            border-color: #00d5ff;
        }

        /* Wanneer aangevinkt: Blauw vakje met een getekend wit vinkje */
        QCheckBox::indicator:checked {
            background-color: rgba(0,213,255,45);
            border-color: #00d5ff;
            image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='18' height='18' viewBox='0 0 24 24'%3E%3Cpath fill='white' d='M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z'/%3E%3C/svg%3E");
        }
        
        QCheckBox {
            color: #eaeaea;
            spacing: 5px;
        }

        QScrollArea { border: none; background: transparent; }
        QScrollArea > QWidget > QWidget { background: transparent; }
        QScrollBar:vertical { border: none; background: #0b0b0b; width: 12px; margin: 0px; }
        QScrollBar::handle:vertical { background: #333; min-height: 30px; border-radius: 6px; border: 2px solid #0b0b0b; }
        QScrollBar::handle:vertical:hover { background: #555; }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
        QScrollBar:horizontal { border: none; background: #0b0b0b; height: 12px; margin: 0px; }
        QScrollBar::handle:horizontal { background: #333; min-width: 30px; border-radius: 6px; border: 2px solid #0b0b0b; }
        QScrollBar::handle:horizontal:hover { background: #555; }
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: none; }
        QTabWidget::pane { border: 1px solid #333; background: #111; margin-top: -1px; }
        QTabBar::tab { background: #1f1f1f; color: #888; padding: 6px 10px; font-size: 12px; border: 1px solid #333; border-bottom: none; border-top-left-radius: 4px; border-top-right-radius: 4px; margin-right: 1px; }
        QTabBar::tab:selected { background: #2d2d2d; color: #fff; border-bottom: 1px solid #2d2d2d; }
        QTabBar::tab:hover { background: #2a2a2a; color: #ddd; }
        QMenu { background-color: #1a1a1a; border: 1px solid #444; color: #eaeaea; }
        QMenu::item { padding: 5px 20px; }
        QMenu::item:selected { background-color: #005bb5; color: white; }
        """
        self.setStyleSheet(style)

if __name__ == "__main__":
    try:
        myappid = 'mycompany.multiviewer.pro.1.0' 
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
    except ImportError: pass
    
    os.environ["QTWEBENGINE_REMOTE_DEBUGGING"] = "9000"
    
    # Schakel Chrome auto-translate UIT (voorkomt automatische vertalingen)
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-features=Translate"

    # --- FIX VOOR HIDPI SCALING (STAP 1) ---
    # Dit moet correct ingesprongen staan binnen het main blok
    try:
        import ctypes
        # Forceer de applicatie om Per-Monitor DPI Aware te zijn (V2)
        # Dit zorgt dat Windows niet gaat schalen, maar dat we echte pixels krijgen
        ctypes.windll.shcore.SetProcessDpiAwareness(2) 
    except Exception:
        try:
            # Fallback voor oudere Windows versies
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    # ---------------------------------------
    
    app = QApplication(sys.argv)

    # ==========================================
    # FIX 3: Global Palette Dark Mode
    # ==========================================
    dark_palette = QPalette()
    dark_color = QColor("#0b0b0b")
    dark_palette.setColor(QPalette.ColorRole.Window, dark_color)
    dark_palette.setColor(QPalette.ColorRole.WindowText, QColor("#eaeaea"))
    dark_palette.setColor(QPalette.ColorRole.Base, QColor("#1a1a1a"))
    dark_palette.setColor(QPalette.ColorRole.AlternateBase, dark_color)
    dark_palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#eaeaea"))
    dark_palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#eaeaea"))
    dark_palette.setColor(QPalette.ColorRole.Text, QColor("#eaeaea"))
    dark_palette.setColor(QPalette.ColorRole.Button, dark_color)
    dark_palette.setColor(QPalette.ColorRole.ButtonText, QColor("#eaeaea"))
    dark_palette.setColor(QPalette.ColorRole.BrightText, QColor("#ff0000"))
    dark_palette.setColor(QPalette.ColorRole.Link, QColor("#2a82da"))
    dark_palette.setColor(QPalette.ColorRole.Highlight, QColor("#2a82da"))
    dark_palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#000000"))
    app.setPalette(dark_palette)
    # ==========================================

    window = MultiViewerApp()
    window.showMaximized() 
    set_dark_title_bar(window)

    sys.exit(app.exec())