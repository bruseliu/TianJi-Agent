"""轻量手掌图像预处理：手掌检测、掌心裁剪、CLAHE 掌纹增强与压缩编码。"""

import base64
import math
import os
from pathlib import Path

MAX_SIDE = 1024
MIN_SIDE = 120
MIN_SHARPNESS = 12.0
JPEG_QUALITY = 88
MAX_RAW_BYTES = 10 * 1024 * 1024
DEFAULT_TASK_MODEL = Path(__file__).resolve().parent / "vendor/mediapipe/hand_landmarker.task"


def _dist(a, b, w, h):
    return math.hypot((a.x - b.x) * w, (a.y - b.y) * h)


def _measure_hand(landmarks, w, h):
    palm_len = _dist(landmarks[0], landmarks[9], w, h)
    palm_width = _dist(landmarks[5], landmarks[17], w, h)
    index_len = _dist(landmarks[5], landmarks[8], w, h)
    middle_len = _dist(landmarks[9], landmarks[12], w, h)
    ring_len = _dist(landmarks[13], landmarks[16], w, h)
    pinky_len = _dist(landmarks[17], landmarks[20], w, h)
    thumb_len = _dist(landmarks[2], landmarks[4], w, h)
    if palm_len <= 1 or ring_len <= 1:
        return ""

    palm_ratio = palm_width / palm_len
    finger_ratio = middle_len / palm_len
    index_ring = index_len / ring_len
    pinky_ring = pinky_len / ring_len
    thumb_palm = thumb_len / palm_len

    # dist(5, 17) 为食指根到小指根骨点间距（不含外侧掌肉），正常人手比值通常在 0.52~0.62
    palm_desc = (
        "手掌偏窄长" if palm_ratio < 0.52
        else "手掌偏宽方" if palm_ratio >= 0.62
        else "手掌宽长较匀称"
    )
    finger_desc = (
        "手指偏修长" if finger_ratio >= 0.87
        else "手指偏短实（掌长明显大于指长）" if finger_ratio <= 0.77
        else "指掌长度比例适中"
    )
    ir_desc = (
        "食指长于无名指" if index_ring >= 1.03
        else "无名指长于食指" if index_ring <= 0.97
        else "食指与无名指接近等长"
    )
    pinky_desc = (
        "小指偏长" if pinky_ring >= 0.82
        else "小指偏短" if pinky_ring <= 0.72
        else "小指长度适中"
    )
    thumb_desc = (
        "拇指偏长" if thumb_palm >= 0.62
        else "拇指偏短巧" if thumb_palm <= 0.50
        else "拇指比例适中"
    )
    if palm_ratio < 0.52 and finger_ratio >= 0.86:
        archetype_hint = "几何上偏向锥形手或精神手（窄掌修长指）"
    elif palm_ratio < 0.52:
        archetype_hint = "几何上偏向锥形手或细长圆形手"
    elif palm_ratio >= 0.62 and finger_ratio <= 0.78:
        archetype_hint = "几何上偏向原始手或方形手（宽掌短指型）"
    elif palm_ratio >= 0.62:
        archetype_hint = "几何上偏向宽方形手或厚实圆形手"
    else:
        archetype_hint = "几何比例匀称，请结合指尖方圆、骨节明显度与掌肉厚薄在方形手/圆形手/锥形手中具体区分"

    return (
        f"掌宽/掌长={palm_ratio:.2f}（{palm_desc}）；"
        f"中指/掌长={finger_ratio:.2f}（{finger_desc}）；"
        f"食指/无名指={index_ring:.2f}（{ir_desc}）；"
        f"{pinky_desc}；{thumb_desc}；{archetype_hint}"
    )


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


