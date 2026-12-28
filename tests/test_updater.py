# -*- coding: utf-8 -*-
"""
在线更新模块（core/updater.py & ui/update_dialog.py）回归测试

用法（无显示环境）：
    QT_QPA_PLATFORM=offscreen python -X utf8 tests/test_updater.py
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import hashlib
import http.server
import json
import socketserver
import sys
import tempfile
import threading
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


from core import updater

# ==================== 1. SemVer 比较 ====================
print("== 1. SemVer 解析与比较 ==")

check('1.1 基本版本升级比较', updater.compare_versions('2.8.3', '2.8.4') == -1)
check('1.2 次版本升级比较', updater.compare_versions('2.8.3', '2.9.0') == -1)
check('1.3 相等版本（带 v 前缀）', updater.compare_versions('v2.8.3', '2.8.3') == 0)
check('1.4 预发布低于正式版', updater.compare_versions('2.8.4-rc.1', '2.8.4') == -1)
check('1.5 当前高于远端', updater.compare_versions('2.9.0', '2.8.3') == 1)

try:
    updater.parse_semver('not-a-version')
    bad_ver_rejected = False
except updater.UpdaterError:
    bad_ver_rejected = True
check('1.6 非法版本号被拒绝', bad_ver_rejected)


# ==================== 2. 清单校验 ====================
print()
print("== 2. Schema v1 清单校验 ==")

GOOD_SHA = 'a' * 64


def make_manifest_dict(**overrides):
    base = {
        'schema_version': 1,
        'app': 'fayundan-generator',
        'version': '2.8.4',
        'channel': 'stable',
        'min_supported_version': '2.8.0',
        'mandatory': False,
        'pub_date': '2026-12-28T09:00:00Z',
        'notes': '新增在线更新功能',
        'release_page': 'https://github.com/johnhowe197/fayundan-generator/releases/tag/v2.8.4',
        'assets': {
            'windows_x64': {
                'kind': 'inno_setup',
                'filename': 'ShippingOrderGenerator-2.8.4-setup.exe',
                'url': 'https://github.com/johnhowe197/fayundan-generator/releases/download/v2.8.4/ShippingOrderGenerator-2.8.4-setup.exe',
                'sha256': GOOD_SHA,
                'size': 1024,
            }
        },
    }
    base.update(overrides)
    return base


m = updater.validate_manifest(make_manifest_dict())
check('2.1 合法清单解析成功', m.version == '2.8.4' and m.asset.kind == 'inno_setup')

for label, mutator in [
    ('2.2 错误 schema_version 拒绝', lambda d: d.update(schema_version=2)),
    ('2.3 错误 app 标识拒绝', lambda d: d.update(app='mech-toolbox')),
    ('2.4 非 https 下载链接拒绝', lambda d: d['assets']['windows_x64'].update(url='http://example.com/a.exe')),
    ('2.5 路径穿越文件名拒绝', lambda d: d['assets']['windows_x64'].update(filename='..\\evil.exe')),
    ('2.6 非法 sha256 拒绝', lambda d: d['assets']['windows_x64'].update(sha256='1234')),
    ('2.7 size <= 0 拒绝', lambda d: d['assets']['windows_x64'].update(size=0)),
]:
    data = make_manifest_dict()
    mutator(data)
    try:
        updater.validate_manifest(data)
        ok = False
    except updater.UpdaterError:
        ok = True
    check(label, ok)


# ==================== 3. 状态持久化 ====================
print()
print("== 3. 更新偏好持久化 ==")

with tempfile.TemporaryDirectory() as td:
    st_path = Path(td) / 'update_state.json'
    s0 = updater.load_update_state(st_path)
    check('3.1 默认开启自动检查', s0.auto_check is True and s0.skipped_version == '')
    updater.set_auto_check(False, st_path)
    updater.set_skipped_version('2.8.4', st_path)
    s1 = updater.load_update_state(st_path)
    check('3.2 偏好与跳过版本持久生效', s1.auto_check is False and s1.skipped_version == '2.8.4')


# ==================== 4. 本地 HTTP 端到端下载与校验 ====================
print()
print("== 4. 本地 HTTP 端到端检查、下载、回退与校验 ==")

PAYLOAD = b'InnoSetupFakeBinary' * 4096  # ~76 KB
PAYLOAD_SHA = hashlib.sha256(PAYLOAD).hexdigest().lower()
PAYLOAD_SIZE = len(PAYLOAD)


class _QuietHandler(http.server.BaseHTTPRequestHandler):
    routes = {}

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        entry = self.routes.get(self.path)
        if entry is None:
            self.send_response(404)
            self.end_headers()
            return
        status, ctype, body = entry
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


with socketserver.TCPServer(('127.0.0.1', 0), _QuietHandler) as httpd:
    port = httpd.server_address[1]
    base_url = f'http://127.0.0.1:{port}'
    manifest_payload = make_manifest_dict(
        release_page=f'{base_url}/releases',
        assets={
            'windows_x64': {
                'kind': 'inno_setup',
                'filename': 'ShippingOrderGenerator-2.8.4-setup.exe',
                'url': f'{base_url}/missing-primary.exe',
                'fallback_url': f'{base_url}/setup.exe',
                'sha256': PAYLOAD_SHA,
                'size': PAYLOAD_SIZE,
            }
        },
    )
    _QuietHandler.routes = {
        '/latest.json': (200, 'application/json', json.dumps(manifest_payload).encode('utf-8')),
        '/setup.exe': (200, 'application/octet-stream', PAYLOAD),
        '/tampered.exe': (200, 'application/octet-stream', b'X' * PAYLOAD_SIZE),
    }

    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        with tempfile.TemporaryDirectory() as td:
            st_path = Path(td) / 'state.json'
            dl_dir = Path(td) / 'dl'

            res = updater.check_for_update(
                current_version='2.8.3',
                manifest_url=f'{base_url}/latest.json',
                ignore_skipped=False,
                state_path=st_path,
            )
            check('4.1 检测到新版本 2.8.4',
                  res.error == '' and res.has_update and not res.skipped and res.manifest.version == '2.8.4',
                  str(res))

            # 跳过该版本后，静默检查应标记 skipped=True
            updater.set_skipped_version('2.8.4', st_path)
            res_skip = updater.check_for_update(
                current_version='2.8.3',
                manifest_url=f'{base_url}/latest.json',
                ignore_skipped=False,
                state_path=st_path,
            )
            check('4.2 跳过版本后静默检查标记 skipped', res_skip.has_update and res_skip.skipped)

            res_manual = updater.check_for_update(
                current_version='2.8.3',
                manifest_url=f'{base_url}/latest.json',
                ignore_skipped=True,
                state_path=st_path,
            )
            check('4.3 手动检查忽略跳过标记', res_manual.has_update and not res_manual.skipped)

            # 主源 404 自动回退到 fallback_url
            ticks = []
            dl1 = updater.download_update(
                res.manifest,
                progress_cb=lambda d, tot, u: ticks.append((d, tot)),
                dest_dir=dl_dir,
            )
            check('4.4 主源失败自动回退备用源并校验 SHA-256 通过',
                  dl1.file_path.is_file()
                  and dl1.sha256 == PAYLOAD_SHA
                  and dl1.size == PAYLOAD_SIZE
                  and not dl1.reused_cache
                  and dl1.source_url.endswith('/setup.exe')
                  and len(ticks) > 0,
                  str(dl1))

            # 再次下载直接复用缓存
            dl2 = updater.download_update(res.manifest, dest_dir=dl_dir)
            check('4.5 重复下载直接命中已校验缓存', dl2.reused_cache and dl2.file_path == dl1.file_path)

            # 篡改文件校验失败且不残留 .part
            bad_manifest = updater.validate_manifest(
                make_manifest_dict(
                    release_page=f'{base_url}/releases',
                    assets={
                        'windows_x64': {
                            'kind': 'inno_setup',
                            'filename': 'bad-setup.exe',
                            'url': f'{base_url}/tampered.exe',
                            'sha256': PAYLOAD_SHA,
                            'size': PAYLOAD_SIZE,
                        }
                    },
                ),
                allow_local_http=True,
            )
            try:
                updater.download_update(bad_manifest, dest_dir=dl_dir)
                tamper_blocked = False
            except updater.UpdaterError:
                tamper_blocked = True
            check('4.6 SHA-256 篡改包被拦截且不残留临时文件',
                  tamper_blocked
                  and not (dl_dir / 'bad-setup.exe').exists()
                  and not (dl_dir / 'bad-setup.exe.part').exists())

            # 取消下载
            cancel_manifest = updater.validate_manifest(
                make_manifest_dict(
                    release_page=f'{base_url}/releases',
                    assets={
                        'windows_x64': {
                            'kind': 'inno_setup',
                            'filename': 'cancel-setup.exe',
                            'url': f'{base_url}/setup.exe',
                            'sha256': PAYLOAD_SHA,
                            'size': PAYLOAD_SIZE,
                        }
                    },
                ),
                allow_local_http=True,
            )
            try:
                updater.download_update(
                    cancel_manifest,
                    cancel_check=lambda: True,
                    dest_dir=dl_dir,
                )
                cancel_ok = False
            except updater.DownloadCancelledError:
                cancel_ok = True
            check('4.7 取消下载抛 DownloadCancelledError 并清理 .part',
                  cancel_ok and not (dl_dir / 'cancel-setup.exe.part').exists())
    finally:
        httpd.shutdown()


# ==================== 5. 安装态检测与参数构造 ====================
print()
print("== 5. 安装态检测与 Inno 参数构造 ==")

with tempfile.TemporaryDirectory() as td:
    d_inst = Path(td) / 'inst'
    d_inst.mkdir()
    (d_inst / 'installed.flag').write_text('1', encoding='utf-8')
    check('5.1 installed.flag 识别为安装版', updater.is_installed_mode(d_inst))

    d_port = Path(td) / 'port'
    d_port.mkdir()
    (d_port / 'installed.flag').write_text('1', encoding='utf-8')
    (d_port / 'portable.flag').write_text('1', encoding='utf-8')
    check('5.2 portable.flag 优先覆盖 installed.flag', not updater.is_installed_mode(d_port))

args = updater.build_installer_args(silent=True, autostart=True)
check('5.3 Inno 静默重启参数正确',
      '/SILENT' in args and '/CLOSEAPPLICATIONS' in args and '/AUTOSTART=1' in args,
      args)


# ==================== 6. UI 集成冒烟测试 ====================
print()
print("== 6. MainWindow 与 UpdateDialog 集成检查 ==")

from PyQt5.QtWidgets import QApplication
from ui.main_window import MainWindow
from ui.update_dialog import UpdateDialog

app = QApplication.instance() or QApplication([])
win = MainWindow()
check('6.1 MainWindow 含检查更新按钮', hasattr(win, 'btn_check_update'))
check('6.2 MainWindow 含 check_for_updates 方法', callable(getattr(win, 'check_for_updates', None)))
check('6.3 干净状态下 _prepare_for_update_exit 直接放行', win._prepare_for_update_exit() is True)

sample_result = updater.UpdateCheckResult(
    current_version='2.8.3',
    has_update=True,
    skipped=False,
    manifest=m,
    manifest_url=updater.DEFAULT_MANIFEST_URL,
)
dlg = UpdateDialog(win, initial_result=sample_result)
check('6.4 UpdateDialog 正确渲染新版本状态与说明',
      '2.8.4' in dlg.lbl_status.text() and '新增在线更新功能' in dlg.txt_notes.toPlainText())
dlg.close()
win.close()

print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(0 if failed == 0 else 1)
