// 목업은 코드 하이라이트를 쓰지 않는다(번들 크기). chatMarkdown 은 실패 시 원문 코드 블록을 유지한다.
export async function codeToHtml(code: string): Promise<string> {
	return `<pre><code>${code.replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c] ?? c)}</code></pre>`;
}
