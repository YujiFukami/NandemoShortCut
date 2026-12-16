"""
update_ui.py - 更新のお知らせ・ダウンロードの進み具合・起動し直しの画面

起動のときに裏で最新版を調べ、新しい版があれば「更新しますか？」と聞く。
「はい」なら、その場でダウンロード → 入れ替え → 新しい EXE を起動して自分は終わる。
"""

import queue
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

import updater
from app_icon import apply_window_icon
from app_info import APP_NAME, APP_VERSION
from launch_protocol import get_main_executable_path, get_runtime_dir, is_frozen

STARTUP_CHECK_DELAY_MS = 3000


class UpdateController:
    def __init__(self, root, is_busy=lambda: False, on_quit_for_update=None):
        """is_busy(): メイン画面などが開いていれば True（閉じるまでお知らせを待つ）
        on_quit_for_update(): 新しい EXE を起動した後に、このアプリを終わらせる"""
        self.root = root
        self.is_busy = is_busy
        self.on_quit_for_update = on_quit_for_update
        self._running = False

    # ---- 確認 -------------------------------------------------------------
    def check_on_startup(self):
        """起動のとき：失敗しても何も言わない（オフラインなど）"""
        if not is_frozen():
            return  # 開発中（python main.py）は確かめない
        self.root.after(STARTUP_CHECK_DELAY_MS, lambda: self._check(manual=False))

    def check_manually(self, parent=None):
        """設定画面の「更新を確認」から"""
        self._check(manual=True, parent=parent)

    def _check(self, manual, parent=None):
        if self._running:
            return
        self._running = True
        results = queue.Queue()

        def work():
            try:
                results.put(("ok", updater.check_for_update()))
            except Exception as e:  # 通信できない・API の制限など
                results.put(("error", e))

        threading.Thread(target=work, daemon=True).start()

        def poll():
            try:
                kind, value = results.get_nowait()
            except queue.Empty:
                self.root.after(200, poll)
                return
            self._running = False
            if kind == "error":
                if manual:
                    messagebox.showwarning(
                        "更新の確認",
                        f"最新版を確かめられませんでした。\nインターネットにつながっているか確かめてください。\n\n（{value}）",
                        parent=parent,
                    )
                return
            if value is None:
                if manual:
                    messagebox.showinfo("更新の確認", f"お使いの v{APP_VERSION} が最新版です。", parent=parent)
                return
            self._offer(value, parent)

        poll()

    # ---- お知らせ ----------------------------------------------------------
    def _offer(self, info, parent=None):
        if parent is None and self.is_busy():
            # メイン画面の操作中は割り込まない。閉じてから出す
            self.root.after(1500, lambda: self._offer(info, parent))
            return
        owner = parent or self._topmost_owner()
        try:
            text = (
                f"{APP_NAME} の新しいバージョン v{info['version']} が出ています。\n"
                f"（お使いのバージョン：v{APP_VERSION}）\n\n"
                "今すぐ更新しますか？\n\n"
                "・はい：今すぐ更新して、自動で起動し直します\n　（回線によっては数分かかることがあります）\n"
                "・いいえ：今回は見送ります（次の起動時にまたお知らせします）\n\n"
                "登録したアクションの設定は、そのまま残ります。"
            )
            if not is_frozen():
                messagebox.showinfo("更新のお知らせ", text.split("今すぐ")[0] + "（開発中のため自動更新はしません）", parent=owner)
                return
            if messagebox.askyesno("更新のお知らせ", text, parent=owner):
                self._start_update(info)
        finally:
            if owner is not parent:
                owner.destroy()

    def _topmost_owner(self):
        owner = tk.Toplevel(self.root)
        owner.withdraw()
        owner.attributes("-topmost", True)
        return owner

    # ---- ダウンロードと入れ替え ---------------------------------------------
    def _start_update(self, info):
        win = tk.Toplevel(self.root)
        win.title(f"{APP_NAME} を更新しています")
        apply_window_icon(win)
        win.attributes("-topmost", True)
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", lambda: None)  # 途中で閉じさせない
        frame = tk.Frame(win, padx=24, pady=18)
        frame.pack()
        tk.Label(frame, text=f"v{APP_VERSION} → v{info['version']} に更新しています", font=("Yu Gothic UI", 11, "bold")).pack(anchor="w")
        status = tk.Label(frame, text="ダウンロードを始めています…", font=("Yu Gothic UI", 10))
        status.pack(anchor="w", pady=(8, 4))
        bar = ttk.Progressbar(frame, length=360, mode="determinate", maximum=100)
        bar.pack()
        win.update_idletasks()
        x = (win.winfo_screenwidth() - win.winfo_width()) // 2
        y = (win.winfo_screenheight() - win.winfo_height()) // 3
        win.geometry(f"+{x}+{y}")

        events = queue.Queue()

        def progress(done, total):
            events.put(("progress", done, total))

        def work():
            try:
                tmp = tempfile.mkdtemp(prefix="NandemoShortcut_update_")
                zip_path = updater.download_update(info, tmp, progress=progress)
                events.put(("status", "ファイルを入れ替えています…", None))
                updater.install_update(zip_path, get_runtime_dir())
                events.put(("done", None, None))
            except updater.UpdateError as e:
                events.put(("error", str(e), None))
            except Exception as e:
                events.put(("error", f"ダウンロードに失敗しました：{e}", None))

        threading.Thread(target=work, daemon=True).start()

        def poll():
            try:
                while True:
                    kind, a, b = events.get_nowait()
                    if kind == "progress":
                        if b:
                            bar["value"] = a * 100 / b
                            status["text"] = f"ダウンロード中… {a / 1048576:.1f} / {b / 1048576:.1f} MB"
                        else:
                            status["text"] = f"ダウンロード中… {a / 1048576:.1f} MB"
                    elif kind == "status":
                        bar["value"] = 100
                        status["text"] = a
                    elif kind == "done":
                        status["text"] = "更新しました。起動し直しています…"
                        win.update()
                        self._restart()
                        return
                    elif kind == "error":
                        win.destroy()
                        self._show_failure(a, info)
                        return
            except queue.Empty:
                pass
            self.root.after(150, poll)

        poll()

    def _restart(self):
        import os
        exe = get_main_executable_path()
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        env = dict(os.environ)
        # 新しい EXE が、終わっていく古いプロセスの一時フォルダを使わないようにする（PyInstaller 6.9 以降）
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        subprocess.Popen(
            [exe, "--background", "--after-update", str(os.getpid())],
            cwd=get_runtime_dir(),
            creationflags=flags,
            close_fds=True,
            env=env,
        )
        if self.on_quit_for_update:
            self.on_quit_for_update()

    def _show_failure(self, reason, info):
        owner = self._topmost_owner()
        try:
            if messagebox.askyesno(
                "更新できませんでした",
                f"{reason}\n\n今のバージョン（v{APP_VERSION}）のまま使えます。\n"
                "ダウンロードのページをブラウザで開きますか？（手動で入れ替えられます）",
                icon="warning",
                parent=owner,
            ):
                webbrowser.open(info.get("page_url") or updater.RELEASES_PAGE_URL)
        finally:
            owner.destroy()


def show_updated_notice(root):
    """更新の後に起動したとき、一言知らせる"""
    owner = tk.Toplevel(root)
    owner.withdraw()
    owner.attributes("-topmost", True)
    try:
        messagebox.showinfo("更新しました", f"{APP_NAME} を v{APP_VERSION} に更新しました。", parent=owner)
    finally:
        owner.destroy()
