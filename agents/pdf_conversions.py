"""Deterministic converters used by PDFAgent."""
from contextlib import contextmanager
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf

from agents.pdf_files import flag, input_file, integer, output_file, readable_page, staged_outputs


@contextmanager
def conversion(data, input_ext, output_ext):
    source = input_file(data, extension=input_ext)
    target = output_file(data, source, source.stem + output_ext, output_ext)
    with staged_outputs([target], flag(data, "overwrite")) as (temp,):
        yield source, temp, target


@contextmanager
def searchable(source):
    """Keep native pages intact and supply OCR-backed pages to layout converters."""
    with pymupdf.open(source) as doc:
        scans = [i for i, p in enumerate(doc) if not p.get_text().strip() and p.get_image_info()]
        if not scans:
            yield source
            return
        with TemporaryDirectory() as folder, pymupdf.open() as copy:
            scanned = set(scans)
            for i, page in enumerate(doc):
                if i in scanned:
                    with readable_page(page) as searchable_page:
                        copy.insert_pdf(searchable_page.parent)
                else:
                    copy.insert_pdf(doc, from_page=i, to_page=i)
            path = Path(folder) / "searchable.pdf"
            copy.save(path)
            yield path


@contextmanager
def office(application):
    try:
        import pythoncom
        from win32com.client import DispatchEx
    except ImportError as exc:
        raise ValueError("Office conversion requires Windows, pywin32 and Microsoft " + application + ".") from exc
    pythoncom.CoInitialize()
    try:
        try:
            app = DispatchEx(application + ".Application")
        except Exception as exc:
            raise ValueError(f"Could not start Microsoft {application}. Check that its desktop app is installed.") from exc
        try:
            app.DisplayAlerts = 0
            app.AutomationSecurity = 3  # Disable macros in documents opened by this instance.
            yield app
        finally:
            app.Quit()
    finally:
        pythoncom.CoUninitialize()


def render_html(html, temp):
    sheet = pymupdf.paper_rect("a4")
    area = sheet + (48, 48, -48, -48)
    css = """body {font-family: sans-serif; font-size: 11pt}
    pre, code {font-family: monospace; background-color: #eee}
    table {border-collapse: collapse} th, td {padding: 4pt; border: 1px solid #888}"""
    story = pymupdf.Story(html=html, user_css=css)
    writer = pymupdf.DocumentWriter(str(temp))
    try:
        story.write(writer, lambda number, previous: (sheet, area, None))
    finally:
        writer.close()


class PDFConversions:
    def pdf_to_word(self, data: dict) -> str:
        from pdf2docx import Converter
        with conversion(data, ".pdf", ".docx") as (source, temp, target), searchable(source) as path:
            converter = Converter(str(path))
            try:
                converter.convert(str(temp), ignore_page_error=False)
            finally:
                converter.close()
        return f"Saved editable Word document to {target}"

    def pdf_to_excel(self, data: dict) -> str:
        from openpyxl import Workbook
        with conversion(data, ".pdf", ".xlsx") as (source, temp, target), pymupdf.open(source) as doc:
            book = Workbook()
            book.remove(book.active)
            for page in doc:
                with readable_page(page) as readable:
                    tables = readable.find_tables(use_layout=False).tables
                    if not tables:
                        tables = readable.find_tables(strategy="text").tables
                    for index, table in enumerate(tables, 1):
                        rows = table.extract()
                        if not rows or table.col_count < 2:
                            continue
                        sheet = book.create_sheet(f"Page {page.number+1} Table {index}")
                        for r, row in enumerate(rows, 1):
                            for c, value in enumerate(row, 1):
                                if value is not None:
                                    cell = sheet.cell(r, c, value)
                                    cell.data_type = "s"  # PDF text is literal, including leading '='.
            if not book.worksheets:
                raise ValueError("No identifiable tables found in the PDF.")
            book.save(temp)
        return f"Saved {len(book.worksheets)} table(s) to {target}"

    def pdf_to_text(self, data: dict) -> str:
        with conversion(data, ".pdf", ".txt") as (_, temp, target):
            texts = self._texts(data)
            temp.write_text("\n\n".join(text for _, text in texts) + "\n", encoding="utf-8")
        return f"Saved {target}"

    def pdf_to_markdown(self, data: dict) -> str:
        import pymupdf4llm
        with conversion(data, ".pdf", ".md") as (source, temp, target), searchable(source) as path:
            markdown = pymupdf4llm.to_markdown(str(path), show_progress=False)
            temp.write_text(markdown.rstrip() + "\n", encoding="utf-8")
        return f"Saved {target}"

    def word_to_pdf(self, data: dict) -> str:
        with conversion(data, ".docx", ".pdf") as (source, temp, target), office("Word") as word:
            doc = word.Documents.Open(str(source.resolve()), ReadOnly=True, AddToRecentFiles=False)
            try:
                doc.ExportAsFixedFormat(str(temp.resolve()), 17)
            finally:
                doc.Close(False)
        return f"Saved {target}"

    def excel_to_pdf(self, data: dict) -> str:
        names = data.get("worksheets")
        if names is not None and (not isinstance(names, list) or not names or
                                  not all(isinstance(n, str) for n in names) or len(names) != len(set(names))):
            raise ValueError("Supply a list of distinct worksheet names.")
        orientation = data.get("orientation")
        if orientation not in (None, "portrait", "landscape"):
            raise ValueError("Choose portrait or landscape.")
        scale = data.get("scale")
        if scale not in (None, "fit-page", "fit-width"):
            integer(scale, "Scale percent", 10, 400)
        with conversion(data, ".xlsx", ".pdf") as (source, temp, target), office("Excel") as excel:
            book = excel.Workbooks.Open(str(source.resolve()), UpdateLinks=0, ReadOnly=True)
            try:
                sheets = {s.Name: s for s in book.Worksheets}
                selected = names if names is not None else [n for n, s in sheets.items() if s.Visible == -1]
                if not selected or any(n not in sheets for n in selected):
                    raise ValueError("Select worksheets from: " + ", ".join(sheets))
                with pymupdf.open() as output, TemporaryDirectory() as folder:
                    for i, name in enumerate(selected):
                        sheet = sheets[name]
                        sheet.Visible = -1
                        setup = sheet.PageSetup
                        if orientation:
                            setup.Orientation = 1 if orientation == "portrait" else 2
                        if isinstance(scale, int):
                            setup.Zoom = scale
                        elif scale:
                            setup.Zoom = False
                            setup.FitToPagesWide = 1
                            setup.FitToPagesTall = 1 if scale == "fit-page" else False
                        part = Path(folder) / f"{i}.pdf"
                        sheet.ExportAsFixedFormat(0, str(part))
                        with pymupdf.open(part) as rendered:
                            output.insert_pdf(rendered)
                    output.save(temp)
            finally:
                book.Close(False)
        return f"Saved {target}"

    def text_to_pdf(self, data: dict) -> str:
        with conversion(data, ".txt", ".pdf") as (source, temp, target):
            lines = source.read_text(encoding="utf-8-sig").expandtabs().splitlines()
            render_html("<body>" + "<br>".join(escape(line) for line in lines) + "</body>", temp)
        return f"Saved {target}"

    def markdown_to_pdf(self, data: dict) -> str:
        from markdown_it import MarkdownIt
        with conversion(data, ".md", ".pdf") as (source, temp, target):
            parser = MarkdownIt("commonmark", {"html": False}).enable("table")
            render_html(parser.render(source.read_text(encoding="utf-8-sig")), temp)
        return f"Saved {target}"
