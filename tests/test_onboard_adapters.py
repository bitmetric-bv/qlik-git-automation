"""Plan v4 (B.7): de onboarding-adapters voor GitHub en GitLab. HTTP wordt onderschept."""

import base64
import datetime
import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from core import onboard_github as ogh
from core import onboard_gitlab as ogl
from core.onboarding import Repo, RepoReport
from httpfake import Http


@pytest.fixture
def http(monkeypatch):
    h = Http()
    monkeypatch.setattr(requests, "request", h)
    return h


def b64(text):
    return base64.b64encode(text.encode()).decode()


GH = Repo("org/repo", "org/repo", "main")
GL = Repo("42", "grp/proj", "main", extra={"namespace_id": 7, "namespace_kind": "group"})


def gh():
    return ogh.OnboardGitHub("gh-test", ["org"])


def gl(poll=0):
    return ogl.OnboardGitLab("glpat-test", "grp", poll_seconds=poll)


def rep():
    return RepoReport("x")


def levels(report):
    return [(f.level, f.message) for f in report.findings]


# ── GitHub: bestanden en branches ───────────────────────────────────────────

def test_github_list_repos_filtert_op_de_marker_en_archief_en_pagineert(http):
    page1 = [{"full_name": "org/a", "description": "app %gitoqlok_repo%", "default_branch": "main", "private": True},
             {"full_name": "org/b", "description": "geen marker", "default_branch": "main"},
             {"full_name": "org/c", "description": "%gitoqlok_repo%", "default_branch": "main", "archived": True}]
    http.on("GET", "/orgs/org/repos", 200, page1).then(200, [])
    repos = gh().list_repos()
    assert [r.name for r in repos] == ["org/a"] and repos[0].private


def test_github_get_en_put_file_gebruiken_de_sha_alleen_bij_een_update(http):
    http.on("GET", "/repos/org/repo/contents/a.txt", 200, {"sha": "S1", "content": b64("oud")})
    http.on("GET", "/repos/org/repo/contents/nieuw.txt", 404, {})
    http.on("PUT", "/repos/org/repo/contents/a.txt", 200, {"content": {"sha": "S2"}})
    http.on("PUT", "/repos/org/repo/contents/nieuw.txt", 201, {"content": {"sha": "S3"}})
    p = gh()
    assert p.get_file(GH, "a.txt", "dev") == "oud" and p.get_file(GH, "nieuw.txt", "dev") is None
    p.put_file(GH, "a.txt", "nieuw", "dev", "msg")
    p.put_file(GH, "nieuw.txt", "x", "dev", "msg")
    update = http.sent("PUT", "/contents/a.txt")[0]["json"]
    assert update["sha"] == "S1" and update["branch"] == "dev" and base64.b64decode(update["content"]) == b"nieuw"
    assert "sha" not in http.sent("PUT", "/contents/nieuw.txt")[0]["json"]


def test_github_merge_en_contains_en_versietag(http):
    for status, expected in ((201, "merged"), (204, "uptodate"), (409, "conflict")):
        http.routes.clear()
        http.on("POST", "/merges", status, {})
        assert gh().merge_into(GH, "dev", "main", "m") == expected
    http.routes.clear()
    http.on("GET", "/compare/dev...main", 200, {"ahead_by": 0})
    assert gh().contains(GH, "dev", "main") is True                                  # main zit in dev
    http.routes.clear()
    http.on("GET", "/compare/dev...main", 200, {"ahead_by": 2})
    assert gh().contains(GH, "dev", "main") is False
    http.routes.clear()
    http.on("GET", "/tags", 200, [{"name": "latest"}, {"name": "v1.2.3"}])
    assert gh().has_version_tag(GH) is True
    http.routes.clear()
    http.on("GET", "/tags", 200, [{"name": "release-1"}, {"name": "v1.2"}])
    assert gh().has_version_tag(GH) is False


# ── GitHub: instellingen ────────────────────────────────────────────────────

def good_main_protection():
    return {"required_status_checks": {"strict": True, "checks": [{"context": "qlik-stamp", "app_id": 15368}]},
            "enforce_admins": {"enabled": True}, "allow_force_pushes": {"enabled": False}, "allow_deletions": {"enabled": False},
            "required_linear_history": {"enabled": False},
            "required_pull_request_reviews": {"required_approving_review_count": 1, "dismiss_stale_reviews": True}}


