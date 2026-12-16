"""Plan v4 (B.7, B.8 fase 3): de platformneutrale onboarding met een nep-platform in het geheugen."""

import json
import os
import sys
from dataclasses import replace

import pytest
import yaml

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from core import onboarding as ob
from core.onboarding import MANIFEST_PATH, SETTINGS_PATH, OnboardConfig, OnboardPlatform, Repo

CFG = OnboardConfig(automation_org="bitmetric-bv", automation_ref="v1")
STAMP = ".github/workflows/qlik-stamp.yml"
TEMPLATE = ".github/pull_request_template.md"


class Fake(OnboardPlatform):
    name = "github"

    def __init__(self, app_files=None, with_dev=True, tags=()):
        base = dict(app_files or {"data_load_script/Main.qvs": "///$tab Main\n"})
        self.files = {"main": dict(base)}
        if with_dev:
            self.files["dev"] = dict(base)
        self.tags = set(tags)
        self.writes = []
        self.issues = {}
        self.conflict = False
        self.settings_findings = []
        self.settings_calls = []
        self.default_branch = "main"

    def repo(self):
        return Repo("o/r", "o/r", "main", self.default_branch)

    def set_default_branch(self, repo, branch):
        self.default_branch = branch

    def list_repos(self):
        return [self.repo()]

    def get_file(self, repo, path, ref):
        return self.files.get(ref, {}).get(path)

    def put_file(self, repo, path, content, branch, message):
        assert message.startswith("chore(qlik-process):"), message          # moet door de release-filter worden herkend
        self.files[branch][path] = content
        self.writes.append((branch, path))

    def delete_file(self, repo, path, branch, message):
        del self.files[branch][path]
        self.writes.append((branch, f"-{path}"))

    def branch_exists(self, repo, branch):
        return branch in self.files

    def create_branch(self, repo, branch, source):
        self.files[branch] = dict(self.files[source])
        self.writes.append(("+branch", branch))

    def merge_into(self, repo, base, head, message):
        if self.conflict:
            return "conflict"
        before = dict(self.files[base])
        self.files[base].update(self.files[head])
        return "merged" if before != self.files[base] else "uptodate"

    def contains(self, repo, base, head):
        return set(self.files[head].items()) <= set(self.files[base].items())

    def has_version_tag(self, repo):
        return bool(self.tags)

    def create_tag(self, repo, tag, branch):
        self.tags.add(tag)

    def reconcile_settings(self, repo, report, apply):
        self.settings_calls.append(apply)
        for level, msg in self.settings_findings:
            report.finding(level, msg)

    def reconcile_bot(self, repo, report, apply):
        pass

    def upsert_issue(self, repo, title, body):
        self.issues[title] = body


def run(p, cfg=CFG, apply=True):
    return ob.onboard_repo(p, p.repo(), cfg, apply)


# ── eerste seeding ──────────────────────────────────────────────────────────

def test_eerste_seeding_schrijft_naar_main_en_dev_krijgt_het_mee_zonder_cherry_picks():
    p = Fake(with_dev=False)
    r = run(p)
    assert r.clean and "v0.0.0" in p.tags
    assert {STAMP, TEMPLATE, MANIFEST_PATH, "qlik-release.yml"} <= set(p.files["main"])
    assert not [f for f in p.files["main"] if f == "CLAUDE.md" or f.startswith(".claude/")]   # die horen in de skill
    assert p.files["dev"] == p.files["main"]                                       # dev is een kopie van main (I1)
    assert all(branch in ("main", "+branch") for branch, _ in p.writes)           # alleen naar main, dev is aangemaakt


def test_callers_krijgen_de_automation_org_en_ref_en_de_hoofdbranch():
    p = Fake()
    run(p, replace(CFG, automation_org="klant-org", automation_ref="v1"))
    stamp = p.files["dev"][STAMP] if STAMP in p.files["dev"] else p.files["main"][STAMP]
    assert "klant-org/qlik-git-automation/.github/workflows/stamp.yml@v1" in stamp and "__" not in stamp
    assert "main_branch: main" in p.files["main"]["qlik-release.yml"]


