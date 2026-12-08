import { readable } from 'svelte/store';
export const page = readable({ url: new URL('https://afterglow.local/dashboard/chat'), params: {}, data: {}, status: 200, error: null, route: { id: '/dashboard/chat' }, state: {}, form: null });
export const navigating = readable(null);
export const updated = { subscribe: readable(false).subscribe, check: async () => false };