def test_github_protection_matches_herkent_de_gewenste_toestand_en_de_afwijkingen():
    desired = ogh.main_protection(15368)
    assert ogh.protection_matches(good_main_protection(), desired)
    bad = good_main_protection()
    bad["required_linear_history"] = {"enabled": True}                              # dat verbiedt merge-commits
    assert not ogh.protection_matches(bad, desired)
    bad = good_main_protection()
    bad["required_status_checks"]["checks"][0]["app_id"] = -1                        # elke bron: te spoofen
    assert not ogh.protection_matches(bad, desired)
    bad = good_main_protection()
    bad["enforce_admins"] = {"enabled": False}
    assert not ogh.protection_matches(bad, desired)
    assert not ogh.protection_matches({"allow_force_pushes": {"enabled": True}}, ogh.DEV_PROTECTION)


def settings_ok(http, repo_overrides=None, can_approve=True):
    actual = {**ogh.REPO_SETTINGS, **(repo_overrides or {})}
    http.on("GET", "/repos/org/repo", 200, actual)
    http.on("GET", "/actions/permissions/workflow", 200, {"can_approve_pull_request_reviews": can_approve, "default_workflow_permissions": "read"})
    http.on("GET", "/git/ref/heads/dev", 200, {"object": {"sha": "x"}})
    http.on("GET", "/branches/main/protection", 200, good_main_protection())
    http.on("GET", "/branches/dev/protection", 200, {"allow_force_pushes": {"enabled": False}, "allow_deletions": {"enabled": False},
                                                     "enforce_admins": {"enabled": False},
                                                     "required_status_checks": {"strict": True, "checks": []}})
    http.on("GET", "/rulesets", 200, [{"id": 5, "name": "qlik-release-tags"}])
    http.on("GET", "/rulesets/5", 200, {"enforcement": "active", "rules": [{"type": "update"}, {"type": "deletion"}],
                                       "conditions": {"ref_name": {"include": ["refs/tags/v*"]}}})


def test_github_een_gezonde_repo_geeft_geen_wijzigingen(http):
    settings_ok(http)
    r = rep()
    gh().reconcile_settings(GH, r, apply=True)
    assert r.findings == [] and r.actions == []
    assert not [c for c in http.calls if c["method"] in ("PATCH", "PUT", "POST")]


def test_github_merge_instellingen_worden_gecorrigeerd_of_in_check_modus_gemeld(http):
    settings_ok(http, {"allow_squash_merge": True})
    http.on("PATCH", "/repos/org/repo", 200, {})
    r = rep()
    gh().reconcile_settings(GH, r, apply=True)
    assert http.sent("PATCH", "/repos/org/repo")[0]["json"] == ogh.REPO_SETTINGS and r.actions

    http.calls.clear()
    r = rep()
    gh().reconcile_settings(GH, r, apply=False)
    assert http.sent("PATCH", "/repos/org/repo") == [] and "allow_squash_merge=True" in r.findings[0].message


def test_github_ontbrekende_protection_wordt_gezet_met_de_gepinde_check(http):
    settings_ok(http)
    http.routes = [x for x in http.routes if not x[1].endswith("/branches/main/protection") or x[0] != "GET"]
    http.on("GET", "/branches/main/protection", 404, {"message": "Branch not protected"})
    http.on("PUT", "/branches/main/protection", 200, {})
    r = rep()
    gh().reconcile_settings(GH, r, apply=True)
    body = http.sent("PUT", "/branches/main/protection")[0]["json"]
    assert body["required_status_checks"] == {"strict": True, "checks": [{"context": "qlik-stamp", "app_id": 15368}]}
    assert body["enforce_admins"] is True and body["required_linear_history"] is False and body["allow_force_pushes"] is False


