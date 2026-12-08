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
            "url": self.url,
            "port": self.port,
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
        Als de port al in gebruik is (plugin loopt al standalone), wordt dat herkend
        en direct als 'running' gemarkeerd zonder een nieuw proces te starten.

        Returns:
            True als de plugin succesvol gestart of al actief is.
        """
        plugin = self._plugins.get(plugin_id)
        if not plugin:
            self.plugin_error.emit(plugin_id, "Onbekende plugin")
            return False

        # Plugin loopt al (via eerder start_plugin of standalone gestart door gebruiker)
        if plugin.port and self._is_port_open(plugin.port):
            plugin.is_running = True
            self.plugin_started.emit(plugin_id)
            return True

        try:
            cmd, cwd = self._build_launch_command(plugin)
            if not cmd:
                self.plugin_error.emit(plugin_id, "Geen geldig launch commando gevonden in plugin.json")
                return False

            print(f"[PluginManager] Start '{plugin.name}': {' '.join(cmd)}")
            plugin.process = subprocess.Popen(
                cmd,
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )

            if plugin.port:
                # Wacht tot de web server bereikbaar is (max 15s)
                if self._wait_for_port(plugin.port, timeout=15):
                    plugin.is_running = True
                    self.plugin_started.emit(plugin_id)
                    return True
                else:
                    self.plugin_error.emit(
                        plugin_id,
                        f"Timeout: port {plugin.port} niet bereikbaar na 15 seconden"
                    )
                    return False
            else:
                # native_app zonder web UI: proces gestart, geen port check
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
        """Stop het proces van een plugin netjes."""
        plugin = self._plugins.get(plugin_id)
        if not plugin:
            return
        if plugin.process and plugin.process.poll() is None:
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

        Returns:
            Tuple (cmd_list, cwd_path) of (None, None) bij mislukking.
        """
        cwd = plugin.plugin_dir

        if plugin.type == "web_server":
            cmd = plugin.launch.get("command", [])
            if isinstance(cmd, str):
                cmd = cmd.split()
            if not cmd:
                return None, None
            # Windows: 'npm' → 'npm.cmd'
            if cmd[0] == "npm" and os.name == "nt":
                cmd = ["npm.cmd"] + cmd[1:]
            return cmd, cwd

        elif plugin.type == "native_app":
            exe = plugin.launch.get("executable", "")
            script = plugin.launch.get("script", "")

            if exe and (cwd / exe).exists():
                return [str(cwd / exe)], cwd
            elif script and (cwd / script).exists():
                return [self._ensure_plugin_env(plugin), str(cwd / script)], cwd

        return None, None

    def _ensure_plugin_env(self, plugin: PluginInfo) -> str:
        """
        Zorgt dat een plugin een werkende Python-omgeving heeft.
        1. Bestaande .venv gevonden → gebruik die.
        2. Geen .venv maar requirements.txt aanwezig → maak .venv en installeer.
        3. Geen requirements.txt → gebruik Multiviewer's Python als fallback.

        Returns:
            Pad naar de juiste Python interpreter.
        """
        python = self._resolve_python(plugin.plugin_dir)
        if python != sys.executable:
            return python  # eigen .venv gevonden

        req_file = plugin.plugin_dir / "requirements.txt"
        if not req_file.exists():
            return sys.executable

        # Maak .venv aan en installeer requirements
        venv_dir = plugin.plugin_dir / ".venv"
        print(f"[PluginManager] Geen .venv gevonden voor '{plugin.name}', aanmaken...")
        try:
            import venv as _venv
            _venv.create(str(venv_dir), with_pip=True)
            new_python = self._resolve_python(plugin.plugin_dir)
            print(f"[PluginManager] Installeer dependencies: {req_file.name}")
            subprocess.run(
                [new_python, "-m", "pip", "install", "-r", str(req_file), "--quiet"],
                check=True,
                timeout=180,
            )
            print(f"[PluginManager] Dependencies gereed voor '{plugin.name}'")
            return new_python
        except Exception as e:
            print(f"[PluginManager] Kon .venv niet aanmaken voor '{plugin.name}': {e}")
            return sys.executable

    def _resolve_python(self, plugin_dir: Path) -> str:
        """
        Zoek de juiste Python-interpreter voor een plugin.
        Gebruikt de plugin's eigen .venv als die bestaat, anders de huidige Python.
        """
        candidates = [
            plugin_dir / ".venv" / "Scripts" / "python.exe",  # Windows
            plugin_dir / ".venv" / "bin" / "python",           # Unix
        ]
        for candidate in candidates:
            if candidate.exists():
                print(f"[PluginManager] Gebruik plugin .venv: {candidate}")
                return str(candidate)
        return sys.executable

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
