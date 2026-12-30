"""Synthetic dbutils metadata, with no actual site data."""

import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest

from scripts.check_export import validate


class ExportTests(unittest.TestCase):
    def test_bundled_release_metadata(self):
        folder = Path(__file__).resolve().parents[1] / "roles/install-demo-dbinst/files"
        current = folder / "export-full-lims-demo.invalid.tar"
        validate(current, hashlib.sha256(current.read_bytes()).hexdigest(), "lims-demo.invalid", "uslims3_Demo")
        legacy = folder / "export-full-uslims.aucsolutions.com.tar"
        with self.assertRaises(KeyError):
            validate(legacy, hashlib.sha256(legacy.read_bytes()).hexdigest(), "uslims.aucsolutions.com", "uslims3_Demo")

    def test_single_site_archive(self):
        prefix = "export-test.invalid-uslims3_Lab"
        xml = "metadata-test.invalid.xml"
        charset = prefix + "-charset.json"
        files = {
            xml: b'<root><row><field/><field/><field name="dbname">uslims3_Lab</field></row></root>',
            charset: b'{"repair": [], "tables": {"people": {"rows": 0, "digest": "0"}}}',
            prefix + ".sql.xz": b"compressed",
            prefix + "-autoincrements.sql": b"sql",
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "export.tar")

            def check(entries, digest=None):
                with tarfile.open(path, "w") as archive:
                    for name, data in entries.items():
                        member = tarfile.TarInfo(name)
                        member.size = len(data)
                        archive.addfile(member, io.BytesIO(data))
                validate(path, digest or hashlib.sha256(path.read_bytes()).hexdigest(),
                         "test.invalid", "uslims3_Lab")

            check(files)
            with self.assertRaises(ValueError):
                check(files, "0" * 64)
            for omitted in files:
                with self.assertRaises(KeyError):
                    check({k: v for k, v in files.items() if k != omitted})
            for changed in ({xml: files[xml].replace(b"Lab", b"Other")},
                            {xml: files[xml].replace(b"<row>", b"<row/><row>")},
                            {charset: b'{"repair": [], "tables": {}}'},
                            {"metadata-test.invalid-renamed.xml": files[xml]}, {"../other": b"x"}):
                with self.assertRaises(ValueError):
                    check({**files, **changed})
