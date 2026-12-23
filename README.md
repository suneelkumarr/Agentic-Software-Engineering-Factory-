# Agentic Software Engineering Factory

A modular Python platform for orchestrating specialist AI agents
across software engineering workflows.

The pipeline runs end to end. Its developer agent asks Claude for Python code,
writes it to an isolated workspace and runs its tests in a locked-down Docker
container. A task is `DONE` only when those tests pass.

## Setup

Requires Python 3.11 or later, and Docker to run generated code. The Python
dependencies are pytest and the Anthropic SDK.

```
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Choose the model for the developer agent. Without one, its tasks are `BLOCKED`.

```
export MODEL_PROVIDER=anthropic
export ANTHROPIC_API_KEY=...   # your own key; never commit it
```

`MODEL_NAME` is optional and defaults to `claude-opus-5-6`. The app reads these
from the environment and does not load a `.env` file.

Build the image that generated tests run in. Without Docker or this image,
developer tasks are `BLOCKED` before any model call is made.

```
docker build -t software-factory-sandbox app/sandbox/image
```

Run the sample task, which makes paid model calls:

```
python -m app.main
```

Run the tests:

```
python -m pytest -v
```

The tests of the Docker sandbox are skipped when Docker or the image is missing.
Set `REQUIRE_DOCKER_SANDBOX=1` to make them fail instead, as CI does.

## Sandbox

Generated tests run in a new container each time. It has:

- no network, and nothing from your machine mounted. The code works on a copy of
  the workspace, and what it changes there is discarded.
- a read-only system, an unprivileged user and no capabilities.
- limits on time, output, memory, CPU, processes and disk. `SandboxLimits` in
  `app/sandbox/base.py` holds the defaults: 120 seconds, 1 MB of output, 512 MB
  of memory, 1 CPU, 128 processes and 128 MB of disk.

The container is removed afterwards, with every process in it. If that fails, it
is logged and a later run removes the container once it has expired. A container
shares your machine's kernel, so it is not as strong as a virtual machine.

### Protect the Docker daemon

Whoever controls a normal Docker daemon is effectively root on its machine.

- On Linux, prefer [rootless Docker](https://docs.docker.com/engine/security/rootless/)
  and set `SANDBOX_REQUIRE_USERNS=1`. Code that escapes a container is then an
  ordinary user, not root. Without user namespaces the factory logs a warning.
- Only the factory process should reach the daemon. Do not add other accounts to
  the `docker` group or open the daemon to the network.
- Never pass the Docker socket to an agent or into a container. The sandbox does
  not mount it.

### Update the image

The base image and every package are pinned, so rebuilding gives the same
packages. Dependabot proposes updates each week. CI tests them, and scans the
image weekly and on every change for serious vulnerabilities that have a fix.
Run the build command again after you pull a change to `app/sandbox/image`.

| Variable | Meaning |
| --- | --- |
| `SANDBOX_BACKEND` | `docker` (default) or `local` |
| `SANDBOX_IMAGE` | Image to use, by default `software-factory-sandbox` |
| `SANDBOX_REQUIRE_USERNS` | `1` refuses a Docker daemon without user namespaces |

`local` runs the code as your user, with your file and network access, and
applies only the time and output limits. Use it only for code you trust. The
factory never falls back to it by itself.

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
| `app/models` | Model interface, Claude adapter and a fake for tests |
| `app/sandbox` | Runs generated code with limits, in Docker or locally |
| `app/verification` | Runs the tests of generated code |
| `app/orchestrator` | Runs one attempt and records the outcome |
| `app/workflow` | Allowed status transitions |
| `app/queue` | In-memory task queue and dead-letter queue |
| `app/workers` | Takes tasks from the queue and handles failures |
| `app/retry` | Retry policy and delayed retry scheduler |
| `app/workspaces` | Isolated per-attempt directories |
| `app/artifacts` | Artifact manifest and hashing |
| `app/repositories` | Execution records in SQLite or memory |

## Current limitations

- The developer agent writes Python only, using the standard library.
- `DONE` means the generated tests passed. The model writes those tests too, so
  review them.
- The queue, pending retries and dead-letter queue are in memory, so they are
  lost when the process stops. Execution records are kept.
- The application runs one worker in one process.
- The sandbox covers the tests of generated code. Nothing protects you when you
  run code from a workspace yourself.
- There is no API, model routing or budgets, MCP integration or multi-agent planning.

See [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) for the design, decisions and
roadmap.
