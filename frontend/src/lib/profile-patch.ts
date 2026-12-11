import { apiFetch } from '#lib/api.ts';

/** Save some fields of the account. False when the server did not take them,
 *  or could not be reached. */
export async function patchProfile(
    fields: Record<string, unknown>,
): Promise<boolean> {
    try {
        const response = await apiFetch('/api/auth/profile', {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(fields),
        });
        return response.ok;
    } catch {
        return false;
    }
}
