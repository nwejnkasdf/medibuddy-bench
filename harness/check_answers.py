"""Check an answers file before submitting it. Needs no gold; run it on the practice or test set.

  python harness/check_answers.py --split test --answers runs/my_run/answers.jsonl [--ask-logs runs/my_run/ask]

Errors (the line cannot be scored as you meant): not JSON, unknown or repeated id, ranking not a list of
1-3 hpid strings, an hpid not in the hospital database, `asked` not null and not in the item's ask_menu,
`asked` different from the ask log. Warnings: items with no line (scored as misses), rank 1 with no travel
time from the student's departure place (scored as a miss).
"""
import argparse
import csv
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_ask_logs(path):
    """A log file or a folder of log files -> {item id: [reasons asked]}."""
    files = [path] if os.path.isfile(path) else [os.path.join(path, f) for f in sorted(os.listdir(path)) if f.endswith(".jsonl")]
    asked = {}
    for fp in files:
        with io.open(fp, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    a = json.loads(line)
                    asked.setdefault(a.get("id"), []).append(a.get("reason"))
    return asked


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", required=True, choices=["practice", "test"])
    ap.add_argument("--answers", required=True)
    ap.add_argument("--ask-logs", help="the run's ask log file, or a folder of per-item ask logs")
    a = ap.parse_args()

    with io.open(os.path.join(ROOT, a.split, "instances.jsonl"), encoding="utf-8") as f:
        items = {it["id"]: it for it in (json.loads(l) for l in f if l.strip())}
    with io.open(os.path.join(ROOT, "resources", "hospitals.csv"), encoding="utf-8-sig") as f:
        hospitals = {r["hpid"] for r in csv.DictReader(f)}
    travel = {}
    with io.open(os.path.join(ROOT, "resources", "travel.csv"), encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            travel.setdefault(r["origin_id"], set()).add(r["hpid"])
    asked_log = read_ask_logs(a.ask_logs) if a.ask_logs else None

    errors, warnings, seen = [], [], set()
    with io.open(a.answers, encoding="utf-8-sig") as f:
        lines = f.read().splitlines()
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            o = json.loads(line)
        except ValueError:
            errors.append(f"line {n}: not valid JSON")
            continue
        if not isinstance(o, dict):
            errors.append(f"line {n}: must be a JSON object")
            continue
        iid = o.get("id")
        if iid not in items:
            errors.append(f"line {n}: unknown id {iid!r} for the {a.split} set")
            continue
        if iid in seen:
            errors.append(f"line {n}: {iid} appears more than once (only the first line counts)")
            continue
        seen.add(iid)
        it = items[iid]
        ranking = o.get("ranking")
        if not isinstance(ranking, list) or not 1 <= len(ranking) <= 3 or not all(isinstance(x, str) for x in ranking):
            errors.append(f"{iid}: ranking must be a list of 1 to 3 hpid strings")
        else:
            if len(set(ranking)) != len(ranking):
                errors.append(f"{iid}: ranking repeats an hpid")
            unknown = [x for x in ranking if x not in hospitals]
            if unknown:
                errors.append(f"{iid}: not in resources/hospitals.csv: {', '.join(unknown)}")
            elif ranking:
                here = travel.get(it["query"]["current_place"], set())
                schedule = set().union(*(travel.get(s["place"], set()) for s in it["profile"].get("weekly_schedule", [])))
                if ranking[0] not in here and ranking[0] not in schedule:
                    warnings.append(f"{iid}: rank 1 {ranking[0]} has no travel time from {it['query']['current_place']} (scored as a miss)")
                elif ranking[0] not in here:
                    warnings.append(f"{iid}: rank 1 {ranking[0]} is reachable only from a schedule place; valid only if the visit fits between commitments that day")
        if "asked" not in o:
            errors.append(f"{iid}: missing the 'asked' field (use null if the agent did not ask)")
        else:
            asked = o["asked"]
            if asked is not None and asked not in it["ask_menu"]:
                errors.append(f"{iid}: asked must be null or one of {it['ask_menu']}, got {asked!r}")
            if asked_log is not None:
                logged = asked_log.get(iid, [])
                if len(logged) > 1:
                    errors.append(f"{iid}: the ask log has {len(logged)} questions (one allowed)")
                if (logged[0] if logged else None) != asked:
                    errors.append(f"{iid}: asked={asked!r} but the ask log says {logged[0] if logged else None!r}")
    missing = [i for i in items if i not in seen]
    if missing:
        warnings.append(f"{len(missing)} of {len(items)} items have no line (scored as misses), e.g. {', '.join(missing[:5])}")

    for e in errors[:40]:
        print("ERROR  ", e)
    if len(errors) > 40:
        print(f"ERROR   ... {len(errors) - 40} more")
    for w in warnings[:20]:
        print("warning", w)
    if len(warnings) > 20:
        print(f"warning ... {len(warnings) - 20} more")
    print(f"\n{len(seen)} of {len(items)} items answered, {len(errors)} errors, {len(warnings)} warnings.")
    print("Ready to submit." if not errors else "Fix the errors before submitting.")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
