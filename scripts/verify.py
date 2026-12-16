"""
Комплексный скрипт проверки Nexus AI 4.5.9 (scripts/verify.py):
1. Синтаксис всех .py файлов (py_compile)
2. Импорты всех модулей (core, security, agents, p2p)
3. Целостность Core Anchor SHA-256 + адаптация/откат Dynamic Task Prompt (включая study_explore / study_memorize)
4. Базовые эвалы (BasicEvalSuite)
5. Пинг-проба (EndpointLatencyProber) + маршрутизация fast_chat
6. Таймеры/напоминания (ReminderManager), регулярные агенты (ScheduledAgentsManager), LifestyleService
7. E2EE шифрование/дешифрование RAG-дельт
8. Генерация тестовой презентации .pptx (все 6 макетов + графики)
"""

import asyncio
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "nexus_app"
SRV_DIR = ROOT / "nexus_server"

if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


def check_syntax() -> None:
    py_files = []
    for base in (APP_DIR, SRV_DIR, ROOT / "run_local.py", Path(__file__)):
        if base.is_file():
            py_files.append(base)
        else:
            for root, _, files in os.walk(base):
                for fn in files:
                    if fn.endswith(".py"):
                        py_files.append(Path(root) / fn)
    for pf in sorted(py_files):
        res = subprocess.run([sys.executable, "-m", "py_compile", str(pf)], capture_output=True, text=True)
        assert res.returncode == 0, f"Ошибка синтаксиса в {pf}:\n{res.stderr}"
    print(f"[OK] 1. Синтаксис ({len(py_files)} Python-файлов)")


