{ config, lib, pkgs, publicDotfilesDelivery, ... }:

let
  cfg = config.xj.publicDotfiles;
  packageSets = import ../../packages;
  packageSetNames = builtins.attrNames packageSets;
  gopls = cfg.gopls.sharedDaemon;
  sharedGopls = import ../../packages/gopls-shared.nix { inherit pkgs; inherit (gopls) idleTimeout; };
in
{
  options.xj.publicDotfiles.packageSets = lib.mkOption {
    type = lib.types.listOf (lib.types.enum packageSetNames);
    default = [ "shell" "dev" "ops" ];
    example = [ "shell" "dev" ];
    description = ''
      Named public package sets to install. Available sets are exported from
      the flake as packageSets.shell, packageSets.dev, and packageSets.ops.
    '';
  };
  options.xj.publicDotfiles.gopls.sharedDaemon = {
    enable = lib.mkEnableOption "a shared gopls language-server process";
    idleTimeout = lib.mkOption {
      type = lib.types.strMatching "0|([0-9]+(ms|s|m|h))+";
      default = "1m";
      description = "Idle timeout for a shared gopls daemon, such as 45s or 10m.";
    };
  };

  config = lib.mkIf cfg.enable {
    # Sets are shared across platforms; drop members the host platform cannot run.
    home.packages = [ pkgs.mise ] ++ lib.filter (lib.meta.availableOn pkgs.stdenv.hostPlatform)
      (lib.concatMap (name:
        let packages = packageSets.${name} pkgs;
        in if name == "dev" && gopls.enable then
          map (package: if lib.getName package == "gopls" then sharedGopls else package) packages
        else packages
      ) cfg.packageSets)
      ++ lib.optional pkgs.stdenv.isDarwin pkgs.pinentry_mac;
    # gpg-agent has no default pinentry. Seed the conf rather than own it: a hand-written one must
    # neither be replaced nor fail activation. The profile path outlives a store path, and gpg-agent
    # wants ~/.gnupg private.
    home.activation.seedGpgPinentry = lib.mkIf pkgs.stdenv.isDarwin (lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      if [ ! -e "$HOME/.gnupg/gpg-agent.conf" ]; then
        run mkdir -p -m 700 "$HOME/.gnupg"
        run ${pkgs.bash}/bin/bash -c 'echo "pinentry-program $1" > "$2"' _ ${lib.escapeShellArg "${config.home.homeDirectory}/.local/state/nix/profiles/home-manager/home-path/bin/pinentry-mac"} "$HOME/.gnupg/gpg-agent.conf"
        run ${pkgs.gnupg}/bin/gpgconf --kill gpg-agent
      fi
    '');
    xdg.configFile."mise/config.toml" = publicDotfilesDelivery.mkRepoFile "config/mise/config.toml";
    xdg.configFile."mise/mise.lock" = publicDotfilesDelivery.mkRepoFile "config/mise/mise.lock";
    # A plain `brew upgrade` must not replace apps that update themselves (a terminal
    # with live sessions, for one). `--greedy` or naming the cask still upgrades them.
    xdg.configFile."homebrew/brew.env" = lib.mkIf pkgs.stdenv.isDarwin {
      text = "HOMEBREW_NO_UPGRADE_AUTO_UPDATES_CASKS=1\n";
    };
  };
}
