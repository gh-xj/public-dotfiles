{ config, lib, pkgs, publicDotfilesDelivery, ... }:

let
  cfg = config.xj.publicDotfiles;
  lane = pkgs.writeShellApplication {
    name = "lane";
    runtimeInputs = [ pkgs.python3 ];
    text = ''PYTHONPATH=${../../scripts/lib} exec python3 ${../../scripts/lane.py} "$@"'';
  };
in
{
  config = lib.mkIf cfg.enable {
    home.packages = [ lane ];

    xdg.configFile = lib.optionalAttrs pkgs.stdenv.isDarwin {
      "ghostty/user.conf" = publicDotfilesDelivery.mkRepoFile ".config/ghostty/config";
      "rex/init.lua" = publicDotfilesDelivery.mkRepoFile ".config/rex/init.lua";
      "rex/fzf-url.sh" = publicDotfilesDelivery.mkRepoFile ".config/rex/fzf-url.sh";
    };

    programs.ghostty = {
      enable = pkgs.stdenv.isDarwin;
      package = null;
      settings."config-file" = [ "${config.xdg.configHome}/ghostty/user.conf" ];
    };
  };
}
