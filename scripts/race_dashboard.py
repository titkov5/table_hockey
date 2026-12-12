#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
race_dashboard.py — отдельный дашборд «Гонка по турам» для этапа Scorpion.

Берёт страницу «Расписание и результаты» этапа, считает места и очки после
каждого тура (тай-брейк: очки → личные встречи → разница → забитые) и рисует
график «место по турам» для каждой группы. Линии можно включать/выключать,
при наведении — место и очки каждого игрока.

Пример:
    python3 scripts/race_dashboard.py --stage 24610 -o stage-24610-race.html
"""

import argparse
import html
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scorpion_rounds as sr          # noqa: E402
import qualification_analytics as qa  # noqa: E402

HOST = "https://th.sportscorpion.com/rus/tournament/stage/"
PALETTE = ['#58a6ff', '#f0883e', '#3fb950', '#f85149', '#bc8cff', '#d29922',
           '#39c5cf', '#ff7b72', '#a5d6ff', '#7ee787', '#ffa657', '#d2a8ff',
           '#56d364', '#ff9bce', '#79c0ff', '#e3b341']


def fetch(url):
    import urllib.request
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


def build_groups(stage):
    raw = fetch(HOST + stage + "/matches/").replace("&nbsp;", " ").replace("\xa0", " ")
    title, groups = sr.parse_matches_page(raw)
    out = []
    for g in groups:
        players = g["players"]
        matches = [{"tour": m["tour"], "p1": m["p1"], "p2": m["p2"],
                    "g1": m["g1"], "g2": m["g2"]} for m in g["matches"]]
        tours = sorted({m["tour"] for m in matches if m["g1"] is not None})
        if not tours:
            continue
        pos = {p: [] for p in players}
        pts = {p: [] for p in players}
        for t in tours:
            s = qa.stats_for(players, matches, upto=t)
            order = qa.rank_order(players, s, matches, upto=t)
            place = {n: i + 1 for i, n in enumerate(order)}
            for p in players:
                pos[p].append(place[p])
                pts[p].append(s[p]["pts"])
        games = [{"tour": m["tour"], "p1": players[m["p1"]], "p2": players[m["p2"]],
                  "g1": m["g1"], "g2": m["g2"]}
                 for m in matches if m["g1"] is not None]
        out.append({"name": g.get("name") or "Группа",
                    "players": players, "tours": tours,
                    "matches": len(games), "games": games,
                    "pos": pos, "pts": pts})
    return title, out


def build_html(title, groups, source_url, updated):
    data = {"groups": groups, "colors": PALETTE}
    total_players = sum(len(g["players"]) for g in groups)
    total_matches = sum(g["matches"] for g in groups)

    sections = []
    for gi, g in enumerate(groups):
        sections.append(f'''
  <section class="panel">
    <div class="panel-head">
      <h2>{esc(g["name"])} <span class="hint">{len(g["players"])} игроков · {len(g["tours"])} туров · {g["matches"]} матчей</span></h2>
      <div class="controls">
        <button class="btn" type="button" data-all="{gi}">Все линии</button>
        <button class="btn" type="button" data-none="{gi}">Скрыть все</button>
      </div>
    </div>
    <div class="legend" id="legend{gi}"></div>
    <div class="chart-box" id="box{gi}"><div class="chart-tip" id="tip{gi}"></div></div>
  </section>''')

    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} — гонка по турам</title>
<style>
  :root{{
    --bg:#0e1116;--panel:#161b23;--panel2:#1c232d;--line:#2a3442;
    --text:#e6edf3;--muted:#8d9bad;--accent:#58a6ff;
  }}
  *{{box-sizing:border-box}}
  html,body{{margin:0;padding:0}}
  body{{background:var(--bg);color:var(--text);font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}}
  a{{color:var(--accent);text-decoration:none}} a:hover{{text-decoration:underline}}
  .wrap{{max-width:1180px;margin:0 auto;padding:0 18px}}
  header.top{{padding:36px 0 10px}}
  .back{{display:inline-block;margin-bottom:12px;color:var(--muted);font-size:12.5px}}
  .kicker{{color:var(--accent);font-size:12px;text-transform:uppercase;letter-spacing:1.2px;font-weight:600}}
  h1{{margin:8px 0 10px;font-size:27px;line-height:1.2;font-weight:700;letter-spacing:-.2px}}
  .lead{{color:var(--muted);font-size:14.5px;max-width:900px}}
  .meta{{color:#71809a;font-size:12.5px;margin-top:12px;display:flex;flex-wrap:wrap;gap:4px 14px}}
  main{{padding:20px 0 40px}}
  .panel{{background:var(--panel);border:1px solid var(--line);border-radius:13px;padding:15px 16px 17px;margin-bottom:16px}}
  .panel-head{{display:flex;align-items:baseline;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:10px}}
  h2{{margin:0;font-size:15px;font-weight:600;letter-spacing:.2px}}
  h2 .hint{{color:var(--muted);font-weight:400;font-size:12.5px;margin-left:8px}}
  .controls{{display:flex;gap:8px;flex-wrap:wrap}}
  .btn{{background:var(--panel2);color:var(--text);border:1px solid var(--line);border-radius:999px;padding:5px 12px;font-size:12.5px;cursor:pointer;font-family:inherit}}
  .btn:hover{{border-color:#3d4c60}}
  .legend{{display:flex;flex-wrap:wrap;gap:7px;margin-bottom:10px}}
  .lg{{display:inline-flex;align-items:center;gap:6px;background:var(--panel2);color:var(--text);border:1px solid var(--line);
      border-radius:999px;padding:4px 10px;font-size:12.5px;cursor:pointer;font-family:inherit}}
  .lg:hover{{border-color:#3d4c60}}
  .lg.off{{opacity:.42}}
  .lg .sw{{width:10px;height:10px;border-radius:3px}}
  .chart-box{{position:relative;overflow-x:auto;background:#0f141b;border:1px solid var(--line);border-radius:12px;padding:8px}}
  .chart-box svg{{min-width:640px;width:100%;height:auto;display:block}}
  .chart-tip{{position:absolute;top:0;left:0;pointer-events:none;background:#0b0f14;border:1px solid #334154;
    border-radius:10px;padding:8px 10px;font-size:12px;line-height:1.5;box-shadow:0 8px 24px rgba(0,0,0,.45);
    opacity:0;transition:opacity .1s;z-index:5;white-space:normal;max-width:380px}}
  .chart-tip.show{{opacity:1}}
  .chart-tip .tt{{color:var(--muted);font-size:11.5px;margin-bottom:4px}}
  .chart-tip .row{{display:flex;align-items:center;gap:8px;justify-content:space-between}}
  .chart-tip .row .nm{{overflow:hidden;text-overflow:ellipsis;max-width:190px}}
  .chart-tip .row b{{white-space:nowrap}}
  .chart-tip .mtitle{{color:var(--muted);font-size:11.5px;margin:8px 0 4px;padding-top:6px;border-top:1px solid #223042}}
  .chart-tip .mrow{{display:flex;justify-content:space-between;gap:10px;color:#c5d2e2;font-size:11.5px;padding:1px 0}}
  .chart-tip .mrow .sc{{color:#e6edf3;font-weight:600;white-space:nowrap}}
  footer{{color:#5d6b7d;font-size:12px;line-height:1.7;padding:12px 0 40px;border-top:1px solid var(--line);margin-top:8px;overflow-wrap:anywhere}}
  @media (max-width:640px){{h1{{font-size:21px}} .panel{{padding:12px 12px 14px}}}}
</style>
</head>
<body>
<div class="wrap">
  <header class="top">
    <a class="back" href="index.html">← Все турниры</a>
    <div class="kicker">Чайный Кубок · II этап Кубка Столицы · квалификация</div>
    <h1>{esc(title)}</h1>
    <div class="lead">Гонка по турам: место игрока после каждого тура. Клик по имени — скрыть/показать линию,
      наведение — место и очки после тура.</div>
    <div class="meta">
      <span>групп: {len(groups)}</span>
      <span>игроков: {total_players}</span>
      <span>матчей: {total_matches}</span>
      <span>обновлено {esc(updated)}</span>
      <span><a href="{esc(source_url)}">источник</a></span>
    </div>
  </header>
  <main>
    {"".join(sections)}
  </main>
  <footer>
    Источник: <a href="{esc(source_url)}">{esc(source_url)}</a>.
    Страница собрана скриптом <code>scripts/race_dashboard.py</code>.
  </footer>
</div>
<script>
const DATA = {payload};
const COLOR = {{}};
const NS = 'http://www.w3.org/2000/svg';
const CH_W = 1000, CH_H = 430;
const PAD = {{ l: 42, r: 18, t: 18, b: 32 }};
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const fmt = v => String(v);

function svgEl(tag, attrs) {{
  const el = document.createElementNS(NS, tag);
  for (const k in attrs) el.setAttribute(k, attrs[k]);
  return el;
}}

function initGroup(gi) {{
  const G = DATA.groups[gi];
  const names = G.players;
  names.forEach((nm, i) => {{ COLOR[nm] = DATA.colors[i % DATA.colors.length]; }});
  const state = {{ visible: new Set(names) }};
  G._state = state;

  function renderLegend() {{
    $('legend' + gi).innerHTML = names.map(nm =>
      `<button type="button" class="lg ${{state.visible.has(nm) ? '' : 'off'}}" data-n="${{esc(nm)}}">` +
      `<span class="sw" style="background:${{COLOR[nm]}}"></span>${{esc(nm)}}</button>`).join('');
    $('legend' + gi).querySelectorAll('.lg').forEach(el => el.addEventListener('click', () => {{
      const nm = el.dataset.n;
      if (state.visible.has(nm)) state.visible.delete(nm); else state.visible.add(nm);
      renderLegend(); renderChart();
    }}));
  }}

  function renderChart() {{
    const box = $('box' + gi);
    box.querySelectorAll('svg').forEach(el => el.remove());
    const n = names.length, T = G.tours.length;
    const x = i => T > 1 ? PAD.l + i * (CH_W - PAD.l - PAD.r) / (T - 1) : (CH_W - PAD.l) / 2;
    const y = p => n > 1 ? PAD.t + (p - 1) * (CH_H - PAD.t - PAD.b) / (n - 1) : (CH_H - PAD.t - PAD.b) / 2 + PAD.t;
    const svg = svgEl('svg', {{ viewBox: `0 0 ${{CH_W}} ${{CH_H}}` }});
    const cap = svgEl('text', {{ x: 11, y: (PAD.t + CH_H - PAD.b) / 2, fill: '#7f8ea3', 'font-size': 11,
      'text-anchor': 'middle', transform: `rotate(-90 11 ${{(PAD.t + CH_H - PAD.b) / 2}})` }});
    cap.textContent = 'место'; svg.appendChild(cap);
    for (let p = 1; p <= n; p++) {{
      svg.appendChild(svgEl('line', {{ x1: PAD.l, y1: y(p), x2: CH_W - PAD.r, y2: y(p), stroke: '#222b37' }}));
      const t = svgEl('text', {{ x: PAD.l - 8, y: y(p) + 4, fill: '#7f8ea3', 'font-size': 11, 'text-anchor': 'end' }});
      t.textContent = p; svg.appendChild(t);
    }}
    G.tours.forEach((tour, i) => {{
      svg.appendChild(svgEl('line', {{ x1: x(i), y1: PAD.t, x2: x(i), y2: CH_H - PAD.b, stroke: '#1c232d' }}));
      const every = Math.ceil(T / 14);
      if (T <= 15 || i % every === 0 || i === T - 1) {{
        const t = svgEl('text', {{ x: x(i), y: CH_H - PAD.b + 16, fill: '#7f8ea3', 'font-size': 11, 'text-anchor': 'middle' }});
        t.textContent = tour; svg.appendChild(t);
      }}
    }});
    for (const nm of names) {{
      if (!state.visible.has(nm)) continue;
      const color = COLOR[nm];
      const points = G.pos[nm].map((p, i) => `${{x(i)}},${{y(p)}}`).join(' ');
      svg.appendChild(svgEl('polyline', {{ points, fill: 'none', stroke: color, 'stroke-width': 2,
        'stroke-linejoin': 'round', 'stroke-linecap': 'round', opacity: .95 }}));
      G.pos[nm].forEach((p, i) => {{
        svg.appendChild(svgEl('circle', {{ cx: x(i), cy: y(p), r: 2.4, fill: color }}));
      }});
    }}
    const hover = svgEl('g', {{ id: 'hover' + gi }});
    svg.appendChild(hover);
    const over = svgEl('rect', {{ x: PAD.l, y: PAD.t, width: CH_W - PAD.l - PAD.r, height: CH_H - PAD.t - PAD.b,
      fill: 'transparent', style: 'cursor:crosshair' }});
    svg.appendChild(over);
    const tip = $('tip' + gi);
    over.addEventListener('mousemove', ev => {{
      const rect = svg.getBoundingClientRect();
      const sx = (ev.clientX - rect.left) / rect.width * CH_W;
      let i = T > 1 ? Math.round((sx - PAD.l) / ((CH_W - PAD.l - PAD.r) / (T - 1))) : 0;
      i = Math.max(0, Math.min(T - 1, i));
      hover.innerHTML = '';
      hover.appendChild(svgEl('line', {{ x1: x(i), y1: PAD.t, x2: x(i), y2: CH_H - PAD.b,
        stroke: '#8d9bad', 'stroke-dasharray': '3 4', opacity: .6 }}));
      const items = names.filter(nm => state.visible.has(nm))
        .map(nm => ({{ nm, p: G.pos[nm][i], pts: G.pts[nm][i] }}))
        .sort((a, b) => a.p - b.p);
      items.forEach(it => {{
        hover.appendChild(svgEl('circle', {{ cx: x(i), cy: y(it.p), r: 4.4, fill: 'none',
          stroke: COLOR[it.nm], 'stroke-width': 2 }}));
      }});
      const ms = G.games.filter(m => m.tour === G.tours[i] &&
        state.visible.has(m.p1) && state.visible.has(m.p2));
      const msHtml = ms.length ? `<div class="mtitle">Матчи тура</div>` + ms.map(m =>
        `<div class="mrow"><span>${{esc(m.p1)}} — ${{esc(m.p2)}}</span>` +
        `<span class="sc">${{m.g1}}:${{m.g2}}</span></div>`).join('') : '';
      tip.innerHTML = `<div class="tt">После тура ${{G.tours[i]}}</div>` + items.map(it =>
        `<div class="row"><span class="nm"><span style="display:inline-block;width:9px;height:9px;border-radius:2px;` +
        `background:${{COLOR[it.nm]}};margin-right:6px"></span>${{esc(it.nm)}}</span>` +
        `<b>${{it.p}} место · ${{fmt(it.pts)}} очк.</b></div>`).join('') + msHtml;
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
    }});
    over.addEventListener('mouseleave', () => {{ hover.innerHTML = ''; tip.classList.remove('show'); }});
    box.appendChild(svg);
  }}

  $('legend' + gi).parentElement.querySelectorAll('[data-all]').forEach(b => {{
    if (+b.dataset.all !== gi) return;
    b.addEventListener('click', () => {{ state.visible = new Set(names); renderLegend(); renderChart(); }});
  }});
  $('legend' + gi).parentElement.querySelectorAll('[data-none]').forEach(b => {{
    if (+b.dataset.none !== gi) return;
    b.addEventListener('click', () => {{ state.visible = new Set(); renderLegend(); renderChart(); }});
  }});

  renderLegend(); renderChart();
}}

DATA.groups.forEach((_, gi) => initGroup(gi));
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="Дашборд «Гонка по турам» для этапа Scorpion.")
    ap.add_argument("--stage", default="24610", help="номер этапа")
    ap.add_argument("--title", help="заголовок (по умолчанию — с сайта)")
    ap.add_argument("-o", "--out", default="stage-24610-race.html")
    ap.add_argument("--no-open", dest="open_browser", action="store_false")
    ap.set_defaults(open_browser=True)
    args = ap.parse_args()

    title, groups = build_groups(args.stage)
    if not groups:
        raise SystemExit("На этапе нет сыгранных туров")
    title = args.title or title
    source_url = f"{HOST}{args.stage}/matches/"
    html_out = build_html(title, groups, source_url, datetime.now().strftime("%d.%m.%Y %H:%M"))
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html_out)

    print(f"Этап: {title}")
    for g in groups:
        print(f"  {g['name']}: игроков {len(g['players'])}, туров {len(g['tours'])}, матчей {g['matches']}")
    print(f"Готово: {os.path.abspath(args.out)}")
    if args.open_browser:
        try:
            import webbrowser
            webbrowser.open("file://" + os.path.abspath(args.out))
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
