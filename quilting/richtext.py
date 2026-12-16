"""Limited, safe rich-text support for Help content."""

from html import escape
from html.parser import HTMLParser
import ctypes
from ctypes import wintypes
import re
import sys
import tkinter as tk
from tkinter import font, messagebox
from urllib.parse import urlparse
import webbrowser


_BLOCK_TAGS = frozenset(("blockquote", "div", "h1", "h2", "h3", "h4", "h5", "h6",
                         "li", "p", "section"))
_HIDDEN_TAGS = frozenset(("head", "script", "style"))
_STYLE_TAGS = {
    "b": "bold",
    "strong": "bold",
    "i": "italic",
    "em": "italic",
    "u": "underline",
    "h1": "heading1",
    "h2": "heading2",
    "h3": "heading3",
}


def _safe_href(value):
    value = value.strip()
    if urlparse(value).scheme.lower() in ("http", "https", "mailto"):
        return value
    return ""


class _HelpHTMLParser(HTMLParser):
    def __init__(self, collapse_whitespace=False):
        super().__init__(convert_charrefs=True)
        self.collapse_whitespace = collapse_whitespace
        self.runs = []
        self.styles = set()
        self.href = ""
        self.frames = []
        self.hidden_depth = 0
        self.lists = []
        self.pending_space = None
        self.text_length = 0
        self.non_break_length = 0
        self.last_was_br = False

    def _emit(self, text, styles=None, href=None):
        if not text:
            return
        self.text_length += len(text)
        self.non_break_length += len(text.replace("\n", ""))
        self.last_was_br = False
        styles = frozenset(self.styles if styles is None else styles)
        href = self.href if href is None else href
        if self.runs and self.runs[-1][1:] == (styles, href):
            previous, old_styles, old_href = self.runs[-1]
            self.runs[-1] = (previous + text, old_styles, old_href)
        else:
            self.runs.append((text, styles, href))

    def _newline(self):
        self.pending_space = None
        if self.runs and not self.runs[-1][0].endswith("\n"):
            self._emit("\n")

    @staticmethod
    def _inline_styles(tag, attrs):
        styles = set()
        if tag in _STYLE_TAGS:
            styles.add(_STYLE_TAGS[tag])
        elif tag in ("h4", "h5", "h6"):
            styles.add("heading3")
        attrs = dict(attrs)
        classes = attrs.get("class", "").lower()
        heading = re.search(r"\bmsoheading([1-6])\b", classes)
        if heading:
            styles.add(f"heading{min(3, int(heading.group(1)))}")
        elif "msotitle" in classes:
            styles.add("heading1")
        elif "msosubtitle" in classes:
            styles.add("heading2")
        style = attrs.get("style", "").lower()
        line_height = re.search(r"(?:^|;)\s*line-height\s*:\s*(\d+(?:\.\d+)?)\s*%", style)
        if tag in _BLOCK_TAGS and line_height:
            percentage = float(line_height.group(1))
            if 100 < percentage <= 400:
                styles.add(f"lineheight{round(percentage)}")
        if re.search(r"font-weight\s*:\s*(?:bold|[6-9]00)", style):
            styles.add("bold")
        if re.search(r"font-style\s*:\s*italic", style):
            styles.add("italic")
        if re.search(r"text-decoration(?:-line)?\s*:[^;]*underline", style):
            styles.add("underline")
        size = re.search(r"font-size\s*:\s*([\d.]+)\s*(pt|px)", style)
        if size:
            points = float(size.group(1)) * (0.75 if size.group(2) == "px" else 1)
            if points >= 20:
                styles.add("heading1")
            elif points >= 16:
                styles.add("heading2")
            elif points >= 13:
                styles.add("heading3")
        return styles

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "br":
            if not self.hidden_depth:
                self.pending_space = None
                self._emit("\n")
                self.last_was_br = True
            return
        if tag in _BLOCK_TAGS and not self.hidden_depth:
            self._newline()
        if tag in ("ul", "ol"):
            self.lists.append([tag, 0])
        if tag == "li":
            self._newline()
            if self.lists:
                listing = self.lists[-1]
                listing[1] += 1
                marker = "• " if listing[0] == "ul" else f"{listing[1]}. "
                self._emit("  " * max(0, len(self.lists) - 1) + marker, set(), "")
        old_styles, old_href = self.styles.copy(), self.href
        self.frames.append((tag, old_styles, old_href, tag in _HIDDEN_TAGS,
                            self.text_length, self.non_break_length))
        if tag in _HIDDEN_TAGS:
            self.hidden_depth += 1
        if tag in _BLOCK_TAGS and re.search(r"(?:^|;)\s*line-height\s*:", attrs.get("style", ""), re.I):
            self.styles = {style for style in self.styles if not style.startswith("lineheight")}
        self.styles.update(self._inline_styles(tag, tuple(attrs.items())))
        if tag == "a":
            self.href = _safe_href(attrs.get("href", ""))

    def handle_endtag(self, tag):
        for index in range(len(self.frames) - 1, -1, -1):
            frame_tag, styles, href, hidden, start, non_break_start = self.frames[index]
            if frame_tag == tag:
                if tag in _BLOCK_TAGS and not self.hidden_depth:
                    if tag == "p" and self.text_length == start:
                        self.pending_space = None
                        self._emit("\n")
                    elif tag == "p" and self.last_was_br and self.non_break_length > non_break_start:
                        self._emit("\n")
                    else:
                        self._newline()
                self.frames = self.frames[:index]
                self.styles, self.href = styles, href
                self.hidden_depth -= int(hidden)
                break
        if tag in ("ul", "ol") and self.lists:
            self.lists.pop()

    def handle_data(self, data):
        if self.hidden_depth:
            return
        if not self.collapse_whitespace:
            self._emit(data.replace("\r\n", "\n").replace("\r", "\n"))
            return
        if any(frame[0] == "o:p" for frame in self.frames) and not data.strip("\u00a0 \t\r\n"):
            return
        for part in re.split(r"([ \t\r\n\f]+)", data):
            if not part:
                continue
            if re.fullmatch(r"[ \t\r\n\f]+", part):
                self.pending_space = (self.styles.copy(), self.href)
            else:
                if self.pending_space and self.runs and not self.runs[-1][0].endswith(("\n", " ")):
                    self._emit(" ", *self.pending_space)
                self.pending_space = None
                self._emit(part)

    def result(self):
        if self.runs and self.runs[-1][0].endswith("\n"):
            text, styles, href = self.runs[-1]
            self.runs[-1] = (text[:-1], styles, href)
            if not self.runs[-1][0]:
                self.runs.pop()
        return self.runs


