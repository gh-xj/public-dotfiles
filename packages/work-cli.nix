{ buildGoModule, fetchFromGitHub, lib }:

buildGoModule rec {
  pname = "work-cli";
  version = "0.11.0";

  src = fetchFromGitHub {
    owner = "gh-xj";
    repo = "work";
    rev = "v${version}";
    hash = "sha256-kw24T0chHK5brjds0UBF9xmWtwSvsvulZCJ8Ju/im50=";
  };

  vendorHash = "sha256-97TzBn+JtSjCkA0CORFE8Rb8OGKg7qBJsEFEnBut8Kk=";

  subPackages = [ "cmd/work" ];
  ldflags = [
    "-s"
    "-w"
    "-X github.com/gh-xj/work/internal/workcli.appVersion=v${version}"
  ];

  meta = {
    description = "Local-first work tracker CLI for repo-local .work stores";
    homepage = "https://github.com/gh-xj/work";
    license = lib.licenses.mit;
    mainProgram = "work";
  };
}
