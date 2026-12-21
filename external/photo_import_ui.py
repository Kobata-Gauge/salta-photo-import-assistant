"""Standalone photo selection, review and Viewer JSON export."""
import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import tempfile
from threading import Thread
import tkinter as tk
from tkinter import filedialog, ttk

from PIL import Image, ImageOps, ImageTk

from salta_dial_workbench import WEIGHTS, source_fields, viewer_payload

BG, NAV, BLUE, INK = "#f4f7fc", "#193b89", "#275ad1", "#203458"
MUTED, LINE, ERROR, GREEN = "#506387", "#dce5f2", "#963343", "#16805b"
FIELDS = (("low", "最小値"), ("high", "最大値"), ("actual", "針の指示値"),
          ("unit", "単位"), ("bd_suffix", "BDアドレス下4桁"))
BUSY = {"loading", "analyzing", "saving"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}


def enable_dpi():
    if os.name == "nt":
        ctypes.windll.user32.SetProcessDPIAware()


def motion_enabled():
    if os.name != "nt":
        return True
    value = ctypes.c_int(1)
    ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(value), 0)
    return not ok or bool(value.value)


def accept_windows_files(root, canvas, receive):
    if os.name != "nt":
        return
    shell, common = ctypes.windll.shell32, ctypes.windll.comctl32
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                      wintypes.WPARAM, wintypes.LPARAM, ctypes.c_size_t,
                                      ctypes.c_size_t)
    common.SetWindowSubclass.argtypes = [wintypes.HWND, callback_type, ctypes.c_size_t, ctypes.c_size_t]
    common.RemoveWindowSubclass.argtypes = [wintypes.HWND, callback_type, ctypes.c_size_t]
    common.DefSubclassProc.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    common.DefSubclassProc.restype = ctypes.c_ssize_t
    shell.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
    shell.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    shell.DragQueryFileW.restype = wintypes.UINT
    shell.DragFinish.argtypes = [wintypes.HANDLE]

    @callback_type
    def dispatch(hwnd, message, wparam, lparam, ident, _data):
        if message == 0x0233:  # WM_DROPFILES
            paths = []
            try:
                count = shell.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)
                for index in range(count):
                    length = shell.DragQueryFileW(wparam, index, None, 0)
                    buffer = ctypes.create_unicode_buffer(length + 1)
                    if shell.DragQueryFileW(wparam, index, buffer, len(buffer)):
                        paths.append(buffer.value)
                root.after_idle(receive, paths)
            finally:
                shell.DragFinish(wparam)
            return 0
        if message == 0x0082:  # WM_NCDESTROY
            common.RemoveWindowSubclass(hwnd, dispatch, ident)
        return common.DefSubclassProc(hwnd, message, wparam, lparam)

    root.update_idletasks()
    # Keep the callback alive until Tk destroys the native windows.
    root.drop_proc = dispatch
    for window in (root, canvas):
        hwnd = window.winfo_id()
        if common.SetWindowSubclass(hwnd, dispatch, 1, 0):
            shell.DragAcceptFiles(hwnd, True)


@dataclass
class Photo:
    path: Path
    thumb: Image.Image | None = None
    preview: tuple = field(default=(), init=False)
    state: str = "loading"
    error: str = ""
    values: dict = field(default_factory=dict)
    geometry: tuple = ("", None)
    confirmed: bool = False

    def payload(self, values=None):
        values = self.values if values is None else values
        payload = viewer_payload(values["low"], values["high"], values["unit"], *self.geometry, values["actual"])
        address = values.get("bd_suffix", "").strip().upper()
        if address:
            if not re.fullmatch(r"[0-9A-F]{4}", address):
                raise ValueError("BDアドレスの下4桁を16進数で入力してください。")
            payload["bd_suffix"] = address
        return payload

    def apply_result(self, result):
        fields = source_fields(result)
        needle = result.get("exposed_needle") or {}
        for key, value in (needle.get("scale") or {}).items():
            if fields.get(key) is None:
                fields[key] = value
        low, high = fields.get("minimum"), fields.get("maximum")
        direction = fields.get("direction")
        self.geometry = str(fields.get("display_start") or ""), direction
        reading = needle.get("value")
        if (reading is None or low is None or high is None or
                direction != needle.get("direction") or not low <= reading <= high):
            reading = None
        self.values = dict(low="" if low is None else str(low), high="" if high is None else str(high),
                           actual="" if reading is None else f"{reading:.4g}",
                           unit=fields.get("unit") or (result.get("scale") or {}).get("unit") or "",
                           bd_suffix=result.get("bd_suffix") or "")
        self.state = "review" if result.get("box") else "failed"
        if self.state == "failed":
            self.error = "写真から計器を検出できませんでした。"


