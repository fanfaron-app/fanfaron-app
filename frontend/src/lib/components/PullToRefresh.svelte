<script lang="ts">
/**
 * Pull-to-refresh component that triggers a full page reload.
 * Listens to touch events on the window and shows a visual indicator.
 */

import { isOverlayOpen } from '#lib/modal.ts';

const THRESHOLD = 80;
const MAX_PULL = 120;
const RESISTANCE = 0.4;

let startY = $state(0);
let startX = 0;
// Once a gesture is judged horizontal (a detail-pager swipe) it must never arm
// the pull, otherwise the swipe briefly shows the refresh spinner.
let horizontal = false;
let pullDistance = $state(0);
let refreshing = $state(false);

const progress = $derived(Math.min(pullDistance / THRESHOLD, 1));
const rotation = $derived(progress * 360);

function onTouchStart(e: TouchEvent) {
    if (refreshing) return;
    // A full-screen viewer or modal scrolls its own inner container, so
    // window.scrollY stays 0 — don't arm the pull and reload underneath it.
    if (isOverlayOpen()) return;
    if (window.scrollY > 0) return;
    startY = e.touches[0].clientY;
    startX = e.touches[0].clientX;
    horizontal = false;
}

function onTouchMove(e: TouchEvent) {
    if (!startY || refreshing) return;
    const dy = e.touches[0].clientY - startY;
    const dx = e.touches[0].clientX - startX;
    // Lock out horizontal-dominant gestures (swipe between detail items).
    if (!horizontal && Math.abs(dx) > Math.abs(dy) && Math.abs(dx) > 10) {
        horizontal = true;
        pullDistance = 0;
    }
    if (horizontal) return;
    if (dy > 0 && window.scrollY === 0) {
        pullDistance = Math.min(dy * RESISTANCE, MAX_PULL);
    } else {
        pullDistance = 0;
    }
}

function onTouchEnd() {
    if (refreshing) return;
    if (!horizontal && pullDistance >= THRESHOLD) {
        refreshing = true;
        location.reload();
    } else {
        pullDistance = 0;
        startY = 0;
        horizontal = false;
    }
}
</script>

<svelte:window
    ontouchstart={onTouchStart}
    ontouchmove={onTouchMove}
    ontouchend={onTouchEnd}
/>

{#if pullDistance > 0 || refreshing}
    <div
        class="fixed top-0 inset-x-0 z-50 flex justify-center pointer-events-none"
        style="padding-top: {refreshing ? 16 : Math.max(pullDistance - 20, 0)}px; transition: {refreshing ? 'padding-top 0.2s ease' : 'none'};"
    >
        <div
            class="w-8 h-8 rounded-full border-3 border-surface-400 border-t-primary-500"
            class:animate-spin={refreshing}
            style="transform: rotate({rotation}deg); opacity: {progress};"
        ></div>
    </div>
{/if}
