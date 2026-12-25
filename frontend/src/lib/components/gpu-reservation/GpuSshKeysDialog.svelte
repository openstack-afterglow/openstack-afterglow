<script lang="ts">
	import { onDestroy, tick } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Card, Field, Modal, Pill, TextInput } from '$lib/components/ui';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth } from '$lib/stores/auth';
	import type { GpuSshKey, GpuSshKeyRegistry } from '$lib/types/gpuReservation';
	import type { Keypair } from '$lib/types/keypair';
	import { reservationErrorText } from '$lib/utils/gpuReservationErrors';
	import { isValidSshPublicKey } from '$lib/utils/gpuReservationWindow';
	import GpuGithubKeys from './GpuGithubKeys.svelte';
	import { GPU_SSH_KEYS_PATH, registerGpuSshKey } from './gpuSshKeys';

	interface Props {
		registry: GpuSshKeyRegistry | null;
		keypairs: Keypair[];
		loading: boolean;
		loadFailed: boolean;
		onclose: () => void;
		onreload: () => void;
		onadded: (key: GpuSshKey) => void;
		onremoved: (keyId: string) => void;
	}

	let { registry, keypairs, loading, loadFailed, onclose, onreload, onadded, onremoved }: Props = $props();
	const id = $props.id();
	const dateFormat = $derived(new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }));
	let publicKey = $state('');
	let comment = $state('');
	let error = $state('');
	let invalidKey = $state(false);
	let busy = $state(false);
	let confirming = $state<GpuSshKey | null>(null);
	let confirmationPanel: HTMLDivElement | undefined = $state();
	let sourceButton: HTMLButtonElement | null = null;
	let title: HTMLHeadingElement | undefined = $state();
	let destroyed = false;
	onDestroy(() => { destroyed = true; });

	$effect(() => {
		publicKey;
		invalidKey = false;
	});

	async function mutate(run: (token: string, projectId: string) => Promise<void>): Promise<void> {
		const { token, projectId, userId } = $auth;
		if (!token || !projectId || loading || busy) return;
		busy = true;
		error = '';
		try {
			await run(token, projectId);
		} catch (caught) {
			if (!destroyed && $auth.userId === userId && $auth.projectId === projectId) {
				error = reservationErrorText(caught, t('error.generic'));
			}
		} finally {
			busy = false;
		}
	}

	function addKey(event: SubmitEvent): void {
		event.preventDefault();
		if (confirming || !registry) return;
		const value = publicKey.trim();
		if (!isValidSshPublicKey(value)) {
			invalidKey = true;
			document.getElementById(`${id}-key`)?.focus();
			return;
		}
		const label = comment.trim();
		const userId = $auth.userId;
		void mutate(async (token, projectId) => {
			const added = await registerGpuSshKey(value, token, projectId, label);
			if (destroyed || $auth.userId !== userId || $auth.projectId !== projectId) return;
			onadded(added);
			publicKey = '';
			comment = '';
		});
	}

	async function requestDelete(key: GpuSshKey, event: MouseEvent): Promise<void> {
		if (confirming || loading || busy) return;
		sourceButton = event.currentTarget as HTMLButtonElement;
		confirming = key;
		error = '';
		await tick();
		confirmationPanel?.querySelector('button')?.focus();
	}

	async function keepKey(): Promise<void> {
		confirming = null;
		error = '';
		await tick();
		sourceButton?.focus();
	}

	function deleteKey(): void {
		const key = confirming;
		if (!key) return;
		const userId = $auth.userId;
		void mutate(async (token, projectId) => {
			await api.delete<GpuSshKey>(`${GPU_SSH_KEYS_PATH}/${encodeURIComponent(key.key_id)}`, token, projectId);
			if (destroyed || $auth.userId !== userId || $auth.projectId !== projectId) return;
			onremoved(key.key_id);
			confirming = null;
			await tick();
			title?.focus();
		});
	}
</script>

