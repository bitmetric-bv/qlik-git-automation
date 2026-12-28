"""Plan v4: statische invarianten van de workflows, de caller-templates en .gitlab-ci.yml.

Ze vangen de fouten af die in de sandbox zijn gemeten: een caller zonder genoeg rechten start niet
(startup_failure), een ondiepe clone breekt de changelog-range, een wachtende release mag niet worden
vervangen of afgebroken, en de mergecheck mag geen schrijfrechten nodig hebben.
"""

import glob
import os
import re

import pytest
import yaml

ROOT = os.path.join(os.path.dirname(__file__), "..")
WF = os.path.join(ROOT, ".github", "workflows")
CALLERS = os.path.join(ROOT, "templates", "callers", "github")
SCRIPTS = os.path.join(ROOT, "scripts")
REUSABLE = ["stamp.yml", "stamp-hotfix.yml", "stamp-feature.yml", "release.yml", "qa.yml"]
WRITERS = ["stamp.yml", "stamp-hotfix.yml", "release.yml"]
LEVEL = {"none": 0, "read": 1, "write": 2}


def load(path):
    with open(path, encoding="utf-8") as f:
        doc = yaml.safe_load(f)
    if True in doc:                               # PyYAML leest de sleutel `on` als boolean True
        doc["on"] = doc.pop(True)
    return doc


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def all_steps(doc):
    return [s for job in doc["jobs"].values() for s in job["steps"]]


def test_onboarding_scan_start_alleen_handmatig():
    # een schedule- of push-trigger zou bij een merge alle repo's in TARGET_ORGS tegelijk onboarden
    assert set(load(os.path.join(WF, "scheduled-init.yml"))["on"]) == {"workflow_dispatch"}


# ── GitHub: reusable workflows ──────────────────────────────────────────────

@pytest.mark.parametrize("name", WRITERS)
def test_writer_workflows_delen_een_wachtrij_die_nooit_een_release_vervangt(name):
    doc = load(os.path.join(WF, name))
    for job in doc["jobs"].values():
        c = job["concurrency"]                    # op jobniveau: dat geldt ook voor een aangeroepen workflow
        assert c["group"] == "qlik-writer-${{ github.repository }}"
        assert c["cancel-in-progress"] is False
        assert c["queue"] == "max"                # bij `single` kan een wachtende stempel een wachtende release vervangen


@pytest.mark.parametrize("name", REUSABLE)
def test_reusable_workflows_halen_de_volledige_historie_en_tags_op(name):
    doc = load(os.path.join(WF, name))
    consumer = [s for s in all_steps(doc) if s.get("uses", "").startswith("actions/checkout") and "repository" not in s.get("with", {})]
    assert consumer and all(s["with"]["fetch-depth"] == 0 for s in consumer)


@pytest.mark.parametrize("name", REUSABLE)
def test_scripts_komen_van_dezelfde_versie_als_de_workflow(name):
    doc = load(os.path.join(WF, name))
    auto = [s for s in all_steps(doc) if s.get("with", {}).get("repository") == "${{ inputs.automation_repo }}"]
    assert len(auto) == 1 and auto[0]["with"]["ref"] == "${{ inputs.automation_ref }}"      # geen hardgecodeerde ref: main


@pytest.mark.parametrize("name", REUSABLE)
def test_geen_gebruikersinvoer_direct_in_een_run_regel(name):
    """Branchnamen en inputs zijn aanvallersgestuurd: via env, niet via ${{ }} in een shell-regel."""
    for step in all_steps(load(os.path.join(WF, name))):
        assert "${{" not in step.get("run", ""), step["run"]


@pytest.mark.parametrize("name", REUSABLE)
def test_workflows_verwijzen_naar_bestaande_scripts(name):
    for step in all_steps(load(os.path.join(WF, name))):
        for script in re.findall(r"scripts/(qlik_\w+\.py)", step.get("run", "")):
            assert os.path.exists(os.path.join(SCRIPTS, script)), script


def test_er_is_geen_skip_ci_meer_in_workflows_of_templates():
    """[GEVERIFIEERD] [skip ci] laat verplichte checks op Pending staan; lussen worden anders voorkomen."""
    files = glob.glob(os.path.join(WF, "*.yml")) + glob.glob(os.path.join(CALLERS, "*.yml")) + [os.path.join(ROOT, ".gitlab-ci.yml")]
    for path in files:
        content = text(path).lower()
        for marker in ("[skip ci]", "[ci skip]", "skip-checks", "[skip release]", "ci.skip"):
            assert marker not in content, f"{marker} in {os.path.basename(path)}"


# ── GitHub: caller-templates ────────────────────────────────────────────────

CALLER_FILES = sorted(glob.glob(os.path.join(CALLERS, "*.yml")))


