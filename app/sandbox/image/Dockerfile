# The image generated tests run in: Python, pytest and nothing else.
# docker build -t software-factory-sandbox app/sandbox/image
#
# Everything is pinned, so a build today and one next month hold the same
# packages. Dependabot proposes updates, and CI tests and scans them.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r /tmp/requirements.txt
USER 65534:65534
