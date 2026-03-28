#!/usr/bin/env python3
"""
Multiviewer - Entry Point
Run this to start the application
"""

import sys
import os
import traceback

if __name__ == "__main__":
    # Detect PyInstaller frozen mode
    is_frozen = getattr(sys, "frozen", False)
    
    # Ensure we run with the local venv if available (so imageio/Pillow are found)
    script_dir = os.path.dirname(os.path.abspath(__file__))
    venv_python = os.path.join(script_dir, ".venv", "Scripts", "python.exe")
    if (not is_frozen) and os.path.isfile(venv_python) and os.path.abspath(sys.executable) != os.path.abspath(venv_python):
        # Use subprocess instead of execv to handle paths with spaces
        import subprocess
        sys.exit(subprocess.call([venv_python] + sys.argv))

    # Add current directory and PyInstaller temp dir to path for imports
    sys.path.insert(0, script_dir)
    if is_frozen and hasattr(sys, "_MEIPASS"):
        sys.path.insert(0, sys._MEIPASS)
    
    import importlib
    MultiViewerApp = None
    import_errors = []
    for module_name in ("main", "Multiviewer.main"):
        try:
            module = importlib.import_module(module_name)
            MultiViewerApp = module.MultiViewerApp
            break
        except Exception:
            import_errors.append(f"[{module_name}]\n{traceback.format_exc()}")
            continue
    
    if MultiViewerApp is None:
        # Fallback: load main.py directly from disk/bundle
        import importlib.util
        base_dir = getattr(sys, "_MEIPASS", script_dir)
        main_path = os.path.join(base_dir, "main.py")
        if os.path.isfile(main_path):
            spec = importlib.util.spec_from_file_location("main", main_path)
            if spec and spec.loader:
                module = importlib.util.module_from_spec(spec)
                try:
                    spec.loader.exec_module(module)
                    MultiViewerApp = getattr(module, "MultiViewerApp", None)
                except Exception:
                    import_errors.append(f"[main.py fallback]\n{traceback.format_exc()}")
    
    if MultiViewerApp is None:
        log_dir = os.path.dirname(sys.executable) if is_frozen else script_dir
        log_path = os.path.join(log_dir, "startup_error.log")
        try:
            with open(log_path, "w", encoding="utf-8") as f:
                f.write("Failed to import MultiViewerApp\n\n")
                f.write("sys.path:\n")
                f.write("\n".join(sys.path))
                f.write("\n\nErrors:\n")
                f.write("\n\n".join(import_errors) if import_errors else "(no details)\n")
        except Exception:
            pass
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0,
                f"Could not import MultiViewerApp.\nLog written to:\n{log_path}",
                "Multiviewer startup error",
                0x10,
            )
        except Exception:
            pass
        raise ImportError("Could not import MultiViewerApp from main modules")
    
    from PySide6.QtWidgets import QApplication
    
    app = QApplication(sys.argv)
    window = MultiViewerApp()
    window.showMaximized()
    sys.exit(app.exec())
