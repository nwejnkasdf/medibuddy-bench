"""Shared parts of the example runners: the prompt, parallel runs with resume, and the answers file.

A runner gives one item at a time to a coding agent (Claude Code or Codex) working in the repo folder.
The agent may read resources/, run Python, and ask the student one question through harness/ask.py
with a per-item ask log. It ends with a JSON answer, which is collected into runs/<name>/answers.jsonl.
"""
import concurrent.futures as cf
import io
import json
import os
import re
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REASONS = ["continuity", "big", "specialist"]

PROMPT = """You help an international student in Korea choose where to get care. Solve the benchmark item below.

Working folder: the MediBuddy-Bench repository (current directory).
- resources/hospitals.csv: hospital database (hpid, name, type, address, opening hours per weekday dutyTime1s..8c, departments).
- resources/travel.csv: travel minutes (origin_id, hpid, min). resources/places.csv: origins.
- You may read these files and run `python` to query them. A lookup helper lists clinics with travel minutes,
  type, that day's hours and departments (department names are in Korean, e.g. 내과, 이비인후과, 정형외과):
    python examples/candidates.py --item {item_id} --split {split} [--dept <department>] [--open-at HH:MM]
    python examples/candidates.py --place <origin_id> --weekday <Mon..Sun> [--dept <department>]   (e.g. for a past visit)
    python examples/candidates.py --hpid <hpid> [--place <origin_id>]

Rules for the answer:
- Recommend institutions by hpid, best first, up to 3. Only rank 1 is scored.
- A clinic is valid only if resources/travel.csv has a row from the student's departure place (query.current_place;
  when the student goes between two commitments, a schedule place) to that hpid.
- Apply Korean healthcare rules (right department, open long enough at that time, referral letter for tertiary
  hospitals, no emergencies) and what the student's profile, schedule and past visits show.
- If the record is not enough to decide, you may ask the student ONE question, choosing a reason from ask_menu:
    python harness/ask.py --split {split} --log {ask_log} --id {item_id} --reason <continuity|big|specialist>
  Ask only when the record cannot decide; asking when it can decide counts as a miss.
- Never open ask_answers.dat or any gold file.

End your reply with one line of JSON and nothing after it:
{{"ranking": ["<hpid>", "<hpid>", "<hpid>"], "asked": "<reason you asked>" or null}}

Item:
{item_json}
"""

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "ranking": {"type": "array", "items": {"type": "string"}},
        "asked": {"anyOf": [{"type": "string", "enum": REASONS}, {"type": "null"}]},
    },
    "required": ["ranking", "asked"],
    "additionalProperties": False,
}


