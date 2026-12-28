export function isDocsPath(pathname: string): boolean {
	return pathname === '/docs' || pathname.startsWith('/docs/');
}

export function isReadingPath(pathname: string): boolean {
	return isDocsPath(pathname) || pathname === '/services' || pathname.startsWith('/services/');
}
