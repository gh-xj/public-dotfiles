pkgs:

let
  fake = pkgs.writeShellScriptBin "gopls" ''printf '%s\n' "$@"'';
  wrapper = import ./gopls-shared.nix { inherit pkgs; gopls = fake; idleTimeout = "37s"; };
in
pkgs.runCommand "test-gopls-shared" { } ''
  wrapped=${wrapper}/bin/gopls
  prefixed=$'-remote=auto\n-remote.listen.timeout=37s'
  expect() {
    local expected=$1 actual
    shift
    actual=$("$wrapped" "$@")
    if [[ "$actual" != "$expected" ]]; then
      printf 'Unexpected gopls argument list:\n%s\n' "$actual" >&2
      exit 1
    fi
  }
  expect "$prefixed"
  expect "$prefixed"$'\nserve' serve
  expect "$prefixed"$'\n-mode=stdio' -mode=stdio
  expect "$prefixed"$'\n-logfile\n/tmp/example log\nserve' -logfile '/tmp/example log' serve
  expect "$prefixed"$'\n-rpc.trace' -rpc.trace
  expect 'version' version
  expect $'remote\nsessions' remote sessions
  expect $'-remote=unix;/tmp/example\nserve' '-remote=unix;/tmp/example' serve
  expect $'--remote\nauto\nserve' --remote auto serve
  expect $'-listen=localhost:0\nserve' -listen=localhost:0 serve
  expect '-h' -h
  GOPLS_SHARED_DAEMON=0 expect '-rpc.trace' -rpc.trace
  touch "$out"
''
