<script lang="ts">
	import { onDestroy } from 'svelte';
	import { t } from '$lib/i18n/ns/common';
	import { copyText } from '$lib/utils/clipboard';
	import Button from './Button.svelte';
	import Field from './Field.svelte';
	import TextInput from './TextInput.svelte';

	interface Props {
		id: string;
		/** The exact text to type. The caller compares `value` with it and never trims either of them. */
		expected: string;
		value: string;
		label?: string;
		help?: string;
		error?: string;
		disabled?: boolean;
		ariaDescribedBy?: string;
		onkeydown?: (event: KeyboardEvent) => void;
	}

	let {
		id,
		expected,
		value = $bindable(''),
		label,
		help,
		error,
		disabled = false,
		ariaDescribedBy = '',
		onkeydown,
	}: Props = $props();
	let code = $state<HTMLElement | null>(null);
	let feedback = $state<{ text: string; copied: boolean } | null>(null);
	let timer: ReturnType<typeof setTimeout> | undefined;
	let attempt = 0;
	// A result belongs to the text that was copied, not to another one that replaced it.
	const result = $derived(feedback?.text === expected ? feedback : null);
	onDestroy(() => { attempt += 1; clearTimeout(timer); });

	async function copy(): Promise<void> {
		const text = expected;
		const current = ++attempt;
		clearTimeout(timer);
		feedback = null;
		const copied = await copyText(text, code);
		if (current !== attempt) return;
		feedback = { text, copied };
		if (copied) timer = setTimeout(() => { feedback = null; }, 4000);
		else if (code) window.getSelection()?.selectAllChildren(code);
	}

	/** Drops whitespace that came along with the copied text, and only when the rest is exactly the text. */
	function paste(event: ClipboardEvent): void {
		const input = event.target;
		const pasted = event.clipboardData?.getData('text/plain');
		if (!(input instanceof HTMLInputElement) || !pasted) return;
		const before = value.slice(0, input.selectionStart ?? 0);
		const after = value.slice(input.selectionEnd ?? value.length);
		if (!expected.startsWith(before) || !expected.endsWith(after)) return;
		const missing = expected.slice(before.length, expected.length - after.length);
		if (!missing.trim() || pasted === missing || pasted.trim() !== missing.trim() || !pasted.includes(missing)) return;
		event.preventDefault();
		value = expected;
	}
</script>

<Field for={id} label={label ?? t('confirmText.label')} {help} {error} required>
	<div class="expected">
		<code id={`${id}-expected`} bind:this={code}>{expected}</code>
		<Button size="sm" variant="secondary" ariaLabel={result?.copied ? undefined : t('confirmText.copyLabel')} onclick={copy}>
			{result?.copied ? t('confirmText.copied') : t('confirmText.copy')}
		</Button>
	</div>
	<p class="feedback" class:sr-only={result?.copied !== false} role="status" aria-live="polite">
		{#if result}{result.copied ? t('confirmText.copied') : t('confirmText.copyFailed')}{/if}
	</p>
	<!-- The event bubbles from the input; the wrapper itself is not interactive. -->
	<div onpaste={paste}>
		<TextInput
			{id}
			bind:value
			{disabled}
			required
			autocomplete="off"
			spellcheck={false}
			ariaInvalid={Boolean(error)}
			ariaDescribedBy={[ariaDescribedBy, `${id}-expected`, `${id}-message`].filter(Boolean).join(' ')}
			{onkeydown}
		/>
	</div>
</Field>

<style>
	.expected {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		min-width: 0;
		padding: 0.375rem 0.375rem 0.375rem 0.75rem;
		border: 1px solid var(--color-line-2);
		border-radius: var(--radius-md);
		background: var(--color-surface-sunken);
	}
	code {
		flex: 1;
		min-width: 0;
		max-height: 8rem;
		overflow-y: auto;
		color: var(--color-ink-0);
		font-family: var(--font-mono);
		font-size: var(--type-body);
		/* Repeated spaces are part of the text, and a long name has no other place to break. */
		white-space: pre-wrap;
		overflow-wrap: anywhere;
		user-select: all;
	}
	.feedback { margin: 0; color: var(--color-state-danger-text); font-size: var(--type-support); }
</style>
