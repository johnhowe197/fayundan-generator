"""
辅助函数模块

提供常用的辅助函数
"""

import os
import sys
import math
import logging
import shutil
import tempfile
from pathlib import Path
from typing import Callable, Optional


def is_frozen() -> bool:
    """
    判断当前是否运行在 PyInstaller 打包环境

    Returns:
        True 表示运行于打包后的 EXE 环境
    """
    return getattr(sys, 'frozen', False)


def get_bundle_dir() -> Path:
    """
    获取只读资源目录

    打包环境下为 PyInstaller 的 _MEIPASS 解压目录（存放打包进 EXE 的
    出厂默认资源，程序退出即被清空，只读）；开发环境下为项目根目录。

    Returns:
        只读资源根目录
    """
    if is_frozen():
        return Path(sys._MEIPASS)
    return Path(__file__).parent.parent


# APPDATA 下的应用目录名（ASCII，避免第三方工具处理中文路径时出错；界面仍显示中文名）
APP_DIR_NAME = 'ShippingOrderGenerator'
# 数据目录覆盖环境变量（企业统一管控或排障时可显式指定）
DATA_DIR_ENV_VAR = 'SOG_DATA_DIR'
# 显式便携模式标记（EXE 同目录放此文件即优先使用 EXE 目录存数据）
PORTABLE_FLAG_NAME = 'portable.flag'
# 安装版标记（Inno Setup 安装器写入，或存在 unins000.exe 时同样识别为安装版）
INSTALLED_FLAG_NAME = 'installed.flag'
# 旧安装目录数据迁移完成标记（写在可写数据目录内，避免重复扫描）
LEGACY_MIGRATED_MARKER = '.legacy_migrated'
# 写探测使用的文件名前缀（实际文件名由 mkstemp 唯一生成，避免覆盖用户同名文件）
_PROBE_FILE_PREFIX = '.shipping_write_probe_'
# 可写目录在进程内的缓存，避免每次调用都写盘探测
_resolved_app_dir: Optional[Path] = None


def _probe_single_dir(path: Path) -> bool:
    """对单个目录做真实写入探测：建目录 + 用 mkstemp 写/删探针文件"""
    probe_path = None
    try:
        path.mkdir(parents=True, exist_ok=True)
        fd, probe_path = tempfile.mkstemp(dir=str(path), prefix=_PROBE_FILE_PREFIX)
        os.close(fd)
        return True
    except OSError:
        return False
    finally:
        if probe_path:
            try:
                os.unlink(probe_path)
            except OSError:
                pass


def _probe_writable_dir(path: Path) -> bool:
    """真实写入探测：校验根目录以及已存在的运行期子目录均真正可写

    目录路径被同名文件占用时 mkdir 抛 FileExistsError（OSError 子类），
    返回 False，可被测试稳定复现“不可写”。
    若根目录下已存在 config/progress 子目录（例如管理员曾运行过创建了只读子目录），
    一并探测这些已存在子目录是否可写，避免“根目录可写但 config 只读”的半可写误判。
    """
    if not _probe_single_dir(path):
        return False
    for sub_name in ('config', 'progress'):
        sub = path / sub_name
        if sub.exists():
            if not sub.is_dir() or not _probe_single_dir(sub):
                return False
    return True


def _is_installed_layout(exe_dir: Path) -> bool:
    """判断 EXE 所在目录是否为安装版布局（安装器标记或 Inno 卸载程序存在）"""
    try:
        return (
            (exe_dir / INSTALLED_FLAG_NAME).exists()
            or (exe_dir / 'unins000.exe').exists()
        )
    except OSError:
        return False


def _is_portable_layout(exe_dir: Path) -> bool:
    """判断 EXE 所在目录是否显式声明便携模式"""
    try:
        return (exe_dir / PORTABLE_FLAG_NAME).exists()
    except OSError:
        return False


def _appdata_app_dir() -> Path:
    """获取 APPDATA 下的应用数据目录（环境变量缺失时回退默认位置）"""
    base = os.environ.get('APPDATA')
    root = Path(base) if base else Path.home() / 'AppData' / 'Roaming'
    return root / APP_DIR_NAME


def _localappdata_app_dir() -> Path:
    """获取 LOCALAPPDATA 下的应用数据目录（作为 APPDATA 不可写时的持久化兜底）"""
    base = os.environ.get('LOCALAPPDATA')
    root = Path(base) if base else Path.home() / 'AppData' / 'Local'
    return root / APP_DIR_NAME


def _temp_app_dir() -> Path:
    """临时目录兜底位置（仅保证能启动，数据可能重启后丢失）"""
    return Path(tempfile.gettempdir()) / APP_DIR_NAME


