# -*- coding: utf-8 -*-
"""
在线更新核心模块（零外部依赖，仅使用 Python 标准库）

更新架构：
- 更新清单（~1 KB 静态 JSON）托管于自有服务器：
  https://johnhowe.online/updates/fayundan-generator/latest.json
- 安装包托管于 GitHub Releases（服务器零安装包带宽压力；如清单提供 fallback_url，
  仅在主源下载失败时自动回退）。
- 下载后严格校验文件大小与 SHA-256，校验通过才允许启动安装器。
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import logging
import os
import re
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional, Tuple

from utils.helpers import (
    APP_DIR_NAME,
    INSTALLED_FLAG_NAME,
    PORTABLE_FLAG_NAME,
    get_writable_app_dir,
    is_frozen,
)
from version import APP_VERSION

APP_ID = 'fayundan-generator'
SCHEMA_VERSION = 1
DEFAULT_MANIFEST_URL = 'https://johnhowe.online/updates/fayundan-generator/latest.json'
DEFAULT_RELEASE_PAGE = 'https://github.com/johnhowe197/fayundan-generator/releases'
UPDATE_URL_ENV_VAR = 'FAYUNDAN_UPDATE_URL'
STATE_FILE_NAME = 'update_state.json'

MAX_MANIFEST_BYTES = 256 * 1024
DOWNLOAD_CHUNK_SIZE = 64 * 1024

_SEMVER_RE = re.compile(
    r'^v?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)'
    r'(?:-(?P<pre>[0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$'
)
_SHA256_RE = re.compile(r'^[0-9a-fA-F]{64}$')


class UpdaterError(Exception):
    """更新流程通用异常"""


class DownloadCancelledError(UpdaterError):
    """用户主动取消下载"""


@dataclass(frozen=True)
class AssetInfo:
    """安装包资产描述"""
    kind: str
    filename: str
    url: str
    sha256: str
    size: int
    fallback_url: Optional[str] = None


@dataclass(frozen=True)
class UpdateManifest:
    """Schema v1 更新清单"""
    schema_version: int
    app: str
    version: str
    channel: str
    min_supported_version: str
    mandatory: bool
    pub_date: str
    notes: str
    release_page: str
    asset: AssetInfo


@dataclass
class UpdateState:
    """持久化在用户数据目录中的更新偏好与状态"""
    auto_check: bool = True
    skipped_version: str = ''
    last_checked_at: str = ''


@dataclass(frozen=True)
class UpdateCheckResult:
    """检查更新结果"""
    current_version: str
    has_update: bool
    skipped: bool
    manifest: Optional[UpdateManifest]
    manifest_url: str
    error: str = ''


@dataclass(frozen=True)
class DownloadResult:
    """安装包下载与校验结果"""
    file_path: Path
    source_url: str
    sha256: str
    size: int
    reused_cache: bool = False


def parse_semver(version: str) -> Tuple[int, int, int, str]:
    """解析 SemVer 字符串，返回 (major, minor, patch, prerelease)"""
    if not isinstance(version, str):
        raise UpdaterError(f'无效版本号：{version!r}')
    m = _SEMVER_RE.match(version.strip())
    if not m:
        raise UpdaterError(f'版本号不符合 SemVer 规范：{version!r}')
    return (
        int(m.group('major')),
        int(m.group('minor')),
        int(m.group('patch')),
        m.group('pre') or '',
    )


def _prerelease_key(pre: str):
    parts = []
    for token in pre.split('.'):
        if token.isdigit():
            parts.append((0, int(token), ''))
        else:
            parts.append((1, 0, token))
    return tuple(parts)


def compare_versions(v1: str, v2: str) -> int:
    """比较两个 SemVer 版本号：v1 < v2 返回 -1，相等返回 0，v1 > v2 返回 1"""
    a_maj, a_min, a_pat, a_pre = parse_semver(v1)
    b_maj, b_min, b_pat, b_pre = parse_semver(v2)

    a_core = (a_maj, a_min, a_pat)
    b_core = (b_maj, b_min, b_pat)
    if a_core != b_core:
        return -1 if a_core < b_core else 1

    if a_pre == b_pre:
        return 0
    if not a_pre:
        return 1
    if not b_pre:
        return -1

    ka, kb = _prerelease_key(a_pre), _prerelease_key(b_pre)
    if ka == kb:
        return 0
    return -1 if ka < kb else 1


def _is_local_http_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost')


def _validate_url(url: str, field_name: str, allow_local_http: bool = False) -> str:
    if not isinstance(url, str) or not url.strip():
        raise UpdaterError(f'更新清单缺少有效 {field_name}')
    cleaned = url.strip()
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme == 'https' and parsed.netloc:
        return cleaned
    if allow_local_http and _is_local_http_url(cleaned):
        return cleaned
    raise UpdaterError(f'{field_name} 必须为 https 链接：{cleaned}')


def _validate_filename(filename: str) -> str:
    if not isinstance(filename, str) or not filename.strip():
        raise UpdaterError('更新清单缺少有效文件名')
    name = filename.strip()
    if '/' in name or '\\' in name or '..' in name or Path(name).name != name:
        raise UpdaterError(f'更新清单文件名非法：{name!r}')
    return name


def get_manifest_url(override_url: Optional[str] = None) -> str:
    """获取更新清单地址（显式参数 > 环境变量 > 默认线上地址）"""
    if override_url and override_url.strip():
        return override_url.strip()
    env_url = os.environ.get(UPDATE_URL_ENV_VAR, '').strip()
    if env_url:
        return env_url
    return DEFAULT_MANIFEST_URL


def get_state_file(state_path: Optional[Path] = None) -> Path:
    if state_path is not None:
        return Path(state_path)
    return get_writable_app_dir() / STATE_FILE_NAME


def load_update_state(state_path: Optional[Path] = None) -> UpdateState:
    path = get_state_file(state_path)
    if not path.exists():
        return UpdateState()
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(raw, dict):
            return UpdateState()
        return UpdateState(
            auto_check=bool(raw.get('auto_check', True)),
            skipped_version=str(raw.get('skipped_version', '') or '').strip(),
            last_checked_at=str(raw.get('last_checked_at', '') or '').strip(),
        )
    except Exception as e:
        logging.warning('读取更新状态文件失败，使用默认设置：%s', e)
        return UpdateState()


def save_update_state(state: UpdateState, state_path: Optional[Path] = None) -> None:
    path = get_state_file(state_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            'auto_check': bool(state.auto_check),
            'skipped_version': state.skipped_version,
            'last_checked_at': state.last_checked_at,
        }
        tmp = path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, path)
    except OSError as e:
        logging.warning('保存更新状态文件失败：%s', e)


def set_auto_check(enabled: bool, state_path: Optional[Path] = None) -> UpdateState:
    state = load_update_state(state_path)
    state.auto_check = bool(enabled)
    save_update_state(state, state_path)
    return state


def set_skipped_version(version: str, state_path: Optional[Path] = None) -> UpdateState:
    state = load_update_state(state_path)
    state.skipped_version = (version or '').strip()
    save_update_state(state, state_path)
    return state


def validate_manifest(data: dict, allow_local_http: bool = False) -> UpdateManifest:
    """校验并解析 Schema v1 更新清单"""
    if not isinstance(data, dict):
        raise UpdaterError('更新清单格式错误：根节点必须是 JSON 对象')

    schema_ver = data.get('schema_version')
    if schema_ver != SCHEMA_VERSION:
        raise UpdaterError(f'不支持的更新清单版本：{schema_ver!r}')

    app = str(data.get('app') or '').strip()
    if app != APP_ID:
        raise UpdaterError(f'更新清单应用标识不匹配：期望 {APP_ID}，实际 {app!r}')

    version = str(data.get('version') or '').strip()
    parse_semver(version)

    min_ver = str(data.get('min_supported_version') or '0.0.0').strip()
    parse_semver(min_ver)

    assets = data.get('assets')
    if not isinstance(assets, dict) or not isinstance(assets.get('windows_x64'), dict):
        raise UpdaterError('更新清单缺少 assets.windows_x64 节点')

    win_asset = assets['windows_x64']
    kind = str(win_asset.get('kind') or '').strip()
    if kind not in ('inno_setup', 'portable_exe', 'portable_zip'):
        raise UpdaterError(f'不支持的安装包类型：{kind!r}')

    filename = _validate_filename(win_asset.get('filename', ''))
    url = _validate_url(win_asset.get('url', ''), 'assets.windows_x64.url', allow_local_http)

    raw_fallback = win_asset.get('fallback_url')
    fallback_url = None
    if raw_fallback:
        fallback_url = _validate_url(
            str(raw_fallback), 'assets.windows_x64.fallback_url', allow_local_http
        )

    sha256 = str(win_asset.get('sha256') or '').strip().lower()
    if not _SHA256_RE.match(sha256):
        raise UpdaterError('更新清单缺少有效的 64 位 SHA-256 校验值')

    size = win_asset.get('size')
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise UpdaterError(f'更新清单文件大小无效：{size!r}')

    raw_release_page = str(data.get('release_page') or DEFAULT_RELEASE_PAGE).strip()
    release_page = _validate_url(raw_release_page, 'release_page', allow_local_http)

    return UpdateManifest(
        schema_version=SCHEMA_VERSION,
        app=app,
        version=version,
        channel=str(data.get('channel') or 'stable').strip(),
        min_supported_version=min_ver,
        mandatory=bool(data.get('mandatory', False)),
        pub_date=str(data.get('pub_date') or '').strip(),
        notes=str(data.get('notes') or '').strip(),
        release_page=release_page,
        asset=AssetInfo(
            kind=kind,
            filename=filename,
            url=url,
            fallback_url=fallback_url,
            sha256=sha256,
            size=size,
        ),
    )


def _build_ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context()


def _make_request(url: str) -> urllib.request.Request:
    return urllib.request.Request(
        url,
        headers={
            'User-Agent': f'{APP_ID}/{APP_VERSION} (Windows)',
            'Accept': 'application/json, application/octet-stream, */*',
            'Cache-Control': 'no-cache',
        },
    )


def fetch_manifest(
    manifest_url: Optional[str] = None,
    timeout: float = 10.0,
) -> UpdateManifest:
    """拉取并校验远端 latest.json"""
    url = get_manifest_url(manifest_url)
    allow_local = _is_local_http_url(url)
    _validate_url(url, 'manifest_url', allow_local_http=allow_local)

    req = _make_request(url)
    ctx = _build_ssl_context() if url.startswith('https://') else None
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            status = getattr(resp, 'status', 200)
            if status != 200:
                raise UpdaterError(f'更新服务器返回异常状态码：HTTP {status}')
            raw_bytes = resp.read(MAX_MANIFEST_BYTES + 1)
            if len(raw_bytes) > MAX_MANIFEST_BYTES:
                raise UpdaterError('更新清单体积超出安全上限')
    except UpdaterError:
        raise
    except urllib.error.HTTPError as e:
        raise UpdaterError(f'请求更新清单失败：HTTP {e.code} {e.reason}') from e
    except urllib.error.URLError as e:
        raise UpdaterError(f'无法连接更新服务器：{e.reason}') from e
    except Exception as e:
        raise UpdaterError(f'拉取更新清单失败：{e}') from e

    try:
        data = json.loads(raw_bytes.decode('utf-8-sig'))
    except Exception as e:
        raise UpdaterError(f'解析更新清单 JSON 失败：{e}') from e

    return validate_manifest(data, allow_local_http=allow_local)


def check_for_update(
    current_version: str = APP_VERSION,
    manifest_url: Optional[str] = None,
    ignore_skipped: bool = False,
    state_path: Optional[Path] = None,
    timeout: float = 10.0,
) -> UpdateCheckResult:
    """检查是否有可用新版本"""
    url = get_manifest_url(manifest_url)
    state = load_update_state(state_path)

    try:
        manifest = fetch_manifest(url, timeout=timeout)
    except UpdaterError as e:
        return UpdateCheckResult(
            current_version=current_version,
            has_update=False,
            skipped=False,
            manifest=None,
            manifest_url=url,
            error=str(e),
        )

    state.last_checked_at = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    save_update_state(state, state_path)

    has_update = compare_versions(current_version, manifest.version) < 0
    is_skipped = (
        has_update
        and not ignore_skipped
        and not manifest.mandatory
        and bool(state.skipped_version)
        and compare_versions(state.skipped_version, manifest.version) == 0
    )

    return UpdateCheckResult(
        current_version=current_version,
        has_update=has_update,
        skipped=is_skipped,
        manifest=manifest,
        manifest_url=url,
        error='',
    )


def compute_file_sha256(path: Path) -> str:
    """计算文件 SHA-256（小写十六进制）"""
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            chunk = f.read(DOWNLOAD_CHUNK_SIZE)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def get_update_download_dir(dest_dir: Optional[Path] = None) -> Path:
    if dest_dir is not None:
        target = Path(dest_dir)
    else:
        target = Path(tempfile.gettempdir()) / APP_DIR_NAME / 'updates'
    target.mkdir(parents=True, exist_ok=True)
    return target


def download_update(
    manifest: UpdateManifest,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    dest_dir: Optional[Path] = None,
    timeout: float = 30.0,
) -> DownloadResult:
    """流式下载安装包并严格校验文件大小与 SHA-256

    若缓存目录中已有同名文件且大小和 SHA-256 完全匹配，则直接复用。
    """
    asset = manifest.asset
    target_dir = get_update_download_dir(dest_dir)
    final_path = target_dir / asset.filename

    # 命中本地已校验缓存时直接复用，避免重复下载大文件
    if final_path.is_file():
        try:
            if final_path.stat().st_size == asset.size:
                existing_sha = compute_file_sha256(final_path)
                if existing_sha == asset.sha256:
                    if progress_cb:
                        progress_cb(asset.size, asset.size, asset.url)
                    return DownloadResult(
                        file_path=final_path,
                        source_url=asset.url,
                        sha256=existing_sha,
                        size=asset.size,
                        reused_cache=True,
                    )
        except OSError:
            pass

    urls = [asset.url]
    if asset.fallback_url and asset.fallback_url != asset.url:
        urls.append(asset.fallback_url)

    errors = []
    for source_url in urls:
        part_path = target_dir / f'{asset.filename}.part'
        try:
            if part_path.exists():
                part_path.unlink()
        except OSError:
            pass

        try:
            req = _make_request(source_url)
            ctx = _build_ssl_context() if source_url.startswith('https://') else None
            hasher = hashlib.sha256()
            downloaded = 0

            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                status = getattr(resp, 'status', 200)
                if status != 200:
                    raise UpdaterError(f'下载失败：HTTP {status}')
                header_len = resp.headers.get('Content-Length')
                total = int(header_len) if (header_len and header_len.isdigit()) else asset.size

                with open(part_path, 'wb') as out:
                    while True:
                        if cancel_check and cancel_check():
                            raise DownloadCancelledError('已取消下载')
                        chunk = resp.read(DOWNLOAD_CHUNK_SIZE)
                        if not chunk:
                            break
                        out.write(chunk)
                        hasher.update(chunk)
                        downloaded += len(chunk)
                        if progress_cb:
                            progress_cb(downloaded, total or asset.size, source_url)

            if downloaded != asset.size:
                raise UpdaterError(
                    f'安装包大小校验失败：期望 {asset.size} 字节，实际 {downloaded} 字节'
                )

            actual_sha = hasher.hexdigest().lower()
            if actual_sha != asset.sha256:
                raise UpdaterError(
                    f'安装包 SHA-256 校验失败：期望 {asset.sha256[:12]}...，实际 {actual_sha[:12]}...'
                )

            os.replace(part_path, final_path)
            return DownloadResult(
                file_path=final_path,
                source_url=source_url,
                sha256=actual_sha,
                size=downloaded,
                reused_cache=False,
            )
        except DownloadCancelledError:
            try:
                if part_path.exists():
                    part_path.unlink()
            except OSError:
                pass
            raise
        except Exception as e:
            try:
                if part_path.exists():
                    part_path.unlink()
            except OSError:
                pass
            errors.append(f'{source_url} -> {e}')
            logging.warning('更新包下载源失败：%s (%s)', source_url, e)

    raise UpdaterError('所有下载源均失败：\n' + '\n'.join(errors))


def is_installed_mode(exe_dir: Optional[Path] = None) -> bool:
    """判断当前是否运行在 Inno Setup 安装版环境中（排除 portable.flag 与开发环境）"""
    if exe_dir is None:
        if not is_frozen():
            return False
        exe_dir = Path(sys.executable).parent
    try:
        if (exe_dir / PORTABLE_FLAG_NAME).exists():
            return False
        return (
            (exe_dir / INSTALLED_FLAG_NAME).exists()
            or (exe_dir / 'unins000.exe').exists()
        )
    except OSError:
        return False


def build_installer_args(silent: bool = True, autostart: bool = True) -> str:
    """构造 Inno Setup 安装参数"""
    parts = []
    if silent:
        parts.append('/SILENT')
    parts.append('/CLOSEAPPLICATIONS')
    if autostart:
        parts.append('/AUTOSTART=1')
    return ' '.join(parts)


def launch_installer(
    installer_path: Path,
    silent: bool = True,
    autostart: bool = True,
) -> None:
    """启动已校验的 Inno Setup 安装包"""
    path = Path(installer_path)
    if not path.is_file():
        raise UpdaterError(f'安装包不存在：{path}')

    params = build_installer_args(silent=silent, autostart=autostart)
    if sys.platform == 'win32':
        # 使用 ShellExecuteW("open", ...)：安装包内嵌清单会按原安装模式决定是否弹 UAC，
        # 既兼容管理员系统级安装，也兼容普通用户按用户安装。
        ret = ctypes.windll.shell32.ShellExecuteW(
            None,
            'open',
            str(path),
            params,
            str(path.parent),
            1,  # SW_SHOWNORMAL
        )
        if ret <= 32:
            raise UpdaterError(f'无法启动安装程序（Windows 错误码 {ret}）')
    else:
        subprocess.Popen([str(path)] + params.split(), cwd=str(path.parent))


def reveal_in_explorer(file_path: Path) -> None:
    """在文件资源管理器中选中指定文件（用于便携版/开发环境兜底）"""
    path = Path(file_path)
    if sys.platform == 'win32':
        subprocess.Popen(['explorer', '/select,', str(path)])
    else:
        webbrowser.open(path.parent.as_uri())


def open_url_safely(url: str) -> bool:
    """仅允许打开 https:// 外部链接"""
    try:
        cleaned = _validate_url(url, 'url', allow_local_http=False)
    except UpdaterError:
        return False
    return bool(webbrowser.open(cleaned))
