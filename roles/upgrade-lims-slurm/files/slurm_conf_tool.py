#!/usr/bin/env python3
"""Read and edit slurm.conf and cgroup.conf for the upgrade-lims-slurm role.

  slurm_conf_tool.py facts CONF MAY_DIFFER_REGEX
      Print facts about the slurm.conf CONF as JSON.  "digest" is the SHA-1 of
      its lines without those matching MAY_DIFFER_REGEX, to compare the files
      of a cluster's nodes.

  slurm_conf_tool.py edit IN OUT EDITS_JSON_FILE
      Write IN, with the edits in EDITS_JSON_FILE, to OUT (which may be IN),
      and print a unified diff.  The edits (all optional):
        "comment":  ["Key", ...]      comment out every active Key= line
        "set":      {"Key": value}    replace the first active Key= line (and
                                      comment out later ones), else the first
                                      "#Key=" line, else insert the line after
                                      the active line named in "after"[Key],
                                      else append it
        "after":    {"Key": "OtherKey"}
        "min_bf_window": minutes     raise the backfill window if needed
        "node_realmemory": {"node": MB}   set RealMemory= on the node's line

  slurm_conf_tool.py live < SCONTROL_SHOW_CONFIG
      Print the running controller's scheduler settings as JSON.

Keys are matched without regard to case, as Slurm does.  Runs on Python 3.6.
"""
import difflib
import hashlib
import json
import re
import sys

# Minutes (30 days); Slurm ignores a larger bf_window and uses its default
MAX_BF_WINDOW = 43200


def read_lines(path):
    with open(path) as fh:
        text = fh.read()
    return text.splitlines(), text.endswith("\n") or text == ""


def write_lines(path, lines, final_newline):
    with open(path, "w") as fh:
        fh.write("\n".join(lines) + ("\n" if final_newline and lines else ""))


def key_pattern(key, active=True):
    prefix = r"^\s*" if active else r"^\s*#\s*"
    return re.compile(prefix + re.escape(key) + r"\s*=\s*(.*?)\s*$", re.I)


def active(lines, key):
    pat = key_pattern(key)
    return [(i, pat.match(l).group(1)) for i, l in enumerate(lines) if pat.match(l)]


def parse_window(value):
    """Return bf_window in a SchedulerParameters value and where its digits are.

    (0, None) if it is not set.  ValueError if it is given twice, or in a form
    Slurm would misread or replace with its one-day default.
    """
    # bf_window_linear is another parameter, hence (?!\w)
    found = [m for m in re.finditer(r"[^,]+", value) if re.search(r"bf_window(?!\w)", m.group(), re.I)]
    if not found:
        return 0, None
    if len(found) > 1:
        raise ValueError("bf_window is set more than once in SchedulerParameters")
    match = re.match(r"\s*bf_window=([0-9]+)\s*$", found[0].group(), re.I)
    if not match:
        raise ValueError("malformed bf_window in SchedulerParameters: %s" % found[0].group().strip())
    minutes = int(match.group(1))
    if minutes > MAX_BF_WINDOW:
        raise ValueError("bf_window=%d is over Slurm's maximum of %d" % (minutes, MAX_BF_WINDOW))
    start = found[0].start()
    return minutes, (start + match.start(1), start + match.end(1))


def backfill_window(lines, minimum=0):
    """Report the configured window and optionally raise it in place."""
    # Appending a second SchedulerParameters can silently override the
    # entire included value. Refuse before staging, including a no-op run.
    if any(re.match(r"^\s*Include(?:\s|=|$)", line, re.I) for line in lines):
        raise ValueError("Include in slurm.conf: consolidate the scheduler settings before upgrading")
    uses = [i for i, l in enumerate(lines)
            for _ in re.findall(r"(?:^|\s)SchedulerParameters\s*=", l.partition("#")[0], re.I)]
    if len(uses) > 1:
        raise ValueError("SchedulerParameters is set more than once; combine the settings")
    if not uses:
        if minimum:
            lines.append("SchedulerParameters=bf_window=%d" % minimum)
        return 0

    body, marker, comment = lines[uses[0]].partition("#")
    line = re.match(r'\s*SchedulerParameters\s*=\s*("[^"]*"|[^"\s\\]*)\s*$', body, re.I)
    if not line:
        raise ValueError("SchedulerParameters must be alone on one line, without spaces unless quoted")
    start, end = line.span(1)
    if body[start:end].startswith('"'):
        start, end = start + 1, end - 1
    value = body[start:end]
    current, digits = parse_window(value)
    if minimum > current:
        if digits:
            value = value[:digits[0]] + str(minimum) + value[digits[1]:]
        else:
            value = value.rstrip()
            value += ("," if value and not value.endswith(",") else "") + "bf_window=%d" % minimum
        lines[uses[0]] = body[:start] + value + body[end:] + marker + comment
    return current


def legacy_batch_partition(lines):
    """Only change the original single-partition appliance template."""
    partitions = [(i, line.partition("#")[0].strip()) for i, line in enumerate(lines)
                  if re.match(r"^\s*PartitionName\s*=", line, re.I)]
    if len(partitions) == 1 and partitions[0][1].split() == [
            "PartitionName=batch", "Nodes=ALL", "Default=YES", "MaxTime=INFINITE", "State=UP"]:
        return partitions[0][0]
    return None


