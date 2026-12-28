import { imageDimensions } from './imageStudioOptions';

/**
 * The element that actually scrolls. An IntersectionObserver `rootMargin` only widens its root,
 * so observing against the viewport would give no look-ahead inside the console's scrolling main.
 */
export function scrollRoot(node: Element): Element | null {
	for (let parent = node.parentElement; parent; parent = parent.parentElement) {
		if (/(auto|scroll)/.test(getComputedStyle(parent).overflowY)) return parent;
	}
	return null;
}

/** Ratios measured from decoded images, for rows the server sent without dimensions. */
const measured = new Map<string, number>();

export function rememberImageRatio(assetId: string, width: number, height: number): void {
	if (width > 0 && height > 0) measured.set(assetId, width / height);
}

/**
 * width / height for a tile before its image exists: stored dimensions, then a ratio measured
 * earlier, then the requested size, then square.
 */
export function tileRatio(asset: { asset_id?: string; width?: number | null; height?: number | null } | null | undefined, requestedSize?: string | null): number {
	if (asset?.width && asset.height && asset.width > 0 && asset.height > 0) return asset.width / asset.height;
	const known = asset?.asset_id ? measured.get(asset.asset_id) : undefined;
	if (known) return known;
	const size = requestedSize ? imageDimensions(requestedSize) : null;
	return size ? size[0] / size[1] : 1;
}
