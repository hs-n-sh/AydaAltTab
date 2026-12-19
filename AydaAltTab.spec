# -*- mode: python ; coding: utf-8 -*-
# Спецификация PyInstaller: портативная сборка «папкой».
# Библиотеки складываются в подпапку lib рядом с AydaAltTab.exe.
import os

DEBUG = os.environ.get("AYDA_DEBUG") == "1"

a = Analysis(
    ["AydaAltTab.py"],
    pathex=[],
    binaries=[],
    datas=[("assets/icon.ico", "assets")],
    hiddenimports=["comtypes.client", "comtypes.gen"],
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "pydoc_data", "test"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AydaAltTab",
    icon="assets/icon.ico",
    version="version_info.txt",
    console=DEBUG,
    debug=False,
    strip=False,
    upx=False,  # UPX усиливает ложные срабатывания антивирусов
    contents_directory="lib",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="AydaAltTab",
)
