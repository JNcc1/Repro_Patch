"""Opt-in integration tests: use actual containers, no remote API or model."""
import os

import pytest

import runner
import store
import workflow

pytestmark = pytest.mark.skipif(os.getenv('REPRO_LIVE') != '1', reason='requires repropatch-pytest:1')
BASE = {
    'calc.py': b'def floor_div(a, b): return int(a / b)\n',
    'test_calc.py': b'from calc import floor_div\ndef test_positive(): assert floor_div(7, 2) == 3\n',
}
REPRO = 'from calc import floor_div\ndef test_repro(): assert floor_div(-3, 2) == -2\n'


def test_patch_and_regression(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    store.init()
    uid = store.create('fixture/calc', '', 'fixture')['id']
    assert workflow.run_test(uid, BASE, None, 'baseline')[0] == 0
    assert workflow.run_test(uid, BASE, REPRO, 'reproduce')[0] == 1
    wrong, _ = runner.apply(BASE, {'calc.py': 'def floor_div(a, b): return -2\n'})
    assert workflow.run_test(uid, wrong, REPRO, 'overfit')[0] == 0
    assert workflow.run_test(uid, wrong, None, 'regression')[0] == 1
    fixed, _ = runner.apply(BASE, {'calc.py': 'def floor_div(a, b): return a // b\n'})
    assert workflow.run_test(uid, fixed, REPRO, 'F2P')[0] == 0
    assert workflow.run_test(uid, fixed, None, 'P2P')[0] == 0


def test_skipped_is_not_a_fix():
    code, log = runner.run(BASE, 'import pytest\ndef test_repro(): pytest.skip()\n')
    assert code == 5, log
    assert 'REPROPATCH_PASSED=' not in log
