"""Naive example: Claude Code solves each item in headless mode (`claude -p`).

  python examples/run_claude_code.py --split practice --run cc-opus-low --model claude-opus-5-5 --effort low
  python examples/run_claude_code.py --split test --run cc-opus-low --model claude-opus-5-5 --effort low --workers 8

Needs Claude Code (`npm install -g @anthropic-ai/claude-code`, a version that supports the model) logged in.
The agent may use Read, Grep, Glob and `python` commands only; it cannot edit files, and no MCP server
is loaded. Output: runs/<run>/answers.jsonl, ready to submit.
"""
import argparse
import json
import shutil
import sys

from common import classify_failure, common_args, run_all, run_process


def main():
    ap = common_args(argparse.ArgumentParser())
    ap.add_argument("--effort", default="medium", help="low, medium, high, xhigh, max")
    a = ap.parse_args()
    exe = shutil.which("claude")
    if not exe:
        sys.exit("claude not found: install Claude Code first")

    def solve(prompt):
        cmd = [exe, "-p", "--output-format", "json", "--model", a.model, "--effort", a.effort,
               "--tools", "Bash,Read,Grep,Glob",
               "--allowedTools", "Bash(python *)", "Read", "Grep", "Glob",
               "--disallowedTools", "Read(./test/ask_answers.dat)", "Read(./practice/ask_answers.dat)",
               "Read(./practice/gold.jsonl)",
               "--strict-mcp-config", "--permission-mode", "dontAsk", "--no-session-persistence"]
        rc, out, err = run_process(cmd, prompt, a.timeout)
        try:
            res = json.loads(out)
        except ValueError:
            classify_failure(out[-4000:] + "\n" + err[-4000:])
            raise RuntimeError(f"claude exited {rc}: {(err or out)[-200:]}")
        if res.get("is_error"):
            classify_failure(str(res.get("result", "")))
            raise RuntimeError(str(res.get("result", ""))[:200])
        return res.get("result", ""), {"cost_usd": res.get("total_cost_usd"), "turns": res.get("num_turns")}

    run_all(a.split, a.run, solve, workers=a.workers, limit=a.limit, max_workers=a.max_workers)


if __name__ == "__main__":
    main()
