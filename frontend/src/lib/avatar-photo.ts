import { Capacitor } from '@capacitor/core';
import * as m from '#lib/paraglide/messages.js';

/** Where an avatar comes from, as picked in the app's native sheet. */
type Source = 'camera' | 'gallery';

/** Whether the app runs natively, where the camera plugin answers. */
export function isNativeApp(): boolean {
    return Capacitor.isNativePlatform();
}

/** Ask, in the system's own sheet, where the photo comes from. Null when the
 *  musician cancels. */
async function askSource(): Promise<Source | null> {
    const { ActionSheet, ActionSheetButtonStyle } = await import(
        '@capacitor/action-sheet'
    );
    const { index, canceled } = await ActionSheet.showActions({
        title: m.profile_avatar(),
        options: [
            { title: m.avatar_takePhoto() },
            { title: m.avatar_choosePicture() },
            { title: m.common_cancel(), style: ActionSheetButtonStyle.Cancel },
        ],
        cancelable: true,
    });
    if (canceled) return null;
    if (index === 0) return 'camera';
    if (index === 1) return 'gallery';
    return null;
}

/** A file from the web path the camera plugin hands back. */
async function fileFrom(webPath: string): Promise<File> {
    const blob = await (await fetch(webPath)).blob();
    return new File([blob], 'avatar.jpg', { type: blob.type || 'image/jpeg' });
}

/**
 * Let the musician take a photo or pick one from the gallery, in the native
 * app. Null when they cancel, at any step. If Android stops the app while its
 * camera is open, the photo is lost: the plugin's current API does not bring
 * it back after the restart.
 */
export async function pickNativePhoto(): Promise<File | null> {
    const source = await askSource();
    if (!source) return null;
    const { Camera, CameraDirection } = await import('@capacitor/camera');
    try {
        if (source === 'camera') {
            // The front camera, for a selfie. Android's camera app opens on
            // the camera it last used: the plugin honours this on iOS only.
            const photo = await Camera.takePhoto({
                quality: 90,
                cameraDirection: CameraDirection.Front,
                correctOrientation: true,
            });
            return photo.webPath ? await fileFrom(photo.webPath) : null;
        }
        const { results } = await Camera.chooseFromGallery({
            quality: 90,
            correctOrientation: true,
        });
        const path = results[0]?.webPath;
        return path ? await fileFrom(path) : null;
    } catch (error) {
        // Closing the camera or the gallery rejects too: that one leaves the
        // avatar as it was, without a word.
        if (/cancel/i.test(String((error as Error)?.message ?? error))) {
            return null;
        }
        throw error;
    }
}
