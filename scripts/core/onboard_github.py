"""onboard_github.py – onboarding en driftcontrole voor GitHub-organisaties (plan v4, B.7).

Instellingen volgens het plan:
- repo: alleen merge-commits (titel + beschrijving), squash en rebase uit, bronbranch blijft bestaan
- main: PR met 1 goedkeuring, verouderde goedkeuringen vervallen, ``strict`` en de check ``qlik-stamp`` gepind op de
  Actions-App, admins niet uitgezonderd, geen force-push of verwijdering, GEEN lineaire historie (die verbiedt merge-commits)
- dev: niet verwijderbaar en geen force-push, geen PR-verplichting (de CI schrijft er rechtstreeks naar)
- tags ``v*``: aanpassen en verwijderen verboden (aanmaken niet: ``GITHUB_TOKEN`` kan geen bypass-actor zijn)
- Actions mogen PR's aanmaken (de stempel maakt de release-PR aan)

Wat een abonnement niet toelaat (branch protection en rulesets op private repo's vragen Pro/Team) is geen fout maar een
waarschuwing "niet af te dwingen".
"""

from __future__ import annotations

import base64
import os
import re

import requests

from .onboarding import OnboardPlatform, PlanLimit, Repo, RepoReport, reconcile

API = "https://api.github.com"
QLIK_MARKER = "%gitoqlok_repo%"
CHECK_CONTEXT = "qlik-stamp"
# Het id van de GitHub Actions-App is in de sandbox gemeten (de commit-status van GITHUB_TOKEN is eraan toegekend), het staat niet in de docs.
DEFAULT_ACTIONS_APP_ID = 15368
RULESET_NAME = "qlik-release-tags"

REPO_SETTINGS = {
    "allow_merge_commit": True, "allow_squash_merge": False, "allow_rebase_merge": False,
    "merge_commit_title": "PR_TITLE", "merge_commit_message": "PR_BODY", "delete_branch_on_merge": False,
}


def main_protection(app_id: int) -> dict:
    return {
        "required_status_checks": {"strict": True, "checks": [{"context": CHECK_CONTEXT, "app_id": app_id}]},
        "enforce_admins": True,
        "required_pull_request_reviews": {
            "required_approving_review_count": 1, "dismiss_stale_reviews": True, "require_last_push_approval": False,
        },
        "restrictions": None,
        "required_linear_history": False,
        "allow_force_pushes": False,
        "allow_deletions": False,
    }


# strict = "Require branches to be up to date before merging": een feature-PR moet de huidige dev
# bevatten. Zonder checks erbij is dat de enige eis. GitLab kent die knop niet en doet het met de
# job qlik_uptodate.
DEV_PROTECTION = {
    "required_status_checks": {"strict": True, "checks": []},
    "enforce_admins": False, "required_pull_request_reviews": None,
    "restrictions": None, "allow_force_pushes": False, "allow_deletions": False,
}


def protection_matches(actual: dict, desired: dict) -> bool:
    def flag(key):
        return bool((actual.get(key) or {}).get("enabled"))

    if flag("allow_force_pushes") or flag("allow_deletions") or flag("required_linear_history"):
        return False
    want_checks = desired["required_status_checks"]
    got_checks = actual.get("required_status_checks")
    if bool(want_checks) != bool(got_checks):
        return False
    if want_checks:
        pairs = {(c.get("context"), c.get("app_id")) for c in got_checks.get("checks") or []}
        if not got_checks.get("strict") or pairs != {(c["context"], c["app_id"]) for c in want_checks["checks"]}:
            return False
    if flag("enforce_admins") != desired["enforce_admins"]:
        return False
    want_reviews = desired["required_pull_request_reviews"]
    got_reviews = actual.get("required_pull_request_reviews")
    if bool(want_reviews) != bool(got_reviews):
        return False
    if want_reviews:
        if got_reviews.get("required_approving_review_count", 0) < 1 or not got_reviews.get("dismiss_stale_reviews"):
            return False
    return True


