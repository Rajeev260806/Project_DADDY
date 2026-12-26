import ast
import inspect
import os
import textwrap
import unittest
from unittest.mock import Mock, patch

from agents.filesystem_agent import FileSystemAgent
from agents.pdf_agent import OPERATIONS
from agents.rag_agent import RAGAgent
from agents.word_agent import WordAgent
from core.agent_help import CATALOG, TITLES, explicit_help, help_text
from core.router import Router


class HelpTests(unittest.TestCase):
    def test_catalog_matches_available_commands(self):
        self.assertEqual(set(CATALOG["pdf"]), set(OPERATIONS))
        for name, cls in [("word", WordAgent), ("rag", RAGAgent), ("filesystem", FileSystemAgent)]:
            # Compare the actual dispatch dictionary, including newly added operations.
            tree = ast.parse(textwrap.dedent(inspect.getsource(cls.handle)))
            actions = next(node.value for node in ast.walk(tree) if isinstance(node, ast.Assign)
                           and any(isinstance(t, ast.Name) and t.id == "actions" for t in node.targets))
            self.assertEqual(set(CATALOG[name]), {key.value for key in actions.keys})
        for agent, operations in CATALOG.items():
            reference = help_text(f"help:{agent}")
            for name, (description, example) in operations.items():
                self.assertIn(f"{name} — {description}\n  Try: {example}", reference)

    def test_help_phrasings_and_followup_without_model(self):
        router = Router()
        router.llm = Mock()
        for command, expected in [
            ("Help", "help"), ("Word", "help:word"), ("and PDF?", "help:pdf"),
            ("Help me with word", "help:word"), ("Help with pdf's", "help:pdf"),
            ("List the commands of pdf’s", "help:pdf"), ("Help pdf's", "help:pdf"),
            ("Show me all the functions for the file system agent", "help:filesystem"),
            ("How do I use my knowledge base?", "help:rag"), ("general chat help", "help:general"),
            ("List all commands", "help:all"),
        ]:
            with self.subTest(command=command):
                self.assertEqual(router.route(command), expected)
        router.llm.invoke.assert_not_called()
        for name in TITLES.values():
            self.assertIn(name, help_text("help"))
            self.assertIn(f"{name} commands", help_text("help:all"))

    def test_concrete_requests_do_not_match_help_shortcuts(self):
        for command in ["List PDFs in Downloads", "Help me summarize Report.pdf", "Read help.txt",
                        "What is a PDF?", "Add a heading called Help to Report.docx"]:
            self.assertIsNone(explicit_help(command))

    def test_process_command_displays_and_speaks_without_executing(self):
        from main import processCommand
        router = Router()
        router.llm = Mock()
        agents = [Mock() for _ in range(4)]
        llm, memory, persistent, speech = (Mock() for _ in range(4))
        with patch("main.console") as console:
            processCommand("Help with pdf's", llm, memory, persistent, router, *agents[:3], speech, agents[3])
        reference = help_text("help:pdf")
        console.print.assert_called_once_with(reference, markup=False)
        speech.speak.assert_called_once_with(reference)
        memory.add_agent_message.assert_called_once_with(reference)
        persistent.extract_and_save_task.assert_not_called()
        for agent in agents:
            agent.safe_run.assert_not_called()
        llm.chat.assert_not_called()

    @unittest.skipUnless(os.getenv("TEST_OLLAMA"), "Set TEST_OLLAMA to exercise the local model")
    def test_live_help_intent_and_real_tasks(self):
        router = Router()
        for command, expected in [
            ("Which tools do you offer for organizing folders?", "help:filesystem"),
            ("Could you walk me through the features available for my indexed notes?", "help:rag"),
            ("What kinds of edits can this assistant make to Word documents?", "help:word"),
            ("What sorts of things can we chat about here?", "help:general"),
            ("How can this assistant work with portable document files?", "help:pdf"),
            ("List the PDFs in Downloads", "filesystem"),
            ("Help me summarize Report.pdf in Downloads", "pdf"),
            ("What is a PDF?", "general"),
        ]:
            with self.subTest(command=command):
                self.assertEqual(router.route(command), expected)
