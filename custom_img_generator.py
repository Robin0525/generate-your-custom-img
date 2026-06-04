import os
import platform
import math
import csv
import json
import re
import tkinter as tk
from tkinter import ttk, filedialog, colorchooser, messagebox, simpledialog
from PIL import Image, ImageDraw, ImageFont, ImageTk, ImageColor

try:
    from fontTools.ttLib import TTFont  # type: ignore
    HAS_FONTTOOLS = True
except Exception:
    HAS_FONTTOOLS = False


def scan_system_fonts():
    font_dirs = []
    sys_name = platform.system()

    if sys_name == "Windows":
        # 1. 系统字体目录
        windir = os.environ.get("WINDIR", r"C:\Windows")
        font_dirs.append(os.path.join(windir, "Fonts"))

        # 2. 当前用户字体目录
        local_appdata = os.environ.get("LOCALAPPDATA")
        if local_appdata:
            user_font_dir = os.path.join(local_appdata, "Microsoft", "Windows", "Fonts")
            font_dirs.append(user_font_dir)

    elif sys_name == "Darwin":
        font_dirs.extend([
            "/System/Library/Fonts",
            "/Library/Fonts",
            os.path.expanduser("~/Library/Fonts"),
        ])
    else:
        font_dirs.extend([
            "/usr/share/fonts",
            "/usr/local/share/fonts",
            os.path.expanduser("~/.fonts"),
        ])

    font_map = {}
    exts = (".ttf", ".otf", ".ttc")

    for fdir in font_dirs:
        if not os.path.isdir(fdir):
            continue
        for root, _, files in os.walk(fdir):
            for fname in files:
                if not fname.lower().endswith(exts):
                    continue
                path = os.path.join(root, fname)

                display_name = None
                if HAS_FONTTOOLS:
                    try:
                        # 对 .ttc 只读取第 0 个 face
                        font = TTFont(path, lazy=True, fontNumber=0 if path.lower().endswith(".ttc") else None)
                        name_table = font.get("name")
                        full_name = None
                        family_name = None
                        if name_table:
                            for record in name_table.names:
                                try:
                                    value = record.toUnicode()
                                except Exception:
                                    try:
                                        value = record.string.decode(errors="ignore")
                                    except Exception:
                                        continue

                                if record.nameID == 4 and not full_name:
                                    full_name = value
                                elif record.nameID == 1 and not family_name:
                                    family_name = value
                        display_name = full_name or family_name
                        font.close()
                    except Exception:
                        display_name = None

                if not display_name:
                    display_name = os.path.splitext(fname)[0]

                if display_name in font_map:
                    if font_map[display_name] != path:
                        alt_name = f"{display_name} ({os.path.basename(path)})"
                        if alt_name not in font_map:
                            display_name = alt_name

                font_map[display_name] = path

    return font_map


FONT_MAP = scan_system_fonts()
FONT_NAMES = sorted(FONT_MAP.keys())


def get_default_config_path():
    try:
        base_dir = os.path.dirname(os.path.abspath(__file__))
    except Exception:
        base_dir = os.getcwd()
    return os.path.join(base_dir, "default_params.json")


DEFAULT_CONFIG_PATH = get_default_config_path()


def alpha_composite_at(base, layer, x, y):
    base_w, base_h = base.size
    tmp = Image.new("RGBA", (base_w, base_h), (0, 0, 0, 0))
    tmp.paste(layer, (int(x), int(y)), layer)
    return Image.alpha_composite(base, tmp)


def paste_with_rotation(base, src, angle_deg, anchor_x, anchor_y, target_x, target_y):
    w, h = src.size
    cx, cy = w / 2.0, h / 2.0
    theta = math.radians(angle_deg)

    base_w, base_h = base.size

    if angle_deg != 0:
        rotated = src.rotate(angle_deg, resample=Image.BICUBIC, expand=True)
        W2, H2 = rotated.size

        dx = anchor_x - cx
        dy = anchor_y - cy

        dxp = dx * math.cos(theta) - dy * math.sin(theta)
        dyp = dx * math.sin(theta) + dy * math.cos(theta)

        anchor_rx = dxp + W2 / 2.0
        anchor_ry = dyp + H2 / 2.0

        paste_x = target_x - anchor_rx
        paste_y = target_y - anchor_ry

        tmp = Image.new("RGBA", (base_w, base_h), (0, 0, 0, 0))
        tmp.paste(rotated, (int(paste_x), int(paste_y)), rotated)
        return Image.alpha_composite(base, tmp)
    else:
        paste_x = target_x - anchor_x
        paste_y = target_y - anchor_y
        tmp = Image.new("RGBA", (base_w, base_h), (0, 0, 0, 0))
        tmp.paste(src, (int(paste_x), int(paste_y)), src)
        return Image.alpha_composite(base, tmp)


