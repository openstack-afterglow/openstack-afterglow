/** 목업 전용 fixture. 실제 API 형태(ChatMessage, RunActivityItem, ContextState)를 그대로 따른다. */
import type { ChatMessage } from '$lib/api/chatTree';
import type { ContextState } from '$lib/api/chatContracts';
import type { RunActivityItem } from '$lib/api/chatRunReducer';

export const CONVERSATION_ID = 'mock-nova';

export const conversations = [
	{ id: CONVERSATION_ID, title: 'Nova 라이브 마이그레이션 점검', model_name: 'claude-sonnet', workspace_id: null, updated_at: '2026-12-08T03:26:00Z' },
	{ id: 'mock-cinder', title: 'Cinder 백업 정책 정리', model_name: 'claude-sonnet', workspace_id: 1, updated_at: '2026-12-08T02:10:00Z' },
	{ id: 'mock-octavia', title: 'Octavia 인증서 교체', model_name: 'gpt-5', workspace_id: null, updated_at: '2026-12-07T09:00:00Z' },
	{ id: 'mock-kolla', title: 'Kolla 업그레이드 체크리스트', model_name: 'claude-sonnet', workspace_id: 1, updated_at: '2026-12-03T09:00:00Z' }
];

export const workspaces = [{ id: 1, name: '운영 런북' }];

function tool(seq: number, callId: string, name: string, category: string, args: Record<string, unknown>, text: string, durationMs: number, status: 'running' | 'completed' = 'completed', at = 0): RunActivityItem {
	return {
		id: `tool:${callId}`, kind: 'tool', seq, createdAt: new Date(Date.UTC(2026, 11, 8, 3, 24, at)).toISOString(), callId, name,
		source: name.startsWith('afterglow_') ? 'builtin' : name.startsWith('workspace_') ? 'workspace' : 'managed', category, arguments: args,
		status, content: text ? [{ type: 'text', text }] : [], errorCode: null, durationMs: status === 'running' ? null : durationMs
	};
}

const firstActivity: RunActivityItem[] = [
	{ id: 'reasoning:0', kind: 'reasoning', seq: 1, createdAt: '2026-12-08T03:24:00Z', text: '공식 요구사항(공유 스토리지, CPU 호환성)과 현재 노드 상태를 함께 확인해야 한다. 먼저 공식 문서를 검색하고, 하이퍼바이저 상태와 내부 runbook을 확인한다.', active: false },
	tool(2, 'c1', 'managed_web_search', '웹', { query: 'nova live migration requirements shared storage' },
		'1. Live-migrate instances — https://docs.openstack.org/nova/latest/admin/live-migration-usage.html\n2. Configure live migrations — https://docs.openstack.org/nova/latest/admin/configuring-migrations.html\n3. Migrating instances — https://access.redhat.com/documentation/en-us/red_hat_openstack_platform/\n4. Nova/LiveMigration — https://wiki.openstack.org/wiki/Nova/LiveMigration', 1240, 'completed', 3),
	tool(3, 'c2', 'managed_web_fetch', '웹', { url: 'https://docs.openstack.org/nova/latest/admin/live-migration-usage.html' },
		'Live-migrating an instance means moving its virtual machine to a different OpenStack Compute server while the instance continues running. Before starting a live-migration, review the chapter Configure live migrations. It covers the configuration settings required to enable live-migration, but also reasons for migrations and non-live-migration options.\n\nThe instructions below cover shared-storage and volume-backed migration. To block-migrate instances, add the command-line option --block-migrate to the nova live-migration command, and --block-migration to the openstack server migrate command.', 820, 'completed', 6),
	tool(4, 'c3', 'managed_web_fetch', '웹', { url: 'https://access.redhat.com/documentation/en-us/red_hat_openstack_platform/' },
		'사전 점검 체크리스트: 대상 노드의 nova-compute 서비스를 disable 하고, 실행 중 인스턴스 목록과 볼륨 유형(공유/로컬)을 확인한다. 로컬 디스크 인스턴스는 블록 마이그레이션 대상이다.', 640, 'completed', 9),
	tool(5, 'c4', 'afterglow_hypervisor_show', 'Afterglow 클라우드', { hypervisor: 'compute-03' }, 'compute-03 · state up · running_vms 14 · cpu_info Cascadelake-Server · disk shared(ceph) 12 / local 2', 310, 'completed', 12),
	tool(6, 'c5', 'workspace_document_search', '워크스페이스', { query: '점검 모드 runbook' }, '2건 — workspace/ops/runbooks/compute-maintenance.pdf', 420, 'completed', 18)
];

