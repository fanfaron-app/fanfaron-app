<script lang="ts">
import { apiFetch, apiUrl } from '#lib/api.ts';
import { AutoSaver, refusal, type SaveBatch } from '#lib/autosave.svelte.ts';
import AutoSaveStatus from '#lib/components/AutoSaveStatus.svelte';
import AvatarDropzone from '#lib/components/AvatarDropzone.svelte';
import FieldSaveState from '#lib/components/FieldSaveState.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PickerField from '#lib/components/PickerField.svelte';
import SegmentedChoice from '#lib/components/SegmentedChoice.svelte';
import { debounce } from '#lib/debounce.ts';
import { readApiError } from '#lib/errors.ts';
import { MAX_EDGE } from '#lib/image-downscale.ts';
import {
    DIET_ICONS,
    DIETS,
    dietLabel,
    GARMENT_CUTS,
    GARMENT_SIZES,
    garmentCutLabel,
} from '#lib/logistics.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { auth, currentUser } from '#lib/stores/auth.ts';
import { apiUpload } from '#lib/upload.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';

let name = $state($currentUser?.name ?? '');
let avatarUrl: string | null = $state($currentUser?.avatar ?? null);
let uploading = $state(false);
let error = $state('');

const avatarUpload = new UploadTracker();

const debouncedSaveName = debounce(() => saver.save(), 2000);

// --- Practical details ---

// The fields use the empty string for no answer, and the API uses null, which
// means "I would rather not say". The two mean the same thing here, so the
// conversion happens at the edge rather than in the markup.
let garmentCut = $state($currentUser?.garment_cut ?? '');
let garmentSize = $state($currentUser?.garment_size ?? '');
let diet = $state($currentUser?.diet ?? '');

/** Set a practical detail and save it. Offline, nothing changes. */
function answer(field: 'garment_cut' | 'garment_size' | 'diet', value: string) {
    if (blockedOffline()) return;
    if (field === 'garment_cut') garmentCut = value;
    else if (field === 'garment_size') garmentSize = value;
    else diet = value;
    saver.save();
}

// What the server has. Updated by each save that goes through, so the fields
// it sent stop differing at once.
let saved = $state({
    // Trimmed as the field compares it: a stored name with a stray space
    // must not count as a change nobody made.
    name: ($currentUser?.name ?? '').trim(),
    garment_cut: $currentUser?.garment_cut ?? '',
    garment_size: $currentUser?.garment_size ?? '',
    diet: $currentUser?.diet ?? '',
});

/** The fields that differ from the saved ones, with their value. An empty
 *  name is never sent: the account keeps its name. */
const pending = $derived.by(() => {
    const changed: Record<string, string> = {};
    const trimmed = name.trim();
    if (trimmed && trimmed !== saved.name) changed.name = trimmed;
    if (garmentCut !== saved.garment_cut) changed.garment_cut = garmentCut;
    if (garmentSize !== saved.garment_size) changed.garment_size = garmentSize;
    if (diet !== saved.diet) changed.diet = diet;
    return changed;
});

/** Build the save of what changed, among the fields `include` accepts. */
function prepare(include: (field: string) => boolean): SaveBatch | null {
    const values = { ...pending };
    const fields = Object.keys(values).filter(include);
    if (fields.length === 0) return null;
    // The API takes null for no answer.
    const body = Object.fromEntries(fields.map((f) => [f, values[f] || null]));
    return {
        fields,
        run: async () => {
            const response = await apiFetch('/api/auth/profile', {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });
            if (!response.ok) return refusal(response);
            saved = {
                ...saved,
                ...Object.fromEntries(fields.map((f) => [f, values[f]])),
            };
            await auth.check(true);
            return null;
        },
    };
}

// Saves one at a time, and says nothing unless a save is slow or fails: the
// chosen answer is the feedback.
const saver = new AutoSaver({ prepare, pending: () => pending });

async function uploadAvatar(file: File) {
    if (blockedOffline()) return;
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
    if (blockedOffline()) return;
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
</script>

<PageHeader title={m.profile_personalInfo()} backHref="/settings" />

<section class="space-y-6" aria-busy={saver.busy}>
	<AutoSaveStatus {saver} />
	{#if error}
		<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
	{/if}

	<!-- Avatar first, large and centered, mirroring the band logo on the fanfare
	     identity page. -->
	<div class="flex flex-col items-center gap-2">
		<span class="text-sm font-semibold">{m.profile_avatar()}</span>
		<AvatarDropzone
			src={avatarUrl ? apiUrl(avatarUrl) : null}
			alt={m.profile_yourAvatar()}
			size="w-28 h-28"
			removeLabel={m.profile_removeAvatar()}
			imageMaxEdge={MAX_EDGE.avatar}
			tracker={avatarUpload}
			camera
			disabled={uploading}
			onFile={uploadAvatar}
			onRemove={deleteAvatar}
		/>
	</div>

	<div class="space-y-1">
		<div class="flex items-center gap-2">
			<label for="name" class="text-sm font-semibold">{m.profile_name()}</label>
		</div>
		<input
			id="name"
			type="text"
			class="input"
			enterkeyhint="done"
			bind:value={name}
			maxlength={200}
			aria-describedby="name-note"
			oninput={() => debouncedSaveName()}
			onblur={() => saver.save()}
		/>
		<FieldSaveState {saver} field="name" id="name-note" />
	</div>



	<!-- What the band orders and cooks. Kept on the account rather than on each
	     membership: a body and a diet do not change from one band to the next.
	     The hint says who reads it, because collecting this quietly would be the
	     one thing that makes it unwelcome. -->
	<div class="card preset-outlined-surface-500 p-4 space-y-3">
		<div class="flex items-center gap-2">
			<h3 class="text-sm font-semibold">{m.profile_logistics()}</h3>
		</div>
		<p class="text-sm text-surface-500">{m.profile_logisticsHint()}</p>

		<!-- A second tap on the chosen answer clears it: an answer may stay
		     empty. -->
		<div class="space-y-1">
			<span id="garment-cut" class="text-sm font-semibold block">{m.profile_garmentCut()}</span>
			<SegmentedChoice
				labelledby="garment-cut"
				options={GARMENT_CUTS.map((cut) => ({ value: cut, label: garmentCutLabel(cut) }))}
				value={garmentCut || null}
				onchange={(cut) => answer('garment_cut', cut)}
				onclear={() => answer('garment_cut', '')}
			/>
			<FieldSaveState {saver} field="garment_cut" />
		</div>

		<PickerField
			label={m.profile_garmentSize()}
			title={m.profile_garmentSize()}
			groups={[{ items: ['', ...GARMENT_SIZES] }]}
			value={garmentSize}
			onpick={(size) => answer('garment_size', size)}
			itemId={(size) => size}
			itemLabel={(size) => size || m.logistics_notSpecified()}
			noSearch
		/>
		<FieldSaveState {saver} field="garment_size" />

		<div class="space-y-1">
			<span id="diet" class="text-sm font-semibold block">{m.profile_diet()}</span>
			<SegmentedChoice
				labelledby="diet"
				options={DIETS.map((value) => ({ value, label: dietLabel(value), icon: DIET_ICONS[value] }))}
				value={diet || null}
				onchange={(value) => answer('diet', value)}
				onclear={() => answer('diet', '')}
			/>
			<FieldSaveState {saver} field="diet" />
		</div>
	</div>
</section>
