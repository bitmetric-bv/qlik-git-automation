"""gitutil.py – dunne wrappers rond git die op beide platforms identiek zijn."""

from __future__ import annotations

import subprocess


def _run(args: list[str], cwd: str | None = None, stdin: str | None = None) -> str:
    result = subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8", check=True, cwd=cwd, input=stdin
    )
    return result.stdout


def show(ref: str, path: str, cwd: str | None = None) -> str | None:
    """Inhoud van ``path`` op ``ref`` met ``\\n`` als regeleinde, of None als het daar niet bestaat.

    Altijd UTF-8: de systeemcodering van Windows zou namen met accenten verminken."""
    result = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, cwd=cwd)
    return result.stdout.decode("utf-8").replace("\r\n", "\n") if result.returncode == 0 else None


class Commit:
    __slots__ = ("sha", "subject", "author", "body", "date")

    def __init__(self, sha: str, subject: str, author: str, body: str = "", date: str = ""):
        self.sha = sha
        self.subject = subject
        self.author = author
        self.body = body
        self.date = date                      # YYYY-MM-DD (committer date)

    def __repr__(self) -> str:  # pragma: no cover - debug convenience
        return f"Commit({self.sha[:7]} {self.subject!r})"


# ──────────────────────────────────────────────
# Release-architectuur (plan v4, B.1/B.2): volledige historie, tags en ranges
# ──────────────────────────────────────────────

def require_full_history(cwd: str | None = None) -> None:
    """Faal bij een ondiepe clone: first-parent, merge-base en tags zijn dan onbetrouwbaar."""
    if _run(["rev-parse", "--is-shallow-repository"], cwd).strip() == "true":
        raise RuntimeError(
            "Ondiepe clone: haal de volledige historie op (GitHub: fetch-depth: 0, "
            "GitLab: GIT_DEPTH: 0)."
        )


def latest_merged_tag(ref: str, cwd: str | None = None) -> str | None:
    """Hoogste ``v*``-tag die vanuit ``ref`` bereikbaar is (niet de globaal hoogste).

    Voor een hotfix die van v1.3.0 vertrekt is v1.4.0 (al op main) de verkeerde basis.
    """
    out = _run(["tag", "--merged", ref, "--list", "v*", "--sort=-version:refname"], cwd)
    tags = [t.strip() for t in out.splitlines() if t.strip()]
    return tags[0] if tags else None


def is_ancestor(ancestor: str, descendant: str, cwd: str | None = None) -> bool:
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", ancestor, descendant], cwd=cwd
    )
    return result.returncode == 0


def first_parent_range(branch: str, base_tag: str | None, cwd: str | None = None) -> list[Commit]:
    """Commits op de first-parent-lijn van ``branch`` die niet vanuit ``base_tag`` bereikbaar zijn.

    Bewust een verzamelingsverschil en niet ``git log --first-parent tag..branch``: dat laatste
    gedraagt zich op git 2.51 gelijk, maar de uitsluitende kant is niet gegarandeerd versie-
    onafhankelijk. Nieuwste eerst; merge-commits blijven erin (hun body draagt de changelog).
    """
    first = _run(["rev-list", "--first-parent", branch], cwd).split()
    released = set(_run(["rev-list", base_tag], cwd).split()) if base_tag else set()
    wanted = [sha for sha in first if sha not in released]
    if not wanted:
        return []
    fmt = "%H%x1f%an%x1f%cs%x1f%s%x1f%b%x1e"
    out = _run(
        ["log", "--no-walk=unsorted", "--stdin", f"--pretty=format:{fmt}"],
        cwd, stdin="\n".join(wanted) + "\n",
    )
    commits: list[Commit] = []
    for record in out.split("\x1e"):
        parts = record.strip("\n").split("\x1f")
        if len(parts) != 5:
            continue
        sha, author, date, subject, body = parts
        commits.append(Commit(sha.strip(), subject.strip(), author.strip(), body.strip(), date.strip()))
    return commits


def head_date(ref: str = "HEAD", cwd: str | None = None) -> str:
    """Committerdatum (YYYY-MM-DD) van ``ref``; vaste terugval voor een deterministische stempel."""
    return _run(["log", "-1", "--format=%cs", ref], cwd).strip()


def release_merge_problem(merge: str, cwd: str | None = None) -> str | None:
    """Invariant I2: ``merge`` is een merge-commit met de goedgekeurde PR-head als tweede ouder
    en dezelfde boom als die head. Geeft de reden van afwijzing, of None als alles klopt."""
    parents = _run(["rev-list", "--parents", "-n", "1", merge], cwd).split()[1:]
    if len(parents) != 2:
        return f"{len(parents)} ouder(s) in plaats van 2 (squash/rebase of directe push)"
    # I5 vóór de boomcontrole: bij een verouderde PR wijkt de boom óók af en zou die melding
    # de eigenlijke oorzaak maskeren.
    if not is_ancestor(parents[0], parents[1], cwd):
        return "PR-head bevat main niet (I5: verouderde release-PR)"
    if _run(["rev-parse", f"{merge}^{{tree}}"], cwd) != _run(["rev-parse", f"{parents[1]}^{{tree}}"], cwd):
        return "boom wijkt af van de PR-head (niet wat is goedgekeurd)"
    return None
