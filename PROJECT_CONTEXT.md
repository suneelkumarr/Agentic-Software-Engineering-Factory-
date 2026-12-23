# Agentic Software Engineering Factory

## Master Project Context & Living Specification

**Repository:**
https://github.com/suneelkumarr/Agentic-Software-Engineering-Factory-\
**Default branch:** `main`\
**Implementation language:** Python\
**Purpose:** Preserve the decisions, architecture, constraints,
implementation history, open questions, and next steps so future
sessions can continue without losing project context.

> This is a living document. Update it whenever a meaningful decision or
> implementation status changes.

------------------------------------------------------------------------

# 1. Executive summary

The Agentic Software Engineering Factory is intended to become a
modular, extensible, enterprise-oriented platform that coordinates
specialist AI agents to perform software engineering work: requirements
analysis, planning, architecture, implementation, testing, review,
security analysis, debugging, documentation, and eventually delivery
workflows.

The user-confirmed architecture direction is a **Hybrid Agentic
Platform**:

-   Deterministic orchestration controls workflow, state transitions,
    policy, permissions, budgets, retries, and approvals.
-   Specialist agents perform bounded autonomous reasoning and
    execution.
-   Policy, evaluation, verification, and human approval mechanisms
    control risk.
-   New agents, tools, MCP integrations, models, and technologies should
    be addable without rewriting the core.

The long-term goal is both: 1. A production-grade enterprise platform.
2. A platform that can continuously adopt useful AI innovations.

The system must not become a collection of hard-coded agent calls. It
should evolve toward registry-driven components, stable contracts,
explicit execution state, secure tool access, and observable outcomes.

# 2. Confirmed decisions

  ------------------------------------------------------------------------------------------
  Area                                Confirmed decision
  ----------------------------------- ------------------------------------------------------
  Project                             Agentic Software Engineering Factory

  Architecture                        Hybrid Agentic Platform

  Orchestration                       Deterministic orchestration controls process

  Agents                              Specialist agents perform bounded autonomous reasoning

  Risk                                Policy, evaluation, verification, and approvals
                                      control risk

  Long-term goal                      Enterprise production platform plus continuous AI
                                      innovation

  Extensibility                       Add agents, tools, MCP integrations, models, and
                                      technologies without core rewrite

  Initial language                    Python

  Repository                          `suneelkumarr/Agentic-Software-Engineering-Factory-`

  Collaboration                       Build together through code, tests, reviews,
                                      explanations, and GitHub commits

  Change strategy                     Inspect and improve incrementally; avoid unnecessary
                                      rewrites
  ------------------------------------------------------------------------------------------

## 2.1 Proposed, not yet locked technology choices

The following have been discussed as candidates, not confirmed final
choices:

-   FastAPI for an API layer.
-   LangGraph or a custom workflow engine.
-   PostgreSQL for authoritative persistent state.
-   Redis for queues/coordination.
-   Docker and Git worktrees for execution isolation.
-   OpenTelemetry for observability.
-   Claude and OpenAI/Codex as model/coding-agent integrations.

Do not describe these as implemented or final selections unless the user
later confirms them.

# 3. Vision and scope

## 3.1 Example target task

"Implement a refund API endpoint with request validation, database
integration, unit tests, integration tests, documentation, and code
review."

The future platform should: 1. Understand and classify the task. 2.
Identify missing requirements and ask for clarification. 3. Plan work
and define acceptance criteria. 4. Select specialist agents. 5. Give
agents only required context and permissions. 6. Execute in controlled
workspaces. 7. Run tests and quality checks. 8. Review implementation
and security risks. 9. Request approval for high-impact actions. 10.
Produce evidence-backed results and an auditable execution history.

## 3.2 Initial non-goals

The initial foundation does not need unrestricted autonomous deployment,
unrestricted shell/network/repository access, unbounded recursive
delegation, automatic risky merges, mandatory dependence on one LLM
provider, or a claim of real code generation when only a placeholder
agent ran.

# 4. Core engineering principles

1.  **Deterministic control plane, bounded autonomous agents.** The
    orchestrator owns workflow progression; agents own bounded reasoning
    and execution.
