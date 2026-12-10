# Research standards — agent rules

These rules apply to every project that has this repository at `_standards/` (a local clone or a symlink). The project's own root `AGENTS.md` holds project-specific facts and wins where it is more specific — except the **Ask the user first** list below, which a project file can extend but never relax.

## Read order
1. The project's root `AGENTS.md` (goal, phase, key files, machines, environments, how to run).
2. This file.
3. Before creating files, directories, runs, environments, or transfers, consult [_standards/STRUCTURE.md](STRUCTURE.md), [_standards/NAMING.md](NAMING.md), and [_standards/PRACTICES.md](PRACTICES.md).

## Structure and naming
- Put everything where [_standards/STRUCTURE.md](STRUCTURE.md) says. Create directories on demand, using exactly those names.
- Name files and directories per [_standards/NAMING.md](NAMING.md). Never use `final`, `new`, `v2`, `old`, `tmp`, or `copy` as version markers.
- Ask the user before creating a top-level directory that `_standards/STRUCTURE.md` does not define.
- An ad-hoc request with no other home (quick check, conversion, one-off script) goes in `scratch/YYYY-MM-DD_<desc>/`, never loose in the project root or another directory.

## Ask the user first
Do not do any of the following without explicit approval in the current conversation:
- modify or delete anything in `data/raw/`, any run's `outputs/`, or `_archive/`;
- submit, modify, or cancel HPC jobs;
- start large data transfers;
- create, install into, or change environments;
- `git push`, or rewrite git history.

## Evidence discipline
- Every reported result or conclusion cites its source: a file path, a run directory, or command output.
- Label each claim as **verified** (you checked it in this session) or **inferred** (reasoned, not checked).
- Never present an unverified number, path, or result as fact. If you did not run it, say so.

## Record keeping
- Each run gets `runs/YYYY-MM-DD_<desc>/run.md` from `_standards/templates/run.md`, written before submission and updated after (job ID, status, outcome).
- Each scratch task gets a `README.md` from `_standards/templates/scratch-README.md`.
- Record important decisions and their rationale in `notes/decisions.md`.
- New datasets get a row in `data/README.md` (template: `_standards/templates/data-README.md`).
- Each transfer gets a row in `transfer/LOG.md` (template: `_standards/templates/transfer-LOG.md`).
- When project facts change (phase, key files, machines, environments), propose an update to the project's `AGENTS.md`.

## Environments
- Use the environment the project `AGENTS.md` names for the current machine. Never fall back to system Python silently; if the environment is missing, say so.
- Keep each environment's definition file in `envs/` in sync with what is installed.

## Cross-model review
- At the gates defined in [_standards/REVIEWER.md](REVIEWER.md) — finalizing an experiment or analysis plan, before a large HPC batch, before a conclusion goes into a paper, before merging important code — ask the user whether to request an independent review from the other model. Run it only after the user agrees.
- Run reviews with `_standards/review.py` exactly as `_standards/REVIEWER.md` describes. The question states what to review; never include your own assessment or the answer you expect.
- A review can take up to `--timeout` minutes per call (two calls with `--blind-first`; default 15). Run `review.py` in the background, or give the shell tool a timeout at least that long.
- After a review, write a point-by-point response in the record's newest `## Author response` section (each re-review with findings appends `## Author response (round N)`); only the newest is sent to the reviewer. Do not accept findings blindly or dismiss them without evidence; disagreements go to the user.
- When you are invoked as the reviewer, follow "Acting as reviewer" in `_standards/REVIEWER.md`.
