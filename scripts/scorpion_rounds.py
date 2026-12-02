#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scorpion_rounds.py — таблица по турам + график позиций для этапа Scorpion.

Берёт страницу «Расписание и результаты» (.../tournament/stage/<id>/matches/),
разбирает туры и матчи, считает таблицу после каждого тура и собирает
автономный HTML: выбор тура, таблица на этот тур, график позиций игроков
(можно включать/выключать линии) и матчи выбранного тура.

Пример:
    python3 scorpion_rounds.py https://th.sportscorpion.com/rus/tournament/stage/24445/matches/

Тай-брейк: очки -> личные встречи -> разница шайб -> забитые шайбы.
"""

import argparse
import gzip
import html
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# --------------------------------------------------------------------------
# Загрузка
# --------------------------------------------------------------------------


def _decode(raw_bytes, content_type):
    charset = None
    if content_type:
        m = re.search(r"charset=([\w-]+)", content_type, re.I)
        if m:
            charset = m.group(1)
    for enc in filter(None, [charset, "utf-8", "cp1251"]):
        try:
            return raw_bytes.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def fetch_url(url, timeout=30):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Referer": "https://th.sportscorpion.com/",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            enc = (resp.headers.get("Content-Encoding") or "").lower()
            if "gzip" in enc:
                data = gzip.decompress(data)
            elif "deflate" in enc:
                data = zlib.decompress(data)
            return _decode(data, resp.headers.get("Content-Type"))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Не удалось скачать страницу: HTTP {e.code} ({e.reason}).\nURL: {url}")
    except Exception as e:  # noqa: BLE001
        curl = _fetch_with_curl(url, timeout)
        if curl is not None:
            return curl
        raise SystemExit(
            f"Не удалось скачать страницу: {e}\nURL: {url}\n"
            "Проверьте интернет/URL или сохраните страницу и запустите с --from-file."
        )


def _fetch_with_curl(url, timeout):
    try:
        out = subprocess.run(
            ["curl", "-sSL", "--compressed", "--max-time", str(timeout),
             "-A", USER_AGENT, url],
            capture_output=True, check=False,
        )
    except FileNotFoundError:
        return None
    if out.returncode != 0 or not out.stdout:
        return None
    return _decode(out.stdout, "text/html; charset=utf-8")


# --------------------------------------------------------------------------
# Разбор страницы расписания
# --------------------------------------------------------------------------

TAG_RE = re.compile(r"<[^>]+>")
ROUND_SPLIT_RE = re.compile(r'<div class="subheader">\s*(\d+)\s*Тур\s*</div>')
GROUP_TABLE_RE = re.compile(r'<table[^>]*class="grTable"[^>]*>(.*?)</table>', re.S)
GROUP_NAME_RE = re.compile(r'<th[^>]*colspan="\d+"[^>]*>\s*<a[^>]*>([^<]+)</a>', re.S)
MATCH_ROW_RE = re.compile(r'<tr id="match\d+">(.*?)</tr>', re.S)
CELL1_RE = re.compile(r'<td class="ma_name1([^"]*)"><a[^>]*>([^<]+)</a></td>')
CELL2_RE = re.compile(r'<td class="ma_name2([^"]*)"><a[^>]*>([^<]+)</a></td>')
RESULT_RE = re.compile(r'<td class="(ma_result_[ab])"[^>]*>(.*?)</td>', re.S)
BUT_RE = re.compile(r'<td class="but">\s*(\d+)\s*</td>')
SCORE_RE = re.compile(r"(\d+)\s*:\s*(\d+)")
H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.S)


def clean_text(s):
    s = html.unescape(s).replace("\xa0", " ")
    return re.sub(r"\s+", " ", TAG_RE.sub("", s)).strip()


def parse_matches_page(raw):
    """-> (title, groups) где groups = [{name, players[], matches[[tour,i,j,g1,g2]]}]"""
    blocks = ROUND_SPLIT_RE.split(raw)
    if len(blocks) < 3:
        raise SystemExit(
            "На странице не найдены туры. Нужен адрес «Расписание и результаты»\n"
            "вида .../tournament/stage/<id>/matches/ (не /table/ и не /results/)."
        )

    groups = {}          # name -> dict
    order = []           # порядок появления групп
    tour_seen = {}       # (group, tour) -> True (защита от повторов)
    for k in range(1, len(blocks), 2):
        tour = int(blocks[k])
        body = blocks[k + 1]
        for table_html in GROUP_TABLE_RE.findall(body):
            m = GROUP_NAME_RE.search(table_html)
            if not m:
                continue
            gname = clean_text(m.group(1))
            gname = re.sub(r"\s*\(круг\s*\d+\)\s*$", "", gname).strip()
            if gname not in groups:
                groups[gname] = {"name": gname, "players": [], "matches": [],
                                 "tours": set(), "player_index": {}}
                order.append(gname)
            g = groups[gname]
            if (gname, tour) in tour_seen:
                pass
            tour_seen[(gname, tour)] = True
            g["tours"].add(tour)

            for row_html in MATCH_ROW_RE.findall(table_html):
                c1 = CELL1_RE.search(row_html)
                c2 = CELL2_RE.search(row_html)
                res = RESULT_RE.search(row_html)
                if not (c1 and c2):
                    continue
                p1, p2 = clean_text(c1.group(2)), clean_text(c2.group(2))
                gh = ga = None
                if res and res.group(1) == "ma_result_b":
                    sc = SCORE_RE.search(clean_text(res.group(2)))
                    if sc:
                        gh, ga = int(sc.group(1)), int(sc.group(2))
                for p in (p1, p2):
                    if p not in g["player_index"]:
                        g["player_index"][p] = len(g["players"])
                        g["players"].append(p)
                but = BUT_RE.search(row_html)
                g["matches"].append({
                    "tour": tour, "p1": g["player_index"][p1], "p2": g["player_index"][p2],
                    "g1": gh, "g2": ga, "table": int(but.group(1)) if but else None,
                })

    if not groups:
        raise SystemExit(
            "Не удалось разобрать матчи. Похоже, это не страница расписания.\n"
            "Нужен адрес вида .../tournament/stage/<id>/matches/."
        )

    h1 = H1_RE.search(raw)
    title = clean_text(h1.group(1)) if h1 else "Турнир"
    title = re.sub(r"\s*-\s*Расписание и результаты\s*$", "", title)

    for g in groups.values():
        g["tours"] = sorted(g["tours"])
        # если в одном туре группа встречается дважды — это уже обработано
    return title, [groups[n] for n in order]


# --------------------------------------------------------------------------
# Пересчёт и сверка
# --------------------------------------------------------------------------


def table_after(group, upto_tour):
    names = group["players"]
    stats = {p: dict(g=0, w=0, d=0, l=0, gf=0, ga=0, pts=0) for p in names}
    for m in group["matches"]:
        if m["tour"] > upto_tour or m["g1"] is None:
            continue
        a, b = names[m["p1"]], names[m["p2"]]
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


def rank_order(group, stats, upto_tour):
    names = group["players"]
    idx = group["player_index"]

    def h2h(group_names):
        sel = set(group_names)
        t = {n: dict(pts=0, gf=0, ga=0) for n in group_names}
        for m in group["matches"]:
            if m["tour"] > upto_tour or m["g1"] is None:
                continue
            a, b = names[m["p1"]], names[m["p2"]]
            if a in sel and b in sel:
                t[a]["gf"] += m["g1"]; t[a]["ga"] += m["g2"]
                t[b]["gf"] += m["g2"]; t[b]["ga"] += m["g1"]
                if m["g1"] > m["g2"]:
                    t[a]["pts"] += 2
                elif m["g1"] < m["g2"]:
                    t[b]["pts"] += 2
                else:
                    t[a]["pts"] += 1; t[b]["pts"] += 1
        return t

    by_pts = {}
    for n in names:
        by_pts.setdefault(stats[n]["pts"], []).append(n)
    order = []
    for pts in sorted(by_pts, reverse=True):
        grp = by_pts[pts]
        if len(grp) > 1:
            h = h2h(grp)
            grp.sort(key=lambda p: (
                -h[p]["pts"], -(h[p]["gf"] - h[p]["ga"]), -h[p]["gf"],
                -(stats[p]["gf"] - stats[p]["ga"]), -stats[p]["gf"], p,
            ))
        order.extend(grp)
    return order


def official_tables(raw_results):
    """Разбирает сводные таблицы со страницы /results/ -> [[ {name,g,w,d,l,gf,ga,pts} ]]"""
    out = []
    for block in re.findall(r'<table[^>]*class="resTable"[^>]*>(.*?)</table>', raw_results, re.S):
        rows = []
        for r in re.findall(r"<tr>(.*?)</tr>", block, re.S):
            cells = [clean_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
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


def validate(groups, source_url):
    results_url = re.sub(r"/matches/?(\?.*)?$", "/results/", source_url)
    if results_url == source_url:
        return
    try:
        raw = fetch_url(results_url)
    except SystemExit:
        print("  (сверка с /results/ недоступна — пропускаю)")
        return
    official = official_tables(raw)
    if not official:
        print("  (на /results/ не нашлось сводной таблицы — пропускаю сверку)")
        return
    if len(official) != len(groups):
        print(f"  (сверка пропущена: групп {len(groups)}, таблиц на сайте {len(official)})")
        return
    all_ok = True
    for g, off in zip(groups, official):
        last = g["tours"][-1]
        stats = table_after(g, last)
        order = rank_order(g, stats, last)
        for place, name in enumerate(order, 1):
            if place > len(off):
                break
            o = off[place - 1]
            if o["name"] != name:
                all_ok = False
                print(f"  ! {g['name']}: место {place} — у меня {name}, на сайте {o['name']}")
        if all_ok:
            print(f"  ✓ {g['name']}: финальная таблица совпала с сайтом")
    if not all_ok:
        print("  ! расхождения в порядке — проверьте тай-брейк", file=sys.stderr)


# --------------------------------------------------------------------------
# Шаблон страницы
# --------------------------------------------------------------------------

TEMPLATE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root {
    --bg:#0e1116; --panel:#161b23; --panel2:#1c232d; --line:#2a3442;
    --text:#e6edf3; --muted:#8d9bad; --accent:#58a6ff;
    --win:#3fb950; --draw:#d29922; --loss:#f85149;
    --win-bg:rgba(63,185,80,.13); --draw-bg:rgba(210,153,34,.13); --loss-bg:rgba(248,81,73,.12);
  }
  *{box-sizing:border-box}
  html,body{margin:0;padding:0}
  body{background:var(--bg);color:var(--text);font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}
  a{color:var(--accent);text-decoration:none}
  a:hover{text-decoration:underline}
  .wrap{max-width:1180px;margin:0 auto;padding:0 18px}
  header.top{position:sticky;top:0;z-index:20;background:rgba(14,17,22,.93);backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}
  header.top .wrap{padding-top:14px;padding-bottom:12px}
  h1{margin:0 0 4px;font-size:19px;font-weight:650;letter-spacing:.1px}
  .meta{color:var(--muted);font-size:12.5px;display:flex;flex-wrap:wrap;gap:4px 14px}
  .meta b{color:#c3cee0;font-weight:550}
  .tabs{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}
  .tabs:empty{display:none}
  main{padding:18px 0 40px}
  .panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px 16px 18px;margin-bottom:16px}
  .panel-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:12px}
  h2{margin:0;font-size:15px;font-weight:600;letter-spacing:.2px}
  h2 .hint{color:var(--muted);font-weight:400;font-size:12.5px;margin-left:8px}
  .btn{background:var(--panel2);color:var(--text);border:1px solid var(--line);border-radius:999px;padding:5px 12px;font-size:12.5px;cursor:pointer;transition:border-color .12s,background .12s,color .12s;font-family:inherit}
  .btn:hover{border-color:#3d4c60}
  .btn.primary{border-color:rgba(88,166,255,.5);color:#cfe4ff;background:rgba(88,166,255,.12)}
  .btn:disabled{opacity:.35;cursor:default}
  .controls{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
  .tour-nav{display:flex;align-items:center;gap:8px}
  .tour-nav .val{font-variant-numeric:tabular-nums;font-weight:650;font-size:15px;min-width:112px}
  input[type=range]{-webkit-appearance:none;appearance:none;width:240px;max-width:100%;height:6px;border-radius:3px;background:linear-gradient(to right,var(--accent) 0%,var(--accent) var(--p,0%),#2a3442 var(--p,0%),#2a3442 100%);outline:none}
  input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:16px;height:16px;border-radius:50%;background:#dbe9ff;border:2px solid var(--accent);cursor:pointer}
  input[type=range]::-moz-range-thumb{width:14px;height:14px;border-radius:50%;background:#dbe9ff;border:2px solid var(--accent);cursor:pointer}
  .play{width:34px;height:34px;padding:0;display:inline-flex;align-items:center;justify-content:center;font-size:13px}
  .legend{display:flex;gap:8px;flex-wrap:wrap}
  .lg{display:inline-flex;align-items:center;gap:7px;background:var(--panel2);border:1px solid var(--line);border-radius:999px;padding:5px 12px 5px 9px;font-size:12.5px;cursor:pointer;user-select:none;color:var(--text);font-family:inherit}
  .lg .sw{width:11px;height:11px;border-radius:3px;flex:0 0 auto}
  .lg.off{opacity:.42}
  .lg:hover{border-color:#3d4c60}
  .table-scroll{overflow-x:auto}
  table.st{width:100%;font-size:13.5px;border-collapse:collapse}
  table.st th,table.st td{padding:8px 9px;border-bottom:1px solid var(--line);text-align:center;white-space:nowrap}
  table.st th{color:var(--muted);font-weight:550;font-size:12px;text-transform:uppercase;letter-spacing:.4px}
  table.st th.l,table.st td.l{text-align:left}
  table.st td.name{font-weight:500}
  table.st tbody tr:hover{background:rgba(255,255,255,.035)}
  table.st td.place{font-weight:700;color:#c9d6e8;width:34px}
  table.st td.pts{font-weight:700}
  table.st td.diff-pos{color:var(--win)}
  table.st td.diff-neg{color:var(--loss)}
  .delta{font-size:12px;font-weight:600}
  .delta.up{color:var(--win)}
  .delta.down{color:var(--loss)}
  .delta.same{color:#4a5768}
  .dot{display:inline-block;width:9px;height:9px;border-radius:3px;margin-right:7px;vertical-align:1px}
  .chart-box{position:relative;overflow-x:auto;overflow-y:hidden}
  svg.chart{width:100%;height:auto;display:block;overflow:visible}
  .chart-tip{position:absolute;top:0;left:0;pointer-events:none;background:#0b0f14;border:1px solid #334154;border-radius:10px;padding:8px 10px;font-size:12px;line-height:1.5;box-shadow:0 8px 24px rgba(0,0,0,.45);opacity:0;transition:opacity .1s;z-index:5;white-space:nowrap}
  .chart-tip.show{opacity:1}
  .chart-tip .tt{color:var(--muted);font-size:11.5px;margin-bottom:4px}
  .chart-tip .row{display:flex;align-items:center;gap:8px;justify-content:space-between}
  .chart-tip .row .nm{overflow:hidden;text-overflow:ellipsis;max-width:170px}
  .chart-tip .row b{font-variant-numeric:tabular-nums}
  .matches{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:8px}
  .m{background:var(--panel2);border:1px solid var(--line);border-radius:9px;padding:7px 10px;font-size:13px;display:flex;align-items:center;gap:8px}
  .m .tno{color:var(--muted);font-size:11.5px;min-width:44px}
  .m .sc{font-variant-numeric:tabular-nums;font-weight:650;min-width:46px;text-align:center}
  .m .p1,.m .p2{flex:1 1 0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .m .p1{text-align:right}
  .m .win{color:#eaf3ff}
  .m .lose{color:#93a3b7}
  .m .pend{color:var(--muted)}
  .empty{color:var(--muted);padding:18px 4px;font-size:13.5px}
  footer{color:#5d6b7d;font-size:12px;line-height:1.6;padding-top:4px;overflow-wrap:anywhere}
  .toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%) translateY(20px);background:#233046;border:1px solid #3a4d68;color:#dbe7f7;padding:9px 16px;border-radius:10px;font-size:13px;opacity:0;transition:opacity .18s,transform .18s;pointer-events:none;z-index:50}
  .toast.show{opacity:1;transform:translateX(-50%) translateY(0)}
  @media (max-width:640px){
    svg.chart{min-width:620px}
    h1{font-size:16px}
    .panel{padding:13px 12px 15px}
    table.st th,table.st td{padding:7px 6px}
    .col-hide-sm{display:none}
    input[type=range]{width:170px}
  }
  @media print{body{background:#fff;color:#000}header.top{position:static;background:none}.panel{border-color:#ccc}}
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
  <section class="panel">
    <div class="panel-head">
      <h2>Тур <span class="hint" id="tourhint"></span></h2>
      <div class="controls">
        <div class="tour-nav">
          <button class="btn" id="prevBtn" type="button" title="Предыдущий тур">←</button>
          <span class="val" id="tourVal"></span>
          <button class="btn" id="nextBtn" type="button" title="Следующий тур">→</button>
          <button class="btn play" id="playBtn" type="button" title="Проиграть туры">▶</button>
        </div>
      </div>
    </div>
    <input type="range" id="slider" min="1" max="1" step="1" value="1">
  </section>

  <section class="panel">
    <div class="panel-head">
      <h2>Таблица <span class="hint" id="tablehint"></span></h2>
    </div>
    <div class="table-scroll" id="table"></div>
  </section>

  <section class="panel">
    <div class="panel-head">
      <h2>Позиции по турам <span class="hint">клик по имени — скрыть/показать линию</span></h2>
      <div class="controls">
        <button class="btn" id="allBtn" type="button">Все линии</button>
        <button class="btn" id="noneBtn" type="button">Скрыть все</button>
      </div>
    </div>
    <div class="legend" id="legend"></div>
    <div class="chart-box" id="chartBox" style="margin-top:10px">
      <div class="chart-tip" id="tip"></div>
    </div>
  </section>

  <section class="panel">
    <div class="panel-head">
      <h2>Матчи тура <span class="hint" id="matchhint"></span></h2>
    </div>
    <div class="matches" id="matches"></div>
  </section>

  <footer id="footer"></footer>
</main>
<div class="toast" id="toast"></div>
<script>
const DATA = __DATA__;
const GROUPS = DATA.groups;
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const NS = 'http://www.w3.org/2000/svg';
const PALETTE = ['#58a6ff','#f0883e','#3fb950','#f85149','#bc8cff','#d29922','#39c5cf','#ff7b72','#a5d6ff','#7ee787','#ffa657','#d2a8ff','#56d364','#ff9bce','#79c0ff','#e3b341'];

const COLOR = GROUPS.map(g => {
  const last = g.tours[g.tours.length - 1];
  const snaps = snapshots(g);
  const finalOrder = snaps[snaps.length - 1].order;
  const m = {};
  finalOrder.forEach((n, i) => { m[n] = PALETTE[i % PALETTE.length]; });
  return m;
});

const state = {
  gi: 0,
  tourIdx: null,   // по умолчанию — последний тур (финальная таблица)
  visible: GROUPS.map(g => new Set(g.players)),
  playing: null,
};

/* ---------------- расчёты ---------------- */
function statsUpTo(g, upto) {
  const names = g.players;
  const st = {};
  for (const n of names) st[n] = { g: 0, w: 0, d: 0, l: 0, gf: 0, ga: 0, pts: 0 };
  for (const m of g.matches) {
    if (m.tour > upto || m.g1 === null) continue;
    const a = names[m.p1], b = names[m.p2], g1 = m.g1, g2 = m.g2;
    st[a].g++; st[b].g++;
    st[a].gf += g1; st[a].ga += g2;
    st[b].gf += g2; st[b].ga += g1;
    if (g1 > g2) { st[a].w++; st[b].l++; st[a].pts += 2; }
    else if (g1 < g2) { st[b].w++; st[a].l++; st[b].pts += 2; }
    else { st[a].d++; st[b].d++; st[a].pts++; st[b].pts++; }
  }
  return st;
}

function h2hStats(g, groupNames, upto) {
  const names = g.players;
  const sel = new Set(groupNames);
  const t = {};
  for (const n of groupNames) t[n] = { pts: 0, gf: 0, ga: 0 };
  for (const m of g.matches) {
    if (m.tour > upto || m.g1 === null) continue;
    const a = names[m.p1], b = names[m.p2];
    if (!sel.has(a) || !sel.has(b)) continue;
    t[a].gf += m.g1; t[a].ga += m.g2;
    t[b].gf += m.g2; t[b].ga += m.g1;
    if (m.g1 > m.g2) t[a].pts += 2;
    else if (m.g1 < m.g2) t[b].pts += 2;
    else { t[a].pts++; t[b].pts++; }
  }
  return t;
}

/* очки -> личные встречи -> разница -> забитые -> имя */
function rankOrder(g, st, upto) {
  const names = g.players;
  const byPts = new Map();
  for (const n of names) {
    if (!byPts.has(st[n].pts)) byPts.set(st[n].pts, []);
    byPts.get(st[n].pts).push(n);
  }
  const order = [];
  for (const pts of [...byPts.keys()].sort((a, b) => b - a)) {
    const grp = byPts.get(pts);
    if (grp.length === 1) { order.push(grp[0]); continue; }
    const h = h2hStats(g, grp, upto);
    grp.sort((a, b) =>
      (h[b].pts - h[a].pts) ||
      ((h[b].gf - h[b].ga) - (h[a].gf - h[a].ga)) ||
      (h[b].gf - h[a].gf) ||
      ((st[b].gf - st[b].ga) - (st[a].gf - st[a].ga)) ||
      (st[b].gf - st[a].gf) ||
      a.localeCompare(b, 'ru'));
    order.push(...grp);
  }
  return order;
}

function snapshots(g) {
  if (g.__snaps) return g.__snaps;
  const snaps = [];
  for (const tour of g.tours) {
    const st = statsUpTo(g, tour);
    const order = rankOrder(g, st, tour);
    const pos = {};
    order.forEach((n, i) => { pos[n] = i + 1; });
    snaps.push({ tour, order, pos, stats: st });
  }
  g.__snaps = snaps;
  return snaps;
}

/* ---------------- состояние / ссылки ---------------- */
function readHash() {
  const gm = location.hash.match(/(?:^#|&)g=(\d+)/);
  const tm = location.hash.match(/(?:^#|&)t=(\d+)/);
  let gi = 0, t = null;
  if (gm) { const v = +gm[1]; if (v >= 1 && v <= GROUPS.length) gi = v - 1; }
  if (tm) t = +tm[1];
  return { gi, t };
}
function storeKey() { return 'scorpion-rounds:' + DATA.key; }
function readStorage() {
  try { return JSON.parse(localStorage.getItem(storeKey()) || 'null'); } catch (e) { return null; }
}
function writeState() {
  const g = GROUPS[state.gi];
  const tour = g.tours[state.tourIdx];
  const hash = '#g=' + (state.gi + 1) + '&t=' + tour;
  try { history.replaceState(null, '', hash); } catch (e) {}
  try {
    localStorage.setItem(storeKey(), JSON.stringify({
      gi: state.gi, tour,
      vis: state.visible.map(s => [...s]),
    }));
  } catch (e) {}
}
(function restore() {
  const st = readStorage();
  if (st) {
    if (Number.isInteger(st.gi) && st.gi >= 0 && st.gi < GROUPS.length) state.gi = st.gi;
    if (Array.isArray(st.vis)) st.vis.forEach((arr, i) => {
      if (i >= GROUPS.length || !Array.isArray(arr)) return;
      const g = GROUPS[i];
      const set = new Set(arr.filter(n => g.players.includes(n)));
      if (set.size) state.visible[i] = set;
    });
  }
  const h = readHash();
  if (h.gi !== state.gi) state.gi = h.gi;
  if (h.t !== null) {
    const g = GROUPS[state.gi];
    const k = g.tours.indexOf(h.t);
    if (k >= 0) state.tourIdx = k;
  } else if (st && Number.isInteger(st.tour)) {
    const k = GROUPS[state.gi].tours.indexOf(st.tour);
    if (k >= 0) state.tourIdx = k;
  }
  const g = GROUPS[state.gi];
  if (state.tourIdx === null || state.tourIdx < 0 || state.tourIdx >= g.tours.length) {
    state.tourIdx = g.tours.length - 1;   // по умолчанию показываем итог
  }
})();

/* ---------------- отрисовка ---------------- */
function fmtHi(n) {
  return n > 0 ? '+' + n : String(n);
}

function renderHeader() {
  $('title').textContent = DATA.title;
  const g = GROUPS[state.gi];
  $('meta').innerHTML = [
    `<b>${esc(g.name)}</b>`,
    `${g.players.length} игроков`,
    `${g.tours.length} туров`,
    `обновлено ${DATA.generated}`,
    `<a href="${DATA.source}" target="_blank" rel="noopener">источник</a>`,
  ].join('<span>·</span>');
}

function renderTabs() {
  const box = $('tabs');
  if (GROUPS.length < 2) { box.innerHTML = ''; return; }
  box.innerHTML = GROUPS.map((g, i) =>
    `<button type="button" class="btn ${i === state.gi ? 'primary' : ''}" data-g="${i}">${esc(g.name)}</button>`
  ).join('');
  box.querySelectorAll('.btn').forEach(b => b.addEventListener('click', () => {
    state.gi = +b.dataset.g;
    state.tourIdx = Math.min(state.tourIdx, GROUPS[state.gi].tours.length - 1);
    update();
  }));
}

function renderControls() {
  const g = GROUPS[state.gi];
  const n = g.tours.length;
  const slider = $('slider');
  slider.max = n;
  slider.value = state.tourIdx + 1;
  slider.style.setProperty('--p', ((state.tourIdx) / Math.max(1, n - 1) * 100) + '%');
  $('tourVal').textContent = `Тур ${g.tours[state.tourIdx]} из ${n}`;
  $('prevBtn').disabled = state.tourIdx === 0;
  $('nextBtn').disabled = state.tourIdx === n - 1;
  $('playBtn').textContent = state.playing ? '⏸' : '▶';
  $('tourhint').textContent = `таблица на момент после ${g.tours[state.tourIdx]} тура`;
}

function renderLegend() {
  const g = GROUPS[state.gi];
  const vis = state.visible[state.gi];
  const finalOrder = snapshots(g)[snapshots(g).length - 1].order;
  $('legend').innerHTML = finalOrder.map(n => {
    const on = vis.has(n);
    return `<button type="button" class="lg ${on ? '' : 'off'}" data-name="${esc(n)}" aria-pressed="${on}">` +
      `<span class="sw" style="background:${COLOR[state.gi][n]}"></span>${esc(n)}</button>`;
  }).join('');
  $('legend').querySelectorAll('.lg').forEach(el => el.addEventListener('click', () => {
    const name = el.dataset.name;
    if (vis.has(name)) vis.delete(name); else vis.add(name);
    renderLegend();
    renderChart();
    writeState();
  }));
}

function renderTable() {
  const g = GROUPS[state.gi];
  const snaps = snapshots(g);
  const snap = snaps[state.tourIdx];
  const prev = state.tourIdx > 0 ? snaps[state.tourIdx - 1] : null;
  const head = `<thead><tr>
    <th>#</th><th title="Изменение позиции за тур">Δ</th><th class="l">Игрок</th>
    <th title="Игры">И</th><th title="Победы">В</th><th title="Ничьи">Н</th>
    <th title="Поражения">П</th><th class="col-hide-sm" title="Забитые : пропущенные">Шайбы</th>
    <th title="Разница шайб">РШ</th><th>Очки</th></tr></thead>`;
  const body = snap.order.map((name, i) => {
    const s = snap.stats[name];
    const diff = s.gf - s.ga;
    const d = prev ? (prev.pos[name] - snap.pos[name]) : 0;
    const dcls = d > 0 ? 'up' : d < 0 ? 'down' : 'same';
    const dtext = d === 0 ? '—' : (d > 0 ? '▲' + d : '▼' + (-d));
    return `<tr>
      <td class="place">${i + 1}</td>
      <td><span class="delta ${dcls}">${dtext}</span></td>
      <td class="l name"><span class="dot" style="background:${COLOR[state.gi][name]}"></span>${esc(name)}</td>
      <td>${s.g}</td><td>${s.w}</td><td>${s.d}</td><td>${s.l}</td>
      <td class="col-hide-sm">${s.gf}:${s.ga}</td>
      <td class="${diff > 0 ? 'diff-pos' : diff < 0 ? 'diff-neg' : ''}">${diff > 0 ? '+' + diff : diff}</td>
      <td class="pts">${s.pts}</td>
    </tr>`;
  }).join('');
  $('table').innerHTML = `<table class="st">${head}<tbody>${body}</tbody></table>`;
  const played = snap.order.reduce((a, n) => a + snap.stats[n].g, 0) / 2;
  $('tablehint').textContent = `${played} из ${g.matches.length} матчей сыграно`;
}

function renderMatches() {
  const g = GROUPS[state.gi];
  const tour = g.tours[state.tourIdx];
  const list = g.matches.filter(m => m.tour === tour)
    .sort((a, b) => (a.table || 0) - (b.table || 0));
  if (!list.length) {
    $('matches').innerHTML = '<div class="empty">В этом туре нет матчей.</div>';
    return;
  }
  $('matches').innerHTML = list.map(m => {
    const a = g.players[m.p1], b = g.players[m.p2];
    const done = m.g1 !== null;
    let aCls = '', bCls = '', score = '— : —';
    if (done) {
      score = m.g1 + ' : ' + m.g2;
      const aw = m.g1 > m.g2, bw = m.g2 > m.g1;
      aCls = aw ? 'win' : (bw ? 'lose' : '');
      bCls = bw ? 'win' : (aw ? 'lose' : '');
    }
    return `<div class="m">
      <span class="tno">Стол ${m.table ?? '—'}</span>
      <span class="p1 ${aCls}">${esc(a)}</span>
      <span class="sc ${done ? '' : 'pend'}">${score}</span>
      <span class="p2 ${bCls}">${esc(b)}</span>
    </div>`;
  }).join('');
}

/* ---------------- график ---------------- */
const CHART_W = 880, CHART_H = 380;
const PAD = { l: 34, r: 16, t: 16, b: 30 };

function svgEl(tag, attrs) {
  const el = document.createElementNS(NS, tag);
  for (const k in attrs) el.setAttribute(k, attrs[k]);
  return el;
}

function chartGeom() {
  const g = GROUPS[state.gi];
  const snaps = snapshots(g);
  const n = g.players.length, r = snaps.length;
  const x = i => r > 1 ? PAD.l + i * (CHART_W - PAD.l - PAD.r) / (r - 1) : (CHART_W - PAD.l - PAD.r) / 2 + PAD.l;
  const y = p => n > 1 ? PAD.t + (p - 1) * (CHART_H - PAD.t - PAD.b) / (n - 1) : (CHART_H - PAD.t - PAD.b) / 2 + PAD.t;
  return { g, snaps, n, r, x, y };
}

let chartState = null;

function renderChart() {
  const box = $('chartBox');
  box.querySelectorAll('svg').forEach(el => el.remove());
  const { g, snaps, n, r, x, y } = chartGeom();
  const svg = svgEl('svg', { class: 'chart', viewBox: `0 0 ${CHART_W} ${CHART_H}`, role: 'img' });
  const vis = state.visible[state.gi];

  // подпись оси
  const cap = svgEl('text', {
    x: 11, y: (PAD.t + CHART_H - PAD.b) / 2, fill: '#7f8ea3', 'font-size': 11,
    'text-anchor': 'middle', transform: `rotate(-90 11 ${(PAD.t + CHART_H - PAD.b) / 2})`,
  });
  cap.textContent = 'место';
  svg.appendChild(cap);

  // сетка по позициям
  for (let p = 1; p <= n; p++) {
    svg.appendChild(svgEl('line', { x1: PAD.l, y1: y(p), x2: CHART_W - PAD.r, y2: y(p), stroke: '#222b37', 'stroke-width': 1 }));
    const t = svgEl('text', { x: PAD.l - 8, y: y(p) + 4, fill: '#7f8ea3', 'font-size': 11, 'text-anchor': 'end' });
    t.textContent = p;
    svg.appendChild(t);
  }
  // вертикали по турам + подписи
  snaps.forEach((s, i) => {
    svg.appendChild(svgEl('line', { x1: x(i), y1: PAD.t, x2: x(i), y2: CHART_H - PAD.b, stroke: '#1c232d', 'stroke-width': 1 }));
    if (r <= 16 || i % Math.ceil(r / 14) === 0 || i === r - 1) {
      const t = svgEl('text', { x: x(i), y: CHART_H - PAD.b + 16, fill: '#7f8ea3', 'font-size': 11, 'text-anchor': 'middle' });
      t.textContent = s.tour;
      svg.appendChild(t);
    }
  });

  // подсветка выбранного тура
  const selX = x(state.tourIdx);
  svg.appendChild(svgEl('line', { x1: selX, y1: PAD.t, x2: selX, y2: CHART_H - PAD.b, stroke: '#58a6ff', 'stroke-dasharray': '4 5', 'stroke-width': 1.2, opacity: .55 }));

  // линии
  const order = snaps[snaps.length - 1].order;
  for (const name of order) {
    if (!vis.has(name)) continue;
    const color = COLOR[state.gi][name];
    const pts = snaps.map((s, i) => `${x(i)},${y(s.pos[name])}`).join(' ');
    svg.appendChild(svgEl('polyline', {
      points: pts, fill: 'none', stroke: color, 'stroke-width': 2,
      'stroke-linejoin': 'round', 'stroke-linecap': 'round', opacity: .95,
    }));
    snaps.forEach((s, i) => {
      const sel = i === state.tourIdx;
      svg.appendChild(svgEl('circle', {
        cx: x(i), cy: y(s.pos[name]), r: sel ? 4.4 : 2.9, fill: color,
        stroke: sel ? '#0e1116' : 'none', 'stroke-width': sel ? 1.6 : 0,
        'data-p': name, 'data-i': i,
      }));
    });
  }

  // слой подсказки
  const hover = svgEl('g', { id: 'hoverLayer' });
  svg.appendChild(hover);

  // перехват мыши
  const over = svgEl('rect', {
    x: PAD.l, y: PAD.t, width: CHART_W - PAD.l - PAD.r, height: CHART_H - PAD.t - PAD.b,
    fill: 'transparent', style: 'cursor:crosshair',
  });
  svg.appendChild(over);

  const tip = $('tip');
  over.addEventListener('mousemove', ev => {
    const rect = svg.getBoundingClientRect();
    const sx = (ev.clientX - rect.left) / rect.width * CHART_W;
    let i = r > 1 ? Math.round((sx - PAD.l) / ((CHART_W - PAD.l - PAD.r) / (r - 1))) : 0;
    i = Math.max(0, Math.min(r - 1, i));
    const s = snaps[i];
    hover.innerHTML = '';
    hover.appendChild(svgEl('line', {
      x1: x(i), y1: PAD.t, x2: x(i), y2: CHART_H - PAD.b,
      stroke: '#8d9bad', 'stroke-width': 1, 'stroke-dasharray': '3 4', opacity: .6,
    }));
    const shown = s.order.filter(nm => vis.has(nm));
    shown.forEach(nm => {
      hover.appendChild(svgEl('circle', {
        cx: x(i), cy: y(s.pos[nm]), r: 4.6, fill: 'none',
        stroke: COLOR[state.gi][nm], 'stroke-width': 2,
      }));
    });
    const rows = shown.map(nm => {
      const st = s.stats[nm];
      return `<div class="row"><span class="nm"><span class="dot" style="background:${COLOR[state.gi][nm]}"></span>${esc(nm)}</span>` +
        `<b>${s.pos[nm]} место · ${st.pts} очк.</b></div>`;
    }).join('');
    tip.innerHTML = `<div class="tt">После тура ${s.tour}</div>` + rows;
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
  over.addEventListener('mouseleave', () => {
    hover.innerHTML = '';
    tip.classList.remove('show');
  });

  box.appendChild(svg);
  chartState = { svg, hover, x, y, snaps, vis };
}

function renderFooter() {
  const g = GROUPS[state.gi];
  $('footer').innerHTML =
    `Позиция считается после каждого тура: очки (победа 2, ничья 1, поражение 0) → личные встречи → разница шайб → забитые. ` +
    `Сыграно матчей: ${g.matches.filter(m => m.g1 !== null).length} из ${g.matches.length}. ` +
    `Файл сгенерирован ${DATA.generated} из <a href="${DATA.source}">${esc(DATA.source)}</a>. ` +
    `Выбор тура и линий запоминается в адресе и браузере.`;
}

/* ---------------- обновление ---------------- */
function update() {
  renderHeader();
  renderTabs();
  renderControls();
  renderLegend();
  renderTable();
  renderMatches();
  renderChart();
  renderFooter();
  writeState();
}

function setTour(idx) {
  const n = GROUPS[state.gi].tours.length;
  state.tourIdx = Math.max(0, Math.min(n - 1, idx));
  update();
}

$('slider').addEventListener('input', e => setTour(+e.target.value - 1));
$('prevBtn').addEventListener('click', () => setTour(state.tourIdx - 1));
$('nextBtn').addEventListener('click', () => setTour(state.tourIdx + 1));
$('playBtn').addEventListener('click', () => {
  if (state.playing) {
    clearInterval(state.playing); state.playing = null;
    $('playBtn').textContent = '▶';
    return;
  }
  if (state.tourIdx >= GROUPS[state.gi].tours.length - 1) state.tourIdx = 0;
  state.playing = setInterval(() => {
    if (state.tourIdx >= GROUPS[state.gi].tours.length - 1) {
      clearInterval(state.playing); state.playing = null;
      $('playBtn').textContent = '▶';
      return;
    }
    setTour(state.tourIdx + 1);
  }, 1100);
  $('playBtn').textContent = '⏸';
});
$('allBtn').addEventListener('click', () => {
  state.visible[state.gi] = new Set(GROUPS[state.gi].players);
  renderLegend(); renderChart(); writeState();
});
$('noneBtn').addEventListener('click', () => {
  state.visible[state.gi] = new Set();
  renderLegend(); renderChart(); writeState();
});
window.addEventListener('hashchange', () => {
  const h = readHash();
  if (h.gi !== state.gi) { state.gi = h.gi; }
  if (h.t !== null) {
    const k = GROUPS[state.gi].tours.indexOf(h.t);
    if (k >= 0) state.tourIdx = k;
  }
  update();
});
window.addEventListener('resize', () => renderChart());

update();
</script>
<a href="index.html" style="position:fixed;right:16px;bottom:16px;z-index:999;background:#1c232d;border:1px solid #2a3442;color:#cfe4ff;font:600 12.5px/1 -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;padding:9px 13px;border-radius:999px;text-decoration:none;box-shadow:0 6px 18px rgba(0,0,0,.35);opacity:.92">← Все страницы</a>
</body>
</html>
"""


