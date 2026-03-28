═══════════════════════════════════════════════════════════════════
  MULTIVIEWER PRO - BASELINE v62
  Aggressive Focus Prevention for Non-Interactive Presets
═══════════════════════════════════════════════════════════════════

WHAT IS THIS BASELINE?
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
This is a snapshot of working code from March 5, 2026.
It includes all source files, assets, and documentation.


HOW TO USE THIS BASELINE
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

OPTION 1: Restore to Main Project (Recommended)
────────────────────────────────────────────────
1. Navigate to main Multiviewer folder
2. Run PowerShell command:
   Copy-Item "BASELINES\v62\*" -Destination "." -Recurse -Force -Exclude "*.pyc","__pycache__"

3. Your existing .venv will still work!


OPTION 2: Run Baseline as Standalone Project
────────────────────────────────────────────────
1. Open PowerShell in THIS folder (BASELINES\v62)

2. Create new virtual environment:
   python -m venv .venv

3. Activate virtual environment:
   .venv\Scripts\Activate.ps1

4. Install dependencies:
   pip install -r requirements.txt

5. Run the application:
   python run.py


RECORDING ISSUE FIX
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
If you get "ModuleNotFoundError: No module named 'imageio'" or PIL errors:

→ This means Python dependencies are missing
→ Solution: Install requirements.txt (see Option 2, step 4 above)


WHAT'S INCLUDED
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
✓ Python Files:
  - main.py (4269+ lines) - Main application
  - run.py - Launcher
  - fix_widgets.py - Widget utilities
  - __init__.py, __main__.py - Module initialization

✓ Modules:
  - models/ - Data structures
  - services/ - Web server, config, scanner, window manager
  - ui/ - Application UI components
  - utils/ - Helper functions

✓ Assets:
  - bglogo.png - Background logo
  - logo.ico - Application icon
  - qr-code.png - Support QR code

✓ Documentation:
  - README.md - User guide (Markdown)
  - README.html - User guide (HTML)
  - BASELINE_HISTORY.md - Version history

✓ Build Files:
  - requirements.txt - Python dependencies
  - Multiviewer.spec - PyInstaller config
  - build_exe.py - Build script


KEY FEATURES IN v62
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
✓ Multi-layer focus prevention for web interface
✓ Empty sandbox attribute blocks auto-focus behavior
✓ CSS pointer-events blocking on non-interactive iframes
✓ JavaScript event blocking (focus, mouse, keyboard, touch)
✓ Multiple blur cycles with timeouts (50ms, 100ms, 200ms)
✓ Index-based preset system supporting duplicate URLs
✓ Web interface cache validates interactive status
✓ Backward compatibility with old URL-based presets


TECHNICAL NOTES
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
- Requires Windows 10/11 (64-bit)
- Python 3.10+ recommended
- All dependencies listed in requirements.txt
- Uses PySide6 for Qt GUI
- Flask for web server (port 8080)


SUPPORT
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
For more information, see BASELINE_HISTORY.md

═══════════════════════════════════════════════════════════════════
