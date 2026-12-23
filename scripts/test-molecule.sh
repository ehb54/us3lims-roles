#!/usr/bin/env bash
# One isolated server per invocation. Docker owns all state, including the socket.
set -euo pipefail
cd "$(dirname "$0")/.."
el=${1:-8}
case "$el" in
  8) export MOLECULE_PYTHON=/usr/libexec/platform-python ;;
  10) export MOLECULE_PYTHON=/usr/bin/python3 ;;
  *) echo 'Usage: scripts/test-molecule.sh [8|10]' >&2; exit 2 ;;
esac
work=$(mktemp -d)
container=""
cleanup() {
  if [[ -n "$container" ]]; then docker rm -f "$container" >/dev/null; fi
  rm -rf -- "${work:?}"
}
trap cleanup EXIT
# Use the real command with a fixture bootstrap. Pin both the revision and contents.
ref=cb054c85f46df77ea06f8d84c99c2f13f0d9ce3d
curl -fsSL --retry 3 "https://raw.githubusercontent.com/ehb54/us3lims_gridctl/$ref/set_cluster_authorizations.php" \
  -o "$work/set_cluster_authorizations.php"
echo "c305118909d2ea108f11bbe558a15025aed0b028c81bcfd45fef00b8669731d7  $work/set_cluster_authorizations.php" | shasum -a 256 -c -
image="lims-roles-molecule:el$el"
cp molecule/default/start-database.sh "$work/"
docker build --build-arg EL="$el" -t "$image" -f molecule/default/Dockerfile "$work"
export MOLECULE_SERVER="lims-roles-el$el-$$"
container=$(docker run -d --network none --name "$MOLECULE_SERVER" "$image")
# A previous managed:false run may still be marked "prepared" even though
# its container has been removed. Never share that state with a new target.
export MOLECULE_EPHEMERAL_DIRECTORY="$work/scenario"
export ANSIBLE_ROLES_PATH="$PWD/roles"
molecule test
