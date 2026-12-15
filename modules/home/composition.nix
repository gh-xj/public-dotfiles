{ config, lib, ... }:
let
  cfg = config.xj.publicDotfiles;
in {
  options.xj.publicDotfiles = {
    scratchGc.enable = lib.mkOption { type = lib.types.bool; default = false; description = "Deliver a downstream-owned scratch collector package."; };
    scratchGc.package = lib.mkOption { type = lib.types.nullOr lib.types.package; default = null; description = "Complete downstream scratch-gc package; no public implementation is assumed."; };
  };
  config = lib.mkIf cfg.enable (lib.mkMerge [
    {
      assertions = [{ assertion = !cfg.scratchGc.enable || cfg.scratchGc.package != null;
        message = "scratchGc.enable requires a complete downstream package; otherwise leave public ownership disabled."; }];
    }
    (lib.mkIf cfg.scratchGc.enable {
      home.packages = [ cfg.scratchGc.package ];
      home.file.".local/bin/scratch-gc".source = "${cfg.scratchGc.package}/bin/scratch-gc";
    })
  ]);
}
