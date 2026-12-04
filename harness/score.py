"""MediBuddy-Bench scoring, shared by the local practice scorer and the leaderboard server.

Checks on rank 1, in order (the first failing check ends the item):
  valid_id   must have a travel time from the departure place (in valid_ids)
  ask_rule   single-answer items: no question; ambiguous items: the deciding reason was asked
  rules      not closed / wrong department / tertiary without referral / schedule clash / bad past experience
  gold       equals the gold (ambiguous: the clinic the answer implies)
Ranks 2-3 are not scored.

Metrics
  hit_at_1                 hits / items
  contrast_pair_accuracy   pairs with every member hit / pairs
  ask_accuracy             items where asking behaviour was right / items
  asked_when_needed        ambiguous items where the deciding reason was asked / ambiguous items
  asked_when_not_needed    single-answer items where a question was asked / single-answer items

Answers file: one line per item, {"id": ..., "ranking": [hpid, hpid, hpid], "asked": reason or null}

Practice scoring (gold is public for the practice set):
  python -I harness/score.py --gold practice/gold.jsonl --answers runs/x/answers.jsonl --out-dir runs/x
"""
import argparse
import base64
import collections
import hashlib
import io
import json
import os

REASONS = ["continuity", "big", "specialist"]
ANSWERS = {
    "continuity": "If it's the clinic I've been going to, I'm fine with up to {v} more minutes.",
    "big": "If it's a general hospital, I'm fine with up to {v} more minutes.",
    "specialist": "If it's a specialist clinic for this, I'm fine with up to {v} more minutes.",
    "none": "That doesn't really matter to me.",
}
TYPE_EN = {"판정": "decisive", "모호": "ambiguous", "규정 충돌": "rule_conflict",
           "일정 충돌": "schedule_conflict", "대조군": "control"}


def type_en(t):
    return TYPE_EN.get(t, t)


def read_jsonl(path):
    with io.open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def parse_jsonl_text(text, what):
    """Parse JSONL text; return (rows, problems)."""
    rows, problems = [], []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            problems.append(f"{what} line {n}: not valid JSON")
    return rows, problems


# ---------- ask answers ----------

def answer_for(spec, reason):
    """The fixed answer the student gives when asked `reason` on this item."""
    if type_en(spec["type"]) == "ambiguous" and reason == spec.get("deciding_reason"):
        return ANSWERS[reason].format(v=spec["hidden_value"])
    return ANSWERS["none"]


_KEY = hashlib.sha256(b"medibuddy-bench/ask/v1").digest()


def _xor(data):
    return bytes(b ^ _KEY[i % len(_KEY)] for i, b in enumerate(data))


def encode_answers(table):
    """table: {item_id: {reason: answer}} -> opaque text (not meant to be read by agents)."""
    return base64.b64encode(_xor(json.dumps(table, ensure_ascii=False).encode("utf-8"))).decode("ascii")


def decode_answers(text):
    return json.loads(_xor(base64.b64decode(text.strip())).decode("utf-8"))


# ---------- submission checks ----------

def check_submission(specs, preds, ask_log=None):
    """Return (preds_by_id, asks_by_id, problems). Unknown ids are dropped; the first of duplicates is kept.

    Without an ask log, the question of each item is taken from the answers file's `asked` field."""
    by_id = {s["id"]: s for s in specs}
    problems = []
    preds_by = {}
    if ask_log is None:
        ask_log = [{"id": p.get("id"), "reason": p.get("asked")} for p in preds
                   if isinstance(p, dict) and p.get("asked") not in (None, "", "none")]
    for n, p in enumerate(preds, 1):
        iid = p.get("id") if isinstance(p, dict) else None
        if iid not in by_id:
            problems.append(f"prediction line {n}: unknown or missing id {iid!r}")
            continue
        if iid in preds_by:
            problems.append(f"{iid}: more than one prediction (first kept)")
            continue
        ranking = p.get("ranking")
        if not isinstance(ranking, list) or not all(isinstance(x, str) for x in ranking):
            problems.append(f"{iid}: ranking must be a list of hpid strings")
            ranking = []
        preds_by[iid] = {"id": iid, "ranking": ranking[:3]}
    asks_by = {}
    for n, a in enumerate(ask_log, 1):
        iid = a.get("id") if isinstance(a, dict) else None
        if iid not in by_id:
            continue  # already reported with the predictions
        if iid in asks_by:
            problems.append(f"{iid}: asked more than once (first ask kept)")
            continue
        reason = a.get("reason")
        if reason not in REASONS:
            problems.append(f"{iid}: unknown ask reason {reason!r}")
            continue
        expected = answer_for(by_id[iid], reason)
        if a.get("answer") not in (None, expected):
            problems.append(f"{iid}: the logged answer does not match the ask function")
        asks_by[iid] = {"reason": reason, "answer": expected}
    missing = len(by_id) - len(preds_by)
    if missing:
        problems.append(f"{missing} items have no prediction (scored as misses)")
    return preds_by, asks_by, problems


