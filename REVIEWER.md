# Cross-model review protocol

An independent second model reviews important work before you rely on it. Claude can call Codex and Codex can call Claude, using the same tool and protocol: `_standards/review.py`.

## Roles
- **Author** — the agent that produced the work.
- **Reviewer** — the other model, run read-only through `review.py`.
- **User** — the final arbiter of every disagreement.

## When to review
The author must **offer** a review (and run it only after the user agrees) at these gates:
1. Finalizing an experiment or analysis plan.
2. Before submitting a large HPC batch.
3. Before a conclusion goes into a paper.
4. Before merging important code.

The user may request a review at any other time. There are no automatic loops: at most one re-review per gate unless the user asks again.

## Review scope
Every review is comprehensive. The reviewer applies one checklist — design (assumptions, controls, baselines, simpler alternatives), code correctness, analysis and statistics, whether conclusions match evidence, figure integrity, reproducibility, precision of claims — to whatever the artifacts contain. There are no review modes.

## What the reviewer sees
- **Yes:** the complete artifacts exactly as they are — plans, code, results, figures, and the conclusions written in them — plus the project `AGENTS.md`.
- **No:** commentary that steers the review: self-assessments ("I verified this"), focus directions ("mainly check step 3"), requested verdicts ("please confirm this is correct"), or earlier review records (a re-review receives only the author's latest response, inline).

`review.py` has no option for author commentary. The question states only *what* to review:

| Good `--question` | Bad `--question` |
|---|---|
| "Review this experiment plan comprehensively." | "Confirm this plan is sound; I already checked the baselines." |
| "Review the analysis and the claims drawn from it in section 3." | "The stats are fine, just check the figure." |
| "Review this implementation of the data loader against plan.md." | "Make sure my fix for the off-by-one bug is right." |

## How to run
```bash
# Standard review (run from the project root)
_standards/review.py --reviewer codex --name lr-sweep-plan \
    --artifact notes/2026-12-08_lr-sweep-plan.md --artifact configs/lr-sweep.yml \
    --question "Review this experiment plan comprehensively."

# Blind-first: reviewer drafts its own approach before seeing the artifacts (two calls, ~2x cost)
_standards/review.py --reviewer claude --name model-choice --blind-first \
    --artifact notes/2026-12-08_model-choice.md \
    --question "Which model family should we use to predict X from Y, and how should we validate it?"

# Re-review after revising (same reviewer session; reuses the recorded artifacts unless --artifact is given)
_standards/review.py --resume reviews/2026-12-08_lr-sweep-plan.md
```
Use `--reviewer codex` when you are Claude and `--reviewer claude` when you are Codex. `--timeout` sets minutes per call (default 15). Use blind-first for important design decisions where an independent answer is worth the extra call; see Known limitations for how blind it is.

A review can take up to `--timeout` minutes per call (two calls with `--blind-first`, so up to 30 minutes by default). Run `review.py` in the background, or give the shell tool a timeout at least that long; otherwise the tool may kill it.

## Records
Each review writes, in the project:
- `reviews/YYYY-MM-DD_<name>.md` — header (date, reviewer, model, session, commit, artifacts, question, blind-first, status — `parse_failed` is marked here), the exact prompt(s), the verdict and findings, an `## Author response` section, and a `## Re-review` section per re-review. A re-review with findings is followed by its own `## Author response (round N)`.
- `reviews/YYYY-MM-DD_<name>.json` — the raw structured output.

Both are committed to git. Verdicts: `accept`, `minor`, `major`, `reject`. Each finding has an id, severity (`critical`, `major`, `minor`, `nit`), location, claim, evidence, suggestion, and confidence (`high`, `med`, `low`). `open_questions` lists what the reviewer could not determine. `resolved_ids` lists findings a re-review found fixed; `independent_approach` holds the reviewer's own approach in blind-first reviews.

## Responding to a review
1. Fill in the newest `## Author response` section (the last one in the record; only the newest is sent to the reviewer) with one line per finding: `accept` or `reject` — reason — action taken.
2. Reject only with evidence. Never accept a finding you have not checked.
3. Bring disagreements and open questions to the user.
4. After revising, offer a re-review (`--resume`).

## Errors
| Exit | Meaning | What to do |
|---|---|---|
| 2 | usage error: bad arguments (including `--timeout` ≤ 0), record exists, no project root, missing or corrupt `.json` sidecar, recorded artifact missing or unreadable on `--resume`, unresumable session, Python < 3.8 | fix the command or the record |
| 3 | reviewer CLI not found | tell the user; it must be installed and on PATH |
| 4 | timeout | retry with a larger `--timeout`, or narrow the artifacts |
| 5 | reviewer CLI failed (not logged in, no network), or the record could not be written (the raw reply is saved to the temp file printed) — see [Known limitations](#known-limitations) | tell the user; show the error |
| 6 | output did not match the schema (`parse_failed`) | the raw output is in the record; tell the user. You can `--resume` the same record |
| 129 / 143 | terminated by SIGHUP / SIGTERM; the reviewer process is killed | rerun |
| 130 | interrupted with Ctrl-C | rerun |

## Known limitations
- Stage 1 of a blind-first review is blind by instruction only; the reviewer can read the whole repository.
- The same holds for `reviews/`: the reviewer is told not to read it, but nothing prevents it.
- Codex's MCP tools run outside its read-only sandbox.
- `claude` run in the project loads the project's `CLAUDE.md` and auto-memory.
- The reviewer CLI must be able to run outside the author's sandbox: network access, and writing its own session files under `~/.codex` or `~/.claude`. When Codex runs `--reviewer claude`, the user approves this in Codex.

## Acting as reviewer
If you were started by `review.py`, you are the reviewer:
- Stay read-only. Do not create, modify, or delete files, and do not run commands with side effects.
- Assume the work contains errors and look for them. Do not defer to the author.
- Back every finding with evidence from the files; put anything you cannot verify in `open_questions`.
- Answer only in the JSON schema the prompt requires.