def test_github_dev_vraagt_een_branch_die_de_huidige_dev_bevat(http):
    """strict = Require branches to be up to date before merging; GitLab doet dit met qlik_uptodate."""
    settings_ok(http)
    http.routes = [x for x in http.routes if "/branches/dev/protection" not in x[1]]
    http.on("GET", "/branches/dev/protection", 200, {"allow_force_pushes": {"enabled": False},
                                                     "allow_deletions": {"enabled": False},
                                                     "enforce_admins": {"enabled": False},
                                                     "required_status_checks": {"strict": False, "checks": []}})
    http.on("PUT", "/branches/dev/protection", 200, {})
    r = rep()
    gh().reconcile_settings(GH, r, apply=True)
    assert any("branch protection op dev" in a for a in r.actions)


def test_github_free_private_repo_geeft_waarschuwingen_en_geen_fouten(http):
    settings_ok(http)
    http.routes = [x for x in http.routes if not any(s in x[1] for s in ("/protection", "/rulesets"))]
    http.on("GET", "/branches/main/protection", 403, text='{"message":"Upgrade to GitHub Pro or make this repository public to enable this feature."}')
    http.on("GET", "/branches/dev/protection", 403, text='{"message":"Upgrade to GitHub Pro ..."}')
    http.on("GET", "/rulesets", 403, text='{"message":"Upgrade to GitHub Team to enable this feature."}')
    for apply in (True, False):
        r = rep()
        gh().reconcile_settings(GH, r, apply=apply)
        assert [f.level for f in r.findings] == ["waarschuwing"] * 3
        assert all("niet af te dwingen" in f.message for f in r.findings)


def test_github_tagruleset_wordt_aangemaakt_met_update_en_deletion(http):
    settings_ok(http)
    http.routes = [x for x in http.routes if "/rulesets" not in x[1]]
    http.on("GET", "/rulesets", 200, [])
    http.on("POST", "/rulesets", 201, {})
    gh().reconcile_settings(GH, rep(), apply=True)
    body = http.sent("POST", "/rulesets")[0]["json"]
    assert body["target"] == "tag" and body["conditions"]["ref_name"]["include"] == ["refs/tags/v*"]
    assert sorted(r["type"] for r in body["rules"]) == ["deletion", "update"]        # aanmaken blijft vrij: GITHUB_TOKEN is geen bypass-actor


def test_github_verboden_pr_aanmaak_door_de_org_wordt_een_afwijking(http):
    settings_ok(http, can_approve=False)
    http.on("PUT", "/actions/permissions/workflow", 409, text='{"message":"The organization does not allow GitHub Actions to create or approve pull requests"}')
    r = rep()
    gh().reconcile_settings(GH, r, apply=True)
    assert r.findings[0].level == "afwijking" and "pull requests aanmaken" in r.findings[0].message and "409" in r.findings[0].message


def test_github_issue_maken_bijwerken_en_sluiten_en_pr_s_negeren(http):
    http.on("GET", "/issues", 200, []).then(200, [{"number": 3, "title": "T", "body": "oud"}, {"number": 4, "title": "T", "pull_request": {}}]).then(
        200, [{"number": 3, "title": "T", "body": "oud"}])
    http.on("POST", "/issues", 201, {})
    http.on("PATCH", "/issues/3", 200, {})
    p = gh()
    p.upsert_issue(GH, "T", "nieuw")
    assert http.sent("POST", "/issues")[0]["json"] == {"title": "T", "body": "nieuw"}
    p.upsert_issue(GH, "T", "nieuw")
    assert http.sent("PATCH", "/issues/3")[0]["json"] == {"body": "nieuw"}
    p.upsert_issue(GH, "T", None)
    assert http.sent("PATCH", "/issues/3")[1]["json"] == {"state": "closed"}


# ── GitLab ──────────────────────────────────────────────────────────────────

def test_gitlab_list_repos_neemt_de_namespace_mee(http):
    http.on("GET", "/groups/grp/projects", 200, [
        {"id": 42, "path_with_namespace": "grp/proj", "description": "%gitoqlok_repo%", "default_branch": "main",
         "visibility": "private", "namespace": {"id": 7, "kind": "group"}},
        {"id": 43, "path_with_namespace": "grp/x", "description": "", "namespace": {"id": 7, "kind": "group"}}]).then(200, [])
    (repo,) = gl().list_repos()
    assert repo.id == "42" and repo.extra == {"namespace_id": 7, "namespace_kind": "group"}


