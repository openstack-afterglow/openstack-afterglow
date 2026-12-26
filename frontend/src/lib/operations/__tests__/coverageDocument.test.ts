import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import ko from '$lib/i18n/messages/ko/operations.json';
import { RULES, WITHOUT_CARD, type Outcome } from '../catalog';
import type { ReaderName } from '../readers';
import { RESOURCE_TYPES } from '../types';

/** What each reader asks, and what counts as the end. Written for people who operate or extend the console. */
const READS: Record<ReaderName, string> = {
	instance: '서버 상태와 `task_state`. ACTIVE·SHUTOFF·SHELVED 등 목표 상태, 삭제는 사라짐',
	instanceResize: '서버 상태와 플레이버. 새 플레이버가 적용됨, 확정을 기다리면 알림',
	instanceMigration: '서버 상태와 마이그레이션 상태. 목적 호스트로 옮겨짐',
	volume: '볼륨 상태·크기·연결. available 또는 in-use, 삭제는 사라짐',
	volumeSnapshot: '스냅샷 상태. available, 삭제는 사라짐',
	volumeBackup: '백업 상태. available, 삭제는 사라짐',
	loadBalancer: '로드 밸런서의 프로비저닝 상태. ACTIVE, 삭제는 사라짐',
	databaseInstance: '데이터베이스 인스턴스 상태. ACTIVE·HEALTHY·RUNNING·RESTART_REQUIRED, 삭제는 사라짐',
	databaseBackup: '백업 목록의 상태. COMPLETED, 삭제는 사라짐',
	containerCluster: '클러스터 상태. `*_COMPLETE`, 삭제는 사라짐',
	k3sScale: '클러스터 상태와 노드 수. ACTIVE이고 요청한 수와 같음',
	nodeGroup: '노드 그룹 VM의 상태. 모두 ACTIVE, 삭제는 사라짐',
	clusterApp: '앱 상태. READY, 삭제는 사라짐',
	fileStorage: '파일 스토리지 상태. available, 삭제는 사라짐',
	accessRule: '접근 규칙 상태. active, 삭제는 사라짐',
	shareSnapshot: '파일 스토리지 스냅샷 상태. available, 삭제는 사라짐',
	secretOrder: '발급 요청 상태. ACTIVE',
	vpnGateway: '게이트웨이 상태. ACTIVE, 삭제는 사라짐',
	vpnNetwork: '연결한 네트워크의 상태. ACTIVE',
	imageBuild: '빌드 상태. 서비스가 성공이라고 알림',
	imageImport: '가져오기 상태. 서비스가 성공이라고 알림',
	hubBuild: 'Palimpsest 작업 상태. 서비스가 성공이라고 알림',
	adminConsume: '실행 환경 상태. active, 삭제는 사라짐',
	catalogConsume: '실행 환경 상태. 서비스가 끝났다고 알림',
	hubInstance: 'Palimpsest 인스턴스 상태. 요청한 상태에 도달',
	gpuVolume: '볼륨 작업 상태. ready, 삭제는 사라짐',
	gpuSharedVolume: '공유 볼륨 작업 상태. ready, 삭제는 사라짐',
	gpuSharedNode: '공유 볼륨용 노드 준비 상태',
	gpuLoan: '볼륨 대여 상태. 연결되거나 반환됨',
	gpuResize: '크기 변경 작업 상태. 서비스가 끝났다고 알림',
	gpuRemoval: '상주 인스턴스. 목록에서 사라짐',
	gpuSoftware: '패키지 작업 상태. 서비스가 끝났다고 알림',
	gpuVpn: '예약 VPN 게이트웨이 상태. 준비됨, 삭제는 사라짐',
};
const END: Record<'done' | 'accepted', string> = {
	done: '응답을 받으면 이미 끝난 변경',
	accepted: '조회할 상태가 없어 "요청을 접수함"까지만 표시',
};
const describeOutcome = (outcome: Outcome): string => outcome === 'done' || outcome === 'accepted' ? END[outcome] : READS[outcome];
const messages = ko as Record<string, string>;
const cell = (text: string) => text.replaceAll('|', '\\|');

function table(): string {
	const rows = RESOURCE_TYPES.map((type) => {
		const groups = new Map<string, Set<string>>();
		for (const rule of RULES.filter((item) => item.type === type)) {
			const action = typeof rule.action === 'string' ? messages[`action.${rule.action}`] : type === 'instance' ? '시작·중지·재시작·삭제(여러 개)' : '상태에 따라';
			const end = typeof rule.outcome === 'function' ? '요청에 따라' : describeOutcome(rule.outcome);
			groups.set(end, (groups.get(end) ?? new Set()).add(action));
		}
		return [...groups].map(([end, actions], index) => `| ${index ? '' : messages[`type.${type}`]} | ${cell([...actions].join(', '))} | ${cell(end)} |`).join('\n');
	});
	return `| 리소스 | 작업 | 카드가 끝나는 조건 |\n|---|---|---|\n${rows.join('\n')}`;
}

const DOCUMENT = `# 작업 카드가 다루는 변경

화면 오른쪽 아래 카드가 어떤 변경을 따라가고 무엇을 근거로 끝났다고 말하는지 적은 표입니다. \`frontend/src/lib/operations/catalog.ts\`에서 만들며 \`coverageDocument.test.ts\`가 어긋남을 막습니다. 다시 만들려면 \`frontend/\`에서 \`npx vitest run src/lib/operations -u\`를 실행하세요.

\`catalog.test.ts\`는 백엔드의 모든 변경 경로와 프런트엔드가 보내는 모든 요청을 이 표와 대조합니다. 둘 중 어디에도 없는 요청이 있으면 실패합니다. 새 경로를 추가했다면 \`backend/tests/test_operation_card_routes.py\`의 안내대로 목록을 갱신하고 카드를 붙일지 정하세요.

## 카드가 있는 변경

${table()}

"사라짐"은 조회가 404로 끝났다는 뜻입니다. 조회에 실패하면 마지막으로 확인한 상태를 남기고 "상태를 확인할 수 없음"을 표시하며, 끝난 것으로 보지 않습니다.

## 자체 진행 흐름을 쓰는 변경

| 변경 | 진행을 알려 주는 곳 |
|---|---|
| 인스턴스 생성(사용자·관리자) | 생성 이벤트 스트림. 마법사를 닫으면 카드가 이어받고, 연결이 끊기면 서버 상태를 조회 |
| k3s 클러스터 생성·삭제 | Drover 이벤트 스트림과 작업 기록(\`k3sOperations\`) |
| k3s 인증서 갱신 | 갱신 이벤트 스트림. 창을 닫으면 카드가 이어받음 |
| GPU 상주 인스턴스 생성·연결, 외부 서버 추가, 고성능 컴퓨팅 예약 | 예약 서비스의 상태(\`gpuOperations\`) |
| 이미지·객체 업로드 | 브라우저의 업로드 대기열(\`uploadQueue\`). 취소 가능 |

## 카드가 없는 변경과 이유

| 경로 | 이유 |
|---|---|
${WITHOUT_CARD.map(([pattern, reason]) => `| \`${cell(pattern.source.replaceAll('\\/', '/'))}\` | ${reason} |`).join('\n')}
`;

describe('the coverage table in the documentation', () => {
	const docs = join(process.cwd(), '../docs');
	it.skipIf(!existsSync(docs))('says what the catalogue does', async () => {
		await expect(DOCUMENT).toMatchFileSnapshot(join(docs, 'operation-cards.md'));
	});
});
