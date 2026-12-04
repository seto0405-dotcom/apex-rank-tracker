from __future__ import annotations

import csv
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

JST = timezone(timedelta(hours=9))
HALL_ID = "2923"
BASE_URL = "https://www.slo-map.com/halls"
OUT_DIR = Path("island_ashikaga/output")
HISTORY_DIR = Path("island_ashikaga/history")
EXCLUDE_KEYWORDS = ("ジャグラー", "沖ドキ", "沖ドキ!")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; IslandAshikagaDailyReport/1.0)"
}


def parse_int(value: str) -> int | None:
    cleaned = value.replace(",", "").replace("枚", "").replace("+", "").strip()
    match = re.search(r"-?\d+", cleaned)
    return int(match.group()) if match else None


def collect_rows(target_date: str) -> list[dict]:
    url = f"{BASE_URL}/{HALL_ID}/data/{target_date}"
    response = requests.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    matches = []

    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if not rows:
            continue

        header_cells = rows[0].find_all(["th", "td"])
        headers = [cell.get_text(" ", strip=True) for cell in header_cells]
        normalized = [h.replace(" ", "") for h in headers]

        def find_col(words: tuple[str, ...]) -> int | None:
            for i, header in enumerate(normalized):
                if any(word in header for word in words):
                    return i
            return None

        no_col = find_col(("台番号", "台番"))
        name_col = find_col(("機種名",))
        diff_col = find_col(("差枚数", "差枚"))
        if no_col is None or name_col is None or diff_col is None:
            continue

        for tr in rows[1:]:
            cells = tr.find_all(["td", "th"])
            if max(no_col, name_col, diff_col) >= len(cells):
                continue
            number_text = cells[no_col].get_text(" ", strip=True)
            machine = cells[name_col].get_text(" ", strip=True)
            diff_text = cells[diff_col].get_text(" ", strip=True)
            number = parse_int(number_text)
            diff = parse_int(diff_text)
            if number is None or not machine or diff is None:
                continue
            if diff <= 0:
                continue
            if any(keyword in machine for keyword in EXCLUDE_KEYWORDS):
                continue
            matches.append({"machine": machine, "number": number, "diff": diff})

    unique = {(r["number"], r["machine"]): r for r in matches}
    result = sorted(unique.values(), key=lambda r: (-r["diff"], r["number"]))
    if not result:
        raise RuntimeError(
            f"No qualifying rows parsed for {target_date}. "
            "The page may not be published yet or its layout may have changed."
        )
    return result


def read_history_count(machine: str, number: int, target_date: str) -> int:
    """Count positive days for this exact machine number in the 30 calendar days ending target_date."""
    end_date = datetime.strptime(target_date, "%Y-%m-%d").date()
    start_date = end_date - timedelta(days=29)
    count = 0

    for offset in range(30):
        day = (start_date + timedelta(days=offset)).isoformat()
        path = HISTORY_DIR / f"{day}.csv"
        if not path.exists():
            continue
        with path.open(newline="", encoding="utf-8-sig") as f:
            for old in csv.DictReader(f):
                if old.get("machine") == machine and old.get("number") == str(number):
                    if int(old.get("diff", "0")) > 0:
                        count += 1
                    break
    return count


def save_history(rows: list[dict], target_date: str) -> None:
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    path = HISTORY_DIR / f"{target_date}.csv"
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["machine", "number", "diff"])
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    now = datetime.now(JST)
    target = (now.date() - timedelta(days=1)).isoformat()
    url = f"{BASE_URL}/{HALL_ID}/data/{target}"
    rows = collect_rows(target)

    # Save today's source rows so future runs can calculate the rolling 30-day count.
    save_history(rows, target)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUT_DIR / f"{target}.csv"
    txt_path = OUT_DIR / f"{target}.txt"

    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["machine", "number", "diff", "positive_days_30d"])
        writer.writeheader()
        for row in rows:
            writer.writerow({
                **row,
                "positive_days_30d": read_history_count(row["machine"], row["number"], target),
            })

    lines = [
        f"【アイランド足利店｜{target} 前日プラス台】",
        "※差枚プラスのみ／ジャグラー・沖ドキ除外",
        "※過去30日回数は、記録済みデータ内で同じ機種・同じ台番号がプラスだった日数",
        "",
    ]
    for row in rows:
        count = read_history_count(row["machine"], row["number"], target)
        lines.extend([
            row["machine"],
            f'  {row["number"]}番台 +{row["diff"]:,}枚　（過去30日で{count}回プラス差枚）',
        ])
    lines.extend(["", f"合計：{len(rows)}台", f"データ元：{url}"])

    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Collected {len(rows)} positive machines for {target}")
    print(txt_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
