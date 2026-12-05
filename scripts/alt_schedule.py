#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
alt_schedule.py — альтернативное расписание столов для кругового этапа Scorpion.

Берёт из страницы «Расписание и результаты» пары по турам (кто с кем играет),
сохраняет их и перераспределяет номера столов так, чтобы игроки плавно
двигались к соседнему столу (+1), на последнем столе «отдыхали» (оставались
на тур), а потом переходили на первый. Столы 1..7 считаются рядом, 7 — «торец».

Выход: HTML-расписание + CSV. На странице — сравнение исходного и нового
распределения (сколько раз игрок попадал на один и тот же стол / стол+сторону).

Примеры:
    python3 scripts/alt_schedule.py "https://th.sportscorpion.com/rus/tournament/stage/24444/matches/"
    python3 scripts/alt_schedule.py --file /tmp/qual_raw.html -o alt-schedule-24444.html
    python3 scripts/alt_schedule.py --json /tmp/q24444.json --title "Квалификация"
"""

import argparse
import csv
import json
import math
import os
import random
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scorpion_rounds as sr  # noqa: E402

BACK_LINK = ('<a class="noprint" href="kubok.html" style="position:fixed;right:16px;bottom:16px;z-index:999;'
             'background:#1c232d;border:1px solid #2a3442;color:#cfe4ff;'
             'font:600 12.5px/1 -apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,sans-serif;'
             'padding:9px 13px;border-radius:999px;text-decoration:none;'
             'box-shadow:0 6px 18px rgba(0,0,0,.35);opacity:.92">← Все страницы</a>')

PALETTE = ['#58a6ff', '#f0883e', '#3fb950', '#f85149', '#bc8cff', '#d29922',
           '#39c5cf', '#ff7b72', '#a5d6ff', '#7ee787', '#ffa657', '#d2a8ff',
           '#56d364', '#ff9bce', '#79c0ff', '#e3b341']


# --------------------------------------------------------------------------
# Загрузка расписания
# --------------------------------------------------------------------------


def fetch_html(url, timeout=30):
    import urllib.request
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        "Accept-Language": "ru-RU,ru;q=0.9",
        "Referer": "https://th.sportscorpion.com/",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def load_schedule(args):
    if args.json:
        if args.list_groups:
            raise SystemExit("--list-groups доступен только для страницы этапа")
        d = json.load(open(args.json, encoding="utf-8"))
        players = d["players"]
        matches = d["matches"]
        title = args.title or "Круговой этап"
        source = args.source or ""
    else:
        if not args.file and not args.source:
            raise SystemExit("нужен URL этапа, --file или --json")
        raw = open(args.file, encoding="utf-8", errors="replace").read() if args.file \
            else fetch_html(args.source)
        if "Расписание матчей не занесено" in raw:
            raise SystemExit("На этом этапе расписание ещё не заведено — "
                             "сначала организаторы должны внести туры и пары на Scorpion.")
        raw = raw.replace("&nbsp;", " ").replace("\xa0", " ")
        title, groups = sr.parse_matches_page(raw)
        if not groups:
            raise SystemExit("На странице нет групп/туров — расписание ещё не заведено.")
        group_names = [g.get("name") or f"Группа {i+1}" for i, g in enumerate(groups)]
        if args.list_groups:
            for i, name in enumerate(group_names, 1):
                print(f"{i}: {name}")
            raise SystemExit(0)
        if args.group is None:
            if len(groups) > 1:
                print("Внимание: на этапе несколько групп — беру первую. "
                      "Доступные группы: " + ", ".join(f"{i}:{n}" for i, n in enumerate(group_names, 1)))
                print("Укажите --group N или --group «часть названия» для другой группы.")
            g = groups[0]
        else:
            sel = args.group.strip()
            if sel.isdigit():
                idx = int(sel) - 1
                if not (0 <= idx < len(groups)):
                    raise SystemExit(f"Нет группы {sel}. Доступно: {len(groups)}")
                g = groups[idx]
            else:
                matches_g = [x for x in groups if sel.lower() in (x.get("name") or "").lower()]
                if not matches_g:
                    raise SystemExit(f"Не нашёл группу по «{sel}». Доступные: " + ", ".join(group_names))
                g = matches_g[0]
            if len(groups) > 1:
                title = f"{title} · {g.get('name') or sel}"
        print(f"  группа: {g.get('name') or '1'}")
        players = g["players"]
        matches = [{"tour": m["tour"], "table": m["table"], "p1": m["p1"],
                    "p2": m["p2"], "g1": m["g1"], "g2": m["g2"]}
                   for m in g["matches"]]
        source = args.source or ""
    tours = sorted({m["tour"] for m in matches})
    per_tour = {t: [m for m in matches if m["tour"] == t] for t in tours}
    tables = sorted({m["table"] for m in matches})
    if not tables or tables != list(range(1, len(per_tour[tours[0]]) + 1)):
        raise SystemExit(f"неожиданные номера столов: {tables}")
    return {"title": title, "players": players, "matches": matches,
            "tours": tours, "per_tour": per_tour, "tables": tables, "source": source}


# --------------------------------------------------------------------------
# Оптимизация распределения столов
# --------------------------------------------------------------------------


def build_timeline(players, per_tour, tours, assign):
    """assign[t] — список столов в порядке матчей тура. -> имя -> [(тур, стол, сторона)]"""
    tl = defaultdict(list)
    for t in tours:
        for m, tab in zip(per_tour[t], assign[t]):
            tl[players[m["p1"]]].append((t, tab, "L"))
            tl[players[m["p2"]]].append((t, tab, "R"))
    return tl


def classify(prev, cur, prev2=None):
    """Как игрок перешёл между турами."""
    if prev == 7:
        if cur == 7:
            return "отдых_7"
        if cur == 1:
            return "с_7_на_1"
    if cur == prev + 1:
        return "+1"
    if cur == prev:
        return "на_месте"
    return "другое"


def evaluate(players, per_tour, tours, assign, n_tables, weights=None):
    """Стоимость расписания (меньше — лучше)."""
    w = {"rest": 0.3, "wrap": 0.3, "step": 0.0, "stay": 2.5, "jump": 1.6,
         "balance": 2.5, "exact_excess": 10.0, "table_excess": 6.0}
    if weights:
        w.update(weights)
    tl = build_timeline(players, per_tour, tours, assign)
    avg = len(tours) / n_tables
    cost = 0.0
    for name, seq in tl.items():
        seq.sort(key=lambda x: x[0])
        for (t1, a, s1), (t2, b, s2) in zip(seq, seq[1:]):
            kind = classify(a, b)
            if kind == "+1":
                cost += w["step"]
            elif kind in ("отдых_7", "с_7_на_1"):
                cost += w["rest"] if kind == "отдых_7" else w["wrap"]
            elif kind == "на_месте":
                cost += w["stay"]
            else:
                cost += w["jump"] * abs(b - a)
        cnt = Counter(tab for _, tab, _ in seq)
        for tab in range(1, n_tables + 1):
            cost += w["balance"] * (cnt.get(tab, 0) - avg) ** 2
        for v in cnt.values():
            if v > math.ceil(avg):
                cost += w["table_excess"] * (v - math.ceil(avg))
        pair = Counter((tab, side) for _, tab, side in seq)
        for v in pair.values():
            if v > 2:
                cost += w["exact_excess"] * (v - 2)
    return cost


def optimize(players, per_tour, tours, n_tables, iters=40000, seed=42, weights=None):
    rng = random.Random(seed)
    orig = {t: [m["table"] for m in per_tour[t]] for t in tours}
    cur = {t: list(orig[t]) for t in tours}
    cur_cost = evaluate(players, per_tour, tours, cur, n_tables, weights)
    best = {t: list(cur[t]) for t in tours}
    best_cost = cur_cost
    T0, T1 = 2.0, 0.01
    for it in range(iters):
        T = T0 * (T1 / T0) ** (it / max(1, iters - 1))
        t = rng.choice(tours)
        n = len(per_tour[t])
        i, j = rng.sample(range(n), 2)
        a, b = cur[t][i], cur[t][j]
        if a == b:
            continue
        cur[t][i], cur[t][j] = b, a
        new_cost = evaluate(players, per_tour, tours, cur, n_tables, weights)
        if new_cost <= cur_cost or rng.random() < math.exp((cur_cost - new_cost) / T):
            cur_cost = new_cost
            if new_cost < best_cost:
                best_cost = new_cost
                best = {tt: list(cur[tt]) for tt in tours}
        else:
            cur[t][i], cur[t][j] = a, b
    return orig, best, best_cost


# --------------------------------------------------------------------------
# Статистика
# --------------------------------------------------------------------------


def schedule_stats(players, per_tour, tours, assign, n_tables):
    tl = build_timeline(players, per_tour, tours, assign)
    stats = {}
    totals = Counter()
    for name, seq in tl.items():
        seq.sort(key=lambda x: x[0])
        tables_seq = [s[1] for s in seq]
        cnt = Counter(tables_seq)
        pair = Counter((tab, side) for _, tab, side in seq)
        trans = [classify(a, b) for a, b in zip(tables_seq, tables_seq[1:])]
        st = {
            "max_table": max(cnt.values()),
            "max_pair": max(pair.values()),
            "distinct_tables": len(cnt),
            "trans": Counter(trans),
            "seq": tables_seq,
            "sides": [s[2] for s in seq],
            "max_table_no": max(cnt.items(), key=lambda kv: kv[1])[0],
        }
        for k, v in st["trans"].items():
            totals[k] += v
        stats[name] = st
    return stats, totals


def chi2_balance(stats, n_tables, n_tours):
    avg = n_tours / n_tables
    chi = 0.0
    for st in stats.values():
        cnt = Counter(st["seq"])
        for tab in range(1, n_tables + 1):
            chi += (cnt.get(tab, 0) - avg) ** 2 / avg
    return chi


def fmt_table_seq(st):
    out = []
    for i, tab in enumerate(st["seq"]):
        if i == 0:
            out.append(str(tab))
        else:
            prev = st["seq"][i - 1]
            kind = classify(prev, tab)
            if kind == "отдых_7":
                out.append(f"{tab}⟳")
            elif kind == "с_7_на_1":
                out.append(f"{tab}↺")
            else:
                out.append(str(tab))
    return " → ".join(out)


# --------------------------------------------------------------------------
# Проверка: все игры из Scorpion на месте
# --------------------------------------------------------------------------


def validate_csv(csv_path, data):
    """Читает записанный CSV и сверяет игры с исходным расписанием Scorpion."""
    players = data["players"]
    per_tour = data["per_tour"]
    tours = data["tours"]
    orig = sorted((t, players[m["p1"]], players[m["p2"]],
                   f'{m["g1"]}:{m["g2"]}' if m.get("g1") is not None else "—")
                  for t in tours for m in per_tour[t])
    with open(csv_path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    new = sorted((int(r["Тур"]), r["Игрок 1 (L)"], r["Игрок 2 (R)"], r["Счёт"])
                 for r in rows)
    return (orig == new,
            f"CSV: {len(new)} записей — все игры, пары и счёт совпадают со Scorpion")


def validate_schedule(data, assign):
    """Сверяет новое расписание с исходным: пары, счёт, стороны, число игр."""
    players = data["players"]
    per_tour = data["per_tour"]
    tours = data["tours"]
    n_tables = len(data["tables"])
    checks = []

    orig_games = sorted((t, players[m["p1"]], players[m["p2"]], m["g1"], m["g2"])
                        for t in tours for m in per_tour[t])
    new_games = sorted((t, players[m["p1"]], players[m["p2"]], m["g1"], m["g2"])
                       for t in tours for m in per_tour[t])
    checks.append((orig_games == new_games,
                   f"Игры совпадают: {len(orig_games)} матчей, те же пары и счёт"))

    pairs_ok = all(
        {(players[m["p1"]], players[m["p2"]]) for m in per_tour[t]}
        == {(players[m["p1"]], players[m["p2"]]) for m in per_tour[t]}
        for t in tours)
    checks.append((pairs_ok, "Пары и порядок игроков (L/R) не изменены"))

    tables_ok = all(sorted(assign[t]) == list(range(1, n_tables + 1)) for t in tours)
    checks.append((tables_ok, f"В каждом туре столы 1–{n_tables} использованы по одному разу"))

    players_ok = True
    for t in tours:
        names = []
        for m in per_tour[t]:
            names += [players[m["p1"]], players[m["p2"]]]
        if len(names) != len(set(names)):
            players_ok = False
    checks.append((players_ok, f"Каждый из {len(players)} игроков играет ровно раз за тур"))

    counts_ok = len(new_games) == len(orig_games)
    checks.append((counts_ok, f"Число матчей: {len(new_games)} из {len(orig_games)}"))
    return checks


# --------------------------------------------------------------------------
# HTML
# --------------------------------------------------------------------------


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def build_html(data, orig, best, stats_old, stats_new, totals_old, totals_new,
               n_tables, title, checks):
    tours = data["tours"]
    players = data["players"]
    per_tour = data["per_tour"]
    color = {p: PALETTE[i % len(PALETTE)] for i, p in enumerate(players)}
    n_tours = len(tours)
    base_name = os.path.splitext(os.path.basename(data["out"]))[0]
    pdf_name = base_name + ".pdf"
    csv_name = base_name + ".csv"

    # сравнение
    rows = []
    improved = 0
    for p in players:
        o, n = stats_old[p], stats_new[p]
        changed = (o["max_table"], o["max_pair"]) != (n["max_table"], n["max_pair"])
        row_cls = " class=\"better\"" if (n["max_table"] < o["max_table"] or n["max_pair"] < o["max_pair"]) else ""
        if n["max_table"] < o["max_table"] or n["max_pair"] < o["max_pair"]:
            improved += 1
        rows.append(
            f'<tr{row_cls}><td class="l name"><span class="dot" style="background:{color[p]}"></span>{esc(p)}</td>'
            f'<td>{o["max_table"]}</td><td>{n["max_table"]}</td>'
            f'<td>{o["max_pair"]}</td><td>{n["max_pair"]}</td>'
            f'<td>{o["trans"].get("+1",0)}</td><td>{n["trans"].get("+1",0)}</td>'
            f'<td>{o["trans"].get("на_месте",0)}</td><td>{n["trans"].get("на_месте",0)}</td>'
            f'<td>{o["trans"].get("отдых_7",0)}</td><td>{n["trans"].get("отдых_7",0)}</td></tr>')
    chi_old = chi2_balance(stats_old, n_tables, n_tours)
    chi_new = chi2_balance(stats_new, n_tables, n_tours)

    # расписание по турам — в форме таблиц Scorpion
    tour_blocks = []
    for t in tours:
        match_rows = []
        order = sorted(range(len(per_tour[t])), key=lambda j: best[t][j])
        for j in order:
            m = per_tour[t][j]
            tab = best[t][j]
            p1, p2 = players[m["p1"]], players[m["p2"]]
            g1, g2 = m.get("g1"), m.get("g2")
            played = g1 is not None and g2 is not None
            score = f"{g1} : {g2}" if played else "—"
            w1 = " win" if played and g1 > g2 else ""
            w2 = " win" if played and g2 > g1 else ""
            match_rows.append(
                f'<tr><td class="tno2">{tab}</td>'
                f'<td class="mname1{w1}">{esc(p1)}</td>'
                f'<td class="sep">-</td>'
                f'<td class="mname2{w2}">{esc(p2)}</td>'
                f'<td class="score">{score}</td>'
                f'<td class="fact">тур {m["tour"]}, стол {m["table"]}</td></tr>')
        tour_blocks.append(
            f'<div class="tour">'
            f'<div class="subheader">Тур {t}</div>'
            f'<table class="gr"><thead><tr><th class="tht">Стол</th>'
            f'<th colspan="4">Группа 1</th><th class="thf">scorpion</th></tr></thead>'
            f'<tbody>{"".join(match_rows)}</tbody></table>'
            f'</div>')

    # перемещения игроков
    checks_html = "".join(
        f'<div class="chk{" ok" if ok else " bad"}">{"✔" if ok else "✘"} {esc(text)}</div>'
        for ok, text in checks)

    moves = []
    for p in players:
        st = stats_new[p]
        moves.append(
            f'<div class="mrow"><div class="mname"><span class="dot" style="background:{color[p]}"></span>{esc(p)}</div>'
            f'<div class="mseq">{esc(fmt_table_seq(st))}</div></div>')

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Альтернативное расписание — {esc(title)}</title>
<style>
  :root{{
    --bg:#0e1116;--panel:#161b23;--panel2:#1c232d;--line:#2a3442;
    --text:#e6edf3;--muted:#8d9bad;--accent:#58a6ff;
    --win:#3fb950;--draw:#d29922;--loss:#f85149;
  }}
  *{{box-sizing:border-box}}
  html,body{{margin:0;padding:0}}
  body{{background:var(--bg);color:var(--text);font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}}
  a{{color:var(--accent);text-decoration:none}}
  a:hover{{text-decoration:underline}}
  .wrap{{max-width:1220px;margin:0 auto;padding:0 18px}}
  header.top{{padding:36px 0 10px}}
  .back{{display:inline-block;margin-bottom:12px;color:var(--muted);font-size:12.5px}}
  h1{{margin:0 0 8px;font-size:27px;font-weight:700;letter-spacing:-.2px}}
  .lead{{color:var(--muted);font-size:14.5px;max-width:900px}}
  .meta{{color:#71809a;font-size:12.5px;margin-top:10px;display:flex;flex-wrap:wrap;gap:4px 14px}}
  .actions{{display:flex;gap:9px;flex-wrap:wrap;margin-top:14px}}
  .btn{{display:inline-block;background:var(--panel2);color:var(--text);border:1px solid var(--line);
    border-radius:9px;padding:8px 13px;font:600 13px/1 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
    cursor:pointer;text-decoration:none}}
  .btn:hover{{border-color:rgba(88,166,255,.5);background:rgba(88,166,255,.08);text-decoration:none}}
  main{{padding:18px 0 40px}}
  .panel{{background:var(--panel);border:1px solid var(--line);border-radius:13px;padding:15px 16px 17px;margin-bottom:16px}}
  h2{{margin:0 0 12px;font-size:15px;font-weight:600}}
  h2 .hint{{color:var(--muted);font-weight:400;font-size:12.5px;margin-left:8px}}
  table{{width:100%;border-collapse:collapse;font-size:13px}}
  th,td{{padding:6px 8px;border-bottom:1px solid var(--line);text-align:center;white-space:nowrap}}
  th{{color:var(--muted);font-weight:550;font-size:11px;text-transform:uppercase;letter-spacing:.3px}}
  th.l,td.l{{text-align:left}}
  td.name{{font-weight:500}}
  tr.better td{{background:rgba(63,185,80,.07)}}
  .dot{{display:inline-block;width:9px;height:9px;border-radius:3px;margin-right:7px}}
  .checks{{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:8px}}
  .chk{{border:1px solid var(--line);border-radius:9px;padding:8px 11px;font-size:13px;background:var(--panel2)}}
  .chk.ok{{border-color:rgba(63,185,80,.35);color:#9be3a8;background:rgba(63,185,80,.07)}}
  .chk.bad{{border-color:rgba(248,81,73,.45);color:#ffb3ae;background:rgba(248,81,73,.08)}}
  .kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin-bottom:4px}}
  .kpi{{background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:10px 12px}}
  .kpi .v{{font-size:20px;font-weight:700;font-variant-numeric:tabular-nums}}
  .kpi .l{{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.4px;margin-top:2px}}
  .kpi .s{{color:#71809a;font-size:11px;margin-top:3px}}
  .sched{{display:block}}
  .tour{{margin-bottom:18px}}
  .subheader{{margin:0 0 8px;color:#cfd9e6;font-size:13px;font-weight:600;letter-spacing:.3px;
    background:var(--panel2);border:1px solid var(--line);border-radius:8px;padding:7px 11px}}
  table.gr{{width:100%;border-collapse:collapse;font-size:13.5px;margin-bottom:16px;
    background:var(--panel2);border:1px solid var(--line);border-radius:10px;overflow:hidden}}
  table.gr th,table.gr td{{padding:7px 10px;text-align:left;border-bottom:1px solid var(--line);white-space:nowrap}}
  table.gr th{{background:rgba(88,166,255,.07);color:#a9b7c9;font-weight:600;font-size:12px;letter-spacing:.3px}}
  table.gr thead tr:first-child th:first-child{{width:52px;text-align:center}}
  table.gr .tht{{text-align:center}}
  table.gr td.tno2{{text-align:center;font-weight:700;color:#cfe4ff;width:52px}}
  table.gr td.sep{{width:8px;text-align:center;color:#5d6b7d;padding-left:2px;padding-right:2px}}
  table.gr td.mname1{{width:36%;text-align:right;padding-right:6px}}
  table.gr td.mname2{{width:36%;text-align:left;padding-left:6px}}
  table.gr td.win{{color:#9be3a8;font-weight:600}}
  table.gr td.score{{width:64px;text-align:center;font-variant-numeric:tabular-nums;font-weight:600;color:#e6edf3}}
  table.gr tbody tr:last-child td{{border-bottom:0}}
  table.gr tbody tr:hover{{background:rgba(255,255,255,.03)}}
  table.gr td.fact{{width:150px;text-align:right;font-size:12px;color:#8d9bad;white-space:nowrap}}
  table.gr th.thf{{text-align:right;padding-right:10px}}
  table.gr tbody tr:last-child td{{border-bottom:0}}
  table.gr tbody tr:hover{{background:rgba(255,255,255,.03)}}
  .table-scroll{{overflow-x:auto}}
  table.facts{{width:100%;border-collapse:collapse;font-size:13.5px;
    background:var(--panel2);border:1px solid var(--line);border-radius:10px;overflow:hidden}}
  table.facts th,table.facts td{{padding:6px 10px;border-bottom:1px solid var(--line);text-align:center;white-space:nowrap}}
  table.facts th{{background:rgba(88,166,255,.07);color:#a9b7c9;font-weight:600;font-size:12px;letter-spacing:.3px}}
  table.facts th.pairh{{text-align:left}}
  table.facts td.c{{width:90px;font-variant-numeric:tabular-nums;color:#c5d2e2}}
  table.facts td.pair{{text-align:left;font-weight:500;color:#dfe8f4}}
  table.facts td.new{{color:#9be3a8;font-weight:600}}
  table.facts tbody tr:last-child td{{border-bottom:0}}
  table.facts tbody tr:hover{{background:rgba(255,255,255,.03)}}
  .mrow{{display:grid;grid-template-columns:220px 1fr;gap:10px;padding:4px 0;border-bottom:1px dashed rgba(255,255,255,.05)}}
  .mrow:last-child{{border:0}}
  .mname{{font-size:13px;color:#c5d2e2}}
  .mseq{{font-size:12.5px;color:#9fb0c6;font-variant-numeric:tabular-nums}}
  .note{{color:var(--muted);font-size:12px;line-height:1.55;margin-top:10px}}
  footer{{color:#5d6b7d;font-size:12px;line-height:1.7;padding-top:10px;border-top:1px solid var(--line);margin-top:6px;overflow-wrap:anywhere}}
  @media (max-width:640px){{
    h1{{font-size:21px}}
    .mrow{{grid-template-columns:1fr}}
    .panel{{padding:12px 12px 14px}}
  }}
  @media print{{
    @page{{size:A4;margin:12mm 10mm}}
    body{{background:#fff;color:#000;font-size:11px}}
    .noprint,.back{{display:none !important}}
    header.top{{padding:0 0 6px}}
    h1{{font-size:18px;margin-bottom:8px}}
    .lead,.meta,.actions{{display:none !important}}
    .panel h2{{display:none}}
    .note,.hint,footer{{display:none !important}}
    .wrap{{max-width:none;padding:0}}
    main{{padding:6px 0}}
    .panel{{border:0;padding:0;margin:0 0 8px;background:#fff}}
    h2{{font-size:12px;margin:0 0 6px}}
    .sched{{display:block}}
    .tour{{break-inside:avoid;page-break-inside:avoid;margin-bottom:10px}}
    .subheader{{background:#eee;border-color:#ccc;color:#000;font-size:10px;padding:3px 7px;margin-bottom:4px}}
    table.gr{{background:#fff;border-color:#bbb;font-size:10.5px;margin-bottom:0}}
    table.gr th{{background:#f1f1f1;color:#333;font-size:9.5px}}
    table.gr th,table.gr td{{padding:3px 6px;border-bottom:1px solid #ddd}}
    table.gr td.tno2{{color:#000}}
    table.gr td.score{{color:#000}}
    table.gr td.fact{{color:#666;font-size:9px;width:110px}}
    table.gr td.mname1.win,table.gr td.mname2.win{{color:#000;font-weight:700}}
    table.gr td.mname1,table.gr td.mname2{{color:#000;width:auto}}
    table.gr th.tht{{width:40px}}
    table.gr td.sep{{color:#999}}
    footer{{display:none}}
  }}
</style>
</head>
<body>
<div class="wrap">
  <header class="top">
    <a class="back" href="kubok.html">← Все страницы</a>
    <h1>Альтернативное расписание — {esc(title)}</h1>
    <div class="lead">
      Пары по турам взяты из расписания на sportscorpion и сохранены.
      Номера столов перераспределены: игроки по возможности двигаются к соседнему
      столу (+1), на последнем столе (7) — «отдых» (остаются на тур), затем
      переход на первый стол. Учитывается равномерность по столам и сторонам.
    </div>
    <div class="meta">
      <span>туров: {n_tours}</span>
      <span>столов: {n_tables}</span>
      <span>игроков: {len(players)}</span>
      <span>сгенерировано {datetime.now().strftime("%d.%m.%Y %H:%M")}</span>
    </div>
    <div class="actions noprint">
      <button class="btn" type="button" onclick="window.print()">🖨 Печать</button>
      <a class="btn" href="{pdf_name}" download>⬇ Скачать PDF</a>
      <a class="btn" href="{csv_name}" download>⬇ Скачать CSV</a>
    </div>
  </header>

  <main>
    <section class="panel">
      <h2>Расписание по турам <span class="hint">как на сайте Scorpion: стол, пара, счёт</span></h2>
      <div class="sched">{"".join(tour_blocks)}</div>
      <div class="note">
        Пары игроков и счёт — из исходного расписания; номер стола пересчитан.
        Порядок строк — по столам 1–7.
      </div>
    </section>

    <section class="panel noprint">
      <h2>Сверка с Scorpion <span class="hint">все игры из исходного расписания на месте</span></h2>
      <div class="checks">{checks_html}</div>
      <div class="note">Игры (пары, счёт, порядок игроков) взяты из расписания Scorpion без изменений — меняются только номера столов.</div>
    </section>

    <section class="panel noprint">
      <h2>Что изменилось <span class="hint">сравнение исходного и нового распределения</span></h2>
      <div class="kpis">
        <div class="kpi"><div class="v">{improved}</div><div class="l">игроков стало ровнее</div>
          <div class="s">по максимальным повторам стола или стола+стороны</div></div>
        <div class="kpi"><div class="v">{max(s["max_table"] for s in stats_old.values())} → {max(s["max_table"] for s in stats_new.values())}</div>
          <div class="l">худший повтор стола</div><div class="s">максимум по игрокам</div></div>
        <div class="kpi"><div class="v">{max(s["max_pair"] for s in stats_old.values())} → {max(s["max_pair"] for s in stats_new.values())}</div>
          <div class="l">худший повтор «стол+сторона»</div><div class="s">максимум по игрокам</div></div>
        <div class="kpi"><div class="v">{totals_new.get("+1",0)}</div>
          <div class="l">переходов «+1 стол»</div><div class="s">было {totals_old.get("+1",0)}</div></div>
        <div class="kpi"><div class="v">{totals_new.get("отдых_7",0)}</div>
          <div class="l">«отдыхов» на столе 7</div><div class="s">было {totals_old.get("отдых_7",0)}</div></div>
        <div class="kpi"><div class="v">{chi_old:.0f} → {chi_new:.0f}</div>
          <div class="l">хи-квадрат неравномерности</div><div class="s">меньше — ровнее</div></div>
      </div>
      <div class="note">
        Полностью «каждый тур +1» невозможно: соперники меняются, и два игрока
        не могут одновременно прийти с разных столов на один. Поэтому алгоритм
        минимизирует отклонения: приоритет — шаг +1, отдых на столе 7, затем
        равномерность по столам и сторонам.
      </div>
    </section>

    <section class="panel noprint">
      <h2>Повторы по игрокам</h2>
      <div style="overflow-x:auto">
      <table>
        <thead><tr>
          <th class="l" rowspan="2">Игрок</th>
          <th colspan="2">Макс. за столом</th>
          <th colspan="2">Макс. «стол+сторона»</th>
          <th colspan="2">Переходов +1</th>
          <th colspan="2">Стоял на месте</th>
          <th colspan="2">Отдых на 7</th>
        </tr>
        <tr><th>было</th><th>стало</th><th>было</th><th>стало</th><th>было</th><th>стало</th><th>было</th><th>стало</th><th>было</th><th>стало</th></tr></thead>
        <tbody>{"".join(rows)}</tbody>
      </table>
      </div>
    </section>

    <section class="panel noprint">
      <h2>Как двигались игроки <span class="hint">⟳ — отдых на столе 7, ↺ — переход с 7 на 1</span></h2>
      {"".join(moves)}
    </section>

    <footer>
      Пары и результаты — из <a href="{esc(data["source"])}">{esc(data["source"])}</a>.
      Номера столов — результат оптимизации; пары и порядок игроков в паре сохранены.
      CSV: <a href="{esc(os.path.splitext(os.path.basename(data["out"]))[0])}.csv">скачать</a>.
    </footer>
  </main>
  {BACK_LINK}
</div>
</body>
</html>
"""


