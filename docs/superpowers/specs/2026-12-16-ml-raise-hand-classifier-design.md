# Option 3 Design: Two-Stage ML Raised-Hand Classifier (Pose Keypoints + Custom MLP)

**Date:** 2026-12-16
**Runtime:** PC Backend (`Python 3.15`, `opencv-python-headless` `cv2.dnn`, `numpy` — zero unsupported `onnxruntime`/`tensorflow` dependencies).

## Goal
Replace heuristic skin/motion detection inside each Dynamic-LiDAR camera strip with a two-stage machine learning pipeline that accurately distinguishes **raised-hand summoning** from **people walking past**, up to 8–10 m away, and lets the user retrain the classifier on their own lab samples in seconds.

## Approaches Considered
1. **Pretrained Pose Model + Geometry Rules** — Fast, no training, but rule-based rather than a trained ML classifier.
2. **Custom Image Detector (`YOLOv8` on `"raise_hand"`)** — Requires labeling hundreds of images and heavy retraining.
3. **Two-Stage Hybrid: `cv2.dnn` Pose Keypoints + Custom `numpy` Keypoint MLP (Chosen)** — Stage 1 extracts upper-body keypoints via `cv2.dnn` (`models/yolov8n-pose.onnx` or `movenet`), and Stage 2 normalizes those keypoints (Kazuhito00-style relative to mid-shoulder & shoulder span) and classifies them with a lightweight 2-layer MLP (`models/raise_hand_mlp.npz`).

## Architecture & Components

1. **Keypoint Normalizer & Custom MLP (`backend/services/raise_hand_ml.py`)**
   - Extracts 7 upper-body keypoints (`nose`, `left_shoulder`, `right_shoulder`, `left_elbow`, `right_elbow`, `left_wrist`, `right_wrist`).
   - Normalizes `(x, y)` relative to `mid_shoulder` and divides by `shoulder_span` → 14-D translation- and scale-invariant feature vector.
   - Runs a 2-layer `numpy` MLP (`14 → 24 (ReLU) → 1 (Sigmoid)`) loaded from `models/raise_hand_mlp.npz`, returning `raise_hand_probability` (`0.0..1.0`).
   - Ships with a pure-`numpy` training script (`scripts/train_raise_hand_ml.py`) that trains on synthetic + user-recorded CSV samples (`data/raise_hand_samples.csv`) and saves `models/raise_hand_mlp.npz`.

2. **Pose Keypoint Extractor (`cv2.dnn` ONNX)**
   - Loads `models/yolov8n-pose.onnx` via `cv2.dnn.readNetFromONNX` when present on disk (with graceful fallback to existing strip motion/skin check if the `.onnx` file is absent).
   - Runs inside each Dynamic-LiDAR candidate strip from `LidarDynamicClusterer` so only real people are evaluated.

3. **Decision & Summon Trigger (`camera_gesture_service.py`)**
   - Triggers summon when `raise_hand_probability >= 0.80` for `2` consecutive frames, then pauses `reeman_loop_service` and navigates `0.65 m` in front of that person's LiDAR `(x, y)`.
