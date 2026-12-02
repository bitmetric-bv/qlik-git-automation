"""Gedeelde testwereld: een echte bare origin + ontwikkelaarsclone + CI-clones, en een nep-platform.

Git is echt; alleen de platform-API (PR's, checks, releases, deployments) leeft in het geheugen.
"""

import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from core import stamp
from core.config import DEFAULTS
from core.platform import Deployment, PullRequest, git_push, git_push_tag
from gitrepo import Repo

CFG = DEFAULTS
TAB = "data_load_script/Changelog.qvs"
MAIN_QVS = "data_load_script/Main.qvs"


class LocalPlatform:
    """Nep-platform: pusht echt naar de lokale origin; PR's, checks en releases leven in het geheugen."""

    name = "fake"
    check_is_pipeline = False

    def __init__(self, cwd, releases=None, prs=None):
        self.cwd = cwd
        self.releases = {} if releases is None else releases
        self.prs = [] if prs is None else prs
        self.checks = []                       # (sha, ok, beschrijving)
        self.deploys = []                      # nieuwste eerst
        self.pushes = []

    @property
    def repo_slug(self):
        return "test/repo"

    def push(self, refspec):
        self.pushes.append(refspec)
        return git_push(self.cwd, "origin", refspec)

    def push_tag(self, tag, sha, message, notes):
        return git_push_tag(self.cwd, "origin", tag, sha, message)

    def release_exists(self, tag):
        return tag in self.releases

    def create_release(self, tag, name, body, sha):
        assert tag not in self.releases, "dubbele release aangemaakt"
        self.releases[tag] = body
        return f"local://{tag}"

    def find_open_pr(self, head, base):
        return next((p for p in self.prs if p.head == head and p.base == base), None)

    def list_open_prs(self, base):
        return [p for p in self.prs if p.base == base]

    def upsert_pr(self, head, base, title, body):
        pr = self.find_open_pr(head, base)
        if pr:
            pr.title, pr.body = title, body
            return pr
        pr = PullRequest(str(len(self.prs) + 1), head, base, title, body)
        self.prs.append(pr)
        return pr

    def set_hold(self, pr, hold):
        if pr.hold == hold:
            return False
        pr.hold = hold
        return True

    def set_check(self, sha, ok, description):
        self.checks.append((sha, ok, description))

    def deployments(self, environment):
        return list(self.deploys)

    def create_deployment(self, environment, sha, tag, status, rollback):
        self.deploys.insert(0, Deployment(sha, status, tag))


class World:
    """Een bare origin, een ontwikkelaarsclone en vers gekloonde CI-werkmappen."""

    def __init__(self, base):
        base.mkdir()
        self.base, self.n = base, 0
        self.origin = str(base / "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        d = self.dev = Repo(base / "dev")
        d.git("remote", "add", "origin", self.origin)
        d.write(TAB, "///$tab Changelog\n")
        d.write(MAIN_QVS, "///$tab Main\nLOAD 1 AS a AUTOGENERATE 1;\n")
        d.git("add", "-A")
        d.git("commit", "-q", "-m", "Gitoqlok initial commit")
        d.git("tag", "-a", "v0.0.0", "-m", "baseline")
        d.branch("dev")
        d.git("push", "-q", "origin", "main", "dev", "--tags")

    def ci(self):
        self.n += 1
        path = str(self.base / f"ci{self.n}")
        subprocess.run(["git", "clone", "-q", self.origin, path], check=True)
        return path

    def _og(self, *args):
        return subprocess.run(["git", "--git-dir", self.origin, *args], capture_output=True, text=True, check=True).stdout

    def show(self, ref, path):
        return self._og("show", f"{ref}:{path}").replace("\r\n", "\n")

    def rev(self, ref):
        return self._og("rev-parse", ref).strip()

    def tags(self):
        return sorted(self._og("tag", "--list").split())

    def tag_target(self, tag):
        return self._og("rev-parse", f"{tag}^{{commit}}").strip()

    def is_ancestor(self, a, b):
        return subprocess.run(["git", "--git-dir", self.origin, "merge-base", "--is-ancestor", a, b]).returncode == 0

    def refresh(self):
        self.dev.git("fetch", "-q", "origin", "--tags", "--force")
        for b in ("main", "dev"):
            self.dev.switch(b)
            self.dev.git("reset", "-q", "--hard", f"origin/{b}")

    # scenario-bouwstenen (de handelingen van mensen en van de platform-merge)
    def pr_ready(self, name="one", line="feat: eerste"):
        d = self.dev
        d.switch("dev")
        d.feature(name, "dev", f"feat: {name}", f"## Changelog\n- {line}")
        stamp.commit_stamp(stamp.compute(stamp.dev_profile(CFG), CFG, d.path), d.path)
        d.git("push", "-q", "origin", "dev")

    def feature_only(self, name="one", line="feat: eerste"):
        """Een feature-merge op dev zonder stempel (zoals vlak na een PR-merge, vóór de CI-stempel)."""
        d = self.dev
        d.switch("dev")
        d.feature(name, "dev", f"feat: {name}", f"## Changelog\n- {line}")
        d.git("push", "-q", "origin", "dev")

    def merge_release(self, tag):
        d = self.dev
        d.switch("main")
        m = d.merge("dev", f"Release {tag}")
        d.git("push", "-q", "origin", "main")
        d.switch("dev")
        return m

    def run_ci(self, merge_sha, platform=None, **kw):
        from core import release as rel
        ci = self.ci()
        platform = platform or LocalPlatform(ci)
        platform.cwd = ci
        return rel.run(CFG, ci, merge_sha, platform, **kw), platform

    def snapshot(self, platform):
        return {
            "tags": self.tags(),
            "releases": sorted(platform.releases),
            "dev_changelog": self.show("dev", "CHANGELOG.md"),
            "dev_tab": self.show("dev", TAB),
            "main_changelog": self.show("main", "CHANGELOG.md"),
        }
