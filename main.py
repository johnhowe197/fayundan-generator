"""
发运单生成器 - 主程序入口

项目名称：发运单生成器（桌面版）
版本：见 version.py（唯一版本来源）
创建日期：2026-06-06
描述：离线桌面应用，实现多级BOM数据导入、树结构可视化、发运配置维护、自动计算和发运单导出
"""

import sys
import os
import traceback
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

# 统一控制台编码，避免中文乱码
_stdout_wrap_error = None
try:
    if sys.platform == 'win32':
        try:
            import ctypes
            # 控制台代码页切到 65001(UTF-8)，与下方 UTF-8 输出保持一致，
            # 否则 GBK(936) 控制台会把 UTF-8 字节显示为乱码
            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleCP(65001)
        except Exception:
            pass  # 无控制台（打包为 --windowed）时忽略
    for _stream in (sys.stdout, sys.stderr):
        if _stream is not None:
            # 管道/IDE 终端默认使用 GBK(cp936)，统一改为 UTF-8
            _stream.reconfigure(encoding='utf-8', errors='replace')
except Exception as e:
    _stdout_wrap_error = e

# 添加当前目录到Python路径
app_dir = Path(__file__).parent
sys.path.insert(0, str(app_dir))

# 可写数据目录统一由 helpers 决定：开发环境为脚本所在目录；安装版统一落
# %APPDATA%\ShippingOrderGenerator（不写 Program Files），便携版可写 EXE 目录
# （见 docs/打包发布说明.md）
from utils.helpers import (
    get_log_file,
    get_writable_app_dir,
    is_frozen,
    migrate_legacy_install_data,
)
from version import APP_VERSION

app_data_dir = get_writable_app_dir()
_migrated_legacy_files = []
_preset_merge_report = None
if is_frozen():
    # 在任何 EntityConfigManager 播种出厂默认前，无损迁移旧安装目录遗留的用户配置/进度
    # （仅复制目标不存在的文件，绝不覆盖用户已在当前数据目录修改过的配置）
    _migrated_legacy_files = migrate_legacy_install_data(
        Path(sys.executable).parent, app_data_dir)
    # 升级到新版本后，按 builtin_version 自动将新出厂预设无损合入用户预设库
    # （仅新增预设和补齐缺失代码，绝不覆盖用户已修改的发运主体名称）
    try:
        from core.entity_config import EntityConfigManager
        _preset_merge_report = EntityConfigManager().merge_builtin_presets(
            mode='safe', force=False)
    except Exception:
        _preset_merge_report = None

# 单实例锁文件名：固定放在可写数据目录下，绝不使用 PyInstaller 的
# _MEIxxxx 临时解压目录（onefile 每次启动解压路径都不同，无法跨实例互斥）
LOCK_FILE_NAME = 'app.lock'

_instance_lock = None
_instance_lock_warning = ''


def _show_already_running_message(lock_path, lock_info=None):
    """已有实例时显示中文提示（windowed 打包下没有控制台，必须弹窗）。"""
    pid_text = ''
    if lock_info and lock_info[0] and lock_info[1]:
        pid_text = f'（PID: {lock_info[1]}）'
    title = '发运单生成器已在运行'
    text = (
        f'检测到发运单生成器已在运行{pid_text}。\n\n'
        '为避免多个实例同时写入日志、配置和进度文件，本次启动已退出。\n'
        '请切换到已打开的窗口。\n\n'
        '如果确认没有正在使用的窗口（上次可能异常退出），\n'
        '请稍等几秒后重试；锁会在上次进程结束后自动失效。\n\n'
        f'锁文件：{lock_path}'
    )
    try:
        from PyQt5.QtWidgets import QApplication, QMessageBox
        _app = QApplication.instance() or QApplication([])
        QMessageBox.information(None, title, text)
        return
    except Exception:
        pass  # 无显示环境/启动早期 Qt 不可用，走原生兜底

    try:
        # windowed 模式下 sys.stderr 可能为 None，用系统弹窗兜底
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x40)
    except Exception:
        if sys.stderr is not None:
            print(f'{title}: {text}', file=sys.stderr)


