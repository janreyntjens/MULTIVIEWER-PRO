# Multiviewer Pro
## Multi-Window Display Application v1.0.5

Application for managing multiple web pages and Windows applications in a customizable grid layout.

---

## Contents
- [Features](#features)
- [Quick Start](#quick-start)
- [Managing Tiles](#managing-tiles)
- [Grid Layout](#grid-layout)
- [Presets](#presets)
- [Web Interface](#web-interface)
- [Settings](#settings)
- [Keyboard Shortcuts](#keyboard-shortcuts)
- [Troubleshooting](#troubleshooting)
- [System Requirements](#system-requirements)
- [Support This Project](#support-this-project)
- [Version History](#version-history)

---

## Features

- Multi-window display in customizable grid layout
- Embed web pages with full interactivity
- Embed Windows applications directly in tiles
- Flexible grid sizing (1x1 to 9x9)
- Tile spanning for larger content
- Save and load layout presets
- Remote control presets via API (port 8080)
- Individual and global zoom controls
- Drag and drop tile management
- Network scanner for device discovery
- Web interface to remotely view preassigned presets

---

## Quick Start

### Installation

Double-click Multiviewer.exe to start the application. No installation required.

### Running from GitHub Source Code

If you downloaded the source code (instead of the .exe), use start.bat.

1. Double-click start.bat
2. It will automatically:
  - create .venv
  - sync/install requirements.txt
  - launch the app via run.py
3. You do not need any manual .venv steps

### First Use

1. Launch the application - the main window opens with a 3x3 grid
2. Click "Add Browser" in the left sidebar
3. Enter a label (e.g., "Google") and URL (e.g., https://www.google.com)
4. Drag the source from the sidebar to an empty slot in the grid
5. The web page is now displayed in the grid

---

## Managing Tiles

### Add a Tile
1. Click "Add Browser" in the Tiles tab
2. Enter a label and URL
3. Drag the tile to an empty grid position

**Quick Add from Scanner or Windows Apps:**
- Go to the SCAN tab to discover network devices
- Or browse Windows applications
- Drag items directly from scan results to:
  - **Sources**: Adds to your tile collection in the sidebar
  - **Grid**: Immediately places the tile in the grid

### Edit a Tile
- In sidebar: Modify the label/URL fields and click "Reload"

### Move a Tile
- Drag from sidebar to grid
- Drag within grid to change position
- Drag over an occupied tile to swap

### Delete a Tile
- Click the delete button (trash icon) on the tile
- Or click "Delete" in the sidebar

### Detach a Tile
- Click the detach button (arrow icon) in the tile header to open it in a separate window
- Click again to re-embed

### Fullscreen Mode

**Fullscreen a Tile from Grid:**
- Double-click on the tile's header bar to view it fullscreen
- Press **Escape** or double-click again to return to grid mode

**Fullscreen from Sources:**
- Click the bullseye icon next to any source in the sidebar
- This displays the source fullscreen, even if it's not currently on the grid
- Press **Escape** to exit fullscreen

### Embedded Windows Applications

**Temporarily Return to Windows:**
- Click the arrow icon in the source sidebar or on the tile header
- The application returns to Windows temporarily
- Click the arrow again to re-embed the application

**Permanently Return to Windows:**
- Remove the application from the sources in the sidebar
- The application will permanently remain in Windows

**On Application Exit:**
- When Multiviewer closes, all embedded applications are automatically returned to Windows

**Watchdog Feature:**
- If a preset contains an application that is not currently visible in Windows, a watchdog waits for that program
- When the application opens in Windows, it is automatically recognized and re-embedded into Multiviewer

### Tile Spanning
Tiles can occupy multiple grid positions. When dragging a tile, valid positions are highlighted.

**Scaling Tiles:**
- Tiles can be scaled horizontally or vertically to span multiple grid positions
- This allows for larger content display within the grid layout

### Recording and Snapshots
Capture screenshots or record video of your display:
- **Per Tile**: Use icons on any tile to take a snapshot or start/stop recording for that specific tile
- **Full Grid**: Use the toolbar buttons to capture the entire grid layout

---

## Grid Layout

### Choose Layout

Go to the GRID tab and choose your desired layout:

- 2×2 = 4 positions
- 3×3 = 9 positions (default)
- 4×6 = 24 positions
- Custom = Enter rows and columns (3×4 - 9×3)

---

## Presets

### Save a Preset
1. Go to Presets tab
2. Click "Save"
3. Click the preset position

### Rename a Preset
1. Go to Presets tab
2. Click "Rename"
3. Click the preset you want to rename
4. Enter the new name

### Load a Preset
1. Go to Presets tab
2. Click a preset in the list

### Delete a Preset
1. Go to Presets tab
2. Click "Clear"
3. Click the preset to delete

### Trigger Presets via API

Presets can be triggered remotely via the API using devices like Stream Deck or custom automation tools:

**API Endpoint:**
```
POST http://username:password@[YOUR_PC_IP]:8080/api/load_preset/1
```

**Usage:**
- Configure Stream Deck buttons to send HTTP POST requests to the API
- Load specific presets instantly with a button press
- Perfect for production workflows or quick layout switching

---

## Web Interface

### Web Server Setup

In the Settings tab:

1. Configure Port (default: 8080)
2. Optionally enable Authentication
3. Enter username and password if needed

### Access the Web Interface

Open a browser and navigate to:

```
http://localhost:8080
```

From another computer on the network:

```
http://[YOUR_PC_IP]:8080
```

### Web Interface Presets

- **Visible**: Shows preset in the web interface
- **Interactive**: Makes browsers clickable and interactive in this preset
- **Standalone**: Web presets work independently from the main program
- **Sync**: The main program can modify web presets

---

## Settings

### Grid Settings
- **Rows**: Number of grid rows (1-9)
- **Columns**: Number of grid columns (1-9)

### Web Server
- **Port**: Port number for web server (default 8080)
- **Authentication**: Optional username/password protection

### Zoom Controls
- Each tile has individual zoom control
- "Zoom All Tiles" slider adjusts zoom for all tiles simultaneously (0.1x - 3.0x)
- Click "Reset All" to reset all tiles to 100%

---

## Keyboard Shortcuts

- **F11** - Fullscreen
- **Esc** - Exit Fullscreen/Grid
- **Ctrl+S** - Save Config
- **Ctrl+B** - Add Browser
- **Ctrl+D** - Duplicate Source
- **Ctrl+K** - Toggle Dock Mode
- **Ctrl+0-9** - Load Preset (Buffer enabled)

---

## Troubleshooting

### Tile Won't Load
- Verify the URL is correct
- Test the URL in a regular browser first
- Some websites block embedding in iframes for security

### Windows App Won't Embed
- Not all Windows applications support embedding
- Try running the application as Administrator
- Some applications require special permissions

### Web Server Unreachable
- Check firewall settings
- Verify port 8080 is not in use by another application

### Performance Issues
- Reduce the number of active tiles
- Web content uses fewer resources than embedded Windows apps
- Detach heavy applications if not needed temporarily

---

## System Requirements

- **OS**: Windows 10/11 (64-bit)
- **RAM**: 4GB minimum (8GB recommended)
- **Screen**: 1280x720 minimum (1920x1080 recommended)

---

## Support This Project

If this tool saved your job from chaos, you can support the project with a coffee ☕

**PayPal**: [paypal.me/janreyntjens](https://paypal.me/janreyntjens)

**Buy Me a Coffee**: [buymeacoffee.com/janreyntjet](https://buymeacoffee.com/janreyntjet)

![Support QR Code](qr-code.png)

---

## Version History

### v1.0.5
- Preset sizing persistence (span/rows/cols saved and restored)
- Preset source preservation (load preset does not remove existing sources)
- Drag & drop replace behavior improvements
- Zoom All slider added
- Grid recording finalization fix

### v1.0.4
- Logo support (window icon + background)
- PyInstaller executable support
- Improved startup error handling

### v1.0.2
- Preset system optimizations
- Grid layout improvements

### v1.0.1
- Network scanner added
- Web interface improvements

### v1.0.0
- Initial release

---

Copyright © 2026. All rights reserved.
