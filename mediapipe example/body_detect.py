"""使用 MediaPipe Tasks 偵測圖片中的人體骨架。"""

import os
import tempfile
import urllib.request
from pathlib import Path

import mediapipe as mp
import numpy as np
import streamlit as st
from mediapipe.tasks import python
from mediapipe.tasks.python import vision
from PIL import Image, ImageDraw, ImageOps


MODEL_PATH = Path(__file__).resolve().parent / "pose_landmarker_lite.task"
MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
)

# MediaPipe Pose Landmarker 的 33 個身體關鍵點連線（以 landmark 編號表示）。
POSE_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 7),
    (0, 4), (4, 5), (5, 6), (6, 8), (9, 10),
    (11, 12), (11, 13), (13, 15), (15, 17), (15, 19), (15, 21), (17, 19),
    (12, 14), (14, 16), (16, 18), (16, 20), (16, 22), (18, 20),
    (11, 23), (12, 24), (23, 24),
    (23, 25), (25, 27), (27, 29), (29, 31), (27, 31),
    (24, 26), (26, 28), (28, 30), (30, 32), (28, 32),
)


def ensure_model_file():
    """模型不存在時，從 MediaPipe 官方儲存空間下載。"""
    if MODEL_PATH.exists():
        return MODEL_PATH

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=MODEL_PATH.parent, suffix=".download", delete=False
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            with urllib.request.urlopen(MODEL_URL, timeout=60) as response:
                while chunk := response.read(1024 * 1024):
                    temporary_file.write(chunk)

        if temporary_path.stat().st_size < 1024:
            raise RuntimeError("下載的模型檔案不完整。")

        os.replace(temporary_path, MODEL_PATH)
        return MODEL_PATH
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


@st.cache_resource
def get_pose_landmarker(model_path):
    """建立並重複使用新版 MediaPipe Tasks Pose Landmarker。"""
    options = vision.PoseLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.IMAGE,
        num_poses=3,
        min_pose_detection_confidence=0.5,
        min_pose_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    return vision.PoseLandmarker.create_from_options(options)


def detect_and_draw_pose(image):
    """偵測人體並將骨架關鍵點與連線畫在圖片上。"""
    model_path = ensure_model_file()
    landmarker = get_pose_landmarker(str(model_path))

    image_array = np.array(image)
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=image_array)
    detection_result = landmarker.detect(mp_image)

    output_image = image.copy()
    draw = ImageDraw.Draw(output_image)
    width, height = output_image.size
    line_width = max(2, min(width, height) // 250)
    point_radius = max(3, line_width + 1)

    pose_count = len(detection_result.pose_landmarks)
    for pose_landmarks in detection_result.pose_landmarks:
        points = []
        for landmark in pose_landmarks:
            visibility = getattr(landmark, "visibility", None)
            if visibility is not None and visibility < 0.4:
                points.append(None)
                continue

            x = min(max(int(landmark.x * width), 0), width - 1)
            y = min(max(int(landmark.y * height), 0), height - 1)
            points.append((x, y))

        for start, end in POSE_CONNECTIONS:
            if points[start] is not None and points[end] is not None:
                draw.line(
                    (points[start], points[end]),
                    fill=(0, 255, 100),
                    width=line_width,
                )

        for point in points:
            if point is not None:
                x, y = point
                draw.ellipse(
                    (x - point_radius, y - point_radius,
                     x + point_radius, y + point_radius),
                    fill=(255, 70, 70),
                )

    return output_image, pose_count


st.set_page_config(page_title="人體骨架偵測", page_icon="🧍", layout="wide")
st.title("人體骨架偵測")
st.write("載入一張圖片，使用 MediaPipe Tasks 偵測人體並疊上骨架。")

uploaded_file = st.file_uploader(
    "載入圖片",
    type=["jpg", "jpeg", "png"],
    help="支援 JPG、JPEG 與 PNG 圖片。",
)

if uploaded_file is not None:
    try:
        with Image.open(uploaded_file) as opened_image:
            original_image = ImageOps.exif_transpose(opened_image).convert("RGB")
    except Exception as error:
        st.error(f"無法讀取這張圖片：{error}")
    else:
        left_column, right_column = st.columns(2)

        with left_column:
            st.subheader("載入的圖片")
            st.image(original_image, use_container_width=True)

        with right_column:
            st.subheader("人體骨架偵測結果")
            result_image = original_image
            pose_count = None
            try:
                with st.spinner("正在偵測人體骨架…（首次執行會下載模型）"):
                    result_image, pose_count = detect_and_draw_pose(original_image)
            except Exception as error:
                st.error(f"骨架偵測失敗：{error}")

            st.image(result_image, use_container_width=True)
            if pose_count == 0:
                st.info("沒有偵測到人體；右側顯示原始圖片。")
            elif pose_count is not None:
                st.success(f"偵測到 {pose_count} 個人體。")
else:
    st.info("請按上方「載入圖片」並選擇一張圖片。")
