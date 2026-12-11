<script lang="ts">
import { untrack } from 'svelte';
import Sheet from '#lib/components/Sheet.svelte';
import * as m from '#lib/paraglide/messages.js';

/** Take an avatar with the computer's camera, in a dialog with a live
 *  preview, round like the avatar. The photo taken goes straight on to be
 *  cropped, where it can be taken again. With several cameras, radio buttons
 *  pick one, and the browser keeps that choice for the next photo. */

interface Props {
    open: boolean;
    /** The photo taken, as a JPEG file. */
    onPhoto: (file: File) => void;
    /** Pick a file instead, when the camera cannot be used. */
    onChoosePicture: () => void;
}

let { open = $bindable(), onPhoto, onChoosePicture }: Props = $props();

const uid = $props.id();

/** Why the camera could not be used. Each case gets its own message. */
type Failure = 'blocked' | 'busy' | 'missing';

let video = $state<HTMLVideoElement>();
let stream = $state.raw<MediaStream | null>(null);
let failure = $state<Failure | null>(null);
/** Whether the preview plays. The shutter waits for it. */
let ready = $state(false);
/** A camera of the computer, as the radio buttons list it. */
interface CameraOption {
    id: string;
    label: string;
}

/** The cameras found once the camera is allowed. Before that, the browser
 *  gives neither their names nor their number. */
let cameras = $state<CameraOption[]>([]);
/** The camera the preview shows. */
let cameraId = $state('');

/** Where the browser keeps the camera picked last. */
const CAMERA_KEY = 'avatar_camera';

/** The camera picked last on this browser, if any. */
function savedCamera(): string | null {
    try {
        return localStorage.getItem(CAMERA_KEY);
    } catch {
        return null;
    }
}

/** Keep the camera picked, or forget it with null. */
function saveCamera(id: string | null) {
    try {
        if (id) localStorage.setItem(CAMERA_KEY, id);
        else localStorage.removeItem(CAMERA_KEY);
    } catch {
        // Storage blocked: the default camera opens next time.
    }
}

/** Ask for a camera by id, or for the front one without an id. */
function getCamera(id: string | null): Promise<MediaStream> {
    return navigator.mediaDevices.getUserMedia({
        video: id ? { deviceId: { exact: id } } : { facingMode: 'user' },
        audio: false,
    });
}

/** List the computer's cameras. A camera without a name gets a number. */
async function listCameras() {
    const found = await navigator.mediaDevices
        .enumerateDevices()
        .catch(() => []);
    cameras = found
        .filter((device) => device.kind === 'videoinput')
        .map((device, index) => ({
            id: device.deviceId,
            label: device.label || m.avatar_cameraNumber({ number: index + 1 }),
        }));
}

/** Incremented on each start and stop. A stream that arrives after a newer
 *  call is stopped at once. */
let attempt = 0;

/** Map a getUserMedia error to a failure. */
function failureOf(error: unknown): Failure {
    const name = error instanceof DOMException ? error.name : '';
    if (name === 'NotAllowedError' || name === 'SecurityError') {
        return 'blocked';
    }
    if (name === 'NotFoundError' || name === 'OverconstrainedError') {
        return 'missing';
    }
    return 'busy';
}

/** Start the camera picked last, or the default one. */
async function start() {
    const mine = ++attempt;
    failure = null;
    ready = false;
    const wanted = savedCamera();
    try {
        let media: MediaStream;
        try {
            media = await getCamera(wanted);
        } catch (error) {
            // The camera picked last is gone or does not start, as an
            // infrared camera may not: forget it and open the default one.
            // A blocked camera stays blocked whichever one is asked for.
            if (!wanted || failureOf(error) === 'blocked') throw error;
            saveCamera(null);
            media = await getCamera(null);
        }
        if (mine !== attempt) {
            for (const track of media.getTracks()) track.stop();
            return;
        }
        stream = media;
        cameraId = media.getVideoTracks()[0]?.getSettings().deviceId ?? '';
        // An unplugged webcam, or one taken by the system, ends its track.
        for (const track of media.getVideoTracks()) {
            track.addEventListener('ended', () => {
                if (mine === attempt) void cameraLost();
            });
        }
        await listCameras();
    } catch (error) {
        if (mine === attempt) failure = failureOf(error);
    }
}

