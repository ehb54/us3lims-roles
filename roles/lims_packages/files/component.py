"""Verify a complete offline Git bundle and publish its pinned branch locally."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def prepare(bundle, digest, name, branch, commit, version, root):
    def git(*args):
        return subprocess.check_output(
            ["git", *args], text=True, env={**os.environ, "GIT_ALLOW_PROTOCOL": "file"}
        ).strip()

    with bundle.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Component digest mismatch")
    git("check-ref-format", "--branch", branch)
    target = root / digest / (name + ".git")
    if target.is_symlink():
        raise ValueError("Unexpected repository link")

    def verify(repo):
        if (git("-C", repo, "symbolic-ref", "HEAD") != "refs/heads/" + branch
                or git("-C", repo, "rev-parse", "HEAD") != commit
                or git("-C", repo, "show", "HEAD:VERSION") != version):
            raise ValueError("Component branch, commit or VERSION differs")
        git("-C", repo, "fsck", "--strict", "--no-dangling")

    if target.exists():
        verify(target)
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        repo = Path(folder) / "repo"
        git("clone", "--quiet", "--bare", "--single-branch", "--branch", branch, bundle, repo)
        verify(repo)
        repo.rename(target)
    return True


if __name__ == "__main__":
    changed = prepare(Path(sys.argv[1]), *sys.argv[2:], Path("/opt/usiab/repositories"))
    print("installed" if changed else "verified")
