"""轻量面相图像预处理：正脸检测、保留额耳下巴的安全裁剪、面部比例测量与编码。"""

import base64
import math
import os
from pathlib import Path

MAX_SIDE = 1024
MIN_SIDE = 120
MIN_SHARPNESS = 10.0
JPEG_QUALITY = 90
MAX_RAW_BYTES = 10 * 1024 * 1024
DEFAULT_FACE_MODEL = Path(__file__).resolve().parent / "vendor/mediapipe/face_landmarker.task"


def _detect_mime(raw_bytes):
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "image/webp"
    if raw_bytes[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def _dist(a, b, w, h):
    return math.hypot((a.x - b.x) * w, (a.y - b.y) * h)


def _measure_face(landmarks, w, h):
    if len(landmarks) < 455:
        return ""
    forehead_top = landmarks[10]
    brow_center = landmarks[9]
    nose_tip = landmarks[1]
    nose_base = landmarks[2]
    chin = landmarks[152]
    left_cheek = landmarks[234]
    right_cheek = landmarks[454]
    left_jaw = landmarks[172]
    right_jaw = landmarks[397]

    # 简单正脸检测：鼻尖到左右颧骨的水平距离差过大说明严重侧脸
    dl = abs((nose_tip.x - left_cheek.x) * w)
    dr = abs((right_cheek.x - nose_tip.x) * w)
    if min(dl, dr) <= 1 or max(dl, dr) / min(dl, dr) > 2.6:
        raise ValueError("照片角度偏侧，看不全左右五官，请发一张自然光下的正面照。")

    face_h = _dist(forehead_top, chin, w, h)
    cheek_w = _dist(left_cheek, right_cheek, w, h)
    jaw_w = _dist(left_jaw, right_jaw, w, h)
    mid_stop = _dist(brow_center, nose_base, w, h)
    low_stop = _dist(nose_base, chin, w, h)
    if face_h <= 1 or cheek_w <= 1 or low_stop <= 1:
        return ""

    wh_ratio = cheek_w / face_h
    jaw_ratio = jaw_w / cheek_w
    mid_low = mid_stop / low_stop

    shape_desc = (
        "脸型偏圆宽" if wh_ratio >= 0.88
        else "脸型偏瘦长" if wh_ratio <= 0.74
        else "脸型长宽匀称"
    )
    jaw_desc = (
        "下颌偏方有力" if jaw_ratio >= 0.80
        else "下巴偏尖收窄" if jaw_ratio <= 0.68
        else "下颌线条柔和圆润"
    )
    stop_desc = (
        "中停相对偏长（鼻梁中段占比较高）" if mid_low >= 1.12
        else "下停相对饱满偏长（下巴与口周占比较高）" if mid_low <= 0.86
        else "中下停比例较均衡"
    )
    if wh_ratio >= 0.88 and jaw_ratio >= 0.78:
        pattern_hint = "轮廓偏向土形或金形方圆格局"
    elif wh_ratio >= 0.88:
        pattern_hint = "轮廓偏向水形圆润格局"
    elif wh_ratio <= 0.74 and jaw_ratio <= 0.70:
        pattern_hint = "轮廓偏向木形或火形清瘦格局"
    else:
        pattern_hint = "轮廓居中，请结合额头宽窄、眉眼骨相与神态气色在五行面相格局中具体判断"

    return f"{shape_desc}；{jaw_desc}；{stop_desc}；{pattern_hint}"


def _detect_face_mediapipe(rgb):
    try:
        import mediapipe as mp
    except ImportError:
        return None
    if not hasattr(mp, "tasks"):
        return None
    model_path = Path(os.getenv("FACE_LANDMARKER_MODEL") or DEFAULT_FACE_MODEL)
    if not model_path.is_file():
        return None

    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision

    options = mp_vision.FaceLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
        num_faces=1,
        min_face_detection_confidence=0.5,
    )
    try:
        with mp_vision.FaceLandmarker.create_from_options(options) as landmarker:
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            result = landmarker.detect(mp_image)
    except OSError:
        return None

    if not result.face_landmarks:
        raise ValueError("未检测到清晰的正脸，请在自然光下拍一张无遮挡的正面照片重新发送。")

    h, w = rgb.shape[:2]
    landmarks = result.face_landmarks[0]
    metrics = _measure_face(landmarks, w, h)
    xs = [lm.x * w for lm in landmarks]
    ys = [lm.y * h for lm in landmarks]
    x1, x2 = min(xs), max(xs)
    y1, y2 = min(ys), max(ys)
    fw, fh = x2 - x1, y2 - y1
    # 留足额头/发际线、双耳和下巴空间，方便看三停与耳相
    left = max(0, int(x1 - fw * 0.32))
    right = min(w, int(x2 + fw * 0.32))
    top = max(0, int(y1 - fh * 0.45))
    bottom = min(h, int(y2 + fh * 0.25))
    return (left, top, right, bottom), metrics


