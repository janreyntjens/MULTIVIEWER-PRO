from PySide6.QtWidgets import (
    QWidget, QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, 
    QStackedWidget, QApplication, QScrollArea, QInputDialog, QLineEdit
)
from PySide6.QtCore import Qt, QTimer, QPoint, QRect, QMimeData, QUrl, QSize
from PySide6.QtGui import QPainter, QColor, QPen, QPixmap, QDrag, QIcon
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings

import os
import re
import ctypes
import subprocess
import shutil
from ctypes import byref, c_int, wintypes
from utils.helpers import resource_path, embed_external_window, release_external_window
from ui.widgets import ElidedLabel

# Windows API Constants
GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_POPUP = 0x80000000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000

SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040

class ResizeHandle(QWidget):
    def __init__(self, location, parent_tile, parent_app):
        super().__init__(parent_tile)
        self.location = location 
        self.parent_tile = parent_tile
        self.parent_app = parent_app
        
        # Edge handles are longer and thinner
        if location in ['top', 'bottom']:
            self.setFixedHeight(4)
            self.setMinimumWidth(40)
        elif location in ['left', 'right']:
            self.setFixedWidth(4)
            self.setMinimumHeight(40)
        else:
            self.setFixedSize(6, 6)
        
        self.my_cursor = self._get_cursor()
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setStyleSheet("background-color: black; border: 1px solid white;")

    def _get_cursor(self):
        if self.location in ['tl', 'br']: return Qt.CursorShape.SizeFDiagCursor
        if self.location in ['tr', 'bl']: return Qt.CursorShape.SizeBDiagCursor
        if self.location in ['top', 'bottom']: return Qt.CursorShape.SizeVerCursor
        if self.location in ['left', 'right']: return Qt.CursorShape.SizeHorCursor
        return Qt.CursorShape.ArrowCursor

    def enterEvent(self, event):
        self.setCursor(self.my_cursor)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.unsetCursor()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            # Set resizing flag to block drag operations
            self.parent_tile.is_resizing = True
            self.parent_app.start_tile_resize(self.parent_tile, self.location, event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.parent_app.update_tile_resize(event.globalPosition().toPoint())
            event.accept()

    def mouseReleaseEvent(self, event):
        self.parent_app.finish_tile_resize()
        self.unsetCursor()
        event.accept()

class CustomWebPage(QWebEnginePage):
    def certificateError(self, error): return True
    
    def javaScriptConsoleMessage(self, level, message, lineNumber, sourceID):
        """Suppress console messages"""
        pass


def _place_new_url_on_grid(app, url, title, slot_id):
    """
    Voeg een nieuwe source toe aan het grid.
    Voor bare RTSP URLs: toon credential dialog via QTimer (na drag-afronding).
    Voor alle andere URLs: direct toevoegen.
    """
    import re as _re
    if url and url.lower().startswith("rtsp://") and not _re.search(r"rtsp://[^@]+@", url):
        m = _re.search(r"rtsp://(\d+\.\d+\.\d+\.\d+):?(\d*)", url)
        ip   = m.group(1) if m else ""
        port = int(m.group(2)) if m and m.group(2) else 554

        def _show():
            try:
                from ui.rtsp_dialog import RtspCredentialDialog
                from PySide6.QtWidgets import QDialog
                dlg = RtspCredentialDialog(ip, port, "unknown", title, parent=app)
                dlg.raise_()
                dlg.activateWindow()
                if dlg.exec() == QDialog.DialogCode.Accepted:
                    app.add_tile(dlg.get_url(), dlg.get_label())
                    idx = len(app.cfg['tiles']) - 1
                    app.handle_grid_drop(idx, slot_id)
                    app.trigger_apps_refresh()
            except Exception as e:
                print(f"[RTSP Dialog] {e}")

        from PySide6.QtCore import QTimer
        QTimer.singleShot(50, _show)
    else:
        app.add_tile(url, title)
        idx = len(app.cfg['tiles']) - 1
        app.handle_grid_drop(idx, slot_id)
        app.trigger_apps_refresh()


class DropWebEngineView(QWebEngineView):
    def __init__(self, parent_tile_widget):
        super().__init__()
        self.parent_tile_widget = parent_tile_widget
        self.setAcceptDrops(True)
        
        # Connect to loadFinished signal to inject scrollbar CSS
        self.loadFinished.connect(self.inject_scrollbar_css)
    
    def setZoomFactor(self, factor):
        """Override setZoomFactor to update scrollbar CSS after zoom changes"""
        super().setZoomFactor(factor)
        # Re-inject scrollbar CSS with updated zoom values
        self.update_scrollbar_css()
    
    def inject_scrollbar_css(self, success):
        """Inject custom scrollbar CSS into loaded pages"""
        if not success:
            return
        self.update_scrollbar_css()
    
    def update_scrollbar_css(self):
        """Update scrollbar CSS with current zoom factor"""
        # Get current zoom factor to adjust pixel values
        zoom = self.zoomFactor()
        
        # Adjust pixel values inversely to zoom to maintain constant visual size
        width = int(12 / zoom)
        radius = int(6 / zoom)
        border = int(2 / zoom)
        
        # CSS matching the app's scrollbar styling with zoom-adjusted values
        # Using !important to override any site-specific scrollbar styles (like YouTube)
        css = f"""
            * {{
                scrollbar-width: thin !important;
                scrollbar-color: #333 #0b0b0b !important;
            }}
            ::-webkit-scrollbar {{
                width: {width}px !important;
                height: {width}px !important;
                background: #0b0b0b !important;
            }}
            ::-webkit-scrollbar-thumb {{
                background: #333 !important;
                border-radius: {radius}px !important;
                border: {border}px solid #0b0b0b !important;
            }}
            ::-webkit-scrollbar-thumb:hover {{
                background: #555 !important;
            }}
            ::-webkit-scrollbar-corner {{
                background: #0b0b0b !important;
            }}
        """
        
        # Inject CSS via JavaScript
        js_code = f"""
            (function() {{
                // Remove old scrollbar style if exists
                var oldStyle = document.getElementById('multiviewer-scrollbar-style');
                if (oldStyle) oldStyle.remove();
                
                var style = document.createElement('style');
                style.id = 'multiviewer-scrollbar-style';
                style.textContent = `{css}`;
                document.head.appendChild(style);
            }})();
        """
        
        self.page().runJavaScript(js_code)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat("application/x-multiviewer-tile") or \
           event.mimeData().hasFormat("application/x-multiviewer-grid-tile") or \
           event.mimeData().hasFormat("application/x-multiviewer-new-url"):
            event.acceptProposedAction()
        else: super().dragEnterEvent(event)

    def contextMenuEvent(self, event):
        """Vervang browser contextmenu door het tile's eigen menu."""
        tile = self.parent_tile_widget
        if tile and hasattr(tile, "show_context_menu"):
            # Converteer naar header-lokale positie zodat show_context_menu correct werkt
            global_pos = self.mapToGlobal(event.pos())
            if hasattr(tile, "header"):
                local_pos = tile.header.mapFromGlobal(global_pos)
                tile.show_context_menu(local_pos)
            else:
                tile.show_context_menu(event.pos())
        event.accept()  # Voorkom browser contextmenu

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat("application/x-multiviewer-tile") or \
           event.mimeData().hasFormat("application/x-multiviewer-grid-tile") or \
           event.mimeData().hasFormat("application/x-multiviewer-grid-slot-id"):
            try:
                # Try data from grid-tile/slot-id first as it's more specific
                if event.mimeData().hasFormat("application/x-multiviewer-grid-tile"):
                    txt = bytes(event.mimeData().data("application/x-multiviewer-grid-tile")).decode('utf-8')
                elif event.mimeData().hasFormat("application/x-multiviewer-grid-slot-id"):
                    txt = bytes(event.mimeData().data("application/x-multiviewer-grid-slot-id")).decode('utf-8')
                else:
                    txt = event.mimeData().text()
                
                data = txt.split('|')
                # Extract list_index (position 0) and other parameters
                list_index = int(data[0]) if len(data) > 0 else -1
                span = int(data[1]) if len(data) > 1 else 1
                span_rows = int(data[2]) if len(data) > 2 else span
                span_cols = int(data[3]) if len(data) > 3 else span
                target_slot = self.parent_tile_widget.slot_id
                self.parent_tile_widget.parent_app.update_drop_highlight(target_slot, span, span_rows, span_cols, list_index)
                event.acceptProposedAction()
            except: event.ignore()
        elif event.mimeData().hasFormat("application/x-multiviewer-editor-index"):
            # Drag vanuit de sidebar - geef de editor index door zodat replace werkt
            try:
                editor_index = int(event.mimeData().data("application/x-multiviewer-editor-index").data().decode('utf-8'))
                # Sidebar tiles zijn 1x1 by default
                self.parent_tile_widget.parent_app.update_drop_highlight(self.parent_tile_widget.slot_id, 1, 1, 1, editor_index)
                event.acceptProposedAction()
            except: event.ignore()
        elif event.mimeData().hasFormat("application/x-multiviewer-new-url"):
            self.parent_tile_widget.parent_app.update_drop_highlight(self.parent_tile_widget.slot_id, 1, 1, 1, -1)
            event.acceptProposedAction()
        else: super().dragMoveEvent(event)

    def dragLeaveEvent(self, event):
        self.parent_tile_widget.parent_app.clear_drop_highlight()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.parent_tile_widget.parent_app.clear_drop_highlight()
        
        # Priority 1: Sidebar editor-index (from TileEditorWidget)
        if event.mimeData().hasFormat("application/x-multiviewer-editor-index"):
            try:
                editor_index = int(event.mimeData().data("application/x-multiviewer-editor-index").data().decode('utf-8'))
                target_slot = self.parent_tile_widget.slot_id
                self.parent_tile_widget.parent_app.handle_grid_drop(editor_index, target_slot, from_sidebar=True)
                event.acceptProposedAction()
                return
            except Exception as e:
                print(f"Editor index drop error in view: {e}")
        
        # Priority 2: Grid Slot ID (robust against index changes)
        if event.mimeData().hasFormat("application/x-multiviewer-grid-slot-id"):
            try:
                data = event.mimeData().data("application/x-multiviewer-grid-slot-id").data().decode('utf-8').split('|')
                source_slot_id = int(data[0])
                
                source_list_index = -1
                app = self.parent_tile_widget.parent_app
                if app:
                    for i, tile in enumerate(app.cfg['tiles']):
                        if tile.get('slot') == source_slot_id:
                            source_list_index = i
                            break
                    
                    if source_list_index != -1:
                        target_slot = self.parent_tile_widget.slot_id
                        app.handle_grid_drop(source_list_index, target_slot)
                    else:
                        print(f"Error: Could not find tile with slot {source_slot_id}")
                event.acceptProposedAction()
                return
            except Exception as e:
                print(f"Grid slot drop error in view: {e}")

        # Fallback: Grid Tile (direct index) or Sidebar Tile
        if event.mimeData().hasFormat("application/x-multiviewer-tile") or event.mimeData().hasFormat("application/x-multiviewer-grid-tile"):
            try:
                txt = event.mimeData().text()
                if not txt:
                    if event.mimeData().hasFormat("application/x-multiviewer-grid-tile"):
                        txt = bytes(event.mimeData().data("application/x-multiviewer-grid-tile")).decode('utf-8')
                    elif event.mimeData().hasFormat("application/x-multiviewer-tile"):
                        txt = bytes(event.mimeData().data("application/x-multiviewer-tile")).decode('utf-8')
                
                data = txt.split('|')
                source_index = int(data[0])
                is_sidebar_drag = event.mimeData().hasFormat("application/x-multiviewer-is-sidebar")
                
                target_slot = self.parent_tile_widget.slot_id
                self.parent_tile_widget.parent_app.handle_grid_drop(source_index, target_slot, from_sidebar=is_sidebar_drag)
                event.acceptProposedAction()
            except Exception as e: 
                print(f"Move error: {e}")
                
                target_slot = self.parent_tile_widget.slot_id
                if hasattr(self.parent_tile_widget.parent_app, 'handle_grid_drop'):
                    self.parent_tile_widget.parent_app.handle_grid_drop(source_index, target_slot)
                event.acceptProposedAction()
            
        elif event.mimeData().hasFormat("application/x-multiviewer-new-url"):
            try:
                byte_data = event.mimeData().data("application/x-multiviewer-new-url")
                decoded_text = bytes(byte_data).decode('utf-8')
                parts = decoded_text.split('|')
                url   = parts[0]
                title = parts[1] if len(parts) > 1 else "New Source"
                app   = self.parent_tile_widget.parent_app
                _place_new_url_on_grid(app, url, title, self.parent_tile_widget.slot_id)
                event.acceptProposedAction()
            except Exception as e:
                print(f"Insert error: {e}")

        else:
            # Geen Multiviewer MIME-type → interne HTML5 drag van de webpagina zelf
            # (bijv. Helios Monitor's processor→button drag)
            # Geef de drop door aan Chromium zodat JavaScript ondrop handlers vuren.
            super().dropEvent(event)

class GridOverlay(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.highlight_rect = None
        self.is_valid = True

    def set_highlight(self, rect, valid=True):
        self.highlight_rect = rect
        self.is_valid = valid
        self.update()

    def clear(self):
        self.highlight_rect = None
        self.update()

    def paintEvent(self, event):
        if self.highlight_rect:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            color = QColor("#00d5ff") if self.is_valid else QColor("#ff4d4d")
            pen = QPen(color, 3, Qt.PenStyle.SolidLine)
            painter.setPen(pen)
            fill_color = QColor(color)
            fill_color.setAlpha(40)
            painter.setBrush(fill_color)
            painter.drawRoundedRect(self.highlight_rect, 6, 6)
            painter.end()

class EmptyGridSlot(QFrame):
    def __init__(self, slot_id, parent_app):
        super().__init__()
        self.slot_id = slot_id
        self.parent_app = parent_app
        self.setAcceptDrops(True)
        self.setObjectName("EmptySlot")
        self._highlight_active = False
        self._highlight_valid = True
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0,0,0,0)
        self.layout.setSpacing(0)
        self.lbl = QLabel("Empty")
        self.lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl.setStyleSheet("color: #333; font-weight: bold; font-size: 14px;")
        self._load_logo()
        self.layout.addWidget(self.lbl)
        self._base_style = "QFrame#EmptySlot { background-color: #080808; border: 1px dashed #222; border-radius: 6px; }"
        self._highlight_style_valid = "QFrame#EmptySlot { background-color: rgba(0,213,255,25); border: 2px solid #00d5ff; border-radius: 6px; }"
        self._highlight_style_invalid = "QFrame#EmptySlot { background-color: rgba(255,77,77,25); border: 2px solid #ff4d4d; border-radius: 6px; }"
        self.setStyleSheet(self._base_style)

    def set_drop_highlight(self, active, is_valid=True):
        if self._highlight_active == active and self._highlight_valid == is_valid:
            return
        self._highlight_active = active
        self._highlight_valid = is_valid
        if not active:
            self.setStyleSheet(self._base_style)
        else:
            self.setStyleSheet(self._highlight_style_valid if is_valid else self._highlight_style_invalid)

    def _load_logo(self):
        bg_path = resource_path("bglogo.png")
        icon_path = resource_path("logo.ico") 
        logo_path = bg_path if os.path.exists(bg_path) else (icon_path if os.path.exists(icon_path) else None)
        if logo_path:
            try:
                src_pix = QPixmap(logo_path)
                if not src_pix.isNull():
                    src_pix = src_pix.scaled(100, 100, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    final_pix = QPixmap(src_pix.size())
                    final_pix.fill(Qt.transparent)
                    painter = QPainter(final_pix)
                    painter.setOpacity(0.30) 
                    painter.drawPixmap(0, 0, src_pix)
                    painter.end()
                    self.lbl.setPixmap(final_pix)
            except: pass

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat("application/x-multiviewer-tile") or \
           event.mimeData().hasFormat("application/x-multiviewer-new-url") or \
           event.mimeData().hasFormat("application/x-multiviewer-editor-index") or \
             event.mimeData().hasFormat("application/x-multiviewer-grid-tile") or \
             event.mimeData().hasFormat("application/x-multiviewer-grid-slot-id"):
            event.acceptProposedAction()
        else: super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat("application/x-multiviewer-tile") or \
           event.mimeData().hasFormat("application/x-multiviewer-grid-tile") or \
           event.mimeData().hasFormat("application/x-multiviewer-grid-slot-id"):
            try:
                # Try data from grid-tile/slot-id first as it's more specific
                if event.mimeData().hasFormat("application/x-multiviewer-grid-tile"):
                    txt = bytes(event.mimeData().data("application/x-multiviewer-grid-tile")).decode('utf-8')
                elif event.mimeData().hasFormat("application/x-multiviewer-grid-slot-id"):
                    txt = bytes(event.mimeData().data("application/x-multiviewer-grid-slot-id")).decode('utf-8')
                else: 
                    txt = event.mimeData().text()

                data = txt.split('|')
                # Extract list_index (position 0) and other parameters
                list_index = int(data[0]) if len(data) > 0 else -1
                span = int(data[1]) if len(data) > 1 else 1
                span_rows = int(data[2]) if len(data) > 2 else span
                span_cols = int(data[3]) if len(data) > 3 else span
                self.parent_app.update_drop_highlight(self.slot_id, span, span_rows, span_cols, list_index)
                event.acceptProposedAction()
            except: pass
        elif event.mimeData().hasFormat("application/x-multiviewer-editor-index"):
            # Drag vanuit de sidebar - geef de editor index door zodat replace werkt
            try:
                editor_index = int(event.mimeData().data("application/x-multiviewer-editor-index").data().decode('utf-8'))
                # Sidebar tiles zijn 1x1 by default
                self.parent_app.update_drop_highlight(self.slot_id, 1, 1, 1, editor_index)
                event.acceptProposedAction()
            except: pass
        elif event.mimeData().hasFormat("application/x-multiviewer-new-url"):
            self.parent_app.update_drop_highlight(self.slot_id, 1, 1, 1, -1)
            event.acceptProposedAction()
        else: super().dragMoveEvent(event)
    
    def dragLeaveEvent(self, event):
        self.parent_app.clear_drop_highlight()
        super().dragLeaveEvent(event)

    def dragMoveEvent(self, event):
        # Don't process drag events while resizing
        if hasattr(self, 'is_resizing') and self.is_resizing:
            event.ignore()
            return
            
        if event.mimeData().hasFormat("application/x-multiviewer-tile") or \
           event.mimeData().hasFormat("application/x-multiviewer-grid-tile") or \
           event.mimeData().hasFormat("application/x-multiviewer-grid-slot-id"):
            try:
                # Try data from grid-tile/slot-id first as it's more specific
                if event.mimeData().hasFormat("application/x-multiviewer-grid-tile"):
                    txt = bytes(event.mimeData().data("application/x-multiviewer-grid-tile")).decode('utf-8')
                elif event.mimeData().hasFormat("application/x-multiviewer-grid-slot-id"):
                    txt = bytes(event.mimeData().data("application/x-multiviewer-grid-slot-id")).decode('utf-8')
                else: 
                    txt = event.mimeData().text()

                data = txt.split('|')
                # Extract list_index (position 0) and other parameters
                list_index = int(data[0]) if len(data) > 0 else -1
                span = int(data[1]) if len(data) > 1 else 1
                span_rows = int(data[2]) if len(data) > 2 else span
                span_cols = int(data[3]) if len(data) > 3 else span
                self.parent_app.update_drop_highlight(self.slot_id, span, span_rows, span_cols, list_index)
                event.acceptProposedAction()
            except: pass
        elif event.mimeData().hasFormat("application/x-multiviewer-editor-index"):
            # Drag vanuit de sidebar - geef de editor index door zodat replace werkt
            try:
                editor_index = int(event.mimeData().data("application/x-multiviewer-editor-index").data().decode('utf-8'))
                # Sidebar tiles zijn 1x1 by default
                self.parent_app.update_drop_highlight(self.slot_id, 1, 1, 1, editor_index)
                event.acceptProposedAction()
            except: pass
        elif event.mimeData().hasFormat("application/x-multiviewer-new-url"):
            self.parent_app.update_drop_highlight(self.slot_id, 1, 1, 1, -1)
            event.acceptProposedAction()
        else: super().dragMoveEvent(event)

    def dragLeaveEvent(self, event):
        # Don't clear highlight while resizing
        if hasattr(self, 'is_resizing') and self.is_resizing:
            event.ignore()
            return
        self.parent_app.clear_drop_highlight()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        # Don't process drop events while resizing
        if hasattr(self, 'is_resizing') and self.is_resizing:
            event.ignore()
            return
            
        self.parent_app.clear_drop_highlight()
        
        if event.mimeData().hasFormat("application/x-multiviewer-grid-slot-id"):
            try:
                data = event.mimeData().data("application/x-multiviewer-grid-slot-id").data().decode('utf-8').split('|')
                source_slot_id = int(data[0])
                source_list_index = -1
                if self.parent_app:
                    for i, tile in enumerate(self.parent_app.cfg['tiles']):
                        if tile.get('slot') == source_slot_id:
                            source_list_index = i
                            break
                    if source_list_index != -1:
                        self.parent_app.handle_grid_drop(source_list_index, self.slot_id)
                    else:
                        print(f"Error: Could not find tile with slot {source_slot_id}")
                event.acceptProposedAction()
                return 
            except Exception as e:
                print(f"Grid slot drop error: {e}")

        if event.mimeData().hasFormat("application/x-multiviewer-grid-tile"):
            try:
                data = event.mimeData().data("application/x-multiviewer-grid-tile").data().decode('utf-8').split('|')
                source_list_index = int(data[0])
                if self.parent_app:
                    self.parent_app.handle_grid_drop(source_list_index, self.slot_id)
                event.acceptProposedAction()
            except Exception as e:
                print(f"Grid tile drop error: {e}")
        
        elif event.mimeData().hasFormat("application/x-multiviewer-editor-index"):
            try:
                editor_index = int(event.mimeData().data("application/x-multiviewer-editor-index").data().decode('utf-8'))
                self.parent_app.handle_grid_drop(editor_index, self.slot_id, from_sidebar=True)
                event.acceptProposedAction()
            except Exception as e:
                print(f"Editor index drop error: {e}")
        
        elif event.mimeData().hasFormat("application/x-multiviewer-tile"):
            try:
                data = event.mimeData().text().split('|')
                source_list_index = int(data[0])
                is_sidebar_drag = event.mimeData().hasFormat("application/x-multiviewer-is-sidebar")
                self.parent_app.handle_grid_drop(source_list_index, self.slot_id, from_sidebar=is_sidebar_drag)
                event.acceptProposedAction()
            except ValueError: pass
        
        elif event.mimeData().hasFormat("application/x-multiviewer-new-url"):
            try:
                data = event.mimeData().data("application/x-multiviewer-new-url").data().decode('utf-8').split('|')
                url = data[0]
                title = data[1] if len(data) > 1 else "New Source"
                self.parent_app.create_tile_from_drop(url, title, self.slot_id)
                self.parent_app.trigger_apps_refresh()
                event.acceptProposedAction()
            except: pass

class TileWidget(QFrame):
    def __init__(self, index, data, parent_app):
        super().__init__()
        self.list_index = index 
        self.slot_id = data.get('slot', -1)
        self.span = data.get('span', 1) 
        self.data = data
        self.parent_app = parent_app
        self.setObjectName("TileWidget")
        
        self.embedded_hwnd = None
        self.native_app_width = 0   
        self.native_app_height = 0  
        self.is_dragging = False
        self.drag_start_pos = None
        self.has_loaded_once = False
        
        self.setAcceptDrops(True)
        
        self.highlight_timer = QTimer(self)
        self.highlight_timer.setSingleShot(True)
        self.highlight_timer.timeout.connect(self.clear_highlight)

        self.native_watch_timer = QTimer(self)
        self.native_watch_timer.setInterval(1200)
        self.native_watch_timer.timeout.connect(self._watch_for_native_window)
        self._native_watch_pattern = ""
        self._native_watch_process = ""
        
        # Recording state
        self.recording_timer = QTimer(self)
        self.recording_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.recording_timer.setInterval(33)  # ~30 fps
        self.recording_timer.timeout.connect(self._capture_frame)
        self.recording_frames = []
        self.recording_start_time = None
        self.recording_writer = None
        self.recording_filepath = ""
        self.recording_frame_count = 0
        self.recording_ffmpeg_proc = None
        self.recording_width = 0
        self.recording_height = 0
        self._web_retry_urls = []
        self._web_retry_attempted = set()
        self._auth_cache = {}
        
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0,0,0,0)
        self.layout.setSpacing(0)

        # --- Header ---
        self.header = QFrame()
        self.header.setObjectName("TileHeader")
        self.header.setFixedHeight(24)
        self.header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.header.customContextMenuRequested.connect(self.show_context_menu)
        
        self.header.mousePressEvent = self.handle_header_press
        self.header.mouseMoveEvent = self.handle_header_move
        self.header.mouseReleaseEvent = self.handle_header_release
        self.header.mouseDoubleClickEvent = self.handle_dbl_click

        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(4, 0, 4, 0)
        hl.setSpacing(2)
        
        self.lbl_name = ElidedLabel(data.get("label", ""))
        self.lbl_name.setObjectName("TileLabel")
        hl.addWidget(self.lbl_name, 1)

        self.btn_open_ext = QPushButton()
        self.btn_open_ext.setText("")
        self.btn_open_ext.setObjectName("BtnOpenExt")
        self.btn_open_ext.setFixedSize(22, 18)
        self.btn_open_ext.clicked.connect(self.open_live_url)
        self.btn_open_ext.setIcon(self._create_open_ext_icon())
        self.btn_open_ext.setIconSize(QSize(16, 12))
        self.btn_open_ext.setToolTip("Open in Browser")
        self.btn_open_ext.setStyleSheet("QPushButton { border: 1px solid #555; border-radius: 2px; background-color: #2a2a2a; padding: 2px; } QPushButton:hover { background-color: #3a3a3a; }")
        hl.addWidget(self.btn_open_ext)

        self.btn_reload = QPushButton()
        self.btn_reload.setText("")
        self.btn_reload.setObjectName("BtnReload")
        self.btn_reload.setFixedSize(22, 18)
        self.btn_reload.clicked.connect(self.handle_reload)
        self.btn_reload.setIcon(self._create_reload_icon())
        self.btn_reload.setIconSize(QSize(16, 12))
        self.btn_reload.setToolTip("Reload")
        self.btn_reload.setStyleSheet("QPushButton { border: 1px solid #555; border-radius: 2px; background-color: #2a2a2a; padding: 2px; } QPushButton:hover { background-color: #3a3a3a; }")
        hl.addWidget(self.btn_reload)

        # HD/SD toggle — alleen zichtbaar bij geconfigureerde RTSP tiles
        self.btn_rtsp_quality = QPushButton("HD")
        self.btn_rtsp_quality.setObjectName("BtnRtspQuality")
        self.btn_rtsp_quality.setFixedSize(26, 18)
        self.btn_rtsp_quality.setToolTip("Wissel Main/Sub stream")
        self.btn_rtsp_quality.setStyleSheet(
            "QPushButton { border: 1px solid #3a5a3a; border-radius: 2px; "
            "background-color: #1a3a1a; color: #00ff88; font-size: 9px; font-weight: bold; padding: 0px; }"
            "QPushButton:hover { background-color: #2a5a2a; }"
        )
        self.btn_rtsp_quality.clicked.connect(self._toggle_rtsp_quality)
        self.btn_rtsp_quality.hide()
        hl.addWidget(self.btn_rtsp_quality)

        # NDI output toggle — stuurt dit slot uit als NDI stream
        self.btn_ndi_out = QPushButton("📡")
        self.btn_ndi_out.setObjectName("BtnNdiOut")
        self.btn_ndi_out.setFixedSize(24, 18)
        self.btn_ndi_out.setToolTip("Start/Stop NDI output van dit slot")
        self.btn_ndi_out.setStyleSheet(
            "QPushButton { border: 1px solid #444; border-radius: 2px; "
            "background-color: #1a1a1a; color: #888; font-size: 11px; padding: 0px; }"
            "QPushButton:hover { background-color: #2a2a2a; color: #fff; }"
        )
        self.btn_ndi_out.clicked.connect(self._toggle_ndi_output)
        hl.addWidget(self.btn_ndi_out)

        self.btn_screenshot = QPushButton()
        self.btn_screenshot.setText("")
        self.btn_screenshot.setObjectName("BtnScreenshot")
        self.btn_screenshot.setFixedSize(22, 18)
        self.btn_screenshot.clicked.connect(self.take_screenshot)
        self.btn_screenshot.setToolTip("Take Screenshot")
        self.btn_screenshot.setIcon(self._create_screenshot_icon())
        self.btn_screenshot.setIconSize(QSize(16, 12))
        self.btn_screenshot.setStyleSheet("QPushButton { border: 1px solid #555; border-radius: 2px; background-color: #2a2a2a; padding: 2px; } QPushButton:hover { background-color: #3a3a3a; }")
        hl.addWidget(self.btn_screenshot)

        self.btn_record = QPushButton()
        self.btn_record.setText("")
        self.btn_record.setObjectName("BtnRecord")
        self.btn_record.setFixedSize(22, 18)
        self.btn_record.clicked.connect(self.toggle_recording)
        self.btn_record.setToolTip("Start Recording")
        self.btn_record.setIcon(self._create_record_icon())
        self.btn_record.setIconSize(QSize(16, 12))
        self.btn_record.setStyleSheet("QPushButton { border: 1px solid #555; border-radius: 2px; background-color: #2a2a2a; padding: 2px; } QPushButton:hover { background-color: #3a3a3a; }")
        self.is_recording = False
        hl.addWidget(self.btn_record)

        self.btn_close = QPushButton("×")
        self.btn_close.setObjectName("BtnCloseTile")
        self.btn_close.setFixedSize(22, 18)
        self.btn_close.clicked.connect(self.handle_unassign)
        hl.addWidget(self.btn_close)

        # --- Stack (Web vs Native) ---
        self.stack = QStackedWidget()
        
        # Page 0: Web
        self.webview = DropWebEngineView(self)
        self.webview.setStyleSheet("background-color: #1a1a1a;")
        self.page = CustomWebPage(self.webview.parent())
        self.page.setBackgroundColor(QColor("#1a1a1a"))
        self.webview.setPage(self.page)
        self.page.profile().setHttpUserAgent(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        
        # Stel de Accept-Language header in op Engels (voorkomt automatische vertaling)
        self.page.profile().setHttpAcceptLanguage("en-US,en;q=0.9")
        
        settings = self.webview.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.AutoLoadImages, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.AllowRunningInsecureContent, True)
        self.webview.loadFinished.connect(self._on_webview_load_finished)
        self.page.authenticationRequired.connect(self._on_authentication_required)
        
        # Page 1: Native (in scroll area for scrollbars)
        self.native_container = QWidget()
        self.native_container.setStyleSheet("background-color: #000;")
        self.native_container.setMouseTracking(True)
        
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidget(self.native_container)
        self.scroll_area.setStyleSheet("QScrollArea { background-color: #000; border: 1px solid #333; }")
        self.scroll_area.setWidgetResizable(False)
        
        self.stack.addWidget(self.webview)
        self.stack.addWidget(self.scroll_area)
        
        self.layout.addWidget(self.header)
        self.layout.addWidget(self.stack, 1)

        self.default_tile_stylesheet = "QFrame#TileWidget { border: 1px solid #333; background-color: #222; border-radius: 4px; }"
        self.setStyleSheet(self.default_tile_stylesheet)

        # Native app detach/attach state
        self.native_detached = False
        
        # Create resize handles in all 4 corners and 4 edges
        self.handles = {
            'tl': ResizeHandle('tl', self, parent_app),
            'tr': ResizeHandle('tr', self, parent_app),
            'bl': ResizeHandle('bl', self, parent_app),
            'br': ResizeHandle('br', self, parent_app),
            'top': ResizeHandle('top', self, parent_app),
            'bottom': ResizeHandle('bottom', self, parent_app),
            'left': ResizeHandle('left', self, parent_app),
            'right': ResizeHandle('right', self, parent_app)
        }
        for h in self.handles.values():
            h.raise_()
        
        # Position handles in corners
        self.position_resize_handles()
        
        # Load content when tile is first created
        self.load_content()

    def _normalize_web_url(self, raw_url: str) -> str:
        """Normalize user-entered web URL and prefer http for LAN/IP targets."""
        url = (raw_url or "").strip()
        if not url:
            return ""

        if url.startswith("native://"):
            return url

        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
            return url

        host_port = url.split('/', 1)[0]
        host = host_port.split(':', 1)[0].strip().lower()
        is_ipv4 = bool(re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", host))
        is_local = host in {"localhost", "127.0.0.1", "::1"}

        default_scheme = "http" if (is_ipv4 or is_local) else "https"
        return f"{default_scheme}://{url}"

    def _build_retry_urls(self, normalized_url: str, original_input: str) -> list[str]:
        """Build a short retry list for fragile/legacy endpoints."""
        retries = []

        if normalized_url.startswith("https://"):
            retries.append("http://" + normalized_url[len("https://"):])

        candidate = normalized_url
        if re.match(r"^https?://[^/]+$", candidate):
            retries.append(candidate + "/")

        # If user typed explicit input, try it as entered too (after basic normalize)
        if original_input:
            retries.append(self._normalize_web_url(original_input))

        seen = {normalized_url}
        unique = []
        for item in retries:
            if item and item not in seen:
                seen.add(item)
                unique.append(item)
        return unique

    def _load_url_with_retries(self, raw_url: str):
        normalized = self._normalize_web_url(raw_url)
        self._web_retry_attempted = set()
        self._web_retry_urls = self._build_retry_urls(normalized, raw_url)
        self.webview.load(QUrl.fromUserInput(normalized))

    def _on_authentication_required(self, request_url, authenticator):
        """Handle HTTP Basic/Digest auth challenges for protected device pages."""
        host_key = f"{request_url.scheme()}://{request_url.host()}:{request_url.port() if request_url.port() > 0 else ''}"

        cached = self._auth_cache.get(host_key)
        if cached and cached.get('user'):
            authenticator.setUser(cached.get('user', ''))
            authenticator.setPassword(cached.get('password', ''))
            return

        current = QUrl.fromUserInput((self.data.get('live_url', '') or self.data.get('url', '') or '').strip())
        url_user = current.userName() if current.isValid() else ""
        url_pass = current.password() if current.isValid() else ""
        data_user = (self.data.get('auth_user', '') or '').strip()
        data_pass = self.data.get('auth_pass', '') or ""

        default_user = data_user or url_user
        default_pass = data_pass or url_pass

        if not default_user:
            user, ok = QInputDialog.getText(
                self,
                "Login Required",
                f"Gebruikersnaam voor {request_url.host()}:{request_url.port() if request_url.port() > 0 else 80}",
                QLineEdit.EchoMode.Normal,
                ""
            )
            if not ok or not user.strip():
                return
            default_user = user.strip()

        if not default_pass:
            password, ok = QInputDialog.getText(
                self,
                "Login Required",
                f"Wachtwoord voor {default_user}@{request_url.host()}",
                QLineEdit.EchoMode.Password,
                ""
            )
            if not ok:
                return
            default_pass = password

        authenticator.setUser(default_user)
        authenticator.setPassword(default_pass)
        self._auth_cache[host_key] = {'user': default_user, 'password': default_pass}
        self.data['auth_user'] = default_user
        self.data['auth_pass'] = default_pass

    def _on_webview_load_finished(self, ok: bool):
        if ok:
            self._web_retry_attempted = set()
            self._web_retry_urls = []
            return

        attempted_url = self.webview.url().toString()
        if not attempted_url:
            return

        self._web_retry_attempted.add(attempted_url)
        while self._web_retry_urls:
            retry_url = self._web_retry_urls.pop(0)
            if retry_url in self._web_retry_attempted:
                continue
            self._web_retry_attempted.add(retry_url)
            self.webview.load(QUrl.fromUserInput(retry_url))
            return

        self.webview.setHtml(
            '<html><body style="background:#1a1a1a;color:#ddd;font-family:Arial;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;">'
            '<div style="max-width:700px;text-align:center;line-height:1.5">'
            '<h2 style="margin:0 0 10px 0;color:#ffb347;">Load failed</h2>'
            f'<p style="margin:0 0 8px 0;word-break:break-all;">{attempted_url}</p>'
            '<p style="margin:0;color:#9aa;">Tip: test exact met http://IP:PORT/ en druk Enter in Sources.</p>'
            '</div></body></html>',
            QUrl()
        )

    def handle_header_press(self, event):
        """Handle header mouse press - start drag and highlight source"""
        if event.button() == Qt.MouseButton.LeftButton:
            # Check if press is on the header (not on buttons)
            if self.header.rect().contains(event.pos()):
                # Don't drag if clicking on buttons (approximate check)
                x = event.pos().x()
                if x < 30 or x > self.header.width() - 50:  # Leave space for buttons
                    return

                self.is_dragging = True
                self.drag_start_pos = event.pos()

                # Clear all previous highlights first
                if self.parent_app:
                    # Clear all tiles
                    for tile in self.parent_app.tile_instances:
                        if tile:
                            if hasattr(tile, '_restore_tile_style'):
                                tile._restore_tile_style()
                            else:
                                tile.setStyleSheet("")
                            if hasattr(tile, 'highlight_timer'):
                                tile.highlight_timer.stop()
                    
                    # Clear all editors
                    for editor in self.parent_app.editor_widgets:
                        editor.setStyleSheet("""
                            QFrame#TileEditor { background-color: #1a1a1a; border: 1px solid #333; border-radius: 4px; margin: 4px 0px; }
                        """)
                    
                    # Highlight this tile
                    self.show_highlight()
                    
                    # Find and highlight corresponding editor in sidebar by list_index
                    if self.list_index < len(self.parent_app.editor_widgets):
                        matching_editor = self.parent_app.editor_widgets[self.list_index]
                        matching_editor.setStyleSheet("""
                            QFrame#TileEditor { background-color: #1a1a1a; border: 2px solid #00d5ff; border-radius: 4px; margin: 4px 0px; }
                        """)
                        # Also restart the editor timer to keep them synchronized
                        if hasattr(matching_editor, 'highlight_timer'):
                            matching_editor.highlight_timer.start(10000)
                    
                    # Start auto-fade timer (10 seconds)
                    if hasattr(self, 'highlight_timer'):
                        self.highlight_timer.start(10000)

    def handle_header_move(self, event):
        """Handle header mouse move - start drag if moved enough"""
        if not hasattr(self, 'is_dragging'):
            self.is_dragging = False
        
        if self.is_dragging and event.buttons() == Qt.MouseButton.LeftButton:
            if not hasattr(self, 'drag_start_pos') or self.drag_start_pos is None:
                return
            
            # Check if we've moved enough to start a drag
            if (event.pos() - self.drag_start_pos).manhattanLength() < 10:
                return
            
            # Start drag operation
            drag = QDrag(self)
            mime_data = QMimeData()
            
            # Use the tile's slot_id and list_index for grid-to-grid drag
            # Include both span (for backward compat) and span_rows/span_cols
            span_rows = self.data.get('span_rows', self.span)
            span_cols = self.data.get('span_cols', self.span)
            drag_data = f"{self.list_index}|{self.span}|{span_rows}|{span_cols}"
            mime_data.setText(drag_data)
            mime_data.setData("application/x-multiviewer-grid-tile", drag_data.encode('utf-8'))
            
            # Add slot ID for robust identification
            slot_data = f"{self.slot_id}|{self.span}|{span_rows}|{span_cols}"
            mime_data.setData("application/x-multiviewer-grid-slot-id", slot_data.encode('utf-8'))

            drag.setMimeData(mime_data)
            
            # Execute drag
            self.is_dragging = False
            drag.exec(Qt.DropAction.MoveAction)

    def handle_header_release(self, event):
        """Handle header mouse release - reset drag state"""
        if event.button() == Qt.MouseButton.LeftButton:
            # Reset dragging flag to prevent stuck state
            self.is_dragging = False
            self.drag_start_pos = None

    def handle_dbl_click(self, event):
        """Toggle maximize on double click"""
        if self.parent_app:
            self.parent_app.toggle_maximize_tile(self.list_index)

    def start_drag(self):
        # Legacy method kept just in case, but logic is now in handle_header_move
        pass

    def update_visuals(self):
        """Update tile visuals when data changes"""
        # Update Header Label
        if hasattr(self, 'lbl_name'):
            self.lbl_name.setText(self.data.get("label", ""))
        
        # Update WebView Zoom
        if hasattr(self, 'webview') and self.webview:
            self.webview.setZoomFactor(self.data.get("zoom", 1.0))

        # Reset detach button for non-native URLs
        url_str = (self.data.get("url", "") or "").strip()
        if not url_str.startswith("native://"):
            self.native_detached = False
            self.update_detach_button(False)

    def update_detach_button(self, detached: bool):
        """Update the header arrow button to reflect native attach/detach state."""
        if detached:
            self.btn_open_ext.setText("")
            self.btn_open_ext.setIcon(self._create_open_ext_icon_detached())
            self.btn_open_ext.setStyleSheet(
                "QPushButton { border: 1px solid #5fff8f; border-radius: 2px; background-color: #1a4a2a; padding: 2px; } "
                "QPushButton:hover { background-color: #235d37; }"
            )
        else:
            self.btn_open_ext.setText("")
            self.btn_open_ext.setIcon(self._create_open_ext_icon())
            self.btn_open_ext.setStyleSheet(
                "QPushButton { border: 1px solid #555; border-radius: 2px; background-color: #2a2a2a; padding: 2px; } "
                "QPushButton:hover { background-color: #3a3a3a; }"
            )
        
        # Also update the sidebar button if it exists
        if hasattr(self, 'parent_app') and self.parent_app:
            if hasattr(self.parent_app, 'editor_widgets') and self.list_index < len(self.parent_app.editor_widgets):
                editor = self.parent_app.editor_widgets[self.list_index]
                if editor and hasattr(editor, 'update_detach_button'):
                    editor.update_detach_button(detached)


    def load_content(self):
        """Load the URL/content into this tile - handles both browser URLs and native apps"""
        if not self.isVisible():
            return
        
        # Skip if we already have an embedded window
        if self.embedded_hwnd:
            try:
                import win32gui
                if win32gui.IsWindow(self.embedded_hwnd):
                    return
            except (ImportError, Exception):
                pass
        
        # Prefer live_url when available (matches webserver behavior)
        base_url = (self.data.get('url', '') or '').strip()
        live_url = (self.data.get('live_url', '') or '').strip()
        url = live_url if live_url else base_url
        label = self.data.get('label', '')
        
        # ----- SCENARIO A: Native App (native://) -----
        if url.startswith("native://"):
            if self.native_detached:
                self.show_detached_state()
                return
            self.update_detach_button(False)
            # Show the scroll area for native app embedding
            if hasattr(self, 'stack'):
                self.stack.setCurrentIndex(1)  # Page 1: Scroll area with native container
            if hasattr(self, 'scroll_area'):
                self.scroll_area.show()
            
            hwnd_str = url.replace("native://", "").strip()
            
            # Try to parse as HWND
            try:
                hwnd = int(hwnd_str)
                try:
                    import win32gui
                    if win32gui.IsWindow(hwnd):
                        self._stop_native_watch()
                        self.embed_window(hwnd)
                        return
                except (ImportError, Exception):
                    pass
            except ValueError:
                pass
            
            # HWND is dead or invalid - show searching
            print(f"Native app HWND {hwnd_str} not found for '{label}'")
            self.show_searching_state()
            self._start_native_watch(label, self.data.get('native_process', ''))
        
        # ----- SCENARIO B: Browser URL (http://, https://, rtsp://, etc) -----
        elif url:
            self._stop_native_watch()

            # RTSP stream: transparant omzetten via StreamManager → lokale MJPEG proxy
            if url.lower().startswith("rtsp://"):
                stream_mgr = getattr(self.parent_app, "stream_manager", None)
                if stream_mgr:
                    url = stream_mgr.get_proxy_url(url)
                    # Toon HD/SD knop alleen voor geconfigureerde RTSP (heeft @)
                    if hasattr(self, 'btn_rtsp_quality'):
                        orig = (self.data.get('url', '') or '').lower()
                        if orig.startswith("rtsp://") and "@" in orig:
                            self._update_rtsp_quality_btn()
                            self.btn_rtsp_quality.show()
                        else:
                            self.btn_rtsp_quality.hide()

            # NDI stream: via NdiManager → lokale MJPEG proxy
            elif url.lower().startswith("ndi://"):
                source_name = url[6:]  # strip "ndi://"
                if not source_name:
                    # NDI Monitor placeholder
                    if hasattr(self, 'stack'):
                        self.stack.setCurrentIndex(0)
                    if hasattr(self, 'webview'):
                        self.webview.setHtml(
                            "<html><body style='background:#111; color:#aaa; font-family:sans-serif;"
                            "display:flex; align-items:center; justify-content:center; height:100vh; margin:0;'>"
                            "<div style='text-align:center;'>"
                            "<div style='font-size:40px; margin-bottom:12px;'>&#128225;</div>"
                            "<div style='font-size:13px; font-weight:bold;'>NDI Monitor</div>"
                            "<div style='font-size:11px; margin-top:8px; color:#555;'>"
                            "Right-click to select stream</div>"
                            "</div></body></html>", __import__('PySide6.QtCore', fromlist=['QUrl']).QUrl()
                        )
                    return
                ndi_mgr = getattr(self.parent_app, "ndi_manager", None)
                if ndi_mgr:
                    url = ndi_mgr.get_proxy_url(source_name) or url

            # Plugin: start plugin async en laad de resulterende URL
            elif url.lower().startswith("plugin://"):
                plugin_id = url[9:]  # strip "plugin://"
                self._start_plugin_for_tile(plugin_id)
                return

            # Show webview
            if hasattr(self, 'stack'):
                self.stack.setCurrentIndex(0)  # Page 0: WebView
            if hasattr(self, 'scroll_area'):
                self.scroll_area.hide()
            if hasattr(self, 'webview'):
                self.webview.show()

            url = self._normalize_web_url(url)
            
            try:
                zoom = self.data.get('zoom', 1.0)
                if hasattr(self, 'webview'):
                    self.webview.setZoomFactor(float(zoom))
                    self._load_url_with_retries(url)
            except Exception as e:
                print(f"Error loading URL {url}: {e}")
        
        else:
            self._stop_native_watch()
            # No URL - show empty state
            self.show_empty_state()
    
    def show_searching_state(self):
        """Show HTML for searching state"""
        if hasattr(self, 'stack'):
            self.stack.setCurrentIndex(0)
        if hasattr(self, 'webview'):
            self.webview.setHtml(
                '<html><body style="background: #1a1a1a; color: #ccc; font-family: Arial; '
                'display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0;">'
                '<div style="text-align: center;"><h2>Searching...</h2><p>Looking for application window</p></div>'
                '</body></html>',
                QUrl()
            )

    def _start_native_watch(self, pattern: str, process_name: str = ""):
        pattern = (pattern or "").strip()
        self._native_watch_pattern = pattern
        self._native_watch_process = (process_name or "").strip()
        if not self._native_watch_pattern and not self._native_watch_process:
            return
        if not self.native_watch_timer.isActive():
            self.native_watch_timer.start()

    def _stop_native_watch(self):
        if self.native_watch_timer.isActive():
            self.native_watch_timer.stop()

    def _watch_for_native_window(self):
        url = (self.data.get('url', '') or '').strip()
        if not url.startswith("native://") or self.native_detached:
            self._stop_native_watch()
            return

        if self.embedded_hwnd:
            try:
                import win32gui
                if win32gui.IsWindow(self.embedded_hwnd):
                    self._stop_native_watch()
                    return
            except Exception:
                try:
                    if ctypes.windll.user32.IsWindow(self.embedded_hwnd):
                        self._stop_native_watch()
                        return
                except Exception:
                    pass

        pattern = (self._native_watch_pattern or self.data.get('label', '') or '').strip()
        process_name = (self._native_watch_process or self.data.get('native_process', '') or '').strip()
        if not pattern and not process_name:
            return

        hwnd = self._find_window_by_title(pattern) if pattern else None
        if not hwnd and process_name:
            hwnd = self._find_window_by_process_name(process_name)
        if hwnd:
            self.data['url'] = f"native://{hwnd}"
            if not self.data.get('native_process') and process_name:
                self.data['native_process'] = process_name
            self.embed_window(hwnd)
            self._stop_native_watch()

    def _find_window_by_title(self, pattern: str):
        pattern = (pattern or "").strip()
        if not pattern:
            return None

        try:
            user32 = ctypes.windll.user32
            user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
            user32.GetWindowTextLengthW.restype = wintypes.INT
            user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, wintypes.INT]
            user32.GetWindowTextW.restype = wintypes.INT
            user32.IsWindowVisible.argtypes = [wintypes.HWND]
            user32.IsWindowVisible.restype = wintypes.BOOL

            found_hwnd = [None]

            def enum_callback(hwnd, lParam):
                try:
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length == 0:
                        return True

                    if not user32.IsWindowVisible(hwnd):
                        return True

                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    window_title = buf.value

                    if pattern.lower() in window_title.lower():
                        found_hwnd[0] = hwnd
                        return False
                except Exception:
                    return True

                return True

            enum_func = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            cb = enum_func(enum_callback)
            user32.EnumWindows(cb, 0)

            return found_hwnd[0]
        except Exception:
            return None

    def _find_window_by_process_name(self, process_name: str):
        process_name = (process_name or "").strip().lower()
        if not process_name:
            return None

        try:
            user32 = ctypes.windll.user32
            user32.IsWindowVisible.argtypes = [wintypes.HWND]
            user32.IsWindowVisible.restype = wintypes.BOOL

            found_hwnd = [None]

            def enum_callback(hwnd, lParam):
                try:
                    if not user32.IsWindowVisible(hwnd):
                        return True

                    name = self._get_process_name_by_hwnd(hwnd)
                    if name and name.lower() == process_name:
                        found_hwnd[0] = hwnd
                        return False
                except Exception:
                    return True

                return True

            enum_func = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            cb = enum_func(enum_callback)
            user32.EnumWindows(cb, 0)

            return found_hwnd[0]
        except Exception:
            return None

    def _get_process_name_by_hwnd(self, hwnd: int) -> str:
        try:
            pid = wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if not pid.value:
                return ""

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value
            )
            if not handle:
                return ""

            MAX_PATH = 260
            buffer = ctypes.create_unicode_buffer(MAX_PATH)
            length = ctypes.windll.psapi.GetModuleFileNameExW(
                handle, None, buffer, MAX_PATH
            )
            ctypes.windll.kernel32.CloseHandle(handle)

            if length:
                return os.path.basename(buffer.value)
            return ""
        except Exception:
            return ""
    
    def show_empty_state(self):
        """Show HTML for empty state"""
        if hasattr(self, 'stack'):
            self.stack.setCurrentIndex(0)
        if hasattr(self, 'webview'):
            self.webview.setHtml(
                '<html><body style="background: #1a1a1a; color: #666; font-family: Arial; '
                'display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0;">'
                '<div style="text-align: center;"><h2>NO URL</h2><p>Add a URL in Sources</p></div>'
                '</body></html>',
                QUrl()
            )

    def show_detached_state(self):
        """Show placeholder when native app is detached back to Windows."""
        self._stop_native_watch()
        if hasattr(self, 'stack'):
            self.stack.setCurrentIndex(0)
        if hasattr(self, 'webview'):
            self.webview.setHtml(
                '<html><body style="background: #1a1a1a; color: #ccc; font-family: Arial; '
                'display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0;">'
                '<div style="text-align: center;"><h2>Detached</h2><p>App returned to Windows</p></div>'
                '</body></html>',
                QUrl()
            )
    
    def embed_window(self, hwnd):
        """Embed native window into the tile with smart sizing"""
        try:
            if not hwnd:
                print(f"[TILE EMBED] No hwnd provided")
                return
            
            print(f"[TILE EMBED] Starting embed for hwnd={hwnd}")
            
            user32 = ctypes.windll.user32
            
            # Get SLOT size (tile widget dimensions) FIRST
            tile_width = self.width()
            tile_height = self.height()
            print(f"[TILE EMBED] Tile slot size: {tile_width}x{tile_height}")
            
            # Header takes up 24 pixels, native_container gets the rest
            header_height = 24
            available_width = tile_width
            available_height = max(tile_height - header_height, 100)  # Minimum 100px height
            print(f"[TILE EMBED] Available space for app: {available_width}x{available_height}")

            if hasattr(self, 'scroll_area') and self.scroll_area:
                viewport = self.scroll_area.viewport()
                if viewport:
                    viewport_width = viewport.width()
                    viewport_height = viewport.height()
                    if viewport_width > 0 and viewport_height > 0:
                        available_width = viewport_width
                        available_height = viewport_height
            
            # Get parent widget handle
            parent_hwnd = int(self.native_container.winId())
            print(f"[TILE EMBED] parent_hwnd={parent_hwnd}")
            
            # Embed the window (dit verwijdert borders en maakt het een child window)
            print(f"[TILE EMBED] Calling embed_external_window...")
            success = embed_external_window(parent_hwnd, hwnd)
            print(f"[TILE EMBED] embed_external_window returned: {success}")
            
            if success:
                self._stop_native_watch()
                # AFTER embedding, try to get native app's CLIENT AREA size
                # Dit kan nu beter werken omdat window is embedded
                client_rect = ctypes.wintypes.RECT()
                is_valid = user32.GetClientRect(hwnd, ctypes.byref(client_rect))
                print(f"[TILE EMBED] GetClientRect result={is_valid}")
                
                client_width = client_rect.right - client_rect.left
                client_height = client_rect.bottom - client_rect.top
                print(f"[TILE EMBED] Native client area: {client_width}x{client_height}")
                
                # Store the hwnd and NATIVE size for later reference
                self.embedded_hwnd = hwnd
                if not self.data.get('native_process'):
                    process_name = self._get_process_name_by_hwnd(hwnd)
                    if process_name:
                        self.data['native_process'] = process_name
                self.data['url'] = f"native://{hwnd}"
                # If GetClientRect returns 0 (window not ready), use available size
                self.native_app_width = client_width if client_width > 0 else available_width
                self.native_app_height = client_height if client_height > 0 else available_height
                print(f"[TILE EMBED] Stored native app size: {self.native_app_width}x{self.native_app_height}")
                
                # Smart sizing: use native size or slot size, whichever is LARGER
                # Als slot groter is: scale app naar slot
                # Als slot kleiner is: keep app op native size, show scrollbars
                
                display_width = max(self.native_app_width, available_width)
                display_height = max(self.native_app_height, available_height)
                
                print(f"[TILE EMBED] Smart size: display={display_width}x{display_height} (native={self.native_app_width}x{self.native_app_height}, available={available_width}x{available_height})")
                
                if hasattr(self, 'scroll_area') and self.scroll_area:
                    if display_width <= available_width and display_height <= available_height:
                        display_width = available_width
                        display_height = available_height
                        self.scroll_area.setWidgetResizable(True)
                        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                        self.scroll_area.horizontalScrollBar().setValue(0)
                        self.scroll_area.verticalScrollBar().setValue(0)
                    else:
                        self.scroll_area.setWidgetResizable(False)
                        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

                # Set container to display size
                self.native_container.setFixedSize(display_width, display_height)
                
                # Resize embedded window to display size
                user32.SetWindowPos(
                    hwnd,
                    0,  # No Z-order change
                    0, 0,  # Position at 0,0
                    display_width, display_height,
                    SWP_NOZORDER | SWP_FRAMECHANGED
                )
                
                self.native_container.show()
                
                # Show scroll area with native container
                self.scroll_area.show()
                self.stack.setCurrentIndex(1)  # Show scroll area
                self.update_detach_button(False)
            else:
                # Failed to embed - show error
                self.release_window()
                self.scroll_area.hide()
                self.stack.setCurrentIndex(0)
                self.webview.show()
                self.show_empty_state()
        except Exception as e:
            print(f"Embed window error: {e}")
            import traceback
            traceback.print_exc()
            self.release_window()
    
    def release_window(self):
        """Release embedded window"""
        try:
            if self.embedded_hwnd:
                release_external_window(self.embedded_hwnd)
                self.embedded_hwnd = None
        except Exception as e:
            print(f"Release window error: {e}")

    def on_embed_success(self, hwnd=None):
        if hwnd:
            self.data['url'] = f"native://{hwnd}"
            self.embed_window(hwnd)
        else:
            self._stop_native_watch()

    def on_embed_failed(self, reason=""):
        self.show_searching_state()
        pattern = (self.data.get('label', '') or '').strip()
        process_name = (self.data.get('native_process', '') or '').strip()
        if pattern or process_name:
            self._start_native_watch(pattern, process_name)

    def showEvent(self, event):
        """Load content when tile becomes visible - but skip if app is minimized"""
        super().showEvent(event)
        print(f"[TileWidget] showEvent triggered for slot {self.slot_id}, label={self.data.get('label', '')}, url={self.data.get('url', '')}")

        # Refresh button styling to ensure no duplicate icons
        self._refresh_header_buttons()
        
        # Avoid reloading content when the widget is shown due to layout moves
        if self.has_loaded_once:
            return
        
        # Don't load content if the parent app window is minimized
        if hasattr(self, 'parent_app') and self.parent_app and hasattr(self.parent_app, 'is_minimized'):
            if self.parent_app.is_minimized:
                print(f"[TileWidget] Skipping load_content - app is minimized")
                return
        
        self.load_content()
        self.has_loaded_once = True
    
    def _refresh_header_buttons(self):
        """Ensure header buttons have correct icons and no text"""
        if hasattr(self, 'btn_open_ext'):
            self.update_detach_button(getattr(self, 'native_detached', False))
        if hasattr(self, 'btn_reload'):
            self.btn_reload.setText("")
            self.btn_reload.setIcon(self._create_reload_icon())
        if hasattr(self, 'btn_screenshot'):
            self.btn_screenshot.setText("")
            self.btn_screenshot.setIcon(self._create_screenshot_icon())
        if hasattr(self, 'btn_record'):
            self.btn_record.setText("")
            self.btn_record.setIcon(self._create_record_icon())

    def resizeEvent(self, event):
        """Handle tile resize - also resize embedded window with smart sizing"""
        super().resizeEvent(event)
        
        # Position resize handles in corners
        self.position_resize_handles()
        self.refresh_native_layout()

    def refresh_native_layout(self):
        if not (hasattr(self, 'embedded_hwnd') and self.embedded_hwnd):
            return

        try:
            tile_width = self.width()
            tile_height = self.height()
            
            header_height = 24
            available_width = tile_width
            available_height = max(tile_height - header_height, 100)

            if hasattr(self, 'scroll_area') and self.scroll_area:
                viewport = self.scroll_area.viewport()
                if viewport:
                    viewport_width = viewport.width()
                    viewport_height = viewport.height()
                    if viewport_width > 0 and viewport_height > 0:
                        available_width = viewport_width
                        available_height = viewport_height
            
            if hasattr(self, 'native_app_width') and hasattr(self, 'native_app_height'):
                display_width = max(self.native_app_width, available_width)
                display_height = max(self.native_app_height, available_height)
            else:
                display_width = available_width
                display_height = available_height
            
            print(f"[TILE RESIZE] New tile size: {tile_width}x{tile_height}, display: {display_width}x{display_height}")
            
            if hasattr(self, 'scroll_area') and self.scroll_area:
                if display_width <= available_width and display_height <= available_height:
                    display_width = available_width
                    display_height = available_height
                    self.scroll_area.setWidgetResizable(True)
                    self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                    self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                    self.scroll_area.horizontalScrollBar().setValue(0)
                    self.scroll_area.verticalScrollBar().setValue(0)
                else:
                    self.scroll_area.setWidgetResizable(False)
                    self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                    self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

            self.native_container.setFixedSize(display_width, display_height)
            
            user32 = ctypes.windll.user32
            user32.SetWindowPos(
                self.embedded_hwnd, 0, 0, 0, display_width, display_height,
                SWP_NOZORDER | SWP_FRAMECHANGED
            )
        except Exception as e:
            print(f"[TILE RESIZE] Error resizing embedded window: {e}")
    
    def position_resize_handles(self):
        """Position resize handles in the 4 corners and 4 edges of the tile"""
        if not hasattr(self, 'handles'):
            return
        
        w, h = self.width(), self.height()
        corner = self.handles['tl']
        s = min(corner.width(), corner.height())  # Corner handle size
        
        # Position corner handles
        self.handles['tl'].move(0, 0)
        self.handles['tr'].move(w - s, 0)
        self.handles['bl'].move(0, h - s)
        self.handles['br'].move(w - s, h - s)
        
        # Position edge handles (centered on each edge)
        # Top edge - centered horizontally
        top_handle = self.handles['top']
        top_handle.setFixedWidth(w - 2*s)  # Span between corners
        top_handle.move(s, 0)
        
        # Bottom edge - centered horizontally
        bottom_handle = self.handles['bottom']
        bottom_handle.setFixedWidth(w - 2*s)
        bottom_handle.move(s, h - bottom_handle.height())
        
        # Left edge - centered vertically
        left_handle = self.handles['left']
        left_handle.setFixedHeight(h - 2*s)  # Span between corners
        left_handle.move(0, s)
        
        # Right edge - centered vertically
        right_handle = self.handles['right']
        right_handle.setFixedHeight(h - 2*s)
        right_handle.move(w - right_handle.width(), s)
        
        # Zorg dat ze altijd bovenop everything blijven
        for h in self.handles.values():
            h.raise_()

    def handle_unassign(self):
        self.parent_app.unassign_tile(self.list_index)

    def _toggle_ndi_output(self):
        """Start of stop NDI output van dit tile-slot."""
        ndi_mgr = getattr(self.parent_app, "ndi_manager", None)
        if not ndi_mgr:
            return
        label = self.data.get("label", f"Tile {self.slot_id}")
        name  = f"MULTIVIEWER: {label}"
        # Widget om te capturen: het tile zelf (of de webview voor web-tiles)
        widget = self
        active = ndi_mgr.toggle_sender(name, widget)
        if active:
            self.btn_ndi_out.setStyleSheet(
                "QPushButton { border:1px solid #9b59b6; border-radius:2px; "
                "background:#2a0a3a; color:#c880ff; font-size:11px; font-weight:bold; padding:0px; }"
                "QPushButton:hover { background:#3a1a4a; }"
            )
            self.btn_ndi_out.setToolTip(f"NDI actief: '{name}' — klik om te stoppen")
            if self.parent_app:
                self.parent_app.update_status(f"NDI output: '{name}'")
        else:
            self.btn_ndi_out.setStyleSheet(
                "QPushButton { border:1px solid #444; border-radius:2px; "
                "background:#1a1a1a; color:#888; font-size:11px; padding:0px; }"
                "QPushButton:hover { background:#2a2a2a; color:#fff; }"
            )
            self.btn_ndi_out.setToolTip("Start/Stop NDI output van dit slot")
            if self.parent_app:
                self.parent_app.update_status("NDI output gestopt")

    # ------------------------------------------------------------------
    # RTSP kwaliteitswissel (Main ↔ Sub stream)
    # ------------------------------------------------------------------

    def _switch_rtsp_quality(self, url: str):
        """
        Geeft de alternate quality RTSP URL terug (main ↔ sub).
        Ondersteunt Dahua, Hikvision, Panasonic en generieke varianten.
        """
        import re
        # Dahua: subtype=0 ↔ subtype=1
        if "subtype=0" in url:
            return url.replace("subtype=0", "subtype=1")
        if "subtype=1" in url:
            return url.replace("subtype=1", "subtype=0")
        # Hikvision: Channels/101 ↔ Channels/102
        if re.search(r"/Channels/\d01\b", url):
            return re.sub(r"(/Channels/)(\d)01\b", lambda m: f"{m.group(1)}{m.group(2)}02", url)
        if re.search(r"/Channels/\d02\b", url):
            return re.sub(r"(/Channels/)(\d)02\b", lambda m: f"{m.group(1)}{m.group(2)}01", url)
        # Panasonic: stream_1 ↔ stream_2
        if "stream_1" in url:
            return url.replace("stream_1", "stream_2")
        if "stream_2" in url:
            return url.replace("stream_2", "stream_1")
        return url  # onbekend formaat → ongewijzigd

    def _is_rtsp_main(self, url: str) -> bool:
        """True als de URL de main/HD stream is."""
        import re
        if "subtype=0" in url:
            return True
        if "subtype=1" in url:
            return False
        if re.search(r"/Channels/\d01\b", url):
            return True
        if re.search(r"/Channels/\d02\b", url):
            return False
        if "stream_1" in url:
            return True
        if "stream_2" in url:
            return False
        return True  # aanname: main

    def _update_rtsp_quality_btn(self):
        url = (self.data.get('url', '') or '').lower()
        is_main = self._is_rtsp_main(url)
        if is_main:
            self.btn_rtsp_quality.setText("HD")
            self.btn_rtsp_quality.setStyleSheet(
                "QPushButton { border:1px solid #3a5a3a; border-radius:2px; "
                "background:#1a3a1a; color:#00ff88; font-size:9px; font-weight:bold; padding:0px; }"
                "QPushButton:hover { background:#2a5a2a; }"
            )
            self.btn_rtsp_quality.setToolTip("Actief: Main stream (HD) — klik voor Sub stream (SD)")
        else:
            self.btn_rtsp_quality.setText("SD")
            self.btn_rtsp_quality.setStyleSheet(
                "QPushButton { border:1px solid #5a4a1a; border-radius:2px; "
                "background:#3a2a0a; color:#ffaa00; font-size:9px; font-weight:bold; padding:0px; }"
                "QPushButton:hover { background:#5a4a1a; }"
            )
            self.btn_rtsp_quality.setToolTip("Actief: Sub stream (SD) — klik voor Main stream (HD)")

    def _toggle_rtsp_quality(self):
        """Wissel de RTSP tile tussen main en sub stream."""
        old_url = (self.data.get('url', '') or '').strip()
        if not old_url.lower().startswith("rtsp://"):
            return
        new_url = self._switch_rtsp_quality(old_url)
        if new_url == old_url:
            if hasattr(self, 'parent_app') and self.parent_app:
                self.parent_app.update_status("RTSP toggle: stream path unknown")
            return

        # Visuele feedback tijdens wisselen
        if hasattr(self, 'btn_rtsp_quality'):
            self.btn_rtsp_quality.setText("...")
            self.btn_rtsp_quality.setEnabled(False)

        is_hd = "subtype=0" in new_url or "/101" in new_url or "stream_1" in new_url
        quality_label = "Main stream (HD)" if is_hd else "Sub stream (SD)"

        self.data['url'] = new_url
        stream_mgr = getattr(self.parent_app, "stream_manager", None)

        # Maak proxy voor nieuwe URL (stop NIET de oude — dat geeft poort-conflicten)
        proxy_url = ""
        if stream_mgr:
            proxy_url = stream_mgr.get_proxy_url(new_url) or ""

        def _apply():
            try:
                if proxy_url and hasattr(self, 'webview') and self.webview:
                    from PySide6.QtCore import QUrl
                    self.webview.setUrl(QUrl("about:blank"))
                    from PySide6.QtCore import QTimer as _QTimer
                    _QTimer.singleShot(80, lambda: self.webview.setUrl(QUrl(proxy_url)))
                else:
                    self.has_loaded_once = False
                    self.load_content()
            except Exception as e:
                print(f"[RTSP Toggle] {e}")
            finally:
                self._update_rtsp_quality_btn()
                if hasattr(self, 'btn_rtsp_quality'):
                    self.btn_rtsp_quality.setEnabled(True)
                if hasattr(self, 'parent_app') and self.parent_app:
                    self.parent_app.update_status(f"Switched to {quality_label}")

        from PySide6.QtCore import QTimer
        QTimer.singleShot(50, _apply)

    def open_live_url(self):
        import webbrowser
        base_url = (self.data.get('url', '') or '').strip()
        live_url = (self.data.get('live_url', '') or '').strip()
        url = live_url if live_url else base_url
        if not url:
            return

        # Voor RTSP tiles: open de proxy URL in de browser, niet het rtsp:// protocol
        if url.lower().startswith("rtsp://"):
            stream_mgr = getattr(self.parent_app, "stream_manager", None)
            if stream_mgr:
                url = stream_mgr.get_proxy_url(url)

        if url.startswith("native://"):
            try:
                hwnd_str = url.replace("native://", "")
                hwnd = int(hwnd_str)
            except Exception:
                self.show_searching_state()
                pattern = (self.data.get('label', '') or '').strip()
                process_name = (self.data.get('native_process', '') or '').strip()
                if pattern or process_name:
                    self._start_native_watch(pattern, process_name)
                return

            if self.native_detached:
                # Re-embed into tile
                self.native_detached = False
                self.update_detach_button(False)
                self.embed_window(hwnd)
            else:
                # Release back to Windows
                self.native_detached = True
                self.update_detach_button(True)
                self.release_window()
                self.show_detached_state()
            return

        webbrowser.open(self._normalize_web_url(url))

    def handle_reload(self):
        # Prefer live_url when available (matches webserver behavior)
        base_url = (self.data.get('url', '') or '').strip()
        live_url = (self.data.get('live_url', '') or '').strip()
        url = live_url if live_url else base_url
        if not url:
            return

        if url.startswith("native://"):
            # Force re-capture for native apps
            self.native_detached = False
            self.update_detach_button(False)
            self.release_window()
            self.show_searching_state()

            pattern = (self.data.get('label', '') or '').strip()
            process_name = (self.data.get('native_process', '') or '').strip()
            if pattern or process_name:
                self._start_native_watch(pattern, process_name)

            hwnd = None
            if process_name:
                hwnd = self._find_window_by_process_name(process_name)
            if not hwnd and pattern:
                hwnd = self._find_window_by_title(pattern)

            if hwnd:
                self.data['url'] = f"native://{hwnd}"
                self.embed_window(hwnd)
                self._stop_native_watch()
            return

        if hasattr(self, 'webview'):
            self.webview.reload()

    def _start_plugin_for_tile(self, plugin_id: str):
        """Start a plugin async and update the tile URL when ready."""
        # NDI Monitor is a built-in capability, not an external plugin process
        if plugin_id == "__ndi_monitor__":
            self.data["url"] = "ndi://"
            self.has_loaded_once = False
            self.load_content()
            return

        # System Monitor is een ingebouwde dashboard-plugin
        if plugin_id == "__sysmon__":
            sysmon = getattr(self.parent_app, "sysmon", None)
            if sysmon and sysmon._sysmon_url if hasattr(sysmon, '_sysmon_url') else False:
                url = sysmon._sysmon_url
            elif sysmon:
                url = sysmon.proxy_url or sysmon.start()
            else:
                url = ""
            if url:
                self.data["url"] = url
                self.has_loaded_once = False
                self.load_content()
            return

        plugin_mgr = getattr(self.parent_app, "plugin_manager", None)
        if not plugin_mgr:
            return
        self.show_searching_state()
        from ui.plugin_tab import _PluginStartWorker
        worker = _PluginStartWorker(plugin_mgr, plugin_id)
        self._plugin_workers = getattr(self, "_plugin_workers", [])
        tile_ref = self

        def on_succeeded(pid):
            if pid != plugin_id:
                return
            plugin = plugin_mgr.get_plugin(pid)
            if plugin:
                if plugin.display_mode == "window":
                    tile_ref.data["url"] = "native://0"
                else:
                    tile_ref.data["url"] = plugin.url or f"plugin://{pid}"
            tile_ref.has_loaded_once = False
            tile_ref.load_content()

        def on_failed(pid, msg):
            if pid == plugin_id:
                tile_ref.parent_app.update_status(f"[Plugin] {msg}")

        worker.succeeded.connect(on_succeeded)
        worker.failed.connect(on_failed)
        worker.finished.connect(lambda: tile_ref._plugin_workers.remove(worker) if worker in tile_ref._plugin_workers else None)
        self._plugin_workers.append(worker)
        worker.start()

    def show_context_menu(self, pos):
        from PySide6.QtWidgets import QMenu, QDialog
        menu = QMenu(self)
        action_refresh = menu.addAction("Reload")
        action_refresh.triggered.connect(self.handle_reload)

        # NDI bron kiezen (alleen tonen als NDI beschikbaar is)
        ndi_mgr = getattr(self.parent_app, "ndi_manager", None)
        if ndi_mgr:
            menu.addSeparator()
            action_ndi = menu.addAction("📡 Select NDI Stream...")
            action_ndi.triggered.connect(self._pick_ndi_source)

        menu.addSeparator()
        action_close = menu.addAction("Remove from Grid")
        action_close.triggered.connect(self.handle_unassign)

        menu.exec(self.header.mapToGlobal(pos))

    def _pick_ndi_source(self):
        """Toon een dialog om een NDI bron te kiezen voor deze tile."""
        from PySide6.QtWidgets import QDialog, QVBoxLayout, QListWidget, QListWidgetItem, QDialogButtonBox, QLabel
        ndi_mgr = getattr(self.parent_app, "ndi_manager", None)
        if not ndi_mgr:
            return

        sources = ndi_mgr.get_sources()
        dlg = QDialog(self)
        dlg.setWindowTitle("Select NDI Stream")
        dlg.setFixedSize(380, 280)
        dlg.setStyleSheet("QDialog { background:#1a1a1a; color:#eee; } QLabel { color:#aaa; }")
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Available NDI sources on the network:"))
        lst = QListWidget()
        lst.setStyleSheet(
            "QListWidget { background:#111; border:1px solid #444; color:#eee; }"
            "QListWidget::item:selected { background:#2a1a3a; }"
        )
        if sources:
            for name in sources:
                item = QListWidgetItem(f"📡  {name}")
                item.setData(Qt.UserRole, name)
                lst.addItem(item)
        else:
            lst.addItem(QListWidgetItem("No NDI sources found..."))
        lay.addWidget(lst)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.setStyleSheet("QPushButton { background:#222; color:#eee; border:1px solid #444; padding:5px 15px; border-radius:3px; }")
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lst.itemDoubleClicked.connect(lambda _: dlg.accept())  # Dubbelklik = select
        lay.addWidget(btns)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            selected = lst.selectedItems()
            if selected:
                source_name = selected[0].data(Qt.UserRole)
                if source_name:
                    proxy_url = ndi_mgr.get_proxy_url(source_name)
                    self.data['url'] = f"ndi://{source_name}"
                    self.has_loaded_once = False
                    self.load_content()
        
    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat("application/x-multiviewer-grid-tile") or \
           event.mimeData().hasFormat("application/x-multiviewer-tile") or \
           event.mimeData().hasFormat("application/x-multiviewer-new-url"):
            event.acceptProposedAction()
            self.show_highlight()
        else: super().dragEnterEvent(event)

    def dragLeaveEvent(self, event):
        self.clear_highlight()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.clear_highlight()
        
        if event.mimeData().hasFormat("application/x-multiviewer-grid-tile"):
            # Swap tiles
            try:
                data = event.mimeData().data("application/x-multiviewer-grid-tile").data().decode('utf-8').split('|')
                source_index = int(data[0])
                if source_index != self.list_index:
                    self.parent_app.swap_tiles(source_index, self.list_index)
            except: pass
            
        elif event.mimeData().hasFormat("application/x-multiviewer-tile"):
            # Replace tile with dragging app
            pass 
        
        event.accept()

    def show_highlight(self):
        if self.is_recording:
            self.setStyleSheet("QFrame#TileWidget { border: 2px solid #ff3b3b; background-color: #222; border-radius: 4px; }")
        else:
            self.setStyleSheet("QFrame#TileWidget { border: 2px solid #00d5ff; background-color: #222; border-radius: 4px; }")

    def clear_highlight(self):
        self._restore_tile_style()
        
        # Also clear the corresponding editor highlight
        if hasattr(self, 'parent_app') and self.parent_app:
            if hasattr(self.parent_app, 'editor_widgets') and self.list_index < len(self.parent_app.editor_widgets):
                editor = self.parent_app.editor_widgets[self.list_index]
                if editor:
                    editor.setStyleSheet("""
                        QFrame#TileEditor { background-color: #1a1a1a; border: 1px solid #333; border-radius: 4px; margin: 4px 0px; }
                    """)
                    if hasattr(editor, 'highlight_timer'):
                        editor.highlight_timer.stop()

    def _restore_tile_style(self):
        if self.is_recording:
            self.setStyleSheet("QFrame#TileWidget { border: 2px solid #ff3b3b; background-color: #222; border-radius: 4px; }")
        else:
            self.setStyleSheet(self.default_tile_stylesheet)

    def _create_open_ext_icon(self):
        """Create a custom open external icon: arrow pointing up-right"""
        from PySide6.QtGui import QPixmap, QPainter, QPen, QColor
        from PySide6.QtCore import Qt, QSize
        
        pixmap = QPixmap(QSize(16, 12))
        pixmap.fill(Qt.transparent)
        
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        pen = QPen(QColor("#888888"), 1.5)
        painter.setPen(pen)
        
        # Arrow pointing up-right
        painter.drawLine(2, 10, 14, 2)  # Diagonal
        painter.drawLine(14, 2, 14, 6)  # Down from top-right
        painter.drawLine(14, 2, 10, 2)  # Left from top-right
        
        painter.end()
        
        icon = QIcon(pixmap)
        return icon

    def _create_open_ext_icon_detached(self):
        """Create a custom open external icon for detached: arrow down-left"""
        from PySide6.QtGui import QPixmap, QPainter, QPen, QColor
        from PySide6.QtCore import Qt, QSize
        
        pixmap = QPixmap(QSize(16, 12))
        pixmap.fill(Qt.transparent)
        
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        pen = QPen(QColor("#5fff8f"), 1.5)
        painter.setPen(pen)
        
        # Arrow pointing down-left
        painter.drawLine(14, 2, 2, 10)  # Diagonal
        painter.drawLine(2, 10, 2, 6)   # Up from bottom-left
        painter.drawLine(2, 10, 6, 10)  # Right from bottom-left
        
        painter.end()
        
        icon = QIcon(pixmap)
        return icon
    
    def _create_reload_icon(self):
        """Create a custom reload icon: circular arrow"""
        from PySide6.QtGui import QPixmap, QPainter, QPen, QColor
        from PySide6.QtCore import Qt, QSize, QRect
        
        pixmap = QPixmap(QSize(16, 12))
        pixmap.fill(Qt.transparent)
        
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        pen = QPen(QColor("#888888"), 1.5)
        painter.setPen(pen)
        
        # Circular arrow (reload icon)
        # Draw arc (3/4 circle)
        rect = QRect(2, 1, 10, 10)
        painter.drawArc(rect, 45 * 16, 270 * 16)
        
        # Arrow head pointing right-down
        painter.drawLine(12, 6, 14, 4)
        painter.drawLine(14, 4, 12, 2)
        
        painter.end()
        
        icon = QIcon(pixmap)
        return icon

    def _create_screenshot_icon(self):
        """Create a custom screenshot icon: frame with only corners"""
        from PySide6.QtGui import QPixmap, QPainter, QPen, QColor
        from PySide6.QtCore import Qt, QSize
        
        pixmap = QPixmap(QSize(16, 12))
        pixmap.fill(Qt.transparent)
        
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        # Draw frame with only corners
        pen = QPen(QColor("#888888"), 1)
        painter.setPen(pen)
        
        # Corner size
        corner_size = 3
        
        # Top-left corner
        painter.drawLine(0, corner_size, 0, 0)
        painter.drawLine(0, 0, corner_size, 0)
        
        # Top-right corner
        painter.drawLine(16 - corner_size, 0, 16, 0)
        painter.drawLine(16, 0, 16, corner_size)
        
        # Bottom-left corner
        painter.drawLine(0, 12 - corner_size, 0, 12)
        painter.drawLine(0, 12, corner_size, 12)
        
        # Bottom-right corner
        painter.drawLine(16 - corner_size, 12, 16, 12)
        painter.drawLine(16, 12 - corner_size, 16, 12)
        
        painter.end()
        
        icon = QIcon(pixmap)
        return icon
    
    def _create_record_icon(self):
        """Create a custom record icon: red circle in square"""
        from PySide6.QtGui import QPixmap, QPainter, QColor, QBrush
        from PySide6.QtCore import Qt, QSize, QRect
        
        pixmap = QPixmap(QSize(16, 12))
        pixmap.fill(Qt.transparent)
        
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        # Draw red circle in center
        brush = QBrush(QColor("#ff3333"))
        painter.setBrush(brush)
        painter.setPen(Qt.NoPen)
        
        # Circle centered in square
        circle_radius = 4
        circle_x = 8 - circle_radius
        circle_y = 6 - circle_radius
        painter.drawEllipse(QRect(circle_x, circle_y, circle_radius * 2, circle_radius * 2))
        
        painter.end()
        
        icon = QIcon(pixmap)
        return icon
    
    def _create_record_icon_recording(self):
        """Create a custom record icon for active recording: brighter red circle"""
        from PySide6.QtGui import QPixmap, QPainter, QColor, QBrush
        from PySide6.QtCore import Qt, QSize, QRect
        
        pixmap = QPixmap(QSize(16, 12))
        pixmap.fill(Qt.transparent)
        
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        # Draw brighter red circle for recording state
        brush = QBrush(QColor("#ff6666"))
        painter.setBrush(brush)
        painter.setPen(Qt.NoPen)
        
        # Circle centered in square
        circle_radius = 4
        circle_x = 8 - circle_radius
        circle_y = 6 - circle_radius
        painter.drawEllipse(QRect(circle_x, circle_y, circle_radius * 2, circle_radius * 2))
        
        painter.end()
        
        icon = QIcon(pixmap)
        return icon

    def take_screenshot(self):
        """Take a screenshot of this tile"""
        from datetime import datetime
        import os
        import ctypes
        from ctypes import wintypes
        
        # Get Windows Pictures folder (works on any language)
        CSIDL_MYPICTURES = 0x27
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_MYPICTURES, None, 0, buf)
        pictures_folder = buf.value
        
        # Create screenshots folder
        screenshots_dir = os.path.join(pictures_folder, "Multiviewer Screenshots")
        os.makedirs(screenshots_dir, exist_ok=True)
        
        # Generate filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        label = self.data.get('label', 'tile').replace(' ', '_')
        filename = f"{label}_{timestamp}.png"
        filepath = os.path.join(screenshots_dir, filename)
        
        # Capture the tile
        pixmap = self._capture_tile_pixmap()
        pixmap.save(filepath, "PNG")
        
        # Show feedback
        if self.parent_app:
            self.parent_app.update_status(f"Screenshot saved: {filepath}")
            self.parent_app.set_last_capture(filepath, "Screenshot")
        
        # Flash the tile border to indicate screenshot taken
        original_style = self.styleSheet()
        self.setStyleSheet("QFrame#TileWidget { border: 3px solid #00ff00; background-color: #222; border-radius: 4px; }")
        QTimer.singleShot(200, lambda: self.setStyleSheet(original_style))
    
    def toggle_recording(self):
        """Toggle screen recording for this tile"""
        if not self.is_recording:
            self.start_recording()
        else:
            self.stop_recording()
    
    def start_recording(self):
        """Start recording this tile"""
        from datetime import datetime
        import os
        import ctypes
        from ctypes import wintypes
        
        # Get Windows Videos folder and create directory upfront
        CSIDL_MYVIDEO = 0x0e
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_MYVIDEO, None, 0, buf)
        videos_folder = buf.value
        
        # Create recordings folder NOW so user can find it
        self.recordings_dir = os.path.join(videos_folder, "Multiviewer Recordings")
        os.makedirs(self.recordings_dir, exist_ok=True)
        
        self.recording_frames = []
        self.recording_start_time = datetime.now()
        self.recording_frame_count = 0

        label = self.data.get('label', 'tile').replace(' ', '_')
        timestamp = self.recording_start_time.strftime("%Y%m%d_%H%M%S")
        self.recording_filepath = os.path.join(self.recordings_dir, f"{label}_{timestamp}.mp4")

        first_pixmap = self._capture_tile_pixmap()
        if not first_pixmap or first_pixmap.isNull():
            self.is_recording = False
            if self.parent_app:
                self.parent_app.update_status("Recording start failed: no capture source")
            return

        url_str = (self.data.get("url", "") or "").strip()
        if not url_str.startswith("native://"):
            border = 2
            w = first_pixmap.width()
            h = first_pixmap.height()
            if w > border * 2 and h > border * 2:
                first_pixmap = first_pixmap.copy(border, border, w - (border * 2), h - (border * 2))
        first_pixmap = self._fit_pixmap_for_recording(first_pixmap)

        ffmpeg_path = self._resolve_ffmpeg_path()
        if not ffmpeg_path:
            if self.parent_app:
                self.parent_app.update_status("Recording start failed: ffmpeg not found")
            self.is_recording = False
            return

        # Show recording state immediately, before ffmpeg setup, to avoid lag in exe mode.
        self.is_recording = True
        self._restore_tile_style()
        self.btn_record.setText("")
        self.btn_record.setIcon(self._create_record_icon_recording())
        self.btn_record.setStyleSheet("background-color: #3a0000; border: 1px solid #660000;")
        self.btn_record.setToolTip("Stop Recording")
        QApplication.processEvents()

        if not self._start_ffmpeg_recording(first_pixmap.width(), first_pixmap.height(), ffmpeg_path):
            if self.parent_app:
                self.parent_app.update_status("Recording start failed: ffmpeg pipe init failed")
            self.is_recording = False
            self.btn_record.setText("")
            self.btn_record.setIcon(self._create_record_icon())
            self.btn_record.setStyleSheet("QPushButton { border: 1px solid #555; border-radius: 2px; background-color: #2a2a2a; padding: 2px; } QPushButton:hover { background-color: #3a3a3a; }")
            self.btn_record.setToolTip("Start Recording")
            self._restore_tile_style()
            return

        # Write first frame right away to avoid empty/corrupt outputs.
        self._write_tile_frame(first_pixmap)

        # Start capturing frames
        self.recording_timer.start()
        QTimer.singleShot(0, self._capture_frame)
        
        if self.parent_app:
            self.parent_app.update_status(f"Recording started... (saving to: {self.recordings_dir})")
    
    def stop_recording(self):
        """Stop recording and save video"""
        self.recording_timer.stop()

        self.is_recording = False
        
        # Reset button appearance
        self.btn_record.setText("")
        self.btn_record.setIcon(self._create_record_icon())
        self.btn_record.setStyleSheet("QPushButton { border: 1px solid #555; border-radius: 2px; background-color: #2a2a2a; padding: 2px; } QPushButton:hover { background-color: #3a3a3a; }")
        self.btn_record.setToolTip("Start Recording")

        # Remove recording highlight
        self._restore_tile_style()

        if self.recording_ffmpeg_proc is not None:
            ret_code = None
            try:
                if self.recording_ffmpeg_proc.stdin:
                    self.recording_ffmpeg_proc.stdin.close()
                ret_code = self.recording_ffmpeg_proc.wait(timeout=8)
            except Exception:
                pass
            finally:
                self.recording_ffmpeg_proc = None

            if ret_code not in (0, None) and self.parent_app:
                self.parent_app.update_status(f"Recording failed (ffmpeg code {ret_code})")

        if self.recording_frame_count > 0:
            if self.parent_app:
                self.parent_app.update_status(f"Recording saved: {self.recording_filepath}")
                self.parent_app.set_last_capture(self.recording_filepath, "Recording")
        else:
            if self.parent_app:
                self.parent_app.update_status("Recording stopped (no frames captured)")
        
        if self.parent_app:
            self.parent_app.update_status("Recording stopped")
    
    def _capture_frame(self):
        """Capture a single frame during recording"""
        if self.is_recording:
            pixmap = self._capture_tile_pixmap()
            # For web tiles, remove the 2px recording border from the capture
            url_str = (self.data.get("url", "") or "").strip()
            if not url_str.startswith("native://"):
                border = 2
                if pixmap and not pixmap.isNull():
                    w = pixmap.width()
                    h = pixmap.height()
                    if w > border * 2 and h > border * 2:
                        pixmap = pixmap.copy(border, border, w - (border * 2), h - (border * 2))
            if pixmap and not pixmap.isNull():
                if self.recording_ffmpeg_proc and self.recording_ffmpeg_proc.stdin:
                    try:
                        self._write_tile_frame(pixmap)
                    except Exception:
                        pass

    def _resolve_ffmpeg_path(self):
        candidates = [
            shutil.which("ffmpeg"),
            resource_path("ffmpeg.exe"),
            resource_path("_resources/ffmpeg.exe"),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_resources", "ffmpeg.exe"),
        ]

        for path in candidates:
            abs_path = os.path.abspath(path) if path else None
            if abs_path and os.path.isfile(abs_path):
                return abs_path

        try:
            import imageio_ffmpeg
            path = imageio_ffmpeg.get_ffmpeg_exe()
            if path and os.path.isfile(path):
                return path
        except Exception:
            pass

        return None

    def _start_ffmpeg_recording(self, width, height, ffmpeg_path):
        self.recording_width = int(width)
        self.recording_height = int(height)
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
            self.recording_filepath,
        ]
        try:
            self.recording_ffmpeg_proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return self.recording_ffmpeg_proc.stdin is not None
        except Exception:
            self.recording_ffmpeg_proc = None
            return False

    def _fit_pixmap_for_recording(self, pixmap):
        if not pixmap or pixmap.isNull():
            return pixmap

        target_w = self.recording_width or pixmap.width()
        target_h = self.recording_height or pixmap.height()
        target_w = max(2, target_w - (target_w % 2))
        target_h = max(2, target_h - (target_h % 2))

        if self.recording_width == 0 or self.recording_height == 0:
            self.recording_width = target_w
            self.recording_height = target_h

        if pixmap.width() != target_w or pixmap.height() != target_h:
            pixmap = pixmap.scaled(target_w, target_h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
        return pixmap

    def _write_tile_frame(self, pixmap):
        if not (self.recording_ffmpeg_proc and self.recording_ffmpeg_proc.stdin):
            return
        if not pixmap or pixmap.isNull():
            return

        fitted = self._fit_pixmap_for_recording(pixmap)
        frame_bytes = self._pixmap_to_rgb_bytes(fitted)
        self.recording_ffmpeg_proc.stdin.write(frame_bytes)
        self.recording_frame_count += 1

    def _pixmap_to_rgb_bytes(self, pixmap):
        qimg = pixmap.toImage()
        image = qimg.convertToFormat(qimg.Format.Format_RGB888)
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

    def _capture_tile_pixmap(self):
        """Capture tile contents, including native apps when embedded."""
        # Prefer native window capture when we have an embedded HWND
        try:
            if self.embedded_hwnd:
                import win32gui
                if win32gui.IsWindow(self.embedded_hwnd):
                    import win32ui
                    import win32con
                    from PySide6.QtGui import QImage, QPixmap, QGuiApplication

                    hwnd = self.embedded_hwnd
                    # First try a screen grab of the viewport area (matches tile slot size)
                    screen = QGuiApplication.primaryScreen()
                    if screen and hasattr(self, 'scroll_area') and self.scroll_area:
                        try:
                            viewport = self.scroll_area.viewport()
                            global_pos = viewport.mapToGlobal(viewport.rect().topLeft())
                            width = viewport.width()
                            height = viewport.height()
                            if width > 0 and height > 0:
                                pix = screen.grabWindow(0, global_pos.x(), global_pos.y(), width, height)
                                if not pix.isNull():
                                    return pix
                        except Exception:
                            pass

                    # Then try screen grab of the window itself (may include desktop around it)
                    if screen:
                        pix = screen.grabWindow(hwnd)
                        if not pix.isNull():
                            return pix

                    left, top, right, bottom = win32gui.GetClientRect(hwnd)
                    width = right - left
                    height = bottom - top
                    if width > 0 and height > 0:
                        hwnd_dc = win32gui.GetWindowDC(hwnd)
                        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
                        save_dc = mfc_dc.CreateCompatibleDC()
                        bmp = win32ui.CreateBitmap()
                        bmp.CreateCompatibleBitmap(mfc_dc, width, height)
                        save_dc.SelectObject(bmp)

                        try:
                            result = win32gui.PrintWindow(hwnd, save_dc.GetSafeHdc(), 2)
                            if result == 1:
                                bmp_info = bmp.GetInfo()
                                bmp_str = bmp.GetBitmapBits(True)
                                image = QImage(
                                    bmp_str,
                                    bmp_info['bmWidth'],
                                    bmp_info['bmHeight'],
                                    QImage.Format.Format_RGB32
                                )
                                return QPixmap.fromImage(image.copy())
                        finally:
                            win32gui.DeleteObject(bmp.GetHandle())
                            save_dc.DeleteDC()
                            mfc_dc.DeleteDC()
                            win32gui.ReleaseDC(hwnd, hwnd_dc)
        except Exception:
            pass

        # Fallback for web tiles or when native capture fails
        return self.grab()
    
    def _save_recording(self):
        """Save recorded frames as video using imageio (MP4) or GIF"""
        try:
            from datetime import datetime
            import os
            
            if not hasattr(self, 'recordings_dir'):
                import ctypes
                from ctypes import wintypes
                CSIDL_MYVIDEO = 0x0e
                buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
                ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_MYVIDEO, None, 0, buf)
                videos_folder = buf.value
                self.recordings_dir = os.path.join(videos_folder, "Multiviewer Recordings")
                os.makedirs(self.recordings_dir, exist_ok=True)
            
            # Generate filename
            timestamp = self.recording_start_time.strftime("%Y%m%d_%H%M%S")
            label = self.data.get('label', 'tile').replace(' ', '_')

            # Remove invalid frames that can break encoders.
            self.recording_frames = [p for p in self.recording_frames if p and not p.isNull()]
            
            if not self.recording_frames:
                if self.parent_app:
                    self.parent_app.update_status("No frames recorded")
                print("[RECORDING] No frames to save")
                return
            
            print(f"[RECORDING] Saving {len(self.recording_frames)} frames to {self.recordings_dir}")
            
            # Try MP4 with imageio first
            try:
                import imageio
                import numpy as np
                
                filename = f"{label}_{timestamp}.mp4"
                filepath = os.path.join(self.recordings_dir, filename)
                
                # Get dimensions from first frame
                first_frame = self.recording_frames[0]
                width = first_frame.width()
                height = first_frame.height()
                
                print(f"[RECORDING] Creating MP4: {width}x{height} @ 30fps using imageio")
                
                # Write MP4 using imageio writer (handles stride correctly)
                print(f"[RECORDING] Writing MP4 to disk...")
                writer = imageio.get_writer(filepath, fps=30, codec='libx264', pixelformat='yuv420p')
                try:
                    for i, pixmap in enumerate(self.recording_frames):
                        image = pixmap.toImage()
                        image = image.convertToFormat(image.Format.Format_RGB888)

                        width = image.width()
                        height = image.height()
                        data = image.bits().tobytes()
                        bytes_per_line = image.bytesPerLine()
                        arr = np.frombuffer(data, dtype=np.uint8).reshape(height, bytes_per_line)
                        arr = arr[:, :width * 3]
                        frame = arr.reshape(height, width, 3)

                        writer.append_data(frame)
                        if (i + 1) % 10 == 0:
                            print(f"[RECORDING]   Wrote frame {i + 1}/{len(self.recording_frames)}")
                finally:
                    writer.close()
                
                print(f"[RECORDING] MP4 saved successfully: {filepath}")
                if self.parent_app:
                    self.parent_app.update_status(f"MP4 Recording saved: {filepath}")
                    self.parent_app.set_last_capture(filepath, "Recording")
                
            except Exception as e:
                print(f"[RECORDING] MP4 failed ({type(e).__name__}: {str(e)}), trying GIF fallback...")
                
                # Fallback: save as GIF with PIL
                try:
                    from PIL import Image
                    
                    filename = f"{label}_{timestamp}.gif"
                    filepath = os.path.join(self.recordings_dir, filename)
                    
                    print(f"[RECORDING] Creating GIF with {len(self.recording_frames)} frames")
                    
                    # Convert QPixmap frames to PIL Images
                    pil_frames = []
                    for i, pixmap in enumerate(self.recording_frames):
                        # Save pixmap as temporary PNG and load with PIL
                        temp_path = os.path.join(self.recordings_dir, f"_frame_{i}.png")
                        pixmap.save(temp_path)
                        pil_frames.append(Image.open(temp_path))
                    
                    # Save as animated GIF
                    if pil_frames:
                        pil_frames[0].save(
                            filepath,
                            save_all=True,
                            append_images=pil_frames[1:],
                            duration=33,
                            loop=0,
                            optimize=False
                        )
                        
                        print(f"[RECORDING] GIF saved successfully: {filepath}")
                        if self.parent_app:
                            self.parent_app.update_status(f"GIF Recording saved: {filepath}")
                            self.parent_app.set_last_capture(filepath, "Recording")
                        
                        # Cleanup temp frame files
                        for i in range(len(pil_frames)):
                            temp_path = os.path.join(self.recordings_dir, f"_frame_{i}.png")
                            try:
                                os.remove(temp_path)
                            except:
                                pass
                    
                except Exception as gif_error:
                    print(f"[RECORDING] GIF fallback also failed: {type(gif_error).__name__}: {str(gif_error)}")
                    if self.parent_app:
                        self.parent_app.update_status(f"Recording save failed: {str(gif_error)}")
            
        except Exception as e:
            print(f"[RECORDING] Fatal error: {type(e).__name__}: {str(e)}")
            if self.parent_app:
                self.parent_app.update_status(f"Error saving recording: {str(e)}")
        finally:
            self.recording_frames = []

