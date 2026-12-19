// 목업에는 mermaid 블록이 없다(번들 크기).
export default {
	initialize(): void {},
	async render(): Promise<{ svg: string }> {
		return { svg: '' };
	}
};
