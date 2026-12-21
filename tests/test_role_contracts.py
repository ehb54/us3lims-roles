"""Controller regressions. Use production task expressions with synthetic results."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return yaml.safe_load((ROOT / path).read_text())


def check_tasks(tasks, variables, expected=0):
    # A future edit to production tasks must not let this test provision localhost.
    safe = {"ansible.builtin.assert", "ansible.builtin.set_fact", "name", "loop",
            "loop_control", "when", "vars", "tags", "ansible.builtin.fail", "ansible.builtin.debug"}
    for task in tasks:
        if set(task) - safe:
            raise AssertionError(task["name"])
    with tempfile.TemporaryDirectory() as folder:
        play = Path(folder, "checks.yml")
        play.write_text(yaml.safe_dump([dict(hosts="localhost", gather_facts=False,
                                              vars=variables, tasks=tasks)]))
        result = subprocess.run(
            ["ansible-playbook", "-i", "localhost,", "-c", "local", str(play)],
            cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env=dict(os.environ, ANSIBLE_NOCOLOR="1"), timeout=45,
        )
    if result.returncode != expected or "changed=0" not in result.stdout:
        raise AssertionError(result.stdout)
    return result.stdout


class RoleContracts(unittest.TestCase):
    def test_mpich_rebuild_decision(self):
        verify = load("roles/build-mpich/tasks/verify.yml")[-1]
        decision = load("roles/build-mpich/tasks/inspect.yml")[-1]
        for version, available, previous, current in [
            ("4.2.3", True, "same", True),
            ("4.2.2", True, "same", False),
            ("4.2.3", False, "same", False),
            ("4.2.3", True, "changed", False),
        ]:
            with self.subTest(version=version, available=available, previous=previous):
                check_tasks([verify, decision, {"ansible.builtin.assert": {
                    "that": "mpich_build_current | bool == expected"}}], {
                        "mpich_files": {"results": [{"stat": {"exists": available}}]},
                        "mpich_installed": {"rc": 0, "stdout": "MPICH Version: " + version},
                        "mpich_version": "v4.2.3", "mpich_build_id": "same",
                        "mpich_previous": {"rc": 0, "stdout": previous}, "expected": current,
                    })

    def test_admin_selection(self):
        validate = load("roles/config-lims-admin/tasks/validate.yml")
        select = next(t for t in load("roles/config-lims-admin/tasks/main.yml")
                      if "lims_initial_admins" in t.get("ansible.builtin.set_fact", {}))
        for key_map in [{}, {"root": "invalid"}, {"operator": "missing-key"}]:
            self.assertIn("failed=1", check_tasks(validate, {"lims_admin_public_keys": key_map}, 2))
        for existing in (False, True):
            check_tasks(validate + [select, {"ansible.builtin.assert": {"that": [
                "lims_initial_admins == ['operator']", "lims_admin_fresh | bool == expected",
            ]}}], {
                "lims_admin_public_keys": {"operator": "ssh-ed25519 AAAA fixture"},
                "lims_admin_accounts_provisioned": {"stat": {"exists": False}},
                "lims_admin_accounts_pending": {"stat": {"exists": False}},
                "lims_admin_global_config_existed_already": {"stat": {"exists": existing}},
                "expected": not existing,
            })

    def test_maintenance_contract(self):
        snapshots = load("roles/lims_maintenance/vars/main.yml")["lims_maintenance_snapshots"]
        for path, operation, suffix in [
            ("install-lims-server-playbook.yml", "preflight", "preflight"),
            ("roles/config-lims-lims/tasks/lims-tasks.yml", "host", "idle"),
            ("roles/install-demo-dbinst/tasks/main.yml", "demo", "idle-demo"),
        ]:
            tasks = load(path)
            if operation == "preflight":
                tasks = tasks[0]["tasks"][1]["block"]
            calls = [t for t in tasks if t.get("ansible.builtin.include_role") == {"name": "lims_maintenance"}]
            self.assertEqual([t["vars"]["lims_maintenance_operation"] for t in calls], [operation])
            self.assertEqual(snapshots[operation], "/etc/crontab.pre-upgrade-" + suffix)
        cleanup = load("roles/lims_maintenance/tasks/main.yml")[-1]["always"][0]
        self.assertEqual(cleanup["block"][0]["ansible.builtin.import_tasks"], "restore.yml")
        self.assertEqual(cleanup["always"][0]["ansible.builtin.include_role"]["tasks_from"], "resume.yml")

    def test_dbutils_result_handling(self):
        tasks = load("roles/lims_maintenance/tasks/apply.yml")[1:]
        for busy, rc, failures, instances, stderr, expected in [
            (False, 0, 0, 0, "", "ok"),
            (False, 1, 2, 2, "", "ok"),
            (False, 1, 2, 1, "", "fail"),
            (False, 1, 0, 0, "the host is not idle", "retry"),
            (True, None, 0, 0, "", "retry"),
        ]:
            result = {"skipped": True} if busy else {
                "rc": rc, "stderr": stderr,
                "stdout": f"SUMMARY failures={failures} instance_failures={instances}",
            }
            assertion = {"ansible.builtin.assert": {"that": "(lims_upgrade_not_run is defined) == retry"}}
            output = check_tasks(tasks + [assertion], {
                "lims_host_busy": busy, "lims_maintenance_result": result,
                "lims_maintenance_caller": "config-lims-lims", "retry": expected == "retry",
            }, 2 if expected == "fail" else 0)
            if expected == "fail":
                self.assertIn("failed during dbutils convergence", output)

    def test_runtime_detection_and_manifest(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for tool in ("mpirun", "us_mpi_analysis"):
                path = root / tool
                path.write_text("#!/bin/sh\nexit 0\n")
                path.chmod(0o755)
            init = root / "modules.sh"
            init.write_text(f'export PATH="{folder}:$PATH"\nmodule() {{ :; }}\n'
                            f'ldd() {{ echo "libmpi.so => {folder}/libmpi.so"; }}\n')
            manifest = root / "runtime.json"
            runtime = dict(implementation="mpich", mpi_module="test", analysis_module="test",
                           library_prefix=folder + "/", analysis_binary=str(root / "us_mpi_analysis"))
            play = root / "runtime.yml"
            play.write_text(yaml.safe_dump([dict(
                hosts="localhost", gather_facts=False, roles=["config-lims-mpi-runtime"],
                vars=dict(lims_mpi_candidates=[runtime], lims_modules_init=str(init),
                          lims_mpi_manifest=str(manifest), NO_LIMS=True),
            )]))
            for record, expected in [(None, 0), (runtime, 0),
                                     (dict(runtime, analysis_binary="/wrong"), 2)]:
                if record:
                    manifest.write_text(json.dumps(record))
                run = subprocess.run(
                    ["ansible-playbook", "-i", "localhost,", "-c", "local",
                     "-e", "ansible_become=false", str(play)], text=True,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45,
                    env=dict(os.environ, ANSIBLE_ROLES_PATH=str(ROOT / "roles")),
                )
                self.assertEqual(run.returncode, expected, run.stdout)
                self.assertIn("changed=0", run.stdout)

    def test_partial_mpi_build(self):
        with tempfile.TemporaryDirectory() as folder:
            utils = Path(folder, "us3/us3-nodb/utils")
            utils.mkdir(parents=True)
            (utils / "Makefile").write_text("clean:\n\t@touch cleaned\n")
            play = Path(folder, "clean.yml")
            play.write_text(yaml.safe_dump([dict(hosts="localhost", gather_facts=False,
                                                 roles=["clean-us-mpi"], vars={"user_home": folder})]))
            subprocess.run(["ansible-playbook", "-i", "localhost,", "-c", "local",
                            "-e", "ansible_become=false", str(play)], check=True,
                           env=dict(os.environ, ANSIBLE_ROLES_PATH=str(ROOT / "roles")),
                           stdout=subprocess.PIPE, timeout=45)
            self.assertTrue((utils / "cleaned").exists())

    def test_priority_restart_condition(self):
        task = load("roles/lims_service_priority/tasks/main.yml")[0]["block"][-2]
        for actual, restart in [("10", False), ("0", True)]:
            check_tasks([{"ansible.builtin.assert": {
                "that": "(" + task["when"] + ") == expected"}}],
                {"lims_service_priority_live": {"stdout": actual}, "lims_service_priority_nice": 10,
                 "expected": restart})


if __name__ == "__main__":
    unittest.main()
