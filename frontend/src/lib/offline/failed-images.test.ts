import { expect, it } from 'vitest';
import { FailedImages } from './failed-images';

/** An `error` event from an <img> whose src attribute is `src`. */
function errorFrom(src: string | null): Event {
    return { currentTarget: { getAttribute: () => src } } as unknown as Event;
}

it('marks an image as failed when it fails with a source', () => {
    const failed = new FailedImages();
    failed.onerror('a.jpg')(errorFrom('blob:a'));
    expect(failed.has('a.jpg')).toBe(true);
    expect(failed.has('b.jpg')).toBe(false);
});

it('ignores the error of an <img> whose source was cleared', () => {
    const failed = new FailedImages();
    failed.onerror('a.jpg')(errorFrom(null));
    expect(failed.has('a.jpg')).toBe(false);
});
