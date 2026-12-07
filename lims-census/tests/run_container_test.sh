#!/bin/bash
#
# run_container_test.sh
#
# Test lims_census.php end to end in throwaway containers: MariaDB 10.3.39
# (the production version) loaded with us3.sql and SYNTHETIC rows, and PHP 7.4
# and 8.2 CLI with mysqli. Never touches a host database. Run it on a test host
# (docker, or rootless podman with DOCKER=podman) from the repository root:
#
#   bash lims-census/tests/run_container_test.sh <us3.sql> <outdir>
#
# <us3.sql> is us3.sql from us3_sql main (its SOURCE lines are skipped).
# <outdir> must be new or empty; results go to <outdir>/results.txt.
# On a host with other work running, cap each container at one CPU with
# DOCKER=lims-census/tests/docker_cpucap.sh. The containers and the two
# built PHP images are removed at the end; images this run pulled are removed
# too unless KEEP_IMAGES=1.

set -uo pipefail

if [ $# -ne 2 ]; then sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; exit 0; fi
CENSUS=$(cd "$(dirname "$0")/.." && pwd)
[ -f "$1" ] || { echo "missing $1"; exit 2; }
SQLDIR=$(cd "$(dirname "$1")" && pwd)
SQLFILE=$(basename "$1")
if [ -e "$2" ] && [ -n "$(ls -A "$2")" ]; then echo "$2 is not empty"; exit 2; fi
mkdir -p "$2" || exit 2
OUT=$(cd "$2" && pwd)
D=${DOCKER:-docker}
N=lcensus$$
MDB_IMG=mariadb:10.3.39
PW=censustest
: > "$OUT/results.txt"
FAILS=0
PULLED=()

pass() { echo "PASS $*" | tee -a "$OUT/results.txt"; }
fail() { echo "FAIL $*" | tee -a "$OUT/results.txt"; FAILS=$((FAILS+1)); }
check() { if eval "$2"; then pass "$1"; else fail "$1"; fi; }

cleanup() {
    $D rm -f "$N-mdb" >/dev/null 2>&1
    $D rmi -f "$N-php74" "$N-php82" >/dev/null 2>&1
    if [ "${KEEP_IMAGES:-0}" != 1 ]; then
        for img in "${PULLED[@]}"; do $D rmi "$img" >/dev/null 2>&1; done
    fi
}
trap cleanup EXIT

for img in "$MDB_IMG" php:7.4-cli php:8.2-cli; do
    if ! $D image inspect "$img" >/dev/null 2>&1; then
        $D pull -q "$img" >/dev/null || { echo "cannot pull $img"; exit 2; }
        PULLED+=("$img")
    fi
done
echo "pulled this run: ${PULLED[*]:-none}" | tee "$OUT/pulled_images.txt"

for v in 74 82; do
    mkdir -p "$OUT/img$v"
    printf 'FROM php:%s.%s-cli\nRUN docker-php-ext-install mysqli >/dev/null\n' "${v:0:1}" "${v:1:1}" > "$OUT/img$v/Dockerfile"
    $D build -q -t "$N-php$v" "$OUT/img$v" >/dev/null || { echo "image build failed for php $v"; exit 2; }
done

$D run -d --name "$N-mdb" --log-driver none \
    -e MARIADB_ROOT_PASSWORD=$PW -e MYSQL_ROOT_PASSWORD=$PW \
    -v "$SQLDIR:/sql:ro,z" -v "$CENSUS:/census:ro,z" "$MDB_IMG" >/dev/null

M="$D exec -i $N-mdb mysql -uroot -p$PW -h127.0.0.1"
for i in $(seq 1 90); do
    $M -e 'SELECT 1' >/dev/null 2>&1 && break
    sleep 2
done
$M -e 'SELECT 1' >/dev/null 2>&1 || { echo "MariaDB did not come up"; exit 2; }

for db in uslims3_censusA uslims3_censusB uslims3_Demo uslims3_global; do
    $M -e "CREATE DATABASE $db" || exit 2
done
for db in uslims3_censusA uslims3_censusB uslims3_Demo; do
    $D exec -i "$N-mdb" sh -c "grep -v '^SOURCE' /sql/$SQLFILE | mysql -uroot -p$PW -h127.0.0.1 $db" || { echo "schema load failed for $db"; exit 2; }
    $D exec -i "$N-mdb" sh -c "mysql -uroot -p$PW -h127.0.0.1 $db < /census/tests/synthetic_data.sql" || { echo "synthetic load failed for $db"; exit 2; }
done

# From here on, log every statement the server receives: the census must send only reads.
$M -e "SET GLOBAL general_log_file='/var/lib/mysql/census_general.log'; SET GLOBAL general_log=1"

mkdir -p "$OUT/utils"
cat > "$OUT/utils/db_config.php" <<EOF
<?php
\$dbhost = "127.0.0.1";
\$user   = "root";
\$passwd = "$PW";
EOF
chmod 600 "$OUT/utils/db_config.php"

# PHP runs as the invoking user, so its mode-600 files stay readable here; the web-root
# test runs as container root (rootless podman maps that to this user).
if [ "$(basename "$D")" = podman ]; then USEROPT="--userns=keep-id"; else USEROPT="--user $(id -u):$(id -g)"; fi

for v in 74 82; do
    O=$OUT/php$v
    mkdir -p "$O"
    R="$D run --rm --network container:$N-mdb $USEROPT --log-driver none -e USLIMS_CENSUS_SALT=testsalt -v $CENSUS:/census:ro,z -v $OUT/utils:/utils:ro,z -v $O:/out:z $N-php$v sh -c"
    P="php -d error_reporting=E_ALL -d display_errors=stderr /census/lims_census.php"

    $R "$P > /out/help.txt 2>&1; echo \$? > /out/help.rc"
    check "php$v bare invocation prints help and exits 0" "grep -q '^usage:' '$O/help.txt' && [ \"\$(cat '$O/help.rc')\" = 0 ]"

    $R "$P --list-dbs --utils-dir /utils > /out/list.txt 2>&1"
    check "php$v --list-dbs skips Demo and global" "[ \"\$(tr '\n' ' ' < '$O/list.txt')\" = 'uslims3_censusA uslims3_censusB ' ]"
    $R "$P --list-dbs --include-demo --utils-dir /utils > /out/list_demo.txt 2>&1"
    check "php$v --include-demo adds Demo" "[ \"\$(wc -l < '$O/list_demo.txt' | tr -d ' ')\" = 3 ]"

    $R "$P --census /out/census.json --utils-dir /utils --host-label test-php$v > /out/census.out 2> /out/census.err; echo \$? > /out/census.rc"
    check "php$v --census exits 0" "[ \"\$(cat '$O/census.rc')\" = 0 ]"
    check "php$v --census prints no PHP warning, notice or deprecation" "! grep -Eq 'Warning|Notice|Deprecated|Fatal' '$O/census.err'"
    check "php$v census.json is mode 600" "[ \"\$(stat -c %a '$O/census.json')\" = 600 ]"
    check "php$v census counts match expected" "perl '$CENSUS/tests/check_census.pl' '$O/census.json' '$CENSUS/tests/expected_census.json' 2 > '$O/check.txt' 2>&1"
    check "php$v census holds no free text from the data" "! grep -Eqi 'trastuzumab|fluorescein|AAVrun1|polystyrene|bovine' '$O/census.json'"

    $R "$P --census /out/census.json --utils-dir /utils > /out/over.txt 2>&1; echo \$? > /out/over.rc"
    check "php$v refuses to overwrite" "[ \"\$(cat '$O/over.rc')\" != 0 ] && grep -q 'refusing to overwrite' '$O/over.txt'"
    R0="$D run --rm --network container:$N-mdb --user 0 --log-driver none -v $CENSUS:/census:ro,z -v $OUT/utils:/utils:ro,z -v $O:/out:z $N-php$v sh -c"
    $R0 "mkdir -p /srv/www && $P --census /srv/www/x.json --utils-dir /utils > /out/web.txt 2>&1; echo \$? > /out/web.rc"
    check "php$v refuses a web-root output" "[ \"\$(cat '$O/web.rc')\" != 0 ] && grep -q 'web root' '$O/web.txt'"

    $R "$P --sample-sheet /out/sheet.tsv --seed 7 --per-class 3 --utils-dir /utils > /out/sheet.out 2> /out/sheet.err; $P --sample-sheet /out/sheet2.tsv --seed 7 --per-class 3 --utils-dir /utils 2> /dev/null"
    check "php$v sample sheet prints no PHP warning" "! grep -Eq 'Warning|Notice|Deprecated|Fatal' '$O/sheet.err'"
    check "php$v sample sheet is mode 600" "[ \"\$(stat -c %a '$O/sheet.tsv')\" = 600 ]"
    check "php$v sample sheet has 20 rows" "[ \"\$(grep -v '^#' '$O/sheet.tsv' | tail -n +2 | wc -l | tr -d ' ')\" = 20 ]"
    check "php$v sample sheet strata populations" "[ \"\$(grep '^# stratum' '$O/sheet.tsv' | cut -f2,4,6 | tr '\t\n' ': ')\" = 'aav:4:3 carbohydrate:2:2 density_gradient:6:3 lnp:2:2 mab:4:3 nucleic_acid:10:3 polymer:2:2 small_molecule:2:2 ' ]"
    check "php$v sample sheet is reproducible with the same seed" "cmp -s '$O/sheet.tsv' '$O/sheet2.tsv'"

    # Score: truth = predicted everywhere, then aav rows of the aav stratum marked 'none'.
    perl -F'\t' -lane 'if (/^#/) { print; next } if ($F[0] eq "row") { %c = map { $F[$_] => $_ } 0..$#F; print; next } $F[$c{truth}] = $F[$c{predicted}]; print join("\t", @F)' "$O/sheet.tsv" > "$O/scored_perfect.tsv"
    perl -F'\t' -lane 'if (/^#/) { print; next } if ($F[0] eq "row") { %c = map { $F[$_] => $_ } 0..$#F; print; next } $F[$c{truth}] = $F[$c{stratum}] eq "aav" ? "none" : $F[$c{predicted}]; print join("\t", @F)' "$O/sheet.tsv" > "$O/scored_aav_wrong.tsv"
    $R "$P --score /out/scored_perfect.tsv > /out/score_perfect.txt 2>&1; $P --score /out/scored_aav_wrong.tsv > /out/score_aav_wrong.txt 2>&1"
    check "php$v score: perfect labels give precision and recall 1" "awk '\$2 ~ /^[0-9]+\$/ && \$2 > 0 && (\$3 != \"1.000\" || \$4 != \"1.000\") { bad=1 } END { exit bad }' '$O/score_perfect.txt' && grep -q '^aav ' '$O/score_perfect.txt'"
    check "php$v score: wrong aav labels lower aav precision" "awk '\$1 == \"aav\" { exit !(\$3 < 1.0) }' '$O/score_aav_wrong.txt'"
done

$D exec "$N-mdb" cat /var/lib/mysql/census_general.log > "$OUT/general.log"
perl -ne 'if (/\bQuery\t(.*)/) { print "$1\n" }' "$OUT/general.log" | sort | uniq -c | sort -rn > "$OUT/statements.txt"
check "server log holds census statements" "[ -s '$OUT/statements.txt' ]"
check "every statement the census sent was a read" "! perl -ne 'if (/\bQuery\t(.*)/) { \$q = \$1; next if \$q =~ /^\s*(select|show)\b/i || \$q =~ /^SET (NAMES|SESSION TRANSACTION READ ONLY|GLOBAL general_log)/i; print \"\$q\n\"; \$bad = 1 } END { exit !\$bad }' '$OUT/general.log'"

perl "$CENSUS/census_rollup.pl" "$OUT/php74/census.json" "$OUT/php82/census.json" > "$OUT/rollup.md" 2> "$OUT/rollup.err"
check "rollup runs" "[ -s '$OUT/rollup.md' ] && [ ! -s '$OUT/rollup.err' ]"
check "rollup finds the copies (same salted name, GUID overlap 1.00)" "grep -q '| yes | 1.00 |' '$OUT/rollup.md'"
check "rollup: PHP 7.4 and 8.2 censuses agree" "perl -MJSON::PP -e 'local \$/; for (@ARGV) { open F, \"<\", \$_; \$j = decode_json(<F>); push @c, JSON::PP->new->canonical->encode([ map { \$_->{counts} } @{ \$j->{databases} } ]) } exit !(\$c[0] eq \$c[1])' '$OUT/php74/census.json' '$OUT/php82/census.json'"

echo "$FAILS failed" | tee -a "$OUT/results.txt"
exit $FAILS
