"""Screen every reachable snapshot of an explicit proposed Git ref."""
import argparse
from pathlib import PurePosixPath
import re
import subprocess
import sys

PATTERNS = {
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "GitHub token": r"(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{25,})",
    "API token": r"\b(?:sk-[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16}|xox[baprs]-[A-Za-z0-9-]{15,})\b",
    "credential assignment": r'''(?im)\b(?:password|client_secret|api_key|access_token)\s*["']?\s*[:=]\s*["'][^"'\s]{8,}''',
    "personal email": r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
    "local user path": r"(?i)(?:[A-Z]:[\\/]+Users[\\/]+|/h[o]me/|/U[s]ers/)",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo")
    parser.add_argument("ref", help="Explicit proposed branch or commit")
    parser.add_argument("--allow", action="append", required=True, help="Exact reviewed path; repeat as needed")
    args = parser.parse_args()

    def git(*arguments):
        return subprocess.check_output(["git", "-C", args.repo, *arguments])

    head = git("rev-parse", "--verify", "--end-of-options", args.ref + "^{commit}").decode().strip()
    commits = git("rev-list", head).splitlines()
    seen = set()
    findings = set()
    for commit in commits:
        details = git("show", "-s", "--format=%B", commit.decode()).decode("utf-8", errors="replace")
        for label, rule in PATTERNS.items():
            if re.search(rule, details, re.IGNORECASE):
                findings.add((label, "[commit message]"))
        addresses = git("show", "-s", "--format=%ae%n%ce", commit.decode()).decode().splitlines()
        if any(not address.lower().endswith(("@users.noreply.github.com", "@example.invalid"))
               and address for address in addresses):
            findings.add(("non-noreply author or committer address", "[commit metadata]"))
        for row in git("ls-tree", "-rz", commit.decode()).split(b"\0"):
            if not row:
                continue
            meta, raw_path = row.split(b"\t", 1)
            mode, kind, oid = meta.split()
            path = raw_path.decode("utf-8", errors="replace")
            key = (mode, oid, path)
            if key in seen:
                continue
            seen.add(key)
            if path not in args.allow or path != PurePosixPath(path).as_posix():
                findings.add(("unapproved path", path))
                continue
            if mode not in (b"100644", b"100755") or kind != b"blob":
                findings.add(("unsupported Git entry", path))
                continue
            if int(git("cat-file", "-s", oid.decode())) > 262144:
                findings.add(("oversized blob", path))
                continue
            try:
                contents = git("cat-file", "blob", oid.decode()).decode("utf-8")
            except UnicodeDecodeError:
                findings.add(("non-UTF-8 blob", path))
                continue
            if "\x00" in contents:
                findings.add(("binary data", path))
            for label, rule in PATTERNS.items():
                if re.search(rule, contents, re.IGNORECASE):
                    findings.add((label, path))
    print(f"Reviewed {len(commits)} reachable commit(s) and {len(seen)} tree entries.")
    for label, path in sorted(findings):
        print(f"BLOCKED: {label}: {path if path in args.allow or path.startswith("[commit ") else '[unapproved path withheld]'}")
    return bool(findings)


if __name__ == "__main__":
    sys.exit(main())



