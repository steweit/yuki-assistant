#!/usr/bin/env python3
"""Suite unittest per DocumentExtractor (Yukikoe Document Engine 0.2)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import io
import json
import unittest
import zipfile

from app.document_tool import DocumentExtractor, ExtractOptions


def _make_docx_bytes() -> bytes:
    from docx import Document

    doc = Document()
    doc.add_heading("Titolo 日本語", level=1)
    doc.add_paragraph("Paragrafo in italiano con English e 日本語のテスト.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Parola"
    table.cell(0, 1).text = "Significato"
    table.cell(1, 0).text = "食べる"
    table.cell(1, 1).text = "Mangiare"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_xlsx_bytes() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws1 = wb.active
    ws1.title = "Dati"
    ws1["A1"] = "Valore1"
    ws1["B1"] = 10
    ws1["B2"] = 20
    ws1["B3"] = "=SUM(B1:B2)"

    ws2 = wb.create_sheet("Note")
    ws2["A1"] = "日本語のメモ"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_pdf_bytes(pages: list[str]) -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for text in pages:
        if text:
            c.drawString(72, 750, text)
        c.showPage()
    c.save()
    return buf.getvalue()


class TestDocumentExtractorV02(unittest.TestCase):
    def setUp(self) -> None:
        self.ext = DocumentExtractor()

    # --- 10 test base conservati dalla 0.1 ---
    def test_txt_japanese_and_italian(self) -> None:
        raw = "Ciao こんにちは World!".encode("utf-8")
        res = self.ext.extract_bytes(raw, filename="note.txt")
        self.assertEqual(res.detected_format, "txt")
        self.assertIn("こんにちは", res.text)
        self.assertFalse(res.errors)

    def test_markdown_sections(self) -> None:
        raw = "# Introduzione\nTesto 1\n## Sezione 日本語\nTesto 2".encode("utf-8")
        res = self.ext.extract_bytes(raw, filename="readme.md")
        self.assertEqual(res.detected_format, "md")
        self.assertGreaterEqual(len(res.sections), 2)
        self.assertIn("Sezione 日本語", res.text)

    def test_json_valid_and_invalid(self) -> None:
        ok = json.dumps({"chiave": "値", "num": 42}, ensure_ascii=False).encode("utf-8")
        res_ok = self.ext.extract_bytes(ok, filename="data.json")
        self.assertEqual(res_ok.detected_format, "json")
        self.assertIn("値", res_ok.text)

        res_bad = self.ext.extract_bytes(b"{invalid json", filename="bad.json")
        self.assertTrue(res_bad.errors)

    def test_csv_semicolon_and_shift_jis(self) -> None:
        raw = "単語;意味\n食べる;mangiare\n".encode("cp932")
        res = self.ext.extract_bytes(raw, filename="vocab.csv")
        self.assertEqual(res.detected_format, "csv")
        self.assertEqual(res.metadata.get("delimiter"), ";")
        self.assertEqual(res.metadata.get("headers"), ["単語", "意味"])
        self.assertIn("食べる", res.text)

    def test_docx_order_and_table(self) -> None:
        raw = _make_docx_bytes()
        res = self.ext.extract_bytes(raw, filename="sample.docx")
        self.assertEqual(res.detected_format, "docx")
        self.assertFalse(res.errors)
        self.assertIn("Titolo 日本語", res.text)
        self.assertIn("食べる | Mangiare", res.text)

    def test_xlsx_sheets_and_formulas(self) -> None:
        raw = _make_xlsx_bytes()
        res = self.ext.extract_bytes(raw, filename="sheet.xlsx")
        self.assertEqual(res.detected_format, "xlsx")
        self.assertFalse(res.errors)
        self.assertEqual(res.metadata.get("sheet_names"), ["Dati", "Note"])
        self.assertIn("=SUM(B1:B2)", res.text)
        # Verifica data_type == 'f' nella cella B3
        cells = res.sections[0].reference["cells"]
        b3 = next(c for c in cells if c["cell"] == "B3")
        self.assertTrue(b3["is_formula"])
        self.assertEqual(b3["data_type"], "f")

    def test_pdf_multipage(self) -> None:
        raw = _make_pdf_bytes(["Page 1: Hello Yukikoe PDF test", "Page 2: Second page content"])
        res = self.ext.extract_bytes(raw, filename="multi.pdf")
        self.assertEqual(res.detected_format, "pdf")
        self.assertFalse(res.errors)
        self.assertEqual(res.metadata.get("total_pages"), 2)
        self.assertFalse(res.needs_ocr)

    def test_empty_and_unsupported_and_oversized(self) -> None:
        self.assertTrue(self.ext.extract_bytes(b"", filename="empty.txt").warnings)
        self.assertTrue(self.ext.extract_bytes(b"\x00\x01\x02", filename="file.bin").errors)
        opts = ExtractOptions(max_file_bytes=5)
        self.assertTrue(self.ext.extract_bytes(b"1234567890", filename="big.txt", options=opts).errors)

    def test_zip_bomb_protection(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("word/document.xml", "A" * 500_000)
        opts = ExtractOptions(max_zip_uncompressed_bytes=100_000)
        self.assertTrue(self.ext.extract_bytes(buf.getvalue(), filename="bomb.docx", options=opts).errors)

    def test_wrong_extension_detection(self) -> None:
        raw = _make_docx_bytes()
        res = self.ext.extract_bytes(raw, filename="renamed.txt")
        self.assertEqual(res.detected_format, "docx")
        self.assertTrue(any("Estensione" in w for w in res.warnings))

    # --- Nuovi test 0.2 ---
    def test_max_output_chars_applies_to_sections(self) -> None:
        raw = ("A" * 1000).encode("utf-8")
        opts = ExtractOptions(max_output_chars=10)
        res = self.ext.extract_bytes(raw, filename="long.txt", options=opts)
        self.assertTrue(res.truncated)
        self.assertEqual(len(res.text), 10)
        self.assertLessEqual(sum(len(s.text) for s in res.sections), 10)

    def test_pdf_text_and_blank_not_confirmed_scan(self) -> None:
        raw = _make_pdf_bytes(["Pagina 1 con testo", ""])
        res = self.ext.extract_bytes(raw, filename="mixed.pdf")
        self.assertFalse(res.needs_ocr)
        self.assertEqual(res.ocr_candidate_pages, [])

    def test_binary_renamed_as_txt_rejected(self) -> None:
        raw = bytes([0x00, 0xFF, 0x01, 0x02, 0x03, 0x00, 0xFE])
        res = self.ext.extract_bytes(raw, filename="fake.txt")
        self.assertTrue(res.errors)

    def test_utf16_bom_japanese(self) -> None:
        raw = "日本語 UTF-16 テスト".encode("utf-16")
        res = self.ext.extract_bytes(raw, filename="jp_utf16.txt")
        self.assertFalse(res.errors)
        self.assertEqual(res.metadata.get("encoding"), "utf-16")
        self.assertIn("日本語", res.text)

    def test_invalid_options_rejected(self) -> None:
        res = self.ext.extract_bytes(b"ok", filename="a.txt", options=ExtractOptions(max_pages=0))
        self.assertTrue(res.errors)

    def test_selected_pages_and_sheets(self) -> None:
        pdf_raw = _make_pdf_bytes(["One", "Two", "Three"])
        res_pdf = self.ext.extract_bytes(pdf_raw, filename="p.pdf", options=ExtractOptions(selected_pages=[2]))
        self.assertEqual(len(res_pdf.sections), 1)
        self.assertIn("Two", res_pdf.text)

        xlsx_raw = _make_xlsx_bytes()
        res_xlsx = self.ext.extract_bytes(xlsx_raw, filename="x.xlsx", options=ExtractOptions(selected_sheets=["Note"]))
        self.assertEqual(len(res_xlsx.sections), 1)
        self.assertIn("日本語のメモ", res_xlsx.text)

    def test_concurrent_extraction(self) -> None:
        raw = "Concurrent test 日本語".encode("utf-8")
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda i: self.ext.extract_bytes(raw, filename=f"f{i}.txt"), range(8)))
        self.assertTrue(all(not r.errors and "日本語" in r.text for r in results))




class TestDocumentLimits(unittest.TestCase):
    def test_utf32(self):
        r=DocumentExtractor().extract_bytes("test 日本語".encode("utf-32"),filename="a.txt")
        self.assertEqual(r.text,"test 日本語")
        self.assertFalse(r.errors)

    def test_markdown_budget(self):
        r=DocumentExtractor().extract_bytes(b"# One\na\n# Two\nb",filename="a.md",
                                           options=ExtractOptions(max_sections=1))
        self.assertTrue(r.truncated)

    def test_real_scan_and_blank(self):
        from PIL import Image
        from reportlab.pdfgen import canvas
        from reportlab.lib.utils import ImageReader
        buf=io.BytesIO()
        c=canvas.Canvas(buf)
        c.drawImage(ImageReader(Image.new("RGB",(20,20),"red")),10,10)
        c.showPage();c.showPage();c.save()
        r=DocumentExtractor().extract_bytes(buf.getvalue(),filename="scan.pdf")
        self.assertTrue(r.needs_ocr)
        self.assertEqual(r.ocr_candidate_pages,[1])

    def test_large_xlsx_reference(self):
        from openpyxl import Workbook
        wb=Workbook()
        wb.active["A1"]="a"*20000
        out=io.BytesIO();wb.save(out)
        r=DocumentExtractor().extract_bytes(out.getvalue(),filename="large.xlsx",
            options=ExtractOptions(max_output_chars=100,max_zip_ratio=1000))
        self.assertTrue(r.truncated)
        self.assertLessEqual(len(r.text),100)
        self.assertNotIn("a"*1000,r.to_json())

if __name__ == "__main__":
    unittest.main()
