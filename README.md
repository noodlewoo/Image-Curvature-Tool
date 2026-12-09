# Image-Curvature-Tool

Steps:
1. Open an image (jpg / png / webp / bmp / tif).
2. "Calibrate": click two points spanning a known length (default 1 in).
3. "3-point circle": click three points along the curve. The circle through
   them is drawn and its radius / curvature are reported in inches.

Points can be dragged to fine-tune. Mouse wheel zooms, right- or
middle-drag pans. "Record" saves the current result to a table that can be
exported to CSV (handy for a series of images like 0psi ... 50psi).
Calibration is kept when you open the next image (camera setups are usually
the same); re-calibrate whenever you like.

Requires: pip install pillow
