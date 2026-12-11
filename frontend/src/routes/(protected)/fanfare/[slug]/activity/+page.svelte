<script lang="ts">
import { Newspaper } from '@lucide/svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import * as m from '#lib/paraglide/messages.js';
</script>

<EmptyState icon={Newspaper} message={m.activity_selectHint()} />
