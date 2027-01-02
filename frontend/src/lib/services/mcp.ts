import type { TutorialPage } from './hpc';

export const mcp: Record<'ko' | 'en', TutorialPage[]> = {
	ko: [
		{ slug: 'overview', name: '개요', summary: '외부 AI 도구를 Afterglow MCP에 연결해 내 프로젝트의 자원을 조회하거나 관리합니다.', sections: [
			{ id: 'start', title: '어디서 시작하나요?', paragraphs: ['작업할 프로젝트를 선택하고 계정의 외부 AI 접근을 엽니다. 튜토리얼 버튼으로 개인 키 만들기와 회수를 따라 할 수 있습니다.'], links: [{ label: '외부 AI 접근 열기', href: '/dashboard/account/mcp' }] },
		] },
		{ slug: 'concepts', name: '주요 개념', summary: 'OAuth와 개인 키 중 하나로 연결합니다.', sections: [
			{ id: 'access', title: '인증 방식과 권한', bullets: ['OAuth: 키를 복사하지 않고 로그인과 동의로 연결합니다.', '개인 키: 만든 사용자와 그때 선택한 프로젝트에 묶입니다.', 'read는 조회만, manage는 허용된 변경까지 할 수 있습니다.'] },
		] },
		{ slug: 'how-to', name: '사용 방법', summary: '최소 권한으로 연결하고 조회부터 확인합니다.', sections: [
			{ id: 'connect', title: '연결하기', steps: [
				{ title: '연결 방식을 고릅니다', text: ['AI 도구가 지원하면 OAuth를, 아니면 개인 키를 사용합니다. 처음에는 read 권한과 짧은 만료를 고릅니다.'] },
				{ title: '계정 화면의 설정을 복사합니다', text: ['엔드포인트와 mcp.json은 화면에 표시된 값을 그대로 사용합니다. 개인 키는 한 번만 표시됩니다.'] },
				{ title: '조회 요청으로 확인합니다', text: ['AI 도구에서 인스턴스 목록처럼 아무것도 바꾸지 않는 요청을 먼저 실행합니다.'] },
			] },
			{ id: 'cleanup', title: '회수하기', paragraphs: ['쓰지 않는 개인 키와 OAuth 연결은 계정 화면에서 회수하고, AI 도구의 로컬 설정도 지웁니다.'] },
		] },
		{ slug: 'tips', name: '팁', summary: '키가 든 설정 파일은 비밀입니다.', sections: [
			{ id: 'safety', title: '안전하게 쓰기', bullets: ['키나 Authorization 값을 저장소, 화면 캡처, 지원 요청에 넣지 않습니다.', 'AI 도구의 도구 실행 승인을 켜 두고, 변경이 필요할 때만 manage 키를 만듭니다.'] },
		] },
		{ slug: 'troubleshooting', name: '문제 해결', summary: '상태 코드로 원인을 좁힙니다.', sections: [
			{ id: 'common', title: '자주 겪는 문제', bullets: ['401: 키 누락, 만료, 회수를 확인합니다. 브라우저 토큰이나 Lumen API 키는 MCP 키가 아닙니다.', '404: 엔드포인트 주소와 서비스 활성화를 확인합니다.', '변경 도구가 거부됨: 키 권한(read/manage)과 프로젝트 역할을 확인합니다.'], links: [{ label: '자세한 MCP 가이드', href: '/docs/mcp' }] },
		] },
	],
	en: [
		{ slug: 'overview', name: 'Overview', summary: 'Connect an external AI tool to Afterglow MCP to read or manage your project’s resources.', sections: [
			{ id: 'start', title: 'Where do I start?', paragraphs: ['Select your project and open External AI access in your account. The tutorial button walks you through creating and revoking a personal key.'], links: [{ label: 'Open external AI access', href: '/dashboard/account/mcp' }] },
		] },
		{ slug: 'concepts', name: 'Concepts', summary: 'Connect with either OAuth or a personal key.', sections: [
			{ id: 'access', title: 'Sign-in and permissions', bullets: ['OAuth: connect by signing in and consenting, without copying a key.', 'Personal key: bound to the person who made it and the project selected at that time.', 'read only looks; manage can also make permitted changes.'] },
		] },
		{ slug: 'how-to', name: 'How to', summary: 'Connect with the least permission and check a read first.', sections: [
			{ id: 'connect', title: 'Connect', steps: [
				{ title: 'Choose how to connect', text: ['Use OAuth if your AI tool supports it, otherwise a personal key. Start with read permission and a short expiry.'] },
				{ title: 'Copy the settings from the account page', text: ['Use the endpoint and mcp.json exactly as shown. A personal key is shown only once.'] },
				{ title: 'Check with a read request', text: ['First ask the AI tool for something that changes nothing, such as your instance list.'] },
			] },
			{ id: 'cleanup', title: 'Revoke', paragraphs: ['Revoke unused personal keys and OAuth connections on the account page, and remove the local settings from your AI tool.'] },
		] },
		{ slug: 'tips', name: 'Tips', summary: 'A settings file that holds a key is a secret.', sections: [
			{ id: 'safety', title: 'Use it safely', bullets: ['Never put the key or Authorization value in a repository, screenshot or support request.', 'Keep tool approval on in your AI tool, and create a manage key only when you need changes.'] },
		] },
		{ slug: 'troubleshooting', name: 'Troubleshooting', summary: 'Narrow the cause by status code.', sections: [
			{ id: 'common', title: 'Common problems', bullets: ['401: check for a missing, expired or revoked key. A browser token or Lumen API key is not an MCP key.', '404: check the endpoint address and that the service is enabled.', 'A changing tool is refused: check the key permission (read or manage) and your project role.'], links: [{ label: 'Detailed MCP guide', href: '/docs/mcp' }] },
		] },
	],
};
