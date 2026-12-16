import { describe, expect, it } from 'vitest';
import { DOWNLOAD_SHARE, downloadedShare, pdfProgress } from './pdf-progress';

describe('downloadedShare', () => {
    it('gives the share of the file received', () => {
        expect(downloadedShare(250, 1000)).toBe(0.25);
    });

    it('is unknown without a size', () => {
        expect(downloadedShare(250, 0)).toBeUndefined();
        expect(downloadedShare(250, Number.NaN)).toBeUndefined();
    });

    it('never goes past the whole file', () => {
        expect(downloadedShare(1200, 1000)).toBe(1);
    });
});

describe('pdfProgress', () => {
    it('is unknown while the download size is unknown', () => {
        expect(pdfProgress(undefined, 0, 0)).toBeUndefined();
    });

    it('fills the download share while the file arrives', () => {
        expect(pdfProgress(0.5, 0, 0)).toBeCloseTo(DOWNLOAD_SHARE / 2);
    });

    it('fills the rest page by page', () => {
        expect(pdfProgress(1, 0, 2)).toBeCloseTo(DOWNLOAD_SHARE);
        expect(pdfProgress(1, 1, 2)).toBeCloseTo((1 + DOWNLOAD_SHARE) / 2);
        expect(pdfProgress(1, 2, 2)).toBeCloseTo(1);
    });
});
