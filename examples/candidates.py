"""Look up clinics straight from the resource files. No healthcare rule is applied: it only lists data.

  python examples/candidates.py --item C18-007-A --split test --dept 이비인후과
      clinics reachable from the item's departure places, with that day's hours (weekday of the question)
  python examples/candidates.py --place P12 --weekday Sat --time 18:30 --dept 내과
      clinics reachable from any origin on any day (useful for a past visit)
  python examples/candidates.py --hpid A2115096 --place C18
      one institution in full, with its travel time from a place

Filters: --dept (substring of a department name or code), --open-at HH:MM (open at that time),
--type (substring of the institution type, e.g. 의원, 종합병원), --limit N per origin (nearest first).
"""
import argparse
import csv
import io
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAYS = {"Mon": 1, "Tue": 2, "Wed": 3, "Thu": 4, "Fri": 5, "Sat": 6, "Sun": 7, "Holiday": 8}


def load():
    with io.open(os.path.join(ROOT, "resources", "hospitals.csv"), encoding="utf-8-sig") as f:
        hospitals = {r["hpid"]: r for r in csv.DictReader(f)}
    travel = {}
    with io.open(os.path.join(ROOT, "resources", "travel.csv"), encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            travel.setdefault(r["origin_id"], []).append((r["hpid"], float(r["min"])))
    with io.open(os.path.join(ROOT, "resources", "places.csv"), encoding="utf-8-sig") as f:
        places = {r["id"]: r for r in csv.DictReader(f)}
    return hospitals, travel, places


def hours(h, day):
    s, c = h.get(f"dutyTime{day}s", ""), h.get(f"dutyTime{day}c", "")
    return (s, c) if s and c else None


def fmt_hm(x):
    return f"{x[:2]}:{x[2:]}" if x and len(x) == 4 else x


def is_open(h, day, at):
    hc = hours(h, day)
    if not hc:
        return False
    t = at.replace(":", "")
    return hc[0] <= t < hc[1]


def show(origin, rows, hospitals, day, a, title):
    print(f"\n== from {origin} ({title}), {['', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun', 'Holiday'][day]}")
    print("min\thpid\ttype\thours\tname\tdepartments")
    n = 0
    for hpid, m in sorted(rows, key=lambda x: x[1]):
        h = hospitals.get(hpid)
        if not h:
            continue
        if a.dept and a.dept not in h["filteredSubjectNames"] and a.dept not in h["filteredSubjectCodes"]:
            continue
        if a.type and a.type not in h["dutyDivNam"]:
            continue
        if a.open_at and not is_open(h, day, a.open_at):
            continue
        hc = hours(h, day)
        print(f"{m:g}\t{hpid}\t{h['dutyDivNam']}\t{(fmt_hm(hc[0]) + '-' + fmt_hm(hc[1])) if hc else 'closed'}\t"
              f"{h['dutyName']}\t{h['filteredSubjectNames']}")
        n += 1
        if n >= a.limit:
            print(f"... (limit {a.limit}; use --limit to see more)")
            break
    if n == 0:
        print("(no institution matches)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--item")
    ap.add_argument("--split", default="test", choices=["practice", "test"])
    ap.add_argument("--place")
    ap.add_argument("--weekday", choices=list(DAYS))
    ap.add_argument("--time", help="HH:MM, only printed for reference unless --open-at is given")
    ap.add_argument("--hpid")
    ap.add_argument("--dept")
    ap.add_argument("--type")
    ap.add_argument("--open-at")
    ap.add_argument("--limit", type=int, default=40)
    a = ap.parse_args()
    hospitals, travel, places = load()

    if a.hpid:
        h = hospitals.get(a.hpid)
        if not h:
            raise SystemExit(f"unknown hpid {a.hpid}")
        print(json.dumps({k: v for k, v in h.items() if not k.startswith(("dutyMapimg", "postCdn"))},
                         ensure_ascii=False, indent=1))
        for p in ([a.place] if a.place else []):
            m = dict(travel.get(p, [])).get(a.hpid)
            print(f"travel from {p}: {m if m is not None else 'not in the travel table'} min")
        return

    if a.item:
        with io.open(os.path.join(ROOT, a.split, "instances.jsonl"), encoding="utf-8") as f:
            it = next((json.loads(l) for l in f if f'"id": "{a.item}"' in l), None)
        if it is None:
            raise SystemExit(f"unknown item {a.item} in the {a.split} set")
        q = it["query"]
        day = DAYS[q["weekday"]]
        print(f"question: {q['datetime']} ({q['weekday']}) at {q['current_place']}: {q['symptom_text']}")
        origins = [(q["current_place"], "where the student is now")]
        for s in it["profile"].get("weekly_schedule", []):
            if q["weekday"] in s["days"].split(","):
                origins.append((s["place"], f"schedule {s['kind']} {s['start']}-{s['end']}"))
        seen = set()
        for o, title in origins:
            if o not in seen:
                seen.add(o)
                show(o, travel.get(o, []), hospitals, day, a, f"{places.get(o, {}).get('name_en', o)}; {title}")
        return

    if not (a.place and a.weekday):
        raise SystemExit("give --item, or --place with --weekday, or --hpid")
    show(a.place, travel.get(a.place, []), hospitals, DAYS[a.weekday], a, places.get(a.place, {}).get("name_en", a.place))


if __name__ == "__main__":
    main()
