# PyInstaller spec for PrinterOfAs-Agent.exe (Windows 64-bit)
import os

ROOT = os.path.dirname(SPECPATH)
ICON_PATH = os.path.join(SPECPATH, 'app_icon.ico')

a = Analysis(
    [os.path.join(SPECPATH, 'main.py')],
    pathex=[ROOT],
    binaries=[],
    datas=[],
    hiddenimports=[
        'pystray._win32',
        'PIL._tkinter_finder',
        'win32timezone',
        'pypdfium2',
    ],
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
