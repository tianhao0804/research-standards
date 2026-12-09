#!/usr/bin/env python3
"""Independent cross-model review of research artifacts. See REVIEWER.md."""
import argparse
import contextlib
import datetime as _dt
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "templates" / "review"
SCHEMA_PATH = TEMPLATES / "schema.json"
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
VERDICTS = ("accept", "minor", "major", "reject")
SEVERITIES = ("critical", "major", "minor", "nit")
CONFIDENCES = ("high", "med", "low")
FINDING_KEYS = ("id", "severity", "location", "claim", "evidence", "suggestion", "confidence")
READ_ONLY_TOOLS = "Read,Grep,Glob"

EXIT_USAGE, EXIT_NOT_FOUND, EXIT_TIMEOUT, EXIT_FAILED, EXIT_PARSE = 2, 3, 4, 5, 6
EXIT_INTERRUPTED = 130  # Ctrl-C; SIGTERM/SIGHUP exit 128 + signal number


class ReviewError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


# ---------- project context ----------

def find_project_root(start: Path) -> Path:
    """Nearest directory with AGENTS.md and (_standards or .git); else the nearest with AGENTS.md."""
    cur = start.resolve()
    nearest = None
    for p in [cur] + list(cur.parents):
        if not (p / "AGENTS.md").is_file():
            continue
        if os.path.lexists(str(p / "_standards")) or os.path.lexists(str(p / ".git")):
            return p
        nearest = nearest or p
    if nearest is None:
        raise ReviewError(EXIT_USAGE, "no AGENTS.md found here or in any parent; run from inside a project")
    return nearest


def relative_to_root(root: Path, full: str) -> Optional[str]:
    """`full` (absolute, normalized) as a posix path under `root`, or None if it lies outside.

    Containment is lexical, so a symlink inside the project that points to scratch storage still
    counts as inside. The second candidate resolves only the directory part, so an absolute path
    written through a symlinked alias of the project is accepted too.
    """
    for cand in (full, os.path.join(os.path.realpath(os.path.dirname(full)), os.path.basename(full))):
        try:
            return Path(cand).relative_to(root).as_posix()
        except ValueError:
            pass
    return None


def resolve_artifacts(root: Path, paths: List[str]) -> List[str]:
    out = []
    for p in paths:
        full = os.path.abspath(os.path.join(os.getcwd(), p))
        if not os.path.exists(full):
            raise ReviewError(EXIT_USAGE, f"artifact not found: {p}")
        rel = relative_to_root(root, full)
        if rel is None:
            raise ReviewError(EXIT_USAGE, f"artifact outside project root: {p}")
        out.append(rel)
    return out


def git_state(root: Path) -> str:
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "none (not a git repo or no commits)"
    dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace").stdout.strip()
    return head + (" (dirty)" if dirty else "")


def now_str() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M")


# ---------- prompts ----------

def render_template(name: str, **values: str) -> str:
    if "INSTRUCTIONS" not in values:
        values["INSTRUCTIONS"] = (TEMPLATES / "instructions.md").read_text(encoding="utf-8").strip()
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    # One pass, so a value that itself contains "{{KEY}}" is never expanded again.
    text = re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: values.get(m.group(1), m.group(0)), text)
    return text.strip() + "\n"


def format_artifacts(arts: List[str]) -> str:
    return "\n".join(f"- {a}" for a in arts)


# ---------- running reviewers ----------

def reviewer_bin(reviewer: str) -> str:
    return os.environ.get(f"REVIEW_CMD_{reviewer.upper()}", reviewer)


def build_command(reviewer: str, root: Path, out_file: Path, session: Optional[str]) -> List[str]:
    if reviewer == "codex":
        cmd = [reviewer_bin("codex"), "exec"]
        if session:
            cmd += ["resume", "--skip-git-repo-check", "-c", 'sandbox_mode="read-only"']
        else:
            cmd += ["--skip-git-repo-check", "--sandbox", "read-only", "-C", str(root)]
        cmd += ["--output-schema", str(SCHEMA_PATH), "-o", str(out_file), "--json"]
        if session:
            cmd.append(session)
        return cmd + ["-"]
    cmd = [reviewer_bin("claude"), "-p", "--output-format", "json",
           "--json-schema", SCHEMA_PATH.read_text(encoding="utf-8"),
           "--tools", READ_ONLY_TOOLS, "--allowedTools", READ_ONLY_TOOLS,
           "--strict-mcp-config"]
    if session:
        cmd += ["--resume", session]
    return cmd


