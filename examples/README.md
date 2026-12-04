# Examples: the leaderboard baselines

The `Example: Codex ...` rows on the [leaderboard](https://gwon001002-medibuddy-bench.hf.space) come from
the code in this folder, as it is here. They are naive baselines: one Codex session per item, one fixed
prompt, nothing tuned on the test set. Use them as a starting point or as the score to beat.

| File | What it does |
| --- | --- |
| `run_codex.py` | Runs `codex exec` once per item and collects `runs/<run>/answers.jsonl` |
| `run_baselines.sh` | The settings of the leaderboard baselines (below) |
| `common.py` | The prompt, the answer schema, parallel runs with resume and retries |
| `candidates.py` | Lookup helper named in the prompt: clinics with travel minutes, type, that day's hours, departments. Data only, no rules |
| `run_claude_code.py` | The same runner for Claude Code. Not used for the leaderboard rows |

## How the baselines were run

| Setting | Value |
| --- | --- |
| Agent | Codex CLI 0.173.0 logged in with a ChatGPT plan; `codex exec --ignore-user-config --sandbox workspace-write --ephemeral`, no approval prompts |
| Models | `gpt-6.2-sol`, `gpt-6.2-astra` |
| Reasoning effort | `low`, `medium`, `xhigh` (6 runs) |
| Items | Full test set, 1,125 items, a fresh session for each |
| Parallel sessions | 8 at first, up to 24 while the service does not throttle |
| Timeout | 30 minutes per item |
| Failed items | Up to 3 tries; a second pass re-runs items still without a usable answer. What remains empty is submitted as is (a miss) |

```bash
bash examples/run_baselines.sh sol      # gpt-6.2-sol: low, medium, xhigh
bash examples/run_baselines.sh astra    # gpt-6.2-astra
```

Each run ends in `runs/codex-<model>-<effort>/answers.jsonl`, checked with `harness/check_answers.py` and
submitted as `Example: Codex gpt-6.2-<model> (<effort>)`. A single setting:

```bash
python examples/run_codex.py --split test --run codex-sol-low --model gpt-6.2-sol --effort low --workers 8 --max-workers 24 --timeout 1800
```

Try a few practice items first (`--split practice --limit 4`) and score them with `harness/score.py`.

## What the agent gets

- The prompt `PROMPT` in `common.py`: where the resource files are, the `candidates.py` commands, the rule
  that rank 1 needs a travel time from the departure place, "apply Korean healthcare rules", how to ask one
  question with `harness/ask.py`, and the final JSON line. No rules document and no other hints.
- The item as JSON, and the repository folder: it can read files and run `python`.
- `--output-schema` makes the final message `{"ranking": [...], "asked": ...}`.
- `asked` in the answers file comes from the item's ask log, not from what the agent says.

## Records

`runs/<run>/items/<id>.json` keeps each item's ranking, asked, seconds, error (if any) and Codex token counts
(`input_tokens`, `cached_input_tokens`, `output_tokens`, `reasoning_output_tokens`). A stopped run resumes
from these. To stop a run, create `runs/<run>/STOP`.

On Windows, `run_codex.py` sets the Codex sandbox mode (`--windows-sandbox`, default `unelevated`).
Without it Codex rejects every shell command and the agent answers with an empty ranking.

## 한국어 요약

- 리더보드의 `Example: Codex ...` 행은 이 폴더 코드로 돌린 베이스라인입니다. 문항마다 Codex 세션 1개, 고정 프롬프트 1개, 테스트셋 튜닝 없음.
- 설정: gpt-6.2-sol·astra × low·medium·xhigh, 테스트 1,125문항 전체, 문항당 30분 제한, 실패 문항 재시도. `run_baselines.sh`가 이 설정 그대로입니다.
- `run_claude_code.py`는 같은 방식의 Claude Code 버전이고, 리더보드 행에는 쓰지 않았습니다.