2.  **Contract-first design.** Components communicate through explicit,
    versionable contracts.
3.  **Registry-driven extensibility.** Avoid hard-coded agent-name
    branches in the orchestrator.
4.  **Least privilege.** Agents receive only the tools, files,
    credentials, and permissions needed.
5.  **Evidence-based completion.** An agent saying "done" is not proof.
    Required tests, reviews, and acceptance criteria must be checked.
6.  **Explicit failure semantics.** Distinguish missing capabilities,
    invalid input, policy blocks, timeouts, execution failures,
    verification failures, and no-op outcomes.
7.  **Observability by design.** Use stable identifiers and structured
    events.
8.  **Provider/framework neutrality.** Keep business contracts
    independent from a particular model provider or agent framework.
9.  **Human control for high-impact actions.** Protected-branch merges,
    deployments, production data changes, permission changes, and
    expensive actions need policy and possibly human approval.
10. **Incremental evolution.** Small, tested changes; preserve working
    code unless there is a reason to replace it.

# 5. Target architecture

The target architecture has five conceptual layers. Exact technology
choices remain open.

## 5.1 Interfaces and triggers

Potential entry points: CLI, Web UI, IDE, REST API, GitHub events/PRs,
schedules, and external system events. They submit normalized task
requests to the control plane and should not implement separate
orchestration logic.

## 5.2 Control plane

Expected components: - Task intake and validation. - Task
classification. - Workflow orchestrator. - Agent registry. -
Workflow/state manager. - Scheduler/run coordinator. - Policy and
approval engine. - Budget and concurrency manager. - Retry, timeout, and
cancellation policy. - Audit event recording.

The control plane should remain deterministic wherever possible.

## 5.3 Execution plane

Potential specialist agents: - Planner. - Requirements Analyst. -
Architect. - Developer. - Tester. - Code Reviewer. - Security
Reviewer. - Debugging. - Performance. - DevOps. - Documentation.

These are target roles; they are not all implemented.

## 5.4 Shared intelligence and integration

Planned shared services: - Model Gateway. - MCP Gateway. - Skills and
Rules catalog. - Hooks/lifecycle events. - Memory service. -
Knowledge/RAG. - Evaluation engine. - Prompt and artifact versioning. -
Tool catalog and permission policy.

These should be reusable services, not duplicated inside each agent.

## 5.5 Platform foundation

Production-oriented capabilities: - Isolated workspaces. - Git worktrees
or equivalent. - Secret management. - Artifact storage. - Persistent
database. - Queue/coordination. - Structured logs, metrics, traces. -
Audit trail. - CI/CD. - Configuration, feature flags, backup, retention,
recovery.

**Architecture north star:** The orchestrator controls the process;
agents perform bounded reasoning; policy and evaluation control risk.

# 6. Agent model and contracts

Each agent should have: - Stable name/identifier and version. - Clear
responsibility and scope. - Declared input/output contract. - Declared
capabilities and tool permissions. - Timeout/resource limits. -
Lifecycle hooks. - Structured result and error semantics.

## 6.1 Standard lifecycle

Initial intended lifecycle:

`initialize → validate → execute → finalize`

Future extensions may include `before_execute`, `after_execute`,
`on_failure`, `on_cancel`, and `health_check`.

Cleanup must be attempted after execution. A cleanup failure must not
silently erase the original execution failure; error
preservation/aggregation needs explicit design.

## 6.2 Initial task states

-   `PENDING`: accepted but not started.
-   `RUNNING`: execution in progress.
-   `DONE`: work completed and required verification passed.
-   `NO_OP`: no change was required; intentional outcome.
-   `BLOCKED`: cannot proceed due to missing prerequisite, capability,
    approval, or policy.
-   `FAILED`: unexpected execution or system failure.

A missing agent may be `BLOCKED`; an internal `KeyError` thrown by an
agent is an execution failure and must be `FAILED`.

`PENDING` and `RUNNING` are lifecycle states, not terminal agent result
states. A final `AgentResult` should use a terminal status. A
failed/blocked result should include a meaningful error.

