# Apps built from source

Some open-source Mac apps sell the binary and publish the source with a local
build target. A recipe builds the latest release, signs it with a local identity
and installs it in `/Applications`.

```sh
scripts/source-app.py upgrade voiceink    # build the latest release and install it
scripts/source-app.py rollback voiceink   # put the previous app back
scripts/source-app.py check               # newer releases (also in `task doctor`)
```

## Switching from the vendor build

1. Install Xcode (App Store), accept its license
   (`sudo xcodebuild -license accept && sudo xcodebuild -runFirstLaunch`),
   install the recipe's other `needs` (`brew install cmake`), and leave room for
   tens of GB.
2. Run `scripts/source-app.py upgrade <name>`. It stops with the command to run
   if a build component is missing.
3. Grant the app its macOS permissions again and check that it works.
4. If Homebrew installed the vendor build, remove the cask from your Brewfile and
   delete only Homebrew's record: `rm -rf "$(brew --prefix)/Caskroom/<name>"`.
   Do not run `brew uninstall --cask`; it would delete the app you just built.

Upgrades are manual: a build runs whatever upstream code and build plugins the
release pulls in, and a bad release should not replace a working app unattended.

- Signing uses one self-signed identity, `Local Source Apps`, created in the
  login keychain on first use. It keeps macOS privacy grants across upgrades.
  When the signer changes (first switch from the vendor build, or a rollback to
  it) the grants are reset and must be given again. If `codesign` asks for the
  key, choose Always Allow.
- The previous app and a clone of the app data are kept in
  `~/.local/share/source-apps/<name>/previous/`, one generation only.
- Remove the app's cask from every Brewfile, or Homebrew installs a second copy
  over the built one.
- Declare the build tools (Xcode, and what the recipe lists under `needs`) in the
  overlay Brewfile of the Macs that build.

## Adding an app

Add `config/source-apps/<name>.json`: `github` (owner/repo with releases),
`bundle_id`, `app`, `needs` (commands), `build` (shell command run in the
checkout), `product` (built app, relative to the checkout), `data` and
`leftovers` (paths relative to home: backed up before install, removed after
build), and optionally `preflight` (`command` that must succeed, `fix` to print). Check first that the license allows a self-built copy to be used.

## VoiceInk

The build also needs Xcode's Metal toolchain (no sudo; a new Xcode may need it
again).

GPL-3.0; `make local` is the project's own unsigned build and compiles as
licensed. Compared with the vendor build it has no iCloud dictionary sync and no
in-app updates, and stores cloud API keys under a separate keychain name, so
re-enter any. `whisper.cpp` is built once into `~/VoiceInk-Dependencies`; delete
that folder to rebuild it for a release that needs a newer one.
