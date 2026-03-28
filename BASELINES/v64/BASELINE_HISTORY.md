# Multiviewer - Baseline Versioning History

## BASELINE v64 - Zoom Slider UI Improvements ✅
**Date:** 2026-03-05 15:20:00

### Status
- ✅ Zoom All slider fully consistent with individual zoom sliders
- ✅ Percentage display shows full "200%" correctly (no truncation)
- ✅ Clean design without tick marks
- ✅ Proper vertical alignment for all zoom controls
- ✅ Removed unnecessary container styling for consistency

### Key Features Working
1. **Zoom All Slider Improvements**:
   - Range fixed: 25% to 200% (matching individual sliders) ✅
   - Percentage label width increased to 45px (was 35px) ✅
   - Removed decorative container background/border ✅
   - Removed tick marks for cleaner appearance ✅
   - Proper vertical centering of all elements ✅

2. **Individual Tile Zoom Sliders**:
   - Percentage label width increased to 45px for consistency ✅
   - Removed tick marks for cleaner appearance ✅
   - Range remains 25% to 200% ✅

3. **UI Consistency**:
   - All zoom sliders now have identical styling ✅
   - All percentage displays use same width and alignment ✅
   - Clean, modern appearance without unnecessary decorations ✅

### Critical Changes in This Baseline
```python
# main.py - Zoom All slider (lines ~1844-1868):
# - Removed QWidget container with styled background
# - Changed to simple QHBoxLayout
# - Removed tick marks: setTickPosition() call removed
# - Increased percentage label width to 45px
# - Simplified spacing and margins

# main.py - Individual tile zoom sliders (lines ~240-260):
# - Removed tick marks: setTickPosition() call removed
# - Increased percentage label width to 45px
# - Added AlignVCenter for proper vertical alignment
```

### Files in This Baseline
- All main files: `__init__.py`, `__main__.py`, `main.py`, `run.py`, `fix_widgets.py`
- All modules: `models/`, `services/`, `ui/`, `utils/`
- Build files: `Multiviewer.spec`, `build_exe.py`, `requirements.txt`
- Documentation: `README.md`, `test.json`

### How to Restore
```powershell
# Option 1: Restore to main project (preserves existing .venv)
Copy-Item "BASELINES\v64\*" -Destination "." -Recurse -Force -Exclude "*.pyc","__pycache__"

# Option 2: Run baseline standalone (needs new .venv + dependencies)
cd BASELINES\v64
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

### What Changed Since v62
- **Zoom All Slider**: Removed container styling, simplified layout
- **Percentage Display**: Increased width from 35px to 45px to show "200%" fully
- **Tick Marks**: Removed from all zoom sliders for cleaner appearance
- **Vertical Alignment**: Added proper AlignVCenter flags
- **Consistency**: All zoom controls now have identical styling and behavior

---

## BASELINE v62 - Aggressive Focus Prevention for Non-Interactive Presets ✅
**Date:** 2026-03-05 06:35:00

### Status
- ✅ Web interface focus prevention FULLY WORKING
- ✅ Non-interactive presets block all focus attempts
- ✅ Google search field auto-focus completely blocked
- ✅ Multi-layer security implementation
- ✅ Zoom controls still functional in non-interactive mode

### Key Features Working
1. **Focus Prevention System**: Multi-layer defense against iframe focus
   - Empty sandbox attribute (`sandbox=""`) blocks most functionality ✅
   - CSS `pointer-events: none` on non-interactive iframes ✅
   - JavaScript event blocking (focus, mouse, keyboard, touch) ✅
   - Multiple blur cycles (50ms, 100ms, 200ms timeouts) ✅
   - Inline style enforcement on iframe render ✅

2. **Interactive Mode Still Functional**:
   - Interactive presets allow full user interaction ✅
   - Click-shield only appears in non-interactive mode ✅
   - Zoom slider works in both modes ✅
   - Preset switching maintains proper focus state ✅

3. **Preset System Enhancements**:
   - Index-based grid_layout tracking for duplicate URLs ✅
   - Web interface cache validates interactive status ✅
   - Backward compatibility with URL-based old presets ✅

### Critical Changes in This Baseline
```javascript
// services/web_server.py - Non-interactive iframe creation:
const sandboxAttr = interactive ? '' : ' sandbox=""';
iframeCont.className = interactive ? 'iframe-container' : 'iframe-container non-interactive';

