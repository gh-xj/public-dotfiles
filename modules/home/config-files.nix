{ config, lib, pkgs, publicDotfilesDelivery, ... }:

let
  cfg = config.xj.publicDotfiles;
  operationsTaskfile = cfg.operationsTaskfile;
  inherit (publicDotfilesDelivery)
    mkGeneratedText
    mkRepoFile
    mkRepoTree
    ;
in
{
  config = lib.mkIf cfg.enable {
    home.packages = lib.optionals pkgs.stdenv.isDarwin [
      (pkgs.writeShellApplication {
        name = "apfs-size";
        runtimeInputs = [ pkgs.python3 ];
        text = ''exec python3 ${../../scripts/apfs-size.py} "$@"'';
      })
      (pkgs.writeShellApplication {
        name = "workstation-pressure";
        runtimeInputs = [ pkgs.python3 ];
        text = ''exec python3 ${../../scripts/workstation-pressure.py} "$@"'';
      })
      (pkgs.writeShellApplication {
        name = "health-snapshot";
        runtimeInputs = [ pkgs.python3 ];
        text = ''exec python3 ${../../scripts/health-snapshot.py} "$@"'';
      })
    ];
    home.file = lib.optionalAttrs pkgs.stdenv.isDarwin {
      ".amethyst.yml" = mkRepoFile ".config/amethyst/amethyst.yml";
    } // {
      "Taskfile.yml" = mkGeneratedText ''
        # Generated: common tasks plus the configured dotfiles owner.
        version: "3"
        includes:
          global:
            taskfile: ${builtins.toJSON "${cfg.repoRoot}/global/Taskfile.yml"}
            flatten: true
          dotfiles:
            taskfile: ${builtins.toJSON operationsTaskfile}
            dir: ${builtins.toJSON (builtins.dirOf operationsTaskfile)}
      '' // { force = true; };
      ".zshenv" = mkRepoFile ".zshenv" // { force = true; };
      ".zprofile" = mkRepoFile ".zprofile";
      ".zshrc" = mkRepoFile ".zshrc";
      ".bunfig.toml" = mkRepoFile ".bunfig.toml";
    };

    xdg.configFile = {
      "atuin/config.toml" = mkRepoFile ".config/atuin/config.toml";
      "bat" = mkRepoTree ".config/bat";
      "lazygit" = mkRepoTree ".config/lazygit";
      "nvim" = mkRepoTree ".config/nvim";
      "starship.toml" = mkRepoFile ".config/starship.toml";
      "uv/uv.toml" = mkRepoFile ".config/uv/uv.toml";
      "yazi" = mkRepoTree ".config/yazi";
    } // lib.optionalAttrs pkgs.stdenv.isDarwin {
      "amethyst" = mkRepoTree ".config/amethyst";
      "karabiner" = mkRepoTree ".config/karabiner";
      "raycast/scripts" = mkRepoTree ".config/raycast/scripts";
      "xj_public_raycast_scripts" = mkRepoTree ".config/raycast/scripts";
      "zed/settings.json" = mkRepoFile ".config/zed/settings.json";
      "zed/keymap.json" = mkRepoFile ".config/zed/keymap.json";
      "zed/tasks.json" = mkRepoFile ".config/zed/tasks.json";
      "zed/snippets/markdown.json" = mkRepoFile ".config/zed/snippets/markdown.json";
      "zed/themes/xj-one-theme.json" = mkRepoFile ".config/zed/themes/xj-one-theme.json";
    };
  };
}
