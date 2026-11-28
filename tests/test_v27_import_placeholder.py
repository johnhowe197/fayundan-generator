# -*- coding: utf-8 -*-
"""
v2.7 实机反馈修复：ERP 导出 "####" 占位符导入

背景：Excel 列宽不足时数字显示为 "####"，部分 ERP 导出会把该显示文本原样
写入单元格内容。原解析层将其判为非法数值并阻断导入。本修复按空值处理
（净重按 0、数量保留 NaN），并记录行号供导入后提示用户核对。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from core.bom_parser import BOMParser, _is_hash_placeholder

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


def main():
    # 1. 占位符识别
    check('识别纯井号', _is_hash_placeholder('#########'))
    check('识别带空白的井号', _is_hash_placeholder('  #  '))
    check('不识别井号加数字', not _is_hash_placeholder('#1'))
    check('不识别普通数字', not _is_hash_placeholder('1.5'))
    check('不识别空串', not _is_hash_placeholder(''))
    check('不识别 None', not _is_hash_placeholder(None))

    # 2. 净重/数量占位符按空值处理
    df = pd.DataFrame({
        '子物料号': ['A', 'B'],
        '父物料号': ['', 'A'],
        '层号': [0, '.1'],
        '数量': ['1', '#########'],
        '子物料净重': ['#########', '1.5'],
    })
    parser = BOMParser()
    cleaned = parser._clean_data(df)
    check('净重占位符按 0', cleaned.iloc[0]['子物料净重'] == 0.0,
          f"实际={cleaned.iloc[0]['子物料净重']!r}")
    check('数量占位符保留 NaN', pd.isna(cleaned.iloc[1]['数量']),
          f"实际={cleaned.iloc[1]['数量']!r}")
    check('正常净重不受影响', cleaned.iloc[1]['子物料净重'] == 1.5,
          f"实际={cleaned.iloc[1]['子物料净重']!r}")
    rows = {(r, c) for r, c, _ in parser.placeholder_cells}
    check('记录净重占位符行', (2, '子物料净重') in rows, str(parser.placeholder_cells))
    check('记录数量占位符行', (3, '数量') in rows, str(parser.placeholder_cells))
    check('记录原始文本', any(v == '#########' for _, _, v in parser.placeholder_cells),
          str(parser.placeholder_cells))

    # 3. 复用 parser 时占位符记录重置
    df2 = pd.DataFrame({
        '子物料号': ['C'],
        '父物料号': [''],
        '层号': [0],
        '数量': ['2'],
        '子物料净重': ['3.5'],
    })
    parser._clean_data(df2)
    check('复用后占位符记录清空', parser.placeholder_cells == [],
          str(parser.placeholder_cells))

    print(f"总计: {passed + failed} 项，失败 {failed}")
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