def _acquire_single_instance_lock(lock_path):
    """获取单实例锁。

    选型 QLockFile：锁文件路径固定、记录 PID/主机名/应用名，持有进程被强杀后
    tryLock() 能自动清理残留锁；QSharedMemory 无法给出持有者信息，且跨平台
    残留清理语义更复杂。

    Returns:
        (lock, warning)：
        - 成功：返回 (QLockFile, '')
        - 已有活动实例：显示提示后直接 sys.exit(0)
        - 锁文件无法创建：返回 (None, 告警文本)，放行启动
    """
    try:
        from PyQt5.QtCore import QLockFile
    except Exception as e:
        return None, f'单实例锁不可用（PyQt5.QtCore 导入失败），跳过检查: {e}'

    lock = QLockFile(str(lock_path))
    # 关闭“按锁文件年龄判定过期”的启发式：长运行实例不会被误判为残留；
    # 残留锁是否可清理只取决于记录的 PID 是否仍存活（强杀后可自愈）。
    lock.setStaleLockTime(0)
    if lock.tryLock(100):
        return lock, ''
    if lock.error() == QLockFile.LockFailedError:
        _show_already_running_message(lock_path, lock.getLockInfo())
        sys.exit(0)  # 需求要求：明确提示后正常退出，退出码 0
    # 权限/未知错误不阻断启动；正常数据目录已通过真实写入探测
    return None, f'无法创建单实例锁 {lock_path}（error={lock.error()}），已跳过检查'


if __name__ == '__main__':
    # 必须在 _setup_logging 之前获取：否则第二个实例已经打开并可能写坏同一 error.log。
    # 被测试/工具 import main 时不加锁，保持模块可导入（tests C10-7）。
    _instance_lock, _instance_lock_warning = _acquire_single_instance_lock(
        app_data_dir / LOCK_FILE_NAME)


def _setup_logging(log_file, debug=None):
    """配置日志：文件轮转 + 控制台同格式同级别

    默认 INFO；环境变量 FAYUNDAN_DEBUG=1/true/yes/on 时开启 DEBUG。
    文件 handler 创建失败（只读目录）不阻断启动，回退为仅控制台输出。
    """
    if debug is None:
        debug = os.environ.get('FAYUNDAN_DEBUG', '').strip().lower() in (
            '1', 'true', 'yes', 'on')
    level = logging.DEBUG if debug else logging.INFO
    fmt = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')

    handlers = []
    try:
        file_handler = RotatingFileHandler(
            str(log_file), maxBytes=5 * 1024 * 1024,
            backupCount=3, encoding='utf-8')
        file_handler.setLevel(level)
        file_handler.setFormatter(fmt)
        handlers.append(file_handler)
    except OSError as e:
        # 只读目录不能阻断启动：控制台仍可用；windowed 模式 sys.stderr 可能为 None
        if sys.stderr is not None:
            print(f'警告: 无法写入日志文件 {log_file}（{e}），仅输出到控制台',
                  file=sys.stderr)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(fmt)
    handlers.append(console_handler)

    logging.basicConfig(level=level, handlers=handlers, force=True)


# 设置日志
log_file = get_log_file()
_setup_logging(log_file)

if _instance_lock_warning:
    logging.warning(_instance_lock_warning)
if _instance_lock is not None:
    logging.info(f'单实例锁: {app_data_dir / LOCK_FILE_NAME}')

if _stdout_wrap_error is not None:
    logging.debug(f'控制台输出编码包装失败（不影响主流程）: {_stdout_wrap_error}')

logging.info(f'数据目录: {app_data_dir}')
if _migrated_legacy_files:
    logging.info(f'已从旧安装目录无损迁移 {len(_migrated_legacy_files)} 个文件: {_migrated_legacy_files}')
if _preset_merge_report and not _preset_merge_report.get('skipped'):
    if _preset_merge_report.get('changed'):
        logging.info(
            '内置预设已无损合并（v%s）：新增预设=%s，补齐代码=%s，保留本地冲突=%d 项',
            _preset_merge_report.get('builtin_version', ''),
            _preset_merge_report.get('added_presets', []),
            _preset_merge_report.get('updated_presets', {}),
            len(_preset_merge_report.get('conflicts', [])),
        )
    elif _preset_merge_report.get('conflicts'):
        logging.info(
            '内置预设（v%s）检测到 %d 项名称差异，已全部保留本地修改',
            _preset_merge_report.get('builtin_version', ''),
            len(_preset_merge_report.get('conflicts', [])),
        )
