"""platform_github.py – GitHub-adapter (plan v4).

Authenticatie: alles met ``GITHUB_TOKEN`` (contents: write, pull-requests: write, statuses: write;
deployments: write alleen voor de QA-registratie). De check is een commit-status door ditzelfde
token: gemeten in de sandbox is die app-geattribueerd (``github-actions[bot]``, app 15368) en
voldoet hij aan een required check die op die App is gepind, een status van een gebruiker niet.
"""

from __future__ import annotations

import os

import requests

from .platform import Deployment, Platform, PullRequest, git_push, git_push_tag

GH_API = "https://api.github.com"
CHECK_CONTEXT = "qlik-stamp"


class GitHubPlatform(Platform):
    name = "github"
    check_is_pipeline = False

    def __init__(self) -> None:
        self.token = os.environ["GITHUB_TOKEN"]
        self._repo = os.environ.get("GITHUB_REPOSITORY") or os.environ["REPO_FULL_NAME"]
        self.headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
        }

    @property
    def repo_slug(self) -> str:
        return self._repo

    # Eén doorgeefluik voor HTTP, zodat tests de aanroepen kunnen onderscheppen.
    def _http(self, method: str, path: str, **kw) -> requests.Response:
        return requests.request(method, f"{GH_API}{path}", headers=self.headers, timeout=30, **kw)

    def _ok(self, resp: requests.Response, *codes: int) -> requests.Response:
        if resp.status_code not in codes:
            raise RuntimeError(f"GitHub API {resp.request.method} {resp.request.url} gaf {resp.status_code}: {resp.text[:300]}")
        return resp

    # ── git ──
    def push(self, refspec: str) -> bool:
        return git_push(self.cwd, "origin", refspec)

    def push_tag(self, tag: str, sha: str, message: str, notes: str) -> bool:
        return git_push_tag(self.cwd, "origin", tag, sha, message)

    # ── releases ──
    def release_exists(self, tag: str) -> bool:
        resp = self._http("GET", f"/repos/{self._repo}/releases/tags/{tag}")
        if resp.status_code == 404:
            return False
        self._ok(resp, 200)
        return True

    def create_release(self, tag: str, name: str, body: str, sha: str) -> str:
        payload = {"tag_name": tag, "name": name, "body": body, "draft": False,
                   "prerelease": False, "target_commitish": sha}
        resp = self._http("POST", f"/repos/{self._repo}/releases", json=payload)
        if resp.status_code == 422 and "already_exists" in resp.text:        # idempotent
            return self._ok(self._http("GET", f"/repos/{self._repo}/releases/tags/{tag}"), 200).json().get("html_url", "")
        return self._ok(resp, 201).json().get("html_url", "")

    # ── PR's ──
    def _pr(self, d: dict) -> PullRequest:
        return PullRequest(str(d["number"]), d["head"]["ref"], d["base"]["ref"], d["title"], d.get("body") or "")

    def find_open_pr(self, head: str, base: str) -> PullRequest | None:
        owner = self._repo.split("/")[0]
        resp = self._ok(self._http("GET", f"/repos/{self._repo}/pulls",
                                   params={"state": "open", "head": f"{owner}:{head}", "base": base}), 200)
        items = resp.json()
        return self._pr(items[0]) if items else None

    def list_open_prs(self, base: str) -> list[PullRequest]:
        resp = self._ok(self._http("GET", f"/repos/{self._repo}/pulls",
                                   params={"state": "open", "base": base, "per_page": 100}), 200)
        return [self._pr(d) for d in resp.json() if d["head"]["repo"] and d["head"]["repo"]["full_name"] == self._repo]

    def upsert_pr(self, head: str, base: str, title: str, body: str) -> PullRequest | None:
        existing = self.find_open_pr(head, base)
        if existing:
            if (existing.title, existing.body) != (title, body):
                self._ok(self._http("PATCH", f"/repos/{self._repo}/pulls/{existing.number}",
                                    json={"title": title, "body": body}), 200)
            return PullRequest(existing.number, head, base, title, body)
        resp = self._http("POST", f"/repos/{self._repo}/pulls",
                          json={"title": title, "head": head, "base": base, "body": body})
        if resp.status_code == 422 and "No commits between" in resp.text:
            return None                                                      # niets te mergen
        if resp.status_code == 403 and "create or approve pull requests" in resp.text:
            raise RuntimeError(
                "GitHub Actions mag in deze repo/org geen pull requests aanmaken (gemeten: de standaard van een "
                "verse org). Zet 'Allow GitHub Actions to create and approve pull requests' aan (Settings → "
                "Actions → General) of gebruik een GitHub App-token voor PR-acties. Zie B.7 van het plan."
            )
        return self._pr(self._ok(resp, 201).json())

    # ── de check ──
    def set_check(self, sha: str, ok: bool, description: str) -> None:
        self._ok(self._http("POST", f"/repos/{self._repo}/statuses/{sha}", json={
            "state": "success" if ok else "failure",
            "context": CHECK_CONTEXT,
            "description": description[:140],
        }), 201)

    # ── deployments ──
    def deployments(self, environment: str) -> list[Deployment]:
        resp = self._ok(self._http("GET", f"/repos/{self._repo}/deployments",
                                   params={"environment": environment, "per_page": 30}), 200)
        result = []
        for d in sorted(resp.json(), key=lambda x: x["created_at"], reverse=True):
            statuses = self._ok(self._http("GET", f"/repos/{self._repo}/deployments/{d['id']}/statuses",
                                           params={"per_page": 1}), 200).json()
            state = statuses[0]["state"] if statuses else "pending"
            result.append(Deployment(d["sha"], "failure" if state in ("failure", "error") else state,
                                     d.get("ref", ""), d["created_at"]))
        return result

    def create_deployment(self, environment: str, sha: str, tag: str, status: str, rollback: bool) -> None:
        dep = self._ok(self._http("POST", f"/repos/{self._repo}/deployments", json={
            "ref": sha, "environment": environment, "auto_merge": False, "required_contexts": [],
            "description": f"Qlik {environment}: {tag}", "payload": {"tag": tag, "rollback": rollback},
        }), 201).json()
        self._ok(self._http("POST", f"/repos/{self._repo}/deployments/{dep['id']}/statuses",
                            json={"state": "success" if status == "success" else "failure"}), 201)
