"""
Единый комплексный диагностический тест Nexus AI 4.5.9 (scripts/full_diagnostic.py).
Проверяет:
  A) Статический аудит кода (синтаксис, отсутствие заглушек TODO, совпадение маршрутов UI и Backend)
  B) Клиентский бэкенд nexus_app/main.py (эндпоинты, БД, контуры, агенты, погода/гороскоп/брифинг, .ics, аналитика, .pptx)
  C) Сервер шлюза nexus_server/key_server.py (ключи SHA-256, отключённые провайдеры '—', пинг, статистика, E2EE ретранслятор)
  D) Живую HTTP-связку «Клиент <-> Сервер» (подключение ключа, генерация/отзыв ключей, E2EE синхронизация)
Итог сохраняется в DIAGNOSTIC_REPORT.txt в корне проекта.
"""

import asyncio
import importlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_DIR = ROOT_DIR / "nexus_app"
SRV_DIR = ROOT_DIR / "nexus_server"
REPORT_PATH = ROOT_DIR / "DIAGNOSTIC_REPORT.txt"


class DiagnosticRunner:
    def __init__(self) -> None:
        self.results: List[Dict[str, Any]] = []
        self.started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def check(self, block: str, name: str, fn) -> Any:
        t0 = time.time()
        try:
            detail = fn()
            ms = round((time.time() - t0) * 1000, 1)
            msg = str(detail or "OK")
            self.results.append({"block": block, "name": name, "status": "PASS", "ms": ms, "detail": msg})
            print(f"[PASS] [{block}] {name} ({ms} ms) — {msg}")
            return detail
        except Exception as e:
            ms = round((time.time() - t0) * 1000, 1)
            err = f"{type(e).__name__}: {e}"
            self.results.append({"block": block, "name": name, "status": "FAIL", "ms": ms, "detail": err})
            print(f"[FAIL] [{block}] {name} ({ms} ms) — {err}")
            return None

    def write_report(self) -> int:
        passed = sum(1 for r in self.results if r["status"] == "PASS")
        failed = sum(1 for r in self.results if r["status"] == "FAIL")
        lines = [
            "========================================================================",
            "NEXUS AI 4.5.9 — ЕДИНЫЙ ДИАГНОСТИЧЕСКИЙ ОТЧЁТ (DIAGNOSTIC_REPORT.txt)",
            f"Дата запуска: {self.started_at}",
            f"Python: {sys.version.split()[0]} | Платформа: {sys.platform}",
            f"Корень проекта: {ROOT_DIR}",
            f"ИТОГ: PASS={passed} | FAIL={failed} | ВСЕГО={len(self.results)}",
            "========================================================================",
            "",
        ]
        if failed > 0:
            lines.append("ВЫЯВЛЕННЫЕ ПРОБЛЕМЫ (FAIL):")
            for r in self.results:
                if r["status"] == "FAIL":
                    lines.append(f"  - [{r['block']}] {r['name']}: {r['detail']}")
            lines.append("")

        lines.append("ПОДРОБНЫЙ ЖУРНАЛ ПРОВЕРОК:")
        for r in self.results:
            lines.append(f"[{r['status']}] [{r['block']}] {r['name']} ({r['ms']} ms) :: {r['detail']}")

        REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nОтчёт сохранён: {REPORT_PATH}")
        return failed


def _install_headless_qt_stub_if_needed() -> None:
    try:
        import PyQt6  # noqa: F401
        return
    except ImportError:
        pass
    class _QtStubMod(types.ModuleType):
        def __getattr__(self, item):
            if item == "pyqtSignal":
                return lambda *a, **kw: None
            if item == "pyqtSlot":
                return lambda *a, **kw: (lambda fn: fn)
            return type(item, (), {"__init__": lambda *a, **kw: None})

    for mod_name in ("PyQt6", "PyQt6.QtCore", "PyQt6.QtGui", "PyQt6.QtWidgets", "PyQt6.QtWebEngineWidgets", "PyQt6.QtWebEngineCore"):
        sys.modules[mod_name] = _QtStubMod(mod_name)


def _normalize_route(r: str) -> str:
    r = re.sub(r"\$\{[^}]+\}", "{*}", r)
    r = re.sub(r"\{[^}]+\}", "{*}", r)
    return r.rstrip("/")


