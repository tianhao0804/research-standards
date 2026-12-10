# Project directory structure

The fixed directory vocabulary for every project. Use exactly these names, and create each directory on demand. `init.sh` creates only the core rows; create every other directory when first needed, with exactly the name given here.

| Path | Contents | When |
|---|---|---|
| `README.md`, `AGENTS.md`, `CLAUDE.md`, `.gitignore` | project entry points | core |
| `notes/` | dated notes `YYYY-MM-DD_<topic>.md`; `decisions.md` (decision + rationale + date) | core |
| `scratch/` | ad-hoc agent tasks that belong nowhere else (quick checks, conversions, one-off scripts, small lookups): one `scratch/YYYY-MM-DD_<desc>/` per task with a `README.md`, scripts, and `outputs/` (gitignored) | core |
| `data/` | `raw/` (read-only, never modified), `external/`, `interim/`, `processed/`; only `data/README.md` (source, date, checksum per dataset) is committed | when data exists |
| `src/<pkg>/` | reusable code as an installable package | software dev |
| `tests/` | tests for `src/` | with `src/` |
| `scripts/` | thin entry-point scripts (logic lives in `src/`), incl. transfer helpers | as needed |
| `configs/` | experiment / training / simulation configs | as needed |
| `runs/` | every executed computation (HPC jobs, training, simulations): `runs/YYYY-MM-DD_<desc>/` containing `run.md`, job script, `inputs/`, `outputs/` (gitignored) | when computing |
| `analysis/` | analysis scripts and notebooks consuming `data/` or `runs/` | when analyzing |
| `results/` | script-generated figures and tables (in `results/figures/` and `results/tables/`), each traceable to its script | when producing |
| `paper/` | manuscript | when writing |
| `reviews/` | review records from `review.py` | created by first review |
| `docs/` | software documentation | if needed |
| `envs/` | environment definitions, one file per environment (`analysis.yml`, `train-gpu.txt`), committed; installed envs in `envs/_installed/<name>/` (gitignored) or conda named env `<project>-<name>` | when an env is needed |
| `transfer/` | staging area for cross-machine data packages (gitignored); only `transfer/LOG.md` committed | when transferring |
| `_archive/` | retired material, instead of scattering it | as needed |

## Runs versus analysis

`runs/` produces raw outputs; `analysis/` consumes them and writes to `results/`.

## Scratch versus runs and analysis

`scratch/` is for small, self-contained jobs. Anything submitted to HPC, needing a recorded commit and environment, or feeding a paper goes in `runs/` or `analysis/`. If a scratch result becomes important, redo it properly there and note where in the scratch task's `README.md` (status `promoted`).

## Per-run layout

```
runs/YYYY-MM-DD_<desc>/
├── run.md        from _standards/templates/run.md
├── job.sh        job script, any name (committed)
├── inputs/       small inputs (committed)
└── outputs/      outputs and scheduler logs (gitignored; large outputs may live on cluster storage, path in run.md)
```

## Exception: Python-package projects

If the project itself is a Python package, `pyproject.toml` and its lock file stay at the root, and the tool-default `.venv/` may be used at the root (gitignored).
