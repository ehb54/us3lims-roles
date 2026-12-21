"""Install an immutable, checksum-pinned runtime tree on an OL10 guest."""

import hashlib
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def install(archive, expected, root, inspect_only=False, component=None):
    with archive.open("rb") as source:
        if digest(source) != expected:
            raise ValueError("Runtime digest mismatch")
        source.seek(0)
        target = root / expected
        if target.is_symlink():
            raise ValueError("Unexpected symlink at installation path")
        existing = target.exists()
        paths = set()
        files = set()
        required = {"desktop": {"bin/us"}, "analysis": {"bin/us_mpi_analysis"}}.get(component, set())
        with tarfile.open(fileobj=source) as package:
            for entry in package:
                path = Path(entry.name)
                if path.is_absolute() or ".." in path.parts or path in paths:
                    raise ValueError("Unexpected runtime path")
                paths.add(path)
                if component == "desktop" and str(path) == "bin/us3_somo":
                    required.add(str(path))
                if entry.isdir():
                    continue
                if not entry.isfile() or not path.parts:
                    raise ValueError("Only regular files and directories are supported")
                with package.extractfile(entry) as stream:
                    header = stream.read(20)
                if header.startswith(b"\x7fELF") and (header[4:6] != b"\x02\x01" or header[18:20] != b">\x00"):
                    raise ValueError("Expected an x86_64 ELF file")
                if entry.mode & 0o111 and header.startswith(b"\x7fELF"):
                    required.discard(str(path))
                files.add(path)
            if required:
                raise ValueError("Missing required x86_64 executables: " + ", ".join(sorted(required)))
            if not files:
                raise ValueError("Empty runtime archive")
            if inspect_only and not existing:
                return False
            root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=root) as folder:
                tree = target if existing else Path(folder) / "tree"
                if existing:
                    actual = set()
                    for path in tree.rglob("*"):
                        if path.is_symlink():
                            raise ValueError("Unexpected link in installed runtime")
                        if not path.is_dir():
                            actual.add(path.relative_to(tree))
                    if actual != files:
                        raise ValueError("Installed file list differs")
                else:
                    tree.mkdir(mode=0o755)
                for entry in package.getmembers():
                    if entry.isdir():
                        continue
                    dest = tree / entry.name
                    mode = 0o755 if entry.mode & 0o111 else 0o644
                    if not existing:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with package.extractfile(entry) as data, dest.open("xb") as output:
                            shutil.copyfileobj(data, output)
                        dest.chmod(mode)
                    if not dest.is_file() or dest.stat().st_mode & 0o7777 != mode:
                        raise ValueError("Installed file mode or type differs")
                    with package.extractfile(entry) as data, dest.open("rb") as output:
                        if digest(data) != digest(output):
                            raise ValueError("Installed file digest differs")
                if not existing:
                    tree.rename(target)
        return not existing


if __name__ == "__main__":
    changed = install(Path(sys.argv[1]), sys.argv[2], Path("/opt/usiab/releases"),
                      "--inspect" in sys.argv, sys.argv[3])
    print("installed" if changed else "verified")
