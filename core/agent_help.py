"""User-facing operations and examples for DADDY's help responses."""
import re


# Each entry is an operation, a description, and a command the user can give.
CATALOG = {
    "word": {
        "create": ("Create a Word document with a title.", "Create Report.docx in Documents with the title Weekly report."),
        "read": ("Preview the text of a Word document.", "Read Report.docx in Documents."),
        "summarize": ("Summarize a Word document.", "Summarize Report.docx in Documents."),
        "add_paragraph": ("Append a paragraph, optionally with a style.", "Add a paragraph saying Draft complete to Report.docx in Documents."),
        "add_heading": ("Append a heading at a chosen level.", "Add a level 2 heading called Results to Report.docx in Documents."),
        "replace_text": ("Replace matching text in paragraphs and table cells.", "Replace Draft with Final in Report.docx in Documents."),
        "add_table": ("Append a table with column headings and rows.", "Add a table to Report.docx in Documents with columns Item and Count and one row, Pens and 3."),
        "word_count": ("Count words, characters, and paragraphs.", "Count the words in Report.docx in Documents."),
        "delete_paragraph": ("Delete paragraphs containing a phrase.", "Delete paragraphs containing Placeholder from Report.docx in Documents."),
        "set_font": ("Set the document font and size.", "Set the font in Report.docx in Documents to Arial, 12 point."),
    },
    "pdf": {
        "extract_text": ("Read text from all or selected pages.", "Extract all the text from Guide.pdf in Downloads."),
        "word_count": ("Count words, characters, and pages.", "Count the words, characters, and pages in Guide.pdf in Downloads."),
        "search_text": ("Find a word or phrase with page numbers and context.", 'Search Guide.pdf in Downloads for "Python" using a case-sensitive search.'),
        "merge": ("Combine PDFs in the stated order.", "Merge Guide.pdf and Appendix.pdf from Downloads, in that order. Save as Combined.pdf."),
        "split": ("Save page groups as separate PDFs.", "Split Guide.pdf in Downloads into two PDFs. Save page 1 as Intro.pdf and remaining pages as Body.pdf."),
        "extract_pages": ("Copy selected pages into a new PDF in the order given.", "Extract pages 4 and 2 from Guide.pdf in Downloads into Excerpt.pdf."),
        "insert_pages": ("Insert pages from one PDF into another.", "Insert page 2 of Appendix.pdf before page 3 of Guide.pdf. Both files are in Downloads. Save as Inserted.pdf."),
        "summarize": ("Summarize the whole PDF concisely or in detail.", "Give me a concise summary of Guide.pdf in Downloads."),
        "summarize_page": ("Summarize one page or a range.", "Give me a detailed summary of pages 2-3 of Guide.pdf in Downloads."),
        "generate_notes": ("Turn a PDF into structured study notes.", "Generate study notes from Guide.pdf in Downloads."),
        "compare_pdfs": ("Identify changes and similarities between two PDFs.", "Compare the original Guide.pdf with the revised Revised.pdf in Downloads."),
        "generate_questions": ("Generate questions and answers with a chosen count, difficulty, and question type.", "Generate 5 hard multiple-choice questions with answers from Guide.pdf in Downloads."),
        "pdf_to_word": ("Export to an editable Word document.", "Convert Guide.pdf in Downloads into an editable Word document named Guide.docx."),
        "pdf_to_excel": ("Export detected tables to Excel worksheets.", "Extract the tables from Tables.pdf in Downloads into an Excel workbook named Tables.xlsx."),
        "pdf_to_text": ("Save the PDF text to a text file.", "Convert Guide.pdf in Downloads to a plain text file named Guide.txt."),
        "pdf_to_markdown": ("Export PDF content as Markdown.", "Convert Guide.pdf in Downloads to Markdown and save it as Guide.md."),
        "markdown_to_pdf": ("Render a Markdown file as a formatted PDF.", "Convert Notes.md in Downloads to a PDF named FromMarkdown.pdf."),
    },
    "filesystem": {
        "list": ("List the contents of a folder.", "List the files in Downloads."),
        "find": ("Find files or folders by name or pattern.", "Find files matching report*.pdf in Documents."),
        "info": ("Show size and modification time.", "Show file info for notes.txt in Documents."),
        "create_folder": ("Create a folder.", "Create a folder called Projects on Desktop."),
        "create_file": ("Create a text file with optional content.", "Create notes.txt in Documents containing Meeting at ten."),
        "create_files": ("Create several named files.", "Create alpha.txt and beta.txt in Documents."),
        "read_file": ("Preview a text file.", "Read notes.txt in Documents."),
        "rename": ("Rename a file or folder.", "Rename notes.txt to agenda.txt in Documents."),
        "move": ("Move a file or folder to another location.", "Move agenda.txt from Documents to Desktop."),
        "delete": ("Delete one named file or folder.", "Delete draft.txt from Downloads."),
        "delete_files": ("Delete several explicitly named files.", "Delete alpha.txt and beta.txt from Documents."),
        "delete_pattern": ("Delete files matching a pattern in a folder.", "Delete all files matching draft_*.txt in Downloads."),
    },
    "rag": {
        "index": ("Index documents in knowledge/raw_docs for later search.", "Index my documents."),
        "answer": ("Answer a question using indexed documents.", "According to my notes, when is the project due?"),
        "search": ("Find relevant passages and identify their source documents.", "Search my indexed notes for project deadlines."),
        "summarize_doc": ("Summarize an indexed document by filename.", "Summarize the indexed document Project.txt in my knowledge base."),
        "status": ("Show the status of the knowledge base.", "How many documents are indexed?"),
        "clear": ("Clear the knowledge-base index.", "Clear my knowledge base."),
    },
    "general": {
        "chat": ("Ask questions, get explanations, draft text, or discuss code.", "Explain recursion with a short Python example."),
        "help": ("Browse agents or see their functions and examples.", "What can the PDF agent do?"),
        "preferences": ("Record a supported preference, such as your name.", "Call me Alex."),
        "add task": ("Record a pending task.", "I need to review the project notes."),
        "my tasks": ("List pending tasks.", "my tasks"),
        "complete task": ("Mark a task complete using a keyword.", "complete task project notes"),
        "memory status": ("Show stored conversation, preference, and task counts.", "memory status"),
        "clear": ("Reset the current chat history.", "clear"),
        "clear conversations": ("Clear saved conversations.", "clear conversations"),
        "clear all memory": ("Clear stored conversations, preferences, and tasks.", "clear all memory"),
        "voices": ("List installed speech voices.", "voices"),
        "threshold": ("Set the wake-word microphone threshold.", "threshold 400"),
        "switch": ("Request a change of input mode.", "switch"),
        "quit": ("Exit the assistant.", "quit"),
    },
}