## 6.3 Execution context

Every run should have: - `task_id` - `execution_id` - `correlation_id`

Potential future context fields: project/repository identity, actor
identity, permission scope, deadline, budget, cancellation token, trace
context, approved tool list, memory references.

Never put secrets directly into context or logs.

# 7. Orchestration and workflow

The orchestrator should: 1. Receive a validated task. 2. Create an
execution record. 3. Resolve an agent through the registry. 4. Apply
policy and permission checks. 5. Build scoped execution context. 6. Run
the agent lifecycle. 7. Capture structured results. 8. Map errors to
correct statuses. 9. Record timestamps and events. 10. Return an
execution record.

The orchestrator must not contain specialist domain logic.

A richer future workflow was discussed:

`RECEIVED → ANALYZING → DESIGNING → DESIGN_REVIEW → PLANNING → IMPLEMENTING → SIMPLIFYING → VERIFYING → REVIEWING → RISK_CHECK → AWAITING_APPROVAL → PR_READY → COMPLETED`

Failure, cancellation, and blocked branches must be explicit. This
workflow is proposed and is not in the current code.

Agent handoffs should use explicit, versioned artifacts, not hidden
conversational state. Examples: requirements artifact, architecture
decision, task breakdown, code diff, test evidence, review findings,
security findings.

Retries must be bounded and policy-controlled. Before retrying an
uncertain write, inspect current state. Use idempotency keys for
repeatable external operations; do not blindly retry operations that may
already have succeeded.

# 8. Model Gateway

Partly implemented: `app/models` has a provider-neutral interface and a
Claude adapter. The full gateway is planned. Its responsibilities may
include provider-neutral invocation, capability discovery, routing,
context-window management, token/cost tracking, timeouts, rate limits,
structured output validation, provider adapters, fallback policy, and
model/version observability.

Model changes should be evaluated before rollout and support controlled
rollout/rollback. The user chose Claude for the developer agent. The
interface keeps other providers possible.

# 9. MCP Gateway and tools

MCP is part of the intended integration direction. The user's wider
ecosystem context indicates MCP is already working, but this Factory
repository does not contain an MCP implementation.

The Factory's MCP integration should centralize server/tool discovery,
expose tools through controlled adapters, enforce per-agent allowlists,
validate arguments/results, apply timeouts/resource limits, audit calls,
protect credentials, and require approval for sensitive operations.

Do not allow every agent to create unrestricted MCP connections. Treat
external tool output as untrusted data.

# 10. Skills, Rules, Hooks, Memory

These are separate concepts:

-   **Skills:** reusable capability packages describing how to perform a
    task, with instructions/resources and sometimes executable helpers.
-   **Rules:** constraints and conventions for behavior, coding,
    security, architecture, and project requirements.
-   **Hooks:** lifecycle-triggered actions/checks at defined execution
    points.
-   **Memory:** retained context with explicit scope and access
    controls.

Potential memory scopes: 1. Run/session memory. 2. Project memory. 3.
Organizational memory.

Memory must respect permissions, provenance, and freshness. It is not
unquestionable truth.

# 11. Security and governance

Security is foundational: - Least privilege. - Tool allowlists. - Scoped
repository/workspace access. - Secret isolation. - No secrets in
prompts/logs/artifacts unless protected. - Prompt-injection-aware
treatment of untrusted content. - Approval gates for high-impact
actions. - Audit records for sensitive actions. - Resource budgets and
execution limits. - Sandboxed execution where appropriate. - Separate
planning permission from execution permission.

Potential high-risk actions: production deployment, protected-branch
merge, destructive database operations, permission/secret changes,
external publishing/communication, unbounded or expensive execution.

# 12. Evaluation and quality gates

Evaluate behavior, not merely whether a model returned text.

Potential metrics: - Task success and acceptance-criteria pass rates. -
Test pass rate. - Defect escape rate. - Review/security findings. -
Unsupported-claim/hallucination rate. - Tool-call correctness. - Latency
and cost. - Retry frequency. - Human intervention rate. -
Reproducibility.

Use representative datasets including edge cases, failures, and
adversarial inputs. Do not claim impact without measured evidence.

