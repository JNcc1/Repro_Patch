import difflib
import io
import re
import subprocess
import tarfile
import tempfile
import threading
import uuid

IMAGE = 'repropatch-pytest:1'
REPRO = 'test_repro_patch.py'
LOG_LIMIT = 65536


def _path(path):
    if (not isinstance(path, str) or len(path) > 1024 or re.search(r'[\\:\x00-\x1f\x7f]', path)
            or any(p in ('', '.', '..') or p.lower() == '.git' for p in path.split('/'))):
        raise ValueError('非法仓库路径')


def _source(path):
    _path(path)
    if not re.fullmatch(r'(?:[\w-][\w.-]*/)*[\w-][\w.-]*\.py', path):
        raise ValueError('只允许修改已有 Python 源码')
    for part in path[:-3].lower().split('/'):
        if (part.startswith(('test', 'conftest')) or part.endswith(('test', 'tests'))
                or re.search(r'(^|[._-])(tests?|testing|specs?|config|settings|setup|tox|noxfile|pytest|manage|sitecustomize|usercustomize)([._-]|$)', part)):
            raise ValueError('禁止修改测试和配置文件')


def _lines(text):
    # Git counts only LF as a line break, not other Unicode separators.
    lines = text.split('\n')
    return [line + '\n' for line in lines[:-1]] + ([lines[-1]] if lines[-1] else [])


def apply(files: dict[str, bytes], changes: dict[str, str]) -> tuple[dict[str, bytes], str]:
    if not isinstance(changes, dict) or not 1 <= len(changes) <= 5:
        raise ValueError('补丁需要包含 1 至 5 个文件')
    updated, patch, count = files.copy(), [], 0
    for path, text in changes.items():
        _source(path)
        if path not in files or not isinstance(text, str) or '\x00' in text or b'\x00' in files[path]:
            raise ValueError('只支持已有 UTF-8 文本源码')
        raw = text.encode('utf8')
        if max(len(raw), len(files[path])) > 1024 * 1024:
            raise ValueError('源码文件超过 1 MiB')
        if raw == files[path]:
            continue
        old, new = _lines(files[path].decode('utf8')), _lines(text)
        patch.append(f'diff --git a/{path} b/{path}\n')
        for index, line in enumerate(difflib.unified_diff(old, new, 'a/' + path, 'b/' + path)):
            if index >= 2 and line.startswith(('+', '-')):
                count += 1
                if count > 300:
                    raise ValueError('补丁增删合计超过 300 行')
            patch.append(line if line.endswith('\n') else line + '\n\\ No newline at end of file\n')
        updated[path] = raw
    if not count:
        raise ValueError('补丁未修改源码')
    return updated, ''.join(patch)


def _archive(stream, files, repro):
    if repro:
        if REPRO in files:
            raise ValueError('复现文件与仓库文件重名')
        files = {**files, REPRO: repro.encode('utf8')}
    if len(files) > 3001 or sum(map(len, files.values())) > 16 * 1024 * 1024:
        raise ValueError('沙箱输入过大')
    with tarfile.open(fileobj=stream, mode='w') as archive:
        for path, data in files.items():
            _path(path)
            item = tarfile.TarInfo(path)
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
    stream.seek(0)


def _drain(pipe, output):
    # Continue draining after truncation so a noisy test cannot block the CLI.
    with pipe:
        while chunk := pipe.read(16384):
            output.extend(chunk)
            del output[:-LOG_LIMIT]


def _execute(stream, repro, timeout):
    name = 'repropatch-' + uuid.uuid4().hex
    create = [
        'docker', 'create', '--pull=never', '--name', name, '-i', '--network=none',
        '--user=65534:65534', '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges',
        '--cpus=1', '--memory=512m', '--memory-swap=512m', '--pids-limit=64',
        '--ulimit=nofile=256:256', '--log-driver=none',
        '--tmpfs=/work:rw,nosuid,nodev,noexec,size=64m,uid=65534,gid=65534,mode=0700',
        '--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=32m,mode=1777', IMAGE,
    ]
    if repro:
        create.append(REPRO)
    try:
        subprocess.run(create, check=True, capture_output=True, timeout=15)
        output = bytearray()
        with subprocess.Popen(['docker', 'start', '-ai', name], stdin=stream,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
            reader = threading.Thread(target=_drain, args=(proc.stdout, output), daemon=True)
            reader.start()
            try:
                code = proc.wait(timeout=timeout)
            finally:
                if proc.poll() is None:
                    proc.kill()
                reader.join(timeout=3)
        state = subprocess.run(['docker', 'inspect', '--format', '{{.State.Status}} {{.State.ExitCode}}', name],
                               check=True, capture_output=True, timeout=10)
        if code not in range(6) or state.stdout.strip() != f'exited {code}'.encode():
            raise RuntimeError(f'沙箱异常退出，退出码 {code}')
        return code, output.decode('utf8', 'replace')
    finally:
        subprocess.run(['docker', 'rm', '-f', '-v', name], check=True, capture_output=True, timeout=15)


def run(files: dict[str, bytes], repro: str | None, timeout: int = 90) -> tuple[int, str]:
    if timeout <= 0:
        raise ValueError('超时时间必须为正')
    try:
        with tempfile.TemporaryFile() as stream:
            _archive(stream, files, repro)
            return _execute(stream, repro, timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('Docker 沙箱运行超时') from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f'Docker 沙箱不可用，请检查 Docker 和本地镜像 {IMAGE}') from exc
