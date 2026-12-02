#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scorpion_table.py — генератор интерактивной турнирной таблицы Scorpion.

Скачивает страницу «Подробные таблицы» (круговая система, матрица результатов),
парсит все результаты и собирает автономный HTML-файл, в котором можно
включать/выключать игроков и смотреть пересчитанную таблицу и их личные встречи.

Пример:
    python3 scorpion_table.py https://th.sportscorpion.com/rus/tournament/stage/24444/table/

Получится файл stage-24444-table.html, который откроется автоматически
(отключить автозапуск: --no-open).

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
# Загрузка страницы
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
    """Скачивает страницу. urllib, при проблеме с сетью/сертификатами — curl."""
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
        raise SystemExit(
            f"Не удалось скачать страницу: HTTP {e.code} ({e.reason}).\n"
            f"URL: {url}\n"
            "Скорее всего сайт блокирует не-браузерный запрос. "
            "Сохраните страницу в браузере (Cmd+S) и запустите с --from-file FILE."
        )
    except Exception as e:  # noqa: BLE001 — сеть/SSL/DNS: пробуем curl
        curl = _fetch_with_curl(url, timeout)
        if curl is not None:
            return curl
        raise SystemExit(
            f"Не удалось скачать страницу: {e}\nURL: {url}\n"
            "Проверьте интернет/URL или сохраните страницу и используйте --from-file."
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
# Парсинг страницы
# --------------------------------------------------------------------------

ROW_RE = re.compile(
    r'<tr>\s*<td class="but">\s*(\d+)\s*</td>\s*<td class="name"[^>]*>\s*'
    r'(?:<a [^>]*>)?([^<]+?)(?:</a>)?\s*</td>(.*?)</tr>',
    re.S,
)
CELL_RE = re.compile(r'<td class="(ft_score|ft_sep)"[^>]*title="([^"]*)"[^>]*>(.*?)</td>', re.S)
TD_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
# в клетке один или несколько матчей, каждый обёрнут в
# <div class="result-win|loss|draw">…</div> (может быть пометка <i class="moved">*</i>)
SCORE_DIV_RE = re.compile(r'<div class="result-(?:win|loss|draw)">(.*?)</div>', re.S)
SCORE_LOOSE_RE = re.compile(r"(\d+)\s*:\s*(\d+)")
TAG_RE = re.compile(r"<[^>]+>")
TABLE_START_RE = re.compile(r'<table[^>]*class="[^"]*resTable[^"]*"[^>]*>', re.I)
H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.S)
GROUP_LINK_RE = re.compile(r'href="([^"]*?/table/(\d+)/)"[^>]*>\s*([^<]*?)\s*</a>', re.S)


def clean_text(s):
    s = html.unescape(s).replace("\xa0", " ")
    return re.sub(r"\s+", " ", TAG_RE.sub("", s)).strip()


def cell_scores(inner):
    """Все результаты в клетке таблицы: [(голы игрока строки, голы соперника), ...]."""
    scores = []
    for block in SCORE_DIV_RE.findall(inner):
        text = clean_text(block)
        m = SCORE_LOOSE_RE.search(text)
        if m:
            scores.append((int(m.group(1)), int(m.group(2))))
    if not scores:  # на всякий случай: клетка без div-обёртки
        m = SCORE_LOOSE_RE.search(clean_text(inner))
        if m:
            scores.append((int(m.group(1)), int(m.group(2))))
    return scores


def split_groups(raw):
    """Возвращает [(group_name, html_block), ...] — по одной на каждую таблицу-матрицу."""
    starts = [m for m in TABLE_START_RE.finditer(raw)]
    if not starts:
        raise SystemExit(
            "На странице не найдена подробная таблица (матрица результатов).\n"
            "Нужен адрес вида .../tournament/stage/<id>/table/ — "
            "страница «Подробные таблицы», а не «Таблицы»."
        )
    blocks = []
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(raw)
        blocks.append(raw[m.start():end])

    groups = [clean_text(m.group(3)) for m in GROUP_LINK_RE.finditer(raw)]
    groups = [g for g in groups if g]
    named = []
    for i, block in enumerate(blocks):
        if len(groups) == len(blocks):
            name = groups[i]
        elif len(blocks) == 1:
            name = groups[0] if groups else "Таблица"
        else:
            name = f"Таблица {i + 1}"
        named.append((name, block))
    return named


