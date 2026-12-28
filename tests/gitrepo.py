"""Gedeelde testhulp: een echte, tijdelijke git-repo (geen mocks)."""

import os
import subprocess


class Repo:
    def __init__(self, path):
        os.makedirs(path)
        self.path = str(path)
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "user.name=Dev", "-c", "user.email=dev@example.com",
             "-c", "commit.gpgsign=false", *args],
            cwd=self.path, capture_output=True, text=True, check=True,
        ).stdout.strip()

    def write(self, name, text, append=False):
        full = os.path.join(self.path, name)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "a" if append else "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def commit(self, name, msg):
        self.write(name, msg + "\n", append=True)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def branch(self, name, start="HEAD"):
        self.git("switch", "-q", "-c", name, start)

    def switch(self, name):
        self.git("switch", "-q", name)

    def merge(self, branch, title, body=None):
        args = ["merge", "--no-ff", "-q", branch, "-m", title]
        if body:
            args += ["-m", body]
        self.git(*args)
        return self.git("rev-parse", "HEAD")

    def feature(self, name, into, title, body=None):
        """Featurebranch met één Gitoqlok-commit, met merge-commit naar ``into``."""
        self.switch(into)
        self.branch(f"feature/{name}")
        self.commit(f"{name}.json", f"gitoqlok commit {name}")
        self.switch(into)
        return self.merge(f"feature/{name}", title, body)

    def subjects(self, commits):
        return [c.subject for c in commits]