def scheduler_types(lines):
    """Every SchedulerType set, or Slurm's default."""
    pat = re.compile(r'(?:^|\s)SchedulerType\s*=\s*("[^"]*"|\S*)', re.I)
    return [v.strip('"') for l in lines for v in pat.findall(l.partition("#")[0])] or ["sched/backfill"]


def live(text):
    """Print the scheduler settings in the output of "scontrol show config"."""
    def values(key):
        return re.findall(r"^%s[ \t]*=[ \t]*(.*?)[ \t]*$" % key, text, re.M)

    out = {"scheduler_types": values("SchedulerType"), "bf_window": 0, "bf_error": ""}
    params = values("SchedulerParameters")
    try:
        if len(params) != 1:
            raise ValueError("%d SchedulerParameters lines in scontrol show config" % len(params))
        out["bf_window"] = parse_window(params[0])[0]
    except ValueError as e:
        out["bf_error"] = str(e)
    print(json.dumps(out, sort_keys=True))


def facts(path, may_differ):
    lines, _ = read_lines(path)
    nodes = {}
    for line in lines:
        m = re.match(r"^\s*NodeName\s*=\s*(\S+)", line, re.I)
        if m and m.group(1).upper() != "DEFAULT":
            rm = re.search(r"\bRealMemory\s*=\s*(\d+)", line, re.I)
            nodes[m.group(1)] = {"realmemory": int(rm.group(1)) if rm else 0, "line": line}

    def first(key, default=""):
        found = active(lines, key)
        return found[0][1] if found else default

    differ = re.compile(may_differ)
    kept = [l for l in lines if not differ.search(l)]
    # Reported, not raised: a rollback reads the restored file with Slurm stopped
    try:
        window, window_error = backfill_window(lines), ""
    except ValueError as e:
        window, window_error = 0, str(e)
    out = {
        "nodes": nodes,
        "bf_window": window,
        "needs_batch_default": legacy_batch_partition(lines) is not None,
        "bf_error": window_error,
        "scheduler_types": scheduler_types(lines),
        "node_ranges": [n for n in nodes if "[" in n or "," in n],
        "taskplugin": first("TaskPlugin"),
        "proctracktype": first("ProctrackType"),
        "selecttypeparameters": first("SelectTypeParameters"),
        "defmempercpu": first("DefMemPerCPU"),
        "accountingstoragetype": first("AccountingStorageType"),
        "statesavelocation": first("StateSaveLocation", "/var/spool/slurmctld"),
        "slurmdspooldir": first("SlurmdSpoolDir", "/var/spool/slurmd"),
        "firstjobid": first("FirstJobId"),
        "digest": hashlib.sha1("\n".join(kept).encode()).hexdigest(),
    }
    print(json.dumps(out, sort_keys=True))


def edit(src, dst, edits_path):
    with open(edits_path) as fh:
        edits = json.load(fh)
    lines, final_newline = read_lines(src)
    before = list(lines)

    for key in edits.get("comment", []):
        pat = key_pattern(key)
        lines = ["#" + l + "  # not used by this Slurm release" if pat.match(l) else l for l in lines]

    if "min_bf_window" in edits:
        backfill_window(lines, int(edits["min_bf_window"]))
        batch = legacy_batch_partition(lines)
        if batch is not None:
            lines[batch] = lines[batch].replace("MaxTime=INFINITE", "DefaultTime=2880 MaxTime=INFINITE", 1)

    after = edits.get("after", {})
    for key, value in edits.get("set", {}).items():
        new = "%s=%s" % (key, value)
        found = active(lines, key)
        if found:
            lines[found[0][0]] = new
            for i, _ in found[1:]:
                lines[i] = "#" + lines[i] + "  # set above"
            continue
        inactive = key_pattern(key, active=False)
        idx = next((i for i, l in enumerate(lines) if inactive.match(l)), None)
        if idx is not None:
            lines[idx] = new
            continue
        anchor = active(lines, after[key]) if key in after else []
        if anchor:
            lines.insert(anchor[-1][0] + 1, new)
        else:
            lines.append(new)

    for node, mb in edits.get("node_realmemory", {}).items():
        pat = re.compile(r"^(\s*NodeName\s*=\s*" + re.escape(node) + r")(\s.*)?$", re.I)
        for i, line in enumerate(lines):
            m = pat.match(line)
            if not m:
                continue
            rest = m.group(2) or ""
            if re.search(r"\bRealMemory\s*=", rest, re.I):
                rest = re.sub(r"\bRealMemory\s*=\s*\d+", "RealMemory=%d" % int(mb), rest, flags=re.I)
            else:
                rest = " RealMemory=%d" % int(mb) + rest
            lines[i] = m.group(1) + rest

    write_lines(dst, lines, final_newline)
    for d in difflib.unified_diff(before, lines, src, dst, lineterm=""):
        print(d)


def main(argv):
    if len(argv) == 4 and argv[1] == "facts":
        facts(argv[2], argv[3])
    elif len(argv) == 5 and argv[1] == "edit":
        edit(argv[2], argv[3], argv[4])
    elif len(argv) == 2 and argv[1] == "live":
        live(sys.stdin.read())
    else:
        sys.stderr.write(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
