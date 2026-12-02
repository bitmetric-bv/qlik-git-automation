"""Plan v4 (B.2, B.6): regels uit de PR/MR-beschrijving, bump per type, pending-blok, tabblad-render."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from core import changelog as cl
from core import qlik_block as qb
from core import semver
from core.gitutil import Commit


def commit(subject, body="", author="Alice", date="2026-12-01"):
    return Commit("a" * 40, subject, author, body, date)


# ── changelog_lines ─────────────────────────────────────────────────────────

def test_regels_komen_uit_de_changelogsectie():
    c = commit("feat: omzet per regio", "## Changelog\n- feat: eerste\n- fix: tweede\n- feat!: derde")
    assert [(l.type, l.text, l.breaking) for l in cl.changelog_lines(c)] == [
        ("feat", "eerste", False), ("fix", "tweede", False), ("feat", "derde", True),
    ]


def test_lege_of_ontbrekende_sectie_valt_terug_op_het_onderwerp():
    assert [l.text for l in cl.changelog_lines(commit("fix: kpi", "## Changelog\n\n"))] == ["kpi"]
    assert [l.text for l in cl.changelog_lines(commit("fix: kpi", "geen sectie"))] == ["kpi"]


def test_sectie_stopt_bij_de_volgende_kop():
    c = commit("x", "## Changelog\n- feat: a\n\n## Testen\n- niet meenemen")
    assert [l.text for l in cl.changelog_lines(c)] == ["a"]


def test_github_suffix_wordt_gestript():
    assert cl.changelog_lines(commit("feat: omzet per regio (#3)"))[0].text == "omzet per regio"


def test_standaard_merge_berichten_gebruiken_de_titel_uit_de_body():
    gh = commit("Merge pull request #3 from org/feature/x", "feat: omzet per regio")
    gl = commit("Merge branch 'feature/x' into 'dev'",
                "Feature probe\n\nSee merge request grp/proj!3")
    assert cl.changelog_lines(gh)[0].text == "omzet per regio"
    assert cl.changelog_lines(gl)[0].text == "Feature probe"


def test_kaal_merge_bericht_levert_geen_regels():
    assert cl.changelog_lines(commit("Merge branch 'x' into 'dev'", "See merge request g/p!1")) == []


def test_breaking_change_regel_en_onbekend_prefix():
    (b,) = cl.changelog_lines(commit("x", "## Changelog\n- BREAKING CHANGE: veld hernoemd"))
    assert b.breaking and b.text == "veld hernoemd"
    (o,) = cl.changelog_lines(commit("Update: iets"))
    assert o.type == "overig" and o.text == "Update: iets"


# ── bump per type (B.6) ─────────────────────────────────────────────────────

@pytest.mark.parametrize("texts,expected", [
    (["feat!: x"], "major"),
    (["BREAKING CHANGE: x", "fix: y"], "major"),
    (["feat: x", "fix: y"], "minor"),
    (["fix: x"], "patch"),
    (["perf: x"], "patch"),
    (["revert: x"], "patch"),
    (["gewone tekst"], "patch"),
    (["docs: x", "chore: y"], "patch"),
    ([], None),
])
def test_bump_kind(texts, expected):
    assert cl.bump_kind([cl.parse_line(t) for t in texts]) == expected


def test_hotfix_is_begrensd_op_patch():
    assert semver.next_version("v1.3.0", "patch", cap="patch") == "v1.3.1"
    with pytest.raises(semver.HotfixScopeError):
        semver.next_version("v1.3.0", "minor", cap="patch")
    with pytest.raises(semver.HotfixScopeError):
        semver.next_version("v1.3.0", "major", cap="patch")


def test_zonder_tag_telt_de_baseline_v0_0_0():
    assert semver.next_version(None, "minor") == "v0.1.0"


def test_max_kind_neemt_het_zwaarste():
    assert semver.max_kind(["patch", "minor", None]) == "minor"
    assert semver.max_kind([]) is None


# ── entry-opmaak en parsing ─────────────────────────────────────────────────

def _lines(*texts):
    return [cl.parse_line(t) for t in texts]


def test_entry_heeft_nederlandse_koppen_in_vaste_volgorde_en_ontdubbelt():
    e = cl.format_entry("v1.4.0", "2026-12-01", ["Alice", "Bob", "Alice"],
                        _lines("fix: b", "feat: a", "feat: a", "feat!: breuk", "chore: ci"))
    assert e.index("⚠ Niet-compatibel") < e.index("### Toegevoegd") < e.index("### Opgelost") < e.index("### Technisch")
    assert e.count("- a") == 1
    assert "*Door: Alice, Bob*" in e


def test_alleen_technische_regels_geven_een_gebruikersregel():
    e = cl.format_entry("v1.4.1", "2026-12-01", [], _lines("docs: readme", "chore: x"))
    (entry,) = cl.parse_entries(e)
    assert entry.user_lines == (cl.TECH_ONLY_LINE,)


def test_parse_entries_roundtrip_zonder_technische_regels_en_met_breaking_prefix():
    e = cl.format_entry("v2.0.0", "2026-12-02", ["Alice"], _lines("feat!: veld weg", "fix: kpi", "chore: x"))
    (entry,) = cl.parse_entries(e)
    assert (entry.version, entry.date, entry.authors) == ("v2.0.0", "2026-12-02", ("Alice",))
    assert entry.user_lines == ("BREAKING: veld weg", "kpi")


# ── pending-blok ────────────────────────────────────────────────────────────

RELEASED = cl.format_entry("v1.3.0", "2026-11-01", ["Bob"], _lines("feat: oud"))


def _file(*entries):
    return cl.CHANGELOG_HEADER + "\n".join(entries)


def test_pending_blok_is_idempotent():
    pending = cl.format_entry("v1.4.0", "2026-12-01", ["Alice"], _lines("feat: nieuw"))
    once = cl.replace_pending(_file(RELEASED), "v1.3.0", pending)
    twice = cl.replace_pending(once, "v1.3.0", pending)
    assert once == twice
    assert once.count("## [v1.4.0]") == 1 and once.count("## [v1.3.0]") == 1


def test_verouderd_pending_blok_wordt_volledig_vervangen():
    stale = cl.format_entry("v1.3.1", "2026-11-20", ["Alice"], _lines("fix: oud pending"))
    now = cl.format_entry("v1.4.0", "2026-12-01", ["Alice"], _lines("feat: nieuw"))
    out = cl.replace_pending(_file(stale, RELEASED), "v1.3.0", now)
    assert "v1.3.1" not in out and "oud pending" not in out
    assert out.index("v1.4.0") < out.index("v1.3.0")


def test_na_een_release_wordt_het_vroegere_pending_blok_gewoon_vrijgegeven():
    pending = cl.format_entry("v1.4.0", "2026-12-01", ["Alice"], _lines("feat: nieuw"))
    released_now = cl.replace_pending(_file(RELEASED), "v1.3.0", pending)
    # basis-tag schuift naar v1.4.0: er is niets meer pending, de entry blijft staan
    after = cl.replace_pending(released_now, "v1.4.0", None)
    assert after.count("## [v1.4.0]") == 1 and after.count("## [v1.3.0]") == 1


def test_hotfix_entry_komt_boven_de_vrijgegeven_versies_zonder_dev_regels():
    hotfix = cl.format_entry("v1.3.1", "2026-12-03", ["Carol"], _lines("fix: spoed"))
    out = cl.replace_pending(_file(RELEASED), "v1.3.0", hotfix)
    assert out.index("v1.3.1") < out.index("v1.3.0") and "spoed" in out


def test_lege_file_krijgt_de_standaardkop():
    pending = cl.format_entry("v0.1.0", "2026-12-01", [], _lines("feat: eerste"))
    out = cl.replace_pending("", "v0.0.0", pending)
    assert out.startswith("# Changelog") and "## [v0.1.0]" in out


# ── tabblad als render van CHANGELOG.md ─────────────────────────────────────

def _changelog():
    new = cl.format_entry("v1.4.0", "2026-12-01", ["Alice"], _lines("feat: nieuw", "chore: intern"))
    return cl.replace_pending(_file(RELEASED), "v1.3.0", new)


def test_tabblad_toont_alle_versies_nieuwste_eerst_zonder_technische_regels():
    block = qb.render_block(cl.parse_entries(_changelog()))
    assert qb.is_valid_block(block)
    assert block.index("v1.4.0") < block.index("v1.3.0")
    assert "nieuw" in block and "oud" in block and "intern" not in block


def test_tabblad_is_deterministisch():
    entries = cl.parse_entries(_changelog())
    assert qb.render_block(entries) == qb.render_block(entries)


def test_verouderd_tabblad_wordt_hersteld_door_opnieuw_te_renderen():
    """Een Gitoqlok-commit vanuit een verouderde app draait het tabblad terug; de render herstelt het."""
    stale = qb.build_qlik_block("v1.2.0", "2026-10-01", "Dave", ["heel oud"])
    script = qb.update_qlik_changelog("///$tab Main\nLOAD 1;\n///$tab Changelog\n", stale)
    fresh = qb.render_block(cl.parse_entries(_changelog()))
    healed = qb.update_qlik_changelog(script, fresh)
    assert "heel oud" not in healed and "v1.4.0" in healed and "v1.3.0" in healed
    assert "///$tab Main" in healed and qb.is_valid_block(qb.BLOCK_RE.search(healed).group(0))
