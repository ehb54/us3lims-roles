"""Repository safety and local-only transaction regressions."""
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from roles.lims_packages.files import offline


class OfflineTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.rpm = self.root / "test-1.0~rc2-1.el10.x86_64.rpm"

    def test_repository_layout_and_invalid_entries(self):
        for index, name in enumerate([self.rpm.name, "wrong.aarch64.rpm", "../bad.x86_64.rpm", "repodata/../../bad"]):
            path = self.root / "repo.tar"
            with tarfile.open(path, "w") as out:
                for entry in [name, "repodata/repomd.xml"]:
                    out.addfile(tarfile.TarInfo(entry), io.BytesIO())
            target = self.root / str(index)
            target.mkdir()
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if index:
                with self.assertRaises(ValueError):
                    offline.unpack(path, digest, target)
            else:
                offline.unpack(path, digest, target)
                self.assertTrue((target / self.rpm.name).is_file())
            with self.assertRaises(ValueError):
                offline.unpack(path, "0" * 64, target)

    @patch.object(offline.subprocess, "run")
    def test_every_signature_and_dnf_options(self, run):
        self.rpm.touch()
        signed = str(self.rpm) + ": digests signatures OK"
        run.return_value = subprocess.CompletedProcess([], 0, signed)
        offline.verify(self.root)
        (self.root / "other.noarch.rpm").touch()
        with self.assertRaises(ValueError):
            offline.verify(self.root)
        run.return_value = subprocess.CompletedProcess([], 0, "Nothing to do.")
        self.assertFalse(offline.install(self.root, ["openmpi"]))
        args = run.call_args.args[0]
        for value in ["--disablerepo=*", "--repofrompath=usiab," + self.root.as_uri(),
                      "--setopt=usiab.gpgcheck=1", "--setopt=install_weak_deps=False"]:
            self.assertIn(value, args)
