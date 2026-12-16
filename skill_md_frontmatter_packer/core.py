"""Core validator and deterministic packer for Agent Skills (SKILL.md) bundles."""
import hashlib
import json
import math
import os
import posixpath
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")
MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


class SkillPackError(ValueError):
    """Raised when SKILL.md structure or bundle inputs are invalid."""


@dataclass(frozen=True)
class SkillFrontmatter:
    """Validated metadata parsed from SKILL.md YAML frontmatter."""

    name: str
    description: str
    triggers: Tuple[str, ...] = ()
    allowed_tools: Tuple[str, ...] = ()
    version: str = "0.1.0"
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BudgetReport:
    """Progressive-disclosure token usage across Tiers 1, 2, and 3."""

    tier1_tokens: int
    tier1_limit: int
    tier2_tokens: int
    tier2_limit: int
    tier3_tokens: int
    tier3_limit: int
    within_budget: bool
    violations: Tuple[str, ...] = ()


@dataclass
class PackedSkillBundle:
    """Deterministic packed Agent Skill manifest and validation outcome."""

    valid: bool
    frontmatter: Optional[SkillFrontmatter]
    budgets: BudgetReport
    bundle_sha256: str
    file_hashes: Dict[str, str]
    verified_links: List[str]
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    manifest: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "bundle_sha256": self.bundle_sha256,
            "frontmatter": asdict(self.frontmatter) if self.frontmatter else None,
            "budgets": asdict(self.budgets),
            "file_hashes": self.file_hashes,
            "verified_links": self.verified_links,
            "errors": self.errors,
            "warnings": self.warnings,
            "manifest": self.manifest,
        }


def _estimate_tokens(text: str) -> int:
    if not text or not text.strip():
        return 0
    return max(1, int(math.ceil(len(text) / 4.0)))


