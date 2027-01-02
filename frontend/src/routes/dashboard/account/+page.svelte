<script lang="ts">
  import PersonalProjectLabelSection from '$lib/components/account/PersonalProjectLabelSection.svelte';
  import ProfileSection from '$lib/components/account/ProfileSection.svelte';
  import LoginPreferenceSection from '$lib/components/account/LoginPreferenceSection.svelte';
  import SecondFactorSection from '$lib/components/account/SecondFactorSection.svelte';
  import PasswordSection from '$lib/components/account/PasswordSection.svelte';
  import EmailNotificationsSection from '$lib/components/account/EmailNotificationsSection.svelte';
</script>

<div class="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
  <div class="space-y-4">
    <ProfileSection />
    <PersonalProjectLabelSection />
  </div>
  <div class="space-y-4">
    <PasswordSection />
    <SecondFactorSection />
    <LoginPreferenceSection />
    <EmailNotificationsSection />
  </div>
</div>