# 13. Observability and audit

Planned telemetry: - Structured logs, metrics, distributed traces. -
Execution timeline and agent lifecycle events. - Tool invocation
records. - Model usage/cost. - Retry/timeout events. - Approval
decisions. - Artifact references and failure classification.

Use task, execution, and correlation IDs. OpenTelemetry was discussed as
a candidate, not selected or implemented.

# 14. Current repository and implementation

The code covers Day 1 through Day 11 of the build. A task runs end to end
through the queue, worker, orchestrator, agent and workspace, and its
artifacts and execution record are saved.

``` text
app/
├── main.py            create_application() wiring and sample task
├── pipeline.py        submit() and run_until_idle()
├── core/              settings
├── schemas/           task, context, result, record, agent manifest
├── agents/            contract, typed errors, registry, developer agent and
│                      the requirements, tester, reviewer and security agents
├── live_run.py        one small live task within a cost limit
├── models/            model interface, Claude adapter, prices, budget, fake
├── sandbox/           runs untrusted code with limits: Docker and local
├── verification/      pytest and acceptance runners, contracts, quality gate
├── orchestrator/      runs one attempt, with its checks, and records it
├── workflow/          status state machine
├── repositories/      execution records: SQLite and in-memory
├── queue/             in-memory task queue and dead-letter queue
├── workers/           worker
├── retry/             retry policy and delayed scheduler
├── workspaces/        isolated local directories
└── artifacts/         manifest with SHA-256 hashes

tests/                 unit tests per package, plus test_pipeline.py (end to end)
.github/workflows/     CI on Python 3.12, with Docker, plus Windows checks
                      and a vulnerability scan of the sandbox image
```

## 14.1 Build history

Only the Day 8 commit names its day. The other day numbers follow commit
order, which differs from the original plan for Days 5 to 7.

-   Day 1: contracts, registry, orchestrator, placeholder agent.
-   Day 2: lifecycle, `AgentContext`, typed errors, validation, CI.
-   Day 3: agent manifest and capability discovery.
-   Day 4: workflow state machine and transition history.
-   Day 5: execution repositories (SQLite and in-memory).
-   Day 6: task queue and worker.
-   Day 7: retry policy, delayed retries, dead-letter queue.
-   Day 8: isolated workspaces and artifact manifest.
-   Pipeline wiring: `app/main.py` connects all of the above.
-   Real developer agent: model interface, Claude adapter, verification.
-   Day 9: secure execution runtime (section 14.4).
-   Day 10: independent verification and quality gate (section 14.5).
-   Day 11: verification trust hardening (section 14.5) and a cost limit for
    model calls (section 14.6).

## 14.2 Runtime behavior

-   Each attempt gets its own execution ID, execution record and
    workspace. The task ID stays the same across attempts.
-   A FAILED attempt with a retryable error type is retried with
    exponential backoff, by default 3 attempts with 5 and 10 second
    delays. Unknown error types are not retried.
-   BLOCKED tasks and tasks out of attempts go to the dead-letter queue.
-   When the agent returns a result, the orchestrator writes
    `artifact_manifest.json` to the workspace and stores the artifact
    list on the execution record.
-   `run_until_idle()` blocks while waiting for a retry delay.

`DeveloperAgent` asks a model for files, writes them to the workspace and
runs their tests. Failures go back to the model, for at most 3 attempts.
An unusable answer, such as one cut off at the length limit, goes back with
the reason too, so the same request is never repeated within an execution.
An answer the provider interrupted counts as an outage. The agent writes
through the workspace manager that the orchestrator puts in `AgentContext`.

The agent's own result is only a claim. The execution's status comes from
the quality gate:

-   `DONE`: the agent's tests passed and so did every independent check.
-   `BLOCKED`: no positive safety verdict, no independent checking model, no verification agent, model, workspace, sandbox or valid credentials.
-   `FAILED`: a refusal, no passing tests or a closed gate, which is not
    retried, or a temporary provider outage, which is.

**Important:** The Claude adapter is tested against a fake HTTP
transport. No live call has been verified yet.

