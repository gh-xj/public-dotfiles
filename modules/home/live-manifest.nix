{ lib }:

# Parse a manifest of $HOME-relative, repo-relative live-link paths: one per
# line, blank lines and lines starting with # ignored. Evaluation fails on
# absolute paths, ".." components and duplicates.
text:
let
  entries = builtins.filter (line: line != "" && !(lib.hasPrefix "#" line))
    (map lib.strings.trim (lib.splitString "\n" text));
  check = rel:
    if lib.hasPrefix "/" rel || lib.hasPrefix "~" rel then
      throw "live-link manifest: path must be repo-relative, got '${rel}'"
    else if builtins.elem ".." (lib.splitString "/" rel) then
      throw "live-link manifest: '..' is not allowed in '${rel}'"
    else rel;
  checked = map check entries;
  duplicates = lib.unique (builtins.filter (rel: builtins.length (builtins.filter (other: other == rel) checked) > 1) checked);
in
if duplicates != [ ] then
  throw "live-link manifest: duplicate entries: ${lib.concatStringsSep ", " duplicates}"
else checked
