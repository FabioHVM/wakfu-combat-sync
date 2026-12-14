from pathlib import Path

root = Path(SPECPATH).resolve().parent
agent = root / "companion_agent"
icons = root / "assets" / "icones"
icon_files = [(str(path), "assets/icones") for path in icons.glob("*.png")]

a = Analysis(
    [str(agent / "agent_main.py")],
    pathex=[str(agent), str(root)],
    binaries=[],
    datas=icon_files,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter.test"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="WakfuCombatSync",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
)