def _resolve_writable_app_dir(
        exe_dir: Path,
        appdata_dir: Path,
        probe: Callable[[Path], bool] = _probe_writable_dir,
        localappdata_dir: Optional[Path] = None,
        env_dir: Optional[Path] = None,
        is_installed: Optional[bool] = None,
        is_portable: Optional[bool] = None) -> Path:
    """纯函数：按优先级选择可写目录，不做缓存，便于测试注入

    优先级：
    1. env_dir（显式环境变量 SOG_DATA_DIR，且可写）
    2. 显式便携模式（portable.flag 存在）→ 优先 exe_dir，不可写回退 appdata_dir
    3. 安装版（installed.flag 或 unins000.exe 存在）→ 统一优先 appdata_dir
       （无论管理员还是普通用户都不写安装目录，避免数据分裂与升级风险）
    4. 历史绿色便携包（无标记）→ 沿用优先 exe_dir，不可写回退 appdata_dir
    5. 兜底：localappdata_dir → temp_dir
    """
    if env_dir is not None and probe(env_dir):
        return env_dir

    portable = _is_portable_layout(exe_dir) if is_portable is None else is_portable
    installed = _is_installed_layout(exe_dir) if is_installed is None else is_installed

    if portable:
        candidates = [exe_dir, appdata_dir]
    elif installed:
        # 安装版绝不因管理员权限而写回 Program Files，彻底杜绝管理员/普通用户脑裂
        candidates = [appdata_dir]
    else:
        candidates = [exe_dir, appdata_dir]

    if localappdata_dir is not None and localappdata_dir not in candidates:
        candidates.append(localappdata_dir)

    for candidate in candidates:
        if probe(candidate):
            return candidate

    # 最后兜底：临时目录。仅保证能启动，日志/配置重启后可能丢失
    temp_dir = _temp_app_dir()
    probe(temp_dir)
    return temp_dir


def get_writable_app_dir() -> Path:
    """
    获取可写的应用数据目录

    开发环境下为项目根目录；打包环境下：
    - 若设置了 SOG_DATA_DIR 环境变量且可写，优先使用；
    - 显式便携模式（EXE 同目录含 portable.flag）优先 EXE 目录；
    - 安装版（含 installed.flag 或 unins000.exe）一律使用
      %APPDATA%\\ShippingOrderGenerator，避免管理员与普通用户数据目录分裂，
      也保证覆盖升级/卸载不会触碰用户配置；
    - 历史未标记绿色包优先可写 EXE 目录，不可写时回退 %APPDATA%；
    - 仍不可写则依次回退 %LOCALAPPDATA% 与临时目录（仅保证能启动）。

    Returns:
        可写应用数据根目录
    """
    global _resolved_app_dir
    if _resolved_app_dir is not None:
        return _resolved_app_dir
    if is_frozen():
        exe_dir = Path(sys.executable).parent
        appdata_dir = _appdata_app_dir()
        localappdata_dir = _localappdata_app_dir()
        raw_env = os.environ.get(DATA_DIR_ENV_VAR, '').strip()
        env_dir = Path(raw_env) if raw_env else None
        _resolved_app_dir = _resolve_writable_app_dir(
            exe_dir,
            appdata_dir,
            localappdata_dir=localappdata_dir,
            env_dir=env_dir,
        )
        if _resolved_app_dir == _temp_app_dir():
            logging.error(
                '数据目录均不可写，已回退临时目录（数据可能丢失）：%s',
                _resolved_app_dir)
        elif env_dir is not None and _resolved_app_dir != env_dir:
            logging.warning(
                '环境变量 %s=%s 不可写，已改用：%s',
                DATA_DIR_ENV_VAR, env_dir, _resolved_app_dir)
        elif _resolved_app_dir != exe_dir:
            logging.info('用户数据目录：%s', _resolved_app_dir)
    else:
        _resolved_app_dir = Path(__file__).parent.parent
    return _resolved_app_dir


