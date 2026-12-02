"""Plan v4 (B.1/B.2/B.4): stempelstap, hold en QA-registratie met echte git en een nep-platform."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from core import flow, qa, stamp
from core import release as rel
from core.platform import PullRequest

from world import CFG, LocalPlatform, World  # noqa: E402


@pytest.fixture
def world(tmp_path):
    return World(tmp_path / "w")


def stamp_dev(w, platform):
    ci = w.ci()
    platform.cwd = ci
    return flow.stamp_branch(CFG, platform, ci, stamp.dev_profile(CFG)), ci


def hotfix_on_main(w, name="y", base="v0.0.0"):
    """Een hotfix landt op main (H) zonder dat dev hem al bevat; geeft de merge-sha."""
    d = w.dev
    d.switch("main")
    d.git("fetch", "-q", "origin")
    d.git("reset", "-q", "--hard", "origin/main")
    d.branch(f"hotfix/{name}", base)
    d.commit(f"{name}.json", "gitoqlok hotfix commit")
    d.switch("main")
    h = d.merge(f"hotfix/{name}", "fix: hotfix H")
    d.git("push", "-q", "origin", "main")
    d.switch("dev")
    return h


# ── stempel van dev ─────────────────────────────────────────────────────────

def test_stempel_publiceert_commit_pr_en_check(world):
    w, p = world, LocalPlatform("")
    w.feature_only("one")
    report, _ = stamp_dev(w, p)
    assert report.ok and report.committed and report.version == "v0.1.0"
    assert "## [v0.1.0]" in w.show("dev", "CHANGELOG.md")
    assert [(pr.head, pr.base, pr.title) for pr in p.prs] == [("dev", "main", "Release v0.1.0")]
    sha, ok, _ = p.checks[-1]
    assert ok and sha == w.rev("dev")                                        # de check staat op de gepushte head


def test_herhaalde_stempel_is_idempotent(world):
    w, p = world, LocalPlatform("")
    w.feature_only("one")
    stamp_dev(w, p)
    head = w.rev("dev")
    report, _ = stamp_dev(w, p)
    assert report.committed is None and w.rev("dev") == head and len(p.prs) == 1
    assert p.checks[-1][:2] == (head, True)


def test_verouderde_release_pr_na_een_hotfix_krijgt_een_rode_check_en_hold(world):
    w, p = world, LocalPlatform("")
    w.feature_only("one")
    stamp_dev(w, p)
    dev_before = w.rev("dev")
    hotfix_on_main(w)                                                         # main loopt voor op dev

    report, ci = stamp_dev(w, p)
    assert not report.ok and any("I5" in x for x in report.problems)
    assert report.committed is None and w.rev("dev") == dev_before          # geen stempel op een verouderde basis
    assert p.prs[0].hold is True and p.checks[-1][1] is False

    assert rel.sync_main_into_dev(CFG, ci, p).status == "merged"              # de release-job synct
    report, _ = stamp_dev(w, p)
    assert report.ok and p.prs[0].hold is False and p.checks[-1][1] is True


def test_stempel_probeert_opnieuw_na_een_push_race(world):
    w = world
    w.feature_only("one")

    class Racy(LocalPlatform):
        raced = False

        def push(self, refspec):
            if refspec == "HEAD:dev" and not self.raced:
                self.raced = True
                w.dev.switch("dev")
                w.dev.commit("race.json", "feat: race van een ander")
                w.dev.git("push", "-q", "origin", "dev")
            return super().push(refspec)

    p = Racy("")
    report, _ = stamp_dev(w, p)
    assert report.ok and p.pushes.count("HEAD:dev") == 2
    assert "race van een ander" in w.show("dev", "CHANGELOG.md")


def test_na_een_release_krijgt_de_nieuwe_dev_head_een_check_en_een_bijgewerkte_pr(world):
    """Een push met GITHUB_TOKEN start geen workflow: de release-run moet zelf de check op de restempel zetten."""
    w = world
    w.pr_ready("one")
    m = w.merge_release("v0.1.0")
    w.dev.feature("two", "dev", "feat: two", "## Changelog\n- feat: nieuw werk")
    w.dev.git("push", "-q", "origin", "dev")
    _, p = w.run_ci(m)
    sha, ok, _ = p.checks[-1]
    assert ok and sha == w.rev("dev")
    assert [(pr.head, pr.title) for pr in p.prs] == [("dev", "Release v0.2.0")] and not p.prs[0].hold


# ── hold ────────────────────────────────────────────────────────────────────

def test_hold_zet_en_haalt_vrij_op_basis_van_i5_en_negeert_andere_branches(world):
    w, p = world, LocalPlatform("")
    p.prs += [PullRequest("1", "dev", "main", "Release v1", ""), PullRequest("2", "feature/x", "main", "x", "")]
    w.dev.git("push", "-q", "origin", "dev")
    ci = p.cwd = w.ci()
    assert flow.hold(CFG, p, ci) == []                                        # dev bevat main

    hotfix_on_main(w)
    assert flow.hold(CFG, p, ci) == ["1: hold"] and p.prs[0].hold and not p.prs[1].hold
    assert flow.hold(CFG, p, ci) == []                                        # idempotent

    rel.sync_main_into_dev(CFG, ci, p)
    assert flow.hold(CFG, p, ci) == ["1: vrijgegeven"] and not p.prs[0].hold


# ── hotfix ──────────────────────────────────────────────────────────────────

def _hotfix_klaar(w):
    w.pr_ready()
    m = w.merge_release("v0.1.0")
    w.run_ci(m)
    w.refresh()
    d = w.dev
    d.switch("main")
    d.branch("hotfix/x", "v0.1.0")
    d.commit("fix.json", "gitoqlok hotfix commit")
    d.git("push", "-q", "origin", "hotfix/x")
    d.switch("dev")


def stamp_hotfix(w, p):
    ci = w.ci()
    p.cwd = ci
    return flow.stamp_branch(CFG, p, ci, stamp.hotfix_profile("hotfix/x", CFG))


def test_hotfix_zonder_pr_geeft_een_rode_check_en_schrijft_niets(world):
    w, p = world, LocalPlatform("")
    _hotfix_klaar(w)
    before = w.rev("hotfix/x")
    report = stamp_hotfix(w, p)
    assert not report.ok and any("open PR" in x for x in report.problems)
    assert w.rev("hotfix/x") == before and p.checks[-1][1] is False


def test_hotfix_stempel_volgt_de_pr_beschrijving_ook_als_die_later_wijzigt(world):
    """T18 (lokale vorm): een gewijzigde ## Changelog vervangt de oude regels, zonder dubbele regels."""
    w, p = world, LocalPlatform("")
    _hotfix_klaar(w)
    pr = PullRequest("7", "hotfix/x", "main", "fix: spoed", "## Changelog\n- fix: kpi hersteld")
    p.prs.append(pr)

    report = stamp_hotfix(w, p)
    assert report.ok and report.version == "v0.1.1"
    assert "kpi hersteld" in w.show("hotfix/x", "CHANGELOG.md")

    pr.body = "## Changelog\n- fix: kpi anders verwoord"
    report = stamp_hotfix(w, p)
    changelog = w.show("hotfix/x", "CHANGELOG.md")
    assert report.ok and report.committed
    assert "anders verwoord" in changelog and "kpi hersteld" not in changelog and changelog.count("## [v0.1.1]") == 1

    assert stamp_hotfix(w, p).committed is None                               # en weer stabiel


