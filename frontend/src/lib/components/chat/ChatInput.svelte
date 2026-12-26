<script lang="ts">
	import { tick, type Snippet } from 'svelte';
	import { t } from '$lib/i18n/ns/chat-panel';
	import { serviceCapabilities } from '$lib/stores/servicePermissions';
	import { managedSandboxTools, managedSandboxIssueMessage } from '$lib/stores/managedSandboxTools';
	import { t as mcpT } from '$lib/i18n/ns/mcp-gallery';
	import ManagedSandboxToolsPicker from './ManagedSandboxToolsPicker.svelte';
	import LumenPermissionNotice from './LumenPermissionNotice.svelte';
	import PersonalWorkspaceNotice from './PersonalWorkspaceNotice.svelte';
	import { personalWorkspace } from '$lib/stores/personalWorkspace';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import type { CloudToolsCatalogue, ContextState, ModelCapabilities } from '$lib/api/chatContracts';
	import { siteConfig } from '$lib/config/site';
	import { effortLabel, effortOptionsFor } from '$lib/api/chatEffort';
	import {
		completeChatAttachment,
		isChatDocumentMime,
		isChatImageMime,
		uploadChatAttachment,
		type ChatAttachment
	} from '$lib/api/chatAttachments';
	import { toast } from '$lib/stores/toast';
	import ModelCapabilityBadges from './ModelCapabilityBadges.svelte';
	import ComposerModelMenu from './ComposerModelMenu.svelte';
	import type { AvailableModel } from '$lib/api/chatTree';
	import type { ModelTier } from '$lib/api/modelTiers';
	import UsageRing from '$lib/components/ui/UsageRing.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import StatusChip from '$lib/components/ui/StatusChip.svelte';
	import ChatContextPanel from './ChatContextPanel.svelte';
	import type { ChatTokenUsage } from '$lib/api/chatTokenUsage';

	export type ComposerCommand = {
		id: string;
		name: string;
		description: string;
		disabled?: boolean;
		disabledReason?: string;
		onSelect: () => void;
	};

	interface Props {
		value: string;
		streaming?: boolean;
		disabled?: boolean;
		/** Block sending without disabling draft editing or attachment controls. */
		sendDisabled?: boolean;
		placeholder?: string;
		contextState?: ContextState | null;
		hasContextScope?: boolean;
		contextLoading?: boolean;
		contextPhase?: 'ready' | 'compacting' | 'compacted' | 'failed';
		contextCause?: 'automatic' | 'manual' | null;
		contextBeforeTokens?: number | null;
		contextAfterTokens?: number | null;
		contextError?: string | null;
		/** 대화 누적·최근 실행 토큰 사용량 — 컨텍스트 패널에 표시. */
		tokenUsage?: ChatTokenUsage | null;
		/** 현재 모델 능력 — effort 선택기·배지·첨부 게이팅. */
		modelCaps?: ModelCapabilities | null;
		/** Lumen `reasoning_none_supported` — true일 때만 effort "없음"을 노출. */
		reasoningNoneSupported?: boolean;
		/** 입력창 오른쪽 아래 모델·강도 메뉴. onSelectModel 이 있으면 강도 버튼 대신 이 메뉴를 쓴다. */
		modelLabel?: string;
		quickModels?: AvailableModel[];
		selectedModelId?: number | null;
		tierOptions?: { tier: ModelTier; primary: AvailableModel }[];
		selectedTier?: ModelTier | null;
		onSelectTier?: (tier: ModelTier) => void;
		modelLocked?: boolean;
		isModelSelectable?: (model: AvailableModel) => boolean;
		onSelectModel?: (model: AvailableModel) => void;
		onMoreModels?: () => void;
		searchEnabled?: boolean;
	/** 선택된 thinking effort(auto=provider 기본, none=명시적 비활성). */
	effort?: string | null;
		/** 첨부(bindable) — 업로드 진행/완료 아이템. 부모가 전송 시 refs 로 변환·초기화. */
		attachments?: ChatAttachment[];
		/** 대화별 tool/MCP 선택 — null=활성 전체(기본), 배열=해당 id 만. tool_call 지원 모델만 노출. */
		availableTools?: { id: number; name: string }[];
		availableMcp?: { id: number; name: string }[];
		/** Managed cloud tools are implicitly enabled, never custom integer IDs. */
		cloudTools?: CloudToolsCatalogue | null;
		selectedToolIds?: number[] | null;
		selectedMcpIds?: number[] | null;
		/** 스킬 선택 — opt-in(기본 미선택 [], 선택된 것만 주입). 모든 모델에서 사용 가능(프롬프트 주입). */
		availableSkills?: { id: number; name: string }[];
		selectedSkillIds?: number[];
		/** @ mention으로 바인딩할 수 있는 현재 프로젝트 에이전트. */
		availableAgents?: { id: number; name: string }[];
		onSelectAgent?: (agentId: number) => void;
		composerCommands?: ComposerCommand[];
		token?: string;
		projectId?: string;
		onSend: () => void;
		onStop: () => void;
		children?: Snippet;
	}
	let {
		value = $bindable(''),
		streaming = false,
		disabled = false,
		sendDisabled = false,
		contextState = null,
		hasContextScope = false,
		contextLoading = false,
		contextPhase = 'ready',
		contextCause = null,
		contextBeforeTokens = null,
		contextAfterTokens = null,
		contextError = null,
		tokenUsage = null,
		placeholder,
		modelCaps = null,
		reasoningNoneSupported = false,
		modelLabel = '',
		quickModels = [],
		selectedModelId = null,
		tierOptions = [],
		selectedTier = null,
		onSelectTier,
		modelLocked = false,
		isModelSelectable,
		onSelectModel,
		onMoreModels,
		searchEnabled = $bindable(false),
		effort = $bindable(null),
		attachments = $bindable([]),
		availableTools = [],
		availableMcp = [],
		cloudTools = null,
		selectedToolIds = $bindable(null),
		selectedMcpIds = $bindable(null),
		availableSkills = [],
		selectedSkillIds = $bindable([]),
		availableAgents = [],
		composerCommands = [],
		onSelectAgent,
		token,
		projectId,
		onSend,
		onStop,
		children
	}: Props = $props();
	const componentId = $props.id();
	const personalNoticeId = `${componentId}-personal-workspace`;
	const shownPlaceholder = $derived(placeholder ?? t('input.placeholder'));

	let contextInfoOpen = $state(false);
	let ta = $state<HTMLTextAreaElement | null>(null);
	let fileInput = $state<HTMLInputElement | null>(null);
	let effortOpen = $state(false);
	let plusOpen = $state(false);
	let plusTrigger = $state<HTMLButtonElement | null>(null);
	let plusMenu = $state<HTMLDivElement | null>(null);
	let plusPlacement = $state<'above' | 'below'>('above');

	async function enterPlusMenu(event: KeyboardEvent) {
		if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
		event.preventDefault();
		plusOpen = true;
		await tick();
		const items = plusMenu?.querySelectorAll<HTMLButtonElement>('button:not(:disabled):not([aria-disabled="true"])');
		(event.key === 'ArrowUp' ? items?.[items.length - 1] : items?.[0])?.focus();
	}

	function plusMenuKeydown(event: KeyboardEvent) {
		if (event.key === 'Escape') {
			event.preventDefault();
			event.stopPropagation();
			plusOpen = false;
			plusTrigger?.focus();
			return;
		}
		if (event.key === 'Tab') { plusOpen = false; return; }
		if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
		const items = Array.from(plusMenu?.querySelectorAll<HTMLButtonElement>('button:not(:disabled):not([aria-disabled="true"])') ?? []);
		if (!items.length) return;
		event.preventDefault();
		const current = items.indexOf(document.activeElement as HTMLButtonElement);
		const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
			: (current + (event.key === 'ArrowUp' ? -1 : 1) + items.length) % items.length;
		items[next].focus();
	}
	let dragOver = $state(false);
	const searchGate = $derived(modelCaps?.feature_gates?.web_search);
	const hasNativeSearch = $derived(Boolean(modelCaps?.web_search) && searchGate?.mode === 'native');
	const searchRequired = $derived(Boolean(modelCaps?.web_search_required));
	const searchAvailable = $derived($serviceCapabilities('lumen-tools_user') && searchGate?.available === true && searchGate?.pricing_available === true);
	const searchTitle = $derived(!searchAvailable
		? t('input.searchUnavailable')
		: searchRequired ? t('input.searchRequired') : t('input.searchDescription'));

	// The backend disables these gates when the scanned S3/ClamAV pipeline is unavailable.
	const canAttachImage = $derived(
		$serviceCapabilities('lumen-chat_user') && $serviceCapabilities('lumen-assets_editor') && Boolean(modelCaps?.vision) && (modelCaps?.feature_gates?.image_input?.available ?? true)
	);
	const canAttachDocument = $derived(
		$serviceCapabilities('lumen-chat_user') && $serviceCapabilities('lumen-assets_editor') && Boolean(modelCaps?.feature_gates?.document_input?.available)
	);
	const canAttach = $derived(canAttachImage || canAttachDocument);
	const canUseCloudTools = $derived(
		$siteConfig.services.mcp && $serviceCapabilities('lumen-tools_user') && Boolean(modelCaps?.tool_call) && cloudTools?.enabled === true && cloudTools.project_id === projectId
	);
	const canUseTools = $derived(
		$serviceCapabilities('lumen-tools_user') && Boolean(modelCaps?.tool_call) && (canUseCloudTools || availableTools.length + availableMcp.length > 0)
	);
	// 스킬은 프롬프트 주입이라 tool_call 없이도 사용 가능.
	const canUseSkills = $derived($serviceCapabilities('lumen-tools_user') && availableSkills.length > 0);
	// Selected names remain removable even after model support or authority is lost.
	const hasManagedSelection = $derived($managedSandboxTools.selected.length > 0);
	const showManagedTools = $derived(
		($managedSandboxTools.canSelect && Boolean(modelCaps?.tool_call)) ||
		hasManagedSelection || $managedSandboxTools.issue === 'invalid_saved' || $managedSandboxTools.issue === 'too_many'
	);
	const managedSelectionError = $derived.by(() => {
		const state = $managedSandboxTools;
		if (state.issue === 'invalid_saved' || state.issue === 'too_many') {
			return managedSandboxIssueMessage(state.issue);
		}
		if (!hasManagedSelection) return null;
		if (!$serviceCapabilities('lumen-tools_user')) return managedSandboxIssueMessage('permission');
		if (!modelCaps?.tool_call) return mcpT('selectionModelUnsupported');
		return state.issue ? managedSandboxIssueMessage(state.issue, state.unavailable) : null;
	});

	$effect(() => {
		if (!plusOpen || !plusTrigger || !plusMenu) return;
		// Selection warnings can change composer height without resizing the viewport.
		void $managedSandboxTools;
		void managedSelectionError;
		const trigger = plusTrigger;
		const menu = plusMenu;
		const composer = trigger.closest('.composer');
		const header = document.querySelector<HTMLElement>('.console-header');
		const viewport = window.visualViewport;
		let active = true;
		const updateBounds = () => {
			if (!active || !menu.isConnected || !trigger.isConnected) return;
			const anchor = trigger.getBoundingClientRect();
			const viewportTop = viewport?.offsetTop ?? 0;
			const viewportBottom = viewportTop + (viewport?.height ?? window.innerHeight);
			const topBoundary = Math.max(viewportTop, header?.getBoundingClientRect().bottom ?? 0);
			const style = getComputedStyle(menu);
			const above = Math.max(0, anchor.top - topBoundary - (parseFloat(style.marginBottom) || 0));
			const below = Math.max(0, viewportBottom - anchor.bottom - (parseFloat(style.marginTop) || 0));
			plusPlacement = below > above ? 'below' : 'above';
			menu.style.setProperty('--composer-menu-height', `${Math.floor(Math.max(above, below))}px`);
		};
		updateBounds();
		void tick().then(updateBounds);
		const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(updateBounds);
		observer?.observe(trigger);
		observer?.observe(menu);
		if (composer) observer?.observe(composer);
		if (header) observer?.observe(header);
		window.addEventListener('resize', updateBounds);
		window.addEventListener('scroll', updateBounds, true);
		viewport?.addEventListener('resize', updateBounds);
		viewport?.addEventListener('scroll', updateBounds);
		return () => {
			active = false;
			observer?.disconnect();
			window.removeEventListener('resize', updateBounds);
			window.removeEventListener('scroll', updateBounds, true);
			viewport?.removeEventListener('resize', updateBounds);
			viewport?.removeEventListener('scroll', updateBounds);
		};
	});
	const hasPlus = $derived(canAttach || canUseTools || canUseSkills || showManagedTools);

	type ComposerQuickAction = {
		kind: 'quick-action';
		id: string;
		name: string;
		description: string;
		disabled?: boolean;
		disabledReason?: string;
		onSelect: () => void;
	};
	type ComposerShortcut =
		| { kind: 'agent' | 'skill'; id: number; name: string }
		| ({ kind: 'command' } & ComposerCommand)
		| ComposerQuickAction;

	let shortcutMenu = $state<HTMLDivElement | null>(null);
	let activeShortcutIndex = $state(0);
	let dismissedShortcutValue = $state<string | null>(null);

	const attachmentUnavailableReason = $derived.by(() => {
		if (!modelCaps) return t('input.modelChecking');
		const imageGate = modelCaps.feature_gates?.image_input;
		const documentGate = modelCaps.feature_gates?.document_input;
		if (
			imageGate?.reason_code === 'asset_pipeline_unavailable' ||
			documentGate?.reason_code === 'asset_pipeline_unavailable'
		) {
			return t('input.attachmentPipelineUnavailable');
		}
		return t('input.attachmentUnsupported');
	});
	const plusTitle = $derived(hasPlus ? t('input.attachmentsAndTools') : attachmentUnavailableReason);
	const quickActions = $derived.by((): ComposerQuickAction[] => [
		{
			kind: 'quick-action',
			id: 'attach-file',
			name: t('input.attachFile'),
			description: canAttach ? t('input.attachFileDescription') : attachmentUnavailableReason,
			disabled: !canAttach,
			disabledReason: canAttach ? undefined : attachmentUnavailableReason,
			onSelect: () => fileInput?.click()
		},
		{
			kind: 'quick-action',
			id: 'features',
			name: t('input.toolsAndSkills'),
			description: t('input.toolsAndSkillsDescription'),
			disabled: !canUseTools && !canUseSkills && !showManagedTools,
			disabledReason: !canUseTools && !canUseSkills && !showManagedTools ? t('input.toolsAndSkillsUnavailable') : undefined,
			onSelect: () => (plusOpen = true)
		}
	]);
	const shortcutTrigger = $derived(value.match(/(?:^|\s)([@/])([^\n]*)$/));
	const composerShortcuts = $derived.by((): ComposerShortcut[] => {
		if (!shortcutTrigger || dismissedShortcutValue === value) return [];
		const [, prefix, query] = shortcutTrigger;
		const normalized = query.trim().toLocaleLowerCase();
		if (prefix === '@') {
			const actions = quickActions.filter((action) =>
				`${action.name} ${action.description}`.toLocaleLowerCase().includes(normalized)
			);
			const agents = ($serviceCapabilities('lumen-tools_user') ? availableAgents : [])
				.filter((agent) => agent.name.toLocaleLowerCase().includes(normalized))
				.map((agent) => ({ kind: 'agent' as const, id: agent.id, name: agent.name }));
			return [...actions, ...agents].slice(0, 7);
		}
		const commandShortcuts = composerCommands
			.filter((command) =>
				`${command.id} ${command.name} ${command.description}`
					.toLocaleLowerCase()
					.includes(normalized)
			)
			.slice(0, 7)
			.map((command) => ({ kind: 'command' as const, ...command }));
		const skillShortcuts = (canUseSkills ? availableSkills : [])
			.filter((skill) => skill.name.toLocaleLowerCase().includes(normalized))
			.slice(0, 5)
			.map((skill) => ({ kind: 'skill' as const, id: skill.id, name: skill.name }));
		return [...commandShortcuts, ...skillShortcuts];
	});
	const shortcutMenuLabel = $derived(
		shortcutTrigger?.[1] === '@' ? t('input.addSuggestions') : t('input.commandSuggestions')
	);
	const shortcutSignature = $derived(
		composerShortcuts.map((shortcut) => `${shortcut.kind}:${shortcut.id}`).join('|')
	);
	const shortcutsVisible = $derived(!streaming && composerShortcuts.length > 0);

	function shortcutDisabled(shortcut: ComposerShortcut): boolean {
		return (shortcut.kind === 'command' || shortcut.kind === 'quick-action') && Boolean(shortcut.disabled);
	}
	function firstEnabledShortcut(): number {
		const index = composerShortcuts.findIndex((shortcut) => !shortcutDisabled(shortcut));
		return index === -1 ? 0 : index;
	}
	$effect(() => {
		void shortcutSignature;
		activeShortcutIndex = firstEnabledShortcut();
	});

	async function scrollActiveShortcut() {
		await tick();
		const active = shortcutMenu?.querySelector<HTMLElement>(
			`[data-shortcut-index="${activeShortcutIndex}"]`
		);
		active?.scrollIntoView?.({ block: 'nearest' });
	}
	function moveShortcut(direction: -1 | 1) {
		const enabled = composerShortcuts
			.map((shortcut, index) => ({ shortcut, index }))
			.filter(({ shortcut }) => !shortcutDisabled(shortcut))
			.map(({ index }) => index);
		if (enabled.length === 0) return;
		const position = enabled.indexOf(activeShortcutIndex);
		const next = position === -1 ? 0 : (position + direction + enabled.length) % enabled.length;
		activeShortcutIndex = enabled[next];
		void scrollActiveShortcut();
	}
	function clearShortcutTrigger() {
		value = value.replace(/(^|\s)[@/][^\n]*$/, '$1');
	}
	async function applyShortcut(shortcut: ComposerShortcut) {
		if (shortcutDisabled(shortcut)) return;
		if (shortcut.kind === 'command' || shortcut.kind === 'quick-action') {
			clearShortcutTrigger();
			ta?.focus();
			await tick();
			shortcut.onSelect();
			return;
		}
		if (shortcut.kind === 'agent') {
			onSelectAgent?.(shortcut.id);
		} else if (!selectedSkillIds.includes(shortcut.id)) {
			selectedSkillIds = [...selectedSkillIds, shortcut.id];
		}
		clearShortcutTrigger();
		ta?.focus();
	}
	function autocompleteShortcut(shortcut: ComposerShortcut) {
		if (shortcut.kind !== 'command' || shortcut.disabled) {
			void applyShortcut(shortcut);
			return;
		}
		value = value.replace(/(^|\s)\/[^\n]*$/, `$1/${shortcut.name} `);
		ta?.focus();
	}
	async function executeTypedCommand(): Promise<boolean> {
		const typed = value.trim().match(/^\/(.+)$/)?.[1]?.trim().toLocaleLowerCase();
		if (!typed) return false;
		const command = composerCommands.find(
			(candidate) =>
				candidate.name.toLocaleLowerCase() === typed || candidate.id.toLocaleLowerCase() === typed
		);
		if (!command) return false;
		if (command.disabled) return true;
		clearShortcutTrigger();
		await tick();
		command.onSelect();
		return true;
	}

	function isOn(id: number, selected: number[] | null): boolean {
		return selected === null ? true : selected.includes(id);
	}
	function toggleTool(id: number) {
		if (!canUseTools) return;
		const cur = selectedToolIds ?? availableTools.map((tool) => tool.id);
		selectedToolIds = cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id];
	}
	function toggleMcp(id: number) {
		if (!canUseTools) return;
		const cur = selectedMcpIds ?? availableMcp.map((m) => m.id);
		selectedMcpIds = cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id];
	}
	// 스킬은 opt-in — 빈 목록에서 시작해 선택 시 추가.
	function toggleSkill(id: number) {
		if (!canUseSkills) return;
		selectedSkillIds = selectedSkillIds.includes(id)
			? selectedSkillIds.filter((x) => x !== id)
			: [...selectedSkillIds, id];
	}

	async function addFiles(files: FileList | File[]) {
		if (disabled || !canAttach) return;
		for (const file of Array.from(files)) {
			const image = isChatImageMime(file.type);
			const document = isChatDocumentMime(file.type);
			if ((!image && !document) || (image && !canAttachImage) || (document && !canAttachDocument)) {
				toast.error(t('input.unsupportedAttachment'));
				continue;
			}
			const item: ChatAttachment = {
				mime: file.type,
				name: file.name || (document ? 'document.pdf' : 'image'),
				previewUrl: image ? URL.createObjectURL(file) : undefined,
				status: 'uploading'
			};
			attachments.push(item);
			const pending = attachments.at(-1)!;
			try {
				const ref = await uploadChatAttachment(file, { token, projectId });
				if (!isChatImageMime(ref.mime_type) && !isChatDocumentMime(ref.mime_type)) {
					throw new Error(t('input.uploadTypeUnconfirmed'));
				}
				attachments = attachments.map((attachment) =>
					attachment === pending ? completeChatAttachment(attachment, ref) : attachment
				);
			} catch (e) {
				pending.status = 'error';
				attachments = attachments.filter((attachment) => attachment !== pending);
				if (pending.previewUrl) URL.revokeObjectURL(pending.previewUrl);
				toast.error(e instanceof Error ? e.message : t('input.uploadFailed'));
			}
		}
	}
	function removeAttachment(item: ChatAttachment) {
		attachments = attachments.filter((a) => a !== item);
		if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
	}
	function onFilePick(e: Event) {
		const input = e.currentTarget as HTMLInputElement;
		if (input.files?.length) void addFiles(input.files);
		input.value = '';
		plusOpen = false;
	}
	function onDrop(e: DragEvent) {
		e.preventDefault();
		dragOver = false;
		if (e.dataTransfer?.files?.length) void addFiles(e.dataTransfer.files);
	}

	const effortOptions = $derived(effortOptionsFor(modelCaps, reasoningNoneSupported));
	const showEffort = $derived(effortOptions.length > 0);

	// 내용에 맞춰 높이 자동 조절(최대 12rem)
	function autoGrow() {
		const el = ta;
		if (!el || el.clientWidth === 0) return;
		el.style.height = 'auto';
		el.style.height = `${Math.min(el.scrollHeight, 192)}px`;
	}
	$effect(() => {
		void value;
		autoGrow();
	});
	$effect(() => {
		const el = ta;
		if (!el || typeof ResizeObserver === 'undefined') return;
		let width = 0;
		const observer = new ResizeObserver(([entry]) => {
			if (entry.contentRect.width === width) return;
			width = entry.contentRect.width;
			if (width > 0) autoGrow();
		});
		observer.observe(el);
		return () => observer.disconnect();
	});

	async function onKeydown(e: KeyboardEvent) {
		if (shortcutsVisible) {
			if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
				e.preventDefault();
				moveShortcut(e.key === 'ArrowDown' ? 1 : -1);
				return;
			}
			if (e.key === 'Tab') {
				e.preventDefault();
				autocompleteShortcut(composerShortcuts[activeShortcutIndex] ?? composerShortcuts[0]);
				return;
			}
			if (e.key === 'Escape') {
				e.preventDefault();
				dismissedShortcutValue = value;
				return;
			}
			if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
				e.preventDefault();
				await applyShortcut(composerShortcuts[activeShortcutIndex] ?? composerShortcuts[0]);
				return;
			}
		}
		if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
			e.preventDefault();
			if (!streaming && (await executeTypedCommand())) return;
			if (canSend) onSend();
		}
	}
	function chooseEffort(v: string) {
		effort = v;
		effortOpen = false;
	}

	// The Personal domain has no credit pool; Lumen still decides admission for every other scope.
	const canSend = $derived(!$personalWorkspace && $serviceCapabilities('lumen-chat_user') && (!searchRequired || $serviceCapabilities('lumen-tools_user')) && !disabled && !sendDisabled && !streaming && !$managedSandboxTools.preparing && !managedSelectionError && value.trim().length > 0);

	const format = $derived(new Intl.NumberFormat(intlLocale()));
	const knownContext = $derived(
		hasContextScope &&
			!contextError &&
			contextState !== null &&
			contextState.measurement !== 'unknown' &&
			contextState.input_budget !== null &&
			contextState.input_tokens !== null &&
			contextState.utilization !== null
			&& contextState.breakdown?.complete !== false
	);
	const contextBusy = $derived(contextPhase === 'compacting' || (contextLoading && !knownContext));
	const contextPercent = $derived(
		Math.max(0, Math.round((contextState?.utilization ?? 0) * 100))
	);
	const contextRingPercent = $derived(Math.min(100, contextPercent));
	const contextRemaining = $derived(
		knownContext ? Math.max(0, contextState!.input_budget! - contextState!.input_tokens!) : null
	);
	const contextMeasurementLabel = $derived(
		contextState?.reason_code === 'token_counter_failed'
			? t('input.contextEstimateCounterFailed')
			: contextState?.measurement === 'estimated'
				? t('input.contextEstimate')
				: t('input.contextTokenCount')
	);
	const contextValues = $derived({
		measurement: contextMeasurementLabel,
		used: format.format(contextState?.input_tokens ?? 0),
		budget: format.format(contextState?.input_budget ?? 0),
		remaining: format.format(contextRemaining ?? 0),
		percent: Math.round((contextState?.utilization ?? 0) * 100)
	});
	const contextValueText = $derived(
		knownContext
			? t('input.contextValue', contextValues)
			: t('input.contextLimitUnavailable')
	);
	const contextDetail = $derived.by(() => {
		if (knownContext) {
			if (contextState?.reason_code === 'token_counter_failed') {
				return t('input.contextCounterFailedDetail', contextValues);
			}
			if (contextState?.measurement === 'estimated') {
				return t('input.contextEstimatedDetail', contextValues);
			}
			return t('input.contextMeasuredDetail', contextValues);
		}
		if (contextError) return contextError;
		if (contextState?.breakdown?.complete === false) return t('input.contextIncompleteDetail');
		switch (contextState?.reason_code) {
			case 'context_window_unknown':
				return t('input.contextWindowUnknownDetail');
			case 'token_count_unavailable':
				return t('input.contextCountUnavailableDetail');
			case 'invalid_budget':
				return t('input.contextInvalidBudgetDetail');
			case 'context_request_invalid':
				return t('input.contextInvalidRequestDetail');
			default:
				return t('input.contextUnavailableDetail');
		}
	});
	function toggleContextDetails(event: MouseEvent) {
		(event.currentTarget as HTMLButtonElement).focus();
		contextInfoOpen = !contextInfoOpen;
	}
	$effect(() => {
		if (contextLoading || contextPhase === 'compacting') contextInfoOpen = false;
	});
	const contextStatus = $derived.by(() => {
		if (contextPhase === 'compacting') {
			return contextCause === 'automatic' ? t('input.contextAutoCompacting') : t('input.contextCompacting');
		}
		if (contextPhase === 'compacted' && contextBeforeTokens !== null && contextAfterTokens !== null) {
			return t('input.contextCompacted', { before: format.format(contextBeforeTokens), after: format.format(contextAfterTokens) });
		}
		if (contextError) return t('input.contextLoadFailed');
		if (contextState?.breakdown?.complete === false) return t('input.contextIncomplete');
		if (knownContext) return t('input.contextPercent', { percent: contextPercent });
		if (contextLoading) return t('input.contextChecking');
		return t('input.contextUnavailable');
	});
