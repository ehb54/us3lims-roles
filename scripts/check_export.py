"""Check a trusted single-instance dbutils export without extracting it."""

import hashlib
import json
from pathlib import Path
import sys
import tarfile
import xml.etree.ElementTree as ET


def validate(path, digest, host, database):
    with Path(path).open("rb") as stream:
        checksum = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
        if checksum.hexdigest() != digest:
            raise ValueError("Export digest mismatch")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:") as archive:
            members = {}
            for member in archive:
                if (not member.isfile() or "/" in member.name or member.name in members
                        or member.name in (".", "..", f"metadata-{host}-renamed.xml")):
                    raise ValueError("Unexpected archive entry")
                members[member.name] = member

            def record(name):
                if not 0 < members[name].size <= 16 * 1024 * 1024:
                    raise ValueError("Invalid metadata size")
                return archive.extractfile(members[name]).read()

            xml = record(f"metadata-{host}.xml")
            if b"<!DOCTYPE" in xml:
                raise ValueError("Unexpected document type")
            root = ET.fromstring(xml)
            rows = root.findall(".//row")
            if len(rows) != 1 or rows != root.findall("row"):
                raise ValueError("Expected exactly one metadata row")
            fields = rows[0].findall("field")
            names = [field for field in fields if field.get("name") == "dbname"]
            if len(fields) < 3 or names != [fields[2]] or names[0].text != database:
                raise ValueError("Unexpected instance identity")
            prefix = f"export-{host}-{database}"
            if any(members[prefix + suffix].size == 0 for suffix in (".sql.xz", "-autoincrements.sql")):
                raise ValueError("Empty export")
            charset = json.loads(record(prefix + "-charset.json"))
            if not isinstance(charset["repair"], (list, dict)) or not isinstance(charset["tables"], dict) or not charset["tables"]:
                raise ValueError("Missing repair list or table fingerprints")
            for table in charset["tables"].values():
                if not isinstance(table["rows"], int) or not table["digest"]:
                    raise ValueError("Incomplete table fingerprint")


if __name__ == "__main__":
    try:
        validate(*sys.argv[1:])
    except (ValueError, KeyError, TypeError, OSError, tarfile.TarError, ET.ParseError):
        sys.exit("Check the export digest, instance metadata, SQL files and 4.3.0 charset records.")
