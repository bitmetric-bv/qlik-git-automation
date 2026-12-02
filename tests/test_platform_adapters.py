"""Plan v4: de GitHub- en GitLab-adapters. HTTP wordt onderschept; getest wordt URL, methode, headers en payload."""

import json
import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from core.platform import PullRequest
from core.platform_github import CHECK_CONTEXT, GitHubPlatform
from core.platform_gitlab import HOLD_PREFIX, GitLabPlatform


class Resp:
    def __init__(self, status, data=None, method="GET", url="", text=None):
        self.status_code = status
        self._data = data
        self.text = text if text is not None else json.dumps(data)
        self.request = type("Req", (), {"method": method, "url": url})()

    def json(self):
        return self._data


class Http:
    """Vervangt requests.request. Antwoorden per (methode, url-eindigt-op); een lijst wordt in volgorde gebruikt."""

    def __init__(self):
        self.calls, self.routes = [], []

    def on(self, method, suffix, status=200, data=None, text=None):
        self.routes.append([method, suffix, [Resp(status, data, method, suffix, text)]])
        return self

    def then(self, status, data=None, text=None):
        self.routes[-1][2].append(Resp(status, data, self.routes[-1][0], self.routes[-1][1], text))
        return self

    def __call__(self, method, url, headers=None, timeout=None, params=None, json=None, **kw):
        self.calls.append({"method": method, "url": url, "headers": headers or {}, "params": params, "json": json})
        for m, suffix, queue in self.routes:
            if m == method and url.endswith(suffix):
                resp = queue.pop(0) if len(queue) > 1 else queue[0]
                resp.request = type("Req", (), {"method": method, "url": url})()
                return resp
        raise AssertionError(f"onverwachte aanroep: {method} {url}")

    def sent(self, method, suffix):
        return [c for c in self.calls if c["method"] == method and c["url"].endswith(suffix)]


@pytest.fixture
def http(monkeypatch):
    h = Http()
    monkeypatch.setattr(requests, "request", h)
    return h


@pytest.fixture
def gh(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "gh-secret")
    monkeypatch.setenv("GITHUB_REPOSITORY", "org/repo")
    return GitHubPlatform()


def make_gl(monkeypatch, bot="glpat-bot-secret", job="job-secret"):
    for k, v in {"QLIK_BOT_TOKEN": bot, "CI_JOB_TOKEN": job, "CI_PROJECT_ID": "42",
                 "CI_PROJECT_PATH": "grp/proj", "CI_API_V4_URL": "https://gl/api/v4",
                 "CI_SERVER_URL": "https://gl"}.items():
        if v:
            monkeypatch.setenv(k, v)
        else:
            monkeypatch.delenv(k, raising=False)
    return GitLabPlatform()


def pr_json(number=7, title="Release v1", body="b", head="dev", base="main", repo="org/repo"):
    return {"number": number, "title": title, "body": body, "head": {"ref": head, "repo": {"full_name": repo}},
            "base": {"ref": base}}


# ── GitHub ──────────────────────────────────────────────────────────────────

def test_github_vindt_een_pr_met_owner_prefix_op_de_head(gh, http):
    http.on("GET", "/repos/org/repo/pulls", 200, [pr_json()])
    pr = gh.find_open_pr("dev", "main")
    assert (pr.number, pr.head, pr.base) == ("7", "dev", "main")
    assert http.calls[0]["params"] == {"state": "open", "head": "org:dev", "base": "main"}
    assert http.calls[0]["headers"]["Authorization"] == "Bearer gh-secret"


def test_github_upsert_maakt_aan_en_patcht_alleen_bij_een_wijziging(gh, http):
    http.on("GET", "/pulls", 200, []).then(200, [pr_json(title="Release v1", body="b")]).then(200, [pr_json(title="Release v1", body="b")])
    http.on("POST", "/pulls", 201, pr_json(title="Release v1", body="b"))
    http.on("PATCH", "/pulls/7", 200, pr_json())

    gh.upsert_pr("dev", "main", "Release v1", "b")
    assert http.sent("POST", "/pulls")[0]["json"] == {"title": "Release v1", "head": "dev", "base": "main", "body": "b"}

    gh.upsert_pr("dev", "main", "Release v1", "b")                             # ongewijzigd
    assert http.sent("PATCH", "/pulls/7") == []
    gh.upsert_pr("dev", "main", "Release v2", "b")                             # titel wijzigt
    assert http.sent("PATCH", "/pulls/7")[0]["json"] == {"title": "Release v2", "body": "b"}


def test_github_upsert_geeft_none_als_er_niets_te_mergen_is(gh, http):
    http.on("GET", "/pulls", 200, [])
    http.on("POST", "/pulls", 422, text='{"errors":[{"message":"No commits between main and dev"}]}')
    assert gh.upsert_pr("dev", "main", "t", "b") is None


