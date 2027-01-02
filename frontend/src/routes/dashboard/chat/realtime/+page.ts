import { redirect } from '@sveltejs/kit';

// Realtime voice models now live in the Audio Studio's realtime tab.
export const load = () => {
	redirect(308, '/dashboard/chat/audio?mode=realtime');
};
