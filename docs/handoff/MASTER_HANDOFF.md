# MASTER HANDOFF — MixAlmacén

Главная передача дел между сессиями Claude. Держать короткой и правдивой: только текущее
состояние. История — в `sessions/`. Обновлять в конце каждой сессии.

## Состояние на 2026-12-04

- Бот @mixalmacen_bot + мини-приложение работают на PythonAnywhere (подробности — `CLAUDE.md`).
- Последние функции: каталог всех товаров, одна карточка на штрихкод с партиями.
- Serverless (`miniapp/`) готов, но бот всё ещё в листе ожидания Telegram Serverless.
- Установлен набор **ECC** (everything-claude-code v2.2.3): плагин `ecc@ecc` подключается из
  `.claude/settings.json` в каждой сессии, правила — `.claude/rules/ecc/` (common, python, web).
- Установлено 21 стороннее дизайн-3D-motion-навыков в `.claude/skills/` (источники и проверка — `_ИСТОЧНИКИ/ИСТОЧНИКИ.md`).
- Облачная среда **JarvisCore** (личная): открыт `speech.platform.bing.com` для озвучки `edge-tts` и `database.clamav.net` для антивируса ClamAV (в новой сессии: `apt-get update && apt-get install -y clamav`, затем `freshclam --user=root --datadir=/tmp/clamdb`, скан — `clamscan --database=/tmp/clamdb -r -i папка`). Перед установкой любых чужих навыков — скан + просмотр.

## Открытые вопросы / ждём владельца

- Что делаем: красивее мини-приложение магазина или отдельный сайт (с 3D/motion)? Ответа ещё нет.
- Подключить компьютер владельца (Claude Desktop → Settings → Claude Code → Remote Control),
  если нужно действовать в его Telegram. Пока не подключён.
- Доступ к Telegram Serverless — ждём.

## Цель → лучшие агенты ECC

**Полный каталог (код + визуал/анимация/3D/motion): `docs/handoff/AGENTS_КАТАЛОГ.md`.** Читать
первым и сразу звать нужных, не работать «в одиночку» там, где есть готовый агент.

| Цель | Агенты / навыки |
|---|---|
| Новая функция бота или приложения | `planner` → `tdd-guide` → `python-reviewer` / `code-reviewer` |
| Ошибка, упавший тест | `silent-failure-hunter`, `pr-test-analyzer`, `build-error-resolver` |
| Мини-приложение (`webapp/index.html`) | `a11y-architect`, `performance-optimizer`, `e2e-runner` |
| База, миграции | `database-reviewer` |
| Безопасность (initData, секреты, деплой) | `security-reviewer` |
| Наведение порядка в коде | `refactor-cleaner`, `code-simplifier` |
| Документация, CLAUDE.md | `doc-updater` |
| Большая задача на несколько шагов | `architect`, `chief-of-staff`, навык `team-builder` |

Агентов нет в таблице под новую цель — посмотреть полный список (`/agents`) и дописать строку.

## Подсказки голосом (edge-tts)

- Русский мужской `ru-RU-DmitryNeural` часть фраз не озвучивает (NoAudioReceived) —
  тогда `en-US-AndrewMultilingualNeural` (мужской, многоязычный).
- Запуск: `SSL_CERT_FILE=/root/.ccr/ca-bundle.crt edge-tts --proxy "$HTTPS_PROXY" --voice … --text … --write-media файл.mp3`.
