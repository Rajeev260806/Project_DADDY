import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pymupdf
from docx import Document
from openpyxl import load_workbook

from agents.pdf_agent import PDFAgent
from core.router import Router


class PDFOperationsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.agent = PDFAgent()
        self.data = {"path": folder.name, "name": "sample.pdf"}
        self.source = self.root / "sample.pdf"
        with pymupdf.open() as doc:
            for word in ("Apple", "APPLE", "Pear"):
                doc.new_page().insert_text((60, 80), word)
            doc.save(self.source)
        self.digest = hashlib.sha256(self.source.read_bytes()).digest()

    def run_op(self, action, **kwargs):
        return getattr(self.agent, action)({**self.data, **kwargs})

    def test_unsupported_pdf_requests_stop_before_file_operations(self):
        router = Router()
        router.llm = self.agent.llm = Mock()
        for command in (
            "Delete pages 2-3 from sample.pdf and save as Short.pdf.",
            "Reorder the pages of sample.pdf to 3, 2, 1.",
            "Duplicate page 1 of sample.pdf.",
            "Convert Letter.docx in Downloads to a PDF named FromWord.pdf.",
            "Convert Budget.xlsx in Downloads to a PDF named FromExcel.pdf.",
            "Convert Notes.txt in Downloads to a PDF named FromText.pdf.",
        ):
            with self.subTest(command=command):
                self.assertEqual(router.route(command), "pdf")
                self.assertIn("supported PDF operation", self.agent.safe_run(command))
        self.assertEqual(self.agent.llm.mock_calls, [])

    def test_pdf_to_word_without_ollama(self):
        self.source.rename(self.root / "Tables.pdf")
        command = "Convert Tables.pdf in Downloads into an editable Word document named EditableTables.docx."
        router = Router()
        router.llm = self.agent.llm = Mock()
        with patch.dict("agents.document_paths.SHORTCUTS", {"downloads": str(self.root)}):
            self.assertEqual(router.route(command), "pdf")
            result = self.agent.safe_run(command)
        target = self.root / "EditableTables.docx"
        self.assertIn(str(target), result)
        self.assertIn("Apple", " ".join(p.text for p in Document(target).paragraphs))
        self.assertEqual(router.llm.mock_calls, [])

    def test_questions_with_optional_page_filter(self):
        self.agent._ask = Mock(return_value="Quiz")
        options = {"count": 5, "difficulty": "easy", "question_type": "mcq"}
        for selection in (None, "", "  ", [], [""], "all pages", "2"):
            with self.subTest(selection=selection):
                self.assertEqual(self.run_op("generate_questions", pages=selection, **options), "Quiz")
                task, evidence = self.agent._ask.call_args.args
                self.assertIn("5 numbered easy mcq questions with answers", task)
                expected = "Page 2\nAPPLE" if selection == "2" else "Page 1\nApple\n\nPage 2\nAPPLE\n\nPage 3\nPear"
                self.assertEqual(evidence, expected)
        with self.assertRaises(ValueError):
            self.run_op("generate_questions", pages="1,", **options)

    def test_repeated_hard_quiz_uses_only_requested_pages(self):
        self.source.rename(self.root / "Guide.pdf")
        self.agent.llm = Mock()
        self.agent._ask = Mock(return_value="Quiz")
        prefix = "Generate 5 hard multiple-choice questions with answers from "
        with patch.dict("agents.document_paths.SHORTCUTS", {"downloads": str(self.root)}):
            for scope in ("", "", "", "pages 1,3 of "):
                self.assertEqual(self.agent.safe_run(prefix + scope + "Guide.pdf in Downloads"), "Quiz")
                task, evidence = self.agent._ask.call_args.args
                self.assertIn("5 numbered hard mcq questions with answers", task)
                expected = "Page 1\nApple\n\nPage 3\nPear" if scope else "Page 1\nApple\n\nPage 2\nAPPLE\n\nPage 3\nPear"
                self.assertEqual(evidence, expected)
        self.agent.llm.bind.assert_not_called()

    def test_compare_original_and_revised_routes_to_pdf(self):
        command = ("Compare the original Guide.pdf with the revised GuideRevised.pdf in Downloads. "
                   "Identify additions, deletions, modifications, and similarities.")
        for filename, version in [("Guide.pdf", "First edition"), ("GuideRevised.pdf", "Second edition")]:
            with pymupdf.open() as doc:
                doc.new_page().insert_text((60, 80), f"Guide\n{version}")
                doc.save(self.root / filename)
        router = Router()
        router.llm = Mock()
        self.assertEqual(router.route(command), "pdf")
        router.llm.invoke.assert_not_called()
        self.agent._ask = Mock(return_value="Comparison")
        with patch.dict("agents.document_paths.SHORTCUTS", {"downloads": str(self.root)}):
            self.assertEqual(self.agent.safe_run(command), "Comparison")
        evidence = self.agent._ask.call_args.args[1]
        self.assertIn("Shared material:", evidence)
        self.assertIn("original:\nFirst edition\nRevised:\nSecond edition", evidence)

    def test_summary_respects_stated_downloads(self):
        self.source.rename(self.root / "Guide.pdf")
        command = "Could you provide a detailed summary of pages 2-3 of Guide.pdf in Downloads?"
        self.agent.llm = Mock()
        self.agent.llm.bind.return_value.invoke.return_value.content = (
            '{"action":"summarize_page","pages":"2-3","detail":"detailed","name":"Guide.pdf","path":"Documents"}'
        )
        self.agent._ask = Mock(return_value="Summary")
        with patch.dict("agents.document_paths.SHORTCUTS", {"downloads": str(self.root)}):
            self.assertEqual(self.agent.safe_run(command), "Summary")
        self.agent._ask.assert_called_once_with("Write a detailed summary.", "Page 2\nAPPLE\n\nPage 3\nPear")

    def test_named_summary_scope_through_router(self):
        self.source.rename(self.root / "Guide.pdf")
        router = Router()
        router.llm = self.agent.llm = Mock()
        self.agent._ask = Mock(return_value="Summary")
        full = "Page 1\nApple\n\nPage 2\nAPPLE\n\nPage 3\nPear"
        cases = [
            ("Give me a concise summary of Guide.pdf in Downloads.", "concise", full),
            ("Summarize Guide.pdf in Downloads.", "concise", full),
            ("Give me a detailed summary of pages 2-3 of Guide.pdf in Downloads.", "detailed", "Page 2\nAPPLE\n\nPage 3\nPear"),
        ]
        with patch.dict("agents.document_paths.SHORTCUTS", {"downloads": str(self.root)}):
            for command, detail, evidence in cases:
                with self.subTest(command=command):
                    self.assertEqual(router.route(command), "pdf")
                    self.assertEqual(self.agent.safe_run(command), "Summary")
                    self.agent._ask.assert_called_with(f"Write a {detail} summary.", evidence)
        self.assertEqual(self.agent.llm.mock_calls, [])

    def test_insert_from_shared_folder(self):
        self.source.rename(self.root / "Guide.pdf")
        with pymupdf.open() as appendix:
            for title in ("Appendix one", "Appendix two"):
                appendix.new_page().insert_text((60, 80), title)
            appendix.save(self.root / "Appendix.pdf")
        command = ("Insert page 2 of Appendix.pdf before page 3 of Guide.pdf. "
                   "Both files are in Downloads. Save as Inserted.pdf.")
        target = self.root / "Inserted.pdf"
        with patch.dict("agents.document_paths.SHORTCUTS", {"downloads": str(self.root)}):
            self.assertEqual(self.agent.safe_run(command), f"Saved {target}")
        with pymupdf.open(target) as doc:
            self.assertEqual([p.get_text().strip() for p in doc], ["Apple", "APPLE", "Appendix two", "Pear"])

    def test_extract_pages_with_named_output(self):
        source = self.root / "Guide.pdf"
        with pymupdf.open() as doc:
            for number in range(1, 5):
                doc.new_page().insert_text((60, 80), f"Original page {number}")
            doc.save(source)
        with patch.dict("agents.document_paths.SHORTCUTS", {"downloads": str(self.root)}):
            for phrase in ("into", "as", "and save the result as"):
                with self.subTest(phrase=phrase):
                    output = self.root / "Excerpt.pdf"
                    command = f"Extract pages 4 and 2, in that order, from Guide.pdf in Downloads {phrase} Excerpt.pdf."
                    self.assertEqual(self.agent.safe_run(command), f"Saved {output}")
                    with pymupdf.open(output) as doc:
                        self.assertEqual([p.get_text().strip() for p in doc], ["Original page 4", "Original page 2"])
                    self.assertIn("Output already exists", self.agent.safe_run(command))
                    output.unlink()

    def test_named_split_remaining_from_downloads(self):
        self.source.rename(self.root / "Guide.pdf")
        self.agent.llm = Mock(side_effect=AssertionError("Explicit splits need no LLM"))
        command = ("Split Guide.pdf in Downloads into two PDFs. Save pages 1-2 as FirstHalf1.pdf "
                   "and remaining pages as SecondHalf1.pdf.")
        with patch.dict("agents.document_paths.SHORTCUTS", {"downloads": str(self.root)}):
            self.assertIn("Saved:", self.agent.safe_run(command))
        for name, expected in [("FirstHalf1.pdf", ["Apple", "APPLE"]), ("SecondHalf1.pdf", ["Pear"])]:
            with pymupdf.open(self.root / name) as doc:
                self.assertEqual([page.get_text().strip() for page in doc], expected)
        self.agent.llm.bind.assert_not_called()

    def test_split_complement_in_original_order(self):
        self.run_op("split", ranges=["the rest", 2], output_names=["rest.pdf", "middle.pdf"])
        with pymupdf.open(self.root / "rest.pdf") as doc:
            self.assertEqual([page.get_text().strip() for page in doc], ["Apple", "Pear"])
        with self.assertRaisesRegex(ValueError, "no remaining pages"):
            self.run_op("split", ranges=["1-3", "remaining"])
        with self.assertRaisesRegex(ValueError, "only one output"):
            self.run_op("split", ranges=["the rest", "remaining"])

    def test_summary_dispatch_uses_page_selection(self):
        self.agent._ask = Mock(return_value="summary")
        for parsed, expected in [
            ({"action": "summarize_page"}, "Page 1\nApple\n\nPage 2\nAPPLE\n\nPage 3\nPear"),
            ({"action": "summarize", "pages": 3}, "Page 3\nPear"),
        ]:
            self.agent.parse_command = Mock(return_value={**self.data, **parsed})
            self.assertEqual(self.agent.safe_run("Summarize the PDF"), "summary")
            self.assertEqual(self.agent._ask.call_args.args[1], expected)

    def test_read_search_count(self):
        self.assertEqual(self.run_op("extract_text", pages="3,1"), "Page 3\nPear\n\nPage 1\nApple")
        self.assertIn("Words: 3\nCharacters: 14\nPages: 3", self.run_op("word_count"))
        self.assertIn("2 occurrence", self.run_op("search_text", query="apple"))
        self.assertIn("1 occurrence", self.run_op("search_text", query="Apple", case_sensitive=True))
        self.run_op("search_text", query="Pear", output_name="results.md")
        self.assertIn("Page 3", (self.root / "results.md").read_text())

    def test_scan(self):
        with pymupdf.open() as original, pymupdf.open() as scan:
            page = original.new_page()
            page.insert_text((60, 80), "Pineapple", fontsize=24)
            image = page.get_pixmap(dpi=150).tobytes("png")
            scanned_page = scan.new_page()
            scanned_page.insert_image(scanned_page.rect, stream=image)
            scan.save(self.root / "scan.pdf")
        try:
            tessdata = Path(pymupdf.get_tessdata())
            available = (tessdata / "eng.traineddata").is_file()
        except RuntimeError:
            available = False
        if available:
            self.assertIn("pineapple", self.run_op("extract_text", name="scan.pdf").lower())
        else:
            with self.assertRaisesRegex(ValueError, "Page 1 needs OCR"):
                self.run_op("extract_text", name="scan.pdf")

    def test_page_order_and_preservation(self):
        cases = [
            ("merge", {"files": ["sample.pdf"]*2}, "Apple APPLE Pear Apple APPLE Pear"),
            ("extract_pages", {"pages": "3,1"}, "Pear Apple"),
            ("insert_pages", {"source": "sample.pdf", "pages": 3, "position": 1}, "Pear Apple APPLE Pear"),
        ]
        for action, options, expected in cases:
            with self.subTest(action=action):
                name = action + ".pdf"
                self.run_op(action, output_name=name, **options)
                with pymupdf.open(self.root / name) as doc:
                    self.assertEqual(" ".join(p.get_text().strip() for p in doc), expected)
        self.run_op("split", ranges=["1-2", 3], output_names=["first.pdf", "last.pdf"])
        with pymupdf.open(self.root / "first.pdf") as doc:
            self.assertEqual(len(doc), 2)
        with self.assertRaises(FileExistsError):
            self.run_op("split", ranges=[1, 2], output_names=["unused.pdf", "first.pdf"])
        self.assertFalse((self.root / "unused.pdf").exists())
        with self.assertRaises(FileExistsError):
            self.run_op("extract_pages", pages=1, output_name="sample.pdf")
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).digest(), self.digest)
        with self.assertRaises(ValueError):
            self.run_op("extract_pages", pages="2-99")
        self.run_op("extract_pages", pages="1-2", output_name="sample.pdf", overwrite=True)
        self.assertIn("Pages: 2", self.run_op("word_count"))

    def test_named_markdown_export(self):
        self.source.rename(self.root / "Tables.pdf")
        command = "Convert Tables.pdf in Downloads to Markdown and save it as Structured.md."
        router = Router()
        router.llm = self.agent.llm = Mock()
        target = self.root / "Structured.md"
        with patch.dict("agents.document_paths.SHORTCUTS", {"downloads": str(self.root)}):
            self.assertEqual(router.route(command), "pdf")
            self.assertEqual(self.agent.safe_run(command), f"Saved {target}")
        self.assertIn("Apple", target.read_text(encoding="utf-8"))
        self.assertEqual(router.llm.mock_calls, [])

    def test_conversions(self):
        self.run_op("pdf_to_text")
        self.assertIn("Pear", (self.root / "sample.txt").read_text())
        self.run_op("pdf_to_word")
        self.assertIn("Apple", "\n".join(p.text for p in Document(self.root / "sample.docx").paragraphs))
        self.run_op("pdf_to_markdown")
        self.assertIn("Apple", (self.root / "sample.md").read_text(encoding="utf-8"))
        self.run_op("markdown_to_pdf", name="sample.md", output_name="rendered.pdf")
        with pymupdf.open(self.root / "rendered.pdf") as doc:
            self.assertIn("Apple", doc[0].get_text())

    def test_table_export(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            for x in (60, 160, 260):
                page.draw_line((x, 60), (x, 120))
            for y in (60, 90, 120):
                page.draw_line((60, y), (260, y))
            for x, y, label in [(65, 80, "Fruit"), (165, 80, "Count"), (65, 110, "Pear"), (165, 110, "2")]:
                page.insert_text((x, y), label)
            doc.save(self.root / "Tables.pdf")
        command = ("Extract the tables from Tables.pdf in Downloads into an Excel workbook "
                   "named ExtractedTables.xlsx in Downloads.")
        router = Router()
        router.llm = self.agent.llm = Mock()
        with patch.dict("agents.document_paths.SHORTCUTS", {"downloads": str(self.root)}):
            self.assertEqual(router.route(command), "pdf")
            self.assertIn("Saved 1 table", self.agent.safe_run(command))
        self.assertEqual(router.llm.mock_calls, [])
        book = load_workbook(self.root / "ExtractedTables.xlsx")
        self.assertEqual(list(book.active.values), [("Fruit", "Count"), ("Pear", "2")])
        book.close()

    def test_ai_inputs_and_chunking(self):
        ask = self.agent._ask = Mock(return_value="summary")
        for action, options in [
            ("summarize", {"detail": "detailed"}), ("summarize_page", {"pages": 3}),
            ("generate_notes", {}), ("compare_pdfs", {"source": "sample.pdf"}),
            ("generate_questions", {"count": 4, "question_type": "mcq", "difficulty": "hard"})
        ]:
            self.assertEqual(self.run_op(action, **options), "summary")
        self.assertIn("4 numbered hard mcq", ask.call_args.args[0])
        self.assertEqual(ask.call_args_list[1].args[1], "Page 3\nPear")
        ask.reset_mock()
        self.agent._analyze("Summarize", "example "*9000 + "END")
        self.assertTrue(any("END" in call.args[1] for call in ask.call_args_list))
        self.assertTrue(all(len(call.args[1]) <= 6000 for call in ask.call_args_list))
