# Agentic Software Engineering Factory

A modular Python platform for orchestrating specialist AI agents
across software engineering workflows.

## Day 1 Features

- Common agent interface
- Agent registry
- Task request and result contracts
- Deterministic orchestrator
- Execution lifecycle
- Basic failure handling
- Unit tests

## Setup

Python 3.11 or later recommended.

Create virtual environment:

python -m venv .venv

Activate on Windows:

.venv\Scripts\activate

Install dependencies:

pip install -r requirements.txt

Run application:

python -m app.main

Run tests:

pytest -v

## Architecture

User Task -> Orchestrator -> Agent Registry -> Agent -> Result

## Current Limitations

The Developer Agent is a deterministic placeholder.
LLM integration, MCP, persistence, retries and multi-agent
planning are future implementation steps.