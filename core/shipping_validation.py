"""发运配置写入校验（C9）

纯规则层：不依赖 PyQt、不修改节点；UI 写入入口统一调用。
"""
from core.entity_config import EntityConfigManager
from core.shipping_sort import normalize_entity_code, normalize_method_code

ALLOWED_METHODS = ('A', 'B', 'C', 'D')


def validate_config_values(expand_status, has_children,
                           shipping_entity='', shipping_method='', remark='',
                           allowed_entities=None,
                           allowed_methods=ALLOWED_METHODS,
                           require_complete=False):
    """返回 (errors, warnings)。

    require_complete=False：主体/方式缺失记为 warning（半成品可保存）；
    require_complete=True ：缺失记为 error（F4/快捷设置/拆分/粘贴等显式写配置）。

    C9 显示形态兼容：校验前统一把 `01-机头`→`01`、`B-打捆`→`B`
    （含 `98-捆装发运类`）规范化为纯代码，复用 shipping_sort 的共享实现；
    仅影响校验判定，不改变调用方的导入/自动补方式语义。
    """
    errors, warnings = [], []
    expand = str(expand_status or '').strip()
    entity = normalize_entity_code(shipping_entity)
    method = normalize_method_code(shipping_method)

    if expand not in ('是', '否'):
        errors.append('“是否展开”必须为“是”或“否”')

    if expand == '是':
        if not has_children:
            errors.append('叶子节点不能设置“是否展开=是”')
        elif entity or method or remark:
            warnings.append('“是否展开=是”的节点应清空发运主体/发运方式/备注')
        return errors, warnings

    missing = []
    if not entity:
        missing.append('发运主体')
    elif allowed_entities is not None and entity not in allowed_entities:
        errors.append(
            f'发运主体“{entity}”未在发运主体定义中，'
            '请先在“发运主体定义”中添加或改选')

    if not method:
        missing.append('发运方式')
    elif method not in allowed_methods:
        errors.append(f'发运方式“{method}”无效，仅支持 A/B/C/D')

    if missing:
        prefix = '“是否展开=否”但' if (has_children and expand == '否') else ''
        msg = f'{prefix}缺少: {", ".join(missing)}'
        (errors if require_complete else warnings).append(msg)

    return errors, warnings


def validate_shipping_config(node, allowed_entities=None,
                             allowed_methods=ALLOWED_METHODS,
                             require_complete=False):
    """校验单个 BOM 节点的发运配置，返回 (errors, warnings)。"""
    if allowed_entities is None:
        allowed_entities = set(EntityConfigManager.get_static_entity_map())
    return validate_config_values(
        node.expand_status, bool(node.children),
        node.shipping_entity, node.shipping_method, node.remark,
        allowed_entities, allowed_methods, require_complete)


def parse_method_code(text):
    """''=未填；A/B/C/D=合法（大小写/'-'后缀均可）；None=非法。"""
    raw = str(text or '').strip()
    if not raw:
        return ''
    code = raw.split('-', 1)[0].strip().upper()
    return code if code in ALLOWED_METHODS else None


def parse_entity_code(text, allowed_entities):
    """''=未填；已定义代码=合法；None=非法。"""
    raw = str(text or '').strip()
    if not raw:
        return ''
    code = raw.split('-', 1)[0].strip()
    return code if code in allowed_entities else None
