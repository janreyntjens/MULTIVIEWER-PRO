"""
Utility Helpers
Algemene hulpfuncties voor het entire application
"""

import os
import sys
import ctypes
from ctypes import byref, c_int


# ==========================================
# Windows API Constants
# ==========================================
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_POPUP = 0x80000000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000

WS_EX_APPWINDOW = 0x00040000
WS_EX_TOOLWINDOW = 0x00000080

SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040

IS_WINDOWS = sys.platform.startswith("win") and hasattr(ctypes, "windll")
user32 = ctypes.windll.user32 if IS_WINDOWS else None


def resource_path(relative_path: str) -> str:
    """
    Geeft het absolute pad naar een resource bestand
    Works with PyInstaller en normale Python execution
    
    Args:
        relative_path: Pad relatief aan application root
        
    Returns:
        Absoluut pad naar het resource bestand
        
    Example:
        >>> path = resource_path("logo.png")
        >>> print(path)
        C:\\Users\\...\\logo.png
    """
    try:
        # PyInstaller verpakt alles in _MEIPASS directory
        # Resources zijn in _resources subdirectory
        base_path = os.path.join(sys._MEIPASS, '_resources')
    except AttributeError:
        # Normale Python run - gebruik huidige directory
        base_path = os.path.abspath(".")
    
    return os.path.join(base_path, relative_path)


def set_dark_title_bar(window) -> None:
    """
    Zet Windows titlebar in donker modus
    Maakt de titlebar dark om overeen te komen met dark UI
    
    Args:
        window: PySide6 QMainWindow
        
    Note:
        Werkt alleen op Windows 10+
        Faalt silent op älte versies of andere OS
    """
    if not IS_WINDOWS:
        return

    try:
        hwnd = int(window.winId())
        
        # Constanten voor DWM (Desktop Window Manager)
        DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1 = 19
        DWMWA_CAPTION_COLOR = 35
        
        # Probeer de nieuwere API eerst (Windows 20H1+)
        if ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 
            DWMWA_USE_IMMERSIVE_DARK_MODE, 
            byref(c_int(1)), 
            4
        ) != 0:
            # Fallback naar oudere API (Windows 10)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd,
                DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1,
                byref(c_int(1)),
                4
            )
        
        # Zet titlebar kleur naar donkergrijs
        dark_grey = 0x001A1A1A
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd,
            DWMWA_CAPTION_COLOR,
            byref(c_int(dark_grey)),
            4
        )
        
    except Exception:
        # Faalt silent - niet kritiek
        pass


def embed_external_window(parent_handle: int, child_handle: int) -> bool:
    """
    Embed native Windows window in een PySide6 widget
    
    Args:
        parent_handle: HWND van parent widget
        child_handle: HWND van window om in te embedden
        
    Returns:
        True als succesvol, False bij error
        
    How it works:
        1. Check of child window geldig is
        2. Zet parent window naar onze widget
        3. Verwijder titelbalk en borders
        4. Update window style
        
    Note: De caller moet zelf de window resizen na embedding
    """
    if user32 is None:
        return False

    try:
        print(f"[EMBED DEBUG] parent_handle={parent_handle}, child_handle={child_handle}")
        
        # 1. Check of window nog geldig is
        if not user32.IsWindow(child_handle):
            print(f"[EMBED ERROR] Child window handle {child_handle} is invalid (IsWindow returned False)")
            return False
        
        print(f"[EMBED] Child window valid, proceeding...")
        
        # 2. Maak het externe venster een kind van onze widget
        result = user32.SetParent(child_handle, parent_handle)
        print(f"[EMBED] SetParent result: {result}")
        
        # 3. Haal stijl op en pas aan: Verwijder titelbalk, maak child & visible
        style = user32.GetWindowLongW(child_handle, GWL_STYLE)
        print(f"[EMBED] Original style: 0x{style:08x}")
        
        # Add WS_CHILD to make it a child window, remove popup styles
        new_style = (style & ~WS_CAPTION & ~WS_THICKFRAME & ~WS_POPUP) | WS_CHILD | WS_VISIBLE
        
        # CRITICAL FIX: Cast to signed 32-bit integer to prevent overflow
        # Python integers are unlimited, but Windows expects a signed 32-bit int
        new_style = ctypes.c_long(new_style).value
        print(f"[EMBED] New style: 0x{new_style & 0xFFFFFFFF:08x}")
        
        result = user32.SetWindowLongW(child_handle, GWL_STYLE, new_style)
        print(f"[EMBED] SetWindowLongW result: {result}")
        
        # 4. Update window frame and show it
        result = user32.SetWindowPos(
            child_handle, 
            -1,  # HWND_TOP - bring to front
            0, 0, 0, 0,  # No size change here, caller will resize
            SWP_FRAMECHANGED | SWP_SHOWWINDOW
        )
        print(f"[EMBED] SetWindowPos result: {result}")
        
        # 5. Force window redraw
        user32.InvalidateRect(child_handle, None, True)
        
        print(f"[EMBED] ✓ Window embedded successfully")
        return True
        
    except Exception as e:
        print(f"[EMBED ERROR] Exception: {e}")
        import traceback
        traceback.print_exc()
        return False


def release_external_window(child_handle: int) -> None:
    """
    Release native window uit embedding
    Geeft het venster terug aan de desktop
    
    Args:
        child_handle: HWND van embedded window
        
    How it works:
        1. Zet parent terug naar Desktop
        2. Herstel titelbalk
        3. Update window styling
    """
    if user32 is None:
        return

    try:
        if not child_handle or not user32.IsWindow(child_handle):
            return
        
        # Zet parent terug naar Desktop (0)
        user32.SetParent(child_handle, 0)
        
        # Herstel stijl (titelbalk terug, geen child)
        style = user32.GetWindowLongW(child_handle, GWL_STYLE)
        new_style = (style & ~WS_CHILD & ~WS_POPUP) | WS_CAPTION | WS_THICKFRAME | WS_VISIBLE
        user32.SetWindowLongW(child_handle, GWL_STYLE, new_style)

        # Herstel ex-style (toon in taskbar, geen toolwindow)
        ex_style = user32.GetWindowLongW(child_handle, GWL_EXSTYLE)
        new_ex_style = (ex_style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        user32.SetWindowLongW(child_handle, GWL_EXSTYLE, new_ex_style)
        
        # Forceer hertekenen
        user32.SetWindowPos(
            child_handle, 0, 0, 0, 0, 0,
            SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_SHOWWINDOW
        )
        
    except Exception:
        # Faalt silent - window is misschien al weg
        pass