def test_github_pr_aanmaken_verboden_geeft_een_melding_met_de_oplossing(gh, http):
    http.on("GET", "/pulls", 200, [])
    http.on("POST", "/pulls", 403, text='{"message":"GitHub Actions is not permitted to create or approve pull requests."}')
    with pytest.raises(RuntimeError, match="Allow GitHub Actions to create and approve"):
        gh.upsert_pr("dev", "main", "t", "b")


def test_github_check_is_een_commit_status_met_vaste_context(gh, http):
    http.on("POST", "/statuses/abc123", 201, {})
    gh.set_check("abc123", False, "x" * 300)
    body = http.calls[0]["json"]
    assert body["context"] == CHECK_CONTEXT == "qlik-stamp" and body["state"] == "failure"
    assert len(body["description"]) == 140
    gh.set_check("abc123", True, "ok")
    assert http.calls[1]["json"]["state"] == "success"


def test_github_release_exists_en_idempotente_create(gh, http):
    http.on("GET", "/releases/tags/v1", 404, {})
    assert gh.release_exists("v1") is False
    http.routes.clear()
    http.on("POST", "/releases", 422, text='{"errors":[{"code":"already_exists"}]}')
    http.on("GET", "/releases/tags/v1", 200, {"html_url": "https://gh/rel/v1"})
    assert gh.create_release("v1", "Release v1", "notes", "sha1") == "https://gh/rel/v1"
    assert http.sent("POST", "/releases")[0]["json"]["target_commitish"] == "sha1"


def test_github_deployment_gebruikt_de_sha_en_slaat_de_statuscontrole_over(gh, http):
    http.on("POST", "/deployments", 201, {"id": 5})
    http.on("POST", "/deployments/5/statuses", 201, {})
    gh.create_deployment("qa", "deadbeef", "v1.3.0", "failure", rollback=True)
    dep = http.sent("POST", "/deployments")[0]["json"]
    assert dep["ref"] == "deadbeef" and dep["required_contexts"] == [] and dep["auto_merge"] is False
    assert dep["payload"] == {"tag": "v1.3.0", "rollback": True}
    assert http.sent("POST", "/deployments/5/statuses")[0]["json"] == {"state": "failure"}


def test_github_deployments_nieuwste_eerst_met_de_laatste_status(gh, http):
    http.on("GET", "/repos/org/repo/deployments", 200, [
        {"id": 1, "sha": "old", "created_at": "2026-01-01", "ref": "old"},
        {"id": 2, "sha": "new", "created_at": "2026-02-01", "ref": "new"},
    ])
    http.on("GET", "/deployments/1/statuses", 200, [{"state": "success"}])
    http.on("GET", "/deployments/2/statuses", 200, [{"state": "error"}])
    deps = gh.deployments("qa")
    assert [(d.sha, d.status) for d in deps] == [("new", "failure"), ("old", "success")]


def test_github_onverwachte_status_geeft_een_duidelijke_fout(gh, http):
    http.on("GET", "/releases/tags/v1", 500, {"message": "kapot"})
    with pytest.raises(RuntimeError, match="500"):
        gh.release_exists("v1")


# ── GitLab ──────────────────────────────────────────────────────────────────

def mr_json(iid=3, title="Release v1", desc="b", source="dev", target="main"):
    return {"iid": iid, "title": title, "description": desc, "source_branch": source, "target_branch": target}


def test_gitlab_lezen_gebruikt_de_job_token_en_mr_acties_het_bot_token(monkeypatch, http):
    gl = make_gl(monkeypatch)
    http.on("GET", "/projects/42/releases/v1", 404, {})
    http.on("GET", "/merge_requests", 200, [])
    http.on("POST", "/merge_requests", 201, mr_json())
    gl.release_exists("v1")
    gl.upsert_pr("dev", "main", "Release v1", "b")
    assert http.sent("GET", "/releases/v1")[0]["headers"] == {"JOB-TOKEN": "job-secret"}
    assert http.sent("POST", "/merge_requests")[0]["headers"] == {"PRIVATE-TOKEN": "glpat-bot-secret"}


def test_gitlab_zonder_job_token_doet_het_bot_token_alles_en_zonder_bot_falen_mr_acties(monkeypatch, http):
    gl = make_gl(monkeypatch, job="")
    http.on("GET", "/projects/42/releases/v1", 404, {})
    gl.release_exists("v1")
    assert http.calls[0]["headers"] == {"PRIVATE-TOKEN": "glpat-bot-secret"}

    gl2 = make_gl(monkeypatch, bot="")
    http.on("GET", "/merge_requests", 200, [])
    with pytest.raises(RuntimeError, match="QLIK_BOT_TOKEN"):
        gl2.upsert_pr("dev", "main", "t", "b")


