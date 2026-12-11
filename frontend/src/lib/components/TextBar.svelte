<script lang="ts">
interface Props {
    /** How many digits wide the bar is. */
    length: number;
}

const { length }: Props = $props();
</script>

<!-- A bar in place of a text, in a skeleton. It sits on a line of the text it
     replaces, so the line keeps its height: a skeleton with the same markup
     as its rows is as tall as they are. Figure spaces, which do not collapse,
     give it its width. The bar is thinner than the text, so the bars of two
     lines do not touch. It never gets wider than its line. -->
<span class="inline-block h-[0.7em] max-w-full overflow-hidden rounded bg-surface-200-800 align-middle">{'\u2007'.repeat(length)}</span>
