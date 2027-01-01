#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
progress_dashboard.py — «Прогресс игроков» по турнирам в Самаре (2026).

Берёт все матчи этапов Scorpion, считает:
  • Elo-рейтинг по всем играм (единая шкала, хронологически);
  • прогресс по турнирам: Δ рейтинга, смена дивизиона, место/процентиль, очки;
  • игру: голы за/против, разницу, долю упорных/«на ноль»/крупных, стабильность;
  • плей-офф: серии, финалы, титулы;
  • динамику внутри турнира (гонка по турам: средняя позиция, 2-я половина);
  • силу соперников, ожидаемые очки и перебор/недобор.

Чайный Кубок (8385) не учитывается; 3 этап Куйбышева — без дублей первого
круга лиг (перенесённые результаты не считаются дважды).

Запуск: python3 scripts/progress_dashboard.py
"""

import argparse
import html
import json
import math
import os
import re
import sys
import urllib.request
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scorpion_rounds as sr          # noqa: E402
import qualification_analytics as qa  # noqa: E402
import stage3_playoff as sp           # noqa: E402

HOST = "https://th.sportscorpion.com/rus/tournament/stage/"

# Порядок этапов внутри турнира: сначала круги/квалификация, потом плей-офф.
EVENTS = [
    dict(id="samara2526-3", date="2026-03-01", title="Чемпионат Самары 25/26, 3 этап",
         short="Самара 25/26 · 3 этап",
         rounds=[dict(sid="22715", label="Старт", tier=1),
                 dict(sid="22819", label="Про", tier=2)],
         playoffs=["22821", "22823"], champion_stage="22823"),
    dict(id="samara2526-4", date="2026-03-29", title="Чемпионат Самары 25/26, 4 этап",
         short="Самара 25/26 · 4 этап",
         rounds=[dict(sid="23016", label="Старт", tier=1),
                 dict(sid="23018", label="Про", tier=2)],
         playoffs=["23023", "23024", "23025", "23026"], champion_stage="23025"),
    dict(id="samara2526-5", date="2026-04-19", title="Чемпионат Самары 25/26, 5 этап",
         short="Самара 25/26 · 5 этап",
         rounds=[dict(sid="23185", label="Круг", tier=1.5)],
         playoffs=["23188", "23189", "23194"], champion_stage="23188"),
    dict(id="volga-2026", date="2026-09-06", title="Volga Challenge Cup’26",
         short="Volga Challenge Cup",
         rounds=[dict(sid="23897", label="Квалификация", qual=True),
                 dict(sid="23899", label="Высшая лига", tier=2),
                 dict(sid="23900", label="Первая лига", tier=1)],
         playoffs=["23904", "23905"], champion_stage="23904"),
    dict(id="samara2627-1", date="2026-09-27", title="1 этап Чемпионата Самары 26/27",
         short="Самара 26/27 · 1 этап",
         rounds=[dict(sid="24055", label="Квалификация", qual=True),
                 dict(sid="24060", label="Первая лига", tier=1),
                 dict(sid="24061", label="Высшая лига", tier=2)],
         playoffs=["24068", "24069", "24070"], champion_stage="24069"),
    dict(id="samara2627-2", date="2026-10-25", title="2 этап Чемпионата Самары 26/27",
         short="Самара 26/27 · 2 этап",
         rounds=[dict(sid="24248", label="Круг", qual=True),
                 dict(sid="24252", label="Высшая", tier=2),
                 dict(sid="24253", label="Первая", tier=1)],
         playoffs=["24254", "24250"], champion_stage="24250"),
    dict(id="kubok-2026", date="2026-11-22", title="Кубок Самарской федерации НХ",
         short="Кубок Самарской федерации",
         rounds=[dict(sid="24444", label="Квалификация", qual=True),
                 dict(sid="24445", label="Высшая лига", tier=2),
                 dict(sid="24446", label="Первая лига", tier=1)],
         playoffs=["24454", "24458", "24457", "24460", "24463", "24462", "24461"],
         champion_stage="24460"),
    dict(id="kujbysheva-3", date="2026-12-06", title="3 этап Чемпионата Куйбышева 26/27",
         short="Куйбышева 26/27 · 3 этап",
         rounds=[dict(sid="24566", label="Квалификация", qual=True),
                 dict(sid="24583", label="Высшая лига", tier=2, skip_tours=7),
                 dict(sid="24584", label="Первая лига", tier=1, skip_tours=5)],
         playoffs=["24585", "24586", "24587"], champion_stage="24585"),
]

SCORE_RE = re.compile(r"(\d+)\s*:\s*(\d+)")
TIER_LABEL = {2: "Высший", 1: "Первый", 1.5: "Общий"}


def fetch(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        "Accept-Language": "ru-RU,ru;q=0.9",
        "Referer": "https://th.sportscorpion.com/",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def esc(s):
    return html.escape(str(s))


def game_score(s):
    m = SCORE_RE.search(str(s))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def load_round(sid, skip_tours=0):
    raw = fetch(f"{HOST}{sid}/matches/").replace("&nbsp;", " ").replace("\xa0", " ")
    title, groups = sr.parse_matches_page(raw)
    out = []
    for g in groups:
        players = g["players"]
        ms = [{"tour": m["tour"], "p1": m["p1"], "p2": m["p2"],
               "g1": m["g1"], "g2": m["g2"]}
              for m in g["matches"]
              if m["g1"] is not None and (skip_tours == 0 or m["tour"] > skip_tours)]
        tours = sorted({m["tour"] for m in ms})
        out.append({"name": g.get("name") or "Группа", "players": players,
                    "matches": ms, "tours": tours})
    return title, out


def load_playoff(sid):
    raw = fetch(f"{HOST}{sid}/matches/")
    return sp.parse_sections(raw)


def standings(players, matches):
    s = qa.stats_for(players, matches, upto=None)
    order = qa.rank_order(players, s, matches, upto=None)
    place = {n: i + 1 for i, n in enumerate(order)}
    return s, place, order


def tournament_dynamics(players, matches, tours):
    """Средняя позиция по турам и улучшение во второй половине турнира."""
    if not tours:
        return {}
    pos_lists = {p: [] for p in players}
    for t in tours:
        s = qa.stats_for(players, matches, upto=t)
        order = qa.rank_order(players, s, matches, upto=t)
        place = {n: i + 1 for i, n in enumerate(order)}
        for p in players:
            pos_lists[p].append(place[p])
    out = {}
    for p, arr in pos_lists.items():
        half = len(arr) // 2
        first = sum(arr[:half]) / half if half else sum(arr) / len(arr)
        second = sum(arr[half:]) / (len(arr) - half) if len(arr) - half else first
        out[p] = {"avg": round(sum(arr) / len(arr), 2),
                  "trend": round(first - second, 2),  # плюс — вторая половина лучше
                  "positions": arr}
    return out


def collect():
    events = []
    all_players = set()
    for cfg in EVENTS:
        ev = {"cfg": cfg, "date": cfg["date"], "players": {}, "games": [],
              "qual": {}, "playoff": {}}
        # --- круги/квалификация ---
        for st in cfg["rounds"]:
            _, groups = load_round(st["sid"], st.get("skip_tours", 0))
            for g in groups:
                players = g["players"]
                if not players:
                    continue
                all_players.update(players)
                s, place, order = standings(players, g["matches"])
                n = len(players)
                dyn = {} if st.get("qual") else tournament_dynamics(players, g["matches"], g["tours"])
                if st.get("qual"):
                    for p in players:
                        ev["qual"][p] = {
                            "group": g["name"], "place": place[p], "n": n,
                            "g": s[p]["g"], "w": s[p]["w"], "d": s[p]["d"], "l": s[p]["l"],
                            "gf": s[p]["gf"], "ga": s[p]["ga"], "pts": s[p]["pts"],
                        }
                else:
                    for p in players:
                        ev["players"][p] = {
                            "division": st["label"], "tier": st["tier"],
                            "place": place[p], "n": n,
                            "g": s[p]["g"], "w": s[p]["w"], "d": s[p]["d"], "l": s[p]["l"],
                            "gf": s[p]["gf"], "ga": s[p]["ga"], "pts": s[p]["pts"],
                            "avg": dyn.get(p, {}).get("avg"),
                            "trend": dyn.get(p, {}).get("trend"),
                        }
                for m in sorted(g["matches"], key=lambda x: (x["tour"], x["p1"], x["p2"])):
                    ev["games"].append({"kind": "R", "p1": players[m["p1"]], "p2": players[m["p2"]],
                                        "g1": m["g1"], "g2": m["g2"],
                                        "stage": st["label"], "qual": bool(st.get("qual"))})
        # --- плей-офф ---
        for sid in cfg["playoffs"]:
            try:
                sections = load_playoff(sid)
            except Exception as e:  # noqa: BLE001
                print(f"  ! {cfg['id']} {sid}: {e}", file=sys.stderr)
                continue
            for sname, series in sections:
                low = sname.lower()
                is_final = ("финал" in low) and ("полу" not in low) and ("3" not in low)
                for s in series:
                    p1, p2 = s["p1"], s["p2"]
                    if not s["games"] and not s["score"]:
                        continue
                    all_players.update((p1, p2))
                    played = 0
                    for gs in s["games"]:
                        sc = game_score(gs)
                        if not sc:
                            continue
                        a, b = sc
                        ev["games"].append({"kind": "P", "p1": p1, "p2": p2, "g1": a, "g2": b})
                        played += 1
                    for p, opp, won in ((p1, p2, s["winner"] == p1), (p2, p1, s["winner"] == p2)):
                        d = ev["playoff"].setdefault(p, {"sw": 0, "sl": 0, "fw": 0, "fl": 0,
                                                         "games": 0, "title": False})
                        d["games"] += played
                        if s["winner"] == p:
                            d["sw"] += 1
                        elif s["winner"] == opp:
                            d["sl"] += 1
                        if is_final and s["winner"] in (p1, p2):
                            if s["winner"] == p:
                                d["fw"] += 1
                            else:
                                d["fl"] += 1
        events.append(ev)
    # титулы
    for ev in events:
        csid = ev["cfg"].get("champion_stage")
        if not csid:
            continue
        try:
            sections = load_playoff(csid)
        except Exception:  # noqa: BLE001
            continue
        for sname, series in sections:
            low = sname.lower()
            if "финал" in low and "полу" not in low and "3" not in low and series:
                w = series[0].get("winner")
                if w:
                    ev["playoff"].setdefault(w, {"sw": 0, "sl": 0, "fw": 0, "fl": 0,
                                                 "games": 0, "title": False})
                    ev["playoff"][w]["title"] = True
    return events, sorted(all_players)


def compute(events, players):
    # ---- Elo по всем играм ----
    rating = {}
    for ev in events:
        participants = set(ev["players"]) | set(ev["qual"]) | set(ev["playoff"])
        for p in participants:
            rating.setdefault(p, 1500.0)
        pre = {p: rating[p] for p in participants}
        ev["pre"] = pre
        for gm in ev["games"]:
            p1, p2, g1, g2 = gm["p1"], gm["p2"], gm["g1"], gm["g2"]
            r1, r2 = rating.get(p1, 1500.0), rating.get(p2, 1500.0)
            e1 = 1.0 / (1.0 + 10 ** ((r2 - r1) / 400.0))
            s1 = 1.0 if g1 > g2 else 0.0 if g1 < g2 else 0.5
            k = 20.0
            rating[p1] = r1 + k * (s1 - e1)
            rating[p2] = r2 + k * ((1 - s1) - (1 - e1))
        ev["post"] = {p: rating.get(p, 1500.0) for p in participants}

    # ---- агрегаты по игрокам ----
    prof = {}
    for ev in events:
        for p, d in ev["players"].items():
            q = ev["qual"].get(p)
            po = ev["playoff"].get(p, {})
            row = {
                "date": ev["date"], "event": ev["cfg"]["title"], "short": ev["cfg"]["short"],
                "division": d["division"], "tier": d["tier"], "place": d["place"], "n": d["n"],
                "g": d["g"], "w": d["w"], "d": d["d"], "l": d["l"],
                "gf": d["gf"], "ga": d["ga"], "pts": d["pts"],
                "avg": d.get("avg"), "trend": d.get("trend"),
                "elo_pre": round(ev["pre"].get(p, 1500), 1),
                "elo_post": round(ev["post"].get(p, 1500), 1),
                "qual": ({"place": q["place"], "n": q["n"], "group": q["group"]} if q else None),
                "po": {"sw": po.get("sw", 0), "sl": po.get("sl", 0),
                       "fw": po.get("fw", 0), "fl": po.get("fl", 0),
                       "games": po.get("games", 0), "title": po.get("title", False)},
            }
            # игра и стабильность по матчам своего дивизиона
            ms = []
            if p in ev["players"]:
                # только матчи своего дивизиона (не квалификацию)
                for gm in ev["games"]:
                    if gm["kind"] != "R" or gm.get("qual") or gm.get("stage") != d["division"]:
                        continue
                    a, b, g1, g2 = gm["p1"], gm["p2"], gm["g1"], gm["g2"]
                    if a == p:
                        ms.append((g1, g2, b))
                    elif b == p:
                        ms.append((g2, g1, a))
            margins = [abs(a - b) for a, b, _ in ms]
            n = len(ms)
            mean_m = sum(margins) / n if n else 0
            var = sum((m - mean_m) ** 2 for m in margins) / n if n else 0
            row["one_pct"] = round(100 * sum(1 for m in margins if m == 1) / n, 1) if n else 0
            row["draw_pct"] = round(100 * sum(1 for m in margins if m == 0) / n, 1) if n else 0
            row["shut_pct"] = round(100 * sum(1 for a, b, _ in ms if a == 0 or b == 0) / n, 1) if n else 0
            row["big_pct"] = round(100 * sum(1 for m in margins if m >= 5) / n, 1) if n else 0
            row["sigma"] = round(math.sqrt(var), 2)
            row["ppw"] = round(sum(a for a, _, _ in ms) / n, 2) if n else 0
            row["pap"] = round(sum(b for _, b, _ in ms) / n, 2) if n else 0
            row["diff_pg"] = round(sum(a - b for a, b, _ in ms) / n, 2) if n else 0
            row["ppg"] = round(d["pts"] / d["g"], 2) if d["g"] else 0
            # ожидание/сила соперников/качество побед (только матчи дивизиона)
            exp = 0.0
            sos = []
            qw = wins = badl = 0
            for a, b, opp in ms:
                pr, orr = ev["pre"].get(p, 1500), ev["pre"].get(opp, 1500)
                e = 1.0 / (1.0 + 10 ** ((orr - pr) / 400.0))
                exp += 2 * e
                sos.append(orr)
                if a > b:
                    wins += 1
                    if orr > pr:
                        qw += 1
                elif a < b and orr < pr:
                    badl += 1
            row["exp_pts"] = round(exp, 1)
            row["pts_delta"] = round(d["pts"] - exp, 1)
            row["sos"] = round(sum(sos) / len(sos), 0) if sos else 0
            row["qw"] = qw
            row["wins"] = wins
            row["badl"] = badl
            prof.setdefault(p, []).append(row)

    summary = {}
    for p, rows in prof.items():
        rows.sort(key=lambda r: r["date"])
        first, last = rows[0], rows[-1]
        e0, e1 = first["elo_pre"], last["elo_post"]
        pctl0 = round(100 * (1 - (first["place"] - 1) / max(1, first["n"] - 1)), 0)
        pctl1 = round(100 * (1 - (last["place"] - 1) / max(1, last["n"] - 1)), 0)
        sw = sum(r["po"]["sw"] for r in rows)
        sl = sum(r["po"]["sl"] for r in rows)
        titles = sum(1 for r in rows if r["po"]["title"])
        games = sum(r["g"] for r in rows)
        pgames = sum(r["po"]["games"] for r in rows)
        summary[p] = {
            "events": len(rows), "games": games + pgames,
            "elo0": round(e0, 0), "elo1": round(e1, 0), "delta": round(e1 - e0, 1),
            "tier0": first["tier"], "tier1": last["tier"],
            "div0": first["division"], "div1": last["division"],
            "pctl0": int(pctl0), "pctl1": int(pctl1), "dpctl": int(pctl1 - pctl0),
            "ppg0": first["ppg"], "ppg1": last["ppg"], "dppg": round(last["ppg"] - first["ppg"], 2),
            "sw": sw, "sl": sl, "titles": titles,
            "first": first["date"], "last": last["date"],
        }
    return prof, summary


def build_html(events, players, prof, summary, updated):
    profile_data = {p: prof[p] for p in sorted(prof)}
    payload = json.dumps({"players": profile_data, "summary": summary},
                         ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")

    # ---- таблица «Рейтинг прогресса» ----
    order = sorted([p for p in summary if summary[p]["events"] >= 2],
                   key=lambda p: (-summary[p]["delta"], -summary[p]["events"]))
    rows = []
    for i, p in enumerate(order, 1):
        s = summary[p]
        dc = s["delta"]
        dcls = "pos" if dc > 0 else "neg" if dc < 0 else "muted"
        div = f'{TIER_LABEL.get(s["tier0"], s["tier0"])} → {TIER_LABEL.get(s["tier1"], s["tier1"])}'
        rows.append(
            f'<tr><td>{i}</td><td class="l name">{esc(p)}</td>'
            f'<td>{s["events"]}</td><td>{s["games"]}</td>'
            f'<td class="num">{s["elo0"]:.0f} → {s["elo1"]:.0f}</td>'
            f'<td class="num {dcls}">{dc:+.1f}</td>'
            f'<td>{esc(div)}</td>'
            f'<td class="num {"pos" if s["dpctl"] > 0 else "neg" if s["dpctl"] < 0 else "muted"}">{s["dpctl"]:+d} п.п.</td>'
            f'<td class="num {"pos" if s["dppg"] > 0 else "neg" if s["dppg"] < 0 else "muted"}">{s["dppg"]:+.2f}</td>'
            f'<td>{s["sw"]}–{s["sl"]}</td><td>{s["titles"]}</td></tr>')
    progress_rows = "".join(rows)

    # ---- таблица «Игровые показатели» ----
    ig_rows = []
    for p in sorted(prof, key=lambda x: (-summary[x]["games"], x)):
        rows_p = prof[p]
        n = sum(r["g"] for r in rows_p) or 1
        w = sum(r["w"] for r in rows_p)
        d = sum(r["d"] for r in rows_p)
        gf = sum(r["gf"] for r in rows_p)
        ga = sum(r["ga"] for r in rows_p)
        pts = sum(r["pts"] for r in rows_p)
        one = sum(r["one_pct"] * r["g"] for r in rows_p) / n
        shut = sum(r["shut_pct"] * r["g"] for r in rows_p) / n
        big = sum(r["big_pct"] * r["g"] for r in rows_p) / n
        sig = sum(r["sigma"] * r["g"] for r in rows_p) / n
        avgs = [r["avg"] for r in rows_p if r["avg"] is not None]
        trends = [r["trend"] for r in rows_p if r["trend"] is not None]
        avg_place = round(sum(avgs) / len(avgs), 2) if avgs else None
        trend = round(sum(trends) / len(trends), 2) if trends else None
        sw = sum(r["po"]["sw"] for r in rows_p)
        sl = sum(r["po"]["sl"] for r in rows_p)
        titles = sum(1 for r in rows_p if r["po"]["title"])
        avg_place_s = f"{avg_place:.2f}" if avg_place is not None else "—"
        trend_s = "—" if trend is None else f"{trend:+.2f}"
        trend_cls = "pos" if (trend or 0) > 0 else "neg" if (trend or 0) < 0 else "muted"
        ig_rows.append(
            f'<tr><td class="l name">{esc(p)}</td><td>{n}</td>'
            f'<td>{round(100 * w / n, 1)}%</td>'
            f'<td><b>{pts / n:.2f}</b></td>'
            f'<td>{gf / n:.2f} : {ga / n:.2f}</td>'
            f'<td class="{"pos" if gf > ga else "neg" if gf < ga else "muted"}">{(gf - ga) / n:+.2f}</td>'
            f'<td>{one:.0f}%</td><td>{shut:.0f}%</td><td>{big:.0f}%</td>'
            f'<td>{sig:.2f}</td>'
            f'<td>{avg_place_s}</td>'
            f'<td class="{trend_cls}">{trend_s}</td>'
            f'<td>{sw}–{sl}</td><td>{titles}</td></tr>')
    ig_table = "".join(ig_rows)

    # ---- список игроков для профиля ----
    all_sorted = sorted(summary, key=lambda p: (-summary[p]["delta"], -summary[p]["events"]))
    options = "".join(f'<option value="{esc(p)}">{esc(p)}</option>' for p in all_sorted)

    total_games = sum(len(ev["games"]) for ev in events)
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Прогресс игроков — турниры в Самаре, 2026</title>
<style>
  :root{{--bg:#0e1116;--panel:#161b23;--panel2:#1c232d;--line:#2a3442;--text:#e6edf3;--muted:#8d9bad;--accent:#58a6ff;--win:#3fb950;--draw:#d29922;--loss:#f85149;}}
  *{{box-sizing:border-box}} html,body{{margin:0;padding:0}}
  body{{background:var(--bg);color:var(--text);font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}}
  a{{color:var(--accent);text-decoration:none}} a:hover{{text-decoration:underline}}
  .wrap{{max-width:1240px;margin:0 auto;padding:0 18px}}
  header.top{{padding:36px 0 8px}}
  .back{{display:inline-block;margin-bottom:12px;color:var(--muted);font-size:12.5px}}
  .kicker{{color:var(--accent);font-size:12px;text-transform:uppercase;letter-spacing:1.2px;font-weight:600}}
  h1{{margin:8px 0 10px;font-size:30px;line-height:1.2;font-weight:700}}
  .lead{{color:var(--muted);font-size:15px;max-width:940px}}
  .meta{{color:#71809a;font-size:12.5px;margin-top:12px;display:flex;flex-wrap:wrap;gap:4px 14px}}
  main{{padding:20px 0 40px}}
  .panel{{background:var(--panel);border:1px solid var(--line);border-radius:13px;padding:15px 16px 17px;margin-bottom:16px}}
  .panel-head{{display:flex;align-items:baseline;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:10px}}
  h2{{margin:0;font-size:15px;font-weight:600}} h2 .hint{{color:var(--muted);font-weight:400;font-size:12.5px;margin-left:8px}}
  .table-scroll{{overflow-x:auto}}
  table{{width:100%;border-collapse:collapse;font-size:13px}}
  th,td{{padding:6px 8px;border-bottom:1px solid var(--line);text-align:center;white-space:nowrap}}
  th{{color:var(--muted);font-weight:550;font-size:11px;text-transform:uppercase;letter-spacing:.3px}}
  th.l,td.l{{text-align:left}} td.name{{font-weight:500}}
  tbody tr:hover{{background:rgba(255,255,255,.03)}}
  .pos{{color:#9be3a8}} .neg{{color:#ffb3ae}} .muted{{color:var(--muted)}}
  .num{{font-variant-numeric:tabular-nums}}
  table.small{{font-size:12px}} table.small th,table.small td{{padding:5px 6px}}
  select{{background:var(--panel2);color:var(--text);border:1px solid var(--line);border-radius:9px;padding:7px 10px;font:inherit;font-size:13px}}
  .chart-wrap{{position:relative;margin-top:10px;background:#0f141b;border:1px solid var(--line);border-radius:12px;padding:8px}}
  .chart-wrap svg{{width:100%;height:auto;display:block}}
  .notes{{margin:0;padding-left:18px;color:#b7c5d8;font-size:13px;line-height:1.65}} .notes li{{margin:3px 0}}
  .note{{color:var(--muted);font-size:12px;line-height:1.5;margin-top:8px}}
  .chips{{display:flex;flex-wrap:wrap;gap:7px;margin-top:8px}}
  .chip{{font-size:12px;padding:4px 9px;border-radius:7px;background:rgba(88,166,255,.09);border:1px solid rgba(88,166,255,.2);color:#cfe4ff}}
  footer{{color:#5d6b7d;font-size:12px;line-height:1.7;padding:12px 0 40px;border-top:1px solid var(--line);margin-top:8px}}
  @media (max-width:640px){{h1{{font-size:23px}}}}
</style>
</head>
<body>
<div class="wrap">
  <header class="top">
    <a class="back" href="index.html">← Все турниры</a>
    <div class="kicker">Турниры в Самаре · 2026</div>
    <h1>Прогресс игроков</h1>
    <div class="lead">Как менялись результаты и рейтинг игроков от этапа к этапу: Elo по всем матчам, смена дивизиона,
      места, очки, игра в обороне и атаке, плей-офф и динамика внутри турниров. Чайный Кубок не учитывается.</div>
    <div class="meta">
      <span>турниров: {len(events)}</span><span>игроков: {len({p for ev in events for p in ev["players"]})}</span>
      <span>матчей: {total_games}</span><span>период: 01.03.2026 — 06.12.2026</span>
      <span>обновлено {esc(updated)}</span>
    </div>
  </header>
  <main>
    <section class="panel">
      <div class="panel-head"><h2>Рейтинг прогресса <span class="hint">кто прибавил в рейтинге (Elo) от первого турнира к последнему</span></h2></div>
      <div class="table-scroll"><table>
        <thead><tr><th>#</th><th class="l">Игрок</th><th title="Число турниров">Турн.</th><th title="Все матчи: круги + плей-офф">Матчей</th>
          <th>Рейтинг: старт → финиш</th><th title="Изменение Elo-рейтинга">Δ рейтинга</th>
          <th>Дивизион: первый → последний</th><th title="Изменение процентиля места внутри дивизиона">Δ места</th>
          <th title="Изменение очков за игру (круги)">Δ очков/игру</th><th title="Серии плей-офф: победы–поражения">Плей-офф</th><th title="Победы в финалах главных сеток">Титулы</th></tr></thead>
        <tbody>{progress_rows}</tbody>
      </table></div>
      <div class="note">Учитываются игроки, сыгравшие минимум 2 турнира. Δ рейтинга — главный показатель: Elo учитывает силу соперников и считается по всем матчам (круги + плей-офф). «Δ места» — улучшение процентиля внутри своего дивизиона (п.п. = процентные пункты). «Δ очков/игру» — по матчам кругов/квалификации (без плей-офф).</div>
    </section>

    <section class="panel">
      <div class="panel-head"><h2>Профиль игрока <span class="hint">по турнирам</span></h2>
        <select id="playerSel">{options}</select></div>
      <div class="table-scroll"><div id="profile"></div></div>
      <div class="chart-wrap"><svg id="chart" viewBox="0 0 1000 260"></svg></div>
      <div class="note">Рейтинг — Elo после турнира (до первого турнира — 1500). «Ожид.» — очки, которые модель ожидала по рейтингам до турнира; «Δ» = факт минус ожидание. «Сила соперников» — средний рейтинг соперников до турнира. «Динамика» — насколько лучше вторая половина турнира по средней позиции в гонке по турам (плюс — лучше).</div>
    </section>

    <section class="panel">
      <div class="panel-head"><h2>Игровые показатели <span class="hint">за все турниры</span></h2></div>
      <div class="table-scroll"><table>
        <thead><tr><th class="l">Игрок</th><th>Матчей</th><th title="Доля побед">В, %</th><th>Очки/игру</th>
          <th>Шайбы за : про</th><th>Разница/игру</th><th title="Доля матчей с разницей в 1 гол">1 гол</th>
          <th title="Доля матчей, где одна из сторон не забила">«На ноль»</th><th title="Доля матчей с разницей 5+">5+</th>
          <th title="Среднеквадратичное отклонение разницы шайб">Стабильность</th><th title="Средняя позиция в гонке по турам">Ср. позиция</th>
          <th title="Улучшение во второй половине турнира (плюс — лучше)">Динамика</th><th>Плей-офф</th><th>Титулы</th></tr></thead>
        <tbody>{ig_table}</tbody>
      </table></div>
      <div class="note">Только матчи кругов/квалификации (без плей-офф). «Стабильность» — меньше σ, стабильнее результаты по разнице. «Ср. позиция» и «Динамика» — по гонке по турам (для турниров с турами).</div>
    </section>

    <section class="panel">
      <div class="panel-head"><h2>Как считалось</h2></div>
      <ul class="notes">
        <li><b>Elo</b> — по каждому матчу хронологически: старт 1500, K=20, победа/ничья/поражение; учитываются все игры кругов и плей-офф. Δ рейтинга = рейтинг после последнего турнира минус рейтинг до первого.</li>
        <li><b>Турниры:</b> 3–5 этапы Чемпионата Самары 25/26, Volga Challenge Cup’26, 1–2 этапы Чемпионата Самары 26/27, Кубок Самарской федерации НХ, 3 этап Чемпионата Куйбышева 26/27. Чайный Кубок не учитывается.</li>
        <li><b>Перенос результатов:</b> в лигах 3 этапа Куйбышева первый круг — это матчи квалификации; в Elo и статистике они не считаются дважды (учитывается только второй круг).</li>
        <li><b>Дивизионы:</b> «Высший» = Высшая лига / Про; «Первый» = Первая лига / Старт; «Общий» = Круг (5 этап Самары 25/26).</li>
        <li><b>Плей-офф:</b> серии (победы–поражения) и титулы (победа в финале главной сетки турнира).</li>
      </ul>
    </section>
  </main>
  <footer>Источники: страницы этапов на sportscorpion.com. Страница собрана скриптом <code>scripts/progress_dashboard.py</code>.</footer>
</div>
<script>
const DATA = {payload};
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
const fmt = (v, d=1) => (v === null || v === undefined) ? '—' : Number(v).toFixed(d);
const TIER = {{"2":"Высший","1":"Первый","1.5":"Общий"}};
const SHORT = {{'Самара 25/26 · 3 этап':'С25/26-3','Самара 25/26 · 4 этап':'С25/26-4','Самара 25/26 · 5 этап':'С25/26-5',
  'Volga Challenge Cup':'Volga','Самара 26/27 · 1 этап':'С26/27-1','Самара 26/27 · 2 этап':'С26/27-2',
  'Кубок Самарской федерации':'Кубок','Куйбышева 26/27 · 3 этап':'Куйб. 3 этап'}};
const DIVSHORT = {{'Высшая лига':'Высшая','Первая лига':'Первая'}};

function renderProfile() {{
  const name = $('playerSel').value;
  const rows = DATA.players[name] || [];
  const body = rows.map(r => {{
    const div = r.division + (r.qual ? ` <span class="muted">(квал: ${{r.qual.place}} место, ${{esc(r.qual.group)}})</span>` : '');
    const po = r.po && (r.po.sw || r.po.sl) ? `${{r.po.sw}}–${{r.po.sl}}${{r.po.title ? ' 🏆' : ''}}` : (r.po && r.po.title ? '🏆' : '—');
    const dcls = r.elo_post - r.elo_pre > 0 ? 'pos' : r.elo_post - r.elo_pre < 0 ? 'neg' : 'muted';
    return `<tr><td>${{esc(r.date)}}</td><td class="l">${{esc(SHORT[r.short] || r.short)}}</td><td class="l">${{esc(DIVSHORT[r.division] || r.division)}}${{r.qual ? ` <span class="muted">(квал ${{r.qual.place}})</span>` : ''}}</td>` +
      `<td>${{r.place}} из ${{r.n}}</td><td>${{r.g}}</td><td>${{r.w}}–${{r.d}}–${{r.l}}</td>` +
      `<td><b>${{r.pts}}</b></td>` +
      `<td class="num">${{fmt(r.elo_pre,0)}} → ${{fmt(r.elo_post,0)}}</td>` +
      `<td class="num ${{dcls}}">${{r.elo_post - r.elo_pre >= 0 ? '+' : ''}}${{fmt(r.elo_post - r.elo_pre,1)}}</td>` +
      `<td class="num">${{r.pts_delta >= 0 ? '+' : ''}}${{fmt(r.pts_delta,1)}}</td>` +
      `<td>${{fmt(r.sos,0)}}</td><td>${{r.qw}} / ${{r.wins}}</td><td>${{r.badl}}</td>` +
      `<td>${{po}}</td></tr>`;
  }}).join('');
  $('profile').innerHTML = `<table class="small"><thead><tr><th class="l">Дата</th><th class="l">Турнир</th><th class="l">Дивизион</th>` +
    `<th>Место</th><th>И</th><th>В–Н–П</th><th>Очки</th>` +
    `<th>Рейтинг до → после</th><th>Δ рейтинга</th><th title="Факт минус ожидание">Δ ожид.</th><th title="Средний рейтинг соперников">Сила соп.</th><th title="Победы над игроками с более высоким рейтингом">Поб. сильнее</th><th title="Поражения от игроков с более низким рейтингом">Пораж. слабее</th>` +
    `<th>Плей-офф</th></tr></thead><tbody>${{body}}</tbody></table>`;
  drawChart(rows);
}}

function drawChart(rows) {{
  const svg = $('chart'); const W = 1000, H = 260, L = 52, R = 20, T = 18, B = 34;
  const data = rows.filter(r => r.elo_post !== undefined);
  if (data.length < 2) {{ svg.innerHTML = '<text x="20" y="30" fill="#8d9bad" font-size="13">Мало данных для графика</text>'; return; }}
  const vals = data.flatMap(r => [r.elo_pre, r.elo_post]);
  let lo = Math.floor(Math.min(...vals) / 25) * 25 - 25, hi = Math.ceil(Math.max(...vals) / 25) * 25 + 25;
  const x = i => L + i * (W - L - R) / (data.length - 1);
  const y = v => T + (hi - v) * (H - T - B) / (hi - lo);
  let out = '';
  for (let v = lo; v <= hi; v += 25) {{
    out += `<line x1="${{L}}" y1="${{y(v)}}" x2="${{W-R}}" y2="${{y(v)}}" stroke="#1c232d"/>`;
    out += `<text x="${{L-8}}" y="${{y(v)+4}}" fill="#7f8ea3" font-size="11" text-anchor="end">${{v}}</text>`;
  }}
  const series = [];
  data.forEach((r, i) => {{
    if (i > 0 && data[i-1].elo_post !== undefined) {{
      series.push([x(i-1), y(data[i-1].elo_post), x(i), y(r.elo_pre)]);
    }}
    series.push([x(i), y(r.elo_pre), x(i), y(r.elo_post)]);
  }});
  // линия по турнирам: старт→финиш каждого + соединение
  let prev = null;
  data.forEach((r, i) => {{
    if (prev !== null) out += `<line x1="${{prev.x}}" y1="${{prev.y}}" x2="${{x(i)}}" y2="${{y(r.elo_pre)}}" stroke="#58a6ff" stroke-width="1.5" stroke-dasharray="3 4" opacity=".6"/>`;
    out += `<line x1="${{x(i)}}" y1="${{y(r.elo_pre)}}" x2="${{x(i)}}" y2="${{y(r.elo_post)}}" stroke="#58a6ff" stroke-width="2"/>`;
    out += `<circle cx="${{x(i)}}" cy="${{y(r.elo_post)}}" r="4" fill="#58a6ff"/>`;
    out += `<circle cx="${{x(i)}}" cy="${{y(r.elo_pre)}}" r="2.2" fill="#2a3442"/>`;
    const label = SHORT[r.short] || r.short || r.event;
    out += `<text x="${{x(i)}}" y="${{H-12}}" fill="#7f8ea3" font-size="10.5" text-anchor="middle">${{esc(label)}}</text>`;
    prev = {{x: x(i), y: y(r.elo_post)}};
  }});
  svg.innerHTML = out;
}}

$('playerSel').addEventListener('change', renderProfile);
renderProfile();
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="Прогресс игроков по турнирам в Самаре (2026).")
    ap.add_argument("-o", "--out", default="progress.html")
    ap.add_argument("--no-open", dest="open_browser", action="store_false")
    ap.set_defaults(open_browser=True)
    args = ap.parse_args()

    events, players = collect()
    prof, summary = compute(events, players)
    html_out = build_html(events, players, prof, summary, datetime.now().strftime("%d.%m.%y %H:%M"))
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html_out)
    print(f"Турниров: {len(events)} | игроков: {len(prof)}")
    top = sorted([p for p in summary if summary[p]["events"] >= 2], key=lambda p: -summary[p]["delta"])[:5]
    for p in top:
        s = summary[p]
        print(f"  {p}: Δ{s['delta']:+.1f}, турниров {s['events']}, матчей {s['games']}")
    print(f"Готово: {os.path.abspath(args.out)}")
    if args.open_browser:
        try:
            import webbrowser
            webbrowser.open("file://" + os.path.abspath(args.out))
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
