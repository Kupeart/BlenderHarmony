"""Desktop-window helpers for the add-on's pop-up windows (2026-12-02): Blender's Python can't keep a window on
top or give it a size, so on X11 (the user's KDE session) we ask the window manager directly through libX11:
_NET_WM_STATE_ABOVE (always on top - minimizing / closing still work) and a move+resize to the remembered
place. Everything here fails quietly (Wayland, no libX11): the window then just opens the normal way."""
import ctypes
import ctypes.util
import os

_x = {"lib": None, "dpy": None, "tried": False}


class _ClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong),
                ("format", ctypes.c_int), ("data", ctypes.c_long * 5)]


class _XEvent(ctypes.Union):
    _fields_ = [("xclient", _ClientMessage), ("pad", ctypes.c_long * 24)]


class _Attrs(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("border_width", ctypes.c_int), ("depth", ctypes.c_int), ("visual", ctypes.c_void_p),
                ("root", ctypes.c_ulong), ("class_", ctypes.c_int), ("bit_gravity", ctypes.c_int),
                ("win_gravity", ctypes.c_int), ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong),
                ("backing_pixel", ctypes.c_ulong), ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong),
                ("map_installed", ctypes.c_int), ("map_state", ctypes.c_int), ("all_event_masks", ctypes.c_long),
                ("your_event_mask", ctypes.c_long), ("do_not_propagate_mask", ctypes.c_long),
                ("override_redirect", ctypes.c_int), ("screen", ctypes.c_void_p)]


def _lib():
    if _x["tried"]:
        return _x["lib"], _x["dpy"]
    _x["tried"] = True
    if not os.environ.get("DISPLAY") or os.environ.get("XDG_SESSION_TYPE") == "wayland" and \
            os.environ.get("WAYLAND_DISPLAY"):
        return None, None
    try:
        x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XInternAtom.restype = ctypes.c_ulong
        x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long,
                                         ctypes.c_long, ctypes.c_int, ctypes.c_ulong,
                                         ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
                                         ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                                         ctypes.POINTER(ctypes.c_void_p)]
        x.XFree.argtypes = [ctypes.c_void_p]
        x.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long,
                                 ctypes.POINTER(_XEvent)]
        x.XMoveResizeWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_uint, ctypes.c_uint]
        x.XFlush.argtypes = [ctypes.c_void_p]
        x.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_Attrs)]
        x.XTranslateCoordinates.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int,
                                            ctypes.c_int, ctypes.POINTER(ctypes.c_int),
                                            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong)]
        d = x.XOpenDisplay(None)
        if not d:
            return None, None
        _x["lib"], _x["dpy"] = x, d
    except Exception:                                    # noqa: BLE001
        return None, None
    return _x["lib"], _x["dpy"]


def available():
    return _lib()[0] is not None


def _atom(name):
    x, d = _lib()
    return x.XInternAtom(d, name.encode(), 0)


def _prop_longs(w, name):
    x, d = _lib()
    t, f = ctypes.c_ulong(), ctypes.c_int()
    n, after = ctypes.c_ulong(), ctypes.c_ulong()
    data = ctypes.c_void_p()
    ok = x.XGetWindowProperty(d, w, _atom(name), 0, 4096, 0, 0, ctypes.byref(t), ctypes.byref(f),
                              ctypes.byref(n), ctypes.byref(after), ctypes.byref(data))
    if ok != 0 or not data.value:
        return []
    try:
        if f.value != 32:
            return []
        arr = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
        return [arr[i] for i in range(n.value)]
    finally:
        x.XFree(data)


def our_windows():
    """the desktop windows of this Blender (by _NET_WM_PID)"""
    x, d = _lib()
    if x is None:
        return []
    pid = os.getpid()
    out = []
    for w in _prop_longs(x.XDefaultRootWindow(d), "_NET_CLIENT_LIST"):
        p = _prop_longs(w, "_NET_WM_PID")
        if p and p[0] == pid:
            out.append(w)
    return out


def set_above(w, on=True):
    x, d = _lib()
    if x is None:
        return False
    ev = _XEvent()
    ev.xclient.type = 33                                 # ClientMessage
    ev.xclient.send_event = 1
    ev.xclient.window = w
    ev.xclient.message_type = _atom("_NET_WM_STATE")
    ev.xclient.format = 32
    ev.xclient.data[0] = 1 if on else 0                  # _NET_WM_STATE_ADD / REMOVE
    ev.xclient.data[1] = _atom("_NET_WM_STATE_ABOVE")
    ev.xclient.data[2] = 0
    ev.xclient.data[3] = 1                               # (a normal application)
    mask = (1 << 19) | (1 << 20)                         # SubstructureNotify | SubstructureRedirect
    x.XSendEvent(d, x.XDefaultRootWindow(d), 0, mask, ctypes.byref(ev))
    x.XFlush(d)
    return True


def is_above(w):
    return _atom("_NET_WM_STATE_ABOVE") in _prop_longs(w, "_NET_WM_STATE") if available() else False


def geometry(w):
    """(x, y, width, height) of the window's inside, in screen pixels"""
    x, d = _lib()
    if x is None:
        return None
    a = _Attrs()
    if not x.XGetWindowAttributes(d, w, ctypes.byref(a)):
        return None
    rx, ry, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
    x.XTranslateCoordinates(d, w, x.XDefaultRootWindow(d), 0, 0, ctypes.byref(rx), ctypes.byref(ry),
                            ctypes.byref(child))
    return rx.value, ry.value, a.width, a.height


def move_resize(w, gx, gy, gw, gh):
    x, d = _lib()
    if x is None:
        return False
    x.XMoveResizeWindow(d, w, int(gx), int(gy), max(120, int(gw)), max(90, int(gh)))
    x.XFlush(d)
    return True
