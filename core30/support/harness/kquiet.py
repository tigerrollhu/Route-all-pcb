"""Import this before pcbnew in headless KiCad scripts.

KiCad's wx log shows modal message boxes ("Legacy zone fill strategy...", "Font 'Lato' not
found...") that block a headless script forever and pop up on the user's desktop.
Route all wx log output to stderr instead.

Linux box without a display (no DISPLAY / WAYLAND_DISPLAY): wx is not touched. wx.App() cannot
open a display there and may end the process; without a GUI there is no dialog to block on.
"""
import os

try:
    if os.name != "nt" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise ImportError("headless POSIX: no wx app")
    import wx

    _app = wx.App(False) if not wx.GetApp() else wx.GetApp()
    wx.Log.SetActiveTarget(wx.LogStderr())
    wx.Log.SetLogLevel(wx.LOG_Warning)
except Exception:  # wx missing (or headless POSIX): nothing to silence
    _app = None