/** The camera stopped on its own: the dialog says whether it is gone or
 *  taken by another app. */
async function cameraLost() {
    attempt++;
    for (const track of stream?.getTracks() ?? []) track.stop();
    stream = null;
    ready = false;
    await listCameras();
    failure = cameras.some((camera) => camera.id === cameraId)
        ? 'busy'
        : 'missing';
}

/** Show another camera, and keep it for the next photo. */
function switchCamera(id: string) {
    saveCamera(id);
    cameraId = id;
    // Some computers cannot run two cameras at once: stop first.
    stop();
    void start();
}

/** Stop the camera, which turns its light off. */
function stop() {
    attempt++;
    for (const track of stream?.getTracks() ?? []) track.stop();
    stream = null;
    ready = false;
}

$effect(() => {
    if (!open) return;
    untrack(() => void start());
    return stop;
});

$effect(() => {
    if (video) video.srcObject = stream;
});

/** Take the current frame as a JPEG, close, and hand it on. The preview is
 *  mirrored, as a mirror would show the musician, but the photo is not: it
 *  is saved the way others see them. */
async function shoot() {
    if (!video?.videoWidth) return;
    const mine = attempt;
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext('2d')?.drawImage(video, 0, 0);
    const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob(resolve, 'image/jpeg', 0.92),
    );
    // A camera switched meanwhile: that frame is from the other one.
    if (!blob || !open || mine !== attempt) return;
    open = false;
    onPhoto(new File([blob], 'avatar.jpg', { type: 'image/jpeg' }));
}

/** Close, and pick a file instead. */
function choosePicture() {
    open = false;
    onChoosePicture();
}

const failureText = $derived(
    failure === 'blocked'
        ? m.avatar_cameraBlocked()
        : failure === 'missing'
          ? m.avatar_cameraMissing()
          : m.avatar_cameraBusy(),
);
</script>

<Sheet bind:open title={m.avatar_takePhoto()} width="sm">
	<div class="flex flex-col items-center gap-3 py-2">
		{#if failure}
			<p class="text-sm text-center" role="alert">{failureText}</p>
		{:else}
			<div class="relative aspect-square w-full max-w-72 overflow-hidden rounded-full bg-surface-200-800">
				<!-- svelte-ignore a11y_media_has_caption: a live camera has nothing to caption. -->
				<video bind:this={video} autoplay muted playsinline onplaying={() => (ready = true)} class="h-full w-full object-cover -scale-x-100"></video>
				{#if !ready}
					<p class="absolute inset-0 grid place-items-center px-6 text-center text-sm text-surface-600-400" aria-live="polite">{m.avatar_cameraStarting()}</p>
				{/if}
			</div>
		{/if}
		{#if cameras.length > 1 && failure !== 'blocked'}
			<div class="w-full space-y-2" role="radiogroup" aria-label={m.avatar_camera()}>
				<span class="field-label">{m.avatar_camera()}</span>
				<div class="flex flex-col gap-2">
					{#each cameras as camera (camera.id)}
						<label class="flex items-center gap-2 rounded-lg border p-3 min-h-12 text-sm cursor-pointer has-focus-visible:outline-2 has-focus-visible:outline-primary-700-300 {cameraId === camera.id ? 'border-primary-500 preset-tonal-primary' : 'border-surface-200-800'}">
							<input type="radio" name="{uid}-camera" value={camera.id} class="radio" checked={cameraId === camera.id} onchange={() => switchCamera(camera.id)} />
							<span class="min-w-0 break-words">{camera.label}</span>
						</label>
					{/each}
				</div>
			</div>
		{/if}
	</div>

	{#snippet footer()}
		<div class="flex flex-wrap justify-end gap-2">
			{#if failure}
				{#if failure === 'busy'}
					<button type="button" class="btn preset-tonal" onclick={() => void start()}>{m.avatar_cameraTryAgain()}</button>
				{/if}
				<button type="button" class="btn preset-filled-primary-500" onclick={choosePicture}>{m.avatar_choosePicture()}</button>
			{:else}
				<button type="button" class="btn preset-filled-primary-500" disabled={!ready} onclick={() => void shoot()}>{m.avatar_shutter()}</button>
			{/if}
		</div>
	{/snippet}
</Sheet>
