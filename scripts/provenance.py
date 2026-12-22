#!/usr/bin/env python3
"""Report missing, duplicate or wrongly owned providers for declared commands and apps."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
from typing import NamedTuple

SYSTEM_DIRS = {"/usr/bin", "/bin", "/usr/sbin", "/sbin"}
OWNER_PROVIDERS = {"nix": "home-manager", "brew": "homebrew", "mise": "mise"}
MISE_COMMANDS = {
    "node": {"node", "npm", "npx", "corepack"},
    "go": {"go", "gofmt"},
    "rust": {"cargo", "rustc", "rustdoc", "rustfmt", "clippy-driver"},
    "bun": {"bun", "bunx"},
    "python": {"python", "python3"},
    "uv": {"uv", "uvx"},
    "npm:prettier": {"prettier"},
    "npm:@googleworkspace/cli": {"gws"},
    "npm:@jackwener/opencli": {"opencli"},
    "cargo:https://github.com/jackwener/wx-cli-again": {"wx"},
    "npm:@larksuite/cli": {"lark-cli"},
    "npm:@playwright/cli": {"playwright-cli"},
    "npm:ccusage": {"ccusage"},
    "npm:markdownlint-cli2": {"markdownlint-cli2"},
    "npm:pnpm": {"pnpm", "pnpx"},
}


class Finding(NamedTuple):
    label: str
    state: str
    providers: tuple[str, ...] = ()


def query(argv, env=None):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=10, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(argv, 1, "", "")


def lookup_state(result):
    return "lookup-blocked" if re.search(r"trust|permission denied", result.stderr, re.I) else "lookup-error"


def executables(directory):
    try:
        return {path.name for path in directory.iterdir() if path.is_file() and os.access(path, os.X_OK)}
    except OSError:
        return set()


def mise_tools(path):
    tools, active = {}, False
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return tools
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            active = stripped == "[tools]"
            continue
        if not active or not stripped or stripped.startswith("#"):
            continue
        match = re.match(r'("[^"]+"|[^= ]+)\s*=\s*"([^"]+)"', stripped)
        if match:
            tools[match.group(1).strip('"')] = match.group(2)
    return tools


def brew_commands(brewfiles, brew):
    commands, issues = set(), []
    try:
        formulae = {match.group(1) for brewfile in brewfiles for line in brewfile.read_text().splitlines()
                    if (match := re.match(r'\s*brew\s+"([^"]+)"', line))}
    except OSError:
        return commands, [Finding("brewfile", "lookup-error")]
    if not formulae:
        return commands, issues
    if not brew:
        return commands, [Finding("brew", "missing")]

    # --cellar without a formula does not load formula source. Receipts identify
    # installed tap and version even when formula metadata is inaccessible.
    result = query([brew, "--cellar"])
    cellar = Path(result.stdout.strip())
    if result.returncode or not cellar.is_absolute():
        return commands, [Finding("brew inventory", lookup_state(result))]
    try:
        racks = {path.name: path for path in cellar.iterdir()}
    except FileNotFoundError:
        racks = {}  # Homebrew can have a prefix before installing its first formula.
    except OSError:
        return commands, [Finding("brew inventory", "lookup-error")]

    for formula in sorted(formulae):
        tap, _, name = formula.rpartition("/")
        installed, uncertain = [], False
        if name in racks:
            try:
                kegs = list(racks[name].iterdir())
            except OSError:
                kegs, uncertain = [], True
            for keg in kegs:
                try:
                    if not keg.is_dir():
                        continue
                    receipt = json.loads((keg / "INSTALL_RECEIPT.json").read_text())
                    source = receipt.get("source", {}) if isinstance(receipt, dict) else {}
                    receipt_tap = source.get("tap") if isinstance(source, dict) else None
                    if not tap or receipt_tap == tap:
                        installed.append(keg)
                    elif not receipt_tap:
                        uncertain = True
                except (OSError, ValueError):
                    uncertain = True
        if not installed:
            issues.append(Finding("brew:" + formula, "lookup-error" if uncertain else "missing"))
            continue
        active = (cellar.parent / "opt" / name).resolve()
        for keg in ([active] if active in installed else installed):
            commands.update(executables(keg / "bin") | executables(keg / "sbin"))
    return commands, issues


def mise_data_dir(home):
    if home != Path.home():
        return home / ".local/share/mise"
    default = Path(os.environ.get("XDG_DATA_HOME", str(home / ".local/share"))) / "mise"
    return Path(os.environ.get("MISE_DATA_DIR", str(default))).expanduser()


def label(directory, home, profile):
    text = str(directory)
    if directory == profile / "home-path/bin":
        return "home-manager"
    data = mise_data_dir(home)
    if directory == data / "shims" or directory.is_relative_to(data / "installs"):
        return "mise"
    if directory == home / ".local/bin":
        return "user-local"
    if directory in {home / "go/bin", home / ".cargo/bin", home / ".local/share/npm-global/bin", home / ".bun/bin"}:
        return "legacy-ecosystem"
    if text.startswith(("/opt/homebrew/", "/usr/local/")):
        return "homebrew"
    if text.startswith(("/etc/profiles/per-user/", "/run/current-system/")):
        return "nix-darwin"
    if text.startswith("/nix/var/nix/profiles/default/"):
        return "determinate-nix"
    return "other-managed"


def provider(path, home, profile):
    # Home Manager may also link a command into ~/.local/bin; that is the same owner.
    if path.is_symlink() and "-home-manager-files/" in os.readlink(path):
        return "home-manager"
    return label(path.parent, home, profile)


def resolve_shim(mise, command, home, path_value):
    if not mise:
        return None, "lookup-error"
    env = dict(os.environ, HOME=str(home), PATH=path_value, MISE_DATA_DIR=str(mise_data_dir(home)), MISE_OFFLINE="1",
               MISE_NOT_FOUND_AUTO_INSTALL="0")
    if home != Path.home():
        env["XDG_CONFIG_HOME"] = str(home / ".config")
    result = query([mise, "which", "--quiet", command], env=env)
    if result.returncode:
        if re.search(r"not currently active|not (found|installed)|could not find", result.stderr, re.I):
            return None, "inactive-shim"
        return None, lookup_state(result)
    target = Path(result.stdout.strip())
    if target.is_absolute() and target.is_file() and os.access(target, os.X_OK):
        return target, None
    return None, "lookup-error"


def accepted_overlap(rule, expected, providers):
    if not isinstance(rule, dict):
        return False
    allowed = rule.get("providers")
    reason = rule.get("reason")
    return (isinstance(allowed, list) and all(isinstance(owner, str) for owner in allowed)
            and len(allowed) == len(set(providers)) == len(providers)
            and set(allowed) == set(providers) and providers[0] == rule.get("first")
            and providers[0] in expected and isinstance(reason, str) and bool(reason.strip()))


# Setapp has no CLI, so its apps are declared as `# setapp "Name"` comments that
# `brew bundle` ignores; this audit is the only reader.
LEDGER_PATTERNS = {
    "brew": r'\s*brew\s+"([^"]+)"',
    "cask": r'\s*cask\s+"([^"]+)"',
    "mas": r'\s*mas\s+"[^"]*",\s*id:\s*(\d+)',
    "setapp": r'\s*#\s*setapp\s+"([^"]+)"',
}


def app_ledger(brewfiles, *, qualified=False):
    ledger = {kind: set() for kind in LEDGER_PATTERNS}
    for brewfile in brewfiles:
        for line in brewfile.read_text().splitlines():
            for kind, pattern in LEDGER_PATTERNS.items():
                if match := re.match(pattern, line):
                    name = match.group(1)
                    ledger[kind].add(name if qualified else name.rsplit("/", 1)[-1])
    return ledger


def installed_apps(brew, mas, setapp_dir):
    """Installed names per channel as {kind: {key: label}}, plus inventory errors."""
    installed, errors = {}, []
    def run(kind, *command):
        result = subprocess.run(command, capture_output=True, text=True, timeout=120)
        if result.returncode:
            errors.append((kind, " ".join(command[1:]) + " failed"))
            return None
        return [line for line in result.stdout.splitlines() if line.strip()]
    if brew:
        for kind, command in (("brew", ("leaves", "--installed-on-request")), ("cask", ("list", "--cask"))):
            if (lines := run(kind, brew, *command)) is not None:
                installed[kind] = {name.rsplit("/", 1)[-1]: name for name in lines}
    if mas and (lines := run("mas", mas, "list")) is not None:
        installed["mas"] = {line.split()[0]: " ".join(line.split()[1:]) for line in lines}
    if setapp_dir.is_dir():
        installed["setapp"] = {app.stem: app.stem for app in setapp_dir.glob("*.app")}
    return installed, errors


def dependency_leftovers(brew, brewfiles):
    """Find installed formulae outside the declared runtime dependency graph."""
    result = query([brew, "info", "--json=v2", "--installed"],
                   env={**os.environ, "HOMEBREW_NO_AUTO_UPDATE": "1"})
    if result.returncode:
        return [], "brew info --installed failed"
    try:
        inventory = json.loads(result.stdout)
        ledger = app_ledger(brewfiles, qualified=True)
        formulae = {}
        formula_names = {}
        for formula in inventory["formulae"]:
            name = formula["full_name"]
            tap = formula["tap"]
            formulae[name] = {
                dependency["full_name"]
                for keg in formula["installed"]
                for dependency in keg["runtime_dependencies"] or []
            }
            for spelling in (formula["name"], *formula["aliases"], *formula["oldnames"]):
                for key in (spelling, f"{tap}/{spelling}"):
                    formula_names.setdefault(key, set()).add(name)

        casks = {}
        cask_names = {}
        for cask in inventory["casks"]:
            name = cask["full_token"]
            casks[name] = cask["depends_on"] or {}
            for spelling in (cask["token"], *cask["old_tokens"]):
                for key in (spelling, f'{cask["tap"]}/{spelling}'):
                    cask_names.setdefault(key, set()).add(name)

        pending_casks = set(ledger["cask"])
        pending_formulae = set(ledger["brew"])
        visited_casks = set()
        while pending_casks:
            token = pending_casks.pop()
            matches = {token} if token in casks else cask_names.get(token, set())
            for name in matches - visited_casks:
                visited_casks.add(name)
                pending_casks.update(casks[name].get("cask", ()))
                pending_formulae.update(casks[name].get("formula", ()))

        reachable = set()
        while pending_formulae:
            token = pending_formulae.pop()
            matches = {token} if token in formulae else formula_names.get(token, set())
            for name in matches - reachable:
                reachable.add(name)
                pending_formulae.update(formulae[name])
    except (KeyError, TypeError, ValueError, OSError):
        return [], "could not read installed Homebrew dependency metadata"
    return sorted(formulae.keys() - reachable), None


def duplicate_apps(app_dirs):
    """Group apps installed twice, e.g. a cask and a Setapp build of the same app."""
    seen = {}
    for directory in app_dirs:
        for app in directory.glob("*.app") if directory.is_dir() else []:
            try:
                bundle = str(plistlib.loads((app / "Contents/Info.plist").read_bytes()).get("CFBundleIdentifier", ""))
            except (OSError, ValueError, plistlib.InvalidFileException):
                bundle = ""
            keys = {("name", app.stem.lower())} | ({("id", bundle.lower().removesuffix("-setapp"))} if bundle else set())
            for key in keys:
                seen.setdefault(key, set()).add(str(app))
    return sorted({tuple(sorted(paths)) for paths in seen.values() if len(paths) > 1})


def audit_apps(ledger, installed, errors, duplicates):
    issues = [f"{kind} inventory: {error}" for kind, error in errors]
    for kind in LEDGER_PATTERNS:
        for key in sorted(set(installed.get(kind, {})) - ledger[kind]):
            label_text = installed[kind][key]
            issues.append(f"undeclared {kind}: {key}" + (f" ({label_text})" if label_text != key else ""))
    # `brew bundle check` covers missing brew, cask and mas entries; only Setapp needs this.
    if "setapp" in installed:
        issues += [f"missing setapp: {name}" for name in sorted(ledger["setapp"] - set(installed["setapp"]))]
    issues += ["duplicate app: " + ", ".join(paths) for paths in duplicates]
    return issues


def audit(home, profile, brewfiles, mise_config, path_value, overlaps=None):
    declared = {}
    for command in executables(profile / "home-path/bin"):
        declared.setdefault(command, set()).add("nix")
    brew = shutil.which("brew", path=path_value) or next((p for p in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if Path(p).is_file()), None)
    brew_declared, issues = brew_commands(brewfiles, brew)
    for command in brew_declared:
        declared.setdefault(command, set()).add("brew")
    for tool in mise_tools(mise_config):
        commands = MISE_COMMANDS.get(tool, {tool.rsplit(":", 1)[-1].rsplit("/", 1)[-1].removesuffix("-cli")})
        for command in commands:
            declared.setdefault(command, set()).add("mise")

    directories = []
    for value in path_value.split(os.pathsep):
        if value and value not in SYSTEM_DIRS:
            directory = Path(value).expanduser()
            if directory not in directories:
                directories.append(directory)
    notices = []
    mise = shutil.which("mise", path=path_value)
    shims = mise_data_dir(home) / "shims"
    for command, owners in sorted(declared.items()):
        label_text = command + " [" + ",".join(sorted(owners)) + "]"
        expected = {OWNER_PROVIDERS[owner] for owner in owners}
        providers, targets, inactive_before, resolution_failed = [], set(), False, False
        for directory in directories:
            entry = directory / command
            if not entry.is_file() or not os.access(entry, os.X_OK):
                continue
            owner = provider(entry, home, profile)
            if directory == shims:
                target, failure = resolve_shim(mise, command, home, path_value)
                if failure == "inactive-shim":
                    inactive_before |= not providers
                    notices.append(Finding(label_text, failure, ("mise",)))
                    continue
                if failure:
                    issues.append(Finding(label_text, failure, ("mise",)))
                    resolution_failed = True
                    continue
                owner = provider(target, home, profile)
            else:
                target = entry
                # The managed user-local launcher and profile entry are one provider.
                if owner == "home-manager" and (profile / "home-path/bin" / command).is_file():
                    target = profile / "home-path/bin" / command
            # mise's rust backend is rustup, so the commands it selects live in ~/.cargo/bin.
            if (owner == "legacy-ecosystem" and "mise" in owners and command in MISE_COMMANDS["rust"]
                    and target.parent == home / ".cargo/bin"
                    and resolve_shim(mise, command, home, path_value)[0] == target):
                owner = "mise"
            identity = target.resolve()
            if identity not in targets:
                targets.add(identity)
                providers.append(owner)
        providers = tuple(providers)
        if not providers:
            if not resolution_failed:
                issues.append(Finding(label_text, "missing"))
            continue
        if inactive_before:
            issues.append(Finding(label_text, "shadowed-by-inactive-shim", providers))
        if len(providers) > 1:
            rule = (overlaps or {}).get(command)
            if not (inactive_before or resolution_failed) and accepted_overlap(rule, expected, providers):
                notices.append(Finding(label_text, "declared coexistence", providers))
            else:
                issues.append(Finding(label_text, "duplicate", providers))
        elif providers[0] not in expected:
            issues.append(Finding(label_text, "owner mismatch", providers))
    return declared, issues, notices


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--brewfile", type=Path, action="append", dest="brewfiles",
                        help="Brewfile ledger to audit; repeatable (default: this repo's Brewfile)")
    parser.add_argument("--mise-config", type=Path, default=Path(__file__).resolve().parent.parent / "config/mise/config.toml")
    parser.add_argument("--path", help="PATH to audit (default: a fresh login shell's PATH)")
    parser.add_argument("--provider-overlaps", type=Path, default=os.getenv("PUBLIC_DOTFILES_PROVIDER_OVERLAPS"),
                        help="JSON command-specific coexistence declarations")
    args = parser.parse_args()
    if args.path is None:
        # Audit what a new shell gets, not the possibly stale caller environment.
        env = {"HOME": str(args.home), "USER": os.environ.get("USER", "")}
        if "HOMEBREW_NO_AUTO_UPDATE" in os.environ:
            env["HOMEBREW_NO_AUTO_UPDATE"] = os.environ["HOMEBREW_NO_AUTO_UPDATE"]
        args.path = subprocess.run(["/bin/zsh", "-lc", 'print -r -- "$PATH"'], env=env,
                                   capture_output=True, text=True, check=True).stdout.strip()
    args.brewfiles = args.brewfiles or [Path(__file__).resolve().parent.parent / "Brewfile"]
    profile = args.profile or args.home / ".local/state/nix/profiles/home-manager"
    overlaps = None
    if args.provider_overlaps:
        try:
            overlaps = json.loads(args.provider_overlaps.read_text())
            if not isinstance(overlaps, dict):
                raise ValueError
        except (OSError, ValueError):
            parser.error("could not read provider overlaps as a JSON object")
    declared, issues, notices = audit(args.home, profile, args.brewfiles, args.mise_config, args.path, overlaps)
    for finding in issues + notices:
        providers = ": " + ", ".join(finding.providers) if finding.providers else ""
        print(f"{finding.label}: {finding.state}{providers}")
    print(f"command provenance: {len(declared)} declared commands, {len(issues)} issue(s)")
    brew = shutil.which("brew", path=args.path) or next((p for p in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if Path(p).is_file()), None)
    ledger = app_ledger(args.brewfiles)
    installed, errors = installed_apps(brew, shutil.which("mas", path=args.path), Path("/Applications/Setapp"))
    app_issues = audit_apps(ledger, installed, errors,
                            duplicate_apps([Path("/Applications"), Path("/Applications/Setapp"), args.home / "Applications"]))
    for issue in app_issues:
        print(issue)
    if app_issues:
        print('fix: declare each app once with a reason (Setapp: `# setapp "Name"`) or uninstall it without --zap')
    print(f"app ledger: {sum(map(len, ledger.values()))} declared, {len(app_issues)} issue(s)")
    if brew:
        leftovers, error = dependency_leftovers(brew, args.brewfiles)
        print(f"informational: dependency-level check failed: {error}" if error else
              f"informational: {len(leftovers)} installed formula(e) not reachable from the declared Brewfiles"
              + (": " + ", ".join(leftovers) if leftovers else "")
              + " (read-only; not counted as issues; audit_apps above only compares requested installs)")
    raise SystemExit(bool(issues or app_issues))


if __name__ == "__main__":
    main()
