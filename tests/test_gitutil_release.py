"""Fase 1a (plan v4): bewijs de git-architectuur met ECHTE tijdelijke repo's, zonder mocks.

Dekt T12 (ondiepe clone), T13 (squash/directe push/evil merge), T14 (range-semantiek) en de
hotfix-scenario's uit B.1 voor zover het git-niveau betreft.
"""

import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from core import gitutil as g
from gitrepo import Repo


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path / "r")
    r.commit("base.txt", "B base")
    r.git("tag", "-a", "v0.0.0", "-m", "baseline")
    return r


def _release(r, tag):
    """dev -> main als merge-commit, getagged. Geeft de merge-sha."""
    r.switch("main")
    sha = r.merge("dev", f"Release {tag}")
    r.git("tag", "-a", tag, "-m", tag)
    return sha


# ── T14: range-semantiek ────────────────────────────────────────────────────

def test_range_scenario2_sync_merge_geeft_geen_vrijgegeven_regels(repo):
    repo.branch("dev")
    repo.feature("one", "dev", "feat: D1")
    repo.feature("two", "dev", "feat: D2")
    repo.commit("stamp.txt", "chore(release): stamp C")
    _release(repo, "v0.1.0")

    repo.switch("dev")
    repo.commit("n.txt", "N nieuw werk")            # nieuw werk tijdens de release
    repo.merge("main", "chore(sync): X")            # sync-merge X(N, M)

    rng = g.first_parent_range("dev", g.latest_merged_tag("dev", repo.path), repo.path)
    assert repo.subjects(rng) == ["chore(sync): X", "N nieuw werk"]


def test_range_neemt_featurebranch_commits_niet_mee_alleen_de_merge(repo):
    repo.branch("dev")
    repo.feature("one", "dev", "feat: D1")
    rng = g.first_parent_range("dev", "v0.0.0", repo.path)
    assert repo.subjects(rng) == ["feat: D1"]       # "gitoqlok commit one" zit achter de 2e ouder


def test_merge_body_draagt_de_changelogregels(repo):
    repo.branch("dev")
    repo.feature("one", "dev", "feat: omzet per regio", body="## Changelog\n- feat: a\n- fix: b")
    (c,) = g.first_parent_range("dev", "v0.0.0", repo.path)
    assert c.subject == "feat: omzet per regio"
    assert "## Changelog" in c.body and "- fix: b" in c.body


def test_range_zonder_basis_tag_geeft_alles(repo):
    repo.branch("dev")
    repo.commit("x.txt", "feat: x")
    assert repo.subjects(g.first_parent_range("dev", None, repo.path)) == ["feat: x", "B base"]


# ── Hotfix-scenario's (B.1 scenario 3) ──────────────────────────────────────

def _hotfix_situatie(repo):
    """main op v1.3.0, dev met pending werk (stempel C2), hotfix volledig gereleased als v1.3.1."""
    repo.branch("dev")
    repo.feature("one", "dev", "feat: D1")
    _release(repo, "v1.3.0")
    repo.switch("dev")
    repo.git("merge", "-q", "--ff-only", "main")                        # dev == main na de release

    repo.feature("two", "dev", "feat: D2")                              # pending werk op dev
    repo.commit("stamp.txt", "chore(release): pending C2")

    repo.switch("main")
    repo.branch("hotfix/x", "v1.3.0")                                   # vanaf de laatste release
    repo.commit("fix.txt", "fix: F hotfix")
    repo.commit("hstamp.txt", "chore(release): v1.3.1 C'")
    repo.switch("main")
    repo.merge("hotfix/x", "fix: hotfix H", "## Changelog\n- fix: F")
    repo.git("tag", "-a", "v1.3.1", "-m", "v1.3.1")


