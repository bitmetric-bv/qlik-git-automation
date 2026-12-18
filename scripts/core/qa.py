"""qa.py – registreer welke release op QA is gepubliceerd (plan v4, B.4).

De tag wordt hier zelf omgezet naar een SHA (``<tag>^{commit}``); ``GITHUB_SHA`` en ``CI_COMMIT_SHA``
tellen niet mee. Zo kan een handmatige run op de verkeerde ref nooit een andere commit registreren
dan die van de goedgekeurde tag. Idempotent: staat die SHA al als succesvolle QA-stand, dan gebeurt er niets.
"""

from __future__ import annotations

from . import changelog as cl
from . import gitutil as g
from .platform import Platform
from .release import _fetch, _git


class QaError(RuntimeError):
    pass


def register(
    config: dict, platform: Platform, cwd: str, tag: str, result: str,
    rollback: bool = False, allow_older: bool = False, environment: str = "qa",
) -> str:
    if result not in ("success", "failure"):
        raise QaError(f"result moet success of failure zijn, niet '{result}'")
    main = config["main_branch"]
    _fetch(cwd)

    resolved = _git(cwd, "rev-parse", "-q", "--verify", f"refs/tags/{tag}^{{commit}}", check=False)
    if resolved.returncode != 0:
        raise QaError(f"tag {tag} bestaat niet")
    sha = resolved.stdout.strip()

    problem = g.release_merge_problem(sha, cwd)
    if problem:
        raise QaError(f"{tag} is geen goedgekeurde release-merge: {problem}")
    if sha not in _git(cwd, "rev-list", "--first-parent", f"origin/{main}").stdout.split():
        raise QaError(f"{tag} ({sha[:7]}) ligt niet op de first-parent-lijn van {main}")
    entries = cl.parse_entries(_git(cwd, "show", f"{sha}:CHANGELOG.md", check=False).stdout.replace("\r\n", "\n"))
    if not entries or entries[0].version != tag:
        raise QaError(f"de bovenste CHANGELOG-entry bij {tag} is niet {tag}")

    latest = g.latest_merged_tag(f"origin/{main}", cwd)
    if latest and tag != latest and not allow_older:
        raise QaError(f"{tag} is niet de nieuwste release ({latest}); gebruik --allow-older om terug te rollen")

    current = next((d for d in platform.deployments(environment) if d.status == "success"), None)
    if current and current.sha == sha and result == "success":
        return f"{tag} ({sha[:7]}) staat al als huidige stand op {environment}: niets te registreren"

    platform.create_deployment(environment, sha, tag, result, rollback)
    return f"{tag} ({sha[:7]}) geregistreerd op {environment}: {result}" + (" (rollback)" if rollback else "")
