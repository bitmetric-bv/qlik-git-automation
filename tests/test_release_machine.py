"""Plan v4 (B.1/B.2): release-state-machine en sync main -> dev met een ECHTE bare-origin.

Dekt T7 (herstart na een gedeeltelijk mislukte release), T20 (crash tussen sync en restempel), T3/T4
(hotfix met pending dev-werk, herstel van dev), T13 (squash-release) en de push-race bij de sync.
"""

import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from core import release as rel
from core import stamp

from world import CFG, MAIN_QVS, TAB, LocalPlatform, World  # noqa: E402


@pytest.fixture
def world(tmp_path):
    return World(tmp_path / "w")


def _scenario_nieuw_werk_tijdens_release(w):
    """Release-PR groen en gemerged (M); daarna landt er nog een feature op dev (scenario 2)."""
    w.pr_ready("one")
    m = w.merge_release("v0.0.1")
    w.dev.feature("two", "dev", "feat: two", "## Changelog\n- feat: nieuw werk tijdens de release")
    w.dev.git("push", "-q", "origin", "dev")
    return m


# ── de happy path ───────────────────────────────────────────────────────────

def test_release_happy_path(world):
    w = world
    w.pr_ready()
    m = w.merge_release("v0.0.1")
    steps, platform = w.run_ci(m)
    assert steps == list(rel.STEPS)
    assert w.tag_target("v0.0.1") == m and sorted(platform.releases) == ["v0.0.1"]
    assert "Gitoqlok-commit" in platform.releases["v0.0.1"]
    assert w.is_ancestor("main", "dev")                                    # I1
    assert w.show("dev", "CHANGELOG.md").count("## [v0.0.1]") == 1


# ── T7 / T20: foutinjectie na elke stap en een herstart ─────────────────────

@pytest.mark.parametrize("fail_after", ["guard", "tag", "release", "sync", "stamp"])
def test_herstart_na_een_crash_geeft_hetzelfde_resultaat_als_een_ononderbroken_run(tmp_path, fail_after):
    clean = World(tmp_path / "clean")
    m = _scenario_nieuw_werk_tijdens_release(clean)
    _, p_clean = clean.run_ci(m)
    expected = clean.snapshot(p_clean)

    crashed = World(tmp_path / "crashed")
    m2 = _scenario_nieuw_werk_tijdens_release(crashed)
    shared = {}
    with pytest.raises(rel.InjectedFailure):
        crashed.run_ci(m2, platform=LocalPlatform("", shared), fail_after=fail_after)
    steps, p_restart = crashed.run_ci(m2, platform=LocalPlatform("", shared))
    assert steps == list(rel.STEPS)
    assert crashed.snapshot(p_restart) == expected

    dev = crashed.show("dev", "CHANGELOG.md")
    assert dev.count("## [v0.0.2]") == 1 and "[v0.0.3]" not in dev   # geen nieuwe versie
    assert dev.count("nieuw werk tijdens de release") == 1                                      # geen dubbele regels


def test_crash_tussen_sync_en_restempel_wordt_door_de_herstart_gerepareerd(world):
    """T20: na een geslaagde sync mist dev nog zijn nieuwe pending-blok; de herstart slaat de sync over."""
    w = world
    m = _scenario_nieuw_werk_tijdens_release(w)
    shared = {}
    with pytest.raises(rel.InjectedFailure):
        w.run_ci(m, platform=LocalPlatform("", shared), fail_after="sync")
    assert w.is_ancestor("main", "dev")                                     # I1 is al waar
    assert "## [v0.0.2]" not in w.show("dev", "CHANGELOG.md")               # maar er is nog geen restempel
    w.run_ci(m, platform=LocalPlatform("", shared))
    assert "## [v0.0.2]" in w.show("dev", "CHANGELOG.md")


# ── guard en tag ────────────────────────────────────────────────────────────

