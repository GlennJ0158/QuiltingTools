import ctypes
from ctypes import wintypes
import os
import sys
import tkinter as tk
import unittest
from unittest.mock import MagicMock, patch

from quilting.richtext import (
    _clipboard_fragment, _restore_blank_lines, _windows_clipboard_html, clipboard_html, html_runs,
)


class RichTextTests(unittest.TestCase):
    def test_paste_keeps_common_formatting_and_list_markers(self):
        runs = html_runs(
            "<h2>Guide</h2><p><strong>Bold</strong> and <em>italic</em> "
            "<u>underlined</u></p><ul><li>First</li><li>Second</li></ul>"
            "<ol><li>Third</li></ol>"
        )
        self.assertIn(("Guide\n", frozenset(("heading2",)), ""), runs)
        self.assertIn(("Bold", frozenset(("bold",)), ""), runs)
        self.assertIn(("italic", frozenset(("italic",)), ""), runs)
        self.assertIn(("underlined", frozenset(("underline",)), ""), runs)
        self.assertIn(("\n• First\n• Second\n1. Third", frozenset(), ""), runs)

    def test_links_are_limited_to_safe_schemes_and_active_content_is_ignored(self):
        runs = html_runs(
            '<p><a href="javascript:alert(1)">unsafe</a> '
            '<a href="https://example.test/help">safe</a></p>'
            '<script>ignored()</script>'
        )
        self.assertTrue(any("unsafe" in text and not href for text, _, href in runs))
        self.assertIn(("safe", frozenset(), "https://example.test/help"), runs)
        self.assertNotIn("ignored()", "".join(text for text, _, _ in runs))

    def test_word_heading_styles_are_recognized(self):
        runs = html_runs(
            '<p class="MsoTitle">Title</p><p class="MsoHeading2">Section</p>'
            '<p><span style="font-size:16pt">Subsection</span></p>'
        )
        self.assertIn(("Title\n", frozenset(("heading1",)), ""), runs)
        self.assertIn(("Section\nSubsection", frozenset(("heading2",)), ""), runs)

    def test_word_line_breaks_and_inline_formatting_are_retained(self):
        runs = html_runs(
            '<p class="MsoNormal"><b>First</b><br><span style="font-style:italic">Second</span></p>'
        )
        self.assertIn(("First", frozenset(("bold",)), ""), runs)
        self.assertIn(("\n", frozenset(), ""), runs)
        self.assertIn(("Second", frozenset(("italic",)), ""), runs)

    def test_word_source_whitespace_is_collapsed_but_paragraphs_and_breaks_remain(self):
        source = (
            '<p class="MsoNormal">First line of\n'
            '  <b>the same</b>\r\n paragraph<o:p></o:p></p>\r\n'
            '<p class="MsoNormal"><o:p>&nbsp;</o:p></p>\r\n'
            '<p>Next<br>line<br></p><p>Last</p>'
        )
        runs = html_runs(source, collapse_whitespace=True)
        self.assertEqual(
            "".join(text for text, _, _ in runs),
            "First line of the same paragraph\n\nNext\nline\n\nLast",
        )
        self.assertIn(("the same", frozenset(("bold",)), ""), runs)

    def test_saved_paragraphs_preserve_empty_lines_and_typed_spaces(self):
        source = "<p>  First  line </p><p></p><p></p><p>Last</p>"
        self.assertEqual(
            "".join(text for text, _, _ in html_runs(source)),
            "  First  line \n\n\nLast",
        )

    def test_word_percentage_line_spacing_is_paragraph_scoped(self):
        source = (
            '<p class="MsoNormal" style="line-height:200%">'
            '<span style="font-size:14pt;line-height:200%">First.</span></p>'
            '<p style="line-height:150%"><b>Second.</b></p><p>Third.</p>'
        )
        runs = html_runs(source, collapse_whitespace=True)
        self.assertIn(("First.", frozenset(("lineheight200", "heading3")), ""), runs)
        self.assertTrue(any("Second." in text and "lineheight150" in styles
                            for text, styles, _ in runs))
        self.assertTrue(any("Third." in text and not any(style.startswith("lineheight")
                                                       for style in styles)
                            for text, styles, _ in runs))

    def test_clipboard_blank_lines_are_restored_without_losing_formatting(self):
        runs = html_runs("<p><b>First</b></p><p><i>Second</i></p>", collapse_whitespace=True)
        restored, matched = _restore_blank_lines(runs, "First\r\n\r\nSecond")
        self.assertTrue(matched)
        self.assertEqual("".join(text for text, _, _ in restored), "First\n\nSecond")
        self.assertIn(("First", frozenset(("bold",)), ""), restored)
        self.assertIn(("Second", frozenset(("italic",)), ""), restored)
        again, matched = _restore_blank_lines(restored, "First\r\n\r\nSecond")
        self.assertTrue(matched)
        self.assertEqual(again, restored)

    def test_clipboard_blank_line_replacement_crosses_style_boundaries(self):
        runs = html_runs("<p>First<b> </b><i>Second</i></p>", collapse_whitespace=True)
        restored, matched = _restore_blank_lines(runs, "First\n \n\nSecond")
        self.assertTrue(matched)
        self.assertEqual("".join(text for text, _, _ in restored), "First\n\n\nSecond")
        self.assertIn(("Second", frozenset(("italic",)), ""), restored)

    def test_mismatched_clipboard_text_does_not_change_rich_runs(self):
        runs = html_runs("<p>First</p><p>Different</p>", collapse_whitespace=True)
        restored, matched = _restore_blank_lines(runs, "First\n\nSecond")
        self.assertFalse(matched)
        self.assertEqual(restored, runs)

    def test_windows_html_clipboard_uses_fragment_markers(self):
        source = (
            "Version:1.0\r\nStartHTML:00000000\r\nEndHTML:00000000\r\n"
            "StartFragment:00000000\r\nEndFragment:00000000\r\n"
            "<html><body><!--StartFragment--><b>selected</b><!--EndFragment--></body></html>"
        )
        self.assertEqual(_clipboard_fragment(source), "<b>selected</b>")

    def test_windows_clipboard_reads_html_bytes_and_utf8_fragment_offsets(self):
        prefix = "<html><body>é<!--StartFragment-->"
        fragment = "<b>Quilt café</b>"
        suffix = "<!--EndFragment--></body></html>"
        header = "Version:1.0\r\nStartFragment:{:010d}\r\nEndFragment:{:010d}\r\n"
        header_length = len(header.format(0, 0).encode("utf-8"))
        start = header_length + len(prefix.encode("utf-8"))
        end = start + len(fragment.encode("utf-8"))
        data = (header.format(start, end) + prefix + fragment + suffix).encode("utf-8")
        buffer = ctypes.create_string_buffer(data)
        user32, kernel32 = MagicMock(), MagicMock()
        user32.RegisterClipboardFormatW.return_value = 49152
        user32.IsClipboardFormatAvailable.return_value = 1
        user32.OpenClipboard.return_value = 1
        user32.GetClipboardData.return_value = 123
        kernel32.GlobalSize.return_value = len(buffer)
        kernel32.GlobalLock.return_value = ctypes.addressof(buffer)
        with patch("quilting.richtext.ctypes.WinDLL", side_effect=[user32, kernel32], create=True):
            self.assertEqual(_windows_clipboard_html(), fragment)
        user32.GetClipboardData.assert_called_once_with(49152)
        kernel32.GlobalUnlock.assert_called_once_with(123)
        user32.CloseClipboard.assert_called_once_with()

    def test_windows_clipboard_absent_html_does_not_open_clipboard(self):
        user32, kernel32 = MagicMock(), MagicMock()
        user32.RegisterClipboardFormatW.return_value = 49152
        user32.IsClipboardFormatAvailable.return_value = 0
        with patch("quilting.richtext.ctypes.WinDLL", side_effect=[user32, kernel32], create=True):
            self.assertIsNone(_windows_clipboard_html())
        user32.OpenClipboard.assert_not_called()

    def test_windows_uses_native_reader_instead_of_tk_clipboard(self):
        widget = MagicMock()
        with patch("quilting.richtext.sys.platform", "win32"), \
                patch("quilting.richtext._windows_clipboard_html", return_value="<b>Word</b>"):
            self.assertEqual(clipboard_html(widget), "<b>Word</b>")
        widget.clipboard_get.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32" and os.environ.get("QUILTING_TEST_CLIPBOARD") == "1",
                         "requires an isolated Windows clipboard")
    def test_native_windows_clipboard_round_trip(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
        user32.RegisterClipboardFormatW.restype = wintypes.UINT
        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.EmptyClipboard.restype = wintypes.BOOL
        user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        user32.SetClipboardData.restype = wintypes.HANDLE
        user32.CloseClipboard.restype = wintypes.BOOL
        kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalFree.restype = wintypes.HGLOBAL

        payload = (b"Version:1.0\r\nStartFragment:0000000000\r\nEndFragment:0000000000\r\n"
                   b"<!--StartFragment--><p><b>Word</b></p><!--EndFragment-->\0")
        window = tk.Tk()
        window.withdraw()
        self.addCleanup(window.destroy)
        handle = kernel32.GlobalAlloc(0x0002, len(payload))
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                raise ctypes.WinError(ctypes.get_last_error())
            ctypes.memmove(pointer, payload, len(payload))
            kernel32.GlobalUnlock(handle)
            if not user32.OpenClipboard(window.winfo_id()):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                if not user32.EmptyClipboard():
                    raise ctypes.WinError(ctypes.get_last_error())
                format_id = user32.RegisterClipboardFormatW("HTML Format")
                if not format_id or not user32.SetClipboardData(format_id, handle):
                    raise ctypes.WinError(ctypes.get_last_error())
                handle = None
            finally:
                user32.CloseClipboard()
        finally:
            if handle:
                kernel32.GlobalFree(handle)
        self.assertEqual(_windows_clipboard_html(), "<p><b>Word</b></p>")


if __name__ == "__main__":
    unittest.main()
