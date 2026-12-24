import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { tick } from 'svelte';
import { writable } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/account';
import { t as ta } from '$lib/i18n/ns/domain-auth';
import { auth, projectSwitching } from '$lib/stores/auth';
import PasswordSection from '../PasswordSection.svelte';
import ProfileSection from '../ProfileSection.svelte';

const { api, goto, clearAuth } = vi.hoisted(() => ({
  api: { get: vi.fn(), post: vi.fn() }, goto: vi.fn(), clearAuth: vi.fn(),
}));
vi.mock('$lib/api/client', async () => ({ api, ApiError: (await import('$lib/api/errors')).ApiError }));
vi.mock('$app/navigation', () => ({ goto }));
vi.mock('$lib/stores/auth', () => ({
  auth: writable({ token: 'access', userId: 'me', sessionId: 'login', identityDomainId: 'home', domainId: 'personal', projectId: 'project' }),
  authReady: writable(true), logoutInProgress: writable(false), projectSwitching: writable(false), clearAuth,
}));

const oldPassword = 'test-oldpassword';
const newPassword = 'test-newpassword';
const newEmail = 'new@example.test';
const challenge = () => new ApiError(401, 'code required', 'second_factor_required');
const labelText = (label: string) => (content: string) => content.replace(/\s*\*\s*$/, '').trim() === label;
const input = (label: string) => screen.getByLabelText<HTMLInputElement>(labelText(label));
const findInput = (label: string) => screen.findByLabelText<HTMLInputElement>(labelText(label));
const queryInput = (label: string) => screen.queryByLabelText<HTMLInputElement>(labelText(label));
const fill = (label: string, value: string) => fireEvent.input(input(label), { target: { value } });
const codeLabel = () => ta('secondFactor.code');
const verify = () => screen.getByRole<HTMLButtonElement>('button', { name: ta('secondFactor.verify') });

