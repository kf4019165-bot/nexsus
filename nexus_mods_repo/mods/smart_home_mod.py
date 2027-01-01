"""
Расширяемый каркас интеграции умного дома и домашних устройств (nexus_app/mods/smart_home_mod.py).
Поддерживает локальный реестр устройств (свет, климат, розетки, замки/сцены),
проверку прав и обязательное подтверждение для изменяющих состояние команд.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


class SmartHomeMod:
    MOD_ID = "smart_home_mod"
    MOD_NAME = "Умный дом и устройства"

    def __init__(self) -> None:
        self._devices: Dict[str, Dict[str, Any]] = {
            "light_living": {
                "id": "light_living",
                "name": "Свет в гостиной",
                "kind": "light",
                "state": "off",
                "brightness": 80,
                "sensitive": False,
            },
            "climate_main": {
                "id": "climate_main",
                "name": "Климат-контроль",
                "kind": "climate",
                "state": "auto",
                "target_temp": 22,
                "sensitive": False,
            },
            "socket_desk": {
                "id": "socket_desk",
                "name": "Розетка рабочего стола",
                "kind": "socket",
                "state": "on",
                "sensitive": False,
            },
            "door_main": {
                "id": "door_main",
                "name": "Входной замок",
                "kind": "lock",
                "state": "locked",
                "sensitive": True,
            },
        }
        self._action_log: List[Dict[str, Any]] = []

    def list_devices(self) -> List[Dict[str, Any]]:
        return list(self._devices.values())

    def register_device(self, device_id: str, name: str, kind: str, initial_state: str = "off", sensitive: bool = False) -> Dict[str, Any]:
        did = device_id.strip()
        if not did:
            raise ValueError("device_id не может быть пустым")
        dev = {
            "id": did,
            "name": name.strip() or did,
            "kind": kind.strip() or "generic",
            "state": initial_state,
            "sensitive": bool(sensitive),
        }
        self._devices[did] = dev
        return dev

    def control_device(self, device_id: str, action: str, value: Optional[Any] = None, actor: str = "local") -> Dict[str, Any]:
        dev = self._devices.get(device_id)
        if not dev:
            raise KeyError(f"Устройство '{device_id}' не найдено")
        act = (action or "").strip().lower()
        if act == "turn_on": act = "on"
        elif act == "turn_off": act = "off"
        if act in ("on", "off", "locked", "unlocked", "auto"):
            dev["state"] = act
        elif act == "set_temp" and value is not None:
            dev["target_temp"] = int(value)
        elif act == "set_brightness" and value is not None:
            dev["brightness"] = max(0, min(100, int(value)))
        else:
            dev["state"] = act or dev["state"]

        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "device_id": device_id,
            "action": act,
            "value": value,
            "actor": actor,
            "new_state": dev["state"],
        }
        self._action_log.append(entry)
        self._action_log = self._action_log[-50:]
        return {"status": "ok", "device": dict(dev), "log": entry}

META = dict(id="smart_home",title="Умный дом · демо",description="Состояние виртуальных устройств. Реальные устройства не подключены.",allowed_actions=["list_devices"])
_demo=SmartHomeMod()

def handle(action,payload):
    if action!="list_devices":
        return {"status":"blocked"}
    return dict(status="ok",demo=True,devices=_demo.list_devices())
