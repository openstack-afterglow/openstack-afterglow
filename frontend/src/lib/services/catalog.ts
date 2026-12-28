import type { DocsLocale } from '$lib/docs/locales';
import { hpc, type TutorialPage } from './hpc';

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

// Register volume and MCP here when their guides are ready; unpublished services have no routes or links.
export function getTutorialServices(locale: TutorialLocale): TutorialService[] {
	return [{ id: 'hpc', name: locale === 'ko' ? '고성능 컴퓨팅 예약' : 'High-performance computing reservations', pages: hpc[locale] }];
}

export function tutorialHref(path: string, locale: TutorialLocale, url: URL): string {
	const params = new URLSearchParams({ lang: locale });
	const tutorial = url.searchParams.get('tutorial');
	if (tutorial === 'on' || tutorial === 'admin') params.set('tutorial', tutorial);
	return `/services${path ? `/${path}` : ''}?${params}`;
}
