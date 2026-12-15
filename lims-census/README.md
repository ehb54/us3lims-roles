# LIMS census

A read-only census of the UltraScan LIMS instance databases (`uslims3_*`). It writes aggregate counts per database, such as experiments, datasets, models by analysis method, optics and GMP runs, to one JSON file per host. The JSON holds no free text, names or data from the databases.

## Files

| file | what it is |
|---|---|
| `../lims-census-playbook.yml` | Runs the census on the hosts given with `-l` and fetches each host's JSON to the control host. |
| `lims_census.php` | The census. It runs on a LIMS host as `us3` and reads `db_config.php` from the dbutils directory. With no arguments it prints help and does nothing. |
| `census_rules.json` | Application classes as regular expressions over sample, buffer, run and project text, plus structural rules (multi-wavelength = 4 or more wavelengths; small molecule = every analyte of type Other below 2 kDa; dense buffer = 1.05 g/mL or more). |
| `census_rollup.pl` | Merges the per-host JSON files into Markdown tables, and flags databases that look like copies of each other. Counts from 1 to 9 print as `<10` unless `--no-suppress` is given. |
| `tests/` | A container test (MariaDB 10.3.39 with the `us3.sql` schema and synthetic rows; PHP 7.4 and 8.2) and a test of the rules against example texts. |

## Read-only by construction

- The script sets its session `READ ONLY` before anything else runs.
- Every statement goes through one function, which refuses anything that is not `SELECT` or `SHOW`.
- No blob column (`rawData.data`, `editedData.data`, `model.xml`) or GMP report file is read.
- The playbook runs the script with `nice -n 19 ionice -c3`, from a private temporary directory owned by `us3`. It removes that directory afterwards, whether the run succeeded or not.
- The output file is created mode 600. The script refuses to overwrite a file or to write under a web root.

Free text (descriptions, labels, comments, runIDs) is read on the host to classify datasets, and it stays there.

## Running it

From a checkout of this repository on the Ansible control host, always with an explicit host list (the playbook refuses to run without `-l`):

```
ansible-playbook lims-census-playbook.yml -l <host1>,<host2>,...
```

For each host it writes `<host>_census.json` (counts) and `<host>_census.log` (database names and timings) to `$HOME/census/<date>/` on the control host. Use `-e census_dir=<dir>` to put them somewhere else.

Options (`-e`, or host variables in the inventory):
- `census_db_exclude: [ uslims3_SomeCopy ]` skips databases on a host;
- `census_salt=<secret>` adds a salted hash of each database name, so that the same database on two hosts can be matched. Use one salt for every host in a census, and keep it out of any repository. Copies are also caught without the salt, from overlapping rawData GUIDs;
- `census_timeout_sec` sets the time limit per host (default 43200, 12 hours).

Databases are labelled `db001`, `db002`, … in the order of their names (byte order). The labels change if databases are added or removed on that host. Real names go in the JSON only if the script is run by hand with `--keep-db-names`.

To merge the results (Perl with JSON::PP; on EL8 the package is `perl-JSON-PP`):

```
perl lims-census/census_rollup.pl $HOME/census/<date>/*_census.json > census_rollup.md
```

Add `--exclude <host>:<db label>` for each copy, test or teaching database to leave out of the totals.

## Definitions

- **dataset**: one `rawData` row, which is one cell, channel and wavelength (a triple).
- **cell-channel**: one distinct experiment, cell and channel. A 50-wavelength channel is 50 datasets but only one cell-channel.
- **optics**: the run type in `rawData.filename` (`runID.RA.1.A.280.auc`): RA, RI, IP, FI, WA or WI.
- **model method, HPC or desktop, and Monte Carlo**: parsed from `model.description` (`runID.triple.e<edit>_a<date>_<TYPE>_<request>_<iter>.model`). A 6-digit request ID means an HPC job, and `local` means a desktop fit. A model counts as Monte Carlo when its type has `-MC`, its iteration is `mcNNNN`, or `MCIteration` is above 1.
- **best RMSD**: the square root of the smallest `model.variance` on a dataset, binned at 0.1 decade per optics type. Units differ by optics (OD, fringes, counts).
- **sample-level and run-level class**: a class found in solution, analyte, buffer or cell text is sample-level. A class found only in run or project text is run-level, and is counted only when the dataset has no sample-level class.
- **species-fit runs**: the multi-wavelength species fit writes synthetic runs named `SSF-<runID>` (`us_mwl_species_fit.cpp`). They are counted separately and left out of the class tallies.
- **ABDE**: buoyancy-typed experiments, plus velocity-typed experiments with a gradient-forming buffer or analyte, or a density-gradient class in their text. Some ABDE runs were imported as velocity to get past import problems. The rollup prints both counts as a range.
- **GMP reports**: `autoflowGMPReport` rows, by year of `timeCreated`. That column updates on every change, so the year is that of the report's last change.
- **GMP signature sets**: one per GMP run, created when the run is set up. A set stays in `autoflowGMPReportEsign` while signatures are pending (`eSignStatusAll` = NO). When the last signer signs, the set is moved to `autoflowGMPReportEsignHistory` (`eSignStatusAll` = YES). The census counts both tables (`gmp_esign_by_year_status` and `gmp_esign_history_by_year_status`), by status and by the year of the run with the same ID, taken from `autoflowHistory` or else `autoflow`. Sets whose run is not found are `unknown`. Census v4 read only the live table.

## Validation of the application classes

The classes are keyword rules, so check them on a sample before using them. On one host, as `us3`:

```
php lims_census.php --sample-sheet ~/census_sheet.tsv --seed <n>
```

The sheet holds free text and is created mode 600: keep it on the host. A reviewer fills in its `truth` column. Then `php lims_census.php --score ~/census_sheet.tsv` prints precision and recall per class (weighted by stratum, with Wilson intervals). Delete the sheet afterwards.

## Tests

Rules against example texts (no database needed):

```
perl lims-census/tests/test_rules.pl lims-census/census_rules.json lims-census/tests/rules_examples.tsv
```

End to end, in throwaway containers on a test host with docker (or rootless podman with `DOCKER=podman`), from the repository root:

```
bash lims-census/tests/run_container_test.sh <path to us3_sql's us3.sql> <new output dir>
```

It loads the schema and `tests/synthetic_data.sql` into three databases, runs every action under PHP 7.4 and 8.2, and compares the counts with `tests/expected_census.json`. It also turns on the server's general log and checks that only `SELECT`, `SHOW` and session `SET` statements arrived. On a host with other work running, add `DOCKER=lims-census/tests/docker_cpucap.sh` to cap each container at one CPU. The containers and images it made are removed at the end.
