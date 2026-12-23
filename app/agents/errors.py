class AgentError(Exception):
    """Base exception for agent-related failures."""

class AgentNotFoundError(AgentError):
    """Requested agent is not registered."""

class AgentUnavailableError(AgentError):
    """Agent is registered but currently disabled."""

class AgentValidationError(AgentError):
    """Agent rejected the task during validation."""

class AgentExecutionError(AgentError):
    """Agent failed while executing the task."""

class InvalidAgentResultError(AgentError):
    """Agent returned an invalid result."""

class WorkflowError(Exception):
    """Base exception for workflow-related errors."""

class WorkflowTransitionError(WorkflowError):
    """Raised when a workflow state transition is invalid."""