def build_html(data):
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return TEMPLATE.replace("__TITLE__", html.escape(data["html_title"])).replace("__DATA__", payload)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def slug_from_url(url):
    path = urllib.parse.urlparse(url).path
    parts = [p for p in path.strip("/").split("/") if p]
    if "stage" in parts:
        parts = parts[parts.index("stage"):]
    parts = [p for p in parts if p in ("stage", "matches") or p.isdigit()]
    slug = "-".join(parts) if parts else "scorpion-rounds"
    slug = slug.replace("-matches", "-rounds")
    if "rounds" not in slug:
        slug += "-rounds"
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", slug).strip("-")
    return (slug or "scorpion-rounds") + ".html"


def main():
    ap = argparse.ArgumentParser(
        description="Таблица по турам + график позиций (страница «Расписание и результаты» Scorpion).")
    ap.add_argument("url", nargs="?", help="URL страницы .../tournament/stage/<id>/matches/")
    ap.add_argument("-o", "--out", help="имя выходного HTML-файла")
    ap.add_argument("--no-open", dest="open_browser", action="store_false",
                    help="не открывать браузер после генерации")
    ap.add_argument("--from-file", metavar="FILE", help="разобрать сохранённую страницу")
    ap.set_defaults(open_browser=True)
    args = ap.parse_args()

    if args.from_file:
        with open(args.from_file, encoding="utf-8", errors="replace") as f:
            raw = f.read()
        source_url = "file://" + os.path.abspath(args.from_file)
        default_out = "scorpion-rounds.html"
    else:
        if not args.url:
            ap.error("нужен URL страницы расписания (или --from-file FILE)")
        raw = fetch_url(args.url)
        source_url = args.url
        default_out = slug_from_url(args.url)

    title, groups = parse_matches_page(raw)
    print(f"Турнир: {title}")
    for g in groups:
        finished = sum(1 for m in g["matches"] if m["g1"] is not None)
        print(f"  {g['name']}: игроков {len(g['players'])}, туров {len(g['tours'])}, "
              f"матчей {finished} из {len(g['matches'])}")
        if not g["tours"]:
            raise SystemExit(f"Группа «{g['name']}»: не найдено ни одного тура.")

    if not source_url.startswith("file://"):
        validate(groups, source_url)

    # порядок игроков — по финальной таблице; индексы матчей пересобираем
    groups_out = []
    for g in groups:
        last = g["tours"][-1]
        order = rank_order(g, table_after(g, last), last)
        old_names = g["players"]
        idx = {n: i for i, n in enumerate(order)}
        matches = [
            {"tour": m["tour"],
             "p1": idx[old_names[m["p1"]]],
             "p2": idx[old_names[m["p2"]]],
             "g1": m["g1"], "g2": m["g2"], "table": m["table"]}
            for m in g["matches"]
        ]
        groups_out.append({
            "name": g["name"],
            "players": order,
            "tours": g["tours"],
            "matches": matches,
        })

    data = {
        "title": title,
        "html_title": title + " — по турам",
        "source": source_url,
        "generated": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "key": urllib.parse.urlparse(source_url).path or "local",
        "groups": groups_out,
    }
    out = args.out or default_out
    with open(out, "w", encoding="utf-8") as f:
        f.write(build_html(data))
    print(f"Готово: {os.path.abspath(out)}")
    if args.open_browser:
        try:
            import webbrowser
            webbrowser.open("file://" + os.path.abspath(out))
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
