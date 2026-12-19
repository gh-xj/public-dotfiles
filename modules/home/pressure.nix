{ config, lib, pkgs, ... }:
let
  cfg = config.xj.publicDotfiles;
  p = cfg.pressure;
  home = config.home.homeDirectory;
in {
  options.xj.publicDotfiles.pressure = {
    enable = lib.mkEnableOption "a scheduled workstation-pressure probe that notifies when swap or paging is high";
    interval = lib.mkOption { type = lib.types.ints.positive; default = 3600; description = "Seconds between probes."; };
    swapRamPercent = lib.mkOption { type = lib.types.ints.positive; default = 25; };
    uptimeDays = lib.mkOption { type = lib.types.ints.positive; default = 14; };
    cooldownHours = lib.mkOption { type = lib.types.ints.positive; default = 24; description = "Minimum hours between notifications."; };
  };
  config = lib.mkIf (cfg.enable && p.enable && pkgs.stdenv.isDarwin) {
    # Doctor's jobs section reports a stale or failed probe from the record this writes.
    launchd.agents.workstation-pressure = {
      enable = true;
      config = {
        ProgramArguments = [
          "${home}/.local/state/nix/profiles/home-manager/home-path/bin/workstation-pressure"
          "--sample" "10" "--notify"
          "--interval" (toString p.interval)
          "--swap-ram-percent" (toString p.swapRamPercent)
          "--uptime-days" (toString p.uptimeDays)
          "--cooldown-hours" (toString p.cooldownHours)
        ];
        StartInterval = p.interval;
        ProcessType = "Background";
        LowPriorityIO = true;
        Nice = 10;
        EnvironmentVariables.PATH = "${home}/.local/state/nix/profiles/home-manager/home-path/bin:/usr/bin:/bin";
      };
    };
  };
}