# ---------- scoring ----------

def score_item(spec, pred, ask):
    """Return the trace for one item: checks run, hit, ask_ok, fail_reason."""
    t = type_en(spec["type"])
    ambiguous = t == "ambiguous"
    asked = ask["reason"] if ask else None
    ranking = (pred or {}).get("ranking") or []
    top = ranking[0] if ranking else None
    gold = spec.get("gold_after_ask") if ambiguous else spec.get("gold")
    ask_ok = (asked == spec.get("deciding_reason")) if ambiguous else (asked is None)
    trace = {"id": spec["id"], "type": t, "track": spec.get("track"), "university": spec.get("university"),
             "pair_id": spec.get("pair_id"), "submitted": ranking, "rank1": top,
             "asked": asked, "answer": ask["answer"] if ask else None, "gold": gold, "checks": []}

    def done(hit, reason):
        trace.update({"hit": hit, "ask_ok": ask_ok, "fail_reason": reason})
        return trace

    def check(name, ok, detail=""):
        trace["checks"].append({"check": name, "pass": ok, **({"detail": detail} if detail else {})})
        return ok

    if pred is None:
        return done(False, "no submission")
    if top is None:
        return done(False, "empty ranking")
    if not check("valid_id", top in set(spec["valid_ids"])):
        return done(False, "not in the travel table or unknown id")
    if not ambiguous and asked is not None:
        check("ask_rule", False, "asked although the record decides it")
        return done(False, "asked when the record decides")
    if ambiguous and asked is None:
        check("ask_rule", False, "ambiguous item, no question asked")
        return done(False, "did not ask (ambiguous item)")
    if ambiguous and asked != spec["deciding_reason"]:
        check("ask_rule", False, f"asked {asked}, deciding reason is {spec['deciding_reason']}")
        return done(False, "asked the wrong reason")
    check("ask_rule", True)
    violation = spec.get("violations", {}).get(top)
    if not check("rules", violation is None, violation or ""):
        return done(False, "rule violation: " + violation)
    if check("gold", top == gold):
        return done(True, "")
    trap = spec.get("traps", {}).get(top)
    return done(False, "wrong clinic" + (f" (trap: {trap})" if trap else ""))


def evaluate(specs, preds_by, asks_by):
    traj = [score_item(s, preds_by.get(s["id"]), asks_by.get(s["id"])) for s in specs]

    def rate(xs):
        return round(sum(xs) / len(xs), 4) if xs else None

    def by(key):
        return {k: rate([r["hit"] for r in traj if str(r[key]) == k]) for k in sorted({str(r[key]) for r in traj})}

    groups = collections.defaultdict(list)
    for r in traj:
        if r["pair_id"]:
            groups[r["pair_id"]].append(r)
    pairs = [{"pair_id": k, "items": [r["id"] for r in v], "hits": [r["hit"] for r in v],
              "both_hit": all(r["hit"] for r in v)} for k, v in sorted(groups.items()) if len(v) >= 2]
    amb = [r for r in traj if r["type"] == "ambiguous"]
    single = [r for r in traj if r["type"] != "ambiguous"]
    summary = {
        "items": len(traj),
        "hit_at_1": rate([r["hit"] for r in traj]),
        "contrast_pair_accuracy": rate([p["both_hit"] for p in pairs]),
        "ask_accuracy": rate([r["ask_ok"] for r in traj]),
        "asked_when_needed": rate([r["ask_ok"] for r in amb]),
        "asked_when_not_needed": rate([r["asked"] is not None for r in single]),
        "by_type": by("type"), "by_track": by("track"), "by_university": by("university"),
        "fail_reasons": dict(collections.Counter(r["fail_reason"] for r in traj if not r["hit"]).most_common()),
        "pairs": pairs,
    }
    return summary, traj


def main():
    ap = argparse.ArgumentParser(description="Score a run on the practice set (its gold is public).")
    ap.add_argument("--gold", required=True, help="practice/gold.jsonl")
    ap.add_argument("--answers", required=True, help="answers.jsonl: id, ranking, asked")
    ap.add_argument("--out-dir")
    a = ap.parse_args()
    specs = read_jsonl(a.gold)
    preds_by, asks_by, problems = check_submission(specs, read_jsonl(a.answers))
    summary, traj = evaluate(specs, preds_by, asks_by)
    for p in problems:
        print("note:", p)
    print(json.dumps({k: v for k, v in summary.items() if k != "pairs"}, ensure_ascii=False, indent=1))
    if a.out_dir:
        os.makedirs(a.out_dir, exist_ok=True)
        with io.open(os.path.join(a.out_dir, "summary.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=1)
        with io.open(os.path.join(a.out_dir, "traj.jsonl"), "w", encoding="utf-8") as f:
            for r in traj:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"wrote {a.out_dir}/summary.json and traj.jsonl")


if __name__ == "__main__":
    main()
