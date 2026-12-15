---
name: config-manager
description: "Use for dotfile and macOS setup work in public-dotfiles: finding which layer owns a config (Home Manager module, Brewfile, mise, macOS settings), changing and applying it, package ledgers, default apps, agent config, and storage cleanup."
---

# Config Manager

## Who owns what

| Layer | Owns | Reaches `$HOME` by |
| --- | --- | --- |
| Home Manager module `xj.publicDotfiles` | app configs, shell, scripts, agent policy and rules | `task apply` |
| `Brewfile` | native apps | `task apps` |
| `config/mise/config.toml` | runtimes and pinned CLI tools | `task apps` |
| `config/macos/settings.json` | user-level macOS defaults | `task apply`; `task capture` reads them back |
| Downstream overlay (a separate repo) | machine, account, work and secret data | its own flake importing the public module |

Find the owner of a live path with `readlink -f ~/<path>`. A Home Manager store
path or an out-of-store link into this checkout means this repo; anything else
is a downstream or app-owned file. Never edit a generated file or a live home
symlink; edit the repo source.

## Changing config

1. Decide the layer first. Machine, account, company or secret data is not
   public; send it to the downstream owner.
2. Edit repo sources only, then run `task check`, `task plan` and
   `task doctor`. Run `task apply` only when asked. `task apps` may prompt and
   needs a human.
3. Commit per `AGENTS.md`: lead session on `main`, `agent/*` worktrees
   otherwise, explicit paths, no amend, rebase, reset or push without direction.
4. After a non-trivial change, update the doc an agent reads next time
   (`docs/`, not a new file per change).

## Packages and tools

- Native apps go in `Brewfile`, shell tools in Nix, runtimes in `mise`.
- A vendor `npm install -g` or installer that appends PATH lines can shadow a
  mise pin; align the pin instead of keeping both.

## Default apps

Policy lives in `config/macos/default-openers.duti`; see
`docs/default-openers.md`. Set one with `duti -s <bundle-id> <UTI> all`,
preferring the dynamic UTI macOS reports. Bundle id:
`osascript -e 'id of app "Name"'`.

## Agent config

Mutable agent settings and app-owned files are preserved, not claimed. Policy
and rules come from this repo; settings the app writes stay out of store.

## Storage

Size by apparent versus private bytes (`df` delta or `apfs-size`, never `du`).
Delete only after naming the owner of the path.
