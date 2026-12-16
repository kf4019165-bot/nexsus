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


def handle(action: str = "check_ready", args: Dict[str, Any] = None) -> Dict[str, Any]:
    args = args or {}
    st = check_blender_mcp_ready()
    if action == "check_ready":
        return st
    if not st["ready"]:
        return {
            "ok": False,
            "status": st["status"],
            "error": st["message"],
        }
    if action == "scene_info":
        blend_file = str(args.get("blend_file") or "").strip()
        if blend_file and not os.path.exists(blend_file):
            diag = diagnose_and_repair_blender_call("No such file", args)
            return {"ok": False, "status": "error", "error": "Файл .blend не найден", "diagnosis": diag}
        return {
            "ok": True,
            "status": st["status"],
            "blender_bin": st["blender_bin"],
            "blend_file": blend_file or "(пустая сцена)",
            "note": "Готово к запуску в --background --python-expr" if st["blender_bin"] else "Через MCP-мост",
        }
    if action == "run_python":
        script = str(args.get("script") or "").strip()
        if not script:
            return {"ok": False, "status": "error", "error": "Пустой bpy-скрипт"}
        if "import bpy" not in script and "bpy." in script:
            diag = diagnose_and_repair_blender_call("name 'bpy' is not defined", args)
            script = diag["repaired_args"]["script"]
        if st["blender_bin"]:
            cmd = [st["blender_bin"], "--background", "--python-expr", script]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
                if proc.returncode != 0:
                    diag = diagnose_and_repair_blender_call(proc.stderr or proc.stdout, args)
                    return {"ok": False, "status": "error", "stderr": proc.stderr[-800:], "diagnosis": diag}
                return {"ok": True, "status": "ok", "stdout": proc.stdout[-1200:]}
            except Exception as exc:
                return {"ok": False, "status": "error", "error": str(exc)}
        return {"ok": False, "status": "needs_deps", "error": "Нет локального Blender CLI для запуска"}
    return {"ok": False, "status": "error", "error": f"Неизвестное действие Blender MCP: {action}"}
