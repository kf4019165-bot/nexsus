"""
Интеграция Blender через MCP:
- автопроверка готовности (`needs_deps` / `degraded`, если Blender CLI или MCP-мост не запущены)
- безопасное выполнение параметрических скриптов / инспекция сцены
- авторазбор и попытка исправления ошибок вызовов
"""

import os
import shutil
import subprocess
from typing import Any, Dict


def check_blender_mcp_ready() -> Dict[str, Any]:
    blender_bin = shutil.which("blender") or ""
    if not blender_bin:
        for cand in (
            r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender 4.1\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender 4.0\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender 3.6\blender.exe",
        ):
            if os.path.exists(cand):
                blender_bin = cand
                break
    mcp_endpoint = (os.environ.get("BLENDER_MCP_URL") or "").strip()
    if not blender_bin and not mcp_endpoint:
        return {
            "ready": False,
            "status": "needs_deps",
            "blender_bin": "",
            "mcp_endpoint": "",
            "message": "Blender CLI не найден и BLENDER_MCP_URL не задан. Установите Blender или запустите Blender MCP-сервер.",
        }
    if blender_bin and not mcp_endpoint:
        return {
            "ready": True,
            "status": "degraded",
            "blender_bin": blender_bin,
            "mcp_endpoint": "",
            "message": "Найден Blender CLI (фоновый режим --background), но живой MCP-мост (BLENDER_MCP_URL) не подключён.",
        }
    return {
        "ready": True,
        "status": "ok",
        "blender_bin": blender_bin,
        "mcp_endpoint": mcp_endpoint,
        "message": "Blender MCP готов к работе.",
    }


def diagnose_and_repair_blender_call(error_msg: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """Авторазбор типичных ошибок Blender/MCP и генерация исправленных параметров."""
    low = (error_msg or "").lower()
    repaired_args = dict(args or {})
    advice = "Проверьте синтаксис bpy-скрипта и наличие объекта в сцене."
    auto_fixed = False

    if "bpy" in low and "not defined" in low:
        code = str(repaired_args.get("script") or "")
        if code and "import bpy" not in code:
            repaired_args["script"] = "import bpy\n" + code
            advice = "Добавлен недостающий `import bpy` в начало скрипта."
            auto_fixed = True
    elif "context" in low and ("poll" in low or "incorrect" in low):
        advice = "Оператор bpy.ops вызван без активного контекста. Используйте прямой доступ к `bpy.data` вместо `bpy.ops`."
    elif "no such file" in low or "not found" in low:
        advice = "Указанный .blend файл не найден. Проверьте путь и права доступа."

    return {
        "auto_fixed": auto_fixed,
        "advice": advice,
        "repaired_args": repaired_args,
    }



META = dict(id="blender_check",title="Проверка 3D-редактора",description="Проверяет доступность установленного редактора.",allowed_actions=["check_ready"])

def handle(action,payload):
    if action!="check_ready":
        return {"status":"blocked"}
    return check_blender_mcp_ready()
