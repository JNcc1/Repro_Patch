import ast
import io
import re
import sqlite3
import tarfile
from pathlib import PurePosixPath

import httpx

ISSUE = re.compile(r'https://github\.com/([\w.-]+/[\w.-]+)/issues/([1-9]\d{0,9})/?', re.ASCII)
LIMIT = 8 * 1024 * 1024


def parse(url):
    match = ISSUE.fullmatch(url)
    if not match or any(p.startswith('.') for p in match[1].split('/')):
        raise ValueError('仅支持公开 GitHub Issue 链接')
    return match.groups()


def unpack(data):
    files = {}
    total = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode='r|gz') as archive:
        for i, member in enumerate(archive):
            if i >= 3000:
                raise ValueError('仓库条目过多')
            if member.isdir():
                continue
            parts = member.name.split('/')[1:]
            if not member.isfile() or not parts or any(p in ('', '.', '..') for p in parts) or re.search(r'[\\:\x00-\x1f]', member.name):
                raise ValueError('不支持链接或异常路径')
            path = '/'.join(parts)
            total += member.size
            if total > LIMIT or member.size > 1024 * 1024 or path in files:
                raise ValueError('仅支持展开后不超过 8 MiB、单文件不超过 1 MiB 的小型仓库')
            files[path] = archive.extractfile(member).read()
    return files


def snapshot(repo, number, commit):
    url = 'https://api.github.com/repos/' + repo
    with httpx.Client(timeout=25, trust_env=False) as client:
        issue = client.get(f'{url}/issues/{number}').raise_for_status().json()
        if 'pull_request' in issue:
            raise ValueError('请输入 Issue，而不是 PR')
        sha = client.get(f'{url}/commits/{commit or "HEAD"}').raise_for_status().json()['sha']
        if not re.fullmatch('[0-9a-f]{40}', sha):
            raise ValueError('无效提交')
        buf = bytearray()
        with client.stream('GET', f'https://codeload.github.com/{repo}/tar.gz/{sha}') as response:
            response.raise_for_status()
            for chunk in response.iter_bytes(65536):
                buf.extend(chunk)
                if len(buf) > LIMIT:
                    raise ValueError('仓库压缩包超过 8 MiB')
    return issue['title'], (issue.get('body') or '')[:4000], sha, unpack(buf)


def rank(files, query):
    db = sqlite3.connect(':memory:')
    try:
        db.execute('CREATE VIRTUAL TABLE code USING fts5(path, symbols, body)')
        imports = {}
        for path, raw in files.items():
            if not path.endswith('.py') or len(raw) > 64000:
                continue
            text = raw.decode('utf8', 'replace')
            symbols, deps = [], set()
            try:
                for node in ast.walk(ast.parse(text)):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        symbols.append(node.name)
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        deps.add(node.module.split('.')[-1])
                    elif isinstance(node, ast.Import):
                        deps.update(a.name.split('.')[-1] for a in node.names)
            except (SyntaxError, ValueError, RecursionError):
                pass
            imports[path] = deps
            db.execute('INSERT INTO code VALUES (?,?,?)', (path, ' '.join(symbols), text))
        words = list(dict.fromkeys(re.findall('[A-Za-z0-9]{3,40}', query.lower())))[:48]
        expr = ' OR '.join(f'"{w}"' for w in words)
        hits = [row[0] for row in db.execute('SELECT path FROM code WHERE code MATCH ? ORDER BY bm25(code,8,5,1) LIMIT 12', (expr,))] if words else []
        related = {name for path in hits[:3] for name in imports[path]}
        neighbors = [p for p in imports if PurePosixPath(p).stem in related]
        return list(dict.fromkeys(hits[:4] + neighbors + hits + list(imports)))[:12]
    finally:
        db.close()
