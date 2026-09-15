# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for FloatKlapper. Mirrors ../FloatCam.spec: one-file,
# windowed build. Unlike FloatCam nothing external (FFmpeg) is bundled.
#
# comtypes generates the UI Automation wrapper module on first use; doing it
# here at build time lets it be frozen into the executable so no runtime
# code generation is needed.

from PyInstaller.utils.hooks import collect_submodules

hidden = ["comtypes.stream"]
try:
    import comtypes.client

    comtypes.client.GetModule("UIAutomationCore.dll")
    hidden += collect_submodules("comtypes.gen")
except Exception as exc:  # noqa: BLE001
    print(f"WARNING: comtypes UIA wrapper not pre-generated ({exc}); "
          "browser tab detection will generate it at runtime.")

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=[],
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="FloatKlapper",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None
)
