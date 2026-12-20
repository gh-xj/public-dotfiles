{ config, lib, pkgs, ... }:

let
  cfg = config.xj.publicDotfiles;
  baseline = ../../config/macos/settings.json;
  extraDomains = cfg.macosSettings.extraDomains;
  hasExtras = extraDomains != { };
  settings = if hasExtras then
    let
      base = builtins.fromJSON (builtins.readFile baseline);
      domains = lib.mapAttrs (domain: _: (base.domains.${domain} or { }) // (extraDomains.${domain} or { }))
        (base.domains // extraDomains);
    in pkgs.writeText "macos-settings.json" (builtins.toJSON (base // { inherit domains; }))
  else baseline;
  toolSettings = if hasExtras then settings else "${cfg.repoRoot}/config/macos/settings.json";
  tool = pkgs.writeShellApplication {
    name = "macos-settings";
    runtimeInputs = [ pkgs.python3 ];
    text = ''
      ${lib.optionalString hasExtras ''
        if [[ "''${1:-}" == capture ]]; then
          echo "macos-settings: pass --data with a writable ledger before capture" >&2
          exit 2
        fi
      ''}
      exec python3 ${../../scripts/macos-settings.py} \
        --data ${lib.escapeShellArg toolSettings} "$@"
    '';
  };
in
{
  options.xj.publicDotfiles.macosSettings.extraDomains = lib.mkOption {
    type = lib.types.attrsOf (lib.types.attrsOf lib.types.anything);
    default = { };
    description = ''
      Downstream macOS settings keyed by domain and setting. Each supplied
      setting replaces the complete value for that key in the public ledger.
    '';
  };

  config = lib.mkIf (cfg.enable && pkgs.stdenv.isDarwin) {
    home.packages = [ tool ];

    home.activation.macosSettings = lib.hm.dag.entryAfter [ "linkGeneration" ] ''
      $DRY_RUN_CMD ${tool}/bin/macos-settings --data ${settings} apply
    '';
  };
}
