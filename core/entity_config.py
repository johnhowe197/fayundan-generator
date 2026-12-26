"""
发运主体配置管理模块

管理发运主体定义和预设配置的读写
"""

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple, Optional


class EntityConfigManager:
    """发运主体配置管理器（唯一数据源）"""

    # 默认发运主体定义：(代码, 名称, 说明)
    DEFAULT_ENTITIES = [
        ('01', '机头', '物理分组'),
        ('02', '左过渡槽', '物理分组'),
        ('03', '左偏转槽5', '物理分组'),
        ('04', '左偏转槽4', '物理分组'),
        ('05', '左偏转槽3', '物理分组'),
        ('06', '左偏转槽2', '物理分组'),
        ('07', '左偏转槽1', '物理分组'),
        ('08', '电缆槽', '物理分组'),
        ('09', '特殊电缆槽', '物理分组'),
        ('10', '中部槽', '物理分组'),
        ('11', '开天窗中部槽', '物理分组'),
        ('12', '右偏转槽1', '物理分组'),
        ('13', '右偏转槽2', '物理分组'),
        ('14', '右偏转槽3', '物理分组'),
        ('15', '右偏转槽4', '物理分组'),
        ('16', '右偏转槽5', '物理分组'),
        ('17', '右过渡槽', '物理分组'),
        ('20', '机尾', '物理分组'),
        ('21', '推移梁', '物理分组'),
        ('22', '推移座', '物理分组'),
        ('90', '自定义改动', '特殊'),
        ('91', '自定义2', '特殊'),
        ('92', '自定义3', '特殊'),
        ('93', '自定义4', '特殊'),
        ('94', '自定义5', '特殊'),
        ('95', '液压管路', '特殊'),
        ('96', '换面件', '特殊'),
        ('97', '增供件', '特殊'),
        ('98', '捆装发运类', '特殊'),
        ('99', '整合装箱类', '特殊'),
        ('00', '无序号特殊发运', '特殊'),
    ]

    # 不可删除的锁定代码
    LOCKED_CODES = {'95', '96', '97', '98', '99', '00'}

    # 发运主体 → 发运方式 自动规则
    AUTO_METHOD_RULES = {
        '98': 'B',  # 捆装发运类 → 打捆
        '99': 'C',  # 整合装箱类 → 装箱
    }

    # 物理分组代码（01-89，包含用户自定义区间）
    PHYSICAL_GROUP_CODES = {str(i).zfill(2) for i in range(1, 90)}

    # 分组排序规则：代码 → 排序优先级
    GROUP_SORT_MAP = {
        **{str(i).zfill(2): 1 for i in range(1, 90)},  # 01-89 → 1（物理分组+用户自定义）
        '98': 2,  # 捆装发运类
        **{str(i).zfill(2): 3 for i in range(90, 98)},  # 90-97 → 3
        '99': 4,  # 整合装箱类
        '00': 5,  # 无序号特殊发运
    }

    # 发运方式排序规则
    METHOD_SORT_MAP = {'B': 1, 'A': 2, 'C': 3, 'D': 4}

    # ========== 类级缓存（避免重复读取配置文件） ==========
    _cached_entity_map: Optional[Dict[str, str]] = None
    # 缓存对应的 entity_definition.json mtime（纳秒）；文件被外部修改后失效。
    # 线程/打包/文件系统边界：当前应用无后台线程，stat + 重载非原子操作，
    # 最坏情况只是重复加载一次，不会产生半初始化字典；打包环境读取
    # EXE 所在目录的可写配置（首运行由 __init__ 从 _MEIPASS 播种）；
    # FAT/网络盘 mtime 粒度较粗，同尺寸快速改写可能漏检，桌面本地使用可接受。
    _cached_entity_map_mtime_ns: Optional[int] = None

    def __init__(self, config_dir: Optional[Path] = None):
        """
        初始化配置管理器

        Args:
            config_dir: 配置文件目录，默认为可写应用目录下的 config/
                        （打包后为 EXE 所在目录/config，开发环境为项目 config/）
        """
        if config_dir is None:
            from utils.helpers import get_writable_app_dir
            config_dir = get_writable_app_dir() / 'config'
        self.config_dir = Path(config_dir)
        # 最近一次保存失败的原因（供 UI 向用户展示真实错误，杜绝"假保存成功"）
        self.last_error = ''
        # 最近一次读取失败的原因（文件损坏/带 BOM/结构异常；A8）
        self.last_load_error = ''
        try:
            self.config_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            # 目录不可创建不致命：读取会回退到内置默认值；
            # 保存时通过 last_error 向用户暴露真实原因
            self.last_error = f'配置目录无法创建: {self.config_dir}（{e}）'
            logging.error(self.last_error)

        self._entity_file = self.config_dir / 'entity_definition.json'
        self._preset_file = self.config_dir / 'shipping_presets.json'
        # 数据源约定（C11-4）：
        # - entity_definition.json：运行期唯一权威源，决定发运主体代码是否合法、
        #   显示名、校验集合；get_static_entity_map / get_entity_map 均读取它。
        # - shipping_presets.json：仅用于“发运主体定义”对话框的预设编辑/模板；
        #   预设不会在运行期覆盖 entity_definition.json。
        #   保存定义时 _save_entity_definition 会同时写定义与当前预设。
        # - DEFAULT_ENTITIES：仅在配置文件缺失/损坏时作为内置回退，不是正常
        #   运行时的数据源。本批不做两份 JSON 的数据迁移。

        # 打包环境下首次运行把出厂默认配置从只读资源目录播种到可写目录，
        # 保证用户读到出厂配置内容，且后续修改能持久化（修复 onefile 配置静默丢失）
        from utils.helpers import get_bundle_dir, seed_file_from_bundle
        bundle_config = get_bundle_dir() / 'config'
        seed_file_from_bundle(bundle_config / 'entity_definition.json', self._entity_file)
        seed_file_from_bundle(bundle_config / 'shipping_presets.json', self._preset_file)

    @staticmethod
    def _normalize_preset_entities(raw_entities) -> Optional[Dict[str, str]]:
        """校验并规范化单个预设的 entities 映射 {code: name}。

        返回规范化后的字典（含锁定代码保护），结构非法时返回 None。
        """
        if not isinstance(raw_entities, dict):
            return None
        cleaned: Dict[str, str] = {}
        for raw_code, raw_name in raw_entities.items():
            if raw_code is None:
                continue
            code = str(raw_code).strip()
            if not code or '-' in code:
                continue
            if code.isdigit() and len(code) == 1:
                code = code.zfill(2)
            name = '' if raw_name is None else str(raw_name).strip()
            cleaned[code] = name
        return EntityConfigManager._ensure_locked_codes(cleaned)

    @staticmethod
    def _unique_copy_name(base_name: str, suffix: str, existing: set) -> str:
        """为冲突预设生成不重名的副本名称，如 '转载机发运(内置2.8.2)'"""
        tag = suffix.strip() or '新版'
        candidate = f'{base_name}({tag})'
        if candidate not in existing:
            return candidate
        idx = 2
        while f'{base_name}({tag}-{idx})' in existing:
            idx += 1
        return f'{base_name}({tag}-{idx})'

    @staticmethod
    def merge_presets_data(
        local_config: Dict,
        incoming_config: Dict,
        *,
        mode: str = 'safe',
        copy_suffix: str = '新版',
    ) -> Tuple[Dict, Dict]:
        """纯函数：将 incoming 预设包合并到 local 预设配置中。

        Args:
            local_config: 本地现有 shipping_presets.json 数据
            incoming_config: 待合入的预设包（出厂新版或外部导入）
            mode:
                - 'safe'：无损合并——合入新增预设、补齐同名预设缺失/空名称代码；
                  同名同代码名称冲突时严格保留本地修改，绝不覆盖。
                - 'copy_conflicts'：新增预设直接合入；同名预设若存在代码名称冲突，
                  不改动本地原预设，把 incoming 预设另存为副本（如 '名称(内置2.8.2)'）。
                - 'overwrite_matched'：新增预设合入，同名预设以 incoming 覆盖
                  （用户自建的其他预设不受影响）。
            copy_suffix: copy_conflicts 模式下的副本后缀文案

        Returns:
            (merged_config, report)
        """
        if mode not in ('safe', 'copy_conflicts', 'overwrite_matched'):
            raise ValueError(f'不支持的预设合并模式: {mode}')

        merged = {
            k: v for k, v in (local_config or {}).items()
            if k != 'presets'
        }
        local_presets_raw = (local_config or {}).get('presets') or {}
        merged_presets: Dict[str, Dict] = {}
        for pname, pdata in local_presets_raw.items():
            if isinstance(pdata, dict):
                merged_presets[pname] = {
                    **pdata,
                    'entities': dict(pdata.get('entities') or {}),
                }
        merged['presets'] = merged_presets

        report = {
            'added_presets': [],
            'updated_presets': {},      # {preset_name: [added_or_filled_codes]}
            'copied_presets': {},       # {preset_name: copy_name}
            'overwritten_presets': [],
            'conflicts': [],            # [{preset, code, local_name, incoming_name}]
            'changed': False,
        }

        incoming_presets = (incoming_config or {}).get('presets') or {}
        if not isinstance(incoming_presets, dict):
            return merged, report

        locked_defaults = EntityConfigManager._get_locked_entities()

        for pname, pdata in incoming_presets.items():
            if not isinstance(pname, str) or not pname.strip() or not isinstance(pdata, dict):
                continue
            pname = pname.strip()
            inc_entities = EntityConfigManager._normalize_preset_entities(
                pdata.get('entities'))
            if inc_entities is None:
                continue
            inc_desc = str(pdata.get('description') or f'{pname}配置')

            if pname not in merged_presets:
                merged_presets[pname] = {
                    'description': inc_desc,
                    'entities': inc_entities,
                }
                report['added_presets'].append(pname)
                report['changed'] = True
                continue

            # 同名预设：分析缺失代码与名称冲突
            local_entry = merged_presets[pname]
            local_entities = dict(local_entry.get('entities') or {})
            added_codes = []
            preset_conflicts = []

            for code, inc_name in inc_entities.items():
                if code in EntityConfigManager.LOCKED_CODES:
                    # 锁定代码始终保持系统默认名
                    expected = locked_defaults[code]
                    if local_entities.get(code) != expected:
                        local_entities[code] = expected
                        added_codes.append(code)
                    continue

                if code not in local_entities:
                    local_entities[code] = inc_name
                    added_codes.append(code)
                else:
                    loc_name = str(local_entities.get(code) or '').strip()
                    if not loc_name and inc_name:
                        local_entities[code] = inc_name
                        added_codes.append(code)
                    elif inc_name and loc_name != inc_name:
                        preset_conflicts.append({
                            'preset': pname,
                            'code': code,
                            'local_name': loc_name,
                            'incoming_name': inc_name,
                        })

            if mode == 'overwrite_matched':
                if local_entry.get('entities') != inc_entities or local_entry.get('description') != inc_desc:
                    merged_presets[pname] = {
                        'description': inc_desc,
                        'entities': inc_entities,
                    }
                    report['overwritten_presets'].append(pname)
                    report['changed'] = True
                report['conflicts'].extend(preset_conflicts)
            elif mode == 'copy_conflicts' and preset_conflicts:
                # 存在名称冲突：不动原预设，把 incoming 另存为独立副本
                copy_name = EntityConfigManager._unique_copy_name(
                    pname, copy_suffix, set(merged_presets.keys()))
                merged_presets[copy_name] = {
                    'description': f'{inc_desc}（同步副本）',
                    'entities': inc_entities,
                }
                report['copied_presets'][pname] = copy_name
                report['conflicts'].extend(preset_conflicts)
                report['changed'] = True
            else:
                # safe（或 copy_conflicts 但无冲突）：只补齐缺失/空名代码，绝不覆盖已有名称
                if added_codes:
                    local_entry['entities'] = local_entities
                    report['updated_presets'][pname] = added_codes
                    report['changed'] = True
                report['conflicts'].extend(preset_conflicts)

        # 保留用户原有的 current_preset；仅当为空或不存在时才回退
        cur = str(merged.get('current_preset') or '')
        if not cur or (merged_presets and cur not in merged_presets):
            inc_cur = str((incoming_config or {}).get('current_preset') or '')
            if inc_cur in merged_presets:
                merged['current_preset'] = inc_cur
            elif merged_presets:
                merged['current_preset'] = next(iter(merged_presets))

        return merged, report

    def get_bundle_presets_file(self) -> Path:
        """获取随安装包打包的只读出厂预设文件路径"""
        from utils.helpers import get_bundle_dir
        return get_bundle_dir() / 'config' / 'shipping_presets.json'

    def _load_presets_source_file(self, path: Path) -> Tuple[Optional[Dict], str]:
        """读取外部或出厂预设包文件并校验结构"""
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception as e:
            return None, f'读取预设文件失败：{e}'
        if not isinstance(data, dict) or not isinstance(data.get('presets'), dict):
            return None, '预设文件格式不正确（顶层必须是包含 "presets" 字典的 JSON 对象）'
        return data, ''

    def preview_builtin_preset_diff(self) -> Tuple[Optional[Dict], str, str]:
        """预检出厂内置预设与本地预设的差异（不写盘）。

        Returns:
            (report_or_None, builtin_version, error_msg)
        """
        bundle_file = self.get_bundle_presets_file()
        if not bundle_file.exists():
            return None, '', f'未找到内置预设文件：{bundle_file}'
        incoming, err = self._load_presets_source_file(bundle_file)
        if err or incoming is None:
            return None, '', err
        from version import APP_VERSION
        builtin_ver = str(incoming.get('builtin_version') or APP_VERSION)
        local = self.load_presets()
        _, report = self.merge_presets_data(local, incoming, mode='safe')
        return report, builtin_ver, ''

    def merge_builtin_presets(
        self,
        *,
        mode: str = 'safe',
        force: bool = False,
    ) -> Dict:
        """将出厂内置预设无损合并到用户可写目录的 shipping_presets.json。

        Args:
            mode: 'safe' | 'copy_conflicts' | 'overwrite_matched'
            force: False 时按 builtin_version 门控，同一版本只自动合并一次
                   （避免把用户主动删掉的预设反复塞回）；True 时由用户手动触发立即执行。

        Returns:
            合并报告字典（含 skipped / builtin_version / saved 等字段）
        """
        empty_report = {
            'added_presets': [],
            'updated_presets': {},
            'copied_presets': {},
            'overwritten_presets': [],
            'conflicts': [],
            'changed': False,
            'skipped': True,
            'builtin_version': '',
            'saved': True,
            'error': '',
        }
        bundle_file = self.get_bundle_presets_file()
        if not bundle_file.exists():
            return empty_report
        try:
            if self._preset_file.exists() and bundle_file.resolve() == self._preset_file.resolve():
                # 开发环境或源/目标同一文件，不自合并
                return empty_report
        except OSError:
            pass

        incoming, err = self._load_presets_source_file(bundle_file)
        if err or incoming is None:
            empty_report['error'] = err
            return empty_report

        from version import APP_VERSION
        builtin_ver = str(incoming.get('builtin_version') or APP_VERSION)
        local = self.load_presets()
        if self.last_load_error:
            # 本地文件刚因损坏回退，不在此处静默覆盖，留给用户处理
            empty_report['error'] = self.last_load_error
            return empty_report

        last_merged_ver = str(local.get('merged_builtin_version') or '')
        if not force and last_merged_ver == builtin_ver:
            empty_report['builtin_version'] = builtin_ver
            return empty_report

        merged, report = self.merge_presets_data(
            local,
            incoming,
            mode=mode,
            copy_suffix=f'内置{builtin_ver}',
        )
        merged['merged_builtin_version'] = builtin_ver
        report['skipped'] = False
        report['builtin_version'] = builtin_ver

        need_write = report['changed'] or (last_merged_ver != builtin_ver)
        if need_write:
            ok = self.save_presets(merged)
            report['saved'] = ok
            report['error'] = '' if ok else self.last_error
        else:
            report['saved'] = True
            report['error'] = ''
        return report

    def export_presets_bundle(self, file_path: Path) -> bool:
        """导出当前全部预设为标准 JSON 预设包（可供团队共享与合并升级）"""
        target = Path(file_path)
        try:
            config = self.load_presets()
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp_file = target.with_name(target.name + '.tmp')
            with open(tmp_file, 'w', encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
            os.replace(tmp_file, target)
            self.last_error = ''
            return True
        except Exception as e:
            self.last_error = f'导出预设包失败：{e}'
            logging.error(self.last_error)
            return False

    def preview_import_presets_bundle(self, file_path: Path) -> Tuple[Optional[Dict], str]:
        """预检外部预设包与本地预设的合并差异（不写盘）"""
        incoming, err = self._load_presets_source_file(Path(file_path))
        if err or incoming is None:
            return None, err
        local = self.load_presets()
        _, report = self.merge_presets_data(local, incoming, mode='safe')
        return report, ''

    def import_presets_bundle(
        self,
        file_path: Path,
        *,
        mode: str = 'safe',
        copy_suffix: str = '导入',
    ) -> Tuple[bool, Dict, str]:
        """导入外部预设包并按指定模式合并到本地 shipping_presets.json"""
        incoming, err = self._load_presets_source_file(Path(file_path))
        if err or incoming is None:
            return False, {}, err
        local = self.load_presets()
        merged, report = self.merge_presets_data(
            local, incoming, mode=mode, copy_suffix=copy_suffix)
        if report['changed']:
            if not self.save_presets(merged):
                return False, report, self.last_error
        return True, report, ''

    # ========== 静态方法：统一数据访问接口 ==========

    @staticmethod
    def get_entity_name(entity_code: str) -> str:
        """
        获取发运主体名称（只返回名称，不包含代码前缀）

        Args:
            entity_code: 发运主体代码（如 '01' 或 '01-机头'）

        Returns:
            发运主体名称（如 '机头'）
        """
        if not entity_code:
            return ''
        # 如果已经包含前缀，只返回名称部分
        if '-' in entity_code:
            return entity_code.split('-', 1)[1]
        # 从配置获取
        entity_map = EntityConfigManager.get_static_entity_map()
        return entity_map.get(entity_code, entity_code)

    @staticmethod
    def get_entity_display_name(entity_code: str) -> str:
        """
        获取发运主体显示名称（包含代码前缀）

        Args:
            entity_code: 发运主体代码（如 '01'）

        Returns:
            发运主体显示名称（如 '01-机头'）
        """
        if not entity_code:
            return ''
        # 如果已经包含完整前缀，直接返回
        if '-' in entity_code:
            return entity_code
        # 从配置获取
        entity_map = EntityConfigManager.get_static_entity_map()
        name = entity_map.get(entity_code, '')
        if name:
            return f'{entity_code}-{name}'
        return entity_code

    @staticmethod
    def _default_entity_file() -> Path:
        """默认可写目录下的实体定义文件（静态缓存的键来源）

        局部导入以便测试 monkeypatch utils.helpers.get_writable_app_dir。
        """
        from utils.helpers import get_writable_app_dir
        return get_writable_app_dir() / 'config' / 'entity_definition.json'

    @staticmethod
    def _mtime_ns(path: Path) -> Optional[int]:
        """读取文件 mtime（纳秒）；文件不存在/不可访问返回 None"""
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return None

    @staticmethod
    def get_static_entity_map() -> Dict[str, str]:
        """
        获取发运主体映射（静态方法，带缓存）

        Returns:
            {code: name} 格式的映射字典（值为不带代码前缀的纯名称）

        注意：缓存格式统一为 {code: name}（不带前缀），与
        update_entity_name_map / save_definitions 的写入格式保持一致。
        get_entity_name / get_entity_display_name 均按此契约消费。

        C11-4：缓存以默认可写目录 entity_definition.json 的 mtime 为键，
        外部直接修改该文件后下次调用即生效，无需重启。
        """
        path = EntityConfigManager._default_entity_file()
        mtime = EntityConfigManager._mtime_ns(path)

        if (EntityConfigManager._cached_entity_map is None
                or EntityConfigManager._cached_entity_map_mtime_ns != mtime):
            mgr = EntityConfigManager()
            EntityConfigManager._cached_entity_map = {
                code: name for code, name, desc in mgr.load_definitions()
            }
            # load_definitions 可能触发首次播种或损坏备份，必须重新取 mtime
            EntityConfigManager._cached_entity_map_mtime_ns = (
                EntityConfigManager._mtime_ns(path))

        return EntityConfigManager._cached_entity_map

    @staticmethod
    def update_entity_name_map(entities: list):
        """
        更新发运主体名称映射（兼容旧接口）

        Args:
            entities: 发运主体列表，格式为 [(code, name, desc), ...]
        """
        EntityConfigManager._cached_entity_map = {code: name for code, name, desc in entities}
        EntityConfigManager._cached_entity_map_mtime_ns = (
            EntityConfigManager._mtime_ns(
                EntityConfigManager._default_entity_file()))

    @staticmethod
    def apply_auto_rules(node) -> None:
        """
        应用自动规则（如 98→B打捆, 99→C装箱）

        Args:
            node: BOMNode 节点
        """
        if node.shipping_entity in EntityConfigManager.AUTO_METHOD_RULES:
            node.shipping_method = EntityConfigManager.AUTO_METHOD_RULES[node.shipping_entity]

    @staticmethod
    def get_group_sort(entity_code: str) -> int:
        """
        获取分组排序值

        Args:
            entity_code: 发运主体代码

        Returns:
            排序值（1-6）
        """
        if not entity_code:
            return 6
        code = entity_code.split('-')[0] if '-' in entity_code else entity_code
        return EntityConfigManager.GROUP_SORT_MAP.get(code, 6)

    @staticmethod
    def get_method_sort(method_code: str) -> int:
        """
        获取发运方式排序值

        Args:
            method_code: 发运方式代码

        Returns:
            排序值（1-5）
        """
        if not method_code:
            return 5
        return EntityConfigManager.METHOD_SORT_MAP.get(method_code, 5)

    @staticmethod
    def _get_locked_entities() -> Dict[str, str]:
        """
        获取锁定代码的默认定义

        Returns:
            {code: name} 格式的锁定代码映射
        """
        return {
            code: name
            for code, name, desc in EntityConfigManager.DEFAULT_ENTITIES
            if code in EntityConfigManager.LOCKED_CODES
        }

    @staticmethod
    def _ensure_locked_codes(entities: Dict[str, str]) -> Dict[str, str]:
        """
        确保锁定代码存在于实体映射中

        Args:
            entities: 原始实体映射

        Returns:
            包含锁定代码的实体映射
        """
        result = dict(entities)
        for code, name in EntityConfigManager._get_locked_entities().items():
            if code not in result:
                result[code] = name
        return result

    # ========== 发运主体定义 ==========

    def _backup_corrupt_file(self, path: Path) -> Optional[Path]:
        """把损坏的配置文件移走备份为 <name>.corrupt.<时间>.bak"""
        try:
            # 精确到微秒，避免同一秒内多次损坏备份互相覆盖（P2-2）
            stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
            backup = path.with_name(f'{path.name}.corrupt.{stamp}.bak')
            os.replace(path, backup)
            return backup
        except OSError as e:
            logging.error(f"备份损坏配置文件失败: {e}")
            return None

    def _load_json_file(self, path: Path):
        """读取 JSON 配置：文件不存在返回 None（静默用默认值）；
        读取/解析失败则备份原文件、记录 last_load_error 并返回 None（A8）"""
        if not path.exists():
            return None
        try:
            # utf-8-sig 兼容带 BOM 的 JSON
            with open(path, 'r', encoding='utf-8-sig') as f:
                return json.load(f)
        except Exception as e:
            backup = self._backup_corrupt_file(path)
            note = self._backup_result_text(backup)
            self.last_load_error = (
                f'读取 {path.name} 失败（{e}），{note}，'
                '本次使用默认配置')
            logging.error(self.last_load_error)
            return None

    @staticmethod
    def _backup_result_text(backup: Optional[Path]) -> str:
        """生成损坏文件备份结果文案（R7）：不得在备份失败时谎报已备份

        失败文案固定为需求约定的“备份失败，原文件保留”，调用方的
        last_load_error 已包含文件名，避免在固定短语中间插入变量名。
        """
        if backup is None:
            return '备份失败，原文件保留'
        return f'原文件已备份为 {backup.name}'

    @staticmethod
    def _is_valid_definitions(entities) -> bool:
        """校验定义结构：必须是 [(code, name, desc), ...]，且三项均为字符串

        code 必须可哈希且可安全用于集合/字典键；非字符串（list/dict/int/None）
        一律视为损坏配置，交给 load_definitions 备份并回退默认值（R4）。
        """
        if not isinstance(entities, list):
            return False
        for item in entities:
            if not isinstance(item, (list, tuple)) or len(item) != 3:
                return False
            code, name, desc = item
            if not (isinstance(code, str)
                    and isinstance(name, str)
                    and isinstance(desc, str)):
                return False
        return True

    def load_definitions(self) -> List[Tuple[str, str, str]]:
        """
        加载发运主体定义（自动确保锁定代码存在）

        Returns:
            发运主体列表，格式为 [(code, name, desc), ...]
        """
        self.last_load_error = ''
        entities = self._load_json_file(self._entity_file)

        if entities is not None and not self._is_valid_definitions(entities):
            # 合法 JSON 但结构不对（如顶层是 dict）：同样备份并回退默认值，
            # 避免后续 {code for code,name,desc in entities} 抛未捕获异常
            backup = self._backup_corrupt_file(self._entity_file)
            note = self._backup_result_text(backup)
            self.last_load_error = (
                f'{self._entity_file.name} 结构不正确（应为 [代码, 名称, 说明] 列表），'
                f'{note}，本次使用默认配置')
            logging.error(self.last_load_error)
            entities = None

        if entities is None:
            entities = self.DEFAULT_ENTITIES.copy()

        # 确保锁定代码存在
        existing_codes = {code for code, name, desc in entities}
        locked_defaults = {
            code: (code, name, desc)
            for code, name, desc in self.DEFAULT_ENTITIES
            if code in self.LOCKED_CODES
        }
        for code, item in locked_defaults.items():
            if code not in existing_codes:
                entities.append(item)

        return entities

    def save_definitions(self, entities: List[Tuple[str, str, str]]) -> bool:
        """
        保存发运主体定义

        Args:
            entities: 发运主体列表，格式为 [(code, name, desc), ...]

        Returns:
            是否保存成功
        """
        try:
            # 先写临时文件再原子替换：写入中断不会留下半截 JSON，
            # 避免下次读取失败回退空配置、后续保存抹掉全部定义
            tmp_file = self._entity_file.with_name(self._entity_file.name + '.tmp')
            with open(tmp_file, 'w', encoding='utf-8') as f:
                json.dump(entities, f, ensure_ascii=False, indent=2)
            os.replace(tmp_file, self._entity_file)
            # P2-11：仅默认目录保存才更新全局静态缓存；自定义 config_dir
            # （测试/集成）写入的内容不得污染 get_static_entity_map()
            default_file = EntityConfigManager._default_entity_file()
            if self._entity_file == default_file:
                EntityConfigManager._cached_entity_map = {
                    code: name for code, name, desc in entities}
                EntityConfigManager._cached_entity_map_mtime_ns = (
                    EntityConfigManager._mtime_ns(default_file))
            self.last_error = ''
            return True
        except Exception as e:
            # 打包后为窗口程序（无控制台），print 用户不可见：
            # 必须记日志并暴露给 UI，否则表现为"提示保存成功、重开后配置丢失"
            self.last_error = f'写入 {self._entity_file} 失败: {e}'
            logging.error(f"保存发运主体定义失败: {self.last_error}")
            return False

    def get_entity_map(self) -> Dict[str, str]:
        """
        获取发运主体映射（code -> "code-name" 格式）

        Returns:
            发运主体映射字典
        """
        entities = self.load_definitions()
        return {code: f'{code}-{name}' for code, name, desc in entities}

    # ========== 预设管理 ==========

    def load_presets(self) -> Dict:
        """
        加载预设配置

        Returns:
            预设配置字典
        """
        default_config = {
            "presets": {},
            "current_preset": "输送机发运"
        }

        self.last_load_error = ''
        config = self._load_json_file(self._preset_file)
        if config is not None:
            valid = (isinstance(config, dict)
                     and isinstance(config.get('presets'), dict)
                     and isinstance(config.get('current_preset', ''), str))
            if valid:
                return config
            backup = self._backup_corrupt_file(self._preset_file)
            note = self._backup_result_text(backup)
            self.last_load_error = (
                f'{self._preset_file.name} 结构不正确（presets 应为字典），'
                f'{note}，本次使用默认配置')
            logging.error(self.last_load_error)

        return default_config

    def save_presets(self, config: Dict) -> bool:
        """
        保存预设配置

        Args:
            config: 预设配置字典

        Returns:
            是否保存成功
        """
        try:
            # 先写临时文件再原子替换：写入中断不会留下半截 JSON，
            # 避免 load_presets 读取失败回退空配置、后续保存抹掉全部预设
            tmp_file = self._preset_file.with_name(self._preset_file.name + '.tmp')
            with open(tmp_file, 'w', encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
            os.replace(tmp_file, self._preset_file)
            self.last_error = ''
            return True
        except Exception as e:
            self.last_error = f'写入 {self._preset_file} 失败: {e}'
            logging.error(f"保存预设配置失败: {self.last_error}")
            return False

    def get_preset_names(self) -> List[str]:
        """
        获取所有预设名称

        Returns:
            预设名称列表
        """
        config = self.load_presets()
        return list(config.get('presets', {}).keys())

    def get_current_preset_name(self) -> str:
        """
        获取当前预设名称

        Returns:
            当前预设名称
        """
        config = self.load_presets()
        return config.get('current_preset', '')

    def set_current_preset(self, name: str) -> bool:
        """
        设置当前预设

        Args:
            name: 预设名称

        Returns:
            是否设置成功
        """
        config = self.load_presets()
        config['current_preset'] = name
        return self.save_presets(config)

    def get_preset(self, name: str) -> Optional[Dict]:
        """
        获取指定预设

        Args:
            name: 预设名称

        Returns:
            预设配置，不存在返回 None
        """
        config = self.load_presets()
        return config.get('presets', {}).get(name)

    def save_preset(self, name: str, entities: Dict[str, str]) -> bool:
        """
        保存预设（自动确保锁定代码存在）

        Args:
            name: 预设名称
            entities: 发运主体映射 {code: name}

        Returns:
            是否保存成功
        """
        config = self.load_presets()
        presets = config.get('presets', {})
        # 确保锁定代码存在
        entities_with_locked = EntityConfigManager._ensure_locked_codes(entities)
        presets[name] = {
            'description': f'{name}配置',
            'entities': entities_with_locked
        }
        config['presets'] = presets
        config['current_preset'] = name
        return self.save_presets(config)

    def delete_preset(self, name: str) -> bool:
        """
        删除预设

        Args:
            name: 预设名称

        Returns:
            是否删除成功
        """
        config = self.load_presets()
        presets = config.get('presets', {})

        if name not in presets:
            return False

        if len(presets) <= 1:
            return False  # 至少保留一个预设

        del presets[name]

        # 如果删除的是当前预设，切换到第一个可用预设
        if config.get('current_preset') == name:
            remaining = list(presets.keys())
            if remaining:
                config['current_preset'] = remaining[0]

        config['presets'] = presets
        return self.save_presets(config)

    def create_preset(self, name: str) -> bool:
        """
        创建新预设（默认包含锁定代码）

        Args:
            name: 预设名称

        Returns:
            是否创建成功
        """
        config = self.load_presets()
        presets = config.get('presets', {})

        if name in presets:
            return False  # 已存在

        # 新建预设默认包含锁定代码
        presets[name] = {
            'description': f'{name}配置',
            'entities': EntityConfigManager._get_locked_entities()
        }
        config['presets'] = presets
        return self.save_presets(config)

    def reset_presets(self) -> bool:
        """
        重置预设为默认值

        Returns:
            是否重置成功
        """
        default_entities = {code: name for code, name, desc in self.DEFAULT_ENTITIES}
        default_config = {
            "presets": {
                "输送机发运": {
                    "description": "刮板输送机发运配置",
                    "entities": default_entities
                }
            },
            "current_preset": "输送机发运"
        }
        return self.save_presets(default_config)