def test_bestaande_tag_op_een_andere_commit_wordt_nooit_overschreven(world):
    w = world
    w.pr_ready()
    m = w.merge_release("v0.0.1")
    d = w.dev
    d.switch("main")
    d.branch("claim", "v0.0.0")
    claim = d.commit("claim.txt", "versienummer geclaimd")
    d.git("tag", "-a", "v0.0.1", claim, "-m", "geclaimd")
    d.git("push", "-q", "origin", "refs/tags/v0.0.1")
    d.switch("dev")

    platform = LocalPlatform("")
    with pytest.raises(rel.ReleaseError) as err:
        w.run_ci(m, platform=platform)
    assert err.value.step == "tag"
    assert w.tag_target("v0.0.1") == claim and platform.releases == {}


def test_squash_release_wordt_door_de_guard_geweigerd(world):
    w = world
    w.pr_ready()
    d = w.dev
    d.switch("main")
    d.git("merge", "--squash", "dev")
    d.git("commit", "-q", "-m", "squash S")
    d.git("push", "-q", "origin", "main")
    squash = d.git("rev-parse", "HEAD")
    with pytest.raises(rel.ReleaseError) as err:
        w.run_ci(squash)
    assert err.value.step == "guard" and w.tags() == ["v0.0.0"]


@pytest.mark.parametrize("subject", [
    "chore(qlik-process): workflows toegevoegd",
    "chore(sync): main -> dev",
    "Gitoqlok: auto-restore app properties after merge",
])
def test_proces_commit_direct_op_main_geeft_geen_release_en_geen_fout(world, subject):
    """De onboarding-commit (de callers zelf) start de release-workflow; dat moet stil blijven."""
    w = world
    w.dev.switch("main")
    sha = w.dev.commit("proces.txt", subject)
    w.dev.git("push", "-q", "origin", "main")
    steps, platform = w.run_ci(sha)
    assert steps == [] and w.tags() == ["v0.0.0"] and platform.releases == {}


def test_directe_commit_met_inhoud_op_main_faalt_wel_op_de_guard(world):
    w = world
    w.dev.switch("main")
    sha = w.dev.commit("direct.txt", "feat: direct op main zonder PR")
    w.dev.git("push", "-q", "origin", "main")
    with pytest.raises(rel.ReleaseError) as err:
        w.run_ci(sha)
    assert err.value.step == "guard" and w.tags() == ["v0.0.0"]


def test_verouderde_changelog_in_de_release_merge_wordt_geweigerd(world):
    """I3: een tabblad dat niet gelijk is aan de render van CHANGELOG.md blokkeert de tag."""
    w = world
    w.pr_ready()
    d = w.dev
    d.switch("dev")
    d.write(TAB, "///$tab Changelog\n/*---- Log & Version ----*/\n")      # tabblad teruggedraaid door een oude app
    d.git("add", "-A")
    d.git("commit", "-q", "-m", "chore: tabblad terug")
    d.git("push", "-q", "origin", "dev")
    m = w.merge_release("v0.0.1")
    with pytest.raises(rel.ReleaseError) as err:
        w.run_ci(m)
    assert err.value.step == "guard" and "I3" in str(err.value) and w.tags() == ["v0.0.0"]


# ── T3 / T4: hotfix terwijl er pending werk op dev staat ────────────────────

def _release_v010_en_pending_dev_werk(w):
    w.pr_ready()
    m1 = w.merge_release("v0.0.1")
    w.run_ci(m1)
    w.refresh()
    return m1


def _hotfix_naar_main(w, main_qvs=None):
    d = w.dev
    d.switch("main")
    d.branch("hotfix/x", "v0.0.1")
    if main_qvs:
        d.write(MAIN_QVS, main_qvs)
        d.git("add", "-A")
        d.git("commit", "-q", "-m", "gitoqlok hotfix commit")
    else:
        d.commit("fix.json", "gitoqlok hotfix commit")
    prof = stamp.hotfix_profile("hotfix/x", CFG)
    res = stamp.compute(prof, CFG, d.path, pr_text=("fix: spoed", "## Changelog\n- fix: kpi hersteld"))
    stamp.commit_stamp(res, d.path)
    d.git("push", "-q", "origin", "hotfix/x")
    d.switch("main")
    h = d.merge("hotfix/x", "fix: spoed", "## Changelog\n- fix: kpi hersteld")
    d.git("push", "-q", "origin", "main")
    d.switch("dev")
    return h