def test_gitlab_list_repos_valt_terug_op_een_persoonlijke_namespace(http):
    http.on("GET", "/groups/mijn-naam/projects", 404, {"message": "404 Group Not Found"})
    http.on("GET", "/users/mijn-naam/projects", 200, [
        {"id": 5, "path_with_namespace": "mijn-naam/app", "description": "x %gitoqlok_repo%", "default_branch": "main",
         "visibility": "private", "namespace": {"id": 1, "kind": "user"}}]).then(200, [])
    (repo,) = ogl.OnboardGitLab("glpat-test", "mijn-naam").list_repos()
    assert repo.name == "mijn-naam/app" and repo.extra["namespace_kind"] == "user"


def test_gitlab_put_file_maakt_aan_of_werkt_bij(http):
    http.on("GET", "/repository/files/a.txt", 200, {"content": b64("oud")})
    http.on("GET", "/repository/files/b.txt", 404, {})
    http.on("PUT", "/repository/files/a.txt", 200, {})
    http.on("POST", "/repository/files/b.txt", 201, {})
    p = gl()
    p.put_file(GL, "a.txt", "nieuw", "dev", "msg")
    p.put_file(GL, "b.txt", "x", "dev", "msg")
    assert http.sent("PUT", "/files/a.txt")[0]["json"] == {"branch": "dev", "content": "nieuw", "commit_message": "msg"}
    assert http.sent("POST", "/files/b.txt")[0]["json"]["branch"] == "dev"


def test_gitlab_merge_via_een_tijdelijke_mr(http):
    http.on("POST", "/projects/42/merge_requests", 201, {"iid": 9})
    http.on("GET", "/merge_requests/9", 200, {"detailed_merge_status": "checking"}).then(200, {"detailed_merge_status": "mergeable"})
    http.on("PUT", "/merge_requests/9/merge", 200, {})
    assert gl().merge_into(GL, "dev", "main", "msg") == "merged"
    assert http.sent("POST", "/projects/42/merge_requests")[0]["json"]["remove_source_branch"] is False


def test_gitlab_merge_conflict_sluit_de_mr_en_geen_verschil_is_uptodate(http):
    http.on("POST", "/projects/42/merge_requests", 201, {"iid": 9})
    http.on("GET", "/merge_requests/9", 200, {"detailed_merge_status": "conflict"})
    http.on("PUT", "/merge_requests/9", 200, {})
    assert gl().merge_into(GL, "dev", "main", "m") == "conflict"
    assert http.sent("PUT", "/merge_requests/9")[0]["json"] == {"state_event": "close"}
    http.routes.clear()
    http.on("POST", "/projects/42/merge_requests", 409, {})
    assert gl().merge_into(GL, "dev", "main", "m") == "uptodate"


def test_gitlab_contains_en_versietag(http):
    http.on("GET", "/repository/compare", 200, {"commits": []})
    assert gl().contains(GL, "dev", "main") is True
    http.routes.clear()
    http.on("GET", "/repository/compare", 200, {"commits": [{"id": "x"}]})
    assert gl().contains(GL, "dev", "main") is False
    http.routes.clear()
    http.on("GET", "/repository/tags", 200, [{"name": "v0.0.0"}])
    assert gl().has_version_tag(GL) is True


def gl_settings_ok(http, project=None, branches=None, tags=True, group=None):
    http.on("GET", "/projects/42", 200, {**ogl.PROJECT_SETTINGS, **(project or {})})
    pb = lambda name, push, merge: {"name": name, "push_access_levels": [{"access_level": push}],
                                    "merge_access_levels": [{"access_level": merge}], "allow_force_push": False}
    http.on("GET", "/protected_branches", 200, branches if branches is not None else [pb("main", 0, 40), pb("dev", 30, 30), pb("hotfix/*", 30, 30)])
    http.on("GET", "/protected_tags", 200, [{"name": "v*", "create_access_levels": [{"access_level": 40}]}] if tags else [])
    http.on("GET", "/resource_groups/qlik-writer", 200, {"process_mode": "oldest_first"})
    http.on("GET", "/groups/7/variables/GITLAB_API_TOKEN", 404, {})


