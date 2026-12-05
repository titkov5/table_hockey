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
