#!/usr/bin/env python3
"""
Build script for Multiviewer Pro executable
Packages the application with all dependencies and resources
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

APP_DISPLAY_NAME = "Multiviewer Pro"
APP_VERSION = "1.0.7"
APP_EXE_NAME = "Multiviewer"
VERSIONED_EXE_NAME = f"MultiViewer_v{APP_VERSION}.exe"


def _find_plugin_runtime(plugin_dir: Path, plugin_id: str, plugin_type: str) -> Path:
    """Zoek de werkende runtime-directory voor een plugin (vereenvoudigde versie voor build)."""
    # Controleer submodule zelf
    if plugin_type == "web_server" and (plugin_dir / "node_modules").exists():
        return plugin_dir
    if plugin_type == "native_app":
        for py in [plugin_dir / ".venv" / "Scripts" / "python.exe",
                   plugin_dir / ".venv" / "bin" / "python"]:
            if py.exists():
                return plugin_dir

    # Zoek sibling-directories met dezelfde plugin.json id
    current = plugin_dir.resolve()
    for _ in range(7):
        current = current.parent
        if current == current.parent:
            break
        try:
            for sibling in current.iterdir():
                if not sibling.is_dir() or sibling == plugin_dir.resolve():
                    continue
                manifest = sibling / "plugin.json"
                if not manifest.exists():
                    continue
                try:
                    data = json.loads(manifest.read_text(encoding="utf-8"))
                    if data.get("id") != plugin_id:
                        continue
                    if plugin_type == "web_server" and (sibling / "node_modules").exists():
                        return sibling
                    if plugin_type == "native_app":
                        for py in [sibling / ".venv" / "Scripts" / "python.exe",
                                   sibling / ".venv" / "bin" / "python"]:
                            if py.exists():
                                return sibling
                except Exception:
                    continue
        except PermissionError:
            continue
    return plugin_dir


def build_plugins(root_dir: Path, resources_dir: Path) -> bool:
    """
    Bouw alle plugins met een 'bundle' sectie in hun plugin.json.
    Kopieert de output exe naar _resources/plugins/{plugin_id}.exe.
    """
    plugins_dir = root_dir / "plugins"
    if not plugins_dir.exists():
        print("Geen plugins/ map gevonden, stap overgeslagen.")
        return True

    plugins_res = resources_dir / "plugins"
    plugins_res.mkdir(exist_ok=True)

    all_ok = True
    for plugin_subdir in sorted(plugins_dir.iterdir()):
        if not plugin_subdir.is_dir():
            continue
        manifest_path = plugin_subdir / "plugin.json"
        if not manifest_path.exists():
            continue

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"  FOUT bij lezen {manifest_path}: {e}")
            continue

        plugin_id = manifest.get("id", plugin_subdir.name)
        bundle = manifest.get("bundle", {})
        if not bundle:
            print(f"  [{plugin_id}] Geen bundle sectie, overgeslagen.")
            continue

        print(f"\n--- Plugin bouwen: {plugin_id} ---")
        runtime_dir = _find_plugin_runtime(plugin_subdir, plugin_id, manifest.get("type", ""))
        print(f"  Runtime directory: {runtime_dir}")

        # Build commando uitvoeren
        build_cmd = list(bundle.get("build_command", []))
        if build_cmd:
            if build_cmd[0] == "npm" and os.name == "nt":
                build_cmd[0] = "npm.cmd"
            elif build_cmd[0] == "pyinstaller":
                # Gebruik de .venv Python van de plugin voor PyInstaller
                venv_python = None
                for py in [runtime_dir / ".venv" / "Scripts" / "python.exe",
                           runtime_dir / ".venv" / "bin" / "python"]:
                    if py.exists():
                        venv_python = str(py)
                        break
                build_cmd = [venv_python or sys.executable, "-m", "PyInstaller"] + build_cmd[1:]

            print(f"  Commando: {' '.join(str(c) for c in build_cmd)}")
            result = subprocess.run(build_cmd, cwd=str(runtime_dir))
            if result.returncode != 0:
                print(f"  FOUT: build mislukt voor {plugin_id}")
                all_ok = False
                continue

        # Output exe zoeken en kopiëren
        output_glob = bundle.get("output_exe_glob", f"dist/{plugin_id}.exe")
        matches = sorted(runtime_dir.glob(output_glob),
                        key=lambda p: p.stat().st_mtime, reverse=True)
        if not matches:
            print(f"  FOUT: geen output exe gevonden via glob '{output_glob}' in {runtime_dir}")
            all_ok = False
            continue

        src_exe = matches[0]
        dest_exe = plugins_res / f"{plugin_id}.exe"
        shutil.copy(src_exe, dest_exe)
        size_mb = dest_exe.stat().st_size / (1024 * 1024)
        print(f"  Gebundeld: {dest_exe.name} ({size_mb:.1f} MB)")

    return all_ok


def build_executable():
    """Build the executable using PyInstaller"""

    root_dir = Path(__file__).parent
    dist_dir = root_dir / "dist"
    build_dir = root_dir / "build"

    # Clean previous builds
    print("Cleaning previous builds...")
    for d in [build_dir, dist_dir, root_dir / "Multiviewer.spec"]:
        if d.exists():
            try:
                if d.is_dir():
                    shutil.rmtree(d)
                else:
                    d.unlink()
            except PermissionError as e:
                print(f"WARNING: Could not delete {d} (in use by another process)")
                print(f"   Continuing anyway...")
            except Exception as e:
                print(f"WARNING: Error deleting {d}: {e}")
                print(f"   Continuing anyway...")

    # Copy resources to a temp location
    print("Preparing resources...")
    resources_dir = root_dir / "_resources"
    if resources_dir.exists():
        shutil.rmtree(resources_dir)
    resources_dir.mkdir()

    # Copy icon and images
    shutil.copy(root_dir / "logo.ico", resources_dir / "logo.ico")
    shutil.copy(root_dir / "bglogo.png", resources_dir / "bglogo.png")
    shutil.copy(root_dir / "temp.png", resources_dir / "temp.png")

    # Bundle ffmpeg binary so end users don't need local installs.
    try:
        import imageio_ffmpeg
        ffmpeg_src = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if ffmpeg_src.exists():
            shutil.copy(ffmpeg_src, resources_dir / "ffmpeg.exe")
            print(f"Bundled ffmpeg: {ffmpeg_src}")
        else:
            print("WARNING: imageio-ffmpeg binary path does not exist")
    except Exception as e:
        print(f"WARNING: Could not bundle ffmpeg binary: {e}")

    # Build plugin executables
    print("\n=== Plugin executables bouwen ===")
    if not build_plugins(root_dir, resources_dir):
        print("WARNING: Een of meer plugins konden niet gebouwd worden.")
        print("   Doorgaan met Multiviewer build...")

    # Build PyInstaller command
    print("\n=== Multiviewer executable bouwen ===")
    data_sep = os.pathsep
    add_data_args = [
        f"{root_dir / '_resources'}{data_sep}_resources",
        f"{root_dir / 'main.py'}{data_sep}.",
        f"{root_dir / 'services'}{data_sep}services",
        f"{root_dir / 'ui'}{data_sep}ui",
        f"{root_dir / 'utils'}{data_sep}utils",
        f"{root_dir / 'models'}{data_sep}models",
    ]

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "-n", APP_EXE_NAME,
        "-w",
        "-i", str(root_dir / "logo.ico"),
    ]
    for item in add_data_args:
        cmd.extend(["--add-data", item])

    cmd.extend([
        "--hidden-import=main",
        "--hidden-import=Multiviewer.main",
        "--hidden-import=PySide6.QtCore",
        "--hidden-import=PySide6.QtGui",
        "--hidden-import=PySide6.QtWidgets",
        "--hidden-import=PySide6.QtWebEngineWidgets",
        "--hidden-import=PySide6.QtWebEngineCore",
        "--hidden-import=flask",
        "--hidden-import=win32gui",
        "--hidden-import=win32con",
        "--hidden-import=dxcam",
        "--hidden-import=imageio",
        "--hidden-import=imageio.plugins",
        "--hidden-import=imageio.plugins.ffmpeg",
        "--hidden-import=imageio_ffmpeg",
        "--hidden-import=PIL",
        "--hidden-import=cv2",
        "--hidden-import=numpy",
        "--collect-all=imageio",
        "--collect-all=imageio-ffmpeg",
        "--copy-metadata=imageio",
        "--copy-metadata=imageio-ffmpeg",
        "--exclude-module=PIL.AvifImagePlugin",
        "--exclude-module=PIL._avif",
        "--exclude-module=project_lib",
        "--noupx",
        "-F",
        "--distpath", str(dist_dir),
        "--workpath", str(build_dir),
        "--specpath", str(root_dir),
        str(root_dir / "run.py"),
    ])

    result = subprocess.run(cmd, cwd=root_dir)

    if result.returncode == 0:
        print("\nExecutable created successfully!")
        exe_path = dist_dir / f"{APP_EXE_NAME}.exe"
        if exe_path.exists():
            print(f"Size: {exe_path.stat().st_size / (1024*1024):.1f} MB")

            versioned_exe_path = dist_dir / VERSIONED_EXE_NAME
            shutil.move(exe_path, versioned_exe_path)
            print(f"Release: {APP_DISPLAY_NAME} v{APP_VERSION}")
            print(f"Location: {versioned_exe_path}")

        # Cleanup temp resources
        if resources_dir.exists():
            shutil.rmtree(resources_dir)

        return True
    else:
        print("\nBuild failed!")
        return False


if __name__ == "__main__":
    success = build_executable()
    sys.exit(0 if success else 1)
