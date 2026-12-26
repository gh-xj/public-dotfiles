"""Exercise the real shell entrypoint against isolated Home Manager layouts."""
import os
import pathlib
import subprocess
import tempfile
import unittest


SCRIPT = pathlib.Path(__file__).resolve().with_name("verify-home-drift.sh")


class HomeDriftTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="home-drift-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.home = self.root / "home with spaces"
        self.manifest = self.root / "generation" / "home-files"
        self.manifest.mkdir(parents=True)
        profile = self.home / ".local/state/nix/profiles/home-manager"
        profile.parent.mkdir(parents=True)
        profile.symlink_to(self.manifest.parent)
        self.source = self.root / "source"

    def link(self, name="config", source=None):
        source = source or self.source
        (self.manifest / name).symlink_to(source)
        (self.home / name).symlink_to(self.manifest / name)

    def check(self, code=0, diagnostic=""):
        result = subprocess.run(
            ["bash", str(SCRIPT), str(self.home)],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertIn(diagnostic, result.stderr)
        if code:
            self.assertNotIn("home matches", result.stdout)
        return result

    def test_healthy_file_and_directory(self):
        self.source.write_text("config")
        self.link()
        directory = self.root / "directory"
        directory.mkdir()
        self.link("directory", directory)
        self.assertIn("2 declared paths", self.check().stdout)

    def test_matching_dangling_links_fail(self):
        self.link()
        self.check(1, "unavailable declared target: config")

    def test_missing_declared_source_with_present_live_file(self):
        self.link()
        (self.home / "config").unlink()
        (self.home / "config").write_text("local copy")
        self.check(1, "unavailable declared target: config")

    def test_missing_live_link(self):
        self.source.write_text("config")
        self.link()
        (self.home / "config").unlink()
        self.check(1, "missing: config")

    def test_wrong_live_destination(self):
        self.source.write_text("config")
        self.link()
        other = self.root / "other"
        other.write_text("config")
        (self.home / "config").unlink()
        (self.home / "config").symlink_to(other)
        self.check(1, "drifted: config")

    def test_dangling_live_target(self):
        self.source.write_text("config")
        self.link()
        (self.home / "config").unlink()
        (self.home / "config").symlink_to(self.root / "missing")
        self.check(1, "unavailable live target: config")

    def test_missing_intermediate_target(self):
        self.source.symlink_to(self.root / "missing")
        self.link()
        self.check(1, "unavailable declared target: config")

    def test_symlink_cycle(self):
        self.source.symlink_to(self.root / "cycle")
        (self.root / "cycle").symlink_to(self.source)
        self.link()
        self.check(1, "unavailable declared target: config")

    def test_mutable_content_and_unactivated_generation_do_not_drift(self):
        self.source.write_text("original")
        self.link()
        self.check()
        self.source.write_text("intentional live edit")
        unused = self.root / "unactivated" / "home-files"
        unused.mkdir(parents=True)
        (unused / "config").symlink_to(self.root / "missing")
        self.check()


if __name__ == "__main__":
    unittest.main()
