"""
Web Server Module
Flask-based webserver voor remote viewing en control
"""

import os
import json
import copy
import logging
from functools import wraps
from typing import Any, Dict

from flask import Flask, jsonify, Response, send_file, request
from PySide6.QtCore import QThread, Signal


# HTML Client Code
WEB_CLIENT_HTML = r"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Multiviewer LAN Client</title>
    <style>
        body, html { margin: 0; padding: 0; height: 100%; background-color: #0b0b0b; color: #eaeaea; font-family: "Segoe UI", Arial, sans-serif; overflow: hidden; }
        .topbar { height: 50px; background-color: #2d2d2d; border-bottom: 1px solid #262626; display: flex; align-items: center; padding: 0 15px; justify-content: space-between; z-index: 100; position: relative; }
        .brand { font-weight: bold; font-size: 18px; color: #fff; position: absolute; left: 50%; transform: translateX(-50%); }
        .presets-area { display: flex; gap: 5px; overflow-x: auto; overflow-y: hidden; max-width: 45%; align-items: center; padding-bottom: 6px; scrollbar-gutter: stable; }
        .presets-area::-webkit-scrollbar { height: 5px; }
        .presets-area::-webkit-scrollbar-track { background: #1a1a1a; }
        .presets-area::-webkit-scrollbar-thumb { background: #555; border-radius: 3px; }
        .presets-area::-webkit-scrollbar-thumb:hover { background: #777; }
        .preset-btn { background: #1f1f1f; border: 1px solid #444; color: #ccc; padding: 5px 10px; cursor: pointer; border-radius: 3px; font-size: 13px; white-space: nowrap; display: flex; align-items: center; gap: 6px; }
        .preset-btn:hover { background: #333; color: #fff; }
        .preset-btn.active { background: #005bb5; border-color: #0077ea; color: white; font-weight: bold; }
        .preset-indicator { width: 8px; height: 8px; background: #ff9500; border-radius: 50%; flex-shrink: 0; }
        .actions-area { display: flex; gap: 10px; align-items: center; }
        .zoom-all-control { display: flex; align-items: center; gap: 8px; background: #1f1f1f; border: 1px solid #333; border-radius: 3px; padding: 5px 10px; }
        .zoom-all-label { font-size: 12px; color: #999; white-space: nowrap; }
        .zoom-all-slider { width: 100px; height: 4px; -webkit-appearance: none; appearance: none; background: rgba(255, 255, 255, 0.2); border-radius: 2px; outline: none; cursor: pointer; }
        .zoom-all-slider::-webkit-slider-thumb { -webkit-appearance: none; appearance: none; width: 12px; height: 12px; background: #0099ff; border-radius: 50%; cursor: pointer; border: 2px solid #fff; box-shadow: 0 0 5px rgba(0,0,0,0.5); }
        .zoom-all-slider::-moz-range-thumb { width: 12px; height: 12px; background: #0099ff; border-radius: 50%; cursor: pointer; border: 2px solid #fff; box-shadow: 0 0 5px rgba(0,0,0,0.5); }
        .zoom-all-value { font-size: 12px; color: #0099ff; min-width: 30px; text-align: right; }
        .kiosk-btn { background: #1f1f1f; border: 1px solid #333; color: #eaeaea; padding: 5px 10px; cursor: pointer; border-radius: 3px; font-size: 13px; }
        .kiosk-btn:hover { background: #2a2a2a; }
        .fix-btn { background: #1f1f1f; border: 1px solid #333; color: #eaeaea; padding: 5px 10px; text-decoration: none; border-radius: 3px; font-size: 13px; display: flex; align-items: center; cursor: pointer; }
        .fix-btn:hover { background: #2a2a2a; }
        .grid-container { display: grid; height: calc(100% - 50px); width: 100%; gap: 2px; padding: 2px; box-sizing: border-box; }
        .tile-wrapper { position: relative; background: #161616; overflow: hidden; border: 1px solid #222; }
        .click-shield { position: absolute; top: 0; left: 0; right: 0; bottom: 0; z-index: 10; background: transparent; pointer-events: auto; }
        .tile-label { position: absolute; top: 10px; left: 10px; background: rgba(0, 0, 0, 0.6); color: rgba(255, 255, 255, 0.9); padding: 3px 8px; border-radius: 4px; font-size: 13px; font-weight: 600; z-index: 20; pointer-events: none; backdrop-filter: blur(2px); border: 1px solid rgba(255,255,255,0.05); }
        .iframe-container { width: 100%; height: 100%; overflow: hidden; }
        iframe { position: absolute; top: 0; left: 0; border: none; transform-origin: 0 0; width: 100%; height: 100%; }
        .iframe-container.non-interactive iframe { pointer-events: none; }
        .zoom-overlay { position: absolute; bottom: 10px; left: 50%; transform: translateX(-50%); width: 60%; height: 24px; background: rgba(20, 20, 20, 0.8); border: 1px solid rgba(255, 255, 255, 0.1); border-radius: 12px; display: flex; align-items: center; justify-content: center; padding: 0 10px; z-index: 30; opacity: 0; transition: opacity 0.3s ease; backdrop-filter: blur(4px); }
        .tile-wrapper:hover .zoom-overlay { opacity: 1; }
        .zoom-slider { -webkit-appearance: none; width: 100%; height: 4px; background: rgba(255, 255, 255, 0.2); border-radius: 2px; outline: none; }
        .zoom-slider::-webkit-slider-thumb { -webkit-appearance: none; width: 12px; height: 12px; background: #0099ff; border-radius: 50%; cursor: pointer; border: 2px solid #fff; box-shadow: 0 0 5px rgba(0,0,0,0.5); }
        .placeholder { display: flex; flex-direction: column; justify-content: center; align-items: center; background: #080808; color: #444; font-size: 16px; font-weight: bold; text-align: center; height: 100%; position: relative; }
        .placeholder::before { content: ""; position: absolute; top: 0; left: 0; right: 0; bottom: 0; background-image: url('/bglogo.png'); background-position: center; background-repeat: no-repeat; background-size: 100px; opacity: 0.3; pointer-events: none; }
        .local-app-placeholder { display: flex; flex-direction: column; justify-content: center; align-items: center; background: #000; height: 100%; width: 100%; }
        .local-app-title { color: #fff; font-weight: bold; font-size: 20px; letter-spacing: 1px; }
        .local-app-sub { color: #666; font-size: 12px; margin-top: 8px; font-family: monospace; }
    </style>
</head>
<body>
<div class="topbar">
    <div class="presets-area" id="presetContainer"><span style="font-size:12px; color:#666; padding: 5px;">Connecting...</span></div>
    <div class="brand">Multiviewer Web</div>
    <div class="actions-area"><div class="zoom-all-control"><span class="zoom-all-label">Zoom All:</span><input type="range" id="zoomAllSlider" class="zoom-all-slider" min="25" max="200" value="100"><span class="zoom-all-value" id="zoomAllValue">100%</span></div><a href="https://chromewebstore.google.com/detail/ignore-x-frame-headers-gleekbfjekiniecknbkamfmkohkpodhe" target="_blank" class="fix-btn">🛠 Install Fix</a><button class="kiosk-btn" onclick="toggleFullScreen()">Kiosk Mode</button></div>
</div>
<div class="grid-container" id="grid"><div class="placeholder" style="grid-column: 1 / -1;"><div></div></div></div>
<script>
    let currentConfig = {};
    let activePresetId = null;
    let localZoomState = {};
    let globalZoom = 100;
    let lastRenderedHash = ""; // Houdt bij wat we voor het laatst getekend hebben

    function processUrl(url) {
        if (!url) return "";
        if (!url.startsWith('http') && !url.startsWith('about:')) url = 'http://' + url;
        const ytRegExp = /^.*(youtu.be\/|v\/|u\/\w\/|embed\/|watch\?v=|\&v=)([^#\&\?]*).*/;
        const match = url.match(ytRegExp);
        if (match && match[2].length === 11) return 'https://www.youtube.com/embed/' + match[2] + '?autoplay=1&mute=1';
        return url;
    }

    async function loadConfig() {
        try {
            const response = await fetch('/api/config');
            const newConfig = await response.json();
            
            // Altijd de data updaten in het geheugen
            const configChanged = JSON.stringify(newConfig) !== JSON.stringify(currentConfig);
            if (configChanged) {
                currentConfig = newConfig;
                // Knoppen mogen altijd verversen (geen flikkering)
                renderPresetButtons();
            }

            // Nu slimme logica: Moeten we de GRID verversen?
            // Alleen als de data van de HUIDIGE preset is veranderd.
            if (activePresetId && currentConfig.presets[activePresetId]) {
                const targetData = currentConfig.presets[activePresetId];
                const targetHash = JSON.stringify(targetData);
                
                // Als de data van DEZE preset anders is dan wat er nu op het scherm staat: Renderen.
                if (targetHash !== lastRenderedHash) {
                    loadPreset(activePresetId);
                }
            } 
            else if (!activePresetId && currentConfig.tiles) {
                // Fallback: Als er GEEN preset actief is, mag hij de live view volgen
                // Gebruik een stabiele, diepe hash zodat alleen echte wijzigingen de grid verversen
                function stableStringify(obj) {
                    // Sorteer alle object keys recursief voor stabiele JSON
                    if (Array.isArray(obj)) return '[' + obj.map(stableStringify).join(',') + ']';
                    if (obj && typeof obj === 'object') {
                        return '{' + Object.keys(obj).sort().map(k => JSON.stringify(k) + ':' + stableStringify(obj[k])).join(',') + '}';
                    }
                    return JSON.stringify(obj);
                }
                const liveHash = stableStringify({layout: currentConfig.layout, layout_rows: currentConfig.layout_rows, layout_cols: currentConfig.layout_cols, tiles: currentConfig.tiles});
                if (liveHash !== lastRenderedHash) {
                    loadCurrentTiles();
                }
            }

        } catch (error) { console.error('Connection lost:', error); }
    }

    function renderPresetButtons() {
        const container = document.getElementById('presetContainer');
        container.innerHTML = '';
        if (!currentConfig.presets || Object.keys(currentConfig.presets).length === 0) {
            container.innerHTML = '<span style="font-size:12px; color:#666; padding:5px;">No Presets Saved</span>';
            return;
        }
        Object.keys(currentConfig.presets).sort((a,b) => parseInt(a) - parseInt(b)).forEach(key => {
            const p = currentConfig.presets[key];
            const btn = document.createElement('button');
            btn.className = 'preset-btn';
            if (key === activePresetId) btn.classList.add('active');
            
            // Voeg indicator toe als preset interactief is
            if (p.web_interactive) {
                const indicator = document.createElement('span');
                indicator.className = 'preset-indicator';
                indicator.title = 'Interactive';
                btn.appendChild(indicator);
            }
            
            const label = document.createElement('span');
            label.textContent = `${key}: ${p.name}`;
            btn.appendChild(label);
            
            btn.onclick = () => {
                // Forceer render bij klik
                lastRenderedHash = ""; 
                loadPreset(key);
            };
            container.appendChild(btn);
        });
    }

    function updateTileZoom(iframe, value) {
        const scale = value / 100;
        iframe.style.transform = `scale(${scale})`;
        iframe.style.width = `${100 / scale}%`;
        iframe.style.height = `${100 / scale}%`;
    }

    function updateAllZoom(value) {
        globalZoom = value;
        document.getElementById('zoomAllValue').textContent = value + '%';
        document.querySelectorAll('.iframe-container iframe').forEach(iframe => {
            updateTileZoom(iframe, value);
        });
    }

    function loadPreset(key) {
        activePresetId = key;
        const preset = currentConfig.presets[key];
        lastRenderedHash = JSON.stringify(preset);
        
        // Agressieve focus preventie voor niet-interactieve presets
        if (document.activeElement) {
            document.activeElement.blur();
        }
        
        // Meerdere blur cycles voor niet-interactieve presets
        if (!preset.web_interactive) {
            setTimeout(() => {
                document.querySelectorAll('iframe').forEach(i => i.blur());
            }, 0);
            setTimeout(() => {
                document.querySelectorAll('iframe').forEach(i => i.blur());
            }, 50);
        }
        
        document.querySelectorAll('.preset-btn').forEach(b => {
            b.classList.remove('active');
            if (b.innerText.startsWith(`${key}:`)) b.classList.add('active');
        });
        // Gebruik layout_rows/layout_cols indien aanwezig, anders fallback op layout
        const rows = preset.layout_rows || preset.layout || 3;
        const cols = preset.layout_cols || preset.layout || 3;
        renderGrid(rows, cols, preset.tiles, preset.web_interactive);
    }

    function loadCurrentTiles() {
        activePresetId = null;
        
        // Verwijder focus van alle actieve elementen
        if (document.activeElement) {
            document.activeElement.blur();
        }
        
        const rows = currentConfig.layout_rows || currentConfig.layout || 3;
        const cols = currentConfig.layout_cols || currentConfig.layout || 3;
        const currentData = {rows, cols, tiles: currentConfig.tiles || []};
        lastRenderedHash = JSON.stringify(currentData);
        renderGrid(rows, cols, currentData.tiles, false);
    }

    function renderGrid(rows, cols, tiles, interactive) {
        const grid = document.getElementById('grid');
        // Optimalisatie: alleen DOM updaten als tegel echt verandert (label of url)
        grid.style.gridTemplateColumns = `repeat(${cols}, 1fr)`;
        grid.style.gridTemplateRows = `repeat(${rows}, 1fr)`;
        const totalSlots = rows * cols;
        let slotMap = {};
        tiles.forEach((t, index) => {
            let s = (t.slot !== undefined) ? t.slot : index;
            if (s >= 0) slotMap[s] = t;
        });
        let covered = new Set();
        // Hergebruik bestaande wrappers als mogelijk
        let prevWrappers = Array.from(grid.children);
        let newWrappers = [];
        let wrapperIdx = 0;
        for (let i = 0; i < totalSlots; i++) {
            if (covered.has(i)) continue;
            let row = Math.floor(i / cols) + 1;
            let col = (i % cols) + 1;
            let wrapper = prevWrappers[wrapperIdx] || document.createElement('div');
            wrapperIdx++;
            wrapper.className = 'tile-wrapper';
            wrapper.style.gridRowStart = row;
            wrapper.style.gridColumnStart = col;
            wrapper.style.gridRowEnd = 'span 1';
            wrapper.style.gridColumnEnd = 'span 1';
            if (slotMap[i]) {
                const tileData = slotMap[i];
                const span = tileData.span || 1;
                const spanRows = tileData.span_rows || span;
                const spanCols = tileData.span_cols || span;
                wrapper.style.gridRowEnd = `span ${spanRows}`;
                wrapper.style.gridColumnEnd = `span ${spanCols}`;
                for (let r = 0; r < spanRows; r++) {
                    for (let c = 0; c < spanCols; c++) {
                        let slotIndex = i + (r * cols) + c;
                        covered.add(slotIndex);
                    }
                }
                const tileLabel = tileData.label || "Tile";
                const rawUrl = tileData.live_url || tileData.url || "";
                const processedUrl = processUrl(rawUrl);
                // Check of wrapper al juiste inhoud heeft (inclusief interactive status)
                let needsUpdate = true;
                if (wrapper._lastLabel === tileLabel && wrapper._lastUrl === processedUrl && wrapper._lastInteractive === interactive) {
                    needsUpdate = false;
                }
                if (needsUpdate) {
                    if (rawUrl.startsWith('native://')) {
                        wrapper.innerHTML = `
                            <div class="local-app-placeholder">
                                <div class="local-app-title">LOCAL APP</div>
                                <div class="local-app-sub">${tileLabel}</div>
                            </div>
                        `;
                    } else if (processedUrl) {
                        wrapper.innerHTML = '';
                        const lbl = document.createElement('div');
                        lbl.className = 'tile-label';
                        lbl.innerText = tileLabel;
                        wrapper.appendChild(lbl);
                        const iframeCont = document.createElement('div');
                        iframeCont.className = interactive ? 'iframe-container' : 'iframe-container non-interactive';
                        const shield = interactive ? '' : '<div class="click-shield" tabindex="0"></div>';
                        const tabIndexAttr = interactive ? '' : ' tabindex="-1"';
                        const sandboxAttr = interactive ? '' : ' sandbox=""';
                        iframeCont.innerHTML = `${shield}<iframe src="${processedUrl}"${tabIndexAttr}${sandboxAttr}></iframe>`;
                        wrapper.appendChild(iframeCont);
                        
                        // Voorkom focus in niet-interactieve iframes - AGRESSIEF
                        if (!interactive) {
                            const iframe = iframeCont.querySelector('iframe');
                            const shieldEl = iframeCont.querySelector('.click-shield');
                            
                            // Blokkeer alle focus pogingen
                            iframe.addEventListener('focus', function(e) {
                                e.preventDefault();
                                this.blur();
                                if (shieldEl) shieldEl.focus();
                            }, true);
                            
                            // Blokkeer alle muisgebeurtenissen op iframe
                            iframe.addEventListener('mousedown', (e) => e.preventDefault(), true);
                            iframe.addEventListener('mouseup', (e) => e.preventDefault(), true);
                            iframe.addEventListener('click', (e) => e.preventDefault(), true);
                            iframe.addEventListener('dblclick', (e) => e.preventDefault(), true);
                            
                            // Maak shield focusable en blokkeer keyboard events
                            if (shieldEl) {
                                shieldEl.addEventListener('keydown', (e) => e.preventDefault());
                                shieldEl.addEventListener('keypress', (e) => e.preventDefault());
                                shieldEl.addEventListener('keyup', (e) => e.preventDefault());
                                shieldEl.addEventListener('mousedown', (e) => e.preventDefault());
                                shieldEl.addEventListener('touchstart', (e) => e.preventDefault());
                            }
                            
                            // Forceer focus terug naar shield met meerdere timers
                            setTimeout(() => iframe.blur(), 50);
                            setTimeout(() => { if (shieldEl) shieldEl.focus(); }, 100);
                        }
                        
                        const zoomOverlay = document.createElement('div');
                        zoomOverlay.className = 'zoom-overlay';
                        const slider = document.createElement('input');
                        slider.type = 'range'; slider.className = 'zoom-slider'; slider.min = "25"; slider.max = "200";
                        let startZoom = (tileData.zoom || 1.0) * 100;
                        if (localZoomState[i] !== undefined) startZoom = localZoomState[i];
                        slider.value = startZoom;
                        updateTileZoom(iframeCont.querySelector('iframe'), startZoom);
                        slider.oninput = function() { localZoomState[i] = this.value; updateTileZoom(iframeCont.querySelector('iframe'), this.value); };
                        zoomOverlay.appendChild(slider);
                        wrapper.appendChild(zoomOverlay);
                    } else {
                        wrapper.innerHTML = '<div class="placeholder"></div>';
                    }
                    wrapper._lastLabel = tileLabel;
                    wrapper._lastUrl = processedUrl;
                    wrapper._lastInteractive = interactive;
                }
            } else {
                wrapper.innerHTML = '<div class="placeholder"></div>';
                wrapper._lastLabel = undefined;
                wrapper._lastUrl = undefined;
                wrapper._lastInteractive = undefined;
            }
            newWrappers.push(wrapper);
        }
        // Vervang grid children alleen als nodig
        if (grid.children.length !== newWrappers.length || Array.from(grid.children).some((el, idx) => el !== newWrappers[idx])) {
            grid.innerHTML = '';
            newWrappers.forEach(w => grid.appendChild(w));
        }
        
        // Extra beveiliging: verwijder alle focus als preset niet interactief is
        if (!interactive) {
            // Eerste pass: direct blur
            setTimeout(() => {
                document.querySelectorAll('iframe').forEach(iframe => {
                    if (iframe === document.activeElement) {
                        iframe.blur();
                    }
                    // Zet pointer-events: none via inline style
                    iframe.style.pointerEvents = 'none';
                });
            }, 50);
            
            // Tweede pass: focus naar shield
            setTimeout(() => {
                const firstShield = document.querySelector('.click-shield');
                if (firstShield) {
                    firstShield.focus();
                }
            }, 100);
            
            // Derde pass: extra blur check
            setTimeout(() => {
                document.querySelectorAll('iframe').forEach(iframe => {
                    iframe.blur();
                });
            }, 200);
        }
    }
    function toggleFullScreen() {
        if (!document.fullscreenElement) document.documentElement.requestFullscreen();
        else if (document.exitFullscreen) document.exitFullscreen();
    }
    
    // Setup zoom all slider
    document.getElementById('zoomAllSlider').addEventListener('input', function() {
        updateAllZoom(this.value);
    });
    
    loadConfig();
    setInterval(loadConfig, 3000);
</script>
</body>
</html>
"""


def get_resource_path(relative_path: str) -> str:
    """
    Helper functie om resource paden te vinden
    
    Args:
        relative_path: Pad relatief aan applicatie root
        
    Returns:
        Absoluut pad naar resource
    """
    if hasattr(os.sys, '_MEIPASS'):
        # PyInstaller build - resources are in _resources folder
        return os.path.join(os.sys._MEIPASS, '_resources', relative_path)
    # Development mode - resources are in root
    return relative_path


class WebServerThread(QThread):
    """
    Web server thread voor remote viewing en control
    Draait Flask server op achtergrond
    """
    
    # Signals
    preset_signal = Signal(int)  # Emitted wanneer preset geladen moet worden
    
    def __init__(self, app_instance: Any, port: int = 8080):
        """
        Initialiseer web server
        
        Args:
            app_instance: Reference naar main application
            port: Port waarop server draait (default 8080)
        """
        super().__init__()
        self.daemon = True
        self.app_instance = app_instance
        self.port = port
        self.flask_app = Flask(__name__)
        
        # Zet Flask logging uit (te veel noise)
        log = logging.getLogger('werkzeug')
        log.setLevel(logging.ERROR)
        
        self.setup_routes()
    
    def check_auth(self, username: str, password: str) -> bool:
        """
        Check of login gegevens correct zijn
        
        Args:
            username: Ingevulde gebruikersnaam
            password: Ingevuld wachtwoord
            
        Returns:
            True als gegevens kloppen
        """
        try:
            cfg = self.app_instance.cfg
            valid_user = cfg.get("web_auth_user", "admin")
            valid_pass = cfg.get("web_auth_pass", "1234")
            
            # Zorg dat we strings vergelijken
            return str(username) == str(valid_user) and str(password) == str(valid_pass)
        except Exception as e:
            print(f"❌ Auth check error: {e}")
            return False
    
    def authenticate(self) -> Response:
        """
        Geeft 401 Unauthorized response met auth prompt
        
        Returns:
            Flask Response met login popup
        """
        return Response(
            'Login Required\n', 401,
            {'WWW-Authenticate': 'Basic realm="Multiviewer Login"'}
        )
    
    def requires_auth(self, f):
        """
        Decorator voor routes die auth nodig hebben
        
        Args:
            f: Flask route functie
            
        Returns:
            Decorated functie met auth check
        """
        @wraps(f)
        def decorated(*args, **kwargs):
            try:
                auth = request.authorization
                if not auth or not self.check_auth(auth.username, auth.password):
                    return self.authenticate()
                return f(*args, **kwargs)
            except Exception as e:
                print(f"❌ Auth wrapper error: {e}")
                return Response("Internal Auth Error", 500)
        return decorated
    
    def setup_routes(self) -> None:
        @self.flask_app.route('/bglogo.png')
        def serve_bglogo():
            """Serves background logo for web interface"""
            # Use resource path function to support PyInstaller bundled resources
            path = get_resource_path("bglogo.png")
            if os.path.exists(path):
                return send_file(path, mimetype='image/png')
            return "No bglogo found", 404


        @self.flask_app.route('/')
        @self.requires_auth
        def index():
            """Serves web client HTML"""
            return WEB_CLIENT_HTML

        @self.flask_app.route('/logo.png')
        def serve_logo():
            """Serves application logo"""
            path = get_resource_path("bglogo.png")
            if os.path.exists(path):
                return send_file(path, mimetype='image/png')
            path = get_resource_path("logo.ico")
            if os.path.exists(path):
                return send_file(path, mimetype='image/x-icon')
            return "No logo found", 404
        
        @self.flask_app.route('/api/config')
        @self.requires_auth
        def get_config():
            """GET: Huidige config"""
            try:
                # Maak veilige kopie (snapshots eerste zodat deepcopy niet crashed bij tegelijk schrijven)
                cfg_snapshot = self.app_instance.cfg.copy()
                cfg_copy = copy.deepcopy(cfg_snapshot)
                
                # Verwijder niet-webzichtbare presets
                if 'presets' in cfg_copy:
                    keys_to_remove = []
                    for key, data in cfg_copy['presets'].items():
                        if not data.get('web_visible', False):
                            keys_to_remove.append(key)
                    for k in keys_to_remove:
                        del cfg_copy['presets'][k]
                
                return jsonify(cfg_copy)
                
            except RuntimeError:
                # Config was veranderd tijdens lezen - skip deze update
                print("⚠️  Config read collision - retrying")
                return jsonify({"status": "busy", "retry": True})
            except Exception as e:
                print(f"❌ API config error: {e}")
                return jsonify({"error": str(e)}), 500
        
        @self.flask_app.route('/api/load_preset/<int:preset_id>')
        @self.requires_auth
        def api_load_preset(preset_id: int):
            """POST: Laad preset via web"""
            self.preset_signal.emit(preset_id)
            return jsonify({
                "status": "success",
                "message": f"Command sent: Load Preset {preset_id}"
            })
        
        @self.flask_app.route('/api/kiosk')
        @self.requires_auth
        def api_toggle_kiosk():
            """POST: Kiosk mode toggle"""
            return jsonify({
                "status": "todo",
                "message": "Kiosk toggle via API coming soon"
            })
    
    def run(self) -> None:
        """
        Run Flask server in thread
        Blokkeert totdat server stopt
        """
        try:
            print(f"[WEB] Web server starting on 0.0.0.0:{self.port}")
            self.flask_app.run(
                host='0.0.0.0',
                port=self.port,
                use_reloader=False,
                threaded=True
            )
        except Exception as e:
            print(f"[ERR] Web server start error: {e}")
