# -*- coding: utf-8 -*-
"""
发运预设无损合并升级与预设包共享回归测试

覆盖：
- A. merge_presets_data 纯函数：safe / copy_conflicts / overwrite_matched 三模式
- B. merge_builtin_presets：版本门控（同版本不反复塞回用户删除项）、新版本自动无损合并、
     force=True 手动同步、开发环境同文件守卫
- C. export_presets_bundle / preview_import_presets_bundle / import_presets_bundle 端到端
- D. UI 与 main.py 接入静态/行为检查

用法：
    QT_QPA_PLATFORM=offscreen python -X utf8 tests/test_v29_preset_merge_upgrade.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.entity_config import EntityConfigManager
from utils import helpers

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


# ==================== A. 纯合并引擎 ====================
print("== A. merge_presets_data 三种合并模式 ==")

local_base = {
    'presets': {
        '转载机发运': {
            'description': '转载机发运配置',
            'entities': {
                '01': '用户自定义机头',
                '02': '动力部',
                '21': '',              # 空名称应被新版补齐
                '98': '捆装发运类',
                '99': '整合装箱类',
            },
        },
        '我的自建预设': {
            'description': '用户自建',
            'entities': {'01': '专用机头', '98': '捆装发运类', '99': '整合装箱类'},
        },
    },
    'current_preset': '我的自建预设',
}

incoming_v2 = {
    'presets': {
        '转载机发运': {
            'description': '转载机发运配置',
            'entities': {
                '01': '机头',                  # 与本地冲突 -> safe 应保留本地
                '02': '动力部',                # 一致
                '21': '破碎轴组润滑系统',       # 补齐本地空名称
                '22': '伸缩机尾控制系统',       # 补齐本地缺失代码
                '3': '单数字代码',             # 应自动补零为 '03'
                'bad-code': '非法含杠',        # 应过滤
                '98': '篡改锁定名',            # 锁定代码应保持系统默认名
            },
        },
        '破碎机发运': {
            'description': '破碎机发运配置',
            'entities': {'01': '破碎机机架', '02': '电机部'},
        },
    },
    'current_preset': '转载机发运',
    'builtin_version': '2.8.3',
}

# A1: safe 模式
merged_safe, rep_safe = EntityConfigManager.merge_presets_data(
    local_base, incoming_v2, mode='safe')
check('A1a safe 合入新增预设「破碎机发运」',
      rep_safe['added_presets'] == ['破碎机发运']
      and '破碎机发运' in merged_safe['presets'],
      str(rep_safe))
check('A1b safe 保留用户自建预设与 current_preset',
      '我的自建预设' in merged_safe['presets']
      and merged_safe['current_preset'] == '我的自建预设')
zhuan_safe = merged_safe['presets']['转载机发运']['entities']
check('A1c safe 绝不覆盖用户改过的代码 01',
      zhuan_safe['01'] == '用户自定义机头', zhuan_safe.get('01'))
check('A1d safe 补齐空名称(21)与缺失代码(22/03)',
      zhuan_safe.get('21') == '破碎轴组润滑系统'
      and zhuan_safe.get('22') == '伸缩机尾控制系统'
      and zhuan_safe.get('03') == '单数字代码',
      str(zhuan_safe))
check('A1e safe 过滤非法含杠代码并保护锁定代码默认名',
      'bad-code' not in zhuan_safe
      and zhuan_safe.get('98') == '捆装发运类'
      and zhuan_safe.get('95') == '液压管路')
check('A1f safe 准确记录 1 项冲突(01)',
      len(rep_safe['conflicts']) == 1
      and rep_safe['conflicts'][0]['code'] == '01'
      and rep_safe['conflicts'][0]['local_name'] == '用户自定义机头'
      and rep_safe['conflicts'][0]['incoming_name'] == '机头',
      str(rep_safe['conflicts']))

# A2: copy_conflicts 模式
merged_copy, rep_copy = EntityConfigManager.merge_presets_data(
    local_base, incoming_v2, mode='copy_conflicts', copy_suffix='内置2.8.3')
check('A2a copy_conflicts 不修改原预设「转载机发运」',
      merged_copy['presets']['转载机发运']['entities']['01'] == '用户自定义机头'
      and '22' not in merged_copy['presets']['转载机发运']['entities'])
check('A2b copy_conflicts 另存官方副本「转载机发运(内置2.8.3)」',
      rep_copy['copied_presets'].get('转载机发运') == '转载机发运(内置2.8.3)'
      and merged_copy['presets']['转载机发运(内置2.8.3)']['entities']['01'] == '机头'
      and merged_copy['presets']['转载机发运(内置2.8.3)']['entities']['22'] == '伸缩机尾控制系统',
      str(rep_copy))
# 再次同后缀复制应自动编号 -2
merged_copy2, rep_copy2 = EntityConfigManager.merge_presets_data(
    merged_copy, incoming_v2, mode='copy_conflicts', copy_suffix='内置2.8.3')
check('A2c copy_conflicts 重复副本名自动递增编号',
      rep_copy2['copied_presets'].get('转载机发运') == '转载机发运(内置2.8.3-2)',
      str(rep_copy2))

# A3: overwrite_matched 模式
merged_over, rep_over = EntityConfigManager.merge_presets_data(
    local_base, incoming_v2, mode='overwrite_matched')
check('A3a overwrite_matched 覆盖同名预设但保留用户自建预设',
      rep_over['overwritten_presets'] == ['转载机发运']
      and merged_over['presets']['转载机发运']['entities']['01'] == '机头'
      and '我的自建预设' in merged_over['presets'])


# ==================== B. 版本门控自动合并与手动同步 ====================
print()
print("== B. merge_builtin_presets 版本门控与同步 ==")

with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    bundle_cfg = root / '_internal' / 'config'
    user_cfg = root / 'appdata' / 'config'
    bundle_cfg.mkdir(parents=True)
    user_cfg.mkdir(parents=True)

    # 出厂 v2.8.3 预设包
    (bundle_cfg / 'entity_definition.json').write_text(
        '[["01", "机头", ""]]', encoding='utf-8')
    (bundle_cfg / 'shipping_presets.json').write_text(
        json.dumps(incoming_v2, ensure_ascii=False, indent=2), encoding='utf-8')

    # 用户本地已有 v2.8.2 改过的配置
    (user_cfg / 'entity_definition.json').write_text(
        '[["01", "用户自定义机头", ""]]', encoding='utf-8')
    (user_cfg / 'shipping_presets.json').write_text(
        json.dumps(local_base, ensure_ascii=False, indent=2), encoding='utf-8')

    orig_bundle = helpers.get_bundle_dir
    helpers.get_bundle_dir = lambda: root / '_internal'
    try:
        mgr = EntityConfigManager(config_dir=user_cfg)

        # B1: 首次升级到 v2.8.3，自动无损合并
        rep1 = mgr.merge_builtin_presets(mode='safe', force=False)
        check('B1a 升级版本自动触发无损合并',
              not rep1['skipped'] and rep1['changed'] and rep1['saved'], str(rep1))
        after1 = mgr.load_presets()
        check('B1b 合并后记录 merged_builtin_version=2.8.3',
              after1.get('merged_builtin_version') == '2.8.3')
        check('B1c 新预设合入且用户修改的 01 原封不动',
              '破碎机发运' in after1['presets']
              and after1['presets']['转载机发运']['entities']['01'] == '用户自定义机头'
              and after1['presets']['转载机发运']['entities']['22'] == '伸缩机尾控制系统')

        # B2: 用户主动删掉「破碎机发运」后，同一版本重启不应反复塞回
        mgr.delete_preset('破碎机发运')
        rep2 = mgr.merge_builtin_presets(mode='safe', force=False)
        check('B2a 同版本再次启动跳过合并（尊重用户删除）',
              rep2['skipped'] and '破碎机发运' not in mgr.load_presets()['presets'],
              str(rep2))

        # B3: 用户手动点「同步内置预设」（force=True），可再次补回
        rep3 = mgr.merge_builtin_presets(mode='safe', force=True)
        check('B3 force=True 手动同步重新补回缺失预设',
              not rep3['skipped'] and '破碎机发运' in rep3['added_presets']
              and '破碎机发运' in mgr.load_presets()['presets'],
              str(rep3))

        # B4: 新版本 v2.8.4 到来（含新预设），再次自动触发合并
        incoming_v3 = json.loads(json.dumps(incoming_v2))
        incoming_v3['builtin_version'] = '2.8.4'
        incoming_v3['presets']['皮带机发运'] = {
            'description': '皮带机发运配置',
            'entities': {'01': '驱动滚筒'},
        }
        (bundle_cfg / 'shipping_presets.json').write_text(
            json.dumps(incoming_v3, ensure_ascii=False, indent=2), encoding='utf-8')
        rep4 = mgr.merge_builtin_presets(mode='safe', force=False)
        check('B4 新版本 v2.8.4 自动合入「皮带机发运」',
              not rep4['skipped'] and '皮带机发运' in rep4['added_presets']
              and mgr.load_presets().get('merged_builtin_version') == '2.8.4',
              str(rep4))

        # B5: 开发环境（bundle 与 writable 同目录）不自合并
        helpers.get_bundle_dir = lambda: root / 'appdata'
        rep5 = mgr.merge_builtin_presets(mode='safe', force=True)
        check('B5 源/目标同文件时安全跳过', rep5['skipped'] is True)
    finally:
        helpers.get_bundle_dir = orig_bundle


# ==================== C. 预设包导出与合并导入 ====================
print()
print("== C. 预设包导出与合并导入 ==")

with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    cfg_a = root / 'user_a'
    cfg_b = root / 'user_b'
    cfg_a.mkdir()
    cfg_b.mkdir()
    (cfg_a / 'shipping_presets.json').write_text(
        json.dumps(incoming_v2, ensure_ascii=False, indent=2), encoding='utf-8')
    (cfg_b / 'shipping_presets.json').write_text(
        json.dumps(local_base, ensure_ascii=False, indent=2), encoding='utf-8')

    mgr_a = EntityConfigManager(config_dir=cfg_a)
    mgr_b = EntityConfigManager(config_dir=cfg_b)

    bundle_out = root / 'shared_presets.json'
    check('C1 导出预设包成功',
          mgr_a.export_presets_bundle(bundle_out) and bundle_out.exists())

    prev, err = mgr_b.preview_import_presets_bundle(bundle_out)
    check('C2 预检外部预设包差异准确',
          err == '' and prev is not None
          and prev['added_presets'] == ['破碎机发运']
          and len(prev['conflicts']) == 1,
          f'err={err} prev={prev}')

    ok, rep_imp, err_imp = mgr_b.import_presets_bundle(bundle_out, mode='safe')
    check('C3 安全合并导入预设包成功且不覆盖本地冲突',
          ok and not err_imp
          and '破碎机发运' in mgr_b.load_presets()['presets']
          and mgr_b.load_presets()['presets']['转载机发运']['entities']['01'] == '用户自定义机头',
          f'ok={ok} err={err_imp} rep={rep_imp}')

    bad_file = root / 'bad.json'
    bad_file.write_text('{"not_presets": 123}', encoding='utf-8')
    ok_bad, _, err_bad = mgr_b.import_presets_bundle(bad_file, mode='safe')
    check('C4 非法预设包拒绝导入并给出中文错误',
          (not ok_bad) and ('presets' in err_bad), err_bad)


# ==================== D. 接入与出厂文件检查 ====================
print()
print("== D. 出厂配置、main.py 与 UI 接入检查 ==")

factory_presets = json.loads(
    (ROOT / 'config' / 'shipping_presets.json').read_text(encoding='utf-8'))
check('D1 仓库出厂 shipping_presets.json 含 builtin_version',
      bool(factory_presets.get('builtin_version')),
      str(factory_presets.get('builtin_version')))

main_src = (ROOT / 'main.py').read_text(encoding='utf-8')
check('D2 main.py 打包启动链接入 merge_builtin_presets',
      'merge_builtin_presets(' in main_src)

from ui.entity_mixin import EntityMixin
for attr in ('_sync_builtin_presets', '_export_presets_bundle',
             '_import_presets_bundle', '_format_merge_report'):
    check(f'D3 EntityMixin 具备 {attr}', hasattr(EntityMixin, attr))


print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(0 if failed == 0 else 1)