<Modal open={true} onClose={onclose} dismissible={!busy} labelledBy={`${id}-title`}>
	<Card surface="modal" padding="lg" class="w-[min(44rem,calc(100vw_-_2rem))]">
		<h2 bind:this={title} id={`${id}-title`} tabindex="-1" class="text-lg font-semibold text-ink-0">{t('keys.title')}</h2>
		<p class="mt-3 text-sm text-ink-2">{t('keys.lead')}</p>
		{#if loading && !registry}
			<p class="mt-2 text-sm text-ink-2" role="status">{tc('state.loading')}</p>
		{/if}
		{#if loadFailed}
			<Alert tone="warning" class="mt-3">{t('keys.loadFailed')}</Alert>
		{/if}
		<section aria-labelledby={`${id}-openstack-keys`} class="mt-3 space-y-2 rounded-md border border-line p-3">
			<div class="flex flex-wrap items-center gap-2">
				<h3 id={`${id}-openstack-keys`} class="text-sm font-semibold text-ink-0">{t('keys.openstackTitle')}</h3>
				<Pill size="xs">{keypairs.length ? t('keys.count', { count: keypairs.length }) : t('keys.empty')}</Pill>
			</div>
			<p class="text-xs leading-relaxed text-ink-2">{t('keys.openstackLead')}</p>
			{#if keypairs.length}
				<ul class="divide-y divide-line rounded-md border border-line px-3">
					{#each keypairs as keypair (keypair.name)}
						<li class="flex flex-wrap items-center gap-x-2 py-2 text-sm">
							<span class="font-medium text-ink-0">{keypair.name}</span>
							<code class="break-all font-mono text-xs text-ink-2">{keypair.type} {keypair.fingerprint}</code>
						</li>
					{/each}
				</ul>
			{/if}
		</section>
		{#if registry}
			<section aria-labelledby={`${id}-public-keys`} class="mt-3 space-y-3 rounded-md border border-line p-3">
				<div class="flex flex-wrap items-center gap-2">
					<h3 id={`${id}-public-keys`} class="text-sm font-semibold text-ink-0">{t('keys.publicTitle')}</h3>
					<div role="status"><Pill size="xs">{registry.keys.length ? t('keys.count', { count: registry.keys.length }) : t('keys.empty')}</Pill> <span class="text-xs text-ink-2">{t('keys.limit', { limit: registry.limit })}</span></div>
				</div>
			{#if registry.keys.length}
				<ul class="mt-3 divide-y divide-line rounded-md border border-line px-3">
					{#each registry.keys as key (key.key_id)}
						<li class="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
							<div class="min-w-0 flex-1 break-all">
								<code class="font-mono text-ink-0">{key.key_type} {key.fingerprint}</code>{#if key.comment}<span class="ms-2 text-ink-1">· {key.comment}</span>{/if}
								<time datetime={key.created_at} class="mt-1 block text-xs tabular-nums text-ink-2">{dateFormat.format(new Date(key.created_at))}</time>
							</div>
							<Button variant="danger-outline" size="sm" ariaLabel={t('keys.removeNamed', { key: key.comment || key.fingerprint })} disabled={loading || busy || !!confirming} onclick={(event) => void requestDelete(key, event)}>{t('keys.remove')}</Button>
						</li>
					{/each}
				</ul>
			{/if}
			{#if confirming}
				<div bind:this={confirmationPanel} class="mt-4 space-y-2">
					<Alert tone="warning">{t('keys.confirmRemove', { key: confirming.comment || confirming.fingerprint })}</Alert>
					<div class="flex flex-wrap justify-end gap-2">
						<Button variant="secondary" disabled={busy} onclick={() => void keepKey()}>{tc('actions.cancel')}</Button>
						<Button variant="danger" disabled={busy || loading} ariaBusy={busy} onclick={deleteKey}>{t('keys.remove')}</Button>
					</div>
				</div>
			{:else}
				<form class="space-y-3" onsubmit={addKey} aria-busy={busy}>
					<div class="flex flex-wrap items-end gap-2">
						<div class="min-w-0 flex-1 basis-64">
							<Field for={`${id}-key`} label={t('reserve.publicKey')} error={invalidKey ? t('reserve.publicKeyInvalid') : undefined} required>
								<textarea id={`${id}-key`} bind:value={publicKey} rows={2} maxlength={1400}
									class="w-full resize-y rounded-md border border-line-2 bg-surface-input px-3 py-2 font-mono text-sm text-ink-0"
									placeholder={t('keys.placeholder')} disabled={busy || loading} aria-invalid={invalidKey || undefined}
									aria-describedby={invalidKey ? `${id}-key-message` : `${id}-key-help`} required></textarea>
							</Field>
						</div>
						<Button type="submit" disabled={!publicKey.trim() || busy || loading} ariaBusy={busy}>{t('keys.add')}</Button>
					</div>
					<Field for={`${id}-comment`} label={t('keys.label')}>
						<TextInput id={`${id}-comment`} bind:value={comment} maxlength={128} disabled={busy || loading} autocomplete="off" />
					</Field>
				</form>
			{/if}
				<p id={`${id}-key-help`} class="text-xs leading-relaxed text-ink-2">{t('keys.copyHelp')}</p>
			</section>
		{/if}
		<section aria-labelledby={`${id}-github`} class="mt-3 space-y-2 rounded-md border border-line p-3">
			<h3 id={`${id}-github`} class="text-sm font-semibold text-ink-0">{t('github.accounts')}</h3>
			<GpuGithubKeys id={`${id}-github-username`} manage disabled={busy || !!confirming} />
		</section>
		{#if error}<Alert tone="danger" class="mt-3">{error}</Alert>{/if}
		<div class="mt-5 flex flex-wrap justify-end gap-2">
			<Button variant="subtle" disabled={loading || busy} onclick={onreload}>{tc('autoRefresh.refreshNow')}</Button>
			<Button variant="secondary" disabled={busy} onclick={onclose}>{t('access.close')}</Button>
		</div>
	</Card>
</Modal>