def break_lines_balanced(text, font, slot_width, max_lines, draw_measure):
    text_norm = " ".join(text.replace("\n", " ").split())
    if not text_norm:
        return []

    words = text_norm.split(" ")
    n = len(words)

    word_widths = []
    for w in words:
        bbox = draw_measure.textbbox((0, 0), w, font=font)
        word_widths.append(bbox[2] - bbox[0])

    sbbox = draw_measure.textbbox((0, 0), " ", font=font)
    space_w = sbbox[2] - sbbox[0]

    prefix = [0]
    for w in word_widths:
        prefix.append(prefix[-1] + w)

    def line_width(i, j):
        if i > j:
            return 0
        total = prefix[j + 1] - prefix[i]
        spaces = j - i
        return total + spaces * space_w

    lines_greedy = []
    cur_start = 0
    cur_width = 0
    for i in range(n):
        w = word_widths[i]
        add_space = 0 if i == cur_start else space_w
        if cur_width + add_space + w <= slot_width:
            cur_width += add_space + w
        else:
            if w > slot_width:
                return None
            lines_greedy.append((cur_start, i - 1))
            cur_start = i
            cur_width = w
    lines_greedy.append((cur_start, n - 1))

    L_min = len(lines_greedy)
    if L_min > max_lines:
        return None

    if L_min == 1:
        return [text_norm]

    L = L_min
    total_width = line_width(0, n - 1)
    ideal = total_width / L

    INF = 1e30
    dp = [[INF] * (L + 1) for _ in range(n + 1)]
    parent = [[-1] * (L + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0

    for i in range(1, n + 1):
        for k in range(1, L + 1):
            for j in range(k - 1, i):
                w = line_width(j, i - 1)
                if w > slot_width:
                    continue
                if dp[j][k - 1] >= INF:
                    continue
                cost_line = (w - ideal) ** 2
                cost = dp[j][k - 1] + cost_line
                if cost < dp[i][k]:
                    dp[i][k] = cost
                    parent[i][k] = j

    if dp[n][L] >= INF:
        result = []
        for (a, b) in lines_greedy:
            line = " ".join(words[a:b + 1])
            result.append(line)
        return result

    lines_ranges = []
    i = n
    k = L
    while k > 0:
        j = parent[i][k]
        if j < 0:
            result = []
            for (a, b) in lines_greedy:
                line = " ".join(words[a:b + 1])
                result.append(line)
            return result
        lines_ranges.append((j, i - 1))
        i = j
        k -= 1
    lines_ranges.reverse()

    result = []
    for (a, b) in lines_ranges:
        result.append(" ".join(words[a:b + 1]))
    return result


def layout_text_in_slot(
    text, font_path, max_font_size, slot_width, slot_height, max_lines,
    align, color, stroke_color, stroke_width, draw_measure,
    line_spacing_offset=0
):
    if max_font_size <= 0 or slot_width <= 0 or slot_height <= 0 or max_lines <= 0:
        return None

    min_font_size = 6

    for font_size in range(max_font_size, min_font_size - 1, -1):
        if font_path and os.path.isfile(font_path):
            try:
                font = ImageFont.truetype(font_path, font_size)
            except Exception:
                font = ImageFont.load_default()
        else:
            try:
                font = ImageFont.truetype("arial.ttf", font_size)
            except Exception:
                font = ImageFont.load_default()

        lines = break_lines_balanced(text, font, slot_width, max_lines, draw_measure)
        if lines is None or not lines:
            continue

        n_lines = len(lines)
        ascent, descent = font.getmetrics()
        line_height = ascent + descent

        if n_lines == 1:
            leading = 0
        else:
            natural_leading = int(line_height * 0.2) + line_spacing_offset
            H_natural = n_lines * line_height + (n_lines - 1) * natural_leading
            
            if H_natural <= slot_height:
                leading = natural_leading
            else:
                min_height = n_lines * line_height
                if min_height > slot_height:
                    continue
                calc_leading = (slot_height - n_lines * line_height) // (n_lines - 1)
                leading = calc_leading
                
        line_metrics = []
        block_left = None
        block_right = None

        sw = stroke_width if stroke_width > 0 else 0

        for s in lines:
            bbox = draw_measure.textbbox((0, 0), s, font=font, stroke_width=sw)
            x0, y0, x1, y1 = bbox
            line_metrics.append((s, x0, x1, y0, y1))
            if block_left is None or x0 < block_left:
                block_left = x0
            if block_right is None or x1 > block_right:
                block_right = x1

        if block_left is None or block_right is None:
            continue

        block_w = block_right - block_left

        global_top = None
        global_bottom = None

        for i, (s, x0, x1, y0, y1) in enumerate(line_metrics):
            baseline_y = i * (line_height + leading) + ascent
            top_i = (baseline_y - ascent) + y0
            bottom_i = (baseline_y - ascent) + y1

            if global_top is None or top_i < global_top:
                global_top = top_i
            if global_bottom is None or bottom_i > global_bottom:
                global_bottom = bottom_i

        block_h_real = global_bottom - global_top

        padding_x = max(20, sw + 20)
        padding_y = max(1, sw + 1)

        full_w = int(math.ceil(block_w + 2 * padding_x))
        full_h = int(math.ceil(block_h_real + 2 * padding_y))

        if full_w <= 0 or full_h <= 0:
            continue

        text_img = Image.new("RGBA", (full_w, full_h), (0, 0, 0, 0))
        draw_text = ImageDraw.Draw(text_img)

        for i, (line_text, x0, x1, y0, y1) in enumerate(line_metrics):
            baseline_y = i * (line_height + leading) + ascent

            if align == "left":
                x_line = padding_x - block_left
            elif align == "right":
                x_line = padding_x + (block_w - (x1 - block_left))
            else:
                line_center_norm = ((x0 + x1) / 2.0) - block_left
                x_line = padding_x + (block_w / 2.0 - line_center_norm)

            y_draw = padding_y + (baseline_y - ascent - global_top)

            draw_text.text(
                (x_line, y_draw),
                line_text,
                fill=color,
                font=font,
                stroke_width=sw,
                stroke_fill=stroke_color if sw > 0 else None
            )

        if align == "left":
            anchor_x_local = float(padding_x)
        elif align == "right":
            anchor_x_local = float(full_w - padding_x)
        else:
            anchor_x_local = float(full_w / 2.0)

        baseline0_local = padding_y + (ascent - ascent - global_top)
        anchor_y_local = float(baseline0_local)

        return text_img, anchor_x_local, anchor_y_local, float(block_h_real), float(ascent)

    return None


def generate_image(width, height,
                   canvas_enabled, canvas_color,
                   show_center_lines, show_bleed_lines, bleed_margin,
                   image_layers, text_layers,
                   is_preview=False):
    if canvas_enabled:
        try:
            rgb = ImageColor.getrgb(canvas_color)
        except Exception:
            rgb = (255, 255, 255)
        base = Image.new("RGBA", (width, height), (rgb[0], rgb[1], rgb[2], 255))
    else:
        base = Image.new("RGBA", (width, height), (0, 0, 0, 0))

    for layer in image_layers:
        if not layer.get("visible", True):
            continue

        img_obj = layer.get("image")
        scale = int(layer.get("scale", 100))
        opacity = int(layer.get("opacity", 100))
        x = int(layer.get("x", 0))
        y = int(layer.get("y", 0))
        angle = int(layer.get("angle", 0))

        slot_enabled = bool(layer.get("slot_enabled", False))
        slot_w = int(layer.get("slot_width", 0))
        slot_h = int(layer.get("slot_height", 0))

        opacity = max(0, min(100, opacity))

        if slot_enabled and slot_w > 0 and slot_h > 0:
            base_w = max(1, int(slot_w * scale / 100))
            base_h = max(1, int(slot_h * scale / 100))

            if img_obj is not None:
                p_rgba = img_obj.convert("RGBA")
                p_rgba = p_rgba.resize((base_w, base_h), Image.LANCZOS)

                if opacity < 100:
                    r, g, b, a = p_rgba.split()
                    a = a.point(lambda v: int(v * opacity / 100))
                    p_rgba = Image.merge("RGBA", (r, g, b, a))
            else:
                if not is_preview:
                    continue
                r, g, b = (255, 192, 203)
                alpha = int(255 * opacity / 100)
                p_rgba = Image.new("RGBA", (base_w, base_h), (r, g, b, alpha))

            anchor_x_local = base_w / 2.0
            anchor_y_local = base_h / 2.0
            target_x = x + base_w / 2.0
            target_y = y + base_h / 2.0

            base = paste_with_rotation(
                base, p_rgba, angle,
                anchor_x=anchor_x_local,
                anchor_y=anchor_y_local,
                target_x=target_x,
                target_y=target_y,
            )

        else:
            if img_obj is None:
                continue

            p_rgba = img_obj.convert("RGBA")
            w0, h0 = p_rgba.size
            new_w = max(1, int(w0 * scale / 100))
            new_h = max(1, int(h0 * scale / 100))
            p_rgba = p_rgba.resize((new_w, new_h), Image.LANCZOS)

            if opacity < 100:
                r, g, b, a = p_rgba.split()
                a = a.point(lambda v: int(v * opacity / 100))
                p_rgba = Image.merge("RGBA", (r, g, b, a))

            cx = new_w / 2.0
            cy = new_h / 2.0
            target_x = x + cx
            target_y = y + cy

            base = paste_with_rotation(
                base, p_rgba, angle,
                anchor_x=cx,
                anchor_y=cy,
                target_x=target_x,
                target_y=target_y,
            )

    draw_measure = ImageDraw.Draw(base)

    for layer in text_layers:
        if not layer.get("visible", True):
            continue

        text = layer.get("text", "")
        if not text:
            continue

        max_font_size = max(1, int(layer.get("font_size", 40)))
        font_path = layer.get("font_path")
        color = layer.get("color", "#000000")
        stroke_color = layer.get("stroke_color", "#000000")
        stroke_width = int(layer.get("stroke_width", 0))

        x_world = int(layer.get("x", 0))
        y_world = int(layer.get("y", 0))
        align = layer.get("align", "center").lower()
        angle = int(layer.get("angle", 0))

        slot_enabled = bool(layer.get("slot_enabled", False))
        slot_w = int(layer.get("slot_width", 0))
        slot_h = int(layer.get("slot_height", 0))
        max_lines = int(layer.get("max_lines", 0))
        line_spacing_offset = int(layer.get("line_spacing", 0))

        if is_preview and slot_enabled and slot_w > 0 and slot_h > 0:
            sx0 = x_world
            sy0 = y_world
            sx1 = sx0 + slot_w
            sy1 = sy0 + slot_h
            draw_slot = ImageDraw.Draw(base)
            draw_slot.rectangle(
                [sx0, sy0, sx1, sy1],
                outline=(255, 192, 203, 200),
                fill=(255, 192, 203, 60)
            )

        if slot_enabled and slot_w > 0 and slot_h > 0 and max_lines > 0:
            res = layout_text_in_slot(
                text, font_path, max_font_size,
                slot_w, slot_h, max_lines,
                align, color, stroke_color, stroke_width,
                draw_measure,
                line_spacing_offset=line_spacing_offset
            )
            if res is not None:
                text_img, anchor_x_local, anchor_y_local, block_h, ascent = res

                top_offset = max(0.0, (slot_h - block_h) / 2.0)
                world_block_top_y = y_world + top_offset
                target_y = world_block_top_y + anchor_y_local

                if align == "left":
                    target_x = x_world
                elif align == "right":
                    target_x = x_world + slot_w
                else:
                    target_x = x_world + slot_w / 2.0

                base = paste_with_rotation(
                    base, text_img, angle,
                    anchor_x=anchor_x_local,
                    anchor_y=anchor_y_local,
                    target_x=target_x,
                    target_y=target_y
                )
                continue

        if font_path and os.path.isfile(font_path):
            try:
                font = ImageFont.truetype(font_path, max_font_size)
            except Exception:
                font = ImageFont.load_default()
        else:
            try:
                font = ImageFont.truetype("arial.ttf", max_font_size)
            except Exception:
                font = ImageFont.load_default()

        lines = text.split("\n")
        if not lines:
            continue

        ascent, descent = font.getmetrics()
        line_height = ascent + descent
        leading = int(line_height * 0.2) + line_spacing_offset

        line_metrics = []
        block_left = None
        block_right = None
        sw = stroke_width if stroke_width > 0 else 0

        for s in lines:
            bbox = draw_measure.textbbox(
                (0, 0), s, font=font, stroke_width=sw
            )
            x0, y0, x1, y1 = bbox
            line_metrics.append((s, x0, x1, y0, y1))
            if block_left is None or x0 < block_left:
                block_left = x0
            if block_right is None or x1 > block_right:
                block_right = x1

        if block_left is None or block_right is None:
            continue

        block_w = block_right - block_left
        
        global_top = None
        global_bottom = None

        for i, (s, x0, x1, y0, y1) in enumerate(line_metrics):
            baseline_y = i * (line_height + leading) + ascent
            top_i = (baseline_y - ascent) + y0
            bottom_i = (baseline_y - ascent) + y1
            if global_top is None or top_i < global_top:
                global_top = top_i
            if global_bottom is None or bottom_i > global_bottom:
                global_bottom = bottom_i

        block_h_real = global_bottom - global_top

        padding_x = max(20, sw + 20)
        padding_y = max(1, sw + 1)

        full_w = int(math.ceil(block_w + 2 * padding_x))
        full_h = int(math.ceil(block_h_real + 2 * padding_y))

        if full_w <= 0 or full_h <= 0:
            continue

        text_img = Image.new("RGBA", (full_w, full_h), (0, 0, 0, 0))
        draw_text = ImageDraw.Draw(text_img)

        for i, (line_text, x0, x1, y0, y1) in enumerate(line_metrics):
            baseline_y = i * (line_height + leading) + ascent

            if align == "left":
                x_line = padding_x - block_left
            elif align == "right":
                x_line = padding_x + (block_w - (x1 - block_left))
            else:
                line_center_norm = ((x0 + x1) / 2.0) - block_left
                x_line = padding_x + (block_w / 2.0 - line_center_norm)

            y_draw = padding_y + (baseline_y - ascent - global_top)

            draw_text.text(
                (x_line, y_draw),
                line_text,
                fill=color,
                font=font,
                stroke_width=sw,
                stroke_fill=stroke_color if sw > 0 else None
            )

        if align == "left":
            anchor_x_local = float(padding_x)
        elif align == "right":
            anchor_x_local = float(full_w - padding_x)
        else:
            anchor_x_local = float(full_w / 2.0)

        baseline0_local = padding_y + (ascent - ascent - global_top) 
        anchor_y_local = float(baseline0_local)

        base = paste_with_rotation(
            base, text_img, angle,
            anchor_x=anchor_x_local,
            anchor_y=anchor_y_local,
            target_x=x_world,
            target_y=y_world
        )

    if is_preview:
        draw_guides = ImageDraw.Draw(base)
        if show_center_lines:
            draw_guides.line([(width / 2, 0), (width / 2, height)],
                             fill=(128, 200, 255, 160), width=1)
            draw_guides.line([(0, height / 2), (width, height / 2)],
                             fill=(128, 200, 255, 160), width=1)
        if show_bleed_lines and bleed_margin > 0:
            x0 = bleed_margin
            y0 = bleed_margin
            x1 = width - bleed_margin
            y1 = height - bleed_margin
            if x1 > x0 and y1 > y0:
                draw_guides.rectangle([x0, y0, x1, y1],
                                      outline=(255, 160, 160, 160), width=1)

    return base

class AutoCompleteFontBox(ttk.Entry):
    def __init__(self, master, textvariable, font_list, width=15, **kwargs):
        super().__init__(master, textvariable=textvariable, width=width, **kwargs)
        self.font_list = sorted(font_list)
        self._popup = None
        self._listbox = None

        self.bind("<KeyRelease>", self._on_key_release)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Down>", self._on_down_key)
        self.bind("<Button-1>", self._on_click_inside)

    def _create_popup(self):
        if self._popup is not None:
            return
        self._popup = tk.Toplevel(self)
        self._popup.wm_overrideredirect(True)
        self._popup.attributes("-topmost", True)
        self._listbox = tk.Listbox(self._popup, height=8)
        self._listbox.pack(fill="both", expand=True)
        self._listbox.bind("<ButtonRelease-1>", self._on_listbox_click)
        self._listbox.bind("<Return>", self._on_listbox_return)
        self._listbox.bind("<Escape>", lambda e: self.hide_popup())

    def show_popup(self):
        if not self.font_list:
            return
        self._create_popup()
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height()
        w = self.winfo_width()
        self._popup.geometry(f"{w}x180+{x}+{y}")
        self._popup.deiconify()
        self._popup.lift()

    def hide_popup(self):
        if self._popup is not None:
            self._popup.withdraw()

    def _update_list(self, pattern: str):
        if self._listbox is None:
            return
        self._listbox.delete(0, "end")
        patt = pattern.lower()
        for name in self.font_list:
            if patt in name.lower():
                self._listbox.insert("end", name)

        if self._listbox.size() == 0:
            self.hide_popup()
        else:
            self.show_popup()
            self._listbox.selection_clear(0, "end")
            self._listbox.selection_set(0)
            self._listbox.activate(0)

    def _on_key_release(self, event):
        if event.keysym in ("Up", "Down", "Return", "Escape", "Tab"):
            return
        text = self.get().strip()
        if text:
            self._update_list(text)
        else:
            self._update_list("")
        self.focus_set()
        self.icursor("end")

    def _on_down_key(self, event):
        if self._popup is None or not self._popup.winfo_viewable():
            self._update_list(self.get().strip())
        if self._listbox is not None and self._listbox.size() > 0:
            self._listbox.focus_set()
            self._listbox.selection_clear(0, "end")
            self._listbox.selection_set(0)
            self._listbox.activate(0)
        return "break"

    def _on_focus_out(self, event):
        self.after(150, self._hide_if_focus_outside)

    def _hide_if_focus_outside(self):
        if self._popup is None:
            return
        focus_widget = self.focus_get()
        if focus_widget not in (self, self._listbox):
            self.hide_popup()

    def _on_click_inside(self, event):
        self.after(1, lambda: self._update_list(self.get().strip()))

    def _on_listbox_click(self, event):
        self._select_from_listbox()

    def _on_listbox_return(self, event):
        self._select_from_listbox()
        return "break"

    def _select_from_listbox(self):
        if self._listbox is None:
            return
        selection = self._listbox.curselection()
        if not selection:
            return
        value = self._listbox.get(selection[0])
        self.delete(0, "end")
        self.insert(0, value)
        self.hide_popup()
        self.focus_set()


class DynamicImageGeneratorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("定制化图片生成器v1.62 -by RobinMoore")

        self.style = ttk.Style(self.root)
        self.style.configure("GeneratePng.TButton", foreground="black", background="#2ab308")        
        self.style.configure("SaveDefault.TButton", foreground="black", background="#17a2b8")
        self.style.configure("RestoreDefault.TButton", foreground="black", background="#ff9800")
        self.style.configure("BatchExport.TButton", foreground="black", background="#e040fb")

        self.width_var = tk.StringVar(value="1200")
        self.height_var = tk.StringVar(value="800")
        self.canvas_enabled_var = tk.BooleanVar(value=True)
        self.canvas_color = "#FFFFFF"

        self.show_center_var = tk.BooleanVar(value=True)
        self.show_bleed_var = tk.BooleanVar(value=False)
        self.bleed_margin_var = tk.StringVar(value="50")
        
        # 新增：导出旋转
        self.export_rotation_var = tk.StringVar(value="0度")

        self.image_layers = []
        self.text_layers = []

        self.font_combos = []

        self.csv_rows = None
        self.csv_status_label = None

        self.current_pil_image = None
        self.preview_tk_image = None

        self.font_preview_tk_image = None
        self.font_preview_label = None

        self.preview_base_size = 500
        self.preview_zoom = 1.0
        self.preview_offset_x = 0
        self.preview_offset_y = 0
        self._need_center_preview = True

        self._drag_start_x = None
        self._drag_start_y = None
        self._drag_origin_offset_x = None
        self._drag_origin_offset_y = None

        self.global_image_batch_folder = None
        self.global_image_batch_files = []
        self.global_batch_label = None

        self.create_widgets()
        self.load_default_config(silent=True)
        self.update_preview()

    def serialize_config(self):
        try:
            width = int(self.width_var.get())
        except ValueError:
            width = 1200
        try:
            height = int(self.height_var.get())
        except ValueError:
            height = 800
        try:
            bleed_margin = int(self.bleed_margin_var.get())
        except ValueError:
            bleed_margin = 0

        canvas_cfg = {
            "width": width,
            "height": height,
            "canvas_enabled": self.canvas_enabled_var.get(),
            "canvas_color": self.canvas_color,
            "show_center": self.show_center_var.get(),
            "show_bleed": self.show_bleed_var.get(),
            "bleed_margin": bleed_margin,
            "export_rotation": self.export_rotation_var.get(), # 保存旋转配置
        }

        text_cfg = []
        for l in self.text_layers:
            try:
                size = int(l["size_var"].get())
            except ValueError:
                size = 40
            try:
                x = int(l["x_var"].get())
            except ValueError:
                x = 0
            try:
                y = int(l["y_var"].get())
            except ValueError:
                y = 0
            try:
                angle = int(l["angle_var"].get())
            except ValueError:
                angle = 0
            try:
                stroke_width = int(l["stroke_width_var"].get())
            except ValueError:
                stroke_width = 0
            try:
                slot_w = int(l["slot_w_var"].get())
            except ValueError:
                slot_w = 0
            try:
                slot_h = int(l["slot_h_var"].get())
            except ValueError:
                slot_h = 0
            try:
                max_lines = int(l["max_lines_var"].get())
            except ValueError:
                max_lines = 0
            try:
                line_spacing = int(l["line_spacing_var"].get())
            except ValueError:
                line_spacing = 0

            text_cfg.append({
                "visible": l["visible_var"].get(),
                "text": l["text_var"].get(),
                "font_name": l["font_var"].get(),
                "font_size": size,
                "align": l["align_var"].get(),
                "x": x,
                "y": y,
                "angle": angle,
                "color": l["color"],
                "stroke_color": l["stroke_color"],
                "stroke_width": stroke_width,
                "slot_enabled": l["slot_enable_var"].get(),
                "slot_width": slot_w,
                "slot_height": slot_h,
                "max_lines": max_lines,
                "line_spacing": line_spacing,
            })

        image_cfg = []
        for l in self.image_layers:
            try:
                scale = int(l["scale_var"].get())
            except ValueError:
                scale = 100
            try:
                opacity = int(l["opacity_var"].get())
            except ValueError:
                opacity = 100
            try:
                x = int(l["x_var"].get())
            except ValueError:
                x = 0
            try:
                y = int(l["y_var"].get())
            except ValueError:
                y = 0
            try:
                angle = int(l["angle_var"].get())
            except ValueError:
                angle = 0
            try:
                slot_w = int(l["slot_w_var"].get())
            except ValueError:
                slot_w = 0
            try:
                slot_h = int(l["slot_h_var"].get())
            except ValueError:
                slot_h = 0

            image_cfg.append({
                "visible": l["visible_var"].get(),
                "image_path": l.get("image_path"),
                "scale": scale,
                "opacity": opacity,
                "x": x,
                "y": y,
                "angle": angle,
                "slot_enabled": l["slot_enable_var"].get(),
                "slot_width": slot_w,
                "slot_height": slot_h,
                "batch_folder": l.get("batch_folder"),
            })

        return {
            "canvas": canvas_cfg,
            "text_layers": text_cfg,
            "image_layers": image_cfg,
            "global_image_batch_folder": self.global_image_batch_folder,
        }

    def apply_config(self, cfg):
        if not isinstance(cfg, dict):
            return

        canvas_cfg = cfg.get("canvas", {})

        width = canvas_cfg.get("width", 1200)
        height = canvas_cfg.get("height", 800)
        self.width_var.set(str(width))
        self.height_var.set(str(height))

        self.canvas_enabled_var.set(bool(canvas_cfg.get("canvas_enabled", True)))
        self.canvas_color = canvas_cfg.get("canvas_color", "#FFFFFF")
        self.canvas_color_label.configure(bg=self.canvas_color)
        self.show_center_var.set(bool(canvas_cfg.get("show_center", True)))
        self.show_bleed_var.set(bool(canvas_cfg.get("show_bleed", False)))
        self.bleed_margin_var.set(str(canvas_cfg.get("bleed_margin", 20)))
        
        self.export_rotation_var.set(canvas_cfg.get("export_rotation", "0度"))

        self.global_image_batch_folder = cfg.get("global_image_batch_folder")
        self.reload_global_batch_files()

        while self.text_layers:
            self.remove_text_layer(self.text_layers[-1])

        for t_cfg in cfg.get("text_layers", []):
            self._create_text_layer_from_config(t_cfg)

        while self.image_layers:
            self.remove_image_layer(self.image_layers[-1])

        for i_cfg in cfg.get("image_layers", []):
            self._create_image_layer_from_config(i_cfg)

        self.update_preview()

    def _create_text_layer_from_config(self, t_cfg):
        self.add_text_layer()
        layer = self.text_layers[-1]

        layer["visible_var"].set(bool(t_cfg.get("visible", True)))
        layer["text_var"].set(t_cfg.get("text", ""))

        font_name = t_cfg.get("font_name", "")
        if font_name and font_name in FONT_MAP:
            layer["font_var"].set(font_name)

        layer["size_var"].set(str(t_cfg.get("font_size", 40)))
        layer["align_var"].set(t_cfg.get("align", "center"))
        layer["x_var"].set(str(t_cfg.get("x", 0)))
        layer["y_var"].set(str(t_cfg.get("y", 0)))
        layer["angle_var"].set(str(t_cfg.get("angle", 0)))

        color = t_cfg.get("color", "#000000")
        stroke_color = t_cfg.get("stroke_color", "#000000")
        stroke_width = t_cfg.get("stroke_width", 0)

        layer["color"] = color
        layer["color_label"].configure(bg=color)
        layer["stroke_color"] = stroke_color
        layer["stroke_color_label"].configure(bg=stroke_color)
        layer["stroke_width_var"].set(str(stroke_width))

        layer["slot_enable_var"].set(bool(t_cfg.get("slot_enabled", False)))
        layer["slot_w_var"].set(str(t_cfg.get("slot_width", 0)))
        layer["slot_h_var"].set(str(t_cfg.get("slot_height", 0)))
        layer["max_lines_var"].set(str(t_cfg.get("max_lines", 0)))
        layer["line_spacing_var"].set(str(t_cfg.get("line_spacing", 0)))

    def _create_image_layer_from_config(self, i_cfg):
        self.add_image_layer()
        layer = self.image_layers[-1]

        layer["visible_var"].set(bool(i_cfg.get("visible", True)))

        image_path = i_cfg.get("image_path")
        if image_path and os.path.isfile(image_path):
            try:
                img = Image.open(image_path)
                layer["image"] = img
                layer["image_path"] = image_path
                w, h = img.size
                layer["image_label"].configure(
                    text=f"{os.path.basename(image_path)} ({w}x{h})"
                )
            except Exception:
                layer["image"] = None
                layer["image_path"] = None
                layer["image_label"].configure(text="未选择")
        else:
            layer["image"] = None
            layer["image_path"] = None
            layer["image_label"].configure(text="未选择")

        layer["scale_var"].set(str(i_cfg.get("scale", 100)))
        layer["opacity_var"].set(str(i_cfg.get("opacity", 100)))
        layer["x_var"].set(str(i_cfg.get("x", 0)))
        layer["y_var"].set(str(i_cfg.get("y", 0)))
        layer["angle_var"].set(str(i_cfg.get("angle", 0)))

        layer["slot_enable_var"].set(bool(i_cfg.get("slot_enabled", False)))
        layer["slot_w_var"].set(str(i_cfg.get("slot_width", 0)))
        layer["slot_h_var"].set(str(i_cfg.get("slot_height", 0)))

        batch_folder = i_cfg.get("batch_folder")
        layer["batch_folder"] = None
        layer["batch_files"] = []
        if batch_folder and os.path.isdir(batch_folder):
            layer["batch_folder"] = batch_folder
            layer["batch_files"] = self._load_image_files_from_folder(batch_folder)
            bn = os.path.basename(batch_folder)
            layer["batch_label"].configure(text=f"{bn}({len(layer['batch_files'])}图)")
        else:
            layer["batch_label"].configure(text="未设置")

    def save_default_config(self):
        cfg = self.serialize_config()
        try:
            with open(DEFAULT_CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            messagebox.showinfo("保存成功", f"已保存为默认参数：\n{DEFAULT_CONFIG_PATH}")
        except Exception as e:
            messagebox.showerror("错误", f"保存默认参数失败：\n{e}")

    def load_default_config(self, silent=False):
        if not os.path.isfile(DEFAULT_CONFIG_PATH):
            if not silent:
                messagebox.showwarning("提示", "未找到默认参数文件。请先保存默认参数。")
            return
        try:
            with open(DEFAULT_CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception as e:
            if not silent:
                messagebox.showerror("错误", f"读取默认参数失败：\n{e}")
            return

        self.apply_config(cfg)
        if not silent:
            messagebox.showinfo("完成", "已恢复默认参数。")

    def export_config(self):
        cfg = self.serialize_config()
        path = filedialog.asksaveasfilename(
            title="导出参数为...",
            defaultextension=".json",
            filetypes=[("JSON 文件", "*.json"), ("所有文件", "*.*")]
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            messagebox.showinfo("导出成功", f"已导出参数到：\n{path}")
        except Exception as e:
            messagebox.showerror("错误", f"导出参数失败：\n{e}")

    def import_config(self):
        path = filedialog.askopenfilename(
            title="加载参数配置",
            filetypes=[("JSON 文件", "*.json"), ("所有文件", "*.*")]
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception as e:
            messagebox.showerror("错误", f"读取配置失败：\n{e}")
            return

        self.apply_config(cfg)
        messagebox.showinfo("完成", f"已加载参数：\n{os.path.basename(path)}")

    def _load_image_files_from_folder(self, folder):
        exts = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff")
        files = []
        # 定义自然排序的辅助函数
        # 它会把 "image12.png" 拆分成 ['image', 12, '.png'] 这样的列表用于比较
        def natural_key(string):
            return [int(text) if text.isdigit() else text.lower()
                    for text in re.split(r'(\d+)', string)]

        try:
            # 1. 获取文件夹内所有文件名
            names = os.listdir(folder)
            
            # 2. 使用 key=natural_key 进行自然排序
            sorted_names = sorted(names, key=natural_key)

            # 3. 筛选后缀并拼接路径
            for name in sorted_names:
                if name.lower().endswith(exts):
                    files.append(os.path.join(folder, name))
        except Exception:
            return []
        return files

    def reload_global_batch_files(self):
        if self.global_image_batch_folder and os.path.isdir(self.global_image_batch_folder):
            self.global_image_batch_files = self._load_image_files_from_folder(self.global_image_batch_folder)
            bn = os.path.basename(self.global_image_batch_folder)
            text = f"{bn}({len(self.global_image_batch_files)}图)" if self.global_image_batch_files else f"{bn}(0图)"
        else:
            self.global_image_batch_folder = None
            self.global_image_batch_files = []
            text = "未选择"
        if self.global_batch_label is not None:
            self.global_batch_label.configure(text=text)

    def choose_global_batch_folder(self):
        path = filedialog.askdirectory(title="选择全局图片批量文件夹")
        if not path:
            return
        self.global_image_batch_folder = path
        self.reload_global_batch_files()

    def clear_global_batch_folder(self):
        self.global_image_batch_folder = None
        self.global_image_batch_files = []
        self.reload_global_batch_files()

    def create_widgets(self):
        left = ttk.Frame(self.root, padding=10)
        left.grid(row=0, column=0, sticky="nsw")

        canvas_frame = ttk.LabelFrame(left, text="画布设置", padding=5)
        canvas_frame.grid(row=0, column=0, sticky="we", pady=(0, 5))

        ttk.Label(canvas_frame, text="宽度(px)：").grid(row=0, column=0, sticky="w")
        w_entry = tk.Spinbox(canvas_frame, from_=1, to=20000,
                             textvariable=self.width_var, width=8, increment=1,
                             command=self.update_preview)
        w_entry.grid(row=0, column=1, sticky="w", padx=(2, 5))

        ttk.Label(canvas_frame, text="高度(px)：").grid(row=0, column=2, sticky="w")
        h_entry = tk.Spinbox(canvas_frame, from_=1, to=20000,
                             textvariable=self.height_var, width=8, increment=1,
                             command=self.update_preview)
        h_entry.grid(row=0, column=3, sticky="w", padx=(2, 5))

        self.canvas_check = ttk.Checkbutton(
            canvas_frame,
            text="启用画布底色",
            variable=self.canvas_enabled_var,
            command=self.update_preview
        )
        self.canvas_check.grid(row=0, column=4, sticky="w", padx=(5, 5))

        canvas_color_btn = ttk.Button(canvas_frame, text="画布颜色",
                                      command=self.choose_canvas_color)
        canvas_color_btn.grid(row=0, column=5, sticky="w", padx=(5, 2))

        self.canvas_color_label = tk.Label(canvas_frame, text="  ",
                                           bg=self.canvas_color,
                                           width=2, relief="groove")
        self.canvas_color_label.grid(row=0, column=6, sticky="w", padx=(2, 5))

        ttk.Label(canvas_frame, text="中心线").grid(row=0, column=7, sticky="w")
        center_check = ttk.Checkbutton(
            canvas_frame,
            variable=self.show_center_var,
            command=self.update_preview
        )
        center_check.grid(row=0, column=8, sticky="w", padx=(2, 5))

        ttk.Label(canvas_frame, text="出血线").grid(row=0, column=9, sticky="w")
        bleed_check = ttk.Checkbutton(
            canvas_frame,
            variable=self.show_bleed_var,
            command=self.update_preview
        )
        bleed_check.grid(row=0, column=10, sticky="w", padx=(2, 5))

        ttk.Label(canvas_frame, text="出血距(px)：").grid(row=0, column=11, sticky="w")
        bleed_spin = tk.Spinbox(
            canvas_frame, from_=0, to=20000,
            textvariable=self.bleed_margin_var, width=6, increment=1,
            command=self.update_preview
        )
        bleed_spin.grid(row=0, column=12, sticky="w", padx=(2, 0))

        w_entry.bind("<KeyRelease>", lambda e: self.update_preview())
        h_entry.bind("<KeyRelease>", lambda e: self.update_preview())
        bleed_spin.bind("<KeyRelease>", lambda e: self.update_preview())

        text_frame = ttk.LabelFrame(left, text="文字图层", padding=5)
        text_frame.grid(row=2, column=0, sticky="we", pady=(5, 5))
        self.text_frame = text_frame

        header_row = 0
        ttk.Label(text_frame, text="显").grid(row=header_row, column=0, sticky="w")
        ttk.Label(text_frame, text="文本").grid(row=header_row, column=1, sticky="w")
        ttk.Label(text_frame, text="字体").grid(row=header_row, column=2, sticky="w")
        ttk.Label(text_frame, text="字号").grid(row=header_row, column=3, sticky="w")
        ttk.Label(text_frame, text="对齐").grid(row=header_row, column=4, sticky="w")
        ttk.Label(text_frame, text="X").grid(row=header_row, column=5, sticky="w")
        ttk.Label(text_frame, text="Y").grid(row=header_row, column=6, sticky="w")
        ttk.Label(text_frame, text="角度").grid(row=header_row, column=7, sticky="w")
        ttk.Label(text_frame, text="颜色").grid(row=header_row, column=8, sticky="w")
        ttk.Label(text_frame, text="描边色").grid(row=header_row, column=9, sticky="w")
        ttk.Label(text_frame, text="描边宽").grid(row=header_row, column=10, sticky="w")
        ttk.Label(text_frame, text="槽位").grid(row=header_row, column=11, sticky="w")
        ttk.Label(text_frame, text="槽宽").grid(row=header_row, column=12, sticky="w")
        ttk.Label(text_frame, text="槽高").grid(row=header_row, column=13, sticky="w")
        ttk.Label(text_frame, text="最大行").grid(row=header_row, column=14, sticky="w")
        ttk.Label(text_frame, text="行距").grid(row=header_row, column=15, sticky="w") 
        ttk.Label(text_frame, text="删").grid(row=header_row, column=16, sticky="w")

        add_text_btn = ttk.Button(text_frame, text="+ 添加文字图层",
                                  command=self.add_text_layer)
        add_text_btn.grid(row=999, column=0, columnspan=17, sticky="w", pady=(5, 0))

        image_frame = ttk.LabelFrame(left, text="图片图层（从下到上）", padding=5)
        image_frame.grid(row=3, column=0, sticky="we", pady=(5, 5))
        self.image_frame = image_frame

        ttk.Label(image_frame, text="显").grid(row=0, column=0, sticky="w")
        ttk.Label(image_frame, text="文件").grid(row=0, column=1, sticky="w")
        ttk.Label(image_frame, text="选择").grid(row=0, column=2, sticky="w")
        ttk.Label(image_frame, text="缩放%").grid(row=0, column=3, sticky="w")
        ttk.Label(image_frame, text="透明%").grid(row=0, column=4, sticky="w")
        ttk.Label(image_frame, text="X").grid(row=0, column=5, sticky="w")
        ttk.Label(image_frame, text="Y").grid(row=0, column=6, sticky="w")
        ttk.Label(image_frame, text="角度").grid(row=0, column=7, sticky="w")
        ttk.Label(image_frame, text="槽位").grid(row=0, column=8, sticky="w")
        ttk.Label(image_frame, text="槽宽").grid(row=0, column=9, sticky="w")
        ttk.Label(image_frame, text="槽高").grid(row=0, column=10, sticky="w")
        ttk.Label(image_frame, text="槽文件夹").grid(row=0, column=11, sticky="w")
        ttk.Label(image_frame, text="图片清空").grid(row=0, column=13, sticky="w")
        ttk.Label(image_frame, text="删层").grid(row=0, column=14, sticky="w")

        ttk.Label(image_frame, text="全局批量文件夹:").grid(row=999, column=0, sticky="w")
        self.global_batch_label = ttk.Label(image_frame, text="未选择", width=20)
        self.global_batch_label.grid(row=999, column=1, columnspan=2, sticky="w")
        ttk.Button(image_frame, text="选择文件夹",
                   command=self.choose_global_batch_folder).grid(row=999, column=3, sticky="w", padx=(5, 0))
        ttk.Button(image_frame, text="清空选择",
                   command=self.clear_global_batch_folder).grid(row=999, column=4, sticky="w", padx=(5, 0))

        add_img_btn = ttk.Button(image_frame, text="+ 添加图片图层",
                                 command=self.add_image_layer)
        add_img_btn.grid(row=998, column=0, columnspan=15, sticky="w", pady=(5, 0))

        btn_frame = ttk.Frame(left)
        btn_frame.grid(row=4, column=0, sticky="w", pady=(10, 0))
        
        ttk.Button(btn_frame, text="更新预览",
                   command=self.update_preview).grid(row=0, column=0, padx=(0, 5))
        ttk.Button(btn_frame, text="导出图片（PNG）",
                   style="GeneratePng.TButton",
                   command=self.export_image).grid(row=0, column=1, padx=(5, 5))
        ttk.Button(btn_frame, text="保存默认参数",
                   style="SaveDefault.TButton",
                   command=self.save_default_config).grid(row=0, column=2, padx=(20, 5))
        ttk.Button(btn_frame, text="恢复默认参数",
                   style="RestoreDefault.TButton",
                   command=lambda: self.load_default_config(silent=False)).grid(row=0, column=3, padx=(5, 5))
        ttk.Button(btn_frame, text="导出参数",
                   command=self.export_config).grid(row=0, column=4, padx=(20, 5))
        ttk.Button(btn_frame, text="加载参数",
                   command=self.import_config).grid(row=0, column=5, padx=(5, 5))
        ttk.Button(btn_frame, text="导入 CSV",
                   command=self.load_csv).grid(row=0, column=6, padx=(20, 5))
        
        self.csv_status_label = ttk.Label(btn_frame, text="未导入 CSV")
        self.csv_status_label.grid(row=0, column=7, padx=(5, 5))

        ttk.Button(btn_frame, text="清空CSV数据",
                   command=self.clear_csv).grid(row=0, column=8, padx=(5, 0))

        ttk.Button(btn_frame, text="批量导出",
                   style="BatchExport.TButton",
                   command=self.batch_export).grid(row=0, column=9, padx=(5, 0))
        
        # 新增旋转控制
        ttk.Label(btn_frame, text="导出旋转:").grid(row=0, column=10, padx=(10, 2))
        rot_combo = ttk.Combobox(btn_frame, textvariable=self.export_rotation_var,
                                 values=["0度", "90度(逆时针)", "-90度(顺时针)", "180度"],
                                 width=12, state="readonly")
        rot_combo.grid(row=0, column=11, padx=(0, 5))

        font_preview_frame = ttk.LabelFrame(left, text="字体预览", padding=5)
        font_preview_frame.grid(row=1, column=0, sticky="we", pady=(10, 0))

        font_count = len(FONT_NAMES)
        preview_text = "选择字体后在此预览"
        if font_count > 0:
            preview_text += f"（已读取 {font_count} 个系统字体）"
        else:
            preview_text += "（未检测到系统字体）"

        self.font_preview_label = ttk.Label(font_preview_frame, text=preview_text)
        self.font_preview_label.pack(fill="x")

        right = ttk.Frame(self.root, padding=10)
        right.grid(row=0, column=1, sticky="nsew")

        ttk.Label(right, text="预览").pack(anchor="w")
        self.preview_label = ttk.Label(right, relief="sunken")
        self.preview_label.pack(fill="both", expand=True, padx=5, pady=5)

        preview_btn_frame = ttk.Frame(right)
        preview_btn_frame.pack(anchor="center", pady=(0, 5))

        ttk.Button(preview_btn_frame, text="－", width=3,
                   command=self.zoom_out).grid(row=0, column=0, padx=2)
        ttk.Button(preview_btn_frame, text="重置", width=5,
                   command=self.reset_preview_view).grid(row=0, column=1, padx=2)
        ttk.Button(preview_btn_frame, text="＋", width=3,
                   command=self.zoom_in).grid(row=0, column=2, padx=2)

        self.preview_label.bind("<ButtonPress-1>", self.on_preview_press)
        self.preview_label.bind("<B1-Motion>", self.on_preview_drag)

        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(0, weight=1)

    def add_text_layer(self):
        row = len(self.text_layers) + 1

        visible_var = tk.BooleanVar(value=True)
        text_var = tk.StringVar()
        font_var = tk.StringVar(value=FONT_NAMES[0] if FONT_NAMES else "")
        size_var = tk.StringVar(value="40")
        align_var = tk.StringVar(value="center")
        x_var = tk.StringVar(value="0")
        y_var = tk.StringVar(value="0")
        angle_var = tk.StringVar(value="0")

        color = "#000000"
        stroke_color = "#000000"
        stroke_width_var = tk.StringVar(value="0")

        slot_enable_var = tk.BooleanVar(value=False)
        slot_w_var = tk.StringVar(value="0")
        slot_h_var = tk.StringVar(value="0")
        max_lines_var = tk.StringVar(value="0")
        line_spacing_var = tk.StringVar(value="0") 

        visible_check = ttk.Checkbutton(
            self.text_frame, variable=visible_var,
            command=self.update_preview
        )
        visible_check.grid(row=row, column=0, sticky="w")

        entry = ttk.Entry(self.text_frame, textvariable=text_var, width=18)
        entry.grid(row=row, column=1, sticky="w", pady=1)

        font_combo = ttk.Combobox(
            self.text_frame, textvariable=font_var,
            values=FONT_NAMES, width=30,
            state="readonly" if FONT_NAMES else "disabled"
        )
        font_combo.grid(row=row, column=2, sticky="w", padx=2)

        self.font_combos.append(font_combo)

        size_spin = tk.Spinbox(
            self.text_frame, from_=1, to=500,
            textvariable=size_var, width=5, increment=1,
            command=self.update_preview
        )
        size_spin.grid(row=row, column=3, sticky="w", padx=2)

        align_combo = ttk.Combobox(
            self.text_frame, textvariable=align_var,
            values=["left", "center", "right"],
            width=7, state="readonly"
        )
        align_combo.grid(row=row, column=4, sticky="w", padx=2)

        x_spin = tk.Spinbox(
            self.text_frame, from_=-10000, to=10000,
            textvariable=x_var, width=6, increment=1,
            command=self.update_preview
        )
        y_spin = tk.Spinbox(
            self.text_frame, from_=-10000, to=10000,
            textvariable=y_var, width=6, increment=1,
            command=self.update_preview
        )
        x_spin.grid(row=row, column=5, sticky="w", padx=2)
        y_spin.grid(row=row, column=6, sticky="w", padx=2)

        angle_spin = tk.Spinbox(
            self.text_frame, from_=-180, to=180,
            textvariable=angle_var, width=5, increment=1,
            command=self.update_preview
        )
        angle_spin.grid(row=row, column=7, sticky="w", padx=2)

        color_btn = ttk.Button(self.text_frame, text="文字色")
        color_btn.grid(row=row, column=8, sticky="w")

        color_label = tk.Label(
            self.text_frame, text="  ", bg=color,
            width=2, relief="groove"
        )
        color_label.grid(row=row, column=8, sticky="e", padx=(45, 0))

        stroke_color_btn = ttk.Button(self.text_frame, text="描边色")
        stroke_color_btn.grid(row=row, column=9, sticky="w")

        stroke_color_label = tk.Label(
            self.text_frame, text="  ", bg=stroke_color,
            width=2, relief="groove"
        )
        stroke_color_label.grid(row=row, column=9, sticky="e", padx=(60, 0))

        stroke_width_spin = tk.Spinbox(
            self.text_frame, from_=0, to=20,
            textvariable=stroke_width_var, width=5, increment=1,
            command=self.update_preview
        )
        stroke_width_spin.grid(row=row, column=10, sticky="w", padx=2)

        slot_check = ttk.Checkbutton(
            self.text_frame,
            variable=slot_enable_var,
            command=self.update_preview
        )
        slot_check.grid(row=row, column=11, sticky="w", padx=2)

        slot_w_spin = tk.Spinbox(
            self.text_frame, from_=0, to=20000,
            textvariable=slot_w_var, width=6, increment=1,
            command=self.update_preview
        )
        slot_h_spin = tk.Spinbox(
            self.text_frame, from_=0, to=20000,
            textvariable=slot_h_var, width=6, increment=1,
            command=self.update_preview
        )
        slot_w_spin.grid(row=row, column=12, sticky="w", padx=2)
        slot_h_spin.grid(row=row, column=13, sticky="w", padx=2)

        max_lines_spin = tk.Spinbox(
            self.text_frame, from_=0, to=99,
            textvariable=max_lines_var, width=5, increment=1,
            command=self.update_preview
        )
        max_lines_spin.grid(row=row, column=14, sticky="w", padx=2)
        
        line_spacing_spin = tk.Spinbox(
            self.text_frame, from_=-500, to=500,
            textvariable=line_spacing_var, width=5, increment=5,
            command=self.update_preview
        )
        line_spacing_spin.grid(row=row, column=15, sticky="w", padx=2)

        del_btn = ttk.Button(
            self.text_frame, text="X",
            width=2
        )
        del_btn.grid(row=row, column=16, sticky="w", padx=(2, 0))

        layer = {
            "widgets_row": row,
            "visible_var": visible_var,
            "text_var": text_var,
            "font_var": font_var,
            "size_var": size_var,
            "align_var": align_var,
            "x_var": x_var,
            "y_var": y_var,
            "angle_var": angle_var,
            "color": color,
            "color_label": color_label,
            "stroke_color": stroke_color,
            "stroke_color_label": stroke_color_label,
            "stroke_width_var": stroke_width_var,
            "slot_enable_var": slot_enable_var,
            "slot_w_var": slot_w_var,
            "slot_h_var": slot_h_var,
            "max_lines_var": max_lines_var,
            "line_spacing_var": line_spacing_var,
        }

        entry.bind("<KeyRelease>", lambda e: self.update_preview())

        def on_font_change(event, l=layer):
            self.update_font_preview(l["font_var"].get())
            self.update_preview()

        font_combo.bind("<<ComboboxSelected>>", on_font_change)

        size_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        x_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        y_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        angle_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        align_combo.bind("<<ComboboxSelected>>", lambda e: self.update_preview())
        stroke_width_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        slot_w_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        slot_h_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        max_lines_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        line_spacing_spin.bind("<KeyRelease>", lambda e: self.update_preview())

        color_btn.configure(command=lambda l=layer: self.choose_text_color(l))
        stroke_color_btn.configure(command=lambda l=layer: self.choose_stroke_color(l))
        del_btn.configure(command=lambda l=layer: self.remove_text_layer(l))

        color_label.bind("<Double-Button-1>",
                         lambda e, l=layer: self.on_color_label_dblclick(l, "fill"))
        stroke_color_label.bind("<Double-Button-1>",
                                lambda e, l=layer: self.on_color_label_dblclick(l, "stroke"))

        self.text_layers.append(layer)
        self.update_preview()

    def remove_text_layer(self, layer):
        row = layer.get("widgets_row")
        for col in range(0, 17):
            w = self.text_frame.grid_slaves(row=row, column=col)
            for widget in w:
                widget.destroy()
        self.text_layers.remove(layer)
        self.update_preview()

    def choose_text_color(self, layer):
        initial = layer["color"]
        color = colorchooser.askcolor(color=initial, title="选择文字颜色")
        if color and color[1]:
            layer["color"] = color[1]
            layer["color_label"].configure(bg=color[1])
            self.update_preview()

    def choose_stroke_color(self, layer):
        initial = layer["stroke_color"]
        color = colorchooser.askcolor(color=initial, title="选择描边颜色")
        if color and color[1]:
            layer["stroke_color"] = color[1]
            layer["stroke_color_label"].configure(bg=color[1])
            self.update_preview()

    def on_color_label_dblclick(self, layer, kind="fill"):
        if kind == "fill":
            initial = layer["color"]
        else:
            initial = layer["stroke_color"]

        hex_code = self.input_color_hex(initial)
        if not hex_code:
            return

        if kind == "fill":
            layer["color"] = hex_code
            layer["color_label"].configure(bg=hex_code)
        else:
            layer["stroke_color"] = hex_code
            layer["stroke_color_label"].configure(bg=hex_code)

        self.update_preview()

    def update_font_preview(self, font_name: str):
        if self.font_preview_label is None:
            return

        if not font_name:
            self.font_preview_label.configure(text="选择字体后在此预览", image="")
            return

        font_path = FONT_MAP.get(font_name)
        if not font_path or not os.path.isfile(font_path):
            self.font_preview_label.configure(text=f"{font_name} (路径无效)", image="")
            return

        text = "AaBbCcDd 1234567890 ~!@#&*^%￥+=- 书山有路勤为径"
        img_w, img_h = 800, 60
        img = Image.new("RGBA", (img_w, img_h), (255, 255, 255, 255))
        d = ImageDraw.Draw(img)

        try:
            font = ImageFont.truetype(font_path, 24)
        except Exception:
            font = ImageFont.load_default()

        bbox = d.textbbox((0, 0), text, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        x = (img_w - tw) // 2
        y = (img_h - th) // 2
        d.text((x, y), text, fill=(0, 0, 0), font=font)

        self.font_preview_tk_image = ImageTk.PhotoImage(img)
        self.font_preview_label.configure(image=self.font_preview_tk_image, text="")

    def add_image_layer(self):
        row = len(self.image_layers) + 1

        visible_var = tk.BooleanVar(value=True)

        visible_check = ttk.Checkbutton(
            self.image_frame, variable=visible_var,
            command=self.update_preview
        )
        visible_check.grid(row=row, column=0, sticky="w")

        image_label = ttk.Label(self.image_frame, text="未选择", width=18)
        image_label.grid(row=row, column=1, sticky="w")

        image_btn = ttk.Button(
            self.image_frame, text="选择图片"
        )
        image_btn.grid(row=row, column=2, sticky="w", padx=(0, 5))

        scale_var = tk.StringVar(value="100")
        opacity_var = tk.StringVar(value="100")
        x_var = tk.StringVar(value="0")
        y_var = tk.StringVar(value="0")
        angle_var = tk.StringVar(value="0")

        slot_enable_var = tk.BooleanVar(value=False)
        slot_w_var = tk.StringVar(value="0")
        slot_h_var = tk.StringVar(value="0")

        scale_spin = tk.Spinbox(
            self.image_frame, from_=1, to=300,
            textvariable=scale_var, width=6, increment=1,
            command=self.update_preview
        )
        scale_spin.grid(row=row, column=3, sticky="w", padx=2)

        opacity_spin = tk.Spinbox(
            self.image_frame, from_=0, to=100,
            textvariable=opacity_var, width=6, increment=1,
            command=self.update_preview
        )
        opacity_spin.grid(row=row, column=4, sticky="w", padx=2)

        x_spin = tk.Spinbox(
            self.image_frame, from_=-10000, to=10000,
            textvariable=x_var, width=6, increment=1,
            command=self.update_preview
        )
        y_spin = tk.Spinbox(
            self.image_frame, from_=-10000, to=10000,
            textvariable=y_var, width=6, increment=1,
            command=self.update_preview
        )
        x_spin.grid(row=row, column=5, sticky="w", padx=2)
        y_spin.grid(row=row, column=6, sticky="w", padx=2)

        angle_spin = tk.Spinbox(
            self.image_frame, from_=-180, to=180,
            textvariable=angle_var, width=5, increment=1,
            command=self.update_preview
        )
        angle_spin.grid(row=row, column=7, sticky="w", padx=2)

        slot_check = ttk.Checkbutton(
            self.image_frame,
            variable=slot_enable_var,
            command=self.update_preview
        )
        slot_check.grid(row=row, column=8, sticky="w", padx=2)

        slot_w_spin = tk.Spinbox(
            self.image_frame, from_=0, to=20000,
            textvariable=slot_w_var, width=6, increment=1,
            command=self.update_preview
        )
        slot_h_spin = tk.Spinbox(
            self.image_frame, from_=0, to=20000,
            textvariable=slot_h_var, width=6, increment=1,
            command=self.update_preview
        )
        slot_w_spin.grid(row=row, column=9, sticky="w", padx=2)
        slot_h_spin.grid(row=row, column=10, sticky="w", padx=2)

        batch_btn = ttk.Button(self.image_frame, text="文件夹")
        batch_btn.grid(row=row, column=11, sticky="w", padx=(0, 2))

        batch_label = ttk.Label(self.image_frame, text="未设置", width=12)
        batch_label.grid(row=row, column=12, sticky="w")

        clear_btn = ttk.Button(
            self.image_frame, text="清空"
        )
        clear_btn.grid(row=row, column=13, sticky="w", padx=(2, 0))

        del_btn = ttk.Button(
            self.image_frame, text="X", width=2
        )
        del_btn.grid(row=row, column=14, sticky="w", padx=(2, 0))

        layer = {
            "widgets_row": row,
            "visible_var": visible_var,
            "image": None,
            "image_path": None,
            "image_label": image_label,
            "scale_var": scale_var,
            "opacity_var": opacity_var,
            "x_var": x_var,
            "y_var": y_var,
            "angle_var": angle_var,
            "slot_enable_var": slot_enable_var,
            "slot_w_var": slot_w_var,
            "slot_h_var": slot_h_var,
            "batch_folder": None,
            "batch_files": [],
            "batch_label": batch_label,
        }

        image_btn.configure(command=lambda l=layer: self.choose_image(l))
        clear_btn.configure(command=lambda l=layer: self.clear_image(l))
        del_btn.configure(command=lambda l=layer: self.remove_image_layer(l))
        batch_btn.configure(command=lambda l=layer: self.choose_layer_batch_folder(l))

        scale_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        opacity_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        x_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        y_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        angle_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        slot_w_spin.bind("<KeyRelease>", lambda e: self.update_preview())
        slot_h_spin.bind("<KeyRelease>", lambda e: self.update_preview())

        self.image_layers.append(layer)
        self.update_preview()

    def choose_layer_batch_folder(self, layer):
        path = filedialog.askdirectory(title="选择该槽位图片文件夹")
        if not path:
            return
        files = self._load_image_files_from_folder(path)
        layer["batch_folder"] = path
        layer["batch_files"] = files
        bn = os.path.basename(path)
        text = f"{bn}({len(files)}图)" if files else f"{bn}(0图)"
        layer["batch_label"].configure(text=text)

    def choose_image(self, layer):
        path = filedialog.askopenfilename(
            title="选择图片",
            filetypes=[("图片文件", "*.png;*.jpg;*.jpeg;*.bmp;*.gif;*.tif;*.tiff"),
                       ("所有文件", "*.*")]
        )
        if not path:
            return
        try:
            img = Image.open(path)
        except Exception as e:
            messagebox.showerror("错误", f"无法打开图片：{e}")
            return

        layer["image"] = img
        layer["image_path"] = path
        w, h = img.size
        layer["image_label"].configure(text=f"{os.path.basename(path)} ({w}x{h})")
        self.update_preview()

    def clear_image(self, layer):
        layer["image"] = None
        layer["image_path"] = None
        layer["image_label"].configure(text="未选择")
        layer["batch_folder"] = None
        layer["batch_files"] = []
        layer["batch_label"].configure(text="未设置")
        self.update_preview()

    def remove_image_layer(self, layer):
        row = layer.get("widgets_row")
        for col in range(0, 15):
            w = self.image_frame.grid_slaves(row=row, column=col)
            for widget in w:
                widget.destroy()
        self.image_layers.remove(layer)
        self.update_preview()

    def choose_canvas_color(self):
        color = colorchooser.askcolor(color=self.canvas_color, title="选择画布颜色")
        if color and color[1]:
            self.canvas_color = color[1]
            self.canvas_color_label.configure(bg=self.canvas_color)
            self.update_preview()

    def input_color_hex(self, initial="#000000"):
        hex_code = simpledialog.askstring("输入颜色代码", "请输入十六进制颜色（例如 #FF0000）：",
                                          initialvalue=initial)
        if not hex_code:
            return None
        hex_code = hex_code.strip()
        if not hex_code.startswith("#"):
            hex_code = "#" + hex_code
        try:
            ImageColor.getrgb(hex_code)
        except Exception:
            messagebox.showerror("错误", f"颜色代码无效：{hex_code}")
            return None
        return hex_code
    
    def collect_layers_for_render(self):
        try:
            width = int(self.width_var.get())
        except ValueError:
            width = 1200
        try:
            height = int(self.height_var.get())
        except ValueError:
            height = 800

        canvas_enabled = self.canvas_enabled_var.get()
        canvas_color = self.canvas_color

        show_center = self.show_center_var.get()
        show_bleed = self.show_bleed_var.get()
        try:
            bleed_margin = int(self.bleed_margin_var.get())
        except ValueError:
            bleed_margin = 0

        image_layers = []
        for l in self.image_layers:
            img = l["image"]
            visible = l["visible_var"].get()
            try:
                scale = int(l["scale_var"].get())
            except ValueError:
                scale = 100
            try:
                opacity = int(l["opacity_var"].get())
            except ValueError:
                opacity = 100
            try:
                x = int(l["x_var"].get())
            except ValueError:
                x = 0
            try:
                y = int(l["y_var"].get())
            except ValueError:
                y = 0
            try:
                angle = int(l["angle_var"].get())
            except ValueError:
                angle = 0

            slot_enabled = l["slot_enable_var"].get()
            try:
                slot_w = int(l["slot_w_var"].get())
            except ValueError:
                slot_w = 0
            try:
                slot_h = int(l["slot_h_var"].get())
            except ValueError:
                slot_h = 0

            image_layers.append({
                "visible": visible,
                "image": img,
                "scale": scale,
                "opacity": opacity,
                "x": x,
                "y": y,
                "angle": angle,
                "slot_enabled": slot_enabled,
                "slot_width": slot_w,
                "slot_height": slot_h,
            })

        text_layers = []
        for l in self.text_layers:
            text = l["text_var"].get()
            visible = l["visible_var"].get()
            font_name = l["font_var"].get()
            font_path = FONT_MAP.get(font_name)
            try:
                size = int(l["size_var"].get())
            except ValueError:
                size = 40
            try:
                x = int(l["x_var"].get())
            except ValueError:
                x = 0
            try:
                y = int(l["y_var"].get())
            except ValueError:
                y = 0
            align = l["align_var"].get()
            try:
                angle = int(l["angle_var"].get())
            except ValueError:
                angle = 0
            try:
                stroke_width = int(l["stroke_width_var"].get())
            except ValueError:
                stroke_width = 0
            slot_enabled = l["slot_enable_var"].get()
            try:
                slot_w = int(l["slot_w_var"].get())
            except ValueError:
                slot_w = 0
            try:
                slot_h = int(l["slot_h_var"].get())
            except ValueError:
                slot_h = 0
            try:
                max_lines = int(l["max_lines_var"].get())
            except ValueError:
                max_lines = 0
            try:
                line_spacing = int(l["line_spacing_var"].get())
            except ValueError:
                line_spacing = 0

            text_layers.append({
                "visible": visible,
                "text": text,
                "font_path": font_path,
                "font_size": size,
                "color": l["color"],
                "stroke_color": l["stroke_color"],
                "stroke_width": stroke_width,
                "x": x,
                "y": y,
                "align": align,
                "angle": angle,
                "slot_enabled": slot_enabled,
                "slot_width": slot_w,
                "slot_height": slot_h,
                "max_lines": max_lines,
                "line_spacing": line_spacing,
            })

        return (width, height,
                canvas_enabled, canvas_color,
                show_center, show_bleed, bleed_margin,
                image_layers, text_layers)

    def update_preview(self):
        (width, height,
         canvas_enabled, canvas_color,
         show_center, show_bleed, bleed_margin,
         image_layers, text_layers) = self.collect_layers_for_render()

        self.current_pil_image = generate_image(
            width, height,
            canvas_enabled, canvas_color,
            show_center, show_bleed, bleed_margin,
            image_layers, text_layers,
            is_preview=True
        )
        self._render_preview()

    def _render_preview(self):
        if self.current_pil_image is None:
            return

        w, h = self.current_pil_image.size

        base_scale = min(self.preview_base_size / w, self.preview_base_size / h, 1.0)
        scale = base_scale * self.preview_zoom
        if scale <= 0:
            scale = 0.01

        scaled_w = max(1, int(w * scale))
        scaled_h = max(1, int(h * scale))

        scaled_img = self.current_pil_image.resize((scaled_w, scaled_h), Image.LANCZOS)

        bg = Image.new("RGBA", (self.preview_base_size, self.preview_base_size),
                       (240, 240, 240, 255))

        if self._need_center_preview:
            self.preview_offset_x = (self.preview_base_size - scaled_w) // 2
            self.preview_offset_y = (self.preview_base_size - scaled_h) // 2
            self._need_center_preview = False

        bg.paste(scaled_img, (int(self.preview_offset_x), int(self.preview_offset_y)), scaled_img)

        self.preview_tk_image = ImageTk.PhotoImage(bg)
        self.preview_label.configure(image=self.preview_tk_image)

    def zoom_in(self):
        self.preview_zoom = min(self.preview_zoom * 1.25, 8.0)
        self._render_preview()

    def zoom_out(self):
        self.preview_zoom = max(self.preview_zoom / 1.25, 0.25)
        self._render_preview()

    def reset_preview_view(self):
        self.preview_zoom = 1.0
        self._need_center_preview = True
        self._render_preview()

    def on_preview_press(self, event):
        self._drag_start_x = event.x
        self._drag_start_y = event.y
        self._drag_origin_offset_x = self.preview_offset_x
        self._drag_origin_offset_y = self.preview_offset_y

    def on_preview_drag(self, event):
        if self._drag_start_x is None:
            return
        dx = event.x - self._drag_start_x
        dy = event.y - self._drag_start_y
        self.preview_offset_x = self._drag_origin_offset_x + dx
        self.preview_offset_y = self._drag_origin_offset_y + dy
        self._render_preview()

    def _rotate_image_for_export(self, img):
        """根据当前选择的旋转方向处理图片"""
        mode = self.export_rotation_var.get()
        if mode == "90度(逆时针)":
            return img.transpose(Image.ROTATE_90)
        elif mode == "-90度(顺时针)":
            return img.transpose(Image.ROTATE_270)
        elif mode == "180度":
            return img.transpose(Image.ROTATE_180)
        return img

    def export_image(self):
        (width, height,
         canvas_enabled, canvas_color,
         show_center, show_bleed, bleed_margin,
         image_layers, text_layers) = self.collect_layers_for_render()

        img_to_save = generate_image(
            width, height,
            canvas_enabled, canvas_color,
            show_center, show_bleed, bleed_margin,
            image_layers, text_layers,
            is_preview=False
        )

        # 旋转处理
        img_to_save = self._rotate_image_for_export(img_to_save)

        file_path = filedialog.asksaveasfilename(
            defaultextension=".png",
            filetypes=[("PNG 图片", "*.png")],
            title="保存图片为..."
        )
        if not file_path:
            return

        try:
            img_to_save.save(file_path, dpi=(300, 300))
            messagebox.showinfo("完成", f"已成功导出 PNG 图片：\n{file_path}\nDPI: 300")
        except Exception as e:
            messagebox.showerror("错误", f"保存失败：{e}")

    def load_csv(self):
        path = filedialog.askopenfilename(
            title="选择 CSV 文件",
            filetypes=[("CSV 文件", "*.csv"), ("所有文件", "*.*")]
        )
        if not path:
            return

        # 尝试多种编码读取，防止中文乱码
        encodings = ["utf-8-sig", "gbk", "utf-16"]
        rows = None
        error_msg = ""
        
        for enc in encodings:
            try:
                with open(path, "r", encoding=enc, newline="") as f:
                    reader = csv.reader(f)
                    rows = [row for row in reader]
                break
            except UnicodeError:
                continue
            except Exception as e:
                error_msg = str(e)
                break
        
        if rows is None:
            if error_msg:
                messagebox.showerror("错误", f"读取 CSV 失败：\n{error_msg}")
            else:
                messagebox.showerror("错误", "无法识别 CSV 编码，请尝试另存为 UTF-8 格式。")
            return

        if not rows:
            messagebox.showerror("错误", "CSV 文件内容为空。")
            return

        self.csv_rows = rows

        data_count = max(0, len(rows) - 1)
        if self.csv_status_label is not None:
            self.csv_status_label.configure(text=f"已导入 {data_count} 条数据")

        messagebox.showinfo(
            "CSV 已导入",
            f"已读取 {len(rows)} 行数据（包含表头在内），其中数据行 {data_count} 条。"
        )

    def clear_csv(self):
        self.csv_rows = None
        if self.csv_status_label is not None:
            self.csv_status_label.configure(text="未导入 CSV")
        messagebox.showinfo("CSV 已清空", "已清空当前 CSV 数据。")

    def _prepare_image_batch_groups(self):
        groups = {}
        layer_to_group = []

        for idx, gui_layer in enumerate(self.image_layers):
            if not gui_layer["slot_enable_var"].get():
                layer_to_group.append(None)
                continue

            files = None
            key = None

            if gui_layer.get("batch_folder") and gui_layer.get("batch_files"):
                key = gui_layer["batch_folder"]
                files = gui_layer["batch_files"]
            elif self.global_image_batch_files:
                key = "__GLOBAL__"
                files = self.global_image_batch_files

            if key is None or not files:
                layer_to_group.append(None)
                continue

            if key not in groups:
                groups[key] = {
                    "files": files,
                    "images": [],
                    "pointer": 0,
                }
            layer_to_group.append(key)

        for key, g in groups.items():
            imgs = []
            for path in g["files"]:
                try:
                    img = Image.open(path)
                    img = img.convert("RGBA")
                    img_copy = img.copy()
                    img.close()
                    imgs.append(img_copy)
                except Exception:
                    continue
            g["images"] = imgs

        groups = {k: g for k, g in groups.items() if g["images"]}
        for i, key in enumerate(layer_to_group):
            if key is not None and key not in groups:
                layer_to_group[i] = None

        return groups, layer_to_group

    def batch_export(self):
        has_csv = bool(self.csv_rows)

        (width, height,
         canvas_enabled, canvas_color,
         show_center, show_bleed, bleed_margin,
         image_layers_template, text_layers_template) = self.collect_layers_for_render()

        if has_csv:
            if not self.csv_rows:
                messagebox.showwarning("提示", "CSV 数据为空。")
                return
        else:
            groups, layer_to_group = self._prepare_image_batch_groups()
            if not groups:
                messagebox.showwarning("提示", "没有 CSV 时需要先设置图片批量文件夹（全局或槽位）。")
                return

        out_dir = filedialog.askdirectory(title="选择批量导出文件夹")
        if not out_dir:
            return

        base_name = simpledialog.askstring("文件名", "请输入导出文件统一前缀（例如 card）：")
        if not base_name:
            base_name = "image"

        template_texts = [tl["text"] for tl in text_layers_template]
        template_visible = [tl["visible"] for tl in text_layers_template]
        n_text_layers = len(text_layers_template)

        total = 0

        if has_csv:
            groups, layer_to_group = self._prepare_image_batch_groups()

            for idx, row in enumerate(self.csv_rows, start=1):
                text_layers_this = [dict(t) for t in text_layers_template]

                for col_idx in range(min(len(row), n_text_layers)):
                    if not template_texts[col_idx]:
                        continue
                    if not template_visible[col_idx]:
                        continue
                    value = row[col_idx]
                    text_layers_this[col_idx]["text"] = value

                image_layers_this = []
                for layer_idx, base_layer in enumerate(image_layers_template):
                    im_layer = dict(base_layer)
                    key = layer_to_group[layer_idx] if layer_idx < len(layer_to_group) else None
                    if key is not None and key in groups:
                        g = groups[key]
                        imgs = g["images"]
                        if imgs:
                            img_idx = g["pointer"] % len(imgs)
                            g["pointer"] += 1
                            im_layer["image"] = imgs[img_idx]
                    image_layers_this.append(im_layer)

                img = generate_image(
                    width, height,
                    canvas_enabled, canvas_color,
                    show_center, show_bleed, bleed_margin,
                    image_layers_this, text_layers_this,
                    is_preview=False
                )

                # 旋转处理
                img = self._rotate_image_for_export(img)

                fname = f"{base_name}_{idx:03d}.png"
                out_path = os.path.join(out_dir, fname)
                try:
                    img.save(out_path, dpi=(300, 300))
                    total += 1
                except Exception as e:
                    messagebox.showerror("错误", f"保存 {fname} 失败：\n{e}")
                    continue
        else:
            groups, layer_to_group = self._prepare_image_batch_groups()
            if not groups:
                messagebox.showwarning("提示", "未找到可用的图片批量文件夹。")
                return

            index = 0
            while True:
                finished = True
                image_layers_this = []
                for layer_idx, base_layer in enumerate(image_layers_template):
                    im_layer = dict(base_layer)
                    key = layer_to_group[layer_idx] if layer_idx < len(layer_to_group) else None
                    if key is not None and key in groups:
                        g = groups[key]
                        imgs = g["images"]
                        if g["pointer"] < len(imgs):
                            img_idx = g["pointer"]
                            g["pointer"] += 1
                            im_layer["image"] = imgs[img_idx]
                        else:
                            im_layer["image"] = None
                        if g["pointer"] < len(imgs):
                            finished = False
                    image_layers_this.append(im_layer)

                img = generate_image(
                    width, height,
                    canvas_enabled, canvas_color,
                    show_center, show_bleed, bleed_margin,
                    image_layers_this, text_layers_template,
                    is_preview=False
                )

                # 旋转处理
                img = self._rotate_image_for_export(img)

                index += 1
                fname = f"{base_name}_{index:03d}.png"
                out_path = os.path.join(out_dir, fname)
                try:
                    img.save(out_path, dpi=(300, 300))
                    total += 1
                except Exception as e:
                    messagebox.showerror("错误", f"保存 {fname} 失败：\n{e}")
                    continue

                if all(
                    (key is None) or (groups[key]["pointer"] >= len(groups[key]["images"]))
                    for key in layer_to_group if key is not None
                ):
                    break

        messagebox.showinfo("批量完成", f"批量导出完成，共生成 {total} 张图片。")


if __name__ == "__main__":
    root = tk.Tk()
    app = DynamicImageGeneratorApp(root)
    root.mainloop()