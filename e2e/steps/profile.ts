import type { Page } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { expect, test } from '../fixtures';
import { PNG } from '../helpers/files';
import { imageFacts, opaquePng } from '../helpers/images';

const { Given, When, Then } = createBdd(test);

When('I upload a test avatar', async ({ page }) => {
    // The dropzone's own field: the one that asks for the camera is apart.
    await page.locator('input[type="file"]:not([capture])').setInputFiles({
        name: 'test-avatar.png',
        mimeType: 'image/png',
        buffer: PNG,
    });
});

When(
    'I upload a test avatar of {int} by {int} pixels',
    async ({ page }, width: number, height: number) => {
        await page.locator('input[type="file"]:not([capture])').setInputFiles({
            name: 'test-avatar.png',
            mimeType: 'image/png',
            buffer: await opaquePng(page, width, height),
        });
    },
);

When('I zoom the picture to {float}', async ({ page }, zoom: number) => {
    // The slider reads the zoom in powers of two from the start, where the
    // picture fills the circle, and moves by hundredths.
    const slider = page.getByRole('slider', { name: 'Zoom' });
    const target = Math.log2(zoom);
    await slider.focus();
    await page.keyboard.press('Home');
    for (let step = 0; step < Math.round(target * 100); step++) {
        await page.keyboard.press('ArrowRight');
    }
    await expect(slider).toHaveAttribute('aria-valuenow', String(target));
});

Then(
    'my avatar is {int} by {int} pixels',
    async ({ page }, width: number, height: number) => {
        const avatar = page.getByAltText('Your avatar');
        await expect(avatar).toBeVisible();
        await expect
            .poll(async () => {
                const facts = await imageFacts(avatar);
                return [facts.width, facts.height];
            })
            .toEqual([width, height]);
    },
);

Then('I see the user avatar', async ({ page }) => {
    await expect(page.getByAltText('Your avatar')).toBeVisible();
});

Then('I do not see the user avatar', async ({ page }) => {
    await expect(page.getByAltText('Your avatar')).toHaveCount(0);
});

/** The avatar's dropzone, the circle that holds the picture. */
function avatarZone(page: Page) {
    return page
        .locator('[data-scope="file-upload"][data-part="dropzone"]')
        .first();
}

When('I tap my avatar', async ({ page }) => {
    await avatarZone(page).tap();
});

When('I take a photo for my avatar', async ({ page }) => {
    const chooser = page.waitForEvent('filechooser');
    await page.getByRole('button', { name: 'Take a photo' }).click();
    await (await chooser).setFiles({
        name: 'photo.png',
        mimeType: 'image/png',
        buffer: PNG,
    });
});

/** Whether the file picker opened since the last click that may open it. */
let pickerOpened: Promise<boolean> | null = null;

/** Watch for the file picker, which may not open. */
function watchPicker(page: Page): Promise<boolean> {
    return page.waitForEvent('filechooser', { timeout: 5000 }).then(
        () => true,
        () => false,
    );
}

When('I click my avatar', async ({ page }) => {
    pickerOpened = watchPicker(page);
    await avatarZone(page).click();
});

Then('the file picker opens', async ({ page }) => {
    expect(await pickerOpened, 'the file picker opened').toBe(true);
    await expect(
        page.getByRole('button', { name: 'Take a photo' }),
    ).toHaveCount(0);
});

/** Set the page's cameras before it loads. A blocked camera is listed but
 *  refuses to start. A canvas that changes colour stands for a working one.
 *  Headless Chromium lists a camera of its own, so "no camera" lists none. */
function fakeCamera(
    page: Page,
    cameras: { id: string; label: string }[],
    blocked = false,
) {
    return page.addInitScript(
        ({ list, refuse }) => {
            const devices = navigator.mediaDevices;
            devices.enumerateDevices = async () =>
                list.map(
                    (camera) =>
                        ({
                            kind: 'videoinput',
                            deviceId: camera.id,
                            groupId: '',
                            label: camera.label,
                            toJSON: () => ({}),
                        }) as MediaDeviceInfo,
                );
            devices.getUserMedia = async (constraints) => {
                if (refuse) {
                    throw new DOMException('Blocked', 'NotAllowedError');
                }
                const video = constraints?.video;
                const exact =
                    typeof video === 'object' &&
                    typeof video.deviceId === 'object' &&
                    !Array.isArray(video.deviceId)
                        ? video.deviceId.exact
                        : undefined;
                const id = typeof exact === 'string' ? exact : list[0].id;
                const canvas = document.createElement('canvas');
                canvas.width = 320;
                canvas.height = 240;
                const context = canvas.getContext('2d');
                let hue = 0;
                setInterval(() => {
                    hue = (hue + 10) % 360;
                    if (!context) return;
                    context.fillStyle = `hsl(${hue} 80% 50%)`;
                    context.fillRect(0, 0, canvas.width, canvas.height);
                }, 50);
                const media = canvas.captureStream(20);
                for (const track of media.getVideoTracks()) {
                    const settings = track.getSettings();
                    track.getSettings = () => ({ ...settings, deviceId: id });
                }
                return media;
            };
        },
        { list: cameras, refuse: blocked },
    );
}

/** One camera, without a name, as a browser lists it before it is allowed. */
const ONE_CAMERA = [{ id: 'camera', label: '' }];

Given('my computer has no camera', async ({ page }) => {
    await fakeCamera(page, []);
});

Given('my computer has a camera', async ({ page }) => {
    await fakeCamera(page, ONE_CAMERA);
});

Given('my computer has a camera that the browser blocks', async ({ page }) => {
    await fakeCamera(page, ONE_CAMERA, true);
});

Given(
    'my computer has two cameras, {string} and {string}',
    async ({ page }, first: string, second: string) => {
        await fakeCamera(page, [
            { id: 'first', label: first },
            { id: 'second', label: second },
        ]);
    },
);

When('I pick the camera {string}', async ({ page }, label: string) => {
    await page.getByRole('radio', { name: label, exact: true }).check();
});

Then('the camera {string} is chosen', async ({ page }, label: string) => {
    await expect(
        page.getByRole('radio', { name: label, exact: true }),
    ).toBeChecked();
});

When('I close the photo dialog', async ({ page }) => {
    await page.keyboard.press('Escape');
    await expect(
        page.getByRole('button', { name: 'Take the photo' }),
    ).toHaveCount(0);
});

When('I choose a picture instead of the photo', async ({ page }) => {
    pickerOpened = watchPicker(page);
    await page.getByRole('button', { name: 'Choose a picture' }).click();
});
