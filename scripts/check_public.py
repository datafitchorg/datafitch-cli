#!/usr/bin/env python3
"""
Checks that nothing private is about to be published in this public repository.

Runs in CI on every push and pull request, and as a pre-commit hook. It fails on:

- credentials: DataFitch API keys (dfk_...), private key blocks, and the token formats of common
  services (GitHub, AWS, Slack, Google, Stripe, PyPI);
- addresses that only make sense inside a company network: private IPv4 ranges and host names under
  .local, .internal, .lan, .corp or .intranet;
- personal details: e-mail addresses (example domains and GitHub's noreply addresses aside), and
  home-folder paths such as /Users/<name>/ or C:\\Users\\<name>\\, which carry a user name.

Names that must not appear but would themselves be private to list here (internal project or host
names) go in a deny-list file kept outside the repository: one regular expression per line, read
from the file named by $PUBLIC_DENYLIST_FILE. Maintainers keep theirs locally; CI reads it from a
repository secret. See CONTRIBUTING.md.

Usage: python scripts/check_public.py [paths...]   (default: every file git tracks or would add)
Exit code 0 when clean, 1 with a list of findings otherwise. A finding can be allowed on purpose by
putting ``public-ok`` in a comment on the same line, with the reason.
"""
import os
import re
import subprocess
import sys

RULES = [
    ("DataFitch API key", r"\bdfk_[A-Za-z0-9]{10}_[A-Za-z0-9]{40}\b"),
    ("private key", r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY"),
    ("GitHub token", r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b|\bgithub_pat_[A-Za-z0-9_]{60,}\b"),
    ("AWS access key", r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    ("Slack token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    ("Google API key", r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ("Stripe key", r"\b(?:sk|rk)_live_[A-Za-z0-9]{16,}"),
    ("PyPI token", r"\bpypi-[A-Za-z0-9_-]{50,}"),
    ("private IPv4 address", r"\b(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}\b"),
    ("internal host name", r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:local|internal|lan|corp|intranet)\b(?!\.)"),
    ("home folder path",
     r"/Users/(?!<|\$|name\b|you\b)[A-Za-z0-9._-]+/"
     r"|/home/(?!<|\$|name\b|you\b|runner\b)[A-Za-z0-9._-]+/"
     r"|[A-Z]:\\\\?Users\\\\?(?!<|%)[A-Za-z0-9._-]+"),
    ("e-mail address", r"\b[A-Za-z0-9._%+-]+@(?!example\.(?:com|org|net)\b|users\.noreply\.github\.com\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
]

SKIP_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".ico", ".whl", ".gz", ".zip")
ALLOW_MARK = "public-ok"


def tracked_files():
    """Files git tracks plus untracked ones it would add (not ignored)."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],  # noqa: S607 (git from PATH, fixed arguments)
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
        ).stdout
        return [p for p in out.decode("utf-8").split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        found = []
        for root, dirs, files in os.walk("."):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("__pycache__", "build", "dist") and not d.endswith(".egg-info")]
            found.extend(os.path.relpath(os.path.join(root, f)) for f in files)
        return found


def load_denylist():
    path = os.environ.get("PUBLIC_DENYLIST_FILE")
    if not path:
        return []
    with open(path, encoding="utf-8") as f:
        lines = [line.strip() for line in f if line.strip() and not line.startswith("#")]
    # Reported without the pattern itself, which is what the list exists to keep private.
    return [("name on the private deny-list (#%d)" % (i + 1), line) for i, line in enumerate(lines)]


def scan(paths, rules):
    compiled = [(label, re.compile(pattern, re.IGNORECASE if "deny-list" in label else 0)) for label, pattern in rules]
    findings = []
    for path in paths:
        if path.endswith(SKIP_SUFFIXES) or not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.read().splitlines()
        except UnicodeDecodeError:
            findings.append((path, 0, "binary file", "binary files do not belong in this repository"))
            continue
        for number, line in enumerate(lines, start=1):
            if ALLOW_MARK in line:
                continue
            for label, rx in compiled:
                m = rx.search(line)
                if m:
                    shown = "(hidden)" if "deny-list" in label or "key" in label or "token" in label else m.group(0)
                    findings.append((path, number, label, shown))
    return findings


def main(argv):
    paths = argv or tracked_files()
    findings = scan(paths, RULES + load_denylist())
    for path, line, label, text in findings:
        print("%s:%d: %s: %s" % (path, line, label, text))
    if findings:
        print("\n%d finding(s). Remove them, or mark a deliberate one with '%s' and the reason." % (len(findings), ALLOW_MARK))
        return 1
    print("No private details found in %d file(s)." % len(paths))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