class OnboardGitHub(OnboardPlatform):
    name = "github"

    def __init__(self, token: str, orgs: list[str], app_id: int = DEFAULT_ACTIONS_APP_ID):
        self.orgs = orgs
        self.app_id = app_id
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
        self._shas: dict[tuple, str] = {}

    @classmethod
    def from_env(cls) -> "OnboardGitHub":
        orgs = [o.strip() for o in os.environ.get("TARGET_ORGS", os.environ.get("ORG_NAME", "")).split(",") if o.strip()]
        return cls(os.environ["GH_TOKEN"], orgs, int(os.environ.get("GITHUB_ACTIONS_APP_ID", DEFAULT_ACTIONS_APP_ID)))

    def _http(self, method: str, path: str, **kw) -> requests.Response:
        return requests.request(method, f"{API}{path}", headers=self.headers, timeout=30, **kw)

    def _ok(self, resp: requests.Response, *codes: int) -> requests.Response:
        if resp.status_code in codes:
            return resp
        if resp.status_code in (403, 404) and "upgrade" in resp.text.lower():
            raise PlanLimit("vraagt GitHub Pro/Team (of een publieke repo)")
        raise RuntimeError(f"{resp.request.method} {resp.request.url} gaf {resp.status_code}: {resp.text[:200]}")

    # ── ontdekken ──
    def list_repos(self) -> list[Repo]:
        repos = []
        for org in self.orgs:
            page = 1
            while True:
                batch = self._ok(self._http("GET", f"/orgs/{org}/repos", params={"per_page": 100, "page": page, "type": "all"}), 200).json()
                if not batch:
                    break
                for d in batch:
                    if QLIK_MARKER in (d.get("description") or "") and not d.get("archived"):
                        branch = d.get("default_branch") or "main"
                        repos.append(Repo(d["full_name"], d["full_name"], branch, branch,
                                          d.get("description") or "", bool(d.get("private"))))
                page += 1
        return repos

    # ── bestanden en branches ──
    def get_file(self, repo: Repo, path: str, ref: str) -> str | None:
        resp = self._http("GET", f"/repos/{repo.id}/contents/{path}", params={"ref": ref})
        if resp.status_code == 404:
            return None
        data = self._ok(resp, 200).json()
        self._shas[(repo.id, path, ref)] = data["sha"]
        return base64.b64decode(data["content"]).decode("utf-8")

    def _sha(self, repo: Repo, path: str, ref: str) -> str | None:
        if (repo.id, path, ref) not in self._shas:
            self.get_file(repo, path, ref)
        return self._shas.get((repo.id, path, ref))

    def put_file(self, repo: Repo, path: str, content: str, branch: str, message: str) -> None:
        body = {"message": message, "content": base64.b64encode(content.encode("utf-8")).decode(), "branch": branch}
        sha = self._sha(repo, path, branch)
        if sha:
            body["sha"] = sha
        data = self._ok(self._http("PUT", f"/repos/{repo.id}/contents/{path}", json=body), 200, 201).json()
        self._shas[(repo.id, path, branch)] = data["content"]["sha"]

    def delete_file(self, repo: Repo, path: str, branch: str, message: str) -> None:
        self._ok(self._http("DELETE", f"/repos/{repo.id}/contents/{path}",
                            json={"message": message, "sha": self._sha(repo, path, branch), "branch": branch}), 200)

    def branch_exists(self, repo: Repo, branch: str) -> bool:
        return self._http("GET", f"/repos/{repo.id}/git/ref/heads/{branch}").status_code == 200

    def _tip(self, repo: Repo, branch: str) -> str:
        return self._ok(self._http("GET", f"/repos/{repo.id}/git/ref/heads/{branch}"), 200).json()["object"]["sha"]

    def create_branch(self, repo: Repo, branch: str, source: str) -> None:
        self._ok(self._http("POST", f"/repos/{repo.id}/git/refs",
                            json={"ref": f"refs/heads/{branch}", "sha": self._tip(repo, source)}), 201)

    def merge_into(self, repo: Repo, base: str, head: str, message: str) -> str:
        resp = self._http("POST", f"/repos/{repo.id}/merges", json={"base": base, "head": head, "commit_message": message})
        if resp.status_code == 409:
            return "conflict"
        self._ok(resp, 201, 204)
        return "uptodate" if resp.status_code == 204 else "merged"

    def contains(self, repo: Repo, base: str, head: str) -> bool:
        data = self._ok(self._http("GET", f"/repos/{repo.id}/compare/{base}...{head}"), 200).json()
        return data["ahead_by"] == 0

    def has_version_tag(self, repo: Repo) -> bool:
        tags = self._ok(self._http("GET", f"/repos/{repo.id}/tags", params={"per_page": 100}), 200).json()
        return any(re.fullmatch(r"v\d+\.\d+\.\d+", t["name"]) for t in tags)

    def create_tag(self, repo: Repo, tag: str, branch: str) -> None:
        self._ok(self._http("POST", f"/repos/{repo.id}/git/refs",
                            json={"ref": f"refs/tags/{tag}", "sha": self._tip(repo, branch)}), 201)

    # ── instellingen ──
    def reconcile_settings(self, repo: Repo, report: RepoReport, apply: bool) -> None:
        actual = self._ok(self._http("GET", f"/repos/{repo.id}"), 200).json()
        diff = {k: (actual.get(k), v) for k, v in REPO_SETTINGS.items() if actual.get(k) != v}
        if diff:
            what = ", ".join(f"{k}={a} (verwacht {v})" for k, (a, v) in diff.items())
            reconcile(report, apply, f"repo-instellingen: {what}",
                      lambda: self._ok(self._http("PATCH", f"/repos/{repo.id}", json=REPO_SETTINGS), 200))

        perms = self._ok(self._http("GET", f"/repos/{repo.id}/actions/permissions/workflow"), 200).json()
        if not perms.get("can_approve_pull_request_reviews"):
            reconcile(report, apply, "GitHub Actions mag geen pull requests aanmaken (de stempel maakt de release-PR aan)",
                      lambda: self._ok(self._http("PUT", f"/repos/{repo.id}/actions/permissions/workflow", json={
                          "default_workflow_permissions": perms.get("default_workflow_permissions", "read"),
                          "can_approve_pull_request_reviews": True}), 204))

        default = repo.main_branch
        self._protect(repo, report, apply, default, main_protection(self.app_id))
        if self.branch_exists(repo, "dev"):
            self._protect(repo, report, apply, "dev", DEV_PROTECTION)
        self._tag_ruleset(repo, report, apply)

    def set_default_branch(self, repo: Repo, branch: str) -> None:
        self._ok(self._http("PATCH", f"/repos/{repo.id}", json={"default_branch": branch}), 200)

    def _protect(self, repo: Repo, report: RepoReport, apply: bool, branch: str, desired: dict) -> None:
        resp = self._http("GET", f"/repos/{repo.id}/branches/{branch}/protection")
        if resp.status_code == 403 and "upgrade" in resp.text.lower():
            report.finding("waarschuwing", f"branch protection op {branch}: niet af te dwingen (vraagt GitHub Pro/Team of een publieke repo)")
            return
        if resp.status_code == 200 and protection_matches(resp.json(), desired):
            return
        reconcile(report, apply, f"branch protection op {branch} ontbreekt of wijkt af",
                  lambda: self._ok(self._http("PUT", f"/repos/{repo.id}/branches/{branch}/protection", json=desired), 200))

    def _tag_ruleset(self, repo: Repo, report: RepoReport, apply: bool) -> None:
        desired = {
            "name": RULESET_NAME, "target": "tag", "enforcement": "active",
            "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
            "rules": [{"type": "update"}, {"type": "deletion"}],
        }
        resp = self._http("GET", f"/repos/{repo.id}/rulesets")
        if resp.status_code == 403 and "upgrade" in resp.text.lower():
            report.finding("waarschuwing", "tagbescherming voor v*: niet af te dwingen (vraagt GitHub Pro/Team of een publieke repo)")
            return
        existing = None
        if resp.status_code == 200:
            existing = next((r for r in resp.json() if r["name"] == RULESET_NAME), None)
            if existing:
                full = self._ok(self._http("GET", f"/repos/{repo.id}/rulesets/{existing['id']}"), 200).json()
                rules = sorted(r["type"] for r in full.get("rules", []))
                if full.get("enforcement") == "active" and rules == ["deletion", "update"] \
                        and full.get("conditions", {}).get("ref_name", {}).get("include") == ["refs/tags/v*"]:
                    return

        def fix():
            if existing:
                self._ok(self._http("PUT", f"/repos/{repo.id}/rulesets/{existing['id']}", json=desired), 200)
            else:
                self._ok(self._http("POST", f"/repos/{repo.id}/rulesets", json=desired), 201)

        reconcile(report, apply, "tagbescherming voor v* (aanpassen en verwijderen verboden) ontbreekt", fix)

    def reconcile_bot(self, repo: Repo, report: RepoReport, apply: bool) -> None:
        """GitHub gebruikt GITHUB_TOKEN: er is geen aparte identiteit om in te richten."""

    # ── issues ──
    def upsert_issue(self, repo: Repo, title: str, body: str | None) -> None:
        issues = self._ok(self._http("GET", f"/repos/{repo.id}/issues", params={"state": "open", "per_page": 100}), 200).json()
        existing = next((i for i in issues if i["title"] == title and "pull_request" not in i), None)
        if body is None:
            if existing:
                self._ok(self._http("PATCH", f"/repos/{repo.id}/issues/{existing['number']}", json={"state": "closed"}), 200)
        elif existing:
            if existing.get("body") != body:
                self._ok(self._http("PATCH", f"/repos/{repo.id}/issues/{existing['number']}", json={"body": body}), 200)
        else:
            self._ok(self._http("POST", f"/repos/{repo.id}/issues", json={"title": title, "body": body}), 201)
