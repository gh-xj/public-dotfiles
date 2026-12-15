#!/usr/bin/env python3
"""Exercise the pressure parser, thresholds, and read-only CLI using captured shapes."""
import importlib.util
import json
from pathlib import Path
import sys
from unittest.mock import patch

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("pressure", Path(__file__).with_name("workstation-pressure.py"))
pressure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pressure)
base = ("51539607552\n"
        "total = 18432.00M  used = 17431.00M  free = 1001.00M  (encrypted)\n"
        "{ sec = 1729000000, usec = 0 } Fri Oct 15 10:00:00 2024\n"
        "{ 2.59 2.70 2.36 }\n")
snapshot = pressure.parse_snapshot(base, 1729000000 + 20 * 86400)
assert snapshot == {"ram_gib": 48, "swap_used_gib": 17431 / 1024, "swap_total_gib": 18,
                    "uptime_days": 20, "load": [2.59, 2.70, 2.36]}
assert pressure.classify(snapshot, None, 25, 1000, 14) == ("high", ["swap-threshold", "review-planned-reboot"])
zero = pressure.parse_snapshot(base.replace("17431.00M", "0.00M"), 1729000000)
assert pressure.classify(zero, None, 25, 1000, 14) == ("ok", [])
assert pressure.classify(zero, {"swapins": 11, "swapouts": 1, "seconds": 10}, 25, 1000, 14)[0] == "paging"
assert pressure.classify(zero, {"swapins": 600, "swapouts": 0, "seconds": 5}, 25, 1000, 14)[0] == "paging"

first = "Swapins: 2.\nSwapouts: 1.\nCompressions: 40.\nDecompressions: 30.\n"
second = "Decompressions: 32.\nCompressions: 56.\nSwapouts: 1.\nSwapins: 90.\n"
with (patch.object(pressure, "read", side_effect=[first, second]),
      patch.object(pressure.time, "sleep"), patch.object(pressure.time, "monotonic", side_effect=[1, 11])):
    assert pressure.sample_paging(10) == {"seconds": 10, "swapins": 88, "swapouts": 0,
                                          "compressions": 16, "decompressions": 2}

with (patch.object(pressure, "read", return_value=base.replace("17431.00M", "17431.00X")),
      patch.object(sys, "argv", ["workstation-pressure", "--sample", "0"]), patch("builtins.print") as output):
    assert pressure.main() == 2
    assert json.loads(output.call_args.args[0]) == {"verdict": "unreadable"}

with (patch.object(pressure, "read", return_value=base) as reader,
      patch.object(sys, "argv", ["workstation-pressure", "--sample", "0"]), patch("builtins.print")):
    assert pressure.main() == 1
    reader.assert_called_once()
print("macOS swap snapshot, paging rate, and pressure CLI fixtures passed")