def _detect_face_haar(gray, cv2):
    cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    if not cascade_path.is_file():
        return None
    detector = cv2.CascadeClassifier(str(cascade_path))
    faces = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(80, 80))
    if len(faces) == 0:
        return None
    x, y, fw, fh = max(faces, key=lambda box: box[2] * box[3])
    h, w = gray.shape[:2]
    left = max(0, int(x - fw * 0.35))
    right = min(w, int(x + fw * 1.35))
    top = max(0, int(y - fh * 0.45))
    bottom = min(h, int(y + fh * 1.25))
    return (left, top, right, bottom), ""


def prepare_face_image(path):
    """读取并预处理面相图片，返回 (data_url, meta)。"""
    image_path = Path(path)
    if not image_path.is_file():
        raise ValueError("找不到图片文件，请检查路径后重试。")

    raw_bytes = image_path.read_bytes()
    if not raw_bytes:
        raise ValueError("图片文件为空，请重新发送清晰的正面照片。")

    try:
        import cv2
        import numpy as np
    except ImportError:
        mime = _detect_mime(raw_bytes)
        if not mime:
            raise ValueError("无法识别图片格式，请发送 JPEG、PNG 或 WebP 格式的正面照片。")
        if len(raw_bytes) > MAX_RAW_BYTES:
            raise ValueError("图片体积超过 10 MB，请压缩后重新发送。")
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        return f"data:{mime};base64,{b64}", {"已定位人脸": False, "几何测量": "", "预处理": "原图直传"}

    raw = np.frombuffer(raw_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("无法读取图片内容，请重新发送清晰的 JPEG/PNG 正面照片。")

    h, w = bgr.shape[:2]
    if min(h, w) < MIN_SIDE:
        raise ValueError("图片分辨率过低，请发送更清晰的正面照片。")

    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    detected = _detect_face_mediapipe(rgb)
    if detected is None:
        gray_full = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        detected = _detect_face_haar(gray_full, cv2)

    metrics = ""
    cropped = False
    if detected is not None:
        (left, top, right, bottom), metrics = detected
        if right - left >= MIN_SIDE and bottom - top >= MIN_SIDE:
            bgr = bgr[top:bottom, left:right]
            cropped = True

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if sharpness < MIN_SHARPNESS:
        raise ValueError("照片偏模糊，五官细节不易辨认，请在自然光下对焦清晰后重新拍摄。")

    # 面相保留真实肤色与气色，不做重度 CLAHE/锐化，仅控制分辨率
    fh, fw = bgr.shape[:2]
    longest = max(fh, fw)
    if longest > MAX_SIDE:
        scale = MAX_SIDE / longest
        bgr = cv2.resize(
            bgr,
            (max(1, int(fw * scale)), max(1, int(fh * scale))),
            interpolation=cv2.INTER_AREA,
        )
        fh, fw = bgr.shape[:2]

    ok, encoded = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY])
    if not ok:
        raise ValueError("图片编码失败，请重试。")

    b64 = base64.b64encode(encoded.tobytes()).decode("ascii")
    meta = {
        "宽": fw,
        "高": fh,
        "已定位人脸": cropped,
        "几何测量": metrics,
    }
    return f"data:image/jpeg;base64,{b64}", meta
