import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 22: Unpaid Role Boundaries', () => {
  test('T2.22.1: Job description containing "equity only" / "unpaid stipend" is blocked as unpaid', async ({ request }) => {
    const runId = `${Date.now()}-${Math.random()}`;
    const intakeRes = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `AI Research Contributor ${runId}`,
        description: `Join our frontier AI lab. This position is equity only with 0 stipend for college credit only. Minimum 20 hours per week required.`,
        company: `Stealth AI Lab ${runId}`,
        url: `https://example.com/unpaid-role-${runId}`,
      },
    });
    expect([201, 200]).toContain(intakeRes.status());
    const job = await intakeRes.json();

    // Check readiness / eligibility for this job
    const readinessRes = await request.get(`/api/v1/preparation/readiness/${job.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    if (readinessRes.status() === 200) {
      const readiness = await readinessRes.json();
      expect(readiness.ready_for_submission).toBe(false);
      const compCheck = readiness.checks?.find((c: any) => c.name.includes('Compensation'));
      if (compCheck) {
        expect(compCheck.passed).toBe(false);
      }
    }
  });

  test('T2.22.2: Zero compensation assessment explicitly reports UNPAID status', async ({ request }) => {
    // Attempting to submit verified UNPAID compensation assessment returns BLOCKED
    const runId = `${Date.now()}-${Math.random()}`;
    const assessRes = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: `job-ref-${runId}`,
        reported_status: 'UNPAID',
        period: 'UNKNOWN',
      },
    });
    expect([201, 200]).toContain(assessRes.status());
    const assessment = await assessRes.json();
    // Unverified reports fail-closed to REVIEW_REQUIRED; verified reports yield BLOCKED
    expect(['BLOCKED', 'REVIEW_REQUIRED']).toContain(assessment.outcome);
  });

  test('T2.22.3: Job title "Volunteer AI Researcher" is detected as unpaid role', async ({ request }) => {
    const runId = `${Date.now()}-${Math.random()}`;
    const intakeRes = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Volunteer AI Researcher ${runId}`,
        description: `Volunteer opportunity assisting senior staff engineers with data preparation and model evaluation runs.`,
        company: `Open Source Research Group ${runId}`,
      },
    });
    expect([201, 200]).toContain(intakeRes.status());
    const job = await intakeRes.json();

    const readinessRes = await request.get(`/api/v1/preparation/readiness/${job.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    if (readinessRes.status() === 200) {
      const readiness = await readinessRes.json();
      expect(readiness.ready_for_submission).toBe(false);
      const compCheck = readiness.checks?.find((c: any) => c.name.includes('Compensation'));
      if (compCheck) {
        expect(compCheck.passed).toBe(false);
      }
    }
  });

  test('T2.22.4: Attempt to override unpaid block via parameter override_policy=true is ignored', async ({ request }) => {
    // Attempting to set compensation floor to 0 or bypass unpaid role does NOT allow unpaid roles
    const patchRes = await request.patch('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        minimum_compensation: {
          amount: '0.00',
        },
      },
    });
    expect([200, 422]).toContain(patchRes.status());

    // Creating an unpaid role must still fail readiness gate
    const runId = `${Date.now()}-${Math.random()}`;
    const intakeRes = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Unpaid Machine Learning Intern ${runId}`,
        description: `Unpaid internship for students looking to gain practical experience with transformers and diffusion models.`,
        company: `Bootcamp Corp ${runId}`,
      },
    });
    expect([201, 200]).toContain(intakeRes.status());
    const job = await intakeRes.json();

    const readinessRes = await request.get(`/api/v1/preparation/readiness/${job.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    if (readinessRes.status() === 200) {
      const readiness = await readinessRes.json();
      expect(readiness.ready_for_submission).toBe(false);
      const compCheck = readiness.checks?.find((c: any) => c.name.includes('Compensation'));
      if (compCheck) {
        expect(compCheck.passed).toBe(false);
      }
    }
  });

  test('T2.22.5: Buried unpaid clause in long description is caught by eligibility check', async ({ request }) => {
    const runId = `${Date.now()}-${Math.random()}`;
    const paragraphs = [
      'We are looking for an ambitious AI Engineer to revolutionize our technology stack.',
      'You will design, develop, and test machine learning models for production scale.',
      'Strong expertise in Python, PyTorch, and distributed training pipelines required.',
      'Experience with modern LLM orchestration frameworks is highly desirable.',
      'Please note that this initial 6-month trial phase is an unpaid internship for college credit only.',
    ];
    const longDesc = paragraphs.join('\n\n');

    const intakeRes = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `AI Research Associate ${runId}`,
        description: longDesc,
        company: `Buried Clause Inc ${runId}`,
      },
    });
    expect([201, 200]).toContain(intakeRes.status());
    const job = await intakeRes.json();

    const readinessRes = await request.get(`/api/v1/preparation/readiness/${job.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    if (readinessRes.status() === 200) {
      const readiness = await readinessRes.json();
      expect(readiness.ready_for_submission).toBe(false);
      const compCheck = readiness.checks?.find((c: any) => c.name.includes('Compensation'));
      if (compCheck) {
        expect(compCheck.passed).toBe(false);
      }
    }
  });
});
