# -*- coding: utf-8 -*-
"""Иконки окон и exe: HICON -> QImage, кэш. Только Windows."""
from __future__ import annotations

import ctypes
import logging

from PySide6.QtGui import QImage

from . import _api as w

log = logging.getLogger("ayda.icons")

# Ключ (hwnd, hicon): дескриптор иконки может быть переиспользован другим окном
_by_handle: dict[tuple[int, int], QImage] = {}
_by_exe: dict[tuple[str, int], QImage | None] = {}


def hicon_to_qimage(hicon: int) -> QImage | None:
    """Преобразует HICON в QImage (ARGB32) с учётом альфа-канала или маски."""
    ii = w.ICONINFO()
    if not w.GetIconInfo(hicon, ctypes.byref(ii)):
        return None
    try:
        if not ii.hbmColor:  # монохромные иконки — редкость, пропускаем
            return None
        bm = w.BITMAP()
        if not w.GetObjectW(ii.hbmColor, ctypes.sizeof(bm), ctypes.byref(bm)):
            return None
        width, height = bm.bmWidth, bm.bmHeight
        if width <= 0 or height <= 0:
            return None
        hdc = w.GetDC(None)
        try:
            def bits(hbm):
                bmi = w.BITMAPINFO()
                h = bmi.bmiHeader
                h.biSize = ctypes.sizeof(w.BITMAPINFOHEADER)
                h.biWidth = width
                h.biHeight = -height  # строки сверху вниз
                h.biPlanes = 1
                h.biBitCount = 32
                h.biCompression = w.BI_RGB
                buf = (ctypes.c_ubyte * (width * height * 4))()
                if not w.GetDIBits(hdc, hbm, 0, height, buf, ctypes.byref(bmi), w.DIB_RGB_COLORS):
                    return None
                return bytearray(buf)

            data = bits(ii.hbmColor)
            if data is None:
                return None
            if not any(data[3::4]):
                # Нет альфа-канала: прозрачность берём из маски (белое = прозрачно)
                mask = bits(ii.hbmMask) if ii.hbmMask else None
                if mask is not None:
                    data[3::4] = bytes(0 if m else 255 for m in mask[0::4])
                else:
                    data[3::4] = b"\xff" * (width * height)
        finally:
            w.ReleaseDC(None, hdc)
        # BGRA в памяти == QImage.Format_ARGB32 на little-endian
        return QImage(bytes(data), width, height, width * 4, QImage.Format.Format_ARGB32).copy()
    finally:
        if ii.hbmColor:
            w.DeleteObject(ii.hbmColor)
        if ii.hbmMask:
            w.DeleteObject(ii.hbmMask)


def _window_hicon(hwnd: int, big: bool) -> int:
    order = (w.ICON_BIG, w.ICON_SMALL2, w.ICON_SMALL) if big else (w.ICON_SMALL2, w.ICON_SMALL, w.ICON_BIG)
    res = w.ULONG_PTR(0)
    for kind in order:
        res.value = 0
        ok = w.SendMessageTimeoutW(hwnd, w.WM_GETICON, kind, 0,
                                   w.SMTO_ABORTIFHUNG | w.SMTO_BLOCK, 40, ctypes.byref(res))
        if ok and res.value:
            return res.value
    for idx in ((w.GCLP_HICON, w.GCLP_HICONSM) if big else (w.GCLP_HICONSM, w.GCLP_HICON)):
        v = w.GetClassLongPtrW(hwnd, idx)
        if v:
            return v
    return 0


def exe_icon(path: str, size: int) -> QImage | None:
    """Иконка exe нужного размера (с кэшем)."""
    if not path:
        return None
    key = (path.lower(), size)
    if key in _by_exe:
        return _by_exe[key]
    img = None
    hicon = w.HICON()
    icon_id = w.UINT()
    try:
        n = w.PrivateExtractIconsW(path, 0, size, size, ctypes.byref(hicon), ctypes.byref(icon_id), 1, 0)
        if n and n != 0xFFFFFFFF and hicon.value:
            img = hicon_to_qimage(hicon.value)
            w.DestroyIcon(hicon)
    except OSError as e:
        log.debug("PrivateExtractIconsW(%s): %s", path, e)
    if img is None:
        info = w.SHFILEINFOW()
        flags = w.SHGFI_ICON | (w.SHGFI_LARGEICON if size > 16 else w.SHGFI_SMALLICON)
        if w.SHGetFileInfoW(path, 0, ctypes.byref(info), ctypes.sizeof(info), flags) and info.hIcon:
            img = hicon_to_qimage(info.hIcon)
            w.DestroyIcon(info.hIcon)
    _by_exe[key] = img
    return img


def app_icon(exe_path: str, size: int) -> QImage | None:
    """Иконка программы без окна (не запущенное избранное)."""
    return exe_icon(exe_path, size)


def window_icon(hwnd: int, exe_path: str, size: int) -> QImage | None:
    """Иконка окна. Для больших размеров сначала пробуем иконку exe (она чётче)."""
    if size > 32 and not _generic_host(exe_path):
        img = exe_icon(exe_path, size)
        if img is not None:
            return img
    hicon = _window_hicon(hwnd, big=size > 16)
    if hicon:
        key = (hwnd, hicon)
        img = _by_handle.get(key)
        if img is None:
            img = hicon_to_qimage(hicon)
            if img is not None:
                _by_handle[key] = img
                if len(_by_handle) > 2000:
                    _by_handle.clear()
        if img is not None:
            if img.width() < size and not _generic_host(exe_path):
                # Значок окна мельче нужного — берём из exe нужного размера (иначе он растянется)
                big = exe_icon(exe_path, size)
                if big is not None and big.width() > img.width():
                    return big
            return img
    return exe_icon(exe_path, size)


def _generic_host(exe_path: str) -> bool:
    """Exe-«оболочки», чей значок не совпадает со значком окна (приложения Магазина)."""
    return (exe_path or "").lower().endswith(("applicationframehost.exe", "\\explorer.exe"))
