# Testing the production installer

The GitHub **Installer quality** workflow runs five independent jobs on pull
requests, pushes to main, manual dispatch and Mondays at 06:17 UTC. The scheduled
run catches changes in base images and package repositories. Check all five
results for the commit under review.

| Job | What it checks |
| --- | --- |
| controller | Syntax for the fresh server, existing server and MPICH plays. Release, inventory, input validation, maintenance, service priority and build decisions. Local role resolution, report aggregation, failure cleanup with a GPG stand-in and repository-wide ansible-lint with the default rules. |
| molecule-ol8 | Oracle Linux 8 with its system Python, MariaDB 10.3, PHP 7.4 and the legacy Qt 5 launcher profile. |
| molecule-ol10 | Oracle Linux 10 with its system Python, MariaDB 10.11, PHP and the Qt 6 launcher profile. Includes the protected dbinst overlay directory. |
| accounts-el8, accounts-el10 | Standalone hostname-account regression on both MariaDB versions. Exercises report, check and apply modes, injected errors, control accounts and repeat runs. |

## Run locally

From the repository root, use a Python 3.12 virtual environment with Docker
running. Use a fresh environment to avoid older collections overriding pins.

```sh
python3.12 -m venv /tmp/lims-roles-test
. /tmp/lims-roles-test/bin/activate
python -m pip install -r molecule/requirements.txt
ansible-galaxy install -r requirements.yml
ansible-galaxy collection install -r molecule/requirements.yml
python scripts/quality.py
scripts/test-molecule.sh 8
scripts/test-molecule.sh 10
roles/mariadb-hostname-accounts/tests/run.sh el8 el10
```

The Molecule wrapper builds a test image, downloads the pinned public gridctl command
and checks its digest. It creates a disposable container with networking off,
no published ports, no host mounts and no privileged mode. A fresh Molecule
state directory belongs to each invocation. The wrapper removes its container
and working directory on exit. Docker retains the built image for reuse.

Use the wrapper for the whole sequence. The scenario expects a disposable
target and writes its system files. Never point it at a site inventory.
It needs no production credentials, SSH keys or database exports.

## Services on Oracle Linux 10

```sh
scripts/test-molecule-services.sh
```

This second scenario runs systemd in one Oracle Linux 10 container. It builds, installs and starts
Slurm, installs PHP and Apache, configures the web sources already in place and detects the MPI
runtime. It then requires a repeat to change nothing, loads the front page and runs an MPI program
through Slurm as us3 with the settings the roles wrote. The program stands in for the analysis.

It takes about ten minutes, needs network access for packages and sources and runs a privileged
container for systemd and Slurm's cgroups, so it is not one of the workflow jobs. Run it when
the Slurm, PHP, Apache, web or MPI runtime roles change. `KEEP_SERVER=1` leaves the container for inspection.

The account jobs use their own container runner with a read-only checkout
mount. Their logs distinguish the database version and each expected outcome.

## Read the results

The controller checks that the server play imports the MariaDB role and that
the role reaches provisioning after service startup. It evaluates the real
preflight selection conditions, parses representative dbutils summaries and
checks which outcomes block the run. The controller supplies synthetic results
for these decisions and does not operate a running listener.

1. **Prepare** installs a synthetic SQL tree, PHP bootstrap, operator account
   and interrupted crontab snapshot. The image seeds an obsolete hostname
   account before starting MariaDB with name resolution disabled.
2. **Converge** uses the production release gate to select legacy behavior
   for 4.2.0 and current behavior for 4.3.0-dev. It runs the production tasks for administrator access, launchers,
   dbinst setup on the current profile, maintenance recovery, database accounts,
   schemas, grants and dbutils configuration.
3. **Idempotence** repeats the same converge play. Any changed task fails the
   job. Investigate the task before changing its change reporting.
4. **Verify** checks the account groups and authorized key, Qt paths, directory
   and file permissions, site edits, seed data, account activation and database
   accounts. The fixture checks an injected administrator and rendered PHP
   settings, including overlapping hostname placeholders. Application accounts
   must perform their required writes and receive permission errors for forbidden
   schema changes. Dispatch DDL is expected only on the 4.3 profile.
   The gridctl command runs against real MariaDB tables with synthetic
   users. The checks cover a local default, two active clusters, an inactive
   cluster, future users and an unselected instance.

Four negative cases deliberately raise Ansible errors. A passing verification
recap has `failed=0`, `ignored=0` and `rescued=4`.

- The SQL client writes a marker before encountering invalid SQL. A later file
  must never run, and the temporary import directory must be removed.
- The maintenance block must skip a busy queue. Once idle, the fixture command
  records the suspended schedule and fails. The original schedule must return
  unchanged. The queue, inactive listener and dbutils executable are stand-ins.
- Ambiguous crontab snapshots must stop recovery without replacing the schedule.
- A bulk cluster update containing an unknown target must preserve the valid target.

Review the first unexpected failure and the idempotence recap in the job log.
Keep credential redaction enabled when collecting evidence.

The shared scenario replaces the earlier per-role CentOS 8 examples and
Travis configuration. Their verifiers asserted a constant true. The original
setup recipes remain in Git history. The current suite does not exercise all
of those roles end to end.

## Full-host qualification

Use a disposable VM or a restored clone for each supported release and platform.
Run the production entry points with the exact release refs under review.
The container matrix exercises selected tasks with synthetic data. It cannot
establish release readiness.

| Stage | Evidence to retain for each tested combination |
| --- | --- |
| Preflight | Record installer SHA, component refs, OS image and Qt. Run `--check --tags site-inputs`. Confirm the unsupported release and Qt combinations fail before provisioning. |
| Clean install | Exercise EL8 with 4.2.0 and Qt 5. Exercise OL10 with 4.3.0 and Qt 6 separately as a development target. Record SELinux mode and the applicable release exception. |
| Services and access | Verify Apache TLS, PHP-FPM, MariaDB, Postfix with a test relay, firewall rules, the selected VNC desktop, listener and cron entries. Check a real login and authorization for the intended cluster set. |
| Workload | Build the selected Qt, Qwt, UltraScan and MPI versions. Submit a small Slurm job, verify completion and retrieve the expected result. |
| Maintenance | Rerun the legacy play at the same release. Compare operator edits, grants, user choices, service PIDs and changed tasks. Exercise a busy host, interrupted maintenance and failure recovery on the clone. |
| EL8 conversion | On an offline 4.2.0 copy, check the dbutils prerequisites, apply with reviewed settings and verify zero outstanding work. Repeat the approved operation and require zero changes. Check tenant counts, restore schedules and verify services. Confirm a competing run leaves the original reservation in place. |
| Signed RPMs | On OL10 with external dependencies installed, disconnect networking and install the selected signed Slurm RPMs. Repeat with the production `exclude=slurm*` in DNF and require zero changes. Verify the exclusion persists. Substitute an unsigned RPM with a matching digest and require rejection before DNF runs. |
| Recovery | Restore the backup to a separate target and verify the login, schema state, schedule and job result again. |

Attach sanitized results and unresolved differences to the relevant PR or
qualification record. Record skipped steps explicitly. A change to a release
decision should add a controller regression. A change to target state should
include a rerun check and an assertion on the actual state. For changes that
depend on a running service or kernel behavior, record the VM check as well.
