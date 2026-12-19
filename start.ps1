$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (!(Test-Path $py)) {
        python -c "from importlib.util import find_spec; from importlib.metadata import version; import sys; sys.exit(not (all(find_spec(x) for x in ('uvicorn','fastapi','httpx','pydantic')) and version('pydantic').startswith('2.')))"
        if ($LASTEXITCODE -eq 0) { $py = 'python' }
        else {
            python -m venv .venv
            if ($LASTEXITCODE) { throw 'Python venv creation failed' }
        }
    }
    & $py -c "import importlib.util as u; assert all(u.find_spec(x) for x in ['uvicorn','httpx','fastapi'])"
    if ($LASTEXITCODE) {
        & $py -m pip install -r requirements.txt
        if ($LASTEXITCODE) { throw 'Dependency installation failed' }
    }
    if (!(Test-Path 'web/dist/index.html')) {
        npm.cmd --prefix web ci
        if ($LASTEXITCODE) { throw 'npm ci failed' }
        npm.cmd --prefix web run build
        if ($LASTEXITCODE) { throw 'Frontend build failed' }
    }
    & $py main.py
} finally { Pop-Location }
