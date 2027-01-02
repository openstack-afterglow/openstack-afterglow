<script lang="ts">
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { onDestroy, untrack } from 'svelte';
	import { auth, authReady, projectSwitching } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import { invalidateChatModels } from '$lib/stores/chatModels';
	import { t } from '$lib/i18n/ns/admin-chat';
	import FormModal from '$lib/components/ui/FormModal.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';

	const MAX_LENGTH = 150;
	let { model, token, projectId, onclose, onsaved }: {
		model: { id: number; model_name: string; display_name: string | null };
		token?: string;
		projectId?: string;
		onclose: () => void;
		onsaved: () => void | Promise<void>;
	} = $props();
	let name = $state(untrack(() => model.display_name ?? ''));
	let busy = $state(false);
	let error = $state('');
	let epoch = 0;
	let identity = '';
	let destroyed = false;
	// An empty name clears the override, so the list shows the API ID again.
	const next = $derived(name.trim() || null);
	const unchanged = $derived(next === (model.display_name || null));
	const unsubscribe = auth.subscribe((state) => {
		const value = JSON.stringify([state.token, state.projectId, state.userId, state.sessionId, state.identityDomainId, state.domainId, state.isSystemAdmin, state.roles]);
		if (identity && value !== identity) { ++epoch; onclose(); }
		identity = value;
	});
	const stopReadiness = authReady.subscribe((ready) => { if (!ready) { ++epoch; onclose(); } });
	const stopSwitching = projectSwitching.subscribe((switching) => { if (switching) { ++epoch; onclose(); } });
	onDestroy(() => { destroyed = true; ++epoch; unsubscribe(); stopReadiness(); stopSwitching(); });

	async function save() {
		if (busy || !token || unchanged || !$authReady || $projectSwitching) return;
		const generation = epoch, target = model, requestToken = token, requestProject = projectId;
		const current = () => !destroyed && epoch === generation && model === target && token === requestToken && projectId === requestProject;
		busy = true; error = '';
		try {
			await api.patch(`/api/v1/chat/admin/models/${target.id}`, { display_name: next }, requestToken, requestProject);
			invalidateChatModels();
			if (!current()) return;
			await onsaved();
			if (current()) onclose();
		} catch (caught) {
			if (current()) error = caught instanceof ApiError ? t('pricing.saveStatusError', { status: caught.status }) : t('pricing.saveError');
		} finally { if (current()) busy = false; }
	}
</script>

<FormModal open title={t('configuration.editName')} onClose={() => { if (!busy) onclose(); }} submitting={busy}>
	<p class="mb-4 break-all font-mono text-xs text-ink-2">{model.model_name}</p>
	<Field label={t('configuration.displayName')} for="model-display-name" help={t('configuration.displayNameHelp')}>
		<TextInput id="model-display-name" bind:value={name} maxlength={MAX_LENGTH} placeholder={model.model_name} disabled={busy} autocomplete="off" />
	</Field>
	{#if error}<Alert tone="danger" class="mt-3">{error}</Alert>{/if}
	{#snippet actions()}
		<Button variant="secondary" disabled={busy} onclick={onclose}>{t('configuration.cancel')}</Button>
		<Button disabled={busy || unchanged} ariaBusy={busy} onclick={save}>{#if busy}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{busy ? t('configuration.saving') : t('configuration.saveName')}</Button>
	{/snippet}
</FormModal>
