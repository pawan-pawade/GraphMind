"""An application lease for CLI writers and the Streamlit owning process."""

import atexit
import os
from pathlib import Path
from threading import Lock, RLock
from typing import Self

from graphmind.graph.snapshots import GraphStateError


class StoreOwner:
    def __init__(self, path: Path) -> None:
        path = path.resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = path.with_name(f"{path.name}.owner.lock").open("a+b")
        try:
            if os.name == "nt":
                import msvcrt

                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            self._file.close()
            raise GraphStateError("STORE_OWNED", "Another GraphMind process owns this store. Close that workspace before writing from the CLI.") from error

    def close(self) -> None:
        self._file.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


_workspace_claims: dict[Path, RLock] = {}
_claims_lock = Lock()


def claim_workspace(path: Path) -> RLock:
    """Reserve the store until process exit and serialize workspace scripts."""
    path = path.resolve()
    with _claims_lock:
        if path not in _workspace_claims:
            lease = StoreOwner(path)
            atexit.register(lease.close)
            _workspace_claims[path] = RLock()
        return _workspace_claims[path]
