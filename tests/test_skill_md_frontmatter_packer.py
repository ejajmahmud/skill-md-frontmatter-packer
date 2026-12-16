"""Unit tests for skill_md_frontmatter_packer."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from skill_md_frontmatter_packer import (
    SkillPackError,
    pack_skill_bundle,
    pack_skill_directory,
    parse_skill_markdown,
)
from skill_md_frontmatter_packer.cli import main as cli_main


class TestSkillMdFrontmatterPacker(unittest.TestCase):
    def test_valid_skill_packs_deterministically(self) -> None:
        files = {
            "SKILL.md": (
                "---\n"
                "name: api-contract-check\n"
                "description: Validates OpenAPI specs against runtime handlers.\n"
                "triggers:\n"
                "  - openapi\n"
                "  - schema drift\n"
                "---\n"
                "# API Contract Check\n"
                "Read [rules](references/rules.md).\n"
            ),
            "references/rules.md": "- Always check required parameters.\n",
        }
        b1 = pack_skill_bundle(files)
        b2 = pack_skill_bundle(dict(reversed(list(files.items()))))
        self.assertTrue(b1.valid)
        self.assertEqual(b1.bundle_sha256, b2.bundle_sha256)
        self.assertEqual(b1.verified_links, ["references/rules.md"])
        self.assertEqual(b1.frontmatter.triggers, ("openapi", "schema drift"))

    def test_budget_and_broken_link_detection(self) -> None:
        files = {
            "SKILL.md": (
                "---\n"
                "name: heavy-skill\n"
                "description: A skill with a very long frontmatter description that exceeds tiny budget.\n"
                "---\n"
                "Broken [ref](references/missing.md) and unsafe [escape](../secret.txt).\n"
            )
        }
        bundle = pack_skill_bundle(files, tier1_limit=10)
        self.assertFalse(bundle.valid)
        self.assertFalse(bundle.budgets.within_budget)
        self.assertGreaterEqual(len(bundle.errors), 3)

    def test_invalid_frontmatter_and_directory_pack(self) -> None:
        with self.assertRaises(SkillPackError):
            parse_skill_markdown("# Missing frontmatter")
        with self.assertRaises(SkillPackError):
            parse_skill_markdown("---\nname: Bad_Name\ndescription: too short\n---\nBody")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "SKILL.md").write_text(
                "---\nname: disk-skill\ndescription: Valid skill loaded from disk directory.\n---\n# Disk\n",
                encoding="utf-8",
            )
            bundle = pack_skill_directory(str(root))
            self.assertTrue(bundle.valid)

    def test_cli_demo(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["--demo"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["valid"])
        self.assertIn("bundle_sha256", payload)


if __name__ == "__main__":
    unittest.main()
