FROM python:3.12-slim
RUN python -m pip install --disable-pip-version-check --no-cache-dir pytest==8.3.5
ENV PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=/work/src HOME=/tmp
COPY verify_suite.py /opt/verify_suite.py
WORKDIR /work
USER 65534:65534
ENTRYPOINT ["/bin/sh", "-ec", "tar -xf - --no-same-owner --no-same-permissions || exit 125; exec python /opt/verify_suite.py \"$@\"", "pytest"]
