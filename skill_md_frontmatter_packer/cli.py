"""CLI for SKILL.md Frontmatter Packer."""
import argparse
import json
import sys
from typing import Dict, List, Optional

from .core import SkillPackError, pack_skill_bundle, pack_skill_directory


def _demo_bundle() -> Dict[str, object]:
    files = {
        "SKILL.md": (
            "---\n"
            "name: sql-index-auditor\n"
            "description: Audits PostgreSQL query plans and recommends composite B-Tree indexes.\n"
            "triggers: [explain analyze, slow query, b-tree index]\n"
            "allowed-tools: [read_file, run_command]\n"
            "version: 1.0.0\n"
            "---\n"
            "# SQL Index Auditor\n"
            "1. Run plan parser in [parser script](scripts/parse_plan.py).\n"
            "2. Consult [index checklist](references/checklist.md).\n"
        ),
        "scripts/parse_plan.py": "def parse(plan):\n    return {'seq_scans': 0}\n",
        "references/checklist.md": "# Checklist\n- Check selectivity before adding composite keys.\n",
    }
    return pack_skill_bundle(files).to_dict()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="skill-md-frontmatter-packer",
        description="Validate SKILL.md frontmatter, progressive disclosure budgets, and pack deterministic bundles.",
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in SKILL.md packing demo.")
    parser.add_argument("--skill-dir", type=str, help="Path to skill directory containing SKILL.md.")
    parser.add_argument("--tier1-max", type=int, default=120, help="Tier 1 frontmatter token limit.")
    parser.add_argument("--tier2-max", type=int, default=1800, help="Tier 2 body token limit.")
    parser.add_argument("--tier3-max", type=int, default=6000, help="Tier 3 references/scripts token limit.")
    args = parser.parse_args(argv)

    try:
        if args.demo:
            result = _demo_bundle()
        elif args.skill_dir:
            bundle = pack_skill_directory(
                args.skill_dir,
                tier1_limit=args.tier1_max,
                tier2_limit=args.tier2_max,
                tier3_limit=args.tier3_max,
            )
            result = bundle.to_dict()
        else:
            parser.print_help(sys.stderr)
            return 1
    except SkillPackError as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 1

    print(json.dumps(result, indent=2))
    return 0 if result.get("valid", False) else 1


if __name__ == "__main__":
    raise SystemExit(main())
