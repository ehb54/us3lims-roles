"""Controller regressions. Use production task expressions with synthetic results."""

import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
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


class OfflinePackageSetTest(unittest.TestCase):
    def test_the_compressor_the_daily_backup_uses_by_default_is_installed(self):
        # uslims_daily_backup.php compresses with "pigz -f" unless db_config.php says otherwise,
        # and stops after the first database when it is missing.
        command = load("roles/lims_packages/tasks/install.yml")[0]["ansible.builtin.script"]["cmd"]
        self.assertIn("pigz", command.split())


class RoleContracts(unittest.TestCase):
    def test_packaged_sql_identity_requires_matching_manifest(self):
        tasks = load("roles/release-gate/tasks/checkout.yml")
        block = next(task["block"] for task in tasks if "block" in task and "SQL" in task["name"])
        for version, commit, expected in [("4.3.0-dev", "a" * 40, 0),
                                          ("4.2.0", "a" * 40, 2),
                                          ("4.3.0-dev", "", 2)]:
            component = dict(version=version, commit=commit)
            data = json.dumps({"components": {"docker/mariadb/sql": component}})
            manifest = dict(content=base64.b64encode(data.encode()).decode())
            check_tasks([block[1]], dict(release_gate_manifest=manifest,
                                         site_release_version="4.3.0-dev"), expected)

    def test_offline_php_includes_dbutils_and_migration_functions(self):
        install = load("roles/lims_packages/tasks/install.yml")[0]
        packages = install["ansible.builtin.script"]["cmd"].split()
        for name in ("php-process", "php-xml"):
            self.assertIn(name, packages)
        verify = next(task for block in load("roles/lims_packages/tasks/activate.yml")
                      for task in block.get("block", []) if task["name"].startswith("Verify packaged PHP"))
        php = verify["loop"][0][-1]
        for function in ("posix_getpwuid", "posix_geteuid", "simplexml_load_string", "DOMDocument"):
            self.assertIn(function, php)


    def test_listener_config_waits_for_installed_unit(self):
        config = next(t for t in load("roles/config-lims-us3-user/tasks/main.yml")
                      if t["name"].startswith("Write listen-config.php"))
        self.assertNotIn("notify", config)
        service = load("roles/start-lims-services/tasks/main.yml")
        start = next(i for i, t in enumerate(service) if t.get("ansible.builtin.service", {}).get("name") == "us3-listen")
        stale = next(i for i, t in enumerate(service) if t.get("register") == "lims_listen_stale")
        self.assertLess(start, stale)
        self.assertIn("bin/listen-config.php", service[stale]["ansible.builtin.shell"])


    def test_desktop_launchers_follow_installed_programs(self):
        roles = ROOT / "roles"
        favorites = roles / "config-lims-gui/templates/00-favorite-apps.j2"
        toolbar = roles / "install-vncserver-el10/templates/icewm-toolbar.j2"
        icons = load("roles/config-lims-gui/tasks/desktops.yml")[1]["loop"]
        tasks = [{"ansible.builtin.set_fact": {
            "favorites": "{{ lookup('template', '" + str(favorites) + "') }}",
            "toolbar": "{{ lookup('template', '" + str(toolbar) + "') }}",
            "icons": icons,
        }}, {"ansible.builtin.assert": {"that": [
            "('us_somo.desktop' in favorites) == expected",
            "('us_somo.desktop' in icons) == expected",
            "('us3_somo' in toolbar) == expected",
            "('us_comproject.desktop' in favorites) == install_commercial",
            "'ultrascan.desktop' in icons and 'ultrascan.desktop' in favorites",
        ]}}]
        for settings in [{}, {"lims_desktop_has_somo": False}, {"lims_desktop_has_somo": True}]:
            check_tasks(tasks, dict(settings, expected=settings.get("lims_desktop_has_somo", True),
                                    install_commercial=bool(settings), qt_version="6.12.0", qwt_version="6.3.0"))

    def test_database_tls_selection(self):
        main = load("roles/config-lims-database/tasks/main.yml")
        tasks = load("roles/config-lims-database/tasks/engine.yml")
        tls = next(t for t in tasks if t["name"] == "Install the selected TLS material")
        self.assertTrue(tls["no_log"])
        self.assertFalse(tls["diff"])
        probe = {"ansible.builtin.debug": {"msg": tls["ansible.builtin.copy"]["src"]}, "loop": tls["loop"]}
        defaults = dict.fromkeys(["us3_db_pass", "gbl_db_pass", "root_db_pass", "us3php_db_pass", "admins_db_pass"], "fixture")
        for settings, expected in [({}, "server-key.pem"), ({"NO_LIMS": True}, "server-key.pem-2024"),
                                   ({"NO_LIMS": True, "lims_database_tls_dir": "/test"}, "/test/server-key.pem")]:
            result = check_tasks([main[0], tasks[0], probe], {**defaults, **settings})
            self.assertIn('"' + expected + '"', result)
        for required in (main[0], tasks[0]):
            check_tasks([required], dict(defaults, lims_database_tls_dir="relative"), expected=2)

    def test_database_engine_defaults_keep_the_production_server_unchanged(self):
        defaults = load("roles/config-lims-database/defaults/main.yml")
        self.assertEqual(defaults["lims_database_bind_address"], "0.0.0.0")
        self.assertIs(defaults["lims_database_tls_install"], True)
        self.assertIs(defaults["lims_database_restart_on_change"], False)
        self.assertNotIn("lims_db_charset_standard", defaults)

    def test_database_engine_restarts_only_when_allowed_and_changed(self):
        tasks = load("roles/config-lims-database/tasks/engine.yml")
        restart = next(t for t in tasks if t.get("ansible.builtin.systemd_service", {}).get("state") == "restarted")
        names = ["mariadb_limits", "mariadb_tls", "mariadb_my_cnf", "mariadb_settings_legacy", "mariadb_settings",
                 "charset_standard_cnf", "charset_standard_removed", "mariadb_started"]
        cases = [(name, True, name != "mariadb_started") for name in names]
        cases += [(None, True, False), ("mariadb_settings", False, False)]
        checks, results = [], []
        for changed, allowed, expected in cases:
            values = {name: {"changed": name == changed} for name in names}
            values.update(lims_database_restart_on_change=allowed)
            fact = "restarted_{}".format(len(results))
            checks.append({"ansible.builtin.set_fact": {fact: True}, "when": restart["when"], "vars": values})
            results.append("({} is defined) == {}".format(fact, expected))
        checks.append({"ansible.builtin.assert": {"that": results}})
        check_tasks(checks, {})

    def test_el10_database_uses_one_thread_per_connection(self):
        tasks = load("roles/config-lims-database/tasks/mariadb-server-settings.yml")
        block = tasks[1]["ansible.builtin.blockinfile"]["block"]
        check = {"vars": {"settings": block}, "ansible.builtin.assert": {"that": [
            "settings.splitlines() | select('match', '^thread-handling') | list"
            " == ['thread-handling         = ' ~ expected]"]}}
        for major, expected in (("8", "pool-of-threads"), ("10", "one-thread-per-connection")):
            check_tasks([check], {"ansible_facts": {"distribution_major_version": major},
                                  "innodb_buffer_pool_size": "1G", "expected": expected})

    def test_smoke_jobs_fit_the_slurm_node(self):
        templates = ROOT / "roles/build-us-mpi/templates"
        tasks = []
        for name in ("testslurm", "testanalysis"):
            path = templates / (name + ".sh.j2")
            tasks.append({
                "name": "Check " + name,
                "vars": {"script": "{{ lookup('template', '" + str(path) + "') }}"},
                "ansible.builtin.assert": {"that": [
                    "script.splitlines() | select('match', '^#SBATCH -n ') | list == ['#SBATCH -n ' ~ expected]",
                    "'$SLURM_NTASKS' in script",
                ]},
            })
        for cores, expected in (("4", 4), (8, 8), (16, 8)):
            check_tasks(tasks, dict(slurm_cores=cores, expected=expected,
                                    mpi_test_path="/tmp/fixture", slurm_sbatch_extras=""))

    def test_repeat_requires_completed_same_release(self):
        state = load("roles/config-lims-lims/tasks/install-state.yml")
        block = next(t["block"] for t in state if "completed installation" in t["name"])
        guards = [t for t in block if "ansible.builtin.assert" in t]
        self.assertEqual(len(guards), 2)
        present = {"stat": {"isreg": True}}
        missing = {"stat": {"exists": False}}
        inputs = dict(lims_repeat_pending=missing, lims_preflight_global_config=present,
                      uslims_upgrade_preflight_script=present, site_release_version="4.3.0",
                      lims_repeat_version={"content": "NC4zLjAK"})
        check_tasks(guards, inputs)
        for override in (dict(lims_repeat_pending={"stat": {"exists": True}}),
                         dict(lims_preflight_global_config=missing), dict(uslims_upgrade_preflight_script=missing),
                         dict(site_release_version="4.2.0"), dict(lims_os_upgrade=True), dict(NO_LIMS=True)):
            check_tasks(guards, {**inputs, **override}, expected=2)
        finish = load("roles/config-lims-lims/tasks/finish.yml")[-1]
        check_tasks([finish], dict(lims_repeat_install=True, lims_upgrade_not_run=["busy"],
                                   lims_fresh_install_pending=missing), expected=2)

    def test_binary_repeat_requires_same_selection(self):
        state = load("roles/config-lims-lims/tasks/install-state.yml")
        guard = next(t for t in state if "Refuse implicit" in t["name"])
        identity = {"version": "4.3.0-dev", "digests": {"desktop": "a" * 64}}
        checksum = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        exists = {"stat": {"exists": True}}
        inputs = dict(lims_packages_identity=identity, lims_install_method="bundle",
                      lims_package_record={"stat": {"exists": True, "checksum": checksum}},
                      lims_preflight_global_config=exists, uslims_upgrade_preflight_script=exists)
        check_tasks([guard], inputs)
        for override in (dict(lims_install_method="source"), dict(lims_packages_identity={"version": "other"}),
                         dict(lims_package_record={"stat": {"exists": False}})):
            check_tasks([guard], {**inputs, **override}, expected=2)

    def test_server_uses_single_lock_and_shared_configuration(self):
        tasks = load("install-lims-server-playbook.yml")[0]["tasks"][1]["block"]
        roles = [(t["ansible.builtin.import_role"], t.get("when", "")) for t in tasks if "ansible.builtin.import_role" in t]
        package_calls = [role["tasks_from"] for role, _ in roles if role["name"] == "lims_packages"]
        self.assertEqual(package_calls, ["verify-inputs", "install", "activate"])
        shared = {"config-lims-database", "config-lims-apache", "config-lims-php", "config-lims-lims",
                  "config-lims-slurm", "config-lims-mpi-runtime", "start-lims-services", "config-lims-backup"}
        for role, condition in roles:
            if role["name"] in shared:
                self.assertNotIn("lims_install_method", condition)
                shared.discard(role["name"])
            if role["name"].startswith("build-") and "tasks_from" not in role:
                self.assertIn("lims_install_method == 'source'", condition)
        self.assertFalse(shared)

    def test_repeat_requires_clean_dbutils_and_idle_queues(self):
        check = load("roles/lims_maintenance/tasks/repeat-status.yml")[-2]
        note = ("  [note ] --status: the host is running (gridctl service running; LIMS cron entries active; "
                "php /home/us3/lims/database/utils/uslims_upgrade.php --cron-off --apply turns them off); continuing read-only")
        summary = "SUMMARY failures=0 pending=0 input=0 changes=0 instance_failures=0"
        idle = dict(rc=0, stdout="", stderr="")
        for lines, queue, jobs, expected in [
                ([note, summary], "", "idle", True),
                ([note, summary], "123", "idle", False),
                ([note, summary], "", "busy", False),
                ([note, summary, summary], "", "idle", False),
                ([note, summary.replace("pending=0", "pending=1")], "", "idle", False),
                ([note, summary.replace("instance_failures=0", "instance_failures=1")], "", "idle", False),
                ([note.replace("gridctl", "squeue failed; gridctl"), summary], "", "idle", False),
                ([note, "  [busy ] active connection", summary], "", "idle", False)]:
            assertion = {"ansible.builtin.assert": {"that": ["lims_repeat_converged == expected"]}}
            check_tasks([check, assertion], dict(lims_repeat_status=dict(idle, stdout_lines=lines),
                        lims_repeat_queue=dict(idle, stdout=queue), lims_repeat_jobs=dict(idle, stdout=jobs),
                        expected=expected))

    def test_slurm_is_ready_before_dbutils(self):
        play = (ROOT / "install-lims-server-playbook.yml").read_text()
        probe = play.index("register: lims_queue_probe")
        self.assertLess(play.index("name: config-lims-slurm"), probe)
        self.assertLess(probe, play.index("- name: Install and configure LIMS"))
        self.assertIn("until: lims_queue_probe.rc == 0", play)

    def test_package_selection_requires_matching_platform_and_components(self):
        tasks = load("roles/lims_packages/tasks/validate.yml")[:2]
        item = dict(kind="runtime_archive", name="mpi", path="artifacts/mpi.tar", sha256="a" * 64)
        inputs = dict(ansible_facts=dict(distribution="OracleLinux", distribution_major_version="10",
                                         architecture="x86_64"), site_release_version="4.3.0-dev",
                      qt_version="6.12.0", lims_install_method="bundle", lims_packages_channel="nightly",
                      lims_packages_platform=dict(id="ol10", architecture="x86_64"), lims_packages_root="/opt/input",
                      lims_packages_required=["mpi"], lims_packages_artifacts=[item])
        check_tasks(tasks, inputs)
        for override in (dict(lims_packages_platform=dict(id="ol10", architecture="aarch64")),
                         dict(lims_packages_required=["mpi", "web"]), dict(lims_install_method="source"),
                         dict(lims_packages_artifacts=[dict(item, path="../outside")])):
            check_tasks(tasks, {**inputs, **override}, expected=2)

    def test_conversion_refuses_ambiguous_or_incomplete_results(self):
        tasks = load("roles/lims_maintenance/tasks/conversion.yml")[1:]
        clean = "SUMMARY failures=0 pending=0 input=0 changes=0 instance_failures=0"
        pending = clean.replace("pending=0", "pending=1")
        for step, rc, lines, expected in [
            ("check", 0, [pending], 0), ("verify", 0, [clean], 0),
            ("verify", 0, [pending], 2), ("apply", 1, [clean], 2),
            ("check", 0, [clean, clean], 2), ("check", 0, [], 2),
            ("check", 0, [clean.replace("input=0", "input=1")], 2),
            ("apply", 0, [clean.replace("instance_failures=0", "instance_failures=1")], 2),
        ]:
            result = check_tasks(tasks, dict(site_release_version="4.3.0-dev",
                                 lims_conversion_step=step, release_gate_instances={"files": []},
                                 lims_maintenance_conversion={"rc": rc, "stdout_lines": ["private diagnostic", *lines]}),
                                 expected=expected)
            self.assertNotIn("private diagnostic", result)

    def test_conversion_inputs_are_explicit_and_allowlisted(self):
        guard = load("convert.yml")[0]["tasks"][1]
        task = load("roles/lims_maintenance/tasks/conversion.yml")[0]
        probe = {"ansible.builtin.debug": {"msg": task["ansible.builtin.command"]["argv"]}, "vars": task["vars"]}
        probe["vars"]["lims_maintenance_password_argv"] = []
        bare = check_tasks([guard, probe], dict(lims_conversion_step="check"))
        self.assertNotIn("--single-tenant", bare)
        settings = dict(single_tenant="no", local_cluster="us3iab-node0", site_admin_email="ops@example.invalid")
        result = check_tasks([guard, probe], dict(lims_conversion_step="apply", lims_conversion_settings=settings))
        for value in ["--apply", "--default-local-cluster", "--single-tenant", "--site-admin-email", *settings.values()]:
            self.assertIn(value, result)
        for bad in [dict(single_tenant=True), dict(local_cluster="--apply"), dict(site_admin_email="a b"),
                    dict(accept_host_keys=True)]:
            check_tasks([guard], dict(lims_conversion_settings=bad), expected=2)

    def test_gridctl_requires_tenant_workers_except_on_confirmed_empty_server(self):
        query, classify, guard, _ = load("roles/start-lims-services/tasks/main.yml")[-4:]
        empty = dict(core=3, tenants=0, registrations=0)
        base = ["listen    11 running", "manage   12 running", "submit    not running", "esign    not running"]
        full = ["listen 11 running", "manage 12 running", "submit 13 running", "esign 14 running"]
        for counts, status, expected in [(empty, base, 0), (empty, base[1:], 2), (None, full, 0),
                                         (None, base, 2), (dict(empty, tenants=1), base, 2),
                                         (dict(empty, registrations=1), base, 2), (dict(empty, core=2), base, 2),
                                         (None, full[:3] + [full[0]], 2)]:
            inventory = dict(skipped=True) if counts is None else dict(query_result=[[counts]])
            check_tasks([classify, guard], dict(lims_tenant_inventory=inventory,
                                                lims_services_status=dict(stdout_lines=status)), expected)
        settings = dict(lims_install_demo=False, lims_pre_430=False, lims_installed_docroots=dict(matched=0))
        probe = {"ansible.builtin.set_fact": {"queried": True}, "when": query["when"]}
        for override in [{}, dict(lims_install_demo=True), dict(lims_export={}), dict(lims_pre_430=True),
                         dict(lims_installed_docroots=dict(matched=1)),
                         dict(lims_installed_docroots=dict(matched=0, skipped_paths={"site": "missing"}))]:
            check_tasks([probe, {"ansible.builtin.assert": {"that": "queried == expected"}}],
                        dict(settings, **override, queried=False, expected=not override))

    def test_overlay_uses_php_account_primary_group_like_dbutils(self):
        pool = (ROOT / "roles/config-lims-php/files/www.conf").read_text().splitlines()
        account = next(line.split("=", 1)[1].strip() for line in pool if line.startswith("user ="))
        users = load("roles/config-lims-us3-user/tasks/main.yml")
        user = next(t["ansible.builtin.user"] for t in users
                    if t.get("ansible.builtin.user", {}).get("name") == account)
        tasks = load("roles/config-lims-dbinst-base/tasks/main.yml")
        overlay = next(t["ansible.builtin.file"] for t in tasks
                       if t.get("ansible.builtin.file", {}).get("path", "").endswith("/instances"))
        self.assertEqual((overlay["owner"], overlay["group"], overlay["mode"]), (account, user["group"], "2750"))

    def test_instance_counts_exclude_upload_and_template_directories(self):
        for path in ["release-gate/tasks/checkouts.yml", "start-lims-services/tasks/main.yml"]:
            discovery = next(task["ansible.builtin.find"] for task in load("roles/" + path)
                             if task.get("ansible.builtin.find", {}).get("patterns") == "uslims3_*")
            self.assertCountEqual(discovery["excludes"], ["uslims3_newlims", "uslims3_data"])

    def test_qt6_build_space_only_applies_to_builds(self):
        tasks = load("roles/build-qt6/tasks/main.yml")
        build = next(t for t in tasks if "block" in t)
        space = dict(build["block"][1], when=build["when"])
        complete = [dict(stat=dict(isreg=True)) for _ in tasks[0]["loop"]]
        inputs = dict(qt6_files=dict(results=complete), qt6_pending=dict(stat=dict(exists=False)),
                      qt6_space=dict(stdout_lines=["Avail", "  1024"]))
        check_tasks([space], inputs)
        for change in [dict(qt_force_rebuild=True), dict(qt6_pending=dict(stat=dict(exists=True))),
                       dict(qt6_files=dict(results=complete[:-1] + [dict(stat=dict(exists=False))]))]:
            check_tasks([space], dict(inputs, **change), expected=2)
        inputs["qt_force_rebuild"] = True
        for free, expected in [(70 * 1024 ** 3, 0), (70 * 1024 ** 3 - 1, 2), ("unknown", 2)]:
            check_tasks([space], dict(inputs, qt6_space=dict(stdout_lines=["Avail", str(free)])), expected)

    def test_php_socket_recovery(self):
        task = next(t for t in load("roles/config-lims-php/tasks/main.yml") if t.get("register") == "lims_php_socket")
        self.assertEqual(task["notify"], "restart php-fpm")
        healthy = dict(exists=True, issock=True, pw_name="us3", gr_name="apache", mode="0660")
        guard = {"ansible.builtin.assert": {"that": ["(" + task["changed_when"] + ") == needs_restart"]}}
        for changes in [{}, dict(issock=False), dict(mode="0600"), dict(pw_name="root"), dict(gr_name="root"), dict(exists=False)]:
            stat = changes if "exists" in changes else {**healthy, **changes}
            check_tasks([guard], dict(lims_php_socket=dict(stat=stat), lims_php_pool_user="us3", needs_restart=bool(changes)))

    def test_us3_sources_are_installed_unless_the_caller_did(self):
        self.assertIs(load("roles/config-lims-us3-user/defaults/main.yml")["lims_us3_install_sources"], True)
        checkouts = [t for t in load("roles/config-lims-us3-user/tasks/main.yml")
                     if t.get("ansible.builtin.include_role", {}).get("name") == "release-gate"]
        self.assertEqual([t["vars"]["release_gate_label"] for t in checkouts], ["us3_sql", "us3lims_dbutils", "us3lims_gridctl"])
        for task in checkouts:
            for install in (True, False):
                self.check_conditions(task, {"lims_us3_install_sources": install}, install)

    def test_php_pool_account_and_pinned_imagick(self):
        defaults = load("roles/config-lims-php/defaults/main.yml")
        self.assertEqual(defaults, {
            "lims_php_imagick_version": "3.8.1", "lims_php_imagick_sha256": "", "lims_php_extra_packages": [],
            "lims_php_pool_user": "us3", "lims_php_pool_error_log": "/var/log/php-fpm/www-error.log"})
        tasks = {t["name"]: t for t in load("roles/config-lims-php/tasks/main.yml")}
        packaged = ROOT / "roles/config-lims-php/files/www.conf"
        content = tasks["Configure www.conf"]["ansible.builtin.copy"]["content"].replace("'www.conf'", "'" + str(packaged) + "'")
        checked = packaged.read_text().replace("user = us3", "user = apache").replace(
            "listen.owner = us3", "listen.owner = apache").replace("php-fpm/www-error.log", "lims-php/www-error.log")
        read = tasks["Check whether PHP can load Imagick"]["ansible.builtin.command"]
        build = tasks["Install the Imagick extension"]["ansible.builtin.shell"]["cmd"]
        download = tasks["Download the Imagick source with the required checksum"]
        for chosen, pool, test, source in [
                ({}, packaged.read_text(), "extension_loaded('imagick')", "imagick-3.8.1"),
                ({"lims_php_pool_user": "apache", "lims_php_pool_error_log": "/var/log/lims-php/www-error.log",
                  "lims_php_imagick_sha256": "a" * 64}, checked, "phpversion('imagick') === '3.8.1'", "/usr/local/src/imagick-3.8.1.tgz")]:
            values = {**defaults, **chosen, "imagick_module": {"rc": 1}}
            check_tasks([{"ansible.builtin.assert": {"that": ["pool | hash('sha256') == expected_pool", "read == expected_read", "build == expected_build"]},
                          "vars": {"pool": content, "read": read, "build": build, "expected_pool": hashlib.sha256(pool.encode()).hexdigest(),
                                   "expected_read": 'php -n -d extension=imagick.so -r "exit(' + test + ' ? 0 : 1);"',
                                   "expected_build": "umask 022 && /usr/bin/pecl install -f " + source}}], values)
            self.check_conditions(download, values, bool(chosen))

    def test_only_the_slurm_packages_built_here_install_unsigned(self):
        tasks = load("roles/config-lims-slurm/tasks/main.yml")
        build = next(t for t in tasks if t["name"] == "Build and install Slurm from the selected source")
        installs = [t["ansible.builtin.dnf"] for t in tasks + build["block"] if "ansible.builtin.dnf" in t]
        unsigned = [i["name"] for i in installs if i.get("disable_gpg_check")]
        self.assertEqual(unsigned, ["{{ slurm_rpms.files | map(attribute='path') | list }}"])

    def test_the_slurm_account_keeps_its_shell_and_home_unless_a_site_changes_them(self):
        defaults = load("roles/config-lims-slurm/defaults/main.yml")
        self.assertEqual((defaults["slurm_user_shell"], defaults["slurm_user_create_home"]), ("", True))
        user = next(t for t in load("roles/config-lims-slurm/tasks/main.yml") if t["name"] == "Create slurm user")
        self.assertEqual(user["ansible.builtin.user"]["shell"], "{{ slurm_user_shell | default(omit, true) }}")

    def test_slurm_selection_matches_installed_profile(self):
        tasks = load("roles/lims_packages/tasks/slurm.yml")
        names = ["slurm", "slurm-slurmctld", "slurm-slurmd"]
        artifacts = [dict(name=n, kind="rpm", path=n + ".rpm", sha256="a" * 64) for n in names]
        facts = dict(distribution="OracleLinux", distribution_major_version="10", architecture="x86_64")
        inputs = dict(ansible_facts=facts, lims_packages_root="/stage", lims_packages_artifacts=artifacts)
        check_tasks(tasks[:2], inputs)
        for bad in [artifacts[:-1], artifacts + artifacts[:1], artifacts + [dict(artifacts[0], name="other")]]:
            check_tasks(tasks[:2], dict(inputs, lims_packages_artifacts=bad), expected=2)
        for version, expected in [("26.05.5", 0), ("26.05.4", 2)]:
            result = dict(item=artifacts[0], stdout="slurm-" + version + "-1.el10.x86_64")
            check_tasks([tasks[3]], dict(slurm_ver="26.05.5", lims_packages_headers=dict(results=[result])), expected)

    def test_rpm_signatures_are_required_even_for_a_matching_digest(self):
        task = next(t for t in load("roles/lims_packages/tasks/verify-inputs.yml") if "lims_packages_signature" == t.get("register"))
        guard = {"ansible.builtin.assert": {"that": ["not (" + task["failed_when"] + ")"]}}
        for code, status, expected in [(0, "digests signatures OK", 0), (0, "digests OK", 2),
                                       (1, "digests signatures OK", 2), (1, "SIGNATURES NOT OK", 2)]:
            check_tasks([guard], dict(lims_packages_signature=dict(rc=code, stdout="/tmp/test.rpm: " + status)), expected)

    def test_conversion_requires_offline_upgrade_approval(self):
        task = load("convert.yml")[0]["tasks"][0]
        inputs = dict(ansible_facts={"os_family": "RedHat", "distribution_major_version": "8"},
                      lims_conversion_from="4.2.0", lims_operation="conversion-apply",
                      lims_os_upgrade=False, lims_install_method="source", site_release_version="4.3.0-dev",
                      site_release="main", lims_conversion_approval="localhost@main", lims_restore_point="backup")
        check_tasks([task], inputs)
        for override in (dict(lims_conversion_approval="other@main"), dict(lims_restore_point=""),
                         dict(lims_os_upgrade=True), dict(lims_conversion_from="4.3.0")):
            check_tasks([task], {**inputs, **override}, expected=2)

    def test_site_policy_inputs_and_digest(self):
        tasks = load("roles/lims_selinux/tasks/preflight.yml")
        digest = "a" * 64
        inputs = dict(ansible_facts={"selinux": {"status": "enabled", "type": "targeted"}},
                      lims_selinux_file="/tmp/test.cil", lims_selinux_module="test_site",
                      lims_selinux_sha256=digest, lims_selinux_relabel_paths=["/srv/example"],
                      lims_selinux_fcontexts=[{"target": "/srv/example(/.*)?", "setype": "httpd_sys_content_t"}],
                      lims_selinux_source={"stat": {"isreg": True, "checksum": digest}})
        checks = [task for task in tasks if "ansible.builtin.assert" in task]
        for task in checks:
            task.pop("no_log", None)
        check_tasks(checks, inputs)
        for override in (dict(ansible_facts={}), dict(lims_selinux_module="../test"),
                         dict(lims_selinux_relabel_paths=["/srv/.."]), dict(lims_selinux_sha256="b" * 64)):
            check_tasks(checks, {**inputs, **override}, expected=2)

    def test_service_ssh_directory_only_when_required(self):
        tasks = load("roles/config-lims-us3-user/tasks/main.yml")
        task = next(t for t in tasks if "lims_us3_ssh_dir" in t.get("vars", {}))
        self.assertEqual(task["become_user"], "us3")
        self.assertEqual(task["vars"]["lims_us3_ssh_dir"], "{{ user_home }}/us3/.ssh")
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder, "us3")
            home.mkdir()
            ssh = home / ".ssh"
            play = Path(folder, "test.yml")

            def execute(paths, code=0):
                variables = dict(user_home=folder, lims_selinux_relabel_paths=paths)
                play.write_text(yaml.safe_dump([dict(hosts="localhost", gather_facts=False, vars=variables,
                                                     tasks=[dict(task, become=False)])]))
                run = subprocess.run(["ansible-playbook", "-i", "localhost,", "-c", "local", str(play)],
                                     cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
                self.assertEqual(run.returncode, code, run.stdout)
                return run.stdout

            self.assertIn("changed=0", execute([]))
            self.assertFalse(ssh.exists())
            self.assertIn("changed=1", execute([str(ssh)]))
            self.assertEqual(ssh.stat().st_mode & 0o777, 0o700)
            self.assertEqual(list(ssh.iterdir()), [])
            self.assertIn("changed=0", execute([str(ssh)]))
            ssh.rmdir()
            ssh.symlink_to(home)
            execute([str(ssh)], 2)

    def test_selinux_release_boundary(self):
        play = load("install-lims-server-playbook.yml")[0]
        tasks = play["pre_tasks"] + play["tasks"][1]["block"]
        selected = [t for t in tasks if t.get("ansible.builtin.import_role", {}).get("name") == "lims_selinux"]
        self.assertEqual([t["ansible.builtin.import_role"]["tasks_from"] for t in selected],
                         ["preflight", "main", "labels", "verify"])
        disable, = [t for t in tasks if "ansible.posix.selinux" in t]
        flag = load("roles/release-gate/tasks/checkouts.yml")[0]
        for version, el, legacy in (("4.2.0", "8", True), ("4.3.0-dev", "10", False)):
            assertions = [f"({disable['when']}) == {legacy}"]
            assertions.extend(f"({t['when']}) == {not legacy}" for t in selected)
            check_tasks([flag, {"ansible.builtin.assert": {"that": assertions}}],
                        dict(site_release_version=version, ansible_facts={"distribution_major_version": el}))

    def test_demo_selection_does_not_disable_services_or_backups(self):
        block = load("install-lims-server-playbook.yml")[0]["tasks"][1]["block"]
        names = ["install-demo-dbinst", "start-lims-services", "config-lims-backup"]
        demo = load("roles/install-demo-dbinst/tasks/main.yml")
        self.assertTrue(any("ansible.builtin.template" in t and "when" not in t for t in demo))
        gate = next(t for t in demo if t.get("ansible.builtin.import_tasks") == "demo.yml")
        selected = []
        for task in block:
            role = task.get("ansible.builtin.import_role", {}).get("name")
            if role in names:
                condition = task.get("when", True)
                if role == "install-demo-dbinst":
                    self.assertIs(condition, True)
                    condition = gate["when"]
                selected.append({"ansible.builtin.set_fact": {"ran": "{{ ran + [role_name_under_test] }}"},
                                 "vars": {"role_name_under_test": role}, "when": condition})
        selected.append({"ansible.builtin.assert": {"that": "ran == expected"}})
        defaults = load("roles/site-release-defaults/defaults/main.yml")
        self.assertIs(defaults["lims_install_demo"], True)
        self.assertEqual(defaults["lims_install_method"], "source")
        for choice, expected in [(True, names), (False, names[1:]), ("false", names[1:])]:
            check_tasks(selected, dict(ran=[], lims_install_demo=choice, expected=expected))

    def test_time_zone_grants_only_precede_idle_modern_apply(self):
        block = load("roles/lims_maintenance/tasks/main.yml")[-1]["block"]
        apply_index = next(i for i, task in enumerate(block)
                           if task.get("ansible.builtin.include_tasks") == "apply.yml")
        grants = block[apply_index - 1]
        self.assertEqual(grants["ansible.builtin.include_role"],
                         dict(name="config-lims-database", tasks_from="time-zone-grants.yml"))
        for operation, busy, legacy, expected in [
                ("host", False, False, True), ("demo", False, False, True),
                ("preflight", False, False, False), ("host", True, False, False),
                ("demo", False, True, False)]:
            check_tasks([{"ansible.builtin.set_fact": {"grant": True}, "when": grants["when"]},
                         {"ansible.builtin.assert": {"that": ["grant | default(false) == expected"]}}],
                        dict(lims_maintenance_operation=operation, lims_host_busy=busy,
                             lims_pre_430=legacy, expected=expected))

    def test_cluster_user_updates(self):
        site = load("install-lims-server-playbook.yml")[0]["tasks"][1]["block"]
        demo = load("roles/install-demo-dbinst/tasks/demo.yml")
        def selection(tasks):
            return next(t for t in tasks if t.get("ansible.builtin.include_role", {}).get(
                "tasks_from") == "cluster-authorizations.yml")
        existing = selection(site)
        initial = selection(demo)
        self.assertEqual(initial["vars"]["lims_cluster_targets"], ["uslims3_Demo"])
        self.assertEqual(load("roles/site-release-defaults/defaults/main.yml")["lims_update_people_databases"], [])
        for installed, requested, expected in [
            (True, [], []), (False, [], ["uslims3_Demo"]),
            (True, ["uslims3_Lab"], ["uslims3_Lab"]),
            (False, ["uslims3_Demo", "uslims3_Lab"], ["uslims3_Demo", "uslims3_Lab"]),
        ]:
            tasks = [{"ansible.builtin.set_fact": {"selected": []}}]
            for action in (initial, existing):
                tasks.append({"ansible.builtin.set_fact": {
                    "selected": "{{ selected + lims_cluster_targets }}"},
                    "when": action["when"], "vars": action["vars"]})
            tasks.append({"ansible.builtin.assert": {"that": "selected | sort == expected | sort"}})
            check_tasks(tasks, {"demo_in_place": installed, "lims_update_people_databases": requested,
                                "expected": expected})

    def test_schema_import_guard(self):
        tasks = load("roles/config-lims-database/tasks/provision.yml")
        probe = next(i for i, task in enumerate(tasks) if task.get("register") == "lims_database_probe")
        self.assertTrue(tasks[probe]["no_log"])
        self.assertNotIn("failed_when", tasks[probe])
        for rows, fresh, expected in [
            ([], False, 2), ([[]], False, 2), ([[{"populated": "unknown"}]], False, 2),
            ([[{"populated": 1}]], True, 2), ([[{"populated": 1}]], False, 0),
            ([[{"populated": 0}]], True, 0),
        ]:
            with self.subTest(rows=rows, fresh=fresh):
                check_tasks([tasks[probe + 1]], {
                    "lims_database_probe": {"query_result": rows}, "lims_site_install": fresh,
                }, expected)
        imports = load("roles/config-lims-database/tasks/create-database.yml")[1]
        self.assertEqual(imports["always"][0]["ansible.builtin.file"]["state"], "absent")
        for task in imports["block"][1:]:
            self.assertTrue(task["no_log"])
            for module in ("ansible.builtin.copy", "ansible.builtin.template"):
                if module in task:
                    self.assertEqual(task[module]["mode"], "0600")
                    self.assertFalse(task["diff"])
            if "ansible.builtin.shell" in task:
                self.assertNotIn("root_db_pass", task["ansible.builtin.shell"]["cmd"])

    def test_lims_sources_come_from_git_unless_they_are_in_place(self):
        tasks = load("roles/release-gate/tasks/checkout.yml")
        for name in ("Register the checkout for the installer", "Synchronize the selected component"):
            task = next(t for t in tasks if t["name"] == name)
            facts = {"release_gate_dest": "/x", "release_gate_paths": {"stdout_lines": []}}
            self.check_conditions(task, facts, True)
            self.check_conditions(task, {**facts, "lims_sources_in_place": True}, False)

    def test_the_ini_file_and_data_directory_keep_their_defaults(self):
        import jinja2
        env = jinja2.Environment(trim_blocks=True, keep_trailing_newline=True)
        env.filters["hash"] = lambda value, kind: kind
        template = env.from_string((ROOT / "roles/config-lims-lims/templates/ini-template.j2").read_text())
        self.assertNotIn("grants", template.render())
        self.assertIn("[grants]\n  user = 'g'\n  password = 'p'\n", template.render(grants_db_user="g", grants_db_pass="p"))
        self.assertEqual(load("roles/config-lims-lims/defaults/main.yml")["www_uslims3_data_mode"], "0755")

    def test_ultrascan_builds_clone_from_git_unless_the_source_is_in_place(self):
        for role in ("build-us3", "build-us-mpi"):
            self.assertIs(load("roles/" + role + "/defaults/main.yml")["us3_source_in_place"], False)
            tasks = [t for part in load("roles/" + role + "/tasks/main.yml") for t in part.get("block", [part])]
            clone = next(t for t in tasks if "ansible.builtin.git" in t)
            for in_place in (False, True):
                self.check_conditions(clone, {"us3_source_in_place": in_place}, not in_place)
        for step in (t for t in tasks if t["name"].startswith("Make us_mpi_analysis for")):
            for in_place, rebuild, steps in [(False, False, ["update", "build", "install"]),
                                             (True, False, ["build", "install"]), (False, True, ["build", "install"])]:
                check_tasks([{"ansible.builtin.assert": {"that": ["steps == expected"]}}], {
                    "steps": step["with_items"], "expected": steps,
                    "us3_source_in_place": in_place, "us3_rebuild_in_place": rebuild})

    def test_ultrascan_builds_somo_everywhere_by_default(self):
        self.assertEqual(load("roles/build-us3/defaults/main.yml")["us3_somo_architectures"], [])
        tasks = {t["name"]: t for t in load("roles/build-us3/tasks/main.yml")}
        state = {"us_somo_installed_details": {"stat": {"exists": False}}, "us3_os_upgrade_rebuild": False}
        for only, arch, built in [([], "aarch64", True), (["x86_64"], "x86_64", True), (["x86_64"], "aarch64", False)]:
            facts = {**state, "us3_somo_architectures": only, "ansible_facts": {"architecture": arch}}
            self.check_conditions(tasks["Install, configure and compile us_somo"], facts, built)
            check_tasks([{"ansible.builtin.assert": {"that": ["('us_somo.sh' in scripts) == built"]}}], {
                **facts, "built": built, "scripts": tasks["Make convenience us.sh, us_somo.sh us_env.sh"]["loop"]})

    def test_qt5_settings_keep_the_standard_build(self):
        defaults = load("roles/build-qt/defaults/main.yml")
        self.assertEqual({k: defaults[k] for k in ("qt_sha256", "qt_skip_modules")},
                         {"qt_sha256": "", "qt_skip_modules": []})
        tasks = {t["name"]: t for t in load("roles/build-qt/tasks/main.yml")}
        refuse = tasks["Refuse to build Qt 5 on EL10"]
        absent = {"qt_installed_details": {"stat": {"exists": False}}}
        for major, refused in [("8", False), ("10", True)]:
            facts = {"os_family": "RedHat", "distribution_major_version": major}
            self.check_conditions(refuse, {**absent, "ansible_facts": facts}, refused)
        block = {t["name"]: t for t in tasks["Install, configure and compile qt"]["block"]}
        command = block["Configure Qt on Red Hat with GCC 9"]["ansible.builtin.shell"]["cmd"]
        toolset = ". /opt/rh/gcc-toolset-9/enable && gcc"
        for major, arch, skip, present, missing in [
                ("8", "x86_64", [], [toolset, "-platform linux-g++-64 ", "-nomake examples -no-icu"], ["-skip"]),
                ("8", "aarch64", ["qtwebengine", "qtlocation"],
                 [toolset, "-platform linux-g++ ", "-nomake examples -skip qtwebengine -skip qtlocation -no-icu"], [])]:
            check_tasks([{"ansible.builtin.assert": {"that": ["item in command"]}, "loop": present},
                         {"ansible.builtin.assert": {"that": ["item not in command"]}, "loop": missing}],
                        {**defaults, "qt_skip_modules": skip, "command": command, "qt_version": "5.15.19",
                         "cores_for_parallel_compile": 4,
                         "ansible_facts": {"distribution_major_version": major, "architecture": arch}})

    def test_mpich_architecture_setting_rebuilds_nothing(self):
        self.assertEqual(load("roles/build-mpich/defaults/main.yml"),
                         {"mpich_version": "v4.2.3", "mpich_commit": "", "mpich_arch": "x86_64"})
        recipe = (ROOT / "roles/build-mpich/tasks/compile.yml").read_text().replace("{{ mpich_arch }}", "x86_64")
        # The recipe as it was before the setting. Any change here rebuilds MPICH on every server.
        self.assertEqual(hashlib.sha256(recipe.encode()).hexdigest(),
                         "1164ff2ab3dd64d2785b9d3f27518fa9fca966172928710ee05fb7bc0d1a8a17")

    def test_mpich_source_is_cleaned_only_before_a_rebuild(self):
        tasks = load("roles/build-mpich/tasks/main.yml")[0]["block"]
        build = next(i for i, t in enumerate(tasks) if t.get("ansible.builtin.include_tasks") == "compile.yml")
        clean = tasks[build - 1]
        self.assertEqual(clean["ansible.builtin.command"],
                         {"cmd": "git clean -ffdxq", "chdir": "/usr/local/src/mpich"})
        self.assertEqual(clean["when"], tasks[build]["when"])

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

    def test_database_provisioning_is_reachable(self):
        # Molecule starts at administrator.yml and provision.yml. Follow the actual server imports up
        # to that boundary so a disconnected but individually green role fails.
        server = load("install-lims-server-playbook.yml")[0]["tasks"][1]["block"]
        database = load("roles/config-lims-database/tasks/main.yml")
        engine = load("roles/config-lims-database/tasks/engine.yml")

        def import_position(tasks, action, target):
            matches = [i for i, task in enumerate(tasks) if task.get(action) == target]
            self.assertEqual(len(matches), 1, target)
            self.assertNotIn("when", tasks[matches[0]])
            return matches[0]

        import_position(server, "ansible.builtin.import_role", {"name": "config-lims-database"})
        provision = import_position(database, "ansible.builtin.import_tasks", "provision.yml")
        self.assertLess(import_position(database, "ansible.builtin.import_tasks", "engine.yml"), provision)
        administrator = import_position(engine, "ansible.builtin.import_tasks", "administrator.yml")
        start = next(i for i, t in enumerate(engine) if "ansible.builtin.systemd_service" in t)
        self.assertLess(start, administrator)

    def test_preflight_decisions(self):
        block = load("install-lims-server-playbook.yml")[0]["tasks"][1]["block"]
        call = next(t for t in block if t.get("vars", {}).get("lims_maintenance_operation") == "preflight")
        for installed, pending, upgrade, no_lims, expected in [
            (True, False, False, False, True), (False, False, False, False, False),
            (True, True, False, False, False), (True, False, True, False, False),
            (True, False, False, True, False),
        ]:
            check_tasks([
                {"ansible.builtin.set_fact": {"checked": True}, "when": call["when"]},
                {"ansible.builtin.assert": {"that": "(checked is defined) == expected"}},
            ], {
                "uslims_upgrade_preflight_script": {"stat": {"exists": installed}},
                "lims_fresh_install_pending": {"stat": {"exists": pending}},
                "lims_os_upgrade": upgrade, "NO_LIMS": no_lims, "expected": expected,
            })

    def test_preflight_refusals(self):
        # Exercise the real summary parser and every refusal without contacting systemd.
        checks = load("roles/lims_maintenance/tasks/check.yml")
        parser = next(t for t in checks if "lims_preflight_fails" in t.get("ansible.builtin.set_fact", {}))
        refusals = [t for t in checks if "ansible.builtin.fail" in t]
        for rc, message, pending, inputs, instances, legacy, error in [
            (0, "", 0, 0, 0, False, None),
            (1, "[FAIL ] bad host", 0, 0, 0, False, "failures that need the operator"),
            (1, "[FAIL ] bad instance", 0, 0, 1, False, None),
            (3, "[input] timezone", 0, 1, 0, False, "settings it cannot choose"),
            (0, "[todo ] conversion", 1, 0, 0, False, "work not yet done"),
            (0, "[todo ] conversion", 1, 0, 0, True, None),
            (1, "[FAIL ] the gfac account cannot ALTER", 0, 0, 0, False, "work not yet done"),
            (1, "the host is not idle", 0, 0, 0, False, "still not idle"),
        ]:
            with self.subTest(message=message, legacy=legacy):
                summary = (f"SUMMARY failures={int(rc == 1)} pending={pending} "
                           f"input={inputs} instance_failures={instances}")
                output = check_tasks([parser, *refusals], {
                    "uslims_upgrade_preflight_result": {
                        "rc": rc, "stdout_lines": [message, summary],
                        "stdout": message + "\n" + summary, "stderr": message,
                    },
                    "lims_pre_430": legacy, "lims_preflight_done": "restored",
                    "site_release_version": "4.2.0" if legacy else "4.3.0-dev",
                }, 2 if error else 0)
                if error:
                    self.assertIn(error, output)

    def test_maintenance_contract(self):
        snapshots = load("roles/lims_maintenance/vars/main.yml")["lims_maintenance_snapshots"]
        for path, operation, suffix in [
            ("install-lims-server-playbook.yml", "preflight", "preflight"),
            ("roles/config-lims-lims/tasks/lims-tasks.yml", "host", "idle"),
            ("roles/install-demo-dbinst/tasks/demo.yml", "demo", "idle-demo"),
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

    def test_dbutils_gets_the_root_password_on_standard_input_only(self):
        password = "fix'ture \\ $HOME #1"
        for name, step, given in [("apply", "", password), ("apply", "", None), ("conversion", "apply", password),
                                  ("conversion", "check", password), ("conversion", "apply", None)]:
            with self.subTest(name=name, step=step, given=given), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                utils = root / "us3/lims/database/utils"
                utils.mkdir(parents=True)
                php = root / "php"
                php.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                               f"json.dump([os.environ.get('DBPW'), sys.argv[1:], sys.stdin.read()], open({str(root / 'seen')!r}, 'w'))\n"
                               "print('SUMMARY failures=0 pending=0 input=0 changes=0 instance_failures=0')\n")
                php.chmod(0o755)
                task = load(f"roles/lims_maintenance/tasks/{name}.yml")[0]
                self.assertIs(task["no_log"], True)
                self.assertNotIn("DBPW", task.get("environment", {}))
                task["environment"] = dict(task.get("environment", {}), PATH=f"{folder}:{os.environ['PATH']}")
                variables = dict(load("roles/lims_maintenance/vars/main.yml"), user_home=folder, www_base="/www",
                                 lims_host_busy=False, lims_allow_logins_csv="", lims_conversion_step=step)
                if given:
                    variables["root_db_pass"] = given
                play = root / "play.yml"
                play.write_text(yaml.safe_dump([dict(hosts="localhost", gather_facts=False,
                                                      vars=variables, tasks=[task])]))
                run = subprocess.run(["ansible-playbook", "-vvv", "-i", "localhost,", "-c", "local", str(play)],
                                     text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=45,
                                     env=dict(os.environ, ANSIBLE_NOCOLOR="1"))
                self.assertEqual(run.returncode, 0, run.stdout)
                self.assertNotIn("fix'ture", run.stdout)
                seen, arguments, rest = json.loads((root / "seen").read_text())
                self.assertEqual(seen, None if step == "check" else given)
                self.assertEqual(arguments[0], "uslims_upgrade.php")
                self.assertEqual(rest, "")
                self.assertNotIn(password, arguments)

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

    def test_epel_key_fingerprint_reaches_both_entry_points(self):
        role = "roles/config-lims-repo/"
        self.assertEqual(load(role + "defaults/main.yml"), {"lims_repo_epel_key_fingerprint": ""})
        key = load(role + "tasks/epel.yml")[0]["ansible.builtin.rpm_key"]
        self.assertEqual(key["fingerprint"], "{{ lims_repo_epel_key_fingerprint | default(omit, true) }}")
        bootstrap = load(role + "tasks/bootstrap.yml")
        self.assertEqual(sum(t.get("ansible.builtin.import_tasks") == "epel.yml" for t in bootstrap), 1)
        # geerlingguy.repo-epel imports the key unchecked, so exactly one of the two may run.
        unchecked, checked = load(role + "tasks/main.yml")[-2:]
        self.assertEqual(unchecked["ansible.builtin.include_role"]["name"], "geerlingguy.repo-epel")
        self.assertEqual(checked["ansible.builtin.include_tasks"], "epel.yml")
        for system, major, fingerprint, expected in [
                ("RedHat", "8", "", [True, False]), ("RedHat", "8", "AB12", [False, True]),
                ("OracleLinux", "10", "", [False, False]), ("OracleLinux", "10", "AB12", [False, False])]:
            facts = {"distribution": system, "distribution_major_version": major}
            for task, runs in zip((unchecked, checked), expected):
                check_tasks([{"ansible.builtin.assert": {
                    "that": "((" + ") and (".join(task["when"]) + ")) == expected"}}],
                    {"ansible_facts": facts, "lims_repo_epel_key_fingerprint": fingerprint, "expected": runs})

    def test_chrony_settings_change_nothing_until_chosen(self):
        role = "roles/install-chrony/"
        defaults = load(role + "defaults/main.yml")
        tasks = {t["name"]: t for t in load(role + "tasks/main.yml")}
        names = ("Set the time zone", "Use only the chosen NTP servers", "Synchronize with the chosen NTP servers")
        chosen = {"install_chrony_time_zone": "Europe/Berlin", "install_chrony_ntp_servers": ["a.test", "b.test"],
                  "install_chrony_sync_wait_seconds": 60}
        for settings, expected in [({}, False), (chosen, True)]:
            for name in names:
                when = tasks[name]["when"]
                when = when if isinstance(when, list) else [when]
                check_tasks([{"ansible.builtin.assert": {
                    "that": "((" + ") and (".join(when) + ")) == expected"}}],
                    {**defaults, **settings, "expected": expected})
        # flush_handlers ignores "when", so it may not sit in the file every caller runs.
        self.assertNotIn("ansible.builtin.meta", json.dumps(load(role + "tasks/main.yml")))
        template = str(ROOT / role / "templates/chrony.conf.j2")
        wait = load(role + "tasks/synchronize.yml")[-1]["ansible.builtin.command"]["argv"][2]
        for limit, seconds, count in [(3, 60, 12), (-1, 2, 1)]:
            check_tasks([{"ansible.builtin.assert": {"that": [
                "lines | select('match', '(server|pool|sourcedir) ') | list == "
                "['server a.test iburst', 'server b.test iburst']",
                "'makestep 1.0 " + str(limit) + "' in lines", "(count | int) == " + str(count)]}}],
                {**defaults, **chosen, "install_chrony_step_limit": limit,
                 "install_chrony_sync_wait_seconds": seconds, "count": wait,
                 "lines": "{{ lookup('ansible.builtin.template', '" + template + "').splitlines() }}"})

    def test_authentication_message_defaults(self):
        role = "roles/config-authentication-messages/"
        defaults = load(role + "defaults/main.yml")
        files = sorted(p.name for p in (ROOT / role / "files").iterdir())
        self.assertEqual(sorted(defaults["authentication_messages_files"]), files)
        self.assertEqual(defaults["authentication_messages_directory"], "/etc/polkit-1/localauthority/50-local.d")
        package = load(role + "tasks/main.yml")[0]
        for major, expected in [("8", False), ("10", True)]:
            check_tasks([{"ansible.builtin.assert": {
                "that": "((" + ") and (".join(package["when"]) + ")) == expected"}}],
                {"ansible_facts": {"os_family": "RedHat", "distribution_major_version": major}, "expected": expected})

    def check_conditions(self, task, variables, expected):
        when = task.get("when", True)
        when = when if isinstance(when, list) else [when]
        check_tasks([{"ansible.builtin.assert": {
            "that": "((" + ") and (".join(map(str, when)) + ")) == expected"}}], {**variables, "expected": expected})

    def test_firewall_opens_the_standard_services_only_without_zones(self):
        role = "roles/config-lims-firewall/"
        self.assertEqual(load(role + "defaults/main.yml"), {"lims_firewall_zones": []})
        services, udp, zones = load(role + "tasks/main.yml")[-3:]
        self.assertEqual(services["loop"], ["https", "http", "ssh", "mysql"])
        for listed, standard in [([], True), ([{"zone": "public"}], False)]:
            for task, runs in ((services, standard), (udp, standard), (zones, not standard)):
                self.check_conditions(task, {"lims_firewall_zones": listed}, runs)

    def test_firewall_zones_refuse_to_cut_the_ansible_connection(self):
        checks = load("roles/config-lims-firewall/tasks/zones.yml")
        self.assertIs(checks[0]["become"], False)
        ssh = lambda address, port="22": "198.51.100.9 50000 " + address + " " + port
        facts = {"interfaces": ["lo", "eth-0", "eth1"], "eth1": {"ipv4": {"address": "10.0.0.5"}},
                 "eth_0": {"ipv4": {"address": "192.0.2.5"}, "ipv4_secondaries": [{"address": "192.0.2.6"}],
                           "ipv6": [{"address": "2001:db8::5"}]}}
        outer = {"zone": "public", "interface": "eth-0", "services": ["ssh"], "ports": ["2222/tcp"]}
        inner = {"zone": "inner", "interface": "eth1", "services": [], "ports": []}
        closed = {**outer, "services": ["http"], "ports": []}
        for zones, connection, expected in [
                ([outer, inner], ssh("192.0.2.5"), 0), ([outer, inner], ssh("10.0.0.5"), 2),
                ([closed, inner], ssh("192.0.2.5"), 2), ([closed, inner], ssh("192.0.2.6"), 2),
                ([closed, inner], ssh("2001:db8::5"), 2), ([outer], ssh("192.0.2.5", "2222"), 0),
                ([outer], ssh("192.0.2.5", "2200"), 2), ([inner], None, 0), ([inner], ssh("203.0.113.1"), 0),
                ([outer, {**inner, "zone": "public"}], None, 2), ([{**inner, "interface": "eth7"}], None, 2)]:
            with self.subTest(zones=zones, connection=connection):
                env = {"SSH_CONNECTION": connection} if connection else {}
                check_tasks(checks[1:3], {"ansible_facts": {**facts, "env": env}, "lims_firewall_zones": zones}, expected)

    def test_firewall_zones_are_named_in_the_network_profiles(self):
        tasks = {t["name"]: t for t in load("roles/config-lims-firewall/tasks/zones.yml")}
        read = tasks["Read the zones the profiles name"]
        write = tasks["Name the zones in the profiles, so they hold after a restart"]
        for found, known in [({"rc": 0, "stdout": "uuid"}, True), ({"rc": 0, "stdout": ""}, False),
                             ({"rc": 2, "stdout": ""}, False)]:  # rc 2: no nmcli on the server
            self.check_conditions(read, {"item": found}, known)
        profile = {"stdout": "uuid", "item": {"zone": "inner", "interface": "eth1"}}
        for result, changed in [({"stdout": "", "changed": False}, True), ({"stdout": "public", "changed": False}, True),
                                ({"stdout": "inner", "changed": False}, False), ({"skipped": True, "changed": False}, False)]:
            self.check_conditions(write, {"item": {**result, "item": profile}}, changed)

    def test_xrdp_defaults(self):
        self.assertEqual(load("roles/install-xrdp/defaults/main.yml"), {
            "install_xrdp_sesman_address": "0.0.0.0", "install_xrdp_address": "", "install_xrdp_open_firewall": True})
        tasks = {t["name"]: t for t in load("roles/install-xrdp/tasks/main.yml")}
        # Recent packages ship no ListenAddress line; at the end of the file it would be in another section.
        line = tasks["Set the address of the xrdp session manager"]["ansible.builtin.lineinfile"]
        self.assertEqual(line["insertafter"], r"^\[Globals\]")
        for address, opened in [("", True), ("127.0.0.1", False)]:
            chosen = {"install_xrdp_address": address, "install_xrdp_open_firewall": opened}
            self.check_conditions(tasks["Set the address that accepts Remote Desktop connections"], chosen, bool(address))
            self.check_conditions(tasks["Add xrdp (3389) to firewall"], chosen, opened)

    def test_apache_options_are_off_by_default(self):
        role = "roles/config-lims-apache/"
        defaults = load(role + "defaults/main.yml")
        off = {"lims_apache_replace_ssl_conf": False, "lims_apache_canonical_redirect": False,
               "lims_apache_checked_restart": False}
        self.assertEqual({k: defaults[k] for k in off}, off)
        self.assertEqual((defaults["apache_user"], defaults["lims_apache_web_root_owner"]), ("us3", "us3"))
        tasks = {t["name"]: t for t in load(role + "tasks/main.yml")}
        self.check_conditions(tasks["Replace the packaged TLS configuration with its global settings only"], off, False)
        self.check_conditions(load(role + "handlers/main.yml")[0], off, False)
        # A supplied certificate uses neither certbot nor the self-signed steps.
        for name in ("Certbot certificates", "Generate the self-signed private key", "Generate self signed ssl"):
            self.check_conditions(tasks[name], {"self_signed": "supplied"}, False)
        notify = tasks["Configure base apache2 config from template"]["notify"]
        render = ("{{ lookup('ansible.builtin.template', '" + str(ROOT / role) + "/templates/' ~ item) }}")
        base = {**{k: v for k, v in defaults.items() if not k.startswith("certbot")}, "www_user": "apache",
                "hostname": "lims.test", "admin_email": "a@lims.test", "ssl_cert_path": "/c", "ssl_key_path": "/k"}
        check_tasks([{"ansible.builtin.assert": {"that": [
            "'\nUser us3\n' in web and 'RewriteCond' not in host", "'RewriteCond' in redirected", "notified == []"]},
            "vars": {"web": render.replace("item", "'httpd.conf.j2'"), "host": render.replace("item", "'https-server.conf.j2'"),
                     "redirected": render.replace("item) }}", "'https-server.conf.j2', template_vars={'lims_apache_canonical_redirect': true}) }}"),
                     "notified": notify}}], base)

    def test_proxychains_package_replaces_the_bundled_program(self):
        self.assertEqual(load("roles/install-proxychains4/defaults/main.yml"),
                         {"install_proxychains4_native_package": False})
        package, library, config, program = load("roles/install-proxychains4/tasks/main.yml")
        self.assertNotIn("when", config)
        for native in (False, True):
            chosen = {"install_proxychains4_native_package": native}
            self.check_conditions(package, chosen, native)
            for task in (library, program):
                self.check_conditions(task, chosen, not native)

    def test_small_role_settings_keep_their_defaults(self):
        self.assertEqual(load("roles/install-msttcore-fonts/defaults/main.yml"),
                         {"lims_cabextract_source": "https://www.cabextract.org.uk/cabextract-1.9.1.tar.gz"})

        rasmol = load("roles/install-rasmol/defaults/main.yml")
        self.assertEqual(rasmol["lims_rasmol_version"], "somo-modernize")
        block = load("roles/install-rasmol/tasks/main.yml")[0]
        for chosen, installs in [({}, True), ({"lims_rasmol_architectures": ["x86_64"]}, False),
                                 ({"lims_rasmol_architectures": ["aarch64"]}, True)]:
            self.check_conditions(block, {**rasmol, **chosen, "ansible_facts": {"architecture": "aarch64"}}, installs)

        qwt = next(t["block"] for t in load("roles/build-qwt/tasks/main.yml") if "block" in t)
        for task in (t for t in qwt if "qwt_sha256 | length > 0" == t.get("when")):
            for checksum in ("", "0" * 64):
                self.check_conditions(task, {"qwt_sha256": checksum}, bool(checksum))
        self.assertEqual(load("roles/build-qwt/defaults/main.yml")["qwt_sha256"], "")

    def test_reverse_tunnel_command(self):
        render = "{{ lookup('template', '" + str(ROOT / "roles/install-reverse-tunnel-service/templates/rtunnel.service.j2") + "') }}"
        base = {**load("roles/install-reverse-tunnel-service/defaults/main.yml"), "rtunnel_user": "u", "rtunnel_ip": "h",
                "rtunnel_service_port": 22001, "rtunnel_service_ssh_extras": "-J j"}
        site = {"rtunnel_service_account": "support", "rtunnel_service_key": "/k", "rtunnel_service_host_key_check": "yes"}
        for chosen, user, command in [
                ({}, "usadmin", "ssh -o StrictHostKeyChecking=accept-new -J j -i /home/usadmin/.ssh/id_rsa -N -R 22001:localhost:22 u@h"),
                (site, "support", "ssh -o StrictHostKeyChecking=yes -J j -i /k -N -R 22001:localhost:22 u@h")]:
            with self.subTest(user=user):
                check_tasks([{"vars": {"unit": render}, "ansible.builtin.assert": {"that": [
                    "'\\nUser=" + user + "\\n' in unit", "'\\nExecStart=" + command + "\\n' in unit"]}}], {**base, **chosen})

    def test_postfix_relay_settings(self):
        defaults = load("roles/install-postfix/defaults/main.yml")
        block = next(t for t in load("roles/install-postfix/tasks/relay.yml") if "postfix_settings" in t.get("vars", {}))
        base = {"inet_interfaces": "loopback-only", "inet_protocols": "ipv4", "relayhost": "[relay.test]:587",
                "smtp_use_tls": "yes", "smtp_sasl_password_maps": "hash:/etc/postfix/sasl/sasl_passwd",
                "smtp_sasl_auth_enable": "yes", "smtp_sasl_security_options": "", "smtp_tls_security_level": "may",
                "myhostname": "lims.test", "mydomain": "lims.test", "myorigin": "lims.test", "mydestination": ""}
        verified = {"smtp_tls_security_level": "secure", "smtp_tls_CAfile": "/etc/pki/tls/certs/ca-bundle.crt"}
        for chosen, changed in [
                ({}, {}), ({"postfix_relay_login": False}, {"smtp_sasl_password_maps": "", "smtp_sasl_auth_enable": "no"}),
                ({"postfix_relay_verify_tls": True}, verified),
                ({"postfix_relay_verify_tls": True, "postfix_relay_ca_source": "/ca.pem"},
                 {**verified, "smtp_tls_CAfile": "/etc/postfix/relay-ca.pem"}),
                ({"postfix_extra_settings": {"smtp_tls_wrappermode": "yes", "smtp_sasl_security_options": "noanonymous"}},
                 {"smtp_tls_wrappermode": "yes", "smtp_sasl_security_options": "noanonymous"})]:
            with self.subTest(chosen=chosen):
                check_tasks([{"vars": block["vars"], "ansible.builtin.assert": {
                    "that": "(written | items2dict) == expected"}}],
                    {**defaults, **chosen, "written": block["block"][0]["loop"], "expected": {**base, **changed},
                     "ansible_facts": {"os_family": "RedHat"}, "postfix_db_type": {"stdout": "hash"},
                     "postfix_hostname": "lims.test", "postfix_relay_smtp_host": "relay.test", "postfix_relay_smtp_port": 587})


if __name__ == "__main__":
    unittest.main()
