#!/usr/bin/env python3
"""
Build script for Multiviewer Pro executable
Packages the application with all dependencies and resources
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

APP_DISPLAY_NAME = "Multiviewer Pro"
APP_VERSION = "1.0.6"
APP_EXE_NAME = "Multiviewer"
VERSIONED_EXE_NAME = f"MultiViewer_v{APP_VERSION}.exe"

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
    
    # Build PyInstaller command
    print("Building executable...")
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
        # Avoid AVIF plugin extraction/runtime issues in onefile builds.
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