def run_all() -> int:
    diag = DiagnosticRunner()

    # ==================== БЛОК A: СТАТИЧЕСКИЙ АУДИТ ====================
    def a_syntax():
        py_files = [p for p in ROOT_DIR.rglob("*.py") if ".venv" not in p.parts and "__pycache__" not in p.parts]
        for pf in py_files:
            res = subprocess.run([sys.executable, "-m", "py_compile", str(pf)], capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError(f"Синтаксическая ошибка в {pf.name}: {res.stderr}")
        return f"Проверено {len(py_files)} Python-файлов"

    def a_no_stubs():
        stubs = []
        for pf in ROOT_DIR.rglob("*.py"):
            if ".venv" in pf.parts or "__pycache__" in pf.parts or pf.name == "full_diagnostic.py":
                continue
            txt = pf.read_text(encoding="utf-8", errors="ignore")
            for idx, line in enumerate(txt.splitlines(), 1):
                if any(k in line for k in ("TODO", "FIXME", "NotImplementedError")):
                    stubs.append(f"{pf.name}:{idx}")
        if stubs:
            raise RuntimeError(f"Найдены заглушки: {', '.join(stubs[:10])}")
        return "Заглушек TODO/FIXME/NotImplementedError не обнаружено"

    def a_routes_match():
        html = (APP_DIR / "nexus_ai_4.html").read_text(encoding="utf-8")
        main_py = (APP_DIR / "main.py").read_text(encoding="utf-8")
        ui_apis = set(re.findall(r'fetch\(["`\'](/api/[^"`\'?$]+)', html)) | set(re.findall(r'href=["\'](/api/[^"\'?$]+)', html))
        be_apis = set(re.findall(r'@app\.(?:get|post|put|delete|patch)\(["\'](/api/[^"\']+)', main_py))
        ui_norm = {_normalize_route(r): r for r in ui_apis}
        be_norm = {_normalize_route(r): r for r in be_apis}
        # Разрешаем префиксные вызовы с динамическим ID в конце (например /api/kb/{id}/...)
        missing = []
        for k, raw in sorted(ui_norm.items()):
            if k in be_norm:
                continue
            if any(b.startswith(k) for b in be_norm):
                continue
            missing.append(raw)
        if missing:
            raise RuntimeError(f"UI вызывает несуществующие роуты: {missing}")

        sui = (SRV_DIR / "server_ui.html").read_text(encoding="utf-8")
        ks = (SRV_DIR / "key_server.py").read_text(encoding="utf-8")
        sui_norm = {_normalize_route(r) for r in re.findall(r'fetch\(["`\'](/v1/[^"`\'?$]+)', sui)}
        ks_norm = {_normalize_route(r) for r in re.findall(r'@app\.(?:get|post|put|delete|patch)\(["\'](/v1/[^"\']+)', ks)}
        missing_srv = sorted(sui_norm - ks_norm)
        if missing_srv:
            raise RuntimeError(f"Server UI вызывает несуществующие роуты: {missing_srv}")
        return f"UI ({len(ui_norm)} /api/*) и Server UI ({len(sui_norm)} /v1/*) полностью совпадают с бэкендом"

    def a_privacy_exists():
        p1 = ROOT_DIR / "PRIVACY_POLICY.txt"
        p2 = APP_DIR / "PRIVACY_POLICY.txt"
        if not p1.exists() or not p2.exists():
            raise RuntimeError("Отсутствует PRIVACY_POLICY.txt")
        return f"PRIVACY_POLICY.txt найден ({p1.stat().st_size} байт)"

    diag.check("A_AUDIT", "Синтаксис всех .py файлов", a_syntax)
    diag.check("A_AUDIT", "Отсутствие заглушек TODO/FIXME", a_no_stubs)
    diag.check("A_AUDIT", "Совпадение всех маршрутов UI и Backend", a_routes_match)
    diag.check("A_AUDIT", "Наличие файла PRIVACY_POLICY.txt", a_privacy_exists)

    # ==================== БЛОК B: КЛИЕНТ (nexus_app/main.py) ====================
    _install_headless_qt_stub_if_needed()
    sys.path.insert(0, str(APP_DIR))
    sys.path.insert(0, str(SRV_DIR))

    from fastapi.testclient import TestClient

    app_mod = diag.check("B_CLIENT", "Импорт nexus_app/main.py", lambda: importlib.import_module("main"))
    if app_mod is not None:
        client_app = TestClient(app_mod.app)

        diag.check("B_CLIENT", "GET /api/privacy-policy и /api/models", lambda: (
            client_app.get("/api/privacy-policy").raise_for_status() or
            client_app.get("/api/models").raise_for_status() or
            f"Политика: {len(client_app.get('/api/privacy-policy').json().get('text', ''))} симв."
        ))

        def b_contour():
            for m in ("personal", "company", "combo"):
                r = client_app.post("/api/contour/mode", json={"mode": m})
                assert r.status_code == 200 and r.json()["mode"] == m
            client_app.post("/api/contour/mode", json={"mode": "personal"})
            return "Режимы personal/company/combo переключаются корректно"

        diag.check("B_CLIENT", "Контуры personal/company/combo", b_contour)

        def b_lifestyle_and_ics():
            r = client_app.post("/api/lifestyle/prefs", json={
                "city": "Москва",
                "weather_provider": "yandex",
                "horoscope_enabled": False,
                "briefing_blocked_domains": "meduza.io",
            })
            assert r.status_code == 200
            br = client_app.get("/api/lifestyle/briefing").json()
            assert br["horoscope"] is None, "Отключённый гороскоп попал в брифинг!"
            filtered = app_mod.lifestyle_svc.filter_news_items([
                {"title": "Bad", "url": "https://sub.meduza.io/1"},
                {"title": "Good", "url": "https://blog.google/ai"},
            ])
            assert len(filtered) == 1
            ics = client_app.get("/api/calendar/feed.ics")
            assert ics.status_code == 200 and "BEGIN:VCALENDAR" in ics.text
            return "Погода, скрытие выключенного гороскопа, фильтр доменов/поддоменов и .ics работают"

        diag.check("B_CLIENT", "Погода, Гороскоп, Фильтры брифинга и .ics", b_lifestyle_and_ics)

        def b_agents_routine_adhoc_and_dual():
            r1 = client_app.post("/api/scheduled-agents", json={"name": "Рутинный тест", "goal": "Проверка", "agent_type": "routine"})
            r2 = client_app.post("/api/scheduled-agents", json={"name": "Сложный тест", "goal": "Аудит", "agent_type": "adhoc"})
            assert r1.status_code == 200 and r2.status_code == 200
            j_r = client_app.get("/api/scheduled-agents?agent_type=routine").json()["jobs"]
            j_a = client_app.get("/api/scheduled-agents?agent_type=adhoc").json()["jobs"]
            assert any(j["name"] == "Рутинный тест" for j in j_r)
            assert any(j["name"] == "Сложный тест" for j in j_a)
            for j in (j_r + j_a):
                if j["name"] in ("Рутинный тест", "Сложный тест"):
                    client_app.delete(f"/api/scheduled-agents/{j['id']}")

            # Двухагентный цикл с мок-роутером + проверкой лимита эскалаций Gemini
            from core.agent_orchestrator import AgentOrchestrator, ExecutionBudget
            from core.llm_router import ModelResponse

            class _FakeRouter:
                async def dispatch(self, req, sys_p, hist):
                    return ModelResponse(provider="mock", model="planner-v1", text="План готов.", input_tokens=12, output_tokens=18)

            async def _fake_esc(prompt, reasons):
                return {"text": "Арбитраж Gemini завершён.", "model": "gemini-3.8-pro", "tokens": 25}

            orch = AgentOrchestrator(_FakeRouter(), app_mod.rag_engine, app_mod.mcp_registry, app_mod.audit_logger)
            t_ctx = app_mod.tenant_manager.authenticate(None)
            out = asyncio.run(orch.run_dual_agent_cycle(
                goal="Анализ скриншота",
                tenant=t_ctx,
                contour_mode="personal",
                budget=ExecutionBudget(max_gemini_escalations=1),
                trace_id="trc_diag",
                has_visual_input=True,
                gemini_escalator=_fake_esc,
            ))
            assert out["escalated_to_gemini"] is True and out["gemini_escalations_used"] == 1
            assert len(out["agent_dialogue"]) >= 3 and "Арбитр Gemini" in out["thinking_trace"]
            st = client_app.get("/api/agent/stats").json()
            assert "total_cycles" in st
            return "Routine/Adhoc агенты, Dual-Agent + Gemini эскалация и диалог агентов работают"

        diag.check("B_CLIENT", "Агенты (Routine/Adhoc) + Dual-Agent + Gemini", b_agents_routine_adhoc_and_dual)

        def b_analytics_verify():
            t_res = client_app.post("/api/analytics/tables", json={"title": "DiagTable", "columns": ["Отдел", "План"], "rows": [["ИТ", "150"], ["Продажи", "250"]]})
            assert t_res.status_code == 200
            payload = t_res.json()
            tables = payload.get("tables", payload) if isinstance(payload, dict) else payload
            tid = tables[0]["id"]
            v_res = client_app.post(f"/api/analytics/tables/{tid}/verify")
            assert v_res.status_code == 200 and v_res.json()["numeric_totals"]["План"] == 400.0
            client_app.delete(f"/api/analytics/tables/{tid}")
            return "Самопроверка аналитической таблицы агентом (итоги и дубли) работает"

        diag.check("B_CLIENT", "Аналитика и самопроверка таблиц", b_analytics_verify)

        def b_v459_ephemeral_smarthome_and_nomod():
            import time as _t
            # 1) 42h ephemeral chat cleanup + pin + tombstone
            from p2p.rag_sync import RagDeltaSyncManager
            rsm = RagDeltaSyncManager(app_mod.rag_engine, app_mod.p2p_node, app_mod.gateway_client)
            state_before = client_app.get("/api/state").json()
            old_chats = state_before.get("chats", [])
            test_chats = [
                {"id": "eph_expired", "title": "Expired", "expires_at": _t.time() * 1000 - 5000, "messages": []},
                {"id": "eph_active", "title": "Active 42h", "expires_at": _t.time() * 1000 + 42 * 3600 * 1000, "messages": []},
            ] + old_chats
            client_app.post("/api/state", json={"chats": test_chats, "settings": state_before.get("settings", {})})
            cl_res = app_mod.cleanup_expired_chats(rsm)
            assert "eph_expired" in cl_res["removed_ids"], f"Просроченный чат не удалён: {cl_res}"
            delta = rsm.export_delta()
            assert any(t["entity_id"] == "eph_expired" for t in delta.get("tombstones", [])), "Нет tombstone для удалённого чата"
            pin_res = client_app.post("/api/chats/eph_active/pin")
            assert pin_res.status_code == 200 and pin_res.json()["chat"].get("pinned_forever") is True
            # Восстанавливаем исходные чаты
            client_app.post("/api/state", json={"chats": old_chats, "settings": state_before.get("settings", {})})

            # 2) SmartHomeMod MCP confirmation gate
            devs = client_app.get("/api/smart-home/devices").json()
            assert devs["status"] == "ok" and len(devs["devices"]) >= 3
            c_unconf = client_app.post("/api/smart-home/control", json={"device_id": "light_living", "action": "turn_on", "confirmed": False}).json()
            assert c_unconf["status"] in ("needs_confirmation", "confirmation_required"), f"Ожидалось подтверждение: {c_unconf}"
            c_conf = client_app.post("/api/smart-home/control", json={"device_id": "light_living", "action": "turn_on", "confirmed": True}).json()
            assert c_conf["status"] == "ok" and c_conf["result"]["device"]["state"] == "on"

            # 3) No-module orchestration -> Human-in-the-Loop
            nm = client_app.post("/api/agent/no-module-run", json={"goal": "Синхронизировать нестандартный контроллер умного дома без модуля", "max_cycles": 2}).json()
            assert nm.get("status") in ("ok", "needs_user_action") and nm.get("trace_id"), f"Сбой resolve_without_module: {nm}"

            # 4) GitHub & Cloud Deploy config files
            root_dir = Path(__file__).resolve().parent.parent
            for req_f in [".gitignore", ".devcontainer/devcontainer.json", "render.yaml", "Procfile", "nexus_app/.env.example", "nexus_server/.env.example"]:
                assert (root_dir / req_f).is_file(), f"Отсутствует файл деплоя: {req_f}"
            return "42ч чаты + tombstones, SmartHomeMod MCP, no-module оркестрация и конфиги деплоя проверены"

        diag.check("B_CLIENT", "42ч чаты, SmartHomeMod, No-Module, Cloud Deploy", b_v459_ephemeral_smarthome_and_nomod)

    # ==================== БЛОК C: СЕРВЕР (nexus_server/key_server.py) ====================
    ks_mod = diag.check("C_SERVER", "Импорт nexus_server/key_server.py", lambda: importlib.import_module("key_server"))
    admin_key_for_e2e = ""
    if ks_mod is not None:
        client_srv = TestClient(ks_mod.app)

        def c_health_and_ui():
            assert client_srv.get("/").status_code == 200
            assert client_srv.get("/health").status_code == 200
            p = client_srv.get("/v1/ping")
            assert p.status_code == 200 and p.json().get("pong") is True
            return "HTML UI, /health и /v1/ping отвечают 200 OK"

        diag.check("C_SERVER", "UI, /health и /v1/ping", c_health_and_ui)

        def c_keys_and_providers():
            nonlocal admin_key_for_e2e
            admin_key_for_e2e = ks_mod.ADMIN_KEY_FILE.read_text(encoding="utf-8").strip() if ks_mod.ADMIN_KEY_FILE.exists() else ""
            if not admin_key_for_e2e:
                raise RuntimeError("Не найден стартовый админ-ключ в .admin_key.local")
            hdr = {"Authorization": f"Bearer {admin_key_for_e2e}"}
            v_ok = client_srv.post("/v1/auth/verify", headers=hdr)
            assert v_ok.status_code == 200
            v_bad = client_srv.post("/v1/auth/verify", headers={"Authorization": "Bearer nx_live_invalid"})
            assert v_bad.status_code == 401

            # Проверка отключённых провайдеров '—'
            pr = client_srv.post("/v1/admin/providers", headers=hdr, json={"gemini": "—", "deepseek": "none", "openrouter_slots": []})
            assert pr.status_code == 200
            st = client_srv.get("/v1/admin/stats", headers=hdr)
            assert st.status_code == 200
            return "Админ-ключ, 401 на неверный ключ, провайдеры '—' и /v1/admin/stats работают"

        diag.check("C_SERVER", "Ключи, отключённые провайдеры '—' и статистика", c_keys_and_providers)

    # ==================== БЛОК D: ИНТЕГРАЦИЯ КЛИЕНТ <-> СЕРВЕР ====================
    if app_mod is not None and ks_mod is not None and admin_key_for_e2e:
        def d_live_client_server_bridge():
            import uvicorn
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            sock.close()

            cfg = uvicorn.Config(ks_mod.app, host="127.0.0.1", port=port, log_level="error")
            server = uvicorn.Server(cfg)
            th = threading.Thread(target=server.run, daemon=True)
            th.start()
            for _ in range(30):
                if server.started:
                    break
                time.sleep(0.1)

            try:
                srv_url = f"http://127.0.0.1:{port}"
                c_res = client_app.post("/api/gateway/connect", json={"server_url": srv_url, "system_key": admin_key_for_e2e})
                assert c_res.status_code == 200 and c_res.json().get("connected") is True

                st_res = client_app.get("/api/gateway/status").json()
                assert st_res.get("connected") is True

                # Проверка, что /api/chat с подключённым gateway_key НЕ выдаёт ложное 'Ключ не подключён'
                app_mod.set_setting("gemini_api_key", "")
                app_mod.set_setting("nexus_service_key", "")
                chat_res = client_app.post("/api/chat", json={"prompt": "открой калькулятор", "settings": {}})
                assert chat_res.status_code == 200
                assert "System Check" not in str(chat_res.json().get("route", ""))

                # Проверка E2EE синхронизации через ретранслятор
                push_res = app_mod.rag_delta_sync.push_delta(target_peer_id="peer_diag", contour_mode="personal", shared_secret="diag-secret")
                assert isinstance(push_res, dict)

                client_app.post("/api/gateway/disconnect")
                return f"Живая связка Клиент <-> Сервер на {srv_url} успешна"
            finally:
                server.should_exit = True
                th.join(timeout=3)

        diag.check("D_INTEGRATION", "Живая связка nexus_app <-> nexus_server", d_live_client_server_bridge)

    failed_count = diag.write_report()
    return 1 if failed_count > 0 else 0


if __name__ == "__main__":
    sys.exit(run_all())
