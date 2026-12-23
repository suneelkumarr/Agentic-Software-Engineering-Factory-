class WorkspaceError(Exception):
    """Base workspace error."""

class WorkspaceAlreadyExistsError(WorkspaceError):
    """Workspace already exists."""

class WorkspaceNotFoundError(WorkspaceError):
    """Workspace does not exist."""

class WorkspaceSecurityError(WorkspaceError):
    """Unsafe workspace path or operation."""