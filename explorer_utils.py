"""
explorer_utils.py - Explorerウィンドウのアクティブパス取得

Windows Shell COM経由でアクティブなExplorerウィンドウのパスを取得する。
"""

import os


_EXPLORER_CLASSES = ("CabinetWClass", "ExploreWClass")
# IShellBrowser を取り出すためのサービスID（SID_STopLevelBrowser）
_SID_TOP_LEVEL_BROWSER = "{4C96BE40-915C-11CF-99D3-00AA004AE837}"


def _explorer_hwnds_in_z_order():
    """表示中のExplorerウィンドウのハンドルを、手前（Zオーダーが上）から順に返す。"""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    hwnds = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd, _lparam):
        class_name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, class_name, 64)
        if class_name.value in _EXPLORER_CLASSES and user32.IsWindowVisible(hwnd):
            hwnds.append(int(hwnd))
        return True

    # EnumWindows はトップレベルウィンドウをZオーダーの上から順に列挙する
    user32.EnumWindows(callback_type(_callback), 0)
    return hwnds


def _active_tab_hwnd(explorer_hwnd):
    """Windows 11 のタブ付きExplorerで、表示中のタブのハンドルを返す（無ければNone）。"""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.FindWindowExW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = (wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
    # 最初に見つかる ShellTabWindowClass が、表示中のタブ
    tab = user32.FindWindowExW(explorer_hwnd, None, "ShellTabWindowClass", None)
    return int(tab) if tab else None


def _shell_window_tab_hwnd(window):
    """Shell.Windows の1件から、そのタブのハンドルを取る（取れなければNone）。"""
    import ctypes
    from ctypes import wintypes
    import comtypes
    from comtypes import GUID, IUnknown, COMMETHOD, HRESULT

    class IShellBrowser(IUnknown):
        _iid_ = GUID("{000214E2-0000-0000-C000-000000000046}")
        # IOleWindow::GetWindow だけを使う
        _methods_ = [COMMETHOD([], HRESULT, "GetWindow", (["out"], ctypes.POINTER(wintypes.HWND), "phwnd"))]

    try:
        provider = window.QueryInterface(comtypes.IServiceProvider)
        browser = provider.QueryService(GUID(_SID_TOP_LEVEL_BROWSER), IShellBrowser)
        tab = browser.GetWindow()
        return int(tab) if tab else None
    except Exception:
        return None


def get_active_explorer_path():
    """いちばん手前のExplorerウィンドウ（タブ付きなら表示中のタブ）のパスを取得する。

    ショートカットの画面やタスクバーにフォーカスが移っていても、
    Zオーダーでいちばん上にあるExplorerを選ぶ。

    Returns:
        str or None: Explorerのパス。取得できない場合はNone。
    """
    try:
        import comtypes.client

        shell = comtypes.client.CreateObject("Shell.Application")
        windows = shell.Windows()
        if windows.Count == 0:
            return None

        # Shell.Windows の中身を、Explorerウィンドウごとにまとめる
        by_hwnd = {}
        for i in range(windows.Count):
            try:
                window = windows.Item(i)
                if window is None:
                    continue
                path = _url_to_path(window.LocationURL or "")
                if not path or not os.path.isdir(path):
                    continue
                by_hwnd.setdefault(int(window.HWND), []).append((window, path))
            except Exception:
                continue

        for hwnd in _explorer_hwnds_in_z_order():
            entries = by_hwnd.get(hwnd)
            if not entries:
                # いちばん手前の窓が「PC」などフォルダでない画面なら、奥の窓には作らない
                return None
            if len(entries) == 1:
                return entries[0][1]
            # タブが複数あるときは、表示中のタブを選ぶ
            active_tab = _active_tab_hwnd(hwnd)
            for window, path in entries:
                if active_tab and _shell_window_tab_hwnd(window) == active_tab:
                    return path
            return entries[0][1]

    except Exception as e:
        print(f"Explorer パスの取得に失敗: {e}")

    return None


def get_downloads_folder():
    """ユーザーの「ダウンロード」フォルダのパスを返す（場所を移していても正しく取る）。"""
    import ctypes
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    # FOLDERID_Downloads {374DE290-123F-4565-9164-39C4925E467B}
    folder_id = _GUID(0x374DE290, 0x123F, 0x4565,
                      (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
    path_ptr = ctypes.c_wchar_p()
    try:
        result = ctypes.windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(folder_id), 0, None, ctypes.byref(path_ptr))
        if result == 0 and path_ptr.value:
            return path_ptr.value
    except Exception:
        pass
    finally:
        if path_ptr:
            ctypes.windll.ole32.CoTaskMemFree(path_ptr)
    fallback = os.path.join(os.path.expanduser("~"), "Downloads")
    return fallback if os.path.isdir(fallback) else None


def _url_to_path(url):
    """file:///形式のURLをWindowsパスに変換する。

    Args:
        url: file:///C:/Users/... 形式の文字列

    Returns:
        str: Windowsパス（例: C:\\Users\\...）
    """
    from urllib.parse import unquote

    if url.startswith("file:///"):
        path = url[8:]  # "file:///" を除去
        path = unquote(path)  # URLエンコードをデコード
        path = path.replace("/", "\\")  # スラッシュをバックスラッシュに
        return path
    return None


def create_folder_in_path(base_path, folder_name):
    """指定パスにフォルダを作成する。

    Args:
        base_path: 作成先のディレクトリパス
        folder_name: 作成するフォルダ名

    Returns:
        tuple: (成功フラグ, メッセージ)
    """
    if not base_path or not os.path.isdir(base_path):
        return False, f"パスが無効です: {base_path}"

    new_path = os.path.join(base_path, folder_name)

    if os.path.exists(new_path):
        return False, f"フォルダは既に存在します: {folder_name}"

    try:
        os.makedirs(new_path)
        return True, f"フォルダを作成しました: {folder_name}"
    except OSError as e:
        return False, f"フォルダ作成に失敗: {e}"
