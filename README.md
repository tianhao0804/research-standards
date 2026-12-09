# research-standards

Shared conventions for research projects: agent instructions for Claude Code and Codex, a cross-model review protocol, and directory, naming, and working-practice rules. General-purpose: model training, software development, HPC jobs, data analysis.

## Contents
| File | Purpose |
|---|---|
| [AGENTS.md](AGENTS.md) | rules every agent follows in every project |
| [REVIEWER.md](REVIEWER.md) | independent cross-model review protocol |
| [STRUCTURE.md](STRUCTURE.md) | project directory names |
| [NAMING.md](NAMING.md) | file and directory naming |
| [PRACTICES.md](PRACTICES.md) | data, runs, HPC, environments, notes, transfers, git |
| `init.sh` | scaffold a project / recreate its `_standards` link |
| `review.py` | run an independent review (Python 3.8+, stdlib only) |
| `templates/` | files `init.sh` installs, per-item templates agents copy (`run.md`, data manifest, transfer log), and `review.py`'s prompts and schema (`templates/review/`) |

## Install (once per machine)
The repository must live at `~/research-standards` (override with `RESEARCH_STANDARDS_HOME`).

- **Mac (Dropbox copy):** `ln -s "<path to Dropbox>/research-standards" ~/research-standards`
- **HPC cluster:** `git clone https://github.com/tianhao0804/research-standards.git ~/research-standards` — update with `git -C ~/research-standards pull`.

Requirements: bash, git, Python 3.8+; `codex` and/or `claude` CLIs logged in for reviews.

## Use
```bash
# New project: creates AGENTS.md, CLAUDE.md, README.md, .gitignore, notes/, the _standards link, and git init
~/research-standards/init.sh ~/projects/my-study

# Existing project, or after cloning a project onto a new machine
cd ~/projects/my-study && ~/research-standards/init.sh --link
```
New projects also accept `--name <project-name>` (default: directory name) and `--no-git` (skip `git init`). `--link` also adds any missing core files and never overwrites existing files.
Then fill in the project's `AGENTS.md` (goal, phase, key files, machines, environments, how to run).

How it fits together: each project's `_standards` is a symlink to `~/research-standards` and is gitignored, so every project always follows the latest standards. Codex reads the project `AGENTS.md`, which points to `_standards/AGENTS.md`; Claude Code reads `CLAUDE.md`, which imports both. Because `_standards/AGENTS.md` resolves outside the project, Claude Code treats it as an external import: run `claude` once in each new project and approve external imports. Until then (and in `claude -p` runs of an unapproved project) `CLAUDE.md` tells Claude to read the file itself.

## Develop
```bash
python3 -m unittest discover -s tests -v
```
