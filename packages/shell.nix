pkgs:
let plugins = import ./zsh-plugins.nix pkgs; in [
  pkgs.bash
  pkgs.bat
  pkgs.btop
  pkgs.coreutils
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
  pkgs.trash-cli
  (pkgs.callPackage ./yazi.nix { })
  pkgs."yq-go"
  pkgs.zoxide
  pkgs.zsh
  plugins.autopair
  pkgs."zsh-autosuggestions"
  pkgs."zsh-fzf-tab"
  pkgs."zsh-syntax-highlighting"
  plugins.viMode
]
