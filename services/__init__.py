"""
Services module - Background workers and system integrations
"""

from .window_manager import NativeWindowManager, EmbedState, WindowHandle
from .plugin_manager import PluginManager, PluginInfo

__all__ = ['NativeWindowManager', 'EmbedState', 'WindowHandle', 'PluginManager', 'PluginInfo']
