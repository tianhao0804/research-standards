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
| `templates/` | files `init.sh` installs, per-item templates agents copy (`run.md`, data manifest, transfer log, scratch-task README), and `review.py`'s prompts and schema (`templates/review/`) |

## Install and use
Each project has `_standards/` at its root, in one of two ways. Both are gitignored by the project.

### A. Per-project clone (recommended)
One line, in a new or existing project root:
`git clone https://github.com/tianhao0804/research-standards.git _standards && _standards/init.sh .`

Step by step:
```bash
cd ~/projects/my-study
git clone https://github.com/tianhao0804/research-standards.git _standards
_standards/init.sh .                 # creates AGENTS.md, CLAUDE.md, README.md, .gitignore, notes/, scratch/, git init
git -C _standards pull               # later: update this project's standards
```
Each project pins its own copy and updates when you pull. Claude Code loads `_standards/AGENTS.md` directly, because it is inside the project. After cloning a project onto a new machine, clone `_standards` again the same way.

### B. One shared copy, symlinked
Keep the repository at `~/research-standards` (override with `RESEARCH_STANDARDS_HOME`), e.g. `ln -s "<path to Dropbox>/research-standards" ~/research-standards`, or `git clone` it there on an HPC cluster.
```bash
~/research-standards/init.sh ~/projects/my-study            # new project; _standards becomes a symlink
cd ~/projects/my-study && ~/research-standards/init.sh --link   # existing project, or after cloning onto a new machine
```
Every project always follows the latest standards. Because `_standards/AGENTS.md` then resolves outside the project, Claude Code treats it as an external import: run `claude` once in each new project and approve external imports. Until then (and in `claude -p` runs of an unapproved project) `CLAUDE.md` tells Claude to read the file itself.

### Both
`init.sh` also accepts `--name <project-name>` (default: directory name) and `--no-git` (skip `git init`). `--link` adds any missing core files without creating a project directory. Existing files are never overwritten. Then fill in the project's `AGENTS.md` (goal, phase, key files, machines, environments, how to run).

Codex reads the project `AGENTS.md`, which points to `_standards/AGENTS.md`; Claude Code reads `CLAUDE.md`, which imports both.

Requirements: bash, git, Python 3.8+; `codex` and/or `claude` CLIs logged in for reviews.

## Develop
```bash
python3 -m unittest discover -s tests -v
```
