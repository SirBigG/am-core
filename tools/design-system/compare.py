#!/usr/bin/env python3
"""Local visual regression comparison, no network or browser automation."""

import argparse

from PIL import Image, ImageChops

parser = argparse.ArgumentParser()
parser.add_argument("baseline")
parser.add_argument("current")
parser.add_argument("--threshold", type=float, default=0.005)
args = parser.parse_args()
if not 0 <= args.threshold <= 1:
    parser.error("threshold must be between 0 and 1")
a = Image.open(args.baseline).convert("RGB")
b = Image.open(args.current).convert("RGB")
if a.size != b.size:
    raise SystemExit(f"FAIL: dimensions differ: {a.size} != {b.size}")
diff = ImageChops.difference(a, b)
changed = sum(max(pixel) > 20 for pixel in diff.get_flattened_data())
ratio = changed / (a.width * a.height)
print(f"Changed pixels: {ratio:.3%}, allowed {args.threshold:.3%}")
if ratio > args.threshold:
    diff.save(args.current + ".diff.png")
    raise SystemExit("FAIL: visual difference exceeds threshold; inspect .diff.png")
print("PASS")
