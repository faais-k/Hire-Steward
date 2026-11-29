import { request, APIRequestContext } from '@playwright/test';
import { LOOPBACK_BASE_URL, LOOPBACK_AUTH_HEADERS } from './auth_headers';

export class E2EApiClient {
  private requestContext: APIRequestContext | null = null;
  private readonly baseURL: string;

  constructor(baseURL: string = LOOPBACK_BASE_URL) {
    this.baseURL = baseURL;
  }

  async getContext(): Promise<APIRequestContext> {
    if (!this.requestContext) {
      this.requestContext = await request.newContext({
        baseURL: this.baseURL,
        extraHTTPHeaders: LOOPBACK_AUTH_HEADERS,
      });
    }
    return this.requestContext;
  }

  async getHealth() {
    const ctx = await this.getContext();
    return ctx.get('/health');
  }

  async getReady() {
    const ctx = await this.getContext();
    return ctx.get('/ready');
  }

  async getSystemStatus() {
    const ctx = await this.getContext();
    return ctx.get('/api/v1/system/status');
  }

  async seedFixtures() {
    const ctx = await this.getContext();
    return ctx.post('/api/v1/jobs/seed-fixtures');
  }

  async getProfile() {
    const ctx = await this.getContext();
    return ctx.get('/api/v1/profile');
  }

  async updateProfile(profile: Record<string, unknown>) {
    const ctx = await this.getContext();
    return ctx.put('/api/v1/profile', { data: profile });
  }

  async getJobs(params?: Record<string, string>) {
    const ctx = await this.getContext();
    return ctx.get('/api/v1/jobs', { params });
  }

  async intakeJob(jobData: Record<string, unknown>) {
    const ctx = await this.getContext();
    return ctx.post('/api/v1/jobs/intake', { data: jobData });
  }

  async getSettings() {
    const ctx = await this.getContext();
    return ctx.get('/api/v1/settings');
  }

  async updateSettings(settings: Record<string, unknown>) {
    const ctx = await this.getContext();
    return ctx.put('/api/v1/settings', { data: settings });
  }

  async getFacts() {
    const ctx = await this.getContext();
    return ctx.get('/api/v1/facts');
  }

  async createFact(factData: Record<string, unknown>) {
    const ctx = await this.getContext();
    return ctx.post('/api/v1/facts', { data: factData });
  }

  async verifyFact(factId: string) {
    const ctx = await this.getContext();
    return ctx.post(`/api/v1/facts/${factId}/verify`);
  }

  async getAnswers() {
    const ctx = await this.getContext();
    return ctx.get('/api/v1/answers');
  }

  async createAnswer(answerData: Record<string, unknown>) {
    const ctx = await this.getContext();
    return ctx.post('/api/v1/answers', { data: answerData });
  }

  async getApplications() {
    const ctx = await this.getContext();
    return ctx.get('/api/v1/applications');
  }

  async dispose() {
    if (this.requestContext) {
      await this.requestContext.dispose();
      this.requestContext = null;
    }
  }
}

export const createApiClient = (baseURL?: string) => new E2EApiClient(baseURL);
