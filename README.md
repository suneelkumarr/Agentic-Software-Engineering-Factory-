# Agentic Software Engineering Factory

A modular Python platform for orchestrating specialist AI agents
across software engineering workflows.

The pipeline runs end to end. Its developer agent asks Claude for Python code and
tests it in a locked-down Docker container. Other agents, which did not write the
code, then test and review it. A task is `DONE` only when all their checks pass.

## Setup

Requires Python 3.11 or later, and Docker to run generated code. The Python
dependencies are pytest and the Anthropic SDK.

```
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Choose the model for the agents. Without one, developer tasks are `BLOCKED`.

```
export MODEL_PROVIDER=anthropic
export ANTHROPIC_API_KEY=...   # your own key; never commit it
export NVIDIA_API_KEY=...      # for the safety check, or see below to turn it off
```

`MODEL_NAME` is optional and defaults to `claude-opus-5-6`. The code is checked by
another model than the one that wrote it, by default `claude-opus-5-5`, or
`claude-opus-5-6` when that one writes the code. `VERIFICATION_MODEL_NAME` changes
it, and [Independent models](#independent-models) has the rules.
`python -m app.main` also reads a `.env` file; `python -m app.live_run` reads only
the environment.

Build the image that generated tests run in. Without Docker or this image,
developer tasks are `BLOCKED` before any model call is made.

```
docker build -t software-factory-sandbox app/sandbox/image
```

Try one small task against the live model. The first command checks the setup and
spends nothing. The second one makes paid model calls (at least five, see
[Verification](#verification)) and prints what each agent cost. It stops before it
exceeds $2, unless you set another limit with `--budget`.

```
python -m app.live_run
python -m app.live_run --yes
```

Run the sample task, which also makes paid calls, within the
[cost limit](#cost-limit):

```
python -m app.main
```

Run the tests:

```
python -m pytest -v
```

The tests of the Docker sandbox are skipped when Docker or the image is missing.
Set `REQUIRE_DOCKER_SANDBOX=1` to make them fail instead, as CI does.

## Safety check

Before any model is asked for code, NVIDIA's decision model judges whether the task
is safe to run. The task goes on only after a valid answer that is confident enough.
An outage, a rejected key, or a missing or malformed answer makes the task `BLOCKED`.
Blocked tasks are not retried, so submit the task again after an outage.

| Variable | Meaning |
| --- | --- |
| `SAFETY_CHECK_ENABLED` | `true` by default. Then the app does not start without `NVIDIA_API_KEY`. `false` turns the check off, which is logged and recorded with each task. |
| `SAFETY_MIN_PROBABILITY` | How likely to be safe the task must be, from 0.5 to 1. The default is 0.9. |

What NVIDIA charges for this check is not part of the [cost limit](#cost-limit).

## Independent models

A model tends to miss its own mistakes, so code is never accepted when the model that
wrote it also checked it. `MODEL_INDEPENDENCE` sets how different they must be:

- `model` (default): another model, such as another Claude model.
- `family`: a model from another maker, such as GPT for code that Claude wrote. A
  model whose maker is not recognized is refused.

The app does not start with a setup that breaks the rule. The rule is applied again
to the models that really answered, because a provider can switch to another one. If
that breaks the rule, or the provider does not say which model answered, the task is
`BLOCKED`.

To check with another provider, set `VERIFICATION_MODEL_PROVIDER`:

```
export MODEL_INDEPENDENCE=family
export VERIFICATION_MODEL_PROVIDER=openai_compatible
export VERIFICATION_MODEL_NAME=...
export OPENAI_BASE_URL=...
export OPENAI_API_KEY=...
```

## Cost limit

All agents share one budget, $5 unless you set `MODEL_BUDGET_USD`. It covers every
model call of the process: all tasks, correction rounds, retries and failed calls.
Restarting the process starts a new budget.

Before each call, the factory reserves the most that the call can cost, given the
length of the prompt and the longest possible answer. When that does not fit, it
allows a shorter answer. When less than 16,000 tokens would fit, it makes no call,
and the task is `BLOCKED`. So a task can stop with some money left. After the call,
the real cost replaces the reservation. If Claude did not report it, for example
because the connection broke, the full reservation counts as spent.

`record.output["cost"]` shows the cost of each attempt, per agent, also for failed
attempts. The prices are list prices in `app/models/pricing.py`, with the date they
were checked. A model without a price there is not called. The amounts are the
factory's own calculation; the [Claude Console](https://platform.claude.com/) shows
the real bill. As a second safeguard, buy a small amount of credit there and leave
automatic reloading off. One case is not covered: when a request times out, the
Anthropic SDK repeats it, and both could be billed.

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

`local` runs a copy of the code as your user, with your file and network access, and
applies only the time and output limits. Use it only for code you trust. The
factory never falls back to it by itself.

## Verification

The AI that writes the code also writes its own tests, and code can falsify the
report of tests that run in its own process. Neither counts as proof. The
orchestrator therefore runs coding agents through these steps:

| Step | Who | Sees |
| --- | --- | --- |
| 1. Acceptance criteria and public interface | Requirements agent | the task |
| 2. Hidden acceptance cases | Tester agent | the task and the requirements, not the code |
| 3. Code and its own tests | Developer agent | the task and the requirements |
| 4. Run the hidden cases | Sandbox | the code and the inputs, not the expected results |
| 5. Correctness and quality | Reviewer agent | the task, the requirements and the code |
| 6. Vulnerabilities | Security agent | the task and the code |
| 7. Decision | Quality gate | the results of steps 4 to 6 |

The gate is fixed code, not a model. It passes only when every check ran on
exactly the delivered code, every hidden case passed, every criterion is met and
no finding is critical or high. Otherwise the problems go back to the developer
agent, for at most 3 rounds. After that the task is `FAILED`. When a check cannot
run at all, the task is `BLOCKED` or `FAILED`, never `DONE`.

In step 4 every case runs in a new container that holds no other case, so the code
cannot look up the cases or affect the next one. The container only reports what
the expression returned. The comparison happens outside it, so the code cannot
fake a pass without knowing the answer. The code does see the inputs of the case
it is running, because it is called with them.

Steps 1, 2, 5 and 6 need four different agents. A task is `BLOCKED` when one agent
would have to fill two of these roles.

The evidence is in `record.output["verification"]`: the requirements, each round's
checks and findings, and the agent, models and token usage of each role.
`checked_by_other_models` says whether no checking model also wrote code, based on
the models that really answered.

## How a task runs

```
TaskRequest -> Queue -> Worker -> Orchestrator -> Agent (coding agents: with checks)
                 ^        |            |            |
                 |        |            |            +-> files in its workspace
                 |        |            +-> execution record (SQLite)
                 |        +-> retries used up or not allowed -> Dead-letter queue
                 +-- retry after a delay