def migrate_legacy_install_data(exe_dir: Path, data_dir: Path) -> list:
    """无损迁移旧安装目录遗留的用户配置与进度到当前可写数据目录

    仅当 exe_dir != data_dir 且尚未迁移时执行。
    原则：
    - 仅以只读方式读取 exe_dir/config/*.json 与 exe_dir/progress/*.xlsx
      （不触碰 _internal/config，也不修改只读的 Program Files 目录，普通权限可用）；
    - 目标文件已存在时严格跳过，绝不覆盖用户已在当前数据目录修改过的配置或进度；
    - 必须在 EntityConfigManager 播种出厂默认配置之前调用，以便旧配置优先保留。

    Returns:
        本次成功复制的相对路径列表（如 ['config/entity_definition.json']）
    """
    copied = []
    try:
        if exe_dir.resolve() == data_dir.resolve():
            return copied
    except OSError:
        if exe_dir == data_dir:
            return copied

    marker = data_dir / LEGACY_MIGRATED_MARKER
    if marker.exists():
        return copied

    legacy_config = exe_dir / 'config'
    legacy_progress = exe_dir / 'progress'
    has_legacy = False

    targets = [
        (legacy_config, data_dir / 'config', '*.json'),
        (legacy_progress, data_dir / 'progress', '*.xlsx'),
    ]
    for src_dir, dst_dir, pattern in targets:
        try:
            if not src_dir.is_dir():
                continue
            files = sorted(src_dir.glob(pattern))
        except OSError:
            continue
        if not files:
            continue
        has_legacy = True
        try:
            dst_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            logging.warning('旧数据迁移跳过（无法创建目标目录 %s）：%s', dst_dir, e)
            continue
        for src_file in files:
            if not src_file.is_file():
                continue
            dst_file = dst_dir / src_file.name
            if dst_file.exists():
                # 绝不覆盖目标目录中已有的用户文件
                continue
            try:
                shutil.copy2(src_file, dst_file)
                copied.append(f'{src_dir.name}/{src_file.name}')
            except OSError as e:
                logging.warning('旧数据迁移跳过 %s：%s', src_file, e)

    if has_legacy:
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            marker.write_text(
                f'migrated_from={exe_dir}\ncopied={len(copied)}\n',
                encoding='utf-8',
            )
        except OSError:
            pass
    return copied


def reset_writable_app_dir_cache() -> None:
    """测试专用：清除进程内缓存（生产代码不应调用）"""
    global _resolved_app_dir
    _resolved_app_dir = None


def get_log_file() -> Path:
    """日志路径唯一来源，保证与 config/progress 同根"""
    return get_writable_app_dir() / 'error.log'


def seed_file_from_bundle(bundle_file: Path, writable_file: Path) -> None:
    """
    首次运行时把出厂默认文件从只读资源目录播种到可写目录

    仅当可写文件不存在、且打包资源中存在该文件时复制，避免覆盖用户数据。

    Args:
        bundle_file: 只读资源目录中的出厂文件路径
        writable_file: 可写目录中的目标文件路径
    """
    try:
        if writable_file.exists() or not bundle_file.exists():
            return
        # PyInstaller 5 onedir 下 _MEIPASS == EXE 目录，源/目标可能是同一文件
        if bundle_file.resolve() == writable_file.resolve():
            return
        writable_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(bundle_file, writable_file)
    except OSError:
        # 播种失败不致命：后续读取会回退到内置默认值
        pass


def get_app_dir() -> Path:
    """
    获取应用程序目录

    Returns:
        应用程序根目录
    """
    return Path(__file__).parent.parent


def get_output_dir() -> Path:
    """
    获取输出目录

    Returns:
        输出目录路径，如果不存在则创建
    """
    output_dir = get_app_dir() / "output"
    output_dir.mkdir(exist_ok=True)
    return output_dir


def get_assets_dir() -> Path:
    """
    获取资源目录

    Returns:
        资源目录路径
    """
    return get_app_dir() / "assets"


def ensure_dir(dir_path: Path) -> Path:
    """
    确保目录存在，不存在则创建

    Args:
        dir_path: 目录路径

    Returns:
        目录路径
    """
    dir_path.mkdir(parents=True, exist_ok=True)
    return dir_path


def format_quantity(value) -> str:
    """安全格式化数量，供 UI 显示使用（A4）

    None/NaN/inf 返回空串（解析层保留的空数量交由计算引擎 fail-loud，
    UI 刷新阶段绝不能把 NaN 交给 int() 导致崩溃）；
    整数值不带 .0，小数用 %g 紧凑显示。
    """
    if value is None:
        return ''
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    if math.isnan(f) or math.isinf(f):
        return ''
    return str(int(f)) if f.is_integer() else f'{f:g}'


# 可安全替换的文档后缀：只有这些后缀会被目标后缀替换，
# 其余后缀（版本号/多段后缀等）一律追加，避免 "发运单 v2.3" → "发运单 v2.xlsx"
DOCUMENT_SUFFIXES = {'.xlsx', '.xls', '.xlsm', '.csv', '.txt', '.pdf'}


