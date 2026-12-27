# LuLu outbound firewall

LuLu asks about, records or blocks connections that programs make to the
internet. The shared setup is quiet: a connection without a rule is allowed and
recorded, so unattended jobs never wait for an answer. Addresses on the threat
list are blocked even in quiet mode.

## Set up a Mac

1. `task apps` installs the app.
2. By hand, once: `open -a LuLu`, approve its network extension in System
   Settings > General > Login Items & Extensions, allow it to filter network
   content, and keep LuLu's default options.
3. `lulu-firewall setup` writes the shared settings (sudo) and restarts the
   filter. Running it again changes nothing. `lulu-firewall status` checks.

## Review

`lulu-firewall review --days 7` groups the recorded connections by program and
marks the ones worth a look. A mark is a reason to check, not a verdict. Its
output shows which services the owner uses: keep it out of this repo.

Edit or delete rules in LuLu's Rules window. Leave quiet mode only once the
marked programs are settled; until then new programs are recorded, not stopped.

## Limits

- A program with an allow-everything rule is not recorded. LuLu makes such rules
  for Apple programs and for apps installed before it. Do not add them for
  `curl`, `ssh`, `node` or `python`: malware borrows those.
- LuLu takes one list. This is HaGeZi's threat-intelligence IP list, because
  LuLu can match host names only for some programs. LuLu reloads it daily and
  matches exact addresses. If the download fails, nothing is blocked by it.
- Rules for Nix programs contain the store path, so an update records them anew;
  the review groups them again.
- No maintained shared rule set for LuLu 2 or later was found (2026-12-26).

Undo: turn off the list or quiet mode in LuLu's settings, or choose Uninstall
from its menu.