def test_gitlab_gezond_project_geeft_geen_wijzigingen(http):
    gl_settings_ok(http)
    r = rep()
    gl().reconcile_settings(GL, r, apply=True)
    assert r.findings == [] and r.actions == []
    assert not [c for c in http.calls if c["method"] in ("PUT", "POST", "DELETE")]


def test_gitlab_projectinstellingen_en_protected_mr_pipelines_worden_gezet(http):
    gl_settings_ok(http, project={"protect_merge_request_pipelines": True, "ci_default_git_depth": 20})
    http.on("PUT", "/projects/42", 200, {})
    r = rep()
    gl().reconcile_settings(GL, r, apply=True)
    assert http.sent("PUT", "/projects/42")[0]["json"] == ogl.PROJECT_SETTINGS
    assert ogl.PROJECT_SETTINGS["protect_merge_request_pipelines"] is False and ogl.PROJECT_SETTINGS["ci_default_git_depth"] == 0


def test_gitlab_ontbrekende_en_afwijkende_branch_protection_wordt_hersteld(http):
    wrong = {"name": "main", "push_access_levels": [{"access_level": 40}], "merge_access_levels": [{"access_level": 40}], "allow_force_push": False}
    gl_settings_ok(http, branches=[wrong])
    http.on("DELETE", "/protected_branches/main", 204, {})
    http.on("POST", "/protected_branches", 201, {})
    r = rep()
    gl().reconcile_settings(GL, r, apply=True)
    posts = [c["params"] for c in http.sent("POST", "/protected_branches")]
    assert {"name": "main", "push_access_level": 0, "merge_access_level": 40, "allow_force_push": "false"} in posts
    assert {"name": "hotfix/*", "push_access_level": 30, "merge_access_level": 30, "allow_force_push": "false"} in posts
    assert len(http.sent("DELETE", "/protected_branches/main")) == 1                  # alleen de bestaande regel wordt eerst verwijderd
    assert not http.sent("DELETE", "/protected_branches/hotfix%2F%2A")


def test_gitlab_tagbescherming_resource_group_en_legacy_group_variabele(http):
    gl_settings_ok(http, tags=False)
    http.routes = [x for x in http.routes if "resource_groups" not in x[1] and "variables" not in x[1]]
    http.on("GET", "/resource_groups/qlik-writer", 200, {"process_mode": "unordered"})
    http.on("GET", "/groups/7/variables/GITLAB_API_TOKEN", 200, {"key": "GITLAB_API_TOKEN"})
    http.on("POST", "/protected_tags", 201, {})
    http.on("PUT", "/resource_groups/qlik-writer", 200, {})
    r = rep()
    gl().reconcile_settings(GL, r, apply=True)
    assert http.sent("POST", "/protected_tags")[0]["params"] == {"name": "v*", "create_access_level": 40}
    assert http.sent("PUT", "/resource_groups/qlik-writer")[0]["params"] == {"process_mode": "oldest_first"}
    legacy = [f for f in r.findings if "GITLAB_API_TOKEN" in f.message]
    assert legacy and legacy[0].level == "afwijking"                                 # niet automatisch te herstellen


def test_gitlab_bot_token_wordt_als_groepstoken_aangemaakt_en_als_protected_masked_groepsvariabele_gezet(http):
    http.on("GET", "/groups/7/variables/QLIK_BOT_TOKEN", 404, {}).then(200, {"protected": True})
    http.on("POST", "/groups/7/access_tokens", 201, {"token": "glpat-nieuw"})
    http.on("POST", "/groups/7/variables", 201, {})
    http.on("GET", "/groups/7/access_tokens", 200, [])
    http.on("GET", "/projects/42/variables/QLIK_BOT_TOKEN", 404, {})
    r = rep()
    gl().reconcile_bot(GL, r, apply=True)
    tok = http.sent("POST", "/groups/7/access_tokens")[0]["json"]
    assert tok["name"] == "qlik-bot" and tok["scopes"] == ["api", "write_repository"] and tok["access_level"] == 30
    assert datetime.date.fromisoformat(tok["expires_at"]) > datetime.date.today() + datetime.timedelta(days=300)
    var = http.sent("POST", "/groups/7/variables")[0]["json"]
    assert var["key"] == "QLIK_BOT_TOKEN" and var["protected"] is True and var["masked"] is True and var["masked_and_hidden"] is True
    assert not http.sent("POST", "/projects/42/access_tokens")                       # nooit een token per project
    assert r.findings == []


