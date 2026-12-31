# The image generated tests run in: Python, pytest and nothing else.
# docker build -t software-factory-sandbox app/sandbox/image
#
# Everything is pinned, so a build today and one next month hold the same
# packages. Dependabot proposes updates, and CI tests and scans them.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r /tmp/requirements.txt
USER 65534:65534
