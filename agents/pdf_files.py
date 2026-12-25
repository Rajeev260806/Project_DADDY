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
_NAMED_GROUP = re.compile(
    rf"(?:(?:pages?\s+)?(?P<pages>{_PAGE_RANGE}(?:\s*,\s*{_PAGE_RANGE})*)|(?P<rest>{_REMAINDER}))"
    rf"\s+as\s+(?P<name>{_PDF_NAME})", re.I,
)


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
