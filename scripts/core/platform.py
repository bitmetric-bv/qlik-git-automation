"""platform.py – het contract tussen de platformneutrale kern en GitHub/GitLab (plan v4).

Alles behalve de methoden hieronder is puur git + bestands-IO en zit in de andere core-modules.
Een adapter implementeert alleen wat echt platformspecifiek is: authenticatie, pushen, releases,
PR/MR's, de check en deployments.
"""

from __future__ import annotations

import os
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class PullRequest:
    number: str                 # GitHub: nummer, GitLab: iid
    head: str
    base: str
    title: str
    body: str
    hold: bool = False          # GitLab: door ons op "Draft: [hold]" gezet


@dataclass
class Deployment:
    sha: str
    status: str                 # "success" | "failure" | "in_progress" | ...
    ref: str = ""
    created_at: str = ""


class Platform(ABC):
    name: str
    check_is_pipeline: bool = False       # GitLab: de pipeline is de check, dus een job moet falen bij problemen
    cwd: str | None = None                # werkmap voor git; None = huidige map

    @property
    @abstractmethod
    def repo_slug(self) -> str:
        """bijv. 'org/repo' (GitHub) of 'group/project' (GitLab)."""

    # ── git ──
    @abstractmethod
    def push(self, refspec: str) -> bool:
        """Push zonder force. False bij een geweigerde push (bijvoorbeeld non-fast-forward)."""

    @abstractmethod
    def push_tag(self, tag: str, sha: str, message: str, notes: str) -> bool:
        """Zorg dat tag ``tag`` op ``sha`` bestaat. Mag de release meteen aanmaken (GitLab doet dat)."""

    # ── releases ──
    @abstractmethod
    def release_exists(self, tag: str) -> bool: ...

    @abstractmethod
    def create_release(self, tag: str, name: str, body: str, sha: str) -> str:
        """Maak een release aan; geef de URL terug. Een bestaande release is geen fout."""

    # ── PR/MR's ──
    @abstractmethod
    def find_open_pr(self, head: str, base: str) -> PullRequest | None: ...

    @abstractmethod
    def list_open_prs(self, base: str) -> list[PullRequest]: ...

    @abstractmethod
    def upsert_pr(self, head: str, base: str, title: str, body: str) -> PullRequest | None:
        """Maak de PR/MR aan of werk titel en beschrijving bij. None als er niets te mergen is."""

    def set_hold(self, pr: PullRequest, hold: bool) -> bool:
        """Blokkeer het mergen (GitLab: ``Draft: [hold]``). Standaard niets: GitHub gebruikt ``strict``."""
        return False

    # ── de verplichte check ──
    def set_check(self, sha: str, ok: bool, description: str) -> None:
        """GitHub: een commit-status op ``sha``. GitLab: niets, de pipeline van de head is de check."""

    # ── deployments (QA-registratie) ──
    @abstractmethod
    def deployments(self, environment: str) -> list[Deployment]:
        """Nieuwste eerst."""

    @abstractmethod
    def create_deployment(self, environment: str, sha: str, tag: str, status: str, rollback: bool) -> None: ...


def git_push(cwd: str | None, remote: str, refspec: str) -> bool:
    return subprocess.run(["git", "push", "-q", remote, refspec], cwd=cwd, capture_output=True).returncode == 0


def git_push_tag(cwd: str | None, remote: str, tag: str, sha: str, message: str) -> bool:
    """Annotated tag lokaal aanmaken en zonder force pushen; bij een mislukking de lokale tag opruimen."""
    base = ["git", "-c", "user.name=qlik-release-bot", "-c", "user.email=qlik-release-bot@users.noreply.github.com"]
    subprocess.run([*base, "tag", "-a", tag, sha, "-m", message], cwd=cwd, check=True, capture_output=True)
    if git_push(cwd, remote, f"refs/tags/{tag}"):
        return True
    subprocess.run(["git", "tag", "-d", tag], cwd=cwd, capture_output=True)
    return False


def detect_platform() -> Platform:
    """Kies de adapter op basis van de CI-omgevingsvariabelen."""
    if os.environ.get("GITHUB_ACTIONS") == "true" or os.environ.get("GITHUB_REPOSITORY"):
        from .platform_github import GitHubPlatform
        return GitHubPlatform()
    if os.environ.get("GITLAB_CI") == "true" or os.environ.get("CI_PROJECT_ID"):
        from .platform_gitlab import GitLabPlatform
        return GitLabPlatform()
    raise RuntimeError(
        "Kon het CI-platform niet bepalen. Zet GITHUB_ACTIONS/GITHUB_REPOSITORY "
        "of GITLAB_CI/CI_PROJECT_ID."
    )