def parse_block(block, group_name):
    players, raw_rows = [], []
    for m in ROW_RE.finditer(block):
        rank = int(m.group(1))
        name = clean_text(m.group(2))
        raw_rows.append((rank, name, m.group(3)))

    if not raw_rows:
        raise SystemExit(
            "Не удалось разобрать строки таблицы.\n"
            "Похоже, это не страница «Подробные таблицы». Нужен адрес вида\n"
            "  https://th.sportscorpion.com/rus/tournament/stage/<id>/table/\n"
            "(на странице турнира это ссылка «Подробные таблицы», а не «Таблицы»)."
        )
    players = [r[1] for r in raw_rows]
    n = len(players)

    matches, official = [], []
    for i, (rank, name, rest) in enumerate(raw_rows):
        cells = CELL_RE.findall(rest)
        if len(cells) != n:
            raise SystemExit(
                f"Группа «{group_name}», игрок {name}: найдено {len(cells)} клеток "
                f"вместо {n}. Похоже, изменилась вёрстка сайта."
            )
        for j, (cls, title, inner) in enumerate(cells):
            if cls != "ft_score" or j <= i:
                continue
            # в клетке может быть несколько матчей: 2 круга, 3 круга и т.п.
            for gh, ga in cell_scores(inner):
                matches.append([i, j, gh, ga])

        tail = TD_RE.findall(rest)[len(cells):]
        vals = [clean_text(t) for t in tail]
        nums = [int(v) for v in vals if re.fullmatch(r"\d+", v)]
        diff = next((v for v in vals if re.fullmatch(r"-?\d+\s*-\s*-?\d+\s*=\s*-?\d+", v)), None)
        if len(nums) < 5 or diff is None:
            raise SystemExit(
                f"Группа «{group_name}», игрок {name}: не удалось разобрать итоги: {vals}"
            )
        gf, ga = [int(x) for x in re.findall(r"-?\d+", diff)[:2]]
        official.append({
            "rank": rank, "name": name,
            "g": nums[0], "w": nums[1], "d": nums[2], "l": nums[3],
            "gf": gf, "ga": ga, "pts": nums[4],
        })

    _validate(group_name, players, matches, official)
    return {"name": group_name, "players": players, "matches": matches, "official": official}


def _validate(group_name, players, matches, official):
    """Пересчитывает таблицу по матчам и сверяет с итогами сайта."""
    n = len(players)
    stats = {p: dict(g=0, w=0, d=0, l=0, gf=0, ga=0, pts=0) for p in players}
    for i, j, gh, ga in matches:
        a, b = players[i], players[j]
        stats[a]["g"] += 1; stats[b]["g"] += 1
        stats[a]["gf"] += gh; stats[a]["ga"] += ga
        stats[b]["gf"] += ga; stats[b]["ga"] += gh
        if gh > ga:
            stats[a]["w"] += 1; stats[b]["l"] += 1; stats[a]["pts"] += 2
        elif gh < ga:
            stats[b]["w"] += 1; stats[a]["l"] += 1; stats[b]["pts"] += 2
        else:
            stats[a]["d"] += 1; stats[b]["d"] += 1
            stats[a]["pts"] += 1; stats[b]["pts"] += 1

    bad = []
    for o in official:
        v = stats[o["name"]]
        got = (v["g"], v["w"], v["d"], v["l"], v["gf"], v["ga"], v["pts"])
        exp = (o["g"], o["w"], o["d"], o["l"], o["gf"], o["ga"], o["pts"])
        if got != exp:
            bad.append((o["name"], got, exp))
    pairs = n * (n - 1) // 2
    expected = sum(o["g"] for o in official) // 2 if official else 0
    circles = expected / pairs if pairs else 1
    circles = int(circles) if float(circles).is_integer() else round(circles, 2)
    print(f"  {group_name}: игроков {n}, матчей {len(matches)} (кругов {circles})")
    if expected and len(matches) != expected:
        print(f"  ! матчей {len(matches)}, а по итогам сайта должно быть {expected}",
              file=sys.stderr)
    if bad:
        print(f"  ! {len(bad)} строк не сверились с сайтом (парсер мог ошибиться):", file=sys.stderr)
        for name, got, exp in bad[:5]:
            print(f"    {name}: пересчёт {got} vs сайт {exp}", file=sys.stderr)
    else:
        print("  ✓ пересчёт полностью совпал с таблицей сайта")


