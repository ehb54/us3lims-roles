"""Exercise report and configuration collection with synthetic local hosts."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]


class ReportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.inventory = self.work / "hosts"
        self.inventory.write_text(
            "[academichostswithdbs]\nfirst ansible_connection=local\nsecond ansible_connection=local\n"
        )

    def collect(self, fail=False):
        # Stand in for gpg so a test never reads the operator's keyring.
        tool = self.work / "gpg"
        tool.write_text("""#!/bin/sh
set -eu
for input do :; done
read -r secret
[ "$secret" = "private-fixture" ] || exit 2
[ -f "$input" ] || exit 3
if [ -f ../fail ] && [ "$input" = second.ini ]; then exit 4; fi
printf 'encrypted' > "$input.gpg"
""")
        tool.chmod(0o755)
        names = ["first.ini", "second.ini"]
        for name in names:
            (self.work / name).write_text("synthetic data")
        variables = dict(
            ansible_become=False, pw="private-fixture",
            config_dir=str(self.work / "{{ inventory_hostname }}"),
            config_files=names, config_files_full_path=[str(self.work / n) for n in names],
            ansible_python_interpreter=sys.executable,
        )
        result = subprocess.run(
            ["ansible-playbook", "-i", str(self.inventory), "getconfigs-playbook.yml",
             "-e", json.dumps(variables)], cwd=ROOT, text=True, timeout=90,
            env=dict(os.environ, PATH=str(self.work) + os.pathsep + os.environ["PATH"],
                     ANSIBLE_NOCOLOR="1"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        self.assertNotIn("private-fixture", result.stdout)
        self.assertEqual(result.returncode, 2 if fail else 0, result.stdout)
        return result.stdout

    def test_staged_encryption(self):
        self.collect()
        for host in ("first", "second"):
            dest = self.work / host
            self.assertEqual({p.name for p in dest.iterdir()}, {"first.ini.gpg", "second.ini.gpg"})
            self.assertEqual(dest.stat().st_mode & 0o777, 0o700)
            for item in dest.iterdir():
                self.assertEqual(item.read_text(), "encrypted")
                self.assertEqual(item.stat().st_mode & 0o777, 0o600)
        failed = self.work / "first"
        (failed / "fail").touch()
        (failed / "first.ini.gpg").write_text("previous")
        output = self.collect(fail=True)
        self.assertIn("Remove this run's staged files", output)
        self.assertEqual((failed / "first.ini.gpg").read_text(), "previous")
        self.assertEqual({p.name for p in failed.iterdir()}, {"first.ini.gpg", "second.ini.gpg", "fail"})

    def test_summaries_use_only_current_hosts_and_preserve_previous_output_on_failure(self):
        # Use the production aggregation tasks with synthetic inputs. No PHP,
        # remote login, report generation or privileged operations are needed.
        def summary(name):
            play = yaml.safe_load((ROOT / f"{name}-playbook.yml").read_text())[0]
            return play["pre_tasks"][-1]

        email = summary("email")
        for key in ("owner", "group"):
            email["ansible.builtin.copy"].pop(key)
        metadata = summary("metadata")
        metadata.pop("become_user")
        metadata["become"] = False
        day = self.work / "today"
        for host in ("first", "second", "stale"):
            folder = day / host / "training"
            folder.mkdir(parents=True)
            (folder / f"{host}_metadata.csv").write_text(f"host,id\n{host},1\n\n")

        play = self.work / "reports.yml"
        play.write_text(yaml.safe_dump([dict(
            hosts="academichostswithdbs", gather_facts=False, strategy="linear",
            vars=dict(local_date={"stdout": "today"}, email_dir=str(self.work),
                      metadata_dir=str(self.work), training_directory="/tmp/training",
                      get_metadata=True, ansible_python_interpreter=sys.executable),
            tasks=[{"ansible.builtin.set_fact": {
                "email_output": {"stdout_lines": ["shared@example.invalid", "{{ inventory_hostname }}@example.invalid"]}
            }}, email, metadata],
        )]))

        def run(expected):
            result = subprocess.run(["ansible-playbook", "-i", str(self.inventory), str(play)],
                                    text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            self.assertEqual(result.returncode, expected, result.stdout)
            return result.stdout

        run(0)
        self.assertEqual((day / "email_summary.txt").read_text().splitlines(),
                         ["first@example.invalid", "second@example.invalid", "shared@example.invalid"])
        csv = day / "summary_metadata.csv"
        self.assertEqual(csv.read_text(), "host,id\nfirst,1\nsecond,1\n")
        self.assertNotIn("changed: [", run(0))
        (day / "first/training/first_metadata.csv").unlink()
        self.assertIn("Missing report for first", run(2))
        self.assertEqual(csv.read_text(), "host,id\nfirst,1\nsecond,1\n")