def html_runs(source, collapse_whitespace=False):
    parser = _HelpHTMLParser(collapse_whitespace)
    parser.feed(source)
    parser.close()
    return parser.result()


def _clipboard_fragment(source):
    start = re.search(r"(?im)^StartFragment:\s*(\d+)", source)
    end = re.search(r"(?im)^EndFragment:\s*(\d+)", source)
    if start and end:
        encoded = source.encode("utf-8")
        start_offset, end_offset = int(start.group(1)), int(end.group(1))
        try:
            if 0 < start_offset < end_offset <= len(encoded):
                return encoded[start_offset:end_offset].decode("utf-8")
        except UnicodeDecodeError:
            pass
    marker_start = source.find("<!--StartFragment-->")
    marker_end = source.find("<!--EndFragment-->")
    if marker_start >= 0 and marker_end > marker_start:
        return source[marker_start + len("<!--StartFragment-->"):marker_end]
    return source


def _windows_clipboard_html():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalSize.restype = ctypes.c_size_t
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL

    html_format = user32.RegisterClipboardFormatW("HTML Format")
    if not html_format:
        raise ctypes.WinError(ctypes.get_last_error())
    if not user32.IsClipboardFormatAvailable(html_format):
        return None
    if not user32.OpenClipboard(None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        handle = user32.GetClipboardData(html_format)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        size = kernel32.GlobalSize(handle)
        if not size:
            raise ctypes.WinError(ctypes.get_last_error())
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            data = ctypes.string_at(pointer, size).split(b"\0", 1)[0]
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()
    return _clipboard_fragment(data.decode("utf-8"))


def clipboard_html(widget):
    if sys.platform == "win32":
        return _windows_clipboard_html()
    for data_type in ("text/html", "HTML Format", "public.html"):
        try:
            value = widget.clipboard_get(type=data_type)
        except tk.TclError:
            continue
        if value:
            return _clipboard_fragment(value)
    return None


def _font_tag(widget, styles):
    weight = "bold" if "bold" in styles else "normal"
    slant = "italic" if "italic" in styles else "roman"
    heading = next((styles_name for styles_name in ("heading1", "heading2", "heading3")
                    if styles_name in styles), "")
    if weight == "normal" and slant == "roman" and not heading:
        return None
    key = "_".join((weight, slant, heading or "body"))
    name = f"rich_font_{key}"
    if name not in widget.tag_names():
        base = font.nametofont("TkTextFont", root=widget)
        rendered = base.copy()
        actual = base.actual()
        size = int(actual["size"])
        extra = {"heading1": 6, "heading2": 4, "heading3": 2}.get(heading, 0)
        rendered.configure(
            weight=weight, slant=slant,
            size=size + extra if size >= 0 else size - extra,
        )
        widget._rich_fonts.append(rendered)
        widget.tag_configure(name, font=rendered)
    return name


def _insert_runs(widget, runs, index="insert"):
    if not hasattr(widget, "_rich_links"):
        widget._rich_links = {}
        widget._rich_fonts = []
    cursor = "_rich_cursor"
    widget.mark_set(cursor, index)
    try:
        for text, styles, href in runs:
            start = widget.index(cursor)
            widget.insert(cursor, text)
            end = widget.index(cursor)
            tag = _font_tag(widget, styles)
            if tag:
                widget.tag_add(tag, start, end)
            line_height = next((style for style in styles if re.fullmatch(r"lineheight\d+", style)), "")
            if line_height:
                percentage = int(line_height.removeprefix("lineheight"))
                heading = next((name for name in ("heading1", "heading2", "heading3")
                                if name in styles), "body")
                spacing_tag = f"rich_lineheight_{percentage}_{heading}"
                if spacing_tag not in widget.tag_names():
                    base_font = (font.nametofont(widget.tag_cget(tag, "font"), root=widget)
                                 if tag else font.nametofont("TkTextFont", root=widget))
                    spacing = round(base_font.metrics("linespace") * (percentage - 100) / 100)
                    widget.tag_configure(spacing_tag, spacing2=spacing, spacing3=spacing)
                widget.tag_add(spacing_tag, start, end)
            if "underline" in styles:
                widget.tag_configure("rich_underline", underline=True)
                widget.tag_add("rich_underline", start, end)
            for heading in ("heading1", "heading2", "heading3"):
                if heading in styles:
                    widget.tag_add(f"rich_{heading}", start, end)
            if href:
                links = widget._rich_links
                tag = next((name for name, value in links.items() if value == href), None)
                if tag is None:
                    tag = f"rich_link_{len(links)}"
                    links[tag] = href
                    widget.tag_configure(tag, foreground="#0563c1", underline=True)

                def open_link(_event, name=tag):
                    webbrowser.open(widget._rich_links[name])
                    return "break"

                widget.tag_bind(tag, "<Button-1>", open_link)
                widget.tag_add(tag, start, end)
    finally:
        widget.mark_unset(cursor)


def set_content(widget, value, rich_text):
    state = widget.cget("state")
    if state == "disabled":
        widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget._rich_links = {}
    if not hasattr(widget, "_rich_fonts"):
        widget._rich_fonts = []
    runs = html_runs(value) if rich_text else [(value, frozenset(), "")]
    _insert_runs(widget, runs, "1.0")
    widget.edit_modified(False)
    if state == "disabled":
        widget.configure(state="disabled")


def _restore_blank_lines(runs, plain_text):
    plain_text = plain_text.replace("\r\n", "\n").replace("\r", "\n")
    if not re.search(r"\n[^\S\n]*\n", plain_text):
        return runs, True
    formatted = "".join(text for text, _, _ in runs)
    rich_chars = list(re.finditer(r"\S", formatted))
    plain_chars = list(re.finditer(r"\S", plain_text))
    if "".join(match.group() for match in rich_chars) != "".join(match.group() for match in plain_chars):
        return runs, False

    changes = []
    for index in range(1, len(plain_chars)):
        plain_gap = plain_text[plain_chars[index - 1].end():plain_chars[index].start()]
        breaks = plain_gap.count("\n")
        if breaks < 2:
            continue
        start, end = rich_chars[index - 1].end(), rich_chars[index].start()
        if formatted[start:end].count("\n") < breaks:
            changes.append((start, end, "\n" * breaks))
    if not changes:
        return runs, True

    result = []
    run_index = 0
    run_offset = 0
    position = 0

    def consume(end, keep):
        nonlocal run_index, run_offset, position
        while position < end:
            text, styles, href = runs[run_index]
            length = min(end - position, len(text) - run_offset)
            if keep and length:
                result.append((text[run_offset:run_offset + length], styles, href))
            position += length
            run_offset += length
            if run_offset == len(text):
                run_index += 1
                run_offset = 0

    for start, end, replacement in changes:
        consume(start, True)
        consume(end, False)
        result.append((replacement, frozenset(), ""))
    consume(len(formatted), True)
    return result, True


def paste_html(widget, source, plain_text=None):
    runs = html_runs(source, collapse_whitespace=True)
    if not any(text for text, _, _ in runs):
        return False
    if plain_text is not None:
        runs, matched = _restore_blank_lines(runs, plain_text)
        if not matched:
            messagebox.showwarning(
                "Check Pasted Text",
                "The formatted and plain clipboard text differ. Blank lines may need to be added manually.",
                parent=widget.winfo_toplevel(),
            )
    try:
        start, end = widget.tag_ranges("sel")
    except ValueError:
        start = end = widget.index("insert")
    widget.delete(start, end)
    _insert_runs(widget, runs, start)
    widget.mark_set("insert", f"{start}+{sum(len(text) for text, _, _ in runs)} chars")
    widget.see("insert")
    widget.edit_modified(True)
    return True


def bind_rich_paste(widget, on_rich_paste, is_rich):
    def paste(_event):
        if widget.cget("state") == "disabled":
            return "break"
        try:
            source = clipboard_html(widget)
        except (OSError, UnicodeError) as error:
            messagebox.showerror("Paste Failed", f"Could not read formatted clipboard data: {error}",
                                 parent=widget.winfo_toplevel())
            return "break"
        if source is not None:
            try:
                plain_text = widget.clipboard_get()
            except tk.TclError:
                plain_text = None
                messagebox.showwarning(
                    "Check Pasted Text",
                    "Plain clipboard text is unavailable. Check the paste for missing blank lines.",
                    parent=widget.winfo_toplevel(),
                )
            if paste_html(widget, source, plain_text):
                on_rich_paste()
                return "break"
        if is_rich() and not messagebox.askyesno(
                "Plain Text Paste",
                "The clipboard does not contain supported formatted text. Paste as plain text?",
                parent=widget.winfo_toplevel()):
            return "break"
        return None

    widget.bind("<<Paste>>", paste, add="+")


def rich_html(widget):
    text = widget.get("1.0", "end-1c")
    lines = text.split("\n")
    paragraphs = []
    links = widget._rich_links
    for line_number, line in enumerate(lines, start=1):
        rendered = []
        offset = 0
        while offset < len(line):
            index = f"{line_number}.{offset}"
            active = set(widget.tag_names(index))
            names = set()
            for name in active:
                if name.startswith("rich_font_"):
                    names.update(name.removeprefix("rich_font_").split("_"))
            href = next((links[name] for name in active if name in links), "")
            style = frozenset(names & {"bold", "italic"})
            style |= frozenset(
                name.removeprefix("rich_") for name in active
                if name in ("rich_underline", "rich_heading1", "rich_heading2", "rich_heading3")
            )
            signature = (style, href)
            end = offset + 1
            while end < len(line):
                next_active = set(widget.tag_names(f"{line_number}.{end}"))
                next_names = set()
                for name in next_active:
                    if name.startswith("rich_font_"):
                        next_names.update(name.removeprefix("rich_font_").split("_"))
                next_href = next((links[name] for name in next_active if name in links), "")
                next_style = frozenset(next_names & {"bold", "italic"})
                next_style |= frozenset(
                    name.removeprefix("rich_") for name in next_active
                    if name in ("rich_underline", "rich_heading1", "rich_heading2", "rich_heading3")
                )
                if (next_style, next_href) != signature:
                    break
                end += 1
            value = escape(line[offset:end])
            if "bold" in style:
                value = f"<strong>{value}</strong>"
            if "italic" in style:
                value = f"<em>{value}</em>"
            if "underline" in style:
                value = f"<u>{value}</u>"
            if href:
                value = f'<a href="{escape(href, quote=True)}">{value}</a>'
            rendered.append(value)
            offset = end
        heading = next((level for level in ("heading1", "heading2", "heading3")
                        if f"rich_{level}" in widget.tag_names(f"{line_number}.0")), "")
        tag = {"heading1": "h1", "heading2": "h2", "heading3": "h3"}.get(heading, "p")
        line_start, line_end = f"{line_number}.0", f"{line_number}.end + 1 chars"
        spacing = next((re.fullmatch(r"rich_lineheight_(\d+)_(?:body|heading[123])", name)
                        for name in widget.tag_names()
                        if name.startswith("rich_lineheight_")
                        and (name in widget.tag_names(line_start)
                             or widget.tag_nextrange(name, line_start, line_end))), None)
        attribute = f' style="line-height:{spacing.group(1)}%"' if spacing else ""
        paragraphs.append(f"<{tag}{attribute}>{''.join(rendered)}</{tag}>")
    return "".join(paragraphs)
