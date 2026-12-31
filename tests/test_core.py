"""Unit tests voor de portable core. Draai met: python -m pytest tests/ -q"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from core import changelog as cl
from core import qlik_block as qb
from core import semver
from core.config import _deep_merge, DEFAULTS
from core.gitutil import Commit


# ── semver: rolling-digit carry (ADR-0003 hersteld) ──

def test_bump_telt_het_laatste_segment_op():
    assert semver.bump_version("v0.0.1") == "v0.0.2"
    assert semver.bump_version("v1.2.3") == "v1.2.4"


def test_bump_rolt_elk_segment_over_bij_9():
    assert semver.bump_version("v0.0.9") == "v0.1.0"
    assert semver.bump_version("v0.1.9") == "v0.2.0"
    assert semver.bump_version("v0.9.9") == "v1.0.0"
    assert semver.bump_version("v1.9.9") == "v2.0.0"


def test_het_wijzigingstype_beinvloedt_het_nummer_niet():
    assert semver.next_version("v0.0.3", "major") == "v0.0.4"
    assert semver.next_version("v0.0.9", "minor") == "v0.1.0"


def test_bump_rejects_garbage():
    try:
        semver.bump_version("nope")
    except ValueError:
        return
    raise AssertionError("verwacht ValueError")


# ── filter op housekeeping- en botcommits ────────────────────

def test_filter_removes_housekeeping_and_seed_and_bot():
    commits = [
        Commit("a1", "feat: echt dashboard", "Alice"),
        Commit("b2", "Update branches table", "Alice"),
        Commit("c3", "chore: workflow-bestanden toegevoegd via qlik-git-automation [skip release]", "Alice"),
        Commit("d4", "Gitoqlok: auto-restore app properties after merge", "Bob"),
        Commit("e5", "chore(release): v0.0.1 [skip release]", "qlik-release-bot"),
        Commit("f6", "fix: echte bugfix", "Bob"),
    ]
    kept = cl.filter_meaningful_commits(
        commits,
        ["Gitoqlok: auto-restore app properties after merge", "Update branches table"],
        extra_markers=["[skip release]"],
        bot_name="qlik-release-bot",
    )
    assert [c.subject for c in kept] == ["feat: echt dashboard", "fix: echte bugfix"]


# ── qlik block: validity, round-trip, injection ──────────────

def test_block_is_valid():
    block = qb.build_qlik_block("v0.1.0", "2026-07-17", "Alice", ["feat: x", "fix: y"])
    assert qb.is_valid_block(block)


def test_block_neutralises_comment_terminator():
    block = qb.build_qlik_block("v0.1.0", "2026-07-17", "Alice", ["breaks */ here"])
    assert qb.is_valid_block(block)
    assert "breaks * / here" in block


def test_block_preserves_previous_rows():
    first = qb.build_qlik_block("v0.0.9", "2026-07-10", "Bob", ["oude wijziging"])
    second = qb.build_qlik_block("v0.1.0", "2026-07-17", "Alice", ["nieuwe wijziging"], first)
    assert "0.0.9" in second and "oude wijziging" in second
    assert "0.1.0" in second and "nieuwe wijziging" in second
    assert qb.is_valid_block(second)


def test_block_no_duplicate_on_rerun():
    first = qb.build_qlik_block("v0.1.0", "2026-07-17", "Alice", ["x"])
    again = qb.build_qlik_block("v0.1.0", "2026-07-17", "Alice", ["x"], first)
    assert again.count("0.1.0 ") <= 1 or again.count("\n0.1.0") == 1


def test_injection_after_tab_marker():
    script = "///$tab Main\nLOAD 1 AS a AUTOGENERATE 1;\n///$tab Changelog\n"
    block = qb.build_qlik_block("v0.1.0", "2026-07-17", "Alice", ["x"])
    out = qb.update_qlik_changelog(script, block, "Changelog")
    assert "///$tab Main" in out and "LOAD 1 AS a" in out          # script intact
    found = qb.BLOCK_RE.search(out)
    assert found and qb.is_valid_block(found.group(0))              # round-trip


def _block_directly_after_tab(out: str, marker="Changelog") -> bool:
    """True als het /* ... */ blok op de regel(s) direct ná de $tab-regel staat."""
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if "$tab" in line and marker in line:
            # Eerstvolgende niet-lege regel moet de blokopening zijn.
            j = i + 1
            while j < len(lines) and lines[j].strip() == "":
                j += 1
            return j < len(lines) and lines[j].startswith("/*")
    return False


def test_injection_block_directly_after_tab_at_eof():
    # $tab-regel is de laatste regel, zónder afsluitende newline.
    script = "///$tab Main\nLOAD 1 AS a AUTOGENERATE 1;\n///$tab Changelog"
    block = qb.build_qlik_block("v0.1.0", "2026-07-17", "Alice", ["x"])
    out = qb.update_qlik_changelog(script, block, "Changelog")
    assert _block_directly_after_tab(out)
    assert qb.is_valid_block(qb.BLOCK_RE.search(out).group(0))


def test_injection_block_after_tab_with_emoji_prefix():
    script = "///$tab 📝 Changelog\n"
    block = qb.build_qlik_block("v0.1.0", "2026-07-17", "Alice", ["x"])
    out = qb.update_qlik_changelog(script, block, "Changelog")
    assert _block_directly_after_tab(out)


def test_injection_block_after_tab_preserves_following_content():
    # Er staat script ná de Changelog-tab; blok moet direct onder de tab,
    # de overige inhoud blijft eronder staan.
    script = "///$tab Changelog\n///$tab Extra\nLOAD 2 AS b AUTOGENERATE 1;\n"
    block = qb.build_qlik_block("v0.1.0", "2026-07-17", "Alice", ["x"])
    out = qb.update_qlik_changelog(script, block, "Changelog")
    assert _block_directly_after_tab(out)
    assert "///$tab Extra" in out and "LOAD 2 AS b" in out       # inhoud behouden
    # Volgorde: Changelog-tab -> blok -> Extra-tab
    assert out.index("$tab Changelog") < out.index("/*") < out.index("$tab Extra")


def test_injection_negeert_commentaarkader_voor_de_tabregel():
    """Een ``/*-----``-commentaar in een eerdere tab van loadScript.qvs is niet het begin van het blok."""
    script = "///$tab Connections\n/*----------\nToelichting\n*/\nSET a=1;\n///$tab Changelog\n"
    old = qb.build_qlik_block("0.0.1", "2026-06-24", "Mitchell", ["oud"])
    new = qb.build_qlik_block("0.0.2", "2026-06-25", "Mitchell", ["nieuw"])
    out = qb.update_qlik_changelog(script + old + "\n", new, "Changelog")
    assert out == script + new + "\n"
    assert qb.update_qlik_changelog(out, new, "Changelog") == out


def test_injection_replaces_existing_block_in_place():
    block1 = qb.build_qlik_block("v0.0.9", "2026-07-10", "Bob", ["oud"])
    script = f"///$tab Changelog\n{block1}\n"
    block2 = qb.build_qlik_block("v0.1.0", "2026-07-17", "Alice", ["nieuw"], block1)
    out = qb.update_qlik_changelog(script, block2, "Changelog")
    assert out.count("/*") == 1 and out.count("*/") == 1           # geen dubbel blok


# ── config merge ─────────────────────────────────────────────

def test_config_deep_merge_keeps_defaults():
    merged = _deep_merge(DEFAULTS, {"main_branch": "trunk"})
    assert merged["main_branch"] == "trunk"
    assert merged["dev_branch"] == "dev"                           # default behouden
    assert merged["load_script"]["tab_marker"] == "Changelog"
