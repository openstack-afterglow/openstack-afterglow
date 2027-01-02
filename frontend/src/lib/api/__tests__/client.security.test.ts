import { describe, it, expect, vi, beforeEach } from 'vitest';
import { ApiError } from '../client';
import { secondFactorRequest } from '../secondFactor';

// fetch mock
const mockFetch = vi.fn();
vi.stubGlobal('fetch', mockFetch);

// SvelteKit env mock
vi.mock('$env/dynamic/public', () => ({
  env: { PUBLIC_API_BASE: 'http://localhost:8000' },
}));

// window/AbortSignal mock
vi.stubGlobal('window', {
  location: { protocol: 'http:', hostname: 'localhost' },
});

describe('API Client — 보안 테스트', () => {
  beforeEach(() => {
    vi.resetModules();
    mockFetch.mockReset();
  });

  it('ApiError는 status와 message를 포함함', () => {
    const err = new ApiError(403, 'Forbidden');
    expect(err.status).toBe(403);
    expect(err.message).toBe('Forbidden');
    expect(err).toBeInstanceOf(Error);
  });

  it('SSE 응답 비정상 시 onError 콜백 호출됨', async () => {
    mockFetch.mockResolvedValue({
      ok: false,
      status: 500,
      statusText: 'Internal Server Error',
      text: async () => 'Server Error',
    });

    const { api } = await import('../client');
    const onError = vi.fn();

    api.postSse('/api/v1/test', {}, 'token', 'proj', undefined, onError);

    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(onError).toHaveBeenCalledWith(expect.any(Error));
  });

  it('AbortSignal timeout이 30초로 설정됨', async () => {
    const abortSpy = vi.spyOn(AbortSignal, 'timeout');
    mockFetch.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({}),
    });

    const { api } = await import('../client');
    await api.get('/api/v1/test', 'tok', 'proj');

    expect(abortSpy).toHaveBeenCalledWith(30_000);
  });

  it.each([
    [401, { detail: 'demo-first', code: 'second_factor_required', second_factor_ticket: 'demo-first' }, 'secondFactorTicket', 'demo-first'],
    [403, { detail: { code: 'second_factor_invalid', second_factor_ticket: 'demo-next' } }, 'secondFactorTicket', 'demo-next'],
    [403, { detail: 'demo-enrol', code: 'second_factor_enrolment_required', enrolment_ticket: 'demo-enrol' }, 'enrolmentTicket', 'demo-enrol'],
  ] as const)('keeps second-factor tickets out of serialized %s errors', async (status, data, field, ticket) => {
    const { api } = await import('../client');
    mockFetch.mockResolvedValueOnce(new Response(JSON.stringify(data), { status }));
    const cause = await api.post('/api/v1/auth/providers/second-factor', {}, undefined, undefined, secondFactorRequest).catch(error => error);
    expect(cause).toMatchObject({ status, [field]: ticket });
    expect(String(cause)).not.toContain(ticket);
    expect(JSON.stringify(cause)).not.toContain(ticket);
  });
});
