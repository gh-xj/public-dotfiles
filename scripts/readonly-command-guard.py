#!/usr/bin/env python3
"""Allow a command only if its argv matches a narrow read-only allowlist.

Usage: readonly-command-guard.py [--config FILE] [--json] COMMAND...
       readonly-command-guard.py --self-test

COMMAND is one string (split like a shell would) or the argv words after `--`;
with --json it is one JSON array of strings. Exit 0 allowed, 2 blocked (with a
short reason on stderr), 1 for a failed --self-test.

This is a conservative token-level policy check, not a shell parser or a
sandbox. Unknown executables are blocked unless allowlisted, and any token with
shell composition or redirection (; & | < > ` $( parentheses, newline) is
blocked. Executables match by exact first token, never by basename.

--config FILE (or READONLY_GUARD_CONFIG) replaces the default allowlist:
  {"allow": {"git": {"subcommands": ["status"], "deny_flags": ["--output"]},
             "python3": {"scripts": ["tools/report.py"]}}}
`subcommands` limits the first argument, `scripts` limits it to named scripts,
`deny_flags` blocks an exact flag, a `--flag=value` form, or (for one letter such
as -i) any short-flag cluster containing it. Keep the allowlist narrow and
review every addition.
"""
import json
import os
import re
import shlex
import sys

FORBIDDEN = re.compile(r"[;&|<>`()\n]|\$\(")
DEFAULT = {
    "git": {"subcommands": ["status", "log", "show", "diff", "ls-files", "rev-parse"], "deny_flags": ["--output"]},
    "ls": {}, "cat": {}, "head": {}, "tail": {}, "wc": {}, "grep": {},
    "rg": {"deny_flags": ["--pre", "--pre-glob"]},
    "find": {"deny_flags": ["-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprintf", "-fls"]},
    "sed": {"deny_flags": ["-i", "--in-place"]},
    "python3": {"scripts": []},
}
HARD_DENY = (("git", "commit"), ("git", "branch", "-D"))


def denied(arg, flag):
    if len(flag) == 2 and flag[0] == "-" and flag[1] != "-":
        return re.fullmatch(r"-[A-Za-z]*" + re.escape(flag[1]) + r"[A-Za-z0-9.]*", arg) is not None
    return arg == flag or arg.startswith(flag + "=")


def check(argv, allow=DEFAULT):
    """(allowed, reason)."""
    if not argv or not all(isinstance(word, str) for word in argv) or not argv[0]:
        return False, "empty command"
    for word in argv:
        if FORBIDDEN.search(word):
            return False, f"shell composition or redirection in {word!r}"
    for prefix in HARD_DENY:
        if tuple(argv[:len(prefix)]) == prefix:
            return False, f"{' '.join(prefix)} writes"
    rule = allow.get(argv[0])
    if rule is None:
        return False, f"{argv[0]} is not allowlisted"
    args = argv[1:]
    if "subcommands" in rule and (not args or args[0] not in rule["subcommands"]):
        return False, f"{argv[0]} subcommand is not allowlisted"
    if "scripts" in rule and (not args or args[0] not in rule["scripts"]):
        return False, f"{argv[0]} may only run an allowlisted script"
    for arg in args:
        for flag in rule.get("deny_flags", []):
            if denied(arg, flag):
                return False, f"{flag} can write or run commands"
    return True, "read-only"


CASES = (
    (["git", "status"], True), (["git", "log", "-n", "3"], True), (["ls", "-la"], True),
    (["find", ".", "-name", "x"], True), (["sed", "-n", "s/a/i/p", "f"], True), (["rg", "needle", "src"], True),
    (["find", ".", "-delete"], False), (["find", ".", "-exec", "rm", "{}", "+"], False),
    (["sed", "-i", "s/a/b/", "f"], False), (["sed", "-ni", "p", "f"], False), (["sed", "--in-place=.b", "p", "f"], False),
    (["git", "commit", "-m", "x"], False), (["git", "branch", "-D", "x"], False), (["git", "push"], False),
    (["git", "diff", "--output=out"], False), (["rg", "--pre=sh", "x"], False),
    (["ls", ";", "rm", "x"], False), (["ls", "&&", "ls"], False), (["cat", "a|b"], False), (["cat", ">", "f"], False),
    (["cat", ">>f"], False), (["cat", "<f"], False), (["echo", "`id`"], False), (["cat", "$(id)"], False),
    (["python3", "-c", "print(1)"], False), (["python3"], False), (["rm", "-rf", "x"], False),
    (["/bin/cat", "f"], False), ([], False), ([""], False),
)


def self_test():
    failures = 0
    for argv, expected in CASES:
        allowed, reason = check(argv)
        failures += allowed != expected
        print(f"{'ALLOW' if allowed else 'BLOCK'} {'ok  ' if allowed == expected else 'FAIL'} {shlex.join(argv)!r}: {reason}")
    custom = {"python3": {"scripts": ["tools/report.py"]}}
    for argv, expected in ((["python3", "tools/report.py", "--x"], True), (["python3", "other.py"], False), (["git", "status"], False)):
        allowed = check(argv, custom)[0]
        failures += allowed != expected
        print(f"{'ALLOW' if allowed else 'BLOCK'} {'ok  ' if allowed == expected else 'FAIL'} custom {shlex.join(argv)!r}")
    print("readonly-command-guard self-test " + ("failed" if failures else "passed"))
    return 1 if failures else 0


def main(argv):
    config, as_json, words = os.environ.get("READONLY_GUARD_CONFIG"), False, []
    while argv:
        word = argv.pop(0)
        if word == "--self-test":
            return self_test()
        if word == "--config" and argv:
            config = argv.pop(0)
        elif word == "--json":
            as_json = True
        else:
            words = ([] if word == "--" else [word]) + argv
            break
    try:
        allow = json.load(open(config))["allow"] if config else DEFAULT
        if as_json:
            command = json.loads(words[0]) if len(words) == 1 else None
        elif len(words) == 1:
            command = shlex.split(words[0])
        else:
            command = words
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        print(f"blocked: unreadable input or config ({type(error).__name__})", file=sys.stderr)
        return 2
    allowed, reason = check(command if isinstance(command, list) else [], allow)
    if not allowed:
        print(f"blocked: {reason}", file=sys.stderr)
    return 0 if allowed else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
