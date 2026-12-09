#!/usr/bin/env python3
"""
Curvature measurement GUI
-------------------------
1. Open an image (jpg / png / webp / bmp / tif).
2. "Calibrate": click two points spanning a known length (default 1 in).
3. "3-point circle": click three points along the curve. The circle through
   them is drawn and its radius / curvature are reported in inches.

Points can be dragged to fine-tune. Mouse wheel zooms, right- or
middle-drag pans. "Record" saves the current result to a table that can be
exported to CSV (handy for a series of images like 0psi ... 50psi).
Calibration is kept when you open the next image (camera setups are usually
the same); re-calibrate whenever you like.

Requires: pip install pillow
"""
import csv
import math
import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

PT_R = 6          # point marker radius (screen px)
GRAB_R = 10       # how close a click must be to grab a point


def circle_from_3(p1, p2, p3):
    """Return (cx, cy, r) of the circle through three points, or None if collinear."""
    (x1, y1), (x2, y2), (x3, y3) = p1, p2, p3
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-9:
        return None
    s1, s2, s3 = x1*x1 + y1*y1, x2*x2 + y2*y2, x3*x3 + y3*y3
    cx = (s1 * (y2 - y3) + s2 * (y3 - y1) + s3 * (y1 - y2)) / d
    cy = (s1 * (x3 - x2) + s2 * (x1 - x3) + s3 * (x2 - x1)) / d
    return cx, cy, math.hypot(x1 - cx, y1 - cy)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Curvature from 3-point circle")
        self.geometry("1200x800")

        self.img = None            # PIL image
        self.tkimg = None
        self.path = None
        self.scale = 1.0           # screen px per image px
        self.off = [0.0, 0.0]      # screen position of image origin
        self.cal_pts = []          # image coords
        self.circ_pts = []
        self.mode = tk.StringVar(value="calibrate")
        self.cal_len = tk.DoubleVar(value=1.0)
        self.cal_unit = tk.StringVar(value="in")
        self.drag = None           # ("cal"/"circ", index)
        self.pan_start = None
        self.records = []

        self._build_ui()
        self.bind("<Key-c>", lambda e: self.mode.set("calibrate"))
        self.bind("<Key-p>", lambda e: self.mode.set("circle"))
        self.bind("<Control-o>", lambda e: self.open_image())
        self.bind("<Key-f>", lambda e: self.fit())

    # ------------------------------------------------------------- UI ----
    def _build_ui(self):
        bar = ttk.Frame(self, padding=4)
        bar.pack(side=tk.TOP, fill=tk.X)
        ttk.Button(bar, text="Open image…", command=self.open_image).pack(side=tk.LEFT)
        ttk.Separator(bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)
        ttk.Radiobutton(bar, text="Calibrate (C)", value="calibrate",
                        variable=self.mode).pack(side=tk.LEFT)
        ttk.Label(bar, text=" length:").pack(side=tk.LEFT)
        e = ttk.Entry(bar, textvariable=self.cal_len, width=6)
        e.pack(side=tk.LEFT)
        e.bind("<Return>", lambda ev: self.redraw())
        ttk.Combobox(bar, textvariable=self.cal_unit, values=["in", "mm", "cm"],
                     width=4, state="readonly").pack(side=tk.LEFT, padx=(2, 0))
        self.cal_unit.trace_add("write", lambda *a: self.redraw())
        ttk.Radiobutton(bar, text="3-point circle (P)", value="circle",
                        variable=self.mode).pack(side=tk.LEFT, padx=(10, 0))
        ttk.Separator(bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)
        ttk.Button(bar, text="Clear circle", command=self.clear_circle).pack(side=tk.LEFT)
        ttk.Button(bar, text="Clear calibration", command=self.clear_cal).pack(side=tk.LEFT)
        ttk.Button(bar, text="Fit (F)", command=self.fit).pack(side=tk.LEFT)

        body = ttk.Frame(self)
        body.pack(fill=tk.BOTH, expand=True)
        self.canvas = tk.Canvas(body, bg="#2b2b2b", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        side = ttk.Frame(body, padding=8, width=300)
        side.pack(side=tk.RIGHT, fill=tk.Y)
        side.pack_propagate(False)
        ttk.Label(side, text="Result", font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
        self.result = tk.StringVar(value="Open an image to start.")
        ttk.Label(side, textvariable=self.result, justify=tk.LEFT,
                  font=("Courier", 11), wraplength=280).pack(anchor="w", pady=(4, 8))

        rf = ttk.Frame(side)
        rf.pack(fill=tk.X)
        ttk.Label(rf, text="Label:").pack(side=tk.LEFT)
        self.label_var = tk.StringVar()
        ttk.Entry(rf, textvariable=self.label_var, width=14).pack(side=tk.LEFT, padx=4)
        ttk.Button(rf, text="Record", command=self.record).pack(side=tk.LEFT)

        cols = ("label", "R", "k")
        self.table = ttk.Treeview(side, columns=cols, show="headings", height=14)
        for c, t, w in [("label", "Label", 100), ("R", "Radius", 80), ("k", "Curvature", 90)]:
            self.table.heading(c, text=t)
            self.table.column(c, width=w, anchor="center")
        self.table.pack(fill=tk.BOTH, expand=True, pady=6)
        bf = ttk.Frame(side)
        bf.pack(fill=tk.X)
        ttk.Button(bf, text="Delete selected", command=self.delete_rows).pack(side=tk.LEFT)
        ttk.Button(bf, text="Export CSV…", command=self.export).pack(side=tk.RIGHT)

        help_txt = ("Left-click: place point\nDrag a point: move it\n"
                    "Wheel: zoom   Right/middle-drag: pan\n"
                    "Tip: zoom in before clicking for accuracy.")
        ttk.Label(side, text=help_txt, foreground="#666", justify=tk.LEFT).pack(anchor="w", pady=(8, 0))

        self.status = tk.StringVar()
        ttk.Label(self, textvariable=self.status, relief=tk.SUNKEN, anchor="w",
                  padding=(6, 2)).pack(side=tk.BOTTOM, fill=tk.X)

        c = self.canvas
        c.bind("<Configure>", lambda e: self.fit() if self.img and not self.tkimg else self.redraw())
        c.bind("<ButtonPress-1>", self.on_down)
        c.bind("<B1-Motion>", self.on_drag)
        c.bind("<ButtonRelease-1>", lambda e: setattr(self, "drag", None))
        for b in ("2", "3"):
            c.bind(f"<ButtonPress-{b}>", self.pan_begin)
            c.bind(f"<B{b}-Motion>", self.pan_move)
        c.bind("<MouseWheel>", self.on_wheel)                       # Windows / macOS
        c.bind("<Button-4>", lambda e: self.zoom_at(e.x, e.y, 1.2))  # Linux
        c.bind("<Button-5>", lambda e: self.zoom_at(e.x, e.y, 1 / 1.2))
        c.bind("<Motion>", self.on_move)
        self.mode.trace_add("write", lambda *a: self.redraw())

    # ------------------------------------------------------- geometry ----
    def to_screen(self, p):
        return p[0] * self.scale + self.off[0], p[1] * self.scale + self.off[1]

    def to_image(self, x, y):
        return (x - self.off[0]) / self.scale, (y - self.off[1]) / self.scale

    def px_per_unit(self):
        if len(self.cal_pts) < 2:
            return None
        try:
            L = float(self.cal_len.get())
        except (tk.TclError, ValueError):
            return None
        d = math.dist(*self.cal_pts)
        return d / L if L > 0 and d > 0 else None

    # ---------------------------------------------------------- image ----
    def open_image(self):
        path = filedialog.askopenfilename(filetypes=[
            ("Images", "*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff"), ("All files", "*.*")])
        if not path:
            return
        try:
            img = Image.open(path)
            img.load()
        except Exception as ex:
            messagebox.showerror("Open image", f"Could not open image:\n{ex}")
            return
        self.img = img.convert("RGB")
        self.path = path
        self.circ_pts = []
        name = os.path.basename(path)
        m = re.search(r"(\d+(?:\.\d+)?)\s*psi", name, re.I)
        self.label_var.set(f"{m.group(1)} psi" if m else os.path.splitext(name)[0])
        self.title(f"Curvature from 3-point circle – {name}")
        if not self.cal_pts:
            self.mode.set("calibrate")
        else:
            self.mode.set("circle")
        self.fit()

    def fit(self):
        if not self.img:
            return
        cw, ch = max(self.canvas.winfo_width(), 50), max(self.canvas.winfo_height(), 50)
        w, h = self.img.size
        self.scale = min(cw / w, ch / h) * 0.97
        self.off = [(cw - w * self.scale) / 2, (ch - h * self.scale) / 2]
        self.redraw()

    def zoom_at(self, x, y, f):
        if not self.img:
            return
        new = min(max(self.scale * f, 0.05), 40)
        f = new / self.scale
        self.off = [x - (x - self.off[0]) * f, y - (y - self.off[1]) * f]
        self.scale = new
        self.redraw()

    def on_wheel(self, e):
        self.zoom_at(e.x, e.y, 1.2 if e.delta > 0 else 1 / 1.2)

    def pan_begin(self, e):
        self.pan_start = (e.x, e.y, *self.off)

    def pan_move(self, e):
        if self.pan_start:
            x0, y0, ox, oy = self.pan_start
            self.off = [ox + e.x - x0, oy + e.y - y0]
            self.redraw()

    # ---------------------------------------------------------- mouse ----
    def hit(self, x, y):
        for kind, pts in (("circ", self.circ_pts), ("cal", self.cal_pts)):
            for i, p in enumerate(pts):
                sx, sy = self.to_screen(p)
                if math.hypot(sx - x, sy - y) <= GRAB_R:
                    return kind, i
        return None

    def on_down(self, e):
        if not self.img:
            return
        h = self.hit(e.x, e.y)
        if h:
            self.drag = h
            return
        p = self.to_image(e.x, e.y)
        if self.mode.get() == "calibrate":
            if len(self.cal_pts) >= 2:
                self.cal_pts = []
            self.cal_pts.append(p)
            if len(self.cal_pts) == 2:
                self.mode.set("circle")          # natural next step
        else:
            if len(self.circ_pts) >= 3:
                self.circ_pts = []
            self.circ_pts.append(p)
        self.redraw()

    def on_drag(self, e):
        if not self.drag:
            return
        kind, i = self.drag
        pts = self.cal_pts if kind == "cal" else self.circ_pts
        pts[i] = self.to_image(e.x, e.y)
        self.redraw()

    def on_move(self, e):
        if not self.img:
            return
        x, y = self.to_image(e.x, e.y)
        self.status.set(f"x = {x:.1f}  y = {y:.1f} px    zoom {self.scale:.2f}×    "
                        f"mode: {'calibrate' if self.mode.get() == 'calibrate' else '3-point circle'}")

    # ---------------------------------------------------------- draw ----
    def redraw(self):
        c = self.canvas
        c.delete("all")
        if not self.img:
            return
        cw, ch = c.winfo_width(), c.winfo_height()
        # render only the visible part of the image (fast at high zoom)
        w, h = self.img.size
        x0, y0 = self.to_image(0, 0)
        x1, y1 = self.to_image(cw, ch)
        ix0, iy0 = max(int(math.floor(x0)), 0), max(int(math.floor(y0)), 0)
        ix1, iy1 = min(int(math.ceil(x1)) + 1, w), min(int(math.ceil(y1)) + 1, h)
        if ix1 > ix0 and iy1 > iy0:
            crop = self.img.crop((ix0, iy0, ix1, iy1))
            sw = max(int(round((ix1 - ix0) * self.scale)), 1)
            sh = max(int(round((iy1 - iy0) * self.scale)), 1)
            resample = Image.NEAREST if self.scale > 3 else Image.BILINEAR
            self.tkimg = ImageTk.PhotoImage(crop.resize((sw, sh), resample))
            sx, sy = self.to_screen((ix0, iy0))
            c.create_image(sx, sy, image=self.tkimg, anchor="nw")

        unit = self.cal_unit.get()
        ppu = self.px_per_unit()
        lines = []

        # calibration line
        if self.cal_pts:
            sp = [self.to_screen(p) for p in self.cal_pts]
            if len(sp) == 2:
                c.create_line(*sp[0], *sp[1], fill="#ff3df5", width=2)
                mx, my = (sp[0][0] + sp[1][0]) / 2, (sp[0][1] + sp[1][1]) / 2
                c.create_text(mx + 8, my - 8, text=f"{self.cal_len.get():g} {unit}",
                              fill="#ff3df5", anchor="sw", font=("TkDefaultFont", 11, "bold"))
            for p in sp:
                self._dot(p, "#ff3df5")
        if ppu:
            lines.append(f"Scale : {ppu:.2f} px/{unit}")
        else:
            lines.append("Scale : not calibrated")

        # circle
        if self.circ_pts:
            sp = [self.to_screen(p) for p in self.circ_pts]
            if len(self.circ_pts) == 3:
                res = circle_from_3(*self.circ_pts)
                if res is None:
                    lines.append("Points are collinear\n(radius = ∞, curvature = 0)")
                    c.create_line(*sp[0], *sp[2], fill="#00e0ff", width=2)
                else:
                    cx, cy, r = res
                    scx, scy = self.to_screen((cx, cy))
                    sr = r * self.scale
                    c.create_oval(scx - sr, scy - sr, scx + sr, scy + sr,
                                  outline="#00e0ff", width=2)
                    c.create_line(scx - 6, scy, scx + 6, scy, fill="#00e0ff")
                    c.create_line(scx, scy - 6, scx, scy + 6, fill="#00e0ff")
                    c.create_line(scx, scy, *sp[1], fill="#00e0ff", dash=(4, 3))
                    lines.append(f"Radius: {r:.1f} px")
                    if ppu:
                        R = r / ppu
                        lines.append(f"Radius: {R:.3f} {unit}")
                        lines.append(f"Curv. : {1 / R:.4f} 1/{unit}")
                    else:
                        lines.append("(calibrate to get real units)")
            else:
                lines.append(f"Circle: {len(self.circ_pts)}/3 points")
            for i, p in enumerate(sp):
                self._dot(p, "#00e0ff", str(i + 1))
        elif ppu:
            lines.append("Click 3 points on the curve.")

        if not self.cal_pts and self.mode.get() == "calibrate":
            lines.append(f"Click both ends of a {self.cal_len.get():g} {unit} line.")
        self.result.set("\n".join(lines))

    def _dot(self, p, color, label=None):
        x, y = p
        self.canvas.create_oval(x - PT_R, y - PT_R, x + PT_R, y + PT_R,
                                outline=color, width=2)
        self.canvas.create_line(x - 2, y, x + 2, y, fill=color)
        if label:
            self.canvas.create_text(x + PT_R + 3, y - PT_R - 3, text=label, fill=color,
                                    anchor="sw", font=("TkDefaultFont", 10, "bold"))

    # -------------------------------------------------------- results ----
    def current(self):
        if len(self.circ_pts) != 3:
            return None
        res = circle_from_3(*self.circ_pts)
        ppu = self.px_per_unit()
        if ppu is None:
            return None
        if res is None:
            return dict(R=math.inf, k=0.0, r_px=math.inf, ppu=ppu)
        r = res[2]
        return dict(R=r / ppu, k=ppu / r, r_px=r, ppu=ppu)

    def record(self):
        cur = self.current()
        if not cur:
            messagebox.showinfo("Record", "Calibrate and place 3 circle points first.")
            return
        unit = self.cal_unit.get()
        row = dict(label=self.label_var.get(), file=os.path.basename(self.path or ""),
                   radius=cur["R"], curvature=cur["k"], radius_px=cur["r_px"],
                   px_per_unit=cur["ppu"], unit=unit,
                   points=";".join(f"{x:.1f},{y:.1f}" for x, y in self.circ_pts))
        self.records.append(row)
        self.table.insert("", tk.END, values=(row["label"], f"{row['radius']:.3f} {unit}",
                                               f"{row['curvature']:.4f} 1/{unit}"))

    def delete_rows(self):
        items = self.table.get_children()
        for it in self.table.selection():
            idx = items.index(it)
            self.table.delete(it)
            self.records[idx] = None
        self.records = [r for r in self.records if r is not None]

    def export(self):
        if not self.records:
            messagebox.showinfo("Export", "Nothing recorded yet.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                            filetypes=[("CSV", "*.csv")],
                                            initialfile="curvature_results.csv")
        if not path:
            return
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(self.records[0]))
            w.writeheader()
            w.writerows(self.records)
        self.status.set(f"Saved {len(self.records)} rows to {path}")

    def clear_circle(self):
        self.circ_pts = []
        self.mode.set("circle")
        self.redraw()

    def clear_cal(self):
        self.cal_pts = []
        self.mode.set("calibrate")
        self.redraw()


if __name__ == "__main__":
    App().mainloop()
