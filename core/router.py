import json
import re

from langchain_ollama import ChatOllama
from langchain_core.messages import HumanMessage, SystemMessage
from loguru import logger
from agents.pdf_files import explicit_pdf_command
from core.agent_help import CATALOG, explicit_help
from config import OLLAMA_MODEL, OLLAMA_BASE_URL

ROUTES = ("filesystem", "word", "pdf", "rag", "general")
HELP_ROUTES = ("help", "help:all", *(f"help:{agent}" for agent in CATALOG))
HELP_CUES = re.compile(
    r"\b(help|commands?|features?|capabilit\w*|function\w*|tools?|examples?|options?|"
    r"available|support(?:s|ed)?|usage|guide|tutorial|overview|abilities|walk me through|"
    r"agents?|actions?|cheat sheet|manual|menu|your|this assistant|what do you|"
    r"how (?:do|can|could|would)|what (?:can|could|are|sorts|kinds)|able to|possible|"
    r"getting started|new to|where (?:do|can|should) I start|what else|teach me|show me around)\b", re.I,
)

ROUTER_PROMPT = """Select the agent that will execute the user's request locally.
Return its label as a JSON string. Classify by intent and scope.

filesystem: Work on files and folders themselves: locate by filename or extension,
list, rename, move, delete, inspect size/date, or create/read plain text files.
word: Create, read, summarize, count words, edit paragraphs, headings, tables,
text or fonts inside a Word document. An unspecified "my document" edit goes here.
pdf: Read, count or search text inside a PDF; merge or split PDFs, extract or insert pages; summarize, compare, make notes or quiz questions from
PDFs. Export PDFs to Word, Excel, Markdown or plain text, and convert Markdown to PDF.
The requested output filename and save folder are arguments to that operation.
rag: Index, clear or inspect the knowledge base, query personal notes by topic,
or summarize an indexed document. Explicit knowledge-base scope takes priority.
general: Conversation, general questions, explanations and how-to advice.

Examples:
"List the PDFs in Downloads" -> filesystem
"Remove report.pdf from Downloads" -> filesystem
"Merge A.pdf and B.pdf and save as Book.pdf on Desktop" -> pdf
"Extract all the text from notes.pdf in Downloads" -> pdf
"Extract page 2 from report.pdf" -> pdf
"Find files named budget" -> filesystem
"Find budget in report.pdf" -> pdf
"Compare the original A.pdf with the revised B.pdf in Downloads" -> pdf
"Search my notes for budget" -> rag
"Add a heading to budget.docx" -> word
"Convert report.md to PDF" -> pdf
"Summarize the indexed budget.pdf in my knowledge base" -> rag
"Make study notes from budget.pdf" -> pdf
"What is a PDF?" -> general
"""

HELP_INSTRUCTIONS = """Also recognize requests for this assistant's command reference.
If the user asks what they can ask an agent to do, or for its commands, examples,
or features, choose help:word, help:pdf, help:rag, help:filesystem or help:general.
Infer the topic from what the agent handles, even when the user doesn't name it.
Use help when the topic is unspecified and help:all for a full reference.
Use the executing agent for concrete tasks, even when phrased as a request for help.
"Walk me through the tools for my indexed notes" -> help:rag
"What kinds of edits can I make with the document editor?" -> help:word
"Which tools do you offer for organizing folders?" -> help:filesystem
"What sorts of things can we chat about?" -> help:general
"Help me summarize budget.pdf" -> pdf
"What is a PDF?" -> general
"""

class Router:
    def __init__(self):
        self.last_help = None
        self.llm = ChatOllama(
            model=OLLAMA_MODEL,
            base_url=OLLAMA_BASE_URL,
            temperature=0,
            format={"type": "string", "enum": list(ROUTES)},
        )
        logger.info("Router initialised.")

    def route(self,command:str)->str:
        decision = self._classify(command)
        self.last_help = decision if decision == "help" or decision.startswith("help:") else None
        return decision

    def _classify(self, command: str) -> str:
        help_route = explicit_help(command)
        if not help_route and self.last_help:
            # "PDF" after the agent list, or "and Word?" after the PDF reference.
            followup = command.strip().lower().removeprefix("and ").removeprefix("what about ")
            help_route = explicit_help("help with " + followup)
        if help_route:
            return help_route
        if re.fullmatch(r"\s*what(?:\s+is|'s)\s+(?:an?\s+)?(?:PDF|DOCX|RAG|file system)"
                        r"(?:\s+(?:file|document))?\s*[?.!]?\s*", command, re.I):
            return "general"
        if explicit_pdf_command(command):
            logger.info("Router decision for explicit PDF command: pdf")
            return "pdf"
        prompt = ROUTER_PROMPT
        routes = ROUTES
        classifier = self.llm
        # A filename such as Guide.pdf or help.txt is not itself a request for help.
        intent_text = re.sub(r"\b[\w.-]+\.(?:pdf|docx|xlsx|txt|md)\b", "", command, flags=re.I)
        if HELP_CUES.search(intent_text):
            routes = ROUTES + HELP_ROUTES
            classifier = self.llm.bind(format={"type": "string", "enum": list(routes)})
            prompt += HELP_INSTRUCTIONS
        messages = [
            SystemMessage(content=prompt),
            HumanMessage(content=command)
        ]
        response = classifier.invoke(messages)
        try:
            decision = json.loads(response.content)
        except (TypeError, ValueError):
            decision = None
        if decision not in routes:
            logger.warning("Router returned an invalid agent label; defaulting to general")
            decision = "general"

        logger.info(f"Router decision for '{command[:50]}': {decision}")
        return decision
