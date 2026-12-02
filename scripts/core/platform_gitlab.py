"""platform_gitlab.py – GitLab-adapter (plan v4).

Twee identiteiten, volgens de sandbox-metingen:

- ``CI_JOB_TOKEN``: leesacties, releases (de Releases API maakt de tag mee aan) en deployments.
  Kan geen MR aanmaken of bijwerken en een push ermee start geen pipeline.
- ``QLIK_BOT_TOKEN`` (project access token, rol Developer): pushes naar ``dev``/``hotfix/*`` (zodat
  de stempelcommit een pipeline krijgt: de check) en MR-aanmaak, -update en de hold.

Zonder ``CI_JOB_TOKEN`` (bijvoorbeeld lokaal, of een servicegebruiker-PAT op GitLab.com Free) doet het
bot-token alles. Zonder ``QLIK_BOT_TOKEN`` falen alleen de acties die het nodig hebben, met een duidelijke melding.
"""

from __future__ import annotations

import os
import re
from urllib.parse import quote, urlparse

import requests

from .platform import Deployment, Platform, PullRequest, git_push

HOLD_PREFIX = "Draft: [hold] "
_DRAFT_RE = re.compile(r"^(Draft:|\[Draft\]|\(Draft\))\s*", re.IGNORECASE)


class GitLabPlatform(Platform):
    name = "gitlab"
    check_is_pipeline = True

    def __init__(self) -> None:
        self.bot = os.environ.get("QLIK_BOT_TOKEN", "")
        self.job = os.environ.get("CI_JOB_TOKEN", "")
        self.api = os.environ.get("CI_API_V4_URL", "https://gitlab.com/api/v4")
        self.project_id = os.environ["CI_PROJECT_ID"]
        self._repo = os.environ.get("CI_PROJECT_PATH", "")
        self.server_url = os.environ.get("CI_SERVER_URL", "https://gitlab.com")

    @property
    def repo_slug(self) -> str:
        return self._repo

    def _headers(self, needs_bot: bool = False) -> dict:
        if needs_bot or not self.job:
            if not self.bot:
                raise RuntimeError(
                    "QLIK_BOT_TOKEN ontbreekt: nodig voor MR-acties en pushes met pipeline "
                    "(project access token, rol Developer, scopes api + write_repository)."
                )
            # Access tokens en PAT's (glpat-…) gaan in PRIVATE-TOKEN; een OAuth-token (bijvoorbeeld van
            # een servicegebruiker of een glab-login) moet als Bearer.
            if self.bot.startswith("glpat-"):
                return {"PRIVATE-TOKEN": self.bot}
            return {"Authorization": f"Bearer {self.bot}"}
        return {"JOB-TOKEN": self.job}

    def _http(self, method: str, path: str, needs_bot: bool = False, **kw) -> requests.Response:
        return requests.request(method, f"{self.api}/projects/{self.project_id}{path}",
                                headers=self._headers(needs_bot), timeout=30, **kw)

    def _ok(self, resp: requests.Response, *codes: int) -> requests.Response:
        if resp.status_code not in codes:
            raise RuntimeError(f"GitLab API {resp.request.method} {resp.request.url} gaf {resp.status_code}: {resp.text[:300]}")
        return resp

    # ── git ──
    def _remote(self) -> str:
        host = urlparse(self.server_url).netloc
        user, secret = ("oauth2", self.bot) if self.bot else ("gitlab-ci-token", self.job)
        return f"https://{user}:{secret}@{host}/{self._repo}.git"

    def push(self, refspec: str) -> bool:
        return git_push(self.cwd, self._remote(), refspec)

    def push_tag(self, tag: str, sha: str, message: str, notes: str) -> bool:
        """Tag én release in één keer via de Releases API (de Tags API is voor de job-token dicht)."""
        if self.release_exists(tag):
            return True
        resp = self._http("POST", "/releases", json={"tag_name": tag, "ref": sha, "name": f"Release {tag}",
                                                     "description": notes})
        return resp.status_code in (200, 201)

    # ── releases ──
    def _release_url(self, tag: str) -> str:
        return f"{self.server_url}/{self._repo}/-/releases/{tag}"

    def release_exists(self, tag: str) -> bool:
        resp = self._http("GET", f"/releases/{quote(tag, safe='')}")
        if resp.status_code == 404:
            return False
        self._ok(resp, 200)
        return True

    def create_release(self, tag: str, name: str, body: str, sha: str) -> str:
        if self.release_exists(tag):
            return self._release_url(tag)
        self._ok(self._http("POST", "/releases", json={"tag_name": tag, "ref": sha, "name": name,
                                                       "description": body}), 200, 201)
        return self._release_url(tag)

    # ── MR's ──
    def _mr(self, d: dict) -> PullRequest:
        title = d["title"]
        return PullRequest(str(d["iid"]), d["source_branch"], d["target_branch"], title,
                           d.get("description") or "", hold=title.startswith(HOLD_PREFIX))

    def find_open_pr(self, head: str, base: str) -> PullRequest | None:
        resp = self._ok(self._http("GET", "/merge_requests", params={
            "state": "opened", "source_branch": head, "target_branch": base}), 200)
        items = resp.json()
        return self._mr(items[0]) if items else None

    def list_open_prs(self, base: str) -> list[PullRequest]:
        resp = self._ok(self._http("GET", "/merge_requests", params={
            "state": "opened", "target_branch": base, "per_page": 100}), 200)
        return [self._mr(d) for d in resp.json()]

    @staticmethod
    def _carry_prefix(existing_title: str) -> str:
        """Een hold of een door een mens gezette Draft blijft staan als wij de titel bijwerken."""
        if existing_title.startswith(HOLD_PREFIX):
            return HOLD_PREFIX
        m = _DRAFT_RE.match(existing_title)
        return m.group(0) if m else ""

    def upsert_pr(self, head: str, base: str, title: str, body: str) -> PullRequest | None:
        existing = self.find_open_pr(head, base)
        if existing:
            new_title = self._carry_prefix(existing.title) + title
            if (existing.title, existing.body) != (new_title, body):
                self._ok(self._http("PUT", f"/merge_requests/{existing.number}", needs_bot=True,
                                    json={"title": new_title, "description": body}), 200)
            return PullRequest(existing.number, head, base, new_title, body, hold=new_title.startswith(HOLD_PREFIX))
        resp = self._http("POST", "/merge_requests", needs_bot=True, json={
            "source_branch": head, "target_branch": base, "title": title, "description": body,
            "remove_source_branch": False})                                  # dev blijft na de merge bestaan
        if resp.status_code == 409:
            return None                                                      # niets te mergen
        return self._mr(self._ok(resp, 201).json())

    def set_hold(self, pr: PullRequest, hold: bool) -> bool:
        """Een Draft-MR kan niet worden gemerged. Alleen onze eigen prefix wordt gezet of weggehaald;
        een Draft van een mens blijft ongemoeid."""
        if hold and not (pr.title.startswith(HOLD_PREFIX) or _DRAFT_RE.match(pr.title)):
            title = HOLD_PREFIX + pr.title
        elif not hold and pr.title.startswith(HOLD_PREFIX):
            title = pr.title[len(HOLD_PREFIX):]
        else:
            return False
        self._ok(self._http("PUT", f"/merge_requests/{pr.number}", needs_bot=True, json={"title": title}), 200)
        pr.title, pr.hold = title, title.startswith(HOLD_PREFIX)
        return True

    # ── deployments ──
    def deployments(self, environment: str) -> list[Deployment]:
        resp = self._ok(self._http("GET", "/deployments", params={
            "environment": environment, "order_by": "created_at", "sort": "desc", "per_page": 30}), 200)
        return [Deployment(d["sha"], "failure" if d["status"] == "failed" else d["status"],
                           d.get("ref", ""), d.get("created_at", "")) for d in resp.json()]

    def create_deployment(self, environment: str, sha: str, tag: str, status: str, rollback: bool) -> None:
        self._ok(self._http("POST", "/deployments", json={
            "environment": environment, "sha": sha, "ref": tag, "tag": True,
            "status": "success" if status == "success" else "failed"}), 201)
