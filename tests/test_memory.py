"""Tests for markdown-file memory."""
from datetime import date

import pytest

from agentkai.memory import Memory, MemoryError


@pytest.fixture()
def mem(tmp_path):
    return Memory(root=tmp_path / "memory")


def test_write_section_aliases(mem):
    mem.write("soul", "You are Kai.")
    mem.write("user", "The user likes tea.")
    mem.write("memory", "Fact one.")
    assert mem.read("SOUL.md") == "You are Kai."
    assert mem.read("USER.md") == "The user likes tea."
    assert mem.read("MEMORY.md") == "Fact one."
    # literal filenames still work (backwards compatible)
    mem.write("SOUL.md", "v2")
    assert mem.read("SOUL.md") == "v2"


def test_append_daily(mem):
    mem.append_daily("learned something")
    text = mem.read(f"{date.today().isoformat()}.md")
    assert "learned something" in text
    assert text.startswith("- [")


def test_log_day_alias(mem):
    mem.log_day("alias works")
    assert "alias works" in mem.read_daily()


def test_context_block(mem):
    mem.write("soul", "persona")
    mem.write("user", "prefs")
    block = mem.context_block()
    assert "[SOUL.md]\npersona" in block
    assert "[USER.md]\nprefs" in block
    assert "MEMORY.md" not in block  # empty files are skipped


# ---- people / groups ----------------------------------------------------------


def test_add_person_idempotent(mem):
    p1 = mem.add_person("Muhammad Araf", "co-built okfsmith")
    p2 = mem.add_person("Muhammad Araf")
    assert p1 == p2
    assert "co-built okfsmith" in p1.read_text()
    assert mem.people() == {"Muhammad Araf": "people/muhammad-araf.md"}


def test_person_lookup_creates_stub(mem):
    content = mem.person("Someone New")
    assert "# Someone New" in content
    # second lookup finds it (case-insensitive) without duplicating
    assert mem.person("someone new") == content
    assert len(mem.people()) == 1


def test_add_group(mem):
    mem.add_group("OKF team", "open-source build team")
    assert mem.groups() == {"OKF team": "groups/okf-team.md"}
    assert "open-source build team" in mem.group("okf team")


def test_index_file_is_human_readable(mem):
    mem.add_person("Ada Lovelace", "first programmer")
    index = (mem.root / "people" / "INDEX.md").read_text()
    assert "Ada Lovelace" in index
    assert "people/ada-lovelace.md" in index


# ---- search -------------------------------------------------------------------


def test_search_ranking(mem):
    mem.write("memory", "blorpt appears here\nblorpt appears twice blorpt\n")
    mem.write("soul", "nothing relevant\n")
    (mem.root / "2026-01-01.md").write_text("a single blorpt\n")
    hits = mem.search("blorpt")
    assert hits, "expected hits"
    # MEMORY.md line with 2 occurrences outranks the daily log's single one
    assert hits[0]["file"] == "MEMORY.md"
    assert hits[0]["lineno"] == 2
    # refs are file:line
    ref = f"{hits[0]['file']}:{hits[0]['lineno']}"
    assert ref == "MEMORY.md:2"
    # scores descend
    scores = [h["score"] for h in hits]
    assert scores == sorted(scores, reverse=True)


def test_search_ignores_short_terms(mem):
    mem.write("memory", "some content here")
    assert mem.search("a") == []
    assert mem.search("") == []


def test_search_multi_term(mem):
    mem.write("memory", "the quick brown fox\nlazy dog sleeps\n")
    hits = mem.search("quick fox")
    assert hits and hits[0]["lineno"] == 1