def test_hotfix_release_herstelt_dev_zonder_pending_werk_te_verliezen(world):
    w = world
    _release_v010_en_pending_dev_werk(w)
    d = w.dev
    d.switch("dev")
    d.feature("two", "dev", "feat: two", "## Changelog\n- feat: pending dev-werk")
    stamp.commit_stamp(stamp.compute(stamp.dev_profile(CFG), CFG, d.path), d.path)   # pending v0.0.2
    d.git("push", "-q", "origin", "dev")
    h = _hotfix_naar_main(w)

    steps, platform = w.run_ci(h)
    assert steps == list(rel.STEPS)
    assert w.tag_target("v0.0.2") == h
    dev = w.show("dev", "CHANGELOG.md")
    assert dev.index("[v0.0.3]") < dev.index("[v0.0.2]") < dev.index("[v0.0.1]")
    assert dev.count("pending dev-werk") == 1 and dev.count("kpi hersteld") == 1
    assert "pending dev-werk" not in w.show("main", "CHANGELOG.md")                  # hotfix nam dev-werk niet mee
    assert w.is_ancestor("main", "dev")
    assert "v0.0.3" in w.show("dev", TAB) and "v0.0.2" in w.show("dev", TAB)


def test_conflict_buiten_gegenereerde_bestanden_geeft_een_sync_fout_en_herstart_daarna(world):
    w = world
    _release_v010_en_pending_dev_werk(w)
    d = w.dev
    d.switch("dev")
    d.branch("feature/two")
    d.write(MAIN_QVS, "///$tab Main\nLOAD 2 AS a AUTOGENERATE 1;\n")
    d.git("add", "-A")
    d.git("commit", "-q", "-m", "gitoqlok two")
    d.switch("dev")
    d.merge("feature/two", "feat: two", "## Changelog\n- feat: pending")
    stamp.commit_stamp(stamp.compute(stamp.dev_profile(CFG), CFG, d.path), d.path)
    d.git("push", "-q", "origin", "dev")
    h = _hotfix_naar_main(w, main_qvs="///$tab Main\nLOAD 3 AS a AUTOGENERATE 1;\n")

    dev_before = w.rev("dev")
    shared = {}
    conflict_platform = LocalPlatform("", shared)
    with pytest.raises(rel.ReleaseError) as err:
        w.run_ci(h, platform=conflict_platform)
    assert err.value.step == "sync" and MAIN_QVS in str(err.value)
    assert w.tag_target("v0.0.2") == h and sorted(shared) == ["v0.0.2"]               # release wel af
    assert w.rev("dev") == dev_before                                                  # merge is afgebroken, niets half gepusht
    assert "Sync-PR/MR 1" in str(err.value)

    # er staat een sync-PR/MR klaar: branch op de tip van main, PR naar dev met de conflicterende bestanden
    sync_prs = [p for p in conflict_platform.prs if p.head == "sync/v0.0.2"]
    assert len(sync_prs) == 1 and sync_prs[0].base == "dev"
    assert MAIN_QVS in sync_prs[0].body
    assert w.rev("sync/v0.0.2") == w.rev("main")

    # een mens lost het conflict op (Main.qvs) en pusht dev; daarna kan dezelfde release herstarten
    d.switch("dev")
    d.git("fetch", "-q", "origin")
    with pytest.raises(subprocess.CalledProcessError):
        d.git("merge", "--no-ff", "origin/main", "-m", "handmatige sync")
    d.write(MAIN_QVS, "///$tab Main\nLOAD 5 AS a AUTOGENERATE 1;\n")
    for generated in ("CHANGELOG.md", TAB):
        d.git("checkout", "--theirs", "--", generated)
    d.git("add", "-A")
    d.git("commit", "-q", "-m", "chore(sync): handmatig opgelost")
    d.git("push", "-q", "origin", "dev")

    steps, platform = w.run_ci(h, platform=LocalPlatform("", shared))
    assert steps == list(rel.STEPS) and sorted(platform.releases) == ["v0.0.2"]       # geen tweede release
    dev = w.show("dev", "CHANGELOG.md")
    assert dev.index("[v0.0.3]") < dev.index("[v0.0.2]") and dev.count("pending") == 1


