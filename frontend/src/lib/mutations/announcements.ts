import { mutationOptions, type QueryKey } from '@tanstack/svelte-query';
import {
    type Then,
    thenNext,
    uploadForm,
    writeDelete,
} from '#lib/mutations/write.ts';
import { family } from '#lib/query.ts';
import type { UploadTracker } from '#lib/upload-progress.svelte.ts';

const ANNOUNCEMENTS: readonly QueryKey[] = [
    family('announcements'),
    family('announcement'),
];

/** An announcement as its creation answers it. */
export interface CreatedAnnouncement {
    id: string;
}

/** The path of the band's announcements. */
function announcementsPath(slug: string): string {
    return `/api/fanfare/${slug}/announcements`;
}

/** The board posts an announcement, with its attachments. */
export function createAnnouncementOptions(
    slug: string,
    upload: UploadTracker,
    then: Then<CreatedAnnouncement>,
) {
    return mutationOptions({
        ...thenNext(ANNOUNCEMENTS, then),
        mutationFn: (form: FormData) =>
            uploadForm<CreatedAnnouncement>(
                announcementsPath(slug),
                form,
                upload,
            ),
    });
}

/** The board changes an announcement and its attachments. */
export function updateAnnouncementOptions(
    slug: string,
    announcementId: string,
    upload: UploadTracker,
    then: Then<undefined>,
) {
    return mutationOptions({
        ...thenNext(ANNOUNCEMENTS, then),
        mutationFn: (form: FormData) =>
            uploadForm(
                `${announcementsPath(slug)}/${announcementId}`,
                form,
                upload,
                'PATCH',
            ),
    });
}

/** The board deletes an announcement. */
export function deleteAnnouncementOptions(
    slug: string,
    announcementId: string,
    then: Then<undefined>,
) {
    return mutationOptions({
        ...thenNext(ANNOUNCEMENTS, then),
        mutationFn: () =>
            writeDelete(`${announcementsPath(slug)}/${announcementId}`),
    });
}
