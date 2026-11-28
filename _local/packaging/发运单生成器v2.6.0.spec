# -*- mode: python ; coding: utf-8 -*-
# v2.6.0 打包配置 - onefile模式 + 精简依赖（排除不需要的大包）
#
# 说明：config 目录随包打进 _MEIPASS 作为"出厂默认配置"（只读）。
# 运行时用户修改的发运主体/预设会写入 EXE 所在目录的 config/
# （首次运行自动从包内出厂配置播种），程序退出后不再丢失。

import os

# PyInstaller 6.x 中 spec 内相对路径基于 spec 所在目录解析：
# 统一以项目根（spec 的上两级目录）为基准，保证从任意 CWD 运行都可找到入口与配置。
ROOT = os.path.join(SPECPATH, '..', '..')

a = Analysis(
    [os.path.join(ROOT, 'main.py')],
    pathex=[],
    binaries=[],
    datas=[(os.path.join(ROOT, 'config'), 'config'),
           (os.path.join(ROOT, 'assets'), 'assets')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['torch', 'torchvision', 'scipy', 'sklearn', 'numba', 'llvmlite', 'tensorflow', 'cv2', 'matplotlib', 'PIL', 'Pillow', 'tkinter', '_tkinter'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='ShippingOrderGenerator2.6.0',
    icon=os.path.join(ROOT, 'assets', 'app.ico'),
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
    entitlements_file=None,
)
