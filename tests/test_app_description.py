"""Versie en branch in de app-omschrijving (``objects/properties.json``), met echte git-repo's."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from core import app_description as ad
from core import flow, stamp
from core import release as rel
from core.config import DEFAULTS as CFG
from core.platform import PullRequest
from gitrepo import Repo
from world import LocalPlatform, World

PROPS = ('{\n  "qTitle": "Demo",\n  "stream": {\n    "description": "genest"\n  },\n'
         '  "description": "v0.0.0",\n  "dynamicColor": ""\n}')


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path / "r")
    r.write("data_load_script/Changelog.qvs", "///$tab Changelog\n")
    r.write(ad.PATH, PROPS)
    r.git("add", "-A")
    r.git("commit", "-q", "-m", "Gitoqlok initial commit")
    r.git("tag", "-a", "v0.0.0", "-m", "baseline")
    r.branch("dev")
    return r


def gitoqlok_commit(r, name):
    """Een Gitoqlok-commit met app-objecten op een branch: ``properties.json`` verdwijnt."""
    os.remove(os.path.join(r.path, ad.PATH))
    return r.commit(f"objects/sheets/{name}.json", f"gitoqlok commit {name}")


# ── tekst ───────────────────────────────────────────────────────────────────

def test_alleen_de_waarde_op_het_hoogste_niveau_verandert():
    assert ad.set_description(PROPS, "v0.0.1") == PROPS.replace('"v0.0.0"', '"v0.0.1"')


def test_compacte_json_en_crlf_houden_hun_opmaak():
    assert ad.set_description('{"a":[],"description":"x"}', "v1.0.0") == '{"a":[],"description":"v1.0.0"}'
    crlf = PROPS.replace("\n", "\r\n")
    assert ad.set_description(crlf, "v0.0.1") == crlf.replace('"v0.0.0"', '"v0.0.1"')


def test_een_bijzondere_branchnaam_geeft_geldige_en_leesbare_json():
    value = 'v0.0.1 | feature/café-"x"'
    out = ad.set_description(PROPS, value)
    assert json.loads(out)["description"] == value and "café" in out


def test_een_ontbrekend_veld_wordt_toegevoegd():
    assert json.loads(ad.set_description('{"qTitle": "Demo"}', "v0.0.1")) == {"qTitle": "Demo", "description": "v0.0.1"}


@pytest.mark.parametrize("text", ["<<<<<<< HEAD", "[]"])
def test_ongeldige_json_geeft_een_duidelijke_fout(text):
    with pytest.raises(RuntimeError, match="objects/properties.json"):
        ad.set_description(text, "v0.0.1")


def test_only_description_differs():
    assert ad.only_description_differs(PROPS, ad.set_description(PROPS, "v9.9.9"))
    assert not ad.only_description_differs(PROPS, PROPS.replace("Demo", "Anders"))
    assert not ad.only_description_differs(PROPS, "")


# ── een verwijderd bestand terugvinden ──────────────────────────────────────

def test_last_known_vindt_het_bestand_terug_na_een_merge_die_het_verwijderde(repo):
    repo.branch("feature/x")
    gitoqlok_commit(repo, "x")
    repo.switch("dev")
    repo.commit("other.json", "feat: other")
    repo.merge("feature/x", "feat: x")
    assert not os.path.exists(os.path.join(repo.path, ad.PATH))
    assert ad.last_known(repo.path) == PROPS


def test_last_known_is_none_als_het_nooit_bestond(tmp_path):
    r = Repo(tmp_path / "leeg")
    r.commit("a.txt", "a")
    assert ad.last_known(r.path) is None


# ── stempel van dev en hotfix ───────────────────────────────────────────────

def read(r):
    with open(os.path.join(r.path, ad.PATH), encoding="utf-8", newline="") as f:
        return f.read().replace("\r\n", "\n")


def stamp_dev(r):
    res = stamp.compute(stamp.dev_profile(CFG), CFG, r.path)
    return res, stamp.commit_stamp(res, r.path)


def test_dev_krijgt_de_pending_versie(repo):
    repo.feature("one", "dev", "feat: one", "## Changelog\n- feat: one")
    _, sha = stamp_dev(repo)
    assert sha and read(repo) == ad.set_description(PROPS, "v0.0.1")
    assert stamp_dev(repo)[1] is None


def test_dev_zonder_pending_werk_krijgt_de_laatste_release(repo):
    repo.write(ad.PATH, ad.set_description(PROPS, "v0.0.0 | feature/x"))
    repo.git("commit", "-q", "-a", "-m", "chore(qlik-process): test")
    stamp_dev(repo)
    assert read(repo) == PROPS
    assert repo.git("log", "-1", "--format=%s") == "chore(release): app-omschrijving bijgewerkt"


def test_dev_zet_een_door_een_feature_verwijderd_bestand_terug(repo):
    repo.branch("feature/x")
    gitoqlok_commit(repo, "x")
    repo.switch("dev")
    repo.merge("feature/x", "feat: x", "## Changelog\n- feat: x")
    stamp_dev(repo)
    assert read(repo) == ad.set_description(PROPS, "v0.0.1")


def test_hotfix_zet_het_verwijderde_bestand_terug_met_de_eigen_versie(repo):
    repo.branch("hotfix/x", "main")
    gitoqlok_commit(repo, "x")
    res = stamp.compute(stamp.hotfix_profile("hotfix/x", CFG), CFG, repo.path, pr_text=("fix: x", "## Changelog\n- fix: x"))
    stamp.commit_stamp(res, repo.path)
    assert read(repo) == ad.set_description(PROPS, "v0.0.1")


def test_zonder_properties_bestand_verandert_er_niets(tmp_path):
    r = Repo(tmp_path / "zonder")
    r.commit("a.txt", "Gitoqlok initial commit")
    r.branch("dev")
    r.feature("one", "dev", "feat: one", "## Changelog\n- feat: one")
    assert ad.PATH not in stamp_dev(r)[0].files


def test_check_meldt_een_verkeerde_omschrijving(repo):
    repo.feature("one", "dev", "feat: one", "## Changelog\n- feat: one")
    assert any(ad.PATH in x for x in stamp.check(stamp.dev_profile(CFG), CFG, repo.path))


# ── sync main -> dev ────────────────────────────────────────────────────────

EMOJI_TAB = "data_load_script/📖 Changelog.qvs"


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path / "w")
    both(w, ad.PATH, PROPS)
    return w


def push(w, branch, path, text):
    d = w.dev
    d.switch(branch)
    d.write(path, text)
    d.git("add", "-A")
    d.git("commit", "-q", "-m", "chore(qlik-process): test")
    d.git("push", "-q", "origin", branch)


def both(w, path, text):
    push(w, "main", path, text)
    w.dev.switch("dev")
    w.dev.git("merge", "-q", "--ff-only", "main")
    w.dev.git("push", "-q", "origin", "dev")


def sync(w):
    ci = w.ci()
    return rel.sync_main_into_dev(CFG, ci, LocalPlatform(ci))


def test_sync_lost_een_conflict_op_dat_alleen_de_omschrijving_raakt(world):
    push(world, "main", ad.PATH, ad.set_description(PROPS, "v0.0.2"))
    push(world, "dev", ad.PATH, ad.set_description(PROPS, "v0.0.3"))
    assert sync(world).status == "merged"
    assert world.show("dev", ad.PATH) == ad.set_description(PROPS, "v0.0.2")


def test_sync_laat_andere_verschillen_in_properties_aan_een_mens(world):
    push(world, "main", ad.PATH, PROPS.replace("Demo", "Main"))
    push(world, "dev", ad.PATH, PROPS.replace("Demo", "Dev"))
    before = world.rev("dev")
    out = sync(world)
    assert (out.status, out.conflicts) == ("conflict", [ad.PATH]) and world.rev("dev") == before


def test_sync_herkent_een_tabblad_met_emoji_en_spatie(world):
    both(world, EMOJI_TAB, "///$tab 📖 Changelog\nbasis\n")
    push(world, "main", EMOJI_TAB, "///$tab 📖 Changelog\nmain\n")
    push(world, "dev", EMOJI_TAB, "///$tab 📖 Changelog\ndev\n")
    assert sync(world).status == "merged"


# ── feature-branches ────────────────────────────────────────────────────────

def start_feature(w, name="omzet"):
    d = w.dev
    d.switch("dev")
    d.branch(f"feature/{name}")
    d.git("push", "-q", "origin", f"feature/{name}")


def stamp_feature(w, platform=None, branch="feature/omzet"):
    platform = platform or LocalPlatform("")
    ci = platform.cwd = w.ci()
    return flow.stamp_feature(CFG, platform, ci, branch), platform


def test_feature_krijgt_versie_en_branchnaam(world):
    start_feature(world)
    sha, p = stamp_feature(world)
    assert sha == world.rev("feature/omzet")
    assert world.show("feature/omzet", ad.PATH) == ad.set_description(PROPS, "v0.0.0 | feature/omzet")
    assert stamp_feature(world, p)[0] is None
    assert p.checks == [] and p.prs == []


def test_feature_zet_het_verwijderde_bestand_terug_vanaf_dev(world):
    start_feature(world)
    gitoqlok_commit(world.dev, "omzet")
    world.dev.git("push", "-q", "origin", "feature/omzet")
    on_dev = PROPS.replace("Demo", "Nieuwe naam")
    push(world, "dev", ad.PATH, on_dev)
    stamp_feature(world)
    assert world.show("feature/omzet", ad.PATH) == ad.set_description(on_dev, "v0.0.0 | feature/omzet")


def test_feature_volgt_de_nieuwste_release_in_de_branch(world):
    start_feature(world)
    d = world.dev
    d.git("tag", "-a", "v0.0.1", "-m", "v0.0.1", "main")
    d.git("push", "-q", "origin", "--tags")
    stamp_feature(world)
    assert world.show("feature/omzet", ad.PATH) == ad.set_description(PROPS, "v0.0.1 | feature/omzet")


def test_feature_met_open_pr_blijft_ongemoeid(world):
    start_feature(world)
    before = world.rev("feature/omzet")
    sha, p = stamp_feature(world, LocalPlatform("", prs=[PullRequest("1", "feature/omzet", "dev", "x", "")]))
    assert sha is None and p.pushes == [] and world.rev("feature/omzet") == before


def test_feature_probeert_opnieuw_na_een_push_race(world):
    start_feature(world)

    class Racy(LocalPlatform):
        def push(self, refspec):
            if not self.pushes:
                world.dev.commit("race.json", "gitoqlok race")
                world.dev.git("push", "-q", "origin", "feature/omzet")
            return super().push(refspec)

    sha, p = stamp_feature(world, Racy(""))
    assert sha == world.rev("feature/omzet") and len(p.pushes) == 2
    assert "gitoqlok race" in world.show("feature/omzet", "race.json")


def test_een_verwijderde_feature_branch_is_geen_fout(world):
    sha, p = stamp_feature(world, branch="feature/weg")
    assert sha is None and p.pushes == []


def test_na_de_merge_staat_er_geen_branchnaam_op_dev(world):
    start_feature(world)
    stamp_feature(world)
    d = world.dev
    d.switch("feature/omzet")
    d.git("pull", "-q", "origin", "feature/omzet")
    d.switch("dev")
    d.merge("feature/omzet", "feat: omzet", "## Changelog\n- feat: omzet")
    d.git("push", "-q", "origin", "dev")
    ci = world.ci()
    assert flow.stamp_branch(CFG, LocalPlatform(ci), ci, stamp.dev_profile(CFG)).ok
    assert world.show("dev", ad.PATH) == ad.set_description(PROPS, "v0.0.1")


def test_cli_weigert_een_branch_buiten_feature(monkeypatch):
    import qlik_stamp
    monkeypatch.setattr(qlik_stamp, "detect_platform", lambda: LocalPlatform(""))
    assert qlik_stamp.main(["--profile", "feature", "--branch", "dev"]) == 2
    with pytest.raises(SystemExit):
        qlik_stamp.main(["--profile", "feature", "--branch", "feature/x", "--check"])


# ── samenhang met de release ────────────────────────────────────────────────

def test_kapotte_properties_geven_een_rode_check_met_uitleg_en_wel_een_changelog(world):
    """Bijvoorbeeld een slecht opgelost conflict: de stempel mag niet crashen vóór de check."""
    push(world, "dev", ad.PATH, "<<<<<<< HEAD\n" + PROPS)
    world.feature_only("one")
    ci = world.ci()
    p = LocalPlatform(ci)
    report = flow.stamp_branch(CFG, p, ci, stamp.dev_profile(CFG))
    assert not report.ok and any(ad.PATH in x for x in report.problems)
    assert p.checks[-1][:2] == (world.rev("dev"), False)
    assert "## [v0.0.1]" in world.show("dev", "CHANGELOG.md")
    assert world.show("dev", ad.PATH).startswith("<<<<<<< HEAD")


def test_kapotte_properties_op_een_feature_branch_geven_een_fout(world):
    start_feature(world)
    push(world, "feature/omzet", ad.PATH, "kapot")
    with pytest.raises(RuntimeError, match=ad.PATH):
        stamp_feature(world)


def test_een_release_zet_de_versie_op_main_en_dev(world):
    world.pr_ready("one")
    world.run_ci(world.merge_release("v0.0.1"))
    assert world.show("main", ad.PATH) == world.show("dev", ad.PATH) == ad.set_description(PROPS, "v0.0.1")
