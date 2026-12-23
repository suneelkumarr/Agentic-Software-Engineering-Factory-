class WorkflowError(Exception):
    """Base exception for workflow-related errors."""


class WorkflowTransitionError(WorkflowError):
    """Raised when a workflow state transition is invalid."""
