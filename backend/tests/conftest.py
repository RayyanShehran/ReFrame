import importlib.util
import os

import pytest


def pytest_configure(config):
    """Tests that need the visual extra skip without it; in CI (GitHub sets CI) that is an error."""
    missing = [name for name in ("numpy", "PIL") if not importlib.util.find_spec(name)]
    if os.environ.get("CI") and missing:
        raise pytest.UsageError(
            f"CI must run the visual tests, but {', '.join(missing)} is not installed. "
            "Run: uv sync --locked --extra visual"
        )
