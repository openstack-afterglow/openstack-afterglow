<script lang="ts">
	import { onDestroy, untrack } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import { t } from '$lib/i18n/ns/volume';
	import { Alert, Button, Field, FormModal, TextInput } from '$lib/components/ui';
	import { auth, canWrite } from '$lib/stores/auth';
	import { toast } from '$lib/stores/toast';
	import type { Volume } from '$lib/types/volume';

	let { volume, projectId, onclose, onsuccess }: {
		volume: Volume | null;
		projectId: string | undefined;
		onclose: () => void;
		onsuccess: () => void;
	} = $props();

	const id = $props.id();
	let name = $state('');
	let size = $state('');
	let accepted = $state(false);
	let sending = $state(false);
	let error = $state('');
	/** The volume, project and login that the dialog was opened for; a request of another one changes nothing here. */
	let scope = $state('');
	let destroyed = false;
	onDestroy(() => { destroyed = true; });
	const currentScope = () => JSON.stringify([volume?.id ?? null, projectId ?? null, $auth.token]);
	$effect.pre(() => {
		const next = currentScope();
		untrack(() => {
			if (next === scope) return;
			scope = next;
			name = volume ? `${volume.name || volume.id.slice(0, 8)}-copy` : '';
			size = String(volume?.size ?? '');
			accepted = sending = false;
			error = '';
		});
	});

	const inUse = $derived(volume?.status === 'in-use');
	const cloneable = $derived(volume?.status === 'available' || inUse);
	const sizeValid = $derived(Boolean(volume) && /^\d+$/.test(size.trim()) && Number(size) >= volume!.size && Number(size) <= 16384);
	const ready = $derived($canWrite && cloneable && Boolean(name.trim()) && sizeValid && (!inUse || accepted) && !sending);

	function errorText(caught: unknown): string {
		const code = caught instanceof ApiError ? caught.message : '';
		switch (code) {
			case 'volume_clone_state': case 'volume_clone_in_use': return t('cloneModal.state');
			case 'volume_clone_quota': return t('cloneModal.quota');
			case 'volume_clone_quota_unavailable': return t('cloneModal.quotaUnavailable');
			case 'volume_clone_unconfirmed': return t('cloneModal.unconfirmed');
			default: return !(caught instanceof ApiError) || caught.status >= 500 ? t('cloneModal.unconfirmed') : t('cloneModal.failed');
		}
	}

	async function clone() {
		const source = volume;
		if (!source || !ready || !$auth.token) return;
		const sent = scope;
		sending = true;
		error = '';
		try {
			const copy = await api.post<Volume>(`/api/v1/volumes/${encodeURIComponent(source.id)}/clone`,
				{ name: name.trim(), size_gb: Number(size), allow_in_use: inUse && accepted }, $auth.token, projectId, { replayOnUnauthorized: false });
			if (destroyed || sent !== scope) return;
			toast.info(t('cloneModal.accepted', { name: copy.name }));
			onsuccess();
		} catch (caught) {
			if (!destroyed && sent === scope) error = errorText(caught);
		} finally {
			if (!destroyed && sent === scope) sending = false;
		}
	}
</script>

{#if volume}
	<FormModal open={true} title={t('cloneModal.title')} submitting={sending} onClose={onclose}>
		<form class="space-y-4" data-tour="volume-clone-form" onsubmit={(event) => { event.preventDefault(); void clone(); }}>
			<p class="break-words text-sm text-ink-2">{t('cloneModal.about', { name: volume.name || volume.id })}</p>
			<Field label={t('cloneModal.name')} for={`${id}-name`} required>
				<TextInput id={`${id}-name`} bind:value={name} maxlength={255} disabled={sending} required />
			</Field>
			<Field label={t('cloneModal.size', { min: volume.size })} for={`${id}-size`} required>
				<TextInput id={`${id}-size`} bind:value={size} inputmode="numeric" disabled={sending} required ariaInvalid={!sizeValid} />
			</Field>
			{#if !cloneable}<Alert tone="warning">{t('cloneModal.state')}</Alert>{/if}
			{#if inUse}
				<Alert tone="warning">{t('cloneModal.inUse')}</Alert>
				<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1"><input type="checkbox" bind:checked={accepted} disabled={sending} />{t('cloneModal.acceptInUse')}</label>
			{/if}
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
		</form>
		{#snippet actions()}
			<span data-tour="volume-clone-cancel"><Button variant="secondary" disabled={sending} onclick={onclose}>{t('extendModal.cancel')}</Button></span>
			<Button dataTour="volume-clone-submit" disabled={!ready} ariaBusy={sending} onclick={() => void clone()}>{t('cloneModal.submit')}</Button>
		{/snippet}
	</FormModal>
{/if}
