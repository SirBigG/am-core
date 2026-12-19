import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("design_check", Path(__file__).with_name("check.py"))
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class SourceGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "frontend/src/scss").mkdir(parents=True)
        (self.root / "docs/engineering/design-system").mkdir(parents=True)
        tokens = self.root / "frontend/src/scss/_design-tokens.scss"
        tokens.write_text(":root { --ag-color-text: #212529; }")
        (self.root / "frontend/src/scss/_design-example.scss").write_text(
            ".ag-example { color: var(--ag-color-text); }"
        )
        (self.root / "frontend/src/scss/_potato-controls.scss").write_text("// no duplicate controls")
        (self.root / "legacy-colors.json").write_text(json.dumps({"legacy.css": {"#fff": 1}}))
        for key, value in [("ROOT", self.root), ("HERE", self.root), ("TOKENS", tokens)]:
            context = patch.object(checker, key, value)
            context.start()
            self.addCleanup(context.stop)
        context = patch.object(checker, "legacy_counts", return_value={"legacy.css": {"#fff": 1}})
        self.mock_counts = context.start()
        self.addCleanup(context.stop)

    def test_valid_tokens_pass(self):
        checker.check()

    def test_new_literal_is_rejected(self):
        (self.root / "frontend/src/scss/_design-example.scss").write_text(".ag-example { color: #abc; }")
        with self.assertRaisesRegex(SystemExit, "literal color"):
            checker.check()

    def test_undefined_token_is_rejected(self):
        (self.root / "frontend/src/scss/_design-example.scss").write_text(".ag-example { color: var(--ag-typo); }")
        with self.assertRaisesRegex(SystemExit, "undefined"):
            checker.check()

    def test_legacy_budget_cannot_expand(self):
        self.mock_counts.return_value = {"legacy.css": {"#fff": 2}}
        with self.assertRaisesRegex(SystemExit, "new legacy color"):
            checker.check()

    def test_missing_document_link_is_rejected(self):
        (self.root / "docs/engineering/design-system/example.md").write_text("[missing](missing.md)")
        with self.assertRaisesRegex(SystemExit, "missing link"):
            checker.check()
