#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
qualification_analytics.py — дашборд аналитики круговой квалификации Scorpion.

Тянет страницы этапа (/table/ и /matches/), считает:
  • KPI и рекорды;
  • лидерборд (И/В/Н/П, шайбы, разница, очки, средние, сила, ожидаемые очки);
  • карту всех матчей (14×14);
  • гонку по турам (если страница с турами доступна) с включением/выключением линий;
  • рейтинг силы Bradley–Terry и «перебор/недобор» очков;
  • сравнение этапов и разделение на лиги.

Примеры:
    python3 qualification_analytics.py --stage 24444
    python3 qualification_analytics.py --file table.html --league-file 24445=reg1.html
"""

import argparse
import html as html_mod
import json
import math
import os
import re
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scorpion_table as st        # noqa: E402
import scorpion_rounds as sr       # noqa: E402

HOST = "https://th.sportscorpion.com/rus/tournament/stage/"

# --------------------------------------------------------------------------
# Загрузка данных
# --------------------------------------------------------------------------


def detect_page(raw):
    if '<div class="subheader">' in raw and re.search(r'<div class="subheader">\s*\d+\s*Тур\s*</div>', raw):
        return "matches"
    if 'class="ft_score"' in raw:
        return "table"
    return None


def parse_results_tables(raw):
    out = []
    for block in re.findall(r'<table[^>]*class="resTable"[^>]*>(.*?)</table>', raw, re.S):
        rows = []
        for r in re.findall(r"<tr>(.*?)</tr>", block, re.S):
            cells = [st.clean_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
            if len(cells) < 8 or not cells[0].isdigit():
                continue
            diff = re.search(r"(-?\d+)\s*-\s*(-?\d+)", cells[6])
            if not diff:
                continue
            rows.append({"name": cells[1], "g": int(cells[2]), "w": int(cells[3]),
                         "d": int(cells[4]), "l": int(cells[5]),
                         "gf": int(diff.group(1)), "ga": int(diff.group(2)),
                         "pts": int(cells[7])})
        if rows:
            out.append(rows)
    return out


def load_qualification(args):
    table_raw = matches_raw = None
    if args.file:
        raw = open(args.file, encoding="utf-8", errors="replace").read()
        kind = detect_page(raw) or "table"
        if kind == "matches":
            matches_raw = raw
        else:
            table_raw = raw
    else:
        base = HOST + args.stage + "/"
        try:
            table_raw = st.fetch_url(base + "table/")
        except SystemExit as e:
            print(f"  (не удалось скачать /table/: {e})", file=sys.stderr)
        try:
            matches_raw = sr.fetch_url(base + "matches/")
        except SystemExit:
            print("  (не удалось скачать /matches/ — туры будут недоступны)", file=sys.stderr)

    title = "Квалификация"
    table_info = None
    matches_info = None

    group_sel = getattr(args, "group", None)

    def pick_table_group(groups):
        if not groups:
            return None
        if not group_sel:
            return groups[0]
        sel = str(group_sel).strip()
        if sel.isdigit():
            idx = int(sel) - 1
            if 0 <= idx < len(groups):
                return groups[idx]
        for item in groups:
            if sel.lower() in (item[0] or "").lower():
                return item
        return groups[0]

    def pick_match_group(groups):
        if not groups:
            return None
        if not group_sel:
            return groups[0]
        sel = str(group_sel).strip()
        if sel.isdigit():
            idx = int(sel) - 1
            if 0 <= idx < len(groups):
                return groups[idx]
        for item in groups:
            if sel.lower() in (item.get("name") or "").lower():
                return item
        return groups[0]

    if table_raw:
        groups = st.split_groups(table_raw)
        if groups:
            gname, block = pick_table_group(groups)
            g = st.parse_block(block, gname)
            table_info = {
                "players": g["players"],
                "matches": [{"tour": None, "p1": i, "p2": j, "g1": g1, "g2": g2}
                            for i, j, g1, g2 in g["matches"]],
                "official": g["official"],
            }
        h1 = re.findall(r"<h1[^>]*>(.*?)</h1>", table_raw, re.S)
        if h1:
            title = st.clean_text(h1[0])
            title = re.sub(r"\s*-\s*(Подробные таблицы|Таблицы)\s*$", "", title)

    if matches_raw:
        mtitle, groups = sr.parse_matches_page(matches_raw)
        if groups:
            g = pick_match_group(groups)
            mm = [{"tour": m["tour"], "p1": m["p1"], "p2": m["p2"],
                   "g1": m["g1"], "g2": m["g2"]}
                  for m in g["matches"] if m["g1"] is not None]
            if mm:
                matches_info = {"players": g["players"], "tours": g["tours"],
                                "matches": mm, "title": mtitle}
        if need_title(title):
            title = mtitle

    if matches_info:                      # туры важнее: берём матчи со страницы расписания
        players = matches_info["players"]
        matches = matches_info["matches"]
        tours = matches_info["tours"]
    elif table_info:
        players = table_info["players"]
        matches = table_info["matches"]
        tours = []
    else:
        players, matches, tours = [], [], []

    official = table_info["official"] if table_info else None
    if official:
        validate_official(players, matches, official)
    return {"title": title, "players": players, "matches": matches,
            "tours": tours, "official": official}


def validate_official(players, matches, official):
    """Сверяет пересчёт по найденным матчам с итогами сайта (по именам)."""
    stats = stats_for(players, matches)
    by_name = {o["name"]: o for o in official}
    bad = []
    for p in players:
        o = by_name.get(p)
        if not o:
            continue
        s = stats[p]
        got = (s["g"], s["w"], s["d"], s["l"], s["gf"], s["ga"], s["pts"])
        exp = (o["g"], o["w"], o["d"], o["l"], o["gf"], o["ga"], o["pts"])
        if got != exp:
            bad.append((p, got, exp))
    if not players:
        return
    if bad:
        print(f"  ! {len(bad)} игроков не сверились с сайтом — проверьте парсинг", file=sys.stderr)
        for name, got, exp in bad[:5]:
            print(f"    {name}: {got} vs {exp}", file=sys.stderr)
    else:
        print("  ✓ пересчёт по матчам совпал с итогами сайта")


def need_title(title):
    return not title or title in ("Квалификация", "Турнир")


# --------------------------------------------------------------------------
# Таблицы и пересчёт
# --------------------------------------------------------------------------


def stats_for(players, matches, upto=None):
    stats = {p: dict(g=0, w=0, d=0, l=0, gf=0, ga=0, pts=0) for p in players}
    for m in matches:
        if upto is not None and (m["tour"] is None or m["tour"] > upto):
            continue
        a, b = players[m["p1"]], players[m["p2"]]
        g1, g2 = m["g1"], m["g2"]
        stats[a]["g"] += 1; stats[b]["g"] += 1
        stats[a]["gf"] += g1; stats[a]["ga"] += g2
        stats[b]["gf"] += g2; stats[b]["ga"] += g1
        if g1 > g2:
            stats[a]["w"] += 1; stats[b]["l"] += 1; stats[a]["pts"] += 2
        elif g1 < g2:
            stats[b]["w"] += 1; stats[a]["l"] += 1; stats[b]["pts"] += 2
        else:
            stats[a]["d"] += 1; stats[b]["d"] += 1
            stats[a]["pts"] += 1; stats[b]["pts"] += 1
    return stats


def rank_order(players, stats, matches, upto=None):
    def h2h(group):
        sel = set(group)
        t = {n: dict(pts=0, gf=0, ga=0) for n in group}
        for m in matches:
            if upto is not None and (m["tour"] is None or m["tour"] > upto):
                continue
            a, b = players[m["p1"]], players[m["p2"]]
            if a in sel and b in sel:
                g1, g2 = m["g1"], m["g2"]
                t[a]["gf"] += g1; t[a]["ga"] += g2
                t[b]["gf"] += g2; t[b]["ga"] += g1
                if g1 > g2:
                    t[a]["pts"] += 2
                elif g1 < g2:
                    t[b]["pts"] += 2
                else:
                    t[a]["pts"] += 1; t[b]["pts"] += 1
        return t

    by_pts = {}
    for p in players:
        by_pts.setdefault(stats[p]["pts"], []).append(p)
    order = []
    for pts in sorted(by_pts, reverse=True):
        grp = by_pts[pts]
        if len(grp) > 1:
            h = h2h(grp)
            grp.sort(key=lambda p: (-h[p]["pts"], -(h[p]["gf"] - h[p]["ga"]), -h[p]["gf"],
                                    -(stats[p]["gf"] - stats[p]["ga"]), -stats[p]["gf"], p))
        order.extend(grp)
    return order


def bradley_terry(players, matches):
    r = {p: 1.0 for p in players}
    wins = {p: 1.0 for p in players}
    pairs = {}
    for m in matches:
        a, b = players[m["p1"]], players[m["p2"]]
        if m["g1"] == m["g2"]:
            wins[a] += 0.5; wins[b] += 0.5
        elif m["g1"] > m["g2"]:
            wins[a] += 1.0
        else:
            wins[b] += 1.0
        key = tuple(sorted((a, b)))
        pairs[key] = pairs.get(key, 0) + 1
    for _ in range(400):
        nr = {}
        for n in players:
            den = 0.0
            for (x, y), cnt in pairs.items():
                if n not in (x, y):
                    continue
                other = y if n == x else x
                den += cnt / (r[n] + r[other])
            nr[n] = wins[n] / den if den else r[n]
        gm = math.exp(sum(math.log(max(v, 1e-9)) for v in nr.values()) / len(nr))
        r = {n: max(nr[n] / gm, 1e-9) for n in nr}
    logs = {n: math.log(r[n]) for n in players}
    lo, hi = min(logs.values()), max(logs.values())
    strength = {n: (round(100 * (logs[n] - lo) / (hi - lo), 1) if hi > lo else 50.0)
                for n in players}
    return r, strength


# --------------------------------------------------------------------------
# Аналитика
# --------------------------------------------------------------------------


def analyze(data):
    players = data["players"]
    matches = data["matches"]
    tours = data["tours"]

    final_stats = stats_for(players, matches)
    order = rank_order(players, final_stats, matches)
    place = {n: i + 1 for i, n in enumerate(order)}
    draw_rate = (sum(s["d"] for s in final_stats.values()) / 2) / len(matches) if matches else 0

    raws, strength = bradley_terry(players, matches)
    exp_pts = {p: 0.0 for p in players}
    for m in matches:
        a, b = players[m["p1"]], players[m["p2"]]
        p_a = (1 - draw_rate) * raws[a] / (raws[a] + raws[b])
        p_b = (1 - draw_rate) * raws[b] / (raws[a] + raws[b])
        exp_pts[a] += 2 * p_a + draw_rate
        exp_pts[b] += 2 * p_b + draw_rate
    exp_order = sorted(players, key=lambda p: -strength[p])
    exp_place = {n: i + 1 for i, n in enumerate(exp_order)}

    plist = []
    for n in order:
        s = final_stats[n]
        plist.append({
            "name": n, "place": place[n], "seedExp": exp_place[n],
            "g": s["g"], "w": s["w"], "d": s["d"], "l": s["l"],
            "gf": s["gf"], "ga": s["ga"], "diff": s["gf"] - s["ga"], "pts": s["pts"],
            "avgFor": round(s["gf"] / s["g"], 2) if s["g"] else 0,
            "avgAg": round(s["ga"] / s["g"], 2) if s["g"] else 0,
            "ppm": round(s["pts"] / s["g"], 2) if s["g"] else 0,
            "strength": strength[n],
            "expPts": round(exp_pts[n], 1),
            "ptsDelta": round(s["pts"] - exp_pts[n], 1),
        })

    # KPI
    goals = sum(m["g1"] + m["g2"] for m in matches)
    draws = sum(1 for m in matches if m["g1"] == m["g2"])
    shut = sum(1 for m in matches if m["g1"] == 0 or m["g2"] == 0)
    big = sum(1 for m in matches if abs(m["g1"] - m["g2"]) >= 5)
    margins = [abs(m["g1"] - m["g2"]) for m in matches]
    kpi = [
        {"label": "Игроков", "value": len(players), "sub": f"матчей {len(matches)}"},
        {"label": "Шайб за матч", "value": f"{goals / len(matches):.2f}".replace(".", ","),
         "sub": f"всего {goals}"},
        {"label": "Ничьих", "value": f"{draws / len(matches) * 100:.0f}%",
         "sub": f"{draws} матчей"},
        {"label": "«На ноль»", "value": f"{shut / len(matches) * 100:.0f}%",
         "sub": f"{shut} матчей"},
        {"label": "Крупных побед", "value": f"{big / len(matches) * 100:.0f}%",
         "sub": "разница 5+"},
        {"label": "Средняя разница", "value": f"{sum(margins) / len(margins):.1f}".replace(".", ","),
         "sub": "шайб за матч"},
    ]

    # рекорды
    def game_info(m):
        return {"a": m["g1"], "b": m["g2"], "p1": players[m["p1"]], "p2": players[m["p2"]]}

    biggest = max(matches, key=lambda m: abs(m["g1"] - m["g2"]))
    most = max(matches, key=lambda m: m["g1"] + m["g2"])
    best_att = max(plist, key=lambda p: p["gf"])
    best_def = min(plist, key=lambda p: p["avgAg"])
    most_draws = max(plist, key=lambda p: p["d"])
    champion = plist[0]
    champ_beaters = []
    for m in matches:
        a, b = players[m["p1"]], players[m["p2"]]
        if a == champion["name"] and m["g1"] < m["g2"]:
            champ_beaters.append((b, m["g2"], m["g1"]))
        elif b == champion["name"] and m["g2"] < m["g1"]:
            champ_beaters.append((a, m["g1"], m["g2"]))

    bg1, bg2 = biggest["g1"], biggest["g2"]
    if bg1 >= bg2:
        bw, bl = players[biggest["p1"]], players[biggest["p2"]]
    else:
        bg1, bg2, bw, bl = bg2, bg1, players[biggest["p2"]], players[biggest["p1"]]
    records = [
        {"title": "Крупнейшая победа", "value": f"{bg1}:{bg2}",
         "sub": f"{bw} — {bl}"},
        {"title": "Самая результативная игра", "value": f'{most["g1"]}:{most["g2"]}',
         "sub": f'шайб {most["g1"] + most["g2"]} · {players[most["p1"]]} — {players[most["p2"]]}'},
        {"title": "Лучшая атака", "value": f'{best_att["gf"]} шайб',
         "sub": f'{best_att["name"]} · {best_att["avgFor"]:.2f} за матч'.replace(".", ",")},
        {"title": "Лучшая оборона", "value": f'{best_def["avgAg"]:.2f} за матч'.replace(".", ","),
         "sub": f'{best_def["name"]} · пропущено {best_def["ga"]}'},
        {"title": "Больше всех очков", "value": f'{champion["pts"]}',
         "sub": f'{champion["name"]} · {champion["w"]} побед'},
        {"title": "Любитель ничьих", "value": f'{most_draws["d"]}',
         "sub": most_draws["name"]},
    ]
    if champ_beaters:
        names = ", ".join(sorted({c[0] for c in champ_beaters}))
        records.append({"title": "Обыграли чемпиона", "value": str(len({c[0] for c in champ_beaters})),
                        "sub": names})

    # карта матчей (в порядке итоговых мест)
    idx_of = {n: i for i, n in enumerate(order)}
    matrix = [[None] * len(order) for _ in order]
    for m in matches:
        a, b = players[m["p1"]], players[m["p2"]]
        i, j = idx_of[a], idx_of[b]
        matrix[i][j] = [m["g1"], m["g2"]]
        matrix[j][i] = [m["g2"], m["g1"]]

    # гонка по турам + таблица на каждый тур
    race = None
    tour_tables = []
    if tours:
        series = []
        pts_series = []
        for t in tours:
            s = stats_for(players, matches, upto=t)
            o = rank_order(players, s, matches, upto=t)
            pos = {n: i + 1 for i, n in enumerate(o)}
            series.append(pos)
            pts_series.append({n: s[n]["pts"] for n in players})
            rows = []
            for i, n in enumerate(o):
                st_ = s[n]
                rows.append({"name": n, "place": i + 1, "g": st_["g"], "w": st_["w"],
                             "d": st_["d"], "l": st_["l"], "gf": st_["gf"], "ga": st_["ga"],
                             "diff": st_["gf"] - st_["ga"], "pts": st_["pts"]})
            played = sum(x["g"] for x in s.values()) // 2
            tour_tables.append({"tour": t, "rows": rows, "played": played})
        race = {"tours": tours, "order": order,
                "pos": {n: [series[k][n] for k in range(len(tours))] for n in order},
                "pts": {n: [pts_series[k][n] for k in range(len(tours))] for n in order}}

    return {
        "players": plist, "kpi": kpi, "records": records,
        "matrix": {"order": order, "cells": matrix},
        "race": race,
        "tourTables": tour_tables,
        "bt": [{"name": p["name"], "strength": p["strength"], "expPlace": p["seedExp"],
                "place": p["place"], "gamesW": p["w"], "gamesP": p["g"],
                "pts": p["pts"], "expPts": p["expPts"], "ptsDelta": p["ptsDelta"]}
               for p in sorted(plist, key=lambda x: -x["strength"])],
        "stats": {
            "players": len(players), "matches": len(matches), "goals": goals,
            "avgGoals": round(goals / len(matches), 2),
            "draws": draws, "drawShare": round(draws / len(matches) * 100, 1),
            "champion": champion["name"], "championPts": champion["pts"],
        },
    }


def load_league_metrics(spec, league_files):
    """spec = "24445,24446"; для каждой стадии — файл или сеть."""
    out = []
    for sid in [s.strip() for s in spec.split(",") if s.strip()]:
        raw = None
        if sid in league_files:
            raw = open(league_files[sid], encoding="utf-8", errors="replace").read()
        else:
            try:
                raw = st.fetch_url(f"{HOST}{sid}/results/")
            except SystemExit:
                print(f"  (сравнение: этап {sid} недоступен)", file=sys.stderr)
        if not raw:
            continue
        tables = parse_results_tables(raw)
        if not tables:
            continue
        rows = tables[0]
        h1 = re.findall(r"<h1[^>]*>(.*?)</h1>", raw, re.S)
        title = st.clean_text(h1[0]) if h1 else f"Этап {sid}"
        title = re.sub(r"\s*-\s*Таблицы\s*$", "", title)
        games = sum(r["g"] for r in rows)
        matches = games // 2
        draws = sum(r["d"] for r in rows) // 2
        goals = sum(r["gf"] for r in rows)
        out.append({
            "stage": sid, "title": title,
            "players": len(rows), "matches": matches,
            "avgGoals": round(goals / matches, 2) if matches else 0,
            "drawShare": round(draws / matches * 100, 1) if matches else 0,
            "participants": [r["name"] for r in rows],
        })
    return out


# --------------------------------------------------------------------------
# HTML
# --------------------------------------------------------------------------

TEMPLATE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root{
    --bg:#0e1116;--panel:#161b23;--panel2:#1c232d;--line:#2a3442;
    --text:#e6edf3;--muted:#8d9bad;--accent:#58a6ff;
    --gold:#e3b341;--silver:#a9b7c9;--bronze:#c98a5a;
    --win:#3fb950;--draw:#d29922;--loss:#f85149;
  }
  *{box-sizing:border-box}
  html,body{margin:0;padding:0}
  body{background:var(--bg);color:var(--text);font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}
  a{color:var(--accent);text-decoration:none}
  a:hover{text-decoration:underline}
  .wrap{max-width:1240px;margin:0 auto;padding:0 18px}
  header.top{position:sticky;top:0;z-index:20;background:rgba(14,17,22,.93);backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}
  header.top .wrap{padding-top:14px;padding-bottom:12px}
  h1{margin:0 0 4px;font-size:19px;font-weight:650;letter-spacing:.1px}
  .meta{color:var(--muted);font-size:12.5px;display:flex;flex-wrap:wrap;gap:4px 14px}
  .meta b{color:#c3cee0;font-weight:550}
  main{padding:18px 0 40px}
  .panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px 16px 18px;margin-bottom:16px}
  .panel-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px}
  h2{margin:0;font-size:15px;font-weight:600;letter-spacing:.2px}
  h2 .hint{color:var(--muted);font-weight:400;font-size:12.5px;margin-left:8px}
  .kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
  .kpi{background:var(--panel2);border:1px solid var(--line);border-radius:11px;padding:11px 13px}
  .kpi .v{font-size:22px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.2}
  .kpi .l{color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.4px;margin-top:2px}
  .kpi .s{color:#71809a;font-size:11.5px;margin-top:4px}
  table.kv{width:100%;border-collapse:collapse;font-size:13.5px}
  table.kv th,table.kv td{padding:7px 9px;border-bottom:1px solid var(--line);text-align:left}
  table.kv th{color:var(--muted);font-weight:550;font-size:11.5px;text-transform:uppercase;letter-spacing:.3px}
  table.kv tbody tr:last-child td{border-bottom:0}
  table.kv tbody tr:hover{background:rgba(255,255,255,.035)}
  table.kv td.t{color:#b7c5d8;width:38%}
  table.kv td.v{color:#e6edf3}
  table.kv td.v .s{color:var(--muted);font-size:12px;margin-left:8px}
  .cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px}
  .card{background:var(--panel2);border:1px solid var(--line);border-radius:11px;padding:10px 12px}
  .card .t{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.4px}
  .card .v{font-size:18px;font-weight:700;margin-top:2px}
  .card .s{color:#71809a;font-size:11.5px;margin-top:2px;line-height:1.3}
  .table-scroll{overflow-x:auto}
  table{width:100%;border-collapse:collapse;font-size:13px}
  th,td{padding:7px 8px;border-bottom:1px solid var(--line);text-align:center;white-space:nowrap}
  th{color:var(--muted);font-weight:550;font-size:11.5px;text-transform:uppercase;letter-spacing:.3px}
  th.l,td.l{text-align:left}
  tbody tr:hover{background:rgba(255,255,255,.035)}
  td.name{font-weight:500}
  .pos{color:var(--win)}
  .neg{color:var(--loss)}
  .muted{color:var(--muted)}
  .bar{height:8px;border-radius:4px;background:rgba(88,166,255,.22);position:relative;min-width:60px}
  .bar i{position:absolute;left:0;top:0;bottom:0;border-radius:4px;background:var(--accent)}
  .tag{display:inline-block;font-size:10px;padding:1px 6px;border-radius:5px;margin-left:7px;vertical-align:1px}
  .tag.v{background:rgba(227,179,65,.15);color:var(--gold)}
  .tag.p{background:rgba(88,166,255,.13);color:#a9c9ff}

  /* выбор тура */
  input[type=range]{-webkit-appearance:none;appearance:none;width:300px;max-width:100%;height:6px;
    border-radius:3px;background:linear-gradient(to right,var(--accent) 0%,var(--accent) var(--p,0%),
    #2a3442 var(--p,0%),#2a3442 100%);outline:none;margin:2px 0 14px}
  input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:16px;height:16px;border-radius:50%;
    background:#dbe9ff;border:2px solid var(--accent);cursor:pointer}
  input[type=range]::-moz-range-thumb{width:14px;height:14px;border-radius:50%;
    background:#dbe9ff;border:2px solid var(--accent);cursor:pointer}
  .tour-val{font-variant-numeric:tabular-nums;font-weight:650;font-size:14px;min-width:126px;text-align:center}
  .btn:disabled{opacity:.35;cursor:default}

  /* карта матчей */
  .mm{display:grid;gap:3px;min-width:760px;font-size:11.5px}
  .mm .hdr,.mm .rowlbl{color:var(--muted);display:flex;align-items:center;justify-content:center;min-height:26px;font-size:10.5px}
  .mm .rowlbl{justify-content:flex-start;gap:6px;white-space:nowrap;min-height:26px;font-size:11.5px;color:#c5d2e2}
  .mm .c{border-radius:5px;padding:3px 2px;text-align:center;font-variant-numeric:tabular-nums;background:#141a22;color:#93a3b7;min-height:26px;display:flex;align-items:center;justify-content:center}
  .mm .c.w{background:rgba(63,185,80,.13);color:var(--win)}
  .mm .c.l{background:rgba(248,81,73,.12);color:var(--loss)}
  .mm .c.d{background:rgba(210,153,34,.12);color:var(--draw)}
  .mm .c.self{background:transparent;color:#2f3a4a}

  /* гонка */
  .chart-box{position:relative;overflow-x:auto;overflow-y:hidden}
  svg.chart{width:100%;height:auto;display:block;overflow:visible}
  .chart-tip{position:absolute;top:0;left:0;pointer-events:none;background:#0b0f14;border:1px solid #334154;border-radius:10px;padding:8px 10px;font-size:12px;line-height:1.5;box-shadow:0 8px 24px rgba(0,0,0,.45);opacity:0;transition:opacity .1s;z-index:5;white-space:nowrap}
  .chart-tip.show{opacity:1}
  .chart-tip .tt{color:var(--muted);font-size:11.5px;margin-bottom:4px}
  .chart-tip .row{display:flex;align-items:center;gap:8px;justify-content:space-between}
  .chart-tip .row .nm{overflow:hidden;text-overflow:ellipsis;max-width:170px}
  .legend{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px}
  .lg{display:inline-flex;align-items:center;gap:7px;background:var(--panel2);border:1px solid var(--line);border-radius:999px;padding:5px 12px 5px 9px;font-size:12px;cursor:pointer;user-select:none;color:var(--text);font-family:inherit}
  .lg .sw{width:11px;height:11px;border-radius:3px;flex:0 0 auto}
  .lg.off{opacity:.4}
  .lg:hover{border-color:#3d4c60}
  .btn{background:var(--panel2);color:var(--text);border:1px solid var(--line);border-radius:999px;padding:5px 12px;font-size:12.5px;cursor:pointer;font-family:inherit}
  .btn:hover{border-color:#3d4c60}
  .controls{display:flex;gap:8px;flex-wrap:wrap}

  .two-col{display:grid;grid-template-columns:1fr 1fr;gap:14px}
  @media (max-width:900px){.two-col{grid-template-columns:1fr}}
  .cmp{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px}
  .cmpcard{background:var(--panel2);border:1px solid var(--line);border-radius:11px;padding:11px 13px}
  .cmpcard .t{color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.4px}
  .cmpcard .vals{display:flex;flex-direction:column;gap:3px;margin-top:7px;font-size:12.5px}
  .cmpcard .vals span{display:flex;justify-content:space-between;gap:12px;align-items:baseline}
  .cmpcard .vals b{font-variant-numeric:tabular-nums}
  .note{color:var(--muted);font-size:12px;line-height:1.55;margin-top:10px}
  .note b{color:#b7c5d8;font-weight:550}
  .splits{display:grid;grid-template-columns:1fr 1fr;gap:12px}
  @media (max-width:700px){.splits{grid-template-columns:1fr}}
  .split{background:var(--panel2);border:1px solid var(--line);border-radius:11px;padding:11px 13px}
  .split h3{margin:0 0 8px;font-size:13px;font-weight:600}
  .split .row{display:flex;justify-content:space-between;gap:10px;font-size:13px;padding:3px 0;border-bottom:1px dashed rgba(255,255,255,.05)}
  .split .row:last-child{border:0}
  .split .row .pl{color:var(--muted);font-size:11.5px}
  footer{color:#5d6b7d;font-size:12px;line-height:1.6;padding-top:4px;overflow-wrap:anywhere}
  @media (max-width:640px){
    h1{font-size:16px}
    .panel{padding:13px 12px 15px}
    .kpi .v{font-size:19px}
  }
  @media print{
    body{background:#fff;color:#000}
    header.top{position:static;background:none}
    .panel,.kpi,.card,.cmpcard,.split{border-color:#ccc;background:#fff}
  }
</style>
</head>
<body>
<header class="top">
  <div class="wrap">
    <h1 id="title"></h1>
    <div class="meta" id="meta"></div>
  </div>
</header>
<main class="wrap">
  <section class="panel"><div class="panel-head" id="kpiHead" style="display:none"><h2>Общая информация</h2></div><div class="kpis" id="kpis"></div></section>

  <section class="panel">
    <div class="panel-head"><h2>Рекорды</h2></div>
    <div class="cards" id="records"></div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Лидерборд <span class="hint">очки: победа 2, ничья 1</span></h2></div>
    <div class="table-scroll" id="board"></div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Карта матчей <span class="hint">счёт от лица игрока в строке</span></h2></div>
    <div class="table-scroll" id="map"></div>
    <div class="note">Строки и столбцы — в порядке итоговых мест. Зелёный — победа игрока строки, жёлтый — ничья, красный — поражение.</div>
  </section>

  <section class="panel" id="carriedPanel">
    <div class="panel-head"><h2>Результаты из квалификации <span class="hint">карта матчей · перенесены в лигу</span></h2></div>
    <div class="table-scroll" id="carried"></div>
    <div class="note">Счёт из матчей квалификации; строки и столбцы — в порядке итоговых мест. Зелёный — победа игрока строки, жёлтый — ничья, красный — поражение.</div>
  </section>

  <section class="panel" id="leagueTablePanel" style="display:none">
    <div class="panel-head"><h2>Результаты игр в лиге <span class="hint">без матчей, перенесённых из квалификации</span></h2></div>
    <div class="table-scroll" id="leagueTable"></div>
  </section>

  <section class="panel" id="tourPanel">
    <div class="panel-head">
      <h2>Таблица после тура <span class="hint" id="tourHint"></span></h2>
      <div class="controls">
        <button class="btn" id="prevTour" type="button" title="Предыдущий тур">←</button>
        <span class="tour-val" id="tourVal"></span>
        <button class="btn" id="nextTour" type="button" title="Следующий тур">→</button>
      </div>
    </div>
    <input type="range" id="tourSlider" min="1" max="1" step="1" value="1">
    <div class="table-scroll" id="tourTable"></div>
  </section>

  <section class="panel" id="racePanel">
    <div class="panel-head">
      <h2>Гонка по турам <span class="hint" id="raceHint"></span></h2>
      <div class="controls">
        <button class="btn" id="topBtn" type="button">Топ-8</button>
        <button class="btn" id="allBtn" type="button">Все линии</button>
        <button class="btn" id="noneBtn" type="button">Скрыть все</button>
      </div>
    </div>
    <div class="legend" id="legend"></div>
    <div class="chart-box" id="chartBox"><div class="chart-tip" id="tip"></div></div>
  </section>

  <section class="panel" id="btPanel">
    <div class="panel-head"><h2>Рейтинг силы <span class="hint">Bradley–Terry по исходам матчей</span></h2></div>
    <div class="table-scroll" id="bt"></div>
    <div class="note">«Сила» 0–100 — относительная оценка внутри этапа: учитываются не только победы, но и сила соперников. «Ожид. очки» — сумма вероятностей по модели (2 за победу, 1 за ничью); «Δ очков» = факт минус ожидание: плюс — набрал больше, чем предсказывала модель.</div>
  </section>

  <section class="panel" id="cmpPanel">
    <div class="panel-head"><h2>Сравнение этапов</h2></div>
    <div class="cmp" id="cmp"></div>
    <div class="note" id="cmpnote"></div>
  </section>

  <section class="panel" id="splitPanel">
    <div class="panel-head"><h2>Разделение на лиги</h2></div>
    <div class="splits" id="splits"></div>
    <div class="note" id="splitnote"></div>
  </section>

  <footer id="footer"></footer>
</main>
<script>
const DATA = __DATA__;
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt2 = v => v === null || v === undefined ? '—' : Number(v).toFixed(2).replace('.', ',');
const NS = 'http://www.w3.org/2000/svg';
const PALETTE = ['#58a6ff','#f0883e','#3fb950','#f85149','#bc8cff','#d29922','#39c5cf','#ff7b72',
  '#a5d6ff','#7ee787','#ffa657','#d2a8ff','#56d364','#ff9bce','#79c0ff','#e3b341'];
const COLOR = {};
DATA.players.forEach((p, i) => { COLOR[p.name] = PALETTE[i % PALETTE.length]; });
function findTourIdx(t) {
  if (!DATA.tourTables) return -1;
  return DATA.tourTables.findIndex(x => x.tour === t);
}
const state = {
  visible: new Set((DATA.split && DATA.split.top ? DATA.split.top : DATA.players).map(p => p.name)),
  tourSel: DATA.tourTables ? DATA.tourTables.length - 1 : 0,
  get tour() { return DATA.tourTables ? DATA.tourTables[this.tourSel].tour : null; },
};
(function initTourFromHash() {
  if (!DATA.tourTables) return;
  const m = location.hash.match(/(?:^#|&)t=(\d+)/);
  if (!m) return;
  const i = findTourIdx(+m[1]);
  if (i >= 0) state.tourSel = i;
})();
function writeTourHash() {
  if (!DATA.tourTables) return;
  try { history.replaceState(null, '', '#t=' + state.tour); } catch (e) {}
}

function medal(place) {
  if (place === 1) return '🥇';
  if (place === 2) return '🥈';
  if (place === 3) return '🥉';
  return '';
}
function leagueTag(name) {
  if (!DATA.split) return '';
  if (DATA.split.top.includes(name)) return '<span class="tag v">Высшая</span>';
  if (DATA.split.bottom.includes(name)) return '<span class="tag p">Первая</span>';
  return '';
}

function plural(n, forms) {
  const a = Math.abs(n) % 100, b = a % 10;
  if (a > 10 && a < 20) return forms[2];
  if (b > 1 && b < 5) return forms[1];
  if (b === 1) return forms[0];
  return forms[2];
}

function renderHeader() {
  $('title').textContent = DATA.title;
  const parts = [
    `${DATA.stats.players} ${plural(DATA.stats.players, ['игрок', 'игрока', 'игроков'])}`,
    `${DATA.stats.matches} ${plural(DATA.stats.matches, ['матч', 'матча', 'матчей'])}`,
    `обновлено ${DATA.generated}`,
    `<a href="${DATA.source}" target="_blank" rel="noopener">источник</a>`,
  ];
  $('meta').innerHTML = parts.join('<span>·</span>');
}

function renderKpis() {
  if (DATA.tables) {
    $('kpiHead').style.display = '';
    $('kpis').innerHTML = '<table class="kv"><thead><tr><th>Название</th><th>Значение</th></tr></thead><tbody>' +
      DATA.kpi.map(k => `<tr><td class="t">${esc(k.label)}</td><td class="v"><b>${esc(k.value)}</b>` +
        (k.sub ? `<span class="s">${esc(k.sub)}</span>` : '') + '</td></tr>').join('') +
      '</tbody></table>';
    return;
  }
  $('kpis').innerHTML = DATA.kpi.map(k =>
    `<div class="kpi"><div class="v">${esc(k.value)}</div><div class="l">${esc(k.label)}</div>` +
    `<div class="s">${esc(k.sub)}</div></div>`).join('');
}

function renderRecords() {
  if (DATA.tables) {
    $('records').innerHTML = '<table class="kv"><thead><tr><th>Название</th><th>Значение</th></tr></thead><tbody>' +
      DATA.records.map(r => `<tr><td class="t">${esc(r.title)}</td><td class="v"><b>${esc(r.value)}</b>` +
        (r.sub ? `<span class="s">${esc(r.sub)}</span>` : '') + '</td></tr>').join('') +
      '</tbody></table>';
    return;
  }
  $('records').innerHTML = DATA.records.map(r =>
    `<div class="card"><div class="t">${esc(r.title)}</div><div class="v">${esc(r.value)}</div>` +
    `<div class="s">${esc(r.sub)}</div></div>`).join('');
}

function renderBoard() {
  if (!$("board")) return;
  const showBt = DATA.showBt !== false;
  const rows = DATA.players.map(p => {
    const d = p.ptsDelta;
    const dcls = d > 0 ? 'pos' : d < 0 ? 'neg' : 'muted';
    const dtxt = (d > 0 ? '+' : '') + fmt2(d);
    return `<tr>
      <td class="l name">${medal(p.place)} ${esc(p.name)}${leagueTag(p.name)}</td>
      <td>${p.place}</td>
      <td>${p.g}</td><td>${p.w}</td><td>${p.d}</td><td>${p.l}</td>
      <td>${p.gf}:${p.ga}</td>
      <td class="${p.diff > 0 ? 'pos' : p.diff < 0 ? 'neg' : 'muted'}">${p.diff > 0 ? '+' + p.diff : p.diff}</td>
      <td><b>${p.pts}</b></td>
      <td>${fmt2(p.ppm)}</td>
      <td>${fmt2(p.avgFor)}</td>
      <td>${fmt2(p.avgAg)}</td>
      ${showBt ? `<td>${p.strength.toFixed(0)}</td>` : ''}
    </tr>`;
  }).join('');
  $('board').innerHTML = `<table><thead><tr>
    <th class="l">Игрок</th><th>Место</th><th title="Игры">И</th><th title="Победы">В</th>
    <th title="Ничьи">Н</th><th title="Поражения">П</th><th>Шайбы</th><th>РШ</th>
    <th>Очки</th><th title="Очки за матч">Очки/игра</th>
    <th title="Средние забитые">Ср. заб.</th><th title="Средние пропущенные">Ср. проп.</th>
    ${showBt ? '<th title="Рейтинг силы, 0–100">Сила</th>' : ''}
  </tr></thead><tbody>${rows}</tbody></table>`;
}

function renderCarried() {
  const C = DATA.carried;
  const panel = $('carriedPanel');
  if (!C || !C.cells) { if (panel) panel.style.display = 'none'; return; }
  const n = C.order.length;
  const head = '<div class="mm" style="grid-template-columns:190px repeat(' + n + ',minmax(34px,1fr))">' +
    '<div class="hdr"></div>' + C.order.map((_, i) => `<div class="hdr">${i + 1}</div>`).join('');
  const rows = C.order.map((name, i) => {
    const cells = C.cells[i].map((c, j) => {
      if (i === j) return '<div class="c self"></div>';
      if (!c) return '<div class="c"></div>';
      const [a, b] = c;
      const cls = a > b ? 'w' : a < b ? 'l' : 'd';
      const opp = C.order[j];
      return `<div class="c ${cls}" title="${esc(name)} — ${esc(opp)}: ${a}:${b} (квалификация)">${a}:${b}</div>`;
    }).join('');
    return `<div class="rowlbl">${i + 1}. ${esc(name)}</div>${cells}`;
  }).join('');
  $('carried').innerHTML = head + rows + '</div>';
}

function renderLeagueTable() {
  const panel = $('leagueTablePanel');
  if (!DATA.leagueTable || !DATA.leagueRows || !panel) return;
  panel.style.display = '';
  const rows = DATA.leagueRows.map(p =>
    `<tr><td>${p.place}</td><td class="l name">${esc(p.name)}</td>` +
    `<td>${p.g}</td><td>${p.w}</td><td>${p.d}</td><td>${p.l}</td>` +
    `<td>${p.gf}:${p.ga}</td><td><b>${p.pts}</b></td></tr>`).join('');
  $('leagueTable').innerHTML = `<table><thead><tr><th>Место</th><th class="l">Игрок</th>` +
    `<th title="Игры">И</th><th>В</th><th>Н</th><th>П</th><th>Шайбы</th><th>Очки</th></tr></thead>` +
    `<tbody>${rows}</tbody></table>`;
}

function renderMap() {
  const M = DATA.matrix;
  const n = M.order.length;
  const head = '<div class="mm" style="grid-template-columns:190px repeat(' + n + ',minmax(34px,1fr))">' +
    '<div class="hdr"></div>' + M.order.map((_, i) => `<div class="hdr">${i + 1}</div>`).join('');
  const rows = M.order.map((name, i) => {
    const cells = M.cells[i].map((c, j) => {
      if (i === j) return '<div class="c self"></div>';
      if (!c) return '<div class="c"></div>';
      const [a, b] = c;
      const cls = a > b ? 'w' : a < b ? 'l' : 'd';
      const opp = M.order[j];
      return `<div class="c ${cls}" title="${esc(name)} — ${esc(opp)}: ${a}:${b}">${a}:${b}</div>`;
    }).join('');
    return `<div class="rowlbl">${i + 1}. ${esc(name)}</div>${cells}`;
  }).join('');
  $('map').innerHTML = head + rows + '</div>';
}

/* ---------------- гонка по турам ---------------- */
function renderTagLegend() {
  $('legend').innerHTML = DATA.players.map(p =>
    `<button type="button" class="lg ${state.visible.has(p.name) ? '' : 'off'}" data-n="${esc(p.name)}">` +
    `<span class="sw" style="background:${COLOR[p.name]}"></span>${esc(p.name)}</button>`).join('');
  $('legend').querySelectorAll('.lg').forEach(el => el.addEventListener('click', () => {
    const n = el.dataset.n;
    if (state.visible.has(n)) state.visible.delete(n); else state.visible.add(n);
    renderTagLegend(); renderChart();
  }));
}

const CH_W = 900, CH_H = 420, PAD = { l: 36, r: 16, t: 16, b: 30 };
function svgEl(tag, attrs) {
  const el = document.createElementNS(NS, tag);
  for (const k in attrs) el.setAttribute(k, attrs[k]);
  return el;
}
let chartGeom = null;

function renderChart() {
  if (!DATA.race) return;
  const box = $('chartBox');
  box.querySelectorAll('svg').forEach(el => el.remove());
  const R = DATA.race;
  const names = R.order, n = names.length, T = R.tours.length;
  const x = i => T > 1 ? PAD.l + i * (CH_W - PAD.l - PAD.r) / (T - 1) : (CH_W - PAD.l - PAD.r) / 2 + PAD.l;
  const y = p => n > 1 ? PAD.t + (p - 1) * (CH_H - PAD.t - PAD.b) / (n - 1) : (CH_H - PAD.t - PAD.b) / 2 + PAD.t;
  chartGeom = { x, y };
  const svg = svgEl('svg', { class: 'chart', viewBox: `0 0 ${CH_W} ${CH_H}` });
  const cap = svgEl('text', { x: 11, y: (PAD.t + CH_H - PAD.b) / 2, fill: '#7f8ea3', 'font-size': 11,
    'text-anchor': 'middle', transform: `rotate(-90 11 ${(PAD.t + CH_H - PAD.b) / 2})` });
  cap.textContent = 'место';
  svg.appendChild(cap);
  for (let p = 1; p <= n; p++) {
    svg.appendChild(svgEl('line', { x1: PAD.l, y1: y(p), x2: CH_W - PAD.r, y2: y(p), stroke: '#222b37' }));
    const t = svgEl('text', { x: PAD.l - 8, y: y(p) + 4, fill: '#7f8ea3', 'font-size': 11, 'text-anchor': 'end' });
    t.textContent = p; svg.appendChild(t);
  }
  R.tours.forEach((tour, i) => {
    svg.appendChild(svgEl('line', { x1: x(i), y1: PAD.t, x2: x(i), y2: CH_H - PAD.b, stroke: '#1c232d' }));
    const every = Math.ceil(T / 14);
    if (T <= 15 || i % every === 0 || i === T - 1) {
      const t = svgEl('text', { x: x(i), y: CH_H - PAD.b + 16, fill: '#7f8ea3', 'font-size': 11, 'text-anchor': 'middle' });
      t.textContent = tour; svg.appendChild(t);
    }
  });
  if (DATA.tourTables) {
    const selI = Math.max(0, Math.min(T - 1, state.tourSel));
    svg.appendChild(svgEl('line', { x1: x(selI), y1: PAD.t, x2: x(selI), y2: CH_H - PAD.b,
      stroke: '#58a6ff', 'stroke-dasharray': '4 5', 'stroke-width': 1.2, opacity: .55 }));
  }
  for (const name of names) {
    if (!state.visible.has(name)) continue;
    const color = COLOR[name];
    const pts = R.pos[name].map((p, i) => `${x(i)},${y(p)}`).join(' ');
    svg.appendChild(svgEl('polyline', { points: pts, fill: 'none', stroke: color, 'stroke-width': 2,
      'stroke-linejoin': 'round', 'stroke-linecap': 'round', opacity: .95 }));
    R.pos[name].forEach((p, i) => {
      const selDot = i === state.tourSel;
      svg.appendChild(svgEl('circle', { cx: x(i), cy: y(p), r: selDot ? 4.2 : 2.6, fill: color,
        stroke: selDot ? '#0e1116' : 'none', 'stroke-width': selDot ? 1.4 : 0 }));
    });
  }
  const hover = svgEl('g', { id: 'hoverLayer' });
  svg.appendChild(hover);
  const over = svgEl('rect', { x: PAD.l, y: PAD.t, width: CH_W - PAD.l - PAD.r, height: CH_H - PAD.t - PAD.b,
    fill: 'transparent', style: 'cursor:crosshair' });
  svg.appendChild(over);
  const tip = $('tip');
  over.addEventListener('mousemove', ev => {
    const rect = svg.getBoundingClientRect();
    const sx = (ev.clientX - rect.left) / rect.width * CH_W;
    let i = T > 1 ? Math.round((sx - PAD.l) / ((CH_W - PAD.l - PAD.r) / (T - 1))) : 0;
    i = Math.max(0, Math.min(T - 1, i));
    hover.innerHTML = '';
    hover.appendChild(svgEl('line', { x1: x(i), y1: PAD.t, x2: x(i), y2: CH_H - PAD.b, stroke: '#8d9bad', 'stroke-dasharray': '3 4', opacity: .6 }));
    const items = names.filter(nm => state.visible.has(nm))
      .map(nm => ({ nm, p: R.pos[nm][i], pts: R.pts ? R.pts[nm][i] : null }))
      .sort((a, b) => a.p - b.p);
    items.forEach(it => {
      hover.appendChild(svgEl('circle', { cx: x(i), cy: y(it.p), r: 4.4, fill: 'none', stroke: COLOR[it.nm], 'stroke-width': 2 }));
    });
    tip.innerHTML = `<div class="tt">После тура ${R.tours[i]}</div>` + items.map(it =>
      `<div class="row"><span class="nm"><span class="sw" style="display:inline-block;width:9px;height:9px;border-radius:2px;background:${COLOR[it.nm]};margin-right:6px"></span>${esc(it.nm)}</span><b>${it.p} место${it.pts != null ? ' · ' + it.pts + ' очк.' : ''}</b></div>`).join('');
    tip.classList.add('show');
    const boxRect = box.getBoundingClientRect();
    let left = ev.clientX - boxRect.left + box.scrollLeft + 14;
    let top = ev.clientY - boxRect.top + box.scrollTop + 12;
    const maxLeft = box.scrollLeft + box.clientWidth;
    if (left + tip.offsetWidth > maxLeft - 4) left = ev.clientX - boxRect.left + box.scrollLeft - tip.offsetWidth - 14;
    const maxTop = box.scrollTop + box.clientHeight;
    if (top + tip.offsetHeight > maxTop) top = maxTop - tip.offsetHeight - 4;
    tip.style.left = Math.max(2, left) + 'px';
    tip.style.top = Math.max(2, top) + 'px';
  });
  over.addEventListener('mouseleave', () => { hover.innerHTML = ''; tip.classList.remove('show'); });
  box.appendChild(svg);
}

function renderBt() {
  if (!$("bt")) return;
  const rows = DATA.bt.map(x => {
    const d = x.ptsDelta;
    const dcls = d > 0 ? 'pos' : d < 0 ? 'neg' : 'muted';
    const dtxt = (d > 0 ? '+' : '') + fmt2(d);
    const dp = x.place - x.expPlace;
    const dpcls = dp > 0 ? 'neg' : dp < 0 ? 'pos' : 'muted';
    const dptxt = dp > 0 ? '+' + dp : String(dp);
    return `<tr>
      <td class="l name">${medal(x.place)} ${esc(x.name)}</td>
      <td>${x.gamesW}/${x.gamesP}</td>
      <td>${x.strength.toFixed(0)}</td>
      <td class="l"><div class="bar"><i style="width:${x.strength}%"></i></div></td>
      <td>${x.expPlace}</td>
      <td><b>${x.place}</b></td>
      <td class="${dpcls}">${dptxt}</td>
      <td>${x.pts}</td>
      <td>${fmt2(x.expPts)}</td>
      <td class="${dcls}">${dtxt}</td>
    </tr>`;
  }).join('');
  $('bt').innerHTML = `<table><thead><tr>
    <th class="l">Игрок</th><th>Победы/игры</th><th>Сила</th><th class="l">Шкала</th>
    <th>Ожид. место</th><th>Факт</th><th title="Факт минус ожидание: плюс — ниже модели">Δ места</th>
    <th>Очки</th><th title="Ожидаемые очки по модели">Ожид. очки</th>
    <th title="Факт минус ожидание">Δ очков</th>
  </tr></thead><tbody>${rows}</tbody></table>`;
}

function renderComparison() {
  if (!$("cmp")) return;
  const C = DATA.compare || [];
  const keys = [
    ['players', 'Игроков', v => v],
    ['matches', 'Матчей', v => v],
    ['avgGoals', 'Шайб за матч', v => Number(v).toFixed(2).replace('.', ',')],
    ['drawShare', 'Ничьих, %', v => Number(v).toFixed(0) + '%'],
  ];
  $('cmp').innerHTML = keys.map(([k, label, f]) =>
    `<div class="cmpcard"><div class="t">${esc(label)}</div><div class="vals">` +
    C.map(s => `<span>${esc(s.short)} <b>${esc(f(s.stats[k]))}</b></span>`).join('') +
    `</div></div>`).join('');
  $('cmpnote').textContent = 'Этапы: ' + C.map(s => `${s.short} — ${s.title}`).join(' · ');
}

function renderSplits() {
  const S = DATA.split;
  if (!S) return;
  const card = (title, arr) =>
    `<div class="split"><h3>${esc(title)}</h3>` + arr.map(p =>
      `<div class="row"><span>${p.place}. ${esc(p.name)}</span><span class="pl">${p.pts} очк.</span></div>`).join('') + '</div>';
  $('splits').innerHTML = card(S.topTitle, S.top) + card(S.bottomTitle, S.bottom);
  $('splitnote').textContent = S.note || '';
}

function renderFooter() {
  $('footer').innerHTML =
    `Источник: <a href="${DATA.source}">${esc(DATA.source)}</a>. ` +
    (DATA.matchesSource && DATA.matchesSource !== DATA.source
      ? `Туры: <a href="${DATA.matchesSource}">${esc(DATA.matchesSource)}</a>. ` : '') +
    `Страница сгенерирована ${DATA.generated}.`;
}

function renderTourTable() {
  if (!DATA.tourTables || !DATA.tourTables.length) return;
  const idx = state.tourSel;
  const T = DATA.tourTables[idx];
  const prev = idx > 0 ? DATA.tourTables[idx - 1] : null;
  const prevPos = {};
  if (prev) prev.rows.forEach(r => { prevPos[r.name] = r.place; });
  const n = DATA.tourTables.length;
  $('tourHint').textContent = `после ${T.tour} тура · сыграно ${T.played} из ${DATA.stats.matches} матчей`;
  $('tourVal').textContent = `Тур ${T.tour} из ${n}`;
  const slider = $('tourSlider');
  slider.max = n;
  slider.value = idx + 1;
  slider.style.setProperty('--p', (idx / Math.max(1, n - 1) * 100) + '%');
  $('prevTour').disabled = idx === 0;
  $('nextTour').disabled = idx === n - 1;
  const rows = T.rows.map(r => {
    const d = prev ? (prevPos[r.name] - r.place) : 0;
    const dcls = d > 0 ? 'pos' : d < 0 ? 'neg' : 'muted';
    const dtext = d === 0 ? '—' : (d > 0 ? '▲' + d : '▼' + (-d));
    return `<tr>
      <td class="l name">${medal(r.place)} ${esc(r.name)}${leagueTag(r.name)}</td>
      <td>${r.place}</td>
      <td class="${dcls}">${dtext}</td>
      <td>${r.g}</td><td>${r.w}</td><td>${r.d}</td><td>${r.l}</td>
      <td>${r.gf}:${r.ga}</td>
      <td class="${r.diff > 0 ? 'pos' : r.diff < 0 ? 'neg' : 'muted'}">${r.diff > 0 ? '+' + r.diff : r.diff}</td>
      <td><b>${r.pts}</b></td>
    </tr>`;
  }).join('');
  $('tourTable').innerHTML = `<table><thead><tr>
    <th class="l">Игрок</th><th>Место</th><th title="Изменение места за тур">Δ</th>
    <th title="Игры">И</th><th title="Победы">В</th><th title="Ничьи">Н</th>
    <th title="Поражения">П</th><th>Шайбы</th><th>РШ</th><th>Очки</th>
  </tr></thead><tbody>${rows}</tbody></table>`;
}

function setTour(idx) {
  if (!DATA.tourTables || !DATA.tourTables.length) return;
  state.tourSel = Math.max(0, Math.min(DATA.tourTables.length - 1, idx));
  renderTourTable();
  renderChart();
  writeTourHash();
}

function render() {
  renderHeader(); renderKpis(); renderRecords(); renderBoard(); renderMap();
  const tp = $('tourPanel');
  if (DATA.tourTables && DATA.tourTables.length) {
    renderTourTable();
    writeTourHash();
  } else if (tp) {
    tp.style.display = 'none';
  }
  const rp = $('racePanel');
  if (DATA.race) {
    $('raceHint').textContent = `${DATA.race.tours.length} туров · клик по имени — скрыть линию`;
    renderTagLegend();
    renderChart();
  } else {
    rp.style.display = 'none';
  }
  if (DATA.split) { renderSplits(); }
  else {
    const sp = $('splitPanel'); if (sp) sp.style.display = 'none';
    const tb = $('topBtn'); if (tb) tb.style.display = 'none';
  }
  renderCarried(); renderLeagueTable(); renderBt(); renderComparison(); renderFooter();
}

$('tourSlider') && $('tourSlider').addEventListener('input', e => setTour(+e.target.value - 1));
$('prevTour') && $('prevTour').addEventListener('click', () => setTour(state.tourSel - 1));
$('nextTour') && $('nextTour').addEventListener('click', () => setTour(state.tourSel + 1));
window.addEventListener('hashchange', () => {
  if (!DATA.tourTables) return;
  const m = location.hash.match(/(?:^#|&)t=(\d+)/);
  if (!m) return;
  const i = findTourIdx(+m[1]);
  if (i >= 0) { state.tourSel = i; renderTourTable(); renderChart(); }
});

$('allBtn') && $('allBtn').addEventListener('click', () => {
  state.visible = new Set(DATA.players.map(p => p.name));
  renderTagLegend(); renderChart();
});
$('topBtn') && $('topBtn').addEventListener('click', () => {
  state.visible = new Set((DATA.split && DATA.split.top ? DATA.split.top : DATA.players).map(p => p.name));
  renderTagLegend(); renderChart();
});
$('noneBtn') && $('noneBtn').addEventListener('click', () => {
  state.visible = new Set();
  renderTagLegend(); renderChart();
});
render();
</script>
<a href="kubok.html" style="position:fixed;right:16px;bottom:16px;z-index:999;background:#1c232d;border:1px solid #2a3442;color:#cfe4ff;font:600 12.5px/1 -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;padding:9px 13px;border-radius:999px;text-decoration:none;box-shadow:0 6px 18px rgba(0,0,0,.35);opacity:.92">← Все страницы</a>
</body>
</html>
"""


