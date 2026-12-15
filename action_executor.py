"""
action_executor.py - アクション実行エンジン

各アクションタイプに対応する実行ロジックを提供する。
"""

import os
import stat
import datetime
import webbrowser
import subprocess
import pyperclip

from explorer_utils import get_active_explorer_path, create_folder_in_path, get_downloads_folder
from file_clipboard import copy_files_to_clipboard



# 日付の形式の候補（設定画面で選ぶ。直接書き換えることもできる）
DATE_FORMAT_CHOICES = [
    "YYYYMMDD",
    "YYYY-MM-DD",
    "YYYY_MM_DD",
    "YYYY.MM.DD",
    "YYMMDD",
    "YYYY年MM月DD日",
    "YYYYMMDD_hhmm",
]

class ActionExecutor:
    """アクションを実行するクラス"""

    IMAGE_EXTENSIONS = {
        ".png",
        ".jpg",
        ".jpeg",
        ".bmp",
        ".gif",
        ".webp",
        ".tif",
        ".tiff",
        ".heic",
    }

    def __init__(self):
        # アクションタイプ → 実行メソッドのマッピング
        self._handlers = {
            "create_folder": self._exec_create_folder,
            "create_date_folder": self._exec_create_date_folder,
            "clipboard_date": self._exec_clipboard_date,
            "clipboard_text": self._exec_clipboard_text,
            "clipboard_file": self._exec_clipboard_file,
            "clipboard_latest_image": self._exec_clipboard_latest_image,
            "cut_latest_file": self._exec_cut_latest_file,
            "open_url": self._exec_open_url,
            "open_path": self._exec_open_path,
            "run_command": self._exec_run_command,
            "type_text": self._exec_type_text,
        }

    def execute(self, action_node):
        """アクションノードを実行する。

        Args:
            action_node: ActionNode インスタンス

        Returns:
            tuple: (成功フラグ, メッセージ)
        """
        handler = self._handlers.get(action_node.action_type)
        if not handler:
            return False, f"未対応のアクションタイプ: {action_node.action_type}"

        try:
            return handler(action_node.params)
        except Exception as e:
            return False, f"アクション実行エラー: {e}"

    def _exec_create_folder(self, params):
        """フォルダ作成アクション"""
        folder_name = params.get("folderName", "")
        if not folder_name:
            return False, "フォルダ名が指定されていません"

        # アクティブなExplorerパスを取得
        explorer_path = get_active_explorer_path()
        if not explorer_path:
            return False, "手前のエクスプローラーでフォルダを開いてください"

        return create_folder_in_path(explorer_path, folder_name)

    def _exec_create_date_folder(self, params):
        """今日の日付の名前でフォルダを作成するアクション"""
        fmt = params.get("format") or "YYYYMMDD"
        folder_name = self.format_date(fmt).strip()
        if not folder_name:
            return False, "日付の形式が空です"
        bad = [c for c in '\\/:*?"<>|' if c in folder_name]
        if bad:
            return False, f"フォルダ名に使えない文字が入っています（{''.join(bad)}）: {folder_name}"

        explorer_path = get_active_explorer_path()
        if not explorer_path:
            return False, "手前のエクスプローラーでフォルダを開いてください"

        return create_folder_in_path(explorer_path, folder_name)

    @staticmethod
    def format_date(fmt, now=None):
        """YYYY/YY/MM/DD/hh/mm/ss を今の日時に置き換える"""
        now = now or datetime.datetime.now()
        date_str = fmt
        date_str = date_str.replace("YYYY", now.strftime("%Y"))
        date_str = date_str.replace("YY", now.strftime("%y"))
        date_str = date_str.replace("MM", now.strftime("%m"))
        date_str = date_str.replace("DD", now.strftime("%d"))
        date_str = date_str.replace("hh", now.strftime("%H"))
        date_str = date_str.replace("mm", now.strftime("%M"))
        date_str = date_str.replace("ss", now.strftime("%S"))
        return date_str

    def _exec_clipboard_date(self, params):
        """日付をクリップボードにコピー"""
        date_str = self.format_date(params.get("format", "YYYYMMDD"))
        pyperclip.copy(date_str)
        return True, f"日付をコピーしました: {date_str}"

    def _exec_clipboard_text(self, params):
        """テキストをクリップボードにコピー"""
        text = params.get("text", "")
        if not text:
            return False, "コピーするテキストが指定されていません"

        pyperclip.copy(text)
        return True, f"テキストをコピーしました: {text[:30]}..."

    def _exec_clipboard_file(self, params):
        """ファイルをクリップボードにコピー"""
        target_path = params.get("path", "")
        if not target_path:
            return False, "コピーするファイルが指定されていません"

        target_path = os.path.abspath(os.path.expandvars(os.path.expanduser(target_path)))
        if not os.path.exists(target_path):
            return False, f"ファイルが見つかりません: {target_path}"
        if not os.path.isfile(target_path):
            return False, f"ファイルではありません: {target_path}"

        copy_files_to_clipboard([target_path])
        return True, f"ファイルをコピー待機にしました: {os.path.basename(target_path)}"

    def _exec_clipboard_latest_image(self, params):
        """指定フォルダ内で最新更新の画像ファイルをクリップボードにコピー"""
        folder_path = params.get("folderPath", "")
        if not folder_path:
            return False, "画像フォルダが指定されていません"

        folder_path = os.path.abspath(os.path.expandvars(os.path.expanduser(folder_path)))
        if not os.path.exists(folder_path):
            return False, f"フォルダが見つかりません: {folder_path}"
        if not os.path.isdir(folder_path):
            return False, f"フォルダではありません: {folder_path}"

        latest_image = self.find_latest_image_file(folder_path)
        if not latest_image:
            return False, f"画像ファイルが見つかりません: {folder_path}"

        copy_files_to_clipboard([latest_image])
        return True, f"最新画像をコピー待機にしました: {os.path.basename(latest_image)}"

    def _exec_cut_latest_file(self, params):
        """指定フォルダ（既定はダウンロード）でいちばん新しいファイルを切り取る"""
        folder_path = params.get("folderPath", "") or get_downloads_folder()
        if not folder_path:
            return False, "フォルダが指定されていません"

        folder_path = os.path.abspath(os.path.expandvars(os.path.expanduser(folder_path)))
        if not os.path.isdir(folder_path):
            return False, f"フォルダが見つかりません: {folder_path}"

        latest_file = self.find_latest_file(folder_path)
        if not latest_file:
            return False, f"ファイルが見つかりません: {folder_path}"

        copy_files_to_clipboard([latest_file], cut=True)
        return True, f"最新ファイルを切り取りました（貼り付けると移動します）: {os.path.basename(latest_file)}"

    def _exec_open_url(self, params):
        """URLをブラウザで開く"""
        url = params.get("url", "")
        if not url:
            return False, "URLが指定されていません"

        webbrowser.open(url)
        return True, f"URLを開きました: {url}"

    def _exec_open_path(self, params):
        """ファイルやフォルダを開く"""
        target_path = params.get("path", "")
        if not target_path:
            return False, "パスが指定されていません"

        target_path = os.path.expandvars(os.path.expanduser(target_path))
        if not os.path.exists(target_path):
            return False, f"パスが見つかりません: {target_path}"

        try:
            os.startfile(target_path)
            return True, f"開きました: {target_path}"
        except OSError as e:
            return False, f"起動に失敗: {e}"

    def _exec_run_command(self, params):
        """コマンドを実行"""
        command = params.get("command", "")
        if not command:
            return False, "コマンドが指定されていません"

        try:
            subprocess.Popen(command, shell=True)
            return True, f"コマンドを実行しました: {command}"
        except Exception as e:
            return False, f"コマンド実行エラー: {e}"

    def _exec_type_text(self, params):
        """キーストロークでテキスト入力"""
        text = params.get("text", "")
        if not text:
            return False, "入力するテキストが指定されていません"

        try:
            import time
            from text_input import send_text
            # 少し待ってからタイプ（アプリが非表示になる時間を確保）
            time.sleep(0.3)
            send_text(text, delay=0.02)
            return True, f"テキストを入力しました: {text[:30]}..."
        except Exception as e:
            return False, f"テキスト入力エラー: {e}"

    @staticmethod
    def get_action_types():
        """利用可能なアクションタイプとその表示名を返す"""
        return {
            "create_folder": "フォルダ作成",
            "create_date_folder": "日付フォルダ作成",
            "clipboard_date": "日付コピー",
            "clipboard_text": "テキストコピー",
            "clipboard_file": "ファイルコピー",
            "clipboard_latest_image": "最新画像コピー",
            "cut_latest_file": "最新ファイル切り取り",
            "open_url": "URLを開く",
            "open_path": "ファイルを開く",
            "run_command": "コマンド実行",
            "type_text": "テキスト入力",
        }

    @staticmethod
    def get_param_fields(action_type):
        """アクションタイプに応じたパラメータフィールド定義を返す"""
        fields = {
            "create_folder": [
                {"name": "folderName", "label": "フォルダ名", "type": "text"},
            ],
            "create_date_folder": [
                {"name": "format", "label": "日付の形式", "type": "choice", "default": "YYYYMMDD",
                 "choices": DATE_FORMAT_CHOICES},
            ],
            "clipboard_date": [
                {"name": "format", "label": "日付フォーマット", "type": "choice", "default": "YYYYMMDD",
                 "choices": DATE_FORMAT_CHOICES},
            ],
            "clipboard_text": [
                {"name": "text", "label": "コピーするテキスト", "type": "text"},
            ],
            "clipboard_file": [
                {"name": "path", "label": "コピーするファイル", "type": "file"},
            ],
            "clipboard_latest_image": [
                {"name": "folderPath", "label": "画像フォルダ", "type": "folder"},
            ],
            "cut_latest_file": [
                {"name": "folderPath", "label": "フォルダ（空ならダウンロード）", "type": "folder",
                 "default": get_downloads_folder() or ""},
            ],
            "open_url": [
                {"name": "url", "label": "URL", "type": "text"},
            ],
            "open_path": [
                {"name": "path", "label": "ファイルパス", "type": "file"},
            ],
            "run_command": [
                {"name": "command", "label": "コマンド", "type": "text"},
            ],
            "type_text": [
                {"name": "text", "label": "入力するテキスト", "type": "text"},
            ],
        }
        return fields.get(action_type, [])

    # ダウンロード途中のファイル（貼り付けると壊れる）は選ばない
    PARTIAL_EXTENSIONS = {".crdownload", ".part", ".partial", ".download", ".opdownload", ".tmp"}

    @classmethod
    def find_latest_file(cls, folder_path):
        """フォルダ直下のファイルから、いちばん新しく置かれたものを返す。

        ダウンロードしたファイルは更新日時がサーバーの日付になることがあるので、
        作成日時と更新日時の新しい方で比べる。隠しファイル・途中のファイルは除く。
        """
        latest_path = None
        latest_time = None
        with os.scandir(folder_path) as entries:
            for entry in entries:
                try:
                    if not entry.is_file():
                        continue
                    if os.path.splitext(entry.name)[1].lower() in cls.PARTIAL_EXTENSIONS:
                        continue
                    st = entry.stat()
                except OSError:
                    continue
                attrs = getattr(st, "st_file_attributes", 0)
                if attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM):
                    continue
                created = getattr(st, "st_birthtime", st.st_ctime)
                placed = max(created, st.st_mtime)
                if latest_time is None or placed > latest_time:
                    latest_time = placed
                    latest_path = entry.path
        return latest_path

    @classmethod
    def find_latest_image_file(cls, folder_path):
        """フォルダ直下の画像ファイルから更新日時が最新のものを返す"""
        latest_path = None
        latest_mtime = None
        with os.scandir(folder_path) as entries:
            for entry in entries:
                if not entry.is_file():
                    continue
                ext = os.path.splitext(entry.name)[1].lower()
                if ext not in cls.IMAGE_EXTENSIONS:
                    continue
                try:
                    mtime = entry.stat().st_mtime
                except OSError:
                    continue
                if latest_mtime is None or mtime > latest_mtime:
                    latest_mtime = mtime
                    latest_path = entry.path
        return latest_path