def check_all_subsystems() -> None:
    from core.contour import ContourManager
    from core.request_cache import RequestCache, DeepSeekBudgetGuard
    from core.rag_engine import FastHybridRAG
    from core.mcp_registry import MCPToolRegistry, MCPToolSpec
    from core.evals import BasicEvalSuite
    from core.latency_probe import EndpointLatencyProber
    from core.llm_router import SemanticModelRouter, RouteRequest, ModelResponse
    from core.doc_factory import EnterpriseDocFactory
    from core.agent_orchestrator import AgentOrchestrator
    from core.reminders import ReminderManager
    from core.lifestyle import LifestyleService
    from core.scheduled_agents import ScheduledAgentsManager
    from core.tenants import TenantManager
    from security.guard import AuditLogger, PromptSanitizer
    from security.prompt_vault import PromptVault
    from p2p.rag_sync import encrypt_delta_e2ee, decrypt_delta_e2ee

    print("[OK] 2. Импорты всех модулей 4.5.9 успешны")

    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        store = {}
        get_s = lambda k, d="": store.get(k, d)
        set_s = lambda k, v: store.__setitem__(k, v)

        cm = ContourManager(get_s, set_s)
        cm.set_mode("combo")
        assert cm.get_mode() == "combo"

        # 3. Core Anchor & Dynamic Task Prompt (study_explore / study_memorize)
        pv = PromptVault(ws / "prompts.db")
        assert pv.verify_anchor_integrity()["intact"] is True
        assert "ИЗУЧИТЬ" in pv.get_active_task_prompt("study_explore")["content"]
        assert "ВЫУЧИТЬ" in pv.get_active_task_prompt("study_memorize")["content"]
        ad = pv.adapt_task_prompt("fast_chat", "Отвечай кратко в 2 предложениях.", "Тест", "model")
        assert ad["version_num"] == 2
        assert pv.rollback_version("fast_chat")["active_version"] == 1
        print("[OK] 3. Core Anchor SHA-256 + версионирование/откат промптов")

        # 4. Evals
        audit = AuditLogger(ws / "audit.jsonl")
        san = PromptSanitizer()
        rag = FastHybridRAG(ws / "rag.db")
        mcp = MCPToolRegistry(audit)
        mcp.register(MCPToolSpec("ping", "test", {"type": "object", "properties": {}}))
        evals = BasicEvalSuite(pv, san, mcp, rag, cm).run_all()
        assert evals["all_passed"], f"Эвалы провалены: {evals}"
        print(f"[OK] 4. Базовые эвалы ({evals['passed']}/{evals['total']} пройдено)")

        # 5. Пинг-проба + fast_chat роутинг
        prober = EndpointLatencyProber()
        ranked = prober.probe_all({"local_srv": "http://127.0.0.1:8001", "cloud": "https://api.deepseek.com:443"})
        assert len(ranked) == 2

        class _FastMock:
            name = "fast_mock"
            def health(self): return {}
            async def generate(self, req, s, h, m=()):
                return ModelResponse(text="Быстро", provider="fast_mock", model_id="m-fast", input_tokens=4, output_tokens=3, latency_ms=2)

        router = SemanticModelRouter(latency_prober=prober, endpoint_urls={"fast_mock": "http://127.0.0.1:8001"})
        router.register(_FastMock(), cost_per_1m=0.1, capabilities={"text"})
        resp = asyncio.run(router.dispatch(RouteRequest(prompt="Привет", task_type="fast_chat"), "", []))
        assert resp.provider == "fast_mock"
        print("[OK] 5. Пинг-проба и fast_chat маршрутизация")

        # 6. Таймеры, LifestyleService, Регулярные агенты
        rm = ReminderManager(ws / "reminders.db")
        item = rm.create("timer", "Проверить отчёт", minutes_from_now=10)
        assert len(rm.list_all()) == 1
        rm.dismiss(item["id"])

        ls = LifestyleService(get_s, set_s, rm)
        ls.save_preferences(city="Москва", horoscope_enabled=True, birth_date="1995-05-15")
        assert ls.get_preferences()["horoscope_enabled"] is True

        tm = TenantManager(ws)
        orch = AgentOrchestrator(router, rag, mcp, audit)
        sa = ScheduledAgentsManager(ws / "sched.db", orch, tm, cm)
        job = sa.create_job("Дайджест", "Сделай короткую сводку", interval_minutes=30)
        assert len(sa.list_jobs()["jobs"]) == 1 and job["id"] > 0
        print("[OK] 6. Таймеры/напоминания, LifestyleService и Регулярные агенты")

        # 7. E2EE RAG delta
        cipher = encrypt_delta_e2ee({"count": 1, "chunks": [{"source": "doc.md", "content": "ok"}]}, "k")
        assert decrypt_delta_e2ee(cipher, "k")["count"] == 1
        print("[OK] 7. E2EE шифрование/дешифрование RAG-дельт")

        # 8. Генерация тестового .pptx
        from pptx import Presentation
        factory = EnterpriseDocFactory(ws / "out")
        pptx_path = factory.build_presentation({
            "title": "Nexus AI 4.5.9 Demo",
            "subtitle": "Дизайн-система и проверка макетов",
            "theme": "dark",
            "slides": [
                {"layout": "kpi_cards", "title": "Метрики", "cards": [{"label": "SLA", "value": "99.9%", "accent": "emerald"}], "chart_labels": ["Q1", "Q2"], "chart_values": [10, 20]},
                {"layout": "two_columns", "title": "Сравнение", "left_bullets": ["Личный"], "right_bullets": ["Компания"]},
                {"layout": "table", "title": "Модели", "table_columns": ["Модель", "Роль"], "table_rows": [["DeepSeek", "Fast"]]},
                {"layout": "timeline", "title": "План", "bullets": ["Этап 1", "Этап 2", "Этап 3"]},
                {"layout": "bullets_summary", "title": "Итоги", "bullets": ["Готово"]},
            ],
        })
        assert pptx_path.exists()
        prs = Presentation(str(pptx_path))
        assert len(prs.slides) == 6
        print(f"[OK] 8. Тестовый .pptx сгенерирован и проверен ({len(prs.slides)} слайдов)")

        # 9. Двухагентный цикл (Planner + Critic) + эскалация к Gemini при визуальной задаче / ошибке
        from core.llm_router import ModelResponse
        from core.agent_orchestrator import ExecutionBudget

        class _MockRouter:
            async def dispatch(self, req, sys_p, hist):
                return ModelResponse(provider="mock", model="planner-fast", text="Черновик решения готов.", input_tokens=10, output_tokens=15)

        orch_dual = AgentOrchestrator(_MockRouter(), rag, mcp, audit)
        t_ctx = tm.authenticate(None)
        esc_calls = []

        async def _mock_gemini_esc(arb_prompt, reasons):
            esc_calls.append(reasons)
            return {"text": "Проверено арбитром Gemini.", "model": "gemini-3.8-pro", "tokens": 42}

        dual_out = asyncio.run(orch_dual.run_dual_agent_cycle(
            goal="Проанализируй прикреплённый скриншот ошибки",
            tenant=t_ctx,
            contour_mode="personal",
            budget=ExecutionBudget(max_steps=6, max_tokens=20000, max_gemini_escalations=1),
            trace_id="trc_verify_dual",
            has_visual_input=True,
            gemini_escalator=_mock_gemini_esc,
        ))
        assert dual_out["escalated_to_gemini"] is True
        assert "visual_analysis" in dual_out["escalation_reasons"]
        assert dual_out["gemini_escalations_used"] == 1
        assert orch_dual.get_escalation_stats()["gemini_calls"] == 1
        print("[OK] 9. Двухагентный цикл + контролируемая эскалация к Gemini проверены")

        # 10. Фильтры брифинга (домены/поддомены), скрытие отключённого гороскопа, routine/adhoc агенты, самопроверка таблиц и PRIVACY_POLICY.txt
        ls.save_preferences(horoscope_enabled=False, briefing_blocked_domains="meduza.io")
        assert ls.get_morning_briefing()["horoscope"] is None
        filtered_news = ls.filter_news_items([
            {"title": "Новость 1", "url": "https://meduza.io/news/1"},
            {"title": "Новость 2", "url": "https://sub.meduza.io/news/2"},
            {"title": "Google AI", "url": "https://blog.google/technology/ai/"},
        ])
        assert len(filtered_news) == 1 and "blog.google" in filtered_news[0]["url"]

        adhoc_job = sa.create_job("Сложный аудит", "Проверь отчёт", interval_minutes=1440, agent_type="adhoc")
        assert len(sa.list_jobs(agent_type="adhoc")["jobs"]) == 1 and adhoc_job["agent_type"] == "adhoc"

        from core.analytics_engine import DynamicAnalyticsEngine
        ver = DynamicAnalyticsEngine.verify_analytics_table(["Отдел", "Сумма"], [["А", "100"], ["Б", "200"]])
        assert ver["ok"] is True and ver["numeric_totals"]["Сумма"] == 300.0
        assert Path("PRIVACY_POLICY.txt").exists()
        print("[OK] 10. Фильтры брифинга, скрытие гороскопа, routine/adhoc агенты, самопроверка таблиц и PRIVACY_POLICY.txt")


if __name__ == "__main__":
    check_syntax()
    check_all_subsystems()
    print("\nВСЕ ПРОВЕРКИ NEXUS AI 4.5.9 УСПЕШНО ПРОЙДЕНЫ!")
