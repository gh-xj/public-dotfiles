{ ... }:

{
  xj.publicDotfiles = {
    enable = true;
    repoRoot = "/home/example/public-dotfiles";
  };

  home = {
    username = "example";
    homeDirectory = "/home/example";
    stateVersion = "25.11";
  };

  programs.home-manager.enable = true;
}
