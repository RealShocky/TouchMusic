"""Keep the owned native editor's Windows title bar inside the work area."""
import os


def editor_position(rect, work):
    left, top, right, bottom = rect
    x0, y0, x1, y1 = work
    if left >= x0 and top >= y0 and right <= x1 and bottom <= y1:
        return left, top
    width, height = right-left, bottom-top
    return max(x0, x0+(x1-x0-width)//2), max(y0, y0+(y1-y0-height)//2)


def position_native_editor(title):
    if os.name != 'nt':
        return {'platform_positioning': 'Not Windows'}
    import ctypes
    from ctypes import wintypes as w
    user = ctypes.WinDLL('user32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    class MonitorInfo(ctypes.Structure):
        _fields_ = [('size', w.DWORD), ('monitor', w.RECT), ('work', w.RECT), ('flags', w.DWORD)]
    user.EnumThreadWindows.argtypes = [w.DWORD, callback_type, w.LPARAM]
    user.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    user.IsWindowVisible.argtypes = [w.HWND]
    user.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    user.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
    user.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
    user.MonitorFromWindow.restype = w.HANDLE
    user.GetMonitorInfoW.argtypes = [w.HANDLE, ctypes.POINTER(MonitorInfo)]
    user.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
    user.SetWindowTextW.argtypes = [w.HWND, w.LPCWSTR]
    found = []
    def visit(handle, unused):
        text = ctypes.create_unicode_buffer(256)
        user.GetWindowTextW(handle, text, len(text))
        pid = w.DWORD()
        user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        if text.value == 'Pedalboard' and user.IsWindowVisible(handle) and pid.value == kernel.GetCurrentProcessId():
            found.append(handle)
        return True
    # Only the worker's current GUI thread, never unrelated desktop windows.
    user.EnumThreadWindows(kernel.GetCurrentThreadId(), callback_type(visit), 0)
    if not found:
        return None
    handle = found[0]
    rect = w.RECT()
    if not user.GetWindowRect(handle, ctypes.byref(rect)):
        raise ctypes.WinError(ctypes.get_last_error())
    before = [rect.left, rect.top, rect.right, rect.bottom]
    info = MonitorInfo()
    info.size = ctypes.sizeof(info)
    if not user.GetMonitorInfoW(user.MonitorFromWindow(handle, 2), ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    work = [info.work.left, info.work.top, info.work.right, info.work.bottom]
    x, y = editor_position(before, work)
    if not user.SetWindowPos(handle, None, x, y, 0, 0, 0x0015):  # no resize, z-order or activation change
        raise ctypes.WinError(ctypes.get_last_error())
    user.SetWindowTextW(handle, title)
    user.GetWindowRect(handle, ctypes.byref(rect))
    return {'before': before, 'after': [rect.left, rect.top, rect.right, rect.bottom],
            'work_area': work, 'title': title}


class EditorCloseEvent:
    def __init__(self, event, title, positioner=position_native_editor):
        self.event, self.title, self.positioner = event, title, positioner
        self.placement = None

    def is_set(self):
        if self.event.is_set():
            return True
        if self.placement is None:
            try:
                self.placement = self.positioner(self.title)
            except Exception as exc:
                self.placement = {'position_error': str(exc)}
        return self.event.is_set()
