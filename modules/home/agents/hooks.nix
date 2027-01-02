{ config, lib, pkgs, publicDotfilesDelivery, ... }:

let
  cfg = config.xj.publicDotfiles.agents.hooks;
  inherit (publicDotfilesDelivery) mkRepoFile mkMergedSettingsActivation;
  paneTitle = pkgs.writeShellApplication {
    name = "agent-pane-title";
    runtimeInputs = [ pkgs.python3 ];
    text = ''PYTHONPATH=${../../../scripts/lib} exec python3 ${../../../scripts/agent-pane-title.py} "$@"'';
  };
  session = pkgs.writeShellApplication {
    name = "agent-session";
    runtimeInputs = [ pkgs.python3 pkgs.git paneTitle ];
    text = ''exec python3 ${../../../scripts/agent-session.py} "$@"'';
  };
in
{
  config = lib.mkIf cfg.enable {
    home.file = {
      ".claude/statusline-command.sh" = mkRepoFile ".claude/statusline-command.sh";
      ".local/bin/agent-pane-title".source = "${paneTitle}/bin/agent-pane-title";
      ".local/bin/agent-session".source = "${session}/bin/agent-session";
      # Out-of-store: edits to scripts/agent-guard.py apply without a switch.
      ".local/bin/agent-align-rewake" = mkRepoFile "scripts/align-rewake.sh";
      ".local/bin/agent-guard" = mkRepoFile "scripts/agent-guard.py";
      ".local/bin/agent-job" = mkRepoFile "scripts/agent-job.py";
      ".local/bin/agent-handoff" = mkRepoFile "scripts/agent-handoff.py";
      ".local/bin/agent-pending" = mkRepoFile "scripts/agent-pending.py";
      ".local/bin/agent-queue" = mkRepoFile "scripts/agent-queue.py";
      ".local/bin/agent-rex-resume" = mkRepoFile "scripts/rex-resume-hook.py";
      # Not ~/.local/bin: that path belongs to Claude's installer-managed binary.
      ".local/share/claude-shape/claude" = mkRepoFile "scripts/claude-shape.py";
    };
    home.packages = [ paneTitle session ];
    # Clears pending-list items that resolved on their own (a sent Gmail draft). Read-only towards mail;
    # agent-job records a failed check for doctor.
    launchd.agents.agent-pending-check = lib.mkIf pkgs.stdenv.isDarwin {
      enable = true;
      config = {
        ProgramArguments = [
          "${config.home.homeDirectory}/.local/bin/agent-job" "pending-check" "--expires" "1h" "--timeout" "5m" "--"
          "${config.home.homeDirectory}/.local/bin/agent-pending" "check"
        ];
        StartInterval = 600;
        # The .work items it reads may be online-only in Dropbox.
        MaterializeDatalessFiles = true;
        ProcessType = "Background";
        LowPriorityIO = true;
        Nice = 10;
        # gws and its node runtime come from mise.
        EnvironmentVariables.PATH =
          "${config.home.homeDirectory}/.local/share/mise/shims:${config.home.homeDirectory}/.local/state/nix/profiles/home-manager/home-path/bin:/usr/bin:/bin";
      };
    };
    home.activation.mergeCodexHooks = lib.mkIf config.xj.publicDotfiles.agents.codexHooks.seed.enable (mkMergedSettingsActivation {
      target = "${config.home.homeDirectory}/.codex/hooks.json";
      targetDir = "${config.home.homeDirectory}/.codex";
      sourceRel = "config/codex/hooks.json";
      baseName = "codex-hooks.json";
      legacyStorePatterns = [ "/nix/store/*" "${config.xj.publicDotfiles.repoRoot}/config/codex/hooks.json" ];
    });
    home.activation.mergeClaudeSettings = lib.mkIf config.xj.publicDotfiles.agents.claudeSettings.seed.enable (mkMergedSettingsActivation {
      target = "${config.home.homeDirectory}/.claude/settings.json";
      targetDir = "${config.home.homeDirectory}/.claude";
      sourceRel = "config/claude/settings.json";
      baseName = "claude-settings.json";
      legacyStorePatterns = [
        "/nix/store/*"
        "${config.xj.publicDotfiles.repoRoot}/.claude/settings.json"
        "${config.xj.publicDotfiles.repoRoot}/config/claude/settings.json"
      ];
    });
  };
}