## 14.3 Known gaps

1.  One model provider, without routing. The budget is per process and in
    memory, with no limits per task or per day.
2.  The checking agents are models. They can miss defects, and a different
    model than the developer agent's (the default) lowers that risk without
    removing it. A wrong hidden case makes
    correct code fail, and nothing disputes it automatically.
3.  The queue, pending retries and dead-letter queue are in memory and
    are lost when the process stops.
4.  The application runs a single worker in one process.
5.  No agent timeout or cancellation.
6.  Workspaces are never cleaned up automatically.
7.  No idempotency keys for external operations.
8.  No structured logging, metrics or traces beyond execution records.
9.  No API/UI, MCP Gateway, policy/approval engine or evaluation
    framework.

10. Hostile code sees the case it is running. It can guess easy results,
    such as `True` or the name of an exception, and can behave well only while it is tested. The
    security review looks for the latter, without any guarantee.

## 14.4 Secure execution runtime (Day 9)

`SandboxBackend` runs a Python command on a workspace and returns its exit
code, output and one report file. `PytestRunner` depends only on it.

-   `DockerBackend` (default): a new container per run without network,
    capabilities, a writable system or host mounts. Files go in as a tar
    stream to a size-limited memory file system, and only output and the
    report come back, each with a size limit. Changes to the workspace
    are discarded.
-   `LocalProcessBackend`: a plain subprocess with time and output limits.
    Not isolation. It must be chosen with `SANDBOX_BACKEND=local`.

Decisions:

-   A missing or incomplete sandbox blocks the task before any model call.
    There is no fallback to the local backend.
-   Copying files in, rather than mounting the workspace, bounds disk use,
    keeps generated code from planting links on the host and avoids file
    ownership problems.
-   Output is limited while it is read. pytest's capture is off because it
    writes to a temporary file that this limit does not see.
-   Controlling a normal Docker daemon amounts to root on its machine. The
    factory warns when the daemon has no user namespaces, and refuses it
    with `SANDBOX_REQUIRE_USERNS=1`. This is not the default, because most
    installations would then not work.
-   Limits are checked for type, finiteness and range, not only sign.
-   A cleanup failure is logged and never replaces the result or error of
    the run. Containers carry an expiry time, and each run first removes
    expired ones, so other factories on the same daemon are not affected.
-   The image is pinned by digest and package hash. Dependabot proposes
    updates; a separate workflow scans the image weekly and on change.
-   A container shares the host's kernel. Running it under gVisor or in a
    virtual machine would be the next step for stronger isolation.

On Windows the local backend uses a job object to stop child processes. On
POSIX it stops the process group, which a process can leave by starting its
own session; in the Docker backend it cannot get away.

## 14.5 Independent verification and quality gate (Day 10)

`Orchestrator` runs every agent with the `code_implementation` capability
through `VerifiedDelivery`: requirements, hidden acceptance cases, code, then
the checks, then the gate. Without a delivery such an agent is BLOCKED. The
README describes the steps and what each agent sees.

Decisions:

-   **The verdict is reached outside the sandbox.** Code shares a process with
    whatever tests it there, so any verdict from inside can be forged. The
    sandbox gets only expressions to evaluate and returns raw observations.
    `AcceptanceRunner` compares them with expected values it never sent.
    Cases that compare or assert inside the sandbox are rejected.
-   **The developer agent's own tests are feedback, not evidence.** The gate
    does not look at them.
-   **The tester never sees code, and the developer never sees expected
    results.** Both work from the same criteria and interface. A failed case is
    reported with its input and what was observed, so that code cannot be
    written to match the cases.
-   **Reviewers report, the gate decides.** Reviewers return findings and one
    verdict per criterion in a checked format. `QualityGate` applies fixed
    rules. Missing, unusable or outdated evidence counts as failure; each check
    names a hash of the code it saw.
-   **Reviewed files are untrusted.** They are passed as JSON data, and the
    prompts treat instructions inside them as a finding.
-   Reviews run only after the acceptance cases pass, to avoid paying for the
    review of code that must change anyway.
-   Roles are found by capability. An agent that writes code cannot fill one.

