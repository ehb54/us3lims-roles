"""Run the controller checks from the root of a checkout, without a target host."""
from pathlib import Path
import subprocess
import sys

import yaml

PLAYS = ["site.yml", "convert.yml", "install-lims-server-playbook.yml", "build-mpich-playbook.yml"]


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


def check_installer_roles():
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
                pending.update(references(yaml.safe_load(path.read_text())))


if __name__ == "__main__":
    for play in PLAYS:
        subprocess.run(["ansible-playbook", "--syntax-check", "-i",
                        "example-host,lims_servers,SETHOSTS,", play], check=True)
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], check=True)
    check_installer_roles()
    subprocess.run(["ansible-lint", "--offline"], check=True)
