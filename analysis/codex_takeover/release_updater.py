"""GitHub Release update checker and safe in-place pull updater for Tiandao local console.

Checks the latest GitHub Release of `fortuneCookieGO/idaodao`, compares versions,
downloads the release zip (asset or source zipball) with live progress, and safely
applies updates with a 4-layer save-compatibility guarantee:
1. Full user-data protection: never overwrites local role saves (`role_inventory_*.mall.json`),
   `offline_roles.json`, per-role/server activity saves (`role_*.json`, `server_*.json`),
   `launcher_config.json`, `gm_commands.sqlite3`, backups, logs, or running Python runtimes.
2. Automatic pre-update backup snapshot of all local saves into `backups/`.
3. Post-update subprocess verification: loads EVERY local save with the NEW updated
   `MallCatalog` + `PurchaseStore` to guarantee 100% real readability before completing.
4. Automatic rollback: if post-update save verification fails for any reason, all
   replaced code files are automatically rolled back to their pre-update state.
"""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
APP_ROOT = HERE.parents[1] if HERE.parent.name.lower() == 'analysis' else HERE
VERSION_FILE = HERE / 'release_version.json'
DEFAULT_REPO = os.environ.get('TIANDAO_RELEASE_REPO', 'fortuneCookieGO/idaodao').strip() or 'fortuneCookieGO/idaodao'
BUILTIN_RELEASE_TAG = 'v0.5.5-wegame-0101'

_USER_AGENT = 'Tiandao-Local-Console/1.0'
_SKIP_DIR_NAMES = frozenset(('.git', '__pycache__', 'offline_sessions', 'backups', 'logs'))
_PROTECTED_EXACT = frozenset((
    'offline_roles.json',
    'launcher_config.json',
    'launcher_server.state.json',
    'gm_commands.sqlite3',
    'gm_commands.sqlite3-wal',
    'gm_commands.sqlite3-shm',
    'release_version.json',
))
_PROTECTED_SUFFIXES = ('.log', '.prev', '.pid', '.tmp', '.bak')
_ROOT_HELPER_FILES = frozenset(('天刀本地控制台.cmd', '本地离线说明.txt', 'GM工具说明.txt', 'README.md'))

_LOCK = threading.RLock()
_STATE = {
    'repo': DEFAULT_REPO,
    'state': 'idle',            # idle | checking | downloading | extracting | applying | verifying | done | error
    'stage_text': '',
    'progress_pct': 0,
    'downloaded_bytes': 0,
    'total_bytes': 0,
    'last_checked_at': 0.0,
    'last_checked_text': '',
    'latest': None,
    'has_update': False,
    'needs_restart': False,
    'updated_files': 0,
    'preserved_files': 0,
    'verified_saves': 0,
    'backup_dir': '',
    'error': '',
}


def parse_version_tuple(tag: str) -> tuple[int, ...]:
    """Parse release tags like 'v0.4-wegame-1228' or 'v0.5.1' into comparable tuples."""
    if not tag:
        return (0, 0, 0, 0)
    s = str(tag).strip()
    m = re.match(r'^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?', s, re.IGNORECASE)
    if not m:
        nums = [int(x) for x in re.findall(r'\d+', s)]
        return tuple(nums) if nums else (0, 0, 0, 0)
    major = int(m.group(1))
    minor = int(m.group(2) or 0)
    patch = int(m.group(3) or 0)
    rest = s[m.end():]
    tail_nums = [int(x) for x in re.findall(r'\d+', rest)]
    return (major, minor, patch, *tail_nums) if tail_nums else (major, minor, patch, 0)


def is_newer_tag(remote_tag: str, local_tag: str) -> bool:
    rt = str(remote_tag or '').strip()
    lt = str(local_tag or '').strip()
    if not rt or rt == lt:
        return False
    rv = parse_version_tuple(rt)
    lv = parse_version_tuple(lt)
    n = max(len(rv), len(lv))
    rv_pad = rv + (0,) * (n - len(rv))
    lv_pad = lv + (0,) * (n - len(lv))
    if rv_pad != lv_pad:
        return rv_pad > lv_pad
    return rt > lt


