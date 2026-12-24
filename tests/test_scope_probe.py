import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROBE = Path(__file__).resolve().parents[1] / "skills/deepcheck/scripts/scope_probe.py"
GIT_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
}


class ProbeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()

    def git(self, repo, *args):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=GIT_ENV)

    def commit(self, repo, files, message="change"):
        for name, content in files.items():
            target = repo / name
            if content is None:
                target.unlink()
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", message)

    def repo(self, name="repo", files=None):
        path = self.tmp / name
        path.mkdir()
        self.git(path, "init", "-q", "-b", "main")
        self.commit(path, files or {"pkg/a/x.py": "one\n", "pkg/b/y.py": "one\n"})
        return path

    def probe(self, *args, code=0, env=None):
        run = subprocess.run([sys.executable, str(PROBE), *map(str, args)], capture_output=True, text=True,
                             encoding="utf-8", env={**GIT_ENV, **(env or {})})
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        if code:
            self.assertEqual(run.stdout, "", "a failed probe must not print a partial scope")
            self.assertTrue(run.stderr.startswith("error: "))
            return run.stderr
        return run.stdout

    # --- mode inference -------------------------------------------------
    def test_clean_default_branch_is_audit(self):
        self.assertIn("suggested_mode: audit", self.probe("--repo", self.repo()))

    def test_dirty_default_branch_is_diff(self):
        repo = self.repo()
        (repo / "new.py").write_text("x\n")
        out = self.probe("--repo", repo)
        self.assertIn("suggested_mode: diff", out)
        self.assertIn("untracked=1", out)

    def test_feature_branch_is_diff_and_path_is_module(self):
        repo = self.repo()
        self.git(repo, "checkout", "-qb", "feat")
        self.commit(repo, {"pkg/a/x.py": "one\ntwo\n"})
        out = self.probe("--repo", repo)
        self.assertIn("suggested_mode: diff", out)
        self.assertIn("(1 changed files)", out)
        self.assertIn("suggested_mode: module", self.probe("--repo", repo, "--path", "pkg/a"))

    def test_detached_head_with_changes_is_diff(self):
        repo = self.repo()
        self.git(repo, "checkout", "-q", "--detach")
        self.commit(repo, {"pkg/a/x.py": "two\n"})
        self.assertIn("suggested_mode: diff", self.probe("--repo", repo))

    # --- baseline -------------------------------------------------------
    def test_stale_local_main_does_not_widen_the_diff(self):
        upstream = self.repo("up")
        clone = self.tmp / "clone"
        self.git(self.tmp, "clone", "-q", str(upstream), str(clone))
        self.commit(upstream, {"other.py": "merged elsewhere\n"})
        self.git(clone, "fetch", "-q")
        self.git(clone, "checkout", "-qb", "feat", "origin/main")
        self.commit(clone, {"mine.py": "mine\n"})
        out = self.probe("--repo", clone)
        self.assertIn("merge_base(origin/main...HEAD)", out)
        self.assertIn("(1 changed files)", out)

    def test_unpushed_local_main_does_not_widen_the_diff(self):
        upstream = self.repo("up")
        clone = self.tmp / "clone"
        self.git(self.tmp, "clone", "-q", str(upstream), str(clone))
        self.commit(clone, {"local.py": "unpushed\n"})
        out = self.probe("--repo", clone)
        self.assertIn("suggested_mode: audit", out)
        self.assertIn("unpushed_on_default: 1 commits", out)
        self.git(clone, "checkout", "-qb", "feat")
        self.commit(clone, {"mine.py": "mine\n"})
        self.assertIn("merge_base(main...HEAD)", self.probe("--repo", clone))

    def test_base_accepts_refs_and_ranges(self):
        repo = self.repo()
        self.git(repo, "tag", "v1")
        self.commit(repo, {"pkg/a/x.py": "two\n"})
        self.git(repo, "tag", "v2")
        self.commit(repo, {"pkg/b/y.py": "two\n"})
        self.assertIn("(2 changed files)", self.probe("--repo", repo, "--base", "v1"))
        self.assertIn("(2 changed files)", self.probe("--repo", repo, "--base", "v1...HEAD"))
        out = self.probe("--repo", repo, "--base", "v1..v2")
        self.assertIn("(1 changed files)", out)
        self.assertIn("pkg/a/x.py", out.split("hotspots")[0])

    def test_two_and_three_dots_mean_what_git_diff_means(self):
        repo = self.repo()
        for name in ("a", "b"):
            self.git(repo, "checkout", "-qb", name, "main")
            self.commit(repo, {f"only_{name}.py": f"content of {name}\n"})
        self.assertIn("diff(a..b)", self.probe("--repo", repo, "--base", "a..b"))
        self.assertIn("(2 changed files)", self.probe("--repo", repo, "--base", "a..b"))
        self.assertIn("(1 changed files)", self.probe("--repo", repo, "--base", "a...b"))

    def test_dangling_origin_head_falls_back(self):
        repo = self.repo()
        self.git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
        self.git(repo, "checkout", "-qb", "feat")
        self.commit(repo, {"pkg/a/x.py": "two\n"})
        out = self.probe("--repo", repo)
        self.assertIn("default_branch: main", out)
        self.assertIn("suggested_mode: diff", out)

    def test_base_with_path_stays_a_diff(self):
        repo = self.repo()
        self.git(repo, "tag", "v1")
        self.commit(repo, {"pkg/a/x.py": "two\n", "pkg/b/y.py": "two\n"})
        out = self.probe("--repo", repo, "--base", "v1", "--path", "pkg/a")
        self.assertIn("suggested_mode: diff", out)
        self.assertIn("target_path: pkg/a", out)
        self.assertIn("(1 changed files)", out)

    def test_bad_base_fails(self):
        repo = self.repo()
        self.assertIn("nope", self.probe("--repo", repo, "--base", "nope", code=2))
        self.assertIn("nope", self.probe("--repo", repo, "--base", "main...nope", code=2))
        self.probe("--repo", repo, "--base=--all", code=2)

    def test_missing_default_branch_is_reported(self):
        repo = self.repo()
        self.git(repo, "branch", "-m", "trunk")
        self.assertIn("merge_base: unknown", self.probe("--repo", repo))

    # --- paths ----------------------------------------------------------
    def test_path_relative_to_subdirectory_or_root(self):
        repo = self.repo()
        for start, path in ((repo / "pkg", "a"), (repo / "pkg", "pkg/a"), (repo, "./pkg/a/"), (repo, repo / "pkg/a")):
            with self.subTest(start=start, path=path):
                out = self.probe("--repo", start, "--path", path)
                self.assertIn("target_path: pkg/a\n", out)
                self.assertIn("pkg/a/x.py", out)

    def test_single_file_as_repo(self):
        out = self.probe("--repo", self.repo() / "pkg/a/x.py")
        self.assertIn("target_path: pkg/a/x.py", out)
        self.assertNotIn("git: false", out)

    def test_bad_paths_fail(self):
        repo = self.repo()
        self.probe("--repo", repo, "--path", "no/such", code=2)
        self.probe("--repo", repo, "--path", "../..", code=2)
        self.probe("--repo", self.tmp / "missing", code=2)

    def test_deleted_path_is_still_reviewable(self):
        repo = self.repo()
        self.commit(repo, {"pkg/a/x.py": None})
        self.assertIn("target_path: pkg/a/x.py", self.probe("--repo", repo, "--path", "pkg/a/x.py"))

    def test_glob_characters_are_literal(self):
        repo = self.repo(files={"app/[locale]/page.tsx": "1\n", "app/l/page.tsx": "1\n"})
        out = self.probe("--repo", repo, "--path", "app/[locale]")
        self.assertIn("app/[locale]/page.tsx", out)
        self.assertNotIn("app/l/page.tsx", out)

    # --- hotspots and odd repositories ----------------------------------
    def test_hotspots_skip_deleted_files_and_noise(self):
        repo = self.repo()
        for i in range(3):
            self.commit(repo, {"gone.py": f"{i}\n", "README.md": f"{i}\n", "pkg/a/x.py": f"{i}\n"})
        self.commit(repo, {"gone.py": None})
        hotspots = self.probe("--repo", repo).split("hotspots")[1]
        self.assertIn("4  pkg/a/x.py", hotspots)
        self.assertNotIn("gone.py", hotspots)
        self.assertNotIn("README.md", hotspots)
        self.assertNotIn("weak", hotspots)

    def test_docs_only_repository_keeps_hotspots(self):
        out = self.probe("--repo", self.repo(files={"guide.md": "x\n"}))
        self.assertIn("guide.md", out)
        self.assertNotIn("noise", out)

    def test_short_history_is_flagged_as_weak_signal(self):
        self.assertIn("hotspot_signal: weak", self.probe("--repo", self.repo()))

    def test_empty_repository_and_unicode_names(self):
        repo = self.tmp / "empty"
        repo.mkdir()
        self.git(repo, "init", "-q", "-b", "main")
        self.assertIn("(no-commit)", self.probe("--repo", repo))
        self.commit(repo, {"中文 文件.py": "x\n"})
        self.assertIn("中文 文件.py", self.probe("--repo", repo))

    def test_plain_directory(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "a.py").write_text("x\n")
        self.assertIn("target_entries (1): a.py", self.probe("--repo", plain))
        self.assertIn("suggested_mode: audit", self.probe("--repo", plain, "--path", "."))
        self.assertIn("suggested_mode: module", self.probe("--repo", plain, "--path", "a.py"))
        self.assertIn("suggested_mode: module", self.probe("--repo", plain / "a.py"))
        self.probe("--repo", plain, "--path", "b.py", code=2)
        (self.tmp / "outside.py").write_text("x\n")
        self.probe("--repo", plain, "--path", "../outside.py", code=2)
        self.probe("--repo", plain, "--base", "main", code=2)

    def test_inherited_git_dir_is_ignored(self):
        repo, other = self.repo(), self.repo("other", {"other.py": "x\n"})
        out = self.probe("--repo", repo, env={"GIT_DIR": str(other / ".git")})
        self.assertIn("pkg/a/x.py", out)
        self.assertNotIn("other.py", out)

    def test_probe_leaves_the_repository_untouched(self):
        repo = self.repo()
        (repo / "pkg/a/x.py").write_text("dirty\n")

        def snapshot():
            return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in repo.rglob("*") if p.is_file()}

        before = snapshot()
        self.probe("--repo", repo)
        self.probe("--repo", repo, "--path", "pkg", "--base", "main")
        self.assertEqual(before, snapshot())


if __name__ == "__main__":
    unittest.main()
