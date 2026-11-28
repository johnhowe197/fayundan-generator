"""
发运单排序、序号与导出帧共享模块

作为排序、序号、导出帧的唯一实现：calculator 负责排序并生成序号，
exporter / preview 只消费同一份结果，不再各自重排或重编号。
"""

import re

import pandas as pd

from core.entity_config import EntityConfigManager


# 导出数据体列（Excel 与 CSV 同构，均为 10 列）
EXPORT_COLUMNS = [
    '序号', '物料号', '图号', '规格', '名称',
    '数量', '净重', '总重(kg)', '发运类型', '备注'
]

# 预览表格列（比导出多一列“发运主体”仅用于显示）
PREVIEW_COLUMNS = [
    '序号', '物料号', '图号', '规格', '名称',
    '数量', '净重', '总重(kg)', '发运类型', '发运主体', '备注'
]

# 分组标题行的物料号占位值（同时用于识别标题行）
GROUP_TITLE_MATERIAL = '发运主体'


def _cell_text(value) -> str:
    """安全读取单元格文本：None/NaN/'nan'/'None'/'null'/空白 → 空字符串"""
    if value is None:
        return ''
    try:
        if pd.isna(value):
            return ''
    except (TypeError, ValueError):
        pass
    s = str(value).strip()
    return '' if s in ('', 'nan', 'NaN', 'None', 'null') else s


def normalize_entity_code(value) -> str:
    """规范化发运主体代码：'01-机头'→'01'、'1.0'→'01'、'97.0'→'97'，空值→''

    Q2 规则：`代码-任意后缀` 一律按首个 '-' 之前的前缀代码解析，后缀忽略
    （不校验后缀是否等于定义名称），用于兼容历史显示形态。
    """
    s = _cell_text(value)
    if not s:
        return ''
    # 兼容“代码-名称”显示值
    if '-' in s:
        s = s.split('-', 1)[0].strip()
    # 兼容 '97.0' 之类的数值文本
    m = re.fullmatch(r'([+-]?\d+)\.0+', s)
    if m:
        s = m.group(1)
    if s.isdigit():
        return s.zfill(2)
    return s


# P2-01：方法码只接受“单字母（可选以 '-' 连接名称）”，避免 'Danger' 被截为 'D'。
# 导入链路的 tree_builder._norm_method_code 仍保留首字母语义（A3 定稿）。
_STRICT_METHOD_PREFIX = re.compile(r'^([A-Da-d])(?:-|$)')


def normalize_method_code(value) -> str:
    """规范化发运方式代码：'B-打捆'→'B'、' a '→'A'，其他文本原样返回

    P2-01：仅当整串是单字母（可带 '-' 后缀）时才认定为方法码，
    'Danger' 这类以 D 开头的普通文本不再被静默改写为 'D'。
    """
    s = _cell_text(value)
    if not s:
        return ''
    m = _STRICT_METHOD_PREFIX.match(s)
    return m.group(1).upper() if m else s


def shipping_sort_key(entity, method, remark, material_id) -> tuple:
    """发运单行排序键

    分组顺序：01-89→1、98→2、90-97→3、99→4、00→5、其他→6；
    组内：B→A→C→D，有备注在前，再按物料号。
    """
    code = normalize_entity_code(entity)
    method_code = normalize_method_code(method)
    entity_key = (0, int(code), '') if code.isdigit() else (
        (2, 0, '') if not code else (1, 0, code)
    )
    return (
        EntityConfigManager.get_group_sort(code),
        *entity_key,
        EntityConfigManager.get_method_sort(method_code),
        0 if remark and str(remark).strip() else 1,
        str(material_id or ''),
    )


def sort_shipping_frame(df, entity_col='发运主体',
                        method_col='发运方式') -> pd.DataFrame:
    """按共享排序规则稳定排序，返回重置索引后的副本"""
    if df.empty:
        return df.copy()

    data = df.copy()
    data['_sort_key'] = data.apply(
        lambda row: shipping_sort_key(
            row.get(entity_col, ''),
            row.get(method_col, ''),
            row.get('备注', ''),
            row.get('物料号', ''),
        ),
        axis=1,
    )
    data = data.sort_values('_sort_key', kind='mergesort')
    data = data.drop(columns=['_sort_key']).reset_index(drop=True)
    return data


def assign_sequence(df) -> pd.DataFrame:
    """为数据行连续生成序号（标题行不参与，由 build_grouped_frame 置空）"""
    data = df.copy()
    data['序号'] = range(1, len(data) + 1)
    return data


def build_grouped_frame(df, include_entity=False) -> pd.DataFrame:
    """按输入顺序插入分组标题行（不重排、不重编号）

    Args:
        df: 已排序且含序号的发运单数据
        include_entity: 是否保留“发运主体”显示列（预览用）

    Returns:
        10 列导出帧，或 11 列预览帧
    """
    target_columns = PREVIEW_COLUMNS if include_entity else EXPORT_COLUMNS

    if df.empty:
        return df.copy()

    # 幂等：已经是目标帧（含分组标题行且目标列齐全）时直接返回副本，
    # 避免重复插入标题行
    if ('物料号' in df.columns
            and (df['物料号'] == GROUP_TITLE_MATERIAL).any()
            and all(col in df.columns for col in target_columns)):
        return df.copy()

    result_rows = []
    current_entity = None

    for _, row in df.iterrows():
        entity = row.get('发运主体', '')

        # 发运主体变化时插入分组标题行（序号留空，不占号）
        if entity != current_entity:
            current_entity = entity
            header = {col: '' for col in EXPORT_COLUMNS}
            header['序号'] = ''
            header['物料号'] = GROUP_TITLE_MATERIAL
            header['图号'] = (
                EntityConfigManager.get_entity_display_name(
                    normalize_entity_code(entity)) if entity else ''
            )
            if include_entity:
                header['发运主体'] = header['图号']
            result_rows.append(header)

        # 数据行按导出列取值；发运类型统一为单字母代码
        data_row = {}
        for col in EXPORT_COLUMNS:
            if col == '总重(kg)':
                # 兼容旧调用方使用“总重”列名
                data_row[col] = row.get('总重(kg)', row.get('总重', ''))
            elif col == '发运类型':
                value = row.get('发运类型', row.get('发运方式', ''))
                data_row[col] = normalize_method_code(value)
            else:
                data_row[col] = row.get(col, '')

        if include_entity:
            data_row['发运主体'] = row.get('发运主体', '')
        result_rows.append(data_row)

    return pd.DataFrame(result_rows, columns=target_columns)
