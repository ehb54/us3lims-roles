# Ansible US3LIMS deployment 

This repository is a collection of ansible roles that are used to deploy and keep a us3 lims server up to date. 

See the server compatibility table below for release and Qt choices.

## Current State 
In production

## Getting Started

How to get it setup and working. 

### Prerequisites

If not already installed, [install ansible.]( https://docs.ansible.com/ansible/latest/installation_guide/intro_installation.html )

### Get other requirements 

There are a couple of ansible roles used developed by [geerlingguy](https://galaxy.ansible.com/geerlingguy) that we use. 
Several roles also use modules that are no longer part of ansible-core, from the `ansible.posix`, `ansible.mysql`, `community.general` and `community.crypto` collections. Refresh these dependencies before using the refactored roles.

Run ansible-galaxy on the requirements.yml file to obtain the roles and collections. 

```
ansible-galaxy install -r requirements.yml
```

## Using it

Use `site.yml` for a fresh server in the `lims_servers` inventory group. Set
`lims_operation=install`, `site_release` (Git ref) and `site_release_version`
(the exact VERSION text) explicitly. The play imports the existing server
installer. It refuses OS-upgrade mode, a leftover crontab snapshot, an
existing global configuration or an existing dbutils upgrade script.

For existing inventories, `install-lims-server-playbook.yml` still targets
`example-host`. Use that command for same-release maintenance and resuming
a partial installation. Neither command initiates a release transition.
For a repeat run set `lims_repeat_install: true` with the maintenance entry.
It requires a completed server, matching dbutils VERSION and the original
binary selection where applicable. Skipped dbutils operations fail a repeat.
Keep the inventory and encrypted site variables outside this repository.

### Installation choices

Both server entry points default to `lims_install_method: source`. They
download and build from source. An explicit unsupported method fails during
compatibility checks before package changes or source downloads.

Set `lims_install_demo: false` to skip the bundled Demo archive, import and
Demo-specific maintenance. Leave LIMS enabled. The server still prepares
dbutils credentials, starts services and configures backups. This setting
does not delete an existing instance or exclude it from host-wide dbutils
checks. Keep the setting in inventory for subsequent runs. Omitting it or
setting it back to true restores the bundled Demo workflow.

An empty 4.3 server reports `awaiting_tenant: true` only when no Demo or
export was requested and the core schemas, metadata and web directory
checks confirm there is no tenant. It requires listen and manage. The
submit and esign daemons require tenant tables. After provisioning the first
tenant rerun maintenance to verify all four daemons before accepting jobs.
An empty installation cannot qualify for GMP use.

### Site database and authentication

A new 4.3.0 installation can load one trusted dbutils export in place of
Demo. Supply the following from protected inventory, using the digest from
the approved export record.

```yaml
lims_install_demo: false
lims_export:
  file: /private/exports/export-full-source.invalid.tar
  host: source.invalid
  database: uslims3_Lab
  sha256: "<approved SHA-256>"
```

Use the standard newus3 schema and web root. The installer checks the
single metadata row, SQL and autoincrement files, repair list and table
fingerprints before provisioning. dbutils owns the import and verifies the
data. Only import trusted exports. They contain executable SQL and private
data. Restrict access to the staging area and archive or remove the staged
tar and extracted import directory under the site's retention policy.
The site path never runs Demo password initialization. Remove `lims_export`
after success. Keep `lims_install_demo: false` for maintenance. On partial
failure, keep access closed, inspect the metadata, schema, docroot and
dbutils output locally and recover from a consistent snapshot. Do not
retry the import over a partial database.

The standard LIMS sign-in uses email and password. For a PAM site, set
`lims_enable_pam: true` before first rendering the instance base, provide
the PHP PAM extension and host PAM configuration, and verify a mapped
account. Existing base files are preserved. Administrator SSH public keys
are independent of LIMS accounts. Test sign-in and instance isolation with
a disposable account, submit one representative job and verify the result
in LIMS before granting access. Keep credentials out of command lines,
manifests and evidence.

### Offline product conversion on EL8

`convert.yml` covers the dbutils check and apply portion of the existing
[upgrade procedure](UPGRADE-AND-INSTALL-MODEL.md). Rehearse on a restored
4.2.0 clone. Stop writers, dispatch, services and scheduled jobs as the
target dbutils README describes. Record a tested restore point including
SQL, checkouts, configuration and schedules. Stage the target 4.3.0 refs
and schema prerequisites on EL8, including all instance checkouts. Use the
actual target ref, VERSION and Qt settings. Keep SELinux in the old layout's
mode and leave `lims_os_upgrade` false.

1. Set `lims_conversion_from: "4.2.0"` and run
   `ansible-playbook -i inventory convert.yml --limit HOST -e lims_operation=conversion-check`.
   Inspect the numeric summary and review the detailed `php uslims_upgrade.php --check`
   locally. Resolve open input requests using the documented dbutils options.
   To pass reviewed decisions to all three steps, set the optional inventory
   mapping `lims_conversion_settings`. Its only supported keys are
   `local_cluster`, `single_tenant` (quoted `"yes"` or `"no"`) and
   `site_admin_email`. Omitted options retain dbutils behavior.
2. After review set `lims_restore_point` to the backup identifier and
   `lims_conversion_approval` to the exact `inventory_hostname@site_release`.
   Rerun with `-e lims_operation=conversion-apply`. This runs check, apply
   and a final check under the shared installer lock. The identifier records
   operator confirmation. Ansible cannot prove a backup is restorable.
3. On failure keep writers stopped. Resolve the reported prerequisites or
   restore the entire snapshot. After a clean check, restore only the previously
   enabled jobs and services and test login and job completion. Remove the
   approval variables. Schedule OS convergence separately.

### Using signed Slurm packages during an OL10 source build

For an OL10 x86_64 source install, optionally set `lims_slurm_rpms.root` to
an absolute root-controlled staging directory and `lims_slurm_rpms.artifacts`
to a list of RPM records using the fields below. Use a filename without
directory components for each path. Include `slurm`, `slurm-slurmctld` and
`slurm-slurmd` matching `slurm_ver`. Preinstall external dependencies and
establish RPM signing trust on the guest before running the play.
The installer verifies each digest, signature, package name, version and
architecture before running DNF with repositories disabled. A failed
selection stops installation. Omit the mapping to keep the existing Slurm
source path. Qt and the application still build from source in either case.

### Installing an OL10 binary server

Use the same `site.yml` entry point for a new server. The installation method
selects how files reach the guest. Both binary methods use the same guest
tasks. The channel describes where the files originated. A nightly channel
does not change any compatibility or integrity check.

| Input | Guest contract |
|---|---|
| `lims_install_method` | `package` for separately staged inputs or `bundle` for the contents of a verified distribution |
| `lims_packages_channel` | `development`, `nightly` or `release` |
| `lims_packages_platform` | `id: ol10`, `architecture: x86_64`, plus `version`, `qt` and `qwt` matching the server profile exactly |
| `lims_packages_root` | Absolute, immutable, root-controlled guest directory without symlinks |
| `lims_packages_required` | Names of all guest artifacts required by the approved deployment profile |
| `lims_packages_artifacts` | List of records with unique `name`, relative `path`, lowercase `sha256` and `kind` from the table below |

Supply a complete selection for LIMS 4.3.0 and Qt 6 on OL10 x86_64 with
Python 3.12, DNF, RPM and enabled targeted SELinux. Supply the site policy
separately. Select self-signed TLS for offline provisioning. Online ACME
issuance and OS-only upgrades are excluded from this path.

### OL10 development repository and host-native application

For the 4.3.0-dev OL10 x86_64 profile, the controller may provide exactly
three normalized `runtime_archive` inputs named `desktop`, `analysis` and
`hostnative`, plus one `rpm_repository` named `offline`. The latter is a
plain tar with the RPMs at its root and repository metadata under `repodata/`.
Keep `lims_install_demo: false` and omit tenant exports for this initial host
installation. The normal source and Git bundle paths remain separate.

The host checks every package signature before provisioning. Supply trust
through the guest bootstrap. DNF uses only the local repository and omits weak
dependencies. The packaged analysis module requires Open MPI. The source
build keeps MPICH. The server checks the application libraries and PHP
modules before service configuration. An unsigned engineering repository
can exercise rejection and cannot complete installation. This path is
development-only and does not perform product upgrades. The host-native
profile uses GNOME and leaves remote login activation to site policy.
The source installation continues to configure TigerVNC on EL10.

### Producing a complete distribution

The release assembler resolves each input once. Record the source commits,
build numbers, build run IDs, versions, target and hashes in the assembly
manifest. The following is the input contract for this installer. Availability
of a build for another OS or architecture does not satisfy it.

| Producer | Guest records and layout |
|---|---|
| UltraScan3 OL10 desktop and HPC builds | Two `runtime_archive` tar files named `desktop` and `analysis`. The desktop requires `bin/us` and libraries. If supplied, `bin/us3_somo` is checked and receives launchers. The analysis root contains `bin/us_mpi_analysis` and matching libraries. Both require executable x86_64 ELF programs. Normalize upstream layouts during assembly, using regular files and directories only. Record both input and resulting digests. |
| LIMS component repositories at the stack's resolved revisions | Seven self-contained `git_bundle` records named `us3_sql`, `us3lims_dbutils`, `us3lims_gridctl`, `us3lims_common`, `us3lims_webinfo`, `us3lims_newinst` and `us3lims_dbinst`. Each includes its 40-character `commit`, the selected release branch and a tracked `VERSION`. These are scripts, schemas and templates. No guest compilation occurs. |
| OL10 repositories and approved platform builds | `rpm` records for the complete runtime dependency set. Include Git, Python bindings, Apache, PHP-FPM and extensions including Imagick, MariaDB, MUNGE, Slurm, environment modules, MPI and math libraries, Qt and Qwt, policy tools, mail, firewall, desktop and VNC dependencies, fonts and enabled site features. |

For each component, use a clean build checkout at the pinned revision and
export a full branch with `git bundle create component.bundle refs/heads/BRANCH`.
Check that its tip matches the manifest. A source tarball without release
metadata cannot substitute for these inputs. Restrict distribution to
authorized content, including any history carried by Git bundles.

Resolve RPM dependencies on a clean matching base image with the same CPU
architecture. Freeze the base image digest and the complete RPM list, including
dependencies already installed on the builder but absent on the target.
Package Qt and Qwt for the paths used by the shared modules
(`/opt/qt-<qt>` and `/opt/qt-<qt>-qwt-<qwt>`). Supply a compatible MPI
module and launcher. Verify redistribution rights before shipping.

For a single offline distribution, include the installer, pinned controller
environment, roles and collections, guest records, templates, documentation
and verification tools. Exclude credentials, private keys, site policy and
customer data. Verify the outer digest independently before extracting to
the controlled staging directory. Pass the guest subset to the server play.
Both individual and bundled inputs must be approved outside the guest.

The play verifies local files under the installer lock. It disables external
RPM repositories, verifies installed non-configuration payloads, activates
the desktop and analysis trees and checks shared library resolution. Git
checkouts and the dbutils instance clone use local repositories. The common
configuration path handles site settings, databases, SELinux, services and
backups. Component-only callers may invoke `lims_packages` directly for a
subset, without activating or configuring a server.

Use the legacy server entry point with the same selection for maintenance.
The guest retains the pinned component identity in
`/etc/lims-package-selection.json`. A different artifact set or implicit
switch to source is refused. Recover a failed deployment from its recorded
selection or restore the snapshot. Never remove the record to force an update.

Qualify the exact assembled bytes on a network-isolated guest, including
reboot, repeat installation, login and job completion. Retain assembly,
installation and validation records separately. Promote the same bytes
after approval. A nightly result alone cannot qualify a release.

### Server compatibility

| Enterprise Linux | LIMS version | Qt |
|---|---|---|
| 8 | 4.1.0 (legacy default), 4.2.0 | 5 |
| 8 | 4.3.0 | 5 or 6 |
| 10 | 4.3.0 | 6 |

This table describes the server installer's compatibility check, not release
approval. The 4.3.0 candidate is still in development. The check uses the
numeric part of versions such as `4.3.0-dev`. Checkout checks still require
the applicable VERSION and ref rules below. Other EL combinations are refused.
The Qt and Qwt defaults now live in `roles/site-release-defaults`. Review
existing inventory overrides before the first run. Supply both Qt variables
as quoted strings in inventory or via extra vars, e.g.
`-e qt_major_version=6.12 -e qt_version=6.12.0` for that Qt release.
Qt 6 on EL8 also needs the matching GCC toolset (see install-qt6-playbook.yml).
The default Qt pair is 5.15 and 5.15.19. On EL10 this pair is rejected before
any package setup, including when Qt 5 is already installed.

Check just the requested inputs against the target facts for a 4.2.0 host
using the same inventory and variable files as the intended installation.

```sh
ansible-playbook -i inventory.yml site.yml --check --tags compatibility \
  -e lims_operation=install -e site_release=release-2026-Q3 -e site_release_version=4.2.0
```

This checks the hostname, requested versions and component pins. It does
not inspect the existing checkout or certify readiness. Run the full play
only on the intended fresh host with the required site inputs. To run the
controller regression suite with synthetic facts and no target, use
`python3 -m unittest discover -s tests -v` in the controller environment.

### Site inputs and repeat runs

- Fresh installations through `site.yml` require `lims_admin_public_keys` in
  encrypted site variables. Map each Linux login to one OpenSSH public key.
  These logins receive wheel and VNC access at initial provisioning. The
  legacy entry point preserves its existing initial account list when the
  mapping is omitted. Neither path reconciles removed users on later runs.
  The mapping controls OS and VNC accounts only. Database seeds are unchanged.
- `NO_LIMS` accepts Boolean values and their usual command-line forms.
  Use the legacy entry point for non-LIMS deployments. The new entry point
  accepts installation only. Keep both the release and Qt selections stable
  when resuming an interrupted installation using the legacy command.
- MariaDB and slurmd use systemd priority drop-ins. A running process at the
  requested priority keeps its PID. An existing full slurmd unit override
  remains in place. Review that file against the vendor unit after upgrades.
- The first source build without a matching MPICH record rebuilds the library.
  Later runs check the resolved source revision, compiler, build recipe, runtime
  files and version. A change requires rebuilding dependent applications.
- Pre-4.3.0 layouts retain the legacy SELinux disable step. EL8 with
  4.3.0 preserves the host mode. EL10 requires a site policy and enforces it.

### Site SELinux settings for EL10

Start with targeted SELinux enabled. On disabled hosts, plan a maintenance
window for relabeling and reboot before installation. Complete product
conversion on the old OS before changing enforcement. Supply these values
from protected inventory or an external controller.

| Variable | Value |
| --- | --- |
| `lims_selinux_file` | Absolute controller path to the approved plaintext CIL file |
| `lims_selinux_module` | Module name without the extension, reserved for this site at priority 400 |
| `lims_selinux_sha256` | Lowercase digest from the approved release record |
| `lims_selinux_fcontexts` | List of persistent rules with `target` (absolute path expression) and `setype` |
| `lims_selinux_relabel_paths` | List of specific paths to relabel recursively |
| `lims_selinux_booleans` | Optional list of booleans to persist as enabled |

Keep policy and site data outside this repository. Review old rules and
booleans when changing policy. Removing an item from inventory leaves it
in place. Restore the previous policy and rules on failure, relabel and
rerun. After a planned reboot repeat the verify entry of `lims_selinux`
and confirm web access, a login and a completed Slurm job. Active units
alone do not establish application readiness.

### Required server settings

Both entry points need the six database passwords below and the mail relay
credentials `postfix_relay_smtp_user` and `postfix_relay_smtp_password`.
Leave the relay credentials out for a relay without a login
(`postfix_relay_login: false`) or a server that sends no mail
(`postfix_relay_enabled: false`).
Store them in an Ansible Vault file outside this checkout. Empty values,
example passwords and line breaks are refused. The existing INI and PHP
formats require database passwords without quotes or backslashes.
Supply a numeric `rtunnel_service_port` or set `rtunnel_service_enabled: false`
and `rtunnel_service_state: stopped`. SSH accepts a new tunnel host on first
contact and refuses changed keys. Provision the known host key in advance
when first contact must also be verified.
`rtunnel_service_account`, `rtunnel_service_key` and
`rtunnel_service_host_key_check` change the account, key file and host key
check (`"yes"` refuses an unknown host).

Check the release, credentials, administrator mapping and deployment settings
without provisioning. Use the same inventory and vault for the installation.

```sh
ansible-playbook -i inventory.yml site.yml --check --tags site-inputs \
  --ask-vault-pass -e @/secure/site.yml -e lims_operation=install
```

This checks the input format. It does not authenticate to the relay or database.
On existing systems, dbutils retains its current `db_config.php`. Coordinate
password rotation with that file and any other clients.

`us3_db_pass` - database password for newus3 user

`root_db_pass` - database password for root mysql user 

`gbl_db_pass` - database password for global (gfac) user 
 
`us3php_db_pass` - database password for us3php user 

`limsadmin_db_pass` - database password for limsadmin 

`admin_email` - Email of Admin that will be primarily responsible for the LIMS server. A host built from main has the former fixed default (us3-admin@biophysics.uleth.ca) in listen-config.php; upgrading it to 4.3.0, pass `--site-admin-email` with this address to `uslims_upgrade.php`.

`admins_db_pass` - Initial DB password for all admins - Defaults are for Alexey, Borries and Gary

`ipaddr_ext` - External/Public facing IP address of the LIMS server 

`ipaddr_int` - The internal IP address of the host
 
`cron_admin` - MAILTO cron admin needs to be defined. 

### Apply cluster defaults to existing people

Choose one submission profile. The default is `submit_localonly`. Set
`submit_remoteonly` or `submit_localandremote` for a different site profile.
Gridctl reads the instance's own `cluster_config.php` when present. Otherwise
it reads the site template in `uslims3_newlims`. The active entries determine
the authorized cluster set. Review instance overrides before applying a profile.

A new Demo import initializes all users. Routine reruns preserve individual
assignments. To replace all existing assignments and the default for future
users, add this **one-run** extra variable to the server command, substituting
the intended databases.

```sh
-e '{"lims_update_people_databases":["uslims3_Lab","uslims3_Core"]}'
```

The default list is empty. Use full database names, including `uslims3_Demo`
if needed. The installer checks that all named targets have metadata and a
people authorization column before starting the requested updates. Gridctl
runs `set_cluster_authorizations.php <database> updatepeople` per target.
A failure cannot roll back earlier updates. Save current assignments before
running this option. Leaving the list in inventory reapplies it on every run.

### Optional variables:

`lims_enable_gmp` - `true` for a GMP site; sets `enable_GMP` in the dbinst base config written on first install. Default `false`.

`lims_enable_pam` - `true` to enable PAM login; sets `enable_PAM` in the same base config. Default `false`.

`lims_single_tenant_deployment` - on a fresh install of 4.3.0 or later, sets `$single_tenant_deployment` in `global_config.php`. `true` (the default) for one organization, with its own instances and the Demo; `false` for a shared host serving several. On a single-tenant host, the queue pages show a level-4 admin only the jobs of the instance they are logged into, and `uslims_upgrade.php`'s idle check stops on a busy Slurm node. An existing host, or a release before 4.3.0, is left as it is; change it there in `global_config.php` or with `uslims_upgrade.php --single-tenant yes|no`.

`lims_upgrade_allow_logins` - users whose login sessions may stay while `uslims_upgrade.php` runs: a console autologin (a cloud image that logs a user in on tty1, for example) or a monitor that has to stay logged in. A list of user names, or a comma-separated string with `-e`. Each call to `uslims_upgrade.php` (the preflight `--check` and both `--apply` calls) passes them as `--allow-login` and `LIMS_ALLOW_LOGINS`, and its idle check lists their sessions as a note. Default none: any other login session makes the host not idle, so those calls are refused and a fresh install stays unfinished. Needs a dbutils whose `uslims_upgrade.php` has `--allow-login`.

Set these in the inventory or host_vars, not in the playbook's `vars:`, which would override them.

### Release pinning

`site_release` - the ref (branch or tag) every checkout is pulled from, e.g. `release-2026-Q3` or `v4.2.0`. Set it, and `site_release_version`, in the inventory or host_vars, as above. With neither set, a host is built from `release-2026-Q2` (4.1.0), the default in `roles/site-release-defaults`. Component refs follow the release. Inventory pins and extra vars must match it.

`site_release_version` - the VERSION file that ref carries, e.g. `4.2.0`. Required when `site_release` is set; each existing checkout's VERSION is compared with it.

On an existing host the play checks the deployed versions and job state before package setup. After stopping the gridctl services for `uslims_upgrade.php --check` (it starts again only what it stopped, and changes nothing else), it refuses when the check finds a problem. In all:
- a checkout is on another ref or VERSION than declared (a host not yet upgraded to that release, or a stale checkout);
- the host is busy (Slurm jobs, unfinished LIMS jobs, live job monitors or unsettled dispatch requests, as `uslims_jobs.php --busy` reports them), naming what is running;
- `uslims_upgrade.php --check` reports failures this run cannot fix, settings only an operator can give, or conversion work not yet done (this playbook does not convert a host; finish the upgrade with `uslims_upgrade.php --apply`). Failures that each concern one instance are named and the run continues.

The preflight comments out the LIMS lines in `/etc/crontab` and stops `us3-listen` while it checks, and restores both afterwards, refused or not. A run that died while the host was idled leaves `/etc/crontab.pre-upgrade-preflight`; the maintenance entry point restores it after checkout and OS checks.

### After an OS-only upgrade

`lims_os_upgrade` - `true` (`-e lims_os_upgrade=true`) to converge a working host after an in-place OS upgrade (for example OL 8 to 10 with Leapp), which keeps the LIMS code and data as they were. Default `false`. With it:
- no checkout is pulled, checked out or re-cloned: every LIMS checkout, `/opt/ultrascan3` and `~us3/us3-nodb` stay at their commits, with any local changes;
- `uslims_upgrade.php` is not run, neither the preflight `--check` nor the `--apply` calls;
- `/opt/ultrascan3` and `~us3/us3-nodb` (installed into `~us3/cluster`) are recompiled in place against the Qt and Qwt the run builds, after the old build's output is removed (objects, moc files, and the Makefiles and `.qmake.stash` files qmake generated). `/opt/ultrascan3/bin` is given the tree's owner for the rebuild and its own owner back after it. A program that already loads that Qt is left as it is, so a rerun compiles nothing.
- on EL10, the VNC display assignments vncadmin made on the old OS, which RPM keeps as `/etc/tigervnc/vncserver.users.rpmsave` when the old tigervnc-server goes, are put back if the new `vncserver.users` has none;
- the users' UltraScan launchers (`~/.local/share/applications`), copied from the old `/etc/skel` and naming the old Qt, are replaced with the new ones (update-users-dotlocal, as in upgrade-qt-playbook.yml).

On EL10 install-vncserver-el10 also installs firefox, with or without the mode: Leapp's EL9 to EL10 upgrade removes it.

The run refuses, before it changes anything, on a host without `global_config.php` or either source tree, and on EL10 for a release before 4.3.0 (not supported there; upgrade the LIMS on the old OS first). Idle the host before the OS upgrade; this run does not check it. See UPGRADE-AND-INSTALL-MODEL.md.

### Qt 5 to Qt 6 without an OS upgrade

`upgrade-qt-playbook.yml` with `-e in_place=1` moves a working EL8 host (Oracle Linux, RHEL or Rocky 8.10) from Qt 5.15 to Qt 6.12 and recompiles UltraScan against it, without upgrading the OS (ultrascan-tickets#1463). The ultrascan3 checkouts, `/opt/ultrascan3` and `~us3/us3-nodb`, stay at their commits with any local changes and are recompiled in place, as the OS-upgrade converge does. Qt 5 and its Qwt stay in `/opt`, so the host can go back.

It needs:
- LIMS 4.3.0 or later, as both checkouts' `VERSION` files say. SOMO builds with Qt 6 from 4.3.0 on, so the play refuses an older tree; upgrade the LIMS on Qt 5 first.
- A Qt 6 build requires 70 GiB free on the filesystem that holds `/opt`. Repeat runs skip this check when the core library, qmake and xcb plugin are present and no rebuild is requested. An interrupted Ninja install leaves `/opt/qt-<version>.install-pending` so the next run rebuilds even if some files were installed.
- An idle host: no Slurm jobs and no LIMS work in flight. The play refuses a busy host and stops `us3-listen` while it runs, so no job starts while `us_mpi_analysis` is replaced; it starts it again at the end. Ask the users to close UltraScan.
- The CodeReady Builder (PowerTools) and EPEL repositories the install enabled, for gcc-toolset-13, gperf and xcb-util-cursor.

The steps, run from the control host in this repository (as for the install play):
1. On the LIMS host, read the release and the branch both checkouts are on; both must name the same branch:
   ```
   cat /opt/ultrascan3/VERSION
   git -C /opt/ultrascan3 rev-parse --abbrev-ref HEAD
   sudo -u us3 git -C ~us3/us3-nodb rev-parse --abbrev-ref HEAD
   grep QTDIR /etc/modulefiles/ultrascan/gui-build
   ```
2. Add the intended host to the `qt_targets` inventory group. Both `upgrade-qt-playbook.yml` and `install-qt6-playbook.yml` use that group. Verify the host list with `ansible-playbook upgrade-qt-playbook.yml --list-hosts`. Use the same `--limit` for verification and execution if the group contains other hosts.
3. Without `run=1` the play changes nothing: it prints the OS, Qt, Qwt, MariaDB, OpenSSL, PHP and MPI versions and the free space, and refuses what the run would refuse. Use the branch from step 1, and `-m64` for `-march=native` on a VM where `-march=native` fails:
   ```
   ansible-playbook upgrade-qt-playbook.yml -e "optimization='-march=native'" -e "us3_branch='BRANCH'" -e "qt_major_version=6.12" -e "qt_version=6.12.0" -e "in_place=1" -e "user_home='/home'" -e "install_commercial=true"
   ```
4. The same command with `-e "run=1"` added does the upgrade. It takes hours, most of them building Qt:
   - build-qt6 builds Qt 6.12.0 into `/opt/qt-6.12.0` with gcc-toolset-13, and build-qwt Qwt 6.3.0 into `/opt/qt-6.12.0-qwt-6.3.0`;
   - build-us3 removes the old build's output from `/opt/ultrascan3` (objects, moc files, qmake's Makefiles and `.qmake.stash` files) and builds UltraScan, SOMO and the manual again with gcc-toolset-13, then checks that every program and library in `/opt/ultrascan3/bin` and `lib` loads Qt 6.12.0 and finds all its libraries;
   - build-us-mpi does the same for `~us3/us3-nodb`, installs `us_mpi_analysis` into `~us3/cluster`, and runs its MPI, Slurm and analysis tests;
   - the `ultrascan/gui`, `gui-build`, `home-gui-build`, `mpi` and `mpi-build` modulefiles, `/opt/ultrascan3/bin/us.sh`, `us_somo.sh` and `us_env.sh`, and the users' UltraScan launchers (`/etc/skel` and each `~/.local/share/applications`) name Qt 6.12.0; `gui-build` and `mpi-build`, which `uslims_git_info.php` uses to rebuild `us_mpi_analysis`, load gcc-toolset-13.
5. From then on, give every later run of the install play or this playbook on that host the same Qt, in its inventory or host_vars: `qt_major_version: "6.12"`, `qt_version: "6.12.0"` and `gcc_toolset_version: 13`. With the Qt 5 defaults, a run writes the modulefiles for Qt 5 again while the programs are built for Qt 6.

To go back to Qt 5, run step 4 with `-e "in_place=1"` and without the three Qt 6 settings: Qt 5.15.19 and its Qwt are still in `/opt`, so nothing but UltraScan is built (with gcc-toolset-9, as before). Once the host stays on Qt 6, `/opt/qt-5.15.19`, `/opt/qt-5.15.19-qwt-6.3.0` and the Qt sources (`/opt/qt-everywhere-src-*`) can be removed by hand. `/opt/qt` still points at Qt 5; nothing in these roles reads it.

A run that stops partway leaves `us3-listen` stopped. Fix what it names and run it again: what is already built and installed is not built again, and the run starts `us3-listen` at its end. In the meantime, `systemctl start us3-listen` starts it.

`in_place` is refused together with `qt_force_rebuild` or `keep_qt`, which move both trees aside and clone new ones instead (the Qt 5 upgrade above). Qt 6 is refused without `in_place`, for a checkout before 4.3.0, and when `us3_branch` is not the branch the checkouts are on (make-uma's update step checks it out). Qt 5 is refused on EL10, which builds Qt 6 only.


### Run a fresh installation

Review `roles/site-release-defaults/defaults/main.yml` before deployment.
Inventory overrides these defaults, including component pins and service
settings. Check for old inventory values previously masked by play vars.
Keep using the inventory names `admin_email`, `org_name`, `self_signed`
and `slurm_md5` for overrides. The `lims_server_*` values supply server
fallbacks to roles that also run on their own. Supply credentials and replace the example
addresses and site settings using an encrypted extra-vars file. Keep that file outside
the repository. Put the administrator mapping, release pair and Qt versions
in the same file. Include the inventory group `lims_servers`.

```sh
ansible-playbook -i inventory.yml site.yml --ask-vault-pass \
  -e @/secure/site.yml -e lims_operation=install
```

The compatibility tag checks inputs only. A full run provisions the host,
updates packages and attempts the bundled Demo import by default. See
[the Demo package issue](https://github.com/ehb54/ultrascan-tickets/issues/1468)
before attempting a 4.3.0 installation.

### Server play structure

The play runs read-only input checks, reserves the host, then runs the
deployment roles in order. It flushes handlers before provisioning and
before marking completion. The release gate validates each component
before Git updates it. The LIMS role manages the pending installation marker.

`lims_maintenance` owns the three dbutils operations, the matching crontab
snapshots and recovery. Preflight checks for work before suspending cron.
Host and Demo convergence suspend cron first. The service role idles the
listener and resumes it only if this operation stopped it.

### Recovery after interruption

Both server entry points reserve `/run/lims-install.lock` with an atomic
directory creation. The lock spans preflight through completion and is
released on success or ordinary task failure. The compatibility check does
not take the lock. Independent commands outside these plays do not honor it.

If a controller dies or the host becomes unreachable, confirm that no
installer or dbutils operation is running. Inspect the listener, any
runtime drop-in and the original crontab snapshots. Only then remove an
abandoned empty lock directory with `rmdir /run/lims-install.lock`.
Resume with the legacy entry point at the same release. A single snapshot
can be restored automatically. Reconcile multiple snapshots manually before
retrying. Verify the listener against its prior state after a lost connection.

## Installer quality checks

The [testing guide](TESTING.md) covers the controller checks, the Oracle
Linux 8 and 10 Molecule jobs, local reproduction and full-host qualification.
Run `python scripts/quality.py` for the controller suite and repository lint, and
`scripts/test-molecule.sh 8` or `scripts/test-molecule.sh 10` for an isolated
target after installing the test dependencies. Use `ansible-lint --offline`
to repeat just the lint step. Install the pinned roles and collections first.

### Role names and operational plays

Keep the established directory names when calling roles. For example,
`config-lims-database` remains the local import path. Its metadata declares
`config_lims_database` as the Galaxy name. These roles are maintained together
and are not individually published. Use lowercase underscores for new roles.

Run the email and metadata plays with the default linear ordering. Only the
current host set contributes to the combined report. Updates requested through
`update_git` require a fast-forward on the existing dbutils upstream.
Configuration collection requires GnuPG with loopback pinentry and write
access to the per-host destination for the controller user. It encrypts in a
private staging directory and removes that directory on success or failure.
A lost controller can still leave staging files behind.

### Retirement review

| Component | Decision |
| --- | --- |
| `initial-lims-deploy`, `update-lims-configs` | Legacy entry points. Confirm external callers before retiring either one. |
| `config-lims-packages` | Retain while the two legacy entry points above still include it. |
| `config-lims-scigap`, `build-qt-test` | No active tracked callers found. Confirm external use before deletion. |
| `install-reverse-tunnel` | The production play uses `install-reverse-tunnel-service`. Check hosts still using the rc.local launcher before removal. |
| `add-demo-dbinst` | Review external standalone imports before retiring this older path. The installer uses `install-demo-dbinst`. |
| `applyrole-playbook.yml` | Site-specific fail2ban invocation. Confirm its operator still needs it. |
| `email-playbook.yml`, `getconfigs-playbook.yml`, cluster and upgrade plays | Retain as separate operational entry points. Absence from server setup is expected. |

## Related Projects

[Ultrascan3](https://github.com/ehb54/ultrascan3)

### MariaDB TLS inputs

Set `lims_database_tls_dir` to an absolute directory on the controller
containing the matching `server-cert.pem`, `server-key.pem` and
`ca-cert.pem`. Keep the private key outside the checkout and distribution.
This selection is independent of the web server's `self_signed` option.
Omitting the directory preserves the legacy role file lookup, including
the `NO_LIMS` suffix.
