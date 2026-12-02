# Phase 3: Bare-Metal CPU Computer Vision Pipeline (`pcworm`)

This module projects broadcast or fixed-camera football video onto normalized 2D `[0..100, 0..100]` FIFA pitch coordinates **without a GPU**, using:

1. **YOLOv8n / YOLO11n exported to OpenVINO FP16/INT8** (`640px` inference scale)
2. **ByteTrack** (`supervision.ByteTrack`) for lightweight motion-based multi-object tracking
3. **OpenCV Homography** (`cv2.findHomography` + `cv2.perspectiveTransform`)
4. **WERR Hybrid Keyframe Scheduler (`werr_hybrid_tracker.py`)**: runs full YOLO inference on base keyframes or whenever the $\mathbb{Z}/9\mathbb{Z}$ Modular Residue Chassis enters Bifurcation (`τ ≡ 6`) or Rupture (`τ ≡ 0`), and uses $O(1)$ kinematic interpolation during Laminar (`τ ≡ 3`) phases.

## Bare-Metal Setup on `pcworm`

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install ultralytics openvino supervision opencv-python-headless websockets

# Pin threads to physical cores (avoid hyperthreading contention)
export OMP_NUM_THREADS=4
export MKL_NUM_THREADS=4

# Dry-run scheduler benchmark
python3 cv_pipeline/werr_hybrid_tracker.py --dry-run
```