</script>


<div class="composer" data-bottom-bar>
	<LumenPermissionNotice leaves={['lumen-chat_user', 'lumen-tools_user', 'lumen-assets_editor']} />
	<PersonalWorkspaceNotice id={personalNoticeId} />
	<input
		bind:this={fileInput}
		type="file"
		accept={canAttachImage ? 'image/jpeg,image/png,image/webp,application/pdf' : 'application/pdf'}
		multiple
		hidden
		onchange={onFilePick}
	/>
	{#if shortcutsVisible}
		<div
			class="shortcut-menu"
			id="chat-composer-shortcuts"
			bind:this={shortcutMenu}
			role="listbox"
			aria-label={shortcutMenuLabel}
		>
			{#each composerShortcuts as shortcut, index (shortcut.kind + shortcut.id)}
				<button
					type="button"
					id={`chat-composer-shortcut-${index}`}
					data-shortcut-index={index}
					role="option"
					aria-selected={index === activeShortcutIndex}
					class="shortcut-option"
					class:active={index === activeShortcutIndex}
					disabled={shortcutDisabled(shortcut)}
					title={shortcut.kind === 'command' || shortcut.kind === 'quick-action' ? shortcut.disabledReason : undefined}
					onpointerenter={() => (activeShortcutIndex = index)}
					onclick={() => applyShortcut(shortcut)}
				>
					<span class="shortcut-prefix">{shortcut.kind === 'command' || shortcut.kind === 'skill' ? '/' : '@'}</span>
					<span class="shortcut-copy">
						<span class="shortcut-name">{shortcut.name}</span>
						{#if shortcut.kind === 'command' || shortcut.kind === 'quick-action'}
							<span class="shortcut-description">{shortcut.description}</span>
						{/if}
					</span>
					<span class="shortcut-kind">
						{#if shortcut.kind === 'command' || shortcut.kind === 'quick-action'}
							{shortcut.disabled ? (shortcut.disabledReason ?? t('input.unavailable')) : shortcut.kind === 'command' ? t('input.command') : t('input.add')}
						{:else}
							{shortcut.kind === 'agent' ? t('input.agent') : t('input.skill')}
						{/if}
					</span>
				</button>
			{/each}
		</div>
	{/if}
	<div
		class="input-wrap"
		class:drag-over={dragOver}
		class:disabled={disabled && !streaming}
		 role="group"
		ondragover={(e) => {
			if (canAttach) {
				e.preventDefault();
				dragOver = true;
			}
		}}
		ondragleave={() => (dragOver = false)}
		ondrop={onDrop}
	>
		{#if attachments.length}
			<div class="chips">
				{#each attachments as a (a.previewUrl ?? a.assetId ?? a.name)}
					<div class="attachment-chip" aria-busy={a.status === 'uploading'}>
						<div class="chip" class:uploading={a.status === 'uploading'}>
							{#if a.previewUrl}
								<img src={a.previewUrl} alt={a.name} />
							{:else}
								<span class="chip-name">{a.name}</span>
							{/if}
							<button type="button" class="chip-x" title={t('input.remove')} aria-label={t('input.removeAttachment')} onclick={() => removeAttachment(a)}>
								<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M18 6L6 18M6 6l12 12" stroke-linecap="round" /></svg>
							</button>
						</div>
						{#if a.status === 'uploading'}
							<LoadingState variant="inline" label={t('input.uploading')} />
						{/if}
					</div>
				{/each}
			</div>
		{/if}

		<textarea
			bind:this={ta}
			bind:value
			placeholder={shownPlaceholder}
			rows="1"
			disabled={disabled && !streaming}
			aria-controls={shortcutsVisible ? 'chat-composer-shortcuts' : undefined}
			aria-activedescendant={shortcutsVisible ? `chat-composer-shortcut-${activeShortcutIndex}` : undefined}
			onkeydown={onKeydown}
			oninput={() => {
				dismissedShortcutValue = null;
				autoGrow();
			}}
		></textarea>

		<div class="toolbar" class:with-model-menu={Boolean(onSelectModel)}>
			<div class="tb-left">
				<div class="plus" title={!hasPlus ? attachmentUnavailableReason : undefined}>
					<button
						type="button"
						bind:this={plusTrigger}
						onkeydown={enterPlusMenu}
						class="tool-shell"
						disabled={!hasPlus || streaming}
						title={plusTitle}
						aria-label={t('input.add')}
						aria-haspopup="menu"
						aria-expanded={plusOpen}
						onclick={() => (plusOpen = !plusOpen)}
					>
						<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" aria-hidden="true"><path d="M12 5v14M5 12h14" stroke-linecap="round" /></svg>
					</button>
					{#if plusOpen}
						<div class="scrim" role="button" tabindex="-1" aria-label={t('input.close')} onclick={() => (plusOpen = false)} onkeydown={(e) => e.key === 'Escape' && (plusOpen = false)}></div>
						<div class="plus-menu" data-placement={plusPlacement} role="menu" tabindex="-1" bind:this={plusMenu} onkeydown={plusMenuKeydown}>
							{#if canAttach}
								<button type="button" class="plus-opt" role="menuitem" onclick={() => fileInput?.click()}>
									<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z" /><circle cx="12" cy="12" r="2.6" /></svg>
									<span class="plus-opt-copy">
										<span class="plus-opt-name">{t('input.attachFile')}</span>
										<span class="plus-opt-description">{t('input.attachFileStorage')}</span>
									</span>
								</button>
							{/if}
							{#if canUseTools}
								{#if canAttach}<div class="plus-sep"></div>{/if}
								<div class="plus-head">{t('input.tools')}</div>
								{#if canUseCloudTools && cloudTools}
									<div class="plus-opt cloud-tool" role="menuitem" aria-disabled="true" aria-label={t('input.cloudTools')}>
										<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M6 18h12a4 4 0 0 0 0-8 6 6 0 0 0-11.5-2A5 5 0 0 0 6 18z" /></svg>
										<div class="plus-opt-copy">
											<span class="plus-opt-name">{t('input.cloudTools')}</span>
											<span class="plus-opt-description">{t('input.cloudBuiltin')}</span>
											<StatusChip status={cloudTools.access_level} />
											<span class="plus-opt-description">{cloudTools.source === 'lumen' ? t('input.cloudDefault') : t('input.cloudSelected')}</span>
											{#if cloudTools.selection_name}<span class="plus-opt-description">{cloudTools.selection_name}</span>{/if}
											<span class="plus-opt-description">{t('input.cloudProjects', { projects: cloudTools.allowed_projects.map((project) => `${project.name || project.id} (${project.id})`).join(', ') })}</span>
											<span class="plus-opt-description">{t('input.cloudAutomatic')}</span>
										</div>
									</div>
									{#if availableTools.length || availableMcp.length}<div class="plus-sep"></div>{/if}
								{/if}
								{#each availableTools as tool (tool.id)}
									<button type="button" class="plus-opt toggle" role="menuitemcheckbox" aria-checked={isOn(tool.id, selectedToolIds)} onclick={() => toggleTool(tool.id)}>
										<span class="check" class:on={isOn(tool.id, selectedToolIds)}>
											{#if isOn(tool.id, selectedToolIds)}<svg viewBox="0 0 24 24" width="11" height="11" fill="none" stroke="currentColor" stroke-width="3"><path d="M20 6L9 17l-5-5" stroke-linecap="round" stroke-linejoin="round" /></svg>{/if}
										</span>
										<span class="tool-name truncate">{tool.name}</span>
									</button>
								{/each}
								{#if availableMcp.length}<div class="plus-head">MCP</div>{/if}
								{#each availableMcp as m (m.id)}
									<button type="button" class="plus-opt toggle" role="menuitemcheckbox" aria-checked={isOn(m.id, selectedMcpIds)} onclick={() => toggleMcp(m.id)}>
										<span class="check" class:on={isOn(m.id, selectedMcpIds)}>
											{#if isOn(m.id, selectedMcpIds)}<svg viewBox="0 0 24 24" width="11" height="11" fill="none" stroke="currentColor" stroke-width="3"><path d="M20 6L9 17l-5-5" stroke-linecap="round" stroke-linejoin="round" /></svg>{/if}
										</span>
										<span class="tool-name truncate">{m.name}</span>
									</button>
								{/each}
							{/if}
							{#if showManagedTools}
								{#if canAttach || canUseTools}<div class="plus-sep"></div>{/if}
								<ManagedSandboxToolsPicker menu />
							{/if}
							{#if canUseSkills}
								{#if canAttach || canUseTools}<div class="plus-sep"></div>{/if}
								<div class="plus-head">{t('input.skills')}</div>
								{#each availableSkills as s (s.id)}
									<button type="button" class="plus-opt toggle" role="menuitemcheckbox" aria-checked={selectedSkillIds.includes(s.id)} onclick={() => toggleSkill(s.id)}>
										<span class="check" class:on={selectedSkillIds.includes(s.id)}>
											{#if selectedSkillIds.includes(s.id)}<svg viewBox="0 0 24 24" width="11" height="11" fill="none" stroke="currentColor" stroke-width="3"><path d="M20 6L9 17l-5-5" stroke-linecap="round" stroke-linejoin="round" /></svg>{/if}
										</span>
										<span class="tool-name truncate">{s.name}</span>
									</button>
								{/each}
							{/if}
						</div>
					{/if}
				</div>
				{#if hasNativeSearch}
					<Button
						variant={searchEnabled || searchRequired ? 'secondary' : 'ghost'}
						size="sm"
						class="composer-search min-h-11 md:min-h-8"
						ariaLabel={t('input.searchAria')}
						ariaPressed={searchEnabled || searchRequired}
						disabled={disabled || streaming || searchRequired || !searchAvailable}
						title={searchTitle}
						onclick={() => (searchEnabled = !searchEnabled)}
					>
						<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="M21 21l-4.35-4.35" stroke-linecap="round" /></svg>
						{searchRequired ? t('input.searchDefault') : t('input.search')}
					</Button>
				{/if}
				<ModelCapabilityBadges caps={modelCaps} size="sm" hideSearch={hasNativeSearch} />
			</div>

			<div class="tb-right">
				{#if hasContextScope}
					<div
						class="context-status"
						class:compacting={contextPhase === 'compacting'}
						role="status"
						aria-live="polite"
						aria-atomic="true"
					>
						{#if contextBusy}
							<LoadingState variant="inline" label={contextStatus} />
						{:else if knownContext}
							<button
								type="button"
								class="context-meter"
								aria-label={t('input.contextDetails')}
								aria-controls="chat-context-detail"
								aria-expanded={contextInfoOpen}
								aria-haspopup="dialog"
								onclick={toggleContextDetails}
							>
								<UsageRing
									percent={contextRingPercent}
									thresholds={{ warning: 70, danger: 80 }}
									label={t('input.contextUsage')}
									valueText={contextValueText}
								/>
							</button>
						{:else}
							<button
								type="button"
								class="context-unavailable"
								aria-label={t('input.contextUnavailableReason')}
								aria-controls="chat-context-detail"
								aria-expanded={contextInfoOpen}
								aria-haspopup="dialog"
								onclick={toggleContextDetails}
							><span class="context-reason-icon">?</span></button>
						{/if}
						{#if !contextBusy}
							<span class="context-status-text">{contextStatus}</span>
						{/if}
					</div>
				{/if}

				{#if onSelectModel}
					<ComposerModelMenu
						label={modelLabel}
						models={quickModels}
						selectedId={selectedModelId}
						tiers={tierOptions}
						{selectedTier}
						{onSelectTier}
						{effort}
						{effortOptions}
						{modelLocked}
						{streaming}
						isSelectable={isModelSelectable}
						{onSelectModel}
						onEffort={(value) => (effort = value)}
						onMoreModels={() => onMoreModels?.()}
					/>
				{:else if showEffort}
					<div class="effort">
						<button
							type="button"
							class="effort-btn"
							class:on={effort !== 'auto'}
							onclick={() => (effortOpen = !effortOpen)}
							aria-haspopup="listbox"
							aria-expanded={effortOpen}
							title={t('input.reasoningEffort')}
						>
							<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M9.5 21h5M12 3a6 6 0 0 1 4 10.5c-.6.6-1 1.4-1 2.2V17H9v-1.3c0-.8-.4-1.6-1-2.2A6 6 0 0 1 12 3z" stroke-linecap="round" stroke-linejoin="round" /></svg>
							<span>{effortLabel(effort ?? 'auto')}</span>
						</button>
						{#if effortOpen}
							<div class="scrim" role="button" tabindex="-1" aria-label={t('input.close')} onclick={() => (effortOpen = false)} onkeydown={(e) => e.key === 'Escape' && (effortOpen = false)}></div>
							<div class="effort-menu" role="listbox">
								<div class="effort-head">{t('input.reasoningEffort')}</div>
								{#each effortOptions as v (v)}
									<button type="button" class="effort-opt" class:sel={effort === v} role="option" aria-selected={effort === v} onclick={() => chooseEffort(v)}>{effortLabel(v)}</button>
								{/each}
							</div>
						{/if}
					</div>
				{/if}

				{#if streaming}
					<LoadingState variant="inline" label={t('sidebar.generatingResponse')} />
					<button type="button" class="send stop" onclick={onStop} title={t('input.stopGeneration')} aria-label={t('input.stopGeneration')}>
						<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><rect x="7" y="7" width="10" height="10" rx="1.5" /></svg>
					</button>
				{:else}
					<button type="button" class="send" disabled={!canSend} onclick={() => { if (canSend) onSend(); }} title={t('input.send')} aria-label={t('input.send')} aria-describedby={$personalWorkspace ? personalNoticeId : undefined}>
						<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 19V5M5 12l7-7 7 7" stroke-linecap="round" stroke-linejoin="round" /></svg>
					</button>
				{/if}
			</div>
		</div>
		{#if managedSelectionError}
			<p role="alert">{managedSelectionError}</p>
		{/if}
	</div>
	{#if children}
		<div class="composer-footer">{@render children()}</div>
	{/if}
	<p class="hint">{t('input.disclaimer')}</p>
</div>

{#if contextInfoOpen}
	<ChatContextPanel state={contextError ? null : contextState} explanation={contextDetail} usage={tokenUsage} onClose={() => (contextInfoOpen = false)} />
{/if}

<style>
	.composer {
		padding: 0.75rem 1rem 0.9rem;
	}
	.input-wrap {
		display: flex;
		flex-direction: column;
		gap: 0.4rem;
		padding: 0.6rem 0.7rem 0.55rem;
		border-radius: 1rem;
		border: 1px solid var(--color-line);
		background: var(--color-surface-base);
		transition: border-color 0.15s, box-shadow 0.15s;
		box-shadow: 0 14px 32px color-mix(in oklab, var(--color-ink-0) 10%, transparent);
	}
	.toolbar {
		display: flex;
		flex-wrap: wrap;
		min-width: 0;
		align-items: center;
		justify-content: space-between;
		gap: 0.5rem;
	}
	.input-wrap:focus-within {
		border-color: var(--color-accent);
		box-shadow: var(--focus-ring), 0 14px 32px color-mix(in oklab, var(--color-ink-0) 10%, transparent);
	}
	/* Outrank layout.css's :root.light textarea rule without !important. */
	.composer .input-wrap textarea {
		resize: none;
		border: none;
		outline: none;
		background: transparent;
		color: var(--color-ink-0);
		font-size: 0.9rem;
		line-height: 1.5;
		max-height: 12rem;
		padding: 0.15rem 0.2rem;
	}
	.composer .input-wrap textarea::placeholder {
		color: var(--color-ink-2);
		opacity: 1;
	}
	.composer .input-wrap textarea:disabled {
		color: var(--color-ink-2);
		-webkit-text-fill-color: currentColor;
		opacity: 1;
		cursor: not-allowed;
	}
	.shortcut-menu {
		display: flex;
		flex-direction: column;
		gap: 0.1rem;
		max-height: min(18rem, 42dvh);
		overflow-y: auto;
		margin: 0 0 0.4rem;
		padding: 0.3rem;
		border: 1px solid var(--color-line);
		border-radius: 0.6rem;
		background: var(--color-surface-sunken);
	}
	.shortcut-option {
		display: grid;
		grid-template-columns: 1.1rem minmax(0, 1fr) auto;
		align-items: center;
		gap: 0.35rem;
		width: 100%;
		padding: 0.42rem 0.48rem;
		border: none;
		border-radius: 0.42rem;
		background: transparent;
		color: var(--color-ink-1);
		cursor: pointer;
		font-size: 0.78rem;
		text-align: left;
	}
	.shortcut-option:hover,
	.shortcut-option:focus-visible,
	.shortcut-option.active {
		background: var(--color-surface-raised);
	}
	.shortcut-prefix {
		color: var(--color-accent);
		font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
		font-weight: 700;
	}
	.shortcut-copy {
		display: flex;
		min-width: 0;
		flex-direction: column;
		gap: 0.08rem;
	}
	.shortcut-name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.shortcut-description {
		overflow: hidden;
		color: var(--color-ink-2);
		font-size: 0.6875rem;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.shortcut-kind {
		max-width: 8rem;
		overflow: hidden;
		color: var(--color-ink-2);
		font-size: 0.6875rem;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.shortcut-option:disabled {
		cursor: not-allowed;
		opacity: 0.58;
	}
	.shortcut-option:disabled:hover,
	.shortcut-option:disabled.active {
		background: transparent;
	}
	.context-status {
		position: relative;
		display: inline-flex;
		align-items: center;
		gap: 0.32rem;
		min-width: 0;
		color: var(--color-ink-2);
		font-size: 0.75rem;
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
	.context-status.compacting { color: var(--color-accent); }
	.context-status-text {
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.context-reason-icon {
		display: inline-flex;
		width: 1.125rem;
		height: 1.125rem;
		flex: 0 0 auto;
		align-items: center;
		justify-content: center;
	}
	.context-meter,
	.context-unavailable {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 2.75rem;
		height: 2.75rem;
		flex: 0 0 auto;
		padding: 0;
		border: none;
		border-radius: 50%;
		background: transparent;
		cursor: pointer;
	}
	.context-meter:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}
	.context-reason-icon {
		padding: 0;
		border: 1px solid var(--color-line-2);
		border-radius: 50%;
		background: transparent;
		color: var(--color-ink-2);
		font-size: 0.7rem;
		font-weight: 700;
		cursor: pointer;
	}
	.context-unavailable:hover .context-reason-icon {
		border-color: var(--color-line-2);
		color: var(--color-ink-1);
	}
	.context-unavailable:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}
	.tb-left {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.4rem;
		min-width: 0;
		overflow: visible;
	}
	.tb-left :global(.badges) {
		flex-shrink: 0;
	}
	.tb-right {
		display: flex;
		flex-wrap: wrap;
		min-width: 0;
		max-width: 100%;
		align-items: center;
		gap: 0.4rem;
		flex-shrink: 1;
		margin-left: auto;
	}
	.input-wrap.drag-over {
		border-color: var(--color-accent);
		box-shadow: var(--focus-ring);
	}
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 0.4rem;
		padding: 0.15rem 0.2rem 0;
	}
	.attachment-chip {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.25rem;
		max-width: 100%;
	}
	.chip {
		position: relative;
		width: 3.2rem;
		height: 3.2rem;
		border-radius: 0.5rem;
		overflow: hidden;
		border: 1px solid var(--color-line);
		background: var(--color-surface-sunken);
		color: var(--color-ink-1);
	}
	.chip img {
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.chip.uploading img {
		opacity: 0.5;
	}
	.chip-x {
		position: absolute;
		top: 0.1rem;
		right: 0.1rem;
		width: 1.1rem;
		height: 1.1rem;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border: none;
		border-radius: 50%;
		background: color-mix(in oklab, var(--color-ink-0) 55%, transparent);
		color: var(--color-action-on-accent);
		cursor: pointer;
	}
	.plus {
		position: relative;
		flex-shrink: 0;
	}
	.tool-shell {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 1.9rem;
		height: 1.9rem;
		border-radius: 0.55rem;
		border: 1px solid var(--color-line);
		background: transparent;
		color: var(--color-ink-2);
		cursor: pointer;
		transition: background 0.12s, color 0.12s, border-color 0.12s;
	}
	.tool-shell:hover:not(:disabled) {
		color: var(--color-ink-0);
		border-color: var(--color-line-2);
		background: var(--color-surface-sunken);
	}
	.tool-shell:disabled {
		color: var(--color-ink-3);
		cursor: not-allowed;
		opacity: 0.5;
	}
	.scrim {
		position: fixed;
		inset: 0;
		z-index: 20;
		border: none;
		background: transparent;
	}
	.plus-menu {
		position: absolute;
		bottom: 100%;
		margin-block: 0.35rem;
		left: 0;
		z-index: 21;
		min-width: min(18rem, calc(100vw - 2rem));
		max-width: min(24rem, calc(100vw - 2rem));
		box-sizing: border-box;
		max-height: min(28rem, var(--composer-menu-height, 60dvh));
		overflow-y: auto;
		background: var(--color-surface-raised);
		border: 1px solid var(--color-line);
		border-radius: 0.6rem;
		box-shadow: 0 10px 28px color-mix(in oklab, var(--color-ink-0) 20%, transparent);
		padding: 0.3rem;
	}
	.plus-menu[data-placement='below'] {
		top: 100%;
		bottom: auto;
	}
	.cloud-tool { cursor: default; }
	.cloud-tool .plus-opt-description { font-size: 0.75rem; overflow-wrap: anywhere; }
	.cloud-tool > svg { flex-shrink: 0; margin-top: 0.2rem; }
	.composer-footer {
		width: 95%;
		margin: -1px auto 0;
	}
	.plus-opt {
		display: flex;
		align-items: flex-start;
		gap: 0.5rem;
		width: 100%;
		padding: 0.45rem 0.55rem;
		border: none;
		border-radius: 0.45rem;
		background: transparent;
		color: var(--color-ink-1);
		font-size: 0.82rem;
		cursor: pointer;
		text-align: left;
	}
	.plus-opt-copy {
		display: flex;
		min-width: 0;
		flex-direction: column;
		gap: 0.1rem;
	}
	.plus-opt-name {
		font-weight: 600;
	}
	.plus-opt-description {
		color: var(--color-ink-2);
		font-size: 0.7rem;
		line-height: 1.35;
	}
	.plus-opt:hover {
		background: var(--color-surface-sunken);
		color: var(--color-ink-0);
	}
	.plus-sep {
		height: 1px;
		margin: 0.25rem 0.2rem;
		background: var(--color-line);
	}
	.plus-head {
		padding: 0.35rem 0.55rem 0.2rem;
		font-size: 0.6875rem;
		font-weight: 700;
		text-transform: uppercase;
		letter-spacing: 0.03em;
		color: var(--color-ink-2);
	}
	.plus-opt.toggle {
		gap: 0.45rem;
	}
	.check {
		flex-shrink: 0;
		width: 1rem;
		height: 1rem;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border-radius: 0.28rem;
		border: 1px solid var(--color-line-2);
		color: var(--color-action-on-accent);
	}
	.check.on {
		background: var(--color-accent);
		border-color: var(--color-accent);
	}
	.tool-name {
		flex: 1;
		min-width: 0;
	}
	.truncate {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.effort {
		position: relative;
	}
	.effort-btn {
		display: inline-flex;
		align-items: center;
		gap: 0.28rem;
		padding: 0.32rem 0.6rem;
		border-radius: 0.55rem;
		border: 1px solid var(--color-line);
		background: var(--color-surface-sunken);
		color: var(--color-ink-2);
		font-size: 0.74rem;
		font-weight: 600;
		cursor: pointer;
		white-space: nowrap;
	}
	.effort-btn:hover {
		color: var(--color-ink-0);
		border-color: var(--color-line-2);
	}
	.effort-btn.on {
		color: color-mix(in oklab, var(--color-warm) 70%, var(--color-ink-1));
		border-color: color-mix(in oklab, var(--color-warm) 40%, var(--color-line));
	}
	.scrim {
		position: fixed;
		inset: 0;
		z-index: 20;
		border: none;
		background: transparent;
	}
	.effort-menu {
		position: absolute;
		bottom: calc(100% + 0.3rem);
		right: 0;
		z-index: 21;
		min-width: 8rem;
		background: var(--color-surface-raised);
		border: 1px solid var(--color-line);
		border-radius: 0.6rem;
		box-shadow: 0 10px 28px color-mix(in oklab, var(--color-ink-0) 20%, transparent);
		padding: 0.3rem;
		display: flex;
		flex-direction: column;
		gap: 0.08rem;
	}
	.effort-head {
		padding: 0.3rem 0.55rem;
		font-size: 0.6875rem;
		font-weight: 700;
		text-transform: uppercase;
		letter-spacing: 0.03em;
		color: var(--color-ink-2);
	}
	.effort-opt {
		text-align: left;
		padding: 0.4rem 0.55rem;
		border: none;
		border-radius: 0.4rem;
		background: transparent;
		color: var(--color-ink-1);
		font-size: 0.8rem;
		cursor: pointer;
	}
	.effort-opt:hover {
		background: var(--color-surface-sunken);
	}
	.effort-opt.sel {
		color: var(--color-accent);
		font-weight: 600;
	}
	.send {
		flex-shrink: 0;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 2.1rem;
		height: 2.1rem;
		border-radius: 0.7rem;
		border: none;
		background: var(--color-accent);
		color: var(--color-action-on-accent);
		cursor: pointer;
		transition: filter 0.15s, background 0.15s, opacity 0.15s;
	}
	.send:hover:not(:disabled) {
		filter: brightness(1.08);
	}
	.send:disabled {
		opacity: 0.4;
		cursor: not-allowed;
	}
	.send.stop {
		background: var(--color-surface-sunken);
		color: var(--color-ink-0);
		border: 1px solid var(--color-line);
	}
	.send.stop:hover {
		background: var(--color-surface-raised);
	}
	.hint {
		margin: 0.5rem 0 0;
		text-align: center;
		font-size: 0.75rem;
		color: var(--color-ink-2);
	}

	/* Light controls use the shared input surface. Keep disabled explanations
	   opaque: draft text, shortcut reasons and required Search are information. */
	:global(:root.light) .input-wrap {
		background: var(--color-surface-sunken);
		border-color: var(--color-line-2);
		box-shadow: none;
	}
	:global(:root.light) .input-wrap.disabled {
		background: var(--color-surface-base);
		border-style: dashed;
	}
	:global(:root.light) .input-wrap:focus-within,
	:global(:root.light) .input-wrap.drag-over {
		border-color: var(--color-accent);
		box-shadow: var(--focus-ring);
	}
	:global(:root.light) .composer button:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}
	:global(:root.light) .tool-shell,
	:global(:root.light) .effort-btn,
	:global(:root.light) .send.stop {
		border-color: var(--color-line-2);
		background: var(--color-surface-base);
	}
	:global(:root.light) .tool-shell:hover:not(:disabled),
	:global(:root.light) .effort-btn:hover,
	:global(:root.light) .send.stop:hover {
		background: var(--color-surface-raised);
	}
	:global(:root.light) .effort-btn.on {
		color: var(--color-warm-text);
		border-color: var(--color-warm-text);
	}
	:global(:root.light) .tool-shell:disabled,
	:global(:root.light) .send:disabled {
		background: var(--color-surface-sunken);
		color: var(--color-ink-3);
		border: 1px dashed var(--color-line-2);
		opacity: 1;
	}
	:global(:root.light) .shortcut-option:disabled,
	:global(:root.light) .composer :global(.composer-search:disabled) {
		color: var(--color-ink-2);
		opacity: 1;
	}
	:global(:root.light) .shortcut-option:disabled .shortcut-prefix {
		color: var(--color-ink-3);
	}
	:global(:root.light) .composer :global(.composer-search:disabled) {
		border: 1px dashed var(--color-line-2);
	}
	:global(:root.light) .chip {
		background: var(--color-surface-raised);
		border-color: var(--color-line-2);
	}
	:global(:root.light) .chip-x {
		background: var(--color-surface-raised);
		color: var(--color-ink-0);
		border: 1px solid var(--color-line-2);
	}
	:global(:root.light) .chip-x:hover {
		background: var(--color-surface-sunken);
	}
	:global(:root.light) .chip-x:focus-visible {
		/* The thumbnail clips outer rings; retain a visible inner focus edge. */
		outline: 2px solid var(--color-ink-2);
		outline-offset: -2px;
	}

	@media (max-width: 47.9375rem) {
		/* 모바일: + 버튼·능력 배지·전송 컨트롤을 한 줄에 둔다. 배지가 넘치면 가로로 스크롤한다. */
		.toolbar {
			flex-wrap: nowrap;
		}
		.tb-left {
			flex: 1 1 0;
			flex-wrap: nowrap;
		}
		.tb-left :global(.badges) {
			flex-shrink: 1;
			flex-wrap: nowrap;
			min-width: 0;
			overflow-x: auto;
			scrollbar-width: none;
		}
		/* 좁은 폭에서는 능력 배지를 아이콘만 보인다(이름은 title 로 남는다). */
		.tb-left :global(.badges .label) {
			display: none;
		}
		/* 모델 메뉴가 있으면 모바일에서는 배지를 숨긴다 — 모델 이름·강도가 그 자리를 쓴다. */
		.toolbar.with-model-menu .tb-left :global(.badges) {
			display: none;
		}
		.tb-left :global(.badges) {
			gap: 0.2rem;
		}
		.tb-left :global(.badges .badge) {
			padding-inline: 0.3rem;
		}
		.tool-shell,
		.send,
		.effort-btn {
			min-width: 2.75rem;
			min-height: 2.75rem;
		}
		.context-status-text {
			/* 화면에서만 감춘다: display:none 은 접근성 트리에서도 제거해 컨텍스트 잔량을
			   스크린리더 사용자에게서 빼앗는다. */
			position: absolute;
			width: 1px;
			height: 1px;
			padding: 0;
			margin: -1px;
			overflow: hidden;
			clip-path: inset(50%);
			white-space: nowrap;
			border: 0;
		}
	}
</style>
