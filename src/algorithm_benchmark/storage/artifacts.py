import hashlib
import io
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO

from ..errors import BenchmarkError
from ..models.common import ArtifactRef

CHUNK_SIZE = 1024 * 1024


def _sync_directory(path: Path) -> None:
    if os.name == "posix":
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


class ArtifactStore:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def path_for(self, reference: ArtifactRef) -> Path:
        return self.root / self.relative_path(reference)

    @staticmethod
    def relative_path(reference: ArtifactRef) -> Path:
        digest = ArtifactRef.model_validate(reference).sha256
        return Path("sha256", digest[:2], digest)

    def put_bytes(self, data: bytes, media_type: str) -> ArtifactRef:
        return self.put(io.BytesIO(data), media_type)

    def put(self, stream: BinaryIO, media_type: str) -> ArtifactRef:
        digest = hashlib.sha256()
        size = 0
        self.root.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.root, prefix=".staging-", delete=False) as staging:
            staged_path = Path(staging.name)
            try:
                for chunk in iter(lambda: stream.read(CHUNK_SIZE), b""):
                    staging.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
                reference = ArtifactRef(sha256=digest.hexdigest(), size_bytes=size, media_type=media_type)
                final_path = self.path_for(reference)
                staging.flush()
                os.fsync(staging.fileno())
                staging.close()
                final_path.parent.mkdir(parents=True, exist_ok=True)
                # A hard link publishes a complete file exclusively and keeps concurrent identical writers safe.
                try:
                    os.link(staged_path, final_path)
                except FileExistsError:
                    self.verify(reference)
                for directory in (final_path.parent, final_path.parent.parent, self.root, self.root.parent):
                    _sync_directory(directory)
                return reference
            finally:
                staging.close()
                staged_path.unlink(missing_ok=True)

    def _verify(self, reference: ArtifactRef, sink: BinaryIO | None = None) -> None:
        digest = hashlib.sha256()
        size = 0
        try:
            with self.path_for(reference).open("rb") as blob:
                for chunk in iter(lambda: blob.read(CHUNK_SIZE), b""):
                    digest.update(chunk)
                    size += len(chunk)
                    if sink is not None:
                        sink.write(chunk)
        except FileNotFoundError as exc:
            raise BenchmarkError(f"Artifact missing: {reference.sha256}") from exc
        if digest.hexdigest() != reference.sha256 or size != reference.size_bytes:
            raise BenchmarkError(f"Artifact checksum or size mismatch: {reference.sha256}")

    def verify(self, reference: ArtifactRef) -> None:
        self._verify(reference)

    def read(self, reference: ArtifactRef) -> bytes:
        destination = io.BytesIO()
        self._verify(reference, destination)
        return destination.getvalue()
