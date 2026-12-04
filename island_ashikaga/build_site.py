from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent
REPORT_DIR = ROOT / "output"
SITE_DIR = ROOT.parent / "site"
REPORTS_DIR = SITE_DIR / "reports"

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
article h3{font-size:18px;margin-top:22px}article ul{padding-left:1.4em}article li{margin:7px 0}
article a{overflow-wrap:anywhere}footer{text-align:center;color:var(--muted);font-size:12px;padding:20px}
@media(max-width:600px){header{padding:24px 16px}.panel{padding:17px}.report-list{grid-template-columns:1fr 1fr}}
"""

def page(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><meta name="description" content="アイランド足利店の差枚プラス台レポート">
<style>{CSS}</style></head><body>{body}</body></html>"""

def main() -> None:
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
<section class="panel"><p class="meta">※集計対象は取得できた機種・台のみです。ジャグラー・沖ドキは除外しています。数値やグラフの詳細は各参照元をご確認ください。</p></section></main>
<footer>Island Ashikaga Slot Data</footer>"""
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    (SITE_DIR / "index.html").write_text(page("アイランド足利店｜差枚データ", body), encoding="utf-8")

if __name__ == "__main__":
    main()
