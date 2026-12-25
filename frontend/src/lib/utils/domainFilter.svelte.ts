import { untrack } from 'svelte';
import { goto } from '$app/navigation';
import { page } from '$app/state';
import type { DirectoryDomain } from '$lib/types/adminDirectory';
import type { TableColumn, TableViewState } from './tableView.svelte';

const KEY = 'domain';

/** Names are not unique across Keystone, so equal names also show the start of their ID. */
export function domainLabeler(domains: readonly DirectoryDomain[]): (id: string) => string {
	const names = new Map(domains.map((domain) => [domain.id, domain.name]));
	const uses = new Map<string, number>();
	for (const name of names.values()) uses.set(name, (uses.get(name) ?? 0) + 1);
	return (id) => {
		const name = names.get(id);
		if (!name) return id;
		return (uses.get(name) ?? 0) > 1 ? `${name} (${id.slice(0, 8)})` : name;
	};
}

export function domainColumn<Row extends { domain_id: string }>(label: string, domains: readonly DirectoryDomain[]): TableColumn<Row> {
	const name = domainLabeler(domains);
	return {
		key: KEY,
		label,
		value: (row) => name(row.domain_id),
		filterValues: (row) => [row.domain_id],
		format: (_, row) => name(row.domain_id),
		// Domains without a matching row stay selectable, with a count of zero.
		filterOptions: () => domains.map((domain) => ({ value: domain.id, label: name(domain.id), count: 0 })),
	};
}

/** The one domain the table is filtered to, or an empty string. */
export function filteredDomain(state: TableViewState): string {
	const values = state.filters[KEY] ?? [];
	return values.length === 1 ? values[0] : '';
}

/** Moves an active domain filter to the domain of a row that was just created, so the row is not hidden. */
export function showDomain(state: TableViewState, id: string): void {
	const values = state.filters[KEY];
	if (values && !values.includes(id)) state.filters = { ...state.filters, [KEY]: [id] };
}

/**
 * Keeps the `domain_id` of the address and the domain filter equal, so older links open filtered
 * and a filtered table can be shared. Call during component initialization.
 */
export function linkDomainFilter(state: TableViewState): void {
	let applied = page.url.searchParams.get('domain_id') ?? '';
	if (applied) state.filters = { ...state.filters, [KEY]: [applied] };
	$effect(() => {
		const linked = page.url.searchParams.get('domain_id') ?? '';
		untrack(() => {
			if (linked === applied) return;
			applied = linked;
			const filters = { ...state.filters };
			delete filters[KEY];
			state.filters = linked ? { ...filters, [KEY]: [linked] } : filters;
		});
	});
	$effect(() => {
		const next = filteredDomain(state);
		untrack(() => {
			if (next === applied) return;
			applied = next;
			const url = new URL(page.url);
			if (next) url.searchParams.set('domain_id', next);
			else url.searchParams.delete('domain_id');
			void goto(url, { replaceState: true, keepFocus: true, noScroll: true });
		});
	});
}
