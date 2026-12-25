"""Opt-in integration checks for the locally configured Ollama model and desktop Office."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from docx import Document
from openpyxl import Workbook

from agents.pdf_agent import PDFAgent
from core.router import Router


@unittest.skipUnless(os.getenv("TEST_OLLAMA"), "Set TEST_OLLAMA to exercise the local model")
class RoutingTest(unittest.TestCase):
    def test_detailed_summary_from_downloads(self):
        command = "Give me a detailed summary of pages 2-3 of Guide.pdf in Downloads."
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            "agents.document_paths.SHORTCUTS", {"downloads": folder}
        ):
            with pymupdf.open() as doc:
                for heading in ("Introduction", "Methods", "Results", "Conclusion"):
                    doc.new_page().insert_text((50, 80), heading)
                doc.save(Path(folder) / "Guide.pdf")
            agent = PDFAgent()
            with patch.object(agent, "_ask", return_value="Summary") as ask:
                self.assertEqual(agent.safe_run(command), "Summary")
                ask.assert_called_once_with("Write a detailed summary.", "Page 2\nMethods\n\nPage 3\nResults")

    def test_merge_save_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            downloads = Path(folder) / "Downloads"
            desktop = Path(folder) / "Desktop"
            downloads.mkdir()
            for name in ("Guide", "Appendix"):
                with pymupdf.open() as doc:
                    doc.new_page().insert_text((50, 80), name)
                    doc.save(downloads / f"{name}.pdf")
            router, agent = Router(), PDFAgent()
            with patch.dict("agents.document_paths.SHORTCUTS", {"downloads": str(downloads), "desktop": str(desktop)}):
                for target in (downloads, desktop):
                    command = ("Merge Guide.pdf and Appendix.pdf from Downloads, in that order. "
                               f"Save as Combined.pdf in {target.name}")
                    self.assertEqual(router.route(command), "pdf")
                    output = target / "Combined.pdf"
                    self.assertEqual(agent.safe_run(command), f"Saved {output}")
                    with pymupdf.open(output) as merged:
                        self.assertEqual([page.get_text().strip() for page in merged], ["Guide", "Appendix"])

    def test_resume_extraction_from_downloads(self):
        command = "Extract all the text from Resume_24pw26.pdf in Downloads."
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            "agents.document_paths.SHORTCUTS", {"downloads": folder}
        ):
            with pymupdf.open() as doc:
                doc.new_page().insert_text((50, 80), "First page")
                doc.new_page().insert_text((50, 80), "Second page")
                doc.save(Path(folder) / "Resume_24pw26.pdf")
            self.assertEqual(Router().route(command), "pdf")
            self.assertEqual(PDFAgent().safe_run(command), "Page 1\nFirst page\n\nPage 2\nSecond page")

    def test_resume_summary_from_downloads(self):
        command = "Summarize Resume_24pw26.pdf in my Downloads folder."
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            "agents.document_paths.SHORTCUTS", {"downloads": folder}
        ):
            with pymupdf.open() as doc:
                doc.new_page().insert_text((50, 80), "Experience")
                doc.new_page().insert_text((50, 80), "Education")
                doc.save(Path(folder) / "Resume_24pw26.pdf")
            self.assertEqual(Router().route(command), "pdf")
            agent = PDFAgent()
            with patch.object(agent, "_ask", return_value="Summary") as ask:
                self.assertEqual(agent.safe_run(command), "Summary")
                self.assertEqual(ask.call_args.args[1], "Page 1\nExperience\n\nPage 2\nEducation")

    def test_routes(self):
        router = Router()
        for command, expected in [
            ("Delete report.pdf from Downloads", "filesystem"),
            ("Remove page 2 from report.pdf", "pdf"),
            ("Convert report.docx to PDF", "pdf"),
            ("Add a heading to report.docx", "word"),
            ("Search my indexed documents for tides", "rag"),
            ("What causes the tides?", "general"),
        ]:
            with self.subTest(command=command):
                self.assertEqual(router.route(command), expected)

    def test_pdf_dispatch(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "report.pdf"
            with pymupdf.open() as doc:
                doc.new_page().insert_text((50, 80), "A small document.")
                doc.save(source)
            self.assertIn("Words: 3", PDFAgent().safe_run(f'Count the words in "{source}".'))


@unittest.skipUnless(os.getenv("TEST_OFFICE"), "Set TEST_OFFICE on a machine with Word and Excel")
class OfficeTest(unittest.TestCase):
    def test_office_exports(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            agent = PDFAgent()
            word = Document()
            word.add_paragraph("Quarterly report")
            word.save(root / "report.docx")
            agent.word_to_pdf({"path": folder, "name": "report.docx"})
            with pymupdf.open(root / "report.pdf") as doc:
                self.assertIn("Quarterly report", doc[0].get_text())
            book = Workbook()
            book.active["A1"] = "Excluded sheet"
            book.create_sheet("Revenue")["A1"] = "Selected sheet"
            book.save(root / "budget.xlsx")
            agent.excel_to_pdf({"path": folder, "name": "budget.xlsx", "worksheets": ["Revenue"],
                                "orientation": "landscape", "scale": "fit-page"})
            with pymupdf.open(root / "budget.pdf") as doc:
                self.assertEqual(len(doc), 1)
                self.assertIn("Selected sheet", doc[0].get_text())
                self.assertGreater(doc[0].rect.width, doc[0].rect.height)
