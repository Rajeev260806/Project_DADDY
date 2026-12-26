"""Page selections, document paths and staged output for the PDF agent."""
import os
import re
from contextlib import contextmanager, ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from agents.document_paths import resolve_path


_PDF_NAME = r'''(?:"[^"]+\.pdf"|'[^']+\.pdf'|[\w.-]+\.pdf)'''
_REMAINDER = r"(?:the\s+)?(?:rest(?:\s+of\s+the\s+pages)?|remainder|remaining(?:\s+pages)?)"
_PAGE_RANGE = r"\d+(?:\s*[-–]\s*\d+)?"
_PAGE_SEPARATOR = r"(?:\s*,\s*(?:and\s+)?|\s+and\s+)"
_SHORTCUT = r"(?:Downloads|Documents|Desktop|Home)"
_NAMED_GROUP = re.compile(
    rf"(?:(?:pages?\s+)?(?P<pages>{_PAGE_RANGE}(?:\s*,\s*{_PAGE_RANGE})*)|(?P<rest>{_REMAINDER}))"
    rf"\s+as\s+(?P<name>{_PDF_NAME})", re.I,
)


def named_pdf_export(command):
    extension = r"(?:xlsx|docx|md|txt)"
    match = re.fullmatch(
        rf"\s*(?:please\s+)?(?:convert|extract\s+(?:the\s+)?tables?\s+from)\s+(?P<name>{_PDF_NAME})"
        rf"(?:\s+(?:in|on|from)\s+(?:my\s+)?(?P<path>{_SHORTCUT}))?"
        r"\s+(?:into|to)\s+(?:an?\s+)?(?:editable\s+)?(?:Microsoft\s+)?"
        r"(?P<format>Excel|Word|Markdown|(?:plain\s+)?text)(?:\s+(?:workbook|spreadsheet|document|file))?"
        r"(?:\s+(?:named|called|as|and\s+save\s+(?:(?:it|the\s+result)\s+)?as)\s+"
        rf'''(?P<output>"[^"]+\.{extension}"|'[^']+\.{extension}'|[\w.-]+\.{extension}))?'''
        rf"(?:\s+(?:in|on)\s+(?:my\s+)?(?P<destination>{_SHORTCUT}))?[.!]?\s*",
        command, re.I,
    )
    if not match:
        return None
    target_format = match["format"].lower().split()[-1]
    action = f"pdf_to_{target_format}"
    data = {"action": action, "name": match["name"].strip("\"'"), "path": match["path"] or "Documents"}
    if match["output"]:
        data["output_name"] = match["output"].strip("\"'")
    if match["destination"]:
        data["output_path"] = match["destination"]
    return data


def explicit_pdf_command(command):
    command = re.sub(r"^\s*(?:please\s+)?help\s+me\s+(?:to\s+)?(?=\w)", "", command, flags=re.I)
    # Reject former commands before a model can reinterpret a page edit as a file deletion.
    if re.search(r"\bpdf\b", command, re.I) and re.match(
        r"\s*(?:please\s+)?(?:remove|delete|reorder|rearrange|duplicate)\s+"
        r"(?:the\s+)?(?:specified\s+|selected\s+)?pages?\b(?![.\w])", command, re.I
    ):
        return {"action": "unsupported"}
    if re.match(r"\s*(?:please\s+)?(?:convert|export)\s+"
                r"(?:(?!\.pdf\b).)*?(?:\.(?:docx|xlsx|txt)\b|\b(?:word document|excel workbook|text file)\b)"
                r".*?\b(?:to|into|as)\s+(?:an?\s+)?(?:pdf\b|[^.!?]*?\.pdf\b)", command, re.I):
        return {"action": "unsupported"}
    for parser in (named_pdf_export, named_questions, named_compare, named_summary, named_text, named_extract, named_split, named_insert):
        data = parser(command)
        if data:
            return data
    return None


def named_compare(command):
    """Recognize an explicit comparison of two local PDF documents."""
    match = re.fullmatch(
        rf"\s*(?:please\s+)?compare\s+(?:the\s+)?(?:original\s+)?(?P<original>{_PDF_NAME})"
        rf"\s+(?:with|against|and|to)\s+(?:the\s+)?(?:revised\s+)?(?P<revised>{_PDF_NAME})"
        rf"(?:\s+(?:in|on|from)\s+(?:my\s+|the\s+)?(?P<path>{_SHORTCUT})(?:\s+folder)?)?"
        r"(?:[.;,]\s*identify\s+(?:(?:additions|deletions|modifications|similarities|differences|and)\b[,\s]*)+)?"
        r"[.!]?\s*", command, re.I,
    )
    if not match:
        return None
    return {"action": "compare_pdfs", "name": match["original"].strip("\"'"),
            "source": match["revised"].strip("\"'"), "path": match["path"] or "Documents"}


