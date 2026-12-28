<script lang="ts">
	import { goto, pushState } from '$app/navigation';
	import { page } from '$app/stores';
	import { onDestroy, onMount, tick, untrack } from 'svelte';
	import { auth, authReady, projectSwitching } from '$lib/stores/auth';
	import { chatDomainScope, chatHistoryStorageOwner } from '$lib/stores/chatDomainScope';
	import { derived } from 'svelte/store';
	import { siteConfig } from '$lib/config/site';
	import { serviceCapabilities, serviceDenials } from '$lib/stores/servicePermissions';
	import { chatRequestPermission, permissionReason, textOnlyToolPolicy } from '$lib/api/lumenPermissions';
	import { onChatModelsInvalidated } from '$lib/stores/chatModels';
	import {
		managedSandboxTools, prepareManagedSandboxTools, assertPreparedSandboxTools,
		ManagedSandboxSelectionError, managedSandboxIssueMessage,
		type PreparedSandboxTools
	} from '$lib/stores/managedSandboxTools';
	import { t as mcpT } from '$lib/i18n/ns/mcp-gallery';
	import { api, ApiError } from '$lib/api/client';
	import { dashboardCreditMessage, domainBillingErrorMessage } from '$lib/api/chatDomainBilling';
	import {
		formatLimitTime, limitRefusal, limitRefusalMessage, parseUsageRates, RATES_VIEW_HREF, ratesPath, refusalResetTime,
		type LimitRefusal
	} from '$lib/api/chatLimits';
	import { t as limitsT } from '$lib/i18n/ns/chat-limits';
	import { personalWorkspace } from '$lib/stores/personalWorkspace';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { toast } from '$lib/stores/toast';
	import { t } from '$lib/i18n/ns/chat-panel';
	import { intlLocale, resolveExperienceMessage } from '$lib/i18n/runtime.svelte';
	import { beginExperienceAction, beginExperienceLoad, experienceApplied, experienceDiscarded, experienceState, experienceMessage, type ExperienceContext } from '$lib/utils/experience';
	import koreanChatMessages from '$lib/i18n/messages/ko/chat-panel.json';
	import {
		cancelChatRun,
		createChatRun,
		followChatRun,
		parseChatRunDescriptor,
		previewChatContext,
		ChatHttpError,
		type ChatRunDescriptor
	} from '$lib/api/chatStream';
	import { createRunViewState, reduceRunEvent, chatRunExperienceState, type RunActivityItem } from '$lib/api/chatRunReducer';
	import {
		computeMetrics,
		estimateTokens,
		observeTtft,
		type StreamMetrics
	} from '$lib/api/chatMetrics';
	import type { ToolActivityItem } from '$lib/api/chatToolActivity';
	import { conversationSources, messageSources, sourceCount } from '$lib/api/chatSourceIndex';
	import { tokenUsageFromMessages } from '$lib/api/chatTokenUsage';
	import { quickModels, readRecentModels, rememberRecentModel } from '$lib/api/chatRecentModels';
	import { aggregateCitations } from '$lib/api/chatCitations';
	import { normalizeEffort } from '$lib/api/chatEffort';
	import { groupModelProviders, defaultChatModel, persistChatModel, resolveCatalogModel, restoreChatModel } from '$lib/api/modelCatalog';
	import { availableTiers, persistTier, readStoredTier, tierPosition, tierPrimary, type ModelTier } from '$lib/api/modelTiers';
	import {
		agentModelBlockedMessage,
		domainBillingAdmissionMessage,
		modelBillingFallbackNotice,
		modelBillingReady,
		modelBillingReason,
		noReadyModelsGuidance,
		resolveReadySelection
	} from '$lib/api/modelDomainBilling';
	import { createChatRevealBuffer } from '$lib/api/chatRevealBuffer';
	import { createChatRunAttachment } from '$lib/api/chatRunAttachment';
	import { taskLabelForStage, taskLabelForTool } from '$lib/api/chatTaskLabels';
	import {
		clearActiveConversationId,
		loadActiveConversationId,
		saveActiveConversationId
	} from '$lib/api/chatSession';
	import { toInputParts, type ChatAttachment } from '$lib/api/chatAttachments';
	import { takeAudioTranscript } from '$lib/api/audioChatHandoff';
	import {
		defaultChatFeatureOptions,
		type CloudToolsCatalogue,
		type ChatPart,
		type ContextState,
		type ContextUpdatedPayload,
		type RunStage,
		type UserInputPart
	} from '$lib/api/chatContracts';
	import { SvelteMap } from 'svelte/reactivity';
	import {
		lastAssistantModel,
		type AvailableModel,
		type ChatUsage,
		type ChatMessage as ChatMsg
	} from '$lib/api/chatTree';
	import type { Agent } from '$lib/api/chatAgents';
	import type { Workspace, WorkspacePayload } from '$lib/api/chatWorkspaces';
	import ChatSidebar from './ChatSidebar.svelte';
	import ChatWindow from './ChatWindow.svelte';
	import { freshMessageEntrance, type MessageEntrance } from './messageMotion';
	import ChatInput, { type ComposerCommand } from './ChatInput.svelte';
	import AgentPicker from './AgentPicker.svelte';
	import AgentManagerModal from './AgentManagerModal.svelte';
	import AgentHubModal from './AgentHubModal.svelte';
	import ChatProjectsView from './ChatProjectsView.svelte';
	import CreateProjectDialog from './CreateProjectDialog.svelte';
	import ChatSourcesPanel from './ChatSourcesPanel.svelte';
	import ModelPickerOverlay from './ModelPickerOverlay.svelte';
	import ConversationWorkspacePicker from './ConversationWorkspacePicker.svelte';

	import { MOTION_DURATION_MS } from '$lib/design/tokens';
	import { prefersReducedMotion } from '$lib/utils/motion';
	import type { PendingChatToolApproval as PendingToolApproval } from './ChatToolApproval.svelte';
	interface Conversation {
		id: string;
		title: string | null;
		model_name: string | null;
		workspace_id: number | null;
		active_leaf_id?: string | null;
		updated_at: string | null;
		title_source?: 'legacy' | 'auto' | 'explicit';
		title_status?: 'idle' | 'pending' | 'ready' | 'failed' | 'unavailable';
		title_revision?: number;
	}
	interface MessagesResponse {
		messages: ChatMsg[];
		active_leaf_id: number | string | null;
		history_revision: number;
		has_before: boolean;
		has_after: boolean;
		before_cursor: string | null;
		after_cursor: string | null;
	}
	// Lumen GET /v1/bootstrap section -> the browser route each first-paint loader requests.
	const CHAT_BOOTSTRAP_SECTIONS = {
		models: '/api/v1/chat/models',
		conversations: '/api/v1/chat/conversations',
		active_runs: '/api/v1/chat/runs?active=true',
		usage: '/api/v1/chat/usage',
		agents: '/api/v1/chat/agents',
		workspaces: '/api/v1/chat/workspaces',
	} as const;
	const HISTORY_PAGE_SIZE = 40;
	const HISTORY_WINDOW_PAGES = 3;
	type DisplayMessage = ChatMsg & {
		streaming?: boolean;
		metrics?: StreamMetrics | null;
		toolItems?: ToolActivityItem[];
		reasoning?: string | null;
		activityItems?: RunActivityItem[];
		sessionEntrance?: MessageEntrance;
		temporary_history_order?: [number, number, number];
	};
	type TemporaryRunExecution = NonNullable<ChatMsg['execution']> & {
		run_id: string; run_kind: string; status: string; model_name: string | null;
	};
	type TemporaryRunSnapshot = TemporaryRunExecution & {
		input_parts: ChatPart[]; parts: ChatPart[]; order_unknown: boolean;
	};
	type TemporaryInspection = {
		run_id: string; run_kind: string; order_unknown: boolean; input_parts: ChatPart[]; message: DisplayMessage;
	};
	type TemporarySnapshot = {
		temp_thread_id: string; messages?: DisplayMessage[];
		public_history?: { role: 'user' | 'assistant'; parts: ChatPart[] }[];
		unpositioned_runs?: TemporaryRunSnapshot[]; active_run: unknown | null; active_run_positioned?: boolean;
		run_history_has_more?: boolean; run_history_after?: string | null; run_history_revision?: string;
		latest_run_execution?: TemporaryRunExecution | null;
	};

	type AgentActivity = {
		label: string;
		startedAt: string;
	};


	function activityForRunStage(
		stage: RunStage,
		startedAt: string,
		toolName: string | null
	): AgentActivity | null {
		const label = taskLabelForStage(stage, toolName);
		return label ? { label, startedAt } : null;
	}


	interface Props {
		/** One-shot workspace assignment for a newly created conversation. */
		initialWorkspaceId?: number | null;
	}
	let { initialWorkspaceId = null }: Props = $props();
	const projectRoute = $derived.by((): number | null | undefined => {
		const path = $page.state.chatWorkspacePath ?? $page.url.pathname;
		if (path === '/dashboard/chat/projects') return null;
		const match = path.match(/^\/dashboard\/chat\/projects\/(\d+)\/?$/);
		return match ? Number(match[1]) : undefined;
	});
	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);
	const historyOwner = $derived(chatHistoryStorageOwner($auth));
	const canChat = $derived($serviceCapabilities('lumen-chat_user'));
	const canTools = $derived($serviceCapabilities('lumen-tools_user'));

	let conversations = $state<Conversation[]>([]);
	let newlyCreatedConversationId = $state<string | null>(null);
	let newlyCreatedConversationEpoch = 0;
	let localMutationEpoch = 0;

	// Context state & compaction
	let contextState = $state<ContextState | null>(null);
	let contextLoading = $state(false);
	let contextPhase = $state<'ready' | 'compacting' | 'compacted' | 'failed'>('ready');
	let contextBeforeTokens = $state<number | null>(null);
	let contextAfterTokens = $state<number | null>(null);
	let contextError = $state<string | null>(null);
	let contextCause = $state<ContextUpdatedPayload['cause']>(null);
	let manualCompacting = $state(false);
	let models = $state<AvailableModel[]>([]);
	let modelsRefreshing = $state(false);
	let modelsError = $state('');
	let modelRequestGeneration = 0;
	let selectedModelId = $state<number | null>(null);
	/** Administrator tier chosen in the model menu; its chain is the run's pre-output fallback. */
	let selectedTier = $state<ModelTier | null>(null);
	/** Explains why a remembered or conversation model was replaced (domain billing not ready). */
	let modelNotice = $state<string | null>(null);
	let effort = $state('auto'); // auto=provider 기본, none=명시적 비활성.
	let searchEnabled = $state(false);
	let attachments = $state<ChatAttachment[]>([]); // 입력창 첨부(업로드 진행/완료)
	// 대화별 tool/MCP 선택 — null=활성 전체(기본), 배열=해당 항목만. (에이전트 바인딩 시 에이전트가 소유)
	let availableTools = $state<{ id: number; name: string }[]>([]);
	let availableMcp = $state<{ id: number; name: string }[]>([]);
	let availableSkills = $state<{ id: number; name: string }[]>([]);
	let selectedToolIds = $state<number[] | null>(null);
	let selectedMcpIds = $state<number[] | null>(null);
	// 스킬은 opt-in — 기본 미선택([]), 선택된 것만 주입.
	let selectedSkillIds = $state<number[]>([]);
	let composerAnchor = $state<HTMLDivElement | null>(null);

	let cloudTools = $state<CloudToolsCatalogue | null>(null);
	let toolController: AbortController | null = null;
	let cloudScopeRevision = $state(0);
	let toolOwner: typeof $chatDomainScope | null = null;

	$effect(() => {
		const owner = $chatDomainScope;
		const denied = $serviceDenials('lumen-tools_user');
		const ready = $authReady && !$projectSwitching && canTools;
		untrack(() => {
			if (toolOwner && (toolOwner !== owner || denied)) {
				toolController?.abort();
				toolOwner = null;
				availableTools = [];
				availableMcp = [];
				availableSkills = [];
				selectedToolIds = null;
				selectedMcpIds = null;
				selectedSkillIds = [];
			}
			if (owner.key && ready && !toolOwner && token && projectId) {
				toolOwner = owner;
				void loadToolsAndMcp(owner, token, projectId);
			}
		});
	});

	$effect(() => {
		const revision = cloudScopeRevision;
		const requestToken = token;
		const requestProject = projectId;
		const enabled = $authReady && !$projectSwitching && canTools && $siteConfig.services.mcp;
		cloudTools = null;
		if (!enabled || !requestToken || !requestProject) return;
		const controller = new AbortController();
		void api.get<CloudToolsCatalogue>('/api/v1/chat/cloud-tools', requestToken, requestProject, {
			refresh: true, signal: AbortSignal.any([controller.signal, AbortSignal.timeout(30_000)]), suppressAuthRedirect: true
		}).then((catalogue) => {
			if (revision === cloudScopeRevision && !controller.signal.aborted && token === requestToken && projectId === requestProject &&
				!$projectSwitching && canTools && catalogue?.enabled === true && catalogue.project_id === requestProject) cloudTools = catalogue;
		}).catch(() => {});
		return () => controller.abort();
	});

	let activeConvId = $state<string | null>(null);

	function selectedFeatureOptions(model = selectedModelObj) {
		const features = defaultChatFeatureOptions();
		const caps = model?.capabilities;
		const searchGate = caps?.feature_gates?.web_search;
		if (caps?.web_search && searchGate?.mode === 'native' && (caps.web_search_required || (searchEnabled && searchGate.available && searchGate.pricing_available))) {
			features.web_search.enabled = true;
			features.web_search.mode = 'native';
			features.web_search.provider_id = null;
		}
		if (model && selectedTier && tierPosition(model, selectedTier) !== null) features.model_tier = selectedTier;
		features.tool_policy.enabled_tool_ids =
			selectedToolIds === null ? null : selectedToolIds.map(String);
		features.tool_policy.enabled_mcp_ids = selectedMcpIds;
		if (!canTools) textOnlyToolPolicy(features);
		// Preview reflects explicit intent even when permission loss blocks sending.
		features.tool_policy.enabled_sandbox_tools = [...$managedSandboxTools.selected];
		if (features.tool_policy.enabled_sandbox_tools.length) features.tool_policy.mode = 'agent_default';
		return features;
	}
	let selectionGeneration = 0;
	let allMessages = $state<ChatMsg[]>([]);
	let activeLeafId = $state<string | null>(null);
	let input = $state('');
	let error = $state<string | null>(null);
	/** The shown error when it is a limit refusal: that message links to the limits. */
	let limitError = $state<string | null>(null);
	let pendingToolApprovals = $state<PendingToolApproval[]>([]);
	let resolvingToolApprovalId = $state<string | null>(null);
	let toolActivity = $state<string | null>(null);
	let agentActivity = $state<AgentActivity | null>(null);
	// Always use the Korean source catalog for Lumen input data, regardless of UI locale.
	const lumenStarterPrompts = [
		{
			get label() { return t('panel.starters.projectStatus'); },
			prompt: koreanChatMessages['data.starters.projectStatus']
		},
		{
			get label() { return t('panel.starters.vmPlan'); },
			prompt: koreanChatMessages['data.starters.vmPlan']
		},
		{
			get label() { return t('panel.starters.storageNetwork'); },
			prompt: koreanChatMessages['data.starters.storageNetwork']
		},
		{
			get label() { return t('panel.starters.database'); },
			prompt: koreanChatMessages['data.starters.database']
		},
		{
			get label() { return t('panel.starters.container'); },
			prompt: koreanChatMessages['data.starters.container']
		}
	] as const;

	function insertLumenStarterPrompt(prompt: string) {
		input = prompt;
		requestAnimationFrame(() => composerAnchor?.querySelector<HTMLTextAreaElement>('textarea')?.focus());
	}
	let streaming = $state(false);
	let preparingRun = $state(false);
	let runningConversationIds = $state<Set<string>>(new Set());
	let historyPages = $state<MessagesResponse[]>([]);
	let tempThreadId = $state<string | null>(null);
	let tempMode = $state(false);
	const hasContextScope = $derived(Boolean(activeConvId || (tempMode && tempThreadId)));
	let tempMessages = $state<DisplayMessage[]>([]);
	let tempUnpositionedRuns = $state<TemporaryInspection[]>([]);
	let tempRunHistoryAfter = $state<string | null>(null);
	let tempRunHistoryRevision = $state<string | null>(null);
	let tempRunHistoryHasMore = $state(false);
	let tempRunHistoryLoading = $state(false);
	let tempRunHistoryError = $state<string | null>(null);
	let treeLoading = $state(false); // 분기/재생성 대상 전환 등 트리 재조회 중
	let historyLoading = $state(false);
	let historyNewActivity = $state(false);
	const historyHasBefore = $derived(historyPages[0]?.has_before ?? false);
	const historyHasAfter = $derived(historyPages[historyPages.length - 1]?.has_after ?? false);
	const historyBeforeCursor = $derived(historyPages[0]?.before_cursor ?? null);
	const historyAfterCursor = $derived(historyPages[historyPages.length - 1]?.after_cursor ?? null);
	let usage = $state<ChatUsage | null>(null);
	// 생성 속도(tok/s)는 저장하지 않는 런타임 계측값 — 이번 세션 동안 메시지 id 로 유지한다.
	// done 후 loadMessages 로 낙관적 draft 가 권위 메시지로 교체되면 새 리프 id 에 재부착한다.
	// SvelteMap: 일반 Map 은 $state 로 감싸도 .set() 이 반응성을 트리거하지 않는다(svelte/reactivity 필요).
	const metricsById = new SvelteMap<string, StreamMetrics>();


	function setConversationRun(conversationId: string, running: boolean) {
		const next = new Set(runningConversationIds);
		if (running) next.add(conversationId);
		else next.delete(conversationId);
		runningConversationIds = next;
	}
	// 에이전트: 바인딩은 클라이언트 상태(대화 객체에 저장되지 않음). 바인딩 중엔 에이전트가 모델을 소유.
	let agents = $state<Agent[]>([]);
	let activeAgent = $state<Agent | null>(null);
	let agentManagerOpen = $state(false);
	let agentHubOpen = $state(false);
	const modelLocked = $derived(activeAgent !== null);

	// 프로젝트(workspace) 관리
	let workspaces = $state<Workspace[]>([]);
	const view = $derived(projectRoute === undefined ? 'chat' : 'projects');
	const projectsInitialWorkspaceId = $derived(projectRoute ?? null);
	let createProjectDialogOpen = $state(false);
	let sourcesOpen = $state(false);
	/** 출처 패널 범위: 특정 답변 id, null 이면 대화 전체. */
	let sourcesMessageId = $state<string | null>(null);
	let sourcesTab = $state<'search' | 'web' | 'documents'>('web');
	let modelPickerOpen = $state(false);
	function openSettings(section = 'usage') {
		void goto(`/dashboard/chat/settings?section=${section}`);
	}


	// 현재 선택 모델의 능력(배지·게이팅). 에이전트 바인딩 시 에이전트 모델 기준.
	const selectedModelObj = $derived(activeAgent && (activeAgent.model_row_id != null || activeAgent.model_name)
		? resolveCatalogModel(models, activeAgent.model_row_id, activeAgent.model_name)
		: resolveCatalogModel(models, selectedModelId));
	const agentModelBlock = $derived(activeAgent && selectedModelObj ? agentModelBlockedMessage(selectedModelObj) : null);
	const noReadyModels = $derived(models.length > 0 && !models.some(modelBillingReady));
	const activeModelName = $derived(selectedModelObj?.model_name ?? activeAgent?.model_name ?? '');
	const modelLabel = $derived.by(() => {
		const model = selectedModelObj;
		if (!model) return activeModelName || t('panel.model.select');
		const sameLabel = models.some((row) => row.id !== model.id && row.display_name === model.display_name);
		return sameLabel ? `${model.display_name} · ${model.provider ?? model.provider_type}` : model.display_name;
	});

	function modelRequest(model: AvailableModel) {
		return { model_id: model.model_name, model_row_id: model.id };
	}
	$effect(() => {
		const model = selectedModelObj;
		if (!model) return;
		const caps = model.capabilities;
		if (!caps?.web_search || caps.feature_gates?.web_search?.mode !== 'native') searchEnabled = false;
	});

	// 모델을 바꾸면 현재 effort 가 새 모델에 없을 수 있으므로 정규화(없으면 null=서버 기본).
	$effect(() => {
		const model = selectedModelObj;
		if (!model) return;
		const normalized = normalizeEffort(effort, model.capabilities, model.reasoning_none_supported);
		if (normalized !== effort) effort = normalized;
	});

	function chooseModel(model: AvailableModel, tier: ModelTier | null = null) {
		if (!modelBillingReady(model)) return;
		selectedModelId = model.id;
		selectedTier = tier;
		modelNotice = null;
		try {
			if (typeof localStorage !== 'undefined') {
				persistChatModel(localStorage, model.id);
				persistTier(localStorage, tier);
			}
		} catch {
			/* localStorage 불가 환경 무시 */
		}
		recentModelIds = rememberRecentModel(typeof localStorage === 'undefined' ? null : localStorage, model.id);
	}

	// 입력창 모델 메뉴의 빠른 목록: 현재 모델 → 최근 고른 모델 → 카탈로그 순(준비된 모델만).
	let recentModelIds = $state<number[]>(typeof localStorage === 'undefined' ? [] : readRecentModels(localStorage));
	const composerModels = $derived(groupModelProviders(quickModels(models, selectedModelObj?.id ?? null, recentModelIds, modelBillingReady)).flatMap((group) => group.models));
	const tierOptions = $derived(availableTiers(models, modelBillingReady));

	function chooseTier(tier: ModelTier) {
		const primary = tierPrimary(models, tier, modelBillingReady);
		if (primary) chooseModel(primary, tier);
	}

	/** Applies a candidate selection, never keeping a model Lumen would refuse for domain billing. */
	function selectReadyModel(candidate: AvailableModel | null | undefined) {
		const { model, displaced } = resolveReadySelection(models, candidate);
		selectedModelId = model?.id ?? null;
		modelNotice = displaced ? modelBillingFallbackNotice(displaced, model) : null;
	}

	function modelBlockedError(model: AvailableModel): string | null {
		return activeAgent ? agentModelBlockedMessage(model) : modelBillingReason(model);
	}

	// Compact layouts keep the history control inside the chat header; desktop keeps the sidebar inline.
	let sidebarOpen = $state(true);
	let sidebarTrigger = $state<HTMLButtonElement | null>(null);
	function closeSidebar(restoreFocus = false) {
		sidebarOpen = false;
		if (restoreFocus && isCompact()) requestAnimationFrame(() => sidebarTrigger?.focus());
	}
	function toggleSidebar() {
		if (sidebarOpen) closeSidebar(true);
		else sidebarOpen = true;
	}
	function isCompact(): boolean {
		return typeof window !== 'undefined' && window.matchMedia('(max-width: 1023px)').matches;
	}
	function closeSidebarOnMobile() {
		if (isCompact()) closeSidebar();
	}
	// "이 프로젝트에서 새 채팅" → 다음 생성되는 대화를 이 프로젝트에 배정한다(생성 시 소비).
	let pendingWorkspaceId = $state<number | null>(null);

	// 스트리밍 중 화면에 얹는 낙관적 상태. worker는 화면 전환과 무관하게 계속 실행된다.
	$effect(() => {
		if (initialWorkspaceId !== null && activeConvId === null && !tempMode) {
			pendingWorkspaceId = initialWorkspaceId;
		}
	});
	type FailedPersistentSubmission = {
		conversationId: string | null;
		message: DisplayMessage;
		path: string;
		body: unknown;
		idempotencyKey: string;
		model: AvailableModel;
		sandboxOwnerKey: string;
	};
	let failedSubmission = $state<FailedPersistentSubmission | null>(null);
	let stream = $state<{
		base: DisplayMessage[];
		assistant: DisplayMessage;
		conversationId: string | null;
		temp: boolean;
	} | null>(null);
	let currentRun = $state<ChatRunDescriptor | null>(null);
	let compactionFollowRunId: string | null = null;
	let tmpSeq = 0;
	let streamGeneration = 0;
	let destroyed = false;
	const revealFrames = new Set<number>();
	const streamAttachment = createChatRunAttachment();

	onDestroy(() => {
		destroyed = true;
		toolController?.abort();
		for (const frame of revealFrames) cancelAnimationFrame(frame);
		streamAttachment.detach();
		teardownAllTitlePolling();
		if (previewDebounceTimer) clearTimeout(previewDebounceTimer);
		if (previewAbortController) previewAbortController.abort();
	});

	onMount(() => {
		const handedOff = $auth.userId && $auth.projectId ? takeAudioTranscript($auth.userId, $auth.projectId) : null;
		if (handedOff !== null) input = handedOff;
		const reconcile = () => {
			void loadModels();
			void refreshServerRunSnapshot();
			void refreshConversationsMetadata();
			checkAndStartPendingTitlePolling();
			if (activeConvId && !tempMode && !currentRun) void resumeActiveRun(activeConvId);
		};
		const onVisibility = () => {
			if (document.visibilityState === 'visible') {
				reconcile();
			} else {
				stopTitlePolling();
			}
		};
		window.addEventListener('focus', reconcile);
		window.addEventListener('online', reconcile);
		document.addEventListener('visibilitychange', onVisibility);
		const stopModelInvalidation = onChatModelsInvalidated(() => void loadModels());
		return () => {
			stopModelInvalidation();
			window.removeEventListener('focus', reconcile);
			window.removeEventListener('online', reconcile);
			document.removeEventListener('visibilitychange', onVisibility);
		};
	});

	/** Detach this view from a durable run. This intentionally never sends a cancel request. */
	function detachLocalStream() {
		invalidateContextPreview();
		streamGeneration = streamAttachment.detach();
		compactionFollowRunId = null;
		for (const frame of revealFrames) cancelAnimationFrame(frame);
		revealFrames.clear();
		streaming = false;
		preparingRun = false;
		manualCompacting = false;
		contextPhase = 'ready';
		contextCause = null;
		contextError = null;
		toolActivity = null;
		agentActivity = null;
		stream = null;
		currentRun = null;
	}

	const activePath = $derived(allMessages);
	const activeConv = $derived(conversations.find((c) => c.id === activeConvId) ?? null);

	// 현재 대화(또는 예약된 신규 대화)의 프로젝트. 입력창 위 선택기가 표시/변경.
	const currentWorkspaceId = $derived(activeConv?.workspace_id ?? pendingWorkspaceId);
	function tempThreadStorageKey(): string {
		return `chat:tempThreadId:${$auth.identityDomainId ?? ''}:${$auth.userId ?? ''}:${projectId ?? ''}`;
	}

	function rememberTempThread(id: string | null) {
		if (id === null || id !== tempThreadId) {
			tempUnpositionedRuns = [];
			tempRunHistoryAfter = null;
			tempRunHistoryRevision = null;
			tempRunHistoryHasMore = false;
			tempRunHistoryLoading = false;
			tempRunHistoryError = null;
		}
		tempThreadId = id;
		try {
			if (id) sessionStorage.setItem(tempThreadStorageKey(), id);
			else sessionStorage.removeItem(tempThreadStorageKey());
		} catch {
			// Temporary chat remains usable when browser storage is unavailable.
		}
	}

	function changeConversationWorkspace(id: number | null) {
		if (activeConv) void assignWorkspace(activeConv, id);
		else pendingWorkspaceId = id; // 신규 대화 — 생성 시 배정
	}
	function navigateWorkspace(path: string) {
		if (($page.state.chatWorkspacePath ?? $page.url.pathname) !== path) {
			const next = new URL($page.url);
			next.pathname = path;
			next.searchParams.delete('workspace');
			pushState(next, { ...$page.state, chatWorkspacePath: path });
		}
		closeSidebarOnMobile();
	}
	function openProjects() {
		navigateWorkspace('/dashboard/chat/projects');
	}
	function createProject() {
		createProjectDialogOpen = true;
	}
	async function createProjectFromDialog(name: string): Promise<boolean> {
		return createWorkspace({ name });
	}
	function openProjectWorkspace(workspaceId: number) {
		navigateWorkspace(`/dashboard/chat/projects/${workspaceId}`);
	}
	function leaveProjectsRoute() {
		if (projectRoute !== undefined) navigateWorkspace('/dashboard/chat');
	}
	function navigateProjectRoute(workspaceId: number | null) {
		if (workspaceId === null) openProjects();
		else openProjectWorkspace(workspaceId);
	}

	const displayPath = $derived.by(() => {
		if (stream && !historyHasAfter && (stream.temp ? tempMode : stream.conversationId === activeConvId)) {
			return [...stream.base, stream.assistant];
		}
		if (tempMode) return tempMessages;
		if (failedSubmission?.conversationId === activeConvId && failedSubmission.sandboxOwnerKey === $managedSandboxTools.ownerKey) return [...activePath, failedSubmission.message];
		return activePath;
	});
	const isEmpty = $derived(displayPath.length === 0 && (!tempMode || tempUnpositionedRuns.length === 0));
	const expandedComposer = $derived(!isEmpty || input.length >= 160 || /\n[^]*\n/.test(input));
	let previousComposerEmpty: boolean | null = null;
	$effect.pre(() => {
		const wasEmpty = previousComposerEmpty;
		previousComposerEmpty = isEmpty;
		if (wasEmpty === null || wasEmpty === isEmpty || composerAnchor === null) return;

		const before = composerAnchor.getBoundingClientRect().top;
		void tick().then(() => {
			if (composerAnchor === null || prefersReducedMotion()) return;
			const delta = before - composerAnchor.getBoundingClientRect().top;
			if (Math.abs(delta) > 1) {
				composerAnchor.animate(
					[
						{ transform: `translateY(${delta}px)` },
						{ transform: 'translateY(0)' }
					],
					{ duration: MOTION_DURATION_MS.base, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' }
				);
			}
		});
	});
	const tempToggleLocked = $derived(streaming || preparingRun || activeConvId !== null || tempMessages.length > 0);

	const compactCommandReason = $derived.by(() => {
		if (manualCompacting) return null;
		if (contextPhase === 'compacting') return t('panel.compact.waitAutomatic');
		if (streaming) return t('panel.compact.waitResponse');
		if (!hasContextScope) return t('panel.compact.startConversation');
		if (contextLoading || contextState === null) return t('panel.compact.checkingUsage');
		if (contextState.measurement === 'unknown' || contextState.input_budget === null) {
			return t('panel.compact.unknownLimit');
		}
		if (!contextState.can_compact) return t('panel.compact.noHistory');
		return null;
	});
	const composerCommands = $derived.by((): ComposerCommand[] => {
		const conversationActionReason = manualCompacting
			? t('panel.commands.waitCompaction')
			: streaming
				? t('panel.commands.waitResponse')
				: null;
		return [
			manualCompacting
				? {
						id: 'stop-compaction',
						name: t('panel.commands.stopCompaction'),
						description: t('panel.commands.stopCompactionDescription'),
						onSelect: stop
					}
				: {
						id: 'compact',
						name: t('panel.commands.compact'),
						description: t('panel.commands.compactDescription'),
						disabled: compactCommandReason !== null,
						disabledReason: compactCommandReason ?? undefined,
						onSelect: startManualCompaction
					},
			{
				id: 'new-conversation',
				name: t('panel.commands.newChat'),
				description: t('panel.commands.newChatDescription'),
				disabled: conversationActionReason !== null,
				disabledReason: conversationActionReason ?? undefined,
				onSelect: newConversation
			},
			{
				id: 'new-project',
				name: t('panel.commands.newProject'),
				description: t('panel.commands.newProjectDescription'),
				disabled: conversationActionReason !== null,
				disabledReason: conversationActionReason ?? undefined,
				onSelect: createProject
			},
			{
				id: 'select-model',
				name: t('panel.commands.selectModel'),
				description: t('panel.commands.selectModelDescription'),
				disabled: modelLocked || conversationActionReason !== null,
				disabledReason: modelLocked
					? t('panel.commands.agentManagesModel')
					: (conversationActionReason ?? undefined),
				onSelect: () => (modelPickerOpen = true)
			},
			{
				id: 'temporary-chat',
				name: tempMode ? t('panel.commands.endTemporary') : t('panel.commands.temporary'),
				description: tempMode ? t('panel.commands.endTemporaryDescription') : t('panel.commands.temporaryDescription'),
				disabled: tempToggleLocked,
				disabledReason: tempToggleLocked
					? t('panel.temporary.locked')
					: undefined,
				onSelect: toggleTempChat
			},
			{
				id: 'usage',
				name: t('panel.commands.usage'),
				description: t('panel.commands.usageDescription'),
				onSelect: () => openSettings('usage')
			}
		];
	});
	const manualCompactionActivity = $derived(
		manualCompacting && contextPhase === 'compacting' ? t('panel.compact.activity') : null
	);
	// 대화 전체 출처(중복 제거) — 헤더 "출처" 버튼 + 패널 공유
	const countFormatter = $derived(new Intl.NumberFormat(intlLocale(), { useGrouping: false }));
	const allSources = $derived(conversationSources(displayPath));
	const tokenUsage = $derived.by(() => {
		const usage = tokenUsageFromMessages(displayPath);
		return { ...usage, live: streaming };
	});

	const scopedSourceMessage = $derived(
		sourcesMessageId ? displayPath.find((message) => message.id === sourcesMessageId) ?? null : null
	);
	const panelSources = $derived(scopedSourceMessage ? messageSources(scopedSourceMessage) : allSources);
	function openMessageSources(messageId: string, tab: 'search' | 'web' | 'documents') {
		if (sourcesOpen && sourcesMessageId === messageId && sourcesTab === tab) {
			sourcesOpen = false;
			return;
		}
		sourcesMessageId = messageId;
		sourcesTab = tab;
		sourcesOpen = true;
	}
	function toggleConversationSources() {
		if (sourcesOpen && sourcesMessageId === null) {
			sourcesOpen = false;
			return;
		}
		sourcesMessageId = null;
		sourcesTab = allSources.web.length ? 'web' : allSources.documents.length ? 'documents' : 'search';
		sourcesOpen = true;
	}
	function closeSources() {
		sourcesOpen = false;
		sourcesMessageId = null;
	}

	function tempId(): string {
		return `tmp-${tmpSeq++}`;
	}
	function newAssistantDraft(model: string | null, fresh = true, rowId?: number): DisplayMessage {
		return {
			id: tempId(),
			conversation_id: activeConvId ?? '',
			role: 'assistant',
			parent_id: null,
			content: '',
			model_name: model,
			execution: rowId === undefined ? undefined : { model_row_id: rowId },
			created_at: null,
			streaming: true,
			sessionEntrance: fresh ? freshMessageEntrance() : undefined,
			toolItems: [],
			reasoning: ''
		};
	}
	async function refreshServerRunSnapshot(): Promise<ChatRunDescriptor[]> {
		const requestToken = token, requestProject = projectId, generation = streamGeneration;
		if (!requestToken || !requestProject || $projectSwitching) return [];
		try {
			const payload = await api.get<unknown[]>('/api/v1/chat/runs?active=true', requestToken, requestProject);
			if (destroyed || generation !== streamGeneration || projectId !== requestProject || $projectSwitching) return [];
			const runs = payload.map(parseChatRunDescriptor);
			runningConversationIds = new Set(
				runs.flatMap((run) => (run.conversation_id ? [run.conversation_id] : []))
			);
			const attachedCompaction = currentRun?.run_kind === 'compaction' ? currentRun : null;
			if (attachedCompaction && activeConvId === attachedCompaction.conversation_id && !tempMode) {
				const active =
					runs.find((run) => run.run_id === attachedCompaction.run_id && run.run_kind === 'compaction') ??
					runs.find(
						(run) =>
							run.run_kind === 'compaction' &&
							run.conversation_id === attachedCompaction.conversation_id
					);
				if (!active || active.status === 'completed' || active.status === 'failed' || active.status === 'canceled') {
					currentRun = null;
					compactionFollowRunId = null;
					manualCompacting = false;
					contextPhase = active?.status === 'failed' ? 'failed' : 'ready';
					contextCause = null;
					setConversationRun(attachedCompaction.conversation_id!, false);
					void executeContextPreview();
				} else {
					currentRun = active;
					manualCompacting = true;
					contextPhase = 'compacting';
					contextCause = 'manual';
					setConversationRun(active.conversation_id!, true);
					if (!compactionFollowRunId) void followCompactionRun(active, streamGeneration);
				}
			}
			return runs;
		} catch {
			// A transient snapshot failure must not block loading durable history.
			return [];
		}
	}

	interface PendingTitleTracker {
		conversationId: string;
		startedAt: number;
		nextPollAt: number;
		inFlight: boolean;
	}
	const pendingTitleTrackers = new Map<string, PendingTitleTracker>();
	let titlePollingGeneration = 0;
	let activeTitlePollRequests = 0;
	let titlePollTimer: ReturnType<typeof setInterval> | null = null;

	function checkAndStartPendingTitlePolling() {
		if (navigator.onLine === false || (typeof document !== 'undefined' && document.visibilityState !== 'visible')) {
			stopTitlePolling();
			return;
		}
		const now = Date.now();
		for (const c of conversations) {
			if (c.title_status === 'pending' && !pendingTitleTrackers.has(c.id)) {
				pendingTitleTrackers.set(c.id, {
					conversationId: c.id,
					startedAt: now,
					nextPollAt: now,
					inFlight: false
				});
			}
		}
		for (const [id] of pendingTitleTrackers) {
			const c = conversations.find((conv) => conv.id === id);
			if (!c || c.title_status !== 'pending') {
				pendingTitleTrackers.delete(id);
			}
		}
		if (pendingTitleTrackers.size > 0 && !titlePollTimer) {
			titlePollTimer = setInterval(pollPendingTitlesTick, 1000);
			void pollPendingTitlesTick();
		} else if (pendingTitleTrackers.size === 0 && titlePollTimer) {
			stopTitlePolling();
		}
	}

	function stopTitlePolling() {
		if (titlePollTimer) {
			clearInterval(titlePollTimer);
			titlePollTimer = null;
		}
	}

	function teardownAllTitlePolling() {
		stopTitlePolling();
		titlePollingGeneration += 1;
		pendingTitleTrackers.clear();
		activeTitlePollRequests = 0;
	}

	async function pollPendingTitlesTick() {
		if (destroyed || !token || !projectId) {
			stopTitlePolling();
			return;
		}
		if (navigator.onLine === false || (typeof document !== 'undefined' && document.visibilityState !== 'visible')) {
			stopTitlePolling();
			return;
		}
		const now = Date.now();
		const trackers = [...pendingTitleTrackers.values()].sort((a, b) => a.nextPollAt - b.nextPollAt);
		for (const tracker of trackers) {
			if (tracker.inFlight || now < tracker.nextPollAt) continue;
			if (activeTitlePollRequests >= 4) {
				break;
			}
			tracker.inFlight = true;
			// A slow provider/queue is still pending; only the server can declare failure.
			tracker.nextPollAt = now + (now - tracker.startedAt >= 30_000 ? 15_000 : 1_000);
			void pollSingleTitle(tracker.conversationId, titlePollingGeneration);
		}
		if (pendingTitleTrackers.size === 0) {
			stopTitlePolling();
		}
	}

	async function pollSingleTitle(convId: string, generation = titlePollingGeneration) {
		if (!token || !projectId || destroyed) return;
		activeTitlePollRequests += 1;
		try {
			const updated = await api.get<Conversation>(`/api/v1/chat/conversations/${convId}`, token, projectId);
			if (destroyed || generation !== titlePollingGeneration) return;
			const current = conversations.find((c) => c.id === convId);
			if (!current) {
				pendingTitleTrackers.delete(convId);
				return;
			}
			const currentRev = current.title_revision ?? 0;
			const updatedRev = updated.title_revision ?? 0;
			if (updatedRev >= currentRev) {
				conversations = conversations.map((c) =>
					c.id === convId ? mergeConversationMetadata(c, updated) : c
				);
				const merged = conversations.find((c) => c.id === convId);
				if (merged?.title_status !== 'pending') {
					pendingTitleTrackers.delete(convId);
				}
			}
		} catch {
			// Transient poll failure ignored
		} finally {
			if (generation === titlePollingGeneration) {
				activeTitlePollRequests = Math.max(0, activeTitlePollRequests - 1);
				const tracker = pendingTitleTrackers.get(convId);
				if (tracker) {
					tracker.inFlight = false;
					tracker.nextPollAt = Date.now() + (Date.now() - tracker.startedAt >= 30_000 ? 15_000 : 1_000);
				}
			}
		}
	}

	function mergeConversationMetadata(existing: Conversation, incoming: Conversation): Conversation {
		const existingRev = existing.title_revision ?? 0;
		const incomingRev = incoming.title_revision ?? 0;
		if (existingRev > incomingRev) {
			return {
				...incoming,
				title: existing.title,
				title_status: existing.title_status,
				title_revision: existing.title_revision,
				title_source: existing.title_source
			};
		}
		if (
			existingRev === incomingRev &&
			(existing.title_status === 'ready' || existing.title_status === 'failed' || existing.title_status === 'unavailable') &&
			(incoming.title_status === 'pending' || incoming.title_status === 'idle')
		) {
			return {
				...incoming,
				title: existing.title,
				title_status: existing.title_status,
				title_revision: existing.title_revision,
				title_source: existing.title_source
			};
		}
		return incoming;
	}

	function reconcileConversationsList(loaded: Conversation[], requestEpoch = localMutationEpoch) {
		const existingMap = new Map(conversations.map((c) => [c.id, c]));
		const loadedIds = new Set(loaded.map((c) => c.id));

		const reconciled: Conversation[] = loaded.map((item) => {
			const existing = existingMap.get(item.id);
			return existing ? mergeConversationMetadata(existing, item) : item;
		});

		if (newlyCreatedConversationId && !loadedIds.has(newlyCreatedConversationId)) {
			if (requestEpoch >= newlyCreatedConversationEpoch) {
				newlyCreatedConversationId = null;
			} else {
				const newConv = existingMap.get(newlyCreatedConversationId);
				if (newConv) reconciled.unshift(newConv);
			}
		}

		conversations = reconciled;
		checkAndStartPendingTitlePolling();
	}

	let refreshScheduled = false;
	function scheduleMetadataRefresh() {
		if (refreshScheduled) return;
		refreshScheduled = true;
		queueMicrotask(() => {
			refreshScheduled = false;
			void refreshConversationsMetadata();
		});
	}
	async function refreshConversationsMetadata() {
		if (!token || !projectId || destroyed) return;
		const reqEpoch = localMutationEpoch;
		const owner = $chatDomainScope;
		try {
			const loaded = await api.get<Conversation[]>('/api/v1/chat/conversations', token, projectId);
			if (destroyed || owner !== $chatDomainScope) return;
			if (reqEpoch !== localMutationEpoch) {
				scheduleMetadataRefresh();
				return;
			}
			reconcileConversationsList(loaded, reqEpoch);
		} catch {
			// Transient refresh failure ignored
		}
	}
	async function restoreInitialSelection() {
		if (!token || !projectId || !historyOwner) return;
		const owner = $chatDomainScope;
		const requestProject = projectId;
		const storageOwner = historyOwner;
		const capturedSelectionGeneration = selectionGeneration;
		const capturedMutationEpoch = localMutationEpoch;
		const capturedActiveConversationId = activeConvId;
		try {
			const [loaded, activeRuns] = await Promise.all([
				api.get<Conversation[]>('/api/v1/chat/conversations', token, projectId),
				refreshServerRunSnapshot()
			]);
			if (destroyed || owner !== $chatDomainScope) return;
			if (
				selectionGeneration !== capturedSelectionGeneration ||
				localMutationEpoch !== capturedMutationEpoch ||
				activeConvId !== capturedActiveConversationId
			) {
				// A late initial response may refresh metadata, but must never
				// select/detach a conversation created or selected meanwhile.
				if (localMutationEpoch === capturedMutationEpoch) {
					reconcileConversationsList(loaded, capturedMutationEpoch);
				} else {
					scheduleMetadataRefresh();
				}
				return;
			}
			reconcileConversationsList(loaded, capturedMutationEpoch);
			if (projectRoute !== undefined || initialWorkspaceId !== null) {
				if (initialWorkspaceId !== null) clearActiveConversationId(storageOwner);
				return;
			}
			let savedThread: string | null = null;
			if (requestProject === projectId && !$projectSwitching) {
				try { savedThread = sessionStorage.getItem(tempThreadStorageKey()); } catch { /* Storage is optional. */ }
			}
			if (savedThread) {
				await restoreTemporaryThread(savedThread, capturedSelectionGeneration);
				return;
			}
			const savedId = loadActiveConversationId(storageOwner);
			const savedConversation = savedId ? conversations.find((c) => c.id === savedId) : undefined;
			const activeConversation = (requestProject === projectId ? activeRuns : [])
				.map((run) => (run.conversation_id ? conversations.find((c) => c.id === run.conversation_id) : undefined))
				.find((c): c is Conversation => Boolean(c));
			const conversation = savedConversation ?? activeConversation;
			if (conversation) void selectConversation(conversation);
			else if (savedId) clearActiveConversationId(storageOwner);
		} catch (e) {
			if (!destroyed && owner === $chatDomainScope) error = e instanceof Error ? e.message : t('panel.errors.loadConversations');
		}
	}

	function mergeTemporarySnapshot(snapshot: TemporarySnapshot, append: boolean, activeRunId: string | null): void {
		const incoming: DisplayMessage[] = snapshot.messages ?? (snapshot.public_history ?? []).map((turn, index) => ({
			id: `temp:${snapshot.temp_thread_id}:${index}`, role: turn.role, parts: turn.parts,
			content: turn.parts.filter((part): part is Extract<ChatPart, { type: 'text' }> => part.type === 'text').map((part) => part.text).join('\n'),
			reasoning: turn.parts.filter((part): part is Extract<ChatPart, { type: 'reasoning' }> => part.type === 'reasoning' && part.visibility === 'user').map((part) => part.text).join('\n'),
			conversation_id: '', parent_id: null, created_at: null
		}));
		const messages = new Map<string, DisplayMessage>((append ? tempMessages : []).map((message) => [message.id, message]));
		for (const message of incoming) {
			if (message.execution?.run_id) {
				for (const [id, previous] of messages) {
					if (id !== message.id && previous.role === message.role && previous.execution?.run_id === message.execution.run_id) messages.delete(id);
				}
			}
			const previous = messages.get(message.id);
			messages.set(message.id, { ...previous, ...message, execution: message.execution ?? previous?.execution });
		}
		tempMessages = [...messages.values()].sort((a, b) => {
			const left = a.temporary_history_order ?? [Number.MAX_SAFE_INTEGER, 0, 0];
			const right = b.temporary_history_order ?? [Number.MAX_SAFE_INTEGER, 0, 0];
			return left[0] - right[0] || left[1] - right[1] || left[2] - right[2];
		});
		const inspections = new Map<string, TemporaryInspection>((append ? tempUnpositionedRuns : []).map((run) => [run.run_id, run]));
		const runSnapshots = [...(snapshot.unpositioned_runs ?? [])];
		const latestExecution = snapshot.latest_run_execution;
		if (latestExecution && !runSnapshots.some((run) => run.run_id === latestExecution.run_id)) {
			runSnapshots.push({ ...latestExecution, input_parts: [], parts: [], order_unknown: true });
		}
		for (const run of runSnapshots) {
			inspections.set(run.run_id, {
				run_id: run.run_id, run_kind: run.run_kind, order_unknown: run.order_unknown, input_parts: run.input_parts,
				message: {
					id: `inspection:${run.run_id}`, role: 'assistant', conversation_id: '', parent_id: null, created_at: null,
					model_name: run.model_name, parts: run.parts,
					content: run.parts.filter((part): part is Extract<ChatPart, { type: 'text' }> => part.type === 'text').map((part) => part.text).join('\n'),
					execution: {
						run_id: run.run_id, status: run.status, started_at: run.started_at, last_seq: run.last_seq,
						activity: run.activity, activity_status: run.activity_status, activity_error_code: run.activity_error_code
					}
				}
			});
		}
		for (const message of tempMessages) if (message.execution?.run_id) inspections.delete(message.execution.run_id);
		tempUnpositionedRuns = [...inspections.values()];
		const executionSnapshots = [...incoming.flatMap((message) => message.execution ?? []), ...runSnapshots];
		for (const execution of executionSnapshots) {
			if (!execution.run_id || !Array.isArray(execution.activity) || execution.activity_status === 'unavailable') continue;
			const terminal = execution.activity.some((item) => item.kind === 'terminal');
			const decided = new Set(execution.activity.flatMap((item) => item.kind === 'approval' && item.decision !== null ? [item.callId] : []));
			pendingToolApprovals = pendingToolApprovals.filter(
				(approval) => approval.runId !== execution.run_id || (!terminal && !decided.has(approval.callId))
			);
		}
		const activeExecution = activeRunId ? executionSnapshots.find(
			(execution) => execution.run_id === activeRunId && Array.isArray(execution.activity)
		) : null;
		if (activeRunId && activeExecution?.activity && activeExecution.activity_status !== 'unavailable') {
			const restored: PendingToolApproval[] = [];
			if (!activeExecution.activity.some((item) => item.kind === 'terminal')) {
				for (const item of activeExecution.activity) {
					if (item.kind !== 'approval' || item.decision !== null || !item.name || !item.expiresAt ||
						!['read', 'workspace_write', 'process', 'external_mutation'].includes(item.effect ?? '')) continue;
					restored.push({
						runId: activeRunId, callId: item.callId, name: item.name,
						effect: item.effect as PendingToolApproval['effect'], argumentKeys: Object.keys(item.arguments),
						preview: item.preview, expiresAt: item.expiresAt
					});
				}
			}
			pendingToolApprovals = [...pendingToolApprovals.filter((approval) => approval.runId !== activeRunId), ...restored];
		}
		tempRunHistoryAfter = snapshot.run_history_after ?? null;
		tempRunHistoryRevision = snapshot.run_history_revision ?? null;
		tempRunHistoryHasMore = snapshot.run_history_has_more ?? false;
	}

	async function restoreTemporaryThread(threadId: string, selection: number, append = false): Promise<void> {
		const requestToken = token;
		const requestProjectId = projectId;
		const requestUserId = $auth.userId;
		const requestHomeId = $auth.identityDomainId;
		if (!requestToken || !requestProjectId || tempRunHistoryLoading || (append && streaming)) return;
		const params = new URLSearchParams();
		if (append && tempRunHistoryAfter) params.set('run_after', tempRunHistoryAfter);
		if (append && tempRunHistoryRevision) params.set('run_revision', tempRunHistoryRevision);
		const selectedRun = append ? tempMessages.findLast((message) => message.execution?.run_id)?.execution?.run_id : null;
		if (selectedRun) params.set('run_include', selectedRun);
		tempRunHistoryLoading = true;
		try {
			const suffix = params.size ? `?${params}` : '';
			const snapshot = await api.get<TemporarySnapshot>(
				`/api/v1/chat/temp-threads/${encodeURIComponent(threadId)}${suffix}`, requestToken, requestProjectId
			);
			if (destroyed || selection !== selectionGeneration || token !== requestToken ||
				projectId !== requestProjectId || $auth.userId !== requestUserId ||
				$auth.identityDomainId !== requestHomeId || !$authReady || $projectSwitching) return;
			if (snapshot.temp_thread_id !== threadId) throw new Error(t('panel.errors.loadMessages'));
			if (append && streaming) return;
			tempRunHistoryError = null;
			tempMode = true;
			activeConvId = null;
			rememberTempThread(threadId);
			const descriptor = snapshot.active_run ? parseChatRunDescriptor(snapshot.active_run) : null;
			mergeTemporarySnapshot(snapshot, append, descriptor?.run_id ?? null);
			if (append) return;
			if (!descriptor) return;
			if (descriptor.run_kind === 'compaction') {
				currentRun = descriptor;
				manualCompacting = true;
				void followCompactionRun(descriptor, streamGeneration);
				return;
			}
			streaming = true;
			currentRun = descriptor;
			if (snapshot.active_run_positioned !== true) {
				let inspection = tempUnpositionedRuns.find((run) => run.run_id === descriptor.run_id);
				if (!inspection) {
					tempUnpositionedRuns = [...tempUnpositionedRuns, {
						run_id: descriptor.run_id, run_kind: descriptor.run_kind, order_unknown: true, input_parts: [],
						message: newAssistantDraft(null, false)
					}];
					inspection = tempUnpositionedRuns[tempUnpositionedRuns.length - 1];
				}
				const draft = inspection.message;
				draft.streaming = true;
				void followRun(descriptor, draft, (metrics) => { draft.metrics = metrics; }, streamGeneration, null);
				return;
			}
			const previous = tempMessages.find((message) => message.role === 'assistant' && message.execution?.run_id === descriptor.run_id);
			const base = tempMessages.filter((message) => message.role !== 'assistant' || message.execution?.run_id !== descriptor.run_id);
			stream = { base, assistant: { ...newAssistantDraft(null, false), execution: previous?.execution, temporary_history_order: previous?.temporary_history_order }, conversationId: null, temp: true };
			const draft = stream.assistant;
			void followRun(descriptor, draft, (metrics) => {
				tempMessages = [...base, { ...draft, streaming: false, metrics }];
			}, streamGeneration, null);
		} catch (cause) {
			if (destroyed || selection !== selectionGeneration || token !== requestToken ||
				projectId !== requestProjectId || $auth.userId !== requestUserId ||
				$auth.identityDomainId !== requestHomeId || !$authReady || $projectSwitching) return;
			if (append && cause instanceof ApiError && cause.status === 409) {
				tempRunHistoryAfter = null;
				tempRunHistoryRevision = null;
				tempRunHistoryHasMore = true;
			}
			tempRunHistoryError = chatFailureMessage(cause, t('panel.errors.loadMessages'));
		} finally {
			if (!destroyed && selection === selectionGeneration && projectId === requestProjectId && $auth.userId === requestUserId) tempRunHistoryLoading = false;
		}
	}

	async function loadConversations() {
		await refreshConversationsMetadata();
	}
	async function searchConversations(query: string): Promise<Conversation[]> {
		if (!token || !projectId) return [];
		const owner = $chatDomainScope;
		const params = new URLSearchParams({ q: query, limit: '20' });
		const result = await api.get<Conversation[]>(`/api/v1/chat/conversations/search?${params}`, token, projectId);
		return !destroyed && owner === $chatDomainScope ? result : [];
	}
	async function loadModels() {
		const generation = ++modelRequestGeneration;
		const requestToken = token;
		const requestProject = projectId;
		if (!requestToken || !requestProject || destroyed || $projectSwitching) return;
		const owner = $chatDomainScope;
		const current = () => !destroyed && owner === $chatDomainScope && generation === modelRequestGeneration
			&& token === requestToken && projectId === requestProject && !$projectSwitching;
		const experience = beginExperienceLoad('lumen', 'resource.list');
		experienceState(experience, 'loading', 0);
		modelsRefreshing = true;
		modelsError = '';
		try {
			const loaded = await api.withExperience(experience).get<AvailableModel[]>('/api/v1/chat/models', requestToken, requestProject);
			if (!current()) { experienceDiscarded(experience, 'stale'); return; }
			models = loaded.filter((model) => model.model_kind === undefined || model.model_kind === 'text');
			const selected = resolveCatalogModel(models, selectedModelId);
			if (selectedModelId === null || !selected) {
				let saved: AvailableModel | null | undefined;
				try {
					if (typeof localStorage !== 'undefined') saved = restoreChatModel(models, localStorage);
				} catch {
					// Browser storage is optional.
				}
				selectReadyModel(saved === undefined ? defaultChatModel(models, modelBillingReady) : saved);
				const restoredModel = resolveCatalogModel(models, selectedModelId);
				const storedTier = saved === undefined ? 'default' : typeof localStorage === 'undefined' ? null : readStoredTier(localStorage);
				selectedTier = restoredModel && storedTier && tierPosition(restoredModel, storedTier) !== null ? storedTier : null;
				syncSelectedModel();
			} else if (!modelBillingReady(selected)) {
				selectReadyModel(selected);
			}
			experienceState(experience, models.length ? 'ready' : 'empty', 0);
			void experienceApplied(experience, {}, current);
		} catch (caught) {
			if (current()) {
				// ApiError.message may be an unparsed proxy body; never display it here.
				modelsError = caught instanceof ApiError
					? t('panel.errors.refreshModelsHttp', { status: caught.status })
					: t('panel.errors.refreshModels');
				experienceState(experience, 'error', 0);
				experienceMessage(experience, { ...resolveExperienceMessage('chat-panel', caught instanceof ApiError ? 'panel.errors.refreshModelsHttp' : 'panel.errors.refreshModels'), tone: 'danger' });
				const displayedError = modelsError;
				void experienceApplied(experience, {}, () => current() && modelPickerOpen && modelsError === displayedError);
			}
		} finally {
			if (current()) modelsRefreshing = false;
		}
	}
	function normalizeMessagePage(page: MessagesResponse): MessagesResponse {
		return {
			...page,
			messages: (page.messages ?? []).map((message) => ({
				...message,
				id: String(message.id),
				parent_id: message.parent_id === null ? null : String(message.parent_id),
				content: message.content ?? ''
			}))
		};
	}

	function historyRequestIsCurrent(
		convId: string,
		selection: number,
		mutationEpoch: number,
		owner: typeof $chatDomainScope
	): boolean {
		return !destroyed && !tempMode && activeConvId === convId && selectionGeneration === selection &&
			localMutationEpoch === mutationEpoch && owner === $chatDomainScope;
	}

	function applyHistoryPages(pages: MessagesResponse[], clearNewActivity: boolean): void {
		historyPages = pages;
		allMessages = pages.flatMap((page) => page.messages);
		const leaf = pages[pages.length - 1]?.active_leaf_id ?? null;
		activeLeafId = leaf === null ? null : String(leaf);
		if (clearNewActivity) historyNewActivity = false;
		syncSelectedModel();
	}

	async function requestMessagePage(
		convId: string,
		params: URLSearchParams,
		requestToken: string,
		requestProjectId: string,
		experience?: ExperienceContext
	): Promise<MessagesResponse> {
		const response = await api.withExperience(experience).get<MessagesResponse>(
			`/api/v1/chat/conversations/${convId}/messages?${params}`,
			requestToken,
			requestProjectId
		);
		return normalizeMessagePage(response);
	}

	async function replaceHistoryWindow(
		selection = selectionGeneration,
		experience = beginExperienceLoad('lumen', 'resource.detail')
	): Promise<boolean> {
		const convId = activeConvId;
		const requestToken = token;
		const requestProjectId = projectId;
		const owner = $chatDomainScope;
		if (!convId || !requestToken || !requestProjectId || historyLoading) return false;
		const mutationEpoch = localMutationEpoch;
		historyLoading = true;
		experienceState(experience, 'loading', 1);
		try {
			const params = new URLSearchParams({ anchor: 'latest', limit: String(HISTORY_PAGE_SIZE) });
			const page = await requestMessagePage(convId, params, requestToken, requestProjectId, experience);
			if (!historyRequestIsCurrent(convId, selection, mutationEpoch, owner)) { experienceDiscarded(experience, 'stale'); return false; }
			applyHistoryPages([page], true);
			experienceState(experience, allMessages.length ? 'ready' : 'empty', 1);
			void experienceApplied(experience, {}, () => historyRequestIsCurrent(convId, selection, mutationEpoch, owner));
			return true;
		} catch (cause) {
			if (historyRequestIsCurrent(convId, selection, mutationEpoch, owner)) {
				error = cause instanceof Error ? cause.message : t('panel.errors.loadHistory');
				experienceState(experience, 'error', 1);
				const displayedError = error;
				void experienceApplied(experience, {}, () => historyRequestIsCurrent(convId, selection, mutationEpoch, owner) && error === displayedError);
			}
			return false;
		} finally {
			if (!destroyed && activeConvId === convId && selectionGeneration === selection) historyLoading = false;
		}
	}

	async function loadMessages(convId: string, selection = selectionGeneration, experience?: ExperienceContext): Promise<boolean> {
		if (activeConvId !== convId) return false;
		return replaceHistoryWindow(selection, experience);
	}

	async function loadHistoryDirection(direction: 'before' | 'after'): Promise<void> {
		const convId = activeConvId;
		const cursor = direction === 'before' ? historyBeforeCursor : historyAfterCursor;
		const hasMore = direction === 'before' ? historyHasBefore : historyHasAfter;
		const requestToken = token;
		const requestProjectId = projectId;
		const owner = $chatDomainScope;
		if (!convId || !cursor || !hasMore || !requestToken || !requestProjectId || historyLoading) return;
		const selection = selectionGeneration;
		const mutationEpoch = localMutationEpoch;
		historyLoading = true;
		try {
			const page = await requestMessagePage(
				convId,
				new URLSearchParams({ cursor, limit: String(HISTORY_PAGE_SIZE) }),
				requestToken,
				requestProjectId
			);
			if (!historyRequestIsCurrent(convId, selection, mutationEpoch, owner)) return;
			const next = direction === 'before' ? [page, ...historyPages] : [...historyPages, page];
			if (next.length > HISTORY_WINDOW_PAGES) {
				if (direction === 'before') next.pop();
				else next.shift();
			}
			applyHistoryPages(next, false);
		} catch (cause) {
			if (!historyRequestIsCurrent(convId, selection, mutationEpoch, owner)) return;
			if (cause instanceof ApiError && cause.status === 409) {
				error = t('panel.errors.historyChanged');
				try {
					const latest = await requestMessagePage(
						convId,
						new URLSearchParams({ anchor: 'latest', limit: String(HISTORY_PAGE_SIZE) }),
						requestToken,
						requestProjectId
					);
					if (historyRequestIsCurrent(convId, selection, mutationEpoch, owner)) {
						applyHistoryPages([latest], true);
					}
				} catch (recoveryCause) {
					if (historyRequestIsCurrent(convId, selection, mutationEpoch, owner)) {
						error = recoveryCause instanceof Error ? recoveryCause.message : t('panel.errors.loadLatestHistory');
					}
				}
				return;
			}
			error = cause instanceof Error ? cause.message : t('panel.errors.loadHistory');
		} finally {
			if (!destroyed && activeConvId === convId && selectionGeneration === selection) historyLoading = false;
		}
	}

	async function refreshHistoryAfterRun(
		conversationId: string,
		selection = selectionGeneration,
		experience?: ExperienceContext
	): Promise<boolean> {
		if (activeConvId !== conversationId || tempMode) return false;
		if (historyHasAfter || historyLoading) {
			historyNewActivity = true;
			return false;
		}
		const loaded = await loadMessages(conversationId, selection, experience);
		return loaded;
	}

	function syncSelectedModel() {
		const message = lastAssistantModel(allMessages);
		const legacyName = message?.model_name ?? activeConv?.model_name;
		const rowId = message?.execution?.model_row_id;
		if (rowId != null || legacyName) selectReadyModel(resolveCatalogModel(models, rowId, legacyName) ?? null);
	}

	async function loadUsage() {
		if (!token || !projectId) return;
		const requestToken = token, requestProject = projectId, generation = streamGeneration;
		try {
			const next = await api.get<ChatUsage>('/api/v1/chat/usage', requestToken, requestProject);
			if (!destroyed && requestProject === projectId && generation === streamGeneration && !$projectSwitching) usage = next;
		} catch {
			/* 사용량 위젯은 실패해도 채팅에 영향 없음 */
		}
	}

	async function loadAgents() {
		if (!token || !projectId) return;
		const owner = $chatDomainScope;
		try {
			const next = await api.get<Agent[]>('/api/v1/chat/agents', token, projectId);
			if (destroyed || owner !== $chatDomainScope) return;
			agents = next;
			// 바인딩된 에이전트가 삭제/변경됐으면 동기화
			if (activeAgent) {
				const fresh = agents.find((a) => a.id === activeAgent!.id);
				activeAgent = fresh ?? null;
			}
		} catch {
			/* 에이전트 로드 실패는 채팅 자체를 막지 않음 */
		}
	}

	async function loadWorkspaces() {
		if (!token || !projectId) return;
		const owner = $chatDomainScope;
		try {
			const next = await api.get<Workspace[]>('/api/v1/chat/workspaces', token, projectId);
			if (!destroyed && owner === $chatDomainScope) workspaces = next;
		} catch {
			/* 프로젝트 로드 실패는 채팅 자체를 막지 않음 */
		}
	}
	async function loadToolsAndMcp(owner: typeof $chatDomainScope, requestToken: string, requestProject: string) {
		const controller = new AbortController();
		toolController = controller;
		const current = () => !destroyed && owner === $chatDomainScope && !controller.signal.aborted;
		// Keep catalogue requests sequential to avoid exhausting the chat DB pool.
		for (const [path, publish] of [
			['/api/v1/chat/custom-tools', (items: { id: number; name: string }[]) => { availableTools = items; }],
			['/api/v1/chat/mcp-servers?active_only=true', (items: { id: number; name: string }[]) => { availableMcp = items; }],
			['/api/v1/chat/skills', (items: { id: number; name: string }[]) => { availableSkills = items; }],
		] as const) {
			if (!current()) return;
			try {
				const items = await api.get<{ id: number; name: string }[]>(path, requestToken, requestProject, { refresh: true, signal: AbortSignal.any([controller.signal, AbortSignal.timeout(30_000)]), suppressAuthRedirect: true });
				if (!current()) return;
				publish(items);
			} catch {
				if (!current()) return;
				publish([]);
			}
		}
	}

	// --- 프로젝트(workspace) CRUD (프로젝트 뷰에서 호출) ---
	async function createWorkspace(payload: WorkspacePayload): Promise<boolean> {
		if (!canChat) return false;
		if (!token || !projectId) return false;
		try {
			await api.post('/api/v1/chat/workspaces', payload, token, projectId);
			await loadWorkspaces();
			toast.success(t('panel.toast.projectCreated'));
			return true;
		} catch (e) {
			toast.error(e instanceof ApiError ? e.message : t('panel.errors.saveProject'));
			return false;
		}
	}
	async function updateWorkspace(id: number, payload: WorkspacePayload): Promise<boolean> {
		if (!canChat) return false;
		if (!token || !projectId) return false;
		try {
			await api.patch(`/api/v1/chat/workspaces/${id}`, payload, token, projectId);
			await loadWorkspaces();
			toast.success(t('panel.toast.projectUpdated'));
			return true;
		} catch (e) {
			toast.error(e instanceof ApiError ? e.message : t('panel.errors.saveProject'));
			return false;
		}
	}
	async function deleteWorkspace(w: Workspace): Promise<boolean> {
		if (!token || !projectId) return false;
		if (!(await confirmDialog(t('panel.dialog.deleteProject', { name: w.name }))))
			return false;
		try {
			if (!$serviceCapabilities('lumen-history_editor')) return false;
			await api.delete(`/api/v1/chat/workspaces/${w.id}`, token, projectId);
			await loadWorkspaces();
			await loadConversations();
			toast.success(t('panel.toast.projectDeleted'));
			return true;
		} catch (e) {
			toast.error(e instanceof ApiError ? e.message : t('panel.errors.deleteProject'));
			return false;
		}
	}

	// 프로젝트 뷰에서 새 채팅으로 전환할 때 assignment를 URL로 전달해 새 route instance에도 보존한다.
	function newInProject(workspaceId: number) {
		void goto(`/dashboard/chat?workspace=${workspaceId}`);
	}

	// 대화를 프로젝트에 배정/해제하고 로컬 목록을 낙관적으로 갱신(사이드바 재그룹핑).
	async function assignWorkspace(conv: Conversation, workspaceId: number | null) {
		if (!canChat) return;
		if (!token || !projectId || conv.workspace_id === workspaceId) return;
		const prev = conv.workspace_id;
		localMutationEpoch += 1;
		conversations = conversations.map((c) =>
			c.id === conv.id ? { ...c, workspace_id: workspaceId } : c
		);
		try {
			await api.patch(
				`/api/v1/chat/conversations/${conv.id}/workspace`,
				{ workspace_id: workspaceId },
				token,
				projectId
			);
		} catch (e) {
			// 실패 시 롤백
			localMutationEpoch += 1;
			conversations = conversations.map((c) =>
				c.id === conv.id ? { ...c, workspace_id: prev } : c
			);
			error = e instanceof Error ? e.message : t('panel.errors.assignProject');
		}
	}

	function bindAgent(agent: Agent) {
		if (!canChat || !canTools) return;
		activeAgent = agent;
	}
	function unbindAgent() {
		activeAgent = null;
	}

	// --- 대화 선택/생성 ---
	async function selectConversation(conv: Conversation) {
		leaveProjectsRoute();
		closeSidebarOnMobile();
		if (!tempMode && activeConvId === conv.id && (historyPages.length > 0 || historyLoading)) return;
		detachLocalStream();
		const selection = ++selectionGeneration;
		rememberTempThread(null);
		pendingWorkspaceId = null;
		tempMode = false;
		historyPages = [];
		historyNewActivity = false;
		historyLoading = false;
		closeSidebarOnMobile();
		metricsById.clear(); // 런타임 tok/s 계측값은 대화 전환 시 초기화(누적 방지)
		allMessages = [];
		activeConvId = conv.id;
		if (historyOwner) saveActiveConversationId(historyOwner, conv.id);
		if (conv.model_name) {
			selectedModelId = resolveCatalogModel(models, null, conv.model_name)?.id ?? null;
			selectedTier = null;
		}
		error = null;
		contextError = null;
		contextPhase = 'ready';
		contextBeforeTokens = null;
		contextCause = null;
		contextAfterTokens = null;
		void executeContextPreview();
		try {
			if (await loadMessages(conv.id, selection)) void resumeActiveRun(conv.id);
		} catch (e) {
			if (selection === selectionGeneration && activeConvId === conv.id) {
				error = e instanceof Error ? e.message : t('panel.errors.loadMessages');
			}
		}
	}
	function newConversation() {
		leaveProjectsRoute();
		detachLocalStream();
		selectionGeneration += 1;
		rememberTempThread(null);
		pendingWorkspaceId = null;
		tempMode = false;
		historyPages = [];
		historyNewActivity = false;
		historyLoading = false;
		closeSidebarOnMobile();
		metricsById.clear();
		activeConvId = null;
		newlyCreatedConversationId = null;
		if (historyOwner) clearActiveConversationId(historyOwner);
		allMessages = [];
		activeLeafId = null;
		tempMessages = [];
		error = null;
		contextState = null;
		contextError = null;
		contextPhase = 'ready';
		contextBeforeTokens = null;
		contextAfterTokens = null;
		contextCause = null;
	}
	function toggleTempChat() {
		if (tempToggleLocked) return;
		if (tempMode) {
			invalidateContextPreview();
			tempMode = false;
			rememberTempThread(null);
			contextState = null;
			contextError = null;
			contextPhase = 'ready';
			contextCause = null;
			return;
		}
		leaveProjectsRoute();
		detachLocalStream();
		selectionGeneration += 1;
		pendingWorkspaceId = null;
		closeSidebarOnMobile();
		tempMode = true;
		historyPages = [];
		historyNewActivity = false;
		historyLoading = false;
		rememberTempThread(null);
		if (historyOwner) clearActiveConversationId(historyOwner);
		activeConvId = null;
		allMessages = [];
		activeLeafId = null;
		tempMessages = [];
		error = null;
		contextState = null;
		contextError = null;
		contextPhase = 'ready';
		contextCause = null;
	}

	// --- Context preview & compaction ---
	let previewAbortController: AbortController | null = null;
	let previewGeneration = 0;
	let previewDebounceTimer: ReturnType<typeof setTimeout> | null = null;

	function invalidateContextPreview() {
		previewGeneration += 1;
		previewAbortController?.abort();
		previewAbortController = null;
		if (previewDebounceTimer) {
			clearTimeout(previewDebounceTimer);
			previewDebounceTimer = null;
		}
		contextLoading = false;
	}

	function previewParts(emptyDraft: boolean): UserInputPart[] {
		return emptyDraft
			? []
			: [
					...(input.trim() ? [{ type: 'text' as const, text: input.trim() }] : []),
					...toInputParts(attachments)
				].slice(0, 32);
	}

	function previewSnapshot(emptyDraft: boolean) {
		const features = selectedFeatureOptions();
		const parts = previewParts(emptyDraft);
		const temp = tempMode;
		const scopeId = temp ? tempThreadId : activeConvId;
		const agentId = activeAgent ? String(activeAgent.id) : null;
		const route = selectedModelObj ? modelRequest(selectedModelObj) : null;
		const key = JSON.stringify({
			projectId,
			token,
			temp,
			scopeId,
			model: route,
			effort,
			agentId,
			skills: selectedSkillIds,
			features,
			parts,
			emptyDraft
		});
		return {
			key,
			path: temp
				? `/api/v1/chat/temp-threads/${tempThreadId}/context-preview`
				: `/api/v1/chat/conversations/${activeConvId}/context-preview`,
			body: {
				...route,
				features,
				reasoning_effort: effort,
				agent_id: agentId ?? undefined,
				skill_ids: selectedSkillIds,
				execution_mode: 'chat',
				parts,
				client_timezone: browserTimezone()
			}
		};
	}

	function isCurrentPreviewSnapshot(key: string): boolean {
		return key === previewSnapshot(false).key || key === previewSnapshot(true).key;
	}

	function scheduleDebouncedContextPreview() {
		contextLoading = true;
		if (previewDebounceTimer) {
			clearTimeout(previewDebounceTimer);
		}
		previewDebounceTimer = setTimeout(() => {
			previewDebounceTimer = null;
			void executeContextPreview();
		}, 400);
	}

	async function executeContextPreview(options?: { emptyDraft?: boolean; experience?: ExperienceContext }): Promise<ContextState | null> {
		if (streaming || destroyed || !token || !projectId) return null;
		const hasScope = Boolean(activeConvId || (tempMode && tempThreadId));
		if (!hasScope || !selectedModelObj) {
			invalidateContextPreview();
			contextState = null;
			return null;
		}

		if (previewDebounceTimer) {
			clearTimeout(previewDebounceTimer);
			previewDebounceTimer = null;
		}
		previewAbortController?.abort();
		const controller = new AbortController();
		previewAbortController = controller;
		const generation = ++previewGeneration;
		const snapshot = previewSnapshot(Boolean(options?.emptyDraft));
		const experience = options?.experience ?? beginExperienceLoad('lumen', 'resource.detail');
		experienceState(experience, 'loading', 2);

		contextLoading = true;
		try {
			const state = await previewChatContext(snapshot.path, snapshot.body, {
				token,
				projectId,
				experience,
				signal: controller.signal
			});

			if (
				controller.signal.aborted ||
				destroyed ||
				generation !== previewGeneration ||
				!isCurrentPreviewSnapshot(snapshot.key)
			) {
				experienceDiscarded(experience, controller.signal.aborted ? 'aborted' : 'stale');
				return null;
			}

			contextState = state;
			contextError = null;
			if (state.active_compaction_run_id) {
				contextPhase = 'compacting';
			} else if (contextPhase === 'compacting' && !manualCompacting) {
				contextPhase = 'ready';
			}
			experienceState(experience, 'ready', 2);
			void experienceApplied(experience, {}, () => !destroyed && !controller.signal.aborted && generation === previewGeneration && isCurrentPreviewSnapshot(snapshot.key));
			return state;
		} catch (caught) {
			if (
				controller.signal.aborted ||
				destroyed ||
				generation !== previewGeneration ||
				!isCurrentPreviewSnapshot(snapshot.key)
			) {
				return null;
			}
			contextState = null;
			const status = caught instanceof ChatHttpError || caught instanceof ApiError ? caught.status : null;
			if (status === 409) {
				contextError = t('panel.context.changed');
			} else if (status === 422) {
				contextError = t('panel.context.invalidSettings');
			} else if (status === 401 || status === 403) {
				contextError = t('panel.context.access');
			} else if (status === 404) {
				contextError = t('panel.context.notFound');
			} else if (status === 429) {
				contextError = limitFailureMessage(caught) ?? t('panel.context.rateLimited');
			} else if (status !== null && status >= 500) {
				contextError = t('panel.context.unavailable');
			} else {
				contextError = t('panel.context.connection');
			}
			return null;
		} finally {
			if (!destroyed && generation === previewGeneration && !controller.signal.aborted) {
				contextLoading = false;
				if (previewAbortController === controller) previewAbortController = null;
			}
		}
	}

	$effect(() => {
		const _in = input;
		const _att = attachments;
		const _model = selectedModelObj;
		const _agent = activeAgent;
		const _tools = selectedToolIds;
		const _mcp = selectedMcpIds;
		const _skills = selectedSkillIds;
		const _effort = effort;
		const _search = searchEnabled;

		contextState = null;
		contextError = null;
		invalidateContextPreview();
		if (!hasContextScope || !_model || streaming || !token || !projectId) return;

		untrack(() => {
			scheduleDebouncedContextPreview();
		});
	});

	async function startManualCompaction() {
		if (!canChat || (activeAgent && !canTools)) return;
		if (!token || !projectId || streaming || preparingRun || manualCompacting || destroyed) return;
		const hasScope = Boolean(activeConvId || (tempMode && tempThreadId));
		if (!hasScope) return;
		const model = selectedModelObj;
		if (!model) return;
		const blocked = modelBlockedError(model);
		if (blocked) {
			contextError = blocked;
			return;
		}
		const prepared = await prepareRunTools(model.id);
		if (!prepared || !ownsRunTools(prepared)) return;

		const experience = beginExperienceAction('lumen', 'start', 'shared.stream');
		experienceState(experience, 'loading', 3);
		const previewState = await executeContextPreview({ emptyDraft: true, experience });
		if (!ownsRunTools(prepared)) { experienceDiscarded(experience, 'stale'); return; }
		if (!previewState) { preparingRun = false; return; }
		if (!previewState.can_compact) {
			contextError = t('panel.compact.noHistory');
			preparingRun = false;
			return;
		}

		const path = tempMode
			? `/api/v1/chat/temp-threads/${tempThreadId}/compactions`
			: `/api/v1/chat/conversations/${activeConvId}/compactions`;

		const body = {
			...modelRequest(model),
			features: selectedFeatureOptions(),
			reasoning_effort: effort,
			agent_id: activeAgent ? String(activeAgent.id) : undefined,
			skill_ids: selectedSkillIds,
			execution_mode: 'chat',
			expected_context_revision: previewState.revision,
			client_timezone: browserTimezone()
		};

		manualCompacting = true;
		contextPhase = 'compacting';
		contextCause = 'manual';
		contextError = null;
		invalidateContextPreview();
		const generation = streamGeneration;

		try {
			assertRunTools(prepared, selectedModelObj?.id);
			preparingRun = false;
			const descriptor = await createChatRun(path, body, {
				token,
				projectId,
				experience,
				idempotencyKey: crypto.randomUUID()
			});
			if (destroyed || generation !== streamGeneration) {
				experienceDiscarded(experience, 'stale');
				return;
			}
			currentRun = descriptor;
			const appliedRun = currentRun;
			void experienceApplied(experience, {}, () => !destroyed && generation === streamGeneration && currentRun === appliedRun);
			await followCompactionRun(descriptor, generation, experience);
		} catch (caught) {
			if (!ownsRunTools(prepared)) { experienceDiscarded(experience, destroyed ? 'unmounted' : 'stale'); return; }
			preparingRun = false;
			manualCompacting = false;
			contextPhase = 'failed';
			contextCause = null;
			if (caught instanceof ChatHttpError && caught.status === 409) {
				contextError = t('panel.context.changed');
				scheduleMetadataRefresh();
				void executeContextPreview({ experience });
			} else {
				contextError = chatFailureMessage(caught, t('panel.errors.compactionFailed'));
			}
		}
	}

	async function followCompactionRun(descriptor: ChatRunDescriptor, generation: number, experience = beginExperienceLoad('lumen', 'shared.stream')) {
		if (compactionFollowRunId === descriptor.run_id) return;
		compactionFollowRunId = descriptor.run_id;
		const controller = new AbortController();
		if (!streamAttachment.attach(controller, generation)) {
			experienceDiscarded(experience, destroyed ? 'unmounted' : 'stale');
			if (compactionFollowRunId === descriptor.run_id) compactionFollowRunId = null;
			return;
		}
		try {
			for await (const evt of followChatRun(descriptor, { token, projectId, signal: controller.signal, experience })) {
				if (destroyed || generation !== streamGeneration) { experienceDiscarded(experience, 'stale'); return; }
				if (evt.type === 'context.updated') {
					contextState = evt.payload.state;
					contextPhase = evt.payload.phase;
					contextBeforeTokens = evt.payload.before_tokens;
					contextAfterTokens = evt.payload.after_tokens;
					contextCause = evt.payload.phase === 'compacting' ? evt.payload.cause : null;
					if (evt.payload.phase === 'compacted') {
						scheduleMetadataRefresh();
					} else if (evt.payload.phase === 'failed') {
						contextError = evt.payload.state.reason_code ?? t('panel.errors.compactionFailed');
					}
				} else if (evt.type === 'run.completed') {
					manualCompacting = false;
					if (currentRun?.run_id === descriptor.run_id) currentRun = null;
					contextPhase = 'compacted';
					contextCause = null;
					experienceState(experience, 'ready', 4);
					void experienceApplied(experience, {}, () => !destroyed && generation === streamGeneration && contextPhase === 'compacted' && currentRun === null);
					scheduleMetadataRefresh();
					void executeContextPreview({ experience });
					if (descriptor.conversation_id && activeConvId === descriptor.conversation_id && !tempMode) {
						await refreshHistoryAfterRun(descriptor.conversation_id, selectionGeneration, experience);
					}
					return;
				} else if (evt.type === 'run.failed' || evt.type === 'run.canceled') {
					manualCompacting = false;
					if (currentRun?.run_id === descriptor.run_id) currentRun = null;
					contextPhase = evt.type === 'run.failed' ? 'failed' : 'ready';
					contextCause = null;
					if (evt.type === 'run.failed') {
						contextError = runFailureMessage(evt.payload, descriptor.run_id);
					}
					experienceState(experience, evt.type === 'run.failed' ? 'error' : 'disabled', 4);
					void experienceApplied(experience, {}, () => !destroyed && generation === streamGeneration);
					return;
				}
			}
		} catch (caught) {
			if (destroyed || controller.signal.aborted || generation !== streamGeneration) { experienceDiscarded(experience, destroyed ? 'unmounted' : controller.signal.aborted ? 'aborted' : 'stale'); return; }
			// A lost follower is not proof that the durable run ended. Keep the
			// descriptor and cancel affordance until a snapshot says otherwise.
			contextPhase = 'failed';
			contextCause = null;
			contextError = chatFailureMessage(caught, t('panel.errors.compactionInterrupted'));
			experienceDiscarded(experience, 'unknown');
		} finally {
			streamAttachment.release(controller);
			if (compactionFollowRunId === descriptor.run_id) compactionFollowRunId = null;
		}
	}

	async function ensureConversation(experience?: ExperienceContext, prepared?: PreparedRunTools): Promise<string | null> {
		if (!canChat) return null;
		if (activeConvId) return activeConvId;
		if (!token || !projectId) return null;
		const wsId = pendingWorkspaceId;
		const conv = await api.withExperience(experience).post<Conversation>(
			'/api/v1/chat/conversations',
			{
				title: null,
				model_name: (prepared?.frozenSnapshot ? prepared.frozenSnapshot.model.model_name : activeModelName) || null,
				workspace_id: wsId
			},
			token,
			projectId
		);
		// The native POST may outlive its originating owner or conversation view.
		if (prepared) assertRunTools(prepared, prepared.frozenSnapshot ? prepared.modelRowId : selectedModelObj?.id);
		pendingWorkspaceId = null;
		activeConvId = conv.id;
		localMutationEpoch += 1;
		newlyCreatedConversationId = conv.id;
		newlyCreatedConversationEpoch = localMutationEpoch;
		if (historyOwner) saveActiveConversationId(historyOwner, conv.id);
		conversations = [conv, ...conversations.filter((c) => c.id !== conv.id)];
		checkAndStartPendingTitlePolling();
		void executeContextPreview({ experience });
		return conv.id;
	}

	// --- Durable run journal ---
	function endStream() {
		preparingRun = false;
		streaming = false;
		toolActivity = null;
		agentActivity = null;
		stream = null;
		currentRun = null;
	}

	function completedToolText(parts: { type: string; text?: string }[]): string {
		return parts
			.map((part) => (part.type === 'text' && typeof part.text === 'string' ? part.text : `[${part.type}]`))
			.join('\n');
	}

	async function followRun(
		descriptor: ChatRunDescriptor,
		draft: DisplayMessage,
		onDone: (metrics: StreamMetrics | null) => Promise<void> | void,
		generation: number,
		submittedAtMs: number | null,
		experience = beginExperienceLoad('lumen', 'shared.stream')
	) {
		let firstTokenMs: number | null = null;
		let ttftSeconds: number | null = null;
		let assistantMessageId: string | null = null;
		let charCount = 0;
		let latestMetrics: StreamMetrics | null = null;
		let text = '';
		let reasoning = '';
		const controller = new AbortController();
		if (!streamAttachment.attach(controller, generation)) { experienceDiscarded(experience, destroyed ? 'unmounted' : 'stale'); return; }
		let runState = createRunViewState(descriptor.run_id);
		const knownApprovalSeq = draft.execution?.run_id === descriptor.run_id ? draft.execution.last_seq ?? 0 : 0;
		if (draft.execution?.run_id === descriptor.run_id) runState.startedAt = draft.execution.started_at ?? null;
		draft.execution = {
			...(draft.execution?.run_id === undefined || draft.execution.run_id === descriptor.run_id ? draft.execution : {}),
			run_id: descriptor.run_id,
			status: descriptor.status
		};
		const reveal = createChatRevealBuffer({
			reducedMotion: prefersReducedMotion()
		});
		let projectionFrame: number | null = null;
		let projectionDirty = false;
		let projectionImmediate = false;
		let lastProjectionAt = Number.NEGATIVE_INFINITY;
		let observedStatus: typeof runState.status | undefined;

		function toolItemsFromState() {
			return Object.values(runState.tools).map((tool) => ({
				id: tool.callId,
				name: tool.name,
				args: JSON.stringify(tool.arguments),
				result: completedToolText(tool.content),
				durationMs: tool.durationMs,
				running: tool.status === 'running',
				status: tool.status === 'running' ? undefined : tool.status,
				errorCode: tool.errorCode,
				progress: tool.progress,
			}));
		}

		function rememberMetrics() {
			if (latestMetrics && assistantMessageId && runState.messageId === assistantMessageId && descriptor.conversation_id === activeConvId && !tempMode) {
				metricsById.set(assistantMessageId, latestMetrics);
			}
		}

		function cancelProjectionFrame() {
			if (projectionFrame === null) return;
			cancelAnimationFrame(projectionFrame);
			revealFrames.delete(projectionFrame);
			projectionFrame = null;
		}

		function project(nowMs: number) {
			projectionFrame = null;
			if (destroyed || generation !== streamGeneration || controller.signal.aborted) return;
			if (
				!projectionImmediate &&
				lastProjectionAt !== Number.NEGATIVE_INFINITY &&
				nowMs - lastProjectionAt < 50
			) {
				scheduleProjection();
				return;
			}
			projectionDirty = false;
			projectionImmediate = false;
			lastProjectionAt = nowMs;
			const next = reveal.frame(nowMs);
			draft.content = next.text;
			draft.reasoning = reasoning;
			draft.citations = runState.sources;
			if (runState.lastSeq >= knownApprovalSeq) draft.activityItems = runState.activity;
			draft.execution = { ...draft.execution, status: runState.status, started_at: runState.startedAt };
			draft.toolItems = toolItemsFromState();
			draft.metrics = latestMetrics;
			if (observedStatus !== runState.status) {
				observedStatus = runState.status;
				const projectedStatus = observedStatus;
				experienceState(experience, chatRunExperienceState(projectedStatus), 4);
				void experienceApplied(experience, {}, () => !destroyed && generation === streamGeneration && (stream?.assistant === draft || tempUnpositionedRuns.some((run) => run.message === draft) || tempMessages.some((message) => message === draft)) && draft.execution?.status === projectedStatus);
			}
			if (next.pending || projectionDirty) scheduleProjection();
		}

		function scheduleProjection(immediate = false) {
			projectionDirty = true;
			projectionImmediate ||= immediate;
			if (projectionFrame !== null || destroyed || generation !== streamGeneration) return;
			projectionFrame = requestAnimationFrame((timestamp) => project(timestamp || performance.now()));
			revealFrames.add(projectionFrame);
		}

		function projectImmediately() {
			cancelProjectionFrame();
			projectionDirty = true;
			projectionImmediate = true;
			project(performance.now());
		}

		function drainReveal() {
			reveal.drain();
			projectImmediately();
		}

		const onVisibilityChange = () => {
			if (document.visibilityState === 'visible') drainReveal();
		};
		document.addEventListener('visibilitychange', onVisibilityChange);

		const textFromParts = () =>
			runState.parts
				.filter((part): part is Extract<ChatPart, { type: 'text' }> => part.type === 'text')
				.map((part) => part.text)
				.join('');
		const reasoningFromParts = () =>
			runState.parts
				.filter((part): part is Extract<ChatPart, { type: 'reasoning' }> => part.type === 'reasoning')
				.map((part) => part.text)
				.join('');

		try {
			for await (const evt of followChatRun(descriptor, { token, projectId, signal: controller.signal, experience })) {
				if (destroyed || generation !== streamGeneration) { experienceDiscarded(experience, 'stale'); return; }
				const receivedAtMs = performance.now();
				runState = reduceRunEvent(runState, evt);
				if (evt.type === 'message.created') {
					assistantMessageId = evt.payload.role === 'assistant' ? evt.payload.message_id : null;
				}
				const observedTtft = observeTtft(ttftSeconds, submittedAtMs, evt, assistantMessageId, receivedAtMs);
				if (observedTtft !== ttftSeconds) {
					ttftSeconds = observedTtft;
					latestMetrics ??= { tokens: null, seconds: null, tokPerSec: null, approximate: true };
					latestMetrics.ttftSeconds = ttftSeconds;
				}
				if (evt.type === 'message.created') {
					reveal.clear();
					text = '';
					reasoning = '';
					draft.content = '';
					draft.reasoning = '';
					draft.citations = runState.sources;
				}
				if (evt.type === 'run.stage.changed') {
					agentActivity = activityForRunStage(evt.payload.stage, evt.created_at, evt.payload.tool_name);
				}
				if (evt.type === 'context.updated') {
					contextState = evt.payload.state;
					contextPhase = evt.payload.phase;
					contextBeforeTokens = evt.payload.before_tokens;
					contextAfterTokens = evt.payload.after_tokens;
					contextCause = evt.payload.phase === 'compacting' ? evt.payload.cause : null;
					if (evt.payload.phase === 'compacted') {
						scheduleMetadataRefresh();
					} else if (evt.payload.phase === 'failed') {
						contextError = evt.payload.state.reason_code ?? t('panel.errors.compactionFailed');
					}
				}
				if (evt.type === 'part.delta' || evt.type === 'part.completed') {
					if (evt.payload.message_id !== runState.messageId) continue;
					if (evt.type === 'part.delta') {
						const { part_type: partType, delta } = evt.payload;
						if (partType === 'text') {
							text += delta;
							reveal.append(delta, receivedAtMs);
							toolActivity = null;
							if (firstTokenMs === null) firstTokenMs = receivedAtMs;
							charCount += delta.length;
							latestMetrics = computeMetrics(
								estimateTokens(charCount),
								firstTokenMs,
								performance.now(),
								true,
								ttftSeconds
							);
						} else {
							reasoning += delta;
						}
					} else {
						const { part } = evt.payload;
						if (part.type === 'text') {
							text = textFromParts();
							reveal.reconcile(text);
						} else if (part.type === 'reasoning') {
							reasoning = reasoningFromParts();
						}
					}
				} else if (evt.type === 'tool.call.started' || evt.type === 'tool.call.progress' || evt.type === 'tool.call.completed') {
					toolActivity = evt.type === 'tool.call.completed' ? null : taskLabelForTool(evt.payload.name);
				} else if (evt.type === 'tool.approval_required' && evt.seq > knownApprovalSeq) {
					pendingToolApprovals = [
						...pendingToolApprovals.filter(
							(approval) => approval.runId !== descriptor.run_id || approval.callId !== evt.payload.call_id
						),
						{
							runId: descriptor.run_id,
							callId: evt.payload.call_id,
							name: evt.payload.name,
							effect: evt.payload.effect,
							argumentKeys: Object.keys(evt.payload.redacted_arguments),
							preview: evt.payload.preview,
							expiresAt: evt.payload.expires_at
						}
					];
					projectImmediately();
				} else if (evt.type === 'tool.approval_resolved') {
					pendingToolApprovals = pendingToolApprovals.filter(
						(approval) => approval.runId !== descriptor.run_id || approval.callId !== evt.payload.call_id
					);
				} else if (evt.type === 'usage.updated') {
					// 라이브 토큰 사용량 — 컨텍스트 패널의 "진행 중 응답" 행과 대화 누적에 반영된다.
					draft.token_prompt = evt.payload.prompt_tokens;
					draft.token_completion = evt.payload.completion_tokens;
					latestMetrics = computeMetrics(
						evt.payload.completion_tokens,
						firstTokenMs,
						performance.now(),
						false,
						ttftSeconds
					);
				} else if (evt.type === 'run.completed') {
					pendingToolApprovals = pendingToolApprovals.filter((approval) => approval.runId !== descriptor.run_id);
					drainReveal();
					contextCause = null;
					if (contextPhase === 'compacting') contextPhase = 'ready';
					if (generation !== streamGeneration || destroyed) return;
					draft.streaming = false;
					rememberMetrics();
					await onDone(latestMetrics);
					if (generation !== streamGeneration || destroyed) return;
					endStream();
					scheduleMetadataRefresh();
					void executeContextPreview({ experience });
					return;
				} else if (evt.type === 'run.failed' || evt.type === 'run.canceled') {
					pendingToolApprovals = pendingToolApprovals.filter((approval) => approval.runId !== descriptor.run_id);
					drainReveal();
					contextCause = null;
					if (contextPhase === 'compacting') contextPhase = 'ready';
					draft.streaming = false;
					rememberMetrics();
					if (stream?.temp && stream.assistant === draft) tempMessages = [...stream.base, draft];
					error = evt.type === 'run.failed' ? runFailureMessage(evt.payload, descriptor.run_id) : evt.payload.safe_message;
					// Keep the same rendered run/disclosures while authoritative history loads.
					scheduleMetadataRefresh();
					void executeContextPreview({ experience });
					if (descriptor.conversation_id && activeConvId === descriptor.conversation_id && !tempMode) {
						setConversationRun(descriptor.conversation_id, false);
						await refreshHistoryAfterRun(descriptor.conversation_id, selectionGeneration, experience);
						scheduleMetadataRefresh();
					}
					if (generation !== streamGeneration || destroyed) return;
					endStream();
					return;
				}
				scheduleProjection();
			}
		} catch (caught) {
			if (destroyed || controller.signal.aborted || generation !== streamGeneration) { experienceDiscarded(experience, destroyed ? 'unmounted' : controller.signal.aborted ? 'aborted' : 'stale'); return; }
			drainReveal();
			draft.streaming = false;
			contextCause = null;
			if (contextPhase === 'compacting') contextPhase = 'ready';
			error = chatFailureMessage(caught, t('panel.errors.runFailed'));
			// A disconnected follower leaves the native outcome unknown, not failed or cancelled.
			experienceDiscarded(experience, 'unknown');
			if (stream?.assistant === draft && !historyHasAfter) {
				if (stream.temp) tempMessages = [...stream.base, draft];
				else if (stream.conversationId === activeConvId) allMessages = [...stream.base, draft];
			}
			endStream();
		} finally {
			document.removeEventListener('visibilitychange', onVisibilityChange);
			streamAttachment.release(controller);
			cancelProjectionFrame();
		}
	}

	function sandboxNativeErrorMessage(code: string): string | null {
		if (['sandbox_tool_unavailable', 'sandbox_unavailable', 'runtime_kubernetes_manifest'].includes(code)) return mcpT('selectionNativeUnavailable');
		if (['sandbox_selection_invalid', 'sandbox_selection_ambiguous', 'sandbox_selection_multiple_pools', 'sandbox_tool_unselected'].includes(code)) return mcpT('selectionNativeInvalid');
		if (['child_budget_exhausted', 'sandbox_pool_full'].includes(code)) return mcpT('selectionNativeQuota');
		if (code === 'sandbox_configuration_changed') return mcpT('selectionNativeChanged');
		if (code === 'sandbox_code_combination_unsupported') return mcpT('selectionNativeCodeUnsupported');
		return null;
	}

	/** Names the limit now; its reset time follows when the refusal did not carry one. */
	function limitFailureMessage(caught: unknown): string | undefined {
		const refusal = limitRefusal(caught);
		if (!refusal) return;
		if (refusal.code === 'domain_credit_insufficient') {
			// An empty pool and a spent domain limit share this code; keep the top-up guidance.
			const message = dashboardCreditMessage(caught);
			if (message && !$personalWorkspace) void explainLimit(refusal, message);
			return message;
		}
		const message = limitRefusalMessage(refusal);
		limitError = message;
		if (refusal.code !== 'provider_rate_limited' && !refusal.resetsAt) void explainLimit(refusal, message);
		return message;
	}

	async function explainLimit(refusal: LimitRefusal, message: string) {
		try {
			const { limits } = parseUsageRates(await api.get<unknown>(ratesPath('hour'), $auth.token ?? undefined, $auth.projectId ?? undefined, { refresh: true }));
			const resetsAt = refusal.resetsAt ?? refusalResetTime(refusal.code, limits);
			const explained = resetsAt ? `${message} ${limitsT('chat.resets', { time: formatLimitTime(resetsAt) })}` : message;
			if (destroyed) return;
			if (error === message) { error = explained; limitError = explained; }
			if (contextError === message) contextError = explained;
		} catch {
			// The refusal already names the limit; an older Lumen has no rates route.
		}
	}

	function chatFailureMessage(caught: unknown, fallback: string): string {
		const billingMessage = limitFailureMessage(caught) ?? domainBillingErrorMessage(caught) ?? domainBillingAdmissionMessage(caught);
		if (billingMessage) return billingMessage;
		if (caught instanceof ManagedSandboxSelectionError) return managedSandboxIssueMessage(caught.code, caught.names);
		if (caught instanceof ChatHttpError) return sandboxNativeErrorMessage(caught.message.trim()) ?? t('panel.errors.httpFailure', { status: caught.status, detail: caught.message });
		if (caught instanceof ApiError) return t('panel.errors.httpFailure', { status: caught.status, detail: fallback });
		return caught instanceof Error ? caught.message : fallback;
	}

	function runFailureMessage(payload: { error_code: string; safe_message: string }, runId: string): string {
		const sandboxMessage = limitFailureMessage(payload.error_code) ?? domainBillingErrorMessage(payload.error_code) ?? sandboxNativeErrorMessage(payload.error_code);
		if (sandboxMessage) return sandboxMessage;
		const code = /^[\w.-]{1,80}$/.test(payload.error_code) ? payload.error_code : 'run_failed';
		const detail = payload.safe_message.trim();
		const safeDetail = detail.length <= 300 && !/[\x00-\x1f\x7f]/.test(detail) ? detail : t('panel.errors.runFailed');
		return /^[\w-]{1,64}$/.test(runId)
			? t('panel.errors.runFailureReference', { code, detail: safeDetail, runId })
			: t('panel.errors.runFailure', { code, detail: safeDetail });
	}
	type PreparedRunTools = {
		sandbox: PreparedSandboxTools;
		generation: number;
		selection: number;
		modelRowId: number;
		frozenSnapshot?: FailedPersistentSubmission;
		onAdmit?: () => void;
	};
	type FrozenRetryScope = {
		ownerKey: string | null;
		generation: number;
		selection: number;
	};
	class SandboxModelUnsupportedError extends Error {}


	function ownsRunPreparation(generation: number, selection: number, ownerKey: string | null): boolean {
		return !destroyed && generation === streamGeneration && selection === selectionGeneration
			&& ownerKey === $managedSandboxTools.ownerKey && $authReady && !$projectSwitching;
	}
	function ownsRunTools(prepared: PreparedRunTools): boolean {
		return ownsRunPreparation(prepared.generation, prepared.selection, prepared.sandbox.ownerKey);
	}

	function assertRunTools(prepared: PreparedRunTools, modelRowId: number | undefined): void {
		assertPreparedSandboxTools(prepared.sandbox);
		if (!ownsRunTools(prepared)) {
			throw new ManagedSandboxSelectionError('owner_changed', []);
		}
		if (prepared.modelRowId !== modelRowId) throw new ManagedSandboxSelectionError('selection_changed', []);
		if (prepared.sandbox.names.length && !resolveCatalogModel(models, modelRowId)?.capabilities?.tool_call) {
			throw new SandboxModelUnsupportedError(mcpT('selectionModelUnsupported'));
		}
	}

	async function prepareRunTools(modelRowId: number, snapshot?: FailedPersistentSubmission): Promise<PreparedRunTools | null> {
		if (preparingRun) return null;
		preparingRun = true;
		const generation = streamGeneration;
		const selection = selectionGeneration;
		const ownerKey = $managedSandboxTools.ownerKey;
		try {
			// Store captures owner and selection synchronously, then refreshes availability.
			const sandbox = await prepareManagedSandboxTools();
			const prepared = { sandbox, generation, selection, modelRowId, frozenSnapshot: snapshot };
			assertRunTools(prepared, modelRowId);
			if (snapshot) {
				if (snapshot.sandboxOwnerKey !== sandbox.ownerKey) throw new ManagedSandboxSelectionError('owner_changed', []);
				const savedNames = (snapshot.body as { features?: ReturnType<typeof selectedFeatureOptions> }).features?.tool_policy.enabled_sandbox_tools ?? [];
				if (savedNames.length !== sandbox.names.length || savedNames.some((name, index) => name !== sandbox.names[index])) {
					throw new ManagedSandboxSelectionError('selection_changed', []);
				}
			}
			return prepared;
		} catch (caught) {
			if (!ownsRunPreparation(generation, selection, ownerKey)) return null;
			preparingRun = false;
			if (!destroyed) error = caught instanceof ManagedSandboxSelectionError
				? managedSandboxIssueMessage(caught.code, caught.names)
				: caught instanceof SandboxModelUnsupportedError ? caught.message
				: managedSandboxIssueMessage('catalog_failed');
			return null;
		}
	}

	async function runStream(
		path: string,
		body: unknown,
		draft: DisplayMessage,
		onDone: (metrics: StreamMetrics | null) => Promise<void> | void,
		submittedAtMs: number,
		onStarted?: (descriptor: ChatRunDescriptor) => void,
		idempotencyKey?: string,
		experience = beginExperienceAction('lumen', 'submit', 'shared.stream'),
		prepared?: PreparedRunTools | FrozenRetryScope
	): Promise<boolean> {
		const generation = streamGeneration;
		let admissionAttempted = false;
		experienceState(experience, 'loading', 3);
		try {
			const denied = chatRequestPermission(body, $serviceCapabilities);
			if (denied) throw new Error(permissionReason(denied));
			const modelRowId = (body as { model_row_id?: number } | null)?.model_row_id;
			if (!canTools && resolveCatalogModel(models, modelRowId)?.capabilities?.web_search_required) throw new Error(permissionReason('lumen-tools_user'));
			if (!prepared) throw new ManagedSandboxSelectionError('selection_changed', []);
			if ('sandbox' in prepared) {
				assertRunTools(prepared, modelRowId);
				const requestedNames = (body as { features?: ReturnType<typeof selectedFeatureOptions> } | null)?.features?.tool_policy.enabled_sandbox_tools;
				if (requestedNames && (requestedNames.length !== prepared.sandbox.names.length || requestedNames.some((name, index) => name !== prepared.sandbox.names[index]))) {
					throw new ManagedSandboxSelectionError('selection_changed', []);
				}
				prepared.onAdmit?.();
			} else if (!prepared.ownerKey || prepared.ownerKey !== $managedSandboxTools.ownerKey || !$authReady || $projectSwitching || destroyed || prepared.generation !== streamGeneration || prepared.selection !== selectionGeneration) {
				throw new ManagedSandboxSelectionError('owner_changed', []);
			}
			preparingRun = false;
			admissionAttempted = true;
			const descriptor = await createChatRun(path, body, { token, projectId, idempotencyKey, experience });
			if (destroyed || generation !== streamGeneration) { experienceDiscarded(experience, 'stale'); return false; }
			currentRun = descriptor;
			onStarted?.(descriptor);
			const appliedRun = currentRun;
			void experienceApplied(experience, {}, () => !destroyed && generation === streamGeneration && currentRun === appliedRun);
			await followRun(descriptor, draft, onDone, generation, submittedAtMs, experience);
			return true;
		} catch (caught) {
			if (destroyed || generation !== streamGeneration) { experienceDiscarded(experience, destroyed ? 'unmounted' : 'stale'); return false; }
			preparingRun = false;
			error = chatFailureMessage(caught, t('panel.errors.runFailed'));
			experienceState(experience, 'error', 3);
			if (admissionAttempted && !((caught instanceof ChatHttpError || caught instanceof ApiError) && caught.status >= 400 && caught.status < 500)) experienceDiscarded(experience, 'unknown');
			endStream();
			return false;
		}
	}

	async function resumeActiveRun(conversationId: string) {
		if (!token || !projectId || tempMode || currentRun) return;
		const generation = streamGeneration;
		const experience = beginExperienceLoad('lumen', 'shared.stream');
		try {
			const payload = await api.withExperience(experience).get<unknown[]>(
				`/api/v1/chat/conversations/${conversationId}/runs?active=true`,
				token,
				projectId
			);
			const descriptor = payload.map(parseChatRunDescriptor)[0];
			if (!descriptor) {
				if (
					activeConvId === conversationId &&
					!tempMode &&
					generation === streamGeneration &&
					!destroyed
				) {
					setConversationRun(conversationId, false);
					await refreshHistoryAfterRun(conversationId, selectionGeneration);
				}
				return;
			}
			if (
				activeConvId !== conversationId ||
				currentRun ||
				destroyed ||
				generation !== streamGeneration
			)
				return;
			if (descriptor.run_kind === 'compaction') {
				invalidateContextPreview();
				manualCompacting = true;
				currentRun = descriptor;
				contextPhase = 'compacting';
				contextCause = 'manual';
				setConversationRun(conversationId, true);
				void followCompactionRun(descriptor, generation, experience).finally(() => {
					setConversationRun(conversationId, false);
				});
				return;
			}

			const draft = newAssistantDraft(activeConv?.model_name ?? activeModelName, false);
			invalidateContextPreview();
			streaming = true;
			currentRun = descriptor;
			setConversationRun(conversationId, true);
			stream = {
				base: activePath.filter((message) => message.role === 'user' || message.execution?.run_id !== descriptor.run_id),
				assistant: draft, conversationId, temp: false
			};
			void followRun(
				descriptor,
				stream.assistant,
				async () => {
					setConversationRun(conversationId, false);
					if (activeConvId === conversationId && !tempMode) {
						const selection = selectionGeneration;
						await refreshHistoryAfterRun(conversationId, selection, experience);
					}
					scheduleMetadataRefresh();
					void loadUsage();
					void executeContextPreview({ experience });
				},
				generation,
				null,
				experience
			);
		} catch {
			// A completed/deleted run or a transient list failure must not block opening the conversation.
		}
	}

	async function resolveToolApproval(approval: PendingToolApproval, decision: 'approve' | 'deny') {
		if (!canChat || !canTools) return;
		if (!token || !projectId || resolvingToolApprovalId) return;
		const requestToken = token;
		const requestProject = projectId;
		const requestSelection = selectionGeneration;
		resolvingToolApprovalId = approval.callId;
		try {
			await api.post(
				`/api/v1/chat/runs/${encodeURIComponent(approval.runId)}/approvals/${encodeURIComponent(approval.callId)}`,
				{ decision },
				token,
				projectId
			);
			if (destroyed || token !== requestToken || projectId !== requestProject || selectionGeneration !== requestSelection) return;
			if (!streaming && tempMode && tempThreadId) await restoreTemporaryThread(tempThreadId, requestSelection);
			else if (!streaming && activeConvId) {
				const conversationId = activeConvId;
				await replaceHistoryWindow(requestSelection);
				if (!destroyed && token === requestToken && projectId === requestProject &&
					selectionGeneration === requestSelection && activeConvId === conversationId) await resumeActiveRun(conversationId);
			}
		} catch (cause) {
			if (!destroyed && token === requestToken && projectId === requestProject && selectionGeneration === requestSelection) {
				toast.error(cause instanceof Error ? cause.message : t('panel.errors.saveApproval'));
			}
		} finally {
			resolvingToolApprovalId = null;
		}
	}

	function browserTimezone(): string | null {
		try {
			return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
		} catch {
			return null;
		}
	}

	// --- 전송 ---
	async function send() {
		if (!canChat) return;
		if (activeAgent && !canTools) {
			error = permissionReason('lumen-tools_user');
			return;
		}
		const text = input.trim();
		if (!text || streaming || preparingRun || !token || !projectId) return;
		const model = selectedModelObj;
		if (!model) {
			error = noReadyModels ? noReadyModelsGuidance() : t('panel.errors.noModels');
			return;
		}
		const blocked = modelBlockedError(model);
		if (blocked) {
			error = blocked;
			return;
		}
		error = null;
		if (attachments.some((attachment) => attachment.status === 'uploading')) {
			error = t('panel.errors.uploadPending');
			return;
		}
		const experience = beginExperienceAction('lumen', 'submit', 'shared.stream');
		const submittedAtMs = performance.now();
		const draftInput = input;
		const draftAttachments = attachments;
		const inputParts: UserInputPart[] = [{ type: 'text', text }, ...toInputParts(draftAttachments)];
		const requestFeatures = selectedFeatureOptions(model);
		const prepared = await prepareRunTools(model.id);
		if (!prepared || !ownsRunTools(prepared)) return;
		if (!tempMode && activeConvId && historyHasAfter) {
			const loadedLatest = await replaceHistoryWindow(selectionGeneration, experience);
			if (!ownsRunTools(prepared)) { experienceDiscarded(experience, 'stale'); return; }
			if (!loadedLatest) { preparingRun = false; return; }
		}
		try {
			assertRunTools(prepared, selectedModelObj?.id);
		} catch (caught) {
			if (!ownsRunTools(prepared)) { experienceDiscarded(experience, destroyed ? 'unmounted' : 'stale'); return; }
			preparingRun = false;
			error = chatFailureMessage(caught, t('panel.errors.runFailed'));
			return;
		}
		prepared.onAdmit = () => {
			if (input === draftInput) input = '';
			if (attachments === draftAttachments) attachments = [];
		};
		const clientTimezone = browserTimezone();

		if (tempMode) return sendTemp(text, inputParts, submittedAtMs, prepared, model, experience);

		invalidateContextPreview();
		streaming = true;
		let convId: string | null;
		try {
			convId = await ensureConversation(experience, prepared);
		} catch (e) {
			if (!ownsRunTools(prepared)) { experienceDiscarded(experience, destroyed ? 'unmounted' : 'stale'); return; }
			error = chatFailureMessage(e, t('panel.errors.createConversation'));
			endStream();
			preparingRun = false;
			try {
				assertRunTools(prepared, selectedModelObj?.id);
			} catch (caught) {
				error = chatFailureMessage(caught, t('panel.errors.runFailed'));
				return;
			}
			prepared.onAdmit?.();
			const failedUserMsg: DisplayMessage = {
				id: tempId(),
				sessionEntrance: freshMessageEntrance(),
				conversation_id: '',
				role: 'user',
				parent_id: null,
				content: text,
				created_at: null,
				execution: { status: 'failed', retryable: true }
			};
			failedSubmission = {
				conversationId: null,
				message: failedUserMsg,
				path: '',
				body: {
					parts: inputParts,
					...modelRequest(model),
					features: requestFeatures,
					reasoning_effort: effort,
					agent_id: activeAgent?.id,
					skill_ids: selectedSkillIds,
					client_timezone: clientTimezone,
				},
				idempotencyKey: crypto.randomUUID(),
				model,
				sandboxOwnerKey: prepared.sandbox.ownerKey
			};
			return;
		}
		if (!ownsRunTools(prepared)) { experienceDiscarded(experience, 'stale'); return; }
		if (!convId) {
			endStream();
			preparingRun = false;
			return;
		}

		const userMsg: DisplayMessage = {
			id: tempId(),
			sessionEntrance: freshMessageEntrance(),
			conversation_id: convId,
			role: 'user',
			parent_id: activeLeafId,
			content: text,
			created_at: null
		};
		stream = { base: [...activePath, userMsg], assistant: newAssistantDraft(model.model_name, true, model.id), conversationId: convId, temp: false };
		// $state 프록시를 경유해 mutate 해야 반응성이 발생한다(raw draft 직접 쓰기는 트랩 우회).
		const live = stream.assistant;

		const path = `/api/v1/chat/conversations/${convId}/completions`;
		const body = {
			parts: inputParts,
			...modelRequest(model),
			features: requestFeatures,
			reasoning_effort: effort,
			agent_id: activeAgent?.id,
			skill_ids: selectedSkillIds,
			client_timezone: clientTimezone,
		};
		const idempotencyKey = crypto.randomUUID();
		const started = await runStream(
			path,
			body,
			live,
			async () => {
				setConversationRun(convId!, false);
				if (activeConvId === convId && !tempMode) {
					const selection = selectionGeneration;
					await refreshHistoryAfterRun(convId!, selection, experience);
				}
				scheduleMetadataRefresh();
				void loadUsage();
				void executeContextPreview({ experience });
			},
			submittedAtMs,
			() => setConversationRun(convId!, true),
			idempotencyKey,
			experience,
			prepared
		);
		if (!started && !destroyed && prepared.generation === streamGeneration && prepared.sandbox.ownerKey === $managedSandboxTools.ownerKey) {
			failedSubmission = {
				conversationId: convId,
				message: {
					...userMsg,
					execution: { status: 'failed', retryable: true },
				},
				path,
				body,
				idempotencyKey,
				model,
				sandboxOwnerKey: prepared.sandbox.ownerKey
			};
		}
	}

	async function sendTemp(
		text: string,
		inputParts: UserInputPart[],
		submittedAtMs: number,
		prepared: PreparedRunTools,
		model: AvailableModel,
		experience?: ExperienceContext
	) {
		const userMsg: DisplayMessage = {
			id: tempId(),
			sessionEntrance: freshMessageEntrance(),
			conversation_id: '',
			role: 'user',
			parent_id: null,
			content: text,
			created_at: null
		};
		const history = [...tempMessages, userMsg];
		tempMessages = history;
		invalidateContextPreview();
		streaming = true;
		stream = { base: history, assistant: newAssistantDraft(model.model_name, true, model.id), conversationId: null, temp: true };
		const live = stream.assistant; // 프록시 경유(반응성)

		await runStream(
			'/api/v1/chat/temp-completions',
			{
				parts: inputParts,
				...modelRequest(model),
				features: selectedFeatureOptions(model),
				temp_thread_id: tempThreadId,
				reasoning_effort: effort,
				skill_ids: selectedSkillIds,
			},
			live,
			(metrics) => {
				// 임시 채팅은 저장되지 않으므로 완료된 답변을 로컬 배열에 확정(계측값 포함)
				tempMessages = [...history, { ...live, streaming: false, metrics }];
				void loadUsage();
				void executeContextPreview({ experience });
			},
			submittedAtMs,
			(descriptor) => {
				rememberTempThread(descriptor.temp_thread_id);
				tempRunHistoryAfter = null;
				tempRunHistoryRevision = null;
				tempRunHistoryError = null;
				const submittedUser = stream?.base.find((message) => message.id === userMsg.id);
				if (submittedUser) submittedUser.execution = { run_id: descriptor.run_id, status: descriptor.status };
			},
			undefined,
			experience,
			prepared
		);
	}

	// --- 재생성 ---
	async function regenerate(messageId: string, choice: AvailableModel | null) {
		if (!canChat || $personalWorkspace) return;
		if (streaming || preparingRun || tempMode || !activeConvId || !token || !projectId) return;
		const conversationId = activeConvId;
		error = null;
		const idx = activePath.findIndex((m) => m.id === messageId);
		if (idx === -1) return;
		const experience = beginExperienceAction('lumen', 'retry', 'shared.stream');
		const submittedAtMs = performance.now();
		const model = choice ?? selectedModelObj;
		if (!model) return;
		const blocked = modelBlockedError(model);
		if (blocked) {
			error = blocked;
			return;
		}
		const prepared = await prepareRunTools(model.id);
		if (!prepared || !ownsRunTools(prepared)) return;
		invalidateContextPreview();
		streaming = true;
		stream = { base: activePath.slice(0, idx), assistant: newAssistantDraft(model.model_name, true, model.id), conversationId, temp: false };
		const live = stream.assistant; // 프록시 경유(반응성)

		await runStream(
			`/api/v1/chat/conversations/${conversationId}/messages/${messageId}/regenerate`,
			{
				...modelRequest(model),
				features: selectedFeatureOptions(model),
				// 재생성 모델은 composer 모델과 다를 수 있으므로 실제 실행 모델 기준으로 정규화한다.
				reasoning_effort: normalizeEffort(effort, model.capabilities, model.reasoning_none_supported),
				client_timezone: browserTimezone(),
				skill_ids: selectedSkillIds,
			},
			live,
			async () => {
				setConversationRun(conversationId, false);
				if (activeConvId === conversationId && !tempMode) {
					const selection = selectionGeneration;
					await refreshHistoryAfterRun(conversationId, selection, experience);
				}
				scheduleMetadataRefresh();
				void loadUsage();
				void executeContextPreview({ experience });
			},
			submittedAtMs,
			() => setConversationRun(conversationId, true),
			undefined,
			experience,
			prepared
		);
	}

	async function retryFailedTurn(messageId: string) {
		if (!canChat || $personalWorkspace) return;
		if (streaming || preparingRun || tempMode || !token || !projectId) return;
		const experience = beginExperienceAction('lumen', 'retry', 'shared.stream');
		if (failedSubmission?.message.id === messageId) {
			const submission = failedSubmission;
			const submittedAtMs = performance.now();
			error = null;
			const prepared = await prepareRunTools(submission.model.id, submission);
			if (!prepared || !ownsRunTools(prepared)) return;
			invalidateContextPreview();
			streaming = true;
			let convId = submission.conversationId || activeConvId;
			if (!convId) {
				try {
					convId = await ensureConversation(experience, prepared);
				} catch (e) {
					if (!ownsRunTools(prepared)) { experienceDiscarded(experience, destroyed ? 'unmounted' : 'stale'); return; }
					error = chatFailureMessage(e, t('panel.errors.createConversation'));
					endStream();
					preparingRun = false;
					return;
				}
			}
			if (!ownsRunTools(prepared)) { experienceDiscarded(experience, 'stale'); return; }
			if (!convId) {
				endStream();
				preparingRun = false;
				return;
			}
			submission.conversationId = convId;
			submission.path = `/api/v1/chat/conversations/${convId}/completions`;
			const userMsg: DisplayMessage = {
				...submission.message,
				conversation_id: convId,
				parent_id: activeLeafId
			};
			stream = {
				base: [...activePath, userMsg],
				assistant: newAssistantDraft(submission.model.model_name, true, submission.model.id),
				conversationId: convId,
				temp: false
			};
			const live = stream.assistant;
			const started = await runStream(
				submission.path,
				submission.body,
				live,
				async () => {
					setConversationRun(convId!, false);
					if (activeConvId === convId && !tempMode) {
						const selection = selectionGeneration;
						await refreshHistoryAfterRun(convId!, selection, experience);
					}
					scheduleMetadataRefresh();
					void loadUsage();
					void executeContextPreview({ experience });
				},
				submittedAtMs,
				() => setConversationRun(convId!, true),
				submission.idempotencyKey,
				experience,
				prepared
			);
			if (started) failedSubmission = null;
			return;
		}
		if (!activeConvId) return;
		const conversationId = activeConvId;
		const idx = activePath.findIndex((message) => message.id === messageId);
		const message = activePath[idx];
		const targetRunId = message?.execution?.run_id;
		if (idx === -1 || message?.role !== 'user' || !targetRunId || message.execution?.retryable !== true) return;
		const submittedAtMs = performance.now();
		error = null;
		// Native retry revalidates the original frozen features, never today's preferences.
		const prepared: FrozenRetryScope = {
			ownerKey: $managedSandboxTools.ownerKey,
			generation: streamGeneration,
			selection: selectionGeneration
		};
		invalidateContextPreview();
		streaming = true;
		stream = {
			base: activePath.slice(0, idx + 1),
			assistant: newAssistantDraft(resolveCatalogModel(models, message.execution?.model_row_id)?.model_name ?? null, true, message.execution?.model_row_id ?? undefined),
			conversationId,
			temp: false
		};
		const live = stream.assistant;
		await runStream(
			`/api/v1/chat/conversations/${conversationId}/runs/${targetRunId}/retry`,
			message.execution?.model_row_id == null ? {} : { model_row_id: message.execution.model_row_id },
			live,
			async () => {
				setConversationRun(conversationId, false);
				if (activeConvId === conversationId && !tempMode) {
					const selection = selectionGeneration;
					await refreshHistoryAfterRun(conversationId, selection, experience);
				}
				scheduleMetadataRefresh();
				void loadUsage();
				void executeContextPreview({ experience });
			},
			submittedAtMs,
			() => setConversationRun(conversationId, true),
			undefined,
			experience,
			prepared
		);
	}

	// --- 버전 전환 ---
	async function switchVersion(messageId: string, direction: -1 | 1) {
		if (!canChat) return;
		if (streaming || historyLoading || tempMode || !activeConvId || !token || !projectId) return;
		const message = allMessages.find((candidate) => candidate.id === messageId);
		const siblingId = direction === -1 ? message?.branch?.previous_id : message?.branch?.next_id;
		if (siblingId === null || siblingId === undefined) return;
		const conversationId = activeConvId;
		treeLoading = true;
		try {
			await api.patch(
				`/api/v1/chat/conversations/${conversationId}/active-leaf`,
				{ message_id: siblingId, descend: true },
				token,
				projectId
			);
			await loadMessages(conversationId);
			void executeContextPreview();
		} catch (cause) {
			error = cause instanceof Error ? cause.message : t('panel.errors.switchVersion');
		} finally {
			treeLoading = false;
		}
	}

	// --- 분기 ---
	async function fork(messageId: string) {
		if (!canChat) return;
		if (streaming || tempMode || !activeConvId || !token || !projectId) return;
		treeLoading = true;
		try {
			const conv = await api.post<Conversation>(
				`/api/v1/chat/conversations/${activeConvId}/fork`,
				{ message_id: messageId },
				token,
				projectId
			);
			localMutationEpoch += 1;
			conversations = [conv, ...conversations];
			await selectConversation(conv);
		} catch (e) {
			error = e instanceof Error ? e.message : t('panel.errors.fork');
		} finally {
			treeLoading = false;
		}
	}

	// --- 삭제 ---
	async function deleteConversation(conv: Conversation) {
		if (!$serviceCapabilities('lumen-history_editor')) return;
		if (streaming || !token || !projectId) return;
		const owner = $chatDomainScope;
		const current = () => !destroyed && owner === $chatDomainScope;
		const label = conv.title?.trim();
		const message = label ? t('panel.dialog.deleteNamedConversation', { name: label }) : t('panel.dialog.deleteConversation');
		if (!(await confirmDialog(message))) return;
		if (!current() || $projectSwitching || !$serviceCapabilities('lumen-history_editor')) return;
		try {
			await api.delete(`/api/v1/chat/conversations/${conv.id}`, token, projectId);
			if (!current()) return;
			localMutationEpoch += 1;
			pendingTitleTrackers.delete(conv.id);
			conversations = conversations.filter((c) => c.id !== conv.id);
			if (activeConvId === conv.id) newConversation();
			toast.success(t('panel.toast.conversationDeleted'));
		} catch (e) {
			if (current()) error = e instanceof Error ? e.message : t('panel.errors.deleteConversation');
		}
	}

	async function stop() {
		if (!currentRun || !token || !projectId) return;
		const experience = beginExperienceAction('lumen', 'cancel', 'shared.stream');
		try {
			// The durable run journal, not this response, owns terminal cancellation.
			await cancelChatRun(currentRun, { token, projectId, experience });
		} catch (caught) {
			error = caught instanceof Error ? caught.message : t('panel.errors.stopRun');
			experienceState(experience, 'error', 4);
			if (!((caught instanceof ChatHttpError || caught instanceof ApiError) && caught.status >= 400 && caught.status < 500)) experienceDiscarded(experience, 'unknown');
		}
	}
	function copy(text: string) {
		void navigator.clipboard?.writeText(text);
	}

	// Keep the drawer closed below the desktop shell breakpoint and inline at desktop sizes.
	$effect(() => {
		if (typeof window === 'undefined') return;
		const inlineQuery = window.matchMedia('(min-width: 1024px)');
		sidebarOpen = inlineQuery.matches;
		const syncSidebarMode = (event: MediaQueryListEvent) => {
			sidebarOpen = event.matches;
		};
		inlineQuery.addEventListener('change', syncSidebarMode);
		return () => inlineQuery.removeEventListener('change', syncSidebarMode);
	});

	$effect(() => {
		if (!sidebarOpen || !isCompact() || typeof document === 'undefined') return;
		const onKeydown = (event: KeyboardEvent) => {
			if (event.key !== 'Escape' || event.defaultPrevented) return;
			event.preventDefault();
			closeSidebar(true);
		};
		document.addEventListener('keydown', onKeydown);
		return () => document.removeEventListener('keydown', onKeydown);
	});

	// Shared reads start once per domain owner. Project-specific run, model and usage reads
	// keep the selected project and do not reset the shared transcript or tool selection.
	let loadedDomain: typeof $chatDomainScope | null = null;
	let loadedProject: string | undefined;
	let loadedModelToken: string | undefined;
	onMount(() => {
		let previousToken = token;
		let previousProject = projectId;
		let previousOwner = $chatDomainScope;
		return derived([auth, projectSwitching, chatDomainScope], ([actor, switching, owner]) => ({
			project: actor.projectId ?? undefined, token: actor.token ?? undefined, switching, owner
		})).subscribe(({ project, token: nextToken, switching, owner }) => {
				if (switching || owner !== previousOwner || project !== previousProject || nextToken !== previousToken) cloudScopeRevision += 1;
				previousToken = nextToken;
				if (switching || owner !== previousOwner || project !== previousProject) {
					previousOwner = owner;
					loadedProject = undefined;
					++modelRequestGeneration;
					detachLocalStream();
					pendingToolApprovals = [];
					runningConversationIds = new Set();
					usage = null;
				}
				if (owner !== loadedDomain && loadedDomain !== null) {
					selectionGeneration += 1;
					teardownAllTitlePolling();
					conversations = []; workspaces = []; agents = []; activeAgent = null;
					activeConvId = null; activeLeafId = null; historyPages = []; allMessages = [];
					historyLoading = false; historyNewActivity = false; newlyCreatedConversationId = null;
					input = ''; error = null; pendingWorkspaceId = null;
					selectedModelId = null;
					searchEnabled = false;
					effort = 'auto';
				}
				if (project !== previousProject) {
					models = [];
					previousProject = project;
					failedSubmission = null;
					attachments = [];
					if (tempMode) {
						tempMode = false;
						tempThreadId = null;
						tempMessages = [];
						error = null;
					}
				}
			});
	});

	$effect(() => {
		const owner = $chatDomainScope;
		const requestProject = projectId;
		const requestToken = token;
		if (!owner.key || !requestToken || !requestProject || !$authReady || $projectSwitching) return;
		untrack(() => {
			if (loadedDomain !== owner) {
				loadedDomain = owner;
				loadedProject = requestProject;
				loadedModelToken = requestToken;
				// One authenticated read stands in for the six first-paint reads below; each loader
				// keeps its own request and joins the bundle (or reads its route if the bundle refuses it).
				// Agents and workspaces load after the first wave and change only through api mutations,
				// so only they stay warm; runs, usage and conversations change with every chat run.
				api.prefetchBundle('/api/v1/chat/bootstrap', requestToken, requestProject, CHAT_BOOTSTRAP_SECTIONS, { warm: ['agents', 'workspaces'] });
				void (async () => {
					await Promise.allSettled([restoreInitialSelection(), loadModels(), loadUsage()]);
					if (destroyed || owner !== $chatDomainScope) return;
					await loadAgents();
					if (!destroyed && owner === $chatDomainScope) await loadWorkspaces();
				})();
			} else if (loadedProject !== requestProject) {
				loadedProject = requestProject;
				loadedModelToken = requestToken;
				void loadModels();
				void loadUsage();
				void refreshServerRunSnapshot();
			} else if (loadedModelToken !== requestToken) {
				loadedModelToken = requestToken;
				void loadModels();
			}
		});
	});
</script>

{#snippet historyToggle()}
					<button
						type="button"
						class="compact-history-toggle"
						onclick={(event) => {
							sidebarTrigger = event.currentTarget;
							toggleSidebar();
						}}
						aria-controls="chat-history-drawer"
						aria-expanded={sidebarOpen}
						aria-label={sidebarOpen ? t('panel.history.close') : t('panel.history.openSettings')}
						title={sidebarOpen ? t('panel.history.close') : t('panel.history.openSettings')}
					>
						<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="3.5" y="4" width="17" height="16" rx="2.5" /><path d="M10 4v16" /></svg>
						<span>{t('panel.history.label')}</span>
					</button>
{/snippet}

<div class="chat-shell" class:sidebar-closed={!sidebarOpen}>
	<ChatSidebar
		{conversations}
		{workspaces}
		{activeConvId}
		{newlyCreatedConversationId}
		{tempMode}
		open={sidebarOpen}
		{usage}
		busy={streaming}
		{runningConversationIds}
		onSelect={selectConversation}
		onNew={newConversation}
		onDelete={deleteConversation}
		onAssign={assignWorkspace}
		onAgents={() => (agentManagerOpen = true)}
		onWorkspaces={openProjects}
		onOpenWorkspace={openProjectWorkspace}
		onToggle={toggleSidebar}
		onNewInWorkspace={newInProject}
		onDeleteWorkspace={deleteWorkspace}
		onSearch={searchConversations}
		onSettings={() => openSettings('usage')}
	/>

	<nav class="sidebar-rail" aria-label={t('panel.navigation.label')}>
		<button
			type="button"
			class="rail-action rail-open"
			onclick={toggleSidebar}
			title={t('panel.navigation.openSidebar')}
			aria-label={t('panel.navigation.openSidebar')}
			data-tooltip={t('panel.navigation.openSidebar')}
		>
			<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="3.5" y="4" width="17" height="16" rx="2.5" /><path d="M10 4v16" /></svg>
		</button>
		<span class="rail-divider" aria-hidden="true"></span>
		<button type="button" class="rail-action" disabled={!canChat} onclick={newConversation} title={t('panel.navigation.newChat')} aria-label={t('panel.navigation.newChat')}>
			<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" stroke-linecap="round" stroke-linejoin="round" /></svg>
		</button>
	</nav>

	<!-- Compact drawer backdrop: outside press returns focus to the workspace history control. -->
	<button
		type="button"
		class="sidebar-backdrop"
		class:show={sidebarOpen}
		aria-label={t('panel.history.closeOutside')}
		onclick={() => closeSidebar(true)}
	></button>

	<section class="main">
		{#if view === 'projects'}
			<div class="lg:hidden p-2 border-b border-line">{@render historyToggle()}</div>
			<ChatProjectsView
				initialWorkspaceId={projectsInitialWorkspaceId}
				{conversations}
				{workspaces}
				onCreate={createWorkspace}
				onUpdate={updateWorkspace}
				onDelete={deleteWorkspace}
				onAssign={assignWorkspace}
				onOpenConversation={selectConversation}
				onNewInProject={newInProject}
				onNavigate={navigateProjectRoute}
			/>
		{/if}
		<div class="chat-view" hidden={view === 'projects'}>
			<header class="head">
			<div class="head-center">
				<div class="head-controls">
					<AgentPicker
						{agents}
						{activeAgent}
						disabled={streaming || !canTools || !canChat}
						onBind={bindAgent}
						onUnbind={unbindAgent}
						onManage={() => (agentManagerOpen = true)}
						onHub={() => (agentHubOpen = true)}
					/>
				</div>
				{#if modelLocked}
					<span class="model-lock-hint">{t('panel.model.agentControls')}</span>
				{/if}
				<!-- Persistent status region so inserted billing notices are announced. -->
				<div class="model-billing-notices" role="status">
					{#if agentModelBlock}
						<p>{agentModelBlock}</p>
					{:else if !activeAgent && modelNotice}
						<p>{modelNotice}</p>
					{/if}
					{#if noReadyModels}
						<p>{noReadyModelsGuidance()}</p>
					{/if}
				</div>
			</div>
			<div class="head-right">
					{@render historyToggle()}
					<button type="button" class="sources-btn" onclick={toggleConversationSources} aria-haspopup="dialog" aria-expanded={sourcesOpen && sourcesMessageId === null} aria-controls="chat-sources-panel" title={t('panel.sources.show')}>
						<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1" stroke-linecap="round" stroke-linejoin="round" /></svg>
						{t('panel.sources.count', { count: countFormatter.format(sourceCount(allSources)) })}
					</button>
				{#if tempMode || !tempToggleLocked}
					<button
						type="button"
						class="temp-btn"
						class:active={tempMode}
						disabled={tempToggleLocked || !canChat}
						onclick={toggleTempChat}
						title={tempToggleLocked ? t('panel.temporary.locked') : t('panel.temporary.unsaved')}
						aria-pressed={tempMode}
					>
						<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-dasharray="2.5 1.5" aria-hidden="true"><path d="M20 11.5a7.5 7.5 0 0 1-8 7.48 7.4 7.4 0 0 1-3.16-0.9L4 20l1.42-4.1A7.5 7.5 0 1 1 20 11.5z" stroke-linecap="round" stroke-linejoin="round" /></svg>
					</button>
				{/if}
			</div>
			{#if tempMode}
				<p class="temp-notice" role="status">
					<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M12 8v4l2.5 2.5M12 3a9 9 0 1 0 9 9" stroke-linecap="round" stroke-linejoin="round" /></svg>
					{t('panel.temporary.notice')}
				</p>
			{/if}
		</header>

		<div class="chat-workspace" class:empty-workspace={isEmpty && !treeLoading && !historyLoading} class:expanded-composer={expandedComposer} class:temp-mode={tempMode}>
		<ChatWindow
			actionsDisabled={!canChat}
			runActionsDisabled={$personalWorkspace}
			activePath={displayPath}
			unpositionedTemporaryRuns={tempMode ? tempUnpositionedRuns : []}
			hasMoreTemporaryRuns={tempMode && tempRunHistoryHasMore}
			loadingTemporaryRuns={tempRunHistoryLoading}
			onLoadTemporaryRuns={tempMode && tempThreadId ? () => restoreTemporaryThread(tempThreadId!, selectionGeneration, true) : undefined}
			{metricsById}
			{models}
			busy={streaming}
			loading={treeLoading}
			{modelLocked}
			{toolActivity}
			{agentActivity}
			pendingApprovals={pendingToolApprovals}
			approvalBusy={Boolean(resolvingToolApprovalId) || !canTools || !canChat}
			onApprovalDecision={(runId, callId, decision) => {
				const approval = pendingToolApprovals.find((item) => item.runId === runId && item.callId === callId);
				if (approval) void resolveToolApproval(approval, decision);
			}}
			error={error && tempRunHistoryError ? `${error}\n${tempRunHistoryError}` : error ?? tempRunHistoryError}
			errorLink={error && error === limitError ? { href: RATES_VIEW_HREF, label: limitsT('chat.open') } : null}
			empty={isEmpty}
			starterPrompts={lumenStarterPrompts}
			onStarterPrompt={insertLumenStarterPrompt}
			conversationKey={activeConvId ?? (tempMode ? tempThreadId ?? 'temporary' : '')}
			hasBefore={historyHasBefore}
			hasAfter={historyHasAfter}
			loadingHistory={historyLoading || tempRunHistoryLoading}
			newHistoryActivity={historyNewActivity}
			onLoadBefore={activeConvId && !tempMode ? () => loadHistoryDirection('before') : undefined}
			onLoadAfter={activeConvId && !tempMode ? () => loadHistoryDirection('after') : undefined}
			onLoadLatest={activeConvId && !tempMode ? () => replaceHistoryWindow() : undefined}
			onCopy={copy}
			{manualCompactionActivity}
			onRegenerate={regenerate}
			onRetry={retryFailedTurn}
			onFork={fork}
			onSwitchVersion={switchVersion}
			onOpenSources={openMessageSources}
			sourcesMessageId={sourcesOpen ? sourcesMessageId : null}
		/>



			<div class="composer-anchor" bind:this={composerAnchor}>
				<ChatInput
					bind:value={input}
					bind:effort
					bind:searchEnabled
					bind:attachments
					bind:selectedToolIds
					bind:selectedMcpIds
					bind:selectedSkillIds
					availableTools={canTools ? availableTools : []}
					availableMcp={canTools ? availableMcp : []}
					cloudTools={canTools && $siteConfig.services.mcp ? cloudTools : null}
					availableSkills={canTools ? availableSkills : []}
					availableAgents={canTools ? agents : []}
					onSelectAgent={(agentId) => {
						const agent = agents.find((agent) => agent.id === agentId);
						if (agent) bindAgent(agent);
					}}
					{token}
					{projectId}
					modelCaps={selectedModelObj?.capabilities}
					reasoningNoneSupported={selectedModelObj?.reasoning_none_supported === true}
					{modelLabel}
					quickModels={composerModels}
					selectedModelId={selectedModelObj?.id ?? null}
					{tierOptions}
					{selectedTier}
					onSelectTier={chooseTier}
					{modelLocked}
					isModelSelectable={modelBillingReady}
					onSelectModel={(model) => chooseModel(model)}
					onMoreModels={() => (modelPickerOpen = true)}
					{streaming}
					{contextState}
					{tokenUsage}
					hasContextScope={hasContextScope}
					contextLoading={contextLoading}
					contextPhase={contextPhase}
					{composerCommands}
					contextCause={contextCause}
					contextBeforeTokens={contextBeforeTokens}
					contextAfterTokens={contextAfterTokens}
					contextError={contextError}
					disabled={!canChat}
					sendDisabled={!canChat || preparingRun || manualCompacting || contextPhase === 'compacting'}
					onSend={send}
					onStop={stop}
				>
					{#if isEmpty && !tempMode}
						<div class="composer-meta">
							<ConversationWorkspacePicker
								{workspaces}
								currentWorkspaceId={currentWorkspaceId}
								disabled={streaming || !canChat}
								onChange={changeConversationWorkspace}
								onCreateProject={createProject}
							/>
						</div>
					{:else if isEmpty}
						<div class="composer-meta composer-meta-reserve" aria-hidden="true"></div>
					{/if}
				</ChatInput>
			</div>
		</div>
		</div>
	</section>
</div>

<CreateProjectDialog
	open={createProjectDialogOpen}
	onClose={() => (createProjectDialogOpen = false)}
	onCreate={createProjectFromDialog}
/>

<AgentManagerModal
	open={agentManagerOpen}
	{models}
	onClose={() => (agentManagerOpen = false)}
	onChanged={loadAgents}
/>
<AgentHubModal open={agentHubOpen} onClose={() => (agentHubOpen = false)} onCloned={loadAgents} />
<ChatSourcesPanel
	open={sourcesOpen}
	sources={panelSources}
	scope={scopedSourceMessage ? 'message' : 'conversation'}
	tab={sourcesTab}
	onTabChange={(tab) => (sourcesTab = tab)}
	onShowConversation={() => (sourcesMessageId = null)}
	onClose={closeSources}
/>
<ModelPickerOverlay
	open={modelPickerOpen}
	{models}
	value={selectedModelObj?.id ?? null}
	onSelect={(model) => chooseModel(model)}
	onClose={() => (modelPickerOpen = false)}
	onRefresh={() => void loadModels()}
	refreshing={modelsRefreshing}
	refreshError={modelsError}
/>

<style>
	.chat-shell {
		display: flex;
		flex: 1;
		min-height: 0;
		height: auto;
		width: 100%;
		overflow: hidden;
		background: var(--color-surface-base);
		position: relative; /* 모바일 드로어 사이드바·백드롭 기준 */
	}
	:global(:root.light) .chat-shell {
		background: var(--color-surface-canvas);
	}
	:global(:root.light) .head,
	:global(:root.light) .sidebar-rail {
		border-color: var(--color-line-2);
	}
	:global(:root.light) .compact-history-toggle,
	:global(:root.light) .sources-btn {
		border-color: var(--color-line-2);
	}
	.sidebar-rail {
		display: none;
	}
	.compact-history-toggle {
		display: inline-flex;
		flex: 0 0 auto;
		align-items: center;
		justify-content: center;
		gap: 0.375rem;
		min-height: 2.75rem;
		padding: 0.375rem 0.625rem;
		border: 1px solid var(--color-line);
		border-radius: 0.5rem;
		background: var(--color-surface-raised);
		color: var(--color-ink-1);
		font-size: 0.75rem;
		cursor: pointer;
	}
	.compact-history-toggle:hover,
	.compact-history-toggle:focus-visible {
		border-color: var(--color-line-2);
		background: var(--color-surface-sunken);
	}
	.rail-action {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 2.35rem;
		height: 2.35rem;
		border: 1px solid transparent;
		border-radius: 0.6rem;
		background: transparent;
		color: var(--color-ink-2);
		cursor: pointer;
		transition: background 0.12s, border-color 0.12s, color 0.12s;
	}
	.rail-action:hover,
	.rail-action:focus-visible {
		border-color: var(--color-line);
		background: var(--color-surface-base);
		color: var(--color-ink-0);
	}
	.rail-open {
		position: relative;
	}
	.rail-open:hover::after,
	.rail-open:focus-visible::after {
		content: attr(data-tooltip);
		position: absolute;
		z-index: 20;
		top: 50%;
		left: calc(100% + 0.6rem);
		width: max-content;
		padding: 0.42rem 0.6rem;
		border-radius: 0.45rem;
		background: var(--color-ink-0);
		color: var(--color-surface-base);
		font-size: 0.75rem;
		font-weight: 600;
		transform: translateY(-50%);
		pointer-events: none;
	}
	.rail-divider {
		width: 1.35rem;
		height: 1px;
		margin: 0.15rem 0;
		background: var(--color-line);
	}
	@media (max-width: 1023px) {
		.head {
			min-block-size: 4rem;
			padding-block: 0.5rem;
		}
	}
	@media (min-width: 1024px) {
		.chat-shell.sidebar-closed .sidebar-rail {
			display: flex;
			flex: 0 0 3.25rem;
			flex-direction: column;
			align-items: center;
			gap: 0.35rem;
			padding-top: 0.7rem;
			border-right: 1px solid var(--color-line);
			background: var(--color-surface-sunken);
		}
	}
	.sidebar-backdrop {
		display: none;
		position: absolute;
		inset: 0;
		z-index: 1;
		border: none;
		padding: 0;
		background: var(--color-surface-scrim-soft);
		opacity: 0;
		transition: opacity var(--motion-duration-base) var(--motion-ease-standard);
		cursor: pointer;
	}
	/* Backdrop is active whenever the compact overlay drawer is open. */
	@media (max-width: 1023px) {
		.sidebar-backdrop.show {
			display: block;
			opacity: 1;
		}
	}
	.main {
		display: flex;
		flex-direction: column;
		flex: 1;
		min-width: 0;
		min-height: 0;
	}
	.chat-view {
		display: flex;
		flex: 1;
		flex-direction: column;
		min-width: 0;
		min-height: 0;
	}
	.chat-view[hidden] {
		display: none;
	}
	.head {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: center;
		gap: 0.55rem 1rem;
		box-sizing: border-box;
		min-block-size: 3.75rem;
		padding: 0.7rem 1rem;
		border-bottom: 1px solid var(--color-line);
		background: var(--color-surface-base);
	}
	.head-center {
		grid-column: 1;
		grid-row: 1;
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 0.2rem;
		min-width: 0;
	}
	.head-controls {
		display: flex;
		align-items: center;
		flex-wrap: nowrap;
		gap: 0.5rem;
		inline-size: 100%;
		min-width: 0;
	}
	.model-lock-hint {
		font-size: 0.6875rem;
		color: var(--color-ink-2);
	}
	.model-billing-notices {
		display: grid;
		gap: 0.15rem;
		max-width: 40rem;
		font-size: 0.72rem;
		color: var(--color-state-warning);
	}
	.model-billing-notices p {
		margin: 0;
	}
	.chat-workspace {
		display: flex;
		flex: 1;
		flex-direction: column;
		min-height: 0;
		min-width: 0;
	}
	.chat-workspace:not(.empty-workspace) :global(.window) {
		width: 100%;
		margin-inline: 0;
	}
	.chat-workspace :global(.composer) {
		width: min(100%, var(--app-content-max-width));
		margin-inline: auto;
	}
	.chat-workspace.temp-mode {
		background: var(--color-surface-sunken);
	}
	.chat-workspace.empty-workspace {
		align-items: center;
		justify-content: safe center;
		padding: 1rem 0;
		overflow-y: auto;
	}
	.chat-workspace.empty-workspace :global(.window),
	.chat-workspace.empty-workspace .composer-anchor {
		width: min(100%, var(--app-content-max-width));
		flex: 0 0 auto;
	}
	.chat-workspace.empty-workspace:not(.expanded-composer) .composer-anchor {
		width: min(100%, 48rem);
	}
	.chat-workspace.empty-workspace :global(.window) {
		margin-bottom: 0.25rem;
	}
	.chat-workspace.empty-workspace :global(.window .scroll) {
		flex: none;
		padding: 0 1rem;
		overflow: visible;
	}
	.chat-workspace.empty-workspace :global(.window .welcome) {
		height: auto;
		padding: 0 0 1.25rem;
	}
	.composer-meta {
		display: flex;
		align-items: center;
		box-sizing: border-box;
		width: 100%;
		min-height: 3.15rem;
		padding: 0.52rem 1rem 0.6rem;
		border: none;
		border-radius: 0 0 1rem 1rem;
		background: var(--color-surface-sunken);
		pointer-events: none;
	}
	:global(:root.light) .composer-meta {
		background: color-mix(in oklab, var(--color-surface-sunken) 90%, var(--color-ink-0));
	}
	.composer-meta-reserve {
		visibility: hidden;
	}
	.composer-meta :global(.wsp) {
		width: auto;
		pointer-events: auto;
	}
	.composer-meta :global(.wsp .trigger) {
		width: auto;
		justify-content: flex-start;
	}
	.composer-meta :global(.wsp .chev) {
		margin-left: 0;
	}
	.temp-btn {
		display: inline-flex;
		flex: 0 0 2.35rem;
		align-items: center;
		justify-content: center;
		width: 2.35rem;
		height: 2.35rem;
		padding: 0;
		border: 1px dashed transparent;
		border-radius: 50%;
		background: transparent;
		color: var(--color-ink-2);
		cursor: pointer;
		transition: background 0.15s, color 0.15s, border-color 0.15s;
	}
	.temp-btn:hover:not(:disabled) {
		color: var(--color-ink-0);
		border-color: var(--color-line);
		background: var(--color-surface-raised);
	}
	.temp-btn.active {
		background: var(--color-surface-sunken);
		color: var(--color-accent);
		border-color: var(--color-line-2);
	}
	.temp-btn:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}
	.temp-notice {
		grid-column: 1 / -1;
		grid-row: 2;
		display: flex;
		align-items: center;
		gap: 0.35rem;
		margin: 0;
		color: var(--color-ink-2);
		font-size: 0.72rem;
	}
	.head-right {
		grid-column: 2;
		grid-row: 1;
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 0.5rem;
		justify-content: flex-end;
		min-width: 0;
	}
	.sources-btn {
		display: inline-flex;
		min-height: 2.75rem;
		align-items: center;
		gap: 0.3rem;
		padding: 0.3rem 0.6rem;
		border-radius: 0.5rem;
		border: 1px solid var(--color-line);
		background: var(--color-surface-raised);
		color: var(--color-ink-2);
		font-size: 0.72rem;
		font-weight: 600;
		cursor: pointer;
		white-space: nowrap;
	}
	.sources-btn:hover {
		border-color: var(--color-accent);
		color: var(--color-ink-0);
	}
	.head-controls :global(.agent-picker) {
		flex: 0 0 auto;
	}
	@media (max-width: 900px) {
		.head-controls :global(.agent-label) {
			display: none;
		}
		.head-controls :global(.agent-picker .trigger) {
			padding-inline: 0.5rem;
		}
	}
	/* 모바일: 헤더 과밀 완화 — 제목·헤더 배지 숨기고 컨트롤 축소, 줄바꿈 방지 */
	@media (max-width: 640px) {
		.head {
			gap: 0.4rem;
			padding-inline: 0.6rem;
		}
		.head-controls {
			gap: 0.3rem;
		}
	}
	@media (max-width: 767px) {
		.head { grid-template-columns: minmax(0, 1fr); }
		.head-right { grid-column: 1; grid-row: 2; justify-content: flex-start; }
		.temp-notice { grid-row: 3; }
	}
</style>
