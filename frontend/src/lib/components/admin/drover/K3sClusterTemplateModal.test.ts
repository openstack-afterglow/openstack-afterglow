import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/svelte';
import { t } from '$lib/i18n/ns/drover-pages';
import type { K3sClusterTemplate } from '$lib/types/k3s';
import Modal from './K3sClusterTemplateModal.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api, ApiError: Error }));
vi.mock('$lib/stores/auth', async () => {
	const { writable } = await import('svelte/store');
	return { auth: writable({ token: 'fixture', projectId: 'project' }) };
});
const flavor = { id: 'flavor-1', name: 'worker', vcpus: 4, ram: 8192 };
const props = () => ({ onClose: vi.fn(), onSaved: vi.fn() });

beforeEach(() => {
	vi.resetAllMocks();
	api.get.mockResolvedValue([flavor]);
});

it('saves the selected flavor ID through the existing preset API', async () => {
	render(Modal, props());
	await fireEvent.input(screen.getByLabelText(t('form.name')), { target: { value: 'preset' } });
	await screen.findByRole('option', { name: /worker · flavor-1/ });
	await fireEvent.change(screen.getByLabelText(t('templateModal.flavor')), { target: { value: flavor.id } });
	await fireEvent.click(screen.getByRole('button', { name: t('actions.create') }));
	expect(api.post).toHaveBeenCalledWith('/api/v1/k3s/cluster-templates', expect.objectContaining({ default_agent_flavor_id: flavor.id }), 'fixture', 'project');
	expect(Object.keys(api.post.mock.calls[0][1])).not.toContain('application_template');
});

it('shows a retryable read error and preserves an existing flavor missing from the list', async () => {
	api.get.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce([]);
	const template: K3sClusterTemplate = { id: 'preset-id', name: 'preset', description: null, k3s_version: null,
		default_node_count: 1, default_agent_flavor_id: 'retired', default_image_id: null, plugins_enabled: {},
		os_type: 'ubuntu', public_visible: true, created_by: null, created_at: null, updated_at: null };
	render(Modal, { ...props(), template });
	await screen.findByRole('alert');
	const save = screen.getByRole<HTMLButtonElement>('button', { name: t('actions.edit') });
	expect(save.disabled).toBe(true);
	await fireEvent.click(screen.getByRole('button', { name: t('apps.retry') }));
	await screen.findByText(t('templateModal.emptyFlavors'));
	expect(screen.getByLabelText<HTMLSelectElement>(t('templateModal.flavor')).value).toBe('retired');
	await fireEvent.click(save);
	expect(api.patch).toHaveBeenCalledWith('/api/v1/k3s/cluster-templates/preset-id', expect.objectContaining({ default_agent_flavor_id: 'retired' }), 'fixture', 'project');
});
