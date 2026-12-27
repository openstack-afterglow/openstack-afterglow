<script lang="ts">
	import type { Snippet } from 'svelte';
	import { dialogFocus } from '$lib/utils/dialogFocus';
	import { t } from '$lib/i18n/ns/common';
	import { experiencePresentation } from '$lib/utils/experiencePresentation';
	import type { ExperienceContext } from '$lib/utils/experience';
	import type { ExperienceMessageMetadata } from '$lib/i18n/experienceMessages';

	interface Props {
		experience?: ExperienceContext;
		experienceMessage?: ExperienceMessageMetadata;
		open: boolean;
		onClose?: () => void;
		dismissible?: boolean;
		ariaLabel?: string;
		labelledBy?: string;
		/** Let the contents own the entire viewport at phone widths. */
		mobileFullscreen?: boolean;
		children: Snippet;
	}

	let {
		experience,
		experienceMessage,
		open = $bindable(false),
		onClose,
		dismissible = true,
		ariaLabel,
		labelledBy,
		mobileFullscreen = false,
		children,
	}: Props = $props();

	function close() {
		if (!dismissible) return;
		open = false;
		onClose?.();
	}
</script>

{#if open}
	<div
		use:experiencePresentation={{ context: experience, message: experienceMessage }}
		use:dialogFocus={{ enabled: open, onEscape: close }}
		class="fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-4"
		class:mobile-fullscreen={mobileFullscreen}
		role="dialog"
		aria-modal="true"
		aria-label={labelledBy ? undefined : ariaLabel}
		aria-labelledby={labelledBy}
		tabindex="-1"
	>
		<button
			type="button"
			class="modal-scrim material-scrim motion-fade absolute inset-0 cursor-default bg-surface-scrim"
			onclick={close}
			aria-label={t('dialog.close')}
			tabindex={dismissible ? 0 : -1}
			disabled={!dismissible}
			aria-hidden={!dismissible}
		></button>
		<div class="modal-content motion-pop relative z-[1] max-h-full max-w-full overflow-y-auto">
			{@render children()}
		</div>
	</div>
{/if}

<style>
	@media (max-width: 40rem) {
		.mobile-fullscreen { padding: 0; }
		.mobile-fullscreen > .modal-scrim { display: none; }
		.mobile-fullscreen > .modal-content {
			width: 100%;
			height: 100%;
			overscroll-behavior: contain;
			scroll-padding-bottom: 5rem;
		}
	}
</style>
