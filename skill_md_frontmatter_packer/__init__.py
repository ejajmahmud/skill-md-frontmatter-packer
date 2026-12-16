"""SKILL.md Frontmatter Packer: validates frontmatter, disclosure budgets, links, and packs skill bundles."""
from .core import (
    BudgetReport,
    PackedSkillBundle,
    SkillFrontmatter,
    SkillPackError,
    pack_skill_bundle,
    pack_skill_directory,
    parse_skill_markdown,
    verify_local_links,
)

__version__ = "0.1.0"
__all__ = [
    "BudgetReport",
    "PackedSkillBundle",
    "SkillFrontmatter",
    "SkillPackError",
    "pack_skill_bundle",
    "pack_skill_directory",
    "parse_skill_markdown",
    "verify_local_links",
]
