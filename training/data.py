"""Build repository-disjoint train/test JSONL from local historical cases."""
import argparse
import hashlib
import json
from pathlib import Path
import re


ERROR = re.compile(r'\b(?:[A-Za-z_][\w.]*\.)?([A-Za-z_]\w*(?:Error|Exception|Failure)|Exception|Error)(?=:|\s|$)')


def text(value, key):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{key}: expected non-empty string')
    return value.strip()


def strings(value, key):
    if not isinstance(value, list):
        raise ValueError(f'{key}: expected string array')
    return list(dict.fromkeys(text(item, key) for item in value))


def diagnosis(obj):
    if not isinstance(obj, dict):
        raise ValueError('expected diagnosis object')
    return {'failure_type': text(obj['failure_type'], 'failure_type'),
            'suspect_files': strings(obj['suspect_files'], 'suspect_files'),
            'evidence': strings(obj['evidence'], 'evidence')}


def build(row):
    repo = text(row['repo'], 'repo').rstrip('/').removesuffix('.git').casefold()
    payload = {'issue': text(row['issue'], 'issue'), 'log': text(row['log'], 'log'),
               'candidates': strings(row['candidates'], 'candidates'),
               'changed_files': strings(row['changed_files'], 'changed_files')}
    payload['issue'] = payload['issue'][:1800]
    payload['log'] = payload['log'][-3500:]
    gold = strings(row['gold_files'], 'gold_files')
    if not repo or not gold:
        raise ValueError('repo and gold_files must not be empty')
    # Weak labels only: never infer a diagnosis from a filename or invent evidence.
    kind, evidence = 'unknown', []
    for line in reversed(payload['log'].splitlines()):
        match = ERROR.search(line)
        if match:
            kind, evidence = match[1], [line.strip()[:512]]
            break
    target = diagnosis({'failure_type': row.get('failure_type', kind),
                        'suspect_files': gold, 'evidence': row.get('evidence', evidence)})
    if any(snippet not in payload['log'] for snippet in target['evidence']):
        raise ValueError('evidence must quote the last 3500 characters of log')
    return {'repo': repo, 'input': payload, 'output': target}


def rows(path, transform):
    with Path(path).open(encoding='utf-8-sig') as source:
        for number, line in enumerate(source, 1):
            if line.strip():
                try:
                    yield transform(json.loads(line))
                except (TypeError, ValueError, KeyError) as exc:
                    raise ValueError(f'{path}:{number}: {exc}') from exc


def split(cases, fraction=0.2, seed=42):
    repos = {case['repo'] for case in cases}
    if len(repos) < 2 or not 0 < fraction < 1:
        raise ValueError('need >=2 repositories and 0 < test fraction < 1')
    ordered = sorted(repos, key=lambda repo: hashlib.sha256(f'{seed}:{repo}'.encode()).digest())
    count = min(len(repos) - 1, max(1, round(len(repos) * fraction)))
    held_out = set(ordered[:count])
    result = {'train': [], 'test': []}
    for case in cases:
        result['test' if case['repo'] in held_out else 'train'].append(case)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--test-fraction', type=float, default=0.2)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    parts = split(list(rows(args.source, build)), args.test_fraction, args.seed)
    args.out.mkdir(parents=True, exist_ok=True)
    if any(args.source.resolve() == (args.out / f'{name}.jsonl').resolve() for name in parts):
        parser.error('source must differ from split destinations')
    for name, cases in parts.items():
        with (args.out / f'{name}.jsonl').open('w', encoding='utf-8') as dest:
            for case in cases:
                print(json.dumps(case, ensure_ascii=False), file=dest)
        print(f"{name}: {len(cases)} cases, {len({c['repo'] for c in cases})} repositories")


if __name__ == '__main__':
    main()
