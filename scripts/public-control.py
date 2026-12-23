#!/usr/bin/env python3
"""Read-only source, generated-output and runtime diagnosis."""
import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

MUTABLE = (".claude/settings.json", ".codex/config.toml", ".codex/hooks.json")
# Repo files a mutable agent target may have been linked to by older public generations.
PUBLIC_SOURCES = (".claude/settings.json", "config/claude/settings.json",
                  "config/codex/config.toml", "config/codex/hooks.json")
NIX = ["nix", "--extra-experimental-features", "nix-command flakes"]
NIX_STORE = Path("/nix/store")
SKILL_DESCRIPTION_REVIEW_LIMIT = 8000


class SafeError(Exception):
    """Only fixed, public messages may be placed in this exception."""


class PublicParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "invalid arguments; use --help for supported public options\n")


def run(argv, timeout=15, **kwargs):
    try:
        return subprocess.run(list(map(str, argv)), capture_output=True, text=True, timeout=timeout, **kwargs)
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess([], 124, "", "")


def read_json(path, invalid=None):
    fallback = {} if invalid is None else invalid
    try:
        if path.stat().st_size > 4 * 1024 * 1024:
            return fallback
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else fallback
    except (OSError, ValueError):
        return fallback


def revision(value):
    return value if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{7,64}(?:-dirty)?", value) else None


def generation_label(path):
    if path is None:
        return None
    text = str(path)
    return text if re.fullmatch(r"/nix/store/[0-9a-z]{32}-home-manager-generation", text) else "<nonstandard-generation>"


def resolve(path):
    if path is None:
        return None
    try:
        return path.resolve(strict=True)
    except (OSError, RuntimeError):
        return None


def metadata(generation):
    return read_json(generation / "home-files/.config/public-dotfiles/generation.json") if generation else {}


def detach_mutable(home, repo, apply=False, skip=(), legacy_only=(), old_generation=None):
    """Detach only known managed links, preserving bytes before HM cleans old links."""
    actions = []
    for name in MUTABLE:
        if name in skip:
            continue
        path = home / name
        verified_legacy = False
        if name in legacy_only:
            old = old_generation / "home-files" / name if old_generation else None
            known_source = resolve(path) is not None and any(
                resolve(path) == resolve(repo / source) for source in PUBLIC_SOURCES)
            if not path.is_symlink() or not (known_source or (
                    resolve(old) is not None and resolve(path) == resolve(old))):
                continue
            verified_legacy = True
        if path.parent.is_symlink() or path.parent.resolve().is_relative_to(repo.resolve()):
            if apply:
                raise SafeError("mutable-agent-parent-is-symlink; resolve its ownership before activation")
            actions.append({"target": name, "action": "manual-review-agent-parent-symlink"})
            continue
        if not path.is_symlink():
            continue
        raw = os.readlink(path)
        destination = (path.parent / raw).resolve()
        known = (verified_legacy or raw.startswith("/nix/store/")
                 or destination in {repo / source for source in PUBLIC_SOURCES})
        if not known:
            actions.append({"target": name, "action": "manual-review-unmanaged-symlink"})
            continue
        if not path.is_file():
            actions.append({"target": name, "action": "seed-missing-managed-target"})
            continue
        actions.append({"target": name, "action": "detach-managed-link-preserve-bytes"})
        if apply:
            content = path.read_bytes()
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                tmp.write(content)
                tmp.flush()
                os.fsync(tmp.fileno())
                temp_path = Path(tmp.name)
            try:
                if not path.is_symlink() or os.readlink(path) != raw or path.read_bytes() != content:
                    raise SafeError("mutable-config-changed-during-detach; retry after the writer finishes")
                os.replace(temp_path, path)
            finally:
                temp_path.unlink(missing_ok=True)
    return actions


