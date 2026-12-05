#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sheet_playoff.py — плей-офф из Google-таблицы (или .xlsx) в HTML-страницу
в стиле остальных страниц: сетка (верхняя/нижняя + гранд-финал), счёта серий,
итоговые места.

Пример:
    python3 sheet_playoff.py "https://docs.google.com/spreadsheets/d/<id>/edit#gid=0"
    python3 sheet_playoff.py --file playoff.xlsx --title "Кубок …"

xlsx читается без сторонних библиотек (zipfile + xml.etree).
"""

import argparse
import html as html_mod
import io
import json
import os
import posixpath
import re
import sys
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
OREL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

# --------------------------------------------------------------------------
# xlsx
# --------------------------------------------------------------------------


def col_to_idx(letters):
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n


def parse_sheet_xml(xml_bytes, shared):
    root = ET.fromstring(xml_bytes)
    grid = {}
    for row in root.iter(M + "row"):
        r = int(row.get("r"))
        for c in row.findall(M + "c"):
            ref = c.get("r") or ""
            m = re.match(r"([A-Z]+)(\d+)", ref)
            if not m:
                continue
            col = col_to_idx(m.group(1))
            t = c.get("t")
            if t == "inlineStr":
                v = "".join(x.text or "" for x in c.iter(M + "t"))
            else:
                v = c.findtext(M + "v")
                if v is None:
                    continue
                if t == "s":
                    v = shared[int(v)]
                elif t in ("str", "e"):
                    pass
                else:
                    try:
                        f = float(v)
                        v = int(f) if f.is_integer() else f
                    except ValueError:
                        pass
            if isinstance(v, str):
                v = v.replace("\xa0", " ").strip()
                if not v:
                    continue
            grid.setdefault(r, {})[col] = v
    return grid


def read_xlsx(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
        for si in root.findall(M + "si"):
            shared.append("".join(t.text or "" for t in si.iter(M + "t")))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    relmap = {r.get("Id"): r.get("Target") for r in rels.findall(REL + "Relationship")}
    out = []
    for s in wb.find(M + "sheets").findall(M + "sheet"):
        target = relmap.get(s.get(OREL + "id"))
        if not target:
            continue
        target = target.lstrip("/") if target.startswith("/") else posixpath.normpath(
            posixpath.join("xl", target))
        out.append((s.get("name"), parse_sheet_xml(z.read(target), shared)))
    return out


# --------------------------------------------------------------------------
# Разбор блоков-матчей
# --------------------------------------------------------------------------

LABEL_WORDS = ("пара", "место", "проигравший", "победитель")


def is_name(v):
    if not isinstance(v, str):
        return False
    s = v.strip()
    if not s or re.search(r"\d", s):
        return False
    low = s.lower()
    if any(w in low for w in LABEL_WORDS):
        return False
    return bool(re.search(r"[А-Яа-яA-Za-z]", s))


def is_num(v):
    return isinstance(v, (int, float))


def num(v):
    return int(v) if isinstance(v, float) and v.is_integer() else v


def find_blocks(grid):
    max_col = max((max(c) for c in grid.values()), default=0)
    blocks = []
    for r1 in sorted(grid):
        for c, v in sorted(grid[r1].items()):
            if not is_name(v) or c > max_col - 2:
                continue
            r2 = r1 + 1
            v2 = grid.get(r2, {}).get(c)
            if not is_name(v2) or is_name(grid.get(r1 - 1, {}).get(c)):
                continue
            games, wins, win_col = [], None, None
            phase = "games"
            for col in range(c + 1, max_col + 2):
                a = grid.get(r1, {}).get(col)
                b = grid.get(r2, {}).get(col)
                na, nb = is_num(a), is_num(b)
                if phase == "games":
                    if na and nb:
                        games.append((num(a), num(b)))
                    elif not na and not nb:
                        phase = "gap"
                    else:
                        break
                else:
                    if na and nb:
                        wins = (num(a), num(b))
                        win_col = col
                        break
                    if col > c + 25:
                        break
            if wins is None or not games:
                continue
            labels = []
            for rr in (r1, r2):
                for cc in range(max(1, c - 4), c):
                    val = grid.get(rr, {}).get(cc)
                    if isinstance(val, str) and val.strip() and not is_name(val):
                        labels.append(val.strip())
            # победы считаем по играм (в таблице изредка встречаются опечатки)
            g1 = sum(1 for a, b in games if a > b)
            g2 = sum(1 for a, b in games if a < b)
            if [g1, g2] != [int(wins[0]), int(wins[1])]:
                print(f"  ! {v} — {v2}: игры {g1}:{g2}, в таблице победы "
                      f"{int(wins[0])}:{int(wins[1])} — считаю по играм",
                      file=sys.stderr)
            blocks.append({
                "p1": str(v).strip(), "p2": str(v2).strip(),
                "games": games, "w1": g1, "w2": g2,
                "sheet_wins": (int(wins[0]), int(wins[1])),
                "labels": labels, "label": labels[0] if labels else "",
                "label2": labels[1] if len(labels) > 1 else "",
                "win_col": win_col, "col": c,
            })
    return blocks


def winner_of(b):
    if b["w1"] > b["w2"]:
        return b["p1"]
    if b["w2"] > b["w1"]:
        return b["p2"]
    return None


def loser_of(b):
    w = winner_of(b)
    return None if w is None else (b["p2"] if w == b["p1"] else b["p1"])


def group_rounds(blocks):
    cols = sorted({b["win_col"] for b in blocks})
    groups = []
    for c in cols:
        if groups and c - groups[-1][-1] <= 2:
            groups[-1].append(c)
        else:
            groups.append([c])
    return [[b for b in blocks if b["win_col"] in g] for g in groups]


def build_bracket(blocks):
    """Восстанавливает роли матчей по результатам."""
    rounds = group_rounds(blocks)
    if len(rounds) < 4:
        raise ValueError("ожидались 4 раунда (1/2, финалы сеток, гранд-финал)")
    r1, r2, r3, r4 = rounds[0], rounds[1], rounds[2], rounds[3]

    wb_r1 = [b for b in r1 if re.search(r"пара\s*[12]\b", b["label"].lower())]
    if len(wb_r1) != 2:
        raise ValueError("не нашёл две пары верхней сетки («Пара 1», «Пара 2»)")
    wb_winners = {winner_of(b) for b in wb_r1}

    wb_final = next((b for b in r2 if {b["p1"], b["p2"]} == wb_winners), None)
    if not wb_final:
        raise ValueError("не нашёл финал верхней сетки")

    lb_r1 = [b for b in r1 if b not in wb_r1]
    lb_winners = {winner_of(b) for b in lb_r1}
    lb_r2 = next((b for b in r2 if {b["p1"], b["p2"]} == lb_winners), None)
    if not lb_r2:
        raise ValueError("не нашёл второй раунд нижней сетки")

    lb_r3 = next((b for b in r3
                  if {b["p1"], b["p2"]} == {loser_of(wb_final), winner_of(lb_r2)}), None)
    if not lb_r3:
        raise ValueError("не нашёл финал нижней сетки")

    final = next((b for b in r4
                  if {b["p1"], b["p2"]} == {winner_of(wb_final), winner_of(lb_r3)}), None)
    if not final:
        raise ValueError("не нашёл гранд-финал")

    roles = {
        "WB1": wb_r1, "WB2": [wb_final], "LB1": lb_r1,
        "LB2": [lb_r2], "LB3": [lb_r3], "GF": [final],
    }
    places = {
        "1": winner_of(final), "2": loser_of(final),
        "3": loser_of(lb_r3), "4": loser_of(lb_r2),
        "5-6": [loser_of(b) for b in lb_r1],
    }
    return roles, places


# --------------------------------------------------------------------------
# Сборка данных страницы
# --------------------------------------------------------------------------

ROLE_TITLE = {
    "WB1": "Верхняя сетка · 1/2 финала",
    "WB2": "Верхняя сетка · финал",
    "LB1": "Нижняя сетка · раунд 1",
    "LB2": "Нижняя сетка · раунд 2",
    "LB3": "Нижняя сетка · финал",
    "GF": "Гранд-финал",
}


def short_label(b):
    parts = []
    for s in (b["label"], b["label2"]):
        if not s:
            continue
        s = re.sub(r"\s*по итогам лиги\s*$", "", s.strip(), flags=re.I)
        parts.append(s)
    if not parts:
        return ""
    if parts[0].lower().startswith("пара"):
        m = re.match(r"(Пара\s*\d+)[:\s]+(.*)", parts[0])
        return f"{m.group(1)} · {m.group(2)}" if m and m.group(2) else parts[0]
    return " · ".join(parts)


def build_league(sheet_name, grid, index):
    blocks = find_blocks(grid)
    if len(blocks) < 4:
        return None
    roles, places = build_bracket(blocks)
    best_of = max(max(b["w1"], b["w2"]) for b in blocks)
    title = sheet_name
    if 1 in grid and grid[1].get(1):
        title = str(grid[1][1]).strip()
    title = re.sub(r"\s*плей-офф\s*$", "", title, flags=re.I).strip() or sheet_name

    out_roles = {}
    for role, items in roles.items():
        out_roles[role] = [{
            "role": role,
            "roleTitle": ROLE_TITLE[role],
            "short": short_label(b),
            "p1": b["p1"], "p2": b["p2"],
            "games": b["games"], "w1": b["w1"], "w2": b["w2"],
            "winner": winner_of(b),
        } for b in items]

    return {
        "id": index, "sheet": sheet_name, "title": title,
        "bestOf": best_of, "roles": out_roles, "places": places,
        "count": len(blocks),
    }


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
  .tabs:empty{display:none}
  main{padding:18px 0 40px}
  .panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px 16px 18px;margin-bottom:16px}
  .panel-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px}
  h2{margin:0;font-size:15px;font-weight:600;letter-spacing:.2px}
  h2 .hint{color:var(--muted);font-weight:400;font-size:12.5px;margin-left:8px}
  .btn{background:var(--panel2);color:var(--text);border:1px solid var(--line);border-radius:999px;padding:5px 12px;font-size:12.5px;cursor:pointer;font-family:inherit;transition:border-color .12s,background .12s,color .12s}
  .btn:hover{border-color:#3d4c60}
  .btn.primary{border-color:rgba(88,166,255,.5);color:#cfe4ff;background:rgba(88,166,255,.12)}

  .podium{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px}
  .place{background:var(--panel2);border:1px solid var(--line);border-radius:11px;padding:11px 13px;display:flex;align-items:center;gap:11px}
  .place .num{width:30px;height:30px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:13px;background:#232d3b;color:#c9d6e8;flex:0 0 auto}
  .place .who{font-weight:600;font-size:14px;line-height:1.25}
  .place .sub{display:block;color:var(--muted);font-size:11px;font-weight:400}
  .place.p1{border-color:rgba(227,179,65,.55);background:rgba(227,179,65,.08)}
  .place.p1 .num{background:var(--gold);color:#231a03}
  .place.p2{border-color:rgba(169,183,201,.5);background:rgba(169,183,201,.07)}
  .place.p2 .num{background:var(--silver);color:#1a2028}
  .place.p3{border-color:rgba(201,138,90,.5);background:rgba(201,138,90,.08)}
  .place.p3 .num{background:var(--bronze);color:#25150a}
  .place.p56 .who{font-size:13.5px}

  .bracket{display:grid;grid-template-columns:88px repeat(3,minmax(230px,1fr)) minmax(240px,1.12fr);gap:14px;align-items:stretch}
  .lane-label{display:flex;align-items:center;justify-content:center;text-align:center;color:var(--muted);font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:.6px;writing-mode:vertical-rl;transform:rotate(180deg);border-radius:10px;background:linear-gradient(180deg,rgba(88,166,255,.07),rgba(88,166,255,.01))}
  .lane{display:flex;flex-direction:column;gap:12px;justify-content:center}
  #wb1{grid-area:1/2}#wb2{grid-area:1/3}
  #lb1{grid-area:2/2}#lb2{grid-area:2/3}#lb3{grid-area:2/4}
  #gf{grid-area:1/5/3/6;align-self:center}
  .wblabel{grid-area:1/1}.lblabel{grid-area:2/1}
  .match{background:var(--panel2);border:1px solid var(--line);border-radius:11px;padding:9px 11px 10px;transition:border-color .15s}
  .match:hover{border-color:#3d4c60}
  .match .mrole{color:var(--muted);font-size:10.5px;text-transform:uppercase;letter-spacing:.5px;font-weight:600}
  .match .mlabel{color:#71809a;font-size:11px;margin-top:1px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .match .mplayers{margin-top:7px;display:flex;flex-direction:column;gap:2px}
  .pl{display:flex;align-items:center;gap:8px;padding:4px 6px;border-radius:7px;border-left:3px solid transparent;font-size:13.5px}
  .pl .nm{flex:1 1 auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#c5d2e2}
  .pl .w{font-variant-numeric:tabular-nums;font-weight:700;color:#93a3b7;min-width:16px;text-align:right}
  .pl.win{background:rgba(63,185,80,.10);border-left-color:var(--win)}
  .pl.win .nm{color:#eaf3ff;font-weight:600}
  .pl.win .w{color:var(--win)}
  .games{display:flex;flex-wrap:wrap;gap:4px;margin-top:7px}
  .g{font-size:11px;font-variant-numeric:tabular-nums;padding:1px 5px;border-radius:5px;background:#141a22;color:#93a3b7}
  .g.win{color:var(--win);background:rgba(63,185,80,.10)}
  .g.loss{color:var(--loss);background:rgba(248,81,73,.10)}
  .g.draw{color:var(--draw);background:rgba(210,153,34,.10)}
  .mnone{color:var(--muted);font-size:12px;padding:10px 2px}

  .note{color:var(--muted);font-size:12px;line-height:1.55;margin-top:12px}
  .note b{color:#b7c5d8;font-weight:550}
  footer{color:#5d6b7d;font-size:12px;line-height:1.6;padding-top:4px;overflow-wrap:anywhere}
  .empty{color:var(--muted);padding:18px 4px;font-size:13.5px}

  @media (max-width:1100px){
    .bracket{display:flex;flex-direction:column;gap:12px}
    .lane-label{writing-mode:horizontal-tb;transform:none;padding:6px 10px;justify-content:flex-start;background:var(--panel2);border:1px solid var(--line)}
    .wblabel{order:0}#wb1,#wb2{order:1}.lblabel{order:2}#lb1,#lb2,#lb3{order:3}#gf{order:4}
    .lane{width:100%}
    .match{width:100%}
  }
  @media print{
    body{background:#fff;color:#000}
    header.top{position:static;background:none}
    .panel,.match,.place{border-color:#ccc;background:#fff}
    .pl.win{background:#eef7ef}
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
  <section class="panel">
    <div class="panel-head">
      <h2>Итоговые места <span class="hint" id="placesHint"></span></h2>
    </div>
    <div class="podium" id="podium"></div>
  </section>

  <section class="panel">
    <div class="panel-head">
      <h2>Сетка плей-офф <span class="hint" id="gridHint"></span></h2>
    </div>
    <div class="bracket" id="bracket"></div>
    <div class="note">
      <b>Как читать:</b> в карточке — серия двух игроков; справа от имени число побед в серии,
      ниже — счёта по играм (от лица первого игрока). Зелёным подсвечен победитель серии.
      Проигравшие в верхней сетке опускаются в нижнюю; победитель нижней встречается
      с победителем верхней в гранд-финале.
    </div>
  </section>

  <footer id="footer"></footer>
</main>
<script>
const DATA = __DATA__;
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

const state = { li: 0 };

function readHash() {
  const m = location.hash.match(/(?:^#|&)l=(\d+)/);
  if (m) {
    const v = +m[1];
    if (v >= 1 && v <= DATA.leagues.length) return v - 1;
  }
  return 0;
}
function writeHash() {
  try { history.replaceState(null, '', '#l=' + (state.li + 1)); } catch (e) {}
}

function renderHeader() {
  $('title').textContent = DATA.title;
  $('meta').innerHTML = [
    `${DATA.leagues.length} лиги: ${DATA.leagues.map(L => esc(L.title)).join(' · ')}`,
    `обновлено ${DATA.generated}`,
    `<a href="${DATA.source}" target="_blank" rel="noopener">источник</a>`,
  ].join('<span>·</span>');
}

function renderTabs() {
  $('tabs').innerHTML = DATA.leagues.map((L, i) =>
    `<button type="button" class="btn ${i === state.li ? 'primary' : ''}" data-i="${i}">${esc(L.title)}</button>`
  ).join('');
  $('tabs').querySelectorAll('.btn').forEach(b => b.addEventListener('click', () => {
    state.li = +b.dataset.i;
    render();
  }));
}

function placeCard(num, who, cls, sub) {
  return `<div class="place ${cls}"><span class="num">${num}</span>` +
    `<span class="who">${esc(who || '—')}${sub ? `<span class="sub">${esc(sub)}</span>` : ''}</span></div>`;
}

function renderPodium(L) {
  const p = L.places;
  const fifth = (p['5-6'] || []).filter(Boolean);
  const cards = [
    placeCard('1', p['1'], 'p1', 'чемпион'),
    placeCard('2', p['2'], 'p2', 'финалист'),
    placeCard('3', p['3'], 'p3', ''),
    placeCard('4', p['4'], '', ''),
  ];
  if (fifth.length) {
    cards.push(`<div class="place p56"><span class="num">5–6</span><span class="who">${fifth.map(esc).join('<br>')}</span></div>`);
  }
  $('podium').innerHTML = cards.join('');
  $('placesHint').textContent = 'по результатам сетки';
}

function gameChips(b) {
  return b.games.map(([a, c]) => {
    const cls = a > c ? 'win' : a < c ? 'loss' : 'draw';
    return `<span class="g ${cls}">${a}:${c}</span>`;
  }).join('');
}

function matchCard(b) {
  const p1win = b.winner === b.p1, p2win = b.winner === b.p2;
  const label = b.short || '';
  return `<div class="match">
    <div class="mrole">${esc(b.roleTitle)}</div>
    ${label ? `<div class="mlabel" title="${esc(label)}">${esc(label)}</div>` : ''}
    <div class="mplayers">
      <div class="pl ${p1win ? 'win' : ''}"><span class="nm">${esc(b.p1)}</span><span class="w">${b.w1}</span></div>
      <div class="pl ${p2win ? 'win' : ''}"><span class="nm">${esc(b.p2)}</span><span class="w">${b.w2}</span></div>
    </div>
    <div class="games">${gameChips(b)}</div>
  </div>`;
}

function renderBracket(L) {
  const R = L.roles;
  const lane = items => (items && items.length ? items.map(matchCard).join('') : '<div class="mnone">нет матча</div>');
  $('bracket').innerHTML =
    `<div class="lane-label wblabel">Верхняя сетка</div>` +
    `<div class="lane" id="wb1">${lane(R.WB1)}</div>` +
    `<div class="lane" id="wb2">${lane(R.WB2)}</div>` +
    `<div class="lane-label lblabel">Нижняя сетка</div>` +
    `<div class="lane" id="lb1">${lane(R.LB1)}</div>` +
    `<div class="lane" id="lb2">${lane(R.LB2)}</div>` +
    `<div class="lane" id="lb3">${lane(R.LB3)}</div>` +
    `<div class="lane" id="gf">${lane(R.GF)}</div>`;
  $('gridHint').textContent = `серии до ${L.bestOf} побед · матчей ${L.count}`;
}

function renderFooter() {
  const L = DATA.leagues[state.li];
  $('footer').innerHTML =
    `Лист «${esc(L.sheet)}» · матчей ${L.count} · серии до ${L.bestOf} побед. ` +
    `Источник: <a href="${DATA.source}">${esc(DATA.source)}</a>. ` +
    `Страница сгенерирована ${DATA.generated}.`;
}

function render() {
  renderHeader();
  renderTabs();
  const L = DATA.leagues[state.li];
  renderPodium(L);
  renderBracket(L);
  renderFooter();
  writeHash();
}

window.addEventListener('hashchange', () => {
  const i = readHash();
  if (i !== state.li) { state.li = i; render(); }
});
state.li = readHash();
render();
</script>
<a href="kubok.html" style="position:fixed;right:16px;bottom:16px;z-index:999;background:#1c232d;border:1px solid #2a3442;color:#cfe4ff;font:600 12.5px/1 -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;padding:9px 13px;border-radius:999px;text-decoration:none;box-shadow:0 6px 18px rgba(0,0,0,.35);opacity:.92">← Все страницы</a>
</body>
</html>
"""