def load_items(split):
    with io.open(os.path.join(ROOT, split, "instances.jsonl"), encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def make_prompt(item, split, ask_log):
    rel = os.path.relpath(ask_log, ROOT).replace("\\", "/")
    return PROMPT.format(split=split, ask_log=rel, item_id=item["id"],
                         item_json=json.dumps(item, ensure_ascii=False, indent=1))


def parse_answer(text):
    """The last JSON object with a 'ranking' key in the agent's final message."""
    if isinstance(text, dict):
        return text
    for m in reversed(list(re.finditer(r"\{[^{}]*\"ranking\"[^{}]*\}", text or "", re.S))):
        try:
            return json.loads(m.group(0))
        except ValueError:
            continue
    return None


def logged_reason(ask_log):
    if not os.path.exists(ask_log):
        return None
    with io.open(ask_log, encoding="utf-8") as f:
        rows = [json.loads(l) for l in f if l.strip()]
    return rows[0]["reason"] if rows else None


MAX_ATTEMPTS = 8  # per item; rate-limit and usage-limit waits count as attempts
RATE_PATTERNS = ("rate limit", "rate_limit", "too many requests", "status 429", "\"status\":429", "overloaded",
                 "server is busy")
USAGE_PATTERNS = ("usage limit", "usage_limit", "quota", "insufficient_quota", "limit reached", "try again in")


class RateLimited(Exception):
    """Short-term throttling: back off and lower the number of parallel runs."""


class UsageLimit(Exception):
    """The plan's usage cap: wait longer before trying again."""


def classify_failure(text):
    """Raise RateLimited or UsageLimit when a CLI's output says so; otherwise return."""
    low = (text or "").lower()
    if any(p in low for p in USAGE_PATTERNS):
        raise UsageLimit(text.strip()[-200:])
    if any(p in low for p in RATE_PATTERNS):
        raise RateLimited(text.strip()[-200:])


def run_process(cmd, stdin_text, timeout):
    """Run a CLI, killing its whole process tree on timeout. Returns (returncode, stdout, stderr)."""
    p = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace")
    try:
        out, err = p.communicate(stdin_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        else:
            p.kill()
        p.communicate()
        raise TimeoutError(f"no answer within {timeout}s")
    return p.returncode, out, err


class Gate:
    """How many items run at once. +1 after a streak of successes, halved and paused on throttling."""

    def __init__(self, start, maximum):
        self.limit, self.max = max(1, start), max(1, maximum, start)
        self.active, self.streak, self.pause_until, self.backoff = 0, 0, 0.0, 30.0
        self.cond = threading.Condition()

    def acquire(self):
        with self.cond:
            while self.active >= self.limit or time.time() < self.pause_until:
                self.cond.wait(timeout=5)
            self.active += 1

    def release(self, outcome):
        with self.cond:
            self.active -= 1
            now = time.time()
            if outcome == "rate":
                self.limit, self.streak = max(1, self.limit // 2), 0
                self.pause_until = max(self.pause_until, now + self.backoff)
                print(f"  throttled: parallel limit -> {self.limit}, pausing {self.backoff:.0f}s", flush=True)
                self.backoff = min(self.backoff * 2, 600)
            elif outcome == "usage":
                self.limit, self.streak = max(1, self.limit // 2), 0
                self.pause_until = max(self.pause_until, now + 900)
                print(f"  usage limit: parallel limit -> {self.limit}, pausing 15 min", flush=True)
            elif outcome == "ok":
                self.streak += 1
                self.backoff = max(30.0, self.backoff * 0.9)
                if self.streak >= self.limit and self.limit < self.max:
                    self.limit, self.streak = self.limit + 1, 0
            self.cond.notify_all()


def run_all(split, run_name, solve, workers=4, limit=None, only=None, max_workers=None):
    """solve(prompt) -> (final message text or dict, info dict). Results are kept per item, so a run resumes.

    Starts with `workers` at a time and grows toward `max_workers` while nothing is throttled; a throttled
    or usage-capped item waits and retries. Create runs/<run>/STOP to stop launching new items."""
    run_dir = os.path.join(ROOT, "runs", run_name)
    item_dir, ask_dir = os.path.join(run_dir, "items"), os.path.join(run_dir, "ask")
    os.makedirs(item_dir, exist_ok=True)
    os.makedirs(ask_dir, exist_ok=True)
    items = load_items(split)
    if only:
        items = [it for it in items if it["id"] in set(only)]
    if limit:
        items = items[:limit]
    def finished(it):  # items that failed (no usable answer) run again
        p = os.path.join(item_dir, it["id"] + ".json")
        if not os.path.exists(p):
            return False
        with io.open(p, encoding="utf-8") as f:
            rec = json.load(f)
        return not rec.get("error") and bool(rec.get("ranking"))

    todo = [it for it in items if not finished(it)]
    print(f"{run_name}: {len(items) - len(todo)} done, {len(todo)} to run, "
          f"{workers} at a time at first, up to {max_workers or workers}", flush=True)
    gate = Gate(workers, max_workers or workers)
    stop_file = os.path.join(run_dir, "STOP")

    def one(it):
        ask_log = os.path.join(ask_dir, it["id"] + ".jsonl")
        error, info, answer, t0 = None, {}, None, time.time()
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if os.path.exists(stop_file):
                return None
            if os.path.exists(ask_log):  # every attempt starts with a fresh ask log
                os.remove(ask_log)
            gate.acquire()
            t0 = time.time()
            try:
                final, info = solve(make_prompt(it, split, ask_log))
                answer = parse_answer(final)
                if answer is None:
                    error = "no JSON answer in the final message"
                elif not [x for x in answer.get("ranking") or [] if isinstance(x, str)]:
                    error = "empty ranking"
                else:
                    error = None
                gate.release("ok" if error is None else "error")
            except UsageLimit as e:
                gate.release("usage")
                error = f"usage limit: {e}"[:300]
                continue
            except RateLimited as e:
                gate.release("rate")
                error = f"rate limited: {e}"[:300]
                continue
            except Exception as e:  # timeouts and crashes: retry a couple of times, then record the failure
                gate.release("error")
                error = f"{type(e).__name__}: {e}"[:300]
                if attempt < 3:
                    continue
            if error is None or attempt >= 3:
                break
        ranking = [x for x in (answer or {}).get("ranking", []) if isinstance(x, str)][:3]
        rec = {"id": it["id"], "ranking": ranking, "asked": logged_reason(ask_log),
               "seconds": round(time.time() - t0, 1), "error": error, **info}
        with io.open(os.path.join(item_dir, it["id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        return rec

    done = 0
    with cf.ThreadPoolExecutor(max_workers=max_workers or workers) as ex:
        for rec in ex.map(one, todo):
            if rec is None:
                continue
            done += 1
            flag = "" if not rec["error"] else "  ERROR " + rec["error"][:80]
            print(f"[{done}/{len(todo)}] {rec['id']} {rec['ranking'][:1]} asked={rec['asked']} {rec['seconds']}s "
                  f"(limit {gate.limit}){flag}", flush=True)
    if os.path.exists(stop_file):
        print("stopped: STOP file found (delete it and run again to resume)")
    write_answers(run_dir, items)


def write_answers(run_dir, items):
    """Collect per-item results into answers.jsonl (asked comes from the ask log, not from the agent's claim)."""
    out = os.path.join(run_dir, "answers.jsonl")
    n = errors = 0
    secs = []
    with io.open(out, "w", encoding="utf-8", newline="\n") as f:
        for it in items:
            p = os.path.join(run_dir, "items", it["id"] + ".json")
            if not os.path.exists(p):
                continue
            with io.open(p, encoding="utf-8") as g:
                rec = json.load(g)
            f.write(json.dumps({"id": rec["id"], "ranking": rec["ranking"], "asked": rec["asked"]}) + "\n")
            n += 1
            errors += bool(rec.get("error"))
            secs.append(rec.get("seconds", 0))
    avg = sum(secs) / len(secs) if secs else 0
    print(f"wrote {out}: {n} items, {errors} without a usable answer, {avg:.0f}s per item on average")


def common_args(ap):
    ap.add_argument("--split", default="practice", choices=["practice", "test"])
    ap.add_argument("--run", required=True, help="run name; results go to runs/<run>/")
    ap.add_argument("--model", required=True)
    ap.add_argument("--workers", type=int, default=4, help="items at once to start with")
    ap.add_argument("--max-workers", type=int, help="grow up to this many at once while nothing is throttled")
    ap.add_argument("--limit", type=int, help="only the first N items (for a quick try)")
    ap.add_argument("--timeout", type=int, default=900, help="seconds per item")
    return ap


if __name__ == "__main__":
    sys.exit("run examples/run_claude_code.py or examples/run_codex.py")