def codex_session_id(stdout: str) -> str:
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict):
            for key in ("thread_id", "session_id"):
                if ev.get(key):
                    return str(ev[key])
    return "unknown"


def claude_result(stdout: str) -> Optional[dict]:
    """The result object of `claude -p --output-format json` (a dict, or a list of events)."""
    try:
        obj = json.loads(stdout)
    except ValueError:
        return None
    if isinstance(obj, list):
        obj = next((e for e in reversed(obj) if isinstance(e, dict) and e.get("type") == "result"), {})
    return obj if isinstance(obj, dict) else None


def claude_payload(stdout: str) -> Tuple[str, str]:
    obj = claude_result(stdout)
    if obj is None:
        return stdout, "unknown"
    sid = str(obj.get("session_id") or "unknown")
    if obj.get("is_error"):
        raise ReviewError(EXIT_FAILED, f"claude reported an error: {str(obj.get('result'))[:500]}")
    if isinstance(obj.get("structured_output"), dict):
        return json.dumps(obj["structured_output"]), sid
    return str(obj.get("result", "")), sid


CODEX_DEFAULT_MODEL = "codex default (from ~/.codex/config.toml)"
TOML_MODEL_RE = re.compile(r"""^\s*model\s*=\s*(?:"([^"]+)"|'([^']+)')""")


