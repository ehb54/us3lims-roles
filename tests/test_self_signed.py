"""Run the role's certificate tasks on a temporary folder."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / "roles/config-lims-apache"


class SelfSigned(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.paths = {name: self.folder / ("self-" + name) for name in ("cert", "key", "csr")}

    def apply(self, server_name, overwrite=False, expected=0):
        variables = dict(yaml.safe_load((ROLE / "defaults/main.yml").read_text()), server_name=server_name,
                         ssl_self_overwrite=overwrite,
                         ansible_python_interpreter="{{ ansible_playbook_python }}",
                         **{"ssl_self_{}_path".format(k): str(v) for k, v in self.paths.items()})
        play = self.folder / "play.yml"
        play.write_text(yaml.safe_dump([dict(
            hosts="localhost", gather_facts=False, vars=variables,
            tasks=[{"ansible.builtin.include_tasks": str(ROLE / "tasks/self_signed.yml")}],
            handlers=[{"name": "restart apache", "ansible.builtin.debug": {"msg": "RESTARTED"}}])]))
        result = subprocess.run(["ansible-playbook", "-i", "localhost,", "-c", "local", str(play)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                                env=dict(os.environ, ANSIBLE_NOCOLOR="1"), timeout=90)
        self.assertEqual(result.returncode, expected, result.stdout)
        return result.stdout

    def names(self):
        return subprocess.run(["openssl", "x509", "-in", str(self.paths["cert"]), "-noout", "-text"],
                              check=True, stdout=subprocess.PIPE, universal_newlines=True).stdout

    def files(self):
        return {k: v.read_bytes() for k, v in self.paths.items()}

    def test_a_new_server_gets_a_certificate_for_its_name(self):
        output = self.apply("new.example.org")
        self.assertIn("DNS:new.example.org", self.names())
        self.assertIn("RESTARTED", output)

    def test_an_existing_certificate_is_kept_and_a_wrong_name_is_reported(self):
        self.apply("old.example.org")
        before = self.files()
        output = self.apply("renamed.example.org")
        self.assertEqual(self.files(), before)
        self.assertIn("does not name renamed.example.org", output)
        self.assertIn("WARNING LIMS-SSL-001", output)
        self.assertNotIn("RESTARTED", output)
        self.assertNotIn("LIMS-SSL-001", self.apply("old.example.org"))

    def test_overwrite_replaces_it_keeps_a_backup_and_restarts(self):
        self.apply("old.example.org")
        output = self.apply("renamed.example.org", overwrite=True)
        self.assertIn("DNS:renamed.example.org", self.names())
        self.assertIn("RESTARTED", output)
        self.assertTrue(list(self.folder.glob("self-cert.*~")))
        # Leaving the setting on does not reissue a certificate that already matches.
        before = self.files()
        self.assertNotIn("RESTARTED", self.apply("renamed.example.org", overwrite=True))
        self.assertEqual(self.files(), before)

    def test_a_failed_step_is_reported_with_its_code(self):
        blocker = self.folder / "not-a-folder"
        blocker.write_text("")
        self.paths["key"] = blocker / "self-key"
        output = self.apply("new.example.org", expected=2)
        self.assertIn("ERROR LIMS-SSL-002", output)
        self.assertIn("Look for the self-signed certificate and key", output)


if __name__ == "__main__":
    unittest.main()
