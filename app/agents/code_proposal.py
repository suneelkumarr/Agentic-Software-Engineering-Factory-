"""The files a model proposes, checked before anything is written."""

import json
from dataclasses import dataclass
from pathlib import PurePosixPath

MAX_FILES = 50
MAX_TOTAL_BYTES = 1_000_000

CODE_PROPOSAL_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "files": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "files"],
    "additionalProperties": False,
}


class InvalidProposalError(ValueError):
    """The proposal breaks a rule. The message is sent back to the model."""


@dataclass(frozen=True)
class CodeProposal:
    summary: str
    files: dict[str, str]

    @property
    def test_paths(self) -> list[str]:
        return [path for path in self.files if _is_test(path)]

    @classmethod
    def parse(cls, text: str) -> "CodeProposal":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise InvalidProposalError(
                f"The response is not valid JSON: {exc}"
            ) from exc

        if not isinstance(data, dict):
            raise InvalidProposalError("The response must be a JSON object")
        summary, entries = data.get("summary"), data.get("files")
        if not isinstance(summary, str) or not isinstance(entries, list):
            raise InvalidProposalError(
                "The response needs a 'summary' string and a 'files' list"
            )
        if not 0 < len(entries) <= MAX_FILES:
            raise InvalidProposalError(
                f"Return between 1 and {MAX_FILES} files"
            )

        files: dict[str, str] = {}
        for entry in entries:
            if (
                not isinstance(entry, dict)
                or not isinstance(entry.get("path"), str)
                or not isinstance(entry.get("content"), str)
            ):
                raise InvalidProposalError(
                    "Each file needs a 'path' string and a 'content' string"
                )
            path = _check_path(entry["path"])
            if path in files:
                raise InvalidProposalError(f"Duplicate path: {path}")
            files[path] = entry["content"]

        _check_size(files)
        for path in files:
            for parent in PurePosixPath(path).parents:
                if str(parent) in files:
                    raise InvalidProposalError(
                        f"{parent} is used as both a file and a folder"
                    )

        proposal = cls(summary=summary, files=files)
        if not proposal.test_paths:
            raise InvalidProposalError(
                "Include at least one pytest file named test_*.py"
            )
        if len(proposal.test_paths) == len(
            [p for p in files if p.endswith(".py")]
        ):
            raise InvalidProposalError(
                "Include the implementation, not only tests"
            )
        return proposal


def _is_test(path: str) -> bool:
    name = PurePosixPath(path).name
    return name.endswith(".py") and (
        name.startswith("test_") or name.endswith("_test.py")
    )


def _check_path(raw: str) -> str:
    path = PurePosixPath(raw)
    if (
        not path.parts
        or path.is_absolute()
        or ".." in path.parts
        # Windows separators, drives and streams.
        or "\\" in raw
        or ":" in raw
        or not raw.isprintable()
    ):
        raise InvalidProposalError(
            f"Paths must be relative and stay in the workspace: {raw!r}"
        )
    if path.name.lower() == "conftest.py":
        # It could change which tests run or how their results are reported.
        raise InvalidProposalError(
            "conftest.py is not allowed; define fixtures in the test files"
        )
    return str(path)


def _check_size(files: dict[str, str]) -> None:
    try:
        size = sum(len(content.encode("utf-8")) for content in files.values())
    except UnicodeEncodeError as exc:
        raise InvalidProposalError("File content must be valid text") from exc
    if size > MAX_TOTAL_BYTES:
        raise InvalidProposalError(
            f"The files exceed {MAX_TOTAL_BYTES} bytes in total"
        )
