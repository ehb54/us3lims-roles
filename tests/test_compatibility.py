"""Exercise the actual server entry points on the controller without provisioning."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
LEGACY = "install-lims-server-playbook.yml"
QT5 = {"qt_major_version": "5.15", "qt_version": "5.15.19"}
QT6 = {"qt_major_version": "6.12", "qt_version": "6.12.0"}
LIMS42 = {"site_release": "release-2026-Q3", "site_release_version": "4.2.0"}
LIMS43 = {"site_release": "main", "site_release_version": "4.3.0-dev"}


class CompatibilityTests(unittest.TestCase):
    def test_qt_plays_target_only_explicit_inventory_members(self):
        with tempfile.TemporaryDirectory() as folder:
            inventory = Path(folder, "hosts")
            for play in ("install-qt6-playbook.yml", "upgrade-qt-playbook.yml"):
                for group in ("", "[qt_targets]\nqt_fixture\n"):
                    with self.subTest(play=play, group=group):
                        inventory.write_text("[other]\nother_fixture\n" + group)
                        output = subprocess.check_output(
                            ["ansible-playbook", "-i", str(inventory), play, "--list-hosts"],
                            cwd=ROOT, text=True, timeout=45,
                        )
                        self.assertNotIn("other_fixture", output)
                        self.assertEqual("qt_fixture" in output, bool(group), output)

    def check_request(self, el, settings, error=None, play="site.yml", tag="compatibility"):
        host = "lims_servers" if play == "site.yml" else "example-host"
        inputs = {
            "ansible_facts": {"os_family": "RedHat", "distribution_major_version": str(el)},
            "ansible_fqdn": "test.invalid",
            "ansible_nodename": "test.invalid",
            "ansible_become": False,
            **settings,
        }
        result = subprocess.run(
            ["ansible-playbook", "-i", host + ",", "-c", "local", "--check",
             "--tags", tag, play, "-e", json.dumps(inputs)],
            cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env=dict(os.environ, ANSIBLE_GATHERING="explicit", ANSIBLE_NOCOLOR="1",
                     ANSIBLE_STDOUT_CALLBACK="default"),
            timeout=45,
        )
        self.assertNotIn("private-fixture", result.stdout)
        self.assertEqual(result.returncode, 2 if error else 0, result.stdout)
        self.assertIn("changed=0", result.stdout)
        self.assertNotIn("no hosts matched", result.stdout)
        if error:
            self.assertIn(error, result.stdout)
        else:
            self.assertIn("Require all component refs", result.stdout)
            self.assertIn("ok: [" + host + "]", result.stdout)

    def test_site_inputs(self):
        credentials = dict.fromkeys((
            "us3_db_pass", "root_db_pass", "admins_db_pass", "gbl_db_pass",
            "us3php_db_pass", "limsadmin_db_pass", "postfix_relay_smtp_user",
            "postfix_relay_smtp_password",
        ), "private-fixture")
        inputs = dict(LIMS42, **QT5, **credentials, lims_operation="install",
                      ansible_processor_vcpus=4, rtunnel_service_port=22011,
                      lims_admin_public_keys={"operator": "ssh-ed25519 AAAA"})
        for play in ("site.yml", LEGACY):
            self.check_request(8, inputs, play=play, tag="site-inputs")
        self.check_request(8, dict(inputs, lims_update_people_databases=["uslims3_Lab", "uslims3_Core"]),
                           play=LEGACY, tag="site-inputs")
        # Only a server that sends mail through a relay with a login needs its credentials.
        no_relay = {k: v for k, v in inputs.items() if not k.startswith("postfix_relay_smtp")}
        self.check_request(8, no_relay, "Set postfix", play=LEGACY, tag="site-inputs")
        for choice in ("postfix_relay_enabled", "postfix_relay_login"):
            self.check_request(8, dict(no_relay, **{choice: False}), play=LEGACY, tag="site-inputs")
        for overrides, error in [
            ({"lims_update_people_databases": "uslims3_Demo"}, "Supply a list"),
            ({"lims_update_people_databases": ["uslims3_*"]}, "Supply a list"),
            ({"lims_update_people_databases": ["uslims3_global"]}, "Supply a list"),
            ({"root_db_pass": ""}, "Set root_db_pass"),
            ({"admins_db_pass": "private-fixture'bad"}, "Set admins_db_pass"),
            ({"postfix_relay_smtp_password": "put_app_password_here"}, "Set postfix"),
            ({"rtunnel_service_port": "220XX"}, "Check TLS"),
            ({"submit_remoteonly": "bogus"}, "Check TLS"),
            ({"slurm_cores": 5}, "Check TLS"),
            ({"submit_localonly": True, "submit_remoteonly": True}, "Check TLS"),
        ]:
            with self.subTest(field=next(iter(overrides))):
                self.check_request(8, {**inputs, **overrides}, error, tag="site-inputs")

    def test_installer_selection(self):
        for play in ("site.yml", LEGACY):
            inputs = dict(LIMS43, **QT6, lims_operation="install")
            self.check_request(10, dict(inputs, lims_install_method="source", lims_install_demo=False), play=play)
            for method in ("package", "bundle", "", "soruce", None):
                with self.subTest(play=play, method=method):
                    self.check_request(10, dict(inputs, lims_install_method=method),
                                       "Unsupported installation method", play=play)
            self.check_request(8, dict(inputs, lims_slurm_rpms={}), "Supply lims_slurm_rpms", play=play)
            self.check_request(10, dict(inputs, lims_install_demo="typo"), "lims_install_demo", play=play)

    def test_gmp_validation_desktop(self):
        settings = dict(LIMS43, **QT6, lims_operation="install", lims_validation_gmp=True,
                        remote_desktop="gnome-rdp", lims_enable_gmp=True, lims_enable_pam=True)
        self.check_request(10, settings)
        for change in [dict(remote_desktop="tigervnc"), dict(remote_desktop="xrdp"), dict(lims_enable_pam=False)]:
            self.check_request(10, {**settings, **change}, "GMP validation requires")
        self.check_request(10, dict(settings, lims_validation_gmp=False, remote_desktop="tigervnc"))

    def test_offline_profile_at_both_entry_points(self):
        names = ["us3_sql", "us3lims_dbutils", "us3lims_gridctl", "us3lims_common", "us3lims_webinfo",
                 "us3lims_newinst", "us3lims_dbinst"]
        items = [dict(kind="git_bundle", name=name, commit="a" * 40, path=name + ".bundle") for name in names]
        items.extend(dict(name=name, kind="runtime_archive", path=name + ".tar") for name in ["desktop", "analysis"])
        items.append(dict(kind="rpm", name="base", path="base.rpm"))
        for item in items:
            item["sha256"] = "b" * 64
        settings = dict(LIMS43, **QT6, lims_operation="install", lims_packages_channel="nightly",
                        ansible_facts=dict(os_family="RedHat", distribution_major_version="10",
                                           distribution="OracleLinux", architecture="x86_64"),
                        lims_packages_platform=dict(id="ol10", architecture="x86_64", version="4.3.0-dev",
                                                    qt="6.12.0", qwt="6.3.0"),
                        lims_packages_artifacts=items, lims_packages_root="/opt/input",
                        lims_packages_required=["desktop", "analysis"])
        for play, method in [("site.yml", "bundle"), (LEGACY, "package")]:
            inputs = dict(settings, lims_install_method=method)
            self.check_request(10, inputs, play=play)
            self.check_request(10, dict(inputs, lims_packages_artifacts=items[1:]),
                               "Supply the matching OL10", play=play)
        native = [dict(name=name, path=name + ".tar", sha256="a" * 64,
                       kind="rpm_repository" if name == "offline" else "runtime_archive")
                  for name in ("offline", "desktop", "analysis", "hostnative")]
        inputs = dict(settings, lims_install_method="package", lims_install_demo=False, lims_packages_artifacts=native)
        self.check_request(10, inputs)
        for invalid in [dict(lims_install_demo=True), dict(lims_packages_channel="release"),
                        dict(lims_packages_artifacts=native[:-1]), dict(lims_packages_artifacts=native + items[:1])]:
            self.check_request(10, dict(inputs, **invalid), "Supply the matching OL10")
        self.check_request(10, dict(settings, lims_install_method="bundle", self_signed="no"),
                           "Supply the matching OL10")

    def test_matrix(self):
        for release in (LIMS42, LIMS43):
            for el in (8, 10):
                for qt in (QT5, QT6):
                    allowed = ((el == 8 and qt == QT5) or
                               (release == LIMS43 and qt == QT6))
                    with self.subTest(el=el, release=release, qt=qt):
                        self.check_request(el, dict(release, **qt, lims_operation="install"),
                                           None if allowed else "Unsupported combination")

    def test_legacy_command(self):
        self.check_request(8, {}, play=LEGACY)
        self.check_request(8, LIMS42, play=LEGACY)
        for flag in (False, "false"):
            self.check_request(8, dict(LIMS42, lims_operation="install", NO_LIMS=flag))
        self.check_request(10, dict(LIMS43, **QT6), play=LEGACY)
        self.check_request(10, dict(LIMS42, **QT6, lims_os_upgrade=True),
                           "Unsupported combination", LEGACY)
        self.check_request(10, dict(LIMS43, **QT5, qt_installed_details={"stat": {"exists": True}}),
                           "Select Qt 6", LEGACY)

    def test_install_requires_explicit_inputs(self):
        for settings in ({}, LIMS42, {"lims_operation": "install"},
                         dict(LIMS42, lims_operation="upgrade"),
                         dict(LIMS42, lims_operation="install", lims_os_upgrade=True)):
            with self.subTest(settings=settings):
                self.check_request(8, settings, "supports lims_operation=install")

    def test_invalid_input(self):
        for el, overrides, error in [
            (8, {"NO_LIMS": "bogus"}, "NO_LIMS must be"),
            (8, {"NO_LIMS": "true"}, "NO_LIMS must be"),
            (9, {}, "Unsupported combination"),
            (8, {"site_release_version": "4.9.0"}, "Unsupported combination"),
            (8, {"site_release_version": "4.3"}, "Set site_release"),
            (8, {"site_release": ""}, "Set site_release"),
            (8, {"qt_major_version": "6.2"}, "major.minor"),
            (8, {"qt_version": "6.12"}, "major.minor"),
            (8, {"utils_branch": "wrong"}, "utils_branch is 'wrong'"),
        ]:
            with self.subTest(el=el, overrides=overrides):
                self.check_request(el, {**LIMS43, **QT6, "lims_operation": "install",
                                        **overrides}, error)

    def test_inventory_overrides(self):
        # Exercise the real play's defaults and imports without provisioning.
        play = yaml.safe_load((ROOT / LEGACY).read_text())[0]
        play["pre_tasks"].append({
            "name": "Verify site overrides",
            "ansible.builtin.assert": {"that": [
                "admin_email == 'site@example.invalid'", "self_signed == 'no'",
                "org_name == 'Fixture'", "slurm_md5 == 'fixture'",
                "sql_branch == 'fixture'", "qt_version == '6.12.0'",
            ]}, "tags": ["compatibility"],
        })
        with tempfile.TemporaryDirectory() as folder:
            inventory = Path(folder, "inventory.yml")
            inventory.write_text(yaml.safe_dump({"all": {"hosts": {"example-host": {
                "admin_email": "site@example.invalid", "self_signed": "no",
                "org_name": "Fixture", "slurm_md5": "fixture",
                "site_release": "fixture", "site_release_version": "4.3.0-dev", **QT6,
            }}}}))
            entry = Path(folder, "server.yml")
            entry.write_text(yaml.safe_dump([play], sort_keys=False))
            facts = {"ansible_facts": {"os_family": "RedHat", "distribution_major_version": "10"},
                     "ansible_fqdn": "test.invalid", "ansible_nodename": "test.invalid",
                     "ansible_become": False}
            result = subprocess.run(
                ["ansible-playbook", "-i", str(inventory), "-c", "local", "--check",
                 "--tags", "compatibility", str(entry), "-e", json.dumps(facts)],
                env=dict(os.environ, ANSIBLE_ROLES_PATH=str(ROOT / "roles"),
                         ANSIBLE_GATHERING="explicit", ANSIBLE_NOCOLOR="1"),
                cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=45,
            )
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("Verify site overrides", result.stdout)
            self.assertIn("changed=0", result.stdout)

    def test_preflight_order(self):
        server = yaml.safe_load((ROOT / LEGACY).read_text())[0]
        lock, install = server["tasks"]
        self.assertEqual(lock["ansible.builtin.command"]["argv"][0], "mkdir")
        unlock = install["always"][0]
        self.assertEqual(unlock["ansible.builtin.command"]["argv"], ["rmdir", lock["ansible.builtin.command"]["argv"][-1]])
        tasks = server["pre_tasks"] + install["block"]

        def position(key, value):
            return next(i for i, task in enumerate(tasks) if task.get(key) == value)

        gate = position("ansible.builtin.import_role",
                        {"name": "release-gate", "tasks_from": "compatibility"})
        bootstrap = position("ansible.builtin.import_role",
                             {"name": "config-lims-repo", "tasks_from": "bootstrap"})
        self.assertTrue(all("ansible.builtin.assert" in t or "ansible.builtin.set_fact" in t
                            for t in tasks[:gate]))
        checkouts = position("ansible.builtin.import_role",
                             {"name": "release-gate", "tasks_from": "checkouts.yml"})
        state = position("ansible.builtin.import_role",
                         {"name": "config-lims-lims", "tasks_from": "install-state.yml"})
        self.assertLess(gate, checkouts)
        self.assertLess(checkouts, state)
        self.assertLess(state, bootstrap)
        preflight = position("ansible.builtin.include_role", {"name": "lims_maintenance"})
        self.assertLess(state, preflight)
        self.assertLess(preflight, bootstrap)
        self.assertLess(bootstrap, position("name", "Update system"))
        web = position("ansible.builtin.import_role", {"name": "config-web-hardening"})
        lims = position("ansible.builtin.import_role", {"name": "config-lims-lims"})
        self.assertTrue(any(t.get("ansible.builtin.meta") == "flush_handlers" for t in tasks[web + 1:lims]))


if __name__ == "__main__":
    unittest.main()
