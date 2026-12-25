import json

from langchain_ollama import ChatOllama
from langchain_core.messages import HumanMessage, SystemMessage
from loguru import logger
from agents.pdf_files import named_compare
from config import OLLAMA_MODEL, OLLAMA_BASE_URL

ROUTES = ("filesystem", "word", "pdf", "rag", "general")

ROUTER_PROMPT = """Select the agent that will execute the user's request locally.
Return its label as a JSON string. Classify by intent and scope.

filesystem: Work on files and folders themselves: locate by filename or extension,
list, rename, move, delete, inspect size/date, or create/read plain text files.
word: Create, read, summarize, count words, edit paragraphs, headings, tables,
text or fonts inside a Word document. An unspecified "my document" edit goes here.
pdf: Read, count or search text inside a PDF; merge, split, extract, insert, delete,
duplicate or reorder pages; summarize, compare, make notes or quiz questions from
PDFs. All conversions between PDF and Word, Excel, Markdown or plain text go here.
The requested output filename and save folder are arguments to that operation.
rag: Index, clear or inspect the knowledge base, query personal notes by topic,
or summarize an indexed document. Explicit knowledge-base scope takes priority.
general: Conversation, general questions, explanations and how-to advice.

Examples:
"Remove report.pdf from Downloads" -> filesystem
"Merge A.pdf and B.pdf and save as Book.pdf on Desktop" -> pdf
"Extract all the text from notes.pdf in Downloads" -> pdf
"Remove page 2 from report.pdf" -> pdf
"Find files named budget" -> filesystem
"Find budget in report.pdf" -> pdf
"Compare the original A.pdf with the revised B.pdf in Downloads" -> pdf
"Search my notes for budget" -> rag
"Add a heading to budget.docx" -> word
"Convert budget.docx to PDF" -> pdf
"Summarize the indexed budget.pdf in my knowledge base" -> rag
"Make study notes from budget.pdf" -> pdf
"What is a PDF?" -> general
"""


class Router:
    def __init__(self):
        self.llm = ChatOllama(
            model=OLLAMA_MODEL,
            base_url=OLLAMA_BASE_URL,
            temperature=0,
            format={"type": "string", "enum": list(ROUTES)},
        )
        logger.info("Router initialised.")

    def route(self,command:str)->str:
        if named_compare(command):
            logger.info("Router decision for explicit PDF comparison: pdf")
            return "pdf"
        messages = [
            SystemMessage(content=ROUTER_PROMPT),
            HumanMessage(content=command)
        ]
        response = self.llm.invoke(messages)
        try:
            decision = json.loads(response.content)
        except (TypeError, ValueError):
            decision = None
        if decision not in ROUTES:
            logger.warning("Router returned an invalid agent label; defaulting to general")
            decision = "general"

        logger.info(f"Router decision for '{command[:50]}': {decision}")
        return decision
