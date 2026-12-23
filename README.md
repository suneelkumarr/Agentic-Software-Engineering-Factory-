# Agentic Software Engineering Factory

A modular Python platform for orchestrating specialist AI agents
across software engineering workflows.

The pipeline runs end to end, but the only agent is a placeholder: it
writes a short summary file and does not generate code yet.

## Setup

Requires Python 3.11 or later. The only dependency is pytest.

```
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Run the sample task:

```
python -m app.main
```

Run the tests:

```
python -m pytest -v
```

## How a task runs

```
TaskRequest -> Queue -> Worker -> Orchestrator -> Agent
                 ^        |            |            |
                 |        |            |            +-> files in its workspace
                 |        |            +-> execution record (SQLite)
                 |        +-> retries used up or not allowed -> Dead-letter queue
                 +-- retry after a delay
```

1. `Pipeline.submit()` puts a task on the queue.
2. The worker takes it and hands it to the orchestrator.
3. The orchestrator finds the agent, creates an isolated workspace for this
   attempt, and runs the agent.
4. Files the agent leaves in the workspace are recorded as artifacts, with
   their size and SHA-256 hash.
5. If the attempt fails with a retryable error, it is retried after a delay in
   a new workspace. Otherwise the task moves to the dead-letter queue.

By default a task gets 3 attempts, with delays of 5 and then 10 seconds.
Blocked tasks, such as those naming an unknown agent, are not retried.

## Use it from code

```python
from app.main import create_application
from app.schemas.task import TaskRequest

pipeline = create_application()
pipeline.submit(TaskRequest("Build a refund API", "developer"))

for record in pipeline.run_until_idle():
    print(record.status.value, record.workspace_path, record.artifacts)
```

`run_until_idle()` returns one record per attempt and waits for any retry
delays. `create_application()` also accepts your own agents, retry policy and
storage paths.

## Where output goes

Paths are relative to the directory you run from. Git ignores both when you run
from the repository root.

| Path | Contents |
| --- | --- |
| `data/executions.db` | Execution records and state history |
| `workspaces/<execution_id>/` | Files from one attempt, plus `artifact_manifest.json` |

Workspaces are not deleted automatically.

## Code layout

| Package | Responsibility |
| --- | --- |
| `app/main.py` | Builds the application and runs the sample task |
| `app/pipeline.py` | Submits tasks and runs the worker until idle |
| `app/agents` | Agent contract, registry and the developer agent |
| `app/orchestrator` | Runs one attempt and records the outcome |
| `app/workflow` | Allowed status transitions |
| `app/queue` | In-memory task queue and dead-letter queue |
| `app/workers` | Takes tasks from the queue and handles failures |
| `app/retry` | Retry policy and delayed retry scheduler |
| `app/workspaces` | Isolated per-attempt directories |
| `app/artifacts` | Artifact manifest and hashing |
| `app/repositories` | Execution records in SQLite or memory |

## Current limitations

- The developer agent is a placeholder with no model behind it.
- The queue, pending retries and dead-letter queue are in memory, so they are
  lost when the process stops. Execution records are kept.
- The application runs one worker in one process.
- A workspace is a separate directory, not a security sandbox.
- There is no API, model gateway, MCP integration or multi-agent planning.

See [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) for the design, decisions and
roadmap.
