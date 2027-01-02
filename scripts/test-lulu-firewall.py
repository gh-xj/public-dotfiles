#!/usr/bin/env python3
import importlib.util
from pathlib import Path
import plistlib
import tempfile

spec = importlib.util.spec_from_file_location("lulu", Path(__file__).with_name("lulu-firewall.py"))
lulu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lulu)

SIGNED = {"signatureStatus": 0, "signatureSigner": 3}
AD_HOC = {"signatureStatus": 0, "signatureSigner": 4}


def notes(path, address="*", port="*", info=SIGNED, action=1, listed=(), exists=True):
    rule = {"path": path, "endpointAddr": address, "endpointPort": port, "csInfo": info, "action": action}
    return lulu.concerns(rule, set(listed), lambda _: exists)


# Ordinary programs stay quiet.
assert notes("/Applications/Example.app") == []
assert notes("/nix/store/" + "a" * 32 + "-git-2.54.0/libexec/git-core/git-remote-http", "example.com", "443", AD_HOC) == []
assert notes("/usr/bin/curl", "example.com", "443") == []
assert notes("/usr/bin/curl", action=0) == []
assert notes("/Applications/Example.app", "10.0.0.5", "8080") == []
assert notes("/Applications/Example.app", "247.0.0.1", "443", listed=["247.0.0.1"]) == []
# Each concern is reported, and only that one.
assert notes("/Applications/Example.app", "8.8.4.4", "443", listed=["8.8.4.4"]) == ["on the threat list"]
assert notes("/private/tmp/x/tool") == ["runs from a temporary or download folder"]
assert notes("/Users/example/bin/tool", "example.com", "443", AD_HOC) == ["no verified signer"]
assert notes("/Users/example/bin/tool", "example.com", "443", None) == ["no verified signer"]
assert notes("/usr/bin/curl") == ["allowed everywhere, so its connections are not recorded"]
assert notes("/nix/store/" + "a" * 32 + "-git-2.54.0/libexec/git-core/git-remote-http", info=AD_HOC) == ["allowed everywhere, so its connections are not recorded"]
assert notes("/Applications/Example.app", "8.8.4.4", "4444") == ["bare IP address on an unusual port"]
assert notes("/Applications/Gone.app", exists=False) == ["program no longer exists"]

assert lulu.program("/nix/store/" + "a" * 32 + "-git-2.54.0/bin/git") == lulu.program("/nix/store/" + "b" * 32 + "-git-2.56.1/bin/git") == "nix:git/bin/git"

line = '{"eventMessage": "blocked /nix/store/%s-curl-8.1.0/bin/curl -> 8.8.4.4:443 (rule: (null))"}'
assert lulu.blocks([line % ("a" * 32), line % ("b" * 32), '{"eventMessage": "loaded 38 rules"}', '{"count":2,"finished":1}', ""]) == {("nix:curl/bin/curl", "8.8.4.4:443"): 2}

gone = '{"eventMessage": "blocked (null) -> 8.8.4.4:443 (rule: (null))"}'
assert lulu.blocks([gone]) == {("a program that had already exited", "8.8.4.4:443"): 1}


def setup_commands(changed, problems, log=()):
    """Run setup() against a fake Mac; return the commands it would have run."""
    ran, answers, pids = [], iter(problems), iter(["1", "1", "2", "2", "2"])
    lulu.os.path.exists = lambda _: True
    lulu.differences = lambda: changed
    lulu.log_problem = lambda: log
    lulu.blocking_problem = lambda: next(answers)
    lulu.filter_pid = lambda: next(pids)
    lulu.time.sleep = lambda _: None
    lulu.status = lambda: 0
    lulu.subprocess.run = lambda command, **_: ran.append(command[1])
    lulu.setup()
    return ran


with tempfile.TemporaryDirectory() as folder:
    lulu.LOG_PLIST = f"{folder}/log.plist"
    assert len(lulu.log_problem()) == 1  # no file
    Path(lulu.LOG_PLIST).write_bytes(b"not a plist")
    assert len(lulu.log_problem()) == 1
    Path(lulu.LOG_PLIST).write_bytes(plistlib.dumps({"DEFAULT-OPTIONS": {"TTL": {"Default": 1}}}))
    assert len(lulu.log_problem()) == 1
    Path(lulu.LOG_PLIST).write_bytes(plistlib.dumps(lulu.LOG_SETTING))
    assert lulu.log_problem() == []

real = lulu.os.path.exists, lulu.time.sleep, lulu.subprocess.run
assert setup_commands([], [[]]) == []  # all is well
assert setup_commands([], [["blocking was not tested, offline"]]) == []  # a restart would lose a good list
assert setup_commands([], [[lulu.NOT_LOADED], []]) == ["pkill"]
assert setup_commands([], [[]], ["log not kept"]) == ["mkdir", "tee", "chmod"]  # the filter keeps running
assert setup_commands(["blockList: ''"], [[]]) == ["defaults"] * len(lulu.SETTINGS) + ["chmod", "pkill"]
lulu.os.path.exists, lulu.time.sleep, lulu.subprocess.run = real

uid = plistlib.UID
archive = {"$top": {"root": uid(1)}, "$objects": [
    "$null", {"NS.keys": [uid(2)], "NS.objects": [uid(3)]}, "rules", {"NS.objects": [uid(4)]},
    {"$class": uid(0), "path": uid(5), "pid": uid(0), "creation": uid(6)}, "/bin/example", {"NS.time": 1.5}]}
assert lulu.unarchive(archive) == {"rules": [{"path": "/bin/example", "pid": None, "creation": 1.5}]}
print("LuLu review, archive, block-log and setup fixtures passed")