def test_tweede_run_is_idempotent():
    p = Fake()
    run(p)
    p.writes.clear()
    r = run(p)
    assert p.writes == [] and r.actions == [] and r.clean


def test_een_al_geseede_repo_zonder_dev_krijgt_dev():
    p = Fake()
    run(p)
    del p.files["dev"]
    p.default_branch = "main"          # een platform houdt een verwijderde branch niet als standaard
    r = run(p)
    assert "dev" in p.files and any("branch dev" in a for a in r.actions)
    assert p.default_branch == "dev"   # en wordt daarna weer de standaard


# ── updates ─────────────────────────────────────────────────────────────────

def test_updates_gaan_naar_dev_en_laten_de_hoofdbranch_met_rust():
    p = Fake()
    run(p, replace(CFG, automation_ref="v1"))
    main_before = dict(p.files["main"])
    p.writes.clear()
    run(p, replace(CFG, automation_ref="v2"))
    assert p.files["main"] == main_before                                          # main is beschermd: nooit een update
    assert "stamp.yml@v2" in p.files["dev"][STAMP]
    assert json.loads(p.files["dev"][MANIFEST_PATH])["automation_ref"] == "v2"
    assert all(branch == "dev" for branch, _ in p.writes)


def test_een_lokaal_gewijzigd_bestand_wordt_niet_overschreven_maar_gemeld():
    p = Fake()
    run(p, replace(CFG, automation_ref="v1"))
    p.files["dev"][STAMP] = p.files["dev"][STAMP] + "# lokale aanpassing\n"
    r = run(p, replace(CFG, automation_ref="v2"))
    assert "# lokale aanpassing" in p.files["dev"][STAMP] and "@v1" in p.files["dev"][STAMP]
    assert any(f.level == "afwijking" and STAMP in f.message and "lokaal gewijzigd" in f.message for f in r.findings)
    assert "stamp-hotfix.yml@v2" in p.files["dev"][".github/workflows/qlik-stamp-hotfix.yml"]   # de rest wel
    assert not r.clean


def test_force_overschrijft_een_lokaal_gewijzigd_bestand_expliciet():
    p = Fake()
    run(p, replace(CFG, automation_ref="v1"))
    p.files["dev"][STAMP] += "# lokaal\n"
    r = run(p, replace(CFG, automation_ref="v2", force=(STAMP,)))
    assert "# lokaal" not in p.files["dev"][STAMP] and "@v2" in p.files["dev"][STAMP]
    assert not [f for f in r.findings if STAMP in f.message]


def test_een_verwijderd_beheerd_bestand_wordt_hersteld():
    p = Fake()
    run(p)
    del p.files["dev"][TEMPLATE]
    run(p)
    assert TEMPLATE in p.files["dev"]


def test_bestanden_van_de_repo_zelf_worden_nooit_overschreven():
    p = Fake()
    run(p)
    p.files["dev"]["CLAUDE.md"] = "# Eigen tekst\n"
    p.files["dev"]["qlik-release.yml"] = "main_branch: main\n# eigen aantekening\n"
    run(p, replace(CFG, automation_ref="v2"))
    assert p.files["dev"]["CLAUDE.md"] == "# Eigen tekst\n"
    assert p.files["dev"]["qlik-release.yml"] == "main_branch: main\n# eigen aantekening\n"


# ── check-modus ─────────────────────────────────────────────────────────────

def test_check_modus_schrijft_niets_en_meldt_alles_wat_zou_gebeuren():
    p = Fake(with_dev=False)
    r = run(p, apply=False)
    assert p.writes == [] and p.tags == set() and "dev" not in p.files
    assert p.settings_calls == [False]
    msgs = " | ".join(f.message for f in r.findings)
    assert STAMP in msgs and "branch dev" in msgs and "baseline-tag" in msgs and MANIFEST_PATH in msgs
    assert r.actions == [] and not r.clean


