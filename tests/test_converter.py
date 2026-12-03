from __future__ import annotations

import csv
from pathlib import Path
import tempfile
import unittest

from openpyxl import Workbook
from pptx import Presentation

from src.converter import collect_input_files, convert_file, resolve_output_path


def _build_minimal_pdf(text: str) -> bytes:
    """Build a valid minimal PDF 1.4 document containing one line of ASCII text."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream_body = f"BT\n/F1 12 Tf\n72 720 Td\n({escaped}) Tj\nET\n".encode("ascii")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        (
            f"4 0 obj\n<< /Length {len(stream_body)} >>\nstream\n".encode("ascii")
            + stream_body
            + b"endstream\nendobj\n"
        ),
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        buf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))

    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


class ConverterTests(unittest.TestCase):
    def test_resolve_output_path_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "report.pdf"
            src.write_bytes(b"dummy")

            # Same directory
            same = resolve_output_path(src, output_dir=None, overwrite=False)
            self.assertEqual(same, root / "report.md")

            # Auto-numbering when file exists and overwrite=False
            same.write_text("existing", encoding="utf-8")
            numbered_1 = resolve_output_path(src, output_dir=None, overwrite=False)
            self.assertEqual(numbered_1, root / "report (1).md")

            numbered_1.write_text("existing 1", encoding="utf-8")
            numbered_2 = resolve_output_path(src, output_dir=None, overwrite=False)
            self.assertEqual(numbered_2, root / "report (2).md")

            # Overwrite=True keeps original name
            over = resolve_output_path(src, output_dir=None, overwrite=True)
            self.assertEqual(over, root / "report.md")

            # Custom directory is created automatically
            custom_dir = root / "out" / "nested"
            custom = resolve_output_path(src, output_dir=custom_dir, overwrite=False)
            self.assertEqual(custom, custom_dir / "report.md")
            self.assertTrue(custom_dir.is_dir())

    def test_collect_input_files_expands_dirs_and_deduplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            direct_file = root / "direct.txt"
            direct_file.write_text("hi", encoding="utf-8")

            folder = root / "docs"
            nested = folder / "sub"
            nested.mkdir(parents=True)
            a_html = folder / "a.html"
            b_txt = nested / "b.txt"
            ignored_md = nested / "already.md"
            ignored_hidden = folder / ".secret.txt"
            ignored_hidden_dir = folder / ".git"
            ignored_hidden_dir.mkdir()
            ignored_in_hidden_dir = ignored_hidden_dir / "config.txt"

            for p in (a_html, b_txt, ignored_md, ignored_hidden, ignored_in_hidden_dir):
                p.write_text("data", encoding="utf-8")

            collected = collect_input_files([direct_file, folder, direct_file, root / "missing.xyz"])
            self.assertEqual(
                collected,
                [direct_file.resolve(), a_html.resolve(), b_txt.resolve()],
            )

    def test_convert_multiple_formats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "md_out"

            # .txt
            txt_path = root / "note.txt"
            txt_path.write_text("Plain text sample line", encoding="utf-8")

            # .html
            html_path = root / "page.html"
            html_path.write_text(
                "<html><body><h1>HTML Title</h1><p>Paragraph content</p></body></html>",
                encoding="utf-8",
            )

            # .csv
            csv_path = root / "table.csv"
            with csv_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["Name", "Score"])
                writer.writerow(["Alice", "95"])

            # .xlsx
            xlsx_path = root / "sheet.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "Data"
            ws.append(["Item", "Qty"])
            ws.append(["Widget", 42])
            wb.save(xlsx_path)

            # .pptx
            pptx_path = root / "slides.pptx"
            prs = Presentation()
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            slide.shapes.title.text = "Slide Heading"
            slide.placeholders[1].text = "Slide Body Text"
            prs.save(pptx_path)

            # .pdf
            pdf_path = root / "doc.pdf"
            pdf_path.write_bytes(_build_minimal_pdf("Minimal PDF Text"))

            expectations = [
                (txt_path, "Plain text sample line"),
                (html_path, "HTML Title"),
                (csv_path, "Alice"),
                (xlsx_path, "Widget"),
                (pptx_path, "Slide Heading"),
                (pdf_path, "Minimal PDF Text"),
            ]

            for src_path, expected_substr in expectations:
                with self.subTest(file=src_path.name):
                    res = convert_file(src_path, output_dir=out_dir, overwrite=True)
                    self.assertTrue(res.success, msg=f"{src_path.name} failed: {res.error}")
                    self.assertIsNotNone(res.output_path)
                    assert res.output_path is not None
                    self.assertTrue(res.output_path.is_file())
                    content = res.output_path.read_text(encoding="utf-8")
                    self.assertIn(expected_substr, content)


if __name__ == "__main__":
    unittest.main()