export const userQuestion: ChatMessage = {
	id: 'm-user-1', conversation_id: CONVERSATION_ID, role: 'user', parent_id: null,
	content: 'compute-03 노드를 점검 모드로 바꾸기 전에 라이브 마이그레이션이 가능한지 확인해 줘. 공식 문서 기준으로.',
	created_at: '2026-12-08T03:23:58Z'
};

export const firstAnswer: ChatMessage = {
	id: 'm-ai-1', conversation_id: CONVERSATION_ID, role: 'assistant', parent_id: 'm-user-1', model_name: 'claude-sonnet',
	created_at: '2026-12-08T03:24:20Z', token_prompt: 18402, token_completion: 612,
	content: [
		'결론부터: **compute-03은 라이브 마이그레이션 가능**하지만, 인스턴스 2개는 로컬 디스크라 `--block-migrate`가 필요합니다.',
		'',
		'### 확인한 조건',
		'- 공유 스토리지(Ceph RBD) 인스턴스 12개는 일반 라이브 마이그레이션 대상입니다.',
		'- 대상 호스트와 CPU 모델이 호환되어야 하며, 현재 클러스터는 `cpu_mode=custom`으로 통일되어 있습니다.',
		'- 내부 runbook은 점검 전 `nova-compute` 서비스를 disable 하도록 정하고 있습니다.',
		'',
		'### 권장 순서',
		'1. `openstack compute service set --disable compute-03 nova-compute`',
		'2. 공유 스토리지 인스턴스 12개 라이브 마이그레이션',
		'3. 로컬 디스크 인스턴스 2개 블록 마이그레이션'
	].join('\n'),
	citations: [
		{ source_kind: 'web', url: 'https://docs.openstack.org/nova/latest/admin/live-migration-usage.html', title: 'Live-migrate instances — Nova documentation', quote: 'Shared storage: All instance storage is on a shared file system or block storage.' },
		{ source_kind: 'web', url: 'https://docs.openstack.org/nova/latest/admin/configuring-migrations.html', title: 'Configure live migrations', snippet: 'The CPU model of the destination host must be compatible with the source host.' },
		{ source_kind: 'document', path: 'workspace/ops/runbooks/compute-maintenance.pdf', title: '점검 모드 Runbook', page: 3, line_start: 12, line_end: 14, quote: '점검 전 nova-compute 서비스를 반드시 disable 한다.', snippet: '3. 점검 전 nova-compute 서비스를 반드시 disable 한다.\n   openstack compute service set --disable <host> nova-compute\n4. 실행 중 인스턴스를 라이브 마이그레이션한다.' }
	],
	execution: { status: 'completed', activity: firstActivity }
};

export const followUp: ChatMessage = {
	id: 'm-user-2', conversation_id: CONVERSATION_ID, role: 'user', parent_id: 'm-ai-1',
	content: '블록 마이그레이션 대상 2개는 어떤 인스턴스야? 다운타임 예상도 같이 알려줘.',
	created_at: '2026-12-08T03:26:00Z'
};

