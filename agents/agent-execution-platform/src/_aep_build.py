"""Build-only projection of the sole reviewed lock into ordinary wheels."""

from __future__ import annotations

import os
import stat
from contextlib import ExitStack, suppress
from pathlib import Path

# Setuptools is the existing build dependency; it does not ship these stubs.
from setuptools.command.build_py import build_py  # type: ignore[import-untyped]
from setuptools.errors import FileError  # type: ignore[import-untyped]

_ROOT = Path(__file__).resolve().parents[1]
_LIMIT = 1024 * 1024
_RESOURCE = Path("ai_support/data/agent-runtime.uv.lock")


def _lock_bytes() -> bytes:
    try:
        descriptor = os.open(_ROOT / "uv.lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= _LIMIT:
                raise ValueError
            content = stream.read(_LIMIT + 1)
            if not 0 < len(content) <= _LIMIT:
                raise ValueError
            return content
    except (OSError, ValueError):
        raise FileError("agent_runtime_lock_input") from None


class BuildPy(build_py):
    """Keep editable builds unchanged; emit the fixed resource in regular builds."""

    def get_source_files(self) -> list[str]:
        return [*super().get_source_files(), "uv.lock", "src/_aep_build.py"]

    def get_outputs(self, include_bytecode: bool = True) -> list[str]:
        outputs = super().get_outputs(include_bytecode)
        if not self.editable_mode:
            outputs.append(str(Path(self.build_lib) / _RESOURCE))
        return outputs

    def run(self) -> None:
        if self.editable_mode:
            super().run()
            return
        content = _lock_bytes()
        root = Path(self.build_lib).absolute()
        destination_parent = root / _RESOURCE.parent
        if any(path.is_symlink() for path in (destination_parent, *destination_parent.parents)):
            raise FileError("agent_runtime_lock_output")
        super().run()
        if not self.dry_run:
            try:
                root.mkdir(parents=True, exist_ok=True)
                with ExitStack() as owned:
                    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                    owned.callback(os.close, directory)
                    for part in _RESOURCE.parts[:-1]:
                        with suppress(FileExistsError):
                            os.mkdir(part, dir_fd=directory)
                        directory = os.open(
                            part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory
                        )
                        owned.callback(os.close, directory)
                    # Descriptor-relative operations cannot follow stale parent links.
                    name = _RESOURCE.name
                    temporary = name + ".tmp"
                    descriptor = os.open(
                        temporary,
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                        0o644,
                        dir_fd=directory,
                    )
                    try:
                        with os.fdopen(descriptor, "wb") as stream:
                            stream.write(content)
                        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
                    finally:
                        with suppress(FileNotFoundError):
                            os.unlink(temporary, dir_fd=directory)
            except OSError:
                raise FileError("agent_runtime_lock_output") from None
