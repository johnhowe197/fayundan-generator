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

# 可写数据目录统一由 helpers 决定：开发环境为脚本所在目录；打包后优先
# EXE 所在目录，不可写时回退 %APPDATA%\ShippingOrderGenerator（见 docs/打包发布说明.md）
from utils.helpers import get_log_file, get_writable_app_dir
from version import APP_VERSION

app_data_dir = get_writable_app_dir()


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

if _stdout_wrap_error is not None:
    logging.debug(f'控制台输出编码包装失败（不影响主流程）: {_stdout_wrap_error}')

logging.info(f'数据目录: {app_data_dir}')
if getattr(sys, 'frozen', False) and app_data_dir != Path(sys.executable).parent:
    logging.warning(f'EXE 所在目录不可写，用户数据改存: {app_data_dir}')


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

        # 尝试显示错误对话框
        try:
            from PyQt5.QtWidgets import QApplication, QMessageBox
            app = QApplication(sys.argv)
            QMessageBox.critical(
                None,
                "启动失败",
                f"程序启动失败:\n\n{type(e).__name__}: {str(e)}"
            )
        except Exception:
            logging.debug('启动失败弹窗显示失败', exc_info=True)

        raise


if __name__ == '__main__':
    main()
