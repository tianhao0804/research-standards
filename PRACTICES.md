# Working practices

The working practices every project follows, from data handling to git. Directory names are defined in [STRUCTURE.md](STRUCTURE.md) and file naming in [NAMING.md](NAMING.md).

## 1. Data
- `data/raw/` is read-only.
- Provenance is recorded in `data/README.md`.
- Derived data must be regenerable by script.

## 2. Runs
- Write `run.md` *before* submitting: purpose, command, code commit, environment, machine.
- Add the job ID after submitting.
- Update status and outcome when the run finishes.
- Keep failed runs, marked `failed` with the reason.
- Never hand-edit outputs.

## 3. HPC
- The job script lives in the run directory and is committed.
- Run a small test job before any large batch.
- Large outputs stay on cluster storage, with the path recorded in `run.md`.
- Point the scheduler's output/error files into `outputs/` (e.g. `#SBATCH --output=outputs/slurm-%j.out`); default `slurm-*.out` in the run directory is ignored as a fallback.

## 4. Analysis & results
- Every figure and table is produced by a script; no manual edits.
- Notebooks are for exploration. Results that enter a paper are promoted to scripts in `analysis/`.

## 5. Code
- Commit before running: record the commit in `run.md`, and note a dirty tree.
- Write tests for `src/`.
- Secrets go in `.env`, never committed.

## 6. Environments
- One definition file per environment.
- Every installed package is reflected in its definition.
- The project `AGENTS.md` states which environment on which machine and how to activate it.
- `run.md` records the environment name.

## 7. Notes
- Daily and topic notes go in `notes/`.
- Important decisions, with rationale, go in `notes/decisions.md`.

## 8. Transfers
- Packages are staged in `transfer/` only.
- After unpacking, contents move to their proper home and the package is deleted.
- Each transfer gets one `LOG.md` line: date, from → to, package, checksum, unpacked to.

## 9. Git

| Path | In git? |
|---|---|
| `AGENTS.md`, `CLAUDE.md`, `README.md`, `.gitignore`, `notes/`, `src/`, `tests/`, `scripts/`, `configs/`, `analysis/`, `results/`, `paper/`, `reviews/`, `docs/`, `_archive/`, `pyproject.toml` and its lock file (Python-package projects), `envs/*.yml`/definition files, `data/README.md`, `transfer/LOG.md`, `runs/*/run.md`, the job script in each `runs/*/`, `runs/*/inputs/`, `scratch/` (each task's `README.md` and scripts) | yes |
| `_standards`, `.env`, `data/*` (except README), `runs/*/outputs/`, `runs/*/slurm-*.out`, `scratch/*/outputs/`, `envs/_installed/`, `.venv/`, `transfer/*` (except LOG.md), LaTeX build files (`paper/*.aux`, `paper/*.log`, `paper/*.out`, `paper/*.toc`, `paper/*.bbl`, `paper/*.blg`, `paper/*.fls`, `paper/*.fdb_latexmk`, `paper/*.synctex.gz`), `__pycache__/`, `*.pyc`, `.ipynb_checkpoints/`, `.DS_Store` | no |

The project `.gitignore` installed by `init.sh` implements this table.

## 10. Tidiness
- Retire material to `_archive/`; never scatter it.
- `_archive/` is committed, so never move large data or run outputs into it; they stay where their ignore rules apply.

## 11. Scratch tasks
- One directory per ad-hoc task: `scratch/YYYY-MM-DD_<desc>/`, named per NAMING.md.
- Each has a `README.md` from `_standards/templates/scratch-README.md`: request, approach, outputs, status (`done`, `abandoned`, or `promoted`).
- Scripts and the README are committed; anything bulky goes in the task's `outputs/` (gitignored).
- Results that matter are redone in `runs/` or `analysis/`; mark the scratch task `promoted` and say where.