def test_gitlab_bot_token_op_een_tier_zonder_access_tokens_is_een_waarschuwing_met_de_terugval(http):
    http.on("GET", "/groups/7/variables/QLIK_BOT_TOKEN", 404, {})
    http.on("POST", "/groups/7/access_tokens", 403, {"message": "403 Forbidden"})
    r = rep()
    gl().reconcile_bot(GL, r, apply=True)
    assert r.findings[0].level == "waarschuwing" and "servicegebruiker" in r.findings[0].message
    assert not http.sent("POST", "/groups/7/variables")
    r = rep()
    gl().reconcile_bot(GL, r, apply=False)
    assert r.findings[0].level == "afwijking" and "ontbreekt" in r.findings[0].message


def test_gitlab_bot_variabele_moet_protected_zijn_en_een_verlopend_token_geeft_een_waarschuwing(http):
    soon = (datetime.date.today() + datetime.timedelta(days=10)).isoformat()
    http.on("GET", "/groups/7/variables/QLIK_BOT_TOKEN", 200, {"protected": False})
    http.on("GET", "/groups/7/access_tokens", 200, [{"name": "qlik-bot", "active": True, "expires_at": soon}])
    http.on("GET", "/projects/42/variables/QLIK_BOT_TOKEN", 404, {})
    r = rep()
    gl().reconcile_bot(GL, r, apply=True)
    msgs = levels(r)
    assert any(l == "afwijking" and "niet protected" in m for l, m in msgs)
    assert any(l == "waarschuwing" and "verloopt over" in m for l, m in msgs)


def test_gitlab_een_projectvariabele_wint_van_de_groepsvariabele_en_wordt_opgeruimd(http):
    http.on("GET", "/groups/7/variables/QLIK_BOT_TOKEN", 200, {"protected": True})
    http.on("GET", "/groups/7/access_tokens", 200, [])
    http.on("GET", "/projects/42/variables/QLIK_BOT_TOKEN", 200, {"protected": True})
    http.on("DELETE", "/projects/42/variables/QLIK_BOT_TOKEN", 204, {})
    http.on("GET", "/projects/42/access_tokens", 200, [{"id": 9, "name": "qlik-bot", "active": True}])
    http.on("DELETE", "/projects/42/access_tokens/9", 204, {})
    r = rep()
    gl().reconcile_bot(GL, r, apply=False)
    assert r.findings[0].level == "afwijking" and "wint van de groepsvariabele" in r.findings[0].message
    assert not http.sent("DELETE", "/projects/42/variables/QLIK_BOT_TOKEN")          # --check wijzigt niets
    r = rep()
    gl().reconcile_bot(GL, r, apply=True)
    assert http.sent("DELETE", "/projects/42/variables/QLIK_BOT_TOKEN")
    assert http.sent("DELETE", "/projects/42/access_tokens/9")                       # het losse projecttoken ook weg
    assert [f.level for f in r.findings] == []


def test_gitlab_een_persoonlijke_namespace_kent_geen_groepstoken_en_geeft_een_waarschuwing(http):
    solo = Repo("42", "iemand/proj", "main", extra={"namespace_id": 7, "namespace_kind": "user"})
    r = rep()
    gl().reconcile_bot(solo, r, apply=True)
    assert r.findings[0].level == "waarschuwing" and "persoonlijke namespace" in r.findings[0].message
    assert http.calls == []


def test_gitlab_issue_en_oauth_header(http):
    http.on("GET", "/issues", 200, []).then(200, [{"iid": 2, "title": "T", "description": "oud"}])
    http.on("POST", "/issues", 201, {})
    http.on("PUT", "/issues/2", 200, {})
    p = ogl.OnboardGitLab("gloas-oauth", "grp")
    p.upsert_issue(GL, "T", "nieuw")
    p.upsert_issue(GL, "T", None)
    assert http.sent("POST", "/issues")[0]["json"] == {"title": "T", "description": "nieuw"}
    assert http.sent("PUT", "/issues/2")[0]["json"] == {"state_event": "close"}
    assert http.calls[0]["headers"] == {"Authorization": "Bearer gloas-oauth"}
