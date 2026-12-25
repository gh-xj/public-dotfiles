{ git-remote-gcrypt }:

# Past 25 packs upstream merges them all into one. For a large repository that
# one file is over GitHub's 100 MiB limit, so the push fails for good. Keep the
# packs; the remote format is unchanged and an unpatched client still reads it.
git-remote-gcrypt.overrideAttrs (old: {
  postPatch = (old.postPatch or "") + ''
    substituteInPlace git-remote-gcrypt --replace-fail "Repack_limit=25" "Repack_limit=100000"
  '';
})