def test_check_modus_op_een_gezonde_repo_is_schoon():
    p = Fake()
    run(p)
    assert run(p, apply=False).clean


# ── oud proces en bestaande bestanden ───────────────────────────────────────

def test_workflows_van_het_oude_proces_worden_verwijderd_alleen_als_ze_van_ons_zijn():
    p = Fake()
    p.files["main"][".github/workflows/release.yml"] = "uses: bitmetric-bv/qlik-git-automation/.github/workflows/release.yml@main\n"
    p.files["main"][".github/workflows/pr-changelog.yml"] = "name: eigen workflow van het team\n"
    r = run(p)
    assert ".github/workflows/release.yml" not in p.files["main"]
    assert ".github/workflows/pr-changelog.yml" in p.files["main"]
    assert any("pr-changelog.yml" in f.message for f in r.findings)


def test_een_bestaand_bestand_dat_niet_van_ons_is_wordt_niet_overschreven():
    p = Fake()
    p.files["main"][TEMPLATE] = "# Onze eigen PR-template\n"
    r = run(p)
    assert p.files["main"][TEMPLATE] == "# Onze eigen PR-template\n"
    assert any(TEMPLATE in f.message and "niet door de onboarding" in f.message for f in r.findings)


def test_een_oude_template_van_ons_wordt_wel_vervangen():
    p = Fake()
    p.files["main"][TEMPLATE] = "<!-- PR-template voor Gitoqlok-beheerde Qlik-repo's -->\n"
    run(p)
    assert "## Changelog" in p.files["main"][TEMPLATE] or "## Changelog" in p.files["dev"][TEMPLATE]


# ── tags, branches en I1 ────────────────────────────────────────────────────

def test_baseline_tag_alleen_zonder_bestaande_versietags():
    p = Fake(tags={"v1.2.3"})
    run(p)
    assert p.tags == {"v1.2.3"}


def test_eigen_startversie_wordt_de_baseline_tag():
    p = Fake()
    run(p, replace(CFG, baseline_tag="v3.2.1"))
    assert p.tags == {"v3.2.1"}


def test_eigen_startversie_overschrijft_geen_bestaande_versietag_en_wordt_gemeld():
    p = Fake(tags={"v1.2.3"})
    r = run(p, replace(CFG, baseline_tag="v3.2.1"))
    assert p.tags == {"v1.2.3"}
    assert any("startversie v3.2.1 genegeerd" in f.message for f in r.findings)


def test_een_merge_conflict_van_main_in_dev_wordt_gemeld_en_niet_verzwegen():
    p = Fake()
    p.conflict = True
    r = run(p)
    assert any("kon niet in dev worden gemerged" in f.message for f in r.findings)


def test_i1_afwijking_wordt_gemeld_als_main_niet_in_dev_zit():
    p = Fake()
    run(p)
    p.files["main"]["hotfix.json"] = "x"                       # main loopt voor op dev
    r = run(p, apply=False)
    assert any("I1" in f.message for f in r.findings)


# ── hoofdbranch en standaardbranch ──────────────────────────────────────────

def test_de_hoofdbranch_komt_uit_qlik_release_yml_en_niet_van_het_platform():
    p = Fake()
    run(p)                                                  # seeding; daarna is dev de standaard
    p.files["trunk"] = dict(p.files["main"])
    p.files["dev"]["qlik-release.yml"] = "main_branch: trunk\ndev_branch: dev\n"
    repo, problem = ob._resolve_main_branch(p, p.repo(), "dev")
    assert problem is None and repo.main_branch == "trunk"


def test_zonder_qlik_release_yml_en_met_dev_als_standaard_raadt_de_onboarding_niet():
    p = Fake()
    p.default_branch = "dev"
    r = run(p)
    assert not r.clean and any("hoofdbranch is niet te bepalen" in f.message for f in r.findings)
    assert p.writes == []                                   # niets geschreven op een gok


