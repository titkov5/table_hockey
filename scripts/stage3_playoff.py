#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
stage3_playoff.py — страница плей-офф 3-го этапа Чемпионата Куйбышева.

Берёт с сайта Scorpion три сетки плей-офф (Высшая лига верхний/нижний,
Первая лига плей-офф): участников, серии (игры и итог серии), собирает
одну страницу в стиле остальных страниц сайта.

Пример:
    python3 scripts/stage3_playoff.py
"""

import argparse
import html
import os
import re
import sys
import urllib.request
from datetime import datetime

HOST = "https://th.sportscorpion.com/rus/tournament/stage/"

BRACKETS = [
    ("24585", "Высшая лига — верхний"),
    ("24586", "Высшая лига — нижний"),
    ("24587", "Первая лига — плей-офф"),
]

def back_link(href, text):
    return ('<a href="' + href + '" style="position:fixed;right:16px;bottom:16px;z-index:999;'
            'background:#1c232d;border:1px solid #2a3442;color:#cfe4ff;'
            'font:600 12.5px/1 -apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,sans-serif;'
            'padding:9px 13px;border-radius:999px;text-decoration:none;'
            'box-shadow:0 6px 18px rgba(0,0,0,.35);opacity:.92">' + text + '</a>')

GAME_RE = re.compile(r"^\d+:\d+")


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


def clean(x):
    return html.unescape(re.sub(r"<[^>]+>", "", x)).replace("&nbsp;", " ").strip()


def parse_participants(raw):
    names = re.findall(r'class="ma_name[12][^"]*"[^>]*><a[^>]*>([^<]+)</a>', raw)
    out = []
    for n in names:
        n = html.unescape(n).strip()
        if n and n not in out:
            out.append(n)
    return out


def parse_sections(raw):
    """[(название раунда, [серия, ...])], серия = dict(p1,p2,games,score,winner)."""
    raw = raw.replace("&nbsp;", " ").replace("\xa0", " ")
    parts = re.split(r'<div class="subheader">(.*?)</div>', raw)
    sections = []
    for i in range(1, len(parts), 2):
        name = clean(parts[i]) or "Матчи"
        body = parts[i + 1] if i + 1 < len(parts) else ""
        series = []
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
            m1 = re.search(r'class="ma_name1[^"]*"[^>]*>(.*?)</td>', tr, re.S)
            m2 = re.search(r'class="ma_name2[^"]*"[^>]*>(.*?)</td>', tr, re.S)
            if not m1 or not m2:
                continue
            cells = [clean(x) for x in
                     re.findall(r'class="ma_result[^"]*"[^>]*>(.*?)</td>', tr, re.S)]
            cells = [c for c in cells if c]
            games = [c for c in cells if GAME_RE.match(c)]
            score = ""
            if len(cells) >= 2 and re.match(r"^\d+:\d+$", cells[-1]):
                score = cells[-1]
                games = games[:-1]
            winner = ""
            if score:
                a, b = score.split(":")[:2]
                if a.isdigit() and b.isdigit():
                    if int(a) > int(b):
                        winner = clean(m1.group(1))
                    elif int(b) > int(a):
                        winner = clean(m2.group(1))
            series.append({
                "p1": clean(m1.group(1)), "p2": clean(m2.group(1)),
                "games": games, "score": score, "winner": winner,
            })
        sections.append((name, series))
    return sections


def winner_score(s):
    """Счёт серии в порядке «победитель : проигравший»."""
    if not s["score"]:
        return "—"
    a, b = s["score"].split(":")[:2]
    if s["winner"] == s["p1"]:
        return f"{a}:{b}"
    return f"{b}:{a}"


def bracket_result(sections):
    """Победитель финала и результат за 3-е место."""
    champ = third = None
    for name, series in sections:
        low = name.lower()
        if "финал" in low and "полу" not in low and series:
            champ = series[0]
        if "3" in low and series:
            third = series[0]
    return champ, third


def series_html(s):
    if not s["games"] and not s["score"]:
        return ('<div class="ser pending"><div class="sp">'
                f'{esc(s["p1"])} <span class="dash">—</span> {esc(s["p2"])}</div>'
                '<div class="games">ещё не сыграно</div></div>')
    w1 = " win" if s["winner"] == s["p1"] else ""
    w2 = " win" if s["winner"] == s["p2"] else ""
    games = " · ".join(esc(g) for g in s["games"])
    return (f'<div class="ser"><div class="sp"><span class="pl{w1}">{esc(s["p1"])}</span>'
            f'<span class="sc">{esc(s["score"] or "—")}</span>'
            f'<span class="pl{w2}">{esc(s["p2"])}</span></div>'
            f'<div class="games">{games or "—"}</div></div>')


def build_html(brackets, title, updated, heading="Плей-офф 3-го этапа",
               kicker="Чемпионат Куйбышева 26/27 · 3 этап",
               lead="Три сетки: топ-4 Высшей лиги, нижняя четвёрка Высшей лиги и четвёрка Первой лиги. "
                    "Полуфиналы, матчи за 3-е место и финалы — с сериями и итоговыми счетами.",
               back_href="etap-3.html", back_text="← Этап 3"):
    cards = []
    for sid, label, parts, sections in brackets:
        champ, third = bracket_result(sections)
        champ_html = ""
        if champ and champ["winner"]:
            loser = champ["p2"] if champ["winner"] == champ["p1"] else champ["p1"]
            champ_html = (f'<div class="champ">🥇 Победитель: <b>{esc(champ["winner"])}</b>'
                          f' <span class="cscore">финал {esc(winner_score(champ))} · '
                          f'{esc(loser)}</span></div>')
        third_html = ""
        if third and third["winner"]:
            loser3 = third["p2"] if third["winner"] == third["p1"] else third["p1"]
            third_html = (f'<div class="third">🥉 За 3-е место: <b>{esc(third["winner"])}</b>'
                          f' <span class="cscore">{esc(winner_score(third))} · {esc(loser3)}</span></div>')
        rounds = "".join(
            f'<div class="round"><div class="rname">{esc(name)}</div>'
            + "".join(series_html(s) for s in series) + "</div>"
            for name, series in sections)
        names_html = "".join(
            f'<span class="pchip">{esc(n)}</span>' for n in parts)
        cards.append(
            f'<section class="panel"><div class="panel-head">'
            f'<h2>{esc(label)} <span class="hint">этап {sid}</span></h2>'
            f'<span class="badge">{len(parts)} участника</span></div>'
            f'<div class="chips">{names_html}</div>'
            f'{champ_html}{third_html}'
            f'<div class="rounds">{rounds}</div></section>')
    sources = " · ".join(f'<a href="{esc(HOST)}{b[0]}/">{esc(b[0])}</a>' for b in brackets)
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<style>
  :root{{
    --bg:#0e1116;--panel:#161b23;--panel2:#1c232d;--line:#2a3442;
    --text:#e6edf3;--muted:#8d9bad;--accent:#58a6ff;
    --gold:#e3b341;--win:#3fb950;--draw:#d29922;--loss:#f85149;
  }}
  *{{box-sizing:border-box}}
  html,body{{margin:0;padding:0}}
  body{{background:var(--bg);color:var(--text);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}}
  a{{color:var(--accent);text-decoration:none}} a:hover{{text-decoration:underline}}
  .wrap{{max-width:1100px;margin:0 auto;padding:0 18px}}
  header.top{{padding:38px 0 8px}}
  .back{{display:inline-block;margin-bottom:12px;color:var(--muted);font-size:12.5px}}
  .kicker{{color:var(--accent);font-size:12px;text-transform:uppercase;letter-spacing:1.2px;font-weight:600}}
  h1{{margin:8px 0 10px;font-size:28px;line-height:1.2;font-weight:700;letter-spacing:-.2px}}
  .lead{{color:var(--muted);font-size:15px;max-width:840px}}
  .meta{{color:#71809a;font-size:12.5px;margin-top:12px;display:flex;flex-wrap:wrap;gap:4px 14px}}
  main{{padding:20px 0 36px}}
  .panel{{background:var(--panel);border:1px solid var(--line);border-radius:13px;padding:15px 16px 17px;margin-bottom:16px}}
  .panel-head{{display:flex;align-items:baseline;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:10px}}
  h2{{margin:0;font-size:15px;font-weight:600}}
  h2 .hint{{color:var(--muted);font-weight:400;font-size:12px;margin-left:6px}}
  .badge{{font-size:11px;padding:3px 8px;border-radius:6px;border:1px solid var(--line);background:var(--panel2);color:#a9b7c9}}
  .chips{{display:flex;flex-wrap:wrap;gap:7px;margin-bottom:10px}}
  .pchip{{font-size:12px;padding:3px 8px;border-radius:7px;background:rgba(88,166,255,.09);border:1px solid rgba(88,166,255,.2);color:#cfe4ff}}
  .champ{{margin:6px 0 4px;font-size:13.5px;color:#f0d38a;background:rgba(227,179,65,.08);border:1px solid rgba(227,179,65,.28);border-radius:9px;padding:7px 11px}}
  .third{{margin:4px 0 8px;font-size:12.5px;color:#c5d2e2;background:var(--panel2);border:1px solid var(--line);border-radius:9px;padding:6px 11px}}
  .cscore{{color:var(--muted);font-size:12px;margin-left:6px}}
  .rounds{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}}
  @media (max-width:820px){{.rounds{{grid-template-columns:1fr}}}}
  .round{{background:var(--panel2);border:1px solid var(--line);border-radius:9px;padding:9px 10px}}
  .rname{{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.4px;margin-bottom:6px}}
  .ser{{padding:6px 0;border-bottom:1px dashed rgba(255,255,255,.06)}}
  .ser:last-child{{border-bottom:0}}
  .sp{{display:grid;grid-template-columns:1fr auto 1fr;gap:8px;align-items:center;font-size:13px}}
  .sp .pl{{text-align:right;color:#c5d2e2}}
  .sp .pl:last-child{{text-align:left}}
  .sp .pl.win{{color:#9be3a8;font-weight:700}}
  .sp .sc{{font-weight:700;color:#e6edf3;font-variant-numeric:tabular-nums;font-size:13.5px}}
  .dash{{color:#5d6b7d}}
  .games{{color:#71809a;font-size:11px;margin-top:3px;text-align:center}}
  .ser.pending .sp{{color:#5d6b7d}}
  .note{{color:var(--muted);font-size:12.5px;line-height:1.55}}
  footer{{color:#5d6b7d;font-size:12px;line-height:1.7;padding:10px 0 40px;border-top:1px solid var(--line);margin-top:8px}}
</style>
</head>
<body>
<div class="wrap">
  <header class="top">
    <a class="back" href="{esc(back_href)}">{esc(back_text)}</a>
    <div class="kicker">{esc(kicker)}</div>
    <h1>{esc(heading)}</h1>
    <div class="lead">{esc(lead)}</div>
    <div class="meta">
      <span>сеток: {len(brackets)}</span><span>обновлено {esc(updated)}</span>
    </div>
  </header>
  <main>
    {"".join(cards)}
    <section class="panel">
      <div class="note">
        Серия — это несколько игр; в карточке показан итог серии и счёт каждой игры.
        Победитель финала — обладатель итогового места в своей сетке; матч за 3-е место определяет следующее место.
      </div>
    </section>
  </main>
  <footer>
    Источники: {sources}.
    Страница собрана скриптом <code>scripts/stage3_playoff.py</code>.
  </footer>
</div>
{back_link(back_href, back_text)}
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="Плей-офф 3-го этапа: страница с тремя сетками.")
    ap.add_argument("--stages", default=",".join(f"{sid}={label}" for sid, label in BRACKETS))
    ap.add_argument("--title", default="3 этап Чемпионата Куйбышева 26/27 — плей-офф")
    ap.add_argument("--heading", default="Плей-офф 3-го этапа")
    ap.add_argument("--kicker", default="Чемпионат Куйбышева 26/27 · 3 этап")
    ap.add_argument("--lead", default="Три сетки: топ-4 Высшей лиги, нижняя четвёрка Высшей лиги и четвёрка Первой лиги. "
                                      "Полуфиналы, матчи за 3-е место и финалы — с сериями и итоговыми счетами.")
    ap.add_argument("--back-href", default="etap-3.html")
    ap.add_argument("--back-text", default="← Этап 3")
    ap.add_argument("-o", "--out", default="etap3-playoff.html")
    ap.add_argument("--no-open", dest="open_browser", action="store_false")
    ap.set_defaults(open_browser=True)
    args = ap.parse_args()

    brackets = []
    for item in args.stages.split(","):
        sid, _, label = item.partition("=")
        sid, label = sid.strip(), label.strip() or sid
        try:
            parts = parse_participants(fetch(f"{HOST}{sid}/"))
            sections = parse_sections(fetch(f"{HOST}{sid}/matches/"))
        except Exception as e:  # noqa: BLE001
            print(f"  {sid}: ошибка загрузки ({e})", file=sys.stderr)
            parts, sections = [], []
        brackets.append((sid, label, parts, sections))
        champ, third = bracket_result(sections)
        print(f"  {sid} {label}: участников {len(parts)}, "
              f"раундов {len(sections)}, чемпион {champ['winner'] if champ and champ['winner'] else '—'}")

    html_out = build_html(brackets, args.title, datetime.now().strftime("%d.%m.%Y %H:%M"),
                          args.heading, args.kicker, args.lead, args.back_href, args.back_text)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html_out)
    print(f"Готово: {os.path.abspath(args.out)}")
    if args.open_browser:
        try:
            import webbrowser
            webbrowser.open("file://" + os.path.abspath(args.out))
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