Trust hardening (Day 11):

-   **One sandbox per case.** At first all cases shared a container and a
    file, so code could read the inputs of every hidden case and special-case
    them. Now a sandbox holds one case, which the probe deletes from disk before
    it imports the code. Nothing survives from one case to the next. Cases run
    four at a time in Docker, and one at a time in the local backend, where
    they could otherwise find each other.
-   **An observation counts only if its process ended normally.**
-   **Four roles, four agents.** Delivery is BLOCKED before any model call
    when one agent would have to fill two roles.
-   **Another model checks by default.** It is of the same class as the default
    writer, so that checking is not the weaker half.
-   **Independence is enforced, not only recorded.** `MODEL_INDEPENDENCE` is
    `model` by default, which the user chose, or `family`. A setup that breaks it
    is refused at startup. Delivery applies it again to the models that really
    answered, because providers switch models after a refusal or an outage. What
    cannot be shown to differ counts as the same.
-   The developer agent is still told the inputs of cases that failed. Without
    them it could not fix much. It never learns the expected results.

## 14.6 Cost limit

`ModelBudget` counts the cost of every model call, and `BudgetedModel` puts an
agent's calls under it. `create_application()` gives all default agents one budget,
from `MODEL_BUDGET_USD`, by default $5. The README describes the behavior.

Decisions:

-   **Reserve the worst case before a call.** Adding up costs afterwards would
    let one long answer exceed the limit. The prompt is counted as one token per
    byte, which is always enough and needs no extra request.
-   **An unknown cost counts in full.** Failed and refused calls can be billed
    too, so errors carry their cost. A refusal is counted even where Anthropic
    does not charge for it.
-   **There is always a budget**, and an invalid value or a model without a known
    price stops the task instead of running without a limit.
-   A used-up budget makes the task BLOCKED, which is never retried, because a
    person has to decide about spending more.
-   The first live run is `python -m app.live_run --yes`. The user starts it, with
    their own key.

## 14.7 Safety check

`SafetyCheck` asks NVIDIA's decision model whether a task is safe before any other
model call. It fails closed: only a valid probability of at least
`SAFETY_MIN_PROBABILITY` lets the task run. The service answers with the probability
in `answers.safe_to_run.noul`, not with true or false. NVIDIA says that the client
sets the threshold; 0.9 is our choice and has not been tuned on live answers.
`SAFETY_CHECK_ENABLED` is on by default, and then a missing key stops the startup.

# 15. Agent contract and lifecycle (Day 2)

Implemented: typed agent exceptions, `AgentContext`, the initialize →
validate → execute → finalize lifecycle, input and result validation,
orchestrator error classification, execution and correlation IDs, and
GitHub Actions CI. CI runs Python 3.12 only; 3.11 was also planned.

`AgentContext` holds the task ID, execution ID, correlation ID,
metadata, start timestamp, workspace path, workspace manager and the inputs that
earlier steps hand to the agent.

## 15.1 Day 2 code caveats to resolve

Items 1 and 3 are resolved in the current code. Item 2 still applies:
`AgentExecutionError` is defined and retryable, but nothing raises it.

1.  Ensure `AgentValidationError` is imported and used consistently in
    `base.py`.
2.  `AgentExecutionError` was defined but not consistently used in the
    shared sample.
3.  The sample orchestrator sets `RUNNING` and `started_at` before
    registry lookup. A missing agent should ideally be blocked without
    pretending agent execution started.
4.  Resolved: a `finalize()` exception no longer masks the original
    failure. `BaseAgent.run()` keeps the original exception or
    FAILED/BLOCKED result and attaches the cleanup error, so the
    execution record's `error` shows both. If only cleanup fails, the
    cleanup exception is still raised.
5.  Broad `except Exception` should preserve structured error categories
    and must not hide programming errors.
6.  Calculate the actual test count from pytest collection; do not
    assume the count.
7.  Verify GitHub Actions workflow versions and behavior.
8.  Consider defensive copying/validation of mutable metadata at trust
    boundaries.
9.  Validate output/error types and status combinations.
10. Define when agents raise `AgentExecutionError` versus when the
    framework wraps unexpected exceptions, preserving the original
    cause.

