import io
import os
import sqlite3
from typing import Any, Dict

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "nexus_workspace.db")

META = {
    "id": "computer_vision",
    "title": "Машинное зрение (CV + Экран)",
    "description": "Алгоритм машинного зрения: захват экрана, предобработка контуров/краёв (OpenCV/Pillow) и анализ чертежей, ошибок и интерфейса через Vision-модель.",
    "category": "vision",
    "app_name": "Screen & CAD Vision",
    "console_type": "Pillow / OpenCV + Gemini Vision",
    "policy": "allow_only",
    "allowed_actions": ["analyze_screen", "detect_edges_and_analyze"],
    "blocked_actions": [],
    "supports_self_debug": False,
    "dependencies": ["pillow", "opencv-python"],
    "params_schema": {
        "question": "Что именно проверить на экране (например: найди ошибки на чертеже или в окне программы)"
    },
    "ui_controls": []
}


def _get_gemini_key() -> str:
    if os.path.exists(DB_PATH):
        try:
            conn = sqlite3.connect(DB_PATH)
            row = conn.execute("SELECT value FROM settings WHERE key = 'gemini_api_key'").fetchone()
            conn.close()
            if row and row[0]:
                return str(row[0]).strip()
        except Exception:
            pass
    return os.environ.get("GEMINI_API_KEY", "").strip()


def health_check() -> Dict[str, Any]:
    has_pil = False
    has_cv2 = False
    try:
        from PIL import ImageGrab  # noqa: F401
        has_pil = True
    except ImportError:
        pass
    try:
        import cv2  # noqa: F401
        has_cv2 = True
    except ImportError:
        pass
    return {
        "ok": has_pil,
        "detail": f"Pillow: {'OK' if has_pil else 'нет'} | OpenCV: {'OK' if has_cv2 else 'опционально'}"
    }


def handle(action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    try:
        from PIL import ImageGrab, ImageFilter
    except ImportError:
        return {"status": "error", "message": "Установите Pillow: pip install pillow"}

    question = str(payload.get("question") or "Опиши ключевые элементы, геометрию и возможные ошибки на экране.").strip()
    try:
        img = ImageGrab.grab()
        if img.width > 1600:
            ratio = 1600 / img.width
            img = img.resize((1600, int(img.height * ratio)))

        cv_stats: Dict[str, Any] = {"width": img.width, "height": img.height}

        # Алгоритмическая CV-предобработка (контуры/границы)
        if action == "detect_edges_and_analyze":
            try:
                import cv2
                import numpy as np
                arr = np.array(img.convert("RGB"))
                gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
                edges = cv2.Canny(gray, 80, 180)
                contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                cv_stats["contours_detected"] = len(contours)
                cv_stats["cv_engine"] = "OpenCV Canny"
            except ImportError:
                edges_img = img.convert("L").filter(ImageFilter.FIND_EDGES)
                cv_stats["cv_engine"] = "Pillow FIND_EDGES"
                cv_stats["edge_mean_luma"] = round(sum(edges_img.getdata()) / max(1, img.width * img.height), 2)

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        img_bytes = buf.getvalue()

        api_key = _get_gemini_key()
        if not api_key:
            return {"status": "error", "message": "API-ключ Gemini не задан в настройках.", "cv_stats": cv_stats}

        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
        vision_candidates = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash"]
        text = ""
        used_model = ""
        last_err = None
        for vm in vision_candidates:
            try:
                resp = client.models.generate_content(
                    model=vm,
                    contents=[
                        f"{question}\nТехнические CV-метрики кадра: {cv_stats}\n(Не переписывай пароли и токены, если они видны на экране).",
                        types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg")
                    ]
                )
                text = (resp.text or "").strip()
                if text:
                    used_model = vm
                    break
            except Exception as me:
                last_err = me
                err_s = str(me)
                if any(c in err_s for c in ("503", "429", "404", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "NOT_FOUND")):
                    continue
                raise me

        if not text:
            return {
                "status": "error",
                "message": f"Vision-модели временно перегружены или достигнут лимит (429/503). Повторите через 15 секунд."
            }
        return {
            "status": "ok",
            "model_used": used_model,
            "cv_stats": cv_stats,
            "analysis": text,
            "summary": text[:280] + ("..." if len(text) > 280 else "")
        }
    except Exception as e:
        return {"status": "error", "message": f"Ошибка модуля машинного зрения: {e}"}


_LAST_FRAME_VEC = None


def capture_screen_if_changed(threshold: float = 0.015, force: bool = False) -> Dict[str, Any]:
    """Локальная проверка изменения экрана (32x32 grayscale) до отправки на сервер."""
    global _LAST_FRAME_VEC
    try:
        from PIL import ImageGrab
    except ImportError:
        return {"changed": False, "skipped_llm": True, "error": "Pillow не установлен"}

    img = ImageGrab.grab()
    thumb = img.convert("L").resize((32, 32))
    vec = list(thumb.getdata())
    diff = 1.0
    if _LAST_FRAME_VEC is not None and len(_LAST_FRAME_VEC) == len(vec):
        diff = sum(abs(a - b) for a, b in zip(vec, _LAST_FRAME_VEC)) / (len(vec) * 255.0)

    if not force and _LAST_FRAME_VEC is not None and diff < float(threshold):
        return {"changed": False, "skipped_llm": True, "diff": round(diff, 5)}

    _LAST_FRAME_VEC = vec
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return {
        "changed": True,
        "skipped_llm": False,
        "diff": round(diff, 5),
        "png_bytes": buf.getvalue(),
        "size": img.size,
    }

_LAST_FRAME_THUMB = None


def compute_frame_delta(image_bytes: bytes, threshold: float = 0.015, force: bool = False) -> Dict[str, Any]:
    """Локальная проверка дельты переданного кадра (32x32 grayscale) до отправки в LLM."""
    global _LAST_FRAME_THUMB
    try:
        import io as _io
        import numpy as _np
        from PIL import Image as _Image

        im = _Image.open(_io.BytesIO(image_bytes)).convert("L").resize((32, 32))
        arr = _np.asarray(im, dtype=_np.float32) / 255.0
        if _LAST_FRAME_THUMB is None or force:
            _LAST_FRAME_THUMB = arr
            return {"changed": True, "diff": 1.0}
        diff = float(_np.mean(_np.abs(arr - _LAST_FRAME_THUMB)))
        changed = diff >= float(threshold)
        if changed:
            _LAST_FRAME_THUMB = arr
        return {"changed": changed, "diff": round(diff, 4)}
    except Exception as exc:
        return {"changed": True, "diff": 1.0, "warning": str(exc)}

