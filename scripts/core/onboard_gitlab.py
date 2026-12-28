"""onboard_gitlab.py – onboarding en driftcontrole voor GitLab-groepen (plan v4, B.7).

Instellingen volgens het plan:
- project: alleen merge-commits (titel + beschrijving), "Pipelines must succeed", job-token-push toegestaan,
  protected variabelen NIET beschikbaar in MR-pipelines (de standaard is aan, gemeten), volledige clone
- branches: main (push niemand, merge Maintainers), dev en hotfix/* (Developers en Maintainers, geen force-push)
- tags v*: aanmaken door Maintainers
- resource group ``qlik-writer`` met ``oldest_first``
- bot: een group access token (rol Developer) als protected + masked groepsvariabele ``QLIK_BOT_TOKEN``

Een groepstoken, niet een token per project: de bot van een project access token is alleen lid van zijn
eigen project en kan de automation-repo dus niet lezen. ``include: project:`` wordt opgelost met de
rechten van wie de pipeline start, dus met zo'n token faalt elke pipeline die de bot zelf start (de
stempel op dev, de release-MR) al vóór de eerste job. De bot van een groepstoken is groepslid en leest
de automation-repo in dezelfde groep wel.

Een group access token vraagt op GitLab.com Premium; zonder dat is het een waarschuwing met de terugval
(een servicegebruiker met een personal access token), geen fout.
"""

from __future__ import annotations

import base64
import datetime
import os
import re
import time
from urllib.parse import quote

import requests

from .onboarding import OnboardPlatform, PlanLimit, Repo, RepoReport, reconcile

QLIK_MARKER = "%gitoqlok_repo%"
BOT_NAME = "qlik-bot"
BOT_VARIABLE = "QLIK_BOT_TOKEN"
LEGACY_VARIABLE = "GITLAB_API_TOKEN"
RESOURCE_GROUP = "qlik-writer"
TOKEN_VALID_DAYS = 365
TOKEN_WARN_DAYS = 30

PROJECT_SETTINGS = {
    "merge_method": "merge",
    "squash_option": "never",
    "merge_commit_template": "%{title}\n\n%{description}",
    "remove_source_branch_after_merge": False,
    "only_allow_merge_if_pipeline_succeeds": True,
    "ci_push_repository_for_job_token_allowed": True,
    "protect_merge_request_pipelines": False,
    "ci_default_git_depth": 0,
}


def branch_rules(main_branch: str) -> list[tuple[str, int, int]]:
    """(naam, push-niveau, merge-niveau): 0 = niemand, 30 = Developer, 40 = Maintainer."""
    return [(main_branch, 0, 40), ("dev", 30, 30), ("hotfix/*", 30, 30)]


