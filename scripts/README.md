# Скрипты генерации страниц

Все страницы сайта — статические HTML с встроенными данными. Скрипты
пересобирают их из sportscorpion.com и Google-таблицы плей-офф.

Требования: Python 3, сторонних библиотек не нужно (xlsx читается
стандартными средствами). Нужен доступ в интернет на момент генерации.

## Быстрое обновление всего сайта

```bash
./scripts/update-all.sh
```

Скрипт пересоберёт все пять страниц и покажет изменения (`git status`).
Дальше — закоммитить и запушить:

```bash
git add -A && git commit -m "Обновить данные" && git push
```

## Скрипты по отдельности

| Скрипт | Что делает | Пример |
|---|---|---|
| `scorpion_table.py` | Таблица с фильтром игроков (круговая система) | `python3 scripts/scorpion_table.py "…/stage/24444/table/" -o stage-24444-table.html` |
| `scorpion_rounds.py` | Таблица по турам + график позиций | `python3 scripts/scorpion_rounds.py "…/stage/24445/matches/" -o stage-24445-rounds.html` |
| `sheet_playoff.py` | Плей-офф из Google-таблицы: сетка и места | `python3 scripts/sheet_playoff.py "<ссылка>" --title "…" -o playoff.html` |
| `playoff_analytics.py` | Аналитика плей-офф (нужны `sheet_playoff.py` и `scorpion_table.py`) | `python3 scripts/playoff_analytics.py "<ссылка>" -o playoff-analytics.html` |
| `qualification_analytics.py` | Аналитика кругового этапа (квалификация, лига). Нужны `scorpion_table.py` и `scorpion_rounds.py` | `--stage 24444 -o qualification-analytics.html`; для лиги: `--stage 24446 --no-split --leagues 24444,24445 -o pervaya-liga-analytics.html` |
| `leagues_summary.py` | Сводная страница по всем этапам: результативность, разницы, распределения, лидеры. Читает уже сгенерированные страницы | `python3 scripts/leagues_summary.py` |
| `stage3_playoff.py` | Плей-офф этапов: сетки, серии и счета со страниц Scorpion (параметры `--stages`, `--back-href` и др.) | `python3 scripts/stage3_playoff.py` |
| `race_dashboard.py` | Отдельный дашборд «Гонка по турам»: места и очки после каждого тура по группам | `python3 scripts/race_dashboard.py --stage 24610 -o stage-24610-race.html` |
| `progress_dashboard.py` | «Прогресс игроков»: победы и разница шайб по этапам, дивизионы, места, игра, плей-офф, динамика (турниры в Самаре, 2026) | `python3 scripts/progress_dashboard.py` |
| `alt_schedule.py` | Альтернативное расписание столов: пары из Scorpion сохраняются, номера столов перераспределяются оптимизацией (+1, отдых на торце, баланс по столам/сторонам) | `python3 scripts/alt_schedule.py <URL> -o alt-schedule.html` |

Общие флаги: `-o файл.html`, `--no-open`, `--from-file страница.html`
(разобрать сохранённую страницу вместо скачивания).

## Полезные флаги

- `scorpion_table.py` — `--from-file` при блокировке сайта; определяет
  несколько групп автоматически.
- `scorpion_rounds.py` — `--from-file`.
- `sheet_playoff.py` — `--file playoff.xlsx` (локальная таблица),
  `--title "…"`.
- `playoff_analytics.py` — `--regular высш=24445 --regular перв=24446`
  (этапы регулярки для сравнения), `--no-regular`.
- `qualification_analytics.py` — `--stage 24444`, `--top 8` (сколько
  верхних мест идёт в Высшую лигу), `--leagues` (этапы для сравнения),
  `--no-split` (не показывать разделение на лиги — для страниц самих лиг),
  `--file страница.html`.

## Альтернативное расписание столов

`alt_schedule.py` берёт пары по турам из страницы «Расписание и результаты»
(или локальный файл/JSON), сохраняет их и перераспределяет номера столов:

- приоритет — шаг +1 к соседнему столу; на последнем столе (7) — «отдых»
  (остаться на тур), затем переход на 1;
- штрафы за « стоял на месте», прыжки, повтор «стол+сторона» и неравномерность
  по столам;
- выход — HTML-расписание + CSV (тур, стол (факт), стол (новый), пара, счёт);
- жёсткая проверка: все игры из Scorpion должны присутствовать — те же пары,
  счёт и порядок игроков; при расхождении скрипт завершается с ошибкой.

Внимание: полностью «каждый тур +1» математически невозможно при фиксированных
парах — соперники меняются, и два игрока не могут одновременно прийти с разных
столов на один. Инструмент минимизирует отклонения, а не гарантирует идеал.

Запуск: `python3 scripts/alt_schedule.py <URL> -o alt-schedule.html`
(параметры `--iters`, `--seed`, `--title`, `--file`, `--json`, `--group`).

Если в квалификации несколько групп: `--list-groups` покажет их, а
`--group N` (или `--group «часть названия»`) выберет нужную — для каждой
группы генерируется отдельная страница.

Пример для нового этапа (когда появится расписание):

```
python3 scripts/alt_schedule.py \
  "https://th.sportscorpion.com/rus/tournament/stage/24566/matches/" \
  --title "3 этап Чемпионата Куйбышева 26/27 — Квалификация" \
  --group 1 -o alt-schedule-24566.html
```

Затем PDF (Chrome) — как описано ниже.

Страница умеет печататься (кнопка «Печать», печатные стили) и даёт скачать CSV.
PDF собирается из готового HTML через Chrome:
`"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new
--no-pdf-header-footer --print-to-pdf=alt-schedule.pdf file:///путь/alt-schedule.html`.

## Новый турнир

Когда у нового турнира появится расписание, страницы этапа собираются теми же
скриптами по номеру этапа (например, `--stage <id>` или ссылке на `/matches/`),
после чего ссылки на них добавляются в `etap-3.html` и на главную. Заголовок
турнира можно взять со страницы `/rus/tournament/id/<id>/` даже до появления
расписания.

## Если сеть недоступна

Скачайте нужную страницу в браузере (Cmd+S) и передайте её через
`--from-file`. Для Google-таблицы можно скачать xlsx (Файл → Скачать →
Microsoft Excel) и использовать `--file`.
