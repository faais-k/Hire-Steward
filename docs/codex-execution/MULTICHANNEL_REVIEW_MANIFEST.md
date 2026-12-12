# Multi-channel local publication review

**Local review package. Publication requires separate owner approval.** Compare the package against the accepted Stage 0 source `fc60fc2bc0d5a336f4f06569b5f125dca11e9aad`. The frozen runtime is `32d8068c9a87549c3749907ec9fae214121c0522` with tree `4db19354f13bce13496f3fd5be3ae91ec2af7225`. The subsequent closeout is documentation only. Preserve the original WIP branch and every earlier published checkpoint.

Proposed verification branch upon approval: `codex/multichannel-ci-2026-12-12` if unused. Verify clean ancestry, the exact remote destination and workflow head, then inspect all required backend, frontend, browser and Compose jobs. Publication, deployment and live provider effects have separate approvals.

Review checks use explicit allowlisted paths, `git diff --cached --check`, full intended patch inspection and targeted secret/private-path matching of the added index content. The private architecture plan, owner configuration, databases, archives, credentials, browser profiles and temporary runner output are excluded.

## 91 paths relative to accepted Stage 0

- `backend/app/adapters/source_registry.py`
- `backend/app/api/job_schemas.py`
- `backend/app/api/routes/application_tracking.py`
- `backend/app/api/routes/gmail_connection.py`
- `backend/app/api/routes/greenhouse_questions.py`
- `backend/app/api/routes/integration_connections.py`
- `backend/app/api/routes/job_discovery.py`
- `backend/app/api/routes/local_campaign.py`
- `backend/app/api/routes/source_registry.py`
- `backend/app/db/models.py`
- `backend/app/domain/application_tracking.py`
- `backend/app/domain/local_campaign.py`
- `backend/app/domain/provider_capabilities.py`
- `backend/app/main.py`
- `backend/app/services/application_tracking.py`
- `backend/app/services/browser_dispatch.py`
- `backend/app/services/data_backup.py`
- `backend/app/services/gmail_connection.py`
- `backend/app/services/gmail_dispatch.py`
- `backend/app/services/integration_connections.py`
- `backend/app/services/job_discovery.py`
- `backend/app/services/job_identity.py`
- `backend/app/services/lever_dispatch.py`
- `backend/app/services/local_campaign.py`
- `backend/app/services/simulation_service.py`
- `backend/app/services/source_permissions.py`
- `backend/app/services/source_request_budget.py`
- `backend/app/services/submission_orchestrator.py`
- `backend/migrations/versions/0027_source_identity.py`
- `backend/migrations/versions/0028_submission_ledger.py`
- `backend/migrations/versions/0029_integration_connections.py`
- `backend/tests/integration/test_api_operation_contracts.py`
- `backend/tests/integration/test_lever_dispatch_workflow.py`
- `backend/tests/integration/test_postgres_gmail_dispatch.py`
- `backend/tests/integration/test_postgres_job_discovery.py`
- `backend/tests/integration/test_stage1_identity_migration.py`
- `backend/tests/unit/test_gmail_connection.py`
- `backend/tests/unit/test_gmail_dispatch.py`
- `backend/tests/unit/test_lever_compensation_provenance.py`
- `backend/tests/unit/test_settings_and_sources.py`
- `backend/tests/unit/test_source_dns_boundary.py`
- `backend/tests/unit/test_source_registry_workflow.py`
- `backend/tests/unit/test_stage1_job_identity.py`
- `docs/PRODUCT_REQUIREMENTS_MASTER.md`
- `docs/ROUTE_INVENTORY.md`
- `docs/api-spec.md`
- `docs/codex-execution/BLOCKERS.md`
- `docs/codex-execution/EVIDENCE.md`
- `docs/codex-execution/FR-46-PROPOSAL.md`
- `docs/codex-execution/HOSTED_BROWSER_AND_EXTENSION_READINESS.md`
- `docs/codex-execution/MULTICHANNEL_FINAL_ACCEPTANCE.md`
- `docs/codex-execution/MULTICHANNEL_MASTER_EXECUTION.md`
- `docs/codex-execution/MULTICHANNEL_REVIEW_MANIFEST.md`
- `docs/codex-execution/PERFORMANCE_BACKLOG.md`
- `docs/codex-execution/REMAINING_STAGE_MASTER_MATRIX.md`
- `docs/codex-execution/STAGE_0_FINAL_ACCEPTANCE.md`
- `docs/codex-execution/STAGE_0_STABILIZATION.md`
- `docs/codex-execution/STAGE_1_EXECUTION.md`
- `docs/codex-execution/STAGE_1_FINAL_ACCEPTANCE.md`
- `docs/codex-execution/STAGE_2_FINAL_ACCEPTANCE.md`
- `docs/codex-execution/STAGE_3_FINAL_ACCEPTANCE.md`
- `docs/codex-execution/STAGE_7_SOURCE_SCOPE.md`
- `docs/codex-execution/STATUS.md`
- `docs/decisions/ADR-0046-fr-46-windows-release-and-performance.md`
- `docs/decisions/ADR-0047-source-scope-and-identity.md`
- `docs/decisions/ADR-0048-shared-submission-ledger.md`
- `docs/decisions/ADR-0049-scoped-delivery-connections.md`
- `docs/decisions/ADR-0050-campaign-stop-and-delivery-progress.md`
- `docs/memory.md`
- `docs/operations-deployment.md`
- `docs/testing-evaluation.md`
- `frontend/src/__tests__/AutopilotView.test.tsx`
- `frontend/src/__tests__/DeliveryConnections.test.tsx`
- `frontend/src/__tests__/PreparationView.test.tsx`
- `frontend/src/__tests__/SettingsView.test.tsx`
- `frontend/src/__tests__/SourcesView.test.tsx`
- `frontend/src/api/client.ts`
- `frontend/src/components/DeliveryConnections.tsx`
- `frontend/src/components/DeliveryHistory.tsx`
- `frontend/src/components/ManualHandoffModal.tsx`
- `frontend/src/components/PostingChannelDetails.tsx`
- `frontend/src/components/SourceCapabilityList.tsx`
- `frontend/src/types/index.ts`
- `frontend/src/views/AutopilotView.tsx`
- `frontend/src/views/PipelineView.tsx`
- `frontend/src/views/PreparationView.tsx`
- `frontend/src/views/SettingsView.tsx`
- `frontend/src/views/SourcesView.tsx`
- `frontend/tests/e2e/tier1_features/07_application_prep_and_tracking.spec.ts`
- `frontend/tests/e2e/tier1_features/08_screens_and_verification.spec.ts`
- `frontend/tests/e2e/tier2_boundaries/19_source_registry_bounds.spec.ts`

## Stage 6 runtime delta relative to Stage 3 closeout

- `backend/app/api/routes/local_campaign.py`
- `backend/app/domain/local_campaign.py`
- `backend/app/services/local_campaign.py`
- `backend/app/services/simulation_service.py`
- `backend/tests/integration/test_lever_dispatch_workflow.py`
- `frontend/src/__tests__/AutopilotView.test.tsx`
- `frontend/src/types/index.ts`
- `frontend/src/views/AutopilotView.tsx`
- `docs/codex-execution/MULTICHANNEL_MASTER_EXECUTION.md`
- `docs/memory.md`
- `docs/decisions/ADR-0050-campaign-stop-and-delivery-progress.md`
- `docs/codex-execution/STAGE_7_SOURCE_SCOPE.md`
