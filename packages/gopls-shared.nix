{ pkgs, gopls ? pkgs.gopls, idleTimeout }:

pkgs.writeShellScriptBin "gopls" ''
  real=${gopls}/bin/gopls
  original=("$@")
  passthrough() { exec "$real" "''${original[@]}"; }

  [[ "''${GOPLS_SHARED_DAEMON:-}" != 0 ]] || passthrough
  for arg in "$@"; do
    case "$arg" in
      -remote|--remote|-remote=*|--remote=*|-listen|--listen|-listen=*|--listen=*) passthrough ;;
    esac
  done

  while (($#)); do
    case "$1" in
      --) shift; break ;;
      -h|--help|-help) passthrough ;;
      -*=*) shift ;;
      -debug|--debug|-logfile|--logfile|-mode|--mode|-otel|--otel|\
      -mcp.listen|--mcp.listen|-profile.*|--profile.*|-remote.*|--remote.*)
        (($# >= 2)) || passthrough
        shift 2 ;;
      -v|-vv|-verbose|--verbose|-veryverbose|--veryverbose|-rpc.trace|--rpc.trace) shift ;;
      -*) passthrough ;;
      *) break ;;
    esac
  done

  if [[ "''${1:-serve}" == serve ]]; then
    exec "$real" -remote=auto ${pkgs.lib.escapeShellArg ("-remote.listen.timeout=" + idleTimeout)} "''${original[@]}"
  fi
  passthrough
''