beforeEach(() => {
  vi.resetAllMocks();
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
  auth.update(state => ({ ...state, projectId: 'project' }));
  projectSwitching.set(false);
  goto.mockResolvedValue(undefined);
  api.get.mockImplementation(async (path: string) => path.endsWith('/capability') ? { mode: 'change' }
    : path.endsWith('/image') ? { kind: 'generated', url: null }
    : { id: 'me', name: 'Alpha', email: 'old@example.test', description: '' });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe.each(['password', 'email'] as const)('%s change with a second factor', kind => {
  const isPassword = kind === 'password';
  const currentLabel = () => isPassword ? t('password.current') : ta('emailChange.currentPassword');
  const path = isPassword ? '/api/v1/profile/password' : '/api/v1/auth/email/changes';
  const body = isPassword ? { current_password: oldPassword, new_password: newPassword }
    : { current_password: oldPassword, email: newEmail };
  const draftAndSubmit = async () => {
    const current = await findInput(currentLabel());
    await fill(currentLabel(), oldPassword);
    if (isPassword) {
      await fill(t('password.new'), newPassword);
      await fill(t('password.confirm'), newPassword);
    } else {
      await fill(ta('emailChange.newEmail'), newEmail);
    }
    const form = current.form!;
    await fireEvent.submit(form);
    return form;
  };

  it('uses the same form and payload for an authenticator or recovery code, and clears on success', async () => {
    api.post.mockRejectedValueOnce(challenge())
      .mockRejectedValueOnce(new ApiError(403, 'invalid', 'second_factor_invalid'))
      .mockResolvedValueOnce({});
    render(isPassword ? PasswordSection : ProfileSection);
    const form = await draftAndSubmit();
    const code = await findInput(codeLabel());
    expect(code.form).toBe(form);
    expect(document.activeElement).toBe(code);
    expect(queryInput(currentLabel())).toBeNull();
    expect(verify().disabled).toBe(true);
    await fill(codeLabel(), '123456');
    await fireEvent.submit(form);
    await screen.findByText(ta('secondFactor.error.invalid'));
    expect(input(codeLabel()).value).toBe('');
    expect(goto).not.toHaveBeenCalled();
    await fireEvent.click(screen.getByRole('button', { name: ta('secondFactor.useRecovery') }));
    await fill(ta('secondFactor.recoveryCode'), 'abcd-efgh-ijkl');
    await fireEvent.submit(form);
    const options = { cache: 'no-store', suppressAuthRedirect: true, replayOnUnauthorized: false };
    expect(api.post.mock.calls).toEqual([body, { ...body, code: '123456' }, { ...body, code: 'abcd-efgh-ijkl' }]
      .map(payload => [path, payload, 'access', isPassword ? 'project' : undefined, options]));
    expect(queryInput(ta('secondFactor.recoveryCode'))).toBeNull();
    if (isPassword) {
      expect(clearAuth).toHaveBeenCalledOnce();
      expect(goto).toHaveBeenCalledWith('/login', { replaceState: true });
    } else {
      await screen.findByText(ta('emailChange.sent'));
    }
    const returned = queryInput(currentLabel());
    if (returned) expect(returned.value).toBe('');
  });

  it.each(['second_factor_limited', undefined])('shows a separate 429 message and discards the retry (%s)', async errorCode => {
    api.post.mockRejectedValueOnce(challenge()).mockRejectedValueOnce(new ApiError(429, 'limited', errorCode));
    render(isPassword ? PasswordSection : ProfileSection);
    const form = await draftAndSubmit();
    await findInput(codeLabel());
    await fill(codeLabel(), '123456');
    await fireEvent.submit(form);
    await screen.findByText(ta('secondFactor.error.limited'));
    expect(queryInput(codeLabel())).toBeNull();
    expect(input(currentLabel()).value).toBe('');
    expect(goto).not.toHaveBeenCalled();
  });

  it('cancels the code step and requires a new draft', async () => {
    api.post.mockRejectedValueOnce(challenge());
    render(isPassword ? PasswordSection : ProfileSection);
    const form = await draftAndSubmit();
    await findInput(codeLabel());
    await fill(codeLabel(), '123456');
    await fireEvent.click(screen.getByRole('button', { name: ta('select.cancel') }));
    expect(queryInput(codeLabel())).toBeNull();
    expect(input(currentLabel()).value).toBe('');
    if (isPassword) {
      expect(input(t('password.new')).value).toBe('');
      expect(input(t('password.confirm')).value).toBe('');
    }
    await fireEvent.submit(form);
    expect(api.post).toHaveBeenCalledTimes(1);
  });

  it('does not open the code step for a wrong current password', async () => {
    api.post.mockRejectedValueOnce(new ApiError(401, isPassword ? 'password_current_invalid' : 'password_rejected'));
    render(isPassword ? PasswordSection : ProfileSection);
    await draftAndSubmit();
    await screen.findByText(isPassword ? t('password.incorrect') : ta('emailChange.failed'));
    expect(input(currentLabel()).value).toBe('');
    expect(queryInput(codeLabel())).toBeNull();
    expect(goto).not.toHaveBeenCalled();
  });

  it.each(['scope', 'scope ABA', 'unmount'] as const)('does not restore a pending retry after %s', async boundary => {
    const late = Promise.withResolvers<never>();
    api.post.mockRejectedValueOnce(challenge()).mockReturnValueOnce(late.promise);
    const view = render(isPassword ? PasswordSection : ProfileSection);
    const form = await draftAndSubmit();
    await findInput(codeLabel());
    await fill(codeLabel(), '123456');
    await fireEvent.submit(form);
    if (boundary === 'scope') auth.update(state => ({ ...state, projectId: 'other-project' }));
    else if (boundary === 'scope ABA') { projectSwitching.set(true); projectSwitching.set(false); }
    else view.unmount();
    late.reject(challenge());
    await tick();
    expect(queryInput(codeLabel())).toBeNull();
    if (boundary !== 'unmount') expect((await findInput(currentLabel())).value).toBe('');
    expect(api.post).toHaveBeenCalledTimes(2);
    expect(goto).not.toHaveBeenCalled();
  });
});
