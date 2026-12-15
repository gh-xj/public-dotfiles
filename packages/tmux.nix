# Keep all public consumers on a version with synchronized output and its
# redraw fixes. Use the native nixpkgs package once it reaches this version.
pkgs:
let
  lib = pkgs.lib;
  needsPin = lib.versionOlder pkgs.tmux.version "3.8a";
  tmux =
    if needsPin then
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
          (patch: !(lib.hasSuffix "tmux-control-notify-uninitialized.patch" (toString patch)))
          (old.patches or []);
      })
    else pkgs.tmux;
in
lib.makeOverridable ({ allocator ? null }:
  assert builtins.elem allocator [ null "system" "jemalloc" ];
  let
    # 3.8a requires an explicit choice on Darwin and recommends jemalloc.
    selected = if allocator != null then allocator else
      if needsPin && pkgs.stdenv.hostPlatform.isDarwin then "jemalloc" else null;
    flags = [ "--enable-jemalloc" "--disable-jemalloc" ];
  in
  if selected == null then tmux else tmux.overrideAttrs (old: {
    buildInputs = builtins.filter (input: lib.getName input != "jemalloc") (old.buildInputs or [])
      ++ lib.optional (selected == "jemalloc") pkgs.jemalloc;
    configureFlags = builtins.filter (flag: !(builtins.elem flag flags)) (old.configureFlags or [])
      ++ [ (if selected == "jemalloc" then "--enable-jemalloc" else "--disable-jemalloc") ];
  })
) {}
