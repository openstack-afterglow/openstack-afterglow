<script lang="ts">
	import type { HTMLInputAttributes } from 'svelte/elements';
	interface Props {
		id?: string;
		value?: string;
		name?: string;
		list?: string;
		type?: 'text' | 'password' | 'number' | 'email' | 'search' | 'url';
		placeholder?: string;
		disabled?: boolean;
		required?: boolean;
		maxlength?: number;
		step?: number;
		min?: number;
		max?: number;
		pattern?: HTMLInputAttributes['pattern'];
		autocomplete?: HTMLInputAttributes['autocomplete'];
		spellcheck?: boolean;
		inputmode?: 'text' | 'decimal' | 'numeric' | 'search' | 'email' | 'url' | 'tel';
		element?: HTMLInputElement | null;
		ariaLabel?: string;
		ariaDescribedBy?: string;
		ariaInvalid?: boolean;
		/** Name field a tutorial may fill (`tutorial/naming.ts`); a preset text to replace, or ''. */
		dataTourName?: string;
		class?: string;
		oninput?: (event: Event) => void;
		onkeydown?: (event: KeyboardEvent) => void;
	}

	let {
		id,
		value = $bindable(''),
		name,
		list,
		type = 'text',
		placeholder,
		disabled = false,
		required = false,
		maxlength,
		step,
		min,
		max,
		autocomplete,
		spellcheck,
		inputmode,
		pattern,
		ariaLabel,
		ariaDescribedBy,
		ariaInvalid = false,
		dataTourName,
		element = $bindable(null),
		class: className = '',
		oninput,
		onkeydown,
	}: Props = $props();
	const describedBy = $derived(ariaDescribedBy ?? (id ? `${id}-message` : undefined));
</script>

<input
	bind:this={element}
	{name}
	data-tour-name={dataTourName}
	{list}
	{id}
	{type}
	bind:value
	{placeholder}
	{disabled}
	{required}
	{maxlength}
	{step}
	{min}
	{max}
	{autocomplete}
	{spellcheck}
	{inputmode}
	{pattern}
	aria-label={ariaLabel}
	aria-describedby={describedBy}
	aria-invalid={ariaInvalid || undefined}
	{oninput}
	{onkeydown}
	class="control text-input {className}"
/>

<style>
	.control {
		width: 100%;
		border-radius: var(--radius-md);
		border: 1px solid var(--color-line-2);
		background: var(--color-surface-input);
		color: var(--color-ink-0);
		min-height: var(--control-height);
		padding: 0.375rem 0.75rem;
		font-size: var(--type-body);
		line-height: 1.4;
		transition: border-color var(--motion-duration-fast) var(--motion-ease-standard), box-shadow var(--motion-duration-fast) var(--motion-ease-standard), background var(--motion-duration-fast) var(--motion-ease-standard);
	}
	.control::placeholder { color: var(--color-ink-2); }
	.control:focus-visible {
		outline: none;
		border-color: var(--color-line-2);
		box-shadow: var(--focus-ring);
	}
	.control:disabled {
		background: var(--color-surface-input-disabled);
		border-color: var(--color-line);
		color: var(--color-ink-2);
		cursor: not-allowed;
	}
	@media (max-width: 767px), (pointer: coarse) {
		.control { min-height: var(--control-touch-height); }
	}
</style>
