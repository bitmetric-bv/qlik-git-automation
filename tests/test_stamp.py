"""Plan v4 (B.1/B.2): de generieke stempelengine met ECHTE git-repo's (profielen dev en hotfix)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from core import gitutil as g
from core import qlik_block as qb
from core import stamp
from core.config import DEFAULTS
from core.semver import HotfixScopeError
from gitrepo import Repo

CFG = DEFAULTS
TAB = "data_load_script/Changelog.qvs"


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path / "r")
    r.write(TAB, "///$tab Changelog\n")
    r.write("data_load_script/Main.qvs", "///$tab Main\nLOAD 1 AS a AUTOGENERATE 1;\n")
    r.git("add", "-A")
    r.git("commit", "-q", "-m", "Gitoqlok initial commit")
    r.git("tag", "-a", "v0.0.0", "-m", "baseline")
    r.branch("dev")
    return r


def stamp_dev(r):
    res = stamp.compute(stamp.dev_profile(CFG), CFG, r.path)
    return res, stamp.commit_stamp(res, r.path)


def release(r, tag):
    """dev -> main als merge-commit, tag, daarna dev fast-forward naar main (de release-job)."""
    r.switch("main")
    m = r.merge("dev", f"Release {tag}")
    r.git("tag", "-a", tag, "-m", tag)
    r.switch("dev")
    r.git("merge", "-q", "--ff-only", "main")
    return m


def read(r, path):
    with open(os.path.join(r.path, path), encoding="utf-8") as f:
        return f.read()


# ── profiel dev ─────────────────────────────────────────────────────────────

def test_eerste_stempel_schrijft_changelog_en_tabblad(repo):
    repo.feature("one", "dev", "feat: omzet per regio", "## Changelog\n- feat: omzet per regio\n- fix: kpi")
    res, sha = stamp_dev(repo)
    assert res.version == "v0.0.1" and sha
    assert set(res.files) == {"CHANGELOG.md", TAB}
    assert "## [v0.0.1]" in read(repo, "CHANGELOG.md")
    tab = read(repo, TAB)
    assert "v0.0.1" in tab and "omzet per regio" in tab and qb.is_valid_block(qb.BLOCK_RE.search(tab).group(0))
    assert repo.git("log", "-1", "--format=%an") == stamp.BOT_NAME
    assert repo.git("log", "-1", "--format=%s") == "chore(release): changelog voorbereid voor v0.0.1"


def test_een_verouderd_pending_blok_wordt_opgeruimd_met_een_eigen_onderwerp(repo):
    """Zonder versie mag het onderwerp niet "geen pending wijzigingen (pending)" worden."""
    repo.feature("one", "dev", "feat: a", "## Changelog\n- feat: a")
    stamp_dev(repo)
    release(repo, "v0.0.1")
    spook = "## [v0.0.2] - 2026-01-01\n\n### Toegevoegd\n- spook\n\n## [v0.0.1]"
    repo.write("CHANGELOG.md", read(repo, "CHANGELOG.md").replace("## [v0.0.1]", spook, 1))
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "chore(release): changelog voorbereid voor v0.0.2")

    res, sha = stamp_dev(repo)
    assert res.version is None and res.changed and sha
    assert "spook" not in read(repo, "CHANGELOG.md")
    assert repo.git("log", "-1", "--format=%s") == "chore(release): pending-blok verwijderd"


def test_stempel_is_idempotent_en_telt_zijn_eigen_commit_niet_mee(repo):
    repo.feature("one", "dev", "feat: a", "## Changelog\n- feat: a")
    _, first = stamp_dev(repo)
    head = repo.git("rev-parse", "HEAD")
    res, second = stamp_dev(repo)
    assert first and second is None and not res.changed
    assert repo.git("rev-parse", "HEAD") == head


def test_sync_en_proces_commits_tellen_niet_als_inhoud(repo):
    repo.feature("one", "dev", "feat: a", "## Changelog\n- feat: a")
    stamp_dev(repo)
    repo.commit("x.txt", "chore(sync): main -> dev")
    repo.commit("y.txt", "chore(qlik-process): beheerd bestand bijgewerkt")
    res, sha = stamp_dev(repo)
    assert sha is None and not res.changed


def test_nieuwe_breaking_feature_vervangt_het_pending_blok_zonder_dubbele_regels(repo):
    repo.feature("one", "dev", "feat: a", "## Changelog\n- feat: eerste")
    stamp_dev(repo)
    repo.feature("two", "dev", "feat!: b", "## Changelog\n- feat!: breuk")
    res, _ = stamp_dev(repo)
    changelog = read(repo, "CHANGELOG.md")
    assert res.version == "v0.0.1"   # het type bepaalt de kop, niet het nummer
    assert changelog.count("## [v0.0.1]") == 1 and changelog.count("eerste") == 1 and "breuk" in changelog


def test_zonder_inhoud_wordt_er_niets_aangemaakt(repo):
    res, sha = stamp_dev(repo)
    assert not res.changed and sha is None and res.version is None
    assert not os.path.exists(os.path.join(repo.path, "CHANGELOG.md"))


def test_verouderd_tabblad_wordt_door_de_stempel_hersteld(repo):
    repo.feature("one", "dev", "feat: a", "## Changelog\n- feat: nieuw")
    stamp_dev(repo)
    good = read(repo, TAB)
    repo.write(TAB, "///$tab Changelog\n" + qb.build_qlik_block("v9.9.9", "2026-01-01", "Dave", ["oud"]) + "\n")
    res = stamp.compute(stamp.dev_profile(CFG), CFG, repo.path)
    assert TAB in res.files
    stamp.apply(res, repo.path)
    assert read(repo, TAB) == good


def test_na_de_release_is_er_niets_meer_pending(repo):
    repo.feature("one", "dev", "feat: a", "## Changelog\n- feat: a")
    stamp_dev(repo)
    release(repo, "v0.0.1")
    res = stamp.compute(stamp.dev_profile(CFG), CFG, repo.path)
    assert res.base_tag == "v0.0.1" and res.version is None and not res.changed


def test_alleen_gevolgde_bestanden_tellen_als_tabblad(repo):
    """Gemeten in de CI-rooktest: de workflow checkt de scripts uit in automation/; een nested checkout,
    een genegeerd bestand of een bouwartefact mag nooit als tabblad worden aangepast."""
    repo.write("automation/data_load_script/Changelog.qvs", "///$tab Changelog\n")     # nested checkout (niet gevolgd)
    repo.write("build/oud/Changelog.qvs", "///$tab Changelog\n")
    repo.write(".gitignore", "build/\n")
    repo.git("add", ".gitignore")
    repo.git("commit", "-q", "-m", "Gitoqlok initial commit")
    assert stamp.find_tab_files(CFG, repo.path) == [TAB]


def test_find_tab_files_kent_alle_patroonvormen_en_het_marker_bestand(repo):
    repo.write("ander/changelog_extra.qvs", "///$tab Changelog extra\n")                # via **/*changelog*.qvs
    repo.write("sectie/Overig.qvs", "///$tab Changelog\nLOAD 1;\n")                    # alleen via de tab-marker
    repo.write("sectie/Geen.qvs", "///$tab Main\n")
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "Gitoqlok initial commit")
    assert stamp.find_tab_files(CFG, repo.path) == ["ander/changelog_extra.qvs", TAB, "sectie/Overig.qvs"]
    cfg = {**CFG, "load_script": {**CFG["load_script"], "path": "data_load_script/Main.qvs"}}
    assert "data_load_script/Main.qvs" in stamp.find_tab_files(cfg, repo.path)            # expliciet pad


def test_crlf_blijft_crlf_en_de_stempel_blijft_idempotent(repo):
    """Qlik-exports (en git autocrlf op Windows) kunnen CRLF hebben: niet het hele bestand herschrijven."""
    repo.write(TAB, "///$tab Changelog\r\n")
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "Gitoqlok initial commit")
    repo.feature("one", "dev", "feat: a", "## Changelog\n- feat: a")
    _, first = stamp_dev(repo)
    with open(os.path.join(repo.path, TAB), "rb") as f:
        raw = f.read()
    assert first and b"\r\n" in raw and raw.replace(b"\r\n", b"").count(b"\n") == 0
    res, second = stamp_dev(repo)
    assert second is None and not res.changed


def test_ondiepe_clone_wordt_geweigerd(repo, tmp_path):
    repo.feature("one", "dev", "feat: a")
    import subprocess
    subprocess.run(["git", "clone", "-q", "--depth", "1", (tmp_path / "r").as_uri(), str(tmp_path / "s")], check=True)
    with pytest.raises(RuntimeError, match="Ondiepe clone"):
        stamp.compute(stamp.dev_profile(CFG), CFG, str(tmp_path / "s"))


# ── profiel hotfix ──────────────────────────────────────────────────────────

def _met_pending_dev_werk(repo):
    """Release v0.0.1 gedaan en op dev staat nieuw, gestempeld werk (pending v0.0.2)."""
    repo.feature("one", "dev", "feat: a", "## Changelog\n- feat: eerste")
    stamp_dev(repo)
    release(repo, "v0.0.1")
    repo.feature("two", "dev", "feat: b", "## Changelog\n- feat: pending dev-werk")
    stamp_dev(repo)


def _hotfix_branch(repo):
    repo.switch("main")
    repo.branch("hotfix/x", "v0.0.1")
    repo.commit("fix.json", "gitoqlok hotfix commit")
    return stamp.hotfix_profile("hotfix/x", CFG)


def test_hotfix_krijgt_eigen_versie_en_alleen_zijn_eigen_regels(repo):
    _met_pending_dev_werk(repo)
    profile = _hotfix_branch(repo)
    res = stamp.compute(profile, CFG, repo.path, pr_text=("fix: spoed", "## Changelog\n- fix: kpi hersteld"))
    assert res.version == "v0.0.2" and res.base_tag == "v0.0.1"
    stamp.apply(res, repo.path)
    changelog = read(repo, "CHANGELOG.md")
    assert "kpi hersteld" in changelog and "pending dev-werk" not in changelog
    assert changelog.index("[v0.0.2]") < changelog.index("[v0.0.1]")
    assert "v0.0.2" in read(repo, TAB)


def test_hotfix_is_idempotent(repo):
    _met_pending_dev_werk(repo)
    profile = _hotfix_branch(repo)
    pr = ("fix: spoed", "## Changelog\n- fix: kpi")
    stamp.commit_stamp(stamp.compute(profile, CFG, repo.path, pr_text=pr), repo.path)
    again = stamp.compute(profile, CFG, repo.path, pr_text=pr)
    assert not again.changed


def test_hotfix_zonder_open_pr_schrijft_niets_en_de_check_meldt_het(repo):
    _met_pending_dev_werk(repo)
    profile = _hotfix_branch(repo)
    res = stamp.compute(profile, CFG, repo.path, pr_text=None)
    assert res.status == "no-pr" and not res.changed
    assert any("open PR" in p for p in stamp.check(profile, CFG, repo.path))


def test_hotfix_met_feat_of_breaking_regel_wordt_geweigerd(repo):
    _met_pending_dev_werk(repo)
    profile = _hotfix_branch(repo)
    for body in ("## Changelog\n- feat: nieuwe functie", "## Changelog\n- fix!: breuk"):
        with pytest.raises(HotfixScopeError):
            stamp.compute(profile, CFG, repo.path, pr_text=("fix: x", body))


def test_hotfix_titel_is_de_terugval_zonder_sectie(repo):
    _met_pending_dev_werk(repo)
    profile = _hotfix_branch(repo)
    res = stamp.compute(profile, CFG, repo.path, pr_text=("fix: alleen titel (#7)", "geen sectie"))
    assert "alleen titel" in res.entry and "(#7)" not in res.entry


# ── check en I5 ─────────────────────────────────────────────────────────────

def test_check_is_leeg_na_een_stempel_en_meldt_afwijkingen(repo):
    repo.feature("one", "dev", "feat: a", "## Changelog\n- feat: a")
    assert stamp.check(stamp.dev_profile(CFG), CFG, repo.path)               # nog niet gestempeld
    stamp_dev(repo)
    assert stamp.check(stamp.dev_profile(CFG), CFG, repo.path) == []


def test_check_meldt_i5_als_de_head_main_niet_bevat(repo):
    _met_pending_dev_werk(repo)
    stamp.commit_stamp(stamp.compute(stamp.dev_profile(CFG), CFG, repo.path), repo.path)
    # een hotfix landt op main terwijl de release-PR (dev) al groen was
    repo.switch("main")
    repo.branch("hotfix/y", "v0.0.1")
    repo.commit("fix.json", "gitoqlok hotfix commit")
    repo.switch("main")
    repo.merge("hotfix/y", "fix: hotfix H")
    repo.git("tag", "-a", "v0.0.2", "-m", "v0.0.2")
    repo.switch("dev")

    problems = stamp.check(stamp.dev_profile(CFG), CFG, repo.path, main_ref="main")
    assert any("I5" in p for p in problems)

    repo.merge("main", "chore(sync): main -> dev")
    assert not any("I5" in p for p in stamp.check(stamp.dev_profile(CFG), CFG, repo.path, main_ref="main"))
