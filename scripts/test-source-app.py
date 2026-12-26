#!/usr/bin/env python3
"""source-app install and rollback keep the previous app and data."""
import importlib.util
from pathlib import Path
import tempfile

spec = importlib.util.spec_from_file_location("source_app", Path(__file__).with_name("source-app.py"))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def fake_app(path, marker):
    path.mkdir(parents=True)
    (path / "marker").write_text(marker)


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    tool.HOME, tool.APPS = root / "home", root / "Applications"
    tool.quit_app = lambda app: None
    tool.requirement = lambda app: "same signer"
    tool.finish = lambda recipe, target, old: None
    real_run = tool.run
    tool.run = lambda *command, **kwargs: real_run(*(["cp", "-R", *command[1:]] if command[0] == "ditto" else command), **kwargs)
    recipe = {"app": "Demo.app", "data": ["data"]}
    fake_app(tool.APPS / "Demo.app", "old")
    fake_app(tool.HOME / "data", "history")
    fake_app(root / "built.app", "new")

    tool.install("demo", recipe, root / "built.app")
    previous = tool.work_dir("demo") / "previous"
    assert (tool.APPS / "Demo.app/marker").read_text() == "new"
    assert (previous / "Demo.app/marker").read_text() == "old"
    assert (previous / "data/marker").read_text() == "history"

    tool.rollback("demo", recipe)
    assert (tool.APPS / "Demo.app/marker").read_text() == "old"
    assert (previous / "rolled-back-Demo.app/marker").read_text() == "new"
print("source-app: install and rollback ok")
