---
name: blender_mcp
description: Интеграция с Blender через MCP-реестр (проверка готовности, инспекция .blend, запуск bpy-скриптов с авторазбором ошибок).
version: "1.0"
tags: [3d, blender, mcp, cad]
---

# Инструкция для Blender MCP

1. Перед любым 3D-действием вызывай `blender.check_ready`, чтобы убедиться, что Blender CLI или MCP-мост доступны (при отсутствии возвращается `needs_deps` или `degraded`).
2. Для фоновых операций используй `bpy.data` вместо зависимых от UI-контекста операторов `bpy.ops`.
3. Всегда проверяй пути к `.blend` файлам через `PathAndRoleGuard` и не передавай системные каталоги.
