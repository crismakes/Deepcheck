import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InstallTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.checkout = self.tmp / "checkout"
        self.checkout.mkdir()
        shutil.copy2(ROOT / "install.sh", self.checkout)
        shutil.copytree(ROOT / "skills", self.checkout / "skills")
        self.source = self.checkout / "skills/deepcheck"

    def install(self, *args, code=0):
        run = subprocess.run(["bash", str(self.checkout / "install.sh"), *args], capture_output=True, text=True,
                             env={**os.environ, "HOME": str(self.home)})
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        return run.stdout + run.stderr

    def test_all_installs_only_to_detected_agents(self):
        (self.home / ".claude").mkdir()
        self.install()
        self.assertEqual((self.home / ".claude/skills/deepcheck").resolve(), self.source)
        self.assertEqual([p.name for p in self.home.iterdir()], [".claude"])

    def test_no_agent_is_an_error(self):
        self.assertIn("--target", self.install(code=1))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_bad_arguments_explain_themselves(self):
        self.assertIn("needs a value", self.install("--target", code=1))
        self.assertIn("invalid --target", self.install("--target", "nope", code=1))
        self.assertIn("invalid --target", self.install("--target=", code=1))
        self.assertIn("unknown option", self.install("--nope", code=1))

    def test_reinstall_switches_between_link_and_copy(self):
        dest = self.home / ".claude/skills/deepcheck"
        for args, linked in ((), True), ((), True), (("--copy",), False), (("--copy",), False), ((), True):
            self.install("--target", "claude", *args)
            self.assertEqual(dest.is_symlink(), linked)
            self.assertTrue((dest / "SKILL.md").is_file())
        self.assertTrue((self.source / "SKILL.md").is_file())
        self.assertEqual([p.name for p in dest.parent.iterdir()], ["deepcheck"])

    def test_edited_directory_is_kept_unless_forced(self):
        (self.home / ".agents").mkdir()
        dest = self.home / ".claude/skills/deepcheck"
        dest.mkdir(parents=True)
        (dest / "custom.md").write_text("mine")
        for args in ((), ("--copy",)):
            self.assertIn("custom.md", self.install(*args, code=1))
            self.assertEqual((dest / "custom.md").read_text(), "mine")
            self.assertFalse((self.home / ".agents/skills").exists(), "a conflict must not leave a partial install")
        self.install("--copy", "--force")
        self.assertFalse((dest / "custom.md").exists())

    def test_skills_directory_pointing_at_checkout_keeps_source(self):
        (self.home / ".claude").mkdir()
        (self.home / ".claude/skills").symlink_to(self.checkout / "skills")
        for args in ((), ("--copy", "--force")):
            self.assertIn("Already in place", self.install(*args))
            self.assertTrue((self.source / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
