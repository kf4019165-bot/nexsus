import os
import shutil
import sqlite3
import time
from typing import Any, Dict, List

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "nexus_workspace.db")
USER_HOME = os.path.expanduser("~")
DESKTOP_DIR = os.path.join(USER_HOME, "Desktop")
DOCUMENTS_DIR = os.path.join(USER_HOME, "Documents")
DOWNLOADS_DIR = os.path.join(USER_HOME, "Downloads")

META = {
    "id": "windows_pc",
    "title": "Рабочий стол и файлы ПК",
    "description": "Просмотр рабочего стола, поиск установленных игр и программ, поиск файлов по папкам.",
    "category": "system",
    "app_name": "Windows Explorer / PC",
    "console_type": "Python OS / SQLite Index",
    "policy": "allow_only",
    "allowed_actions": ["list_desktop","find_games","list_programs","search_files"],
    "blocked_actions": ["delete", "hide"],
    "blocked_regex": [r"(?i)\bformat\s+[a-z]:", r"(?i)\brm\s+-rf\b", r"(?i)\bdel\s+/[fqsa]"],
    "supports_self_debug": False,
    "dependencies": [],
    "ui_controls": [],
}


def _resolve(raw: str) -> str:
    low = (raw or "").strip().lower()
    if low in ("", "desktop", "рабочий стол"):
        return DESKTOP_DIR
    if low in ("documents", "документы"):
        return DOCUMENTS_DIR
    if low in ("downloads", "загрузки"):
        return DOWNLOADS_DIR
    if os.path.isabs(raw):
        return raw
    return os.path.join(DESKTOP_DIR, raw)


