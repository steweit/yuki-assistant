"""Read-only publication preflight. No file contents or credentials are printed."""
import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Heuristics only. Keep the report private until findings are reviewed.
PATTERNS = {
    "known token format": re.compile(r"(?:gh[pousr]_|github_pat_|hf_|tvly-|sk-(?:proj-)?)[A-Za-z0-9_-]{20,}"),
    "AWS access key format": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "private key": re.compile("-" * 5 + r"BEGIN (?:[A-Z]+ )?PRIVATE KEY" + "-" * 5),
    "embedded URL credentials": re.compile(r"https?://[^\s/@:]+:[^\s/@]+@"),
    "personal macOS path": re.compile(r"/Users/(?!NOME_UTENTE(?:/|\b)|YOUR_USER(?:/|\b)|Shared(?:/|\b))[A-Za-z0-9._-]+", re.I),
    "email address": re.compile(r"[A-Za-z0-9_.+%-]+@(?!users\.noreply\.github\.com\b|example\.(?:com|org|net)\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}", re.I),
}

def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], stderr=subprocess.PIPE)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--needle", action="append", default=[], help="Optional private identifier to look for (not printed).")
    args = parser.parse_args()
    patterns = dict(PATTERNS)
    for i, needle in enumerate(args.needle, 1):
        if needle:
            patterns[f"private identifier {i}"] = re.compile(re.escape(needle), re.I)
    try:
        # Scan all locally known refs, including remote tracking branches and tags.
        commits = git("rev-list", "--all").decode().splitlines()
        if not commits:
            raise RuntimeError("No commits found.")
        cache = {}
        findings = set()
        for commit in commits:
            short = commit[:10]
            tree = git("ls-tree", "-r", "-z", commit).split(b"\0")
            entries = {}
            for entry in tree:
                if not entry:
                    continue
                meta, name = entry.split(b"\t", 1)
                mode, kind, oid = meta.decode().split()
                name = name.decode("utf-8", errors="replace")
                entries[name] = (mode, kind, oid)
            if "SOURCE_FILES.txt" not in entries:
                findings.add((short, "SOURCE_FILES.txt", "manifest missing"))
                continue
            manifest = git("show", f"{commit}:SOURCE_FILES.txt").decode("utf-8").splitlines()
            for name in set(entries).symmetric_difference(manifest):
                findings.add((short, name, "manifest mismatch"))
            for name, (mode, kind, oid) in entries.items():
                if kind != "blob" or mode not in ("100644", "100755"):
                    findings.add((short, name, "unexpected file type"))
                    continue
                if name.startswith(("data/", ".venv/", ".git/")) or name.endswith((".db", ".sqlite", ".sqlite3", ".pem", ".key", ".wav", ".zip", ".csv", ".env", ".log")):
                    findings.add((short, name, "private-data file type/path"))
                if oid not in cache:
                    raw = git("cat-file", "blob", oid)
                    if len(raw) > 5_000_000:
                        cache[oid] = ("large file; review manually",)
                    else:
                        try:
                            source = raw.decode("utf-8")
                        except UnicodeDecodeError:
                            cache[oid] = ("binary",)
                        else:
                            cache[oid] = tuple(label for label, pattern in patterns.items() if pattern.search(source))
                for label in cache[oid]:
                    findings.add((short, name, label))
            emails = git("show", "-s", "--format=%ae%n%ce", commit).decode().splitlines()
            if any(not (email.endswith("@users.noreply.github.com") or email == "noreply" + "@github.com") for email in emails):
                findings.add((short, "(commit metadata)", "non-GitHub-noreply author or committer email"))
            # Commit message may also contain secrets.
            message = git("show", "-s", "--format=%B", commit).decode(errors="replace")
            for label, pattern in patterns.items():
                if pattern.search(message):
                    findings.add((short, "(commit message)", label))
        print(f"Commits checked: {len(commits)}; unique blobs: {len(cache)}")
        print("Review findings locally; no matched text is printed.")
        for short, name, label in sorted(findings):
            print(f"REVIEW {short} | {name} | {label}")
        print(f"Findings: {len(findings)}")
        print("PASS (heuristic only)" if not findings else "REVIEW REQUIRED — do not make public yet.")
        return 2 if findings else 0
    except (OSError, RuntimeError, subprocess.SubprocessError, UnicodeError) as exc:
        print(f"Audit could not complete: {type(exc).__name__}. Keep repository private.", file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
