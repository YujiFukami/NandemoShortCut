"""
updater.py - 新しいバージョンの確認と入れ替え

GitHub Releases の最新版を調べ、今より新しければダウンロードして入れ替える。
- 使うのは標準ライブラリだけ（urllib・hashlib・zipfile）
- ZIP は Release に一緒に置いてある .sha256 と照らし合わせてから使う
- 動いている EXE は上書きできないので、名前を *.old に変えてから新しい物を置く
  （Windows は実行中の EXE の名前変更はできる）。*.old は次の起動で消す
- config.json（使う人の設定）は入れ替えない
"""

import hashlib
import json
import os
import re
import shutil
import ssl
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile

from app_info import APP_VERSION

REPO = "YujiFukami/NandemoShortCut"
LATEST_API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{REPO}/releases/latest"
ALLOWED_DOWNLOAD_HOSTS = {"github.com", "api.github.com"}

KEEP_FILES = {"config.json"}          # 使う人の設定。入れ替えない
REQUIRED_FILES = {"NandemoShortcut.exe"}
OLD_SUFFIX = ".old"
TIMEOUT = 15

# 試験用：この PC の中の仮のサーバーだけを指せる（http://127.0.0.1:ポート/...）。ふだんは使わない
_TEST_API = os.environ.get("NANDEMO_UPDATE_TEST_API", "")
if not _TEST_API.startswith("http://127.0.0.1:"):
    _TEST_API = ""


class UpdateError(Exception):
    """更新できなかったときの、使う人に見せる理由"""


def parse_version(text):
    """'v1.0.10' → (1, 0, 10)。読めなければ None"""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (text or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(latest, current=APP_VERSION):
    a, b = parse_version(latest), parse_version(current)
    return bool(a and b and a > b)


def _open(url, timeout=TIMEOUT):
    parsed = urllib.parse.urlparse(url)
    is_local_test = bool(_TEST_API) and parsed.scheme == "http" and parsed.hostname == "127.0.0.1"
    if not is_local_test and (parsed.scheme != "https" or parsed.hostname not in ALLOWED_DOWNLOAD_HOSTS):
        raise UpdateError(f"想定外の場所からのダウンロードは行いません：{url}")
    req = urllib.request.Request(url, headers={
        "User-Agent": f"NandemoShortcut/{APP_VERSION}",
        "Accept": "application/vnd.github+json" if parsed.hostname == "api.github.com" else "*/*",
    })
    resp = urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())
    if not is_local_test and urllib.parse.urlparse(resp.geturl()).scheme != "https":
        resp.close()
        raise UpdateError("https 以外へ転送されたため中止しました")
    return resp


def fetch_latest_release(api_url=None):
    """最新の Release の情報を返す。
    {'version': '1.0.5', 'tag': 'v1.0.5', 'page_url': ..., 'zip_url': ..., 'zip_name': ..., 'zip_size': int, 'sha_url': ...}
    ZIP と .sha256 がそろっていなければ None"""
    with _open(api_url or _TEST_API or LATEST_API_URL) as resp:
        data = json.load(resp)
    tag = data.get("tag_name", "")
    if data.get("draft") or data.get("prerelease") or not parse_version(tag):
        return None
    zip_name = f"NandemoShortcut-{tag}.zip"
    assets = {a.get("name"): a for a in data.get("assets", [])}
    zip_asset, sha_asset = assets.get(zip_name), assets.get(zip_name + ".sha256")
    if not zip_asset or not sha_asset:
        return None
    return {
        "version": tag.lstrip("v"),
        "tag": tag,
        "page_url": data.get("html_url") or RELEASES_PAGE_URL,
        "zip_name": zip_name,
        "zip_url": zip_asset.get("browser_download_url", ""),
        "zip_size": int(zip_asset.get("size") or 0),
        "sha_url": sha_asset.get("browser_download_url", ""),
    }


def check_for_update():
    """新しい版があればその情報、無ければ None。通信の失敗は例外のまま返す"""
    info = fetch_latest_release()
    if info and is_newer(info["version"]):
        return info
    return None


