"""Minimal adapter for a persistent Relate store."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Self

import relate


class RelateGraph:
    """Use and close the connection on the thread that opened it."""

    backend = "relate"
    version = relate.__version__

    def __init__(self, path: Path, *, read_only: bool = False) -> None:
        self._connection = relate.connect(str(path), read_only=read_only)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._connection.close()

    def execute(
        self, statement: str, parameters: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Run application-owned Cypher with separately bound values."""
        return [row.to_dict() for row in self._connection.execute(statement, parameters)]

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Commit a group of statements or roll it back on failure."""
        connection = self._connection
        if not connection.autocommit:
            raise RuntimeError("RelateGraph transactions cannot be nested")

        connection.autocommit = False
        try:
            yield
            connection.commit()
        except BaseException:
            connection.rollback()
            connection.autocommit = True
            raise
        else:
            connection.autocommit = True
