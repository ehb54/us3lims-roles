#!/usr/bin/env bash
# Slurm, PHP, Apache and the web tree on one disposable OL10 server that runs systemd.
# Needs network for packages, and a privileged container for systemd and Slurm's cgroups.
# KEEP_SERVER=1 leaves the container for inspection.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
container=""
cleanup() {
  if [[ -n "$container" && "${KEEP_SERVER:-}" != 1 ]]; then docker rm -f "$container" >/dev/null; fi
  rm -rf -- "${work:?}"
}
trap cleanup EXIT
# The commit id is also the content check. webinfo is the uslims3 root, so newinst goes inside it.
fetch() {
  git init -q "$2"
  git -C "$2" fetch -q --depth 1 "https://github.com/ehb54/$1.git" "$3"
  git -C "$2" checkout -q FETCH_HEAD
}
cp molecule/services/{Dockerfile,us_mpi_analysis.c} "$work/"
mkdir "$work/www"
fetch us3lims_common "$work/www/common" 0abd033179e797f6b34eb48df5f1cba3162f4266
fetch us3lims_webinfo "$work/www/uslims3" 3f72d53689dc92bfe06e03cfa7f029560f77bbfa
fetch us3lims_newinst "$work/www/uslims3/uslims3_newlims" 1ef267ab4916f83c25d9b30a1e5063fb5056bbb5
image=lims-roles-molecule-services:el10
docker build -t "$image" "$work"
export MOLECULE_SERVER="lims-roles-services-$$"
container=$(docker run -d --privileged --cgroupns=private --tmpfs /run --hostname localhost --name "$MOLECULE_SERVER" "$image")
export MOLECULE_EPHEMERAL_DIRECTORY="$work/scenario"
export ANSIBLE_ROLES_PATH="$PWD/roles"
molecule test -s services