def codex_config_model() -> Optional[str]:
    """Top-level `model = "..."` of $CODEX_HOME/config.toml (default ~/.codex), or None."""
    home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    try:
        with open(os.path.join(home, "config.toml"), encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return None
    for line in lines:
        if line.lstrip().startswith("["):  # first [table]: the rest is not top level
            break
        m = TOML_MODEL_RE.match(line)
        if m:
            return m.group(1) or m.group(2)
    return None


def reviewer_model(reviewer: str, stdout: str) -> str:
    """Model that produced the reply, as reported in the CLI's JSON output."""
    if reviewer == "claude":
        obj = claude_result(stdout) or {}
        usage = obj.get("modelUsage")
        if isinstance(usage, dict) and usage:
            return ", ".join(usage)
        return str(obj["model"]) if obj.get("model") else "unknown"
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        for cand in [ev] + [ev[k] for k in ("item", "msg", "payload") if isinstance(ev.get(k), dict)]:
            if isinstance(cand.get("model"), str) and cand["model"]:
                return cand["model"]
    configured = codex_config_model()
    return f"{configured} (from config)" if configured else CODEX_DEFAULT_MODEL


class Terminated(BaseException):
    """SIGTERM/SIGHUP arrived while a reviewer CLI was running."""

    def __init__(self, signum: int):
        super().__init__(signum)
        self.signum = signum


@contextlib.contextmanager
def terminate_on_signals():
    """Turn SIGTERM/SIGHUP into `Terminated`, so the caller can kill the reviewer CLI before exiting.

    A signal that is already ignored (e.g. SIGHUP under `nohup`) stays ignored, and the reviewer CLI inherits that.
    """
    # Not covered (millisecond windows): a signal arriving before run_reviewer has bound `proc`,
    # or inside its TimeoutExpired branch, while kill_and_reap runs, can leave the CLI's group running.
    signums = tuple(s for s in (signal.SIGTERM, signal.SIGHUP) if signal.getsignal(s) != signal.SIG_IGN)

    def handler(signum, frame):
        for s in signums:  # a second signal must not interrupt the cleanup
            signal.signal(s, signal.SIG_IGN)
        raise Terminated(signum)

    previous = [(s, signal.signal(s, handler)) for s in signums]
    try:
        yield
    finally:
        for s, old in previous:
            signal.signal(s, old)


def kill_and_reap(proc: subprocess.Popen) -> None:
    """SIGKILL the reviewer CLI's whole process group, then reap the CLI itself."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        # Already gone; macOS raises PermissionError for a group whose only member is an unreaped zombie.
        pass
    # wait(), not communicate(): a descendant that left the group may still hold the pipes.
    proc.wait()
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        if pipe is not None and not pipe.closed:
            try:
                pipe.close()
            except (OSError, ValueError):  # e.g. EPIPE while flushing to the dead CLI
                pass


def run_reviewer(reviewer: str, root: Path, prompt: str, timeout_min: float,
                 session: Optional[str] = None, info: Optional[dict] = None) -> Tuple[str, str]:
    """Run one reviewer call; returns (raw_reply, session_id).

    If `info` is given, `info["model"]` is set to the model that answered.
    """
    with tempfile.TemporaryDirectory() as td, terminate_on_signals():
        out_file = Path(td) / "last_message.txt"
        cmd = build_command(reviewer, root, out_file, session)
        try:
            # Own session/process group, so a timeout can kill the CLI's children too.
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                    errors="replace", cwd=str(root), start_new_session=True)
        except FileNotFoundError:
            raise ReviewError(EXIT_NOT_FOUND, f"reviewer CLI not found: {cmd[0]} (install it or check PATH)")
        except OSError as exc:
            raise ReviewError(EXIT_FAILED, f"could not run reviewer CLI {cmd[0]}: {exc}")
        try:
            stdout, stderr = proc.communicate(input=prompt, timeout=timeout_min * 60)
        except subprocess.TimeoutExpired:
            kill_and_reap(proc)
            raise ReviewError(EXIT_TIMEOUT, f"{reviewer} timed out after {timeout_min:g} min")
        except BaseException:  # Ctrl-C, SIGTERM/SIGHUP: never leave the CLI's process group running
            kill_and_reap(proc)
            raise
        if proc.returncode != 0:
            # claude reports some errors (e.g. not logged in) on stdout, not stderr
            detail = stderr.strip() or stdout.strip()
            tail = "\n".join(detail.splitlines()[-15:])
            raise ReviewError(EXIT_FAILED,
                              f"{reviewer} exited with code {proc.returncode} (not logged in? no network?)\n{tail}")
        if reviewer == "codex":
            raw = out_file.read_text(encoding="utf-8") if out_file.exists() else ""
            result = raw, session or codex_session_id(stdout)
        else:
            raw, sid = claude_payload(stdout)
            result = raw, sid if sid != "unknown" else (session or sid)
        if info is not None:
            info["model"] = reviewer_model(reviewer, stdout)
        return result


# ---------- parsing and rendering ----------

def validate_review(d) -> List[str]:
    if not isinstance(d, dict):
        return ["top level is not an object"]
    problems = []
    if d.get("verdict") not in VERDICTS:
        problems.append(f"bad verdict: {d.get('verdict')!r}")
    for key in ("summary", "independent_approach"):
        if not isinstance(d.get(key), str):
            problems.append(f"{key} must be a string")
    for key in ("open_questions", "resolved_ids"):
        v = d.get(key)
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            problems.append(f"{key} must be a list of strings")
    findings = d.get("findings")
    if not isinstance(findings, list):
        problems.append("findings must be a list")
        return problems
    seen = set()
    for i, f in enumerate(findings):
        if not isinstance(f, dict) or any(not isinstance(f.get(k), str) for k in FINDING_KEYS):
            problems.append(f"finding {i} is missing string fields")
            continue
        if not f["id"].strip():
            problems.append(f"finding {i} has an empty id")
        elif f["id"] in seen:
            problems.append(f"duplicate finding id: {f['id']}")
        seen.add(f["id"])
        if f["severity"] not in SEVERITIES:
            problems.append(f"finding {f['id']}: bad severity {f['severity']!r}")
        if f["confidence"] not in CONFIDENCES:
            problems.append(f"finding {f['id']}: bad confidence {f['confidence']!r}")
    return problems


def parse_review(raw: str) -> dict:
    text = raw.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S)
    if m:
        text = m.group(1)
    data = json.loads(text)
    problems = validate_review(data)
    if problems:
        raise ValueError("; ".join(problems))
    return data


def render_review(d: dict) -> str:
    lines = [f"**Verdict:** {d['verdict']}", "", d["summary"].strip(), ""]
    if d["independent_approach"].strip():
        lines += ["### Independent approach (blind-first)", "", d["independent_approach"].strip(), ""]
    if d["resolved_ids"]:
        lines += ["**Resolved:** " + ", ".join(d["resolved_ids"]), ""]
    lines += ["### Findings", ""]
    if not d["findings"]:
        lines += ["None.", ""]
    for f in d["findings"]:
        lines += [f"#### {f['id']} — {f['severity']} (confidence: {f['confidence']})",
                  f"- Location: {f['location']}", f"- Claim: {f['claim']}",
                  f"- Evidence: {f['evidence']}", f"- Suggestion: {f['suggestion']}", ""]
    lines += ["### Open questions", ""]
    lines += [f"- {q}" for q in d["open_questions"]] or ["None."]
    return "\n".join(lines) + "\n"


def header_block(meta: dict) -> str:
    arts = ", ".join(f"`{a}`" for a in meta["artifacts"])
    rows = [f"- Date: {meta['date']}", f"- Reviewer: {meta['reviewer']}", f"- Model: {meta['model']}",
            f"- Session: {meta['session']}", f"- Commit: {meta['commit']}", f"- Artifacts: {arts}"]
    if "question" in meta:
        rows.append(f"- Question: {' '.join(meta['question'].split())}")
    if "blind_first" in meta:
        rows.append("- Blind-first: " + ("yes (stage-1 blindness is enforced by instruction, not by the sandbox)"
                                         if meta["blind_first"] else "no"))
    rows.append(f"- Status: {meta['status']}")
    return "\n".join(rows)


def prompt_blocks(prompts: List[Tuple[str, str]], level: str) -> List[str]:
    out = []
    for label, text in prompts:
        out += [f"{level} Prompt: {label}", "", "````text", text.strip(), "````", ""]
    return out


def review_body(data: Optional[dict], raw: str, approach: str = "") -> List[str]:
    if data is None:
        lines = []
        if approach:  # blind-first stage 1 succeeded even though the final reply did not parse
            lines += ["### Independent approach (blind-first)", "", approach, ""]
        return lines + ["Reviewer output did not match the schema (status: parse_failed). Raw output:",
                        "", "````text", raw.strip(), "````", ""]
    return [render_review(data)]


def record_write_error(raw: str, exc: OSError) -> ReviewError:
    """The reviewer already answered, so keep its raw reply in a temp file when the record cannot be written."""
    try:
        fd, path = tempfile.mkstemp(prefix="review-raw-", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(raw)
    except OSError as exc2:
        return ReviewError(EXIT_FAILED, f"could not write the review record: {exc}\n"
                                        f"the raw reply could not be saved either: {exc2}")
    return ReviewError(EXIT_FAILED, f"could not write the review record: {exc}\nraw reply saved to {path}")


AUTHOR_COMMENT = "<!-- For each finding: accept | reject — reason — action taken. -->"


def author_response_stub(findings: List[dict], heading: str = "## Author response") -> List[str]:
    return [heading, "", AUTHOR_COMMENT, ""] + [f"- {f['id']}: " for f in findings] + [""]


# ---------- commands ----------

def new_review(args) -> int:
    root = find_project_root(Path.cwd())
    if not NAME_RE.match(args.name):
        raise ReviewError(EXIT_USAGE, "--name must be lowercase words joined by '-', e.g. lr-sweep-plan")
    if not args.question.strip():
        raise ReviewError(EXIT_USAGE, "--question must not be empty")
    arts = resolve_artifacts(root, args.artifact)
    md_path = root / "reviews" / f"{_dt.date.today().isoformat()}_{args.name}.md"
    json_path = md_path.with_suffix(".json")
    if md_path.exists() or json_path.exists():
        raise ReviewError(EXIT_USAGE, f"reviews/{md_path.name} already exists; choose another --name or use --resume")

    info: dict = {}
    prompts, raw, session, approach = run_stages(args, root, arts, info)

    meta = {"date": now_str(), "reviewer": args.reviewer, "model": info.get("model", "unknown"),
            "session": session, "commit": git_state(root), "artifacts": arts,
            "question": args.question, "blind_first": bool(args.blind_first), "status": "ok"}
    try:
        data = parse_review(raw)
    except ValueError as exc:
        data = None
        meta["status"] = "parse_failed"
        print(f"review.py: reviewer output did not match the schema: {exc}", file=sys.stderr)
    # The reviewer's own approach from call 1 (before it saw the artifacts) always wins over
    # whatever stage 2 repeats; it is also kept when stage 2 did not parse.
    approach = approach.strip()
    if data is not None and approach:
        data["independent_approach"] = approach

    parts = [f"# Review: {args.name}", "", header_block(meta), "", "## Prompt", ""]
    parts += prompt_blocks(prompts, "###")
    parts += ["## Review", ""] + review_body(data, raw, approach)
    if data is not None:
        parts += author_response_stub(data["findings"])
    try:
        md_path.parent.mkdir(exist_ok=True)
        md_path.write_text("\n".join(parts), encoding="utf-8")
        try:
            json_path.write_text(json.dumps({"meta": meta, "review": data,
                                             "raw": raw if data is None else None,
                                             "independent_approach": approach,
                                             "rereviews": []}, indent=2) + "\n", encoding="utf-8")
        except OSError:
            try:  # no half-written pair: a leftover .md would block rerunning the same --name
                md_path.unlink()
            except OSError:
                pass
            raise
    except OSError as exc:
        raise record_write_error(raw, exc)
    print(f"wrote reviews/{md_path.name}")
    return EXIT_PARSE if data is None else 0


def run_stages(args, root: Path, arts: List[str],
               info: Optional[dict] = None) -> Tuple[List[Tuple[str, str]], str, str, str]:
    """Run the reviewer; returns (prompts, raw_reply, session_id, independent_approach).

    `info` is passed through to every run_reviewer call (it receives info["model"]).
    """
    art_list = format_artifacts(arts)
    if not args.blind_first:
        prompt = render_template("review.md", QUESTION=args.question, ARTIFACTS=art_list)
        raw, session = run_reviewer(args.reviewer, root, prompt, args.timeout, info=info)
        return [("review", prompt)], raw, session, ""
    p1 = render_template("blind_stage1.md", QUESTION=args.question, ARTIFACTS=art_list)
    raw1, session = run_reviewer(args.reviewer, root, p1, args.timeout, info=info)
    if session == "unknown":
        raise ReviewError(EXIT_FAILED, "cannot continue blind-first review: reviewer returned no session id")
    try:
        approach = parse_review(raw1)["independent_approach"].strip()
    except ValueError:
        approach = raw1.strip()
    p2 = render_template("blind_stage2.md", QUESTION=args.question, ARTIFACTS=art_list)
    raw, session = run_reviewer(args.reviewer, root, p2, args.timeout, session=session, info=info)
    return [("stage 1 (blind)", p1), ("stage 2 (artifacts)", p2)], raw, session, approach


def record_field(text: str, key: str, last: bool = False) -> Optional[str]:
    matches = re.findall(rf"^- {re.escape(key)}: (.+)$", text, re.M)
    if not matches:
        return None
    return (matches[-1] if last else matches[0]).strip()


def record_section(text: str, heading: str, last: bool = False) -> str:
    """Body of the `## ` section whose heading line starts with `heading` (first such section, or the last)."""
    bodies = re.findall(rf"^{re.escape(heading)}[^\n]*(?:\n|\Z)(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not bodies:
        return ""
    return (bodies[-1] if last else bodies[0]).strip()


def latest_author_response(text: str) -> str:
    """The newest `## Author response...` section; "" if the author has not answered anything in it."""
    body = record_section(text, "## Author response", last=True)
    answered = re.sub(r"<!--.*?-->", "", body, flags=re.S)  # the template comment
    answered = re.sub(r"^[ \t]*-[ \t]+[^\n:]+:[ \t]*$", "", answered, flags=re.M)  # empty `- F1: ` stubs
    return body if answered.strip() else ""


def load_sidecar(json_path: Path) -> dict:
    try:
        record = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReviewError(EXIT_USAGE, f"cannot use {json_path.name}: {exc}; restore it before resuming")
    if not isinstance(record, dict) or not isinstance(record.get("rereviews"), list):
        raise ReviewError(EXIT_USAGE, f"{json_path.name} has no 'rereviews' list; restore it before resuming")
    return record


def resume_review(args) -> int:
    root = find_project_root(Path.cwd())
    md_path = Path(args.resume)
    md_path = (md_path if md_path.is_absolute() else Path.cwd() / md_path).resolve()
    if not md_path.is_file():
        raise ReviewError(EXIT_USAGE, f"review record not found: {args.resume}")
    text = md_path.read_text(encoding="utf-8")
    reviewer = record_field(text, "Reviewer")
    session = record_field(text, "Session", last=True)
    if reviewer not in ("codex", "claude"):
        raise ReviewError(EXIT_USAGE, f"cannot read reviewer from {md_path.name}")
    if args.reviewer and args.reviewer != reviewer:
        raise ReviewError(EXIT_USAGE, f"record was made by {reviewer}; resume must use the same reviewer")
    if not session or session == "unknown":
        raise ReviewError(EXIT_USAGE, f"{md_path.name} has no resumable session id")
    # Everything that can fail is checked before the reviewer is called, so a failed resume appends nothing.
    json_path = md_path.with_suffix(".json")
    record = load_sidecar(json_path)
    if args.artifact:
        arts = resolve_artifacts(root, args.artifact)  # paths as typed, relative to the cwd
    else:  # recorded paths are relative to the project root, wherever we run from
        recorded = re.findall(r"`([^`]+)`", record_field(text, "Artifacts", last=True) or "")
        if not recorded:
            raise ReviewError(EXIT_USAGE, f"cannot read artifacts from record {md_path.name}; pass --artifact")
        arts = resolve_artifacts(root, [str(root / a) for a in recorded])
    response = latest_author_response(text) or "(no author response recorded)"

    prompt = render_template("rereview.md", ARTIFACTS=format_artifacts(arts), AUTHOR_RESPONSE=response)
    info: dict = {}
    raw, new_session = run_reviewer(reviewer, root, prompt, args.timeout, session=session, info=info)
    meta = {"date": now_str(), "reviewer": reviewer, "model": info.get("model", "unknown"),
            "session": new_session, "commit": git_state(root), "artifacts": arts, "status": "ok"}
    try:
        data = parse_review(raw)
    except ValueError as exc:
        data = None
        meta["status"] = "parse_failed"
        print(f"review.py: reviewer output did not match the schema: {exc}", file=sys.stderr)

    round_no = len(record["rereviews"]) + 2  # round 1 is the original review
    parts = ["", f"## Re-review — {meta['date']}", "", header_block(meta), ""]
    parts += prompt_blocks([("re-review", prompt)], "###")
    parts += review_body(data, raw)
    if data is not None and data["findings"]:
        parts += author_response_stub(data["findings"], f"## Author response (round {round_no})")
    try:
        record["rereviews"].append({"meta": meta, "review": data, "raw": raw if data is None else None})
        # The .json first: round numbers come from it, so they stay in step if the .md append fails.
        json_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        with md_path.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(parts))
    except OSError as exc:
        raise record_write_error(raw, exc)
    print(f"appended re-review to {md_path.name}")
    return EXIT_PARSE if data is None else 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="review.py",
                                 description="Independent cross-model review. See REVIEWER.md.")
    ap.add_argument("--reviewer", choices=["codex", "claude"], help="model CLI that reviews")
    ap.add_argument("--name", help="record name: lowercase words joined by '-'")
    ap.add_argument("--artifact", action="append", default=[], help="file to review (repeatable)")
    ap.add_argument("--question", help="what to review; never the expected answer")
    ap.add_argument("--blind-first", action="store_true",
                    help="reviewer drafts its own approach before seeing the artifacts")
    ap.add_argument("--resume", metavar="RECORD", help="re-review: path to an existing reviews/*.md")
    ap.add_argument("--timeout", type=float, default=15.0, metavar="MIN",
                    help="minutes per reviewer call (default 15)")
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    if sys.version_info < (3, 8):  # first, so an old interpreter gets a clear message
        print(f"review.py: Python 3.8+ required (found {sys.version_info[0]}.{sys.version_info[1]}); "
              "activate a newer environment", file=sys.stderr)
        return EXIT_USAGE
    args = build_parser().parse_args(argv)
    try:
        if not args.timeout > 0:
            raise ReviewError(EXIT_USAGE, "--timeout must be greater than 0")
        if args.resume:
            if args.blind_first or args.name:
                raise ReviewError(EXIT_USAGE, "--resume cannot be combined with --blind-first or --name")
            return resume_review(args)
        missing = [flag for flag, val in (("--reviewer", args.reviewer), ("--name", args.name),
                                          ("--artifact", args.artifact), ("--question", args.question))
                   if not val]
        if missing:
            raise ReviewError(EXIT_USAGE, "missing required: " + ", ".join(missing))
        return new_review(args)
    except ReviewError as exc:
        print(f"review.py: {exc}", file=sys.stderr)
        return exc.code
    except KeyboardInterrupt:  # run_reviewer has already killed the CLI's process group
        print("review.py: interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED
    except Terminated as exc:  # run_reviewer has already killed the CLI's process group
        print(f"review.py: terminated by signal {signal.Signals(exc.signum).name}", file=sys.stderr)
        return 128 + exc.signum


if __name__ == "__main__":
    sys.exit(main())