def _detect_hand(rgb):
    """返回 (bbox, handedness) 或 None（未启用检测器）。检测器启用但未检出手掌时抛出 ValueError。"""
    try:
        import mediapipe as mp
    except ImportError:
        return None

    h, w = rgb.shape[:2]
    landmarks = None
    handedness = ""

    if hasattr(mp, "solutions") and hasattr(mp.solutions, "hands"):
        with mp.solutions.hands.Hands(
            static_image_mode=True,
            max_num_hands=1,
            min_detection_confidence=0.5,
        ) as hands:
            result = hands.process(rgb)
        if not result.multi_hand_landmarks:
            raise ValueError("未检测到清晰的手掌，请在自然光下摊平手掌、正对掌心重新拍摄后发送。")
        landmarks = result.multi_hand_landmarks[0].landmark
        if result.multi_handedness:
            label = result.multi_handedness[0].classification[0].label
            handedness = "左手" if label == "Left" else "右手" if label == "Right" else ""
    elif hasattr(mp, "tasks"):
        model_path = Path(os.getenv("PALM_LANDMARKER_MODEL") or DEFAULT_TASK_MODEL)
        if not model_path.is_file():
            return None
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision as mp_vision

        options = mp_vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
            num_hands=1,
            min_hand_detection_confidence=0.5,
        )
        try:
            with mp_vision.HandLandmarker.create_from_options(options) as landmarker:
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                result = landmarker.detect(mp_image)
        except OSError:
            return None
        if not result.hand_landmarks:
            raise ValueError("未检测到清晰的手掌，请在自然光下摊平手掌、正对掌心重新拍摄后发送。")
        landmarks = result.hand_landmarks[0]
        if result.handedness and result.handedness[0]:
            label = result.handedness[0][0].category_name
            handedness = "左手" if label == "Left" else "右手" if label == "Right" else ""
    else:
        return None

    xs = [lm.x * w for lm in landmarks]
    ys = [lm.y * h for lm in landmarks]
    x1, x2 = min(xs), max(xs)
    y1, y2 = min(ys), max(ys)
    pad_x = max(20.0, (x2 - x1) * 0.18)
    pad_y = max(20.0, (y2 - y1) * 0.18)
    left = max(0, int(x1 - pad_x))
    top = max(0, int(y1 - pad_y))
    right = min(w, int(x2 + pad_x))
    bottom = min(h, int(y2 + pad_y))
    metrics = _measure_hand(landmarks, w, h)
    return (left, top, right, bottom), handedness, metrics


def _enhance_palm(bgr, cv2):
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    l_channel, a_channel, b_channel = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    l_enhanced = clahe.apply(l_channel)
    enhanced = cv2.cvtColor(cv2.merge((l_enhanced, a_channel, b_channel)), cv2.COLOR_LAB2BGR)
    blurred = cv2.GaussianBlur(enhanced, (0, 0), sigmaX=1.2)
    return cv2.addWeighted(enhanced, 1.15, blurred, -0.15, 0)


def prepare_palm_image(path):
    """读取并预处理手掌图片，返回 (data_url, meta)。"""
    image_path = Path(path)
    if not image_path.is_file():
        raise ValueError("找不到图片文件，请检查路径后重试。")

    raw_bytes = image_path.read_bytes()
    if not raw_bytes:
        raise ValueError("图片文件为空，请重新发送清晰的手掌照片。")

    try:
        import cv2
        import numpy as np
    except ImportError:
        mime = _detect_mime(raw_bytes)
        if not mime:
            raise ValueError("无法识别图片格式，请发送 JPEG、PNG 或 WebP 格式的手掌照片。")
        if len(raw_bytes) > MAX_RAW_BYTES:
            raise ValueError("图片体积超过 10 MB，请压缩后重新发送。")
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        return f"data:{mime};base64,{b64}", {"手别": "", "已定位手掌": False, "预处理": "原图直传"}

    raw = np.frombuffer(raw_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("无法读取图片内容，请重新发送清晰的 JPEG/PNG 手掌照片。")

    h, w = bgr.shape[:2]
    if min(h, w) < MIN_SIDE:
        raise ValueError("图片分辨率过低，请发送更清晰的手掌照片。")

    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    detected = _detect_hand(rgb)
    handedness = ""
    metrics = ""
    cropped = False
    if detected is not None:
        (left, top, right, bottom), handedness, metrics = detected
        if right - left >= MIN_SIDE and bottom - top >= MIN_SIDE:
            bgr = bgr[top:bottom, left:right]
            cropped = True

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if sharpness < MIN_SHARPNESS:
        raise ValueError("照片偏模糊，掌纹不易辨认，请在自然光下对焦清晰后重新拍摄。")

    enhanced = _enhance_palm(bgr, cv2)
    eh, ew = enhanced.shape[:2]
    longest = max(eh, ew)
    if longest > MAX_SIDE:
        scale = MAX_SIDE / longest
        enhanced = cv2.resize(
            enhanced,
            (max(1, int(ew * scale)), max(1, int(eh * scale))),
            interpolation=cv2.INTER_AREA,
        )
        eh, ew = enhanced.shape[:2]

    ok, encoded = cv2.imencode(".jpg", enhanced, [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY])
    if not ok:
        raise ValueError("图片编码失败，请重试。")

    b64 = base64.b64encode(encoded.tobytes()).decode("ascii")
    meta = {
        "手别": handedness,
        "宽": ew,
        "高": eh,
        "已定位手掌": cropped,
        "几何测量": metrics,
    }
    return f"data:image/jpeg;base64,{b64}", meta
