"""Naive example: Codex solves each item non-interactively (`codex exec`).

  python examples/run_codex.py --split practice --run codex-sol-low --model gpt-6.2-sol --effort low
  python examples/run_codex.py --split test --run codex-sol-low --model gpt-6.2-sol --effort low --workers 8 --max-workers 24

Needs the Codex CLI (`npm install -g @openai/codex`, 0.173 or later for the gpt-6.2 models) logged in.
Runs with `--ignore-user-config`, so MCP servers and plugins from your Codex settings are not loaded.
The agent works in a workspace-write sandbox (it writes its ask log) with no approval prompts; on Windows
the sandbox mode is set explicitly (default unelevated). Token use per item is saved with the item.
Output: runs/<run>/answers.jsonl, ready to submit.
"""
import argparse
import io
import json
import os
import shutil
import sys
import tempfile

from common import ANSWER_SCHEMA, ROOT, classify_failure, common_args, run_all, run_process


def usage_from_events(stdout):
    """Sum the token counts of `turn.completed` events in `codex exec --json` output."""
    total = {}
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "turn.completed" and isinstance(ev.get("usage"), dict):
            for k, v in ev["usage"].items():
                if isinstance(v, (int, float)):
                    total[k] = total.get(k, 0) + v
    return total


def main():
    ap = common_args(argparse.ArgumentParser())
    ap.add_argument("--effort", default="medium", help="model_reasoning_effort: low, medium, high, xhigh")
    ap.add_argument("--sandbox", default="workspace-write")
    ap.add_argument("--windows-sandbox", default="unelevated", help="Windows only: unelevated or elevated")
    a = ap.parse_args()
    exe = shutil.which("codex")
    if not exe:
        sys.exit("codex not found: install the Codex CLI first")
    work = tempfile.mkdtemp(prefix="mbb_codex_")
    schema = os.path.join(work, "answer_schema.json")
    with io.open(schema, "w", encoding="utf-8") as f:
        json.dump(ANSWER_SCHEMA, f)

    def solve(prompt):
        fd, last = tempfile.mkstemp(prefix="last_", suffix=".txt", dir=work)
        os.close(fd)
        cmd = [exe, "exec", "--ignore-user-config", "-m", a.model, "-c", f"model_reasoning_effort={a.effort}",
               "-c", 'approval_policy="never"', "--sandbox", a.sandbox]
        if os.name == "nt":  # without a Windows sandbox mode every shell command is rejected
            cmd += ["-c", f'windows.sandbox="{a.windows_sandbox}"']
        cmd += ["--skip-git-repo-check", "--ephemeral", "-C", ROOT,
                "--output-schema", schema, "-o", last, "--json", "-"]
        try:
            rc, out, err = run_process(cmd, prompt, a.timeout)
            with io.open(last, encoding="utf-8", errors="replace") as f:
                final = f.read()
        finally:
            if os.path.exists(last):
                os.remove(last)
        if "blocked by policy" in err and '"ranking":[]' in final.replace(" ", ""):
            raise RuntimeError("Codex rejected the agent's shell commands (sandbox policy); check the sandbox options")
        if not final.strip():
            classify_failure(out[-4000:] + "\n" + err[-4000:])
            raise RuntimeError(f"codex exited {rc}: {(err or out)[-200:]}")
        return final, usage_from_events(out)

    run_all(a.split, a.run, solve, workers=a.workers, limit=a.limit, max_workers=a.max_workers)


if __name__ == "__main__":
    main()