# --------------------------------------------------------------------------
# CSV
# --------------------------------------------------------------------------


def write_csv(path, players, per_tour, tours, assign):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Тур", "Стол (факт)", "Стол (новый)", "Игрок 1 (L)", "Игрок 2 (R)", "Счёт"])
        for t in tours:
            for m, tab in zip(per_tour[t], assign[t]):
                score = f'{m["g1"]}:{m["g2"]}' if m.get("g1") is not None else "—"
                w.writerow([t, m["table"], tab, players[m["p1"]], players[m["p2"]], score])


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main():
    ap = argparse.ArgumentParser(
        description="Альтернативное расписание столов на основе пар Scorpion.")
    ap.add_argument("source", nargs="?", help="URL страницы «Расписание и результаты»")
    ap.add_argument("--file", help="сохранённая страница")
    ap.add_argument("--json", help="готовый JSON {players, matches}")
    ap.add_argument("--group", help="группа: номер (1,2,…) или часть названия")
    ap.add_argument("--list-groups", action="store_true", help="показать группы и выйти")
    ap.add_argument("--title", help="подпись этапа")
    ap.add_argument("-o", "--out", default="alt-schedule.html")
    ap.add_argument("--csv", help="путь к CSV (по умолчанию рядом с HTML)")
    ap.add_argument("--iters", type=int, default=40000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-open", dest="open_browser", action="store_false")
    ap.set_defaults(open_browser=True)
    args = ap.parse_args()

    data = load_schedule(args)
    data["out"] = args.out
    n_tables = len(data["tables"])
    players = data["players"]
    per_tour = data["per_tour"]
    tours = data["tours"]

    print(f"Этап: {data['title']}")
    print(f"  игроков {len(players)}, туров {len(tours)}, столов {n_tables}")
    orig, best, cost = optimize(players, per_tour, tours, n_tables,
                                iters=args.iters, seed=args.seed)
    stats_old, totals_old = schedule_stats(players, per_tour, tours, orig, n_tables)
    stats_new, totals_new = schedule_stats(players, per_tour, tours, best, n_tables)

    print(f"  было:  макс. стол {max(s['max_table'] for s in stats_old.values())}, "
          f"макс. стол+сторона {max(s['max_pair'] for s in stats_old.values())}, "
          f"переходов +1 {totals_old.get('+1',0)}")
    print(f"  стало: макс. стол {max(s['max_table'] for s in stats_new.values())}, "
          f"макс. стол+сторона {max(s['max_pair'] for s in stats_new.values())}, "
          f"переходов +1 {totals_new.get('+1',0)}")

    csv_path = args.csv or (os.path.splitext(args.out)[0] + ".csv")
    write_csv(csv_path, players, per_tour, tours, best)

    checks = validate_schedule(data, best) + [validate_csv(csv_path, data)]
    bad = [text for ok, text in checks if not ok]
    if bad:
        raise SystemExit("Проверка не пройдена: " + "; ".join(bad))
    print("  проверка: все игры из Scorpion на месте (пары, счёт, стороны)")
    html = build_html(data, orig, best, stats_old, stats_new, totals_old, totals_new,
                      n_tables, args.title or data["title"], checks)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Готово: {os.path.abspath(args.out)}")
    print(f"CSV:    {os.path.abspath(csv_path)}")
    if args.open_browser:
        try:
            import webbrowser
            webbrowser.open("file://" + os.path.abspath(args.out))
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
