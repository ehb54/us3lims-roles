# install-demo-dbinst

Imports the demo instance `uslims3_Demo` on a LIMS host from a dbmigrate package in `files/`, with dbutils' `stage3_import_databases.php`. It runs once: a host where the instance is already in place (its docroot, its database with tables, and its metadata row) skips the import.

## The demo packages

`stage3_import_databases.php <dbhost> ...` reads `export-full-<dbhost>.tar`, where `<dbhost>` is the name the package was exported under. The role chooses the package by release:

| Release | Package | Made |
|---|---|---|
| before 4.3.0 | `export-full-uslims.aucsolutions.com.tar` | 2025-01, with dbutils before 4.3.0 |
| 4.3.0 and later | `export-full-lims-demo.invalid.tar` | 2026-12-16, with dbutils main db69d9e (4.3.0-dev), from the package above |

Since us3lims_dbutils#80, stage3 refuses a package without each database's repair list (`export-<dbhost>-<db>-charset.json`) and table fingerprints, which only dbutils 4.3.0's stage2 writes. The older package has none, so a 4.3.0 host needs the newer one (ultrascan-tickets#1468). A release before 4.3.0 keeps the older package: its stage3 has not been tested with the newer format.

The 4.3.0 package holds the same demo data. Every table of the older package has the same record count. The package adds four empty tables from the 4.2.0 schema (`autoflowAnalysisABDE`, `autoflowAnalysisABDEStages`, `people_audit`, `personal_access_tokens`). stage2's character set check found all text ASCII or already in place, so nothing needed a repair. The three admin accounts carry a password hash of a throwaway value, which the install replaces (`uslims_people.php --update`). The instance `config.php` in the package is kept for reference only; stage3 writes a new one.

## Making the 4.3.0 package again

This is how the 4.3.0 package was made: dbutils' README, "dbmigrate", for a host still on an older release. Use a throwaway test host, never a production one.

1. Name the test host `lims-demo.invalid` (`hostnamectl set-hostname lims-demo.invalid`). The package carries this name. A `.invalid` name never resolves outside the host, so no tool there can reach a real server through it.
2. Install a release before 4.3.0 (release-2026-Q3, 4.2.0) with install-lims-server-playbook.yml, with `hostname: lims-demo.invalid`, `ipaddr_ext` and `ipaddr_int` `127.0.0.1`, and fresh throwaway passwords. This role then imports the older package. The package's `config.php` takes the host's address from `ipaddr_ext`.
3. Set up a separate checkout of dbutils main, as root:
   ```
   install -d -o us3 -g us3 -m 755 ~us3/lims/database/utils-export
   sudo -u us3 git clone -b main https://github.com/ehb54/us3lims_dbutils.git ~us3/lims/database/utils-export
   install -o us3 -g us3 -m 600 ~us3/lims/database/utils/db_config.php ~us3/lims/database/utils-export/
   install -o us3 -g us3 -m 600 ~us3/lims/database/utils/dbmigrate/my.cnf ~us3/lims/database/utils-export/dbmigrate/
   ```
4. Take the site offline (dbutils' README, "Upgrading a host", first step): `systemctl stop httpd php-fpm us3-listen`, and comment out the LIMS lines in `/etc/crontab`.
5. Export, as us3, in `~us3/lims/database/utils-export/dbmigrate`:
   ```
   php stage1_export_metadata.php lims-demo.invalid
   php stage2_export_databases.php lims-demo.invalid 228
   ```
   The second argument names a `schema_rev<N>.sql` file in dbutils. It is used only to list tables that are not in that schema, which stage2 then exports too. dbutils has no schema file for current us3_sql revisions, so use the newest one there (228).
6. Copy `export-full-lims-demo.invalid.tar` into `files/`. Before committing it, check that it holds no host name, address or password of the test host.