# 16. Roadmap

The roadmap is iterative; dates and durations are not locked.

## Phase 1 --- Foundation and hardening

Days 1 to 8 are implemented; section 14.1 lists what each delivered.
Still open from the original Phase 1 plan:

-   Agent timeout and cancellation.
-   Idempotency and recovery after a restart.
-   Structured events.
-   Explicit handoffs between agents.

## Phase 2 --- Real agent execution

-   Planner and task decomposition.
-   Architect and design artifacts.
-   Developer agent with real coding-tool integration.
-   Requirements, tester, reviewer and security agents (in place).
-   Evidence-backed completion (in place: the quality gate).
-   Controlled workspace execution (in place: per-attempt directories and
    a Docker sandbox for generated tests).

## Phase 3 --- Shared intelligence and integrations

-   Model Gateway.
-   MCP Gateway.
-   Skills/Rules catalog.
-   Hooks.
-   Memory.
-   Knowledge/RAG.
-   Tool policy and permissions.

## Phase 4 --- Enterprise reliability and governance

-   Persistent state (execution records are in SQLite; the queue is not
    persistent).
-   Queue/concurrency (in-memory queue and single worker in place).
-   Workspace isolation beyond separate directories.
-   Secrets management.
-   Audit trail.
-   Approval workflows.
-   Budgets/quotas.
-   Security hardening.

## Phase 5 --- Evaluation and observability

-   Evaluation datasets and regression runs.
-   Agent/model comparison.
-   Traces and metrics dashboards.
-   Cost/latency tracking.
-   Failure analysis.
-   Controlled rollout and rollback.

## Phase 6 --- Interfaces and adoption

-   CLI, API, web dashboard, IDE integration, GitHub integration,
    team/project management, documentation.

Do not implement every phase at once. Each phase needs acceptance
criteria and tests.

# 17. Related use cases and project status

The user's wider context indicates: - Agentic Software Engineering
Factory --- reported as working by the user; this repository now
contains the foundation through Day 8. - AI Knowledge Assistant --- reported as
working by the user. - MCP --- reported as working in the wider
ecosystem.

Potential Factory extensions discussed: 1. AI Code Review and Security
Assistant. 2. CI/CD Failure Diagnosis and Test Intelligence.

These two extensions are proposals, not confirmed implemented products.

# 18. Development and collaboration protocol

The user wants to implement this project collaboratively with actual
code, not just discuss theory.

For every feature: 1. Explain the problem and why it matters. 2. Define
acceptance criteria. 3. Inspect current repository files. 4. Propose a
minimal design. 5. Implement in small, understandable steps. 6. Add unit
tests. 7. Add integration tests where needed. 8. Run tests, or ask the
user to run them if execution is unavailable. 9. Review edge cases and
security implications. 10. Explain engineering decisions. 11. Provide a
Git commit message. 12. Update this document when decisions/status
change.

Repository safety: - Never claim local files were changed unless a tool
actually changed them. - Never claim tests passed unless actually run or
user supplied output. - Inspect latest repository state before replacing
files. - Do not overwrite user changes without understanding them. -
Keep `.env`, keys, tokens, and credentials out of Git. - Use meaningful
small commits. - Keep `main` stable; use feature branches as the project
grows.

Teaching style: For each major design choice explain the problem,
rationale, alternatives/trade-offs, failure modes, security
implications, tests, and how to explain it in an interview. Avoid
dumping code without explaining component interactions.

# 19. Definition of done

A feature is complete only when: - Requirements and acceptance criteria
are clear. - Code is implemented. - Contracts and errors are explicit. -
Unit tests pass. - Relevant integration tests pass. - Failure paths are
tested. - Security/permissions are considered. - Observability/audit
requirements are considered. - Documentation is updated. - CI passes. -
Changes are committed and pushed. - The user can explain the
implementation.

Milestone status vocabulary: - `PLANNED` - `IN_PROGRESS` -
`IMPLEMENTED` - `TESTED` - `MERGED` - `BLOCKED`