def download_update(info, dest_dir, progress=None, cancelled=None):
    """ZIP を落として SHA256 を照らし合わせる。ZIP のパスを返す。
    progress(done_bytes, total_bytes) で進み具合を知らせる"""
    with _open(info["sha_url"]) as resp:
        expected = resp.read(4096).decode("ascii", "replace").split()[0].strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise UpdateError("配布ファイルの確認用の値（SHA256）が読めませんでした")

    zip_path = os.path.join(dest_dir, info["zip_name"])
    digest = hashlib.sha256()
    with _open(info["zip_url"], timeout=60) as resp, open(zip_path, "wb") as f:
        total = int(resp.headers.get("Content-Length") or info.get("zip_size") or 0)
        done = 0
        while True:
            if cancelled and cancelled():
                raise UpdateError("中止しました")
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if digest.hexdigest() != expected:
        raise UpdateError("ダウンロードしたファイルが壊れているか、正しい物ではありません（SHA256 が一致しません）")
    return zip_path


def _safe_members(zf):
    names = []
    for name in zf.namelist():
        if name.endswith("/"):
            continue
        norm = os.path.normpath(name)
        if os.path.isabs(norm) or norm.startswith("..") or os.sep in norm or "/" in norm:
            # 配布 ZIP は平らな作り。フォルダ入り・外へ出る名前は受け付けない
            raise UpdateError(f"配布ファイルの中身が想定と違います：{name}")
        names.append(name)
    missing = REQUIRED_FILES - set(names)
    if missing:
        raise UpdateError("配布ファイルに本体の EXE が入っていません")
    return names


def install_update(zip_path, app_dir):
    """ZIP の中身で app_dir のファイルを入れ替える（config.json は残す）。
    途中で失敗したら、入れ替えた分を元に戻してから UpdateError を出す"""
    staging = tempfile.mkdtemp(prefix="_update_", dir=app_dir)
    replaced = []   # (target, backup or None)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            names = _safe_members(zf)
            zf.extractall(staging, members=names)

        for name in names:
            if name.lower() in KEEP_FILES:
                continue
            src = os.path.join(staging, name)
            target = os.path.join(app_dir, name)
            backup = None
            if os.path.exists(target):
                backup = target + OLD_SUFFIX
                if os.path.exists(backup):
                    os.remove(backup)
                os.replace(target, backup)
            replaced.append((target, backup))
            shutil.move(src, target)

        # 初めて入れる人向けに、config.json が無ければ配布の物を置く
        cfg = os.path.join(app_dir, "config.json")
        if not os.path.exists(cfg) and os.path.exists(os.path.join(staging, "config.json")):
            shutil.move(os.path.join(staging, "config.json"), cfg)
    except PermissionError as e:
        _rollback(replaced)
        raise UpdateError(
            "ファイルを書き換える許可がありません。\n"
            f"置き場所：{app_dir}\n"
            "Program Files などに置いている場合は、手動で入れ替えてください。"
        ) from e
    except UpdateError:
        _rollback(replaced)
        raise
    except Exception as e:
        _rollback(replaced)
        raise UpdateError(f"入れ替えに失敗したため、元に戻しました：{e}") from e
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _rollback(replaced):
    for target, backup in reversed(replaced):
        try:
            if os.path.exists(target):
                os.remove(target)
        except OSError:
            pass
        if backup and os.path.exists(backup):
            try:
                os.replace(backup, target)
            except OSError:
                pass


def cleanup_old_files(app_dir):
    """前回の更新で残った *.old と作業フォルダを消す（消せなければ次回）"""
    try:
        entries = os.listdir(app_dir)
    except OSError:
        return
    for name in entries:
        path = os.path.join(app_dir, name)
        try:
            if name.endswith(OLD_SUFFIX) and os.path.isfile(path):
                os.remove(path)
            elif name.startswith("_update_") and os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


def wait_for_process_exit(pid, timeout_ms=30000):
    """更新後の起動で、古いプロセスが終わるのを待つ"""
    if sys.platform != "win32":
        return
    import ctypes
    SYNCHRONIZE = 0x00100000
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
    if not handle:
        return  # もう終わっている
    try:
        kernel32.WaitForSingleObject(handle, int(timeout_ms))
    finally:
        kernel32.CloseHandle(handle)