def test_er_zijn_vijf_callers():
    assert [os.path.basename(p) for p in CALLER_FILES] == [
        "qlik-qa-published.yml", "qlik-release.yml", "qlik-stamp-feature.yml", "qlik-stamp-hotfix.yml",
        "qlik-stamp.yml"]


@pytest.mark.parametrize("path", CALLER_FILES, ids=os.path.basename)
def test_caller_geeft_minstens_de_rechten_van_de_reusable_workflow(path):
    """Zonder genoeg rechten in de caller start de workflow niet (gemeten: startup_failure)."""
    caller = load(path)
    (job,) = caller["jobs"].values()
    reusable = load(os.path.join(WF, os.path.basename(job["uses"].split("@")[0])))
    for scope, need in reusable["permissions"].items():
        assert LEVEL[caller["permissions"].get(scope, "none")] >= LEVEL[need], f"{scope}: {need}"


@pytest.mark.parametrize("path", CALLER_FILES, ids=os.path.basename)
def test_caller_geeft_alleen_bestaande_inputs_en_alle_verplichte(path):
    (job,) = load(path)["jobs"].values()
    reusable = load(os.path.join(WF, os.path.basename(job["uses"].split("@")[0])))
    inputs = reusable["on"]["workflow_call"]["inputs"]
    given = set(job.get("with", {}))
    assert given <= set(inputs)
    assert {k for k, v in inputs.items() if v.get("required") and "default" not in v} <= given


@pytest.mark.parametrize("path", CALLER_FILES, ids=os.path.basename)
def test_caller_gebruikt_alleen_bekende_plaatshouders(path):
    assert set(re.findall(r"__[A-Z_]+__", text(path))) <= {"__AUTO_ORG__", "__AUTO_REF__", "__DEV_BRANCH__", "__MAIN_BRANCH__"}


def test_hotfix_caller_triggert_niet_op_synchronize_en_filtert_op_hotfix_branches():
    doc = load(os.path.join(CALLERS, "qlik-stamp-hotfix.yml"))
    assert "synchronize" not in doc["on"]["pull_request"]["types"]
    assert doc["on"]["push"]["branches"] == ["hotfix/**"]
    assert "startsWith(github.head_ref, 'hotfix/')" in doc["jobs"]["stamp"]["if"]


def test_release_caller_triggert_op_de_hoofdbranch_zonder_skip_voorwaarde():
    doc = load(os.path.join(CALLERS, "qlik-release.yml"))
    assert doc["on"]["push"]["branches"] == ["__MAIN_BRANCH__"] and "if" not in doc["jobs"]["release"]


# ── GitLab ──────────────────────────────────────────────────────────────────

