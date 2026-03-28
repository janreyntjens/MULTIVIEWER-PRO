"""
Services module - Background workers and system integrations
"""

from .window_manager import NativeWindowManager, EmbedState, WindowHandle

__all__ = ['NativeWindowManager', 'EmbedState', 'WindowHandle']
