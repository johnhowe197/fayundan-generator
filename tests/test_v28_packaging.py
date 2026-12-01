# -*- coding: utf-8 -*-
"""
v2.8.0 打包改造回归测试

覆盖 _workspace/01_architect_plan.md 的打包改造方案：
- A. 可写目录选择：开发/EXE 可写/回退 APPDATA/临时目录兜底
- B. config、progress、日志同根，main.py 不再内联选择数据目录
- C. 模拟 onedir 布局的出厂配置播种（含同文件守卫）
- D. onedir/onefile spec 静态检查
- E. installer.iss 静态检查
- F. 版本唯一来源一致性

用法（无显示环境）：
    QT_QPA_PLATFORM=offscreen python -X utf8 tests/test_v28_packaging.py
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import sys
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

passed = 0
failed = 0


def check(name, cond, detail=''):
    global passed, failed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


from utils import helpers

# ==================== A. 可写目录选择 ====================
print("== A. 可写目录选择 ==")

check('A1 开发环境返回项目根', helpers.get_writable_app_dir() == ROOT,
      str(helpers.get_writable_app_dir()))

# A2 EXE 目录可写 -> 选 EXE 目录
with tempfile.TemporaryDirectory() as td:
    exe_dir = Path(td) / 'app'
    exe_dir.mkdir()
    appdata = Path(td) / 'roaming' / helpers.APP_DIR_NAME
    got = helpers._resolve_writable_app_dir(exe_dir, appdata)
    check('A2 可写时优先 EXE 目录', got == exe_dir, str(got))
    check('A2 探测不残留探针文件',
          not list(exe_dir.glob(helpers._PROBE_FILE_PREFIX + '*')))

# A3 EXE 目录不可写 -> 回退 APPDATA（用同名文件占位，稳定复现）
with tempfile.TemporaryDirectory() as td:
    blocked = Path(td) / 'app'
    blocked.write_text('x', encoding='utf-8')   # 路径被文件占用
    appdata = Path(td) / 'roaming' / helpers.APP_DIR_NAME
    got = helpers._resolve_writable_app_dir(blocked, appdata)
    check('A3 不可写时回退 APPDATA',
          got == appdata and appdata.is_dir(), str(got))

# A4 注入 probe 强制全失败 -> 临时目录兜底
got = helpers._resolve_writable_app_dir(Path('X:/nope'), Path('Y:/nope'),
                                        probe=lambda p: False)
check('A4 全失败兜底临时目录', got.name == helpers.APP_DIR_NAME, str(got))

check('A5 APPDATA 目录名为 ASCII',
      helpers._appdata_app_dir().name == 'ShippingOrderGenerator',
      helpers._appdata_app_dir().name)

helpers.reset_writable_app_dir_cache()
a = helpers.get_writable_app_dir()
b = helpers.get_writable_app_dir()
check('A6 目录结果进程内稳定', a == b, f'{a} vs {b}')


# ==================== B. 同根与 main.py 接入 ====================
print()
print("== B. 数据目录同根与 main.py 接入 ==")

from core.entity_config import EntityConfigManager
from core.progress_config import ProgressFileManager

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    orig = helpers.get_writable_app_dir
    helpers.get_writable_app_dir = lambda: tmp
    try:
        check('B1 配置目录位于可写根下',
              EntityConfigManager().config_dir == tmp / 'config',
              str(EntityConfigManager().config_dir))
        check('B2 进度目录位于可写根下',
              ProgressFileManager().progress_dir == tmp / 'progress',
              str(ProgressFileManager().progress_dir))
        check('B3 日志路径位于可写根下',
              helpers.get_log_file() == tmp / 'error.log',
              str(helpers.get_log_file()))
    finally:
        helpers.get_writable_app_dir = orig

main_src = (ROOT / 'main.py').read_text(encoding='utf-8')
check('B4 main.py 调用 get_writable_app_dir()',
      'get_writable_app_dir()' in main_src)
check('B5 main.py 不再内联选择数据目录',
      re.search(r'^\s*app_data_dir\s*=\s*Path\(sys\.executable\)\.parent',
                main_src, re.MULTILINE) is None)
check('B6 main.py 日志走 get_log_file()', 'get_log_file()' in main_src)


# ==================== C. 模拟 onedir 播种 ====================
print()
print("== C. onedir 出厂配置播种 ==")

with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    bundle = root / '_internal' / 'config'
    bundle.mkdir(parents=True)
    entity_json = '[["01", "机头", "物理分组"]]'
    preset_json = '{"presets": {}, "current_preset": "输送机发运"}'
    (bundle / 'entity_definition.json').write_text(entity_json, encoding='utf-8')
    (bundle / 'shipping_presets.json').write_text(preset_json, encoding='utf-8')
    writable = root / 'app'
    writable.mkdir()

    orig_bundle = helpers.get_bundle_dir
    orig_writable = helpers.get_writable_app_dir
    helpers.get_bundle_dir = lambda: root / '_internal'
    helpers.get_writable_app_dir = lambda: writable
    try:
        mgr = EntityConfigManager()
        seeded = writable / 'config' / 'entity_definition.json'
        check('C1 onedir 首启播种 entity_definition.json',
              seeded.exists()
              and seeded.read_text(encoding='utf-8') == entity_json,
              str(seeded))
        check('C2 onedir 首启播种 shipping_presets.json',
              (writable / 'config' / 'shipping_presets.json').exists())
        check('C3 播种文件与配置目录同根',
              mgr.config_dir == writable / 'config', str(mgr.config_dir))

        seeded.write_text('[["01", "用户修改", ""]]', encoding='utf-8')
        EntityConfigManager()
        check('C4 再次启动不覆盖用户内容',
              seeded.read_text(encoding='utf-8') == '[["01", "用户修改", ""]]')
    finally:
        helpers.get_bundle_dir = orig_bundle
        helpers.get_writable_app_dir = orig_writable

# PyInstaller 5 onedir：_MEIPASS == EXE 目录，源与目标可能同一文件
with tempfile.TemporaryDirectory() as td:
    same = Path(td) / 'same.json'
    same.write_text('原内容', encoding='utf-8')
    try:
        helpers.seed_file_from_bundle(same, same)
        same_ok = same.read_text(encoding='utf-8') == '原内容'
    except Exception:
        same_ok = False
    check('C5 源/目标同一文件不复制、不报错', same_ok)

# 目标父目录不存在时应自动创建
with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    src = root / 'src.json'
    src.write_text('出厂', encoding='utf-8')
    dst = root / 'a' / 'b' / 'dst.json'
    helpers.seed_file_from_bundle(src, dst)
    check('C6 播种自动创建父目录',
          dst.exists() and dst.read_text(encoding='utf-8') == '出厂')


# ==================== D. spec 静态检查 ====================
print()
print("== D. spec 静态检查 ==")

from version import APP_VERSION, APP_NAME

spec_dir = ROOT / '_local' / 'packaging'
onefile_spec = spec_dir / '发运单生成器v2.6.0.spec'
onedir_spec = spec_dir / '发运单生成器v2.8.1-onedir.spec'

for spec_path in (onefile_spec, onedir_spec):
    try:
        compile(spec_path.read_text(encoding='utf-8'), str(spec_path), 'exec')
        spec_ok = True
        spec_err = ''
    except SyntaxError as e:
        spec_ok = False
        spec_err = str(e)
    check(f'D1 {spec_path.name} 可编译', spec_ok, spec_err)

onedir_src = onedir_spec.read_text(encoding='utf-8')
check('D2 onedir spec 使用 COLLECT', 'COLLECT(' in onedir_src)
check('D3 onedir spec EXE 不内嵌二进制',
      'exclude_binaries=True' in onedir_src)
check('D4 onedir spec 无控制台', 'console=False' in onedir_src)
check('D5 onedir spec 打包出厂 config', "'config'" in onedir_src)
check('D6 onedir spec 版本读取 version.py',
      "version.py" in onedir_src
      and f'ShippingOrderGenerator{{VERSION}}' in onedir_src)

onefile_src = onefile_spec.read_text(encoding='utf-8')
check('D7 onefile spec 仍将 a.datas 交给 EXE', 'a.datas' in onefile_src)


# ==================== E. installer.iss 静态检查 ====================
print()
print("== E. installer.iss 静态检查 ==")

iss_path = spec_dir / 'installer.iss'
iss_src = iss_path.read_text(encoding='utf-8')

iss_tokens = {
    'E1 固定 AppId': 'AppId={{',
    'E2 安装到 autopf': 'DefaultDirName={autopf}',
    'E3 可卸载': 'Uninstallable=yes',
    'E4 需要管理员': 'PrivilegesRequired=admin',
    'E5 开始菜单卸载项': '{uninstallexe}',
    'E6 安装后运行': '[Run]',
    'E7 输出到 dist/installer': r'OutputDir=..\..\dist\installer',
}
for name, token in iss_tokens.items():
    check(name, token in iss_src)

m = re.search(r'#define AppVersion\s+"([^"]+)"', iss_src)
iss_version = m.group(1) if m else ''
check('E8 iss 默认版本与 version.py 一致',
      iss_version == APP_VERSION, f'{iss_version!r} vs {APP_VERSION!r}')
check('E9 iss 源目录与 onedir 产物名一致',
      'dist\\ShippingOrderGenerator" + AppVersion' in iss_src
      and 'AppExeName "ShippingOrderGenerator" + AppVersion' in iss_src)


# ==================== F. 版本唯一来源 ====================
print()
print("== F. 版本唯一来源一致性 ==")

check('F1 version.py 版本为 2.8.1', APP_VERSION == '2.8.1', APP_VERSION)
check('F2 version.py 应用名', APP_NAME == '发运单生成器', APP_NAME)
check('F3 main.py 使用 APP_VERSION',
      'app.setApplicationVersion(APP_VERSION)' in main_src)
changelog_src = (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')
check('F4 CHANGELOG 含 v2.8.1 条目', '## v2.8.1' in changelog_src)
readme_src = (ROOT / 'README.md').read_text(encoding='utf-8')
check('F5 README 当前版本为 2.8.1', 'v2.8.1' in readme_src)


print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(0 if failed == 0 else 1)
