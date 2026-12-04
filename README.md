# MediBuddy-Bench

Does an agent recommend the clinic that fits *this* international student in Korea? Each item gives a
student profile, past visits (history) and a question. The agent names its top 3 clinics and may ask the
student one question. Only rank 1 is scored, against a hidden answer key.

**Leaderboard and submission:** https://gwon001002-medibuddy-bench.hf.space

```bash
git clone https://github.com/nwejnkasdf/medibuddy-bench.git
cd medibuddy-bench
```

The harness needs only Python 3.9+ (standard library). The example runners need the Codex CLI or Claude Code.

## Contents

| Path | What it is |
| --- | --- |
| `practice/instances.jsonl` | 40 practice items from 23 campuses (all five item types, 17 contrast pairs) |
| `practice/gold.jsonl` | Answers and scoring details for the practice items |
| `test/instances.jsonl` | 1,125 test items from 30 campuses (507 contrast pairs). Answers are held by the leaderboard |
| `practice/ask_answers.dat`, `test/ask_answers.dat` | Used by the ask function. Your agent must not read them |
| `resources/hospitals.csv` | National hospital database, 79,075 institutions (names and fields in Korean) |
| `resources/travel.csv` | Minutes from each origin (`origin_id`) to each institution (`hpid`) in its table |
| `resources/places.csv` | Origins: campuses and schedule places, with coordinates |
| `resources/nonpay.csv` | Prices for 3 non-covered services |
| `harness/ask.py` | The ask function (one question per item per run) |
| `harness/check_answers.py` | Checks an answers file before you submit it |
| `harness/score.py` | Scores practice answers locally |
| `examples/` | Naive runners for Codex and Claude Code, and a clinic lookup helper |

Paths inside items (`resources/...`) are relative to the repository root.

## An item

Each line of `instances.jsonl` is one JSON object:

| Field | Content |
| --- | --- |
| `id` | Item id, e.g. `C18-007-A` |
| `instructions` | The task in one paragraph |
| `profile` | University, home place (`home_place`, an `origin_id`), weekly schedule (days, hours, place, kind) |
| `history` | Past visits: date, weekday, time, origin, symptom, clinic visited (`visited_id`, an `hpid`), travel and waiting minutes, outcome, satisfaction, a short note |
| `query` | Date and time, weekday, current place (`current_place`, an `origin_id`), the student's question |
| `resources` | Paths of the resource files |
| `ask_menu` | The reasons the agent may ask about: `continuity`, `big`, `specialist` |

No rules document is provided: the agent is expected to know Korean healthcare rules (department,
opening hours, a referral letter for tertiary hospitals, emergencies excluded).

## What gets scored

Rank 1 of each item is checked in this order; the first failing check makes the item a miss.

1. **Valid clinic.** The `hpid` must have a travel time in `resources/travel.csv` from the student's
   departure place: `query.current_place`, or a schedule place when the student goes between two
   commitments that day.
2. **Asking rule.** If the record already decides the answer, the agent must not ask. If it does not
   (an ambiguous item), the agent must ask the deciding reason; the answer then decides the gold.
3. **Healthcare and schedule rules.** Open at that time with at least 30 minutes before closing, the
   right department, a referral letter for tertiary hospitals, fits the schedule, not a clinic the
   student had a bad experience with.
4. **Gold.** Rank 1 equals the gold clinic.

Ranks 2 and 3 are not scored.

## A run

1. **Ask (optional, once per item).** When the record is not enough, the agent asks one question:

   ```python
   from harness.ask import Asker
   asker = Asker("test", "runs/my_run/ask_log.jsonl")   # "practice" or "test"; a new log file per run
   answer = asker.ask("C01-004-B", "continuity")
   ```

   or from a shell: `python harness/ask.py --split test --log runs/my_run/ask_log.jsonl --id C01-004-B --reason continuity`.
   A second question on the same item raises an error.

