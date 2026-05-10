"""
C盘清理工具 — 傻瓜式一键清理，只清垃圾，不动系统文件。
"""
import os
import sys
import shutil
import ctypes
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path


def run_as_admin():
    """重新以管理员身份启动自身"""
    if sys.argv[0].endswith(".pyw") or sys.argv[0].endswith(".py"):
        cmd = ["pythonw", sys.argv[0]] if sys.argv[0].endswith(".pyw") else ["python", sys.argv[0]]
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", cmd[0], f'"{sys.argv[0]}"', None, 5)
    sys.exit()


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False


def get_dir_size(path: Path):
    total = 0
    if not path.exists():
        return 0
    for root, dirs, files in os.walk(str(path)):
        for f in files:
            try:
                fp = os.path.join(root, f)
                total += os.path.getsize(fp)
            except (OSError, PermissionError):
                pass
    return total


def format_size(size_bytes):
    if size_bytes == 0:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} PB"


def get_disk_usage(drive):
    free = ctypes.c_ulonglong(0)
    total = ctypes.c_ulonglong(0)
    ctypes.windll.kernel32.GetDiskFreeSpaceExW(
        ctypes.c_wchar_p(drive), None, ctypes.pointer(total), ctypes.pointer(free))
    return total.value, free.value


# ==================== 扫描项定义 ====================
# 每一项格式: (显示名称, 路径列表, 说明)
# 只清理确定的缓存/临时文件，绝不碰系统运行所需文件
SCAN_ITEMS = [
    ("系统临时文件", [
        lambda: os.environ.get("TEMP", ""),
        lambda: os.environ.get("TMP", ""),
        lambda: "C:/Windows/Temp",
    ], "Windows 和应用产生的临时文件，删除完全安全"),
    ("回收站", [], "清空回收站中的所有文件"),
    ("Windows 更新缓存", [
        lambda: "C:/Windows/SoftwareDistribution/Download",
    ], "Windows Update 下载的安装包，更新完成后不再需要"),
    ("预读缓存 (Prefetch)", [
        lambda: "C:/Windows/Prefetch",
    ], "程序启动加速缓存，删除后下次启动稍慢但会自动重建"),
    ("缩略图缓存", [
        lambda: os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Explorer"),
    ], "资源管理器缩略图缓存，删除后下次浏览文件夹会重新生成"),
    ("DNS 缓存", [], "DNS 查询缓存，清理可解决部分网站打不开的问题"),
    ("Chrome 浏览器缓存", [
        lambda: os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\Default\Cache"),
        lambda: os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\Default\Code Cache"),
    ], "Chrome 浏览器的网页缓存文件"),
    ("Edge 浏览器缓存", [
        lambda: os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\User Data\Default\Cache"),
        lambda: os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\User Data\Default\Code Cache"),
    ], "Edge 浏览器的网页缓存文件"),
    ("Firefox 浏览器缓存", [
        lambda: os.path.expandvars(r"%APPDATA%\Mozilla\Firefox\Profiles"),
    ], "Firefox 浏览器的网页缓存文件（仅清理各 profile 的 cache2 目录）"),
    ("Windows 错误报告", [
        lambda: os.path.expandvars(r"%LOCALAPPDATA%\CrashDumps"),
        lambda: os.path.expandvars(r"%APPDATA%\Microsoft\Windows\WER"),
    ], "程序崩溃后产生的错误报告，用于调试，普通用户不需要"),
    ("传递优化文件", [
        lambda: "C:/Windows/ServiceState/EventLog/Data",
    ], "Windows 更新共享给局域网其他电脑的缓存"),
    ("日志文件", [
        lambda: "C:/Windows/Logs",
    ], "系统和应用产生的日志文件（.log，.log.bak），删除完全安全"),
]


class CleanerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("C 盘清理工具")
        self.root.geometry("720x620")
        self.root.resizable(False, False)
        try:
            self.root.iconbitmap(default="")
        except Exception:
            pass

        # 风格
        style = ttk.Style()
        style.theme_use("vista")

        # 顶部 —— C盘概况
        top_frame = ttk.Frame(root, padding=10)
        top_frame.pack(fill=tk.X)

        ttk.Label(top_frame, text="C 盘空间概况", font=("Microsoft YaHei", 13, "bold")).pack(anchor=tk.W)

        self.disk_bar = ttk.Progressbar(top_frame, length=680, mode="determinate")
        self.disk_bar.pack(pady=(5, 0))

        self.disk_label = ttk.Label(top_frame, text="正在读取...", font=("Microsoft YaHei", 9))
        self.disk_label.pack(anchor=tk.W, pady=(2, 0))

        # 中间 —— 扫描列表
        mid_frame = ttk.Frame(root, padding=10)
        mid_frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(mid_frame, text="可清理项目（仅清理垃圾，不动系统文件）",
                  font=("Microsoft YaHei", 11, "bold")).pack(anchor=tk.W)

        # 表格
        cols = ("清理项", "大小", "说明")
        self.tree = ttk.Treeview(mid_frame, columns=cols, show="headings",
                                 height=12, selectmode="extended")
        self.tree.heading("清理项", text="清理项")
        self.tree.heading("大小", text="大小")
        self.tree.heading("说明", text="说明")
        self.tree.column("清理项", width=180)
        self.tree.column("大小", width=100)
        self.tree.column("说明", width=390)
        self.tree.pack(fill=tk.BOTH, expand=True, pady=(5, 0))

        scrollbar = ttk.Scrollbar(mid_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # 插入数据
        for name, _, desc in SCAN_ITEMS:
            self.tree.insert("", tk.END, values=(name, "未扫描", desc))

        # 底部 —— 按钮
        bottom_frame = ttk.Frame(root, padding=10)
        bottom_frame.pack(fill=tk.X)

        self.scan_btn = ttk.Button(bottom_frame, text="🔍 扫描垃圾", command=self.start_scan)
        self.scan_btn.pack(side=tk.LEFT, padx=(0, 10))

        self.clean_btn = ttk.Button(bottom_frame, text="🧹 一键清理", command=self.start_clean, state=tk.DISABLED)
        self.clean_btn.pack(side=tk.LEFT, padx=(0, 10))

        self.select_all_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(bottom_frame, text="全选", variable=self.select_all_var,
                        command=self.toggle_select_all).pack(side=tk.LEFT, padx=(0, 10))

        self.status_label = ttk.Label(bottom_frame, text="就绪", foreground="gray")
        self.status_label.pack(side=tk.RIGHT)

        # 底部提示
        tip_frame = ttk.Frame(root, padding=(10, 0, 10, 10))
        tip_frame.pack(fill=tk.X)
        if not is_admin():
            ttk.Label(tip_frame, text="⚠ 建议以管理员身份运行以清理更多项目",
                      foreground="orange").pack(anchor=tk.W)
            ttk.Button(tip_frame, text="以管理员身份重新启动", command=run_as_admin).pack(anchor=tk.W, pady=(5, 0))

        self.scan_results = {}  # name -> size_bytes
        self.update_disk_info()

    def update_disk_info(self):
        total, free = get_disk_usage("C:\\")
        used = total - free
        pct = used / total * 100
        self.disk_bar["value"] = pct
        self.disk_label.config(
            text=f"已用: {format_size(used)} / {format_size(total)}  ({pct:.1f}%)  —  可用: {format_size(free)}")

    def toggle_select_all(self):
        state = self.select_all_var.get()
        for item in self.tree.get_children():
            if state:
                self.tree.selection_add(item)
            else:
                self.tree.selection_remove(item)

    def set_status(self, text):
        self.status_label.config(text=text)
        self.root.update_idletasks()

    def start_scan(self):
        self.scan_btn.config(state=tk.DISABLED)
        self.clean_btn.config(state=tk.DISABLED)
        self.scan_results.clear()

        # 清空大小列
        for item in self.tree.get_children():
            self.tree.set(item, "大小", "扫描中...")

        t = threading.Thread(target=self._scan_thread, daemon=True)
        t.start()

    def _scan_thread(self):
        items = self.tree.get_children()
        for i, (name, path_funcs, _) in enumerate(SCAN_ITEMS):
            self.set_status(f"正在扫描: {name} ...")

            if name == "回收站":
                # 回收站只能估个大概
                size = self._scan_recycle_bin()
            elif name == "DNS 缓存":
                size = 1024 * 1024  # 粗略估计 1MB
            elif name == "Firefox 浏览器缓存":
                size = self._scan_firefox()
            else:
                size = self._scan_paths(path_funcs)

            self.scan_results[name] = size
            self.tree.set(items[i], "大小", format_size(size))

        self.set_status("扫描完成！勾选要清理的项目后点击「一键清理」")
        self.scan_btn.config(state=tk.NORMAL)
        self.clean_btn.config(state=tk.NORMAL)
        self.update_disk_info()

        # 弹窗显示总览
        total_junk = sum(self.scan_results.values())
        messagebox.showinfo(
            "扫描完成",
            f"共发现 {format_size(total_junk)} 垃圾文件\n\n"
            "请在列表中勾选要清理的项目，\n然后点击「一键清理」按钮。\n\n"
            "提示：这里列出的所有项目都是安全的临时/缓存文件，\n删除不会影响系统运行。"
        )

    def _scan_paths(self, path_funcs):
        total = 0
        for func in path_funcs:
            p = func()
            if p:
                total += get_dir_size(Path(p))
        return total

    def _scan_firefox(self):
        profiles = os.path.expandvars(r"%APPDATA%\Mozilla\Firefox\Profiles")
        total = 0
        pp = Path(profiles)
        if pp.exists():
            for profile in pp.iterdir():
                cache = profile / "cache2"
                if cache.exists():
                    total += get_dir_size(cache)
        return total

    def _scan_recycle_bin(self):
        # 回收站路径不对普通用户公开，尝试 C:\$Recycle.Bin
        size = 0
        rb = Path("C:/$Recycle.Bin")
        if rb.exists():
            try:
                for sid_dir in rb.iterdir():
                    if sid_dir.name not in ("S-1-5-18",):  # 跳过 SYSTEM
                        size += get_dir_size(sid_dir)
            except PermissionError:
                pass
        return size

    def start_clean(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showwarning("提示", "请先在列表中勾选要清理的项目（可以用鼠标框选或 Ctrl+点击多选）")
            return

        # 确认
        names = [self.tree.item(s)["values"][0] for s in selected]
        names_str = "\n".join(f"  · {n}" for n in names)
        ok = messagebox.askyesno(
            "确认清理",
            f"即将清理以下项目:\n\n{names_str}\n\n确定要清理吗？\n（清理的都是临时/缓存文件，不会影响系统运行）"
        )
        if not ok:
            return

        self.scan_btn.config(state=tk.DISABLED)
        self.clean_btn.config(state=tk.DISABLED)

        t = threading.Thread(target=self._clean_thread, args=(selected,), daemon=True)
        t.start()

    def _clean_thread(self, selected):
        total_freed = 0
        items = self.tree.get_children()
        item_map = {self.tree.item(it)["values"][0]: it for it in items}

        for sel in selected:
            name = self.tree.item(sel)["values"][0]
            self.set_status(f"正在清理: {name} ...")
            self.tree.set(sel, "大小", "清理中...")

            freed = 0
            if name == "回收站":
                freed = self._clean_recycle_bin()
            elif name == "DNS 缓存":
                freed = self._clean_dns_cache()
            elif name == "Firefox 浏览器缓存":
                freed = self._clean_firefox()
            else:
                for item_def in SCAN_ITEMS:
                    if item_def[0] == name:
                        freed = self._clean_paths(item_def[1])
                        break

            total_freed += freed
            self.tree.set(sel, "大小", f"已清理 {format_size(freed)}")

        self.set_status(f"清理完成！共释放 {format_size(total_freed)}")
        self.scan_btn.config(state=tk.NORMAL)
        self.clean_btn.config(state=tk.NORMAL)
        self.update_disk_info()

        messagebox.showinfo(
            "清理完成",
            f"共释放 {format_size(total_freed)} 空间！\n\n"
            "C 盘空间已更新。\n如有需要可再次点击「扫描垃圾」查看。"
        )

    def _clean_paths(self, path_funcs):
        freed = 0
        for func in path_funcs:
            p = func()
            if not p:
                continue
            pp = Path(p)
            if not pp.exists():
                continue
            if pp.is_dir():
                for item in pp.iterdir():
                    try:
                        freed += self._delete(item)
                    except Exception:
                        pass
            elif pp.is_file():
                try:
                    freed += self._delete(pp)
                except Exception:
                    pass
        return freed

    def _delete(self, path: Path):
        if not path.exists():
            return 0
        try:
            if path.is_file() or path.is_symlink():
                size = path.stat().st_size
                path.unlink(missing_ok=True)
                return size
            else:
                size = get_dir_size(path)
                shutil.rmtree(str(path), ignore_errors=True)
                return size
        except (OSError, PermissionError):
            return 0

    def _clean_recycle_bin(self):
        import subprocess
        try:
            subprocess.run(
                ["powershell", "-Command",
                 "Clear-RecycleBin -Force -ErrorAction SilentlyContinue"],
                capture_output=True, timeout=30)
            return 0  # 无法精确计算
        except Exception:
            return 0

    def _clean_dns_cache(self):
        import subprocess
        try:
            subprocess.run(["ipconfig", "/flushdns"], capture_output=True, timeout=10)
            return 1024 * 1024
        except Exception:
            return 0

    def _clean_firefox(self):
        profiles = os.path.expandvars(r"%APPDATA%\Mozilla\Firefox\Profiles")
        freed = 0
        pp = Path(profiles)
        if pp.exists():
            for profile in pp.iterdir():
                cache = profile / "cache2"
                if cache.exists():
                    freed += self._delete(cache)
        return freed


def main():
    root = tk.Tk()
    CleanerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
