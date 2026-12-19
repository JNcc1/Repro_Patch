import json
import tempfile
import unittest
from pathlib import Path

from data import build, rows, split
from evaluate import score
from runtime import encode


class Tokenizer:
    eos_token_id = 0

    def apply_chat_template(self, messages, **kwargs):
        return list(messages[0]['content'].encode())

    def encode(self, text, **kwargs):
        return list(text.encode())


class TrainingTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(repo='Org/A.git', issue='样例', log='trace\nE   ValueError: invalid',
                        candidates=['a.py'], changed_files=[], gold_files=['a.py', 'a.py'])

    def test_labels_and_no_leakage(self):
        case = build(self.row)
        self.assertEqual(set(case['input']), {'issue', 'log', 'candidates', 'changed_files'})
        self.assertEqual(case['output'], dict(failure_type='ValueError', suspect_files=['a.py'],
                                              evidence=['E   ValueError: invalid']))
        self.assertEqual(build(dict(self.row, log='no exception'))['output']['evidence'], [])
        manual = build(dict(self.row, failure_type='manual', evidence=['trace']))
        self.assertEqual(manual['output']['failure_type'], 'manual')
        self.assertEqual(manual['output']['evidence'], ['trace'])

    def test_repo_disjoint_and_stable(self):
        cases = [build(dict(self.row, repo=name)) for name in ['Org/A.git', 'org/a', 'b', 'c']]
        parts = split(cases)
        train = {x['repo'] for x in parts['train']}
        test = {x['repo'] for x in parts['test']}
        self.assertTrue(train and test and train.isdisjoint(test))
        self.assertEqual(test, {x['repo'] for x in split(cases[::-1])['test']})
        with self.assertRaises(ValueError):
            split(cases[:2])

    def test_invalid_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'cases.jsonl'
            path.write_text('\n' + json.dumps(dict(self.row, gold_files='a.py')), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, ':2: gold_files'):
                list(rows(path, build))

    def test_prompt_mask_and_truncation(self):
        case = build(dict(self.row, log='x' * 900 + '\nValueError: invalid'))
        sample = encode(Tokenizer(), case, 180, 512)
        start = sample['labels'].count(-100)
        self.assertLessEqual(start, 180)
        payload = json.loads(bytes(sample['input_ids'][:start]))
        self.assertTrue(payload['log'].endswith('ValueError: invalid'))
        self.assertEqual(sample['labels'][-1], 0)
        self.assertEqual(json.loads(bytes(sample['labels'][start:-1])), case['output'])
        with self.assertRaises(ValueError):
            encode(Tokenizer(), case, 180, 1)

    def test_ranking_and_malformed_predictions(self):
        gold = build(self.row)['output']
        pred = dict(gold, suspect_files=['b.py', 'a.py'])
        payload = build(self.row)['input']
        self.assertEqual(score(json.dumps(pred), gold, payload)['grounded'], 0)
        metrics = score(json.dumps(pred), gold, dict(payload, candidates=['a.py', 'b.py']))
        self.assertEqual((metrics['hit_at_1'], metrics['hit_at_3'], metrics['mrr']), (0, 1, .5))
        for bad in ['not JSON', '{}', json.dumps(dict(pred, evidence='text'))]:
            self.assertFalse(any(score(bad, gold).values()))


if __name__ == '__main__':
    unittest.main()
