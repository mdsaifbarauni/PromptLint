import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import AsyncMock, patch

from promptlint.cli.main import main
from promptlint.core.types import ModelOutput


class CliOutputTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp.name)
        Path("suite.yaml").write_text(
            "providers: [{name: mock}]\n"
            "ladder: {models: [{provider: mock, name: local, tier: 1}]}\n"
            "run: {use_cache: false}\n"
            "prompts: [{id: p1, text: hello}]\n",
            encoding="utf-8",
        )
        self.provider = AsyncMock()
        self.provider.generate_async.return_value = ModelOutput(text="ok")

    def run_cli(self, *args):
        self.errors = io.StringIO()
        with patch("promptlint.cli.main.build_providers", return_value={"mock": self.provider}) as build:
            self.build = build
            with redirect_stdout(io.StringIO()), redirect_stderr(self.errors):
                return main(["--suite", "suite.yaml", "--report-format", "json",
                             "--report", "summary.json", *args])

    def test_conflicts_are_rejected_before_generation_or_writes(self):
        for alias in ("summary.json", "./summary.json", "nested/../summary.json"):
            with self.subTest(alias=alias):
                self.assertNotEqual(self.run_cli("--runs-output", alias), 0)
                self.assertIn("--report", self.errors.getvalue())
                self.assertIn("--runs-output", self.errors.getvalue())
                self.build.assert_not_called()
                self.provider.generate_async.assert_not_awaited()
                self.assertEqual(os.listdir(), ["suite.yaml"])

    def test_existing_hard_link_preserves_contents(self):
        Path("summary.json").write_text("original", encoding="utf-8")
        try:
            os.link("summary.json", "runs.json")
        except OSError:
            self.skipTest("Hard links unavailable")
        self.assertNotEqual(self.run_cli("--runs-output", "runs.json"), 0)
        self.build.assert_not_called()
        self.assertEqual(Path("summary.json").read_text(encoding="utf-8"), "original")

    def test_distinct_outputs(self):
        self.assertEqual(self.run_cli("--runs-output", "runs.json"), 0, self.errors.getvalue())
        self.provider.generate_async.assert_awaited_once()
        self.assertEqual(json.loads(Path("summary.json").read_text())[0]["prompt_id"], "p1")
        self.assertIsInstance(json.loads(Path("runs.json").read_text()), dict)

    def test_report_only(self):
        self.assertEqual(self.run_cli(), 0, self.errors.getvalue())
        self.assertEqual(json.loads(Path("summary.json").read_text())[0]["prompt_id"], "p1")
        self.assertCountEqual(os.listdir(), ["suite.yaml", "summary.json"])
