"""Private CPU person layers for the video worker. All geometry is in pixels.

Images are OpenCV BGR. Returned color is unassociated, with a separate
float32 alpha channel, so the caller can apply occlusion by existing people.
"""
from functools import lru_cache
import hashlib
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

from portrait_assets import ASSETS


@lru_cache(maxsize=2)
def _session(folder, name):
    """Verify once per worker. Only the two packaged CPU graphs are used."""
    if name not in ('modnet.onnx', 'yoloface_8n.onnx'):
        raise ValueError('Unknown person model.')
    data = (Path(folder) / name).read_bytes()
    if name not in ASSETS or hashlib.sha256(data).hexdigest() != ASSETS[name][0]:
        raise ValueError('The person model failed verification. Please rerun setup.')
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    options.add_session_config_entry('session.intra_op.allow_spinning', '0')
    options.log_severity_level = 3
    return ort.InferenceSession(data, options, providers=['CPUExecutionProvider'])


def segment(img, model_dir):
    """MODNet uses normalized RGB, preserving the aspect at multiples of 32."""
    h, w = img.shape[:2]
    # Keep video work bounded. Avoid a large upscale on every small frame.
    scale = min(896 / max(h, w), 512 / min(h, w), max(1., 320 / min(h, w)))
    size = tuple(max(32, round(n * scale / 32) * 32) for n in (w, h))
    small = cv2.resize(img, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    if cv2.meanStdDev(small)[1].max() < 2:
        return np.zeros((h, w), np.float32)
    tensor = np.ascontiguousarray(small[:, :, ::-1].transpose(2, 0, 1)[None], dtype=np.float32)
    tensor *= 1 / 127.5
    tensor -= 1
    matte = _session(model_dir, 'modnet.onnx').run(None, {'input': tensor})[0][0, 0]
    if not np.isfinite(matte).all():
        raise ValueError('Could not isolate the subject in this frame.')
    # Discard faint background noise but keep hair and other partial coverage.
    return cv2.resize(np.clip((matte - .025) / .95, 0, 1), (w, h))


def faces(img, model_dir):
    """Largest face first, as clipped (left, top, width, height) rectangles."""
    h, w = img.shape[:2]
    scale = 640 / max(w, h)
    resized = cv2.resize(img, (max(1, round(w * scale)), max(1, round(h * scale))),
                         interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    canvas = np.zeros((1, 3, 640, 640), np.float32)
    canvas[0, :, :resized.shape[0], :resized.shape[1]] = resized.transpose(2, 0, 1) / 255.
    rows = _session(model_dir, 'yoloface_8n.onnx').run(None, {'input': canvas})[0][0].T
    good = rows[(rows[:, 4] > .52) & (rows[:, 2:4].min(axis=1) > 18)]
    if not len(good):
        return []
    boxes = good[:, :4].copy()
    boxes[:, :2] -= boxes[:, 2:] * .5
    found = []
    for i in cv2.dnn.NMSBoxes(boxes.tolist(), good[:, 4].tolist(), .52, .4):
        x, y, fw, fh = boxes[int(i)] / scale
        left, top = max(0, round(x)), max(0, round(y))
        right, bottom = min(w, round(x + fw)), min(h, round(y + fh))
        if min(right - left, bottom - top) >= 5:
            found.append((left, top, right - left, bottom - top))
    return sorted(found, key=lambda r: r[2] * r[3], reverse=True)


def _place(alpha, face, occupied, people, side):
    """Fit the subject near the original eye line, avoiding original faces.

    Score low-resolution masks to account for negative space around shoulders.
    A cropped torso must meet the bottom edge even for a close-up portrait.
    """
    h, w = occupied.shape
    rh, rw = alpha.shape
    x, y, bw, bh = cv2.boundingRect((alpha > .4).astype(np.uint8))
    if min(bw, bh) < 10 or np.mean(alpha > .5) < .01:
        raise ValueError('I could not separate the person from the photo. Try a clearer portrait.')
    fx, fy, fw, fh = face
    cx, eye = fx + .5 * fw, fy + .43 * fh
    cropped = y + bh >= .985 * rh
    target_y = .34 * h if cropped else .21 * h
    target_scale = .91 * h / bh
    if people:
        px, py, pw, ph = people[0]
        target_y = py + .43 * ph
        target_scale = np.sqrt((pw * ph) / (fw * fh))
    if cropped:
        target_scale = max(target_scale, (h - target_y) / max(1, rh - eye))
    target_scale = min(target_scale, .96 * h / max(1, fy + fh - y), .40 * w / fw)
    # Downsample once for all candidate placements.
    d = min(1., 144 / max(w, h))
    size = (max(1, round(w * d)), max(1, round(h * d)))
    space = 1 - cv2.resize(occupied, size, interpolation=cv2.INTER_AREA)
    for px, py, pw, ph in people:
        space[round(py*d):round((py+ph)*d), round(px*d):round((px+pw)*d)] = 0
    best = None
    for s in target_scale * np.array([1., .9, .8, .7, .6, .5, 1.1]):
        if s * fw < 10:
            continue
        ty = max(.025 * h - y*s, target_y - eye*s)
        if cropped:
            ty = max(ty, h - (y+bh)*s)
        else:
            ty = min(ty, .98*h - (y+bh)*s)
        if ty + fy*s < 0 or ty + (fy+fh)*s > h:
            continue
        # Match the shot even if it is tighter than the reference. Cropping
        # lower body at the frame edge is natural, clipping heads is not.
        first = max(0, round(-ty / s))
        last = min(rh, round((h - ty) / s))
        possible = max(1, alpha[first:last].sum() * (s*d)**2)
        for anchor in np.linspace(.075, .925, 23):
            if (side == 'left' and anchor >= .5) or (side == 'right' and anchor <= .5):
                continue
            tx = w * anchor - cx * s
            left, right = tx + fx*s, tx + (fx+fw)*s
            if left < .01*w or right > .99*w:
                continue
            rect = space[round((ty+fy*s)*d):round((ty+(fy+fh)*s)*d), round(left*d):round(right*d)]
            if not rect.size or rect.mean() < .90:
                continue
            matrix = np.float32([[s*d, 0, tx*d], [0, s*d, ty*d]])
            mask = cv2.warpAffine(alpha, matrix, size)
            coverage = np.sum(mask * space)
            fraction = coverage / max(1, mask.sum())
            if fraction < .38:
                continue
            visible = min(1., coverage / possible)
            # If a cut runs down a photo edge, keep it outside the output.
            seam = 0.
            for edge, pos in ((alpha[:, 0], tx), (alpha[:, -1], tx+rw*s)):
                if 1 < pos < w-1:
                    seam += float(edge.mean())
            penalty = (abs(s / target_scale - 1) + abs(ty + eye*s - target_y) / h +
                       .45 * abs(anchor - .5) + seam)
            score = 2 * rect.mean() + visible + .4 * fraction - penalty
            if best is None or score > best[0]:
                best = (score, float(s), float(tx), float(ty))
    if best is None:
        raise ValueError('There is too little space beside the original subject. Try a wider shot.')
    return best[1:]


def _layer(img, alpha, meta):
    """Apply one fixed source-to-scene transform to keep scale stable over time."""
    height, width = img.shape[:2]
    rw, rh = meta['sourceSize']
    s, tx, ty = meta['transform']
    matrix = np.float32([[s*rw/width, 0, tx], [0, s*rh/height, ty]])
    # Premultiply before interpolation, so old background pixels cannot bleed
    # across a transparent boundary when a person is resized or moved.
    rgba = np.empty((height, width, 4), np.float32)
    rgba[:, :, :3] = img * alpha[:, :, None]
    rgba[:, :, 3] = alpha
    placed = cv2.warpAffine(rgba, matrix, tuple(meta['frameSize']))
    mask = placed[:, :, 3].copy()
    colors = placed[:, :, :3] / np.maximum(mask[:, :, None], 1e-6)
    return np.clip(colors + .5, 0, 255).astype(np.uint8), mask


def _bounded(image):
    h, w = image.shape[:2]
    if max(h, w) <= 1536:
        return image
    scale = 1536 / max(h, w)
    return cv2.resize(image, (max(1, round(w*scale)), max(1, round(h*scale))), interpolation=cv2.INTER_AREA)


def make_layer(frame, reference, model_dir, side='auto'):
    """Initialize a layer for a single person. No identity data is stored."""
    if side not in ('left', 'right', 'auto'):
        raise ValueError('Select left, right or automatic placement.')
    reference = _bounded(reference)
    found = faces(reference, model_dir)
    if not found:
        raise ValueError('I could not locate a face in the new photo. Use a clearer portrait.')
    if len(found) > 1:
        raise ValueError('The new photo has several faces. Crop it to the person you want to add.')
    face = found[0]
    alpha = segment(reference, model_dir)
    fx, fy, fw, fh = face
    if alpha[fy:fy+fh, fx:fx+fw].mean() < .5:
        raise ValueError('I could not separate the person from the photo. Try a clearer portrait.')
    occupied = segment(frame, model_dir)
    placement = _place(alpha, face, occupied, faces(frame, model_dir), side)
    s, tx, ty = placement
    projected = (round(tx + fx*s), round(ty + fy*s), round(fw*s), round(fh*s))
    meta = dict(frameSize=frame.shape[1::-1], sourceSize=reference.shape[1::-1],
                side='left' if projected[0] + projected[2]*.5 < frame.shape[1]*.5 else 'right',
                face=projected, scale=s, transform=placement)
    color, mask = _layer(reference, alpha, meta)
    meta['box'] = cv2.boundingRect((mask > .4).astype(np.uint8))
    return color, mask, meta


def place_layer(reference, model_dir, metadata):
    """Reuse the initial crop and placement with a new frame of the added person."""
    reference = _bounded(reference)
    return _layer(reference, segment(reference, model_dir), metadata)
