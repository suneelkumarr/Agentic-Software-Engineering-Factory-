import pytest

from app.schemas.task import TaskStatus
from app.workflow.errors import WorkflowTransitionError
from app.workflow.state_machine import WorkflowStateMachine

def test_workflow_starts_in_pending():

    machine = WorkflowStateMachine()

    assert machine.current_status == TaskStatus.PENDING
    assert machine.history == ()
    assert machine.is_terminal is False

def test_valid_transition_to_running():

    machine = WorkflowStateMachine()

    event = machine.transition(TaskStatus.RUNNING)

    assert machine.current_status == TaskStatus.RUNNING
    assert event.from_status == TaskStatus.PENDING
    assert event.to_status == TaskStatus.RUNNING

@pytest.mark.parametrize(
    "terminal_status",
    [
        TaskStatus.DONE,
        TaskStatus.NO_OP,
        TaskStatus.BLOCKED,
        TaskStatus.FAILED,
    ],
)
def test_running_can_transition_to_terminal(terminal_status):

    machine = WorkflowStateMachine()
    machine.transition(TaskStatus.RUNNING)

    machine.transition(terminal_status)

    assert machine.current_status == terminal_status
    assert machine.is_terminal is True

@pytest.mark.parametrize(
    "next_status",
    [
        TaskStatus.PENDING,
        TaskStatus.DONE,
        TaskStatus.NO_OP,
    ],
)
def test_invalid_transition_from_pending_is_rejected(next_status):

    machine = WorkflowStateMachine()

    with pytest.raises(WorkflowTransitionError):
        machine.transition(next_status)

@pytest.mark.parametrize(
    "terminal_status",
    [
        TaskStatus.DONE,
        TaskStatus.NO_OP,
        TaskStatus.BLOCKED,
        TaskStatus.FAILED,
    ],
)
def test_terminal_state_cannot_transition(terminal_status):

    machine = WorkflowStateMachine()
    machine.transition(TaskStatus.RUNNING)
    machine.transition(terminal_status)

    with pytest.raises(WorkflowTransitionError):
        machine.transition(TaskStatus.RUNNING)

def test_transition_history_is_preserved():

    machine = WorkflowStateMachine()

    machine.transition(
        TaskStatus.RUNNING,
        reason="Execution started",
    )
    machine.transition(
        TaskStatus.DONE,
        reason="Execution completed",
    )

    history = machine.history

    assert len(history) == 2
    assert history[0].from_status == TaskStatus.PENDING
    assert history[0].to_status == TaskStatus.RUNNING
    assert history[1].from_status == TaskStatus.RUNNING
    assert history[1].to_status == TaskStatus.DONE

def test_history_is_immutable_from_outside():

    machine = WorkflowStateMachine()
    machine.transition(TaskStatus.RUNNING)

    history = machine.history

    assert isinstance(history, tuple)

    with pytest.raises(AttributeError):
        history.append(None)

def test_invalid_initial_status_is_rejected():

    with pytest.raises(ValueError):
        WorkflowStateMachine(TaskStatus.DONE)

def test_invalid_status_type_is_rejected():

    machine = WorkflowStateMachine()

    with pytest.raises(TypeError):
        machine.transition("RUNNING")

def test_can_transition_checks_allowed_states():

    machine = WorkflowStateMachine()

    assert machine.can_transition(TaskStatus.RUNNING) is True
    assert machine.can_transition(TaskStatus.DONE) is False