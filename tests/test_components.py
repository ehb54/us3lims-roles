"""Exercise offline component identity and the dbutils clone with disposable Git data."""

import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from roles.lims_packages.files.component import prepare


class ComponentTests(unittest.TestCase):
    def test_pinned_branch_and_reuse(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            source = base / "source"
            bundle = base / "fixture.bundle"
            root = base / "repos"

            def git(*args):
                return subprocess.check_output(["git", *args], text=True, cwd=base,
                                               env=dict(os.environ, GIT_ALLOW_PROTOCOL="file")).strip()

            git("init", "-q", "-b", "candidate", source)
            (source / "VERSION").write_text("4.3.0-dev\n")
            git("-C", source, "add", "VERSION")
            git("-C", source, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                "commit", "-qm", "fixture")
            commit = git("-C", source, "rev-parse", "HEAD")
            git("-C", source, "bundle", "create", bundle, "refs/heads/candidate")
            digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
            args = [bundle, digest, "us3lims_dbinst", "candidate", commit, "4.3.0-dev", root]
            for index, value in [(1, "0" * 64), (4, "a" * 40), (5, "4.2.0")]:
                bad = args.copy()
                bad[index] = value
                with self.assertRaises(ValueError):
                    prepare(*bad)
                self.assertFalse((root / digest / "us3lims_dbinst.git").exists())
            self.assertTrue(prepare(*args))
            self.assertFalse(prepare(*args))
            url = "https://github.com/ehb54/us3lims_dbinst.git"
            path = root / digest / "us3lims_dbinst.git"
            git("-c", f"url.{path.as_uri()}.insteadOf={url}", "clone", "-q", url, "instance")
            self.assertEqual(git("-C", "instance", "rev-parse", "HEAD"), commit)
