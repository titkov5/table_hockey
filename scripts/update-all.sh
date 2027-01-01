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

CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
if [ -x "$CHROME" ]; then
  echo "→ PDF расписания…"
  "$CHROME" --headless=new --disable-gpu --no-sandbox --no-pdf-header-footer \
    --user-data-dir=/tmp/dsh-chrome-schedule-pdf \
    --print-to-pdf="$(pwd)/alt-schedule-24444.pdf" \
    "file://$(pwd)/alt-schedule-24444.html" >/dev/null 2>&1 || true
fi

echo "→ 3 этап: таблица квалификации…"
python3 scripts/scorpion_table.py "https://th.sportscorpion.com/rus/tournament/stage/24566/table/" \
  -o etap3-qual-table.html --no-open

echo "→ 3 этап: аналитика квалификации…"
python3 scripts/qualification_analytics.py --stage 24566 \
  --title "3 этап Чемпионата Куйбышева 26/27 — аналитика квалификации" \
  --top 8 --tables --no-bt --no-board --no-split --no-compare --summary-bottom --swap-map-tour \
  --leagues 24583,24584 --no-open -o etap3-qual-analytics.html

echo "→ 3 этап: аналитика Высшей лиги…"
python3 scripts/qualification_analytics.py --stage 24583 \
  --title "3 этап Чемпионата Куйбышева 26/27 — аналитика Высшей лиги" \
  --no-split --no-bt --no-board --no-compare --tables --summary-bottom --swap-map-tour \
  --carried-from 24566 --league-table --leagues 24566,24584 --no-open -o etap3-vyshaya.html

echo "→ 3 этап: аналитика Первой лиги…"
python3 scripts/qualification_analytics.py --stage 24584 \
  --title "3 этап Чемпионата Куйбышева 26/27 — аналитика Первой лиги" \
  --no-split --no-bt --no-board --no-compare --tables --summary-bottom --swap-map-tour \
  --carried-from 24566 --league-table --leagues 24566,24583 --no-open -o etap3-pervaya.html

echo "→ 3 этап: плей-офф…"
python3 scripts/stage3_playoff.py --no-open

# ссылки «назад» на страницах этапа ведут в его хаб
for f in etap3-qual-table.html etap3-qual-analytics.html etap3-vyshaya.html etap3-pervaya.html etap3-playoff.html; do
  sed -i '' 's|href="kubok.html"|href="etap-3.html"|g; s|← Все страницы|← Этап 3|g' "$f"
done

echo "→ Чемпионат Самары 25/26, 3 этап: Круг Старт…"
python3 scripts/qualification_analytics.py --stage 22715 \
  --title "Чемпионат Самары 25/26, 3 этап — Круг Старт" \
  --no-split --no-bt --no-board --no-compare --tables --summary-bottom --swap-map-tour \
  --leagues 22819 --no-open -o tournament-7805-start.html

echo "→ Чемпионат Самары 25/26, 3 этап: Круг Про…"
python3 scripts/qualification_analytics.py --stage 22819 \
  --title "Чемпионат Самары 25/26, 3 этап — Круг Про" \
  --no-split --no-bt --no-board --no-compare --tables --summary-bottom --swap-map-tour \
  --leagues 22715 --no-open -o tournament-7805-pro.html

echo "→ Чемпионат Самары 25/26, 3 этап: плей-офф…"
python3 scripts/stage3_playoff.py --stages "22821=Плейофф Старт,22823=Плейофф Про" \
  --title "Чемпионат Самары 25/26, 3 этап — плей-офф" --heading "Плей-офф" \
  --kicker "Чемпионат Самары 25/26 · 3 этап" \
  --lead "Две сетки: Плейофф Старт и Плейофф Про. Полуфиналы, матчи за 3-е место и финалы — с сериями и итоговыми счетами." \
  --back-href "tournament-7805.html" --back-text "← Турнир" \
  -o tournament-7805-playoff.html --no-open

for f in tournament-7805-start.html tournament-7805-pro.html; do
  sed -i '' 's|href="kubok.html"|href="tournament-7805.html"|g; s|← Все страницы|← Турнир|g' "$f"
done

echo "→ 5 этап Чемпионата Самары 25/26: круг…"
python3 scripts/qualification_analytics.py --stage 23185 \
  --title "5 этап Чемпионата Самары 25/26 — Круг" \
  --no-split --no-bt --no-board --no-compare --tables --summary-bottom --swap-map-tour \
  --leagues 23185 --no-open -o tournament-7915-round.html

echo "→ 5 этап Чемпионата Самары 25/26: плей-офф…"
python3 scripts/stage3_playoff.py \
  --stages "23188=Верхний плей-офф,23189=Нижний плей-офф,23194=Финал нижнего плей-офф" \
  --title "5 этап Чемпионата Самары 25/26 — плей-офф" --heading "Плей-офф" \
  --kicker "Чемпионат Самары 25/26 · 5 этап" \
  --lead "Три сетки: Верхний плей-офф, Нижний плей-офф и отдельный Финал нижнего плей-офф. Полуфиналы, матчи за 3-е место и финалы — с сериями и итоговыми счетами." \
  --back-href "tournament-7915.html" --back-text "← Турнир" \
  -o tournament-7915-playoff.html --no-open

sed -i '' 's|href="kubok.html"|href="tournament-7915.html"|g; s|← Все страницы|← Турнир|g' tournament-7915-round.html

echo "→ сводка по лигам…"
python3 scripts/leagues_summary.py --no-open

echo "✓ Все страницы пересобраны."
git status --short
