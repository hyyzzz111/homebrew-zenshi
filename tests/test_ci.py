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

    def test_update_schedule_polls_every_fifteen_minutes_off_peak(self):
        workflow = (ROOT / '.github/workflows/update.yml').read_text()
        self.assertIn("- cron: '7-52/15 * * * *'", workflow)
        self.assertIn('cancel-in-progress: false', workflow)
        desktop = workflow.split('  desktop:\n', 1)[1].split('  publish:\n', 1)[0]
        self.assertIn("needs.check-desktop.outputs.version != ''", desktop)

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
