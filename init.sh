#!/usr/bin/env bash
# Scaffold a research project, or (re)create its _standards link.
# _standards may also be a local clone of this repository (then no link is made).
# See README.md. Never overwrites existing files.
set -euo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STD_HOME="${RESEARCH_STANDARDS_HOME:-$HOME/research-standards}"
TEMPLATES="$SELF_DIR/templates/project"

usage() {
  cat <<'EOF'
Usage:
  init.sh <dir> [--name <project-name>] [--no-git]   create a new project
  init.sh --link [<dir>]                             (re)create the _standards link
                                                     and add any missing core files
EOF
}

die() { echo "init.sh: $*" >&2; exit 1; }

link_mode=0; dir=""; name=""; use_git=1
while [ $# -gt 0 ]; do
  case "$1" in
    --link) link_mode=1 ;;
    --name) [ $# -ge 2 ] || die "--name needs a value"; name="$2"; shift ;;
    --no-git) use_git=0 ;;
    -h|--help) usage; exit 0 ;;
    -*) usage >&2; die "unknown option: $1" ;;
    *) [ -z "$dir" ] || die "only one directory allowed"; dir="$1" ;;
  esac
  shift
done

if [ "$link_mode" -eq 1 ]; then
  dir="${dir:-.}"
elif [ -z "$dir" ]; then
  usage >&2; exit 2
fi

mkdir -p "$dir"
dir="$(cd "$dir" && pwd)"
name="${name:-$(basename "$dir")}"
[[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || die "invalid project name: $name (letters, digits, . _ - only)"
today="$(date +%Y-%m-%d)"

created=(); skipped=()

install_file() {  # $1 = template path under templates/project, $2 = destination relative to project
  local src="$TEMPLATES/$1" dest="$dir/$2"
  if [ -e "$dest" ] || [ -L "$dest" ]; then skipped+=("$2"); return; fi
  mkdir -p "$(dirname "$dest")"
  sed -e "s/{{PROJECT_NAME}}/$name/g" -e "s/{{DATE}}/$today/g" "$src" > "$dest"
  created+=("$2")
}

link="$dir/_standards"
local_copy=0
if [ -d "$link" ] && [ ! -L "$link" ] && [ -f "$link/init.sh" ] && [ -f "$link/AGENTS.md" ]; then
  local_copy=1
  skipped+=("_standards (local copy)")
elif [ ! -d "$STD_HOME" ]; then
  die "standards not found at $STD_HOME (clone or symlink research-standards there, or clone it into $link)"
elif [ -L "$link" ]; then
  if [ "$(readlink "$link")" = "$STD_HOME" ]; then
    skipped+=("_standards")
  else
    rm "$link"; ln -s "$STD_HOME" "$link"; created+=("_standards (relinked)")
  fi
elif [ -e "$link" ]; then
  die "$link exists and is not a symlink or a research-standards clone; refusing to touch it"
else
  ln -s "$STD_HOME" "$link"; created+=("_standards")
fi

install_file AGENTS.md AGENTS.md
install_file CLAUDE.md CLAUDE.md
install_file README.md README.md
install_file gitignore .gitignore
install_file notes/decisions.md notes/decisions.md

if [ -d "$dir/scratch" ]; then
  skipped+=("scratch/")
else
  mkdir -p "$dir/scratch"; created+=("scratch/")
fi

if ! grep -qxF '_standards' "$dir/.gitignore"; then
  printf '\n# research-standards (link or local clone; not part of this project)\n_standards\n' >> "$dir/.gitignore"
  created+=(".gitignore: added _standards")
fi

# Test for the project's own .git, not "inside any repo": a project in a parent repo still gets its own.
if [ "$link_mode" -eq 0 ] && [ "$use_git" -eq 1 ] && [ ! -e "$dir/.git" ]; then
  git -C "$dir" init -q
  created+=(".git")
fi

for f in ${created[@]+"${created[@]}"}; do echo "created  $f"; done
for f in ${skipped[@]+"${skipped[@]}"}; do echo "skipped  $f"; done

echo
if [ "$local_copy" -eq 1 ]; then
  echo "Next: fill in AGENTS.md. Update the standards later with: git -C _standards pull"
else
  echo "Next: fill in AGENTS.md. Then run 'claude' once in this project and approve external imports,"
  echo "so CLAUDE.md can load _standards/AGENTS.md (it lives outside the project)."
fi