def settings_merge(home, repo, targets=MUTABLE):
    """Which declared-settings keys the next apply would merge into live files (names only)."""
    state = Path(os.getenv("XDG_STATE_HOME", str(home / ".local/state"))) if home == Path.home() else home / ".local/state"
    jq, result = shutil.which("jq"), {}
    for relative, seed, base in ((".claude/settings.json", "config/claude/settings.json", "claude-settings.json"),
                                 (".codex/hooks.json", "config/codex/hooks.json", "codex-hooks.json")):
        path, base_path = home / relative, state / "public-dotfiles/settings-base" / base
        if relative not in targets:
            continue
        if not path.exists():
            result[relative] = {"state": "missing-apply-creates"}
            continue
        merged = subprocess.run([jq or "jq", "--slurpfile", "base", str(base_path) if base_path.is_file() else "/dev/null",
                                 "--slurpfile", "declared", str(repo / seed), "-f", str(repo / "scripts/merge-settings.jq"), str(path)],
                                capture_output=True, text=True) if jq else None
        live = read_json(path, invalid=False)
        if merged is None or merged.returncode or live is False:
            result[relative] = {"state": "unmergeable-review-manually"}
            continue
        wanted = json.loads(merged.stdout)
        keys = sorted(key for key in set(live) | set(wanted) if live.get(key) != wanted.get(key))
        result[relative] = {"state": "apply-would-update" if keys else "in-sync", "keys": keys}
    return result


PROPOSAL_SLUG = r"\d{4}-\d{2}-\d{2}-[A-Za-z0-9._-]+"
PROPOSAL_TERMINAL = {"stale", "landed", "superseded", "private-owned"}


