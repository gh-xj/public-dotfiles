{
  description = "xj's public dotfiles baseline";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";
    home-manager.url = "github:nix-community/home-manager/master";
    home-manager.inputs.nixpkgs.follows = "nixpkgs";
  };

  outputs = inputs@{ self, nixpkgs, home-manager, ... }:
  let
    systems = [ "aarch64-darwin" "x86_64-darwin" "x86_64-linux" ];
    forAllSystems = nixpkgs.lib.genAttrs systems;
    pkgsFor = system: import nixpkgs {
      inherit system;
    };
    mkExampleHome = system: home-manager.lib.homeManagerConfiguration {
      pkgs = pkgsFor system;
      extraSpecialArgs = { inherit inputs self; };
      modules = [
        self.homeModules.default
        (if nixpkgs.lib.hasSuffix "-linux" system then ./hosts/example-linux.nix else ./hosts/example.nix)
      ];
    };
    exampleHomes = forAllSystems mkExampleHome;
  in
  {
    homeModules.default = import ./modules/home;

    packageSets = import ./packages;
    lib.packageSets = self.packageSets;
    lib.tmuxPackage = import ./packages/tmux.nix;

    packages = forAllSystems (system:
      let
        pkgs = pkgsFor system;
      in
      {
        default = exampleHomes.${system}.activationPackage;
        shellTools = pkgs.buildEnv {
          name = "xj-public-shell-tools";
          paths = self.packageSets.shell pkgs;
        };
      });

    homeConfigurations = {
      example = exampleHomes.aarch64-darwin;
      example-x86_64 = exampleHomes.x86_64-darwin;
      example-linux = exampleHomes.x86_64-linux;
    };

    checks = forAllSystems (system: {
      example-home = exampleHomes.${system}.activationPackage;
      gopls-shared = import ./packages/test-gopls-shared.nix (pkgsFor system);
    });
  };
}
