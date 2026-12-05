from __future__ import annotations

import csv
import html
import re
from datetime import date, timedelta
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent
REPORT_DIR = ROOT / "output"
SITE_DIR = ROOT.parent / "site"
REPORTS_DIR = SITE_DIR / "reports"
ALL_DATA_DIR = ROOT / "all_machines"
ALL_DIR = SITE_DIR / "all"

CSS = """
:root{color-scheme:light;--bg:#f4f6fa;--card:#fff;--ink:#172033;--muted:#64748b;--line:#e5eaf1;--accent:#2563eb;--green:#07834e}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:system-ui,-apple-system,"Segoe UI","Noto Sans JP",sans-serif;line-height:1.7}
header{background:#111827;color:#fff;padding:30px 20px}header .wrap,main{max-width:980px;margin:auto}header h1{font-size:clamp(22px,4vw,32px);margin:0 0 5px}header p{margin:0;color:#cbd5e1}
main{padding:24px 16px 60px}.panel{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:22px;margin:0 0 18px;box-shadow:0 5px 20px #0f172a08}
h2{font-size:20px;margin:0 0 14px}.meta{color:var(--muted);font-size:13px}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.report-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px}
.report-link{display:block;padding:14px 16px;border:1px solid var(--line);border-radius:12px;background:#fff;color:var(--ink)}
.report-link:hover{border-color:var(--accent);text-decoration:none;background:#f8fbff}
.report-link strong{display:block;font-size:17px}.report-link span{font-size:13px;color:var(--muted)}
nav{margin:0 0 16px}.back{display:inline-block;padding:8px 12px;border-radius:9px;background:#e8efff}
article h1{font-size:24px;line-height:1.4}article h2{margin-top:28px;padding-bottom:8px;border-bottom:1px solid var(--line)}
article h3{font-size:18px;margin-top:22px}
article ul{list-style:none;padding:0;display:grid;gap:10px}
article li{margin:0;padding:13px 15px;background:#f8fafc;border:1px solid var(--line);border-radius:12px}
.machine-summary{display:flex;align-items:baseline;flex-wrap:wrap;gap:8px 12px;margin-bottom:8px}
.machine-number{font-size:16px;font-weight:750;color:var(--ink)}
.machine-diff{font-size:19px;font-weight:800;color:var(--green);font-variant-numeric:tabular-nums}
.machine-count{font-size:12px;color:var(--muted);background:#eaf1f8;border-radius:999px;padding:3px 9px}
.history-links{display:grid;gap:8px}
.history-month-group{display:flex;align-items:flex-start;gap:10px}
.history-month-label{flex:0 0 42px;padding-top:4px;color:var(--muted);font-size:12px;font-weight:750}
.history-month-dates{display:flex;flex:1;flex-wrap:wrap;gap:6px}
.history-links a{display:inline-block;min-width:42px;padding:5px 10px;border:1px solid #dbe5f2;border-radius:8px;background:#fff;color:var(--accent);font-size:13px;font-weight:700;line-height:1.4;text-align:center;white-space:nowrap}
.history-links a:hover{border-color:var(--accent);background:#eff6ff;text-decoration:none}
@media(max-width:600px){.history-month-group{gap:7px}.history-month-label{flex-basis:36px}.history-links a{min-width:40px;padding:5px 8px}}
article a{overflow-wrap:anywhere}footer{text-align:center;color:var(--muted);font-size:12px;padding:20px}
@media(max-width:600px){header{padding:24px 16px}.panel{padding:17px}.report-list{grid-template-columns:1fr 1fr}}
"""

