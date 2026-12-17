"""Exercise the deployment test gate in isolated directories without a live service."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


RUNNER = Path(__file__).resolve().parents[1] / 'deploy' / 'check_tests.py'


class DeploymentTest(unittest.TestCase):
    def run_gate(self, body='', *, stall=300):
        with tempfile.TemporaryDirectory() as folder:
            tests = Path(folder, 'tests')
            tests.mkdir()
            if body:
                tests.joinpath('test_example.py').write_text(
                    'import unittest, time\nclass Example(unittest.TestCase):\n'
                    '    def test_example(self):\n        ' + body + '\n', encoding='utf-8')
            script = ("import runpy; runner=runpy.run_path(" + repr(str(RUNNER)) + ")['main']; "
                      f"runner.__globals__['STALL_SECONDS']={stall}; raise SystemExit(runner())")
            return subprocess.run([sys.executable, '-u', '-c', script], cwd=folder,
                                  env={**os.environ, 'PYTHONUTF8': '1'}, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=25, encoding='utf-8', errors='replace')

    def test_gate_reports_progress_and_rejects_empty_or_failed_suite(self):
        result = self.run_gate("print('captured output')")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn('[1/1] test_example.Example.test_example', result.stdout)
        self.assertNotIn('captured output', result.stdout)
        self.assertNotEqual(self.run_gate().returncode, 0)
        failed = self.run_gate("self.fail('deliberate failure')")
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('deliberate failure', failed.stdout)
        self.assertIn('Lỗi kiểm thử · test_example.Example.test_example', failed.stdout)

    def test_stall_dumps_the_waiting_frame_and_stops(self):
        result = self.run_gate('time.sleep(60)', stall=2)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Timeout', result.stdout)
        self.assertIn('test_example.py', result.stdout)
