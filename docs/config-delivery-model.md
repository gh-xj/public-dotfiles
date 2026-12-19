# Config Delivery Model

`public-dotfiles` has two configuration delivery kinds:

| Kind | Use for | Helper |
| --- | --- | --- |
| Live repo link | Every hand-edited config; repo edits take effect without evaluation or apply | `mkRepoFile`, `mkRepoTree` |
| Writable settings | App-written files; declared JSON keys are re-merged each apply, other seeds are written once | `mkMergedSettingsActivation`, `mkMutableSeedActivation` |

Generated artifacts are not a third config kind. They are limited to derived
data, executable/package links, and small, clearly named stubs carrying Nix
store paths or composed option values. A generated stub includes or sources a
live repo file for all hand-edited settings.

## Placement Rules

1. Use writable settings only when the app must write trust, session, auth, or
   runtime state into the target; prefer the merge helper for JSON.
2. Use a live repo link for every other hand-edited config.
3. Keep generated artifacts minimal and never copy hand-edited config into them.

The generation check resolves nested Git-visible links inside repo-owned
config trees. Declare the prerequisites a config needs in its owning module.
Ignored app caches and runtime files stay outside the generation check.

## Mutable Activation Ownership

Mutable agent links detach before old-generation cleanup; any set `DRY_RUN`
leaves them intact. Explicit seed opt-outs and downstream `home.file` ownership
win, and unproven foreign links are untouched. Ghostty's parent directory is
checked before link collision handling.

## Live Checkout Is the Config Source

With live repo links the working-tree branch and HEAD are the live config
source. Check out the target branch before `home-manager switch`, and do the
same when migrating or switching branches. `task doctor` reports the checked-out
branch, warns on `live_checkout` head drift (`--expect-branch` or
`PUBLIC_DOTFILES_EXPECTED_BRANCH`), fails during a rebase or merge, and warns
when a plain `git pull` could rewrite the checkout in place; it never switches
branches.