def handle(action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    if action not in META["allowed_actions"]:
        return {"status":"blocked"}
    if action in ("list_desktop", "list_directory", "list_files"):
        target = _resolve(str(payload.get("folder") or "desktop"))
        if not os.path.isdir(target):
            return {"status": "error", "message": f"Папка не найдена: {target}"}
        folders, files, shortcuts = [], [], []
        for entry in sorted(os.scandir(target), key=lambda e: (not e.is_dir(), e.name.lower())):
            if entry.name.lower() == "desktop.ini":
                continue
            if entry.is_dir():
                folders.append(entry.name)
            elif entry.name.lower().endswith((".lnk", ".url")):
                shortcuts.append(entry.name)
            else:
                ext = (os.path.splitext(entry.name)[1] or "без_расширения").lower()
                files.append({"name": entry.name, "ext": ext})
        return {
            "status": "ok",
            "folder": target,
            "folders": folders[:40],
            "files": files[:60],
            "shortcuts_count": len(shortcuts),
            "note": "Ярлыки (.lnk/.url) не подлежат перемещению и остаются на рабочем столе.",
            "summary": f"Папок: {len(folders)}, обычных файлов: {len(files)}, ярлыков (не трогаем): {len(shortcuts)}.",
        }

    if action == "find_games":
        found_games: List[str] = []
        seen = set()

        # 1. Ярлыки на рабочем столе и в меню Пуск
        scan_dirs = [
            DESKTOP_DIR,
            os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop"),
            os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
            os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs"),
        ]
        for d in scan_dirs:
            if not d or not os.path.isdir(d):
                continue
            for root, _, files in os.walk(d):
                for fn in files:
                    if fn.lower().endswith((".lnk", ".url")):
                        title = os.path.splitext(fn)[0]
                        if title.lower() not in seen:
                            seen.add(title.lower())
                            found_games.append(title)

        # 2. Папки Steam / Epic Games / Games на дисках
        common_game_roots = [
            r"C:\Program Files (x86)\Steam\steamapps\common",
            r"D:\SteamLibrary\steamapps\common",
            r"E:\SteamLibrary\steamapps\common",
            r"C:\Program Files\Epic Games",
            r"D:\Games",
            r"C:\Games",
        ]
        game_dirs_found = []
        for gr in common_game_roots:
            if os.path.isdir(gr):
                for entry in os.scandir(gr):
                    if entry.is_dir():
                        game_dirs_found.append(f"{entry.name} ({gr})")

        return {
            "status": "ok",
            "game_folders": game_dirs_found[:40],
            "desktop_and_menu_shortcuts": found_games[:50],
            "summary": (
                f"Найдено папок игр: {len(game_dirs_found)} ({', '.join(game_dirs_found[:15]) or 'не найдены в стандартных путях'}). "
                f"Ярлыков на рабочем столе и в меню: {len(found_games)}."
            ),
        }

    if action == "list_programs" or action == "open_program":
        programs: Dict[str, str] = {}
        scan_dirs = [
            DESKTOP_DIR,
            os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop"),
            os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
            os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs"),
        ]
        for d in scan_dirs:
            if not d or not os.path.isdir(d):
                continue
            for root, _, files in os.walk(d):
                for fn in files:
                    if fn.lower().endswith((".lnk", ".url", ".exe")):
                        title = os.path.splitext(fn)[0]
                        programs.setdefault(title.lower(), os.path.join(root, fn))

        # Windows Registry App Paths
        if os.name == "nt":
            try:
                import winreg
                for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                    try:
                        with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as k:
                            i = 0
                            while True:
                                try:
                                    sub = winreg.EnumKey(k, i)
                                    i += 1
                                    with winreg.OpenKey(k, sub) as sk:
                                        val, _ = winreg.QueryValueEx(sk, "")
                                        if val:
                                            programs.setdefault(os.path.splitext(sub)[0].lower(), str(val).strip('"'))
                                except OSError:
                                    break
                    except OSError:
                        pass
            except Exception:
                pass

        if action == "list_programs":
            names = sorted(programs.keys())[:80]
            return {"status": "ok", "count": len(programs), "programs": names, "summary": f"Найдено программ: {len(programs)}."}

        target_name = str(payload.get("name") or payload.get("program") or "").strip().lower()
        if not target_name:
            return {"status": "error", "message": "Не указано название программы."}
        matched_path = programs.get(target_name)
        if not matched_path:
            for k_name, k_path in programs.items():
                if target_name in k_name:
                    matched_path = k_path
                    break
        if matched_path and os.path.exists(matched_path):
            try:
                os.startfile(matched_path)  # type: ignore[attr-defined]
                return {"status": "ok", "launched": matched_path, "summary": f"Запущена программа: {os.path.basename(matched_path)}"}
            except Exception as e:
                return {"status": "error", "message": f"Не удалось запустить {matched_path}: {e}"}
        return {"status": "error", "message": f"Программа «{target_name}» не найдена среди установленных."}

    if action == "search_files":
        q = str(payload.get("query") or "").strip().lower()
        ext = str(payload.get("extension") or "").strip().lower()
        if ext and not ext.startswith("."):
            ext = "." + ext
        if not os.path.exists(DB_PATH):
            return {"status": "error", "message": "Индекс ПК ещё не создан."}
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        clauses, params = [], []
        if q:
            clauses.append("LOWER(name) LIKE ?")
            params.append(f"%{q}%")
        if ext:
            clauses.append("LOWER(ext) = ?")
            params.append(ext)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = conn.execute(f"SELECT name, path, size FROM pc_files {where} LIMIT 40", params).fetchall()
        conn.close()
        res = [dict(r) for r in rows]
        return {
            "status": "ok",
            "count": len(res),
            "files": res,
            "summary": f"Найдено в индексе: {len(res)} файлов.",
        }

    if action == "move_files":
        src_dir = _resolve(str(payload.get("source") or "desktop"))
        dst_dir = _resolve(str(payload.get("destination") or "documents"))
        ext = str(payload.get("extension") or "").strip().lower()
        names = payload.get("files") or []
        if not os.path.isdir(src_dir):
            return {"status": "error", "message": f"Исходная папка не найдена: {src_dir}"}
        for chk_p in (src_dir.lower(), dst_dir.lower()):
            if any(tok in chk_p for tok in ("\\windows", "\\system32", "\\program files", "\\programdata", "\\appdata")):
                return {"status": "blocked", "message": "Операция заблокирована: системная папка защищена."}
        os.makedirs(dst_dir, exist_ok=True)
        moved = []
        for entry in os.scandir(src_dir):
            if not entry.is_file():
                continue
            if entry.name.lower().endswith((".lnk", ".url")):
                continue
            if ext and not entry.name.lower().endswith(ext):
                continue
            if names and entry.name not in names:
                continue
            dst_path = os.path.join(dst_dir, entry.name)
            if os.path.exists(dst_path):
                b, e = os.path.splitext(entry.name)
                dst_path = os.path.join(dst_dir, f"{b}_{int(time.time())}{e}")
            shutil.move(entry.path, dst_path)
            moved.append(entry.name)
        return {"status": "ok", "moved_count": len(moved), "moved": moved[:30], "summary": f"Перемещено {len(moved)} файлов в {dst_dir}"}

    return {"status": "error", "message": f"Неизвестное действие: {action}"}