def explicit_input_location(command, filename):
    """Resolve a folder stated immediately after this input filename."""
    if not isinstance(filename, str) or not Path(filename).name:
        return filename
    if Path(filename).is_absolute() and filename.casefold() in command.casefold():
        return filename
    name = re.escape(Path(filename).name)
    pattern = (
        rf'''(?<![\w./\\-])(?P<quote>["']?)(?P<name>{name})(?P=quote)\s+(?:in|on|from)\s+'''
        rf"(?:my\s+|the\s+)?(?P<folder>{_SHORTCUT}(?:[/\\][\w.-]*[\w-])*)"
        r"(?=[.,;!?]?(?:\s|$))"
    )
    locations = {resolve_path(m["folder"]) / m["name"] for m in re.finditer(pattern, command, re.I)}
    return str(locations.pop()) if len(locations) == 1 else filename


def named_questions(command):
    """Parse quiz settings independently of the model that generates the answers."""
    match = re.fullmatch(
        r"\s*(?:please\s+)?(?:generate|create|make)\s+(?:(?P<count>\d+)\s+)?"
        r"(?:(?P<difficulty>easy|medium|hard)(?:-difficulty)?\s+)?"
        r"(?:(?P<kind>multiple[- ]choice|mcq|short[- ]answer|descriptive|mixed)\s+)?"
        r"questions?(?:\s+with\s+answers)?\s+from\s+"
        rf"(?:pages?\s+(?P<pages>{_PAGE_RANGE}(?:{_PAGE_SEPARATOR}{_PAGE_RANGE})*)\s+of\s+)?"
        rf"(?P<name>{_PDF_NAME})(?:\s+(?:in|on|from)\s+(?:my\s+|the\s+)?(?P<path>{_SHORTCUT})(?:\s+folder)?)?"
        r"[.!]?\s*", command, re.I,
    )
    if not match:
        return None
    kind = (match["kind"] or "mixed").lower().replace(" ", "-")
    data = {
        "action": "generate_questions", "name": match["name"].strip("\"'"),
        "path": match["path"] or "Documents", "count": int(match["count"] or 5),
        "difficulty": (match["difficulty"] or "medium").lower(),
        "question_type": "mcq" if kind == "multiple-choice" else kind,
    }
    if match["pages"]:
        data["pages"] = re.split(_PAGE_SEPARATOR, match["pages"], flags=re.I)
    return data


def named_summary(command):
    """Select a whole-document or page summary based on the stated scope."""
    match = re.fullmatch(
        r"\s*(?:please\s+)?(?:(?:give\s+me\s+)?(?:a\s+)?(?:(?P<detail>detailed|concise)\s+)?"
        r"summary\s+of|summarize)\s+"
        rf"(?:(?:only\s+)?pages?\s+(?P<pages>{_PAGE_RANGE}(?:{_PAGE_SEPARATOR}{_PAGE_RANGE})*)\s+(?:of|from)\s+)?"
        rf"(?P<name>{_PDF_NAME})"
        rf"(?:\s+(?:in|on|from)\s+(?:my\s+|the\s+)?(?P<path>{_SHORTCUT})(?:\s+folder)?)?[.!]?\s*",
        command, re.I,
    )
    if not match:
        return None
    data = {
        "action": "summarize_page" if match["pages"] else "summarize",
        "detail": (match["detail"] or "concise").lower(),
        "name": match["name"].strip("\"'"), "path": match["path"] or "Documents",
    }
    if match["pages"]:
        data["pages"] = re.split(_PAGE_SEPARATOR, match["pages"], flags=re.I)
    return data


def named_text(command):
    match = re.fullmatch(
        r"\s*(?:please\s+)?extract\s+(?:all\s+)?(?:the\s+)?text\s+from\s+"
        rf"(?P<name>{_PDF_NAME})(?:\s+(?:in|on|from)\s+(?:my\s+|the\s+)?(?P<path>{_SHORTCUT})(?:\s+folder)?)?[.!]?\s*",
        command, re.I,
    )
    if match:
        return {"action": "extract_text", "name": match["name"].strip("\"'"), "path": match["path"] or "Documents"}
    return None


