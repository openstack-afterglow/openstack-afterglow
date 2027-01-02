import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { auth } from '$lib/stores/auth';
import { t } from '$lib/i18n/ns/domain-admin';
import { ApiError } from '$lib/api/client';
import DomainManagers from './DomainManagers.svelte';

const api = vi.hoisted(() => ({ managers: vi.fn(), members: vi.fn(), grantManager: vi.fn(), designateOwner: vi.fn(), revokeManager: vi.fn() }));
const confirm = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/domains', () => ({ domainsApi: api }));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: confirm }));
const actor = { token: 'fixture', projectId: 'operator-project' };
const row = (user_id: string, direct = true) => ({ user_id, user_name: user_id, role_id: 'native', direct });
const roster = { default_project_id: 'default', owner_user_id: 'owner', roles: [{ id: 'native', name: 'manager', grantable: true }], items: [row('owner'), row('second'), row('group-member', false)] };
const mount = () => render(DomainManagers, { domainId: 'tenant', enabled: true });
const managerRow = async (name: string) => within((await screen.findByText(`${name} · ${name}`)).closest('li')!);
beforeEach(() => {
  vi.resetAllMocks(); auth.update(state => ({ ...state, ...actor, isSystemAdmin: true }));
  api.managers.mockResolvedValue(roster); confirm.mockResolvedValue(true);
  api.members.mockResolvedValue({ domain_id: 'tenant', items: ['owner', 'joined'].map(id => ({ id, name: id, email: `${id}@example.test`, domain_id: 'home', enabled: true })) });
});
afterEach(cleanup);

it('marks the owner, offers no owner revoke and limits revocation to direct grants', async () => {
  mount(); const owner = await managerRow('owner');
  expect(owner.getByText(t('managers.owner'))).toBeTruthy();
  expect(owner.queryByRole('button')).toBeNull();
  expect((await managerRow('group-member')).queryByRole('button', { name: t('managers.revoke') })).toBeNull();
  await fireEvent.click((await managerRow('second')).getByRole('button', { name: t('managers.revoke') }));
  await waitFor(() => expect(api.revokeManager).toHaveBeenCalledWith('tenant', 'second', 'native', actor));
});

it('searches joined candidates and grants the canonical manager role', async () => {
  mount(); await fireEvent.click(await screen.findByRole('button', { name: t('credentials.chooseUser') }));
  await fireEvent.input(screen.getByRole('combobox'), { target: { value: 'joined@example' } });
  expect(screen.queryByRole('option', { name: /owner/ })).toBeNull();
  await fireEvent.click(await screen.findByRole('option', { name: /joined/ }));
  await fireEvent.click(screen.getByRole('button', { name: t('managers.add') }));
  await waitFor(() => expect(api.grantManager).toHaveBeenCalledWith('tenant', 'joined', 'native', actor));
  expect(api.members).toHaveBeenCalledWith('tenant', actor);
});

it('designates an owner when missing and rereads the roster', async () => {
  api.managers.mockResolvedValueOnce({ ...roster, owner_user_id: null });
  mount(); await screen.findByText(t('managers.noOwner'));
  await fireEvent.click((await managerRow('owner')).getByRole('button', { name: t('managers.makeOwner') }));
  expect(api.designateOwner).toHaveBeenCalledWith('tenant', 'owner', actor);
  await screen.findByText(t('managers.owner'));
});

it('does not apply an outstanding confirmation to another domain', async () => {
  const pending = Promise.withResolvers<boolean>(); confirm.mockReturnValue(pending.promise);
  const view = mount(); await fireEvent.click((await managerRow('second')).getByRole('button', { name: t('managers.makeOwner') }));
  await view.rerender({ domainId: 'other', enabled: true }); pending.resolve(true);
  await waitFor(() => expect(api.managers).toHaveBeenCalledWith('other', actor));
  expect(api.designateOwner).not.toHaveBeenCalled();
});

it('translates role graph contention and reads back the roster before retry', async () => {
  api.revokeManager.mockRejectedValue(new ApiError(409, 'Another role change is in progress'));
  mount();
  await fireEvent.click((await managerRow('second')).getByRole('button', { name: t('managers.revoke') }));
  expect(await screen.findByText(t('managers.roleBusy'))).toBeTruthy();
  expect(api.managers).toHaveBeenCalledTimes(2);
});
