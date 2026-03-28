import logging
import ctypes
import time
from enum import Enum
from dataclasses import dataclass
from typing import Optional
from PySide6.QtCore import QThread, Signal

logger = logging.getLogger(__name__)

class EmbedState(Enum):
    """Native window embedding lifecycle states"""
    NOT_EMBEDDED = "not_embedded"
    SEARCHING = "searching"
    EMBEDDED = "embedded"
    RELEASING = "releasing"
    FAILED = "failed"

@dataclass
class WindowHandle:
    """Wrapper voor native window handle"""
    hwnd: int
    process_name: str
    window_title: str
    timestamp: float
    
    @property
    def is_valid(self) -> bool:
        """Check of handle nog geldig is"""
        return ctypes.windll.user32.IsWindow(self.hwnd)

class NativeWindowManager(QThread):
    """Centraal beheer van native window embedding
    
    Verantwoordelijkheden:
    - Window searching & embedding
    - State tracking per tile
    - Proper cleanup & resource management
    - Error recovery
    """
    
    # Signals
    state_changed = Signal(str, EmbedState)  # tile_id, new_state
    embed_success = Signal(str, int)          # tile_id, hwnd
    embed_failed = Signal(str, str)           # tile_id, reason
    window_lost = Signal(str)                 # tile_id
    
    def __init__(self):
        super().__init__()
        self.daemon = True
        
        # State per tile
        self._tile_states: dict[str, EmbedState] = {}
        self._tile_handles: dict[str, WindowHandle] = {}
        self._parent_handles: dict[str, int] = {}
        
        # Operations queue (thread-safe)
        self._operation_queue = []
        self._running = False
    
    def embed_window(self, tile_id: str, parent_hwnd: int, 
                     search_pattern: str, timeout: float = 5.0):
        """Queue: embed native window in tile
        
        Args:
            tile_id: Unique tile identifier
            parent_hwnd: Parent window handle (PySide6 widget)
            search_pattern: Window title search pattern
            timeout: Max search time in seconds
        """
        self._operation_queue.append({
            'operation': 'EMBED',
            'tile_id': tile_id,
            'parent_hwnd': parent_hwnd,
            'search_pattern': search_pattern,
            'timeout': timeout,
            'timestamp': time.time()
        })
    
    def release_window(self, tile_id: str):
        """Queue: release embedded native window"""
        self._operation_queue.append({
            'operation': 'RELEASE',
            'tile_id': tile_id,
            'timestamp': time.time()
        })
    
    def _set_tile_state(self, tile_id: str, new_state: EmbedState):
        """Thread-safe state update met signal"""
        old_state = self._tile_states.get(tile_id)
        if old_state == new_state:
            return
        
        self._tile_states[tile_id] = new_state
        logger.info(f"[{tile_id}] {old_state} → {new_state}")
        self.state_changed.emit(tile_id, new_state)
    
    def _do_embed(self, tile_id: str, parent_hwnd: int, 
                  search_pattern: str, timeout: float):
        """Core embedding logic met proper error handling"""
        try:
            self._set_tile_state(tile_id, EmbedState.SEARCHING)
            
            # 1. Search for window
            target_hwnd = self._search_window(search_pattern, timeout)
            if not target_hwnd:
                self._set_tile_state(tile_id, EmbedState.FAILED)
                self.embed_failed.emit(tile_id, "Window not found")
                return
            
            # 2. Validate target
            if not self._is_valid_window(target_hwnd):
                self._set_tile_state(tile_id, EmbedState.FAILED)
                self.embed_failed.emit(tile_id, "Window no longer valid")
                return
            
            # 3. Embed
            success = self._embed_window_safe(parent_hwnd, target_hwnd, tile_id)
            if not success:
                self._set_tile_state(tile_id, EmbedState.FAILED)
                self.embed_failed.emit(tile_id, "Embed operation failed")
                return
            
            # 4. Track & signal
            self._tile_handles[tile_id] = WindowHandle(
                hwnd=target_hwnd,
                process_name=self._get_process_name(target_hwnd),
                window_title=self._get_window_title(target_hwnd),
                timestamp=time.time()
            )
            self._parent_handles[tile_id] = parent_hwnd
            
            self._set_tile_state(tile_id, EmbedState.EMBEDDED)
            self.embed_success.emit(tile_id, target_hwnd)
            logger.info(f"[{tile_id}] Successfully embedded HWND {target_hwnd}")
            
        except Exception as e:
            logger.error(f"[{tile_id}] Embed error: {e}", exc_info=True)
            self._set_tile_state(tile_id, EmbedState.FAILED)
            self.embed_failed.emit(tile_id, str(e))
    
    def _do_release(self, tile_id: str):
        """Core release logic - guaranteed cleanup"""
        try:
            self._set_tile_state(tile_id, EmbedState.RELEASING)
            
            if tile_id not in self._tile_handles:
                logger.warning(f"[{tile_id}] No handle to release")
                self._set_tile_state(tile_id, EmbedState.NOT_EMBEDDED)
                return
            
            handle = self._tile_handles[tile_id]
            parent_hwnd = self._parent_handles.get(tile_id)
            
            # Release window
            if handle.is_valid and parent_hwnd:
                self._release_window_safe(parent_hwnd, handle.hwnd, tile_id)
            
            # Cleanup
            del self._tile_handles[tile_id]
            if tile_id in self._parent_handles:
                del self._parent_handles[tile_id]
            
            self._set_tile_state(tile_id, EmbedState.NOT_EMBEDDED)
            logger.info(f"[{tile_id}] Released cleanly")
            
        except Exception as e:
            logger.error(f"[{tile_id}] Release error: {e}", exc_info=True)
            self._set_tile_state(tile_id, EmbedState.NOT_EMBEDDED)
    
    def _search_window(self, pattern: str, timeout: float) -> Optional[int]:
        """Search for window matching pattern using EnumWindows"""
        from ctypes import wintypes
        
        user32 = ctypes.windll.user32
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = wintypes.INT
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, wintypes.INT]
        user32.GetWindowTextW.restype = wintypes.INT
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        
        found_hwnd = [None]
        start_time = time.time()
        
        def enum_callback(hwnd, lParam):
            """Callback voor EnumWindows"""
            # Timeout check
            if time.time() - start_time > timeout:
                return False
            
            try:
                # Get window title
                length = user32.GetWindowTextLengthW(hwnd)
                if length == 0:
                    return True
                
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                window_title = buf.value
                
                # Check if visible
                if not user32.IsWindowVisible(hwnd):
                    return True
                
                # Check if matches pattern (case-insensitive substring)
                if pattern.lower() in window_title.lower():
                    found_hwnd[0] = hwnd
                    return False  # Stop enumeration
            except Exception as e:
                logger.debug(f"Error in enum_callback: {e}")
            
            return True
        
        # Define callback type
        enum_func = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        cb = enum_func(enum_callback)
        
        # Enumerate all windows
        user32.EnumWindows(cb, 0)
        
        return found_hwnd[0]

    def _embed_window_safe(self, parent_hwnd: int, child_hwnd: int, tile_id: str) -> bool:
        """Safe embedding met error recovery"""
        import ctypes
        from ctypes import wintypes
        
        try:
            # 1. Get child window class info
            if not ctypes.windll.user32.IsWindow(child_hwnd):
                logger.error(f"Child window {child_hwnd} doesn't exist")
                return False
            
            # 2. Store original window style for restore
            GWL_STYLE = -16
            original_style = ctypes.windll.user32.GetWindowLong(child_hwnd, GWL_STYLE)
            
            # 3. Set child window to be child of parent
            WS_CHILD = 0x40000000
            WS_VISIBLE = 0x10000000
            
            new_style = (original_style & ~0x00C00000) | WS_CHILD | WS_VISIBLE
            ctypes.windll.user32.SetWindowLong(child_hwnd, GWL_STYLE, new_style)
            
            # 4. Set parent window
            ctypes.windll.user32.SetParent(child_hwnd, parent_hwnd)
            
            # 5. Resize to fit parent
            parent_rect = wintypes.RECT()
            ctypes.windll.user32.GetClientRect(parent_hwnd, ctypes.byref(parent_rect))
            ctypes.windll.user32.MoveWindow(
                child_hwnd,
                0, 0,
                parent_rect.right - parent_rect.left,
                parent_rect.bottom - parent_rect.top,
                True
            )
            
            # 6. Bring to front
            ctypes.windll.user32.BringWindowToTop(child_hwnd)
            ctypes.windll.user32.SetFocus(child_hwnd)
            
            logger.info(f"Embedded {child_hwnd} into {parent_hwnd}")
            return True
            
        except Exception as e:
            logger.error(f"Embed failed: {e}", exc_info=True)
            return False

    def _release_window_safe(self, parent_hwnd: int, child_hwnd: int, tile_id: str):
        """Safe release met error recovery"""
        import ctypes
        from ctypes import wintypes
        
        try:
            # Check if window still exists
            if not ctypes.windll.user32.IsWindow(child_hwnd):
                logger.warning(f"Child window {child_hwnd} already gone")
                return
            
            # 1. Restore original style (make it standalone)
            GWL_STYLE = -16
            GWL_EXSTYLE = -20
            WS_OVERLAPPEDWINDOW = 0x00CF0000
            WS_EX_APPWINDOW = 0x00040000
            WS_EX_TOOLWINDOW = 0x00000080
            
            ctypes.windll.user32.SetWindowLong(child_hwnd, GWL_STYLE, WS_OVERLAPPEDWINDOW)

            ex_style = ctypes.windll.user32.GetWindowLong(child_hwnd, GWL_EXSTYLE)
            new_ex_style = (ex_style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
            ctypes.windll.user32.SetWindowLong(child_hwnd, GWL_EXSTYLE, new_ex_style)
            
            # 2. Remove from parent
            ctypes.windll.user32.SetParent(child_hwnd, 0)
            
            # 3. Get screen dimensions
            screen_width = ctypes.windll.user32.GetSystemMetrics(0)
            screen_height = ctypes.windll.user32.GetSystemMetrics(1)
            
            # Calculate 80% size
            width = int(screen_width * 0.8)
            height = int(screen_height * 0.8)
            x = int(screen_width * 0.1)
            y = int(screen_height * 0.1)
            
            # 4. Reposition to screen with large size
            ctypes.windll.user32.SetWindowPos(
                child_hwnd,
                0,
                x, y,
                width, height,
                0x0040  # SWP_SHOWWINDOW
            )
            
            # 5. Show window
            SW_SHOW = 5
            ctypes.windll.user32.ShowWindow(child_hwnd, SW_SHOW)
            
            # 6. Bring to front
            ctypes.windll.user32.BringWindowToTop(child_hwnd)
            ctypes.windll.user32.SetForegroundWindow(child_hwnd)
            
            logger.info(f"Released {child_hwnd} from {parent_hwnd}")
            
        except Exception as e:
            logger.error(f"Release failed: {e}", exc_info=True)

    def run(self):
        """Main thread loop - verwerkt operaties sequentieel"""
        self._running = True
        while self._running:
            if self._operation_queue:
                op = self._operation_queue.pop(0)
                
                if op['operation'] == 'EMBED':
                    self._do_embed(
                        op['tile_id'],
                        op['parent_hwnd'],
                        op['search_pattern'],
                        op['timeout']
                    )
                elif op['operation'] == 'RELEASE':
                    self._do_release(op['tile_id'])
            
            time.sleep(0.1)
    
    def stop(self):
        """Graceful shutdown"""
        self._running = False
        self.wait()

    def _get_process_name(self, hwnd: int) -> str:
        """Get process name van window"""
        import ctypes
        from ctypes import wintypes
        import os
        
        try:
            # Get process ID
            pid = wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            
            if not pid.value:
                return "Unknown"
            
            # Get process handle
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value
            )
            
            if not handle:
                return "Unknown"
            
            # Get executable path
            MAX_PATH = 260
            buffer = ctypes.create_unicode_buffer(MAX_PATH)
            length = ctypes.windll.kernel32.GetModuleFileNameExW(
                handle, None, buffer, MAX_PATH
            )
            
            ctypes.windll.kernel32.CloseHandle(handle)
            
            if length:
                return os.path.basename(buffer.value)
            return "Unknown"
            
        except Exception as e:
            logger.warning(f"Could not get process name: {e}")
            return "Unknown"

    def _get_window_title(self, hwnd: int) -> str:
        """Get window title"""
        from ctypes import wintypes
        
        try:
            user32 = ctypes.windll.user32
            user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
            user32.GetWindowTextLengthW.restype = wintypes.INT
            user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, wintypes.INT]
            user32.GetWindowTextW.restype = wintypes.INT
            
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return ""
            
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            return buf.value
            
        except Exception as e:
            logger.warning(f"Could not get window title: {e}")
            return ""