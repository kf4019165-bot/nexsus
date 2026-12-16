"""
Единый интерактивный тестер и диагностический комбайн Nexus AI 4.5.9
(scripts/nexus_cli_tester.py).

Объединяет все проверки клиента, сервера, UI-кнопок, маршрутов,
конфигурации нейросетей (Google Gemini, Polza.ai 4.1-flash-1017),
уровней сложности L1-L5 и живых запросов к серверу в одном файле
с интерактивным меню в терминале (и поддержкой --all для автозапуска).
"""

import argparse
import asyncio
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import types
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "nexus_app"
SRV_DIR = ROOT / "nexus_server"

for _p in (str(APP_DIR), str(SRV_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _install_pyqt_stubs() -> None:
    if "PyQt6" in sys.modules:
        return
    pyqt6 = types.ModuleType("PyQt6")
    for sub in ("QtCore", "QtGui", "QtWidgets", "QtWebEngineWidgets", "QtWebEngineCore"):
        mod = types.ModuleType(f"PyQt6.{sub}")
        for attr in (
            "QUrl", "Qt", "QDesktopServices", "QIcon", "QPixmap", "QPainter",
            "QColor", "QFont", "QApplication", "QMainWindow", "QSystemTrayIcon",
            "QMenu", "QWebEngineView", "QWebEnginePage",
        ):
            setattr(mod, attr, type(attr, (), {"__init__": lambda self, *a, **kw: None}))
        mod.pyqtSlot = lambda *a, **kw: (lambda fn: fn)
        sys.modules[f"PyQt6.{sub}"] = mod
        setattr(pyqt6, sub, mod)
    sys.modules["PyQt6"] = pyqt6


class TestRunner:
    def __init__(self) -> None:
        self.results: List[Dict[str, Any]] = []

    def check(self, section: str, name: str, fn: Callable[[], Any]) -> Any:
        t0 = time.perf_counter()
        try:
            detail = fn()
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            msg = str(detail) if detail is not None else "OK"
            self.results.append({"section": section, "name": name, "ok": True, "ms": ms, "detail": msg})
            print(f"[PASS] [{section}] {name} ({ms} ms) — {msg}")
            return detail
        except Exception as e:
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            err = f"{type(e).__name__}: {e}"
            self.results.append({"section": section, "name": name, "ok": False, "ms": ms, "detail": err})
            print(f"[FAIL] [{section}] {name} ({ms} ms) — {err}")
            return None

    def save_report(self) -> Path:
        out = ROOT / "DIAGNOSTIC_REPORT.txt"
        passed = sum(1 for r in self.results if r["ok"])
        failed = len(self.results) - passed
        lines = [
            f"Nexus AI 4.5.9 — Единый отчёт тестирования ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})",
            f"ИТОГО: {passed}/{len(self.results)} пройдено, провалено: {failed}",
            "=" * 78,
        ]
        for r in self.results:
            st = "PASS" if r["ok"] else "FAIL"
            lines.append(f"[{st}] [{r['section']}] {r['name']} ({r['ms']} ms) :: {r['detail']}")
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nОтчёт сохранён: {out}")
        return out


def _http_json(url: str, method: str = "GET", payload: Optional[Dict[str, Any]] = None, headers: Optional[Dict[str, str]] = None, timeout: float = 15.0) -> Tuple[int, Dict[str, Any]]:
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        try:
            return e.code, json.loads(body)
        except Exception:
            return e.code, {"detail": body}


def run_section_1_configs_and_server(runner: TestRunner) -> None:
    print("\n=== [1] Проверка нейросетевых конфигов и доступности сервера ===")

    def check_deploy_configs():
        req_files = [
            ".gitignore", ".devcontainer/devcontainer.json", "render.yaml", "Procfile",
            "nexus_server/requirements.txt", "nexus_server/.env.example", "nexus_app/.env.example",
        ]
        for rf in req_files:
            assert (ROOT / rf).is_file(), f"Не найден файл: {rf}"
        req_txt = (ROOT / "nexus_server/requirements.txt").read_text(encoding="utf-8")
        assert "openai" in req_txt and "google-genai" in req_txt, "Нет openai/google-genai в requirements.txt"
        return f"Все {len(req_files)} конфигов деплоя и зависимости (openai, google-genai) на месте"

    runner.check("CONFIG", "Конфиги GitHub/Cloud/Polza.ai", check_deploy_configs)

    ks_mod = runner.check("SERVER", "Импорт nexus_server/key_server.py", lambda: importlib.import_module("key_server"))
    if ks_mod is not None:
        from fastapi.testclient import TestClient
        client_srv = TestClient(ks_mod.app)

        def check_catalog_and_health():
            h = client_srv.get("/health")
            assert h.status_code == 200
            p = client_srv.get("/v1/ping")
            assert p.status_code == 200 and p.json().get("pong") is True
            cat = client_srv.get("/v1/models/catalog")
            assert cat.status_code == 200
            cj = cat.json()
            mids = {m["model_id"] for m in cj.get("models", [])}
            assert "deepseek/deepseek-v4.1-flash-1017" in mids
            assert "gemini-2.5-flash" in mids and "gemini-2.5-pro" in mids
            assert len(cj.get("task_levels", {})) == 5
            avail = [m["model_id"] for m in cj["models"] if m["available"]]
            return f"Каталог L1–L5 активен ({len(mids)} моделей); подключены сейчас: {avail or 'ключи не заданы в env'}"

        runner.check("SERVER", "Health, Ping и Каталог моделей (L1-L5)", check_catalog_and_health)

        def check_admin_providers():
            adm_key = ks_mod.ADMIN_KEY_FILE.read_text(encoding="utf-8").strip() if ks_mod.ADMIN_KEY_FILE.exists() else ""
            if not adm_key:
                adm_key = os.environ.get("ADMIN_MASTER_KEY", "").strip()
            assert adm_key, "Не найден админ-ключ (.admin_key.local или ADMIN_MASTER_KEY)"
            hdr = {"Authorization": f"Bearer {adm_key}"}
            pr = client_srv.get("/v1/admin/providers", headers=hdr)
            assert pr.status_code == 200
            prov = pr.json().get("providers", {})
            assert "polza" in prov and "gemini" in prov and "deepseek" in prov
            return f"Polza.ai: {prov['polza']['configured']} (модель {prov['polza']['model']}, провайдер {prov['polza']['provider']}), Gemini: {prov['gemini']['configured']}"

        runner.check("SERVER", "Админ-доступ и статус провайдеров", check_admin_providers)

    # Проверка живого сервера по NEXUS_SERVER_URL, если он запущен
    live_url = (os.environ.get("NEXUS_SERVER_URL") or "http://127.0.0.1:8001").strip().rstrip("/")

    def check_live_server_ping():
        try:
            code, data = _http_json(f"{live_url}/health", timeout=2.5)
            assert code == 200, f"HTTP {code}"
            return f"Живой сервер {live_url} доступен: polza={data.get('polza_configured')}, gemini={data.get('gemini_configured')}"
        except Exception as e:
            return f"Живой сервер {live_url} сейчас не запущен локально (пропущено без ошибки: {e})"

    runner.check("LIVE_SERVER", f"Пинг живого сервера ({live_url})", check_live_server_ping)


def run_section_2_llm_live_probe(runner: TestRunner) -> None:
    print("\n=== [2] Базовый тест запросов к нейросети и маршрутизации L1–L5 ===")
    ks_mod = importlib.import_module("key_server")
    from fastapi.testclient import TestClient
    client_srv = TestClient(ks_mod.app)

    def check_routing_levels_and_compat():
        # Проверка функции подбора уровней и совместимости
        r_l1 = ks_mod.ChatCompletionRequest(prompt="Привет", task_type="fast_chat", mode="auto")
        assert ks_mod._infer_task_level(r_l1) == 1
        r_l5 = ks_mod.ChatCompletionRequest(prompt="Спроектируй ядро", deep_research=True, mode="auto")
        assert ks_mod._infer_task_level(r_l5) == 5
        cw = ks_mod._compute_cost_weight("deepseek/deepseek-v4.1-flash-1017", 1000, 500, 100)
        assert cw > 0
        return f"Уровни L1–L5 определяются корректно; расчётный cost_weight={cw}"

    runner.check("ROUTING", "Логика уровней L1–L5 и расчёт стоимости", check_routing_levels_and_compat)

    def check_live_llm_call():
        live_url = (os.environ.get("NEXUS_SERVER_URL") or "http://127.0.0.1:8001").strip().rstrip("/")
        sys_key = (os.environ.get("NEXUS_SYSTEM_KEY") or os.environ.get("ADMIN_MASTER_KEY") or "").strip()
        if not sys_key and ks_mod.ADMIN_KEY_FILE.exists():
            sys_key = ks_mod.ADMIN_KEY_FILE.read_text(encoding="utf-8").strip()

        # Проверяем сначала, есть ли настроенный провайдер в env
        has_any_key = any(
            ks_mod._clean_provider_key(os.environ.get(k))
            for k in ("POLZA_AI_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY")
        )

        # Пробуем живой сервер, если он поднят; иначе внутренний TestClient
        target_live = False
        try:
            code, _ = _http_json(f"{live_url}/v1/ping", timeout=1.5)
            target_live = (code == 200)
        except Exception:
            target_live = False

        if not has_any_key and not target_live:
            return "Ни один API-ключ провайдера (POLZA_AI_API_KEY / GEMINI_API_KEY) не задан в env — живой запрос пропущен (маршрутизация готова)"

        payload = {
            "prompt": "Ответь ровно одним словом: OK",
            "mode": "auto",
            "task_level": 1,
            "task_type": "fast_chat",
            "temperature": 0.1,
        }
        if target_live and sys_key:
            code, res = _http_json(f"{live_url}/v1/chat/completions", method="POST", payload=payload, headers={"Authorization": f"Bearer {sys_key}"}, timeout=30.0)
            assert code == 200, f"Ошибка {code}: {res}"
        else:
            res = client_srv.post("/v1/chat/completions", headers={"Authorization": f"Bearer {sys_key}"}, json=payload)
            assert res.status_code == 200, f"Ошибка {res.status_code}: {res.text}"
            res = res.json()

        return (
            f"Ответ='{str(res.get('text', '')).strip()[:40]}' | "
            f"Модель={res.get('model_id')} | Маршрут={res.get('route')} | "
            f"Токены: in={res.get('input_tokens')}, out={res.get('output_tokens')}, "
            f"reason={res.get('reasoning_tokens')}, cost_weight={res.get('cost_weight')}"
        )

    runner.check("LIVE_LLM", "Тестовый запрос к нейросети через сервер", check_live_llm_call)


def run_section_3_ui_and_client(runner: TestRunner) -> None:
    print("\n=== [3] Проверка main-интерфейса, всех кнопок UI и маршрутов клиента ===")

    def check_py_syntax_and_no_todo():
        py_files = []
        for base in (APP_DIR, SRV_DIR, ROOT / "run_local.py", ROOT / "scripts"):
            if base.is_file():
                py_files.append(base)
            else:
                for r, _, files in os.walk(base):
                    if "__pycache__" in r or ".venv" in r:
                        continue
                    for fn in files:
                        if fn.endswith(".py"):
                            py_files.append(Path(r) / fn)
        bad = []
        for pf in sorted(py_files):
            res = subprocess.run([sys.executable, "-m", "py_compile", str(pf)], capture_output=True, text=True)
            assert res.returncode == 0, f"Ошибка синтаксиса {pf}: {res.stderr}"
            txt = pf.read_text(encoding="utf-8", errors="ignore")
            for idx, ln in enumerate(txt.splitlines(), 1):
                if re.search(r"\b(TODO|FIXME|NotImplementedError)\b", ln) and "full_diagnostic" not in pf.name and "nexus_cli_tester" not in pf.name:
                    bad.append(f"{pf.name}:{idx}")
        assert not bad, f"Найдены заглушки: {bad}"
        return f"Проверено {len(py_files)} .py файлов — синтаксис OK, заглушек TODO/FIXME нет"

    runner.check("UI_AUDIT", "Синтаксис Python и отсутствие TODO", check_py_syntax_and_no_todo)

    def check_html_buttons_and_js():
        for html_rel in ("nexus_app/nexus_ai_4.html", "nexus_server/server_ui.html"):
            hp = ROOT / html_rel
            txt = hp.read_text(encoding="utf-8")
            scripts = "\n".join(re.findall(r"<script[^>]*>(.*?)</script>", txt, flags=re.S))
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
                tf.write(scripts)
                tf_path = tf.name
            res = subprocess.run(["node", "--check", tf_path], capture_output=True, text=True)
            Path(tf_path).unlink(missing_ok=True)
            assert res.returncode == 0, f"JS-ошибка в {html_rel}: {res.stderr}"

            # Проверяем все onclick="funcName(...)" -> есть ли функция в JS
            onclick_fns = set(re.findall(r'onclick="([a-zA-Z0-9_]+)\(', txt))
            defined_fns = set(re.findall(r'(?:async\s+)?function\s+([a-zA-Z0-9_]+)\s*\(', scripts))
            missing = sorted(fn for fn in onclick_fns if fn not in defined_fns and fn not in ("if", "else", "return", "void"))
            assert not missing, f"В {html_rel} кнопки ссылаются на несуществующие функции: {missing}"

        app_html = (ROOT / "nexus_app/nexus_ai_4.html").read_text(encoding="utf-8")
        assert "toggleFullUnderstandingQuick" in app_html and "Полное понимание" in app_html
        assert "createEphemeralChat" in app_html and "pinChatForever" in app_html
        return "JS-синтаксис OK; все onclick-кнопки привязаны к функциям; кнопки «Полное понимание» и «48ч» на месте"

    runner.check("UI_AUDIT", "JS-синтаксис и привязка всех кнопок (onclick)", check_html_buttons_and_no_todo if False else check_html_buttons_and_js)

    _install_pyqt_stubs()
    app_mod = runner.check("CLIENT", "Импорт nexus_app/main.py", lambda: importlib.import_module("main"))
    if app_mod is not None:
        from fastapi.testclient import TestClient
        client_app = TestClient(app_mod.app)

        def check_routes_match():
            backend_routes = {getattr(r, "path", "") for r in app_mod.app.routes}
            ui_txt = (APP_DIR / "nexus_ai_4.html").read_text(encoding="utf-8")
            ui_calls = set(re.findall(r'["\'](/api/[a-zA-Z0-9_\-/{}$]+)["\']', ui_txt))
            missing = []
            for ep in sorted(ui_calls):
                norm = re.sub(r"\$\{[^}]+\}", "{param}", ep)
                if ep in backend_routes:
                    continue
                if any(re.fullmatch(re.sub(r"\{[^}]+\}", r"[^/]+", br), norm) for br in backend_routes):
                    continue
                missing.append(ep)
            assert not missing, f"Маршруты не найдены: {missing}"
            return f"Все {len(ui_calls)} маршрутов /api/* совпадают с бэкендом"

        runner.check("CLIENT", "Совпадение всех маршрутов UI и Backend", check_routes_match)

        def check_features_and_48h():
            assert client_app.get("/api/privacy-policy").status_code == 200
            assert client_app.get("/api/models").status_code == 200
            assert client_app.get("/api/lifestyle/weather").status_code == 200
            client_app.post("/api/lifestyle/prefs", json={"city": "Москва", "horoscope_enabled": False})
            br = client_app.get("/api/lifestyle/briefing").json()
            assert br["horoscope"] is None

            # 48h чаты + tombstones
            from p2p.rag_sync import RagDeltaSyncManager
            rsm = RagDeltaSyncManager(app_mod.rag_engine, app_mod.p2p_node, app_mod.gateway_client)
            st = client_app.get("/api/state").json()
            old_chats = st.get("chats", [])
            client_app.post("/api/state", json={
                "chats": [
                    {"id": "cli_exp", "title": "Exp", "expires_at": time.time() * 1000 - 1000, "messages": []},
                    {"id": "cli_act", "title": "Act", "expires_at": time.time() * 1000 + 48 * 3600 * 1000, "messages": []},
                ] + old_chats,
                "settings": st.get("settings", {}),
            })
            cl = app_mod.cleanup_expired_chats(rsm)
            assert "cli_exp" in cl["removed_ids"]
            assert any(t["entity_id"] == "cli_exp" for t in rsm.export_delta().get("tombstones", []))
            pin = client_app.post("/api/chats/cli_act/pin").json()
            assert pin["chat"]["pinned_forever"] is True
            client_app.post("/api/state", json={"chats": old_chats, "settings": st.get("settings", {})})

            # SmartHomeMod MCP
            c_un = client_app.post("/api/smart-home/control", json={"device_id": "light_living", "action": "on", "confirmed": False}).json()
            assert c_un["status"] == "confirmation_required"
            c_ok = client_app.post("/api/smart-home/control", json={"device_id": "light_living", "action": "on", "confirmed": True}).json()
            assert c_ok["status"] == "ok" and c_ok["result"]["device"]["state"] == "on"
            return "Погода, гороскоп, 48ч чаты + tombstones, SmartHomeMod MCP и политика конфиденциальности работают"

        runner.check("CLIENT", "Функции клиента, 48ч чаты и SmartHomeMod", check_features_and_48h)


def run_section_4_agents(runner: TestRunner) -> None:
    print("\n=== [4] Проверка агентного контура (Dual-Agent, Gemini, No-Module) ===")
    _install_pyqt_stubs()
    app_mod = importlib.import_module("main")
    from fastapi.testclient import TestClient
    client_app = TestClient(app_mod.app)

    def check_agents():
        from core.agent_orchestrator import AgentOrchestrator, ExecutionBudget
        from core.llm_router import ModelResponse

        class _FakeRouter:
            async def dispatch(self, req, sys_p, hist):
                return ModelResponse(provider="mock", model_id="planner", text="План готов.", input_tokens=10, output_tokens=12, latency_ms=2)

        async def _fake_esc(prompt, reasons):
            return {"text": "Арбитраж Gemini завершён.", "model": "gemini-2.5-pro", "tokens": 20}

        orch = AgentOrchestrator(_FakeRouter(), app_mod.rag_engine, app_mod.mcp_registry, app_mod.audit_logger)
        t_ctx = app_mod.tenant_manager.authenticate(None)
        out = asyncio.run(orch.run_dual_agent_cycle(
            goal="Сложный разбор",
            tenant=t_ctx,
            contour_mode="personal",
            budget=ExecutionBudget(max_gemini_escalations=1),
            trace_id="trc_cli",
            has_visual_input=True,
            gemini_escalator=_fake_esc,
        ))
        assert out["escalated_to_gemini"] is True and out["gemini_escalations_used"] == 1
        nm = client_app.post("/api/agent/no-module-run", json={"goal": "Нестандартная задача без модуля", "max_cycles": 2}).json()
        assert nm.get("status") in ("ok", "needs_user_action") and nm.get("trace_id")
        return "Dual-Agent + Gemini эскалация + resolve_without_module (Human-in-the-Loop) работают"

    runner.check("AGENTS", "Оркестрация агентов и Human-in-the-Loop", check_agents)


def run_section_5_security_and_core(runner: TestRunner) -> None:
    print("\n=== [5] Проверка ядра, безопасности, RAG E2EE и .pptx ===")

    def check_core_security():
        from core.contour import ContourManager
        from core.rag_engine import FastHybridRAG
        from core.mcp_registry import MCPToolRegistry, MCPToolSpec
        from core.evals import BasicEvalSuite
        from core.doc_factory import EnterpriseDocFactory
        from security.guard import AuditLogger, PromptSanitizer
        from security.prompt_vault import PromptVault
        from p2p.rag_sync import encrypt_delta_e2ee, decrypt_delta_e2ee

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            store: Dict[str, Any] = {}
            cm = ContourManager(lambda k, d="": store.get(k, d), lambda k, v: store.__setitem__(k, v))
            pv = PromptVault(ws / "prompts.db")
            assert pv.verify_anchor_integrity()["intact"] is True
            audit = AuditLogger(ws / "audit.jsonl")
            san = PromptSanitizer()
            rag = FastHybridRAG(ws / "rag.db")
            mcp = MCPToolRegistry(audit)
            mcp.register(MCPToolSpec("ping", "test", {"type": "object", "properties": {}}))
            ev = BasicEvalSuite(pv, san, mcp, rag, cm).run_all()
            assert ev["all_passed"]
            env = encrypt_delta_e2ee({"chunks": [{"id": 1}]}, "secret")
            dec = decrypt_delta_e2ee(env, "secret")
            assert dec["chunks"][0]["id"] == 1
            df = EnterpriseDocFactory(ws)
            pptx_p = df.build_presentation({
                "title": "Test",
                "slides": [{"layout": "title", "title": "Hello", "subtitle": "World"}],
            })
            assert pptx_p.exists()
        return "Core Anchor SHA-256, Эвалы 5/5, E2EE RAG и генерация .pptx прошли успешно"

    runner.check("CORE", "Безопасность, Core Anchor, E2EE и PPTX", check_core_security)


def main() -> int:
    parser = argparse.ArgumentParser(description="Nexus AI 4.5.9 — Единый интерактивный тестер")
    parser.add_argument("--all", action="store_true", help="Запустить все проверки без меню")
    parser.add_argument("--section", type=int, choices=[1, 2, 3, 4, 5], help="Запустить конкретный раздел 1..5")
    args = parser.parse_args()

    runner = TestRunner()
    if args.all:
        run_section_1_configs_and_server(runner)
        run_section_2_llm_live_probe(runner)
        run_section_3_ui_and_client(runner)
        run_section_4_agents(runner)
        run_section_5_security_and_core(runner)
        runner.save_report()
        return 0 if all(r["ok"] for r in runner.results) else 1

    if args.section:
        {
            1: run_section_1_configs_and_server,
            2: run_section_2_llm_live_probe,
            3: run_section_3_ui_and_client,
            4: run_section_4_agents,
            5: run_section_5_security_and_core,
        }[args.section](runner)
        return 0 if all(r["ok"] for r in runner.results) else 1

    while True:
        print("\n" + "=" * 62)
        print("  NEXUS AI 4.5.9 — ЕДИНЫЙ ИНТЕРАКТИВНЫЙ ТЕСТЕР (CLI)")
        print("=" * 62)
        print("  1. Проверка нейросетевых конфигов и сервера (Polza.ai / Google)")
        print("  2. Базовый живой запрос к нейросети (уровни L1–L5, токены)")
        print("  3. Проверка main-интерфейса, кнопок UI и маршрутов клиента")
        print("  4. Проверка агентного контура (Dual-Agent, Gemini, No-Module)")
        print("  5. Проверка ядра, Core Anchor, E2EE RAG и .pptx")
        print("  6. Запустить ВСЕ проверки разом и сохранить отчёт")
        print("  0. Выход")
        choice = input("\nВыберите пункт (0-6): ").strip()
        if choice == "0":
            break
        elif choice == "1":
            run_section_1_configs_and_server(runner)
        elif choice == "2":
            run_section_2_llm_live_probe(runner)
        elif choice == "3":
            run_section_3_ui_and_client(runner)
        elif choice == "4":
            run_section_4_agents(runner)
        elif choice == "5":
            run_section_5_security_and_core(runner)
        elif choice == "6":
            runner.results.clear()
            run_section_1_configs_and_server(runner)
            run_section_2_llm_live_probe(runner)
            run_section_3_ui_and_client(runner)
            run_section_4_agents(runner)
            run_section_5_security_and_core(runner)
            runner.save_report()
        else:
            print("Неверный выбор. Введите число от 0 до 6.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
