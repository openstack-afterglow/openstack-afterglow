import type { ReadableUrl } from '$lib/utils/readableUrl';
import type { DocsLocale } from '$lib/docs/locales';
import { hpc, type TutorialPage } from './hpc';
import { instanceTraffic } from './instanceTraffic';
import { networkWorkbench } from './networkWorkbench';
import { instances } from './instances';
import { k3s } from './k3s';
import { mcp } from './mcp';
import { networks } from './networks';
import { sharedStorage } from './sharedStorage';
import { volumes } from './volumes';

export type TutorialLocale = 'ko' | 'en';
export function tutorialLocale(locale: DocsLocale): TutorialLocale {
	return locale === 'ko' ? 'ko' : 'en';
}

export const tutorialMessages = {
	ko: { title: '튜토리얼', intro: '서비스를 골라 실제 사용 절차와 문제 해결 방법을 확인하세요.', notFound: '튜토리얼을 찾을 수 없습니다.', close: '닫기', help: '아직 도움이 필요하신가요?', issue: 'GitHub 이슈', previous: '이전', next: '다음', docs: '기능·API 문서' },
	en: { title: 'Tutorials', intro: 'Choose a service for practical instructions and troubleshooting.', notFound: 'Tutorial not found.', close: 'Close', help: 'Still need help?', issue: 'GitHub issues', previous: 'Previous', next: 'Next', docs: 'Feature and API docs' },
} satisfies Record<TutorialLocale, Record<string, string>>;

interface TutorialService {
	id: string;
	name: string;
	pages: TutorialPage[];
}

// Unpublished services have no routes or links.
const SERVICES = [
	{ id: 'instances', name: { ko: '인스턴스', en: 'Instances' }, pages: instances },
	{ id: 'volumes', name: { ko: '볼륨', en: 'Volumes' }, pages: volumes },
	{ id: 'shared-storage', name: { ko: '공유 저장소', en: 'Shared storage' }, pages: sharedStorage },
	{ id: 'networks', name: { ko: '네트워크', en: 'Networks' }, pages: networks },
	{ id: 'topology', name: { ko: '토폴로지 워크벤치', en: 'Topology workbench' }, pages: networkWorkbench },
	{ id: 'instance-traffic', name: { ko: '인스턴스 트래픽', en: 'Instance traffic' }, pages: instanceTraffic },
	{ id: 'k3s', name: { ko: 'k3s 클러스터', en: 'k3s clusters' }, pages: k3s },
	{ id: 'mcp', name: { ko: '외부 AI 연결 (MCP)', en: 'External AI access (MCP)' }, pages: mcp },
	{ id: 'hpc', name: { ko: '고성능 컴퓨팅 예약', en: 'High-performance computing reservations' }, pages: hpc },
];

export function getTutorialServices(locale: TutorialLocale, trafficEnabled = false): TutorialService[] {
	return SERVICES.filter(({ id }) => id !== 'instance-traffic' || trafficEnabled).map((service) => ({ id: service.id, name: service.name[locale], pages: service.pages[locale] }));
}

export function tutorialHref(path: string, locale: TutorialLocale, url: ReadableUrl): string {
	const params = new URLSearchParams({ lang: locale });
	const tutorial = url.searchParams.get('tutorial');
	if (tutorial === 'on' || tutorial === 'admin') params.set('tutorial', tutorial);
	return `/services${path ? `/${path}` : ''}?${params}`;
}