def test_hotfix_met_een_feat_regel_geeft_een_rode_check_zonder_commit(world):
    w, p = world, LocalPlatform("")
    _hotfix_klaar(w)
    p.prs.append(PullRequest("7", "hotfix/x", "main", "fix: x", "## Changelog\n- feat: nieuwe functie"))
    before = w.rev("hotfix/x")
    report = stamp_hotfix(w, p)
    assert not report.ok and any("hotfix" in x.lower() for x in report.problems)
    assert w.rev("hotfix/x") == before and p.checks[-1][1] is False


# ── QA-registratie ──────────────────────────────────────────────────────────

def _na_release(w, tag="v0.1.0", name="one"):
    w.pr_ready(name)
    m = w.merge_release(tag)
    _, p = w.run_ci(m)
    return m, p


def test_qa_registreert_exact_de_tagcommit_en_is_idempotent(world):
    w = world
    m, p = _na_release(w)
    ci = w.ci()
    assert "geregistreerd" in qa.register(CFG, p, ci, "v0.1.0", "success")
    assert [(d.sha, d.status) for d in p.deploys] == [(m, "success")]          # de SHA van de tag, niet main HEAD
    assert "staat al" in qa.register(CFG, p, ci, "v0.1.0", "success")
    assert len(p.deploys) == 1                                                 # geen tweede registratie