def _strip_quotes(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    return s


def _parse_yaml_subset(block: str) -> Dict[str, Any]:
    data: Dict[str, Any] = {}
    current_list_key: Optional[str] = None
    for raw_line in block.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        stripped = raw_line.strip()
        if stripped.startswith("- ") and current_list_key is not None:
            item = _strip_quotes(stripped[2:].strip())
            if item:
                data[current_list_key].append(item)
            continue
        current_list_key = None
        if ":" not in raw_line:
            raise SkillPackError(f"Malformed YAML frontmatter line: {raw_line!r}")
        key, raw_val = raw_line.split(":", 1)
        key = key.strip()
        val = raw_val.strip()
        if not key:
            raise SkillPackError(f"Empty YAML key in line: {raw_line!r}")
        if val == "":
            data[key] = []
            current_list_key = key
        elif val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            items = [_strip_quotes(x) for x in inner.split(",") if x.strip()] if inner else []
            data[key] = items
        else:
            data[key] = _strip_quotes(val)
    return data


def parse_skill_markdown(text: str) -> Tuple[SkillFrontmatter, str, str]:
    """Parse SKILL.md into (SkillFrontmatter, raw_frontmatter, markdown_body)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise SkillPackError("SKILL.md must begin with YAML frontmatter delimiter '---'.")

    end_idx: Optional[int] = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise SkillPackError("SKILL.md frontmatter is missing closing '---' delimiter.")

    raw_fm = "\n".join(lines[1:end_idx])
    body = "\n".join(lines[end_idx + 1 :]).strip()
    parsed = _parse_yaml_subset(raw_fm)

    name = str(parsed.get("name", "")).strip()
    description = str(parsed.get("description", "")).strip()
    if not NAME_RE.match(name):
        raise SkillPackError(
            f"Skill name {name!r} must be kebab-case (3-64 chars, lowercase alphanumeric and hyphens)."
        )
    if len(description) < 12:
        raise SkillPackError("Skill description must be at least 12 characters for discovery routing.")

    raw_triggers = parsed.get("triggers", ())
    if isinstance(raw_triggers, str):
        triggers = tuple(t.strip() for t in raw_triggers.split(",") if t.strip())
    elif isinstance(raw_triggers, list):
        triggers = tuple(str(t).strip() for t in raw_triggers if str(t).strip())
    else:
        triggers = ()

    raw_tools = parsed.get("allowed-tools", parsed.get("allowed_tools", ()))
    if isinstance(raw_tools, str):
        allowed_tools = tuple(t.strip() for t in raw_tools.split(",") if t.strip())
    elif isinstance(raw_tools, list):
        allowed_tools = tuple(str(t).strip() for t in raw_tools if str(t).strip())
    else:
        allowed_tools = ()

    version = str(parsed.get("version", "0.1.0")).strip() or "0.1.0"
    known = {"name", "description", "triggers", "allowed-tools", "allowed_tools", "version"}
    extra = {k: v for k, v in parsed.items() if k not in known}

    fm = SkillFrontmatter(
        name=name,
        description=description,
        triggers=triggers,
        allowed_tools=allowed_tools,
        version=version,
        extra=extra,
    )
    return fm, raw_fm, body


def verify_local_links(body: str, available_files: Sequence[str]) -> Tuple[List[str], List[str]]:
    """Verify local relative links in SKILL.md body against bundle file paths."""
    norm_available = {posixpath.normpath(p.replace("\\", "/")) for p in available_files}
    verified: List[str] = []
    errors: List[str] = []

    for raw_target in MD_LINK_RE.findall(body):
        target = raw_target.split("#", 1)[0].strip()
        if not target or target.startswith(("http://", "https://", "mailto:")):
            continue
        clean = target.replace("\\", "/")
        if clean.startswith("/") or ".." in clean.split("/"):
            errors.append(f"Unsafe or non-relative link path: {raw_target}")
            continue
        norm_target = posixpath.normpath(clean)
        if norm_target not in norm_available:
            errors.append(f"Broken local skill link: {raw_target}")
        else:
            if norm_target not in verified:
                verified.append(norm_target)
    return verified, errors


def pack_skill_bundle(
    skill_files: Dict[str, str],
    tier1_limit: int = 120,
    tier2_limit: int = 1800,
    tier3_limit: int = 6000,
) -> PackedSkillBundle:
    """Validate SKILL.md, enforce progressive-disclosure budgets, and build deterministic bundle."""
    if not skill_files:
        raise SkillPackError("skill_files mapping cannot be empty.")

    norm_files = {posixpath.normpath(k.replace("\\", "/")): v for k, v in skill_files.items()}
    if "SKILL.md" not in norm_files:
        raise SkillPackError("Skill bundle must contain 'SKILL.md' at the root.")

    errors: List[str] = []
    warnings: List[str] = []

    fm: Optional[SkillFrontmatter] = None
    raw_fm = ""
    body = ""
    try:
        fm, raw_fm, body = parse_skill_markdown(norm_files["SKILL.md"])
    except SkillPackError as exc:
        errors.append(str(exc))

    tier1_tok = _estimate_tokens(raw_fm)
    tier2_tok = _estimate_tokens(body)
    tier3_tok = sum(_estimate_tokens(content) for path, content in norm_files.items() if path != "SKILL.md")

    violations: List[str] = []
    if tier1_tok > tier1_limit:
        violations.append(f"Tier 1 frontmatter ({tier1_tok}t) exceeds limit ({tier1_limit}t)")
    if tier2_tok > tier2_limit:
        violations.append(f"Tier 2 body ({tier2_tok}t) exceeds limit ({tier2_limit}t)")
    if tier3_tok > tier3_limit:
        violations.append(f"Tier 3 references/scripts ({tier3_tok}t) exceeds limit ({tier3_limit}t)")

    for v in violations:
        errors.append(v)

    if fm is not None and not fm.triggers:
        warnings.append("No explicit 'triggers' declared; routing relies solely on description.")

    verified_links, link_errors = verify_local_links(body or norm_files["SKILL.md"], list(norm_files.keys()))
    errors.extend(link_errors)

    file_hashes: Dict[str, str] = {}
    bundle_hasher = hashlib.sha256()
    for path in sorted(norm_files.keys()):
        content_bytes = norm_files[path].replace("\r\n", "\n").encode("utf-8")
        digest = hashlib.sha256(content_bytes).hexdigest()
        file_hashes[path] = digest
        bundle_hasher.update(f"{path}:{digest}\n".encode("utf-8"))

    budgets = BudgetReport(
        tier1_tokens=tier1_tok,
        tier1_limit=tier1_limit,
        tier2_tokens=tier2_tok,
        tier2_limit=tier2_limit,
        tier3_tokens=tier3_tok,
        tier3_limit=tier3_limit,
        within_budget=len(violations) == 0,
        violations=tuple(violations),
    )

    manifest = {
        "schema_version": "agent-skills/v1",
        "skill_name": fm.name if fm else None,
        "version": fm.version if fm else None,
        "tier1_metadata": asdict(fm) if fm else None,
        "files": [{"path": p, "sha256": file_hashes[p], "tokens": _estimate_tokens(norm_files[p])} for p in sorted(norm_files)],
    }

    return PackedSkillBundle(
        valid=len(errors) == 0,
        frontmatter=fm,
        budgets=budgets,
        bundle_sha256=bundle_hasher.hexdigest(),
        file_hashes=file_hashes,
        verified_links=verified_links,
        errors=errors,
        warnings=warnings,
        manifest=manifest,
    )


def pack_skill_directory(
    skill_dir: str,
    tier1_limit: int = 120,
    tier2_limit: int = 1800,
    tier3_limit: int = 6000,
) -> PackedSkillBundle:
    """Load an Agent Skill directory from disk and pack/validate it deterministically."""
    root = Path(skill_dir)
    if not root.exists() or not root.is_dir():
        raise SkillPackError(f"Skill directory does not exist: {skill_dir}")

    files: Dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in {".git", "__pycache__"})
        for fname in sorted(filenames):
            full = Path(dirpath) / fname
            rel = posixpath.normpath(str(full.relative_to(root)).replace("\\", "/"))
            files[rel] = full.read_text(encoding="utf-8", errors="replace")

    return pack_skill_bundle(
        files,
        tier1_limit=tier1_limit,
        tier2_limit=tier2_limit,
        tier3_limit=tier3_limit,
    )
