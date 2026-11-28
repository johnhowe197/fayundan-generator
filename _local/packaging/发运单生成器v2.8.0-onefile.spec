# -*- mode: python ; coding: utf-8 -*-
# v2.8.0 打包配置 - onefile 模式（单文件 EXE）
#
# 说明：config 与 assets 打进 _MEIPASS；运行时用户数据写入可写目录
# （EXE 同目录可写优先，否则 %APPDATA%\ShippingOrderGenerator）。
# 单文件每次启动解压到临时目录，启动较慢；需要更快启动请用 onedir/安装包。
#
# 构建：pyinstaller "_local/packaging/发运单生成器v2.8.0-onefile.spec"

import os

# PyInstaller 6.x 中 spec 内相对路径基于 spec 所在目录解析
ROOT = os.path.join(SPECPATH, '..', '..')

# 单一版本来源：读取项目根 version.py 的 APP_VERSION
_ns = {}
with open(os.path.join(ROOT, 'version.py'), encoding='utf-8') as f:
    exec(f.read(), _ns)
VERSION = _ns['APP_VERSION']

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
    name=f'ShippingOrderGenerator{VERSION}',
    icon=os.path.join(ROOT, 'assets', 'app.ico'),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                      # 关闭 UPX，避免单文件解压后 Qt DLL 加载失败与杀软误报
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
