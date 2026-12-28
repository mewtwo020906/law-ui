"""Read-only catalog and loader for the bundled Legal-Skills-Chinese files."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any


_SKILL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,100}$")
_MAX_SKILL_CHARS = 60_000
_MAX_PROMPT_TOTAL_CHARS = 80_000
_MAX_PROMPT_SKILL_CHARS = 20_000


class LegalSkillCatalog:
    """Discover immutable SKILL.md files without executing their contents."""

    def __init__(self, project_root: Path | None = None, skills_root: Path | None = None):
        self.project_root = (project_root or Path(__file__).resolve().parents[1]).resolve()
        configured = skills_root or os.environ.get("LEGAL_SKILLS_DIR")
        candidate = Path(configured).expanduser() if configured else self.project_root / "integrations" / "legal-skills-chinese"
        candidate = candidate.resolve()
        if (candidate / "skills").is_dir():
            candidate = candidate / "skills"
        self.root = candidate

    @property
    def source_url(self) -> str:
        return "https://github.com/THUYRan/Legal-Skills-Chinese"

    def _files(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        return sorted(
            (path for path in self.root.iterdir() if path.is_dir() and (path / "SKILL.md").is_file()),
            key=lambda path: path.name.lower(),
        )

    @staticmethod
    def _frontmatter(raw: str) -> tuple[dict[str, str], str]:
        lines = raw.splitlines()
        if not lines or lines[0].strip() != "---":
            return {}, raw
        end = next((index for index in range(1, len(lines)) if lines[index].strip() == "---"), None)
        if end is None:
            return {}, raw
        metadata: dict[str, str] = {}
        current: str | None = None
        for line in lines[1:end]:
            match = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
            if match:
                current, value = match.groups()
                metadata[current] = "" if value == "|" else value.strip().strip("'\"")
            elif current and line.startswith((" ", "\t")):
                metadata[current] = (metadata.get(current, "") + "\n" + line.strip()).strip()
        return metadata, "\n".join(lines[end + 1:]).lstrip()

    def _read(self, path: Path) -> tuple[dict[str, str], str, str]:
        raw = path.read_text(encoding="utf-8")
        metadata, body = self._frontmatter(raw)
        return metadata, body, raw

    def _path_for(self, skill_id: str) -> Path:
        if not isinstance(skill_id, str) or not _SKILL_ID.fullmatch(skill_id.strip()):
            raise ValueError("skill_id 无效")
        path = (self.root / skill_id.strip() / "SKILL.md").resolve()
        try:
            path.relative_to(self.root)
        except ValueError as error:
            raise ValueError("skill_id 无效") from error
        if not path.is_file():
            raise KeyError(f"未找到法律技能：{skill_id}")
        return path

    def list_skills(self) -> list[dict[str, Any]]:
        result = []
        for directory in self._files():
            try:
                metadata, _body, _raw = self._read(directory / "SKILL.md")
            except (OSError, UnicodeError):
                continue
            result.append({
                "id": directory.name,
                "name": metadata.get("name") or directory.name,
                "description": metadata.get("description", ""),
            })
        return result

    def get_skill(self, skill_id: str) -> dict[str, Any]:
        path = self._path_for(skill_id)
        metadata, body, raw = self._read(path)
        return {
            "id": path.parent.name,
            "name": metadata.get("name") or path.parent.name,
            "description": metadata.get("description", ""),
            "content": raw[:_MAX_SKILL_CHARS],
            "truncated": len(raw) > _MAX_SKILL_CHARS,
        }

    def selected(self, skill_ids: Any) -> list[dict[str, Any]]:
        if skill_ids is None:
            return []
        if not isinstance(skill_ids, list):
            raise ValueError("skill_ids 必须是数组")
        result = []
        seen: set[str] = set()
        for value in skill_ids:
            skill_id = str(value).strip()
            if not skill_id or skill_id in seen:
                continue
            item = self.get_skill(skill_id)
            seen.add(skill_id)
            result.append(item)
        return result

    def prompt_context(self, skills: list[dict[str, Any]]) -> str:
        if not skills:
            return ""
        blocks = []
        used = 0
        for skill in skills:
            remaining = _MAX_PROMPT_TOTAL_CHARS - used
            if remaining <= 0:
                break
            content_limit = min(_MAX_PROMPT_SKILL_CHARS, max(0, remaining - 120))
            content = str(skill.get("content", ""))[:content_limit]
            if len(str(skill.get("content", ""))) > content_limit:
                content += "\n[技能正文已截断，仅保留前段方法论。]"
            blocks.append(
                f"<legal_skill id=\"{skill['id']}\" name=\"{skill['name']}\">\n"
                f"{content}\n</legal_skill>"
            )
            used += len(blocks[-1]) + 2
        return "\n\n".join(blocks)


__all__ = ["LegalSkillCatalog"]
