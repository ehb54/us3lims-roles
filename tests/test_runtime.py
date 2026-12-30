"""Exercise the same runtime installation code that runs on the guest."""

import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest

from roles.lims_packages.files.runtime import install


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name, "releases")
        self.archive = Path(work.name, "fixture.tar.gz")

    def pack(self, name="bin/tool", data=b"fixture", kind=tarfile.REGTYPE):
        with tarfile.open(self.archive, "w:gz") as archive:
            member = tarfile.TarInfo(name)
            member.type = kind
            member.size = len(data)
            member.mode = 0o4755
            archive.addfile(member, io.BytesIO(data))
        return hashlib.sha256(self.archive.read_bytes()).hexdigest()

    def test_verified_repeat_and_drift(self):
        digest = self.pack()
        self.assertFalse(install(self.archive, digest, self.root, inspect_only=True))
        self.assertFalse(self.root.exists())
        self.assertTrue(install(self.archive, digest, self.root))
        tool = self.root / digest / "bin/tool"
        self.assertEqual(tool.stat().st_mode & 0o7777, 0o755)
        self.assertFalse(install(self.archive, digest, self.root))
        tool.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            install(self.archive, digest, self.root)

    def test_server_runtime_requires_named_executables(self):
        with self.assertRaises(ValueError):
            install(self.archive, self.pack(), self.root, inspect_only=True, component="desktop")
        header = b"\x7fELF\x02\x01" + bytes(12) + b">\x00"
        digest = self.pack("bin/us", header)
        self.assertFalse(install(self.archive, digest, self.root, inspect_only=True, component="desktop"))
        with self.assertRaises(ValueError):
            install(self.archive, digest, self.root, inspect_only=True, component="analysis")
        digest = self.pack("bin/us_mpi_analysis", header)
        self.assertFalse(install(self.archive, digest, self.root, inspect_only=True, component="analysis"))
        self.assertFalse(self.root.exists())

    def test_optional_somo_is_checked_when_present(self):
        header = b"\x7fELF\x02\x01" + bytes(12) + b">\x00"
        for payload in (header, b"not a program"):
            with tarfile.open(self.archive, "w:gz") as archive:
                for name, data in [("bin/us", header), ("bin/us3_somo", payload)]:
                    member = tarfile.TarInfo(name)
                    member.size = len(data)
                    member.mode = 0o755
                    archive.addfile(member, io.BytesIO(data))
            digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()
            if payload == header:
                self.assertTrue(install(self.archive, digest, self.root, component="desktop"))
            else:
                with self.assertRaisesRegex(ValueError, "bin/us3_somo"):
                    install(self.archive, digest, self.root, component="desktop")

    def test_bad_inputs_leave_no_tree(self):
        self.pack()
        with self.assertRaises(ValueError):
            install(self.archive, "0" * 64, self.root)
        for args in [("../bad",), ("/bad",), ("bad", b"", tarfile.SYMTYPE),
                     ("bad", b"\x7fELF\x02\x01" + bytes(12) + b"\xb7\x00")]:
            with self.assertRaises(ValueError):
                install(self.archive, self.pack(*args), self.root)
        self.assertFalse(self.root.exists())