def named_extract(command):
    """Bind pages, source and output by their roles in an explicit extraction request."""
    match = re.fullmatch(
        rf"\s*(?:please\s+)?extract\s+pages?\s+(?P<pages>{_PAGE_RANGE}(?:{_PAGE_SEPARATOR}{_PAGE_RANGE})*)"
        r"(?:\s*,?\s+in\s+that\s+order)?\s*,?\s+from\s+"
        rf"(?P<name>{_PDF_NAME})(?:\s+(?:in|on)\s+(?:my\s+)?(?P<path>{_SHORTCUT})(?:\s+folder)?)?"
        rf"\s+(?:into|as|and\s+save\s+(?:(?:the\s+result|it)\s+)?as)\s+(?P<output>{_PDF_NAME})"
        rf"(?:\s+(?:in|on)\s+(?:my\s+)?(?P<destination>{_SHORTCUT})(?:\s+folder)?)?\s*[.!]?\s*",
        command, re.I,
    )
    if not match:
        return None
    data = {
        "action": "extract_pages",
        "pages": re.split(_PAGE_SEPARATOR, match["pages"], flags=re.I),
        "name": match["name"].strip("\"'"),
        "path": match["path"] or "Documents",
        "output_name": match["output"].strip("\"'"),
    }
    if match["destination"]:
        data["output_path"] = match["destination"]
    return data


def named_insert(command):
    """Read the donor, insertion point, and shared input folder from an explicit request."""
    match = re.fullmatch(
        rf"\s*(?:please\s+)?insert\s+pages?\s+(?P<pages>{_PAGE_RANGE}(?:{_PAGE_SEPARATOR}{_PAGE_RANGE})*)"
        rf"\s+(?:of|from)\s+(?P<source>{_PDF_NAME})\s+(?P<side>before|after)\s+page\s+(?P<anchor>[1-9]\d*)"
        rf"\s+of\s+(?P<name>{_PDF_NAME})[.,;]?\s+both\s+(?:files|PDFs)\s+are\s+(?:in|on)\s+"
        rf"(?:my\s+|the\s+)?(?P<path>{_SHORTCUT})(?:\s+folder)?"
        rf"(?:[.,;]?\s+(?:and\s+)?save\s+(?:the\s+result\s+)?as\s+(?P<output>{_PDF_NAME})"
        rf"(?:\s+(?:in|on)\s+(?:my\s+)?(?P<destination>{_SHORTCUT}))?)?[.!]?\s*",
        command, re.I,
    )
    if not match:
        return None
    position = int(match["anchor"])
    if match["side"].lower() == "after":
        position += 1
    data = {
        "action": "insert_pages", "name": match["name"].strip("\"'"),
        "source": match["source"].strip("\"'"), "path": match["path"],
        "pages": re.split(_PAGE_SEPARATOR, match["pages"], flags=re.I), "position": position,
    }
    if match["output"]:
        data["output_name"] = match["output"].strip("\"'")
    if match["destination"]:
        data["output_path"] = match["destination"]
    return data


def named_split(command):
    """Handle explicit page-to-file assignments without asking the LLM to pair lists."""
    match = re.fullmatch(
        rf"\s*(?:please\s+)?split\s+(?P<name>{_PDF_NAME})"
        r"(?:\s+(?:in|from)\s+(?:my\s+)?(?P<path>Downloads|Documents|Desktop|Home)(?:\s+folder)?)?"
        r"(?:\s+into\s+(?:\w+\s+)?(?:PDFs|files))?[.,;]?\s+save\s+(?P<groups>.+?)\s*[.!]?\s*",
        command, re.I | re.S,
    )
    if not match:
        return None
    remaining = match["groups"]
    ranges, names = [], []
    while remaining:
        group = _NAMED_GROUP.match(remaining)
        if not group:
            return None
        ranges.append(group["pages"] or "remaining")
        names.append(group["name"].strip("\"'"))
        remaining = remaining[group.end():]
        if remaining:
            separator = re.match(r"(?:\s*[,;]\s*(?:and\s+)?|\s+and\s+)(?:save\s+)?", remaining, re.I)
            if not separator:
                return None
            remaining = remaining[separator.end():]
    return {"action": "split", "name": match["name"].strip("\"'"), "path": match["path"] or "Documents",
            "ranges": ranges, "output_names": names}


def split_selections(groups, count):
    if not isinstance(groups, list) or not groups:
        raise ValueError("Supply a list of page ranges.")
    selections = []
    remainder_index = None
    for index, group in enumerate(groups):
        if isinstance(group, str) and re.fullmatch(_REMAINDER, group.strip(), re.I):
            if remainder_index is not None:
                raise ValueError("Specify only one output for the remaining pages.")
            remainder_index = index
            selections.append([])
        else:
            selections.append(pages(group, count))
    if remainder_index is not None:
        assigned = {page for selection in selections for page in selection}
        leftover = [page for page in range(count) if page not in assigned]
        if not leftover:
            raise ValueError("All pages are already assigned. There are no remaining pages to save.")
        selections[remainder_index] = leftover
    return selections


