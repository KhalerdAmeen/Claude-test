#!/usr/bin/env python3
"""
changelog.py — Generate a Markdown changelog from conventional commits.

Usage:
  changelog.py [--from REF] [--to REF] [--version VERSION]
               [--output FILE] [--append] [--repo PATH] [--include-all]

Conventional commit types recognized:
  feat, fix, perf, revert, docs, style, refactor, test, build, ci, chore
"""

import argparse
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

# ── Types ────────────────────────────────────────────────────────────────────

TYPE_LABELS = {
    "feat":     "Features",
    "fix":      "Bug Fixes",
    "perf":     "Performance",
    "revert":   "Reverts",
    "docs":     "Documentation",
    "style":    "Styles",
    "refactor": "Refactoring",
    "test":     "Tests",
    "build":    "Build System",
    "ci":       "CI / CD",
    "chore":    "Chores",
}

# Order in which sections appear in the output
SECTION_ORDER = [
    "feat", "fix", "perf", "revert",
    "docs", "style", "refactor", "test", "build", "ci", "chore",
]

# Conventional commit pattern:
#   type(optional scope)!: description
COMMIT_RE = re.compile(
    r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]+)\))?(?P<breaking>!)?\s*:\s*(?P<desc>.+)$",
    re.IGNORECASE,
)

# ── Git helpers ───────────────────────────────────────────────────────────────

def run_git(args: list[str], repo: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo)] + args,
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        sys.exit(f"git error: {result.stderr.strip()}")
    return result.stdout.strip()


def latest_tag(repo: Path) -> str | None:
    out = subprocess.run(
        ["git", "-C", str(repo), "describe", "--tags", "--abbrev=0"],
        capture_output=True, text=True,
    )
    return out.stdout.strip() if out.returncode == 0 else None


def get_commits(from_ref: str | None, to_ref: str, repo: Path) -> list[dict]:
    """Return list of {hash, subject, body} dicts."""
    rev_range = f"{from_ref}..{to_ref}" if from_ref else to_ref
    # Use a safe delimiter that won't appear in commit messages
    delimiter = "\x00COMMIT\x00"
    fmt = f"%H\x1f%s\x1f%b{delimiter}"
    raw = run_git(["log", f"--format={fmt}", rev_range], repo)
    commits = []
    for chunk in raw.split(delimiter):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = chunk.split("\x1f", 2)
        commits.append({
            "hash":    parts[0].strip() if len(parts) > 0 else "",
            "subject": parts[1].strip() if len(parts) > 1 else "",
            "body":    parts[2].strip() if len(parts) > 2 else "",
        })
    return commits


# ── Parsing ───────────────────────────────────────────────────────────────────

def parse_commit(commit: dict) -> dict | None:
    """Parse a conventional commit. Returns None if not conventional."""
    m = COMMIT_RE.match(commit["subject"])
    if not m or m.group("type").lower() not in TYPE_LABELS:
        return None

    breaking = bool(m.group("breaking")) or "BREAKING CHANGE" in commit["body"]
    return {
        "type":     m.group("type").lower(),
        "scope":    m.group("scope"),
        "desc":     m.group("desc").strip(),
        "breaking": breaking,
        "hash":     commit["hash"][:8],
    }


# ── Rendering ─────────────────────────────────────────────────────────────────

def render_entry(parsed: dict) -> str:
    scope = f"**{parsed['scope']}:** " if parsed["scope"] else ""
    breaking = " ⚠ BREAKING CHANGE" if parsed["breaking"] else ""
    return f"- {scope}{parsed['desc']} (`{parsed['hash']}`){breaking}"


def render_changelog(
    version: str,
    sections: dict[str, list[str]],
    breaking_notes: list[str],
    release_date: str,
) -> str:
    lines = [f"## [{version}] — {release_date}", ""]

    if breaking_notes:
        lines += ["### ⚠ Breaking Changes", ""]
        lines += [f"- {note}" for note in breaking_notes]
        lines += [""]

    for ctype in SECTION_ORDER:
        entries = sections.get(ctype, [])
        if not entries:
            continue
        label = TYPE_LABELS.get(ctype, ctype.title())
        lines += [f"### {label}", ""]
        lines += entries
        lines += [""]

    return "\n".join(lines).rstrip() + "\n"


# ── Main ──────────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Generate a Markdown changelog from conventional commits.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--from", dest="from_ref", metavar="REF",
                   help="Start of commit range (default: last git tag)")
    p.add_argument("--to", dest="to_ref", metavar="REF", default="HEAD",
                   help="End of commit range (default: HEAD)")
    p.add_argument("--version", metavar="VERSION", default="Unreleased",
                   help="Version label for this release (default: Unreleased)")
    p.add_argument("--output", metavar="FILE",
                   help="Write output to FILE instead of stdout")
    p.add_argument("--append", action="store_true",
                   help="Prepend to existing FILE rather than overwriting")
    p.add_argument("--repo", metavar="PATH", default=".",
                   help="Path to git repository (default: current directory)")
    p.add_argument("--include-all", action="store_true",
                   help="Include non-conventional commits under 'Other'")
    return p


def main() -> None:
    args = build_parser().parse_args()
    repo = Path(args.repo).resolve()

    from_ref = args.from_ref
    if from_ref is None:
        from_ref = latest_tag(repo)
        if from_ref:
            print(f"Using last tag as base: {from_ref}", file=sys.stderr)
        else:
            print("No tags found; including all commits.", file=sys.stderr)

    commits = get_commits(from_ref, args.to_ref, repo)
    if not commits:
        sys.exit("No commits found in the specified range.")

    sections: dict[str, list[str]] = defaultdict(list)
    breaking_notes: list[str] = []
    other: list[str] = []

    for commit in commits:
        parsed = parse_commit(commit)
        if parsed:
            entry = render_entry(parsed)
            sections[parsed["type"]].append(entry)
            if parsed["breaking"]:
                breaking_notes.append(f"{parsed['desc']} (`{parsed['hash']}`)")
        elif args.include_all:
            short = commit["hash"][:8]
            other.append(f"- {commit['subject']} (`{short}`)")

    if args.include_all and other:
        sections["other"] = other
        if "other" not in SECTION_ORDER:
            SECTION_ORDER.append("other")
        TYPE_LABELS["other"] = "Other"

    release_date = date.today().isoformat()
    output = render_changelog(args.version, sections, breaking_notes, release_date)

    if not args.output:
        print(output, end="")
        return

    out_path = Path(args.output)
    if args.append and out_path.exists():
        existing = out_path.read_text()
        # Insert after the first line if it looks like a top-level heading
        if existing.startswith("# "):
            first_newline = existing.index("\n") + 1
            content = existing[:first_newline] + "\n" + output + "\n" + existing[first_newline:]
        else:
            content = output + "\n" + existing
        out_path.write_text(content)
    else:
        out_path.write_text(output)

    print(f"Wrote changelog to {out_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