def ensure_suffix(path, suffix: str) -> str:
    """确保文件路径带指定后缀（C5）

    Args:
        path: 用户选择的文件路径（str 或 Path）
        suffix: 目标后缀，可带或不带前导点（'.xlsx' / 'xlsx'）

    Returns:
        规范化后的字符串路径

    异常:
        ValueError: 路径是目录、末段为 '.'/'..'、文件名为空、
                    文件名仅由点/空格组成、目标后缀无有效字符

    兼容:
        path 为 None/'' -> ''
        suffix 为空 -> str(path) 原样返回
        path 已是目标后缀（大小写不敏感）-> 保留原路径（仅剥除尾点/尾空格）
    """
    raw = '' if path is None else str(path)
    if not raw:
        return ''
    target = str(suffix or '').strip()
    if not target:
        return raw
    if not target.startswith('.'):
        target = '.' + target
    if not target.strip('.'):
        raise ValueError(f'目标后缀无效：{suffix!r}')

    # 目录判定：统一分隔符后检查末尾斜杠与末段 '.'/'..'，
    # 避免 Path.with_suffix 把目录当成文件名补后缀（如 C:/dir/ → C:/dir.xlsx）
    normalized = raw.replace('\\', '/')
    tail = normalized.rstrip('/')
    last = tail.rsplit('/', 1)[-1] if tail else ''
    if normalized.endswith('/') or last in ('.', '..'):
        raise ValueError(f'保存路径不能是目录：{raw}')

    p = Path(raw)
    name = p.name
    if not name:
        raise ValueError(f'保存路径缺少文件名：{raw}')
    if p.is_dir():
        raise ValueError(f'保存路径是已存在的目录：{raw}')

    # Windows 文件名不允许尾点和尾空格，先剥除再判断后缀
    stem = name.rstrip(' .')
    if not stem:
        raise ValueError(f'保存路径缺少有效文件名：{raw}')

    current = Path(stem).suffix
    if current.lower() == target.lower():
        new_name = stem                   # 尾点被剥除时也要重建
    elif current.lower() in DOCUMENT_SUFFIXES:
        new_name = stem[:-len(current)] + target
    else:
        new_name = stem + target          # 版本号/多段后缀：追加，不替换

    if new_name == name:
        return raw
    return str(Path(p.parent) / new_name)


def format_number(num: float, decimals: int = 2) -> str:
    """
    格式化数字

    Args:
        num: 数字
        decimals: 小数位数

    Returns:
        格式化后的字符串
    """
    # 处理 None / NaN，避免格式化抛异常
    if num is None:
        return ''
    if isinstance(num, float) and num != num:  # NaN（NaN != NaN）
        return ''
    if decimals == 0:
        return f"{round(num):,}"  # 四舍五入而非截断
    else:
        return f"{num:,.{decimals}f}"


def get_entity_name(entity_code: str) -> str:
    """
    获取发运主体名称（不带代码前缀，委托给 EntityConfigManager 统一管理）

    与 models.bom_node.get_entity_name 行为一致，返回纯名称（如"机头"）。
    如需带前缀的显示名（如"01-机头"），请改用 get_entity_display_name。

    Args:
        entity_code: 发运主体代码

    Returns:
        发运主体名称（纯名称，不带前缀）
    """
    from core.entity_config import EntityConfigManager
    return EntityConfigManager.get_entity_name(entity_code)


def get_method_name(method_code: str) -> str:
    """
    获取发运方式名称

    Args:
        method_code: 发运方式代码

    Returns:
        发运方式名称
    """
    name_map = {
        'A': '散装',
        'B': '打捆',
        'C': '装箱',
        'D': '特殊'
    }
    return name_map.get(method_code, method_code)


def sanitize_filename(filename: str) -> str:
    """
    清理文件名，移除非法字符

    Args:
        filename: 原始文件名

    Returns:
        清理后的文件名
    """
    # 移除非法字符
    illegal_chars = ['<', '>', ':', '"', '/', '\\', '|', '?', '*']
    for char in illegal_chars:
        filename = filename.replace(char, '_')

    return filename


def get_file_extension(file_path: str) -> str:
    """
    获取文件扩展名

    Args:
        file_path: 文件路径

    Returns:
        文件扩展名（小写，包含点号）
    """
    return Path(file_path).suffix.lower()


def is_excel_file(file_path: str) -> bool:
    """
    判断是否为Excel文件

    Args:
        file_path: 文件路径

    Returns:
        是否为Excel文件
    """
    return get_file_extension(file_path) in ['.xlsx', '.xls']


def is_csv_file(file_path: str) -> bool:
    """
    判断是否为CSV文件

    Args:
        file_path: 文件路径

    Returns:
        是否为CSV文件
    """
    return get_file_extension(file_path) == '.csv'


def get_project_id_from_filename(filename: str) -> Optional[str]:
    """
    从文件名中提取项目编号

    Args:
        filename: 文件名

    Returns:
        项目编号，如果未找到则返回None
    """
    import re

    # 尝试匹配常见的项目编号格式
    patterns = [
        r'(LS\d+)',           # LS098
        r'(ls\d+)',           # ls098
        r'([A-Z]{2}\d+)',    # AB123
    ]

    for pattern in patterns:
        match = re.search(pattern, filename, re.IGNORECASE)
        if match:
            return match.group(1).upper()

    return None
