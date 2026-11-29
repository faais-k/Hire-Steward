"""Keep derived indexes off the operator's machine data paths during pytest."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pytest


def pytest_configure(config: pytest.Config) -> None:
    root = TemporaryDirectory(prefix="hire-steward-pytest-", ignore_cleanup_errors=True)
    environment = pytest.MonkeyPatch()
    environment.setenv("VECTOR_STORAGE_ROOT", str(Path(root.name) / "vectors"))
    # Tests opt into live workers only on isolated databases with independent connections.
    environment.setenv("ENABLE_BACKGROUND_SERVICES", "false")

    def close_indexes() -> None:
        for module_name, store_name in (
            ("backend.app.services.job_search", "job_vector_store"),
            ("backend.app.services.vector_store", "vector_store"),
        ):
            module = sys.modules.get(module_name)
            if module is not None:
                getattr(module, store_name).close()

    config.add_cleanup(root.cleanup)
    config.add_cleanup(environment.undo)
    config.add_cleanup(close_indexes)