// CSS:
.iframe-container.non-interactive iframe { pointer-events: none; }

// Multi-pass blur cycles:
setTimeout(() => iframe.blur(), 50);
setTimeout(() => { if (shieldEl) shieldEl.focus(); }, 100);
setTimeout(() => iframe.blur(), 200);
```

### Files in This Baseline
- All main files: `__init__.py`, `__main__.py`, `main.py`, `run.py`, `fix_widgets.py`
- All modules: `models/`, `services/`, `ui/`, `utils/`
- Assets: `bglogo.png`, `logo.ico`, `qr-code.png`
- Documentation: `README.md`, `README.html`, `BASELINE_README.txt`
- Build files: `Multiviewer.spec`, `build_exe.py`, `requirements.txt`
- History: `BASELINE_HISTORY.md`

### Required Python Dependencies
Recording feature requires these packages (install with `pip install -r requirements.txt`):
- **ImageIO==2.37.2** - Required for MP4/GIF recording
- **pillow==12.1.0** - Required for image processing
- **opencv-python==4.13.0.92** - Video frame processing
- **dxcam==0.0.5** - Screen capture
- **PySide6==6.10.2** - GUI framework
- **Flask==3.1.2** - Web server

### How to Restore
```powershell
# Option 1: Restore to main project (preserves existing .venv)
Copy-Item "BASELINES\v62\*" -Destination "." -Recurse -Force -Exclude "*.pyc","__pycache__"

# Option 2: Run baseline standalone (needs new .venv + dependencies)
cd BASELINES\v62
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

### What Changed Since v61
- **Web Server Focus Prevention**: Complete rewrite of iframe focus handling
- **Sandbox Attribute**: Changed from `allow-same-origin allow-scripts` to empty `""`
- **CSS Pointer Events**: Added `.non-interactive iframe` rule
- **Multi-layer Blur**: Three separate timeout passes for maximum coverage
- **Inline Styles**: Added runtime `pointer-events: none` enforcement

---

## BASELINE v1 - Corner Resizing Working ✅
**Date:** 2026-02-03 22:37:17

### Status
- ✅ Corner resizing FULLY WORKING on all 4 corners (TL, TR, BL, BR)
- ✅ Diagonal-only resizing working correctly
- ✅ Opposite corners stay locked in place as expected
- ✅ Native app scaling and scrollbars working
- ✅ App sizing (max native/available) working perfectly

### Key Features Working
1. **Tile Resizing**: All 4 corners can resize independently
   - TL: BR stays locked ✅
   - TR: BL stays locked ✅
   - BL: TR stays locked ✅
   - BR: TL stays locked ✅

2. **Native App Embedding**: 
   - GetClientRect now called AFTER embedding ✅
   - Native app size detection working ✅
   - Smart sizing algorithm (max native, available) ✅
   - Scrollbars appearing correctly ✅

3. **Position Handling**:
   - Fixed `start_tile_resize()` to use CURRENT slot, not original ✅
   - Fixed slot calculation based on which corner is locked ✅
   - Tiles no longer jump to (0,0) on resize ✅

### Critical Changes in This Baseline
```python
# start_tile_resize() now uses:
self.resize_start_slot = tile_widget.data.get('slot', tile_widget.slot_id)
self.orig_span = tile_widget.data.get('span', 1)

# update_tile_resize() uses diagonal-only logic with:
# Each corner anchors to its opposite and maintains position
```

### Files Backed Up
- main_baseline_v1_corner-resizing.py
- helpers_baseline_v1.py

### How to Restore
If something breaks later:
```powershell
Copy-Item "BASELINES/main_baseline_v1_corner-resizing.py" -Destination "main.py" -Force
Copy-Item "BASELINES/helpers_baseline_v1.py" -Destination "utils/helpers.py" -Force
```

### What's Next
- [ ] Preset system (save/load grid layouts)
- [ ] Kiosk mode
- [ ] Advanced layout options
- [ ] Tile resizing beyond vierkant (rechthoekige tiles?)

---

**Note:** This baseline represents a stable, tested state. Use this as reference if future changes break functionality.
