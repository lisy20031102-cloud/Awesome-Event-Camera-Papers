"""Shared test helpers for platform-dependent filesystem capabilities."""

from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def make_symlink() -> Callable[[Path, Path, bool], None]:
    """Create a symlink or skip when Windows has not granted the privilege."""

    def create(link: Path, target: Path, target_is_directory: bool = False) -> None:
        try:
            link.symlink_to(target, target_is_directory=target_is_directory)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                pytest.skip("Windows symbolic-link privilege is unavailable")
            raise

    return create
