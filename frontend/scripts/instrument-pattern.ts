// Draws static/instrument-pattern.svg, the backdrop of the sign-in pages on a
// wide screen: the app's instrument icons, scattered.
//
// The icons sit at random spots, but never closer than a set distance: Poisson
// disk sampling (Bridson's algorithm). The eye then finds no rows or columns,
// and the density stays even. The tile wraps at its edges, so its copies meet
// without a seam. A fixed seed keeps the file the same from one run to the
// next, and a test checks that the file matches the icons.
//
// Run it again after a change to src/lib/instrument-icons.ts:
//     node scripts/instrument-pattern.ts

import { writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { INSTRUMENT_ICONS } from '../src/lib/instrument-icons.ts';

const SIZE = 480;
const MIN_DISTANCE = 33;
// Candidates are tried close to an existing icon, so few gaps stay open: the
// closer to 1, the more even the density.
const SPREAD = 1.25;
const ATTEMPTS = 60;
const SCALE = 0.75;
const SEED = 23;
// Near duplicates of the instruments that stay, those too rare in a brass
// band, and the vocals, which play no instrument.
const SKIPPED = new Set([
    'SAX_SOPRANO',
    'SAX_BARITONE',
    'BASS_TROMBONE',
    'FLUTE',
    'DOUBLE_BASS',
    'ACCORDION',
    'VOCALS',
]);
// How far an icon reaches from its centre: half the diagonal of its 24-unit
// box, at its largest scale, plus half a stroke. A copy is drawn across an
// edge whenever the icon may cross it.
const REACH = 12 * Math.SQRT2 * SCALE * 1.08 + 1;

/** A small seeded generator (mulberry32), so the tile never changes by chance. */
function generator(seed: number): () => number {
    let state = seed >>> 0;
    return () => {
        state = (state + 0x6d2b79f5) >>> 0;
        let t = state;
        t = Math.imul(t ^ (t >>> 15), t | 1);
        t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}

type Point = [number, number];

/** The distance between two points of a tile that wraps at its edges. */
function wrappedDistance(a: Point, b: Point): number {
    const dx = Math.abs(a[0] - b[0]);
    const dy = Math.abs(a[1] - b[1]);
    return Math.hypot(Math.min(dx, SIZE - dx), Math.min(dy, SIZE - dy));
}

/** Points no closer than MIN_DISTANCE to each other, on the wrapped tile. */
function poissonDisk(random: () => number): Point[] {
    // A cell no wider than MIN_DISTANCE / √2 holds one point at most.
    const cells = Math.ceil(SIZE / (MIN_DISTANCE / Math.SQRT2));
    const cell = SIZE / cells;
    const grid: (Point | null)[][] = Array.from({ length: cells }, () =>
        new Array<Point | null>(cells).fill(null),
    );
    const at = (p: Point) => [Math.floor(p[0] / cell), Math.floor(p[1] / cell)];
    const first: Point = [random() * SIZE, random() * SIZE];
    const points: Point[] = [first];
    const active: Point[] = [first];
    const [fx, fy] = at(first);
    grid[fy][fx] = first;
    while (active.length > 0) {
        const index = Math.floor(random() * active.length);
        const base = active[index];
        let placed = false;
        for (let attempt = 0; attempt < ATTEMPTS && !placed; attempt++) {
            const angle = random() * 2 * Math.PI;
            const radius = MIN_DISTANCE * (1 + (SPREAD - 1) * random());
            const p: Point = [
                (((base[0] + radius * Math.cos(angle)) % SIZE) + SIZE) % SIZE,
                (((base[1] + radius * Math.sin(angle)) % SIZE) + SIZE) % SIZE,
            ];
            const [gx, gy] = at(p);
            let free = true;
            for (let y = gy - 2; y <= gy + 2 && free; y++) {
                for (let x = gx - 2; x <= gx + 2 && free; x++) {
                    const q = grid[(y + cells) % cells][(x + cells) % cells];
                    if (q && wrappedDistance(p, q) < MIN_DISTANCE) free = false;
                }
            }
            if (free) {
                points.push(p);
                active.push(p);
                grid[gy][gx] = p;
                placed = true;
            }
        }
        if (!placed) active.splice(index, 1);
    }
    return points;
}

/** The SVG of the tile. */
export function instrumentPattern(): string {
    const random = generator(SEED);
    const drawings = Object.entries(INSTRUMENT_ICONS)
        .filter(([kind]) => !SKIPPED.has(kind))
        .map(([, body]) => body);
    const groups: string[] = [];
    let previous: string | null = null;
    for (const [x, y] of poissonDisk(random)) {
        const scale = SCALE * (0.92 + random() * 0.16);
        const turn = Math.round(random() * 120 - 60);
        // The pattern is a mask: its alpha, slightly uneven from one icon to
        // the next, is all that shows. On the group, so the strokes of one
        // icon do not darken where they cross.
        const alpha = (0.8 + random() * 0.2).toFixed(2);
        const others = drawings.filter((d) => d !== previous);
        const body = others[Math.floor(random() * others.length)];
        previous = body;
        // An icon across an edge is drawn on the other side too.
        for (const dx of [-SIZE, 0, SIZE]) {
            for (const dy of [-SIZE, 0, SIZE]) {
                const cx = x + dx;
                const cy = y + dy;
                if (
                    cx < -REACH ||
                    cx > SIZE + REACH ||
                    cy < -REACH ||
                    cy > SIZE + REACH
                ) {
                    continue;
                }
                const left = (cx - 12 * scale).toFixed(1);
                const top = (cy - 12 * scale).toFixed(1);
                groups.push(
                    `<g transform="translate(${left} ${top}) scale(${scale.toFixed(2)}) rotate(${turn} 12 12)" opacity="${alpha}">${body}</g>`,
                );
            }
        }
    }
    return (
        `<svg xmlns="http://www.w3.org/2000/svg" width="${SIZE}" height="${SIZE}" viewBox="0 0 ${SIZE} ${SIZE}">` +
        '<title>Instruments of a brass band</title>' +
        '<g fill="none" stroke="#000" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
        groups.join('') +
        '</g></svg>\n'
    );
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
    const root = join(dirname(fileURLToPath(import.meta.url)), '..');
    const svg = instrumentPattern();
    writeFileSync(join(root, 'static/instrument-pattern.svg'), svg);
    console.log(`static/instrument-pattern.svg: ${svg.length} bytes`);
}