class OnboardGitLab(OnboardPlatform):
    name = "gitlab"

    def __init__(self, token: str, group: str, api: str = "https://gitlab.com/api/v4", poll_seconds: float = 5):
        self.group = group
        self.api = api
        self.poll_seconds = poll_seconds
        self.headers = {"PRIVATE-TOKEN": token} if token.startswith("glpat-") else {"Authorization": f"Bearer {token}"}

    @classmethod
    def from_env(cls) -> "OnboardGitLab":
        return cls(os.environ["GITLAB_API_TOKEN"], os.environ["GROUP_ID"],
                   os.environ.get("CI_API_V4_URL", "https://gitlab.com/api/v4"))

    def _http(self, method: str, path: str, **kw) -> requests.Response:
        return requests.request(method, f"{self.api}{path}", headers=self.headers, timeout=30, **kw)

    def _ok(self, resp: requests.Response, *codes: int) -> requests.Response:
        if resp.status_code not in codes:
            raise RuntimeError(f"{resp.request.method} {resp.request.url} gaf {resp.status_code}: {resp.text[:200]}")
        return resp

    # ── ontdekken ──
    def list_repos(self) -> list[Repo]:
        repos, page = [], 1
        path = f"/groups/{quote(str(self.group), safe='')}/projects"
        while True:
            resp = self._http("GET", path, params={"include_subgroups": "true", "per_page": 100, "page": page, "archived": "false"})
            if resp.status_code == 404 and page == 1 and path.startswith("/groups/"):
                path = f"/users/{quote(str(self.group), safe='')}/projects"           # een persoonlijke namespace, geen groep
                continue
            batch = self._ok(resp, 200).json()
            if not batch:
                break
            for d in batch:
                if QLIK_MARKER in (d.get("description") or ""):
                    branch = d.get("default_branch") or "main"
                    repos.append(Repo(str(d["id"]), d["path_with_namespace"], branch, branch,
                                      d.get("description") or "", d.get("visibility") != "public",
                                      {"namespace_id": d["namespace"]["id"], "namespace_kind": d["namespace"]["kind"]}))
            page += 1
        return repos

    # ── bestanden en branches ──
    def _file_url(self, repo: Repo, path: str) -> str:
        return f"/projects/{repo.id}/repository/files/{quote(path, safe='')}"

    def get_file(self, repo: Repo, path: str, ref: str) -> str | None:
        resp = self._http("GET", self._file_url(repo, path), params={"ref": ref})
        if resp.status_code == 404:
            return None
        return base64.b64decode(self._ok(resp, 200).json()["content"]).decode("utf-8")

    def put_file(self, repo: Repo, path: str, content: str, branch: str, message: str) -> None:
        method = "PUT" if self.get_file(repo, path, branch) is not None else "POST"
        self._ok(self._http(method, self._file_url(repo, path),
                            json={"branch": branch, "content": content, "commit_message": message}), 200, 201)

    def delete_file(self, repo: Repo, path: str, branch: str, message: str) -> None:
        self._ok(self._http("DELETE", self._file_url(repo, path), params={"branch": branch, "commit_message": message}), 204)

    def branch_exists(self, repo: Repo, branch: str) -> bool:
        return self._http("GET", f"/projects/{repo.id}/repository/branches/{quote(branch, safe='')}").status_code == 200

    def create_branch(self, repo: Repo, branch: str, source: str) -> None:
        self._ok(self._http("POST", f"/projects/{repo.id}/repository/branches", params={"branch": branch, "ref": source}), 201)

    def merge_into(self, repo: Repo, base: str, head: str, message: str) -> str:
        """GitLab heeft geen branch-merge-API: een tijdelijke MR, gemerged zodra GitLab hem mergeable vindt."""
        resp = self._http("POST", f"/projects/{repo.id}/merge_requests", json={
            "source_branch": head, "target_branch": base, "title": message, "remove_source_branch": False})
        if resp.status_code == 409:
            return "uptodate"
        iid = self._ok(resp, 201).json()["iid"]
        mr_url = f"/projects/{repo.id}/merge_requests/{iid}"
        for _ in range(60):
            status = self._ok(self._http("GET", mr_url), 200).json().get("detailed_merge_status")
            if status == "mergeable":
                if self._http("PUT", f"{mr_url}/merge").status_code == 200:
                    return "merged"
                break
            if status in ("conflict", "broken_status", "cannot_be_merged"):
                break
            time.sleep(self.poll_seconds)
        self._http("PUT", mr_url, json={"state_event": "close"})
        return "conflict"

    def contains(self, repo: Repo, base: str, head: str) -> bool:
        data = self._ok(self._http("GET", f"/projects/{repo.id}/repository/compare", params={"from": base, "to": head}), 200).json()
        return not data.get("commits")

    def has_version_tag(self, repo: Repo) -> bool:
        tags = self._ok(self._http("GET", f"/projects/{repo.id}/repository/tags", params={"per_page": 100, "search": "^v"}), 200).json()
        return any(re.fullmatch(r"v\d+\.\d+\.\d+", t["name"]) for t in tags)

    def create_tag(self, repo: Repo, tag: str, branch: str) -> None:
        self._ok(self._http("POST", f"/projects/{repo.id}/repository/tags", params={"tag_name": tag, "ref": branch}), 201)

    # ── instellingen ──
    def reconcile_settings(self, repo: Repo, report: RepoReport, apply: bool) -> None:
        pid = repo.id
        project = self._ok(self._http("GET", f"/projects/{pid}"), 200).json()
        diff = {k: (project.get(k), v) for k, v in PROJECT_SETTINGS.items() if project.get(k) != v}
        if diff:
            what = ", ".join(f"{k}={a} (verwacht {v})" for k, (a, v) in diff.items())
            reconcile(report, apply, f"projectinstellingen: {what}",
                      lambda: self._ok(self._http("PUT", f"/projects/{pid}", json=PROJECT_SETTINGS), 200))

        existing = {p["name"]: p for p in self._ok(self._http("GET", f"/projects/{pid}/protected_branches"), 200).json()}
        for name, push, merge in branch_rules(repo.main_branch):
            actual = existing.get(name)
            if actual and [a["access_level"] for a in actual["push_access_levels"]] == [push] \
                    and [a["access_level"] for a in actual["merge_access_levels"]] == [merge] and not actual.get("allow_force_push"):
                continue
            reconcile(report, apply, f"branch protection op {name} ontbreekt of wijkt af (push {push}, merge {merge})",
                      lambda n=name, ps=push, mg=merge, had=bool(actual): self._protect_branch(pid, n, ps, mg, had))

        tags = {t["name"]: t for t in self._ok(self._http("GET", f"/projects/{pid}/protected_tags"), 200).json()}
        tag = tags.get("v*")
        if not (tag and [a["access_level"] for a in tag["create_access_levels"]] == [40]):
            reconcile(report, apply, "tagbescherming voor v* (aanmaken door Maintainers) ontbreekt of wijkt af",
                      lambda: self._protect_tag(pid, bool(tag)))

        group = self._http("GET", f"/projects/{pid}/resource_groups/{RESOURCE_GROUP}")
        if group.status_code == 404:
            report.finding("info", f"resource group {RESOURCE_GROUP} bestaat nog niet (ontstaat bij de eerste stempel); de volgende scan zet process_mode")
        elif group.status_code == 200 and group.json().get("process_mode") != "oldest_first":
            reconcile(report, apply, f"resource group {RESOURCE_GROUP}: process_mode is niet oldest_first",
                      lambda: self._ok(self._http("PUT", f"/projects/{pid}/resource_groups/{RESOURCE_GROUP}",
                                                  params={"process_mode": "oldest_first"}), 200))

        if repo.extra.get("namespace_kind") == "group":
            legacy = self._http("GET", f"/groups/{repo.extra['namespace_id']}/variables/{LEGACY_VARIABLE}")
            if legacy.status_code == 200:
                report.finding("afwijking", f"de group-variabele {LEGACY_VARIABLE} bestaat: een brede token die in elke feature-pipeline beschikbaar is; "
                                            f"verwijder hem (de onboarding gebruikt hem alleen als projectvariabele in de automation-repo)")

    def set_default_branch(self, repo: Repo, branch: str) -> None:
        self._ok(self._http("PUT", f"/projects/{repo.id}", json={"default_branch": branch}), 200)

    def _protect_branch(self, pid: str, name: str, push: int, merge: int, existed: bool) -> None:
        enc = quote(name, safe="").replace("*", "%2A")
        if existed:
            self._http("DELETE", f"/projects/{pid}/protected_branches/{enc}")
        self._ok(self._http("POST", f"/projects/{pid}/protected_branches", params={
            "name": name, "push_access_level": push, "merge_access_level": merge, "allow_force_push": "false"}), 200, 201)

    def _protect_tag(self, pid: str, existed: bool) -> None:
        if existed:
            self._http("DELETE", f"/projects/{pid}/protected_tags/v%2A")
        self._ok(self._http("POST", f"/projects/{pid}/protected_tags", params={"name": "v*", "create_access_level": 40}), 200, 201)

    # ── het bot-token ──
    def reconcile_bot(self, repo: Repo, report: RepoReport, apply: bool) -> None:
        """Eén groepstoken voor de hele groep (zie de moduledocstring), geen token per project."""
        pid = repo.id
        if repo.extra.get("namespace_kind") != "group":
            report.finding("waarschuwing", f"{repo.name} staat in een persoonlijke namespace: daar bestaat geen groepstoken. "
                                           f"Zet {BOT_VARIABLE} handmatig (protected + masked) met een personal access token van een "
                                           f"gebruiker die ook de automation-repo kan lezen; anders faalt elke pipeline die de bot start.")
            return
        gid = repo.extra["namespace_id"]

        var = self._http("GET", f"/groups/{gid}/variables/{BOT_VARIABLE}")
        if var.status_code != 200:
            reconcile(report, apply, f"groepsvariabele {BOT_VARIABLE} ontbreekt (nodig voor MR-acties en pushes met pipeline)",
                      lambda: self._create_group_bot(gid))
            var = self._http("GET", f"/groups/{gid}/variables/{BOT_VARIABLE}")
        if var.status_code != 200:
            return                                                      # aanmaken lukte niet; al gemeld

        if not var.json().get("protected"):
            report.finding("afwijking", f"de groepsvariabele {BOT_VARIABLE} is niet protected: dan is hij ook in feature-pipelines beschikbaar")
        tokens = self._http("GET", f"/groups/{gid}/access_tokens")
        if tokens.status_code == 200:
            for t in tokens.json():
                if t.get("name") == BOT_NAME and t.get("active") and t.get("expires_at"):
                    left = (datetime.date.fromisoformat(t["expires_at"]) - datetime.date.today()).days
                    if left <= TOKEN_WARN_DAYS:
                        report.finding("waarschuwing", f"het {BOT_NAME}-groepstoken verloopt over {left} dagen ({t['expires_at']}): "
                                                       f"vernieuw het (roteren is nog niet geautomatiseerd)")

        # Een projectvariabele wint van de groepsvariabele. Liet een eerdere onboarding er een achter, dan
        # zou de pipeline opnieuw met de projectbot draaien en op de include stuklopen.
        if self._http("GET", f"/projects/{pid}/variables/{BOT_VARIABLE}").status_code == 200:
            reconcile(report, apply, f"{BOT_VARIABLE} staat ook als projectvariabele: die wint van de groepsvariabele, "
                                     f"en de projectbot kan de automation-repo niet lezen",
                      lambda: self._drop_project_bot(pid))

    def _create_group_bot(self, gid: str) -> None:
        expires = (datetime.date.today() + datetime.timedelta(days=TOKEN_VALID_DAYS)).isoformat()
        resp = self._http("POST", f"/groups/{gid}/access_tokens", json={
            "name": BOT_NAME, "scopes": ["api", "write_repository"], "access_level": 30, "expires_at": expires})
        if resp.status_code in (400, 401, 403, 404):                    # 400 tijdens een trial, ook als Owner
            raise PlanLimit("group access tokens zijn hier niet beschikbaar (GitLab.com vraagt Premium, en tijdens een "
                            "trial kan het sowieso niet): zet "
                            f"{BOT_VARIABLE} handmatig als groepsvariabele met een personal access token van een "
                            "servicegebruiker die lid is van de groep (rol Developer, protected + masked)")
        secret = self._ok(resp, 201).json()["token"]
        body = {"key": BOT_VARIABLE, "value": secret, "protected": True, "masked": True}
        made = self._http("POST", f"/groups/{gid}/variables", json={**body, "masked_and_hidden": True})
        if made.status_code not in (200, 201):                          # oudere GitLab: geen "hidden"
            self._ok(self._http("POST", f"/groups/{gid}/variables", json=body), 200, 201)

    def _drop_project_bot(self, pid: str) -> None:
        self._ok(self._http("DELETE", f"/projects/{pid}/variables/{BOT_VARIABLE}"), 200, 204)
        tokens = self._http("GET", f"/projects/{pid}/access_tokens")
        if tokens.status_code == 200:
            for t in tokens.json():
                if t.get("name") == BOT_NAME and t.get("active"):
                    self._http("DELETE", f"/projects/{pid}/access_tokens/{t['id']}")

    # ── issues ──
    def upsert_issue(self, repo: Repo, title: str, body: str | None) -> None:
        issues = self._ok(self._http("GET", f"/projects/{repo.id}/issues", params={"state": "opened", "search": title, "per_page": 100}), 200).json()
        existing = next((i for i in issues if i["title"] == title), None)
        url = f"/projects/{repo.id}/issues"
        if body is None:
            if existing:
                self._ok(self._http("PUT", f"{url}/{existing['iid']}", json={"state_event": "close"}), 200)
        elif existing:
            if existing.get("description") != body:
                self._ok(self._http("PUT", f"{url}/{existing['iid']}", json={"description": body}), 200)
        else:
            self._ok(self._http("POST", url, json={"title": title, "description": body}), 201)
