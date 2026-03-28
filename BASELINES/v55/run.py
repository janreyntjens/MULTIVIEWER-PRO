#!/usr/bin/env python3
"""
Multiviewer - Entry Point
Run this to start the application
"""

import sys
import os

if __name__ == "__main__":
    # Ensure we run with the local venv if available (so imageio/Pillow are found)
    script_dir = os.path.dirname(os.path.abspath(__file__))
    venv_python = os.path.join(script_dir, ".venv", "Scripts", "python.exe")
    if os.path.isfile(venv_python) and os.path.abspath(sys.executable) != os.path.abspath(venv_python):
        # Use subprocess instead of execv to handle paths with spaces
        import subprocess
        sys.exit(subprocess.call([venv_python] + sys.argv))

    # Add current directory to path for imports
    sys.path.insert(0, script_dir)
    
    from main import MultiViewerApp
    from PySide6.QtWidgets import QApplication
    
    app = QApplication(sys.argv)
    window = MultiViewerApp()
    window.showMaximized()
    sys.exit(app.exec())