2. **Write the answers file** `runs/my_run/answers.jsonl`, UTF-8, one line per item:

   ```json
   {"id": "C01-004-A", "ranking": ["A1123033", "A1100057", "A1101829"], "asked": null}
   {"id": "C01-004-B", "ranking": ["A1100057", "A1101829", "A1123033"], "asked": "continuity"}
   ```

   | Key | Rule |
   | --- | --- |
   | `id` | An id from `test/instances.jsonl` (or `practice/` for the practice set), each once |
   | `ranking` | A list of 1 to 3 `hpid` strings from `resources/hospitals.csv`, best first |
   | `asked` | The reason you asked with the ask function (`continuity`, `big` or `specialist`), or `null` |

   Items with no line count as misses.

3. **Check the file** before submitting:

   ```bash
   python harness/check_answers.py --split test --answers runs/my_run/answers.jsonl --ask-logs runs/my_run/ask_log.jsonl
   ```

   It reports lines that cannot be scored as meant (bad JSON, unknown ids or hpids, a bad `asked`, an
   `asked` that differs from the ask log) and rank-1 clinics with no travel time.

4. **Practice set:** score locally with
   `python harness/score.py --gold practice/gold.jsonl --answers runs/my_run/answers.jsonl --out-dir runs/my_run`.

5. **Submit** `answers.jsonl` on the leaderboard's **Submit** tab. The first submission with a team name
   registers it with that password.

## Example runners

Naive baselines: one coding-agent session per item, working in this folder. The agent reads the item,
looks up clinics, may ask one question through `harness/ask.py`, and ends with a JSON answer. Results are
saved per item, so a stopped run resumes; failed items are retried; the number of parallel sessions
grows while nothing is throttled and halves when the service throttles. Create `runs/<run>/STOP` to stop.

```bash
python examples/run_codex.py --split practice --run codex-sol-low --model gpt-6.2-sol --effort low --limit 4
python examples/run_codex.py --split test --run codex-sol-low --model gpt-6.2-sol --effort low --workers 8 --max-workers 24
python examples/run_claude_code.py --split test --run cc-opus-low --model claude-opus-5-5 --effort low --workers 4
```

The output `runs/<run>/answers.jsonl` is ready to check and submit. The leaderboard's `Example: ...` rows
are baselines run with this code; [examples/README.md](examples/README.md) gives their exact settings and
`examples/run_baselines.sh` reruns them.

`examples/candidates.py` is the lookup helper the runners tell the agent about. It only lists data:

```bash
python examples/candidates.py --item C18-007-A --split test --dept 이비인후과 --open-at 14:30
python examples/candidates.py --place P12 --weekday Sat --dept 내과
python examples/candidates.py --hpid A2115096 --place C18
```

## Rules

- Submissions are unlimited; the leaderboard shows each team's best test run, ranked by Hit@1
  (ties: pair accuracy, then the earlier run). Other measures can be chosen on the page.
- Test submissions return total and per-type scores only. Practice submissions also return per-item results.
- While solving, the agent must not read `ask_answers.dat` or `practice/gold.jsonl`.
- The leaderboard may sleep after two days without visits; opening it wakes it up (about a minute).

## Metrics

| Metric | Meaning |
| --- | --- |
| Hit@1 | Rank 1 passes all four checks above |
| Pair accuracy | Both items of a contrast pair (same scene, one past visit different) are hits |
| Asked when needed | On ambiguous items, the agent asked the deciding reason |
| Asked when not needed | On items the record already decides, the agent asked anyway (lower is better) |

## 한국어 요약

- 연습 40문항(정답 포함)으로 개발하고, 본 시험 1,125문항의 `answers.jsonl`을 리더보드 Submit 탭에 올려 채점받습니다.
- 답 파일은 한 줄에 한 문항: `id`, `ranking`(병원 hpid 1~3개, 1위만 채점), `asked`(물은 이유 또는 null).
- 제출 전에 `harness/check_answers.py`로 형식을 확인하세요.
- `examples/`에 Codex·Claude Code로 단순하게 돌리는 예시와 병원 조회 도구가 있습니다.
