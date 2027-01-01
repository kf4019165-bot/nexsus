"""Hardware inventory without command execution."""
import os
import platform
META = dict(id="system_cli",title="Сведения о ПК",description="ОС, архитектура и число логических ядер.",allowed_actions=["hardware_check"])

def handle(action, payload):
    if action!="hardware_check":
        return {"status":"blocked"}
    return dict(status="ok",system=platform.system(),release=platform.release(),arch=platform.machine(),cores=os.cpu_count())
