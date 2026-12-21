"""Run the controller checks from the root of a checkout, without a target host."""
from pathlib import Path
import subprocess
import sys

import yaml

PLAYS = ["site.yml", "install-lims-server-playbook.yml", "build-mpich-playbook.yml"]


def references(node):
    """Follow literal role calls, including imports inside blocks and task files."""
    if isinstance(node, list):
        for item in node:
            yield from references(item)
    elif isinstance(node, dict):
        for key, value in node.items():
            if key == "roles":
                for role in value or []:
                    yield role if isinstance(role, str) else role["role"]
            elif str(key).split(".")[-1] in ("include_role", "import_role"):
                yield value["name"]
            else:
                yield from references(value)


def production_files():
    files = list(PLAYS)
    pending = {name for play in PLAYS for name in references(yaml.safe_load(Path(play).read_text()))}
    seen = set()
    while pending:
        name = pending.pop()
        if name in seen or name.startswith("geerlingguy."):
            continue
        seen.add(name)
        role = Path("roles", name)
        if not role.is_dir():
            raise ValueError(f"Unresolved installer role {name}")
        for folder in ("tasks", "handlers"):
            for path in (role / folder).rglob("*.y*ml"):
                files.append(str(path))
                pending.update(references(yaml.safe_load(path.read_text())))
    print(f"Checking {len(seen)} local roles and {len(files)} files", flush=True)
    return sorted(files)


if __name__ == "__main__":
    for play in PLAYS:
        subprocess.run(["ansible-playbook", "--syntax-check", "-i",
                        "example-host,lims_servers,SETHOSTS,", play], check=True)
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], check=True)
    rules = (
        "command-instead-of-module,command-instead-of-shell,fqcn,ignore-errors,"
        "no-changed-when,no-handler,no-jinja-when,no-log-password,no-relative-paths,"
        "package-latest,partial-become,risky-file-permissions,risky-octal,"
        "risky-shell-pipe,shell,syntax-check,latest,inline-env-var,no-free-form,"
        "literal-compare,deprecated-module,deprecated-local-action"
    )
    scenario = Path("molecule/default")
    checks = sorted(path for path in scenario.rglob("*.yml") if path.name != "molecule.yml")
    subprocess.run(["ansible-lint", "--offline", "-t", rules, *production_files(), *checks], check=True)
