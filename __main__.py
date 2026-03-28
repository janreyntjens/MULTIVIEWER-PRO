#!/usr/bin/env python3
"""
Multiviewer - Main entry point
Allows running as: python -m Multiviewer
"""

import sys
from PySide6.QtWidgets import QApplication
from .main import MultiViewerApp

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MultiViewerApp()
    window.show()
    sys.exit(app.exec())
