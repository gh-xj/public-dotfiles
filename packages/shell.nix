pkgs:
let plugins = import ./zsh-plugins.nix pkgs; in [
  pkgs.bash
  pkgs.bat
  pkgs.btop
  # GNU stat, date and arch would shadow the macOS ones that scripts and agents write for.
  (pkgs.symlinkJoin {
    name = "coreutils-keeping-system-stat-date";
    paths = [ pkgs.coreutils ];
    postBuild = "rm -f $out/bin/stat $out/bin/date $out/bin/arch"; # arch: new in the 2026-12 nixpkgs
  })
  pkgs.eza
  pkgs.fastfetch
  pkgs.fd
  pkgs.fzf
  pkgs.git
  pkgs."git-lfs"
  (pkgs.callPackage ./git-remote-gcrypt.nix { })
  pkgs.gnupg
  pkgs.glow
  pkgs.hyperfine
  pkgs.jq
  pkgs.ripgrep
  pkgs.starship
  pkgs.tealdeer
  (pkgs.callPackage ./yazi.nix { })
  pkgs.witr # which agent session or job started a process
  pkgs."yq-go"
  pkgs.zoxide
  pkgs.zsh
  plugins.autopair
  pkgs."zsh-autosuggestions"
  pkgs."zsh-fzf-tab"
  pkgs."zsh-syntax-highlighting"
  plugins.viMode
] ++ pkgs.lib.optional pkgs.stdenv.isLinux pkgs.trash-cli # macOS: /usr/bin/trash fills the Finder Trash
