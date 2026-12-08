# Naming rules

How to name files and directories in any project, so names sort, read, and parse the same everywhere.

## Case, separators, spaces
Lowercase, no spaces; `-` joins words within a part, `_` separates parts: `2026-12-08_lr-sweep`.
- Good: `runs/2026-12-08_lr-sweep/`
- Bad: `runs/LR sweep final/`

## Dates
ISO-date prefix for accumulating items (`notes/`, `runs/`, `reviews/`, `transfer/` packages); no date for living items (`src/`, `configs/`, `envs/`).
- Good: `notes/2026-12-08_batch-size.md`, `configs/train-gpu.yml`
- Bad: `notes/batch-size.md` (accumulating item without date), `configs/2026-12-08_train-gpu.yml` (living item with date)

## Ordered steps
Zero-padded numbers for ordered steps: `analysis/01_clean.py`, `02_fit.py`.
- Good: `analysis/01_clean.py`
- Bad: `analysis/1_clean.py` (sorts after `10_plot.py`)

## Forbidden version markers
Forbidden version markers: `final`, `new`, `v2`, `old`, `tmp`, `copy` — use git or dates.
- Good: `runs/2026-12-09_lr-sweep/` (a new attempt gets a new dated run)
- Bad: `runs/2026-12-08_lr-sweep_copy/`

## Figures
A figure shares its script's name: `analysis/fig_loss-curve.py` → `results/figures/fig_loss-curve.pdf`.
- Good: `analysis/fig_loss-curve.py` → `results/figures/fig_loss-curve.pdf`
- Bad: `analysis/fig_loss-curve.py` → `results/figures/Figure 3.pdf`

## Transfer packages
Transfer packages: `YYYY-MM-DD_<from>-to-<to>_<desc>.tar.gz`; machine aliases defined in the project `AGENTS.md`.
- Good: `transfer/2026-12-08_mac-to-cluster_raw-batch.tar.gz`
- Bad: `transfer/data_for_cluster_new.tar.gz`

## Exceptions
Conventional names are kept as they are (`README.md`, `Makefile`, `INCAR`, `environment.yml`); language conventions win (Python modules `snake_case`).
- Good: `Makefile`, `src/mypkg/data_loader.py`
- Bad: `makefile`, `src/mypkg/data-loader.py` (not importable)