def test_qa_mislukte_publicatie_laat_de_vorige_stand_staan_en_retry_werkt(world):
    w = world
    m, p = _na_release(w)
    ci = w.ci()
    qa.register(CFG, p, ci, "v0.1.0", "failure")
    assert [d.status for d in p.deploys] == ["failure"]
    qa.register(CFG, p, ci, "v0.1.0", "success")                               # opnieuw proberen
    assert [d.status for d in p.deploys] == ["success", "failure"] and p.deploys[0].sha == m


def test_qa_oudere_release_vraagt_allow_older_en_rollback_maakt_hem_de_huidige_stand(world):
    w = world
    m1, p = _na_release(w, "v0.1.0", "one")
    w.refresh()
    w.pr_ready("two", "feat: tweede")
    m2 = w.merge_release("v0.2.0")
    w.run_ci(m2, platform=p)
    ci = w.ci()
    qa.register(CFG, p, ci, "v0.2.0", "success")

    with pytest.raises(qa.QaError, match="niet de nieuwste"):
        qa.register(CFG, p, ci, "v0.1.0", "success")
    qa.register(CFG, p, ci, "v0.1.0", "success", rollback=True, allow_older=True)
    assert [d.sha for d in p.deploys[:2]] == [m1, m2]                          # nieuwste eerst: de rollback


def test_qa_weigert_tags_die_geen_release_zijn(world):
    w = world
    _, p = _na_release(w)
    ci = w.ci()
    with pytest.raises(qa.QaError, match="geen goedgekeurde release-merge"):
        qa.register(CFG, p, ci, "v0.0.0", "success")                           # de baseline-tag
    with pytest.raises(qa.QaError, match="bestaat niet"):
        qa.register(CFG, p, ci, "v9.9.9", "success")
    with pytest.raises(qa.QaError):
        qa.register(CFG, p, ci, "v0.1.0", "misschien")


# ── read-only mergecheck (GitLab MR-pipeline) ───────────────────────────────

def _ci_op(w, branch):
    ci = w.ci()
    rel._git(ci, "checkout", "-q", branch)
    return ci


def test_mergecheck_schrijft_niets_en_volgt_de_stempel(world):
    w, p = world, LocalPlatform("")
    w.feature_only("one")
    ci = _ci_op(w, "dev")
    problems = flow.check_branch(CFG, p, ci, stamp.dev_profile(CFG))
    assert any("CHANGELOG.md" in x for x in problems)                         # nog niet gestempeld
    assert rel._git(ci, "status", "--porcelain").stdout.strip() == ""         # read-only: werkmap onaangeroerd
    assert w.rev("dev") == rel._git(ci, "rev-parse", "HEAD").stdout.strip()   # en niets gepusht

    stamp_dev(w, p)
    ci = _ci_op(w, "dev")
    assert flow.check_branch(CFG, p, ci, stamp.dev_profile(CFG)) == []


def test_mergecheck_meldt_i5_zodra_main_voorloopt(world):
    w, p = world, LocalPlatform("")
    w.feature_only("one")
    stamp_dev(w, p)
    hotfix_on_main(w)
    ci = _ci_op(w, "dev")
    assert any("I5" in x for x in flow.check_branch(CFG, p, ci, stamp.dev_profile(CFG)))


def test_mergecheck_hotfix_gebruikt_de_open_pr_tekst(world):
    w, p = world, LocalPlatform("")
    _hotfix_klaar(w)
    profile = stamp.hotfix_profile("hotfix/x", CFG)
    ci = _ci_op(w, "hotfix/x")
    assert any("open PR" in x for x in flow.check_branch(CFG, p, ci, profile))          # geen PR

    pr = PullRequest("7", "hotfix/x", "main", "fix: spoed", "## Changelog\n- fix: kpi hersteld")
    p.prs.append(pr)
    stamp_hotfix(w, p)
    ci = _ci_op(w, "hotfix/x")
    assert flow.check_branch(CFG, p, ci, profile) == []

    pr.body = "## Changelog\n- fix: iets anders"                                        # beschrijving wijzigt na de stempel
    assert any("CHANGELOG.md" in x for x in flow.check_branch(CFG, p, ci, profile))
