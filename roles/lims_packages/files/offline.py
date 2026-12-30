"""Verify an isolated OL10 repository before allowing a local-only DNF transaction."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile


def unpack(source, digest, root):
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Repository digest differs")
        stream.seek(0)
        (root / "repodata").mkdir()
        with tarfile.open(fileobj=stream, mode="r:") as archive:
            for member in archive:
                if not member.isfile() or not re.fullmatch(
                    r"(?:[a-zA-Z0-9_][a-zA-Z0-9_.+~^-]*\.(?:noarch|x86_64)\.rpm|repodata/[a-zA-Z0-9][a-zA-Z0-9_.-]*)",
                    member.name,
                ):
                    raise ValueError("Invalid repository entry")
                with archive.extractfile(member) as data, (root / member.name).open("xb") as target:
                    shutil.copyfileobj(data, target)
    if not (root / "repodata/repomd.xml").is_file() or not any(root.glob("*.rpm")):
        raise ValueError("Missing RPMs or repository metadata")


def verify(root):
    paths = sorted(map(str, root.glob("*.rpm")))
    failures = []
    for offset in range(0, len(paths), 64):
        batch = paths[offset:offset + 64]
        result = subprocess.run(["rpmkeys", "--checksig", *batch], capture_output=True, text=True)
        lines = set(result.stdout.splitlines())
        rejected = [Path(p).name for p in batch if p + ": digests signatures OK" not in lines]
        if result.returncode and not rejected:
            raise ValueError("RPM signature check failed")
        failures.extend(rejected)
    if failures:
        raise ValueError(f"{len(failures)} unsigned or untrusted packages: {', '.join(failures[:12])}")


def install(root, packages):
    args = ["dnf", "-y", "--disablerepo=*", "--repofrompath=usiab," + root.as_uri(),
            "--setopt=usiab.gpgcheck=1", "--setopt=install_weak_deps=False",
            "--setopt=cachedir=" + str(root / "cache"), "--disableexcludes=main", "install"]
    result = subprocess.run([*args, *packages], text=True, stdout=subprocess.PIPE, check=True)
    return "Nothing to do." not in result.stdout


if __name__ == "__main__":
    os.environ["LC_ALL"] = "C"
    source = Path(sys.argv[1])
    with tempfile.TemporaryDirectory(dir=source.parent) as folder:
        repo = Path(folder)
        unpack(source, sys.argv[2], repo)
        verify(repo)
        changed = len(sys.argv) > 3 and install(repo, sys.argv[3:])
        print("installed" if changed else "verified")