def test_een_herstart_laat_een_bestaande_sync_branch_met_commits_van_een_mens_ongemoeid(world):
    w = world
    _release_v010_en_pending_dev_werk(w)
    d = w.dev
    d.switch("dev")
    d.branch("feature/two")
    d.write(MAIN_QVS, "///$tab Main\nLOAD 2 AS a AUTOGENERATE 1;\n")
    d.git("add", "-A")
    d.git("commit", "-q", "-m", "gitoqlok two")
    d.switch("dev")
    d.merge("feature/two", "feat: two", "## Changelog\n- feat: pending")
    stamp.commit_stamp(stamp.compute(stamp.dev_profile(CFG), CFG, d.path), d.path)
    d.git("push", "-q", "origin", "dev")
    h = _hotfix_naar_main(w, main_qvs="///$tab Main\nLOAD 3 AS a AUTOGENERATE 1;\n")

    shared, prs = {}, []
    with pytest.raises(rel.ReleaseError):
        w.run_ci(h, platform=LocalPlatform("", shared, prs))
    assert len(prs) == 1

    # een mens zet een commit op de sync-branch; een herstart mag die niet terugdraaien en maakt geen tweede PR
    d.git("fetch", "-q", "origin")
    d.git("switch", "-q", "-C", "sync/v0.0.2", "origin/sync/v0.0.2")
    d.write("notitie.txt", "mens\n")
    d.git("add", "-A")
    d.git("commit", "-q", "-m", "handmatige oplossing")
    d.git("push", "-q", "origin", "sync/v0.0.2")
    human_head = w.rev("sync/v0.0.2")
    d.switch("dev")

    with pytest.raises(rel.ReleaseError):
        w.run_ci(h, platform=LocalPlatform("", shared, prs))
    assert w.rev("sync/v0.0.2") == human_head
    assert len(prs) == 1


# ── push-race bij de sync ───────────────────────────────────────────────────

def test_sync_probeert_opnieuw_als_dev_tijdens_de_push_verder_is_gekomen(world):
    w = world
    m = _scenario_nieuw_werk_tijdens_release(w)
    ci = w.ci()
    d = w.dev

    class Racy(LocalPlatform):
        raced = False

        def push(self, refspec):
            if refspec == "HEAD:dev" and not self.raced:
                self.raced = True
                d.switch("dev")
                d.commit("race.txt", "chore: race-commit van een ander")
                d.git("push", "-q", "origin", "dev")                               # dev loopt vooruit
            return super().push(refspec)

    platform = Racy(ci)
    outcome = rel.sync_main_into_dev(CFG, ci, platform)
    assert outcome.status == "merged" and platform.pushes.count("HEAD:dev") == 2
    assert w.is_ancestor("main", "dev") and w.is_ancestor(d.git("rev-parse", "HEAD"), "dev")


def test_sync_doet_niets_als_main_al_in_dev_zit(world):
    w = world
    w.pr_ready()
    ci = w.ci()
    platform = LocalPlatform(ci)
    assert rel.sync_main_into_dev(CFG, ci, platform).status == "already" and platform.pushes == []


def test_stempelen_zonder_sync_is_verboden(world):
    w = world
    w.pr_ready()
    w.merge_release("v0.0.1")                                                      # main loopt voor op dev
    d = w.dev
    d.switch("dev")
    d.feature("two", "dev", "feat: two", "## Changelog\n- feat: x")
    d.git("push", "-q", "origin", "dev")
    ci = w.ci()
    with pytest.raises(rel.ReleaseError, match="bevat origin/main niet"):
        rel.stamp_dev(CFG, ci, LocalPlatform(ci))