TITLES = {"word": "Word", "pdf": "PDF", "filesystem": "File system", "rag": "Knowledge base (RAG)", "general": "General"}
ALIASES = {
    "word": ("word", "microsoft word", "word documents", "docx"),
    "pdf": ("pdf", "pdfs", "pdf files", "portable document files", "portable document format"),
    "filesystem": ("filesystem", "file system", "file manager", "file management", "files", "folders"),
    "rag": ("rag", "knowledge base", "indexed documents"),
    "general": ("general", "general chat", "chat", "general assistant"),
}


def explicit_help(command):
    """Handle common requests offline. Full matches leave concrete tasks to the router."""
    text = " ".join(command.casefold().replace("’", "'").replace("'s", "s").split()).strip(" .!?")
    text = re.sub(r"^(?:please\s+)|(?:,?\s+please)$", "", text)
    if text in {"help", "help me", "agent help", "list agents", "what can you do", "what can you help me with"}:
        return "help"
    if text in {"list all commands", "list all functions", "help with all agents", "show all commands"}:
        return "help:all"
    for agent, names in ALIASES.items():
        topic = r"(?:the |my )?(?:" + "|".join(map(re.escape, names)) + r")(?: agent)?"
        patterns = (
            rf"help(?: me)?(?: with| on| for| using)? {topic}",
            rf"(?:list|show)(?: me)? (?:all )?(?:the )?(?:commands|functions|features|capabilities)(?: of| for| in) {topic}",
            rf"(?:list |show )?{topic} (?:help|commands|functions|features)",
            rf"what can (?:i do with {topic}|{topic} do|you do with {topic})",
            rf"how (?:do|can) i use {topic}",
            rf"how can (?:you|this assistant|daddy) (?:work with|help me with|handle) {topic}",
        )
        if any(re.fullmatch(pattern, text) for pattern in patterns):
            return f"help:{agent}"
    return None


def help_text(route):
    if route == "help":
        return ("Choose an agent for its commands and examples: " + ", ".join(TITLES.values()) +
                '. Try “Help me with Word” or “List all commands”.')
    topic = route.removeprefix("help:")
    sections = []
    for agent in (CATALOG if topic == "all" else [topic]):
        entries = [f"{TITLES[agent]} commands"]
        for name, (description, example) in CATALOG[agent].items():
            entries.append(f"{name} — {description}\n  Try: {example}")
        sections.append("\n\n".join(entries))
    return "\n\n".join(sections)