def proposal_status(path):
    """`Status:` of a proposal (default pending; case-insensitive, bold and trailing notes allowed)."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return "pending"
    match = re.search(r"^[ \t]*\**Status:?\**[ \t]*:?[ \t]*\**[ \t]*([A-Za-z-]+)", text, re.M | re.I)
    return match[1].lower() if match else "pending"


def upstream_proposals(repo, overlay=None):
    """Active .upstream/ proposals (pending, partially-landed), proposals with a malformed filename,
    overlay `upstream-pending:` markers whose proposal is missing or terminal (a deferred proposal
    keeps its marker valid), and markers that are not the documented `YYYY-MM-DD-topic` slug. This
    repo's own tests and archived .work/ are excluded: their fixtures are marker text, and an overlay
    kept as a branch of this repo would otherwise report them as findings forever."""
    files = sorted((repo / ".upstream").glob("*.md"))
    status = {path.stem: proposal_status(path) for path in files}
    pending = [slug for slug, state in status.items()
               if re.fullmatch(PROPOSAL_SLUG, slug) and state in {"pending", "partially-landed"}]
    found = run(["git", "-C", overlay, "grep", "-ohE", "upstream-pending: [A-Za-z0-9._-]+",
                 "--", ":(exclude)scripts/test-*", ":(exclude).work"]).stdout if overlay else ""
    slugs = {line.split(": ", 1)[1] for line in found.splitlines()}
    dated = {slug for slug in slugs if re.fullmatch(PROPOSAL_SLUG, slug)}
    live = {slug for slug, state in status.items() if state not in PROPOSAL_TERMINAL}
    return {"pending": pending, "malformed_proposals": [slug for slug in status if not re.fullmatch(PROPOSAL_SLUG, slug)],
            "stale_overlay_markers": sorted(dated - live), "malformed_overlay_markers": sorted(slugs - dated)}


def skill_description(path):
    try:
        with path.open() as source:
            header = source.read(16384)
    except (OSError, UnicodeError):
        return None
    match = re.match(r"---\s*\n(.*?)^---\s*$", header, re.M | re.S)
    if not match:
        return None
    frontmatter = match[1]
    description = re.search(r"^description:[ \t]*([^\n]*)(\n(?:[ \t]+[^\n]*\n?)*)", frontmatter, re.M)
    if not description:
        return None
    text, continuation = description.groups()
    text = text.strip()
    if text.startswith((">", "|")):
        text = " ".join(line.strip() for line in continuation.splitlines() if line.strip())
    else:
        text = text.strip("'\"")
    if not text:
        return None
    manual = bool(re.search(r"^disable-model-invocation:\s*true\s*$", frontmatter, re.M | re.I))
    return len(text), manual


def skills_inventory(home):
    reports = {}
    roots = {"codex": (".agents/skills", ".codex/skills"), "claude": (".claude/skills",)}
    for agent, directories in roots.items():
        report = {"count": 0, "description_chars": 0, "duplicates": [], "long": [],
                  "broken": [], "cycles": [], "unreadable": [], "truncated": False}
        documents = set()
        entries = 0

        def visit(path, ancestors=(), depth=0):
            nonlocal entries
            entries += 1
            relative = str(path.relative_to(home))
            try:
                target = path.resolve(strict=True)
            except RuntimeError:
                report["cycles"].append(relative)
                return
            except OSError as error:
                if error.errno == errno.ELOOP:
                    report["cycles"].append(relative)
                else:
                    report["broken"].append(relative)
                return
            if target in ancestors or home.is_relative_to(target):
                report["cycles"].append(relative)
                return
            if not target.is_dir():
                return
            source = target / "SKILL.md"
            if source.is_file() or source.is_symlink():
                resolved = resolve(source)
                if resolved is None or not resolved.is_file():
                    report["broken"].append(relative)
                elif resolved in documents:
                    report["duplicates"].append(relative)
                else:
                    documents.add(resolved)
                    metadata = skill_description(resolved)
                    if metadata is None:
                        report["unreadable"].append(relative)
                    else:
                        length, manual = metadata
                        if agent != "claude" or not manual:
                            report["description_chars"] += length
                            if length > 200:
                                report["long"].append(relative)
                return
            if depth >= 4:
                report["truncated"] = True
                return
            try:
                for child in path.iterdir():
                    if entries >= 2000:
                        report["truncated"] = True
                        break
                    if child.is_symlink() or child.is_dir():
                        visit(child, (*ancestors, target), depth + 1)
                    else:
                        entries += 1
            except OSError:
                report["unreadable"].append(relative)

        for directory in directories:
            root = home / directory
            if root.exists() or root.is_symlink():
                visit(root)
        report["count"] = len(documents)
        if agent == "codex":
            report["over_limit"] = report["description_chars"] > SKILL_DESCRIPTION_REVIEW_LIMIT
        for value in report.values():
            if isinstance(value, list):
                value.sort()
        reports[agent] = report
    return reports


def job_outcomes(home, now=None):
    """Last outcome of scheduled jobs; a failed run or silence past `expires` is a finding."""
    now = now if now is not None else time.time()
    found = {}
    for path in sorted((home / ".local/state/public-dotfiles/jobs").glob("*.json")):
        record = read_json(path, {})
        if not isinstance(record, dict) or not isinstance(record.get("at"), int) or not isinstance(record.get("expires"), int):
            found[path.stem] = {"state": "unreadable"}
            continue
        state = "failed" if record.get("ok") is not True else "stale" if now > record["expires"] else "ok"
        found[path.stem] = {"state": state, "age_hours": round((now - record["at"]) / 3600, 1)}
    return found


def codex_rule_proof(home, installed=None):
    """Whether the recorded `probe-codex-rules.py --record` run matches the installed Codex version."""
    if installed is None and shutil.which("codex"):
        words = run(["codex", "--version"]).stdout.split()
        installed = words[-1] if words else None
    record = read_json(home / ".local/state/public-dotfiles/jobs/codex-rule-proof.json", {})
    detail = record.get("detail") if isinstance(record, dict) and record.get("ok") is True else None
    proven = detail.split()[0] if isinstance(detail, str) and detail.split() else None
    if not installed:
        return {"state": "no-codex"}
    if not proven:
        return {"state": "unproven", "installed": installed}
    return {"state": "proven" if proven == installed else "stale", "installed": installed, "proven": proven}


def leaves(root, limit=4096):
    result = {}
    if not root.exists():
        return result, False
    for directory, dirs, files in os.walk(root, followlinks=False):
        links = [name for name in dirs if (Path(directory) / name).is_symlink()]
        for name in files + links:
            path = Path(directory) / name
            result[str(path.relative_to(root))] = path
            if len(result) >= limit:
                return result, True
    return result, False


def link_health(home, generation):
    if generation is None:
        return {"state": "no-generation"}
    paths, truncated = leaves(generation / "home-files")
    broken = missing = different = 0
    for relative, path in paths.items():
        wanted = resolve(path)
        live = resolve(home / relative)
        broken += wanted is None
        missing += live is None
        different += live is not None and live != wanted
    return {"checked": len(paths), "broken_generated": broken, "missing_live": missing,
            "different_live": different, "truncated": truncated}


class FingerprintLimit(Exception):
    """The entire fingerprint is unavailable once the traversal budget runs out."""


def generated_fingerprint(generation, limit=10000):
    """Hash generated bytes and external link identities without reading their contents."""
    if generation is None:
        return "unavailable", None
    digest = hashlib.sha256()
    visited = 0

    def add(path, logical, ancestors=()):
        nonlocal visited
        visited += 1
        if visited > limit:
            raise FingerprintLimit
        if path.is_symlink():
            target = path.resolve()
            if target.is_relative_to(NIX_STORE):
                if target in ancestors:
                    raise OSError("generated link cycle")
                add(target, logical, (*ancestors, target))
            else:
                digest.update(b"external-link\0" + os.fsencode(logical) + b"\0" + os.fsencode(target) + b"\0")
            return

        info = path.stat()
        name = os.fsencode(logical) + b"\0"
        if stat.S_ISDIR(info.st_mode):
            digest.update(b"dir\0" + name)
            for child in sorted(path.iterdir(), key=lambda item: item.name):
                add(child, logical + "/" + child.name, ancestors)
        elif stat.S_ISREG(info.st_mode):
            digest.update(b"file\0" + name)
            with path.open("rb") as source:
                digest.update(hashlib.file_digest(source, "sha256").digest())
        else:
            raise OSError("unsupported generated file type")

    try:
        add(generation / "home-files", "home-files")
        add(generation / "activate", "activate")
    except FingerprintLimit:
        return "over-limit", None
    except (OSError, RuntimeError):
        return "unavailable", None
    return "ok", digest.hexdigest()


def elapsed_days(etime):
    """Days in a ps etime value ([[dd-]hh:]mm:ss)."""
    return int(etime.split("-")[0]) if "-" in etime else 0


def sparkle_waiting(home, runner=run, app_dirs=None):
    """Read-only: stalled Sparkle updaters and staged updates; prints bundle ids and ages, never argv."""
    waiting, staged = [], []
    for line in runner(["ps", "-axo", "etime=,command="]).stdout.splitlines():
        etime, _, command = line.strip().partition(" ")
        match = re.search(r"Sparkle\.framework/\S*/Autoupdate (\S+) ", command + " ")
        if match and elapsed_days(etime) >= 2:
            waiting.append({"bundle_id": match.group(1), "age_days": elapsed_days(etime)})
    app_dirs = app_dirs or [Path("/Applications"), home / "Applications"]
    version = lambda app: (read_plist(app / "Contents/Info.plist").get("CFBundleShortVersionString"))
    for app in sorted((home / "Library/Caches").glob("*/org.sparkle-project.Sparkle/Installation/*/*/*.app")):
        installed = next((d / app.name for d in app_dirs if (d / app.name).is_dir()), None)
        if installed and version(app) != version(installed):
            staged.append({"bundle_id": app.relative_to(home / "Library/Caches").parts[0],
                           "staged": version(app), "installed": version(installed)})
    advice = "quit and reopen the app; nothing is killed" if waiting or staged else None
    return {"waiting_updaters": waiting, "staged_updates": staged, "advice": advice}


def read_plist(path):
    try:
        return plistlib.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}


class Control:
    def __init__(self, repo, home, flake=None, generation=None, runner=run, overlay=None, expected_branch=None):
        self.repo, self.home = repo.resolve(), home.absolute()
        self.flake, self.desired, self.run = flake, generation.resolve() if generation else None, runner
        self.overlay = overlay
        self.expected_branch = expected_branch
        self.target_home = None
        profile = home / ".local/state/nix/profiles/home-manager"
        if home == Path.home():
            state = Path(os.getenv("XDG_STATE_HOME", str(home / ".local/state")))
            profile = Path(os.getenv("PUBLIC_DOTFILES_ACTIVE_PROFILE", str(state / "nix/profiles/home-manager")))
        self.active = resolve(profile)

    def source(self):
        prefix = ["git", "--no-optional-locks", "-C", self.repo]
        dirty = self.run(prefix + ["status", "--short"])
        head = self.run(prefix + ["rev-parse", "HEAD"])
        main = self.run(prefix + ["rev-parse", "refs/remotes/origin/main"])
        branch = self.run(prefix + ["symbolic-ref", "--short", "-q", "HEAD"])
        return {"revision": revision(head.stdout.strip()), "origin_main_revision": revision(main.stdout.strip()),
                "branch": branch.stdout.strip() or None if head.returncode == 0 else None,
                "detached": branch.returncode == 1 if head.returncode == 0 else None,
                "dirty": bool(dirty.stdout.strip()) if dirty.returncode == 0 else None}

    def live_checkout(self, expected_branch=None):
        """Read-only: an in-progress rebase/merge breaks live config; warn on pulls that could rewrite it."""
        git = ["git", "--no-optional-locks", "-C", self.repo]
        gitpath = lambda name: Path(self.run(git + ["rev-parse", "--git-path", name]).stdout.strip())
        found = [name for name in ("rebase-merge", "rebase-apply", "MERGE_HEAD")
                 if (p := gitpath(name)) and (p if p.is_absolute() else self.repo / p).exists()]
        report = {"state": "ok", "warnings": []}
        if found:
            unmerged = self.run(git + ["diff", "--name-only", "--diff-filter=U"]).stdout.split()
            return {"state": "rebase_in_progress" if found[0] != "MERGE_HEAD" else "merge_in_progress",
                    "unmerged": unmerged, "warnings": []}
        source = self.source()
        ahead = self.run(git + ["rev-list", "--count", "@{upstream}..HEAD"])
        config = lambda key: self.run(git + ["config", "--get", key]).stdout.strip()
        if ahead.stdout.strip().isdigit() and int(ahead.stdout) > 0 and (config("pull.rebase") != "false" or config("pull.ff") != "only"):
            report["warnings"].append({"pull_policy": f"branch is ahead of upstream and a plain git pull may rebase or merge in place; "
                                       f"run: git -C <repoRoot> config pull.rebase false && git -C <repoRoot> config pull.ff only"})
        if expected_branch and source["detached"]:
            report["warnings"].append({"head_drift": f"HEAD is detached; expected branch {expected_branch}"})
        elif expected_branch and source["branch"] and source["branch"] != expected_branch:
            report["warnings"].append({"head_drift": f"checked out {source['branch']}, expected {expected_branch}"
                                       + ("; working tree is dirty" if source["dirty"] else "") + "; check out the target branch before switching"})
        return report

    def public_checkout(self):
        result = self.run(["git", "--no-optional-locks", "-C", self.repo, "status", "--porcelain=v1", "-z",
                           "--untracked-files=all", "--", ".zshrc", ".zshenv", ".zprofile", ".bashrc", ".zsh", ".config"])
        if result.returncode:
            return {"state": "unavailable"}
        changed, untracked = [], []
        fields = iter(result.stdout.split("\0"))
        for entry in fields:
            if len(entry) < 4:
                continue
            status, path = entry[:2], entry[3:]
            if any(code in status for code in "RC"):
                next(fields, None)  # Porcelain -z emits the rename source as a separate field.
            (untracked if status == "??" else changed).append(path)
        return {"state": "drift" if changed or untracked else "clean", "changed": changed, "untracked": untracked}

    def mutable_targets(self):
        manifest = metadata(self.desired if self.desired and self.desired.exists() else self.active)
        declared = manifest.get("mutable_targets", list(MUTABLE))
        return tuple(name for name in MUTABLE if name in declared)

    def detached(self, apply=False):
        return detach_mutable(self.home, self.repo, apply, skip=set(MUTABLE) - set(self.mutable_targets()))

    def select(self):
        if not self.flake:
            return
        ref, sep, profile = self.flake.rpartition("#")
        if not sep or not ref or not re.fullmatch(r"[A-Za-z0-9_.@-]+", profile):
            raise SafeError("select --flake PATH#HOME_PROFILE (or PUBLIC_DOTFILES_HOME_FLAKE)")
        attr = ref + "#homeConfigurations." + json.dumps(profile)
        expression = 'h: { generation = toString h.activationPackage; home = h.config.home.homeDirectory; }'
        evaluated = self.run([*NIX, "eval", "--no-write-lock-file", "--json", attr, "--apply", expression], timeout=120)
        if evaluated.returncode:
            raise SafeError("selected-profile-evaluation-failed; check the selected flake locally")
        values = json.loads(evaluated.stdout)
        self.desired, self.target_home = Path(values["generation"]), Path(values["home"])

    def generations(self):
        same_store_generation = (
            self.active is not None and self.active == self.desired
            and self.active.is_relative_to(NIX_STORE) and self.active.is_dir()
        )
        if same_store_generation:
            active_state = desired_state = "ok"
            active_fingerprint = desired_fingerprint = None
            matches = True
        else:
            active_state, active_fingerprint = generated_fingerprint(self.active)
            desired_state, desired_fingerprint = generated_fingerprint(self.desired)
            matches = (active_fingerprint == desired_fingerprint
                       if active_fingerprint is not None and desired_fingerprint is not None else None)
        return {"source": self.source(), "active_generation": generation_label(self.active),
                "selected_profile_targets_current_home": self.target_home.resolve() == self.home.resolve() if self.target_home else None,
                "desired_generation": generation_label(self.desired),
                "desired_built": self.desired.exists() if self.desired else None,
                "active_output_fingerprint_state": active_state,
                "desired_output_fingerprint_state": desired_state,
                "active_output_fingerprint": active_fingerprint,
                "desired_output_fingerprint": desired_fingerprint,
                "active_matches_desired": matches}

    def ghostty(self):
        parent = self.home / ".config/ghostty"
        kind = "symlink" if parent.is_symlink() else "real-directory" if parent.is_dir() else "missing-or-file"
        expected = resolve(self.active / "home-files/.config/ghostty/config") if self.active else None
        target = resolve(parent / "config")
        binary = shutil.which("ghostty") or "/Applications/Ghostty.app/Contents/MacOS/ghostty"
        env = None if self.home == Path.home() else dict(os.environ, HOME=str(self.home), CFFIXED_USER_HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"))
        standard_lookup = env is not None or Path(os.getenv("XDG_CONFIG_HOME", str(self.home / ".config"))).resolve() == (self.home / ".config").resolve()
        valid = self.run([binary, "+validate-config"], env=env) if (parent / "config").is_file() and standard_lookup else None
        return {"parent": kind, "config_exists": (parent / "config").is_file(),
                "matches_active_generation": expected is not None and expected == target,
                "validation": "not-run-missing-or-nonstandard-config" if valid is None else "passed" if valid.returncode == 0 else "failed-or-unavailable",
                "running_surface_settings": "not-observable-from-config-file"}

    def doctor(self, live=False):
        report = self.generations()
        report["selection"] = "explicit" if self.flake or self.desired else "provide --flake or --generation to compare generated output"
        if live:
            sys.path.insert(0, str(Path(__file__).resolve().parent))  # the activation copy is this file alone
            from settings_health import settings_undeclared
            report.update(programs=self.programs(), ghostty=self.ghostty(), settings_merge=settings_merge(self.home, self.repo, self.mutable_targets()),
                          settings_undeclared=settings_undeclared(self.home, self.repo, self.mutable_targets()),
                          generated_links=link_health(self.home, self.active), mutable_link_migrations=self.detached(),
                          upstream_proposals=upstream_proposals(self.repo, self.overlay), jobs=job_outcomes(self.home),
                          codex_rules=codex_rule_proof(self.home),
                          pressure=self.pressure(), public_checkout=self.public_checkout(),
                          live_checkout=self.live_checkout(self.expected_branch), apps={"sparkle_waiting": sparkle_waiting(self.home, self.run)},
                          skills=skills_inventory(self.home), ssh_transport=self.ssh_transport())
        return report

    def ssh_transport(self):
        sock = os.getenv("SSH_AUTH_SOCK")
        agent = "none" if not sock else "live" if Path(sock).is_socket() else "dangling"
        keys = sorted(p.name for p in (self.home / ".ssh").glob("*_unattended") if p.is_file())
        return {"agent_socket": agent, "unattended_keys": keys, "verdict": "warn" if agent == "dangling" and not keys else "ok"}

    def pressure(self):
        if not shutil.which("workstation-pressure"):
            return {"verdict": "not-installed"}
        result = self.run(["workstation-pressure", "--sample", "0"], timeout=6)
        try:
            report = json.loads(result.stdout)
        except ValueError:
            report = None
        if isinstance(report, dict) and report.get("verdict") in ("ok", "high", "paging"):
            return report
        return {"verdict": "unreadable"}

    def programs(self):
        """Compare the paired Yazi commands with the selected/active generation."""
        generation = self.desired if self.desired and self.desired.exists() else self.active
        declared = metadata(generation).get("owned_programs", {})
        result = {}
        for name in ("yazi", "ya"):
            expected = generation / "home-path/bin" / name if generation else None
            runtime = Path(shutil.which(name)) if shutil.which(name) else None
            expected_path = resolve(expected) if expected else None
            runtime_path = resolve(runtime) if runtime else None
            specification = declared.get(name, {}) if isinstance(declared, dict) else {}
            if not isinstance(specification, dict):
                specification = {}
            version = specification.get("version")
            version = version if isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+", version) else None

            def probe(binary):
                if not binary:
                    return None
                output = self.run([binary, "--version"], timeout=5)
                match = re.search(r"\b\d+\.\d+\.\d+\b", output.stdout) if output.returncode == 0 else None
                return match.group(0) if match else None

            owner = None
            if runtime_path:
                text = str(runtime_path)
                owner = "nix" if text.startswith("/nix/store/") else "homebrew" if text.startswith(("/opt/homebrew/", "/usr/local/Cellar/")) else "other"
            result[name] = {
                "declared_owner": "nix" if specification.get("owner") == "nix" else None,
                "declared_version": version,
                "generation_version": probe(expected_path),
                "runtime_version": probe(runtime_path),
                "runtime_owner": owner,
                "matches_generation": expected_path == runtime_path if expected_path and runtime_path else None,
            }
        versions = [item["runtime_version"] for item in result.values()]
        return {"commands": result, "paired_runtime_versions_match": len(set(versions)) == 1 if all(versions) else None}

    def plan(self, scope="home", source_mode="working-tree"):
        if scope != "home":
            raise SafeError("plan-supports-home-scope-only; use the standalone Home Manager owner")
        if self.desired is None or not self.desired.exists():
            raise SafeError("plan-requires-built-generation; build the owning profile first")
        desired, truncated = leaves(self.desired / "home-files")
        active, _ = leaves(self.active / "home-files") if self.active else ({}, False)
        new = changed = same = repository = 0
        reloads = set()
        rules = {
            ".config/yazi": "Restart Yazi",
            ".config/nvim": "Restart Neovim",
            ".config/ghostty": "Reload Ghostty; use a new surface for startup-only settings",
            ".config/rex": "Reload Rex config (Ctrl-s r)",
            ".zsh": "Open a new shell",
        }
        for relative, path in desired.items():
            target = resolve(path)
            live = resolve(self.home / relative)
            if target and not str(target).startswith("/nix/store/"):
                repository += 1
            differs = target != live
            if target and live and target.is_file() and live.is_file():
                differs = target.read_bytes() != live.read_bytes()
            if live is None:
                new += 1
            elif differs:
                changed += 1
            else:
                same += 1
            if live is None or differs:
                for prefix, message in rules.items():
                    if relative.startswith(prefix):
                        reloads.add(message)
        removed = len(set(active) - set(desired))
        programs = self.programs()
        if any(state["matches_generation"] is False for state in programs["commands"].values()):
            reloads.add("Open a new shell or rehash commands; restart Yazi after package changes")
        return {
            "scope": scope,
            "source_mode": source_mode,
            "source": self.source(),
            "files": {"new": new, "changed": changed, "same": same, "removed_from_declaration": removed,
                      "repo_links": repository, "truncated": truncated},
            "programs": programs,
            "activation_hooks": "Native activation hooks run only on apply; the file summary is not a simulation of their effects",
            "runtime_seeds": "Declared agent settings merge into writable live files; runtime-only keys are preserved",
            "repository_files": "Hand-edited config uses live repo links; generated artifacts use the selected source",
            "after_apply": sorted(reloads),
            "apply_command": "task -g dotfiles:apply",
            "generation_changed": resolve(self.active) != resolve(self.desired),
        }


def print_plan(report):
    print("Scope: " + report["scope"] + " (Home Manager; no sudo)")
    print("Source: " + report["source_mode"])
    if report["source"]["dirty"]:
        print("Checkout has pending edits: " + ("live config reflects them, but generated artifacts require a commit before apply" if report["source_mode"] == "committed-head" else "this standalone preview includes them"))
    files = report["files"]
    print(f"Files: {files['new']} new, {files['changed']} changed, {files['same']} already match, {files['removed_from_declaration']} removed from declarations")
    print(report["repository_files"])
    print(report["runtime_seeds"])
    print(report["activation_hooks"])
    for name, state in report["programs"]["commands"].items():
        print(f"{name}: declared {state['declared_version'] or 'unknown'}; runtime {state['runtime_version'] or 'unknown'} via {state['runtime_owner'] or 'unknown'}; matches generation={state['matches_generation']}")
    if report["after_apply"]:
        print("After apply: " + "; ".join(report["after_apply"]))
    else:
        print("After apply: config reload needs are app-specific; unchanged file bytes do not prove running apps reloaded")
    print("Apply: " + report["apply_command"])

def main():
    parser = PublicParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--home", type=Path, default=Path.home())
    sub = parser.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser("doctor")
    doctor.add_argument("--live", action="store_true")
    doctor.add_argument("--generation", type=Path, help="already built comparison generation (read-only)")
    doctor.add_argument("--flake", default=os.getenv("PUBLIC_DOTFILES_HOME_FLAKE"))
    doctor.add_argument("--expect-branch", default=os.getenv("PUBLIC_DOTFILES_EXPECTED_BRANCH"), help="warn when the live checkout is on another branch")
    doctor.add_argument("--overlay", type=Path, help="downstream repo to scan for upstream-pending markers")
    plan = sub.add_parser("plan", help="Preview a built native generation; never activate it")
    plan.add_argument("--generation", type=Path, required=True)
    plan.add_argument("--scope", choices=("home",), default="home")
    plan.add_argument("--source-mode", choices=("working-tree", "committed-head"), default="working-tree")
    plan.add_argument("--json", action="store_true")
    detach = sub.add_parser("detach-agent-configs", help=argparse.SUPPRESS)
    detach_mode = detach.add_mutually_exclusive_group(required=True)
    detach_mode.add_argument("--dry-run", action="store_true")
    detach_mode.add_argument("--apply", action="store_true")
    detach.add_argument("--skip", action="append", choices=MUTABLE, default=[])
    detach.add_argument("--legacy-only", action="append", choices=MUTABLE, default=[])
    detach.add_argument("--old-generation", default="")
    args = parser.parse_args()
    try:
        if args.command == "detach-agent-configs":
            report = detach_mutable(args.home, args.repo.resolve(), apply=args.apply, skip=args.skip,
                                    legacy_only=args.legacy_only,
                                    old_generation=Path(args.old_generation) if args.old_generation else None)
        else:
            control = Control(args.repo, args.home, getattr(args, "flake", None), args.generation,
                              overlay=getattr(args, "overlay", None), expected_branch=getattr(args, "expect_branch", None))
            control.select()
            report = control.plan(args.scope, args.source_mode) if args.command == "plan" else control.doctor(args.live)
        if args.command == "plan" and not args.json:
            print_plan(report)
        else:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        broken = [entry for item in (report.get("settings_undeclared") or {}).values()
                  for entry in item.get("missing_hook_commands", [])] if args.command == "doctor" else []
        state = report.get("live_checkout", {}).get("state", "ok") if args.command == "doctor" else "ok"
        if state != "ok":
            parser.exit(1, f"live checkout has a {state.replace('_', ' ')}; resolve it before applying: "
                        + ", ".join((report["live_checkout"]["unmerged"] or ["no unmerged paths"])) + "\n")
        if broken:
            parser.exit(1, "hook commands that cannot run: " + "; ".join(broken) + "\n")
    except SafeError as error:
        parser.exit(1, str(error) + "\n")
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        parser.exit(1, "invalid-or-unavailable-state; inspect the selected profile/config locally (private details suppressed)\n")


if __name__ == "__main__":
    main()
