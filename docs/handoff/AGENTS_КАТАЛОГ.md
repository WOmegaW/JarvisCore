# Каталог: кого звать (агенты и навыки ECC)

Источник — ECC v2.2.3 (плагин `ecc@ecc`). Агент работает в своём контексте: читает файлы
сам, в основную сессию возвращает только отчёт — это экономит токены. Навык — это подсказка,
которую я подгружаю в работу. Правило для Claude: **цель ясна → сразу звать нужного из этого
списка, не изобретать с нуля.**

## 1. Код — наш стек (Python, Flask, aiogram, SQLite, один HTML-файл)

| Задача | Кого звать |
|---|---|
| План новой функции | `planner`, для крупной — `architect`, `code-architect` |
| Разобраться, как устроено | `code-explorer` |
| Писать с тестами | `tdd-guide` |
| Проверка кода Python | `python-reviewer` |
| Проверка любого кода перед коммитом | `code-reviewer`, `commit-reviewer` |
| Безопасность (initData, секреты, деплой) | `security-reviewer` |
| Проглоченные ошибки, плохие запасные пути | `silent-failure-hunter` |
| Качество тестов | `pr-test-analyzer`, `e2e-runner` (браузерные тесты) |
| База и миграции | `database-reviewer` (заточен под PostgreSQL, для SQLite — только общие советы) |
| Тормоза | `performance-optimizer` |
| Чистка кода | `refactor-cleaner`, `code-simplifier` |
| Документация | `doc-updater`, `docs-lookup` |
| Ошибка сборки | `build-error-resolver` (TypeScript), `react-build-resolver` |
| Если появятся другие языки | `typescript-`, `react-`, `vue-`, `go-`, `rust-`, `java-`, `kotlin-`, `swift-reviewer` и т. д. |

Не относятся к проекту, не звать: `healthcare-`, `mle-`, `rag-pipeline-`, `network-*`,
`homelab-architect`, `bengali-`, `harmonyos-`, `gdscript-`, `cpp-`, `csharp-`, `flutter-`,
`fsharp-`, `php-`, `ruby-`, `django-`, `fastapi-`.

## 2. Визуал, дизайн, анимация, интерактив, motion для сайтов

**Агентов по этому в ECC нет — только навыки** (честно). Звать через Skill:

| Задача | Навык / агент |
|---|---|
| Общий вид, «чтобы выглядело дорого, не шаблонно» | `frontend-design-direction`, а из Claude Code — `frontend-design:frontend-design` |
| Цвета, шрифты, отступы, единый стиль | `design-system` (вынимает токены из кода, проверяет единообразие) |
| Анимации: основа (пружины, скорость, доступность) | `motion-foundations` |
| Готовые анимации: кнопки, окна, появление списком, переходы, прокрутка | `motion-patterns` |
| Сложные: перетаскивание, жесты, анимация текста, рисование SVG | `motion-advanced` |
| Шаблоны интерфейса, производительность отрисовки | `frontend-patterns` |
| Доступность (крупный текст, клавиатура, читалки) | агент `a11y-architect`, навык `frontend-a11y` |
| Макет с живым редактированием в браузере | `ui-canvas` (команда `/ui-canvas`) |
| Интерфейс и дизайн «с нуля до готового» несколькими агентами | `gan-planner` → `gan-generator` → `gan-evaluator` (команды `/gan-design`, `/gan-build`) |
| Проверка глазами в браузере | `e2e-runner` (Playwright), навык `ui-demo` — запись видео работы |
| Презентации с анимацией | `frontend-slides` |
| Видео и моушн-ролики | `remotion-video-creation` (в нём есть 3D), `manim-video`, `video-editing` |
| 3D-модели: персонажи, скелеты, позы | `blender-motion-state-inspection` (проверка в Blender), `tasteforge-video` (поиск и подбор 3D-ассетов) |

### Установлено дополнительно (2026-12-04, проверено антивирусом и вручную; источники — `.claude/skills/_ИСТОЧНИКИ/ИСТОЧНИКИ.md`)
| Задача | Навык |
|---|---|
| 3D на сайте: сцена, камера, свет, материалы | `threejs-fundamentals`, `threejs-geometry`, `threejs-materials`, `threejs-lighting`, `threejs-textures` |
| 3D: анимация, модели, мышь, шейдеры, эффекты | `threejs-animation`, `threejs-loaders`, `threejs-asset-pipeline`, `threejs-interaction`, `threejs-shaders`, `threejs-postprocessing` |
| 3D: скорость и React | `threejs-performance`, `threejs-react-three-fiber`, `threejs-webgl`, `web3d-integration-patterns` |
| Анимация при прокрутке | `gsap-scrolltrigger` |
| Лёгкие 3D-фоны и эффекты (без тяжёлого three.js) | `lightweight-3d-effects` |
| Дизайн «дорого, не шаблонно», детали взаимодействия | `design-taste-frontend`, `emil-design-eng`, `modern-web-design` |
| Принципы анимации (Disney) для сайтов | `web-motion-design` |

### Чего в ECC нет (честно) — 3D на сайте теперь закрыт навыками выше
- **Нет навыка по 3D на сайте** (three.js, WebGL, шейдеры). Если понадобится, подберу отдельно
  (`SearchSkills` / `SearchMcpRegistry`) или напишу вручную.
- **Motion-навыки рассчитаны на React/Next.js** (`motion/react`). У нас один файл
  `webapp/index.html` без сборки. Принципы (скорость, пружины, доступность) переносятся,
  но готовый код надо переписывать на чистый CSS/JS. Если делать большой анимационный сайт,
  разумнее вынести его в отдельный React-проект.

## 3. Как это экономит токены
- Тяжёлые чтения и проверки — агентам: файлы читают они, ко мне приходит короткий отчёт.
- Независимые проверки (код, безопасность, тесты) запускать параллельно, одним ходом.
- Навык подгружать только по делу, не всё сразу.
- Вам: чтобы вызвать самому, напишите в чате `/agents` (список) или назовите агента
  («проверь `security-reviewer`'ом»).