def page(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><meta name="description" content="アイランド足利店の差枚プラス台レポート">
<style>{CSS}</style></head><body>{body}</body></html>"""


def build_all_data_pages() -> str:
    """Create daily full-machine tables with rolling 30-day graph links."""
    ALL_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(ALL_DATA_DIR.glob("????-??-??.csv"), reverse=True)
    rows_by_day: dict[str, list[dict[str, str]]] = {}
    history: dict[tuple[str, str], list[tuple[str, int, str]]] = {}
    for path in files:
        day = path.stem
        rows = []
        with path.open(newline="", encoding="utf-8-sig") as f:
            for item in csv.DictReader(f):
                try:
                    number = str(int(item["number"]))
                    diff = int(item["diff"])
                except (KeyError, ValueError):
                    continue
                row = {"machine": item.get("machine", ""), "number": number,
                       "diff": str(diff), "graph_url": item.get("graph_url", "")}
                rows.append(row)
                history.setdefault((row["machine"], number), []).append(
                    (day, diff, row["graph_url"])
                )
        rows_by_day[day] = rows

    cards = []
    for day, rows in rows_by_day.items():
        pretty = date.fromisoformat(day).strftime("%Y年%-m月%-d日")
        cards.append(
            f'<a class="report-link" href="all/{day}.html"><strong>{pretty}</strong>'
            f'<span>取得 {len(rows)}台 ／ 全台データを見る →</span></a>'
        )
        start = (date.fromisoformat(day) - timedelta(days=29)).isoformat()
        table_rows = []
        for row in sorted(rows, key=lambda value: int(value["number"])):
            key = (row["machine"], row["number"])
            links = []
            for hist_day, diff, url in sorted(history.get(key, [])):
                if start <= hist_day <= day and url:
                    label = date.fromisoformat(hist_day).strftime("%-m/%-d")
                    links.append(
                        f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener">'
                        f'{label} {diff:+,}枚</a>'
                    )
            diff = int(row["diff"])
            diff_text = f"{diff:+,}枚" if diff else "0枚"
            table_rows.append(
                "<tr>"
                f'<td>{html.escape(row["number"])}番台</td>'
                f'<td>{html.escape(row["machine"])}</td>'
                f'<td style="text-align:right;white-space:nowrap">{diff_text}</td>'
                f'<td>{" ".join(links) if links else "履歴なし"}</td>'
                "</tr>"
            )
        body = f"""<header><div class="wrap"><h1>アイランド足利店｜全台差枚データ</h1><p>{pretty}</p></div></header>
<main><nav><a class="back" href="../index.html">← 日付一覧へ戻る</a></nav>
<section class="panel"><h2>{pretty}の台別データ</h2>
<p class="meta">プラス・マイナス・0枚を掲載。同じ台の過去30日のリンクから各日のグラフを開けます。ジャグラー・沖ドキは集計対象外です。</p>
<div style="overflow-x:auto"><table><thead><tr><th>台番号</th><th>機種</th><th>差枚</th><th>過去30日のグラフ</th></tr></thead><tbody>{"".join(table_rows)}</tbody></table></div>
</section></main><footer>データ元：みんレポ</footer>"""
        (ALL_DIR / f"{day}.html").write_text(
            page(f"{pretty}｜全台差枚データ", body), encoding="utf-8"
        )
    return (
        '<section class="panel"><h2>全台データ（プラス・マイナス・0枚）</h2>'
        '<p class="meta">日付を選ぶと台別差枚と、同じ台の過去30日分のグラフリンクを確認できます。</p>'
        f'<div class="report-list">{"".join(cards) or "<p class=meta>全台データはまだありません。</p>"}</div>'
        '<p class="meta">※みんレポで取得できた機種・台が対象です。ジャグラー・沖ドキは除外しています。</p></section>'
    )

def main() -> None:
    all_data_section = build_all_data_pages()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    reports = sorted(REPORT_DIR.glob("????-??-??.md"), reverse=True)
    cards = []
    for path in reports:
        day = path.stem
        try:
            pretty = date.fromisoformat(day).strftime("%Y年%-m月%-d日")
        except ValueError:
            pretty = day
        raw = path.read_text(encoding="utf-8")
        positive_count = len(re.findall(r"(?m)^- .*?番台\s+[+＋]?\d[\d,]*枚", raw))
        html = markdown.markdown(raw, extensions=["tables", "sane_lists"])
        # 台番号・差枚・過去30日の回数を分け、履歴日付を押しやすいチップ表示にする
        machine_row = re.compile(
            r'<li>\s*(\d+番台)\s+([+＋][\d,]+枚).*?過去30日で(\d+)回プラス差枚(.*?)</li>',
            re.DOTALL,
        )
        def render_machine(match: re.Match[str]) -> str:
            number, diff, count, history = match.groups()
            links = re.findall(r'<a\s+href="([^"]+)"[^>]*>(.*?)</a>', history)
            month_groups = []
            for url, label in links:
                plain_label = re.sub(r"<[^>]+>", "", label).strip()
                month_match = re.match(r"(\d{1,2})/(\d{1,2})", plain_label)
                if month_match:
                    month, day_number = month_match.groups()
                    display_label = f"{int(day_number)}日"
                    if not month_groups or month_groups[-1][0] != month:
                        month_groups.append((month, []))
                else:
                    month = "その他"
                    display_label = plain_label
                    if not month_groups or month_groups[-1][0] != month:
                        month_groups.append((month, []))
                month_groups[-1][1].append(
                    f'<a href="{url}" target="_blank" rel="noopener">{display_label}</a>'
                )
            dates = "".join(
                f'<div class="history-month-group"><span class="history-month-label">{month}月</span>'
                f'<div class="history-month-dates">{"".join(items)}</div></div>'
                for month, items in month_groups
            )
            return (
                '<li><div class="machine-summary">'
                f'<span class="machine-number">{number}</span>'
                f'<span class="machine-diff">{diff}</span>'
                f'<span class="machine-count">過去30日・{count}回プラス</span>'
                '</div>'
                f'<div class="history-links">{dates}</div></li>'
            )
        html = machine_row.sub(render_machine, html)
        report_body = f"""<header><div class="wrap"><h1>アイランド足利店</h1><p>差枚プラス台レポート</p></div></header>
<main><nav><a class="back" href="../index.html">← 日付一覧へ戻る</a></nav>
<section class="panel"><div class="meta">{pretty}</div><article>{html}</article></section></main>
<footer>データ出典・グラフは各リンク先をご確認ください。</footer>"""
        (REPORTS_DIR / f"{day}.html").write_text(page(f"{pretty}｜アイランド足利店", report_body), encoding="utf-8")
        cards.append(f'<a class="report-link" href="reports/{day}.html"><strong>{pretty}</strong><span>プラス台 {positive_count}台 ／ レポートを見る →</span></a>')

    if not cards:
        cards_html = '<p class="meta">レポートはまだありません。データ更新後にここへ表示されます。</p>'
    else:
        cards_html = "\n".join(cards)
    body = f"""<header><div class="wrap"><h1>アイランド足利店｜差枚データ</h1><p>日付ごとの差枚プラス台レポート</p></div></header>
<main><section class="panel"><h2>レポート一覧</h2><p class="meta">日付を選ぶと、その日の機種別・台番号別の結果と過去30日のプラス履歴を確認できます。</p>
<div class="report-list">{cards_html}</div></section>
{all_data_section}
<section class="panel"><p class="meta">※プラス台レポートと全台データは別ページで管理しています。数値やグラフの詳細は各参照元をご確認ください。</p></section></main>
<footer>Island Ashikaga Slot Data</footer>"""
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    (SITE_DIR / "index.html").write_text(page("アイランド足利店｜差枚データ", body), encoding="utf-8")

if __name__ == "__main__":
    main()
