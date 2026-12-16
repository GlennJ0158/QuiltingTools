import unittest

from quilting.richtext import _clipboard_fragment, html_runs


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

    def test_windows_html_clipboard_uses_fragment_markers(self):
        source = (
            "Version:1.0\r\nStartHTML:00000000\r\nEndHTML:00000000\r\n"
            "StartFragment:00000000\r\nEndFragment:00000000\r\n"
            "<html><body><!--StartFragment--><b>selected</b><!--EndFragment--></body></html>"
        )
        self.assertEqual(_clipboard_fragment(source), "<b>selected</b>")


if __name__ == "__main__":
    unittest.main()
