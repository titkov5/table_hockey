#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
playoff_analytics.py — дашборд аналитики плей-офф по Google-таблице.

Собирает:
  • KPI и рекорды турнира;
  • лидерборд игроков (серии, игры, шайбы, клатч);
  • карту всех серий по играм и путь каждого игрока;
  • апсеты по посевам и график «посев → итоговое место»;
  • сравнение с регулярным чемпионатом (подтягивает таблицы с сайта);
  • рейтинг силы Bradley–Terry по играм;
  • сравнение лиг.

Пример:
    python3 playoff_analytics.py "https://docs.google.com/spreadsheets/d/<id>/edit#gid=0"

Нужны файлы рядом: sheet_playoff.py и scorpion_table.py (парсер таблицы и сети).
"""

import argparse
import html as html_mod
import json
import math
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sheet_playoff as sp        # noqa: E402
import scorpion_table as st       # noqa: E402


def name_key(name):
    """Ключ для сопоставления имён независимо от порядка слов."""
    return " ".join(sorted(re.sub(r"\s+", " ", name.strip().lower()).split()))

ROUND_ORDER = ["WB1", "WB2", "LB1", "LB2", "LB3", "GF"]
ROUND_SHORT = {
    "WB1": "1/2 верхней",
    "WB2": "финал верхней",
    "LB1": "нижняя R1",
    "LB2": "нижняя R2",
    "LB3": "финал нижней",
    "GF": "гранд-финал",
}
DEFAULT_STAGES = {"высш": "24445", "перв": "24446"}

# --------------------------------------------------------------------------
# Данные: таблица плей-офф
# --------------------------------------------------------------------------


def winner_of(b):
    if b["w1"] > b["w2"]:
        return b["p1"]
    if b["w2"] > b["w1"]:
        return b["p2"]
    return None


def loser_of(b):
    w = winner_of(b)
    return None if w is None else (b["p2"] if w == b["p1"] else b["p1"])


def seed_from_labels(b):
    """Посев из подписи: «Пара 1: 1 и 4 место», «5 место…» -> (1,4)/(5,None)."""
    s = (b.get("label") or "") + " " + (b.get("label2") or "")
    s = s.lower()
    m = re.search(r"пара\s*\d+\s*:\s*(\d+)\s*и\s*(\d+)", s)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d+)\s*место", s)
    if m:
        return int(m.group(1)), None
    return None, None


def load_playoff(source):
    sheets = sp.load_sheet(source)
    leagues = []
    for name, grid in sheets:
        blocks = sp.find_blocks(grid)
        if len(blocks) < 6:
            continue
        roles, places = sp.build_bracket(blocks)
        best_of = max(max(b["w1"], b["w2"]) for b in blocks)
        title = name
        if 1 in grid and grid[1].get(1):
            title = str(grid[1][1]).strip()
        title = re.sub(r"\s*плей-офф\s*$", "", title, flags=re.I).strip() or name

        series = []
        for role in ROUND_ORDER:
            for b in roles.get(role, []):
                s1, s2 = seed_from_labels(b)
                series.append({
                    "role": role, "roundShort": ROUND_SHORT[role],
                    "label": sp.short_label(b),
                    "p1": b["p1"], "p2": b["p2"],
                    "games": b["games"], "w1": b["w1"], "w2": b["w2"],
                    "winner": winner_of(b), "loser": loser_of(b),
                    "seed1": s1, "seed2": s2,
                })
        leagues.append({
            "title": title, "sheet": name, "bestOf": best_of,
            "places": places, "series": series,
        })
    return leagues


# --------------------------------------------------------------------------
# Регулярный чемпионат с сайта
# --------------------------------------------------------------------------


def stage_for(title, overrides):
    low = title.lower()
    for key, sid in overrides.items():
        if key in low:
            return sid
    for key, sid in DEFAULT_STAGES.items():
        if key in low:
            return sid
    return None


def parse_results_tables(raw):
    """Сводные таблицы со страницы /results/ -> [[{name,g,w,d,l,gf,ga,pts}]]."""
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
            rows.append({
                "name": cells[1], "g": int(cells[2]), "w": int(cells[3]),
                "d": int(cells[4]), "l": int(cells[5]),
                "gf": int(diff.group(1)), "ga": int(diff.group(2)),
                "pts": int(cells[7]),
            })
        if rows:
            out.append(rows)
    return out


def load_regular(stage_id):
    url = f"https://th.sportscorpion.com/rus/tournament/stage/{stage_id}/results/"
    raw = st.fetch_url(url)
    tables = parse_results_tables(raw)
    rows = tables[0] if tables else []
    h1 = re.findall(r"<h1[^>]*>(.*?)</h1>", raw, re.S)
    title = re.sub(r"<[^>]+>", "", h1[0]).strip() if h1 else ""
    title = re.sub(r"\s*-\s*Таблицы\s*$", "", title)
    out = []
    for i, r in enumerate(rows, 1):
        out.append({
            "place": i, "name": r["name"], "g": r["g"], "w": r["w"],
            "d": r["d"], "l": r["l"], "gf": r["gf"], "ga": r["ga"], "pts": r["pts"],
        })
    return {"stage": stage_id, "url": url, "title": title, "rows": out,
            "by_name": {r["name"]: r for r in out},
            "by_key": {name_key(r["name"]): r for r in out}}


# --------------------------------------------------------------------------
# Аналитика
# --------------------------------------------------------------------------


def goals(series):
    return sum(a + b for m in series for a, b in m["games"])


def game_list(series):
    """Все игры с контекстом (серия, номер игры)."""
    out = []
    for m in series:
        for i, (a, b) in enumerate(m["games"], 1):
            out.append({"series": m, "n": i, "a": a, "b": b})
    return out


def compute(league, regular):
    series = league["series"]
    best_of = league["bestOf"]
    places = league["places"]
    names = []
    for m in series:
        for p in (m["p1"], m["p2"]):
            if p not in names:
                names.append(p)
    # посева: из регулярки, иначе из подписей
    seed = {}
    if regular:
        for n in names:
            r = regular["by_key"].get(name_key(n))
            if r:
                seed[n] = r["place"]
            else:
                print(f"  ! {n}: нет в регулярке (имена не совпали)", file=sys.stderr)
    for m in series:
        if m["p1"] not in seed and m.get("seed1"):
            seed[m["p1"]] = m["seed1"]
        if m["p2"] not in seed and m.get("seed2"):
            seed[m["p2"]] = m["seed2"]

    place = {}
    for i, key in enumerate(["1", "2", "3", "4"]):
        if places.get(key):
            place[places[key]] = i + 1
    for n in places.get("5-6", []) or []:
        place.setdefault(n, 5)

    players = {}
    for n in names:
        players[n] = {
            "name": n, "seed": seed.get(n), "place": place.get(n),
            "seriesW": 0, "seriesP": 0, "gamesW": 0, "gamesP": 0,
            "gf": 0, "ga": 0, "clutchW": 0, "clutchP": 0,
            "firstW": 0, "firstP": 0, "best": None, "worst": None,
            "path": [],
        }
    all_games = []
    comebacks = []
    for m in series:
        p1, p2 = m["p1"], m["p2"]
        players[p1]["seriesP"] += 1
        players[p2]["seriesP"] += 1
        if m["winner"]:
            players[m["winner"]]["seriesW"] += 1
        # клатч: игры, где кто-то в одной победе от серии
        w1 = w2 = 0
        for i, (a, b) in enumerate(m["games"], 1):
            if max(w1, w2) == best_of - 1:
                for p in (p1, p2):
                    players[p]["clutchP"] += 1
                if a > b:
                    players[p1]["clutchW"] += 1
                elif b > a:
                    players[p2]["clutchW"] += 1
            if i == 1:
                for p in (p1, p2):
                    players[p]["firstP"] += 1
                if a > b:
                    players[p1]["firstW"] += 1
                elif b > a:
                    players[p2]["firstW"] += 1
            players[p1]["gamesP"] += 1
            players[p2]["gamesP"] += 1
            players[p1]["gf"] += a; players[p1]["ga"] += b
            players[p2]["gf"] += b; players[p2]["ga"] += a
            if a > b:
                players[p1]["gamesW"] += 1
            elif b > a:
                players[p2]["gamesW"] += 1
            d = a - b
            for p, dd in ((p1, d), (p2, -d)):
                g = {"score": (a, b) if p == p1 else (b, a),
                     "opp": p2 if p == p1 else p1}
                if players[p]["best"] is None or dd > players[p]["best"]["diff"]:
                    players[p]["best"] = {"score": g["score"], "opp": g["opp"], "diff": dd}
                if players[p]["worst"] is None or dd < players[p]["worst"]["diff"]:
                    players[p]["worst"] = {"score": g["score"], "opp": g["opp"], "diff": dd}
            all_games.append({"a": a, "b": b, "p1": p1, "p2": p2,
                              "series": m, "n": i})
            if a > b:
                w1 += 1
            elif b > a:
                w2 += 1
        # камбэк: победитель по ходу серии проигрывал
        if m["winner"]:
            wX = wY = 0
            deficit = 0
            for a, b in m["games"]:
                own = a if m["winner"] == p1 else b
                opp = b if m["winner"] == p1 else a
                if own > opp:
                    wX += 1
                elif opp > own:
                    wY += 1
                deficit = max(deficit, wY - wX)
            if deficit > 0:
                # худший счёт по ходу серии (от лица победителя)
                ox = oy = 0
                worst = (0, 0)
                best_diff = 0
                for a, b in m["games"]:
                    own = a if m["winner"] == p1 else b
                    opp = b if m["winner"] == p1 else a
                    if own > opp:
                        ox += 1
                    elif opp > own:
                        oy += 1
                    if ox - oy < best_diff:
                        best_diff = ox - oy
                        worst = (ox, oy)
                comebacks.append({"player": m["winner"], "opp": m["loser"],
                                  "deficit": deficit, "w": max(m["w1"], m["w2"]),
                                  "l": min(m["w1"], m["w2"]),
                                  "from": f"{worst[0]}:{worst[1]}",
                                  "round": ROUND_SHORT[m["role"]]})
        # путь игроков
        for p, opp, w_self, w_opp in ((p1, p2, m["w1"], m["w2"]), (p2, p1, m["w2"], m["w1"])):
            players[p]["path"].append({
                "round": ROUND_SHORT[m["role"]],
                "opp": opp, "w": w_self, "l": w_opp,
                "won": m["winner"] == p,
                "games": " ".join(f"{a}:{b}" if p == p1 else f"{b}:{a}" for a, b in m["games"]),
            })

    for n, v in players.items():
        v["diff"] = v["gf"] - v["ga"]
        v["avgFor"] = round(v["gf"] / v["gamesP"], 2) if v["gamesP"] else 0
        v["avgAg"] = round(v["ga"] / v["gamesP"], 2) if v["gamesP"] else 0
        if v["seed"] and v["place"]:
            v["placeDelta"] = v["seed"] - v["place"]  # + значит поднялся
        else:
            v["placeDelta"] = None
        r = regular["by_key"].get(name_key(n)) if regular else None
        if r:
            v["regular"] = dict(r, avgFor=round(r["gf"] / r["g"], 2) if r["g"] else 0,
                                avgAg=round(r["ga"] / r["g"], 2) if r["g"] else 0)
            v["scoringDelta"] = round(v["avgFor"] - v["regular"]["avgFor"], 2)
        else:
            v["regular"] = None
            v["scoringDelta"] = None

    # апсеты
    upsets = []
    for m in series:
        s1, s2 = seed.get(m["p1"]), seed.get(m["p2"])
        if m["winner"] and s1 and s2:
            ws = s1 if m["winner"] == m["p1"] else s2
            ls = s2 if m["winner"] == m["p1"] else s1
            if ws > ls:
                upsets.append({"round": ROUND_SHORT[m["role"]],
                               "winner": m["winner"], "loser": m["loser"],
                               "ws": ws, "ls": ls, "w": max(m["w1"], m["w2"]),
                               "l": min(m["w1"], m["w2"])})
    upsets.sort(key=lambda u: -(u["ws"] - u["ls"]))

    # KPI
    games = game_list(series)
    total_goals = goals(series)
    shut = sum(1 for g in games if g["a"] == 0 or g["b"] == 0)
    big = sum(1 for g in games if abs(g["a"] - g["b"]) >= 5)
    sweeps = [m for m in series if min(m["w1"], m["w2"]) == 0]
    one_goal = sum(1 for g in games if abs(g["a"] - g["b"]) == 1)
    gf_sorted = sorted(players.values(), key=lambda p: -p["gf"])
    diff_sorted = sorted(players.values(), key=lambda p: -p["diff"])
    champion = places.get("1")
    final = next((m for m in series if m["role"] == "GF"), None)
    kpi = [
        {"label": "Серий", "value": len(series), "sub": f"игр {len(games)}"},
        {"label": "Шайб за игру", "value": f"{total_goals / len(games):.2f}".replace(".", ","),
         "sub": f"всего {total_goals}"},
        {"label": "Средняя серия", "value": f"{len(games) / len(series):.1f}".replace(".", ","),
         "sub": f"до {best_of} побед"},
        {"label": "«На ноль»", "value": f"{shut / len(games) * 100:.0f}%",
         "sub": f"{shut} игр из {len(games)}"},
        {"label": "Сухие серии", "value": len(sweeps), "sub": f"{len(sweeps)} из {len(series)}"},
        {"label": "Камбэки", "value": len(comebacks),
         "sub": ", ".join(c["player"].split()[0] for c in comebacks) or "—"},
    ]
    # рекорды
    longest = max(series, key=lambda m: len(m["games"]))
    biggest = max(games, key=lambda g: abs(g["a"] - g["b"]))
    most_goals_game = max(games, key=lambda g: g["a"] + g["b"])
    most_goals_series = max(goals([m]) for m in series)
    records = []
    b = biggest
    records.append({
        "title": "Крупнейшая победа",
        "value": f'{b["a"]}:{b["b"]}',
        "sub": f'{b["series"]["p1"]} — {b["series"]["p2"]} · {ROUND_SHORT[b["series"]["role"]]}',
    })
    g = most_goals_game
    records.append({
        "title": "Самая результативная игра",
        "value": f'{g["a"]}:{g["b"]}',
        "sub": f'шайб {g["a"] + g["b"]} · {ROUND_SHORT[g["series"]["role"]]}',
    })
    records.append({
        "title": "Самая длинная серия",
        "value": f'{max(longest["w1"], longest["w2"])}:{min(longest["w1"], longest["w2"])}',
        "sub": f'{longest["p1"]} — {longest["p2"]} · {len(longest["games"])} игр',
    })
    records.append({
        "title": "Самая результативная серия",
        "value": f'{most_goals_series} шайб',
        "sub": "сумма по всем играм серии",
    })
    if comebacks:
        c = max(comebacks, key=lambda x: x["deficit"])
        records.append({
            "title": "Камбэк турнира",
            "value": f'{c["from"]} → {c["w"]}:{c["l"]}',
            "sub": f'{c["player"]} — {c["opp"]} · {c["round"]}',
        })
    top_scorer = gf_sorted[0]
    records.append({
        "title": "Больше всех шайб",
        "value": f'{top_scorer["gf"]}:{top_scorer["ga"]}',
        "sub": top_scorer["name"],
    })
    records.append({
        "title": "Лучшая разница шайб",
        "value": f'{diff_sorted[0]["diff"]:+d}',
        "sub": diff_sorted[0]["name"],
    })
    if final:
        records.append({
            "title": "Гранд-финал",
            "value": f'{final["w1"]}:{final["w2"]}',
            "sub": f'{final["p1"]} — {final["p2"]}',
        })

    bt = bradley_terry(players, series)
    return {
        "kpi": kpi,
        "records": records,
        "players": sorted(players.values(),
                          key=lambda p: (p["place"] or 99, -p["seriesW"])),
        "upsets": upsets,
        "comebacks": comebacks,
        "bt": bt,
        "stats": {
            "series": len(series), "games": len(games), "goals": total_goals,
            "avgGoals": round(total_goals / len(games), 2),
            "avgLength": round(len(games) / len(series), 2),
            "shutShare": round(shut / len(games) * 100, 1),
            "bigShare": round(big / len(games) * 100, 1),
            "oneGoalShare": round(one_goal / len(games) * 100, 1),
            "sweeps": len(sweeps),
            "comebacks": len(comebacks),
            "champion": champion,
            "championSeed": seed.get(champion),
        },
    }


def bradley_terry(players, series):
    """Оценка силы по исходам игр (Bradley–Terry, с прайором от нулевых серий)."""
    names = list(players)
    r = {n: 1.0 for n in names}
    wins = {n: 1.0 for n in names}      # прайор, чтобы игрок без побед не давал 0
    pairs = {}
    for m in series:
        for a, b in m["games"]:
            if a == b:
                wins[m["p1"]] += 0.5
                wins[m["p2"]] += 0.5
            else:
                w, l = (m["p1"], m["p2"]) if a > b else (m["p2"], m["p1"])
                wins[w] += 1.0
            key = tuple(sorted((m["p1"], m["p2"])))
            pairs[key] = pairs.get(key, 0) + 1
    for _ in range(300):
        nr = {}
        for n in names:
            denom = 0.0
            for (x, y), cnt in pairs.items():
                if n not in (x, y):
                    continue
                other = y if n == x else x
                denom += cnt / (r[n] + r[other])
            nr[n] = wins[n] / denom if denom else r[n]
        gm = math.exp(sum(math.log(max(v, 1e-9)) for v in nr.values()) / len(nr))
        r = {n: max(nr[n] / gm, 1e-9) for n in nr}
    logs = {n: math.log(r[n]) for n in names}
    lo, hi = min(logs.values()), max(logs.values())
    strength = {n: (round(100 * (logs[n] - lo) / (hi - lo), 1) if hi > lo else 50.0)
                for n in names}
    order = sorted(names, key=lambda n: -strength[n])
    out = []
    for i, n in enumerate(order, 1):
        p = players[n]
        out.append({
            "name": n, "rating": strength[n],
            "expPlace": i, "place": p["place"],
            "delta": (p["place"] - i) if p["place"] else None,
            "gamesW": p["gamesW"], "gamesP": p["gamesP"],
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
  .tabs{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}
  main{padding:18px 0 40px}
  .panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px 16px 18px;margin-bottom:16px}
  .panel-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px}
  h2{margin:0;font-size:15px;font-weight:600;letter-spacing:.2px}
  h2 .hint{color:var(--muted);font-weight:400;font-size:12.5px;margin-left:8px}
  .btn{background:var(--panel2);color:var(--text);border:1px solid var(--line);border-radius:999px;padding:5px 12px;font-size:12.5px;cursor:pointer;font-family:inherit}
  .btn:hover{border-color:#3d4c60}
  .btn.primary{border-color:rgba(88,166,255,.5);color:#cfe4ff;background:rgba(88,166,255,.12)}

  .kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
  .kpi{background:var(--panel2);border:1px solid var(--line);border-radius:11px;padding:11px 13px}
  .kpi .v{font-size:22px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.2}
  .kpi .l{color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.4px;margin-top:2px}
  .kpi .s{color:#71809a;font-size:11.5px;margin-top:4px}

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
  .muted{color:var(--muted)}
  .pos{color:var(--win)}
  .neg{color:var(--loss)}
  .gold{color:var(--gold);font-weight:700}
  .medal{display:inline-block;min-width:20px}
  .bar{height:8px;border-radius:4px;background:rgba(88,166,255,.22);position:relative;min-width:60px}
  .bar i{position:absolute;left:0;top:0;bottom:0;border-radius:4px;background:var(--accent)}

  /* карта серий */
  .heats{display:flex;flex-direction:column;gap:6px;min-width:560px}
  .hrow{display:grid;grid-template-columns:190px repeat(5,minmax(52px,1fr));gap:5px;align-items:center}
  .hrow .hname{font-size:12.5px;line-height:1.25;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .hrow .hname .r{display:block;color:var(--muted);font-size:10.5px}
  .hcell{border-radius:6px;padding:5px 4px;text-align:center;font-size:12px;font-variant-numeric:tabular-nums;background:#141a22;color:#93a3b7}
  .hcell.win{background:rgba(63,185,80,.14);color:var(--win);font-weight:600}
  .hcell.loss{background:rgba(248,81,73,.13);color:var(--loss)}
  .hcell.draw{background:rgba(210,153,34,.13);color:var(--draw)}
  .hcell.empty{background:transparent;color:#3a4657}
  .hcell.na{background:rgba(255,255,255,.028);color:#3a4657}

  /* путь */
  .paths{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:10px}
  .path{background:var(--panel2);border:1px solid var(--line);border-radius:11px;padding:9px 11px}
  .path .ph{display:flex;align-items:center;gap:8px;margin-bottom:6px}
  .path .pn{font-weight:600;font-size:13.5px}
  .path .pl{color:var(--muted);font-size:11.5px}
  .chips{display:flex;flex-wrap:wrap;gap:5px}
  .chip{font-size:11px;padding:3px 7px;border-radius:6px;background:#141a22;color:#a9b7c9;line-height:1.35}
  .chip b{font-weight:700}
  .chip.won{background:rgba(63,185,80,.12);color:#cdeed6}
  .chip.lost{background:rgba(248,81,73,.11);color:#f3c2bf}
  .chip .rt{color:#71809a;font-size:10px;display:block}

  .two-col{display:grid;grid-template-columns:minmax(300px,1.1fr) minmax(280px,.9fr);gap:14px}
  @media (max-width:860px){.two-col{grid-template-columns:1fr}}
  .uhead{color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.4px;margin-bottom:8px}
  .upsets{display:flex;flex-direction:column;gap:8px}
  .upset{background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:8px 11px;font-size:13px}
  .upset .u1{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.4px}
  .upset .u2{margin-top:2px}
  .upset b{color:#dfe8f4}
  .note{color:var(--muted);font-size:12px;line-height:1.55;margin-top:10px}
  footer{color:#5d6b7d;font-size:12px;line-height:1.6;padding-top:4px;overflow-wrap:anywhere}
  svg.scatter{width:100%;height:auto;display:block}
  .legend{display:flex;gap:14px;flex-wrap:wrap;color:var(--muted);font-size:11.5px;margin-top:6px}
  .legend i{font-style:normal;display:inline-flex;align-items:center;gap:5px}
  .legend .sw{width:9px;height:9px;border-radius:2px}
  .cmp{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px}
  .cmpcard{background:var(--panel2);border:1px solid var(--line);border-radius:11px;padding:10px 12px}
  .cmpcard .t{color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.4px}
  .cmpcard .vals{display:flex;flex-direction:column;gap:3px;margin-top:6px;font-size:12.5px}
  .cmpcard .vals span{display:flex;justify-content:space-between;gap:12px;align-items:baseline}
  .cmpcard .vals b{font-variant-numeric:tabular-nums;font-size:16px}
  @media (max-width:640px){
    h1{font-size:16px}
    .panel{padding:13px 12px 15px}
    .kpi .v{font-size:19px}
  }
  @media print{
    body{background:#fff;color:#000}
    header.top{position:static;background:none}
    .panel,.kpi,.card,.path,.upset,.cmpcard{border-color:#ccc;background:#fff}
  }
</style>
</head>
<body>
<header class="top">
  <div class="wrap">
    <h1 id="title"></h1>
    <div class="meta" id="meta"></div>
    <div class="tabs" id="tabs"></div>
  </div>
</header>
<main class="wrap">
  <section class="panel"><div class="kpis" id="kpis"></div></section>

  <section class="panel">
    <div class="panel-head"><h2>Рекорды <span class="hint" id="recHint"></span></h2></div>
    <div class="cards" id="records"></div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Лидерборд игроков</h2></div>
    <div class="table-scroll" id="board"></div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Карта серий <span class="hint">все игры всех серий</span></h2></div>
    <div class="table-scroll" id="heat"></div>
    <div class="legend">
      <i><span class="sw" style="background:var(--win)"></span>победа первого игрока</i>
      <i><span class="sw" style="background:var(--loss)"></span>победа второго</i>
      <i>в клетке — счёт игры</i>
    </div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Путь к финалу</h2></div>
    <div class="paths" id="paths"></div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Посев → итоговое место <span class="hint" id="seedHint"></span></h2></div>
    <div class="two-col">
      <div><svg class="scatter" id="scatter" viewBox="0 0 520 380"></svg></div>
      <div>
        <div class="uhead">Обыграли фаворитов</div>
        <div class="upsets" id="upsets"></div>
        <div class="note">Фаворит — игрок с лучшим (меньшим) посевом по итогам регулярного
          чемпионата. Здесь собраны победы игроков, которые были посеяны ниже.</div>
      </div>
    </div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Плей-офф vs регулярный чемпионат <span class="hint" id="regHint"></span></h2></div>
    <div class="table-scroll" id="regtable"></div>
    <div class="note" id="regnote"></div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Рейтинг силы <span class="hint">Bradley–Terry по исходам игр</span></h2></div>
    <div class="table-scroll" id="bt"></div>
    <div class="note">Оценка по всем сыгранным играм: сильнее тот, кто чаще выигрывал у сильных соперников. Выборка маленькая (десятки игр), поэтому рейтинг — ориентир, а не приговор.</div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Сравнение лиг</h2></div>
    <div class="cmp" id="cmp"></div>
    <div class="note" id="cmpnote"></div>
  </section>

  <footer id="footer"></footer>
</main>
<script>
const DATA = __DATA__;
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const state = { li: 0 };
const ROUNDS = ['WB1','WB2','LB1','LB2','LB3','GF'];
const fmt2 = v => v === null || v === undefined ? '—' : v.toFixed(2).replace('.', ',');

function readHash() {
  const m = location.hash.match(/(?:^#|&)l=(\d+)/);
  if (m) { const v = +m[1]; if (v >= 1 && v <= DATA.leagues.length) return v - 1; }
  return 0;
}
function writeHash() { try { history.replaceState(null, '', '#l=' + (state.li + 1)); } catch (e) {} }

function renderHeader() {
  $('title').textContent = DATA.title;
  $('meta').innerHTML = [
    `${DATA.leagues.length} лиги`,
    (DATA.leagues.every(L => L.regular) ? 'с регулярным чемпионатом'
      : `регулярка: ${DATA.leagues.filter(L => L.regular).length} из ${DATA.leagues.length}`),
    `обновлено ${DATA.generated}`,
    `<a href="${DATA.source}" target="_blank" rel="noopener">таблица</a>`,
  ].join('<span>·</span>');
}
function renderTabs() {
  $('tabs').innerHTML = DATA.leagues.map((L, i) =>
    `<button type="button" class="btn ${i === state.li ? 'primary' : ''}" data-i="${i}">${esc(L.title)}</button>`).join('');
  $('tabs').querySelectorAll('.btn').forEach(b => b.addEventListener('click', () => {
    state.li = +b.dataset.i; render(); }));
}

function renderKpis(L) {
  $('kpis').innerHTML = L.kpi.map(k =>
    `<div class="kpi"><div class="v">${esc(k.value)}</div><div class="l">${esc(k.label)}</div>` +
    `<div class="s">${esc(k.sub)}</div></div>`).join('');
}

function renderRecords(L) {
  $('records').innerHTML = L.records.map(r =>
    `<div class="card"><div class="t">${esc(r.title)}</div><div class="v">${esc(r.value)}</div>` +
    `<div class="s">${esc(r.sub)}</div></div>`).join('');
  $('recHint').textContent = `до ${L.bestOf} побед в серии`;
}

function medal(place) {
  if (place === 1) return '🥇';
  if (place === 2) return '🥈';
  if (place === 3) return '🥉';
  return '';
}

function renderBoard(L) {
  const rows = L.players.map(p => {
    const delta = p.placeDelta;
    const dcls = delta > 0 ? 'pos' : delta < 0 ? 'neg' : 'muted';
    const dtext = delta === null ? '—' : (delta > 0 ? '+' + delta : String(delta));
    return `<tr>
      <td class="l name">${medal(p.place)} ${esc(p.name)}</td>
      <td class="muted">${p.seed ?? '—'}</td>
      <td><b>${p.place ?? '—'}</b></td>
      <td>${p.seriesW}/${p.seriesP}</td>
      <td>${p.gamesW}/${p.gamesP}</td>
      <td>${p.gf}:${p.ga}</td>
      <td class="${p.diff > 0 ? 'pos' : p.diff < 0 ? 'neg' : 'muted'}">${p.diff > 0 ? '+' + p.diff : p.diff}</td>
      <td>${p.avgFor.toFixed(2).replace('.', ',')}</td>
      <td>${p.avgAg.toFixed(2).replace('.', ',')}</td>
      <td>${p.clutchW}/${p.clutchP}</td>
      <td class="${dcls}">${dtext}</td>
    </tr>`;
  }).join('');
  $('board').innerHTML = `<table><thead><tr>
    <th class="l">Игрок</th><th title="Посев по итогам регулярки">Посев</th><th>Итог</th>
    <th title="Победы / сыгранные серии">Серии</th><th title="Победы / сыгранные игры">Игры</th>
    <th>Шайбы</th><th>Разница</th><th title="Средние забитые за игру">Ср. заб.</th>
    <th title="Средние пропущенные за игру">Ср. проп.</th>
    <th title="Победы в играх, где кто-то был в одной победе от серии">Клатч</th>
    <th title="Изменение места относительно посева">Δ места</th>
  </tr></thead><tbody>${rows}</tbody></table>`;
}

function renderHeat(L) {
  const rows = L.series.map(m => {
    const cells = [];
    let w1 = 0, w2 = 0;
    for (let i = 0; i < 5; i++) {
      const g = m.games[i];
      if (!g) { cells.push('<div class="hcell na"></div>'); continue; }
      const [a, b] = g;
      const cls = a > b ? 'win' : a < b ? 'loss' : 'draw';
      cells.push(`<div class="hcell ${cls}">${a}:${b}</div>`);
    }
    const score = `${Math.max(m.w1, m.w2)}:${Math.min(m.w1, m.w2)}`;
    return `<div class="hrow">
      <div class="hname" title="${esc(m.p1)} — ${esc(m.p2)}">
        <span class="r">${esc(m.roundShort)}</span>
        ${esc(m.p1)} — ${esc(m.p2)} <span class="muted">(${score})</span>
      </div>${cells.join('')}
    </div>`;
  }).join('');
  const head = `<div class="hrow"><div class="hname muted" style="font-size:11px">Серия</div>` +
    [1, 2, 3, 4, 5].map(n => `<div class="hcell na" style="background:var(--panel2)">И${n}</div>`).join('') + '</div>';
  $('heat').innerHTML = `<div class="heats">${head}${rows}</div>`;
}

function renderPaths(L) {
  $('paths').innerHTML = L.players.map(p => {
    const chips = p.path.map(s =>
      `<span class="chip ${s.won ? 'won' : 'lost'}" title="${esc(s.games)}">
        <span class="rt">${esc(s.round)}</span>
        <b>${s.w}:${s.l}</b> ${esc(s.opp)}</span>`).join('');
    const place = p.place ? `🏁 ${p.place} место` : '';
    return `<div class="path"><div class="ph"><span class="pn">${medal(p.place)} ${esc(p.name)}</span>
      <span class="pl">${esc(place)}</span></div><div class="chips">${chips}</div></div>`;
  }).join('');
}

function renderUpsets(L) {
  const items = L.upsets.map(u =>
    `<div class="upset"><div class="u1">${esc(u.round)}</div>
      <div class="u2"><b>${esc(u.winner)}</b> (посев ${u.ws}) обыграл
      <b>${esc(u.loser)}</b> (посев ${u.ls}) — ${u.w}:${u.l}</div></div>`).join('');
  $('upsets').innerHTML = items ||
    '<div class="upset">Фавориты не проигрывали — посев совпал с итогом.</div>';
}

function renderScatter(L) {
  const svg = $('scatter');
  const W = 520, H = 380, P = { l: 40, r: 18, t: 20, b: 36 };
  const names = L.players.map(p => p.name);
  const maxP = Math.max(...L.players.map(p => p.place || 0), ...L.players.map(p => p.seed || 0), 2);
  const x = s => P.l + (s - 1) / (maxP - 1) * (W - P.l - P.r);
  const y = s => P.t + (s - 1) / (maxP - 1) * (H - P.t - P.b);
  let out = '';
  // сетка
  for (let i = 1; i <= maxP; i++) {
    out += `<line x1="${P.l}" y1="${y(i)}" x2="${W - P.r}" y2="${y(i)}" stroke="#222b37"/>`;
    out += `<text x="${P.l - 8}" y="${y(i) + 4}" fill="#7f8ea3" font-size="11" text-anchor="end">${i}</text>`;
    out += `<text x="${x(i)}" y="${H - P.b + 16}" fill="#7f8ea3" font-size="11" text-anchor="middle">${i}</text>`;
  }
  out += `<line x1="${x(1)}" y1="${y(1)}" x2="${x(maxP)}" y2="${y(maxP)}" stroke="#3d4c60" stroke-dasharray="4 5"/>`;
  out += `<text x="${P.l}" y="${P.t - 6}" fill="#71809a" font-size="11">посев →</text>`;
  out += `<text x="${P.l - 30}" y="${P.t + 10}" fill="#71809a" font-size="11" transform="rotate(-90 ${P.l - 30} ${P.t + 10})">место</text>`;
  const colors = ['#e3b341','#a9b7c9','#c98a5a','#58a6ff','#3fb950','#bc8cff','#39c5cf','#f85149'];
  L.players.forEach((p, i) => {
    if (!p.seed || !p.place) return;
    const cx = x(p.seed), cy = y(p.place);
    const up = p.place < p.seed;
    out += `<circle cx="${cx}" cy="${cy}" r="7" fill="${colors[i % colors.length]}" opacity=".9"/>`;
    const ty = cy - 11 < P.t + 4 ? cy + 16 : cy - 11;
    let anchor = 'middle', tx = cx;
    if (cx < P.l + 30) { anchor = 'start'; tx = cx + 10; }
    else if (cx > W - P.r - 30) { anchor = 'end'; tx = cx - 10; }
    out += `<text x="${tx}" y="${ty}" fill="#c5d2e2" font-size="10" text-anchor="${anchor}">` +
      `${esc(p.name)}</text>`;
  });
  svg.innerHTML = out;
  $('seedHint').textContent = 'точка выше диагонали — игрок поднялся выше посева';
}

function renderRegular(L) {
  const has = L.players.some(p => p.regular);
  $('regHint').textContent = L.regular ? L.regular.title : 'нет данных регулярки';
  if (!has) {
    $('regtable').innerHTML = '<div class="note">Регулярный чемпионат не подтянут — укажите этап вручную (--regular).</div>';
    $('regnote').textContent = '';
    return;
  }
  const rows = L.players.map(p => {
    const r = p.regular;
    if (!r) return `<tr><td class="l name">${medal(p.place)} ${esc(p.name)}</td>` +
      `<td class="muted" colspan="11">нет в регулярке</td></tr>`;
    const sd = p.scoringDelta;
    const sdtxt = sd === null ? '—' : (sd > 0 ? '+' : '') + fmt2(sd);
    const dcls = sd === null ? 'muted' : sd > 0 ? 'pos' : sd < 0 ? 'neg' : 'muted';
    return `<tr>
      <td class="l name">${medal(p.place)} ${esc(p.name)}</td>
      <td>${p.seed ?? '—'}</td>
      <td>${r.g}/${r.w}/${r.d}/${r.l}</td>
      <td>${r.gf}:${r.ga}</td>
      <td>${fmt2(r.avgFor)}</td>
      <td>${fmt2(r.avgAg)}</td>
      <td><b>${p.place ?? '—'}</b></td>
      <td>${p.seriesW}/${p.seriesP}</td>
      <td>${p.gamesW}/${p.gamesP}</td>
      <td>${p.gf}:${p.ga}</td>
      <td>${fmt2(p.avgFor)}</td>
      <td class="${dcls}">${sdtxt}</td>
    </tr>`;
  }).join('');
  $('regtable').innerHTML = `<table><thead>
    <tr>
      <th class="l" rowspan="2">Игрок</th><th rowspan="2">Посев</th>
      <th colspan="4">Регулярный чемпионат</th>
      <th rowspan="2">Итог</th>
      <th colspan="4">Плей-офф</th>
      <th rowspan="2" title="Средние забитые в плей-офф минус в регулярке">Δ ср. заб.</th>
    </tr>
    <tr>
      <th>И/В/Н/П</th><th>Шайбы</th><th>Ср. заб.</th><th>Ср. проп.</th>
      <th>Серии</th><th>Игры</th><th>Шайбы</th><th>Ср. заб.</th>
    </tr></thead><tbody>${rows}</tbody></table>`;
  $('regnote').textContent = L.regular
    ? `Регулярный чемпионат: ${L.regular.title} (этап ${L.regular.stage}). «Δ ср. заб.» — разница средних забитых за игру: плей-офф минус регулярка.`
    : '';
}

function renderBt(L) {
  const rows = L.bt.map(x => {
    const d = x.delta;
    const dcls = d === null ? 'muted' : d > 0 ? 'neg' : d < 0 ? 'pos' : 'muted';
    const dtxt = d === null ? '—' : (d > 0 ? '+' : '') + d;
    return `<tr>
      <td class="l name">${medal(x.place)} ${esc(x.name)}</td>
      <td>${x.gamesW}/${x.gamesP}</td>
      <td>${Math.round(x.rating)}</td>
      <td class="l"><div class="bar"><i style="width:${x.rating}%"></i></div></td>
      <td>${x.expPlace}</td>
      <td><b>${x.place ?? '—'}</b></td>
      <td class="${dcls}">${dtxt}</td>
    </tr>`;
  }).join('');
  $('bt').innerHTML = `<table><thead><tr>
    <th class="l">Игрок</th><th>Победы/игры</th>
    <th title="Сила по Bradley–Terry, 0–100">Сила</th><th class="l">Шкала</th>
    <th title="Место по рейтингу силы">Ожид. место</th><th>Факт</th>
    <th title="Факт минус ожидание: плюс — выступил ниже модели, минус — выше">Δ</th>
  </tr></thead><tbody>${rows}</tbody></table>`;
}

function renderComparison() {
  const keys = [
    ['series', 'Серий', v => v],
    ['games', 'Игр', v => v],
    ['avgGoals', 'Шайб за игру', v => v.toFixed(2).replace('.', ',')],
    ['avgLength', 'Игр в серии', v => v.toFixed(2).replace('.', ',')],
    ['shutShare', '«На ноль», %', v => v.toFixed(0) + '%'],
    ['oneGoalShare', 'Игр с разницей 1', v => v.toFixed(0) + '%'],
    ['bigShare', 'Разгромов (5+), %', v => v.toFixed(0) + '%'],
    ['comebacks', 'Камбэков', v => v],
  ];
  const Ls = DATA.leagues;
  $('cmp').innerHTML = keys.map(([k, label, f]) =>
    `<div class="cmpcard"><div class="t">${esc(label)}</div><div class="vals">` +
    Ls.map(L => `<span>${esc(L.title)} <b>${esc(f(L.stats[k]))}</b></span>`).join('') +
    `</div></div>`).join('');
  const champs = Ls.map(L => `${L.stats.champion} (посев ${L.stats.championSeed ?? '—'})`);
  $('cmpnote').textContent = 'Чемпионы: ' + champs.join(' · ');
}

function renderFooter() {
  const L = DATA.leagues[state.li];
  $('footer').innerHTML =
    `Лига: ${esc(L.title)} · источник таблицы: <a href="${DATA.source}">${esc(DATA.source)}</a>` +
    (L.regular ? ` · регулярка: <a href="${L.regular.url}">${esc(L.regular.title)}</a>` : '') +
    `. Страница сгенерирована ${DATA.generated}.`;
}

function render() {
  renderHeader(); renderTabs();
  const L = DATA.leagues[state.li];
  renderKpis(L); renderRecords(L); renderBoard(L); renderHeat(L); renderPaths(L);
  renderScatter(L); renderUpsets(L); renderRegular(L); renderBt(L);
  renderComparison(); renderFooter();
  writeHash();
}
window.addEventListener('hashchange', () => {
  const i = readHash();
  if (i !== state.li) { state.li = i; render(); }
});
state.li = readHash();
render();
</script>
<a href="index.html" style="position:fixed;right:16px;bottom:16px;z-index:999;background:#1c232d;border:1px solid #2a3442;color:#cfe4ff;font:600 12.5px/1 -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;padding:9px 13px;border-radius:999px;text-decoration:none;box-shadow:0 6px 18px rgba(0,0,0,.35);opacity:.92">← Все страницы</a>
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
    ap = argparse.ArgumentParser(description="Дашборд аналитики плей-офф.")
    ap.add_argument("source", nargs="?", help="ссылка на Google-таблицу или путь к .xlsx")
    ap.add_argument("--file", help="локальный .xlsx")
    ap.add_argument("--title", help="заголовок страницы")
    ap.add_argument("--regular", action="append", default=[],
                    metavar="КЛЮЧ=ЭТАП", help="этап регулярки, напр. --regular высш=24445")
    ap.add_argument("--no-regular", action="store_true", help="не подтягивать регулярку")
    ap.add_argument("-o", "--out", default="playoff-analytics.html")
    ap.add_argument("--no-open", dest="open_browser", action="store_false")
    ap.set_defaults(open_browser=True)
    args = ap.parse_args()

    source = args.file or args.source
    if not source:
        ap.error("нужна ссылка на таблицу или --file файл.xlsx")

    overrides = {}
    for item in args.regular:
        if "=" in item:
            k, v = item.split("=", 1)
            overrides[k.strip().lower()] = v.strip()

    leagues = load_playoff(source)
    if not leagues:
        raise SystemExit("Не нашёл листов с плей-офф сеткой.")

    out_leagues = []
    for L in leagues:
        regular = None
        if not args.no_regular:
            sid = stage_for(L["title"], overrides)
            if sid:
                try:
                    regular = load_regular(sid)
                except SystemExit as e:
                    print(f"  ! регулярка для «{L['title']}» не загрузилась: {e}", file=sys.stderr)
        if regular:
            # проверка посевов
            for m in L["series"]:
                for p, s in ((m["p1"], m.get("seed1")), (m["p2"], m.get("seed2"))):
                    rr = regular["by_key"].get(name_key(p))
                    if s and rr and rr["place"] != s:
                        print(f"  ! {L['title']}: посев {p} из подписи {s}, "
                              f"в регулярке {rr['place']}", file=sys.stderr)
        A = compute(L, regular)
        lstats = A["stats"]
        out_leagues.append({
            "title": L["title"], "bestOf": L["bestOf"],
            "regular": {k: regular[k] for k in ("stage", "url", "title")} if regular else None,
            "kpi": A["kpi"], "records": A["records"],
            "players": A["players"], "series": L["series"],
            "upsets": A["upsets"], "bt": A["bt"], "stats": lstats,
        })

    print(f"Лиг: {len(out_leagues)}")
    for L in out_leagues:
        print(f"  {L['title']}: серий {L['stats']['series']}, игр {L['stats']['games']}, "
              f"шайб/игра {L['stats']['avgGoals']}, чемпион {L['stats']['champion']} "
              f"(посев {L['stats']['championSeed']})")
        for x in L["upsets"]:
            print(f"    обыграл фаворита: {x['winner']} (посев {x['ws']}) — {x['loser']} (посев {x['ls']}) {x['w']}:{x['l']}")

    title = args.title or "Плей-офф — аналитика"
    sites = [L["regular"]["url"] for L in out_leagues if L["regular"]]
    data = {
        "title": title,
        "html_title": title,
        "source": source,
        "generated": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "leagues": out_leagues,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(build_html(data))
    print(f"Готово: {os.path.abspath(args.out)}")
    if args.open_browser:
        try:
            import webbrowser
            webbrowser.open("file://" + os.path.abspath(args.out))
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