def test_gitlab_upsert_behoudt_hold_en_menselijke_draft(monkeypatch, http):
    gl = make_gl(monkeypatch)
    http.on("GET", "/merge_requests", 200, [mr_json(title=HOLD_PREFIX + "Release v1")])
    http.on("PUT", "/merge_requests/3", 200, mr_json())
    pr = gl.upsert_pr("dev", "main", "Release v2", "b")
    assert http.sent("PUT", "/merge_requests/3")[0]["json"]["title"] == HOLD_PREFIX + "Release v2" and pr.hold

    http.routes.clear(), http.calls.clear()
    http.on("GET", "/merge_requests", 200, [mr_json(title="Draft: wip Release v1")])
    http.on("PUT", "/merge_requests/3", 200, mr_json())
    gl.upsert_pr("dev", "main", "Release v2", "b")
    assert http.sent("PUT", "/merge_requests/3")[0]["json"]["title"] == "Draft: Release v2"


def test_gitlab_aanmaken_laat_dev_na_de_merge_bestaan_en_409_is_niets_te_mergen(monkeypatch, http):
    gl = make_gl(monkeypatch)
    http.on("GET", "/merge_requests", 200, [])
    http.on("POST", "/merge_requests", 409, {"message": "No changes"})
    assert gl.upsert_pr("dev", "main", "t", "b") is None
    assert http.sent("POST", "/merge_requests")[0]["json"]["remove_source_branch"] is False


def test_gitlab_hold_zet_en_verwijdert_alleen_de_eigen_prefix(monkeypatch, http):
    gl = make_gl(monkeypatch)
    http.on("PUT", "/merge_requests/3", 200, mr_json())
    pr = PullRequest("3", "dev", "main", "Release v1", "")
    assert gl.set_hold(pr, True) and pr.title == HOLD_PREFIX + "Release v1" and pr.hold
    assert http.calls[-1]["json"] == {"title": HOLD_PREFIX + "Release v1"}
    assert gl.set_hold(pr, True) is False                                      # al gedaan
    assert gl.set_hold(pr, False) and pr.title == "Release v1" and not pr.hold

    n = len(http.calls)
    human = PullRequest("3", "dev", "main", "Draft: wip", "")
    assert gl.set_hold(human, True) is False and gl.set_hold(human, False) is False
    assert len(http.calls) == n                                                # een Draft van een mens blijft ongemoeid


def test_gitlab_push_tag_maakt_tag_en_release_via_de_releases_api(monkeypatch, http):
    gl = make_gl(monkeypatch)
    http.on("GET", "/releases/v1", 404, {})
    http.on("POST", "/releases", 201, {})
    assert gl.push_tag("v1", "sha1", "Release v1", "notes") is True
    assert http.sent("POST", "/releases")[0]["json"] == {
        "tag_name": "v1", "ref": "sha1", "name": "Release v1", "description": "notes"}

    http.routes.clear(), http.calls.clear()
    http.on("GET", "/releases/v1", 200, {})
    assert gl.push_tag("v1", "sha1", "m", "n") is True and http.sent("POST", "/releases") == []   # idempotent

    http.routes.clear()
    http.on("GET", "/releases/v1", 404, {})
    http.on("POST", "/releases", 403, {"message": "tag protected"})
    assert gl.push_tag("v1", "sha1", "m", "n") is False


def test_gitlab_deployments_mappen_failed_naar_failure(monkeypatch, http):
    gl = make_gl(monkeypatch)
    http.on("GET", "/deployments", 200, [{"sha": "b", "status": "failed", "ref": "v2", "created_at": "2"},
                                         {"sha": "a", "status": "success", "ref": "v1", "created_at": "1"}])
    assert [(d.sha, d.status) for d in gl.deployments("qa")] == [("b", "failure"), ("a", "success")]
    http.on("POST", "/deployments", 201, {})
    gl.create_deployment("qa", "sha9", "v3", "failure", rollback=False)
    assert http.sent("POST", "/deployments")[0]["json"] == {
        "environment": "qa", "sha": "sha9", "ref": "v3", "tag": True, "status": "failed"}


def test_gitlab_push_remote_gebruikt_het_bot_token_en_valt_terug_op_de_job_token(monkeypatch):
    assert make_gl(monkeypatch)._remote() == "https://oauth2:glpat-bot-secret@gl/grp/proj.git"
    assert make_gl(monkeypatch, bot="")._remote() == "https://gitlab-ci-token:job-secret@gl/grp/proj.git"


def test_gitlab_oauth_en_glpat_gebruiken_de_juiste_header(monkeypatch, http):
    http.on("POST", "/merge_requests", 201, mr_json())
    http.on("GET", "/merge_requests", 200, [])
    make_gl(monkeypatch, bot="gloas-oauth", job="").upsert_pr("dev", "main", "t", "b")
    assert http.sent("POST", "/merge_requests")[0]["headers"] == {"Authorization": "Bearer gloas-oauth"}
    http.calls.clear()
    make_gl(monkeypatch, bot="glpat-abc", job="").upsert_pr("dev", "main", "t", "b")
    assert http.sent("POST", "/merge_requests")[0]["headers"] == {"PRIVATE-TOKEN": "glpat-abc"}
