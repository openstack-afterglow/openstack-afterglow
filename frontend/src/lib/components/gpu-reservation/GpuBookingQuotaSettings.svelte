<script lang="ts">
	import { api } from '$lib/api/client';
	import { t as tc } from '$lib/i18n/ns/common';
	import { apiMut } from '$lib/api/mutations';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { t as ti } from '$lib/i18n/ns/instance';
	import { auth } from '$lib/stores/auth';
	import type { BookingQuotaSettings } from '$lib/types/gpuReservation';
	import { BOOKING_QUOTA_SETTINGS_PATH as path, quotaUsageText } from '$lib/utils/gpuBookingQuota';
	import { Alert, Button, TextInput } from '../ui';

	let { onchanged }: { onchanged: () => void | Promise<void> } = $props();
	let settings = $state<BookingQuotaSettings | null>(null);
	let defaultValue = $state('');
	let overrides = $state<Record<string, string>>({});
	let loading = $state(true);
	let saving = $state(false);
	let error = $state('');
	let generation = 0;
	let query = $state('');
	let pageIndex = $state(0);
	const pageSize = 25;
	const matches = $derived.by(() => {
		const term = query.trim().toLowerCase();
		return settings?.users.filter((user) => !term || user.name?.toLowerCase().includes(term)
			|| user.user_id.toLowerCase().includes(term)) ?? [];
	});
	const offset = $derived(pageIndex * pageSize);
	const visible = $derived(matches.slice(offset, offset + pageSize));

	function load() {
		const { token, projectId } = $auth;
		const request = ++generation;
		if (!token || !projectId) return;
		loading = true;
		void api.get<BookingQuotaSettings>(path, token, projectId, { refresh: true }).then((value) => {
			if (request !== generation) return;
			if (!value || !Array.isArray(value.users)) {
				error = t('quota.loadFailed');
				return;
			}
			settings = value;
			defaultValue = String(value.default_limit ?? '');
			overrides = Object.fromEntries(value.users.map((user) => [user.user_id, String(user.override ?? '')]));
		}, () => {
			if (request === generation) error = t('quota.loadFailed');
		}).finally(() => {
			if (request === generation) loading = false;
		});
	}

	$effect(() => {
		settings = null;
		query = '';
		pageIndex = 0;
		saving = false;
		error = '';
		load();
		return () => { generation += 1; };
	});

	async function save(value: string, userId?: string) {
		const { token, projectId } = $auth;
		if (!token || !projectId || saving) return;
		const candidate = value.trim();
		const limit = candidate === '' ? null : Number(candidate);
		if (limit !== null && (!/^\d+$/.test(candidate) || !Number.isSafeInteger(limit) || limit > 2147483647)) {
			error = t('quota.invalid');
			return;
		}
		saving = true;
		error = '';
		const request = generation;
		try {
			await apiMut(ti('gpuReservation.save'), () => api.put(userId ? `${path}/users/${encodeURIComponent(userId)}` : path, { limit }, token, projectId));
			if (request !== generation || token !== $auth.token || projectId !== $auth.projectId || !settings) return;
			if (userId) {
				const user = settings.users.find((item) => item.user_id === userId);
				if (user) {
					user.override = limit;
					user.limit = limit ?? settings.default_limit ?? settings.system_default;
					overrides[userId] = String(limit ?? '');
				}
			} else {
				settings.default_limit = limit;
				defaultValue = String(limit ?? '');
				for (const user of settings.users) user.limit = user.override ?? limit ?? settings.system_default;
			}
			await onchanged();
		} catch {
			if (request === generation) error = t('quota.saveFailed');
		} finally {
			if (request === generation) saving = false;
		}
	}
</script>

<section aria-labelledby="booking-quota-title" aria-busy={loading || saving} class="min-w-0 space-y-4 rounded-lg border border-line bg-surface-base p-4 md:p-6">
	<div>
		<h2 id="booking-quota-title" class="text-lg font-semibold text-ink-0">{t('quota.title')}</h2>
		<p class="mt-1 text-sm text-ink-2">{t('quota.description')}</p>
	</div>
	{#if error}<Alert tone="danger">{error}</Alert>{/if}
	{#if settings}
		<form class="flex flex-wrap items-end gap-2" onsubmit={(event) => { event.preventDefault(); void save(defaultValue); }}>
			<label class="grid gap-1 text-sm text-ink-1">
				{t('quota.default')}
				<TextInput bind:value={defaultValue} inputmode="numeric" placeholder={t('quota.systemDefault', { limit: settings.system_default })} disabled={saving} />
			</label>
			<Button type="submit" disabled={saving || defaultValue === String(settings.default_limit ?? '')}>{ti('gpuReservation.save')}</Button>
		</form>
		{#if settings.users.length}
			<label class="grid max-w-sm gap-1 text-sm text-ink-1">
				{t('quota.search')}
				<TextInput type="search" bind:value={query} oninput={() => { pageIndex = 0; }} />
			</label>
			{#if matches.length}
				<table class="w-full table-fixed text-left text-sm [overflow-wrap:anywhere]" aria-label={t('quota.title')}>
					<thead class="border-b border-line text-ink-1"><tr>
						<th scope="col" class="px-1 py-2 sm:px-2">{t('quota.user')}</th>
						<th scope="col" class="px-1 py-2 sm:px-2">{t('quota.title')}</th>
						<th scope="col" class="px-1 py-2 sm:px-2">{t('quota.override')}</th>
					</tr></thead>
					<tbody class="divide-y divide-line">
						{#each visible as user (user.user_id)}
							<tr>
								<th scope="row" class="px-1 py-2 font-medium text-ink-0 sm:px-2">{user.name || user.user_id}
								{#if user.name}<span class="block text-xs font-normal text-ink-2">{user.user_id}</span>{/if}
							</th>
								<td class="px-1 py-2 text-ink-2 sm:px-2">{quotaUsageText(user.used, user.limit)}</td>
								<td class="px-1 py-2 sm:px-2">
									<form class="flex flex-wrap items-center gap-1 sm:gap-2" onsubmit={(event) => { event.preventDefault(); void save(overrides[user.user_id], user.user_id); }}>
										<TextInput class="w-full min-w-0 sm:max-w-32" bind:value={overrides[user.user_id]} inputmode="numeric" placeholder={t('quota.inherit')} ariaLabel={t('quota.userOverride', { user: user.name || user.user_id })} disabled={saving} />
										<Button type="submit" size="sm" variant="secondary" disabled={saving || overrides[user.user_id] === String(user.override ?? '')}>{ti('gpuReservation.save')}</Button>
									</form>
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
				<div class="flex flex-wrap items-center gap-2 text-sm text-ink-2">
					<span role="status">{tc('pagination.range', { start: offset + 1, end: offset + visible.length, total: matches.length })}</span>
					{#if matches.length > pageSize}
						<Button size="sm" variant="secondary" disabled={pageIndex === 0} onclick={() => { pageIndex -= 1; }}>{tc('pagination.previous')}</Button>
						<Button size="sm" variant="secondary" disabled={offset + pageSize >= matches.length} onclick={() => { pageIndex += 1; }}>{tc('pagination.next')}</Button>
					{/if}
				</div>
			{:else}
				<p role="status" class="text-sm text-ink-2">{tc('search.noMatch')}</p>
			{/if}
		{:else}
			<p class="text-sm text-ink-2">{t('quota.noUsers')}</p>
		{/if}
	{:else if loading}
		<p class="text-sm text-ink-2">{t('quota.loading')}</p>
	{/if}
</section>
