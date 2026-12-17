"""Markdown-file memory: SOUL.md / USER.md / MEMORY.md / daily logs / people / groups.

Same pattern as OpenClaw: plain markdown files the agent reads at startup and
appends to as it learns. Human-editable, git-friendly, no database needed.
Retrieval is keyword search over the files (no vector DB in v1).
"""
from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

SECTIONS = {
    "soul": "SOUL.md",
    "user": "USER.md",
    "memory": "MEMORY.md",
    "identity": "IDENTITY.md",
}


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "unnamed"


class MemoryError(ValueError):
    """A memory operation was refused (e.g. a path escaping the root)."""


class Memory:
    def __init__(self, root: str | Path = "~/.agentkai/memory"):
        self.root = Path(root).expanduser()
        self.root.mkdir(parents=True, exist_ok=True)

    # ---- low-level file access -------------------------------------------

    def _path(self, name: str) -> Path:
        """Resolve *name* inside the memory root, or refuse it.

        The store is confined to its root (the same rule the media
        tools apply to their dirs): a name like ``"../outside.md"``,
        an absolute path elsewhere, a crafted ``INDEX.md`` entry
        pointing out of the tree, or a symlink planted inside the
        root must not turn read/write/append/replace into arbitrary
        file access. The dashboard already rejects ``..`` in its
        ``{name}`` segment, but the store itself — the layer every
        caller goes through — did not, so direct API use (and the
        people/groups index, which is plain editable markdown)
        escaped freely. The path is fully resolved, collapsing
        ``..`` and symlinks, before the containment check.
        """
        if not isinstance(name, str) or not name.strip():
            raise MemoryError(f"memory file name is empty: {name!r}")
        p = Path(name).expanduser()
        if not p.is_absolute():
            p = self.root / p
        resolved = p.resolve()
        root = self.root.resolve()
        if resolved == root or root not in resolved.parents:
            raise MemoryError(
                f"memory path escapes the memory root: {name!r}")
        return resolved

    def _resolve_section(self, section: str) -> str:
        if not isinstance(section, str):
            raise MemoryError(
                f"memory section must be a string, "
                f"got {type(section).__name__}")
        return SECTIONS.get(section.strip().lower(), section)

    def read(self, name: str) -> str:
        p = self._path(name)
        if p.is_dir():
            raise MemoryError(f"memory path is a directory: {name!r}")
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def write(self, section: str, text: str) -> None:
        """Write a whole section file.

        ``section`` is one of "soul" | "user" | "memory" | "identity", or a
        literal filename such as "SOUL.md" (backwards compatible).
        """
        p = self._path(self._resolve_section(section))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def replace(self, name: str, text: str) -> tuple[bool, str | None]:
        """Replace a root-level memory file, keeping the previous version.

        The old content is preserved via an atomic rename to a
        ``<name>.bak`` sidecar before the new content is written.

        Returns ``(created, backup)``: ``created`` is True when the file did
        not exist before; ``backup`` is the backup filename (``"<name>.bak"``)
        or None when there was no previous version to keep.
        """
        p = self._path(name)
        if p.is_dir():
            raise MemoryError(f"memory path is a directory: {name!r}")
        created = not p.exists()
        backup: str | None = None
        if not created:
            backup = name + ".bak"
            p.replace(self._path(backup))  # atomic: old content is the .bak
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return created, backup

    def append(self, name: str, content: str) -> None:
        p = self._path(name)
        if p.is_dir():
            raise MemoryError(f"memory path is a directory: {name!r}")
        prev = p.read_text(encoding="utf-8") if p.exists() else ""
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(prev + content, encoding="utf-8")

    # ---- daily log --------------------------------------------------------

    def _daily_name(self, day: date | None = None) -> str:
        return f"{(day or date.today()).isoformat()}.md"

    def append_daily(self, text: str, day: date | None = None) -> None:
        """Append a timestamped line to a daily log (default: today)."""
        stamp = datetime.now().strftime("%H:%M")
        self.append(self._daily_name(day), f"- [{stamp}] {text}\n")

    def log_day(self, line: str) -> None:
        """Backwards-compatible alias for :meth:`append_daily`."""
        self.append_daily(line)

    def read_daily(self, day: date | None = None) -> str:
        return self.read(self._daily_name(day))

    # ---- people / groups ---------------------------------------------------

    def _index_path(self, kind: str) -> Path:
        # Through _path, so a symlinked people/ or groups/ dir pointing
        # out of the root is refused like any other escape.
        return self._path(f"{kind}/INDEX.md")

    def _ensure_index(self, kind: str) -> None:
        idx = self._index_path(kind)
        idx.parent.mkdir(parents=True, exist_ok=True)
        if not idx.exists():
            idx.write_text(f"# {kind.title()} Index\n\n", encoding="utf-8")

    def _index_entries(self, kind: str) -> dict[str, str]:
        """Parse ``<kind>/INDEX.md`` into {display name: relative file path}."""
        self._ensure_index(kind)
        entries: dict[str, str] = {}
        for line in self._index_path(kind).read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*-\s+\*\*(.+?)\*\*\s+—\s+`([^`]+)`", line)
            if m:
                entries[m.group(1).strip()] = m.group(2).strip()
        return entries

    @staticmethod
    def _stub(name: str, notes: str = "") -> str:
        return (f"# {name}\n\n{notes.strip()}\n" if notes.strip()
                else f"# {name}\n")

    def _add_entry(self, kind: str, name: str, notes: str = "") -> Path:
        self._ensure_index(kind)
        entries = self._index_entries(kind)
        if name in entries:
            # _path refuses a crafted index entry that points outside
            # the root; a page deleted by hand is recreated instead of
            # returning a path that does not exist.
            page = self._path(entries[name])
            if not page.exists():
                page.parent.mkdir(parents=True, exist_ok=True)
                page.write_text(self._stub(name, notes), encoding="utf-8")
            return page
        rel = f"{kind}/{_slug(name)}.md"
        page = self._path(rel)
        if not page.exists():
            page.write_text(self._stub(name, notes), encoding="utf-8")
        with self._index_path(kind).open("a", encoding="utf-8") as fh:
            fh.write(f"- **{name}** — `{rel}`\n")
        return page

    def add_person(self, name: str, notes: str = "") -> Path:
        """Add a person page (idempotent) and return its path."""
        return self._add_entry("people", name, notes)

    def add_group(self, name: str, notes: str = "") -> Path:
        """Add a group page (idempotent) and return its path."""
        return self._add_entry("groups", name, notes)

    def _lookup(self, kind: str, name: str) -> str:
        for known, rel in self._index_entries(kind).items():
            if known.lower() == name.strip().lower():
                page = self._path(rel)  # refuses crafted escaping entries
                if not page.exists():
                    # Indexed but deleted by hand: recreate the stub
                    # rather than raising FileNotFoundError forever.
                    page.parent.mkdir(parents=True, exist_ok=True)
                    page.write_text(self._stub(known), encoding="utf-8")
                return page.read_text(encoding="utf-8")
        page = self._add_entry(kind, name.strip())
        return page.read_text(encoding="utf-8")

    def person(self, name: str) -> str:
        """Look up a person page by name; create a stub if it doesn't exist.

        Returns the page's markdown content.
        """
        return self._lookup("people", name)

    def group(self, name: str) -> str:
        """Look up a group page by name; create a stub if it doesn't exist."""
        return self._lookup("groups", name)

    def people(self) -> dict[str, str]:
        """Return {display name: relative path} for all known people."""
        return self._index_entries("people")

    def groups(self) -> dict[str, str]:
        return self._index_entries("groups")

    # ---- retrieval --------------------------------------------------------

    def _iter_markdown(self):
        root = self.root.resolve()
        for p in sorted(self.root.rglob("*.md")):
            # A symlinked .md pointing out of the root is not memory:
            # searching it would leak outside content into hits.
            if p.is_file() and root in p.resolve().parents:
                yield p

    def search(self, query: str, limit: int = 10) -> list[dict]:
        """Keyword search over all memory files.

        Returns up to ``limit`` hits ranked by score, each a dict with
        ``file`` (path relative to the memory root), ``lineno``,
        ``line``, and ``score``. Reference a hit as ``f"{file}:{lineno}"``.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 1:
            # hits[:-1] would silently drop the last hit instead of
            # meaning "no limit" (the goals store learned the SQLite
            # version of this lesson in 0.6.63).
            raise MemoryError("search limit must be a positive integer")
        terms = [t for t in re.findall(r"[a-z0-9]+", query.lower()) if len(t) > 2]
        if not terms:
            return []
        hits: list[dict] = []
        for path in self._iter_markdown():
            rel = str(path.relative_to(self.root))
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            name_boost = sum(2.0 for t in terms if t in rel.lower())
            for lineno, line in enumerate(text.splitlines(), start=1):
                low = line.lower()
                count = sum(low.count(t) for t in terms)
                if not count:
                    # A filename match boosts lines that actually contain
                    # a term — it must not mint hits from thin air. The
                    # old code let `name_boost` pass this gate, so every
                    # line of e.g. SOUL.md became a hit for "soul" and
                    # crowded real matches out of the top `limit`.
                    continue
                score = float(count) + name_boost * 0.1
                if rel in ("SOUL.md", "USER.md", "MEMORY.md"):
                    score *= 1.2
                if line.lstrip().startswith("#"):
                    score *= 1.5
                hits.append({"file": rel, "lineno": lineno,
                             "line": line.strip(), "score": round(score, 2)})
        hits.sort(key=lambda h: (-h["score"], h["file"], h["lineno"]))
        return hits[:limit]

    # ---- prompt assembly ---------------------------------------------------

    def context_block(self) -> str:
        """Assemble the memory files into a context block for the system prompt."""
        parts = []
        for name in ("SOUL.md", "USER.md", "MEMORY.md"):
            text = self.read(name).strip()
            if text:
                parts.append(f"[{name}]\n{text}")
        return "\n\n".join(parts)
