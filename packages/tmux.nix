# Keep all public consumers on a version with synchronized output and its
# redraw fixes. Use the native nixpkgs package once it reaches this version.
pkgs:
if pkgs.lib.versionOlder pkgs.tmux.version "3.8a" then
  pkgs.tmux.overrideAttrs (old: rec {
    version = "3.8a";
    src = pkgs.fetchFromGitHub {
      owner = "tmux";
      repo = "tmux";
      tag = version;
      hash = "sha256-mRgO/v2xjkkzmH5PjkQXJ3yjW4JzDM7ocHID/O/1cM8=";
    };
    # 3.8a already checks that the control client has initialized its state.
    patches = builtins.filter
      (patch: !(pkgs.lib.hasSuffix "tmux-control-notify-uninitialized.patch" (toString patch)))
      (old.patches or []);
    # tmux 3.8a requires an explicit allocator choice on macOS and recommends
    # jemalloc because of a system calloc issue.
    buildInputs = (old.buildInputs or []) ++ pkgs.lib.optional pkgs.stdenv.hostPlatform.isDarwin pkgs.jemalloc;
    configureFlags = (old.configureFlags or []) ++ pkgs.lib.optional pkgs.stdenv.hostPlatform.isDarwin "--enable-jemalloc";
  })
else
  pkgs.tmux
