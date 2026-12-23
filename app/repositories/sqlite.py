import json
import sqlite3
from datetime import datetime
from pathlib import Path

from app.repositories.base import ExecutionRepository
from app.repositories.errors import (
    DuplicateExecutionError,
    ExecutionNotFoundError,
    RepositorySerializationError,
)
from app.schemas.task import ExecutionRecord, TaskStatus

class SQLiteExecutionRepository(ExecutionRepository):

    def __init__(self, database_path: str = "data/executions.db"):

        self.database_path = database_path

        if database_path != ":memory:":
            Path(database_path).parent.mkdir(
                parents=True,
                exist_ok=True,
            )

        self._initialize_database()

    def _connect(self):
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize_database(self):

        with self._connect() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS execution_records (
                    execution_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    agent_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,
                    correlation_id TEXT,
                    output TEXT NOT NULL,
                    error TEXT,
                    error_type TEXT,
                    state_history TEXT NOT NULL,
                    workspace_path TEXT,
                    artifacts TEXT NOT NULL DEFAULT '[]'
                )
            """)

            existing_columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(execution_records)"
                ).fetchall()
            }
            if "workspace_path" not in existing_columns:
                connection.execute(
                    "ALTER TABLE execution_records ADD COLUMN workspace_path TEXT"
                )
            if "artifacts" not in existing_columns:
                connection.execute(
                    "ALTER TABLE execution_records ADD COLUMN artifacts TEXT NOT NULL DEFAULT '[]'"
                )

            connection.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_execution_task_id
                ON execution_records(task_id)
            """)

    @staticmethod
    def _serialize(record: ExecutionRecord) -> tuple:

        if not record.execution_id:
            raise ValueError("execution_id is required")

        try:
            return (
                record.execution_id,
                record.task_id,
                record.agent_name,
                record.status.value,
                record.created_at.isoformat(),
                (
                    record.started_at.isoformat()
                    if record.started_at else None
                ),
                (
                    record.completed_at.isoformat()
                    if record.completed_at else None
                ),
                record.correlation_id,
                json.dumps(record.output),
                record.error,
                record.error_type,
                json.dumps(record.state_history),
                record.workspace_path,
                json.dumps(record.artifacts),
            )
        except (TypeError, ValueError, AttributeError) as exc:
            raise RepositorySerializationError(
                f"Unable to serialize execution: {exc}"
            ) from exc

    @staticmethod
    def _deserialize(row: sqlite3.Row) -> ExecutionRecord:

        return ExecutionRecord(
            execution_id=row["execution_id"],
            task_id=row["task_id"],
            agent_name=row["agent_name"],
            status=TaskStatus(row["status"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            started_at=(
                datetime.fromisoformat(row["started_at"])
                if row["started_at"] else None
            ),
            completed_at=(
                datetime.fromisoformat(row["completed_at"])
                if row["completed_at"] else None
            ),
            correlation_id=row["correlation_id"],
            output=json.loads(row["output"]),
            error=row["error"],
            error_type=row["error_type"],
            state_history=json.loads(row["state_history"]),
            workspace_path=row["workspace_path"],
            artifacts=json.loads(row["artifacts"]),
        )

    def create(self, record: ExecutionRecord) -> None:

        values = self._serialize(record)

        try:
            with self._connect() as connection:
                connection.execute("""
                    INSERT INTO execution_records (
                        execution_id,
                        task_id,
                        agent_name,
                        status,
                        created_at,
                        started_at,
                        completed_at,
                        correlation_id,
                        output,
                        error,
                        error_type,
                        state_history,
                        workspace_path,
                        artifacts
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, values)

        except sqlite3.IntegrityError as exc:
            raise DuplicateExecutionError(
                f"Execution already exists: {record.execution_id}"
            ) from exc

    def update(self, record: ExecutionRecord) -> None:

        values = self._serialize(record)

        with self._connect() as connection:
            cursor = connection.execute("""
                UPDATE execution_records
                SET
                    task_id = ?,
                    agent_name = ?,
                    status = ?,
                    created_at = ?,
                    started_at = ?,
                    completed_at = ?,
                    correlation_id = ?,
                    output = ?,
                    error = ?,
                    error_type = ?,
                    state_history = ?,
                    workspace_path = ?,
                    artifacts = ?
                WHERE execution_id = ?
            """, values[1:] + (values[0],))

            if cursor.rowcount == 0:
                raise ExecutionNotFoundError(
                    f"Execution not found: {record.execution_id}"
                )

    def get(self, execution_id: str) -> ExecutionRecord | None:

        with self._connect() as connection:
            row = connection.execute("""
                SELECT * FROM execution_records
                WHERE execution_id = ?
            """, (execution_id,)).fetchone()

        return self._deserialize(row) if row else None

    def list_all(self) -> list[ExecutionRecord]:

        with self._connect() as connection:
            rows = connection.execute("""
                SELECT * FROM execution_records
                ORDER BY created_at ASC
            """).fetchall()

        return [
            self._deserialize(row)
            for row in rows
        ]