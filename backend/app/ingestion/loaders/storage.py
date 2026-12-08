"""Original-file storage (local filesystem; swap for object storage via the interface)."""

from __future__ import annotations

import os
import uuid
from abc import ABC, abstractmethod
from pathlib import Path

from app.config import get_settings


class FileStorage(ABC):
    @abstractmethod
    def save(self, workspace_id: uuid.UUID, document_id: uuid.UUID, ext: str, data: bytes) -> str: ...

    @abstractmethod
    def path(self, key: str) -> Path: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...


class LocalFileStorage(FileStorage):
    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or get_settings().upload_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, workspace_id: uuid.UUID, document_id: uuid.UUID, ext: str, data: bytes) -> str:
        # Server-generated names only: user filenames never touch the filesystem.
        key = f"{workspace_id}/{document_id}{ext}"
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)
        return key

    def path(self, key: str) -> Path:
        target = (self.root / key).resolve()
        if not target.is_relative_to(self.root):
            raise ValueError("Invalid storage key")
        return target

    def delete(self, key: str) -> None:
        """Secure delete: overwrite then unlink."""
        target = self.path(key)
        if not target.exists():
            return
        size = target.stat().st_size
        with open(target, "r+b") as fh:
            fh.write(os.urandom(min(size, 64 * 1024 * 1024)))
            fh.flush()
            os.fsync(fh.fileno())
        target.unlink(missing_ok=True)


def get_storage() -> FileStorage:
    return LocalFileStorage()
