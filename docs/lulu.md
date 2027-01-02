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
3. `lulu-firewall setup` writes the shared settings (sudo), asks macOS to keep
   LuLu's log for 30 days, and restarts the filter. Running it again changes
   nothing, unless the list is not loaded: then it restarts the filter.
   `lulu-firewall status` checks all this, and tries a listed address nobody can
   reach: LuLu must refuse it at once.

## Review

`lulu-firewall review --days 7` groups the recorded connections by program and
marks the ones worth a look. A mark is a reason to check, not a verdict. Its
output shows which services the owner uses: keep it out of this repo.

It ends with what LuLu blocked. Only the system log has that. A busy Mac drops it
within hours, so `setup` asks macOS to keep LuLu's part for 30 days. That helps
but is no guarantee: macOS still deletes log files when its store is full. On
2027-01-02 two whole days of that week were gone. No blocks listed for a day does
not prove that there were none.

Edit or delete rules in LuLu's Rules window. Leave quiet mode only once the
marked programs are settled; until then new programs are recorded, not stopped.

## Limits

- A program with an allow-everything rule is not recorded. LuLu makes such rules
  for Apple programs and for apps installed before it. Do not add them for
  `curl`, `ssh`, `node` or `python`: malware borrows those.
- LuLu 4.6.0 turns the list off when its Settings window closes while the block
  list field is empty. It is empty until you open the Lists page, and stays empty
  there if the settings changed after LuLu first showed this window. So open
  Lists before you close Settings. If the box is off or the address is missing,
  tick the box, go to Rules and back to Lists, and close only when the address
  shows. `lulu-firewall setup` puts a lost list back.
- The list has IPv4 addresses only, so a connection over IPv6 is never matched.
- LuLu takes one list. This is HaGeZi's threat-intelligence IP list, because
  LuLu can match host names only for some programs. LuLu reloads it daily and
  matches exact addresses. If that one download fails, LuLu blocks nothing until
  the next one a day later. To load the list at once without sudo, press Return
  in the block list field on the Lists page.
- Rules for Nix programs contain the store path, so an update records them anew;
  the review groups them again.
- No maintained shared rule set for LuLu 2 or later was found (2026-12-26).

Undo: turn off the list or quiet mode in LuLu's settings, or choose Uninstall
from its menu. For the log:
`sudo rm /Library/Preferences/Logging/Subsystems/com.objective-see.lulu.plist`.
