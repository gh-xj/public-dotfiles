#!/usr/bin/env python3
"""Report missing, duplicate or wrongly owned providers for declared commands and apps."""
import argparse
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess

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
    commands, missing = set(), []
    try:
        formulae = [match.group(1) for brewfile in brewfiles for line in brewfile.read_text().splitlines()
                    if (match := re.match(r'\s*brew\s+"([^"]+)"', line))]
    except OSError:
        return commands, ["brewfile"]
    if not brew:
        return {name for name in formulae}, ["brew"]
    for formula in formulae:
        result = subprocess.run([brew, "--prefix", formula], capture_output=True, text=True, timeout=10)
        if result.returncode:
            missing.append("brew:" + formula)
            commands.add(formula)
            continue
        prefix = Path(result.stdout.strip())
        found = executables(prefix / "bin") | executables(prefix / "sbin")
        commands.update(found or {formula})
    return commands, missing


def label(directory, home, profile):
    text = str(directory)
    if directory == profile / "home-path/bin":
        return "home-manager"
    if directory == home / ".local/share/mise/shims":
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


# Setapp has no CLI, so its apps are declared as `# setapp "Name"` comments that
# `brew bundle` ignores; this audit is the only reader.
LEDGER_PATTERNS = {
    "brew": r'\s*brew\s+"([^"]+)"',
    "cask": r'\s*cask\s+"([^"]+)"',
    "mas": r'\s*mas\s+"[^"]*",\s*id:\s*(\d+)',
    "setapp": r'\s*#\s*setapp\s+"([^"]+)"',
}


def app_ledger(brewfiles):
    ledger = {kind: set() for kind in LEDGER_PATTERNS}
    for brewfile in brewfiles:
        for line in brewfile.read_text().splitlines():
            for kind, pattern in LEDGER_PATTERNS.items():
                if match := re.match(pattern, line):
                    ledger[kind].add(match.group(1).rsplit("/", 1)[-1])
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


def audit(home, profile, brewfiles, mise_config, path_value):
    declared = {}
    for command in executables(profile / "home-path/bin"):
        declared.setdefault(command, set()).add("nix")
    brew = shutil.which("brew", path=path_value) or next((p for p in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if Path(p).is_file()), None)
    brew_declared, setup_missing = brew_commands(brewfiles, brew)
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
    issues = [(item, []) for item in setup_missing]
    for command, owners in sorted(declared.items()):
        providers = sorted({provider(directory / command, home, profile) for directory in directories
                            if (directory / command).is_file() and os.access(directory / command, os.X_OK)})
        if len(providers) != 1 or providers[0] not in {OWNER_PROVIDERS[owner] for owner in owners}:
            issues.append((command + " [" + ",".join(sorted(owners)) + "]", providers))
    return declared, issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--brewfile", type=Path, action="append", dest="brewfiles",
                        help="Brewfile ledger to audit; repeatable (default: this repo's Brewfile)")
    parser.add_argument("--mise-config", type=Path, default=Path(__file__).resolve().parent.parent / "config/mise/config.toml")
    parser.add_argument("--path", help="PATH to audit (default: a fresh login shell's PATH)")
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
    declared, issues = audit(args.home, profile, args.brewfiles, args.mise_config, args.path)
    for command, providers in issues:
        state = "missing" if not providers else ("owner mismatch: " if len(providers) == 1 else "duplicate: ") + ", ".join(providers)
        print(f"{command}: {state}")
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
    raise SystemExit(bool(issues or app_issues))


if __name__ == "__main__":
    main()
