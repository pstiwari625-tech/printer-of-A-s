# PyInstaller spec for PrinterOfAs-Agent.exe (Windows 64-bit)
import os
from PyInstaller.utils.hooks import collect_all

ROOT = os.path.dirname(SPECPATH)
ICON_PATH = os.path.join(SPECPATH, 'app_icon.ico')

extra_datas = []
extra_binaries = []
extra_hidden = [
    'pystray._win32',
    'PIL._tkinter_finder',
    'win32timezone',
    'pypdfium2',
]
for pkg in ('pypdfium2', 'pypdfium2_raw'):
    try:
        d, b, h = collect_all(pkg)
        extra_datas += d
        extra_binaries += b
        extra_hidden += h
    except Exception:
        pass

a = Analysis(
    [os.path.join(SPECPATH, 'main.py')],
    pathex=[ROOT],
    binaries=extra_binaries,
    datas=extra_datas,
    hiddenimports=extra_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='PrinterOfAs-Agent',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=ICON_PATH if os.path.exists(ICON_PATH) else None,
)
