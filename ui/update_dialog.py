# -*- coding: utf-8 -*-
"""
在线更新弹窗与后台工作线程（PyQt5）
"""

from __future__ import annotations

import logging
import threading
from typing import Callable, Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from core.updater import (
    DEFAULT_RELEASE_PAGE,
    DownloadCancelledError,
    DownloadResult,
    UpdateCheckResult,
    UpdateManifest,
    UpdaterError,
    check_for_update,
    download_update,
    is_installed_mode,
    launch_installer,
    load_update_state,
    open_url_safely,
    reveal_in_explorer,
    set_auto_check,
    set_skipped_version,
)
from version import APP_VERSION


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f'{num_bytes} B'
    if num_bytes < 1024 * 1024:
        return f'{num_bytes / 1024:.1f} KB'
    return f'{num_bytes / (1024 * 1024):.1f} MB'


class UpdateCheckThread(QThread):
    """后台检查更新线程"""

    check_finished = pyqtSignal(object)

    def __init__(self, ignore_skipped: bool = True, parent=None):
        super().__init__(parent)
        self._ignore_skipped = ignore_skipped

    def run(self):
        result = check_for_update(
            current_version=APP_VERSION,
            ignore_skipped=self._ignore_skipped,
        )
        self.check_finished.emit(result)


class UpdateDownloadThread(QThread):
    """后台下载并校验安装包线程"""

    progress_changed = pyqtSignal(int, int)
    download_finished = pyqtSignal(object, str, bool)  # (DownloadResult|None, error, cancelled)

    def __init__(self, manifest: UpdateManifest, parent=None):
        super().__init__(parent)
        self._manifest = manifest
        self._cancel_event = threading.Event()

    def request_cancel(self):
        self._cancel_event.set()

    def run(self):
        def _on_progress(downloaded: int, total: int, _url: str):
            self.progress_changed.emit(int(downloaded), int(total))

        try:
            result = download_update(
                self._manifest,
                progress_cb=_on_progress,
                cancel_check=self._cancel_event.is_set,
            )
            self.download_finished.emit(result, '', False)
        except DownloadCancelledError as e:
            self.download_finished.emit(None, str(e), True)
        except UpdaterError as e:
            self.download_finished.emit(None, str(e), False)
        except Exception as e:
            logging.exception('下载更新发生未预期错误')
            self.download_finished.emit(None, f'下载失败：{e}', False)