# --------------------------------------------------------------------------
# Генерация HTML
# --------------------------------------------------------------------------

TEMPLATE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root {
    --bg: #0e1116; --panel: #161b23; --panel2: #1c232d; --line: #2a3442;
    --text: #e6edf3; --muted: #8d9bad; --accent: #58a6ff;
    --win: #3fb950; --draw: #d29922; --loss: #f85149;
    --win-bg: rgba(63,185,80,.13); --draw-bg: rgba(210,153,34,.13); --loss-bg: rgba(248,81,73,.12);
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; }
  body {
    background: var(--bg); color: var(--text);
    font: 15px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }
  .wrap { max-width: 1180px; margin: 0 auto; padding: 0 18px; }
  header.top {
    position: sticky; top: 0; z-index: 20;
    background: rgba(14,17,22,.92); backdrop-filter: blur(8px);
    border-bottom: 1px solid var(--line);
  }
  header.top .wrap { padding-top: 14px; padding-bottom: 12px; }
  h1 { margin: 0 0 4px; font-size: 19px; font-weight: 650; letter-spacing: .1px; }
  .meta { color: var(--muted); font-size: 12.5px; display: flex; flex-wrap: wrap; gap: 4px 14px; }
  .meta b { color: #c3cee0; font-weight: 550; }
  .tabs { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 10px; }
  .tabs:empty { display: none; }
  main { padding: 18px 0 40px; }
  .panel {
    background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
    padding: 16px 16px 18px; margin-bottom: 16px;
  }
  .panel-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
  h2 { margin: 0; font-size: 15px; font-weight: 600; letter-spacing: .2px; }
  h2 .hint { color: var(--muted); font-weight: 400; font-size: 12.5px; margin-left: 8px; }
  .presets { display: flex; gap: 6px; flex-wrap: wrap; }
  .btn {
    background: var(--panel2); color: var(--text); border: 1px solid var(--line);
    border-radius: 999px; padding: 5px 12px; font-size: 12.5px; cursor: pointer;
    transition: border-color .12s, background .12s, color .12s; font-family: inherit;
  }
  .btn:hover { border-color: #3d4c60; }
  .btn.primary { border-color: rgba(88,166,255,.5); color: #cfe4ff; background: rgba(88,166,255,.12); }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; }
  .chip {
    display: inline-flex; align-items: center; gap: 8px;
    background: var(--panel2); border: 1px solid var(--line); border-radius: 999px;
    padding: 7px 14px 7px 8px; cursor: pointer; user-select: none;
    font-size: 13.5px; font-family: inherit; color: var(--text);
    transition: opacity .12s, border-color .12s, background .12s;
  }
  .chip .seed {
    display: inline-flex; align-items: center; justify-content: center;
    min-width: 22px; height: 22px; border-radius: 50%;
    background: #243040; color: #b6c6da; font-size: 11.5px; font-weight: 600;
  }
  .chip.on { border-color: rgba(88,166,255,.55); background: rgba(88,166,255,.10); }
  .chip.on .seed { background: #2b4a70; color: #d7e9ff; }
  .chip.off { opacity: .45; }
  .chip.off .seed { background: #1b222c; }
  .chip.off:hover { opacity: .8; }
  .chip .dot { width: 0; height: 0; }
  .legend { display: flex; gap: 14px; flex-wrap: wrap; color: var(--muted); font-size: 12px; margin-top: 12px; }
  .legend i { font-style: normal; display: inline-flex; align-items: center; gap: 5px; }
  .legend .sw { width: 9px; height: 9px; border-radius: 2px; display: inline-block; }
  .table-scroll, .mx-scroll { overflow-x: auto; }
  table { border-collapse: collapse; }
  table.st { width: 100%; font-size: 13.5px; }
  table.st th, table.st td { padding: 8px 9px; border-bottom: 1px solid var(--line); text-align: center; white-space: nowrap; }
  table.st th { color: var(--muted); font-weight: 550; font-size: 12px; text-transform: uppercase; letter-spacing: .4px; }
  table.st th.l, table.st td.l { text-align: left; }
  table.st td.name { font-weight: 500; }
  table.st tbody tr:hover { background: rgba(255,255,255,.035); }
  table.st tbody tr.top1 td.name { color: #ffd76e; }
  table.st td.place { font-weight: 700; color: #c9d6e8; width: 34px; }
  table.st td.pts { font-weight: 700; }
  table.st td.diff-pos { color: var(--win); }
  table.st td.diff-neg { color: var(--loss); }
  .delta { font-size: 12px; font-weight: 600; }
  .delta.up { color: var(--win); }
  .delta.down { color: var(--loss); }
  .delta.same { color: #4a5768; }
  .badge-off { color: var(--muted); font-size: 11px; }
  table.mx { font-size: 12.5px; width: 100%; }
  table.mx th, table.mx td { border: 1px solid var(--line); padding: 6px 7px; text-align: center; white-space: nowrap; }
  table.mx th { background: var(--panel2); color: var(--muted); font-weight: 600; font-size: 11.5px; }
  table.mx td.name { text-align: left; font-size: 13px; min-width: 150px; }
  table.mx td.sep { background: #11161d; }
  table.mx td.win { color: var(--win); background: var(--win-bg); }
  table.mx td.draw { color: var(--draw); background: var(--draw-bg); }
  table.mx td.loss { color: var(--loss); background: var(--loss-bg); }
  table.mx td.pts, table.mx td.g { font-weight: 600; }
  table.mx tr:hover td { filter: brightness(1.12); }
  .empty { color: var(--muted); padding: 18px 4px; font-size: 13.5px; }
  footer { color: #5d6b7d; font-size: 12px; line-height: 1.6; padding-top: 4px; overflow-wrap: anywhere; }
  footer code { color: #9fb0c6; }
  .toast {
    position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%) translateY(20px);
    background: #233046; border: 1px solid #3a4d68; color: #dbe7f7;
    padding: 9px 16px; border-radius: 10px; font-size: 13px; opacity: 0;
    transition: opacity .18s, transform .18s; pointer-events: none; z-index: 50;
  }
  .toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }
  @media (max-width: 640px) {
    .col-goals, .col-avg { display: none; }
    h1 { font-size: 16px; }
    .panel { padding: 13px 12px 15px; }
    table.st th, table.st td { padding: 7px 6px; }
    .chip { font-size: 12.5px; padding: 6px 11px 6px 7px; }
  }
  @media print {
    body { background: #fff; color: #000; }
    header.top { position: static; background: none; }
    .panel { border-color: #ccc; }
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
      <h2>Игроки <span class="hint" id="selinfo"></span></h2>
      <div class="presets" id="presets"></div>
    </div>
    <div class="chips" id="chips"></div>
    <div class="legend">
      <i><span class="sw" style="background:var(--win)"></span>победа</i>
      <i><span class="sw" style="background:var(--draw)"></span>ничья</i>
      <i><span class="sw" style="background:var(--loss)"></span>поражение</i>
      <i>счёт в клетке — от лица игрока в строке</i>
    </div>
  </section>

  <section class="panel">
    <div class="panel-head">
      <h2>Таблица между выбранными <span class="hint" id="matchinfo"></span></h2>
      <div class="presets">
        <button class="btn" id="shareBtn" type="button">Скопировать ссылку на выбор</button>
      </div>
    </div>
    <div class="table-scroll" id="table"></div>
  </section>

  <section class="panel">
    <div class="panel-head">
      <h2>Результаты между собой <span class="hint" id="mxhint"></span></h2>
    </div>
    <div class="mx-scroll" id="matrix"></div>
    <div class="legend" id="mxlegend"></div>
  </section>

  <footer id="footer"></footer>
</main>
<div class="toast" id="toast"></div>
<script>
const DATA = __DATA__;
const GROUPS = DATA.groups;
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

const OFFICIAL = GROUPS.map(g => {
  const m = {};
  g.official.forEach(o => { m[o.name] = o; });
  return m;
});
const ORDER = GROUPS.map(g => g.official.slice()
  .sort((a, b) => a.rank - b.rank).map(o => o.name));
const selections = GROUPS.map(g => new Set(g.players));
let gi = 0;

/* ---------------- выбор: URL hash + localStorage ---------------- */
function storeKey() { return 'scorpion:' + DATA.key; }

function readHash() {
  const gm = location.hash.match(/(?:^#|&)g=(\d+)/);
  const pm = location.hash.match(/(?:^#|&)p=([\d,]*)/);
  let group = null;
  if (gm) {
    const v = parseInt(gm[1], 10);
    if (v >= 1 && v <= GROUPS.length) group = v - 1;
  }
  const ids = pm && pm[1]
    ? pm[1].split(',').map(x => parseInt(x, 10)).filter(i => Number.isInteger(i) && i >= 1)
    : null;
  return { group, ids };
}

function readStorage() {
  try {
    const v = localStorage.getItem(storeKey());
    if (!v) return null;
    const o = JSON.parse(v);
    return o && Array.isArray(o.sels) ? o : null;
  } catch (e) { return null; }
}

function writeHash() {
  const g = GROUPS[gi];
  const sel = selections[gi];
  const ids = g.players.map((p, i) => sel.has(p) ? i + 1 : 0).filter(Boolean);
  const hash = '#g=' + (gi + 1) + (ids.length ? '&p=' + ids.join(',') : '');
  try { history.replaceState(null, '', hash); } catch (e) { /* file:// */ }
  try {
    localStorage.setItem(storeKey(), JSON.stringify({
      g: gi,
      sels: selections.map(s => [...s]),
    }));
  } catch (e) { /* приватный режим */ }
}

(function restore() {
  const st = readStorage();
  if (st) {
    st.sels.forEach((ids, i) => {
      if (i >= GROUPS.length || !Array.isArray(ids) || !ids.length) return;
      const g = GROUPS[i];
      const set = new Set(ids.map(id => g.players[id - 1]).filter(Boolean));
      if (set.size) selections[i] = set;
    });
    if (Number.isInteger(st.g) && st.g >= 0 && st.g < GROUPS.length) gi = st.g;
  }
  const h = readHash();
  if (h.group !== null) gi = h.group;
  if (h.ids && h.ids.length) {
    const g = GROUPS[gi];
    const set = new Set(h.ids.map(i => g.players[i - 1]).filter(Boolean));
    if (set.size) selections[gi] = set;
  }
})();

/* ---------------- расчёты ---------------- */
const DIFF = s => s.gf - s.ga;
const fmt = v => (v === null || !isFinite(v)) ? '—' : v.toFixed(2).replace('.', ',');
const cmpName = (a, b) => a.localeCompare(b, 'ru');

function statsFor(gi2, names, pool) {
  const g = GROUPS[gi2];
  const sel = new Set(names);
  const t = {};
  for (const n of names) t[n] = { g: 0, w: 0, d: 0, l: 0, gf: 0, ga: 0, pts: 0 };
  for (const m of g.matches) {
    const a = g.players[m[0]], b = g.players[m[1]];
    if (!sel.has(a) || !sel.has(b)) continue;
    if (pool && !(pool.has(a) && pool.has(b))) continue;
    const gh = m[2], ga = m[3];
    t[a].g++; t[b].g++;
    t[a].gf += gh; t[a].ga += ga;
    t[b].gf += ga; t[b].ga += gh;
    if (gh > ga) { t[a].w++; t[b].l++; t[a].pts += 2; }
    else if (gh < ga) { t[b].w++; t[a].l++; t[b].pts += 2; }
    else { t[a].d++; t[b].d++; t[a].pts++; t[b].pts++; }
  }
  return t;
}

/* очки -> личные встречи -> разница -> забитые -> имя */
function standings(gi2, names) {
  const g = GROUPS[gi2];
  const t = statsFor(gi2, names);
  const byPts = new Map();
  for (const n of names) {
    if (!byPts.has(t[n].pts)) byPts.set(t[n].pts, []);
    byPts.get(t[n].pts).push(n);
  }
  const order = [];
  for (const pts of [...byPts.keys()].sort((a, b) => b - a)) {
    const grp = byPts.get(pts);
    if (grp.length === 1) { order.push(grp[0]); continue; }
    const h = statsFor(gi2, grp, new Set(grp));   // личные встречи внутри группы
    grp.sort((a, b) =>
      (h[b].pts - h[a].pts) ||
      (DIFF(h[b]) - DIFF(h[a])) ||
      (h[b].gf - h[a].gf) ||
      (DIFF(t[b]) - DIFF(t[a])) ||
      (t[b].gf - t[a].gf) ||
      cmpName(a, b));
    order.push(...grp);
  }
  const seed = {};
  names.slice().sort((a, b) => OFFICIAL[gi2][a].rank - OFFICIAL[gi2][b].rank)
    .forEach((n, i) => { seed[n] = i + 1; });
  return order.map((name, i) => ({ name, place: i + 1, seed: seed[name], s: t[name] }));
}

/* ---------------- отрисовка ---------------- */
function renderHeader() {
  $('title').textContent = DATA.title;
  const g = GROUPS[gi];
  const parts = [
    `<b>${esc(g.name)}</b>`,
    `${g.players.length} игроков`,
    `обновлено ${DATA.generated}`,
    `<a href="${DATA.source}" target="_blank" rel="noopener">источник</a>`,
  ];
  $('meta').innerHTML = parts.join('<span>·</span>');
}

function renderTabs() {
  const box = $('tabs');
  if (GROUPS.length < 2) { box.innerHTML = ''; box.style.display = 'none'; return; }
  box.style.display = '';
  box.innerHTML = GROUPS.map((g, i) =>
    `<button type="button" class="btn ${i === gi ? 'primary' : ''}" data-g="${i}">${esc(g.name)}</button>`
  ).join('');
  box.querySelectorAll('.btn').forEach(b =>
    b.addEventListener('click', () => { gi = +b.dataset.g; update(); }));
}

function renderChips() {
  const g = GROUPS[gi];
  $('chips').innerHTML = g.players.map(p => {
    const on = selections[gi].has(p);
    const rank = OFFICIAL[gi][p] ? OFFICIAL[gi][p].rank : '·';
    return `<button type="button" class="chip ${on ? 'on' : 'off'}" data-name="${esc(p)}" title="Включить/выключить" aria-pressed="${on}"><span class="seed">${rank}</span>${esc(p)}</button>`;
  }).join('');
  $('chips').querySelectorAll('.chip').forEach(el =>
    el.addEventListener('click', () => toggle(el.dataset.name)));
  $('selinfo').textContent = `включено ${selections[gi].size} из ${g.players.length}`;
}

function renderPresets() {
  const presets = [
    { label: 'Все', action: () => new Set(GROUPS[gi].players) },
    { label: 'Топ-3', action: () => new Set(ORDER[gi].slice(0, 3)) },
    { label: 'Топ-5', action: () => new Set(ORDER[gi].slice(0, 5)) },
    { label: 'Топ-8', action: () => new Set(ORDER[gi].slice(0, 8)) },
    { label: 'Сбросить', action: () => new Set() },
  ];
  $('presets').innerHTML = presets
    .map((p, i) => `<button type="button" class="btn" data-i="${i}">${p.label}</button>`).join('');
  $('presets').querySelectorAll('.btn').forEach((b, i) =>
    b.addEventListener('click', () => { selections[gi] = presets[i].action(); update(); }));
}

function renderTable(rows) {
  if (!rows.length) {
    $('table').innerHTML = '<div class="empty">Никто не выбран — включите игроков выше.</div>';
    return;
  }
  const head = `<thead><tr>
    <th>#</th><th title="Сдвиг относительно порядка в официальной таблице">Δ</th>
    <th class="l">Игрок</th><th title="Игры">И</th><th title="Победы">В</th>
    <th title="Ничьи">Н</th><th title="Поражения">П</th>
    <th class="col-goals" title="Забитые : пропущенные">Шайбы</th>
    <th class="col-avg" title="Средние забитые шайбы за игру">Ср. заб.</th>
    <th class="col-avg" title="Средние пропущенные шайбы за игру">Ср. проп.</th>
    <th title="Разница шайб">РШ</th><th>Очки</th></tr></thead>`;
  const body = rows.map(r => {
    const s = r.s;
    const diff = DIFF(s);
    const d = r.seed - r.place;
    const dcls = d > 0 ? 'up' : d < 0 ? 'down' : 'same';
    const dtext = d === 0 ? '—' : (d > 0 ? '▲' + d : '▼' + (-d));
    const dtitle = `Официальное место ${r.seed} → место среди выбранных ${r.place}`;
    return `<tr>
      <td class="place">${r.place}</td>
      <td><span class="delta ${dcls}" title="${dtitle}">${dtext}</span></td>
      <td class="l name">${esc(r.name)}</td>
      <td>${s.g}</td><td>${s.w}</td><td>${s.d}</td><td>${s.l}</td>
      <td class="col-goals">${s.gf}:${s.ga}</td>
      <td class="col-avg">${fmt(s.g ? s.gf / s.g : null)}</td>
      <td class="col-avg">${fmt(s.g ? s.ga / s.g : null)}</td>
      <td class="${diff > 0 ? 'diff-pos' : diff < 0 ? 'diff-neg' : ''}">${diff > 0 ? '+' + diff : diff}</td>
      <td class="pts">${s.pts}</td>
    </tr>`;
  }).join('');
  $('table').innerHTML = `<table class="st">${head}<tbody>${body}</tbody></table>`;
}

function renderMatrix(rows) {
  if (rows.length < 2) {
    $('matrix').innerHTML = '<div class="empty">Выберите хотя бы двух игроков, чтобы увидеть их матчи между собой.</div>';
    return;
  }
  const g = GROUPS[gi];
  const names = rows.map(r => r.name);
  const t = statsFor(gi, names);
  const pos = {};
  g.players.forEach((p, i) => { pos[p] = i; });
  const pair = new Map();
  g.matches.forEach(m => {
    const k = Math.min(m[0], m[1]) + ':' + Math.max(m[0], m[1]);
    if (!pair.has(k)) pair.set(k, []);
    pair.get(k).push(m);
  });
  const head = '<thead><tr><th class="name" style="text-align:left">Игрок</th>' +
    names.map((n, i) => `<th title="${esc(n)}">${i + 1}</th>`).join('') +
    '<th title="Игры">И</th><th title="Очки">Очки</th></tr></thead>';
  const body = rows.map((r, ri) => {
    const line = names.map((cn, ci) => {
      if (ci === ri) return '<td class="sep"></td>';
      const i = pos[r.name], j = pos[cn];
      const ms = pair.get(Math.min(i, j) + ':' + Math.max(i, j)) || [];
      if (!ms.length) return '<td class="sep">—</td>';
      // если кругов несколько — показываем все счета
      let gf = 0, ga = 0;
      const parts = ms.map(m => {
        const x = m[0] === i ? m[2] : m[3];
        const y = m[0] === i ? m[3] : m[2];
        gf += x; ga += y;
        return x + ':' + y;
      });
      const cls = gf > ga ? 'win' : gf < ga ? 'loss' : 'draw';
      return `<td class="${cls}">${parts.join(' · ')}</td>`;
    }).join('');
    return `<tr><td class="name">${r.place}. ${esc(r.name)}</td>${line}
      <td class="g">${t[r.name].g}</td><td class="pts">${t[r.name].pts}</td></tr>`;
  }).join('');
  $('matrix').innerHTML = `<table class="mx">${head}<tbody>${body}</tbody></table>`;
}

function circlesOf(g) {
  const pairs = g.players.length * (g.players.length - 1) / 2;
  if (!pairs) return 1;
  const v = g.matches.length / pairs;
  return Number.isInteger(v) ? v : +v.toFixed(2);
}

function renderFooter() {
  const g = GROUPS[gi];
  $('footer').innerHTML =
    `Тай-брейк: очки → личные встречи → разница шайб → забитые. ` +
    `Очки: победа 2, ничья 1, поражение 0. ` +
    `Матчей в группе: ${g.matches.length} (кругов ${circlesOf(g)}). ` +
    `Файл сгенерирован ${DATA.generated} из <a href="${DATA.source}">${esc(DATA.source)}</a>. ` +
    `«▲▼» — сдвиг относительно порядка официальной таблицы. ` +
    `Выбор игроков запоминается в адресе страницы и в браузере.`;
}

let toastTimer = null;
function toast(msg) {
  const el = $('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 1900);
}

async function copyLink() {
  writeHash();
  try {
    await navigator.clipboard.writeText(location.href);
    toast('Ссылка на текущий выбор скопирована');
  } catch (e) {
    toast('Не удалось скопировать — скопируйте адрес из строки браузера');
  }
}

function toggle(name) {
  if (selections[gi].has(name)) selections[gi].delete(name);
  else selections[gi].add(name);
  update();
}

function update() {
  renderHeader();
  renderTabs();
  renderChips();
  const rows = standings(gi, [...selections[gi]]);
  renderTable(rows);
  renderMatrix(rows);
  $('mxhint').textContent = circlesOf(GROUPS[gi]) > 1
    ? 'в клетке — все матчи пары за все круги' : '';
  $('mxlegend').textContent = circlesOf(GROUPS[gi]) > 1
    ? 'В клетках — счёт от лица игрока в строке; у пары может быть несколько матчей (круги). Каждая встреча учитывается один раз: берётся половина результатов — по диагонали.'
    : 'В клетках — счёт от лица игрока в строке. Каждая пара показана дважды (зеркально), но в расчёте каждая встреча учитывается один раз: берётся половина результатов — по диагонали.';
  const pairs = rows.length * (rows.length - 1) / 2;
  const played = rows.length >= 2 ? rows.reduce((a, r) => a + r.s.g, 0) / 2 : 0;
  $('matchinfo').textContent = rows.length >= 2
    ? `${rows.length} игроков · сыграно ${played} из ${pairs} матчей`
    : '';
  renderFooter();
  writeHash();
}

renderPresets();
$('shareBtn').addEventListener('click', copyLink);
window.addEventListener('hashchange', () => {
  const h = readHash();
  if (h.group !== null && h.group !== gi) { gi = h.group; update(); return; }
  if (h.ids && h.ids.length) {
    const g = GROUPS[gi];
    const set = new Set(h.ids.map(i => g.players[i - 1]).filter(Boolean));
    const cur = [...selections[gi]].sort().join('\u0000');
    if (set.size && [...set].sort().join('\u0000') !== cur) {
      selections[gi] = set;
      update();
    }
  }
});
update();
</script>
<a href="index.html" style="position:fixed;right:16px;bottom:16px;z-index:999;background:#1c232d;border:1px solid #2a3442;color:#cfe4ff;font:600 12.5px/1 -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;padding:9px 13px;border-radius:999px;text-decoration:none;box-shadow:0 6px 18px rgba(0,0,0,.35);opacity:.92">← Все страницы</a>
</body>
</html>
"""


def build_html(data):
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return (
        TEMPLATE
        .replace("__TITLE__", html.escape(data["html_title"]))
        .replace("__DATA__", payload)
    )


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def slug_from_url(url):
    """.../tournament/stage/<id>/table[/<group>]/ -> stage-<id>-table[-<group>].html"""
    parts = [p for p in urllib.parse.urlparse(url).path.strip("/").split("/") if p]
    if "stage" in parts:
        parts = parts[parts.index("stage"):]
    parts = [p for p in parts if p in ("stage", "table") or p.isdigit()]
    slug = "-".join(parts) if parts else "scorpion-table"
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", slug).strip("-")
    return (slug or "scorpion-table") + ".html"


def main():
    ap = argparse.ArgumentParser(
        description="Сгенерировать интерактивную турнирную таблицу Scorpion из URL.")
    ap.add_argument("url", nargs="?", help="URL страницы «Подробные таблицы»")
    ap.add_argument("-o", "--out", help="имя выходного HTML-файла")
    ap.add_argument("--no-open", dest="open_browser", action="store_false",
                    help="не открывать браузер после генерации")
    ap.set_defaults(open_browser=True)
    ap.add_argument("--from-file", metavar="FILE",
                    help="разобрать уже сохранённую страницу вместо скачивания")
    args = ap.parse_args()

    if args.from_file:
        with open(args.from_file, encoding="utf-8", errors="replace") as f:
            raw = f.read()
        source_url = "file://" + os.path.abspath(args.from_file)
        default_out = "scorpion-table.html"
    else:
        if not args.url:
            ap.error("нужен URL страницы (или --from-file FILE)")
        raw = fetch_url(args.url)
        source_url = args.url
        default_out = slug_from_url(args.url)

    h1 = H1_RE.search(raw)
    title = clean_text(h1.group(1)) if h1 else "Турнирная таблица"
    title = re.sub(r"\s*-\s*(Подробные таблицы|Detailed tables|Таблицы)\s*$", "", title)

    groups = [parse_block(block, name) for name, block in split_groups(raw)]
    print(f"Турнир: {title}")
    print(f"Групп: {len(groups)}")

    data = {
        "title": title,
        "html_title": title,
        "source": source_url,
        "generated": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "key": urllib.parse.urlparse(source_url).path or "local",
        "groups": groups,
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
