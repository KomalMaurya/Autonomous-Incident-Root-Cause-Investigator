"""Initial smoke test to verify test runner setup."""

import sys


def test_python_version() -> None:
    """Verify Python 3.11+ is active."""
    assert sys.version_info >= (3, 11)