class UpdateDialog(QDialog):
    """软件在线更新对话框"""

    def __init__(
        self,
        parent=None,
        initial_result: Optional[UpdateCheckResult] = None,
        prepare_for_exit: Optional[Callable[[], bool]] = None,
    ):
        super().__init__(parent)
        self._prepare_for_exit = prepare_for_exit
        self._check_thread: Optional[UpdateCheckThread] = None
        self._download_thread: Optional[UpdateDownloadThread] = None
        self._current_result: Optional[UpdateCheckResult] = None

        self.setWindowTitle('软件在线更新')
        self.setMinimumWidth(520)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        self._build_ui()

        if initial_result is not None:
            self._apply_check_result(initial_result)
        else:
            self.start_check()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(16, 16, 16, 16)

        # 标题与版本信息
        self.lbl_title = QLabel(f'发运单生成器  v{APP_VERSION}')
        self.lbl_title.setStyleSheet('font-size: 15px; font-weight: bold; color: #1f2937;')
        layout.addWidget(self.lbl_title)

        self.lbl_subtitle = QLabel('更新清单源：johnhowe.online  |  安装包源：GitHub Releases')
        self.lbl_subtitle.setStyleSheet('font-size: 11px; color: #6b7280;')
        layout.addWidget(self.lbl_subtitle)

        # 状态提示框
        self.lbl_status = QLabel('正在检查更新...')
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet(
            'padding: 10px; border-radius: 6px; background-color: #f3f4f6; color: #1f2937;'
        )
        layout.addWidget(self.lbl_status)

        # 更新说明区（有新版本时显示）
        self.lbl_notes_title = QLabel('更新内容：')
        self.lbl_notes_title.setStyleSheet('font-weight: bold; color: #374151;')
        self.lbl_notes_title.setVisible(False)
        layout.addWidget(self.lbl_notes_title)

        self.txt_notes = QTextEdit()
        self.txt_notes.setReadOnly(True)
        self.txt_notes.setMaximumHeight(160)
        self.txt_notes.setVisible(False)
        layout.addWidget(self.txt_notes)

        # 下载进度区（下载时显示）
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        self.lbl_progress = QLabel('')
        self.lbl_progress.setStyleSheet('font-size: 11px; color: #4b5563;')
        self.lbl_progress.setVisible(False)
        layout.addWidget(self.lbl_progress)

        # 自动检查勾选框
        state = load_update_state()
        self.chk_auto = QCheckBox('启动后自动在后台静默检查更新')
        self.chk_auto.setChecked(state.auto_check)
        self.chk_auto.toggled.connect(self._on_auto_check_toggled)
        layout.addWidget(self.chk_auto)

        # 底部按钮栏
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.btn_release_page = QPushButton('打开发布页')
        self.btn_release_page.clicked.connect(self._on_open_release_page)
        btn_row.addWidget(self.btn_release_page)

        self.btn_copy_link = QPushButton('复制下载链接')
        self.btn_copy_link.setVisible(False)
        self.btn_copy_link.clicked.connect(self._on_copy_link)
        btn_row.addWidget(self.btn_copy_link)

        btn_row.addStretch()

        self.btn_skip = QPushButton('跳过此版本')
        self.btn_skip.setVisible(False)
        self.btn_skip.clicked.connect(self._on_skip_version)
        btn_row.addWidget(self.btn_skip)

        self.btn_recheck = QPushButton('重新检查')
        self.btn_recheck.clicked.connect(self.start_check)
        btn_row.addWidget(self.btn_recheck)

        self.btn_upgrade = QPushButton('立即升级')
        self.btn_upgrade.setVisible(False)
        self.btn_upgrade.setStyleSheet(
            'background-color: #2563eb; color: white; font-weight: bold; padding: 6px 14px;'
        )
        self.btn_upgrade.clicked.connect(self._on_start_download)
        btn_row.addWidget(self.btn_upgrade)

        self.btn_cancel_download = QPushButton('取消下载')
        self.btn_cancel_download.setVisible(False)
        self.btn_cancel_download.clicked.connect(self._on_cancel_download)
        btn_row.addWidget(self.btn_cancel_download)

        self.btn_close = QPushButton('关闭')
        self.btn_close.clicked.connect(self.close)
        btn_row.addWidget(self.btn_close)

        layout.addLayout(btn_row)

    def _set_status(self, text: str, kind: str = 'info'):
        styles = {
            'info': 'background-color: #f3f4f6; color: #1f2937; border: 1px solid #e5e7eb;',
            'success': 'background-color: #ecfdf5; color: #065f46; border: 1px solid #a7f3d0;',
            'update': 'background-color: #eff6ff; color: #1e40af; border: 1px solid #bfdbfe;',
            'error': 'background-color: #fef2f2; color: #991b1b; border: 1px solid #fecaca;',
        }
        style = styles.get(kind, styles['info'])
        self.lbl_status.setStyleSheet(f'padding: 10px; border-radius: 6px; {style}')
        self.lbl_status.setText(text)

    def _on_auto_check_toggled(self, checked: bool):
        set_auto_check(checked)

    def start_check(self):
        if self._check_thread and self._check_thread.isRunning():
            return
        if self._download_thread and self._download_thread.isRunning():
            return

        self._set_status('正在连接更新服务器检查新版本...', 'info')
        self.lbl_notes_title.setVisible(False)
        self.txt_notes.setVisible(False)
        self.btn_upgrade.setVisible(False)
        self.btn_copy_link.setVisible(False)
        self.btn_skip.setVisible(False)
        self.btn_recheck.setEnabled(False)

        self._check_thread = UpdateCheckThread(ignore_skipped=True, parent=self)
        self._check_thread.check_finished.connect(self._on_check_finished)
        self._check_thread.start()

    def _on_check_finished(self, result: UpdateCheckResult):
        self.btn_recheck.setEnabled(True)
        self._apply_check_result(result)

    def _apply_check_result(self, result: UpdateCheckResult):
        self._current_result = result

        if result.error:
            self._set_status(
                f'检查更新失败：{result.error}\n\n可点击“打开发布页”在浏览器中手动查看最新安装包。',
                'error',
            )
            self.lbl_notes_title.setVisible(False)
            self.txt_notes.setVisible(False)
            self.btn_upgrade.setVisible(False)
            self.btn_copy_link.setVisible(False)
            self.btn_skip.setVisible(False)
            self.btn_recheck.setVisible(True)
            return

        manifest = result.manifest
        if not result.has_update or manifest is None:
            latest_ver = manifest.version if manifest else result.current_version
            self._set_status(
                f'当前已是最新版本（v{result.current_version}，线上最新 v{latest_ver}）。',
                'success',
            )
            self.lbl_notes_title.setVisible(False)
            self.txt_notes.setVisible(False)
            self.btn_upgrade.setVisible(False)
            self.btn_copy_link.setVisible(False)
            self.btn_skip.setVisible(False)
            self.btn_recheck.setVisible(True)
            return

        size_text = _format_size(manifest.asset.size)
        date_text = manifest.pub_date[:10] if manifest.pub_date else ''
        meta = f'安装包：{manifest.asset.filename}（{size_text}）'
        if date_text:
            meta += f'  ·  发布日期：{date_text}'

        installed = is_installed_mode()
        mode_hint = (
            '点击“立即升级”将自动下载、校验 SHA-256 并静默覆盖安装后重启（用户配置与进度不会丢失）。'
            if installed
            else '当前非安装版环境，点击“下载新版安装包”将下载并校验后在文件夹中定位安装包。'
        )
        self._set_status(
            f'发现新版本：v{result.current_version}  →  v{manifest.version}\n{meta}\n{mode_hint}',
            'update',
        )

        self.lbl_notes_title.setVisible(True)
        self.txt_notes.setPlainText(manifest.notes or '本次更新包含功能优化与问题修复。')
        self.txt_notes.setVisible(True)

        self.btn_copy_link.setVisible(True)
        self.btn_skip.setVisible(not manifest.mandatory)
        self.btn_recheck.setVisible(False)
        self.btn_upgrade.setText('立即升级' if installed else '下载新版安装包')
        self.btn_upgrade.setVisible(True)
        self.btn_upgrade.setEnabled(True)

    def _on_open_release_page(self):
        url = DEFAULT_RELEASE_PAGE
        if self._current_result and self._current_result.manifest:
            url = self._current_result.manifest.release_page
        open_url_safely(url)

    def _on_copy_link(self):
        if not self._current_result or not self._current_result.manifest:
            return
        url = self._current_result.manifest.asset.url
        QApplication.clipboard().setText(url)
        QMessageBox.information(self, '已复制', f'已复制安装包下载链接到剪贴板：\n{url}')

    def _on_skip_version(self):
        if not self._current_result or not self._current_result.manifest:
            return
        ver = self._current_result.manifest.version
        set_skipped_version(ver)
        QMessageBox.information(
            self,
            '已跳过版本',
            f'启动自动检查将不再提醒 v{ver}。\n之后仍可随时点击工具栏“检查更新”手动升级。',
        )
        self.close()

    def _on_start_download(self):
        if not self._current_result or not self._current_result.manifest:
            return
        if self._download_thread and self._download_thread.isRunning():
            return

        manifest = self._current_result.manifest
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.lbl_progress.setText('正在连接下载源...')
        self.lbl_progress.setVisible(True)

        self.btn_upgrade.setEnabled(False)
        self.btn_skip.setEnabled(False)
        self.btn_recheck.setEnabled(False)
        self.btn_close.setEnabled(False)
        self.btn_cancel_download.setVisible(True)
        self.btn_cancel_download.setEnabled(True)

        self._download_thread = UpdateDownloadThread(manifest, parent=self)
        self._download_thread.progress_changed.connect(self._on_download_progress)
        self._download_thread.download_finished.connect(self._on_download_finished)
        self._download_thread.start()

    def _on_cancel_download(self):
        if self._download_thread and self._download_thread.isRunning():
            self._download_thread.request_cancel()
            self.btn_cancel_download.setEnabled(False)
            self.lbl_progress.setText('正在取消下载...')

    def _on_download_progress(self, downloaded: int, total: int):
        if total > 0:
            pct = min(100, int(downloaded * 100 / total))
            self.progress_bar.setValue(pct)
            self.lbl_progress.setText(
                f'已下载 {_format_size(downloaded)} / {_format_size(total)}（{pct}%）'
            )
        else:
            self.lbl_progress.setText(f'已下载 {_format_size(downloaded)}...')

    def _on_download_finished(
        self,
        result: Optional[DownloadResult],
        error: str,
        cancelled: bool,
    ):
        self.btn_cancel_download.setVisible(False)
        self.btn_close.setEnabled(True)
        self.btn_skip.setEnabled(True)
        self.btn_recheck.setEnabled(True)

        if cancelled:
            self.progress_bar.setVisible(False)
            self.lbl_progress.setVisible(False)
            self.btn_upgrade.setEnabled(True)
            self._set_status('已取消下载。您可以随时重新点击“立即升级”或复制链接手动下载。', 'info')
            return

        if error or result is None:
            self.progress_bar.setVisible(False)
            self.lbl_progress.setVisible(False)
            self.btn_upgrade.setEnabled(True)
            self._set_status(
                f'安装包下载失败：{error}\n\n建议点击“复制下载链接”使用浏览器或下载工具手动下载安装。',
                'error',
            )
            return

        self.progress_bar.setValue(100)
        cache_note = '（复用本地已校验安装包）' if result.reused_cache else ''
        self.lbl_progress.setText(f'下载并校验 SHA-256 通过{cache_note}：{result.file_path.name}')

        if not is_installed_mode():
            reveal_in_explorer(result.file_path)
            QMessageBox.information(
                self,
                '下载完成',
                f'新版安装包已下载并校验通过：\n{result.file_path}\n\n'
                '已在资源管理器中为您选中该文件，双击即可安装。',
            )
            self.btn_upgrade.setEnabled(True)
            return

        # 安装版：先检查未保存工作，再启动静默覆盖安装并退出当前进程
        if self._prepare_for_exit is not None and not self._prepare_for_exit():
            self.btn_upgrade.setEnabled(True)
            self._set_status(
                '已取消退出。安装包已保存在本地临时目录，稍后保存完进度再点“立即升级”将直接复用，无需重新下载。',
                'info',
            )
            return

        try:
            launch_installer(result.file_path, silent=True, autostart=True)
        except UpdaterError as e:
            self.btn_upgrade.setEnabled(True)
            self._set_status(
                f'启动安装程序失败：{e}\n\n已为您打开安装包所在目录，请双击手动安装。',
                'error',
            )
            reveal_in_explorer(result.file_path)
            return

        self.accept()
        QApplication.quit()

    def closeEvent(self, event):
        if self._download_thread and self._download_thread.isRunning():
            reply = QMessageBox.question(
                self,
                '正在下载更新',
                '安装包正在下载中，确定要取消并关闭吗？',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                event.ignore()
                return
            self._download_thread.request_cancel()
            self._download_thread.wait(2000)
        event.accept()
