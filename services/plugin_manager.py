"""
Plugin Manager
Beheert externe plugin-applicaties die als tiles geladen kunnen worden in Multiviewer.
Scant de plugins/ map voor plugin.json bestanden.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QObject, QTimer, Signal


class PluginInfo:
    """Bevat alle metadata en runtime-staat van één plugin."""

    def __init__(self, manifest: Dict[str, Any], plugin_dir: Path):
        self.id: str = manifest.get("id", "unknown")
        self.name: str = manifest.get("name", self.id)
        self.version: str = manifest.get("version", "?")
        self.description: str = manifest.get("description", "")
        self.type: str = manifest.get("type", "web_server")  # web_server | native_app
        self.icon: str = manifest.get("icon", "")
        self.launch: Dict[str, Any] = manifest.get("launch", {})
        self.display: Dict[str, Any] = manifest.get("display", {})
        self.multiviewer: Dict[str, Any] = manifest.get("multiviewer", {})
        self.plugin_dir: Path = plugin_dir

        # Runtime staat
        self.process: Optional[subprocess.Popen] = None
        self.is_running: bool = False
        self.url: str = self.display.get("url", "")
        self.port: int = self.display.get("port", 0)
        self.display_mode: str = self.display.get("mode", "web")  # "web" | "window"
        self.hwnd: Optional[int] = None  # Voor window-modus: het HWND na embedding

    def get_icon_path(self) -> str:
        if self.icon:
            icon_path = self.plugin_dir / self.icon
            if icon_path.exists():
                return str(icon_path)
        return ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "type": self.type,
            "display_mode": self.display_mode,
            "url": self.url,
            "port": self.port,
            "hwnd": self.hwnd,
            "is_running": self.is_running,
            "icon_path": self.get_icon_path(),
            "tile_label": self.multiviewer.get("tile_label", self.name),
        }


class PluginManager(QObject):
    """
    Ontdekt, start en stopt plugin-applicaties.

    Workflow:
      1. Roep discover() aan bij opstarten om plugins/ te scannen.
      2. Roep start_plugin(id) aan om een plugin te starten voor het grid.
      3. Roep stop_all() aan bij afsluiten van Multiviewer.
    """

    plugin_started = Signal(str)        # plugin_id
    plugin_stopped = Signal(str)        # plugin_id
    plugin_error = Signal(str, str)     # plugin_id, foutmelding
    plugins_discovered = Signal(list)   # lijst van plugin.to_dict()

    def __init__(self, plugins_dir: Optional[str] = None):
        super().__init__()

        if plugins_dir:
            self.plugins_dir = Path(plugins_dir)
        else:
            self.plugins_dir = Path(__file__).parent.parent / "plugins"

        self._plugins: Dict[str, PluginInfo] = {}

        # Watchdog: detecteer onverwacht gestopte processen
        self._watchdog = QTimer(self)
        self._watchdog.timeout.connect(self._check_processes)
        self._watchdog.start(5000)

    # ------------------------------------------------------------------
    # Publieke API
    # ------------------------------------------------------------------

    def discover(self) -> List[Dict[str, Any]]:
        """
        Scan plugins/ en laad alle plugin.json bestanden.
        Veilig meerdere keren aanroepbaar (herscant de map).

        Returns:
            Lijst van plugin info dicts.
        """
        self._plugins.clear()

        if not self.plugins_dir.exists():
            print(f"[PluginManager] Plugins map niet gevonden: {self.plugins_dir}")
            self.plugins_discovered.emit([])
            return []

        discovered = []
        for item in sorted(self.plugins_dir.iterdir()):
            if not item.is_dir():
                continue
            manifest_path = item / "plugin.json"
            if not manifest_path.exists():
                continue
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)
                plugin = PluginInfo(manifest, item)
                self._plugins[plugin.id] = plugin
                discovered.append(plugin.to_dict())
                print(f"[PluginManager] Gevonden: {plugin.name} v{plugin.version} ({plugin.type})")
            except Exception as e:
                print(f"[PluginManager] Fout bij laden {manifest_path}: {e}")

        self.plugins_discovered.emit(discovered)
        return discovered

    def get_all(self) -> List[Dict[str, Any]]:
        """Geef de huidige lijst van ontdekte plugins terug."""
        return [p.to_dict() for p in self._plugins.values()]

    def get_plugin(self, plugin_id: str) -> Optional[PluginInfo]:
        return self._plugins.get(plugin_id)

    def start_plugin(self, plugin_id: str) -> bool:
        """
        Start een plugin.
        - web-modus:    wacht op port beschikbaar
        - window-modus: wacht op zichtbaar venster van het proces, geeft HWND terug via plugin.hwnd
        """
        plugin = self._plugins.get(plugin_id)
        if not plugin:
            self.plugin_error.emit(plugin_id, "Onbekende plugin")
            return False

        # Plugin loopt al via web-port
        if plugin.display_mode == "web" and plugin.port and self._is_port_open(plugin.port):
            plugin.is_running = True
            self.plugin_started.emit(plugin_id)
            return True

        try:
            cmd, cwd = self._build_launch_command(plugin)
            if not cmd:
                self.plugin_error.emit(plugin_id, "Geen geldig launch commando gevonden in plugin.json")
                return False

            print(f"[PluginManager] Start '{plugin.name}': {' '.join(str(c) for c in cmd)}")
            plugin.process = subprocess.Popen(
                cmd,
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )

            if plugin.display_mode == "window":
                # Geen wachttijd — de tile's ingebouwde watchdog zoekt het venster via titel
                plugin.is_running = True
                self.plugin_started.emit(plugin_id)
                return True

            elif plugin.port:
                if self._wait_for_port(plugin.port, timeout=15):
                    plugin.is_running = True
                    self.plugin_started.emit(plugin_id)
                    return True
                else:
                    self.plugin_error.emit(plugin_id, f"Timeout: port {plugin.port} niet bereikbaar na 15s")
                    return False
            else:
                plugin.is_running = True
                self.plugin_started.emit(plugin_id)
                return True

        except FileNotFoundError as e:
            self.plugin_error.emit(plugin_id, f"Uitvoerbaar bestand niet gevonden: {e}")
            return False
        except Exception as e:
            self.plugin_error.emit(plugin_id, str(e))
            return False

    def stop_plugin(self, plugin_id: str) -> None:
        """Stop het proces van een plugin netjes, inclusief alle child-processen."""
        plugin = self._plugins.get(plugin_id)
        if not plugin:
            return
        if plugin.process and plugin.process.poll() is None:
            pid = plugin.process.pid
            if os.name == "nt":
                # taskkill /T doodt de volledige processboom (npm → node.exe)
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    capture_output=True,
                )
            else:
                try:
                    import signal as _signal
                    os.killpg(os.getpgid(pid), _signal.SIGTERM)
                except Exception:
                    plugin.process.terminate()
                try:
                    plugin.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    plugin.process.kill()
        plugin.process = None
        plugin.is_running = False
        self.plugin_stopped.emit(plugin_id)

    def stop_all(self) -> None:
        """Stop alle actieve plugins. Aanroepen bij afsluiten van Multiviewer."""
        for plugin_id in list(self._plugins.keys()):
            self.stop_plugin(plugin_id)

    # ------------------------------------------------------------------
    # Interne helpers
    # ------------------------------------------------------------------

    def _build_launch_command(self, plugin: PluginInfo):
        """
        Bouw het launch commando op basis van plugin type.
        In frozen (PyInstaller) mode: gebruik gebundelde exe uit _resources/plugins/.
        In dev mode: gebruik geïnstalleerde kopie via _find_runtime_dir.

        Returns:
            Tuple (cmd_list, cwd_path) of (None, None) bij mislukking.
        """
        # --- Frozen mode: gebruik gebundelde plugin exe ---
        if getattr(sys, "frozen", False):
            try:
                from utils.helpers import resource_path
                plugins_res = Path(resource_path("_resources/plugins"))
            except Exception:
                plugins_res = Path(sys._MEIPASS) / "_resources" / "plugins"

            bundled = plugins_res / f"{plugin.id}.exe"
            if bundled.exists():
                print(f"[PluginManager] Frozen: gebruik {bundled.name}")
                return [str(bundled)], bundled.parent
            print(f"[PluginManager] WAARSCHUWING: {bundled} niet gevonden in bundle")
            return None, None

        # --- Dev mode: gebruik geïnstalleerde kopie ---
        cwd = self._find_runtime_dir(plugin)

        if plugin.type == "web_server":
            cmd = plugin.launch.get("command", [])
            if isinstance(cmd, str):
                cmd = cmd.split()
            if not cmd:
                return None, None
            if cmd[0] == "npm" and os.name == "nt":
                cmd = ["npm.cmd"] + cmd[1:]
            return cmd, cwd

        elif plugin.type == "native_app":
            exe = plugin.launch.get("executable", "")
            script = plugin.launch.get("script", "")

            if exe and (cwd / exe).exists():
                return [str(cwd / exe)], cwd
            elif script and (cwd / script).exists():
                return [self._resolve_python(cwd), str(cwd / script)], cwd

        return None, None

    def _find_runtime_dir(self, plugin: PluginInfo) -> Path:
        """
        Zoek de beste runtime-directory voor een plugin.
        Prioriteit: submodule zelf → sibling-projectmappen in bovenliggende directories.

        Voor native_app: directie met .venv wint.
        Voor web_server: directory met node_modules wint.
        """
        # Gebruik altijd absolute paden zodat .parent correct omhoog gaat
        plugin_dir_abs = plugin.plugin_dir.resolve()

        # Stap 1: gebruik submodule als die al een werkende omgeving heeft
        if self._is_runnable(plugin, plugin_dir_abs):
            return plugin_dir_abs

        # Stap 2: zoek in bovenliggende mappen naar een andere directory
        #   met dezelfde plugin.json id én een werkende omgeving
        current = plugin_dir_abs
        for _ in range(7):
            current = current.parent
            if current == current.parent:
                break  # filesystem root bereikt
            try:
                for sibling in current.iterdir():
                    if not sibling.is_dir() or sibling == plugin_dir_abs:
                        continue
                    manifest = sibling / "plugin.json"
                    if not manifest.exists():
                        continue
                    try:
                        with open(manifest, "r", encoding="utf-8") as f:
                            data = json.load(f)
                        if data.get("id") == plugin.id and self._is_runnable(plugin, sibling):
                            print(f"[PluginManager] Gebruik geïnstalleerde kopie: {sibling}")
                            return sibling
                    except Exception:
                        continue
            except PermissionError:
                continue

        # Stap 3: fallback op submodule (zal mislukken als deps ontbreken)
        print(f"[PluginManager] WAARSCHUWING: geen werkende omgeving voor '{plugin.name}'")
        return plugin_dir_abs

    def _is_runnable(self, plugin: PluginInfo, directory: Path) -> bool:
        """Check of een directory een werkende runtime-omgeving heeft."""
        if plugin.type == "native_app":
            for python_path in [
                directory / ".venv" / "Scripts" / "python.exe",  # Windows
                directory / ".venv" / "bin" / "python",           # Unix
            ]:
                if not python_path.exists():
                    continue
                # Verifieer dat requirements ook daadwerkelijk geïnstalleerd zijn
                req_file = directory / "requirements.txt"
                if req_file.exists():
                    return self._requirements_satisfied(python_path, req_file)
                return True
            return False
        elif plugin.type == "web_server":
            return (directory / "node_modules").exists()
        return True

    def _requirements_satisfied(self, python_path: Path, req_file: Path) -> bool:
        """
        Controleer snel of de eerste package uit requirements.txt aanwezig is
        in de site-packages van het opgegeven Python-pad.
        """
        try:
            lines = req_file.read_text(encoding="utf-8").splitlines()
            packages = [
                line.strip().split(">=")[0].split("==")[0].split("<")[0]
                       .split("[")[0].lower().replace("-", "_")
                for line in lines
                if line.strip() and not line.startswith("#")
            ]
            if not packages:
                return True

            site_pkgs_candidates = [
                python_path.parent.parent / "Lib" / "site-packages",   # Windows venv
                python_path.parent.parent / "lib" / "site-packages",   # Unix venv
            ]
            for sp in site_pkgs_candidates:
                if not sp.exists():
                    continue
                installed = {p.name.lower().split("-")[0] for p in sp.iterdir()}
                return packages[0] in installed
            return False
        except Exception:
            return True  # Bij twijfel: neem aan dat het OK is

    def _resolve_python(self, plugin_dir: Path) -> str:
        """Geeft de Python interpreter voor een plugin-directory terug."""
        candidates = [
            plugin_dir / ".venv" / "Scripts" / "python.exe",  # Windows
            plugin_dir / ".venv" / "bin" / "python",           # Unix
        ]
        for candidate in candidates:
            if candidate.exists():
                return str(candidate)
        return sys.executable

    def _wait_for_window_by_pid(self, pid: int, timeout: int = 20) -> Optional[int]:
        """
        Wacht tot een zichtbaar top-level venster verschijnt voor het gegeven PID.
        Negeert tool-windows en vensters zonder titel.

        Returns:
            HWND als gevonden, anders None.
        """
        try:
            import win32gui
            import win32process
            import win32con
        except ImportError:
            print("[PluginManager] win32gui niet beschikbaar — window-modus werkt alleen op Windows")
            return None

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            found: list[int] = []

            def _cb(hwnd, _):
                if not win32gui.IsWindowVisible(hwnd):
                    return True
                if not win32gui.GetWindowText(hwnd):
                    return True
                try:
                    _, wpid = win32process.GetWindowThreadProcessId(hwnd)
                    if wpid == pid:
                        ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
                        if not (ex_style & win32con.WS_EX_TOOLWINDOW):
                            found.append(hwnd)
                except Exception:
                    pass
                return True

            win32gui.EnumWindows(_cb, None)
            if found:
                print(f"[PluginManager] Venster gevonden: HWND={found[0]}")
                return found[0]
            time.sleep(0.3)

        return None

    def _is_port_open(self, port: int, host: str = "127.0.0.1") -> bool:
        """Controleer of een TCP-port bereikbaar is."""
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            return False

    def _wait_for_port(self, port: int, timeout: int = 15) -> bool:
        """Polt een port tot die bereikbaar is of de timeout verloopt."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._is_port_open(port):
                return True
            time.sleep(0.5)
        return False

    def _check_processes(self) -> None:
        """Watchdog: detecteer onverwacht gestopte plugin-processen."""
        for plugin in self._plugins.values():
            if plugin.process and plugin.process.poll() is not None:
                if plugin.is_running:
                    exit_code = plugin.process.returncode
                    print(f"[PluginManager] '{plugin.name}' onverwacht gestopt (exit {exit_code})")
                    plugin.is_running = False
                    plugin.process = None
                    self.plugin_stopped.emit(plugin.id)
