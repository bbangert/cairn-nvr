"""Frigate's ImprovedMotionDetector (frigate/motion/improved_motion.py, dev @ 3ecd17e), copied from
work/regions/frigate_regions.py.

Defaults: threshold 30, contour_area 10, frame_height 100, improve_contrast on, frame_alpha 0.01, lightning_threshold
0.8. Input is the luma (Y) plane; `small_luma` takes it straight from a BGR or RGB frame by nearest-neighbour
downscaling first (the detector downsizes with INTER_NEAREST anyway, and Y is per pixel, so the result equals the
full-frame I420 Y plane downsized). On the board the decoder's Y plane could be used instead.
"""
import cv2
import numpy as np


def small_luma(frame, size, order="bgr"):
    """I420 (BT.601 limited-range) Y plane of `frame` at (h, w) = size, nearest-neighbour."""
    h, w = size
    small = cv2.resize(frame, (w, h), interpolation=cv2.INTER_NEAREST)
    if w % 2 or h % 2:  # I420 needs even sides
        small = cv2.copyMakeBorder(small, 0, h % 2, 0, w % 2, cv2.BORDER_REPLICATE)
    code = cv2.COLOR_BGR2YUV_I420 if order == "bgr" else cv2.COLOR_RGB2YUV_I420
    return cv2.cvtColor(small, code)[:h, :w]


class MotionDetector:
    """Returns motion boxes in full-frame pixels. `warm=True` seeds the background with the first frame and starts
    calibrated (a detector that has already been watching the scene); `warm=False` is a freshly started Frigate
    (zero background, calibrating until a frame shows < 5 % motion in <= 4 boxes). While `calibrating` is True the
    boxes are not used for regions."""

    def __init__(self, frame_shape, threshold=30, contour_area=10, frame_height=100, frame_alpha=0.01,
                 lightning_threshold=0.8, improve_contrast=True, warm=True):
        self.frame_shape = frame_shape
        self.resize_factor = frame_shape[0] / frame_height
        self.size = (frame_height, frame_height * frame_shape[1] // frame_shape[0])
        self.avg = np.zeros(self.size, np.float32)
        self.motion_frame_count = 0
        self.calibrating = True
        self.contrast = np.zeros((50, 2), np.uint8)
        self.contrast[:, 1:2] = 255
        self.ci = 0
        self.t, self.ca, self.alpha, self.lt, self.ic = threshold, contour_area, frame_alpha, lightning_threshold, improve_contrast
        self.warm = warm
        self.first = True
        k = np.exp(-0.5 * np.arange(-1, 2) ** 2)
        self.kernel = (k / k.sum()).astype(np.float32)

    def _prep(self, r):
        if self.ic:
            lo = np.percentile(r, 4).astype(np.uint8)
            hi = np.percentile(r, 96).astype(np.uint8)
            if lo < hi:
                self.contrast[self.ci] = [lo, hi]
                self.ci = (self.ci + 1) % len(self.contrast)
                amin, amax = np.mean(self.contrast, axis=0)
                r = np.clip(r, amin, amax)
                r = (((r - amin) / (amax - amin)) * 255).astype(np.uint8)
        # scipy gaussian_filter(sigma=1, radius=1) on uint8: a 3-tap kernel, rounded once here
        f = cv2.sepFilter2D(r.astype(np.float32), -1, self.kernel, self.kernel, borderType=cv2.BORDER_REFLECT)
        return np.clip(np.rint(f), 0, 255).astype(np.uint8)

    def detect_frame(self, frame, order="bgr"):
        return self.detect(small_luma(frame, self.size, order))

    def detect(self, luma_small):
        """luma_small: the Y plane already at self.size (h, w)."""
        r = self._prep(luma_small)
        if self.first and self.warm:
            self.avg = r.astype(np.float32)
            self.calibrating = False
        self.first = False
        delta = cv2.absdiff(r, cv2.convertScaleAbs(self.avg))
        th = cv2.threshold(delta, self.t, 255, cv2.THRESH_BINARY)[1]
        th = cv2.dilate(th, None, iterations=1)
        cnts = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        boxes, total = [], 0.0
        f = self.resize_factor
        for c in cnts:
            a = cv2.contourArea(c)
            total += a
            if a > self.ca:
                x, y, w, h = cv2.boundingRect(c)
                boxes.append((int(x * f), int(y * f), int((x + w) * f), int((y + h) * f)))
        pct = total / (self.size[0] * self.size[1])
        if pct < 0.05 and len(boxes) <= 4:
            self.calibrating = False
        if self.calibrating or pct > self.lt:
            self.calibrating = True
        if boxes:
            self.motion_frame_count += 1
            if self.motion_frame_count >= 10:
                cv2.accumulateWeighted(r, self.avg, 0.2 if self.calibrating else self.alpha)
        else:
            cv2.accumulateWeighted(r, self.avg, 0.2 if self.calibrating else self.alpha)
            self.motion_frame_count = 0
        return boxes
