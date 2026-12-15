pkgs:

let
  vi = pkgs.zsh-vi-mode;
  autopair = pkgs.zsh-autopair;
in
{
  viMode =
    if vi.version != "0.12.0" then vi
    else vi.overrideAttrs (old: {
      nativeBuildInputs = (old.nativeBuildInputs or []) ++ [ pkgs.python3 ];
      postPatch = (old.postPatch or "") + ''
        python3 - <<'PY'
        from pathlib import Path
        # Upstream embeds literal NUL bytes elsewhere in this file.
        path = Path("zsh-vi-mode.zsh")
        source = path.read_bytes()
        substitutions = (
            (b'# Define widget function', b'zmodload -i zsh/parameter\n\n# Define widget function'),
            (b'  local result=($(zle -l -L "''${widget}"))', b'  local result=''${widgets[$widget]-}'),
            (b'  if [[ ''${#result[@]} == 4 ]]; then', b'  if [[ $result == user:* ]]; then'),
            (b'    local rawfunc=''${result[4]}', b'    local rawfunc=''${result#user:}'),
            (b'    local rawcode=$(declare -f $func 2>/dev/null)', b'    local rawcode=''${functions[$func]-}'),
            (br'    [[ "$rawcode" == *"\$rawfunc"* ]]', br'    [[ "$rawfunc" == "$func" || "$rawcode" == *"\$rawfunc"* ]]'),
        )
        for original, replacement in substitutions:
            assert source.count(original) == 1, "vi-mode widget registration changed in the pinned source"
            source = source.replace(original, replacement, 1)
        path.write_bytes(source)
        PY
      '';
    });
  autopair =
    if autopair.version != "1.0-unstable-2024-07-14" then autopair
    else autopair.overrideAttrs (old: {
      nativeBuildInputs = (old.nativeBuildInputs or []) ++ [ pkgs.python3 ];
      postPatch = (old.postPatch or "") + ''
        python3 - <<'PY'
        from pathlib import Path
        path = Path("autopair.zsh")
        source = path.read_text()
        original = """AUTOPAIR_SPC_WIDGET=''${AUTOPAIR_SPC_WIDGET:-"$(bindkey " " | cut -c5-)"}
        AUTOPAIR_BKSPC_WIDGET=''${AUTOPAIR_BKSPC_WIDGET:-"$(bindkey "^?" | cut -c6-)"}
        AUTOPAIR_DELWORD_WIDGET=''${AUTOPAIR_DELWORD_WIDGET:-"$(bindkey "^w" | cut -c6-)"}
        """
        updated = """_ap_default_widget() {
          local variable=$1
          [[ -z "''${(P)variable:-}" ]] || return 0
          local -a binding
          binding=(''${(z)"$(bindkey "$2")"})
          typeset -g "$variable=''${(Q)binding[2]}"
        }
        _ap_default_widget AUTOPAIR_SPC_WIDGET ' '
        _ap_default_widget AUTOPAIR_BKSPC_WIDGET '^?'
        _ap_default_widget AUTOPAIR_DELWORD_WIDGET '^w'
        unfunction _ap_default_widget
        """
        assert source.count(original) == 1, "autopair bindings changed in the pinned source"
        path.write_text(source.replace(original, updated, 1))
        PY
      '';
    });
}
