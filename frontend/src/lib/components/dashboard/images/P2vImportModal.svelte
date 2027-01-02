<script module lang="ts">
	export interface P2vImportedImage {
		id: string;
		name: string;
		projectId?: string;
	}
</script>

<script lang="ts">
	import { t } from '$lib/i18n/ns/images-keys';
	import { uploadQueue } from '$lib/stores/uploadQueue';
	import { parseImageReference, sanitizeImageFilename } from '$lib/utils/imageReference';
	import { p2vImageProblem, type P2vDiskFormat } from '$lib/utils/p2vImage';
	import { Alert, Field, FormModal, SelectInput, TextInput } from '$lib/components/ui';

	interface Props {
		open: boolean;
		token?: string;
		projectId?: string;
		onImported?: (image: P2vImportedImage) => void;
	}

	let { open = $bindable(), token, projectId, onImported }: Props = $props();
	const uid = $props.id();

	let file = $state<File | null>(null);
	let name = $state('');
	let diskFormat = $state<string>('raw');
	let firmware = $state('');
	let osDistro = $state('');
	let confirmed = $state(false);
	let checking = $state(false);
	let formError = $state('');

	$effect(() => {
		if (open) return;
		file = null;
		name = '';
		diskFormat = 'raw';
		firmware = '';
		osDistro = '';
		confirmed = false;
		formError = '';
	});

	function onFileInput(event: Event) {
		file = (event.currentTarget as HTMLInputElement).files?.[0] ?? null;
		formError = '';
		if (!file) return;
		if (!name) name = sanitizeImageFilename(file.name);
		diskFormat = /\.qcow2$/i.test(file.name) ? 'qcow2' : 'raw';
	}

	async function submit() {
		if (checking) return;
		formError = '';
		if (!file) { formError = t('uploadModal.fileRequired'); return; }
		if (!name.trim()) { formError = t('uploadModal.nameRequired'); return; }
		if (!firmware) { formError = t('p2vImport.firmwareRequired'); return; }
		if (!confirmed) { formError = t('p2vImport.confirmRequired'); return; }

		const source = file;
		const owner = projectId;
		let imageName: string;
		checking = true;
		try {
			imageName = parseImageReference(name).name;
			const problem = await p2vImageProblem(source, diskFormat as P2vDiskFormat);
			if (problem) { formError = t(`p2vImport.${problem}`); return; }
		} catch (error) {
			formError = error instanceof Error ? error.message : t('uploadModal.invalidName');
			return;
		} finally {
			checking = false;
		}
		// The dialog may have closed or changed project while the header was being read.
		if (!open || owner !== projectId) return;

		const extraFields: Record<string, string> = {
			name: imageName,
			disk_format: diskFormat,
			visibility: 'private',
			hw_firmware_type: firmware,
			import_source: 'p2v',
		};
		if (osDistro.trim()) extraFields.os_distro = osDistro.trim();
		uploadQueue.enqueue(source, {
			endpoint: '/api/v1/images',
			extraFields,
			kind: 'image',
			token,
			projectId: owner,
			onComplete: (job) => {
				if (job.status === 'success' && job.resourceId) {
					onImported?.({ id: job.resourceId, name: imageName, projectId: owner });
				}
			},
		});
		open = false;
	}
</script>

<FormModal bind:open title={t('p2vImport.title')} onSubmit={submit} submitLabel={t('p2vImport.submit')} submitting={checking}>
	<div class="space-y-4">
		<p class="text-sm text-ink-2">{t('p2vImport.intro')}</p>
		<Alert tone="info">{t('p2vImport.limits')}</Alert>

		<Field label={t('p2vImport.fileLabel')} for="{uid}-file" help={t('p2vImport.fileHelp')} required>
			<input id="{uid}-file" type="file" onchange={onFileInput} disabled={checking} aria-describedby="{uid}-file-message" class="w-full text-sm text-ink-1" />
		</Field>
		<Field label={t('p2vImport.nameLabel')} for="{uid}-name" help={t('uploadModal.nameHelp')} required>
			<TextInput id="{uid}-name" bind:value={name} placeholder="web-server:p2v" disabled={checking} required />
		</Field>
		<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
			<Field label={t('uploadModal.diskFormat')} for="{uid}-format" help={t('p2vImport.formatHelp')} required>
				<SelectInput id="{uid}-format" bind:value={diskFormat} disabled={checking}>
					<option value="raw">{t('p2vImport.rawRecommended')}</option>
					<option value="qcow2">qcow2</option>
				</SelectInput>
			</Field>
			<Field label={t('p2vImport.firmwareLabel')} for="{uid}-firmware" help={t('p2vImport.firmwareHelp')} required>
				<SelectInput id="{uid}-firmware" bind:value={firmware} disabled={checking} required>
					<option value="" disabled>{t('p2vImport.firmwarePlaceholder')}</option>
					<option value="bios">BIOS (Legacy)</option>
					<option value="uefi">UEFI</option>
				</SelectInput>
			</Field>
		</div>
		<Field label={t('uploadModal.osDistro')} for="{uid}-distro">
			<TextInput id="{uid}-distro" bind:value={osDistro} placeholder={t('uploadModal.osDistroPlaceholder')} disabled={checking} />
		</Field>
		<Alert tone="warning">{t('p2vImport.privateNotice')}</Alert>
		<label class="flex items-start gap-2 text-sm text-ink-1">
			<input type="checkbox" bind:checked={confirmed} disabled={checking} class="mt-1 shrink-0" />
			<span>{t('p2vImport.confirm')}</span>
		</label>
		{#if formError}<Alert tone="danger">{formError}</Alert>{/if}
	</div>
</FormModal>