def test_hotfix_basis_tag_is_niet_de_globaal_hoogste(repo):
    repo.branch("dev")
    repo.feature("one", "dev", "feat: D1")
    _release(repo, "v1.3.0")
    repo.switch("main")
    repo.branch("hotfix/x", "v1.3.0")
    repo.commit("fix.txt", "fix: F")

    repo.switch("dev")
    repo.git("merge", "-q", "--ff-only", "main")
    repo.feature("two", "dev", "feat: D2")
    _release(repo, "v1.4.0")                                            # main loopt door

    globaal = repo.git("tag", "--list", "v*", "--sort=-version:refname").splitlines()[0]
    assert globaal == "v1.4.0"
    assert g.latest_merged_tag("hotfix/x", repo.path) == "v1.3.0"       # de oude (verkeerde) aanpak
    assert g.latest_merged_tag("main", repo.path) == "v1.4.0"


def test_dev_na_hotfix_sync_behoudt_pending_werk_en_mist_hotfix_regels(repo):
    _hotfix_situatie(repo)
    repo.switch("dev")
    assert g.latest_merged_tag("dev", repo.path) == "v1.3.0"            # vóór de sync
    repo.merge("main", "chore(sync): X")                                # sync: hotfix in dev

    assert g.latest_merged_tag("dev", repo.path) == "v1.3.1"            # basis schuift op
    assert g.is_ancestor("main", "dev", repo.path)                      # I1
    rng = g.first_parent_range("dev", "v1.3.1", repo.path)
    assert repo.subjects(rng) == [
        "chore(sync): X", "chore(release): pending C2", "feat: D2",
    ]                                                                   # D1 was al vrijgegeven; F zit niet in dev-range


# ── T13: release-guard (I2/I5) ──────────────────────────────────────────────

def test_guard_accepteert_normale_release(repo):
    repo.branch("dev")
    repo.feature("one", "dev", "feat: D1")
    m = _release(repo, "v0.1.0")
    assert g.release_merge_problem(m, repo.path) is None


def test_guard_weigert_squash_release(repo):
    repo.branch("dev")
    repo.feature("one", "dev", "feat: D1")
    repo.switch("main")
    repo.git("merge", "--squash", "dev")
    repo.git("commit", "-q", "-m", "squash S")
    assert "ouder" in g.release_merge_problem("HEAD", repo.path)


def test_guard_weigert_evil_merge_met_andere_boom(repo):
    repo.branch("dev")
    repo.feature("one", "dev", "feat: D1")
    repo.switch("main")
    repo.git("merge", "--no-ff", "--no-commit", "dev")
    with open(os.path.join(repo.path, "extra.txt"), "w") as f:
        f.write("niet goedgekeurd\n")
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "Release met extra wijziging")
    assert "boom" in g.release_merge_problem("HEAD", repo.path)


def test_guard_weigert_verouderde_release_pr_na_hotfix(repo):
    """B.1 scenario 6 / T19 op git-niveau: goedgekeurde PR-head bevat de hotfix op main niet."""
    repo.branch("dev")
    repo.feature("one", "dev", "feat: D1")
    _release(repo, "v1.3.0")
    repo.switch("dev")
    repo.git("merge", "-q", "--ff-only", "main")
    repo.feature("two", "dev", "feat: D2")
    repo.commit("stamp.txt", "chore(release): pending C2")             # PR-head, "groen en goedgekeurd"

    repo.switch("main")
    repo.branch("hotfix/x", "v1.3.0")
    repo.commit("fix.txt", "fix: F")
    repo.switch("main")
    repo.merge("hotfix/x", "fix: hotfix H")                             # hotfix gaat eerst naar main
    repo.git("tag", "-a", "v1.3.1", "-m", "v1.3.1")

    m2 = repo.merge("dev", "Release v1.4.0 (verouderd)")                # oude PR wordt toch gemerged
    assert "I5" in g.release_merge_problem(m2, repo.path)


# ── T12: volledige historie ─────────────────────────────────────────────────

def test_ondiepe_clone_wordt_geweigerd(repo, tmp_path):
    repo.commit("second.txt", "tweede commit")
    url = (tmp_path / "r").as_uri()
    shallow, full = tmp_path / "shallow", tmp_path / "full"
    subprocess.run(["git", "clone", "-q", "--depth", "1", url, str(shallow)], check=True)
    subprocess.run(["git", "clone", "-q", url, str(full)], check=True)

    with pytest.raises(RuntimeError, match="Ondiepe clone"):
        g.require_full_history(str(shallow))
    g.require_full_history(str(full))                                   # mag niet falen
