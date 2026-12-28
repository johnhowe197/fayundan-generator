# -*- mode: python ; coding: utf-8 -*-
# v2.8.4 打包配置 - onedir模式（EXE + _internal 目录）
#
# 说明：config 目录随包打进 _MEIPASS（onedir 下为 _internal/config）作为
# "出厂默认配置"（只读）。运行时用户修改的发运主体/预设会写入可写数据目录
# （EXE 所在目录 config/，不可写时回退 %APPDATA%\ShippingOrderGenerator），
# 首次运行自动从包内出厂配置播种。
#
# 构建：pyinstaller "_local/packaging/发运单生成器v2.8.4-onedir.spec"

import os

# PyInstaller 6.x 中 spec 内相对路径基于 spec 所在目录解析：
# 统一以项目根（spec 的上两级目录）为基准，保证从任意 CWD 运行都可找到入口与配置。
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
    [],
    exclude_binaries=True,          # 关键：二进制交给 COLLECT
    name='ShippingOrderGenerator',  # 固定主程序名，覆盖升级后任务栏快捷方式持续有效
    icon=os.path.join(ROOT, 'assets', 'app.ico'),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                      # 关闭 UPX，避免 Qt5 DLL 加载失败与杀软误报
    upx_exclude=[],
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    [],
    strip=False,
    upx=False,
    upx_exclude=[],
    name=f'ShippingOrderGenerator{VERSION}',
)
