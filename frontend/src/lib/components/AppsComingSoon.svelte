<script lang="ts">
import { Smartphone } from '@lucide/svelte';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    class?: string;
}

const { class: extra = '' }: Props = $props();
</script>

<!-- The store apps are not released yet. This is text, not store badges: the
     stores forbid greyed-out badges, and a badge with no link looks broken.
     The dashed border marks it as news, with no action. The caller decides
     where it shows: on the home page of the website only. -->
<div class="flex items-center gap-3 rounded-xl border border-dashed border-surface-300-700 px-4 py-3 text-sm {extra}">
	<Smartphone size={20} aria-hidden="true" class="shrink-0 text-surface-600-400" />
	<p class="font-semibold text-surface-950-50">{m.home_appsSoonTitle()}</p>
</div>
