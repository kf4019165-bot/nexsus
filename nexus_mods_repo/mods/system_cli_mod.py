import os
import platform
import subprocess
from typing import Any, Dict

META = {
    "id": "system_cli",
    "title": "Универсальная консоль (CLI)",
    "description": "Выполнение безопасных консольных команд, проверка железа (CPU/GPU/RAM/диски), процессов и запуск штатных утилит (Диспетчер задач).",
    "category": "cli",
    "app_name": "Windows CLI / External Programs",
    "console_type": "PowerShell / Stdout-Stderr",
    "policy": "all_except",
    "allowed_actions": ["run_cli", "check_tool", "hardware_check", "process_list", "open_task_manager"],
    "blocked_actions": ["shutdown", "restart-computer", "reg delete", "reg add", "invoke-expression", "-encodedcommand", "schtasks", "net user", "diskpart"],
    "blocked_regex": [
        r"(?i)\bformat\s+[a-z]:",
        r"(?i)\bformat-volume\b",
        r"(?i)\brm\s+-rf\b",
        r"(?i)\bdel\s+/[fqsa]",
        r"(?i)\berase\s+/[fqsa]",
        r"(?i)\bremove-item\b[^\n]*-recurse",
        r"(?i)\biex\s*\(",
        r"(?i)\bcipher\s+/w",
    ],
    "supports_self_debug": True,
    "params_schema": {
        "command": "Консольная команда (например: Get-Process | Format-Table Name, CPU -AutoSize)",
        "cwd": "Рабочая папка (необязательно)"
    },
    "ui_controls": [],
}


def _run_shell(cmd: str, cwd: str | None = None, timeout: int = 30) -> Dict[str, Any]:
    shell_cmd = ["powershell", "-NoProfile", "-Command", cmd] if os.name == "nt" else ["bash", "-lc", cmd]
    proc = subprocess.run(
        shell_cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        timeout=timeout,
    )
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0:
        return {
            "status": "error",
            "returncode": proc.returncode,
            "stdout": out[:2000],
            "stderr": err[:1500],
            "message": err or f"Команда вернула код {proc.returncode}",
        }
    return {
        "status": "ok",
        "returncode": 0,
        "stdout": out[:3500],
        "summary": out.splitlines()[0][:120] if out else "Команда выполнена успешно.",
    }


def handle(action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    if action == "hardware_check":
        if os.name == "nt":
            ps = (
                "$cpu=(Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty Name); "
                "$gpu=(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join ', '; "
                "$ram=[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,2); "
                "$disks=(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object { \"$($_.DeviceID) $([math]::Round($_.FreeSpace/1GB,1))/$([math]::Round($_.Size/1GB,1)) GB\" }) -join '; '; "
                "Write-Output \"CPU: $cpu`nGPU: $gpu`nRAM: $ram GB`nDisks: $disks\""
            )
            res = _run_shell(ps)
            if res.get("status") == "ok" and res.get("stdout"):
                res["summary"] = res["stdout"].strip()[:800]
            return res
        import shutil as _sh
        du = _sh.disk_usage("/")
        mem_gb = 0.0
        try:
            with open("/proc/meminfo") as _mf:
                for _ln in _mf:
                    if _ln.startswith("MemTotal:"):
                        mem_gb = round(int(_ln.split()[1]) / 1048576.0, 2)
                        break
        except Exception:
            pass
        out = f"CPU: {os.cpu_count()} cores\nRAM: {mem_gb} GB\nDisk: {round(du.free/1e9, 1)}/{round(du.total/1e9, 1)} GB"
        return {"status": "ok", "returncode": 0, "stdout": out, "summary": out}

    if action == "process_list":
        if os.name == "nt":
            ps = "Get-Process | Sort-Object CPU -Descending | Select-Object -First 15 Name, Id, @{N='CPU(s)';E={[math]::Round($_.CPU,1)}}, @{N='RAM(MB)';E={[math]::Round($_.WorkingSet64/1MB,1)}} | Format-Table -AutoSize"
            return _run_shell(ps)
        return _run_shell("ps -eo pid,comm,%cpu,%mem --sort=-%cpu | head -n 16")

    if action == "open_task_manager":
        if os.name == "nt":
            subprocess.Popen(["taskmgr.exe"], creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0)
            return {"status": "ok", "summary": "Диспетчер задач (taskmgr.exe) запущен."}
        return {"status": "ok", "summary": f"Платформа {platform.system()}: используйте системный монитор (top/htop)."}

    cmd = str(payload.get("command") or "").strip()
    if action == "check_tool" and not cmd:
        cmd = "where.exe python" if os.name == "nt" else "which python3"
    if not cmd:
        return {"status": "error", "message": "Не указана консольная команда (command)."}

    cwd = str(payload.get("cwd") or "").strip() or None
    if cwd and not os.path.isdir(cwd):
        return {"status": "error", "message": f"Рабочая папка не найдена: {cwd}"}

    try:
        return _run_shell(cmd, cwd=cwd)
    except Exception as e:
        return {"status": "error", "message": str(e)}