def flag(data, key):
    value = data.get(key, False)
    if type(value) is not bool:
        raise ValueError(f"{key} must be true or false.")
    return value


def integer(value, label, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{label} must be an integer from {minimum} to {maximum}.")
    return value


def all_pages_requested(selection):
    """Recognize whole-document scope for operations with an optional page filter."""
    if isinstance(selection, str):
        return selection.strip().casefold() in ("", "all", "all pages")
    if isinstance(selection, list):
        return not selection or (len(selection) == 1 and isinstance(selection[0], str)
                                 and all_pages_requested(selection[0]))
    return selection is None


def pages(selection, count):
    """Expand 1-based inclusive ranges into ordered zero-based indices."""
    if isinstance(selection, str):
        selection = selection.split(",")
    if type(selection) is int:
        selection = [selection]
    if not isinstance(selection, list) or not selection:
        raise ValueError("Specify pages, for example 2 or '1-3,5'.")
    indices = []
    for entry in selection:
        match = re.fullmatch(r"(\d+)(?:\s*[-–]\s*(\d+))?", str(entry).strip())
        if not match:
            raise ValueError(f"Invalid page selection '{entry}'.")
        start = int(match[1])
        end = int(match[2] or start)
        if not 1 <= start <= end <= count:
            raise ValueError(f"Page range '{entry}' is outside 1-{count} or reversed.")
        indices.extend(range(start - 1, end))
    return indices


def located(base, value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Supply a filename or path.")
    path = Path(value.strip())
    if len(path.parts) > 1 and path.parts[0].lower() in {"desktop", "documents", "downloads", "home"}:
        return resolve_path(str(path))
    return base / path


def input_file(data, key="name", extension=".pdf"):
    path = located(resolve_path(data.get("path", "Documents")), data.get(key))
    if path.suffix.lower() != extension:
        raise ValueError(f"Expected a {extension} file, received '{path.name}'.")
    if not path.is_file():
        raise FileNotFoundError(f"File does not exist: {path}")
    return path


def output_file(data, source, default, extension):
    base = resolve_path(data["output_path"]) if "output_path" in data else source.parent
    target = located(base, data.get("output_name", default))
    if target.suffix.lower() != extension:
        raise ValueError(f"Output filename must end in {extension}.")
    return target


@contextmanager
def staged_outputs(targets, overwrite):
    """Generate all outputs first, then publish with collision checks and rollback."""
    if len({p.resolve() for p in targets}) != len(targets):
        raise ValueError("Each output needs a different filename.")
    with ExitStack() as stack:
        staged, published = [], []
        for target in targets:
            if target.exists() and (not overwrite or not target.is_file()):
                raise FileExistsError(f"Output already exists: {target}. Choose another filename or request overwrite.")
            target.parent.mkdir(parents=True, exist_ok=True)
            folder = Path(stack.enter_context(TemporaryDirectory(dir=target.parent)))
            staged.append(folder / target.name)
        yield staged
        try:
            for temp, target in zip(staged, targets):
                if not temp.is_file() or not temp.stat().st_size:
                    raise ValueError(f"No output was generated for {target.name}.")
                backup = None
                if overwrite and target.exists():
                    backup = temp.parent / "backup"
                    target.replace(backup)
                try:
                    if overwrite:
                        temp.replace(target)
                    elif os.name == "nt":
                        temp.rename(target)  # Windows rename fails if the destination exists.
                    else:
                        os.link(temp, target)
                except BaseException:
                    if backup:
                        backup.replace(target)
                    raise
                published.append((target, backup))
        except BaseException:
            for target, backup in reversed(published):
                if backup:
                    backup.replace(target)
                else:
                    target.unlink()
            raise


@contextmanager
def readable_page(page):
    """Provide a searchable image page when a scan has no embedded text."""
    if page.get_text().strip() or not page.get_image_info():
        yield page
        return
    import pymupdf
    try:
        searchable = page.get_pixmap(dpi=200, alpha=False).pdfocr_tobytes()
    except (RuntimeError, OSError) as exc:
        raise ValueError(f"Page {page.number + 1} needs OCR. Install Tesseract with English "
                         "language data and set TESSDATA_PREFIX to its tessdata folder.") from exc
    with pymupdf.open(stream=searchable, filetype="pdf") as document:
        yield document[0]
