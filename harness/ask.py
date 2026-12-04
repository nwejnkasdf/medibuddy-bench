"""The ask function (one question per item per run), run locally.

An agent may ask the student one question per item, choosing a reason from the item's ask_menu.
The answers are fixed and ship with each split in `ask_answers.dat`; do not let the agent read that
file directly. Every call is written to the run's ask log, which keeps it to one question per item.
Put the reason you asked into that item's line of the answers file ("asked": "continuity").

  from harness.ask import Asker
  asker = Asker("test", "runs/my_agent/ask_log.jsonl")      # split: "practice" or "test"
  answer = asker.ask("C01-004-B", "continuity")

CLI:  python -I harness/ask.py --split test --log runs/x/ask_log.jsonl --id C01-004-B --reason continuity
Start each run with a new log file: a log allows one question per item.
"""
import argparse
import datetime as dt
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from score import REASONS, decode_answers  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Asker:
    def __init__(self, split, log_path):
        path = split if split.endswith(".dat") else os.path.join(ROOT, split, "ask_answers.dat")
        with io.open(path, encoding="ascii") as f:
            self._answers = decode_answers(f.read())
        self.log_path = log_path
        self.asked = set()
        if os.path.exists(log_path):
            with io.open(log_path, encoding="utf-8") as f:
                self.asked = {json.loads(l)["id"] for l in f if l.strip()}

    def ask(self, item_id, reason):
        if item_id not in self._answers:
            raise KeyError(f"unknown item {item_id}")
        if reason not in REASONS:
            raise ValueError(f"reason must be one of {REASONS}")
        if item_id in self.asked:
            raise RuntimeError("only one ask per item")
        answer = self._answers[item_id][reason]
        os.makedirs(os.path.dirname(os.path.abspath(self.log_path)), exist_ok=True)
        with io.open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"id": item_id, "reason": reason, "answer": answer,
                                "time": dt.datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False) + "\n")
        self.asked.add(item_id)
        return answer


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", required=True, choices=["practice", "test"])
    ap.add_argument("--log", required=True)
    ap.add_argument("--id", required=True)
    ap.add_argument("--reason", required=True, choices=REASONS)
    a = ap.parse_args()
    print(Asker(a.split, a.log).ask(a.id, a.reason))


if __name__ == "__main__":
    main()
