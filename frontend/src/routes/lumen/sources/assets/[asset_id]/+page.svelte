<script lang="ts">
	import { page } from '$app/state';
	import ChatSourcePage from '$lib/components/chat/ChatSourcePage.svelte';
</script>

<ChatSourcePage assetId={page.params.asset_id} />
