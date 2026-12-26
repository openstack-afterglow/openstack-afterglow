import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { auth } from '$lib/stores/auth';
import { t } from '$lib/i18n/ns/domain-admin';
import { ApiError } from '$lib/api/client';
import DomainMembers from './DomainMembers.svelte';

const api = vi.hoisted(() => ({ members: vi.fn(), inviteOptions: vi.fn(), invite: vi.fn() }));
vi.mock('$lib/api/domains', () => ({ domainsApi: api }));
const options = {
  domain_id: 'tenant', default_available: true, project_roles: ['project_reader', 'project_member', 'project_admin'],
  users: [{ id: 'guest', name: 'guest', email: 'guest@example.test', domain_id: 'other', domain_name: 'Other', joined: false }],
  projects: [{ id: 'p1', name: 'Vision' }, { id: 'p2', name: 'Speech' }]
};
beforeEach(() => {
  vi.resetAllMocks();
  auth.update(state => ({ ...state, token: 'test', projectId: 'operator', isSystemAdmin: true }));
  api.members.mockResolvedValue({ domain_id: 'tenant', items: [] });
  api.inviteOptions.mockResolvedValue(options); api.invite.mockResolvedValue(undefined);
});
afterEach(cleanup);

async function open() {
  render(DomainMembers, { domainId: 'tenant', enabled: true });
  await fireEvent.click(screen.getByRole('button', { name: t('invite.action') }));
}
async function pick(label: string, option: RegExp) {
  await fireEvent.click(await screen.findByRole('button', { name: label }));
  await fireEvent.click(await screen.findByRole('option', { name: option }));
}
const submit = () => screen.getByRole('button', { name: t('invite.submit') }) as HTMLButtonElement;

it('invites with the default project reader and reloads the members', async () => {
  await open();
  await screen.findByText(t('invite.defaultReader'));
  expect(submit().disabled).toBe(true);
  await pick(t('invite.user'), /guest/);
  await fireEvent.click(submit());
  await screen.findByText(t('invite.done'));
  expect(api.invite.mock.calls[0].slice(0, 2)).toEqual(['tenant', { user_id: 'guest', access: 'default_reader', projects: [] }]);
  expect(api.members).toHaveBeenCalledTimes(2);
});

it('sends domain-only access with a role for each chosen project', async () => {
  await open();
  await pick(t('invite.user'), /guest/);
  await fireEvent.click(screen.getByRole('radio', { name: new RegExp(t('invite.domainOnly')) }));
  await pick(t('invite.addProject'), /Vision/);
  await fireEvent.change(screen.getByLabelText(`Vision ${t('invite.role')}`), { target: { value: 'project_member' } });
  await fireEvent.click(submit());
  await waitFor(() => expect(api.invite).toHaveBeenCalled());
  expect(api.invite.mock.calls[0][1]).toEqual({ user_id: 'guest', access: 'domain_only', projects: [{ project_id: 'p1', role: 'project_member' }] });
});

it('keeps the form and explains refusal and uncertainty differently', async () => {
  api.invite.mockRejectedValueOnce(new ApiError(409, 'domain_user_is_home')).mockRejectedValueOnce(new ApiError(503, 'x'));
  await open();
  await pick(t('invite.user'), /guest/);
  await fireEvent.click(submit());
  await screen.findByText(t('invite.refused', { reason: 'domain_user_is_home' }));
  await fireEvent.click(submit());
  await screen.findByText(t('invite.incomplete'));
});

it('offers only domain access without a default project and nothing in a disabled domain', async () => {
  api.inviteOptions.mockResolvedValue({ ...options, default_available: false });
  await open();
  const radio = await screen.findByRole('radio', { name: new RegExp(t('invite.defaultReader')) }) as HTMLInputElement;
  expect(radio.disabled).toBe(true);
  cleanup();
  render(DomainMembers, { domainId: 'tenant', enabled: false });
  expect((screen.getByRole('button', { name: t('invite.action') }) as HTMLButtonElement).disabled).toBe(true);
});