Do not mark a milestone complete merely because code snippets were
provided.

# 20. Open architecture decisions

  -----------------------------------------------------------------------
  Decision                Status                  Evaluation criteria
  ----------------------- ----------------------- -----------------------
  API framework           Open                    API needs, async model,
  (e.g. FastAPI)                                  ecosystem

  Workflow framework      Open                    State semantics,
  (e.g. LangGraph vs                              durability, debugging,
  custom engine)                                  portability

  Persistent database     Open                    Transactions, audit,
                                                  query patterns

  Queue/coordination      Open                    Concurrency,
                                                  reliability,
                                                  operational complexity

  Workspace isolation     Open                    Threat model, execution
                                                  model, cost

  Model provider          Claude (Anthropic),     Confirmed by the user;
                          behind a swappable      other providers can be
                          interface               added

  Model routing           Open                    Quality, latency, cost,
                                                  privacy, capabilities

  MCP strategy            Open                    Server trust, tool
                                                  permissions, audit

  Memory/RAG stack        Open                    Data boundaries,
                                                  retrieval quality,
                                                  provenance

  Observability stack     Open                    Tracing, metrics, logs,
                                                  deployment constraints

  Deployment model        Open                    Local-first, hosted, or
                                                  hybrid

  UI approach             Open                    CLI/API first, then
                                                  web/IDE requirements
  -----------------------------------------------------------------------

The current code uses a custom state machine, SQLite, an in-memory queue
and local directories. These are working defaults, not locked choices.

Choose technologies based on concrete requirements, not popularity.
Record decisions when the user confirms them.

# 21. Risks and engineering watchlist

1.  False success: agent says `DONE` without evidence --- add
    verification gates.
2.  Prompt injection: repository files/issues/docs/tool output may
    contain malicious instructions --- treat as untrusted data.
3.  Privilege escalation: enforce policy at tool boundaries.
4.  Context leakage: do not share unrelated project memory with every
    agent.
5.  Non-idempotent retries: inspect state and use idempotency keys.
6.  Unbounded cost: add model/tool budgets, token limits, deadlines.
7.  Concurrency conflicts: isolate workspaces or use an explicit
    conflict strategy.
8.  Model drift: evaluate and stage model updates.
9.  Poor observability: propagate execution IDs and events.
10. Over-engineering: do not add distributed infrastructure before a
    real need.
11. Tight coupling: keep agent/model/tool providers behind contracts.
12. Cleanup errors: preserve original execution errors if cleanup also
    fails.

# 22. Immediate next step

Prove and contain the developer agent (Phase 2):

1.  Run a first task against the live Claude API.
2.  Add a cost budget, since verification multiplies the model calls.

Current milestone status:

-   **Days 1 to 8 and pipeline wiring:** `TESTED`, covered by the pytest
    suite, including end-to-end tests in `tests/test_pipeline.py`.
-   **Real developer agent:** `TESTED` with a fake model and transport,
    not yet against the live API.
-   **Verification agents and quality gate:** `TESTED` with fake models and
    the real sandbox, not yet against the live API.
-   **Model gateway, MCP, approvals, API:** `PLANNED`.

# 23. Instructions for future AI assistants

Use this document as baseline context.

1.  Do not ask the user to repeat decisions already recorded here.
2.  Distinguish confirmed decisions from proposals and open questions.
3.  Inspect the latest repository before changing code.
4.  Do not assume GitHub still matches this document; `main` may have
    advanced.
5.  Do not claim implementation, tests, deployment, or integrations
    exist unless verified.
6.  Preserve the hybrid architecture: deterministic orchestration plus
    bounded specialist agents.
7.  Preserve extensibility for agents, tools, MCP, and model providers.
8.  Prefer typed contracts, explicit states, least privilege,
    evidence-based completion, and observability.
9.  Teach through implementation and explain engineering reasoning.
10. Update this document whenever a meaningful decision, status, or
    architecture changes.

## Project north star

Build a reliable, extensible Agentic Software Engineering Factory where
deterministic control, specialist agent reasoning, secure tool access,
measurable evaluation, and human governance work together to deliver
real software engineering outcomes.
