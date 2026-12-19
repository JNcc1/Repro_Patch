import io
import subprocess
import tarfile
import unittest
from unittest.mock import MagicMock, patch

import runner


class PatchTests(unittest.TestCase):
    def test_independent_git_diff(self):
        original = {'src/a.py': b'a = 1', 'b.py': b'pass\n'}
        result, diff = runner.apply(original, {'src/a.py': 'a = 2\n'})
        self.assertEqual(original['src/a.py'], b'a = 1')
        self.assertEqual(result, {'src/a.py': b'a = 2\n', 'b.py': b'pass\n'})
        self.assertEqual(diff, 'diff --git a/src/a.py b/src/a.py\n--- a/src/a.py\n+++ b/src/a.py\n'
                               '@@ -1 +1 @@\n-a = 1\n\\ No newline at end of file\n+a = 2\n')

    def test_disallowed_targets(self):
        for path in ('test_a.py', 'pkg/tests/a.py', 'pkg/a_test.py', 'conftest.py', 'setup.py',
                     '.github/a.py', 'settings.py', 'config/base.py', 'a.toml', 'a/../b.py',
                     '/a.py', 'C:/a.py', 'a\\b.py', 'a\nb.py', 'a//b.py', '.git/hooks/a.py'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                runner.apply({path: b'pass'}, {path: 'new'})
        for changes in ({}, {'b.py': 'new'}, {'a.py': 'pass'}, {'a.py': 'a\x00'}):
            with self.assertRaises(ValueError):
                runner.apply({'a.py': b'pass'}, changes)

    def test_limits(self):
        files = {f'a{i}.py': b'' for i in range(6)}
        with self.assertRaises(ValueError):
            runner.apply(files, dict.fromkeys(files, 'new'))
        runner.apply(files, {'a0.py': 'x\n' * 300})
        with self.assertRaises(ValueError):
            runner.apply(files, {'a0.py': 'x\n' * 300, 'a1.py': 'extra'})


class SandboxTests(unittest.TestCase):
    def setUp(self):
        self.cli = self.enterContext(patch('runner.subprocess.run'))
        self.cli.return_value.stdout = b'exited 1\n'
        self.start = self.enterContext(patch('runner.subprocess.Popen'))
        self.proc = MagicMock()
        self.start.return_value.__enter__.return_value = self.proc
        self.proc.wait.return_value = 1
        self.proc.poll.return_value = 1
        self.proc.stdout = io.BytesIO(b'x' * 100000)

    def test_clean_sandbox(self):
        files = {'a.py': b'pass'}
        seen = []

        def launch(*args, stdin, **kwargs):
            with tarfile.open(fileobj=stdin) as archive:
                seen.append({m.name: archive.extractfile(m).read() for m in archive})
            return self.start.return_value

        self.start.side_effect = launch
        self.assertEqual(runner.run(files, 'assert False'), (1, 'x' * runner.LOG_LIMIT))
        self.proc.stdout = io.BytesIO()
        runner.run(files, None)
        self.assertEqual(seen, [{'a.py': b'pass', runner.REPRO: b'assert False'}, {'a.py': b'pass'}])
        calls = [call.args[0] for call in self.cli.call_args_list]
        self.assertEqual(calls[0][-2:], [runner.IMAGE, runner.REPRO])
        self.assertEqual(calls[3][-1], runner.IMAGE)
        self.assertNotEqual(calls[2][-1], calls[5][-1])
        for flag in ('--read-only', '--network=none', '--user=65534:65534', '--cap-drop=ALL',
                     '--memory=512m', '--cpus=1', '--pids-limit=64', '--pull=never'):
            self.assertIn(flag, calls[0])
        self.assertFalse({'-v', '--mount', '--volume'} & set(calls[0]))

    def test_timeout_removes_container(self):
        self.proc.wait.side_effect = subprocess.TimeoutExpired('docker', 1)
        self.proc.poll.return_value = None
        with self.assertRaisesRegex(RuntimeError, '超时'):
            runner.run({}, None, 1)
        self.proc.kill.assert_called_once()
        self.assertEqual(self.cli.call_args.args[0][:4], ['docker', 'rm', '-f', '-v'])

    def test_no_host_fallback(self):
        self.cli.side_effect = FileNotFoundError()
        with self.assertRaises(RuntimeError):
            runner.run({}, None)
        self.start.assert_not_called()

    def test_invalid_input(self):
        for path in ('../a.py', runner.REPRO, 'x\\a.py'):
            with self.assertRaises(ValueError):
                runner.run({path: b''}, 'pass')
        self.cli.assert_not_called()

    def test_start_failure_is_not_test_failure(self):
        self.cli.return_value.stdout = b'created 0'
        with self.assertRaises(RuntimeError):
            runner.run({}, None)


if __name__ == '__main__':
    unittest.main()
