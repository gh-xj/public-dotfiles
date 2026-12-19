pkgs:

if pkgs.lib.versionAtLeast pkgs.neovim.version "0.13.0" then
  pkgs.neovim
else
  let
    # Keep the bundle of grammars that matches the 0.13.0 test suite while
    # the pinned nixpkgs still packages Neovim 0.12.
    grammar = owner: name: release: hash: pkgs.fetchurl {
      url = "https://github.com/${owner}/tree-sitter-${name}/archive/v${release}.tar.gz";
      inherit hash;
    };
    communityGrammar = grammar "tree-sitter-grammars";
    editor = (pkgs.neovim-unwrapped.override {
      treesitter-parsers = {
        c.src = communityGrammar "c" "0.24.3"
          "sha256:5dfc26299754bfec28fc91db880a16b32c67be28eef728222978b5ae923a00f7";
        diff.src = communityGrammar "diff" "0.2.0"
          "sha256:6092f7fd11e186d96d3c130fdbe8d03cfc426ee9cc62cf4a2112571b1b0372e6";
        lua.src = communityGrammar "lua" "0.5.0"
          "sha256:cf01b93f4b61b96a6d27942cf28eeda4cbce7d503c3bef773a8930b3d778a2d9";
        vim.src = communityGrammar "vim" "0.8.1"
          "sha256:93cafb9a0269420362454ace725a118ff1c3e08dcdfdc228aa86334b54d53c2a";
        vimdoc.src = grammar "neovim" "vimdoc" "4.3.0"
          "sha256:4c46119abf86fcb29bc66878eb9a37666a936589769bea2b76308cd2119dfaf5";
        query.src = communityGrammar "query" "0.8.0"
          "sha256:c2b23b9a54cffcc999ded4a5d3949daf338bebb7945dece229f832332e6e6a7d";
        markdown.src = communityGrammar "markdown" "0.5.4"
          "sha256:481ce2c1cce7b1130bc8455c186052bd0fa461f1ff488666994c6a3da7fca2ac";
      };
    }).overrideAttrs (old: {
      version = "0.13.0";
      # The nixpkgs wrapper removes share/applications/nvim.desktop, which
      # Neovim 0.13 no longer installs on Linux; keep an empty placeholder so
      # desktop integration finds the entry. Darwin output is unchanged.
      postInstall = (old.postInstall or "") + pkgs.lib.optionalString pkgs.stdenv.isLinux ''
        mkdir -p $out/share/applications
        touch $out/share/applications/nvim.desktop
      '';
      src = pkgs.fetchFromGitHub {
        owner = "neovim";
        repo = "neovim";
        rev = "v0.13.0";
        hash = "sha256-eV7Ur/mQdD7X5rk3MNDKn+If/b/e72tuX1P+AM25z6I=";
      };
    });
  in
  pkgs.wrapNeovim editor { }
