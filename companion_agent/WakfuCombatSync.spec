from pathlib import Path

root = Path(SPECPATH).resolve().parent
agent = root / "companion_agent"
icons = root / "assets" / "icones"

icon_files = [(str(path), "assets/icones") for path in sorted(icons.glob("*.png"))]
ico_path = icons / "iop.ico"
if ico_path.is_file():
    icon_files.append((str(ico_path), "assets/icones"))

a = Analysis(
    [str(agent / "agent_main.py")],
    pathex=[str(agent), str(root)],
    binaries=[],
    datas=icon_files,
    hiddenimports=[
        "runtime_helpers",
        "ui",
        "ui.theme",
        "ui.icons",
        "ui.widgets",
        "ui.toast",
        "ui.components",
        "ui.views_auth",
        "ui.views_dashboard",
    ],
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
    icon=str(ico_path) if ico_path.is_file() else None,
)
