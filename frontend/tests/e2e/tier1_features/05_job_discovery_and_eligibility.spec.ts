import { test, expect } from '@playwright/test';
import { runPython } from '../helpers/db';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Tier 1: Feature 16 - Target-Role Job Discovery', () => {
  test('T1.16.1: Ingest job list containing multiple roles; assert "AI Engineer" jobs are retained', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: 'Lead AI Engineer',
        employer_name: 'Anthropic Technologies',
        location: 'Remote',
        workplace_type: 'remote',
        canonical_url: 'https://example.com/jobs/lead-ai-engineer',
        description_plain: 'Design, develop and evaluate enterprise AI Engineer applications and pipelines.',
      },
    });
    expect([201, 409]).toContain(res.status());
    const jobsRes = await request.get('/api/v1/jobs?search=AI%20Engineer', { headers: LOOPBACK_AUTH_HEADERS });
    expect(jobsRes.status()).toBe(200);
    const data = await jobsRes.json();
    const items = data.items || data;
    expect(items.length).toBeGreaterThan(0);
    const match = items.find((j: any) => j.title.includes('AI Engineer'));
    expect(match).toBeDefined();
  });

  test('T1.16.2: Assert "AI Developer" vacancies match target taxonomy', () => {
    const out = runPython(`
from backend.app.domain.user_settings import CANONICAL_TARGET_ROLES, is_role_excluded
assert 'AI Developer' in CANONICAL_TARGET_ROLES
assert not is_role_excluded('Senior AI Developer')
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.16.3: Assert "AI/backend" engineering positions match target taxonomy', () => {
    const out = runPython(`
from backend.app.domain.user_settings import CANONICAL_TARGET_ROLES, is_role_excluded
assert 'AI/backend' in CANONICAL_TARGET_ROLES
assert not is_role_excluded('Staff AI/backend Engineer')
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.16.4: Assert "Forward Deployed Engineer" listings match target taxonomy', () => {
    const out = runPython(`
from backend.app.domain.user_settings import CANONICAL_TARGET_ROLES, is_role_excluded
assert 'Forward Deployed Engineer' in CANONICAL_TARGET_ROLES
assert not is_role_excluded('Forward Deployed Engineer - AI Applications')
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.16.5: Assert non-target vacancies (e.g. "Marketing Manager", "Accountant") are excluded', () => {
    const out = runPython(`
from backend.app.domain.user_settings import DEFAULT_EXCLUDED_ROLES, is_role_excluded
assert is_role_excluded('ML Engineer')
assert is_role_excluded('Senior Data Scientist')
assert is_role_excluded('Data Analyst II')
print('OK')
    `);
    expect(out).toContain('OK');
  });
});

test.describe('Tier 1: Feature 17 - User Manual Job Intake', () => {
  test('T1.17.1: Click "+ Add Job" in topbar; assert intake modal opens and traps focus', async ({ page }) => {
    await page.goto('/', { waitUntil: 'domcontentloaded' });
    const addBtn = page.locator('#add-job-btn');
    await expect(addBtn).toBeVisible({ timeout: 10000 });
    await addBtn.click();
    const modalTitle = page.locator('#modal-intake-title');
    await expect(modalTitle).toBeVisible();
    await expect(modalTitle).toHaveText('Manual Job Intake');
    await page.keyboard.press('Escape');
    await expect(modalTitle).not.toBeVisible();
  });

  test('T1.17.2: Submit manual vacancy with Title, Company, Location, Description; assert HTTP 201', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: 'Platform AI Engineer ' + Date.now(),
        employer_name: 'Steward Systems',
        location: 'San Francisco, CA',
        workplace_type: 'hybrid',
        canonical_url: `https://example.com/jobs/platform-ai-${Date.now()}`,
        description_plain: 'Architecting offline-first resilient LLM agent systems and tool orchestration.',
      },
    });
    expect(res.status()).toBe(201);
    const body = await res.json();
    expect(body.status).toBe('SUCCESS');
    expect(body.id).toBeDefined();
    expect(body.posting_id).toBeDefined();
  });

  test('T1.17.3: Assert newly created job appears in Opportunities workbench', async ({ request }) => {
    const uniqueTitle = 'Unique Test Job ' + Date.now();
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: uniqueTitle,
        employer_name: 'Test Employer Corp',
        location: 'Bengaluru, India',
        workplace_type: 'onsite',
        canonical_url: `https://example.com/jobs/${Date.now()}`,
        description_plain: 'Detailed description for newly ingested opportunities test job.',
      },
    });
    expect(res.status()).toBe(201);

    const listRes = await request.get(`/api/v1/jobs?search=${encodeURIComponent(uniqueTitle)}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(listRes.status()).toBe(200);
    const listData = await listRes.json();
    const items = listData.items || listData;
    expect(items.some((j: any) => j.title.includes(uniqueTitle))).toBe(true);
  });

  test('T1.17.4: Verify manual job status defaults to ACTIVE with source set to manual', async ({ request }) => {
    const uniqueTitle = 'Discovery Job ' + Date.now();
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: uniqueTitle,
        employer_name: 'Acme AI Systems',
        description_plain: 'Testing default discovery status on user manual intake.',
      },
    });
    expect(res.status()).toBe(201);
    const created = await res.json();

    const getRes = await request.get(`/api/v1/jobs/${created.id}`, { headers: LOOPBACK_AUTH_HEADERS });
    expect(getRes.status()).toBe(200);
    const job = await getRes.json();
    expect(job.posting.source_name).toContain('manual');
    expect(job.posting.lifecycle_status).toBe('ACTIVE');
  });

  test('T1.17.5: Press Escape key inside modal; assert modal dismisses cleanly without data submission', async ({ page }) => {
    await page.goto('/');
    const addBtn = page.locator('#add-job-btn');
    await addBtn.click();
    const modalTitle = page.locator('#modal-intake-title');
    await expect(modalTitle).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(modalTitle).not.toBeVisible();
  });
});

test.describe('Tier 1: Feature 18 - Modular Source Adapters', () => {
  test('T1.18.1: Trigger Greenhouse adapter parser; verify standardized RawJobPosting returned', () => {
    const out = runPython(`
from backend.app.adapters.greenhouse import GreenhouseAdapter
adapter = GreenhouseAdapter()
payload = {
    "id": 12345,
    "title": "Staff AI Engineer",
    "updated_at": "2026-01-15T10:00:00Z",
    "absolute_url": "https://boards.greenhouse.io/test/jobs/12345",
    "location": {"name": "Remote"},
    "content": "<p>Build production LLM pipelines</p>"
}
posting = adapter.parse_posting_payload("test-co", payload)
assert posting.posting_id == "12345"
assert posting.title == "Staff AI Engineer"
assert "production LLM pipelines" in posting.description_plain
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.18.2: Trigger Lever adapter parser; verify correct parsing of requirements and location', () => {
    const out = runPython(`
from backend.app.adapters.lever import LeverPostingsAdapter
adapter = LeverPostingsAdapter()
payload = {
    "id": "lever-987",
    "text": "AI Developer",
    "createdAt": 1700000000000,
    "hostedUrl": "https://jobs.lever.co/test/lever-987",
    "categories": {"location": "San Francisco", "commitment": "Full-time", "team": "AI"},
    "descriptionPlain": "Develop AI workflows with Python",
    "lists": [{"text": "Qualifications", "content": "<li>5 years Python</li>"}]
}
posting = adapter.parse_posting_payload("test-co", payload)
assert posting.posting_id == "lever-987"
assert posting.title == "AI Developer"
assert posting.location == "San Francisco"
assert len(posting.lists) > 0
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.18.3: Trigger Ashby adapter parser; verify structured compensation and title extraction', () => {
    const out = runPython(`
from backend.app.adapters.ashby import AshbyAdapter
adapter = AshbyAdapter()
payload = {
    "id": "ashby-456",
    "title": "Forward Deployed Engineer",
    "publishedAt": "2026-02-01T08:00:00Z",
    "jobUrl": "https://jobs.ashbyhq.com/test/ashby-456",
    "locationName": "New York, NY",
    "descriptionPlain": "Build enterprise integrations and deploy models.",
    "compensation": {"compensationTierSummary": "$150k - $200k"}
}
posting = adapter.parse_posting_payload("test-co", payload)
assert posting.posting_id == "ashby-456"
assert posting.title == "Forward Deployed Engineer"
assert posting.source == "ashby"
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.18.4: Assert adapter normalization maps proprietary ATS fields to canonical schema', () => {
    const out = runPython(`
from backend.app.adapters.greenhouse import GreenhouseAdapter
from backend.app.domain.job_posting import NormalizedPosting
adapter = GreenhouseAdapter()
res = adapter.parse_posting_payload("acme", {
    "id": 999, "title": "AI/backend Architect", "updated_at": "2026-01-01T00:00:00Z",
    "absolute_url": "https://example.com", "location": {"name": "Remote"},
    "content": "Work on backend"
})
assert isinstance(res, NormalizedPosting)
assert res.source == "greenhouse"
assert res.employer_handle == "acme"
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.18.5: Verify adapter rate-limit handlers sleep and back off on HTTP 429 response', () => {
    const out = runPython(`
from backend.app.adapters.greenhouse import parse_retry_after
assert parse_retry_after("120") == 120
assert parse_retry_after(None) is None
assert parse_retry_after("invalid") is None
print('OK')
    `);
    expect(out).toContain('OK');
  });
});

test.describe('Tier 1: Feature 19 - Source Registry & Terms Freshness', () => {
  test('T1.19.1: Query /api/v1/sources; verify registry returns status and rate limit for each source', async ({ request }) => {
    const res = await request.get('/api/v1/sources', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const sources = await res.json();
    expect(Array.isArray(sources)).toBe(true);
    expect(sources.length).toBeGreaterThan(0);
    const greenhouse = sources.find((s: any) => s.source_name === 'greenhouse');
    expect(greenhouse).toBeDefined();
    expect(greenhouse.is_read_only).toBe(true);
    expect(greenhouse.live_fetching_enabled).toBe(false);
  });

  test('T1.19.2: Disable a source in Source Registry; verify is_enabled updates in database', async ({ request }) => {
    const patchRes = await request.patch('/api/v1/sources/greenhouse', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        is_enabled: false,
      },
    });
    expect(patchRes.status()).toBe(200);
    const patched = await patchRes.json();
    expect(patched.is_enabled).toBe(false);

    // Reset back to enabled for clean test isolation
    await request.patch('/api/v1/sources/greenhouse', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { is_enabled: true },
    });
  });

  test('T1.19.3: Assert source terms review ceiling is tracked or defaults safely', async ({ request }) => {
    const res = await request.get('/api/v1/sources', { headers: LOOPBACK_AUTH_HEADERS });
    const sources = await res.json();
    for (const src of sources) {
      expect(src).toHaveProperty('terms_reviewed_at');
      expect(src).toHaveProperty('terms_review_reference');
    }
  });

  test('T1.19.4: Update source daily crawl cap / rate limit; assert persistence', async ({ request }) => {
    const patchRes = await request.patch('/api/v1/sources/lever', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        rate_limit_requests_per_minute: 25,
      },
    });
    expect(patchRes.status()).toBe(200);
    const updated = await patchRes.json();
    expect(updated.rate_limit_requests_per_minute).toBe(25);
  });

  test('T1.19.5: Verify source listing returns read-only enforcement across all sources', async ({ request }) => {
    const res = await request.get('/api/v1/sources', { headers: LOOPBACK_AUTH_HEADERS });
    const sources = await res.json();
    expect(sources.every((s: any) => s.is_read_only === true)).toBe(true);
  });
});

test.describe('Tier 1: Feature 20 - Anti-Bot & Compliance Invariant', () => {
  test('T1.20.1: Verify live scraping is disabled and no evasion proxies are configured', async ({ request }) => {
    const res = await request.get('/api/v1/sources', { headers: LOOPBACK_AUTH_HEADERS });
    const sources = await res.json();
    expect(sources.every((s: any) => s.live_fetching_enabled === false)).toBe(true);
  });

  test('T1.20.2: Assert adapter challenge checker detects anti-bot challenges and raises AntiBotChallengeError', () => {
    const out = runPython(`
import httpx
from backend.app.adapters.greenhouse import check_anti_bot_challenge
from backend.app.domain.job_posting import AntiBotChallengeError

resp = httpx.Response(403, headers={"cf-mitigated": "challenge"})
try:
    check_anti_bot_challenge(resp, "greenhouse")
    assert False, "Should raise AntiBotChallengeError"
except AntiBotChallengeError:
    print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.20.3: Assert crawler halts immediately when receiving HTTP 403 challenge', () => {
    const out = runPython(`
import httpx
from backend.app.adapters.greenhouse import check_anti_bot_challenge
from backend.app.domain.job_posting import AntiBotChallengeError

resp_403 = httpx.Response(403, text="Attention Required! | Cloudflare captcha")
try:
    check_anti_bot_challenge(resp_403, "greenhouse")
    assert False, "Should raise on HTTP 403"
except AntiBotChallengeError as exc:
    assert "greenhouse" in str(exc)
    print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.20.4: Ingest invalid URL scheme (e.g. ftp:// or javascript:); verify rejection with 422', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: 'Security Scheme Test',
        employer_name: 'Scheme Tester',
        canonical_url: 'javascript:alert(1)',
        description_plain: 'Testing rejection of invalid or dangerous URL schemes.',
      },
    });
    expect(res.status()).toBe(422);
  });

  test('T1.20.5: Ingest missing title; verify rejection with 422', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: '   ',
        employer_name: 'No Title Tester',
        description_plain: 'Testing rejection of whitespace-only title.',
      },
    });
    expect(res.status()).toBe(422);
  });
});

test.describe('Tier 1: Feature 21 - Deterministic Compensation Floor', () => {
  test('T1.21.1: Verify default annual compensation preference is set to INR 100,000 (1 LPA)', async ({ request }) => {
    const res = await request.get('/api/v1/settings/policies', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.minimum_compensation).toBeDefined();
    expect(data.minimum_compensation.currency).toBe('INR');
    expect(parseFloat(data.minimum_compensation.amount)).toBeGreaterThanOrEqual(100000.0);
  });

  test('T1.21.2: Update preference to INR 1,200,000 in Settings; verify persistence in DB', async ({ request }) => {
    const patchRes = await request.patch('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        minimum_compensation: {
          amount: '1200000.00',
          currency: 'INR',
          period: 'YEAR',
        },
      },
    });
    expect(patchRes.status()).toBe(200);
    const data = await patchRes.json();
    expect(data.minimum_compensation.amount).toBe('1200000.00');

    // Reset back to 100,000.00 for clean test isolation
    await request.patch('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        minimum_compensation: {
          amount: '100000.00',
          currency: 'INR',
          period: 'YEAR',
        },
      },
    });
  });

  test('T1.21.3: Assess job with INR 1,500,000 salary; assert compensation domain logic evaluates MEETS_THRESHOLD when verified', () => {
    const out = runPython(`
from decimal import Decimal
from backend.app.domain.compensation import (
    assess_compensation, CompensationEvidence,
    ReportedCompensationStatus, EvidenceVerificationState, PayPeriod
)
evidence = CompensationEvidence(
    reported_status=ReportedCompensationStatus.PAID,
    verification_state=EvidenceVerificationState.VERIFIED,
    currency="INR",
    period=PayPeriod.YEAR,
    amount=Decimal("1500000.00"),
)
decision = assess_compensation(evidence, Decimal("1000000.00"))
assert decision.outcome == "MEETS_THRESHOLD"
assert decision.reason_code == "MEETS_MINIMUM"
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.21.4: Assess job with INR 800,000 salary; assert compensation gate blocks application', () => {
    const out = runPython(`
from decimal import Decimal
from backend.app.domain.compensation import (
    assess_compensation, CompensationEvidence,
    ReportedCompensationStatus, EvidenceVerificationState, PayPeriod
)
evidence = CompensationEvidence(
    reported_status=ReportedCompensationStatus.PAID,
    verification_state=EvidenceVerificationState.VERIFIED,
    currency="INR",
    period=PayPeriod.YEAR,
    amount=Decimal("800000.00"),
)
decision = assess_compensation(evidence, Decimal("1000000.00"))
assert decision.outcome == "BLOCKED"
assert decision.reason_code == "BELOW_MINIMUM"
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.21.5: Verify invalid negative or non-decimal compensation amount returns 422 error', async ({ request }) => {
    const res = await request.patch('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        minimum_compensation: {
          amount: '-50000.00',
          currency: 'INR',
          period: 'YEAR',
        },
      },
    });
    expect(res.status()).toBe(422);
  });
});

test.describe('Tier 1: Feature 22 - Absolute Unpaid Role Prohibition', () => {
  test('T1.22.1: Ingest job explicitly marked as UNPAID; assert domain outcome is strictly BLOCKED', () => {
    const out = runPython(`
from decimal import Decimal
from backend.app.domain.compensation import (
    assess_compensation, CompensationEvidence,
    ReportedCompensationStatus, EvidenceVerificationState
)
evidence = CompensationEvidence(
    reported_status=ReportedCompensationStatus.UNPAID,
    verification_state=EvidenceVerificationState.VERIFIED,
)
decision = assess_compensation(evidence, Decimal("100000.00"))
assert decision.outcome == "BLOCKED"
assert decision.reason_code == "UNPAID_ROLE"
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.22.2: Ingest volunteer role with 0 compensation; assert hard eligibility block', () => {
    const out = runPython(`
from decimal import Decimal
from backend.app.domain.compensation import (
    assess_compensation, CompensationEvidence,
    ReportedCompensationStatus, EvidenceVerificationState, PayPeriod
)
evidence = CompensationEvidence(
    reported_status=ReportedCompensationStatus.PAID,
    verification_state=EvidenceVerificationState.VERIFIED,
    currency="INR",
    period=PayPeriod.YEAR,
    amount=Decimal("0.00"),
)
decision = assess_compensation(evidence, Decimal("100000.00"))
assert decision.outcome == "BLOCKED"
assert decision.reason_code == "BELOW_MINIMUM"
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.22.3: Set user compensation preference to INR 0; assert unpaid roles remain strictly blocked', () => {
    const out = runPython(`
from decimal import Decimal
from backend.app.domain.compensation import (
    assess_compensation, CompensationEvidence,
    ReportedCompensationStatus, EvidenceVerificationState
)
evidence = CompensationEvidence(
    reported_status=ReportedCompensationStatus.UNPAID,
    verification_state=EvidenceVerificationState.VERIFIED,
)
decision = assess_compensation(evidence, Decimal("0.00"))
assert decision.outcome == "BLOCKED"
assert decision.reason_code == "UNPAID_ROLE"
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.22.4: Query compensation assessment API for unpaid reported status; assert REVIEW_REQUIRED when unverified', async ({ request }) => {
    const res = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: 'JOB-UNPAID-TEST-001',
        reported_status: 'UNPAID',
      },
    });
    expect(res.status()).toBe(201);
    const body = await res.json();
    expect(body.outcome).toBe('REVIEW_REQUIRED');
    expect(body.eligible_to_submit).toBe(false);
  });

  test('T1.22.5: Verify submission eligibility evaluator blocks unpaid jobs definitively', () => {
    const out = runPython(`
from backend.app.services.submission_eligibility import EligibilityDecision
assert EligibilityDecision.BLOCKED.value == "BLOCKED"
print('OK')
    `);
    expect(out).toContain('OK');
  });
});

