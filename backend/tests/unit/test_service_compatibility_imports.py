"""Keep documented legacy import paths bound to the canonical implementation."""

from importlib import import_module

import pytest


@pytest.mark.parametrize(("alias", "implementation"), [
    ("rag_service", "rag_retrieval"),
    ("vector_sync_service", "vector_store"),
])
def test_legacy_singletons_do_not_create_a_second_service(alias, implementation):
    legacy = import_module(f"backend.app.services.{alias}")
    canonical = import_module(f"backend.app.services.{implementation}")
    assert legacy.__all__
    for name in legacy.__all__:
        assert getattr(legacy, name) is getattr(canonical, name)
