"""Local inspection of a user-supplied image. Never capture the desktop."""
import base64
import io
META = dict(id="computer_vision",title="Проверка снимка",description="Размеры и контраст прикреплённого изображения, локально.",allowed_actions=["inspect_image"],dependencies=["pillow"])

def handle(action, payload):
    from PIL import Image, ImageStat
    raw = payload.get("image_b64","")
    if action!="inspect_image" or not raw or len(raw)>8_000_000:
        return dict(status="error",message="Передайте один снимок до 6 МБ.")
    with Image.open(io.BytesIO(base64.b64decode(raw,validate=True)), formats=["PNG","JPEG","WEBP"]) as img:
        if img.width*img.height>16_000_000:
            return dict(status="error",message="Снимок больше 16 Мп.")
        return dict(status="ok",width=img.width,height=img.height,contrast=round(ImageStat.Stat(img.convert("L")).stddev[0],1))
