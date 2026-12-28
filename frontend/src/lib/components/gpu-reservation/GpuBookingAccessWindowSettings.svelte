<script lang="ts">
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { t as ti } from '$lib/i18n/ns/instance';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { auth } from '$lib/stores/auth';
	import { Alert, Button, TextInput } from '../ui';

	type Settings = { pre_enabled: boolean; pre_minutes: number; post_enabled: boolean; post_minutes: number };
	const path = '/api/v1/gpu-reservations/settings/booking-access-window';
	const id = $props.id();
	type Policy = Settings & { post_available: boolean };
	let settings = $state<Policy | null>(null);
	let pre = $state(false);
	let post = $state(false);
	let preMinutes = $state('');
	let postMinutes = $state('');
	let loading = $state(true);
	let saving = $state(false);
	let error = $state<'load' | 'invalid' | 'save' | null>(null);
	let generation = 0;

	function load() {
		const { token, projectId } = $auth;
		const request = ++generation;
		settings = null;
		error = null;
		saving = false;
		loading = !!token && !!projectId;
		if (!token || !projectId) return;
		void api.get<Policy>(path, token, projectId, { refresh: true }).then((value) => {
			if (request !== generation) return;
			if (!value || !Number.isInteger(value.pre_minutes) || !Number.isInteger(value.post_minutes)) {
				error = 'load';
				return;
			}
			settings = value;
			pre = value.pre_enabled;
			post = value.post_enabled;
			preMinutes = String(value.pre_minutes);
			postMinutes = String(value.post_minutes);
		}, () => { if (request === generation) error = 'load'; }).finally(() => {
			if (request === generation) loading = false;
		});
	}

	$effect(() => {
		load();
		return () => { generation += 1; };
	});

	async function save() {
		const { token, projectId } = $auth;
		if (!token || !projectId || !settings || saving) return;
		const duration = (value: string) => /^\d{1,3}$/.test(value) && Number(value) <= 120;
		if (!duration(preMinutes) || !duration(postMinutes)) { error = 'invalid'; return; }
		const request = generation;
		const value: Settings = { pre_enabled: pre, pre_minutes: Number(preMinutes), post_enabled: post, post_minutes: Number(postMinutes) };
		saving = true;
		error = null;
		try {
			await apiMut(ti('gpuReservation.save'), () => api.put(path, value, token, projectId));
			if (request === generation && settings) settings = { ...settings, ...value };
		} catch {
			if (request === generation) error = 'save';
		} finally {
			if (request === generation) saving = false;
		}
	}
</script>

<section aria-labelledby={id} aria-busy={loading || saving} class="min-w-0 space-y-4 rounded-lg border border-line bg-surface-base p-4 md:p-6">
	<div>
		<h2 {id} class="text-lg font-semibold text-ink-0">{t('loginWindow.title')}</h2>
		<p class="mt-1 text-sm text-ink-2">{t('loginWindow.policy')}</p>
	</div>
	{#if error}
		<Alert tone="danger">{t(error === 'load' ? 'loginWindow.load' : error === 'save' ? 'loginWindow.save' : 'loginWindow.invalid')}</Alert>
	{/if}
	{#if settings}
		{#if !settings.post_available}<Alert tone="info">{t('loginWindow.postUnavailable')}</Alert>{/if}
		<form class="space-y-4" onsubmit={(event) => { event.preventDefault(); void save(); }}>
			<div class="grid gap-4 sm:grid-cols-2">
				<div class="space-y-2">
					<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" bind:checked={pre} disabled={saving} />{t('loginWindow.pre')}</label>
					<label class="grid gap-1 text-sm text-ink-1">{t('loginWindow.minutes')}<TextInput bind:value={preMinutes} inputmode="numeric" maxlength={3} disabled={saving || !pre} /></label>
				</div>
				<div class="space-y-2">
					<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" bind:checked={post} disabled={saving} />{t('loginWindow.post')}</label>
					<label class="grid gap-1 text-sm text-ink-1">{t('loginWindow.minutes')}<TextInput bind:value={postMinutes} inputmode="numeric" maxlength={3} disabled={saving || !post} /></label>
				</div>
			</div>
			<Button type="submit" disabled={saving || (pre === settings.pre_enabled && post === settings.post_enabled && preMinutes === String(settings.pre_minutes) && postMinutes === String(settings.post_minutes))}>{ti('gpuReservation.save')}</Button>
		</form>
	{:else if !loading}
		<Button variant="secondary" onclick={load}>{ti('list.retry')}</Button>
	{/if}
</section>
