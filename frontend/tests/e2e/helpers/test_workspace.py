"""Unit tests for the E2E runner's pre-socket and schema guards."""

import os
import unittest
from unittest.mock import MagicMock, Mock, patch

import workspace


class WorkspaceSafetyTests(unittest.TestCase):
    def test_invalid_target_stops_before_engine_creation(self):
        invalid_urls = (
            "",
            "postgresql+psycopg://fixture@127.0.0.1:5432/jobpilot_workspace",
            "postgresql+psycopg://fixture@127.0.0.1:5432/jobpilot_test",
            "postgresql+psycopg://fixture@db.invalid:5432/jobpilot_e2e",
            "postgresql+psycopg://fixture@127.0.0.1:5432/jobpilot_e2e?host=db.invalid",
            "postgresql+psycopg://fixture@127.0.0.1/jobpilot_e2e",
        )
        for url in invalid_urls:
            with self.subTest(url=url), patch.dict(os.environ, {"JOBPILOT_E2E_DATABASE_URL": url}):
                with patch.object(workspace, "create_engine") as create_engine:
                    with self.assertRaisesRegex(ValueError, "JOBPILOT_E2E_DATABASE_URL"):
                        workspace.run("serve")
                    create_engine.assert_not_called()

    def test_actual_database_and_schema_both_have_to_match(self):
        connection = Mock()
        schema = "hire_steward_e2e_0123456789abcdef0123456789abcdef"
        for identity in [("jobpilot_test", schema), ("jobpilot_e2e", "public")]:
            with self.subTest(identity=identity):
                connection.execute.return_value.one.return_value = identity
                with self.assertRaisesRegex(RuntimeError, "Unexpected E2E database or schema"):
                    workspace._verify(connection, schema)
        connection.execute.return_value.one.return_value = ("jobpilot_e2e", schema)
        workspace._verify(connection, schema)

    def test_cleanup_needs_a_run_owner_marker(self):
        url = workspace._database_url("postgresql+psycopg://fixture@127.0.0.1:5432/jobpilot_e2e")
        root = MagicMock()
        root.is_symlink.return_value = False
        root.__truediv__.return_value.is_file.return_value = False
        with patch.object(workspace, "create_engine") as create_engine, patch.object(workspace.shutil, "rmtree") as rmtree:
            workspace._cleanup(root, url, "hire_steward_e2e_0123456789abcdef0123456789abcdef")
            create_engine.assert_not_called()
            rmtree.assert_not_called()