def build_html(data):
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return TEMPLATE.replace("__TITLE__", html_mod.escape(data["title"])).replace("__DATA__", payload)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main():
    ap = argparse.ArgumentParser(description="Дашборд аналитики круговой квалификации Scorpion.")
    ap.add_argument("--stage", default="24444", help="номер этапа (по умолчанию 24444)")
    ap.add_argument("--file", help="локально сохранённая страница /table/ или /matches/")
    ap.add_argument("--title", help="заголовок страницы")
    ap.add_argument("--top", type=int, default=8, help="сколько верхних мест идёт в Высшую лигу")
    ap.add_argument("--leagues", default="24445,24446", help="этапы для сравнения, через запятую")
    ap.add_argument("--group", help="группа этапа: номер (1,2,…) или часть названия")
    ap.add_argument("--no-split", action="store_true",
                    help="не показывать разделение на лиги (для страниц самих лиг)")
    ap.add_argument("--no-bt", action="store_true", help="не показывать рейтинг силы")
    ap.add_argument("--no-compare", action="store_true", help="не показывать сравнение этапов")
    ap.add_argument("--carried-from", metavar="STAGE",
                    help="этап, из которого перенесены результаты (напр. 24566 для лиг)")
    ap.add_argument("--league-table", action="store_true",
                    help="добавить таблицу по результатам игр в лиге")
    ap.add_argument("--tables", action="store_true",
                    help="показывать «Общую информацию» и «Рекорды» таблицами")
    ap.add_argument("--summary-bottom", action="store_true",
                    help="перенести «Общую информацию» и «Рекорды» вниз страницы")
    ap.add_argument("--no-board", action="store_true", help="не показывать лидерборд")
    ap.add_argument("--swap-map-tour", action="store_true",
                    help="поменять местами «Карту матчей» и «Таблицу после тура»")
    ap.add_argument("--league-file", action="append", default=[], metavar="ID=PATH")
    ap.add_argument("-o", "--out", default="qualification-analytics.html")
    ap.add_argument("--no-open", dest="open_browser", action="store_false")
    ap.set_defaults(open_browser=True)
    args = ap.parse_args()

    league_files = {}
    for item in args.league_file:
        if "=" in item:
            k, v = item.split("=", 1)
            league_files[k.strip()] = v.strip()

    data = load_qualification(args)
    if not data["players"] or not data["matches"]:
        raise SystemExit("Не удалось разобрать данные этапа (нужна страница /table/ или /matches/).")

    A = analyze(data)
    players = A["players"]

    league_table = None
    if args.league_table:
        names_all = [p["name"] for p in players]
        cutoff = len(names_all) - 1  # первый круг (перенесённые) — туры 1..N-1
        st_l = {nm: dict(g=0, w=0, d=0, l=0, gf=0, ga=0, pts=0) for nm in names_all}
        for m in data["matches"]:
            if m["tour"] <= cutoff:
                continue
            a, b = data["players"][m["p1"]], data["players"][m["p2"]]
            x, y = m["g1"], m["g2"]
            if x is None:
                continue
            for nm in (a, b):
                st_l[nm]["g"] += 1
            st_l[a]["gf"] += x; st_l[a]["ga"] += y
            st_l[b]["gf"] += y; st_l[b]["ga"] += x
            if x > y:
                st_l[a]["w"] += 1; st_l[b]["l"] += 1; st_l[a]["pts"] += 2
            elif x < y:
                st_l[b]["w"] += 1; st_l[a]["l"] += 1; st_l[b]["pts"] += 2
            else:
                st_l[a]["d"] += 1; st_l[b]["d"] += 1
                st_l[a]["pts"] += 1; st_l[b]["pts"] += 1
        rows = sorted(st_l.items(), key=lambda kv: (-kv[1]["pts"], -(kv[1]["gf"] - kv[1]["ga"]), -kv[1]["gf"]))
        league_table = [{"place": i, "name": nm, "g": v["g"], "w": v["w"], "d": v["d"],
                         "l": v["l"], "gf": v["gf"], "ga": v["ga"], "pts": v["pts"]}
                        for i, (nm, v) in enumerate(rows, 1)]

    carried = None
    if args.carried_from:
        names = {p["name"] for p in players}
        try:
            raw = sr.fetch_url(HOST + args.carried_from + "/matches/")
            raw = raw.replace("&nbsp;", " ").replace("\xa0", " ")
            c_title, c_groups = sr.parse_matches_page(raw)
            items = []
            for m in c_groups[0]["matches"]:
                p1, p2 = c_groups[0]["players"][m["p1"]], c_groups[0]["players"][m["p2"]]
                if p1 in names and p2 in names and m["g1"] is not None:
                    items.append({"tour": m["tour"], "p1": p1, "p2": p2,
                                  "g1": m["g1"], "g2": m["g2"]})
            items.sort(key=lambda x: (x["tour"], x["p1"], x["p2"]))
            order_names = [p["name"] for p in players]
            idx = {nm: i for i, nm in enumerate(order_names)}
            cells = [[None] * len(order_names) for _ in order_names]
            for it in items:
                i, j = idx[it["p1"]], idx[it["p2"]]
                cells[i][j] = [it["g1"], it["g2"]]
                cells[j][i] = [it["g2"], it["g1"]]
            carried = {"title": c_title, "matches": items,
                       "order": order_names, "cells": cells}
            print(f"  перенесённые результаты из этапа {args.carried_from}: {len(items)} матчей")
        except Exception as e:  # noqa: BLE001
            print(f"  не удалось загрузить перенесённые результаты: {e}", file=sys.stderr)
    top_n = min(args.top, len(players))
    top = players[:top_n]
    bottom = players[top_n:]

    main_short = data["title"].split(" - ")[-1] if " - " in data["title"] else data["title"]
    compare = load_league_metrics(args.leagues, league_files)
    cmp_list = []
    qual_stats = A["stats"]
    cmp_list.append({"short": main_short, "title": data["title"], "stats": qual_stats})
    for c in compare:
        short = c["title"].split(" - ")[-1] if " - " in c["title"] else c["title"]
        cmp_list.append({"short": short, "title": c["title"], "stats": c,
                         "participants": c["participants"]})

    split = None
    if not args.no_split:
        note = ""
        if len(compare) == 2:
            sets_ok = all(
                set(c["participants"]) == set(p["name"] for p in (top if i == 0 else bottom))
                for i, c in enumerate(compare)
            )
            note = ("Составы лиг совпали с итоговой таблицей квалификации: "
                    f"1–{top_n} место → {compare[0]['title'].split(' - ')[-1]}, "
                    f"ниже → {compare[1]['title'].split(' - ')[-1]}."
                    if sets_ok else
                    "Составы лиг не полностью совпали с топ-{} квалификации — проверьте вручную.".format(top_n))
        split = {
            "topTitle": f"Места 1–{top_n} → Высшая лига",
            "bottomTitle": f"Места {top_n + 1}–{len(players)} → Первая лига",
            "top": [{"name": p["name"], "place": p["place"], "pts": p["pts"]} for p in top],
            "bottom": [{"name": p["name"], "place": p["place"], "pts": p["pts"]} for p in bottom],
            "note": note,
        }

    title = args.title or (data["title"] + " — аналитика")
    out = {
        "title": title,
        "source": f"{HOST}{args.stage}/table/",
        "matchesSource": f"{HOST}{args.stage}/matches/",
        "generated": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "stats": qual_stats,
        "kpi": A["kpi"], "records": A["records"],
        "players": players, "matrix": A["matrix"], "race": A["race"],
        "tourTables": A["tourTables"],
        "bt": A["bt"], "compare": cmp_list, "split": split,
        "showBt": not args.no_bt, "showCompare": not args.no_compare,
        "tables": args.tables, "carried": carried, "leagueTable": args.league_table,
        "leagueRows": league_table,
    }
    page = build_html(out)
    if args.no_bt:
        page = re.sub(r'\n  <section class="panel" id="btPanel">.*?</section>\n', '\n', page, flags=re.S)
    if args.no_compare:
        page = re.sub(r'\n  <section class="panel" id="cmpPanel">.*?</section>\n', '\n', page, flags=re.S)
    if args.swap_map_tour:
        m1 = re.search(r'\n  <section class="panel">\s*<div class="panel-head"><h2>Карта матчей.*?</section>\n',
                       page, flags=re.S)
        m2 = re.search(r'\n  <section class="panel" id="tourPanel">.*?</section>\n', page, flags=re.S)
        if m1 and m2:
            a, b = m1.group(0), m2.group(0)
            page = page.replace(a, '__MAP_BLOCK__', 1)
            page = page.replace(b, a, 1)
            page = page.replace('__MAP_BLOCK__', b, 1)
    if args.no_split:
        page = re.sub(r'\n  <section class="panel" id="splitPanel">.*?</section>\n', '\n', page, flags=re.S)
    if args.no_board:
        page = re.sub(r'\n  <section class="panel">\s*<div class="panel-head"><h2>Лидерборд.*?</section>\n',
                      '\n', page, flags=re.S)
    if args.summary_bottom:
        blocks = []
        for pat in [r'\n  <section class="panel">\s*<div class="panel-head" id="kpiHead".*?</section>\n',
                    r'\n  <section class="panel">\s*<div class="panel-head"><h2>Рекорды</h2></div>.*?</section>\n']:
            m = re.search(pat, page, flags=re.S)
            if m:
                blocks.append(m.group(0))
                page = page.replace(m.group(0), '\n', 1)
        if blocks:
            page = page.replace('\n</main>', ''.join(blocks) + '\n</main>', 1)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(page)

    print(f"Этап: {data['title']}")
    print(f"  игроков {qual_stats['players']}, матчей {qual_stats['matches']}, "
          f"шайб/матч {qual_stats['avgGoals']}, ничьих {qual_stats['drawShare']}%")
    if data["tours"]:
        print(f"  туров: {len(data['tours'])} (гонка по турам включена)")
    else:
        print("  туры недоступны — гонка по турам не включена")
    print(f"  чемпион: {qual_stats['champion']} ({qual_stats['championPts']} очков)")
    if split and split.get("note"):
        print("  " + split["note"])
    print(f"Готово: {os.path.abspath(args.out)}")
    if args.open_browser:
        try:
            import webbrowser
            webbrowser.open("file://" + os.path.abspath(args.out))
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
