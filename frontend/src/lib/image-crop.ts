// The geometry of cropping a picture to the round avatar or logo.
//
// The picture sits in a square stage, as svelte-easy-crop draws it: at zoom 1
// it fits the stage and is never enlarged, then the zoom scales it about its
// centre and the offset moves it. The crop is a square in the middle of the
// stage, smaller than it so the picture shows around the circle.

/** A width and a height. */
export interface Size {
    width: number;
    height: number;
}

/** An offset of the picture's centre from the stage's, in screen pixels. */
export interface Point {
    x: number;
    y: number;
}

/** A rectangle of the picture, in its own pixels. */
export interface Area {
    x: number;
    y: number;
    width: number;
    height: number;
}

/** What is cropped: an avatar fills the circle, a logo starts whole in it. */
export type CropKind = 'avatar' | 'logo';

/** Share of the stage's side the crop takes. */
export const CROP_SHARE = 0.85;

/** How far in a picture zooms, from the zoom where it fills the circle. */
export const MAX_ZOOM_IN = 5;

/** How small a logo may get: a third of the circle. */
export const MAX_LOGO_ZOOM_OUT = 3;

/** The scale at which the stage shows the picture at zoom 1: fitted, never
 *  enlarged. */
function fitScale(picture: Size, stage: number): number {
    return Math.min(1, stage / Math.max(picture.width, picture.height));
}

/** The side of the crop, in screen pixels. */
export function cropSide(stage: number): number {
    return stage * CROP_SHARE;
}

/** The zooms a picture starts at and may reach. An avatar starts filling
 *  the circle and cannot shrink below it; a logo starts whole inside it and
 *  may shrink to a third of it. */
export function zoomRange(
    kind: CropKind,
    picture: Size,
    stage: number,
): { min: number; start: number; max: number } {
    const shown = fitScale(picture, stage);
    const side = cropSide(stage);
    const cover = side / (Math.min(picture.width, picture.height) * shown);
    const contain = side / (Math.max(picture.width, picture.height) * shown);
    const max = cover * MAX_ZOOM_IN;
    if (kind === 'avatar') return { min: cover, start: cover, max };
    return { min: contain / MAX_LOGO_ZOOM_OUT, start: contain, max };
}

/** Keep the picture in place: larger than the crop, it covers it; smaller,
 *  it stays inside it. Each axis is held on its own. */
export function clampOffset(
    offset: Point,
    picture: Size,
    stage: number,
    zoom: number,
): Point {
    const scale = fitScale(picture, stage) * zoom;
    const side = cropSide(stage);
    /** One coordinate, held within the room its side of the picture
     *  leaves. */
    const hold = (value: number, length: number) => {
        const room = Math.abs(length * scale - side) / 2;
        return Math.min(room, Math.max(-room, value));
    };
    return {
        x: hold(offset.x, picture.width),
        y: hold(offset.y, picture.height),
    };
}

/** The square of the picture inside the crop, in the picture's pixels. It
 *  runs past the picture's edges when a logo is smaller than the circle. */
export function cropArea(
    picture: Size,
    stage: number,
    offset: Point,
    zoom: number,
): Area {
    const scale = fitScale(picture, stage) * zoom;
    const side = cropSide(stage) / scale;
    return {
        x: picture.width / 2 - offset.x / scale - side / 2,
        y: picture.height / 2 - offset.y / scale - side / 2,
        width: side,
        height: side,
    };
}

/** The side of the square kept: the crop's own size, at most `maxEdge`. */
export function outputSide(area: Area, maxEdge: number): number {
    return Math.max(1, Math.min(maxEdge, Math.round(area.width)));
}

/** Where to draw: the part of the picture inside the area (`s…`) and where
 *  it lands on the output square (`d…`). What lies past the picture's edges
 *  stays transparent. */
export function drawPlan(
    area: Area,
    picture: Size,
    side: number,
): {
    sx: number;
    sy: number;
    sw: number;
    sh: number;
    dx: number;
    dy: number;
    dw: number;
    dh: number;
} {
    const scale = side / area.width;
    const left = Math.max(0, area.x);
    const top = Math.max(0, area.y);
    const right = Math.min(picture.width, area.x + area.width);
    const bottom = Math.min(picture.height, area.y + area.height);
    return {
        sx: left,
        sy: top,
        sw: right - left,
        sh: bottom - top,
        dx: (left - area.x) * scale,
        dy: (top - area.y) * scale,
        dw: (right - left) * scale,
        dh: (bottom - top) * scale,
    };
}