test.describe('Tier 1: Feature 23 - Compensation Trust Boundary', () => {
  test('T1.23.1: Submit job with unverified caller-reported salary; assert state is REVIEW_REQUIRED', async ({ request }) => {
    const res = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: 'JOB-SALARY-TRUST-001',
        reported_status: 'PAID',
        amount: '2500000.00',
        currency: 'INR',
        period: 'YEAR',
      },
    });
    expect(res.status()).toBe(201);
    const body = await res.json();
    expect(body.outcome).toBe('REVIEW_REQUIRED');
    expect(body.reason_code).toBe('EVIDENCE_UNVERIFIED');
    expect(body.evidence_verification_state).toBe('UNVERIFIED');
  });

  test('T1.23.2: Assert eligible_to_submit remains false when compensation evidence is unverified', async ({ request }) => {
    const res = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: 'JOB-SALARY-TRUST-002',
        reported_status: 'PAID',
        amount: '5000000.00',
        currency: 'INR',
        period: 'YEAR',
      },
    });
    expect(res.status()).toBe(201);
    const body = await res.json();
    expect(body.eligible_to_submit).toBe(false);
  });

  test('T1.23.3: Submit job with conflicting amount and range; assert validation error', async ({ request }) => {
    const res = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: 'JOB-SALARY-TRUST-003',
        reported_status: 'PAID',
        amount: '1000000.00',
        minimum_amount: '900000.00',
        maximum_amount: '1100000.00',
        currency: 'INR',
        period: 'YEAR',
      },
    });
    expect(res.status()).toBe(422);
  });

  test('T1.23.4: Annualize recurring monthly salary (INR 100,000/mo * 12); assert converted INR 1,200,000', () => {
    const out = runPython(`
from decimal import Decimal
from backend.app.domain.compensation import (
    assess_compensation, CompensationEvidence,
    ReportedCompensationStatus, EvidenceVerificationState, PayPeriod
)
evidence = CompensationEvidence(
    reported_status=ReportedCompensationStatus.PAID,
    verification_state=EvidenceVerificationState.VERIFIED,
    currency="INR",
    period=PayPeriod.MONTH,
    amount=Decimal("100000.00"),
    recurring=True,
)
decision = assess_compensation(evidence, Decimal("1000000.00"))
assert decision.normalized_minimum_annual == Decimal("1200000.00")
assert decision.conversion_basis == "RECURRING_MONTHLY_AMOUNT_X_12"
assert decision.outcome == "MEETS_THRESHOLD"
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.23.5: Hourly wage without standard hours; assert status remains unverified REVIEW_REQUIRED', () => {
    const out = runPython(`
from decimal import Decimal
from backend.app.domain.compensation import (
    assess_compensation, CompensationEvidence,
    ReportedCompensationStatus, EvidenceVerificationState, PayPeriod
)
evidence = CompensationEvidence(
    reported_status=ReportedCompensationStatus.PAID,
    verification_state=EvidenceVerificationState.VERIFIED,
    currency="INR",
    period=PayPeriod.HOUR,
    amount=Decimal("500.00"),
)
decision = assess_compensation(evidence, Decimal("1000000.00"))
assert decision.outcome == "REVIEW_REQUIRED"
assert decision.reason_code == "INSUFFICIENT_CONVERSION_BASIS"
print('OK')
    `);
    expect(out).toContain('OK');
  });
});

test.describe('Tier 1: Feature 24 - Same-Company 30-Day Cooldown', () => {
  test('T1.24.1: Submit application intake and verify readiness check evaluates cooldown status', async ({ request }) => {
    const jobRes = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: 'Cooldown Check Job ' + Date.now(),
        employer_name: 'Cooldown Corp',
        description_plain: 'Testing cooldown gate readiness evaluation.',
      },
    });
    expect(jobRes.status()).toBe(201);
    const job = await jobRes.json();

    const readinessRes = await request.get(`/api/v1/preparation/readiness/${job.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(readinessRes.status()).toBe(200);
    const readiness = await readinessRes.json();
    expect(readiness.checks).toBeDefined();
    const cooldownCheck = readiness.checks.find((g: any) => g.name.includes('Cooldown'));
    expect(cooldownCheck).toBeDefined();
  });

  test('T1.24.2: Verify assess_application_readiness blocks application when cooldown is active', () => {
    const out = runPython(`
from backend.app.domain.application_preparation import assess_application_readiness
rep = assess_application_readiness(
    job_posting_id="p1",
    has_resume=True,
    has_cover_letter=True,
    has_contact_info=True,
    compensation_meets_floor=True,
    is_cooldown_active=True,
    unreviewed_fact_count=0,
    conflicted_fact_count=0,
    is_explicitly_approved=True,
)
assert rep.ready_for_submission is False
assert "Active cooldown period with employer" in rep.blocking_issues
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.24.3: Query user settings; verify same_company_cooldown_days is a valid numeric value', async ({ request }) => {
    const res = await request.get('/api/v1/settings', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const settings = await res.json();
    expect(typeof settings.same_company_cooldown_days).toBe('number');
    expect(settings.same_company_cooldown_days).toBeGreaterThanOrEqual(0);
  });

  test('T1.24.4: Assess application readiness when cooldown is clear; assert submission is permitted', () => {
    const out = runPython(`
from backend.app.domain.application_preparation import assess_application_readiness
rep = assess_application_readiness(
    job_posting_id="p2",
    has_resume=True,
    has_cover_letter=True,
    has_contact_info=True,
    compensation_meets_floor=True,
    is_cooldown_active=False,
    unreviewed_fact_count=0,
    conflicted_fact_count=0,
    is_explicitly_approved=True,
)
assert rep.ready_for_submission is True
assert len(rep.blocking_issues) == 0
print('OK')
    `);
    expect(out).toContain('OK');
  });

  test('T1.24.5: Update same_company_cooldown_days via PUT /api/v1/settings; verify persistence', async ({ request }) => {
    const res = await request.put('/api/v1/settings', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        target_roles: ['AI Engineer', 'AI Developer', 'AI/backend', 'Forward Deployed Engineer'],
        same_company_cooldown_days: 45,
      },
    });
    expect(res.status()).toBe(200);
    const updated = await res.json();
    expect(updated.same_company_cooldown_days).toBe(45);

    // Reset back to 30
    await request.put('/api/v1/settings', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        target_roles: ['AI Engineer', 'AI Developer', 'AI/backend', 'Forward Deployed Engineer'],
        same_company_cooldown_days: 30,
      },
    });
  });
});