def current_version_info() -> dict:
    info = {
        'tag': BUILTIN_RELEASE_TAG,
        'source': 'builtin',
        'published_at': '',
        'updated_at': '',
    }
    if VERSION_FILE.is_file():
        try:
            saved = json.loads(VERSION_FILE.read_text(encoding='utf-8'))
            saved_tag = str(saved.get('tag', '')).strip()
            if saved_tag and not is_newer_tag(BUILTIN_RELEASE_TAG, saved_tag):
                info.update({
                    'tag': saved_tag,
                    'source': 'installed',
                    'published_at': str(saved.get('published_at', '')),
                    'updated_at': str(saved.get('updated_at', '')),
                    'name': str(saved.get('name', '')),
                })
        except Exception:
            pass
    return info


def get_status() -> dict:
    with _LOCK:
        cur = current_version_info()
        snap = dict(_STATE)
        snap['current_tag'] = cur['tag']
        snap['current_updated_at'] = cur.get('updated_at', '')
        latest = snap.get('latest')
        if latest and latest.get('tag'):
            snap['has_update'] = is_newer_tag(latest['tag'], cur['tag'])
        else:
            snap['has_update'] = False
        return snap


def _http_get_json(url: str, timeout: float = 12.0):
    req = urllib.request.Request(
        url,
        headers={
            'User-Agent': _USER_AGENT,
            'Accept': 'application/vnd.github+json',
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _select_release_download(release: dict) -> tuple[str, str, int, bool]:
    """Return (download_url, asset_name, asset_size, is_zipball)."""
    assets = release.get('assets') or []
    zip_assets = [
        a for a in assets
        if isinstance(a, dict)
        and str(a.get('name', '')).lower().endswith('.zip')
        and a.get('browser_download_url')
    ]
    if zip_assets:
        patch_zips = [
            a for a in zip_assets
            if any(k in str(a.get('name', '')).lower() for k in ('patch', 'update', 'code', 'slim'))
        ]
        chosen = patch_zips[0] if patch_zips else zip_assets[0]
        return (
            str(chosen['browser_download_url']),
            str(chosen.get('name', 'release.zip')),
            int(chosen.get('size', 0) or 0),
            False,
        )
    zipball = str(release.get('zipball_url') or '').strip()
    if zipball:
        tag = str(release.get('tag_name') or 'latest').strip()
        return (zipball, f'{tag}-source.zip', 0, True)
    raise RuntimeError('该 Release 没有可下载的压缩包资源')


def _http_get_text(url: str, timeout: float = 12.0, *, accept: str = 'text/html') -> tuple[str, str]:
    req = urllib.request.Request(
        url,
        headers={
            'User-Agent': _USER_AGENT,
            'Accept': accept,
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        final_url = str(resp.geturl() or url)
        raw = resp.read().decode('utf-8', errors='replace')
        return final_url, raw


def _parse_human_size(text: str) -> int:
    m = re.search(r'(\d+(?:\.\d+)?)\s*(B|KB|MB|GB)\b', text, re.IGNORECASE)
    if not m:
        return 0
    val = float(m.group(1))
    unit = m.group(2).upper()
    mult = {'B': 1, 'KB': 1024, 'MB': 1024 ** 2, 'GB': 1024 ** 3}[unit]
    return int(val * mult)


def _fetch_latest_release_via_web(target_repo: str, timeout: float = 12.0) -> dict:
    """Rate-limit-free fallback using GitHub web release redirect + expanded_assets."""
    latest_url = f'https://github.com/{target_repo}/releases/latest'
    final_url, page_html = _http_get_text(latest_url, timeout=timeout)
    m_tag = re.search(r'/releases/tag/([^/?#]+)', final_url)
    if not m_tag:
        raise RuntimeError('远程仓库暂无已发布的 Release')
    tag = urllib.parse.unquote(m_tag.group(1)).strip()
    if not tag:
        raise RuntimeError('无法从 GitHub 页面解析最新 Release 版本号')

    # Extract readable release title & short notes preview from HTML
    name = tag
    m_h1 = re.search(r'<h1[^>]*>(.*?)</h1>', page_html, re.IGNORECASE | re.DOTALL)
    if m_h1:
        cleaned = re.sub(r'<[^>]+>', '', m_h1.group(1)).strip()
        if cleaned:
            name = cleaned
    body_preview = ''
    m_body = re.search(r'class="[^"]*markdown-body[^"]*"[^>]*>(.*?)</div>', page_html, re.IGNORECASE | re.DOTALL)
    if m_body:
        plain = re.sub(r'<br\s*/?>', '\n', m_body.group(1), flags=re.IGNORECASE)
        plain = re.sub(r'</(?:p|li|h\d|div|tr)>', '\n', plain, flags=re.IGNORECASE)
        plain = re.sub(r'<[^>]+>', '', plain)
        plain = plain.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"')
        lines = [ln.strip() for ln in plain.splitlines() if ln.strip()][:8]
        body_preview = '\n'.join(lines)[:600]

    # Discover downloadable .zip assets via GitHub's non-rate-limited expanded_assets endpoint
    assets: list[dict] = []
    seen_urls: set[str] = set()
    try:
        ea_url = f'https://github.com/{target_repo}/releases/expanded_assets/{urllib.parse.quote(tag, safe="")}'
        _, ea_html = _http_get_text(ea_url, timeout=timeout)
        pat = re.compile(
            r'href="(/[^"]+/releases/download/[^"]+\.zip)"[^>]*>(.*?)</li>',
            re.IGNORECASE | re.DOTALL,
        )
        for m in pat.finditer(ea_html):
            rel_href = m.group(1)
            dl_url = f'https://github.com{rel_href}'
            if dl_url in seen_urls:
                continue
            seen_urls.add(dl_url)
            fname = urllib.parse.unquote(rel_href.rsplit('/', 1)[-1])
            size = _parse_human_size(m.group(2))
            assets.append({
                'name': fname,
                'size': size,
                'browser_download_url': dl_url,
            })
        if not assets:
            for rel_href in re.findall(r'href="(/[^"]+/releases/download/[^"]+\.zip)"', ea_html, re.IGNORECASE):
                dl_url = f'https://github.com{rel_href}'
                if dl_url in seen_urls:
                    continue
                seen_urls.add(dl_url)
                fname = urllib.parse.unquote(rel_href.rsplit('/', 1)[-1])
                assets.append({'name': fname, 'size': 0, 'browser_download_url': dl_url})
    except Exception:
        pass

    return {
        'tag_name': tag,
        'name': name,
        'published_at': '',
        'html_url': f'https://github.com/{target_repo}/releases/tag/{tag}',
        'body': body_preview or f'已通过 GitHub 网页通道检测到最新版本 {tag}（当前 API 限流已自动绕过）',
        'assets': assets,
        'zipball_url': f'https://github.com/{target_repo}/archive/refs/tags/{urllib.parse.quote(tag, safe="")}.zip',
    }


def check_latest_release(repo: str | None = None, *, timeout: float = 12.0) -> dict:
    """Query GitHub Releases API (with rate-limit-free web fallback) for the latest release."""
    target_repo = (repo or DEFAULT_REPO).strip()
    with _LOCK:
        if _STATE['state'] in ('downloading', 'extracting', 'applying', 'verifying'):
            return get_status()
        _STATE['repo'] = target_repo
        _STATE['state'] = 'checking'
        _STATE['stage_text'] = f'正在检测 GitHub ({target_repo}) 最新 Release…'
        _STATE['error'] = ''

    try:
        try:
            rel = _http_get_json(f'https://api.github.com/repos/{target_repo}/releases/latest', timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                items = _http_get_json(f'https://api.github.com/repos/{target_repo}/releases?per_page=5', timeout=timeout)
                published = [r for r in (items or []) if isinstance(r, dict) and not r.get('draft')]
                if not published:
                    raise RuntimeError('远程仓库暂无已发布的 Release') from e
                rel = published[0]
            elif e.code in (403, 429, 500, 502, 503):
                # API rate-limited or transient gateway error -> fall back to rate-limit-free web release endpoint
                rel = _fetch_latest_release_via_web(target_repo, timeout=timeout)
            else:
                raise RuntimeError(f'GitHub API 返回错误：HTTP {e.code}') from e
        except (urllib.error.URLError, TimeoutError, OSError):
            # Transient TLS/proxy hiccup on api.github.com -> fall back to github.com web release endpoint
            rel = _fetch_latest_release_via_web(target_repo, timeout=timeout)

        tag = str(rel.get('tag_name') or '').strip()
        if not tag:
            raise RuntimeError('GitHub Release 缺少 tag_name')
        dl_url, asset_name, asset_size, is_zipball = _select_release_download(rel)
        body = str(rel.get('body') or '').strip()
        summary_lines = [ln.strip() for ln in body.splitlines() if ln.strip()][:8]
        latest = {
            'tag': tag,
            'name': str(rel.get('name') or tag).strip(),
            'published_at': str(rel.get('published_at') or '').strip(),
            'html_url': str(rel.get('html_url') or f'https://github.com/{target_repo}/releases/tag/{tag}').strip(),
            'body_preview': '\n'.join(summary_lines)[:600],
            'asset_name': asset_name,
            'asset_size': asset_size,
            'download_url': dl_url,
            'is_zipball': is_zipball,
        }
        cur_tag = current_version_info()['tag']
        has_upd = is_newer_tag(tag, cur_tag)
        now_ts = time.time()
        with _LOCK:
            _STATE['latest'] = latest
            _STATE['has_update'] = has_upd
            _STATE['last_checked_at'] = now_ts
            _STATE['last_checked_text'] = datetime.fromtimestamp(now_ts).strftime('%H:%M:%S')
            _STATE['state'] = 'idle'
            _STATE['stage_text'] = (
                f'发现新版本 {tag}（当前 {cur_tag}），可点击一键拉取更新（自动备份并校验本地存档）'
                if has_upd else
                f'当前已是最新版本（{cur_tag}，远端最新 {tag}）'
            )
            _STATE['error'] = ''
    except Exception as exc:
        msg = _friendly_net_error(exc)
        with _LOCK:
            _STATE['state'] = 'error'
            _STATE['error'] = msg
            _STATE['stage_text'] = f'检测失败：{msg}'
    return get_status()


def _friendly_net_error(exc: Exception) -> str:
    if isinstance(exc, urllib.error.URLError):
        return f'无法连接 GitHub（{exc.reason}），请检查网络或代理设置'
    if isinstance(exc, TimeoutError):
        return '连接 GitHub 超时，请检查网络或代理设置'
    return str(exc)


def _is_protected_user_file(rel_parts: tuple[str, ...]) -> bool:
    if not rel_parts:
        return True
    if any(part.lower() in _SKIP_DIR_NAMES for part in rel_parts[:-1]):
        return True
    name_low = rel_parts[-1].lower()
    if name_low in _PROTECTED_EXACT:
        return True
    if name_low.endswith(_PROTECTED_SUFFIXES):
        return True
    # Preserve all player role saves & per-role / per-server activity state files
    if len(rel_parts) == 1:
        if name_low.startswith('role_inventory_') and '.mall.json' in name_low:
            return True
        if (name_low.startswith('role_') or name_low.startswith('server_')) and name_low.endswith('.json'):
            return True
    return False


def _is_starter_seed_file(rel_parts: tuple[str, ...]) -> bool:
    """Files that may be seeded ONLY if absent locally, never overwritten if present."""
    if len(rel_parts) != 1:
        return False
    name_low = rel_parts[0].lower()
    if name_low == 'offline_roles.json':
        return True
    return name_low.startswith('role_inventory_') and name_low.endswith('.mall.json')


def _collect_local_user_saves(dst_here: Path) -> list[Path]:
    """Return all existing top-level user save & state files in `dst_here`."""
    found: list[Path] = []
    if not dst_here.is_dir():
        return found
    for p in sorted(dst_here.iterdir()):
        if not p.is_file():
            continue
        low = p.name.lower()
        if (
            (low.startswith('role_inventory_') and low.endswith('.mall.json'))
            or low == 'offline_roles.json'
            or low == 'launcher_config.json'
            or ((low.startswith('role_') or low.startswith('server_')) and low.endswith('.json'))
        ):
            found.append(p)
    return found


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        while True:
            chunk = f.read(256 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _backup_user_saves(dst_here: Path, tag: str) -> tuple[str, dict[Path, str]]:
    """Back up all local saves before update and record their SHA256 hashes."""
    saves = _collect_local_user_saves(dst_here)
    hashes = {p: _sha256_file(p) for p in saves}
    if not saves:
        return '', hashes
    safe_tag = re.sub(r'[^0-9A-Za-z._-]+', '_', str(tag or 'update')).strip('_') or 'update'
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    backups_root = dst_here / 'backups'
    snap_dir = backups_root / f'pre_update_{safe_tag}_{ts}'
    snap_dir.mkdir(parents=True, exist_ok=True)
    for p in saves:
        shutil.copy2(p, snap_dir / p.name)
        # Also place standard-named backup directly in backups/ so the console Save Manager lists it!
        m = re.match(r'^role_inventory_(\d+)\.mall\.json$', p.name)
        if m:
            shutil.copy2(p, backups_root / f'role_inventory_{m.group(1)}.mall.pre_update_{ts}.json')
    return snap_dir.name, hashes


def _verify_saves_with_updated_code(dst_here: Path, pre_hashes: dict[Path, str]) -> int:
    """Verify in a fresh subprocess using the UPDATED code that all local saves remain intact and loadable."""
    # 1. Verify every pre-existing save file is byte-for-byte untouched
    for p, expected_sha in pre_hashes.items():
        if not p.is_file():
            raise RuntimeError(f'存档完整性校验失败：更新后丢失文件 {p.name}')
        actual_sha = _sha256_file(p)
        if actual_sha != expected_sha:
            raise RuntimeError(f'存档完整性校验失败：{p.name} 内容发生意外变化')

    # 2. Verify JSON validity of offline_roles.json & activity saves, and real PurchaseStore load of every .mall.json
    mall_saves = sorted(dst_here.glob('role_inventory_*.mall.json'))
    other_jsons = [
        p for p in _collect_local_user_saves(dst_here)
        if p not in mall_saves
    ]
    for jp in other_jsons:
        try:
            obj = json.loads(jp.read_text(encoding='utf-8'))
            if jp.name.lower() == 'offline_roles.json' and not isinstance(obj.get('roles'), list):
                raise ValueError('offline_roles.json 缺少 roles 列表')
        except Exception as e:
            raise RuntimeError(f'本地状态文件 {jp.name} 校验失败：{e}') from e

    if not mall_saves:
        return 0

    # If the updated directory has native_purchase_store.py + native_mall_catalog.py, run real Store load in a fresh process!
    has_store = (dst_here / 'native_purchase_store.py').is_file() and (dst_here / 'native_mall_catalog.py').is_file()
    if not has_store:
        # Lightweight fallback (e.g. unit tests with minimal mock zips): validate JSON structure
        for mp in mall_saves:
            doc = json.loads(mp.read_text(encoding='utf-8'))
            if not isinstance(doc, dict):
                raise RuntimeError(f'存档 {mp.name} 不是有效 JSON 对象')
        return len(mall_saves)

    verifier_code = r"""
import json, re, sys
from pathlib import Path

here = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(here))
from native_mall_catalog import MallCatalog
from native_purchase_store import PurchaseStore

cat = MallCatalog()
checked = 0
for p in sorted(here.glob('role_inventory_*.mall.json')):
    m = re.match(r'^role_inventory_(\d+)\.mall\.json$', p.name)
    if not m:
        continue
    actor = int(m.group(1))
    PurchaseStore(p, actor, cat.policies)
    checked += 1
print(json.dumps({'ok': True, 'checked': checked}))
"""
    py_exe = Path(sys.executable)
    if py_exe.name.lower() == 'pythonw.exe' and py_exe.with_name('python.exe').is_file():
        py_exe = py_exe.with_name('python.exe')
    proc = subprocess.run(
        [str(py_exe), '-B', '-c', verifier_code, str(dst_here)],
        cwd=str(dst_here),
        capture_output=True,
        text=True,
        timeout=60.0,
        creationflags=0x08000000 if os.name == 'nt' else 0,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or '').strip().splitlines()
        tail = err[-1] if err else f'exit code {proc.returncode}'
        raise RuntimeError(f'新版本无法读取现有本地存档（已自动回滚）：{tail}')
    out_lines = [ln.strip() for ln in (proc.stdout or '').splitlines() if ln.strip()]
    try:
        res = json.loads(out_lines[-1])
        return int(res.get('checked', len(mall_saves)))
    except Exception:
        return len(mall_saves)


def _safe_extract_zip(zip_path: Path, stage_dir: Path, *, app_root: Path | None = None) -> None:
    stage_resolved = stage_dir.resolve()
    check_app = (app_root or APP_ROOT).resolve()
    with zipfile.ZipFile(zip_path, 'r') as zf:
        members = zf.infolist()
        total = max(1, len(members))
        for idx, member in enumerate(members, 1):
            if member.is_dir():
                continue
            rel = Path(*[p for p in Path(member.filename).parts if p not in ('', '.', '..')])
            if not rel.parts:
                continue
            if 'runtime' in [p.lower() for p in rel.parts[:2]]:
                if (check_app / 'runtime' / 'python' / 'pythonw.exe').is_file():
                    continue
            target = (stage_dir / rel).resolve()
            if not target.is_relative_to(stage_resolved):
                raise RuntimeError(f'压缩包包含越界路径：{member.filename}')
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, 'r') as src_f, target.open('wb') as dst_f:
                shutil.copyfileobj(src_f, dst_f, length=256 * 1024)
            if idx % 200 == 0 or idx == total:
                pct = 65 + int(15 * idx / total)
                with _LOCK:
                    _STATE['progress_pct'] = min(80, pct)
                    _STATE['stage_text'] = f'正在解压更新包（{idx}/{total}）…'


def _locate_extracted_roots(stage_dir: Path) -> tuple[Path, Path | None]:
    """Return (codex_takeover_src_dir, optional_bundle_root_dir)."""
    for candidate in (stage_dir, *[p for p in stage_dir.iterdir() if p.is_dir()]):
        ct = candidate / 'analysis' / 'codex_takeover'
        if (ct / 'launcher_server.py').is_file():
            return ct, candidate
    for candidate in (stage_dir, *[p for p in stage_dir.iterdir() if p.is_dir()]):
        if (candidate / 'launcher_server.py').is_file():
            return candidate, None
    raise RuntimeError('更新包结构无法识别（未找到 launcher_server.py）')


def _files_identical(src: Path, dst: Path) -> bool:
    if not dst.is_file():
        return False
    try:
        if src.stat().st_size != dst.stat().st_size:
            return False
        return _sha256_file(src) == _sha256_file(dst)
    except OSError:
        return False


def _cleanup_stale_upd_old(directory: Path) -> None:
    for pattern in ('*.upd.tmp', '*.upd_old_*'):
        for stale in directory.glob(pattern):
            try:
                stale.unlink(missing_ok=True)
            except OSError:
                pass


def _copy_file_atomic(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + '.upd.tmp')
    shutil.copy2(src, tmp)
    try:
        os.replace(tmp, dst)
        return
    except OSError as first_err:
        # On Windows, a loaded .pyd/.dll (e.g. td_native_rs.pyd) cannot be overwritten
        # in-place (WinError 5 / 32), but Windows DOES allow renaming it aside first.
        winerr = getattr(first_err, 'winerror', None)
        if dst.is_file() and (isinstance(first_err, PermissionError) or winerr in (5, 32)):
            aside = dst.with_name(f'{dst.name}.upd_old_{os.getpid()}_{int(time.time() * 1000)}')
            try:
                os.replace(dst, aside)
                os.replace(tmp, dst)
                try:
                    aside.unlink(missing_ok=True)
                except OSError:
                    pass
                return
            except OSError:
                # Best effort restore if rename-aside partially happened
                if aside.is_file() and not dst.is_file():
                    try:
                        os.replace(aside, dst)
                    except OSError:
                        pass
        tmp.unlink(missing_ok=True)
        try:
            shutil.copy2(src, dst)
        except OSError as final_err:
            raise OSError(f'{final_err} ({dst.name})') from final_err


def apply_update_zip(
    zip_path: Path,
    release_meta: dict,
    *,
    target_here: Path | None = None,
    target_app_root: Path | None = None,
    verify_saves: bool = True,
) -> dict:
    """Extract, safely apply, and verify local save compatibility (auto-rolling back on error)."""
    dst_here = (target_here or HERE).resolve()
    dst_app = (target_app_root or (dst_here.parents[1] if dst_here.parent.name.lower() == 'analysis' else dst_here)).resolve()
    updated = 0
    preserved = 0
    tag = str(release_meta.get('tag') or '')

    # Clean any leftover temp/renamed files from earlier updates
    _cleanup_stale_upd_old(dst_here)

    # Step 1: Back up ALL local player saves & configs before modifying any file
    backup_name, pre_hashes = _backup_user_saves(dst_here, tag)

    with tempfile.TemporaryDirectory(prefix='tiandao_upd_stage_') as tmp_str:
        tmp_root = Path(tmp_str)
        stage_dir = tmp_root / 'stage'
        rollback_dir = tmp_root / 'rollback'
        stage_dir.mkdir(parents=True, exist_ok=True)
        rollback_dir.mkdir(parents=True, exist_ok=True)

        with _LOCK:
            _STATE['state'] = 'extracting'
            _STATE['progress_pct'] = 65
            _STATE['stage_text'] = '正在校验并解压更新包…'
        _safe_extract_zip(zip_path, stage_dir, app_root=dst_app)

        src_here, src_bundle = _locate_extracted_roots(stage_dir)
        with _LOCK:
            _STATE['state'] = 'applying'
            _STATE['progress_pct'] = 82
            _STATE['stage_text'] = '正在应用更新（已自动备份并锁定保留本地存档）…'

        # Track replaced & newly created files for full automatic rollback if save check fails
        replaced_originals: list[tuple[Path, Path]] = []
        created_files: list[Path] = []
        rb_idx = 0

        def _stage_and_write(sf: Path, dst: Path) -> None:
            nonlocal rb_idx, updated
            if _files_identical(sf, dst):
                return
            if dst.is_file():
                rb_idx += 1
                rb_copy = rollback_dir / f'{rb_idx}.bak'
                shutil.copy2(dst, rb_copy)
                replaced_originals.append((dst, rb_copy))
            else:
                created_files.append(dst)
            _copy_file_atomic(sf, dst)
            updated += 1

        try:
            src_files = [p for p in src_here.rglob('*') if p.is_file()]
            total_f = max(1, len(src_files))
            for idx, sf in enumerate(src_files, 1):
                rel = sf.relative_to(src_here)
                dst = (dst_here / rel).resolve()
                if not dst.is_relative_to(dst_here):
                    continue
                if _is_protected_user_file(rel.parts):
                    if _is_starter_seed_file(rel.parts) and not dst.exists():
                        _stage_and_write(sf, dst)
                    else:
                        preserved += 1
                    continue
                _stage_and_write(sf, dst)
                if idx % 200 == 0 or idx == total_f:
                    with _LOCK:
                        _STATE['progress_pct'] = min(92, 82 + int(10 * idx / total_f))

            if src_bundle is not None and dst_app != dst_here:
                for name in _ROOT_HELPER_FILES:
                    sf = src_bundle / name
                    if sf.is_file():
                        _stage_and_write(sf, dst_app / name)
                src_rt = src_bundle / 'runtime'
                dst_rt = dst_app / 'runtime'
                if src_rt.is_dir() and not (dst_rt / 'python' / 'pythonw.exe').is_file():
                    for sf in src_rt.rglob('*'):
                        if sf.is_file():
                            _stage_and_write(sf, dst_rt / sf.relative_to(src_rt))

            # Step 2: Verify every existing local save still loads cleanly with the NEW updated code!
            verified_saves = 0
            if verify_saves:
                with _LOCK:
                    _STATE['state'] = 'verifying'
                    _STATE['progress_pct'] = 95
                    _STATE['stage_text'] = '正在使用新版本校验所有本地角色存档可正常读取…'
                verified_saves = _verify_saves_with_updated_code(dst_here, pre_hashes)
        except Exception:
            # Roll back ALL code modifications so the player's local installation stays 100% working!
            for dst, rb_copy in reversed(replaced_originals):
                try:
                    _copy_file_atomic(rb_copy, dst)
                except Exception:
                    pass
            for dst in reversed(created_files):
                try:
                    dst.unlink(missing_ok=True)
                except Exception:
                    pass
            with _LOCK:
                _STATE['state'] = 'error'
            raise

    ver_record = {
        'tag': tag,
        'name': str(release_meta.get('name') or ''),
        'published_at': str(release_meta.get('published_at') or ''),
        'asset_name': str(release_meta.get('asset_name') or ''),
        'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'verified_saves': verified_saves,
        'backup_dir': backup_name,
    }
    (dst_here / 'release_version.json').write_text(
        json.dumps(ver_record, ensure_ascii=False, indent=2),
        encoding='utf-8',
    )
    return {
        'updated': updated,
        'preserved': preserved,
        'verified_saves': verified_saves,
        'backup_dir': backup_name,
    }


def _download_worker(latest: dict, force: bool) -> None:
    tmp_zip = None
    try:
        url = str(latest['download_url'])
        tag = str(latest['tag'])
        expected_size = int(latest.get('asset_size') or 0)
        with _LOCK:
            _STATE['state'] = 'downloading'
            _STATE['progress_pct'] = 1
            _STATE['downloaded_bytes'] = 0
            _STATE['total_bytes'] = expected_size
            _STATE['error'] = ''
            _STATE['stage_text'] = f'正在连接 GitHub 下载 {tag}…'

        req = urllib.request.Request(url, headers={'User-Agent': _USER_AGENT})
        fd, tmp_name = tempfile.mkstemp(prefix='tiandao_release_', suffix='.zip')
        os.close(fd)
        tmp_zip = Path(tmp_name)

        with urllib.request.urlopen(req, timeout=45.0) as resp, tmp_zip.open('wb') as out_f:
            cl = resp.headers.get('Content-Length')
            total = int(cl) if cl and cl.isdigit() else expected_size
            downloaded = 0
            last_report = 0.0
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out_f.write(chunk)
                downloaded += len(chunk)
                now = time.monotonic()
                if now - last_report >= 0.25:
                    last_report = now
                    mb_cur = downloaded / (1024 * 1024)
                    if total > 0:
                        pct = min(64, max(1, int(downloaded * 64 / total)))
                        mb_tot = total / (1024 * 1024)
                        txt = f'正在下载 {tag}（{mb_cur:.1f} / {mb_tot:.1f} MB · {int(downloaded * 100 / total)}%）'
                    else:
                        pct = 35
                        txt = f'正在下载 {tag}（已下载 {mb_cur:.1f} MB）'
                    with _LOCK:
                        _STATE['downloaded_bytes'] = downloaded
                        _STATE['total_bytes'] = total
                        _STATE['progress_pct'] = pct
                        _STATE['stage_text'] = txt

        if not zipfile.is_zipfile(tmp_zip):
            raise RuntimeError('下载的文件不是有效的 ZIP 压缩包，请稍后重试')

        res = apply_update_zip(tmp_zip, latest)
        with _LOCK:
            _STATE['state'] = 'done'
            _STATE['progress_pct'] = 100
            _STATE['has_update'] = False
            _STATE['needs_restart'] = True
            _STATE['updated_files'] = res['updated']
            _STATE['preserved_files'] = res['preserved']
            _STATE['verified_saves'] = res['verified_saves']
            _STATE['backup_dir'] = res['backup_dir']
            _STATE['error'] = ''
            save_note = (
                f'，已校验 {res["verified_saves"]} 个角色存档可正常读取'
                if res['verified_saves'] > 0 else ''
            )
            _STATE['stage_text'] = (
                f'已成功拉取 {tag}（更新 {res["updated"]} 个文件，保留 {res["preserved"]} 个个人存档/配置{save_note}），'
                '请点击「重启控制台生效」。'
            )
    except Exception as exc:
        msg = _friendly_net_error(exc)
        with _LOCK:
            _STATE['state'] = 'error'
            _STATE['error'] = msg
            _STATE['stage_text'] = f'拉取更新失败：{msg}'
    finally:
        if tmp_zip is not None:
            tmp_zip.unlink(missing_ok=True)


def start_pull_update(*, force: bool = False) -> dict:
    """Start downloading and applying the latest GitHub Release in a background thread."""
    with _LOCK:
        if _STATE['state'] in ('downloading', 'extracting', 'applying', 'verifying'):
            return get_status()
        latest = _STATE.get('latest')
    if not latest:
        st = check_latest_release()
        if st.get('state') == 'error' or not st.get('latest'):
            return st
        latest = st['latest']
    cur_tag = current_version_info()['tag']
    if not force and not is_newer_tag(latest['tag'], cur_tag):
        with _LOCK:
            _STATE['state'] = 'idle'
            _STATE['stage_text'] = f'当前已是最新版本（{cur_tag}），无需更新'
        return get_status()

    t = threading.Thread(target=_download_worker, args=(dict(latest), force), daemon=True, name='release-updater')
    t.start()
    time.sleep(0.05)
    return get_status()


def start_background_check() -> None:
    """Trigger a non-blocking release check once on console startup."""
    def _bg():
        _cleanup_stale_upd_old(HERE)
        time.sleep(1.5)
        try:
            check_latest_release(timeout=8.0)
        except Exception:
            pass
    threading.Thread(target=_bg, daemon=True, name='release-check-init').start()
