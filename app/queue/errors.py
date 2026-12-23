class QueueError(Exception):
    """Base queue exception."""

class DuplicateTaskError(QueueError):
    """Task is already present in the queue."""

class TaskNotFoundError(QueueError):
    """Task does not exist in the queue."""

class QueueEmptyError(QueueError):
    """No tasks are available for processing."""