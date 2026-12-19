"""Runs inside the image only. Reject empty, skipped-only or mutated suites."""
import hashlib
import os
from pathlib import Path
import sys

import pytest


def fingerprint():
    result = {}
    for folder, _, names in os.walk('.'):
        for name in names:
            path = Path(folder) / name
            if path.is_symlink() or not path.is_file():
                raise ValueError('Unexpected file type')
            result[path] = hashlib.sha256(path.read_bytes()).digest()
    return result


class Evidence:
    def __init__(self):
        self.passed = []
        self.failed = []

    def pytest_runtest_logreport(self, report):
        if report.when == 'call':
            if report.passed:
                self.passed.append(report.nodeid)
            elif report.failed:
                self.failed.append(report.nodeid)


if __name__ == '__main__':
    before = fingerprint()
    evidence = Evidence()
    sys.path.insert(0, os.getcwd())
    code = pytest.main(['-q', '--tb=short', '--color=no', '-p', 'no:cacheprovider', '-o', 'addopts=', *sys.argv[1:]], plugins=[evidence])
    after = fingerprint()
    if any(after.get(path) != digest for path, digest in before.items()):
        sys.exit('Repository files changed during testing')
    if (code == 0 and not evidence.passed) or (code == 1 and not evidence.failed):
        print('No matching test call evidence; refusing result')
        sys.exit(5)
    print('REPROPATCH_PASSED=' + hashlib.sha256(repr(sorted(evidence.passed)).encode()).hexdigest())
    sys.exit(int(code))