```

1. `Pipeline.submit()` puts a task on the queue.
2. The worker takes it and hands it to the orchestrator.
3. The orchestrator finds the agent, creates an isolated workspace for this
   attempt, and runs the agent. An agent that writes code runs inside the
   steps under [Verification](#verification).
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
| `app/agents` | Agent contract, registry, and the requirements, tester, developer, reviewer and security agents |
| `app/live_run.py` | Runs one small task against the live model |
| `app/models` | Model interface, Claude adapter, prices, budget and a fake for tests |
| `app/sandbox` | Runs generated code with limits, in Docker or locally |
| `app/verification` | Test runners, contracts between the checking agents, and the quality gate |
| `app/orchestrator` | Runs one attempt, with its checks, and records the outcome |
| `app/workflow` | Allowed status transitions |
| `app/queue` | In-memory task queue and dead-letter queue |
| `app/workers` | Takes tasks from the queue and handles failures |
| `app/retry` | Retry policy and delayed retry scheduler |
| `app/workspaces` | Isolated per-attempt directories |
| `app/artifacts` | Artifact manifest and hashing |
| `app/repositories` | Execution records in SQLite or memory |

## Current limitations

- The developer agent writes Python only, using the standard library.
- `DONE` means the independent checks passed, not that the code is free of
  defects. The checks use AI too and can miss things, so review important code.
- A wrong hidden case makes correct code fail. The record shows every case, with
  its expected result, so that you can tell.
- The agents are not yet tried against the live Claude API.
- The queue, pending retries and dead-letter queue are in memory, so they are
  lost when the process stops. Execution records are kept.
- The application runs one worker in one process.
- The sandbox covers the tests of generated code. Nothing protects you when you
  run code from a workspace yourself.
- The budget is kept in memory and shared by all tasks of a process. There are no
  limits per task or per day.
- There is no API, model routing, MCP integration or multi-agent planning.

See [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) for the design, decisions and
roadmap.