def gl():
    with open(os.path.join(ROOT, ".gitlab-ci.yml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def resolve(doc, name):
    job = dict(doc[name])
    parents = job.pop("extends", [])
    parents = [parents] if isinstance(parents, str) else parents
    merged = {}
    for parent in parents:
        merged.update(resolve(doc, parent))
    merged.update(job)
    return merged


CONSUMER_JOBS = ["qlik_hold", "qlik_stamp_dev", "qlik_stamp_hotfix", "qlik_stamp_feature", "qlik_mergecheck_dev",
                 "qlik_mergecheck_hotfix", "qlik_mr_lint", "qlik_uptodate", "qlik_release", "qlik_qa_success",
                 "qlik_qa_failure", "qlik_qa_rollback"]


def test_feature_stempel_houdt_een_release_niet_op_en_blokkeert_geen_merge():
    job = load(os.path.join(WF, "stamp-feature.yml"))["jobs"]["stamp"]
    assert job["concurrency"] == {"group": "qlik-feature-${{ github.repository }}-${{ github.ref_name }}",
                                  "cancel-in-progress": False}
    assert load(os.path.join(CALLERS, "qlik-stamp-feature.yml"))["on"] == {"push": {"branches": ["feature/**"]}}
    gitlab = resolve(gl(), "qlik_stamp_feature")
    assert gitlab["resource_group"] == "qlik-feature-$CI_COMMIT_REF_SLUG"
    assert gitlab["allow_failure"] is True
    rule = gitlab["rules"][-1]["if"]
    assert r"=~ /^feature\//" in rule and '"push"' in rule


def test_een_feature_mr_moet_de_huidige_dev_bevatten():
    """Gitoqlok schrijft de volledige app: werken vanuit een verouderde app wist het werk van een ander."""
    job = resolve(gl(), "qlik_uptodate")
    rule = job["rules"][-1]["if"]
    assert "merge_request_event" in rule and "$CI_MERGE_REQUEST_TARGET_BRANCH_NAME == $QLIK_DEV_BRANCH" in rule
    steps = "\n".join(job["script"])
    assert "merge-base" in steps and "exit 1" in steps
    assert "resource_group" not in job                      # leest alleen, hoort niet in de writer-lock


def test_gitlab_haalt_de_volledige_historie_op_en_breekt_wachtende_pipelines_niet_af():
    doc = gl()
    assert doc["variables"]["GIT_DEPTH"] == "0" and doc["variables"]["GIT_STRATEGY"] == "clone"
    assert doc["workflow"]["auto_cancel"]["on_new_commit"] == "none"


def test_gitlab_kloont_de_automation_repo_met_token_als_die_er_is_en_laat_hem_niet_staan():
    steps = "\n".join(resolve(gl(), "qlik_stamp_dev")["before_script"])
    assert "AUTOMATION_TOKEN" in steps and 'clone --depth 1 --branch "$AUTOMATION_REF" "$url"' in steps
    assert 'remote set-url origin "$AUTOMATION_REPO"' in steps


@pytest.mark.parametrize("name", ["qlik_stamp_dev", "qlik_stamp_hotfix", "qlik_release"])
def test_gitlab_writer_jobs_delen_een_resource_group_en_worden_niet_onderbroken(name):
    job = resolve(gl(), name)
    assert job["resource_group"] == "qlik-writer" and job["interruptible"] is False


@pytest.mark.parametrize("name", ["qlik_hold", "qlik_mergecheck_dev", "qlik_mergecheck_hotfix"])
def test_gitlab_hold_en_mergecheck_zitten_niet_in_de_writer_lock(name):
    assert "resource_group" not in resolve(gl(), name)


@pytest.mark.parametrize("name", ["qlik_mergecheck_dev", "qlik_mergecheck_hotfix"])
def test_gitlab_mergecheck_is_read_only_en_gebruikt_het_bot_token_niet(name):
    job = resolve(gl(), name)
    assert "--check" in " ".join(job["script"])
    assert "QLIK_BOT_TOKEN" not in str(job)
    assert [r for r in job["rules"] if "merge_request_event" in r.get("if", "")]          # alleen in MR-pipelines


def test_gitlab_elke_mr_naar_dev_en_main_heeft_een_pipeline():
    """'Pipelines must succeed' telt een MR zonder enige pipeline als niet geslaagd; zonder deze jobs zou
    geen MR meer te mergen zijn. De lint-job mag nooit falen (alleen waarschuwen)."""
    doc = gl()
    targets = []
    for name in ("qlik_mr_lint", "qlik_mergecheck_dev", "qlik_mergecheck_hotfix"):
        rule = resolve(doc, name)["rules"][-1]["if"]
        assert "merge_request_event" in rule
        targets.append(re.search(r"\$CI_MERGE_REQUEST_TARGET_BRANCH_NAME == \$(\w+)", rule).group(1))
    assert sorted(targets) == ["QLIK_DEV_BRANCH", "QLIK_MAIN_BRANCH", "QLIK_MAIN_BRANCH"]
    lint = " ".join(resolve(doc, "qlik_mr_lint")["script"])
    assert "exit" not in lint and "## Changelog" in lint


def test_gitlab_hold_draait_in_de_eerste_stage_na_onboarding():
    doc = gl()
    assert doc["stages"].index("hold") < doc["stages"].index("stamp") < doc["stages"].index("release")
    assert resolve(doc, "qlik_hold")["stage"] == "hold"


@pytest.mark.parametrize("name", CONSUMER_JOBS)
def test_gitlab_consumer_jobs_draaien_niet_in_de_automation_repo_zelf(name):
    first = resolve(gl(), name)["rules"][0]
    assert first["if"] == "$CI_PROJECT_PATH == $AUTOMATION_PROJECT_PATH" and first["when"] == "never"


def test_gitlab_onboarding_en_selftest_draaien_alleen_in_de_automation_repo():
    doc = gl()
    for name in ("qlik_onboard_scan", "qlik_selftest"):
        assert all("$CI_PROJECT_PATH == $AUTOMATION_PROJECT_PATH" in r["if"] for r in doc[name]["rules"])


@pytest.mark.parametrize("name", ["qlik_qa_success", "qlik_qa_failure", "qlik_qa_rollback"])
def test_gitlab_qa_jobs_zijn_handmatig_en_volgen_de_tag(name):
    job = resolve(gl(), name)
    rule = job["rules"][-1]
    assert rule["when"] == "manual" and rule["allow_failure"] is True
    assert '--tag "$CI_COMMIT_TAG"' in " ".join(job["script"])


def test_gitlab_rollback_job_vraagt_allow_older_en_rollback():
    script = " ".join(resolve(gl(), "qlik_qa_rollback")["script"])
    assert "--rollback" in script and "--allow-older" in script


def test_gitlab_scripts_bestaan():
    doc = gl()
    for name in CONSUMER_JOBS:
        for line in resolve(doc, name)["script"]:
            for script in re.findall(r"scripts/(qlik_\w+\.py)", line):
                assert os.path.exists(os.path.join(SCRIPTS, script)), script
