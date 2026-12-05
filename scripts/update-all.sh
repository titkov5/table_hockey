#!/bin/bash
# Пересобрать все страницы сайта из актуальных данных.
# Запуск из любой папки: ./scripts/update-all.sh
set -e
cd "$(dirname "$0")/.."

SHEET="https://docs.google.com/spreadsheets/d/1dSDgMAZDoGDlB6GFSPkla-OhF6wnR6NUJ7D2bOKh35I/edit#gid=0"

echo "→ квалификация: таблица с фильтром игроков…"
python3 scripts/scorpion_table.py \
  "https://th.sportscorpion.com/rus/tournament/stage/24444/table/" \
  -o stage-24444-table.html --no-open

echo "→ высшая лига: туры и график позиций…"
python3 scripts/scorpion_rounds.py \
  "https://th.sportscorpion.com/rus/tournament/stage/24445/matches/" \
  -o stage-24445-rounds.html --no-open

echo "→ плей-офф: сетка и места…"
python3 scripts/sheet_playoff.py "$SHEET" \
  --title "Кубок Самарской федерации НХ — Плей-офф" \
  -o playoff.html --no-open

echo "→ аналитика плей-офф…"
python3 scripts/playoff_analytics.py "$SHEET" \
  --title "Кубок Самарской федерации НХ — аналитика плей-офф" \
  -o playoff-analytics.html --no-open

echo "→ аналитика квалификации…"
python3 scripts/qualification_analytics.py --stage 24444 \
  --title "Кубок Самарской федерации НХ — аналитика квалификации" \
  -o qualification-analytics.html --no-open

echo "→ аналитика первой лиги…"
python3 scripts/qualification_analytics.py --stage 24446 \
  --title "Кубок Самарской федерации НХ — аналитика Первой лиги" \
  --no-split --leagues 24444,24445 \
  -o pervaya-liga-analytics.html --no-open

echo "→ альтернативное расписание столов (квалификация)…"
python3 scripts/alt_schedule.py "https://th.sportscorpion.com/rus/tournament/stage/24444/matches/" \
  --title "Кубок Самарской федерации НХ — Квалификация" \
  --iters 100000 --seed 7 --no-open -o alt-schedule-24444.html

echo "→ сводка по лигам…"
python3 scripts/leagues_summary.py --no-open

echo "✓ Все страницы пересобраны."
git status --short
