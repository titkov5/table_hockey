#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
leagues_summary.py — сводная страница по всем этапам турнира.

Берёт данные из уже сгенерированных страниц (в них встроены все счета):
  qualification-analytics.html, stage-24445-rounds.html,
  pervaya-liga-analytics.html, playoff-analytics.html
и собирает статическую страницу leagues-summary.html:
сравнение лиг по результативности, средней разнице, ничьим, разгромам,
лидеры, рекорды и автоматические выводы.

Запуск: ./scripts/leagues_summary.py [--dir КАТАЛОГ] [-o файл.html]
"""

import argparse
import json
import os
import re
import statistics
from datetime import datetime

SRC_FILES = {
    "qualification": "qualification-analytics.html",
    "vyshaya": "stage-24445-rounds.html",
    "pervaya": "pervaya-liga-analytics.html",
    "playoff": "playoff-analytics.html",
}

BACK_LINK = ('<a href="index.html" style="position:fixed;right:16px;bottom:16px;z-index:999;'
             'background:#1c232d;border:1px solid #2a3442;color:#cfe4ff;'
             'font:600 12.5px/1 -apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,sans-serif;'
             'padding:9px 13px;border-radius:999px;text-decoration:none;'
             'box-shadow:0 6px 18px rgba(0,0,0,.35);opacity:.92">← Все страницы</a>')

BARS = [
    ("ничьи", "var(--draw)"),
    ("1 гол", "#3fb950"),
    ("2 гола", "#58a6ff"),
    ("3 гола", "#a5d6ff"),
    ("4 гола", "#bc8cff"),
    ("5+", "#f85149"),
]


def load_page(path):
    with open(path, encoding="utf-8") as f:
        html = f.read()
    m = re.search(r"const DATA = (\{.*?\});\n", html, re.S)
    if not m:
        raise SystemExit(f"{path}: не нашёл встроенные данные (DATA)")
    return json.loads(m.group(1))


def games_from_matrix(matrix):
    order = matrix["order"]
    out = []
    for i in range(len(order)):
        for j in range(i + 1, len(order)):
            c = matrix["cells"][i][j]
            if c:
                out.append((order[i], order[j], int(c[0]), int(c[1])))
    return out


def metrics(games):
    scores = [(a, b) for _, _, a, b in games]
    n = len(scores)
    goals = sum(a + b for a, b in scores)
    margins = [abs(a - b) for a, b in scores]
    dist = {}
    for a, b in scores:
        d = abs(a - b)
        key = "ничьи" if d == 0 else ("1 гол" if d == 1 else ("2 гола" if d == 2 else
                                   ("3 гола" if d == 3 else ("4 гола" if d == 4 else "5+"))))
        dist[key] = dist.get(key, 0) + 1
    dist_pct = {k: round(v / n * 100, 1) for k, v in dist.items()}
    return {
        "matches": n,
        "goals": goals,
        "avg": round(goals / n, 2) if n else 0,
        "marginAvg": round(sum(margins) / n, 2) if n else 0,
        "marginMed": statistics.median(margins) if n else 0,
        "drawsPct": round(sum(1 for a, b in scores if a == b) / n * 100, 1),
        "onePct": round(sum(1 for a, b in scores if abs(a - b) == 1) / n * 100, 1),
        "shutPct": round(sum(1 for a, b in scores if a == 0 or b == 0) / n * 100, 1),
        "bigPct": round(sum(1 for a, b in scores if abs(a - b) >= 5) / n * 100, 1),
        "dist": dist_pct,
        "maxGoals": max((a + b for a, b in scores), default=0),
        "maxMargin": max(margins, default=0),
    }


def player_stats(games):
    st = {}
    for a, b, x, y in games:
        for p in (a, b):
            st.setdefault(p, dict(g=0, w=0, d=0, l=0, gf=0, ga=0, pts=0))
        for p in (a, b):
            st[p]["g"] += 1
        st[a]["gf"] += x; st[a]["ga"] += y
        st[b]["gf"] += y; st[b]["ga"] += x
        if x > y:
            st[a]["w"] += 1; st[b]["l"] += 1; st[a]["pts"] += 2
        elif x < y:
            st[b]["w"] += 1; st[a]["l"] += 1; st[b]["pts"] += 2
        else:
            st[a]["d"] += 1; st[b]["d"] += 1; st[a]["pts"] += 1; st[b]["pts"] += 1
    return st


def score_str(team1, team2, a, b):
    return f"{team1} {a}:{b} {team2}"


def build_competitions(base):
    comps = []
    rounds_list = []
    playoff_list = []

    # --- круговые этапы ---
    q = load_page(os.path.join(base, SRC_FILES["qualification"]))
    gq = games_from_matrix(q["matrix"])
    comps.append(dict(id="qual", name="Квалификация", kind="rounds",
                      players=len(q["matrix"]["order"]), tours=len(q["race"]["tours"]) if q.get("race") else None,
                      games=gq, champion=q["stats"]["champion"], championPts=q["stats"]["championPts"]))
    rounds_list.append(comps[-1])

    r = load_page(os.path.join(base, SRC_FILES["vyshaya"]))
    grp = r["groups"][0]
    pl = grp["players"]
    gv = [(pl[m["p1"]], pl[m["p2"]], int(m["g1"]), int(m["g2"])) for m in grp["matches"] if m["g1"] is not None]
    stv = player_stats(gv)
    champ_v = max(stv.items(), key=lambda kv: (kv[1]["pts"], kv[1]["w"], kv[1]["gf"] - kv[1]["ga"]))
    comps.append(dict(id="vysh", name="Высшая лига", kind="rounds",
                      players=len(pl), tours=len(grp["tours"]), games=gv,
                      champion=champ_v[0], championPts=champ_v[1]["pts"]))
    rounds_list.append(comps[-1])

    p = load_page(os.path.join(base, SRC_FILES["pervaya"]))
    gp = games_from_matrix(p["matrix"])
    comps.append(dict(id="perv", name="Первая лига", kind="rounds",
                      players=len(p["matrix"]["order"]), tours=len(p["race"]["tours"]) if p.get("race") else None,
                      games=gp, champion=p["stats"]["champion"], championPts=p["stats"]["championPts"]))
    rounds_list.append(comps[-1])

    # --- плей-офф ---
    po = load_page(os.path.join(base, SRC_FILES["playoff"]))
    for L in po["leagues"]:
        g = []
        for s in L["series"]:
            for a, b in s["games"]:
                g.append((s["p1"], s["p2"], int(a), int(b)))
        comps.append(dict(id="po_" + L["title"].lower().replace(" ", "_"),
                          name="Плей-офф · " + L["title"], kind="playoff",
                          players=len(L["players"]), tours=None, games=g,
                          series=len(L["series"]), bestOf=L["bestOf"],
                          champion=L["stats"]["champion"], championPts=None,
                          championSeed=L["stats"].get("championSeed")))
        playoff_list.append(comps[-1])

    for c in comps:
        c["m"] = metrics(c["games"])
    return comps, rounds_list, playoff_list


def fmt(v, digits=2):
    return (f"{v:.{digits}f}").replace(".", ",")


def pct(v):
    return f"{v:.0f}%".replace(".", ",")


def bars_block(comps, key, maxv, suffix="", digits=2):
    rows = []
    for c in comps:
        v = c["m"][key]
        width = (v / maxv * 100) if maxv else 0
        rows.append(
            f'<div class="brow"><div class="bname">{esc(c["name"])}</div>'
            f'<div class="bar"><i style="width:{width:.1f}%"></i></div>'
            f'<div class="bval">{fmt(v, digits)}{suffix}</div></div>')
    return "".join(rows)


def dist_block(c, legend=False):
    segs = []
    for key, color in BARS:
        v = c["m"]["dist"].get(key, 0)
        if v <= 0:
            continue
        segs.append(f'<div class="seg" style="width:{v}%;background:{color}" '
                    f'title="{key}: {fmt(v,1)}%"></div>')
    label = f'<div class="dname">{esc(c["name"])}</div>' if not legend else ""
    return f'<div class="drow">{label}<div class="dbar">{"".join(segs)}</div></div>'


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def card(title, value, sub):
    return (f'<div class="card"><div class="t">{esc(title)}</div>'
            f'<div class="v">{esc(value)}</div><div class="s">{esc(sub)}</div></div>')


def make_html(comps, rounds_list, playoff_list):
    tot_matches = sum(c["m"]["matches"] for c in comps)
    tot_goals = sum(c["m"]["goals"] for c in comps)
    tot_avg = round(tot_goals / tot_matches, 2) if tot_matches else 0

    rounds_sorted = sorted(rounds_list, key=lambda c: -c["m"]["avg"])
    all_sorted = sorted(comps, key=lambda c: -c["m"]["avg"])
    most_avg, least_avg = all_sorted[0], all_sorted[-1]
    stubborn = min(comps, key=lambda c: (c["m"]["marginMed"], c["m"]["onePct"]))
    most_open = max(rounds_list, key=lambda c: c["m"]["marginAvg"])

    insights = []
    insights.append(
        f'Самая результативная — <b>{esc(most_avg["name"])}</b>: '
        f'{fmt(most_avg["m"]["avg"])} шайбы за матч; самая «сухая» — '
        f'<b>{esc(least_avg["name"])}</b> ({fmt(least_avg["m"]["avg"])}).')
    insights.append(
        f'Самая упорная — <b>{esc(stubborn["name"])}</b>: '
        f'{fmt(stubborn["m"]["onePct"],0)}% матчей с разницей в один гол, '
        f'медиана разницы {fmt(stubborn["m"]["marginMed"],0)}.')
    insights.append(
        f'Самая «открытая» по счёту — <b>{esc(most_open["name"])}</b>: '
        f'средняя разница {fmt(most_open["m"]["marginAvg"])} шайбы за матч.')

    # регулярка vs плей-офф
    pairs = [("vysh", "po_высшая_лига", "Высшая лига"), ("perv", "po_первая_лига", "Первая лига")]
    by_id = {c["id"]: c for c in comps}
    for rid, pid, label in pairs:
        a, b = by_id.get(rid), by_id.get(pid)
        if not a or not b:
            continue
        direction = "выросла" if b["m"]["avg"] > a["m"]["avg"] else "упала"
        insights.append(
            f'В плей-офф «{label}» результативность {direction}: '
            f'{fmt(a["m"]["avg"])} → {fmt(b["m"]["avg"])} шайбы за игру, '
            f'а средняя разница — {fmt(a["m"]["marginAvg"])} → {fmt(b["m"]["marginAvg"])}.')

    # рекорды
    all_games = [(c, g) for c in comps for g in c["games"]]
    biggest = max(all_games, key=lambda cg: abs(cg[1][2] - cg[1][3]))
    topgame = max(all_games, key=lambda cg: cg[1][2] + cg[1][3])

    kpi = [
        ("Соревнований", len(comps), "3 круговых + 2 плей-офф"),
        ("Матчей", tot_matches, "круговые + плей-офф"),
        ("Шайб", tot_goals, "всего"),
        ("Шайб за матч", fmt(tot_avg), "средняя результативность"),
        ("Крупнейшая победа", f'{max(biggest[1][2], biggest[1][3])}:{min(biggest[1][2], biggest[1][3])}',
         f'{biggest[0]["name"]}'),
        ("Самая результативная игра", f'{topgame[1][2]}:{topgame[1][3]}',
         f'{topgame[0]["name"]} · {topgame[1][2] + topgame[1][3]} шайб'),
    ]

    # таблица круговых
    def rounds_table():
        head = """<table><thead><tr>
          <th class="l">Этап</th><th>Игроков</th><th>Туров</th><th>Матчей</th>
          <th>Шайб</th><th>Шайб/матч</th><th>Ср. разница</th><th>Медиана</th>
          <th>Ничьи</th><th>1 гол</th><th>5+</th><th>«На ноль»</th></tr></thead><tbody>"""
        rows = []
        for c in rounds_list:
            m = c["m"]
            rows.append(
                f'<tr><td class="l name">{esc(c["name"])}</td><td>{c["players"]}</td>'
                f'<td>{c["tours"] or "—"}</td><td>{m["matches"]}</td><td>{m["goals"]}</td>'
                f'<td><b>{fmt(m["avg"])}</b></td><td>{fmt(m["marginAvg"])}</td>'
                f'<td>{fmt(m["marginMed"],0)}</td><td>{fmt(m["drawsPct"],0)}%</td>'
                f'<td>{fmt(m["onePct"],0)}%</td><td>{fmt(m["bigPct"],0)}%</td>'
                f'<td>{fmt(m["shutPct"],0)}%</td></tr>')
        return head + "".join(rows) + "</tbody></table>"

    # таблица плей-офф
    def playoff_table():
        head = """<table><thead><tr>
          <th class="l">Этап</th><th>Формат</th><th>Серий</th><th>Игр</th>
          <th>Шайб</th><th>Шайб/игру</th><th>Ср. разница</th><th>Медиана</th>
          <th>1 гол</th><th>«На ноль»</th><th>Чемпион</th></tr></thead><tbody>"""
        rows = []
        for c in playoff_list:
            m = c["m"]
            champ = c["champion"] + (f' (посев {c["championSeed"]})' if c.get("championSeed") else "")
            rows.append(
                f'<tr><td class="l name">{esc(c["name"])}</td><td>до {c["bestOf"]} побед</td>'
                f'<td>{c["series"]}</td><td>{m["matches"]}</td><td>{m["goals"]}</td>'
                f'<td><b>{fmt(m["avg"])}</b></td><td>{fmt(m["marginAvg"])}</td>'
                f'<td>{fmt(m["marginMed"],0)}</td><td>{fmt(m["onePct"],0)}%</td>'
                f'<td>{fmt(m["shutPct"],0)}%</td><td class="l">{esc(champ)}</td></tr>')
        return head + "".join(rows) + "</tbody></table>"

    # карточки лидеров и рекордов
    cards = []
    for c in rounds_list:
        st = player_stats(c["games"])
        best_att = max(st.items(), key=lambda kv: (kv[1]["gf"], -kv[1]["ga"]))
        best_def = min(st.items(), key=lambda kv: (kv[1]["ga"], -kv[1]["gf"]))
        cards.append(card(f'{c["name"]}: лучшая атака', f'{best_att[1]["gf"]} шайб',
                          f'{best_att[0]} · {fmt(best_att[1]["gf"] / best_att[1]["g"])}/матч'))
        cards.append(card(f'{c["name"]}: лучшая оборона', f'{fmt(best_def[1]["ga"] / best_def[1]["g"])}/матч',
                          f'{best_def[0]} · пропущено {best_def[1]["ga"]}'))
        cards.append(card(f'{c["name"]}: чемпион', f'{c["championPts"]} очков', c["champion"]))
    cards.append(card("Крупнейшая победа", f'{max(biggest[1][2], biggest[1][3])}:{min(biggest[1][2], biggest[1][3])}',
                      f'{biggest[0]["name"]} · {biggest[1][0]} — {biggest[1][1]}'))
    cards.append(card("Самая результативная игра", f'{topgame[1][2]}:{topgame[1][3]}',
                      f'{topgame[0]["name"]} · {topgame[1][2] + topgame[1][3]} шайб'))

    legend = "".join(
        f'<span><i style="background:{color}"></i>{esc(name)}</span>' for name, color in BARS)

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Кубок Самарской федерации НХ — сводка по лигам</title>
<style>
  :root{{
    --bg:#0e1116;--panel:#161b23;--panel2:#1c232d;--line:#2a3442;
    --text:#e6edf3;--muted:#8d9bad;--accent:#58a6ff;
    --gold:#e3b341;--win:#3fb950;--draw:#d29922;--loss:#f85149;
  }}
  *{{box-sizing:border-box}}
  html,body{{margin:0;padding:0}}
  body{{background:var(--bg);color:var(--text);font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}}
  a{{color:var(--accent);text-decoration:none}}
  a:hover{{text-decoration:underline}}
  .wrap{{max-width:1200px;margin:0 auto;padding:0 18px}}
  header.top{{position:sticky;top:0;z-index:20;background:rgba(14,17,22,.93);backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}}
  header.top .wrap{{padding-top:14px;padding-bottom:12px}}
  h1{{margin:0 0 4px;font-size:19px;font-weight:650;letter-spacing:.1px}}
  .meta{{color:var(--muted);font-size:12.5px;display:flex;flex-wrap:wrap;gap:4px 14px}}
  main{{padding:18px 0 40px}}
  .panel{{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px 16px 18px;margin-bottom:16px}}
  .panel-head{{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:12px}}
  h2{{margin:0;font-size:15px;font-weight:600;letter-spacing:.2px}}
  h2 .hint{{color:var(--muted);font-weight:400;font-size:12.5px;margin-left:8px}}
  .kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px}}
  .kpi{{background:var(--panel2);border:1px solid var(--line);border-radius:11px;padding:11px 13px}}
  .kpi .v{{font-size:22px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.2}}
  .kpi .l{{color:var(--muted);font-size:11.5px;text-transform:uppercase;letter-spacing:.4px;margin-top:2px}}
  .kpi .s{{color:#71809a;font-size:11.5px;margin-top:4px}}
  .cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px}}
  .card{{background:var(--panel2);border:1px solid var(--line);border-radius:11px;padding:10px 12px}}
  .card .t{{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.4px}}
  .card .v{{font-size:18px;font-weight:700;margin-top:2px}}
  .card .s{{color:#71809a;font-size:11.5px;margin-top:2px;line-height:1.3}}
  .table-scroll{{overflow-x:auto}}
  table{{width:100%;border-collapse:collapse;font-size:13px}}
  th,td{{padding:7px 8px;border-bottom:1px solid var(--line);text-align:center;white-space:nowrap}}
  th{{color:var(--muted);font-weight:550;font-size:11.5px;text-transform:uppercase;letter-spacing:.3px}}
  th.l,td.l{{text-align:left}}
  td.name{{font-weight:500}}
  tbody tr:hover{{background:rgba(255,255,255,.035)}}

  .brow{{display:grid;grid-template-columns:190px 1fr 70px;gap:10px;align-items:center;margin:7px 0}}
  .bname{{font-size:13px;color:#c5d2e2}}
  .bar{{height:12px;border-radius:6px;background:#141a22;position:relative;overflow:hidden}}
  .bar i{{position:absolute;left:0;top:0;bottom:0;border-radius:6px;background:linear-gradient(90deg,#2d6cb5,#58a6ff)}}
  .bval{{text-align:right;font-variant-numeric:tabular-nums;font-weight:600}}
  .drow{{display:grid;grid-template-columns:190px 1fr;gap:10px;align-items:center;margin:7px 0}}
  .dname{{font-size:13px;color:#c5d2e2}}
  .dbar{{display:flex;height:16px;border-radius:6px;overflow:hidden;background:#141a22}}
  .seg{{height:100%}}
  .legend{{display:flex;gap:14px;flex-wrap:wrap;color:var(--muted);font-size:11.5px;margin-top:10px}}
  .legend span{{display:inline-flex;align-items:center;gap:5px}}
  .legend i{{width:10px;height:10px;border-radius:2px;display:inline-block}}
  .notes{{margin:0;padding-left:18px;color:#b7c5d8;font-size:13.5px;line-height:1.7}}
  .notes li{{margin:4px 0}}
  .note{{color:var(--muted);font-size:12px;line-height:1.55;margin-top:10px}}
  footer{{color:#5d6b7d;font-size:12px;line-height:1.6;padding-top:4px;overflow-wrap:anywhere}}
  @media (max-width:640px){{
    h1{{font-size:16px}}
    .panel{{padding:13px 12px 15px}}
    .brow,.drow{{grid-template-columns:120px 1fr 56px}}
    .kpi .v{{font-size:19px}}
  }}
  @media print{{
    body{{background:#fff;color:#000}}
    header.top{{position:static;background:none}}
    .panel,.kpi,.card{{border-color:#ccc;background:#fff}}
  }}
</style>
</head>
<body>
<header class="top">
  <div class="wrap">
    <h1>Кубок Самарской федерации НХ — сводка по лигам</h1>
    <div class="meta">
      <span>{len(rounds_list)} круговых этапа + {len(playoff_list)} плей-офф</span>
      <span>обновлено {datetime.now().strftime("%d.%m.%Y %H:%M")}</span>
      <span><a href="index.html">← все страницы</a></span>
    </div>
  </div>
</header>
<main class="wrap">
  <section class="panel">
    <div class="kpis">{"".join(f'<div class="kpi"><div class="v">{esc(v)}</div><div class="l">{esc(l)}</div><div class="s">{esc(s)}</div></div>' for l, v, s in kpi)}</div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Круговые этапы <span class="hint">все матчи этапа</span></h2></div>
    <div class="table-scroll">{rounds_table()}</div>
    <div class="note">«Средняя разница» — среднее абсолютное значение разницы шайб в матче (ничьи учитываются как 0). Медиана менее чувствительна к разгромам.</div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Результативность <span class="hint">шайб за матч</span></h2></div>
    {bars_block(comps, "avg", max(c["m"]["avg"] for c in comps))}
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Средняя разница в матче <span class="hint">чем больше — тем «открытее» счёт</span></h2></div>
    {bars_block(comps, "marginAvg", max(c["m"]["marginAvg"] for c in comps))}
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Распределение разниц <span class="hint">доля матчей, %</span></h2></div>
    {"".join(dist_block(c) for c in comps)}
    <div class="legend">{legend}</div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Плей-офф</h2></div>
    <div class="table-scroll">{playoff_table()}</div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Лидеры и рекорды</h2></div>
    <div class="cards">{"".join(cards)}</div>
  </section>

  <section class="panel">
    <div class="panel-head"><h2>Что видно</h2></div>
    <ul class="notes">{"".join(f'<li>{t}</li>' for t in insights)}</ul>
  </section>

  <footer>
    Данные собраны из страниц этапов (все счета матчей) и Google-таблицы плей-офф;
    страница пересобирается скриптом <code>scripts/leagues_summary.py</code> после обновления данных.
  </footer>
</main>
{BACK_LINK}
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="Сводка по лигам → статическая HTML-страница.")
    ap.add_argument("--dir", default=None, help="каталог с уже сгенерированными страницами")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--no-open", dest="open_browser", action="store_false")
    ap.set_defaults(open_browser=True)
    args = ap.parse_args()

    base = args.dir or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = args.out or os.path.join(base, "leagues-summary.html")

    comps, rounds_list, playoff_list = build_competitions(base)
    html = make_html(comps, rounds_list, playoff_list)
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"Соревнований: {len(comps)} (круговых {len(rounds_list)}, плей-офф {len(playoff_list)})")
    for c in comps:
        m = c["m"]
        print(f"  {c['name']}: {m['matches']} матчей, {m['goals']} шайб, "
              f"{m['avg']} за матч, ср. разница {m['marginAvg']}")
    print(f"Готово: {os.path.abspath(out)}")
    if args.open_browser:
        try:
            import webbrowser
            webbrowser.open("file://" + os.path.abspath(out))
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
