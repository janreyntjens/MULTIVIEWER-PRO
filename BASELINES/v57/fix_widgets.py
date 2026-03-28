
content = r'''"""
Custom UI Widgets
Kleine, herbruikbare PySide6 widgets
"""

from PySide6.QtWidgets import (
    QLabel, QSlider, QWidget, QListWidget, QSizePolicy, QPushButton, 
    QApplication, QAbstractItemView
)
from PySide6.QtCore import Qt, QPoint, QRect, QMimeData
from PySide6.QtGui import QPainter, QColor, QFontMetrics, QDrag, QPixmap, QFont


class ElidedLabel(QLabel):
    """
    Label dat lange tekst afkort met ...
    Voorkomt dat de layout uitrekt
    
    Example:
        >>> label = ElidedLabel("Very long text that won't fit")
        >>> layout.addWidget(label)
    """
    
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setToolTip(text)
        # BELANGRIJK: 'Ignored' zorgt dat de tekstbreedte de layout NOOIT meer uitrekt
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    
    def paintEvent(self, event):
        """Paint event met eliding (... support)"""
        painter = QPainter(self)
        
        # Forceer witte tekst
        painter.setPen(QColor(255, 255, 255))
        
        # Gebruik system font
        font = self.font()
        painter.setFont(font)
        
        # Bereken de tekst met puntjes
        metrics = QFontMetrics(font)
        available_width = max(0, self.width() - 5)  # 5px marge
        elided = metrics.elidedText(
            self.text(),
            Qt.TextElideMode.ElideRight,
            available_width
        )
        
        # Teken de tekst verticaal gecentreerd
        rect = self.rect()
        painter.drawText(
            rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            elided
        )
        painter.end()


class NoScrollSlider(QSlider):
    """
    Slider zonder mousewheel scrolling
    Double-click reset naar 100%
    """
    
    def wheelEvent(self, event):
        """Ignore wheel events"""
        event.ignore()
    
    def mouseDoubleClickEvent(self, event):
        """Double-click resets to 100%"""
        self.setValue(100)
        event.accept()

class DraggableButton(QPushButton):
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_start_position = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.MouseButton.LeftButton): return
        if not hasattr(self, 'drag_start_position'): return
        if (event.position().toPoint() - self.drag_start_position).manhattanLength() < QApplication.startDragDistance(): return

        # Maak de drag data aan (URL is leeg, Titel is 'New Browser')
        drag = QDrag(self)
        mime_data = QMimeData()
        # Het formaat is "url|titel". Lege URL = nieuwe browser.
        payload = "|New Browser" 
        mime_data.setData("application/x-multiviewer-new-url", payload.encode('utf-8'))
        
        # Maak een visueel plaatje voor tijdens het slepen
        pixmap = QPixmap(120, 30)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setBrush(QColor("#005bb5")) # Blauwe kleur
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(0, 0, 120, 30, 4, 4)
        painter.setPen(Qt.white)
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        painter.drawText(QRect(0, 0, 120, 30), Qt.AlignCenter, "New Browser")
        painter.end()

        drag.setMimeData(mime_data)
        drag.setPixmap(pixmap)
        drag.setHotSpot(QPoint(60, 15))
        
        # Start de sleepactie
        drag.exec(Qt.DropAction.CopyAction)
        
        # Reset de startpositie
        if hasattr(self, 'drag_start_position'):
            del self.drag_start_position

class PresetButton(QPushButton):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._is_dirty = False
        self._web_color = None  # AANGEPAST: Hier slaan we nu de kleurcode op

    def set_dirty(self, dirty):
        if self._is_dirty != dirty:
            self._is_dirty = dirty
            self.update() 

    # AANGEPAST: Nieuwe functie die bepaalt welke kleur het bolletje krijgt
    def set_web_status(self, visible, interactive):
        new_color = None
        if visible:
            # Als interactief: GEEL (#ffcc00), anders GROEN (#00ff00)
            new_color = "#ffcc00" if interactive else "#00ff00"
        
        if self._web_color != new_color:
            self._web_color = new_color
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        # Het rode "niet opgeslagen" bolletje (linksboven)
        if self._is_dirty:
            painter.setBrush(QColor("#ff4d4d"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(4, 4, 6, 6)
            
        # AANGEPAST: Het Web-status bolletje (rechtsboven)
        if self._web_color:
            painter.setBrush(QColor(self._web_color))
            painter.setPen(Qt.PenStyle.NoPen)
            rect = self.rect()
            painter.drawEllipse(rect.width() - 10, 4, 6, 6)
            
        painter.end()

class ScanListWidget(QListWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    def startDrag(self, supportedActions):
        items = self.selectedItems()
        if not items: return
        
        item = items[0]
        url = item.data(Qt.UserRole)
        title = item.data(Qt.UserRole + 1)
        if not url: return

        drag = QDrag(self)
        mime_data = QMimeData()
        mime_data.setData("application/x-multiviewer-new-url", f"{url}|{title}".encode('utf-8'))
        drag.setMimeData(mime_data)
        
        pixmap = QPixmap(150, 30)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setBrush(QColor("#228B22"))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(0, 0, 150, 30, 4, 4)
        painter.setPen(Qt.white)
        drag_text = "New Source" if len(items) == 1 else f"{len(items)} Sources"
        painter.drawText(QRect(0, 0, 150, 30), Qt.AlignCenter, drag_text)
        painter.end()
        drag.setPixmap(pixmap)
        drag.setHotSpot(QPoint(75, 15))
        
        drag.exec(Qt.DropAction.CopyAction)
'''

import os

# Ensure we are in the correct directory (the script might run from a different CWD)
# But here we know the absolute path of the file we want to write
target_file = r'c:\Users\janre\OneDrive\Bureaublad\HBOBBY PROJECTEN\Webpage multiviewer\Multiviewer LITE-PRO\PYTHON\MTP\Multiviewer\ui\widgets.py'

print(f"Writing to {target_file}")
with open(target_file, 'w', encoding='utf-8') as f:
    f.write(content)
print("SUCCESS")
