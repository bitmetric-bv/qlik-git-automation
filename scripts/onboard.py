"""onboard.py – onboarding en driftcontrole van Qlik-repo's (GitHub én GitLab; plan v4, B.7).

Zoekt repo's/projecten met ``%gitoqlok_repo%`` in de beschrijving en brengt ze in lijn met het proces: beheerde
bestanden (callers, templates, conventies) met een manifest, de ``dev``-branch, de baseline-tag, merge-instellingen,
branch- en tagbescherming en, op GitLab, het bot-token. Idempotent; wat het abonnement niet toelaat wordt een
waarschuwing in plaats van een fout.

  onboard.py --platform github            # toepassen op alle repo's in TARGET_ORGS
  onboard.py --platform github --check    # alleen rapporteren, niets schrijven (exitcode 1 bij afwijkingen)
  onboard.py --platform gitlab --repo groep/project
  onboard.py --platform github --repo org/repo --force .github/workflows/qlik-stamp.yml
  onboard.py --platform gitlab --repo groep/project --start-version v3.2.1   # app staat al op 3.2.1

Omgeving: GitHub: GH_TOKEN, TARGET_ORGS (of ORG_NAME + REPO_NAME voor één repo), AUTOMATION_ORG.
          GitLab: GITLAB_API_TOKEN (Maintainer, alleen in de automation-repo), GROUP_ID, AUTOMATION_PROJECT_PATH.
          Beide: AUTOMATION_REF (de versie van het proces die in de callers komt, bijvoorbeeld v1).
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import onboarding as ob
from core import semver as sv


def build_platform(name: str) -> ob.OnboardPlatform:
    if name == "github":
        from core.onboard_github import OnboardGitHub
        return OnboardGitHub.from_env()
    from core.onboard_gitlab import OnboardGitLab
    return OnboardGitLab.from_env()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--platform", choices=["github", "gitlab"], required=True)
    ap.add_argument("--check", action="store_true", help="alleen rapporteren; schrijft niets")
    ap.add_argument("--repo", help="beperk tot één repo/project (org/repo of groep/project)")
    ap.add_argument("--force", action="append", default=[], metavar="PAD", help="overschrijf dit beheerde bestand ook als het lokaal is gewijzigd")
    ap.add_argument("--start-version", metavar="vX.Y.Z", help="versie waar deze repo mee begint (standaard v0.0.0); "
                                                             "alleen samen met --repo, en alleen als er nog geen versietag is")
    args = ap.parse_args(argv)

    only = args.repo
    if not only and os.environ.get("REPO_NAME"):                          # de repository_dispatch van een nieuwe repo
        only = f"{os.environ.get('ORG_NAME', '')}/{os.environ['REPO_NAME']}"
        os.environ.setdefault("TARGET_ORGS", os.environ.get("ORG_NAME", ""))

    baseline_tag = "v0.0.0"
    if args.start_version:
        if not only:
            ap.error("--start-version geldt voor één repo: gebruik het samen met --repo.")
        try:
            major, minor, patch = sv.parse_version(args.start_version)
        except ValueError as exc:
            ap.error(f"{exc} Een Qlik-appversie als '2024.3' of '1.2' past niet in dit schema.")
        baseline_tag = f"v{major}.{minor}.{patch}"

    automation_project = os.environ.get("AUTOMATION_PROJECT_PATH", "")
    if args.platform == "gitlab" and not automation_project:
        ap.error("AUTOMATION_PROJECT_PATH is verplicht op GitLab: het pad van het project met deze automation-repo "
                 "(bijvoorbeeld mijn-groep/qlik-git-automation). De jobs klonen dat project.")

    cfg = ob.OnboardConfig(
        automation_org=os.environ.get("AUTOMATION_ORG") or os.environ.get("TARGET_ORGS", "bitmetric-bv").split(",")[0],
        automation_project=automation_project,
        automation_ref=os.environ.get("AUTOMATION_REF", "main"),
        baseline_tag=baseline_tag,
        force=tuple(args.force),
    )
    platform = build_platform(args.platform)
    print(f"── Qlik onboarding ({args.platform}, {'controle' if args.check else 'toepassen'}, ref {cfg.automation_ref}) ──")
    reports = ob.run_scan(platform, cfg, apply=not args.check, only=only)
    print(ob.render_report(reports) if reports else "Geen Qlik-repo's gevonden (marker %gitoqlok_repo% in de beschrijving).")

    drift = [r for r in reports if any(f.level == "afwijking" for f in r.findings)]
    print(f"{len(reports)} repo('s), {len(drift)} met afwijkingen.")
    return 1 if (args.check and drift) else 0


if __name__ == "__main__":
    raise SystemExit(main())