def test_search_filename_match_does_not_mint_hits(mem):
    # A term matching a filename (SOUL.md ~ "soul") used to turn every
    # line of that file into a hit, crowding real matches out of the
    # top `limit`. Only lines that actually contain a term are hits;
    # the filename boost still lifts the file's real matches.
    (mem.root / "SOUL.md").write_text(
        "# Soul\nline one\nline two\nline three\n")
    (mem.root / "NOTES.md").write_text("soul appears here\n")
    hits = mem.search("soul")
    assert hits
    assert all("soul" in h["line"].lower() for h in hits)
    assert hits[0]["file"] == "SOUL.md"
    assert hits[0]["lineno"] == 1
    assert {h["file"] for h in hits} == {"SOUL.md", "NOTES.md"}


def test_search_missing_root_is_empty(tmp_path):
    m = Memory(root=tmp_path / "fresh")
    assert m.search("anything") == []


def test_replace_creates_and_backs_up(mem):
    created, backup = mem.replace("NOTES.md", "first version")
    assert created is True
    assert backup is None
    assert mem.read("NOTES.md") == "first version"

    created, backup = mem.replace("NOTES.md", "second version")
    assert created is False
    assert backup == "NOTES.md.bak"
    assert mem.read("NOTES.md") == "second version"
    # the old content survives in the sidecar, byte-identical
    assert mem.read("NOTES.md.bak") == "first version"


def test_memory_paths_cannot_escape_the_root(mem, tmp_path):
    # The dashboard rejected ".." in its {name} segment, but the store
    # itself did not: read/write/append/replace with "../outside.md"
    # (or an absolute path, or a symlink planted inside the root) were
    # arbitrary file access outside the memory tree.
    outside = tmp_path / "outside.md"
    outside.write_text("outside secret")
    for bad in ("../outside.md", "people/../../outside.md",
                str(outside), "", "   ", "."):
        with pytest.raises(MemoryError):
            mem.read(bad)
    with pytest.raises(MemoryError):
        mem.write("../pwned.md", "x")
    with pytest.raises(MemoryError):
        mem.append("../outside.md", "x")
    with pytest.raises(MemoryError):
        mem.replace("../outside.md", "x")
    assert not (tmp_path / "pwned.md").exists()
    assert outside.read_text() == "outside secret"
    assert not (tmp_path / "outside.md.bak").exists()

    (mem.root / "link.md").symlink_to(outside)
    with pytest.raises(MemoryError):
        mem.read("link.md")
    with pytest.raises(MemoryError):
        mem.replace("link.md", "x")
    # search must not leak the symlinked outside file either
    assert mem.search("outside secret") == []
    # legitimate nested paths still work, parents created as needed
    mem.write("people/nested.md", "nested ok")
    assert mem.read("people/nested.md") == "nested ok"
    mem.append("notes/deep.md", "deep")
    assert mem.read("notes/deep.md") == "deep"


def test_crafted_index_entry_cannot_escape_the_root(mem, tmp_path):
    # INDEX.md is plain editable markdown; an entry pointing outside
    # the root used to make person()/add_person() read and return the
    # outside file.
    (tmp_path / "outside.md").write_text("outside secret")
    mem.add_person("Ada", "hi")
    (mem.root / "people" / "INDEX.md").write_text(
        "# People Index\n\n- **Evil** — `../outside.md`\n")
    with pytest.raises(MemoryError):
        mem.person("Evil")
    with pytest.raises(MemoryError):
        mem.add_person("Evil")


def test_deleted_person_page_is_recreated(mem):
    page = mem.add_person("Ada Lovelace", "first programmer")
    page.unlink()
    # Indexed but missing used to raise FileNotFoundError on lookup and
    # return a nonexistent path on add; the stub is recreated instead.
    assert "# Ada Lovelace" in mem.person("ada lovelace")
    assert page.exists()
    page.unlink()
    assert mem.add_person("Ada Lovelace") == page
    assert page.exists()


def test_search_limit_must_be_positive(mem):
    mem.write("memory", "blorpt one\nblorpt two\n")
    for bad in (0, -1, True, "2"):
        with pytest.raises(MemoryError):
            mem.search("blorpt", limit=bad)
    assert len(mem.search("blorpt", limit=1)) == 1