/** 스트리밍 재생 단계: 각 단계가 끝나면 activity 가 이렇게 쌓인다. */
export const liveSteps: { at: number; label: string; item: RunActivityItem; finish?: string }[] = [
	{ at: 400, label: '요청을 분석하는 중', item: { id: 'reasoning:l0', kind: 'reasoning', seq: 1, createdAt: '2026-12-08T03:26:01Z', text: '블록 마이그레이션 대상은 로컬 디스크 인스턴스다. compute-03 서버 목록부터 조회한 뒤 다운타임 근거를 찾는다.', active: true } },
	{ at: 1800, label: 'Server List 실행 중', item: tool(2, 'l1', 'afterglow_server_list', 'Afterglow 클라우드', { host: 'compute-03' }, '', 0, 'running', 3), finish: 'host=compute-03 · 14건 · boot_from_volume=false 2건 (build-runner-07 80GB, legacy-ldap-01 160GB)' },
	{ at: 3300, label: '웹 검색 실행 중', item: tool(3, 'l2', 'managed_web_search', '웹', { query: 'nova block migration downtime estimate' }, '', 0, 'running', 6), finish: '1. Tuning live migration — https://superuser.openinfra.dev/articles/live-migration-tuning/\n2. Live migration — https://docs.openstack.org/nova/latest/admin/live-migration-usage.html' },
	{ at: 4700, label: '웹 페이지 확인 실행 중', item: tool(4, 'l3', 'managed_web_fetch', '웹', { url: 'https://superuser.openinfra.dev/articles/live-migration-tuning/' }, '', 0, 'running', 8), finish: '블록 마이그레이션 시간은 디스크 크기와 가용 대역폭이 좌우한다. 10GbE 기준 100GB 디스크는 약 2–3분이 걸리며, 최종 메모리 전환 구간의 정지는 수백 ms 수준이다.' }
];

export const liveAnswerText = [
	'블록 마이그레이션이 필요한 인스턴스는 **2개**입니다.',
	'',
	'| 인스턴스 | 로컬 디스크 | 예상 소요 |',
	'| --- | --- | --- |',
	'| `build-runner-07` | 80GB | 1분 50초 내외 |',
	'| `legacy-ldap-01` | 160GB | 3분 30초 내외 |',
	'',
	'라이브 마이그레이션 자체는 인스턴스를 멈추지 않으며, 체감 다운타임은 최종 메모리 전환 구간의 **수백 ms** 수준입니다. 디스크 복사 동안 I/O 지연이 늘 수 있으니 업무 외 시간을 권장합니다.'
].join('\n');

export const liveCitations = [
	{ source_kind: 'web', url: 'https://superuser.openinfra.dev/articles/live-migration-tuning/', title: 'Tuning live migration in production', quote: 'Block migration time is dominated by disk size and available bandwidth.' }
];

export function contextState(inputTokens: number): ContextState {
	return {
		model_name: 'claude-sonnet', context_limit: 200000, output_reserve: 16000, safety_reserve: 3000, input_budget: 181000,
		input_tokens: inputTokens, utilization: inputTokens / 181000, measurement: 'tokenizer', recommendation: 'none', can_compact: true,
		reason_code: null, revision: '7f3a9c21', checkpoint_id: null, active_compaction_run_id: null,
		breakdown: {
			scope: 'preview', complete: true, uncounted: [],
			components: [
				{ id: 'messages', tokens: inputTokens - 44680, measurement: 'tokenizer', count: 28, included: true, items: ['사용자 14 · 어시스턴트 12 · 도구 결과 2', '가장 큰 항목: live-migration-usage.html 열람 결과 4,120'] },
				{ id: 'mcp_tools', tokens: 23000, measurement: 'tokenizer', count: 51, included: true, items: ['afterglow-cloud 38', 'github 9', 'docs 4'] },
				{ id: 'tools', tokens: 9600, measurement: 'tokenizer', count: 6, included: true, items: ['managed_web_search', 'managed_web_fetch', 'memory_search', 'code_interpreter'] },
				{ id: 'system_prompt', tokens: 7400, measurement: 'tokenizer', count: 1, included: true, items: [] },
				{ id: 'skills', tokens: 3000, measurement: 'tokenizer', count: 3, included: true, items: ['openstack-runbook', 'incident-report', 'kolla-upgrade'] },
				{ id: 'memory', tokens: 1680, measurement: 'tokenizer', count: 4, included: true, items: [] },
				{ id: 'deferred_tools', tokens: 70000, measurement: 'tokenizer', count: 104, included: false, items: ['필요할 때만 로드되는 MCP 도구 104개'] }
			]
		}
	};
}
