<script lang="ts">
import { apiUrl } from '#lib/api.ts';
import { initial } from '#lib/initial.ts';
import { FailedImages } from '#lib/offline/failed-images.ts';
import { offlineImage } from '#lib/offline/image.ts';

interface Props {
    logo: string | null;
    name: string;
    /** Width and height, in px. */
    size: 20 | 24 | 28 | 40 | 56 | 80;
    /** Empty when the band's name shows beside it. */
    alt?: string;
    /** A ring, a border, a position, a press feedback: what the place adds. */
    class?: string;
}

const { logo, name, size, alt = '', class: extra = '' }: Props = $props();
const failed = new FailedImages();

const SIZES: Record<Props['size'], string> = {
    20: 'size-5 text-[9px]',
    24: 'size-6 text-[10px]',
    28: 'size-7 text-xs',
    40: 'size-10 text-sm',
    56: 'size-14 text-xl',
    80: 'size-20 text-3xl',
};
</script>

<!-- A band's logo, or its initial on a grey disc when it has none or it
     does not load. -->
{#if logo && !failed.has(logo)}
	<img use:offlineImage={apiUrl(logo)} onerror={failed.onerror(logo)} {alt} class="{SIZES[size]} shrink-0 rounded-full object-cover {extra}" />
{:else}
	<span
		role={alt ? 'img' : undefined}
		aria-label={alt || undefined}
		aria-hidden={alt ? undefined : 'true'}
		class="{SIZES[size]} grid shrink-0 place-items-center rounded-full bg-surface-300-700 font-bold {extra}"
	>
		{initial(name)}
	</span>
{/if}
