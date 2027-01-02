import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


class CiConfigTests(unittest.TestCase):
    def test_ci_workflow_runs_python_tests_and_actionlint(self):
        ci = ROOT / '.github/workflows/ci.yml'
        self.assertTrue(ci.exists())
        text = ci.read_text()
        self.assertIn('pull_request:', text)
        self.assertIn('push:', text)
        self.assertIn('unittest discover -s tests', text)
        self.assertIn('actionlint', text)
        self.assertIn('8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8', text)

    def test_dependabot_tracks_github_actions_weekly(self):
        dep = ROOT / '.github/dependabot.yml'
        self.assertTrue(dep.exists())
        text = dep.read_text()
        self.assertIn('package-ecosystem: "github-actions"', text)
        self.assertIn('directory: "/"', text)
        self.assertIn('interval: "weekly"', text)

    def test_update_publish_runs_tests_before_pushing(self):
        workflow = (ROOT / '.github/workflows/update.yml').read_text()
        publish = workflow.split('  publish:\n', 1)[1]
        self.assertIn('runs-on: macos-latest', publish)
        self.assertIn('unittest discover -s tests', publish)
        self.assertLess(publish.index('unittest discover -s tests'), publish.index('push origin'))

    def test_update_schedule_runs_once_hourly_off_peak(self):
        workflow = (ROOT / '.github/workflows/update.yml').read_text()
        self.assertIn("- cron: '7 * * * *'", workflow)
        self.assertIn('cancel-in-progress: false', workflow)
        desktop = workflow.split('  desktop:\n', 1)[1].split('  publish:\n', 1)[0]
        self.assertIn("needs.check-desktop.outputs.version != ''", desktop)

    def test_update_run_name_and_commit_subject_include_upstream_versions(self):
        import os
        workflow = (ROOT / '.github/workflows/update.yml').read_text()
        self.assertIn('\nrun-name: ', '\n' + workflow)

        lines = workflow.splitlines()
        idx = next(i for i, l in enumerate(lines) if l.strip() == '- name: Commit verified updates')
        run_idx = next(i for i in range(idx, len(lines)) if lines[i].strip().startswith('run: |'))
        script_lines = []
        for line in lines[run_idx + 1:]:
            if line.startswith('          ') or line.strip() == '':
                script_lines.append(line[10:])
            else:
                break
        script = '\n'.join(script_lines)

        def make_repo(base, formula_v, cask_v):
            subprocess.run(['git', 'init', '-q', '-b', 'main', base], check=True)
            for sub in ('Formula', 'Casks', 'candidate/Formula', 'candidate/Casks'):
                (Path(base) / sub).mkdir(parents=True, exist_ok=True)
            Path(base, 'Formula/zenshi.rb').write_text(f'url "https://github.com/Zenshi-dev/zenshi/releases/download/v{formula_v}/sidecar.tar.gz"\n')
            Path(base, 'Casks/zenshi-desktop.rb').write_text(f'cask "zenshi-desktop" do\n  version "{cask_v}"\nend\n')
            subprocess.run(['git', '-C', base, 'add', '.'], check=True)
            subprocess.run(['git', '-C', base, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'init'], check=True)
            bare = base + '-remote.git'
            subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', bare], check=True)
            subprocess.run(['git', '-C', base, 'remote', 'add', 'origin', bare], check=True)
            subprocess.run(['git', '-C', base, 'push', '-q', 'origin', 'main'], check=True)
            return bare

        cases = [
            (True, True, '0.1.46', '0.1.47', 'Update Zenshi CLI to 0.1.46 and desktop Cask to 0.1.47'),
            (True, False, '0.1.48', '0.1.45', 'Update Zenshi CLI to 0.1.48'),
            (False, True, '0.1.45', '0.1.49', 'Update Zenshi desktop Cask to 0.1.49'),
        ]
        for pub_cli, pub_desktop, cli_v, cask_v, expected_subject in cases:
            with tempfile.TemporaryDirectory() as tmp:
                repo_dir = str(Path(tmp) / 'tap')
                make_repo(repo_dir, '0.1.44', '0.1.44')
                Path(repo_dir, 'candidate/Formula/zenshi.rb').write_text(
                    f'url "https://github.com/Zenshi-dev/zenshi/releases/download/v{cli_v}/sidecar.tar.gz"\n')
                Path(repo_dir, 'candidate/Casks/zenshi-desktop.rb').write_text(
                    f'cask "zenshi-desktop" do\n  version "{cask_v}"\nend\n')
                env = dict(os.environ, PUBLISH_CLI=str(pub_cli).lower(), PUBLISH_DESKTOP=str(pub_desktop).lower(),
                           GH_TOKEN='dummy', DEFAULT_BRANCH='main')
                r = subprocess.run(['bash', '-c', script], cwd=repo_dir, env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(r.returncode, 0, r.stderr)
                subject = subprocess.check_output(['git', '-C', repo_dir, 'log', '-1', '--format=%s'], text=True).strip()
                self.assertEqual(subject, expected_subject)
                formula_now = Path(repo_dir, 'Formula/zenshi.rb').read_text()
                cask_now = Path(repo_dir, 'Casks/zenshi-desktop.rb').read_text()
                self.assertIn(f'v{cli_v if pub_cli else "0.1.44"}/', formula_now)
                self.assertIn(f'version "{cask_v if pub_desktop else "0.1.44"}"', cask_now)

    def test_tests_pass_after_version_bump(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'tap'
            root.mkdir()
            shutil.copytree(ROOT / 'tests', root / 'tests')
            shutil.copytree(ROOT / 'scripts', root / 'scripts')
            shutil.copytree(ROOT / 'Casks', root / 'Casks')
            shutil.copytree(ROOT / 'Formula', root / 'Formula')
            cask = root / 'Casks/zenshi-desktop.rb'
            import re
            bumped = re.sub(r'^  version "[0-9.]+"', '  version "0.1.99"', cask.read_text(), count=1, flags=re.M)
            bumped = re.sub(r'^  sha256 "[0-9a-f]{64}"', '  sha256 "' + 'b' * 64 + '"', bumped, count=1, flags=re.M)
            cask.write_text(bumped)
            result = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_public_cask.py'],
                                    cwd=root, capture_output=True, text=True, timeout=40)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
