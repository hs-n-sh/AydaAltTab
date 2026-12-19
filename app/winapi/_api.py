# -*- coding: utf-8 -*-
"""Привязки ctypes к нужным функциям Win32 (только Windows).

Для всех функций задаются argtypes/restype: без этого на 64-битной системе
дескрипторы обрезаются до 32 бит.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
ntdll = ctypes.WinDLL("ntdll")
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

IS_64 = ctypes.sizeof(ctypes.c_void_p) == 8
LRESULT = ctypes.c_ssize_t
LONG_PTR = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
HANDLE = wt.HANDLE

WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

# --- константы ---------------------------------------------------------------
GW_OWNER = 4
GWL_STYLE = -16
GWL_EXSTYLE = -20
GA_ROOTOWNER = 3
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_CHILD = 0x40000000

WM_GETICON = 0x007F
WM_CLOSE = 0x0010
WM_HOTKEY = 0x0312
ICON_SMALL = 0
ICON_BIG = 1
ICON_SMALL2 = 2
GCLP_HICON = -14
GCLP_HICONSM = -34
SMTO_ABORTIFHUNG = 0x0002
SMTO_BLOCK = 0x0001

SW_RESTORE = 9
SW_SHOW = 5
SW_MINIMIZE = 6
SW_SHOWNOACTIVATE = 4
SW_SHOWMINNOACTIVE = 7
SW_SHOWMAXIMIZED = 3
SW_SHOWMINIMIZED = 2
WPF_RESTORETOMAXIMIZED = 0x0002
WS_CAPTION = 0x00C00000
MONITOR_DEFAULTTONEAREST = 2
ASFW_ANY = 0xFFFFFFFF
SW_MAXIMIZE = 3
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION_CLASS = 20
SEE_MASK_INVOKEIDLIST = 0x0000000C
PW_RENDERFULLCONTENT = 0x00000002
DWMWA_EXTENDED_FRAME_BOUNDS = 9
SRCCOPY = 0x00CC0020

HWND_TOP = 0
HWND_BOTTOM = 1
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_NOOWNERZORDER = 0x0200

VK_MENU = 0x12
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_TERMINATE = 0x0001
TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
ERROR_ACCESS_DENIED = 5
ERROR_ALREADY_EXISTS = 183

DWMWA_CLOAKED = 14
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2

DIB_RGB_COLORS = 0
BI_RGB = 0

SHGFI_ICON = 0x000000100
SHGFI_LARGEICON = 0x000000000
SHGFI_SMALLICON = 0x000000001

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000


# --- структуры ---------------------------------------------------------------
class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wt.BOOL), ("xHotspot", wt.DWORD), ("yHotspot", wt.DWORD),
                ("hbmMask", wt.HBITMAP), ("hbmColor", wt.HBITMAP)]


class BITMAP(ctypes.Structure):
    _fields_ = [("bmType", wt.LONG), ("bmWidth", wt.LONG), ("bmHeight", wt.LONG),
                ("bmWidthBytes", wt.LONG), ("bmPlanes", wt.WORD), ("bmBitsPixel", wt.WORD),
                ("bmBits", wt.LPVOID)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wt.DWORD), ("dwHighDateTime", wt.DWORD)]

    @property
    def value(self) -> int:
        return (self.dwHighDateTime << 32) | self.dwLowDateTime


class SHFILEINFOW(ctypes.Structure):
    _fields_ = [("hIcon", wt.HICON), ("iIcon", ctypes.c_int), ("dwAttributes", wt.DWORD),
                ("szDisplayName", wt.WCHAR * 260), ("szTypeName", wt.WCHAR * 80)]


class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]

    def tuple(self) -> tuple[int, int, int, int]:
        return self.left, self.top, self.right, self.bottom


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT),
                ("ptMinPosition", wt.POINT), ("ptMaxPosition", wt.POINT),
                ("rcNormalPosition", RECT)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", wt.DWORD)]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ULONG_PTR), ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", wt.LONG), ("dwFlags", wt.DWORD), ("szExeFile", wt.WCHAR * 260)]


class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wt.HWND),
                ("lpVerb", wt.LPCWSTR), ("lpFile", wt.LPCWSTR), ("lpParameters", wt.LPCWSTR),
                ("lpDirectory", wt.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wt.HINSTANCE),
                ("lpIDList", wt.LPVOID), ("lpClass", wt.LPCWSTR), ("hkeyClass", wt.HKEY),
                ("dwHotKey", wt.DWORD), ("hIconOrMonitor", wt.HANDLE), ("hProcess", wt.HANDLE)]


MONITORENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(RECT), wt.LPARAM)


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wt.HWND), ("message", wt.UINT), ("wParam", wt.WPARAM),
                ("lParam", wt.LPARAM), ("time", wt.DWORD), ("pt", wt.POINT)]


def _f(dll, name, restype, *argtypes):
    fn = getattr(dll, name)
    fn.restype = restype
    fn.argtypes = list(argtypes)
    return fn


# --- user32 ------------------------------------------------------------------
EnumWindows = _f(user32, "EnumWindows", wt.BOOL, WNDENUMPROC, wt.LPARAM)
EnumChildWindows = _f(user32, "EnumChildWindows", wt.BOOL, wt.HWND, WNDENUMPROC, wt.LPARAM)
IsWindow = _f(user32, "IsWindow", wt.BOOL, wt.HWND)
IsWindowVisible = _f(user32, "IsWindowVisible", wt.BOOL, wt.HWND)
IsIconic = _f(user32, "IsIconic", wt.BOOL, wt.HWND)
IsZoomed = _f(user32, "IsZoomed", wt.BOOL, wt.HWND)
IsHungAppWindow = _f(user32, "IsHungAppWindow", wt.BOOL, wt.HWND)
GetWindowTextLengthW = _f(user32, "GetWindowTextLengthW", ctypes.c_int, wt.HWND)
GetWindowTextW = _f(user32, "GetWindowTextW", ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
GetClassNameW = _f(user32, "GetClassNameW", ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int)
GetWindowThreadProcessId = _f(user32, "GetWindowThreadProcessId", wt.DWORD, wt.HWND,
                              ctypes.POINTER(wt.DWORD))
GetWindow = _f(user32, "GetWindow", wt.HWND, wt.HWND, wt.UINT)
GetAncestor = _f(user32, "GetAncestor", wt.HWND, wt.HWND, wt.UINT)
if IS_64:
    GetWindowLongPtrW = _f(user32, "GetWindowLongPtrW", LONG_PTR, wt.HWND, ctypes.c_int)
    SetWindowLongPtrW = _f(user32, "SetWindowLongPtrW", LONG_PTR, wt.HWND, ctypes.c_int, LONG_PTR)
    GetClassLongPtrW = _f(user32, "GetClassLongPtrW", ULONG_PTR, wt.HWND, ctypes.c_int)
else:  # pragma: no cover — 32-битный Python
    GetWindowLongPtrW = _f(user32, "GetWindowLongW", LONG_PTR, wt.HWND, ctypes.c_int)
    SetWindowLongPtrW = _f(user32, "SetWindowLongW", LONG_PTR, wt.HWND, ctypes.c_int, LONG_PTR)
    GetClassLongPtrW = _f(user32, "GetClassLongW", ULONG_PTR, wt.HWND, ctypes.c_int)
SendMessageTimeoutW = _f(user32, "SendMessageTimeoutW", LRESULT, wt.HWND, wt.UINT, wt.WPARAM,
                         wt.LPARAM, wt.UINT, wt.UINT, ctypes.POINTER(ULONG_PTR))
PostMessageW = _f(user32, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
GetForegroundWindow = _f(user32, "GetForegroundWindow", wt.HWND)
SetForegroundWindow = _f(user32, "SetForegroundWindow", wt.BOOL, wt.HWND)
BringWindowToTop = _f(user32, "BringWindowToTop", wt.BOOL, wt.HWND)
ShowWindow = _f(user32, "ShowWindow", wt.BOOL, wt.HWND, ctypes.c_int)
SetWindowPos = _f(user32, "SetWindowPos", wt.BOOL, wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                  ctypes.c_int, ctypes.c_int, wt.UINT)
GetWindowRect = _f(user32, "GetWindowRect", wt.BOOL, wt.HWND, ctypes.POINTER(RECT))
GetWindowPlacement = _f(user32, "GetWindowPlacement", wt.BOOL, wt.HWND, ctypes.POINTER(WINDOWPLACEMENT))
SetWindowPlacement = _f(user32, "SetWindowPlacement", wt.BOOL, wt.HWND, ctypes.POINTER(WINDOWPLACEMENT))
MonitorFromWindow = _f(user32, "MonitorFromWindow", wt.HMONITOR, wt.HWND, wt.DWORD)
GetMonitorInfoW = _f(user32, "GetMonitorInfoW", wt.BOOL, wt.HMONITOR, ctypes.POINTER(MONITORINFO))
EnumDisplayMonitors = _f(user32, "EnumDisplayMonitors", wt.BOOL, wt.HDC, wt.LPVOID, MONITORENUMPROC, wt.LPARAM)
PrintWindow = _f(user32, "PrintWindow", wt.BOOL, wt.HWND, wt.HDC, wt.UINT)
AttachThreadInput = _f(user32, "AttachThreadInput", wt.BOOL, wt.DWORD, wt.DWORD, wt.BOOL)
AllowSetForegroundWindow = _f(user32, "AllowSetForegroundWindow", wt.BOOL, wt.DWORD)
keybd_event = _f(user32, "keybd_event", None, wt.BYTE, wt.BYTE, wt.DWORD, ULONG_PTR)
GetDC = _f(user32, "GetDC", wt.HDC, wt.HWND)
ReleaseDC = _f(user32, "ReleaseDC", ctypes.c_int, wt.HWND, wt.HDC)
GetIconInfo = _f(user32, "GetIconInfo", wt.BOOL, wt.HICON, ctypes.POINTER(ICONINFO))
DestroyIcon = _f(user32, "DestroyIcon", wt.BOOL, wt.HICON)
PrivateExtractIconsW = _f(user32, "PrivateExtractIconsW", wt.UINT, wt.LPCWSTR, ctypes.c_int,
                          ctypes.c_int, ctypes.c_int, ctypes.POINTER(wt.HICON),
                          ctypes.POINTER(wt.UINT), wt.UINT, wt.UINT)
RegisterHotKey = _f(user32, "RegisterHotKey", wt.BOOL, wt.HWND, ctypes.c_int, wt.UINT, wt.UINT)
UnregisterHotKey = _f(user32, "UnregisterHotKey", wt.BOOL, wt.HWND, ctypes.c_int)

# --- kernel32 ----------------------------------------------------------------
GetCurrentThreadId = _f(kernel32, "GetCurrentThreadId", wt.DWORD)
GetCurrentProcessId = _f(kernel32, "GetCurrentProcessId", wt.DWORD)
OpenProcess = _f(kernel32, "OpenProcess", HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
CloseHandle = _f(kernel32, "CloseHandle", wt.BOOL, HANDLE)
QueryFullProcessImageNameW = _f(kernel32, "QueryFullProcessImageNameW", wt.BOOL, HANDLE,
                                wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD))
GetProcessTimes = _f(kernel32, "GetProcessTimes", wt.BOOL, HANDLE, ctypes.POINTER(FILETIME),
                     ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME))
# Windows 8+: идентификатор приложения Магазина (AUMID) процесса
GetApplicationUserModelId = _f(kernel32, "GetApplicationUserModelId", ctypes.c_long, HANDLE,
                               ctypes.POINTER(wt.UINT), wt.LPWSTR)
CreateToolhelp32Snapshot = _f(kernel32, "CreateToolhelp32Snapshot", HANDLE, wt.DWORD, wt.DWORD)
Process32FirstW = _f(kernel32, "Process32FirstW", wt.BOOL, HANDLE, ctypes.POINTER(PROCESSENTRY32W))
Process32NextW = _f(kernel32, "Process32NextW", wt.BOOL, HANDLE, ctypes.POINTER(PROCESSENTRY32W))
TerminateProcess = _f(kernel32, "TerminateProcess", wt.BOOL, HANDLE, wt.UINT)
CreateMutexW = _f(kernel32, "CreateMutexW", HANDLE, wt.LPVOID, wt.BOOL, wt.LPCWSTR)

# --- gdi32 -------------------------------------------------------------------
GetObjectW = _f(gdi32, "GetObjectW", ctypes.c_int, wt.HANDLE, ctypes.c_int, wt.LPVOID)
GetDIBits = _f(gdi32, "GetDIBits", ctypes.c_int, wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, wt.LPVOID,
               ctypes.POINTER(BITMAPINFO), wt.UINT)
CreateCompatibleDC = _f(gdi32, "CreateCompatibleDC", wt.HDC, wt.HDC)
CreateCompatibleBitmap = _f(gdi32, "CreateCompatibleBitmap", wt.HBITMAP, wt.HDC, ctypes.c_int, ctypes.c_int)
SelectObject = _f(gdi32, "SelectObject", wt.HGDIOBJ, wt.HDC, wt.HGDIOBJ)
DeleteDC = _f(gdi32, "DeleteDC", wt.BOOL, wt.HDC)
DeleteObject = _f(gdi32, "DeleteObject", wt.BOOL, wt.HANDLE)

# --- shell32 / dwmapi --------------------------------------------------------
SHGetFileInfoW = _f(shell32, "SHGetFileInfoW", ULONG_PTR, wt.LPCWSTR, wt.DWORD,
                    ctypes.POINTER(SHFILEINFOW), wt.UINT, wt.UINT)
ShellExecuteExW = _f(shell32, "ShellExecuteExW", wt.BOOL, ctypes.POINTER(SHELLEXECUTEINFOW))
OpenProcessToken = _f(advapi32, "OpenProcessToken", wt.BOOL, HANDLE, wt.DWORD, ctypes.POINTER(HANDLE))
GetTokenInformation = _f(advapi32, "GetTokenInformation", wt.BOOL, HANDLE, ctypes.c_int, wt.LPVOID,
                         wt.DWORD, ctypes.POINTER(wt.DWORD))
IsUserAnAdmin = _f(shell32, "IsUserAnAdmin", wt.BOOL)
ShellExecuteW = _f(shell32, "ShellExecuteW", wt.HINSTANCE, wt.HWND, wt.LPCWSTR, wt.LPCWSTR,
                   wt.LPCWSTR, wt.LPCWSTR, ctypes.c_int)
# Командная строка процесса (класс 60, Windows 8.1+)
NtQueryInformationProcess = _f(ntdll, "NtQueryInformationProcess", ctypes.c_long, HANDLE,
                               ctypes.c_int, wt.LPVOID, wt.ULONG, ctypes.POINTER(wt.ULONG))
DwmGetWindowAttribute = _f(dwmapi, "DwmGetWindowAttribute", ctypes.c_long, wt.HWND, wt.DWORD,
                           wt.LPVOID, wt.DWORD)
DwmSetWindowAttribute = _f(dwmapi, "DwmSetWindowAttribute", ctypes.c_long, wt.HWND, wt.DWORD,
                           wt.LPVOID, wt.DWORD)


# --- фон окна: размытие, Acrylic, Mica (этап M8) -------------------------------
class ACCENT_POLICY(ctypes.Structure):
    _fields_ = [("AccentState", ctypes.c_int), ("AccentFlags", ctypes.c_int),
                ("GradientColor", wt.DWORD), ("AnimationId", ctypes.c_int)]


class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [("Attribute", ctypes.c_int), ("Data", ctypes.c_void_p), ("SizeOfData", ctypes.c_size_t)]


class MARGINS(ctypes.Structure):
    _fields_ = [("cxLeftWidth", ctypes.c_int), ("cxRightWidth", ctypes.c_int),
                ("cyTopHeight", ctypes.c_int), ("cyBottomHeight", ctypes.c_int)]


WCA_ACCENT_POLICY = 19
ACCENT_DISABLED = 0
ACCENT_ENABLE_BLURBEHIND = 3
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMSBT_AUTO, DWMSBT_NONE, DWMSBT_MAINWINDOW, DWMSBT_TRANSIENTWINDOW = 0, 1, 2, 3

try:
    # Недокументированная функция (Windows 10 1803+); на старых системах её может не быть
    SetWindowCompositionAttribute = _f(user32, "SetWindowCompositionAttribute", wt.BOOL, wt.HWND,
                                       ctypes.POINTER(WINDOWCOMPOSITIONATTRIBDATA))
except AttributeError:
    SetWindowCompositionAttribute = None
DwmExtendFrameIntoClientArea = _f(dwmapi, "DwmExtendFrameIntoClientArea", ctypes.c_long, wt.HWND,
                                  ctypes.POINTER(MARGINS))


# --- низкоуровневый хук клавиатуры (этап M10) ----------------------------------
class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


LowLevelKeyboardProc = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
SetWindowsHookExW = _f(user32, "SetWindowsHookExW", wt.HHOOK, ctypes.c_int, LowLevelKeyboardProc,
                       wt.HINSTANCE, wt.DWORD)
CallNextHookEx = _f(user32, "CallNextHookEx", LRESULT, wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM)
UnhookWindowsHookEx = _f(user32, "UnhookWindowsHookEx", wt.BOOL, wt.HHOOK)
GetMessageW = _f(user32, "GetMessageW", wt.BOOL, ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
PostThreadMessageW = _f(user32, "PostThreadMessageW", wt.BOOL, wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM)
GetModuleHandleW = _f(kernel32, "GetModuleHandleW", wt.HMODULE, wt.LPCWSTR)


# --- трей и мышь (программы в трее) -------------------------------------------
FindWindowExW = _f(user32, "FindWindowExW", wt.HWND, wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR)
GetCursorPos = _f(user32, "GetCursorPos", wt.BOOL, ctypes.POINTER(wt.POINT))
SetCursorPos = _f(user32, "SetCursorPos", wt.BOOL, ctypes.c_int, ctypes.c_int)
mouse_event = _f(user32, "mouse_event", None, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, ULONG_PTR)

# --- миниатюры окон DWM (режим «меню сбоку») ----------------------------------
class DWM_THUMBNAIL_PROPERTIES(ctypes.Structure):
    _fields_ = [("dwFlags", wt.DWORD), ("rcDestination", RECT), ("rcSource", RECT),
                ("opacity", ctypes.c_ubyte), ("fVisible", wt.BOOL), ("fSourceClientAreaOnly", wt.BOOL)]


DWM_TNP_RECTDESTINATION, DWM_TNP_OPACITY, DWM_TNP_VISIBLE, DWM_TNP_SOURCECLIENTAREAONLY = 0x1, 0x4, 0x8, 0x10
HTHUMBNAIL = ctypes.c_void_p
DwmRegisterThumbnail = _f(dwmapi, "DwmRegisterThumbnail", ctypes.c_long, wt.HWND, wt.HWND,
                          ctypes.POINTER(HTHUMBNAIL))
DwmUnregisterThumbnail = _f(dwmapi, "DwmUnregisterThumbnail", ctypes.c_long, HTHUMBNAIL)
DwmUpdateThumbnailProperties = _f(dwmapi, "DwmUpdateThumbnailProperties", ctypes.c_long, HTHUMBNAIL,
                                  ctypes.POINTER(DWM_THUMBNAIL_PROPERTIES))
DwmQueryThumbnailSourceSize = _f(dwmapi, "DwmQueryThumbnailSourceSize", ctypes.c_long, HTHUMBNAIL,
                                 ctypes.POINTER(wt.SIZE))