class Workbench:
    def __init__(self, root):
        self.root = root
        self.scale = root.winfo_fpixels("1i") / 96
        p = self.px
        self.photos = []
        self.events = Queue()
        self.analyzer = None
        self.phase = "idle"
        self.total = self.done = self.saved = self.frame = 0
        self.motion = motion_enabled()
        self.cards = []
        self.render_job = self.animation_job = None

        root.title("Salta 写真取込アシスタント")
        root.configure(bg=BG)
        menu = tk.Menu(root)
        help_menu = tk.Menu(menu, tearoff=False)
        help_menu.add_command(label="ライセンスを表示", command=self.show_licenses)
        menu.add_cascade(label="ヘルプ", menu=help_menu)
        root.configure(menu=menu)
        root.geometry(f"{min(p(1040), root.winfo_screenwidth()-24)}x"
                      f"{min(p(710), root.winfo_screenheight()-84)}")
        root.minsize(p(360), p(300))
        root.option_add("*Font", ("Meiryo", 10))
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TButton", padding=(p(11), p(6)), foreground=INK)
        style.configure("Accent.TButton", background=BLUE, foreground="white")
        style.map("Accent.TButton", background=[("disabled", "#e3ebf7"), ("active", NAV)],
                  foreground=[("disabled", MUTED)])
        style.configure("TEntry", padding=p(4), fieldbackground="white")

        self.header = tk.Label(root, text="Salta 写真取込アシスタント", bg=NAV, fg="white",
                               anchor="w", font=("Meiryo", 13, "bold"), padx=p(16), pady=p(9))
        self.header.pack(fill="x")
        toolbar = tk.Frame(root, bg=BG)
        toolbar.pack(fill="x", padx=p(14), pady=p(7))
        self.change_button = ttk.Button(toolbar, text="別の写真を選ぶ", command=self.open)
        self.steps = tk.Label(toolbar, bg=BG, fg=INK, anchor="w", font=("Meiryo", 9, "bold"))
        self.steps.pack(fill="x")

        footer = tk.Frame(root, bg="white", padx=p(12), pady=p(8))
        footer.pack(side="bottom", fill="x")
        self.import_button = ttk.Button(footer, text="Viewer用JSONを保存", command=self.save, style="Accent.TButton")
        state = tk.Frame(root, bg=BG)
        state.pack(side="bottom", fill="x", padx=p(14), pady=p(4))
        self.indicator = tk.Canvas(state, bg=BG, width=p(19), height=p(19), highlightthickness=0)
        self.indicator.pack(side="left", padx=(0, p(4)))
        self.status = tk.Label(state, bg=BG, fg=MUTED, anchor="w", padx=0)
        self.status.pack(side="left")
        self.dots = tk.Label(state, bg=BG, fg=MUTED, anchor="w", width=3, padx=0, font=("Consolas", 10))
        self.dots.pack(side="left")

        listing = tk.Frame(root, bg=BG)
        listing.pack(fill="both", expand=True, padx=p(10))
        self.canvas = tk.Canvas(listing, bg=BG, highlightthickness=0, takefocus=True)
        scroll = ttk.Scrollbar(listing, orient="vertical", command=self.canvas.yview)
        scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.configure(yscrollcommand=scroll.set, yscrollincrement=p(27))
        self.canvas.bind("<Configure>", self.request_render)
        self.canvas.bind("<MouseWheel>", self.wheel)
        self.canvas.bind("<Prior>", lambda _: self.canvas.yview_scroll(-1, "pages"))
        self.canvas.bind("<Next>", lambda _: self.canvas.yview_scroll(1, "pages"))
        self.drop_panel = tk.Frame(self.canvas, bg="white")
        tk.Label(self.drop_panel, text="写真をここにドラッグ＆ドロップ", bg="white", fg=INK,
                 font=("Meiryo", 11, "bold")).pack(pady=(0, p(8)))
        self.open_button = ttk.Button(self.drop_panel, text="写真を選ぶ", command=self.open, style="Accent.TButton")
        self.open_button.pack()
        tk.Label(self.drop_panel, text="JPG・JPEG・PNG  ／  複数選択可", bg="white", fg=MUTED).pack(pady=(p(6), 0))
        self.controls()
        self.root.after_idle(lambda: accept_windows_files(root, self.canvas, self.drop_files))

    def px(self, size):
        return max(1, round(size * self.scale))

    def show_licenses(self):
        from tkinter.scrolledtext import ScrolledText

        folder = Path(__file__).resolve().parent
        dialog = tk.Toplevel(self.root)
        dialog.title("ライセンス")
        dialog.transient(self.root)
        dialog.geometry(f"{min(self.px(650), self.root.winfo_screenwidth()-40)}x"
                        f"{min(self.px(520), self.root.winfo_screenheight()-100)}")
        panel = ScrolledText(dialog, wrap="word", padx=self.px(12), pady=self.px(12))
        panel.pack(fill="both", expand=True)
        for path in ("NOTICE-photo-import.txt", "analog-gauge-reader/LICENSE", "LICENSE-photo-import.txt"):
            panel.insert("end", (folder / path).read_text(encoding="utf-8"))
            panel.insert("end", "\n\n")
        panel.configure(state="disabled")
        dialog.bind("<Escape>", lambda _: dialog.destroy())

    def wheel(self, event):
        self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def open(self):
        paths = filedialog.askopenfilenames(parent=self.root, filetypes=[
            ("計器写真", ("*.jpg", "*.jpeg", "*.png", "*.JPG", "*.JPEG", "*.PNG"))])
        if paths:
            self.load(paths)

    def drop_files(self, paths):
        if self.phase in BUSY:
            return
        photos = [path for path in map(Path, paths)
                  if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS]
        if photos:
            self.load(photos)
        else:
            self.status.configure(text="JPG・JPEG・PNGの写真ファイルを選んでください。")

    def load(self, paths):
        if self.phase in BUSY:
            return
        if isinstance(paths, (str, Path)):
            paths = [paths]
        self.photos = [Photo(Path(path)) for path in dict.fromkeys(paths)]
        if not self.photos:
            return
        self.canvas.yview_moveto(0)
        self.start("loading", self.read_batch)

    def start(self, phase, worker, *args):
        self.phase, self.motion, self.frame = phase, motion_enabled(), 0
        self.controls()
        self.request_render()
        self.animate()
        self.root.after_idle(lambda: Thread(target=worker, args=args, daemon=True).start())
        self.root.after(50, self.poll)

    def read_batch(self):
        ready = []
        for index, photo in enumerate(self.photos):
            try:
                with Image.open(photo.path) as image:
                    image.thumbnail((640, 640), Image.Resampling.LANCZOS)
                    thumb = ImageOps.exif_transpose(image).convert("RGB")
                self.events.put(("thumb", index, thumb))
                ready.append((index, photo.path))
            except (OSError, ValueError, Image.DecompressionBombError):
                self.events.put(("error", index, "写真を開けませんでした。形式や破損を確認してください。"))
        self.events.put(("analyzing", None, None))
        for index, path in ready:
            try:
                if self.analyzer is None:
                    from gauge_viewer_bridge import GaugeAnalyzer
                    self.analyzer = GaugeAnalyzer(WEIGHTS, quick=True)
                self.events.put(("result", index, self.analyzer.analyze(path)))
            except Exception as exc:
                detail = str(exc).splitlines()
                self.events.put(("error", index, f"解析できませんでした。{detail[0] if detail else type(exc).__name__}"))
        self.events.put(("review", None, None))

    def poll(self):
        dirty = False
        while True:
            try:
                kind, index, value = self.events.get_nowait()
            except Empty:
                break
            dirty = True
            if index is None:
                self.phase = kind
                continue
            photo = self.photos[index]
            if kind == "thumb":
                photo.thumb, photo.state = value, "queued"
            elif kind == "result":
                photo.apply_result(value)
            elif kind == "error":
                photo.state, photo.error = "failed", value
            elif kind == "saved":
                photo.state, photo.error = "saved", ""
                self.done += 1
                self.saved += 1
            elif kind == "save_error":
                photo.error = value
                self.done += 1
        if dirty:
            self.controls()
            self.request_render()
        if self.phase in BUSY:
            self.root.after(50, self.poll)
        elif self.animation_job:
            self.root.after_cancel(self.animation_job)
            self.animation_job = None

    def animate(self):
        self.animation_job = None
        if not self.motion or self.phase not in BUSY:
            return
        self.frame += 1
        for item in self.canvas.find_withtag("spinner"):
            self.canvas.itemconfigure(item, start=(self.frame * 36) % 360)
        self.indicator.itemconfigure("ring", start=(self.frame * 36) % 360)
        if self.phase == "analyzing":
            self.dots.configure(text="." * (1 + self.frame // 4 % 3))
        self.animation_job = self.root.after(100, self.animate)

    def controls(self):
        phase = self.phase
        ready = sum(p.confirmed and p.state == "review" for p in self.photos)
        active = 0 if phase in {"idle", "loading"} else 2 if phase in {"saving", "complete"} else 1
        steps = ["写真を選ぶ", "内容を確認", "JSONを保存"]
        steps[active] = ("✓ " if phase == "complete" and self.saved else "● ") + steps[active]
        self.steps.configure(text="  →  ".join(steps) if self.photos else "")
        if self.photos:
            if not self.change_button.winfo_manager():
                self.change_button.pack(side="right", before=self.steps)
                self.import_button.pack(side="right")
            # Wrap the steps if the window is too narrow for the toolbar button.
            self.steps.configure(wraplength=self.px(195))
        self.open_button.configure(state="disabled" if phase in BUSY else "normal",
                                   style="Accent.TButton" if phase in {"idle", "complete"} else "TButton")
        self.change_button.configure(state="disabled" if phase in BUSY else "normal")
        self.import_button.configure(state="normal" if ready and phase not in BUSY else "disabled")
        status = {
            "idle": "",
            "loading": "写真を読み込み中",
            "analyzing": "解析中です",
            "review": f"確認済み {ready} / {len(self.photos)}枚",
            "saving": f"保存中   {self.done} / {self.total}枚",
            "complete": f"{self.saved}枚分のJSONを保存しました" if self.saved else "保存に失敗しました",
        }[phase]
        if phase == "complete" and self.done > self.saved:
            status += f"  ・  失敗 {self.done-self.saved}枚"
        self.status.configure(text=status)
        self.dots.configure(text="." * (1+self.frame//4 % 3) if phase == "analyzing" and self.motion else "")
        self.indicator.delete("all")
        p = self.px
        if phase in BUSY:
            self.indicator.create_oval(p(3), p(3), p(16), p(16), outline="#bfceed", width=p(2))
            self.indicator.create_arc(p(3), p(3), p(16), p(16), start=self.frame*36 % 360,
                                      extent=100, style="arc", outline=BLUE, width=p(2), tags="ring")
        elif phase == "complete" and self.saved:
            self.indicator.create_line(p(3), p(10), p(8), p(15), p(17), p(4), fill=GREEN, width=p(2))

    def request_render(self, _event=None):
        if self.render_job is None:
            self.render_job = self.root.after_idle(self.render)

    def render(self):
        self.render_job = None
        c, p = self.canvas, self.px
        for button, _ in self.cards:
            if button:
                button.destroy()
        c.delete("all")
        self.cards.clear()
        gap = p(10)
        full = max(1, c.winfo_width())
        if not self.photos:
            height = c.winfo_height()
            center_x, center_y = full/2, height/2
            half_width = min(p(250), max(1, full/2-p(7)))
            half_height = min(p(115), max(1, height/2-p(4)))
            c.create_rectangle(center_x-half_width, center_y-half_height, center_x+half_width,
                               center_y+half_height, fill="white", outline="#92aee0",
                               width=p(2), dash=(p(5), p(4)))
            c.create_window(center_x, center_y, window=self.drop_panel)
            c.configure(scrollregion=(0, 0, full, height))
            return
        self.columns = max(1, (full+gap)//p(245))
        width = (full-(self.columns-1)*gap)//self.columns
        # Compute each row's height from the wrapped filename and error, including long paths.
        y = 0
        for start in range(0, len(self.photos), self.columns):
            row = self.photos[start:start+self.columns]
            bottoms = [self.card(start+i, photo, i*(width+gap), y, width) for i, photo in enumerate(row)]
            row_bottom = max(bottoms)
            y = row_bottom + gap
        c.configure(scrollregion=(0, 0, full, y))

    def card(self, index, photo, x, y, width):
        c, p = self.canvas, self.px
        pad, h, r = p(10), p(153), p(12)
        right = x+width-1
        bg = c.create_polygon(0, 0, 0, 0, 0, 0, fill="white", outline=LINE, smooth=True)
        c.create_rectangle(x+pad, y+pad, right-pad, y+pad+h, fill="#e8effb", outline="")
        mx, my = x+width//2, y+pad+h//2
        display = None
        if photo.thumb:
            size = (max(1, width-2*pad), h)
            if not photo.preview or photo.preview[0] != size:
                thumb = photo.thumb.copy()
                thumb.thumbnail(size, Image.Resampling.LANCZOS)
                photo.preview = (size, ImageTk.PhotoImage(thumb))
            display = photo.preview[1]
            c.create_image(mx, my, image=display)
        elif photo.state == "loading":
            c.create_oval(mx-r, my-r, mx+r, my+r, outline="#bfceed", width=p(3))
            c.create_arc(mx-r, my-r, mx+r, my+r, start=self.frame*36 % 360, extent=100,
                         style="arc", outline=BLUE, width=p(3), tags=("spinner",))
        elif photo.state == "failed":
            c.create_text(mx, my, text="写真を表示できません", fill=ERROR, font=("Meiryo", 9))
        title = c.create_text(x+pad, y+2*pad+h, anchor="nw", text=photo.path.name, fill=INK,
                              width=max(1, width-2*pad), font=("Meiryo", 9, "bold"))
        message = photo.error or {
            "loading": "写真を読み込み中", "queued": "解析待ち・解析中",
            "review": "✓ 確認済み" if photo.confirmed else "内容を確認してください",
            "saved": "✓ 取り込み完了", "failed": "",
        }[photo.state]
        note = c.create_text(x+pad, c.bbox(title)[3]+p(4), anchor="nw", text=message,
                             width=max(1, width-2*pad), font=("Meiryo", 8),
                             fill=ERROR if photo.error else GREEN if photo.state == "saved" else MUTED)
        bottom = c.bbox(note)[3]+pad
        button = None
        if photo.state in {"review", "saved"}:
            button = ttk.Button(c, text="内容を確認", command=lambda: self.review(index),
                                style="Accent.TButton" if not photo.confirmed else "TButton",
                                state="disabled" if self.phase == "saving" else "normal")
            button.bind("<MouseWheel>", self.wheel)
            c.create_window(x+pad, bottom, window=button, anchor="nw")
            bottom += button.winfo_reqheight()+pad
            button.bind("<FocusIn>", lambda _: self.reveal(y, bottom))
        c.coords(bg, x+r,y, right-r,y, right,y, right,y+r, right,bottom-r, right,bottom,
                 right-r,bottom, x+r,bottom, x,bottom, x,bottom-r, x,y+r, x,y)
        self.cards.append((button, display))
        return bottom

    def reveal(self, top, bottom):
        c = self.canvas
        visible = c.canvasy(0)
        height = c.winfo_height()
        if top < visible or bottom > visible+height:
            extent = c.bbox("all")
            if extent:
                c.yview_moveto(max(0, min(top, bottom-height))/max(1, extent[3]))

    def review(self, index):
        photo = self.photos[index]
        dialog = tk.Toplevel(self.root)
        dialog.title("内容を確認")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(bg="white", padx=self.px(10), pady=self.px(8))
        dialog.columnconfigure(1, weight=1)
        display = photo.thumb.copy()
        display.thumbnail((self.px(270), self.px(116)), Image.Resampling.LANCZOS)
        preview = tk.Label(dialog, bg="white")
        preview.image = ImageTk.PhotoImage(display)
        preview.configure(image=preview.image)
        preview.grid(row=0, columnspan=2)
        tk.Label(dialog, text=photo.path.name, bg="white", fg=INK,
                 wraplength=self.px(275)).grid(row=1, columnspan=2, pady=self.px(3))
        fields = {}
        for row, (key, label) in enumerate(FIELDS, 2):
            tk.Label(dialog, text=label, bg="white", fg=INK).grid(row=row, sticky="w")
            fields[key] = tk.StringVar(value=photo.values[key])
            ttk.Entry(dialog, textvariable=fields[key], width=15).grid(row=row, column=1, sticky="ew",
                                                                      pady=self.px(2))
        feedback = tk.Label(dialog, bg="white", fg=ERROR, wraplength=self.px(275))
        feedback.grid(row=7, columnspan=2, sticky="w")

        def confirm():
            values = {key: value.get() for key, value in fields.items()}
            try:
                photo.payload(values)
            except ValueError as exc:
                feedback.configure(text=str(exc))
                return
            photo.values, photo.confirmed, photo.state, photo.error = values, True, "review", ""
            if self.phase == "complete":
                self.phase = "review"
            dialog.destroy()
            self.controls()
            self.request_render()

        hint = ("中心のシールと照合してください。" if photo.values["bd_suffix"] else
                "シールの下4桁を入力してください。空欄の場合は個別に取り込めます。")
        tk.Label(dialog, text=hint,
                 bg="white", fg=MUTED, wraplength=self.px(275)).grid(row=8, columnspan=2, sticky="w")
        ttk.Button(dialog, text="閉じる", command=dialog.destroy).grid(row=9, column=0, sticky="w")
        ttk.Button(dialog, text="確認して戻る", command=confirm, style="Accent.TButton").grid(
            row=9, column=1, sticky="e")
        dialog.bind("<Escape>", lambda _: dialog.destroy())

    def save(self):
        pending = [(i, p) for i, p in enumerate(self.photos) if p.confirmed and p.state == "review"]
        if not pending or self.phase in BUSY:
            return
        if len(pending) == 1:
            target = filedialog.asksaveasfilename(parent=self.root, defaultextension=".json",
                                                  initialfile=pending[0][1].path.stem+"-viewer.json",
                                                  filetypes=[("JSON", "*.json")])
        else:
            target = filedialog.askdirectory(parent=self.root, title="Viewer用JSONの保存先")
        if target:
            self.total, self.done, self.saved = len(pending), 0, 0
            self.start("saving", self.write_batch, pending, Path(target))

    def write_batch(self, pending, target):
        for index, photo in pending:
            try:
                payload = photo.payload()
                payload["source_image"] = photo.path.name
                content = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
                if len(pending) == 1:
                    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=target.parent,
                                                     delete=False) as stream:
                        scratch = Path(stream.name)
                        try:
                            stream.write(content)
                            stream.close()
                            scratch.replace(target)
                        finally:
                            scratch.unlink(missing_ok=True)
                else:
                    stem = photo.path.stem + "-viewer"
                    number = 1
                    while True:
                        path = target / (f"{stem}.json" if number == 1 else f"{stem}-{number}.json")
                        try:
                            with path.open("x", encoding="utf8") as stream:
                                stream.write(content)
                            break
                        except FileExistsError:
                            number += 1
                self.events.put(("saved", index, None))
            except (OSError, ValueError) as exc:
                self.events.put(("save_error", index, f"保存できませんでした。{exc}"))
        self.events.put(("complete", None, None))