if getattr(sys, 'frozen', False) and app_data_dir != Path(sys.executable).parent:
    logging.info(f'安装目录与用户数据目录分离，当前数据目录: {app_data_dir}')


def _show_fatal_startup_error(title: str, text: str) -> None:
    """windowed 打包下启动失败时的多层弹窗兜底，避免静默闪退。"""
    try:
        from PyQt5.QtWidgets import QApplication, QMessageBox
        _app = QApplication.instance() or QApplication(sys.argv)
        QMessageBox.critical(None, title, text)
        return
    except Exception:
        pass
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)
    except Exception:
        if sys.stderr is not None:
            print(f'{title}: {text}', file=sys.stderr)


def main():
    """主函数"""
    logging.info("程序启动中...")

    try:
        from PyQt5.QtWidgets import QApplication, QMessageBox
        from PyQt5.QtGui import QFont
        from PyQt5.QtCore import Qt

        logging.info("PyQt5导入成功")

        # 创建应用程序
        app = QApplication(sys.argv)
        logging.info("应用程序创建成功")

        # 设置应用程序字体
        font = QFont("Microsoft YaHei", 10)
        app.setFont(font)

        # 设置应用程序样式
        app.setStyle('Fusion')

        # 设置应用程序信息
        app.setApplicationName("发运单生成器")
        app.setApplicationVersion(APP_VERSION)
        app.setOrganizationName("WJH")

        # 设置窗口/任务栏图标（打包后在 _internal/assets/app.ico；开发环境在项目 assets/）
        try:
            from PyQt5.QtGui import QIcon
            from utils.helpers import get_bundle_dir
            _icon_path = get_bundle_dir() / 'assets' / 'app.ico'
            if _icon_path.exists():
                app.setWindowIcon(QIcon(str(_icon_path)))
        except Exception:
            logging.debug('窗口图标设置失败', exc_info=True)

        # 设置异常钩子
        def exception_hook(exc_type, exc_value, exc_traceback):
            """全局异常处理"""
            if issubclass(exc_type, KeyboardInterrupt):
                sys.__excepthook__(exc_type, exc_value, exc_traceback)
                return

            error_msg = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
            logging.error(f"未处理的异常: {error_msg}")

            # 弹窗提示，避免打包（console=False）后异常表现为"静默闪退"，
            # 用户和开发者都无从知晓。弹窗失败不影响日志记录。
            try:
                from PyQt5.QtWidgets import QMessageBox
                QMessageBox.critical(
                    None, "程序错误",
                    f"发生未处理的异常：\n\n{type(exc_value).__name__}: {exc_value}\n\n"
                    f"详细信息已记录到 error.log"
                )
            except Exception:
                logging.debug('未处理异常弹窗显示失败', exc_info=True)

        sys.excepthook = exception_hook

        # 导入并显示主窗口
        logging.info("正在导入MainWindow...")
        from ui.main_window import MainWindow

        logging.info("正在创建MainWindow...")
        window = MainWindow()

        logging.info("正在显示窗口...")
        window.show()

        logging.info("程序启动成功，进入事件循环")

        # 运行应用程序
        exit_code = app.exec_()
        logging.info(f"程序退出，退出码: {exit_code}")
        sys.exit(exit_code)

    except Exception as e:
        # 记录错误
        error_msg = traceback.format_exc()
        logging.error(f"程序启动错误: {error_msg}")

        # 打印到控制台
        print("=" * 60)
        print("程序启动错误!")
        print("=" * 60)
        print(f"错误类型: {type(e).__name__}")
        print(f"错误信息: {str(e)}")
        print("=" * 60)

        # 尝试显示错误对话框（Qt 失败时退回 Windows 原生弹窗，避免无控制台静默闪退）
        _show_fatal_startup_error(
            "启动失败",
            f"程序启动失败:\n\n{type(e).__name__}: {str(e)}\n\n"
            f"数据目录：{app_data_dir}\n"
            "可检查权限或通过环境变量 SOG_DATA_DIR 指定可写数据目录。"
        )

        raise


if __name__ == '__main__':
    try:
        main()
    finally:
        # 正常退出/异常退出都显式释放；异常强杀时由 QLockFile 的 PID 检测自愈
        if _instance_lock is not None:
            _instance_lock.unlock()
