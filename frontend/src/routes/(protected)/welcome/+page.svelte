<script lang="ts">
import { apiFetch, apiUrl } from '#lib/api.ts';
import AvatarDropzone from '#lib/components/AvatarDropzone.svelte';
import JoiningBandHint from '#lib/components/JoiningBandHint.svelte';
import { readApiError } from '#lib/errors.ts';
import { MAX_EDGE } from '#lib/image-downscale.ts';
import { postAuthDestination } from '#lib/onboarding.ts';
import * as m from '#lib/paraglide/messages.js';
import { auth, currentUser } from '#lib/stores/auth.ts';
import { apiUpload } from '#lib/upload.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';
import { goto } from '$app/navigation';

let name = $state($currentUser?.name ?? '');
let avatarUrl: string | null = $state($currentUser?.avatar ?? null);
let saving = $state(false);
let uploading = $state(false);
let error = $state('');

const avatarUpload = new UploadTracker();

async function uploadAvatar(file: File) {
    error = '';
    uploading = true;
    const formData = new FormData();
    formData.append('file', file);
    try {
        avatarUpload.start();
        const response = await apiUpload('/api/auth/profile/avatar', formData, {
            onProgress: avatarUpload.report,
        });
        if (response.ok) {
            const result = await response.json();
            avatarUrl = result.avatar;
            await auth.check(true);
        } else {
            error = await readApiError(
                response,
                m.profile_failedToUploadAvatar,
            );
        }
    } catch {
        error = m.profile_failedToUploadAvatar();
    } finally {
        avatarUpload.reset();
        uploading = false;
    }
}

async function deleteAvatar() {
    error = '';
    const response = await apiFetch('/api/auth/profile/avatar', {
        method: 'DELETE',
    });
    if (response.ok) {
        avatarUrl = null;
        await auth.check(true);
    } else {
        error = await readApiError(response, m.profile_failedToDeleteAvatar);
    }
}

async function handleContinue() {
    const trimmed = name.trim();
    if (!trimmed) return;
    error = '';
    saving = true;
    try {
        const response = await apiFetch('/api/auth/profile', {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name: trimmed }),
        });
        if (!response.ok) {
            error = await readApiError(response, m.profile_failedToSave);
            return;
        }
        await auth.check(true);
        goto(postAuthDestination());
    } catch {
        error = m.common_connectionError();
    } finally {
        saving = false;
    }
}
</script>

<svelte:head>
	<title>{m.welcome_title()}</title>
</svelte:head>

<main class="onboarding-screen justify-start p-4 medium:p-8 space-y-6">
	<header class="space-y-1 text-center">
		<h1 class="text-2xl font-bold">{m.welcome_heading()}</h1>
		<JoiningBandHint />
		<p class="text-surface-600-400">{m.welcome_subtitle()}</p>
	</header>

	{#if error}
		<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
	{/if}

	<form onsubmit={(e) => { e.preventDefault(); handleContinue(); }}>
		<div class="card preset-outlined-surface-200-800 p-6 space-y-5">
			<div class="space-y-1">
				<label for="welcome-name" class="text-sm font-semibold">{m.welcome_nameLabel()}</label>
				<!-- svelte-ignore a11y_autofocus -->
				<input
					id="welcome-name"
					type="text"
					bind:value={name}
					placeholder={m.welcome_namePlaceholder()}
					class="input"
					maxlength={200}
					enterkeyhint="done"
					autofocus
					disabled={saving}
				/>
			</div>

			<div class="flex flex-col items-center gap-2">
				<span class="text-sm font-semibold">{m.profile_avatar()}</span>
				<AvatarDropzone
					src={avatarUrl ? apiUrl(avatarUrl) : null}
					alt={m.profile_yourAvatar()}
					size="w-20 h-20"
					removeLabel={m.profile_removeAvatar()}
					imageMaxEdge={MAX_EDGE.avatar}
					tracker={avatarUpload}
					disabled={uploading || saving}
					onFile={uploadAvatar}
					onRemove={deleteAvatar}
				/>
			</div>

			<div class="border-t border-surface-200-800 pt-5">
				<button
					type="submit"
					class="btn preset-filled-primary-500 w-full"
					disabled={saving || !name.trim()}
				>
					{saving ? m.profile_saving() : m.welcome_continue()}
				</button>
			</div>
		</div>
	</form>
</main>