def build_html(data):
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    title = html_mod.escape(data["title"])
    return TEMPLATE.replace("__TITLE__", title).replace("__DATA__", payload)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def load_sheet(source):
    if re.search(r"docs\.google\.com/spreadsheets/d/", source):
        m = re.search(r"/d/([A-Za-z0-9_-]+)", source)
        if not m:
            raise SystemExit("Не удалось понять ID таблицы из ссылки.")
        url = f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=xlsx"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                data = r.read()
        except Exception as e:  # noqa: BLE001
            raise SystemExit(f"Не удалось скачать таблицу: {e}")
    else:
        with open(source, "rb") as f:
            data = f.read()
    return read_xlsx(data)


def main():
    ap = argparse.ArgumentParser(
        description="Плей-офф из Google-таблицы/.xlsx в HTML (сетка + итоговые места).")
    ap.add_argument("source", nargs="?", help="ссылка на Google-таблицу или путь к .xlsx")
    ap.add_argument("--file", help="локальный .xlsx (альтернатива source)")
    ap.add_argument("--title", help="заголовок страницы")
    ap.add_argument("-o", "--out", help="имя выходного HTML")
    ap.add_argument("--no-open", dest="open_browser", action="store_false")
    ap.set_defaults(open_browser=True)
    args = ap.parse_args()

    source = args.file or args.source
    if not source:
        ap.error("нужна ссылка на таблицу или --file файл.xlsx")

    sheets = load_sheet(source)
    leagues, skipped = [], []
    for idx, (name, grid) in enumerate(sheets):
        try:
            L = build_league(name, grid, idx)
        except ValueError as e:
            skipped.append((name, str(e)))
            continue
        if L and L["count"] >= 6:
            leagues.append(L)
        else:
            skipped.append((name, "не похоже на плей-офф сетку"))

    if not leagues:
        print("Не нашёл ни одного листа с плей-офф сеткой.", file=sys.stderr)
        for name, why in skipped:
            print(f"  {name}: {why}", file=sys.stderr)
        raise SystemExit(1)

    for name, why in skipped:
        print(f"  (пропущен лист «{name}»: {why})")

    print(f"Лиг: {len(leagues)}")
    for L in leagues:
        p = L["places"]
        print(f"  {L['title']}: матчей {L['count']}, до {L['bestOf']} побед")
        print(f"    места: 1 — {p['1']}, 2 — {p['2']}, 3 — {p['3']}, "
              f"4 — {p['4']}, 5-6 — {', '.join(p['5-6'])}")

    title = args.title or ("Плей-офф — " + " · ".join(L["title"] for L in leagues))
    data = {
        "title": title,
        "html_title": title,
        "source": source,
        "generated": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "leagues": leagues,
    }
    out = args.out or "playoff.html"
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
