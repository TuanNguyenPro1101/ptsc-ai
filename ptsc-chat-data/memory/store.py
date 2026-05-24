"""Shared agent memory store — retrieval API for engineering knowledge.

Provides semantic search over structured memory entries (decisions, incidents,
learnings, patterns, anti-patterns). Agents query this before making architectural
decisions or implementing features in unfamiliar areas.

Storage: markdown files in memory/ subdirectories (git-tracked, human-readable).
Retrieval: keyword + frontmatter tag matching (Phase 1); embedding-based (Phase 2).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any


MEMORY_DIR = Path(__file__).resolve().parent

CATEGORIES = ["decisions", "incidents", "learnings", "patterns", "anti-patterns"]


@dataclass
class MemoryEntry:
    """A single memory entry."""
    category: str
    title: str
    content: str
    tags: list[str] = field(default_factory=list)
    date: str = ""
    file_path: str = ""
    relevance_score: float = 0.0


class MemoryStore:
    """Query and manage engineering memory."""

    def __init__(self, memory_dir: Path | None = None):
        self._dir = memory_dir or MEMORY_DIR
        self._entries: list[MemoryEntry] | None = None

    def _load_entries(self) -> list[MemoryEntry]:
        """Load all memory entries from markdown files."""
        if self._entries is not None:
            return self._entries

        entries: list[MemoryEntry] = []
        for category in CATEGORIES:
            category_dir = self._dir / category
            if not category_dir.exists():
                continue
            for md_file in category_dir.glob("*.md"):
                entry = self._parse_entry(md_file, category)
                if entry:
                    entries.append(entry)

        self._entries = entries
        return entries

    def _parse_entry(self, path: Path, category: str) -> MemoryEntry | None:
        """Parse a markdown memory entry with optional frontmatter."""
        try:
            content = path.read_text(encoding="utf-8")
        except Exception:
            return None

        title = path.stem.replace("-", " ").replace("_", " ").title()
        tags: list[str] = []
        entry_date = ""

        # Parse YAML-like frontmatter (simple key: value)
        if content.startswith("---"):
            end = content.find("---", 3)
            if end > 0:
                frontmatter = content[3:end].strip()
                content = content[end + 3:].strip()
                for line in frontmatter.split("\n"):
                    if line.startswith("title:"):
                        title = line.split(":", 1)[1].strip().strip('"')
                    elif line.startswith("tags:"):
                        raw_tags = line.split(":", 1)[1].strip()
                        tags = [t.strip().strip("[]\"'") for t in raw_tags.split(",")]
                    elif line.startswith("date:"):
                        entry_date = line.split(":", 1)[1].strip()

        return MemoryEntry(
            category=category,
            title=title,
            content=content,
            tags=tags,
            date=entry_date,
            file_path=str(path.relative_to(self._dir)),
        )

    def search(self, query: str, top_k: int = 5) -> list[MemoryEntry]:
        """Search memory entries by keyword matching.

        Phase 1: simple keyword + tag matching.
        Phase 2: will add embedding-based semantic search.
        """
        entries = self._load_entries()
        query_lower = query.lower()
        query_tokens = set(re.sub(r"[^\w\s]", " ", query_lower).split())

        scored: list[tuple[float, MemoryEntry]] = []
        for entry in entries:
            score = self._score_entry(entry, query_lower, query_tokens)
            if score > 0:
                entry.relevance_score = score
                scored.append((score, entry))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [entry for _, entry in scored[:top_k]]

    def _score_entry(
        self, entry: MemoryEntry, query_lower: str, query_tokens: set[str]
    ) -> float:
        """Score an entry's relevance to a query."""
        score = 0.0
        text = f"{entry.title} {entry.content}".lower()
        tag_text = " ".join(entry.tags).lower()

        # Exact phrase match in title (highest signal)
        if query_lower in entry.title.lower():
            score += 5.0

        # Tag matches
        for token in query_tokens:
            if token in tag_text:
                score += 3.0

        # Token matches in content
        for token in query_tokens:
            if len(token) >= 3 and token in text:
                score += 1.0

        return score

    def get_by_category(self, category: str) -> list[MemoryEntry]:
        """Get all entries in a category."""
        entries = self._load_entries()
        return [e for e in entries if e.category == category]

    def record_learning(
        self,
        title: str,
        context: str,
        resolution: str,
        tags: list[str] | None = None,
    ) -> Path:
        """Record a new learning entry."""
        today = date.today().isoformat()
        slug = re.sub(r"[^\w\s-]", "", title.lower()).replace(" ", "-")[:60]
        filename = f"{today}-{slug}.md"
        path = self._dir / "learnings" / filename
        path.parent.mkdir(parents=True, exist_ok=True)

        content = f"""---
title: "{title}"
date: {today}
tags: [{', '.join(tags or [])}]
---

## Context
{context}

## Resolution
{resolution}
"""
        path.write_text(content, encoding="utf-8")
        self._entries = None  # invalidate cache
        return path

    def record_incident(
        self,
        title: str,
        symptoms: str,
        root_cause: str,
        fix: str,
        tags: list[str] | None = None,
    ) -> Path:
        """Record a new incident entry."""
        today = date.today().isoformat()
        slug = re.sub(r"[^\w\s-]", "", title.lower()).replace(" ", "-")[:60]
        filename = f"{today}-{slug}.md"
        path = self._dir / "incidents" / filename
        path.parent.mkdir(parents=True, exist_ok=True)

        content = f"""---
title: "{title}"
date: {today}
tags: [{', '.join(tags or [])}]
---

## Symptoms
{symptoms}

## Root Cause
{root_cause}

## Fix
{fix}
"""
        path.write_text(content, encoding="utf-8")
        self._entries = None
        return path
