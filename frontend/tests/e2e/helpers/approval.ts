import { expect, type APIRequestContext } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from './auth_headers';
import { runPython } from './db';

export function seedTrustedPostingCompensation(postingId: string, amount: number): void {
  if (!/^[0-9a-f-]{36}$/i.test(postingId) || !Number.isSafeInteger(amount) || amount <= 0) {
    throw new Error('Invalid posting ID or compensation for the browser fixture.');
  }
  runPython(`
import os
from backend.app.db.session import make_session_factory
from backend.tests.trusted_compensation_fixtures import seed_trusted_compensation

factory = make_session_factory(os.environ["DATABASE_URL"])
with factory.begin() as session:
    seed_trusted_compensation(session, ${JSON.stringify(postingId)}, amount=${amount})
`);
}

export async function reviewFrozenPlan(request: APIRequestContext, planId: string, hash: string): Promise<void> {
  const response = await request.post(`/api/v1/preparation/plan/${planId}/review`, {
    headers: LOOPBACK_AUTH_HEADERS,
    data: { packet_sha256: hash },
  });
  await expect(response).toBeOK();
  const reviewed = await response.json();
  expect(reviewed).toMatchObject({
    plan_id: planId, review_state: 'USER_REVIEWED', approval_state: 'REVIEW_REQUIRED',
  });
  expect(reviewed.packet_hash).toMatch(/^[0-9a-f]{64}$/);
  expect(reviewed.packet_hash).not.toBe(hash);
}