def test_een_hoofdbranch_die_niet_bestaat_wordt_geweigerd():
    p = Fake()
    run(p)
    p.files["dev"]["qlik-release.yml"] = "main_branch: trunk\n"
    r = run(p)
    assert not r.clean and any("die branch bestaat niet" in f.message for f in r.findings)


# ── Claude-bestanden van het oude proces ────────────────────────────────────

def test_onaangeroerde_claude_bestanden_van_het_oude_proces_worden_opgeruimd():
    p = Fake()
    run(p)                                                      # eerste seeding: daarna is dev het doel
    p.files["dev"]["CLAUDE.md"] = ob.LEGACY_CLAUDE_MD.format(name="r")
    p.files["dev"][SETTINGS_PATH] = json.dumps(ob.LEGACY_SETTINGS, indent=2) + "\n"
    p.files["dev"][".claude/qlik-conventions.md"] = "<!--\nBEHEERD BESTAND — niet in deze repo aanpassen.\n-->\n"
    run(p)
    assert "CLAUDE.md" not in p.files["dev"]
    assert SETTINGS_PATH not in p.files["dev"] and ".claude/qlik-conventions.md" not in p.files["dev"]


def test_een_zelf_aangepaste_claude_md_blijft_staan_en_wordt_gemeld():
    p = Fake()
    run(p)
    p.files["dev"]["CLAUDE.md"] = "# Eigen tekst over deze app\n"
    r = run(p)
    assert p.files["dev"]["CLAUDE.md"] == "# Eigen tekst over deze app\n"
    assert any("CLAUDE.md is lokaal gewijzigd" in f.message for f in r.findings)


# ── de scan ─────────────────────────────────────────────────────────────────

def test_scan_werkt_een_issue_bij_met_de_afwijkingen_en_sluit_het_als_alles_schoon_is():
    p = Fake()
    p.settings_findings = [("afwijking", "merge-instellingen wijken af")]
    ob.run_scan(p, CFG)
    assert "merge-instellingen wijken af" in p.issues[ob.ISSUE_TITLE]
    p.settings_findings = []
    ob.run_scan(p, CFG)
    assert p.issues[ob.ISSUE_TITLE] is None                                         # gesloten


def test_scan_in_check_modus_maakt_geen_issues_aan():
    p = Fake()
    ob.run_scan(p, CFG, apply=False)
    assert p.issues == {}


def test_een_mislukte_repo_breekt_de_scan_niet():
    class Kapot(Fake):
        def get_file(self, repo, path, ref):
            raise RuntimeError("API stuk")
    reports = ob.run_scan(Kapot(), CFG)
    assert len(reports) == 1 and "onboarding mislukt: API stuk" in reports[0].findings[0].message


def test_gitlab_beheerde_bestanden_zijn_include_en_mr_template():
    files = ob.managed_files("gitlab", CFG, Repo("1", "g/p", "main"))
    assert ".gitlab-ci.yml" in files and ".gitlab/merge_request_templates/Default.md" in files
    assert "ref: v1" in files[".gitlab-ci.yml"] and "bitmetric-bv/qlik-git-automation" in files[".gitlab-ci.yml"]
    assert not [p for p in files if p.startswith(".github/")]
    # de jobs klonen AUTOMATION_PROJECT_PATH: dat moet hetzelfde project zijn als de include
    doc = yaml.safe_load(files[".gitlab-ci.yml"])
    assert doc["variables"]["AUTOMATION_PROJECT_PATH"] == doc["include"][0]["project"] == CFG.automation_project
    assert doc["variables"]["AUTOMATION_REF"] == CFG.automation_ref


def test_plan_limit_wordt_een_waarschuwing_en_geen_fout():
    r = ob.RepoReport("x")

    def fix():
        raise ob.PlanLimit("vraagt GitHub Team")

    ob.reconcile(r, True, "branch protection op main", fix)
    assert r.findings[0].level == "waarschuwing" and "vraagt GitHub Team" in r.findings[0].message
    ob.reconcile(r, False, "iets anders", fix)
    assert r.findings[1].level == "afwijking"
