# The image generated tests run in: Python, pytest and nothing else.
# docker build -t software-factory-sandbox app/sandbox/image
FROM python:3.12-slim
RUN pip install --no-cache-dir "pytest>=8.0,<10.0"
USER 65534:65534
