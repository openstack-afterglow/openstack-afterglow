<script lang="ts">
	import { onMount } from 'svelte';
	import { get } from 'svelte/store';
	import { credentialRequest } from '$lib/api/adminCredentials';
	import { auth, authReady } from '$lib/stores/auth';
	import { t } from '$lib/i18n/ns/admin-identity';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Card from '$lib/components/ui/Card.svelte';

	/** Whether people may issue this kind for themselves on their account page. */
	let { kind }: { kind: 'application' | 'user' } = $props();
	const PATH = '/api/v1/admin/self-service-credentials';
	type Choice = { applications: boolean; access_keys: boolean };
	const field = $derived<keyof Choice>(kind === 'application' ? 'applications' : 'access_keys');
	const uid = $props.id();
	let choice = $state.raw<Choice | null>(null);
	let busy = $state(false), failed = $state(false);
	let active = false;

	async function send(changes?: Partial<Choice>) {
		if (busy) return;
		const state = get(auth);
		busy = true; failed = false;
		try {
			const value = await credentialRequest<Choice>(PATH, {
				sessionId: state.sessionId ?? undefined, token: state.token ?? undefined, userId: state.userId ?? undefined,
				projectId: state.projectId ?? undefined, admin: state.isSystemAdmin, ready: true,
			}, changes ? 'PUT' : 'GET', changes);
			if (active) choice = value;
		} catch {
			// The stored choice is unknown now, so no position of the switch is shown as the real one.
			if (active) { choice = null; failed = true; }
		} finally { if (active) busy = false; }
	}
	onMount(() => {
		active = true;
		const unsubscribe = authReady.subscribe(ready => { if (ready && !choice && !failed) void send(); });
		return () => { active = false; unsubscribe(); };
	});
</script>

<Card class="mb-4">
	<label class="flex min-h-11 items-center gap-3 text-sm text-ink-0">
		<input type="checkbox" checked={choice?.[field] ?? false} disabled={busy || !choice} aria-describedby={`${uid}-help`}
			onchange={event => { const input = event.currentTarget; void send({ [field]: input.checked }); }} />
		<span>{t(`credentials.selfService.${kind}`)}</span>
	</label>
	<p id={`${uid}-help`} class="text-xs text-ink-2">{t('credentials.selfService.help')}</p>
	{#if failed}<Alert class="mt-3">{t('credentials.selfService.failed')} <Button variant="ghost" size="sm" disabled={busy} onclick={() => void send()}>{t('credentials.retry')}</Button></Alert>{/if}
</Card>
