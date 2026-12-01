"""Unit tests: framing + validation (no sockets needed)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from chat import protocol as P


def frame(**kw):
    return P.encode(kw)


class FramingTests(unittest.TestCase):
    def test_single_frame(self):
        self.assertEqual(len(P.FrameDecoder().feed(frame(type="msg", text="hi"))), 1)

    def test_combined_frames_in_one_read(self):
        data = frame(type="msg", text="a") + frame(type="msg", text="b") + frame(type="msg", text="c")
        lines = P.FrameDecoder().feed(data)
        self.assertEqual([P.parse_line(l)["text"] for l in lines], ["a", "b", "c"])

    def test_frame_split_across_reads(self):
        data = frame(type="msg", text="hello world")
        d = P.FrameDecoder()
        self.assertEqual(d.feed(data[:10]), [])
        self.assertEqual(d.pending, 10)
        lines = d.feed(data[10:])
        self.assertEqual(P.parse_line(lines[0])["text"], "hello world")
        self.assertEqual(d.pending, 0)

    def test_one_byte_at_a_time(self):
        data = frame(type="msg", text="x") * 3
        d, out = P.FrameDecoder(), []
        for i in range(len(data)):
            out += d.feed(data[i:i + 1])
        self.assertEqual(len(out), 3)

    def test_multibyte_char_split_across_reads(self):
        data = frame(type="msg", text="h\u00e9llo \u4f60\u597d")
        cut = data.index("\u00e9".encode("utf-8")) + 1          # middle of the 2-byte char
        d = P.FrameDecoder()
        self.assertEqual(d.feed(data[:cut]), [])
        lines = d.feed(data[cut:])
        self.assertEqual(P.parse_line(lines[0])["text"], "h\u00e9llo \u4f60\u597d")

    def test_newline_in_text_is_escaped(self):
        data = P.encode({"type": "msg", "text": "a\nb"})
        self.assertEqual(data.count(b"\n"), 1)

    def test_blank_lines_ignored(self):
        lines = P.FrameDecoder().feed(b"\n\n" + frame(type="users") + b"\n\n")
        self.assertEqual(len(lines), 1)

    def test_oversized_frame_with_newline(self):
        with self.assertRaises(P.FrameTooLong):
            P.FrameDecoder(max_line=100).feed(b"x" * 200 + b"\n")

    def test_oversized_frame_without_newline(self):
        d = P.FrameDecoder(max_line=100)
        d.feed(b"x" * 60)
        with self.assertRaises(P.FrameTooLong):
            d.feed(b"x" * 60)


class ParseTests(unittest.TestCase):
    def bad(self, raw):
        with self.assertRaises(P.ProtocolError):
            P.parse_line(raw)

    def test_rejects_garbage(self):
        self.bad(b"garbage")
        self.bad(b"{not json")

    def test_rejects_non_object_json(self):
        for raw in (b"123", b"[]", b'"str"', b"null", b"true"):
            self.bad(raw)

    def test_rejects_bad_utf8(self):
        self.bad(b"\xff\xfe{}")

    def test_rejects_unknown_or_missing_type(self):
        self.bad(b'{"type":"hack"}')
        self.bad(b'{"text":"x"}')

    def test_username_rules(self):
        self.assertEqual(P.validate_username("alice_1"), "alice_1")
        for n in ("", "a b", "x" * 21, "al!ce", "Admin", "SERVER", None, 5):
            with self.assertRaises(P.ProtocolError):
                P.validate_username(n)

    def test_text_rules(self):
        self.assertEqual(P.validate_text("  hi\x00 there \n"), "hi there")
        for t in ("", "   ", "x" * 1001, None, 3):
            with self.assertRaises(P.ProtocolError):
                P.validate_text(t)


if __name__ == "__main__":
    unittest.main(verbosity=2)
