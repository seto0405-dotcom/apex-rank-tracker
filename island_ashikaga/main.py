from __future__ import annotations

import csv
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

JST = timezone(timedelta(hours=9))
# Data source: MinRepo daily report list for Island Ashikaga.
REPORT_LIST_URL = "https://min-repo.com/tag/%E3%82%A2%E3%82%A4%E3%83%A9%E3%83%B3%E3%83%89%E8%B6%B3%E5%88%A9%E5%BA%97/"
OUT_DIR = Path("island_ashikaga/output")
HISTORY_DIR = Path("island_ashikaga/history")
EXCLUDE_KEYWORDS = ("ジャグラー", "沖ドキ")
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
    "Referer": "https://min-repo.com/",
}


def parse_int(value: str) -> int | None:
    cleaned = value.replace(",", "").replace("枚", "").replace("+", "").strip()
    match = re.search(r"-?\d+", cleaned)
    return int(match.group()) if match else None


def get_soup(url: str, session: requests.Session | None = None) -> BeautifulSoup:
    client = session or requests
    response = client.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()
    print(
        "MinRepo HTTP diagnostic:",
        "url=", response.url,
        "status=", response.status_code,
        "bytes=", len(response.content),
        "content_type=", response.headers.get("Content-Type", ""),
    )
    if not response.content.strip():
        raise RuntimeError(
            f"みんレポが空のページを返しました（status={response.status_code}）。"
        )
    return BeautifulSoup(response.content, "html.parser")


def get_browser_soup(report_url: str, data_url: str) -> BeautifulSoup:
    """Open the report in Chromium and follow MinRepo's own all-machine link."""
    print("Retrying MinRepo in Chromium by clicking the report link:", data_url)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        try:
            context = browser.new_context(
                locale="ja-JP",
                timezone_id="Asia/Tokyo",
                user_agent=HEADERS["User-Agent"],
                extra_http_headers={
                    "Accept-Language": HEADERS["Accept-Language"],
                    "Referer": "https://min-repo.com/",
                },
            )
            page = context.new_page()
            # Register the response waiter BEFORE navigation: MinRepo runs its
            # access-check POST immediately when the short JavaScript page loads.
            ajax_response = None
            try:
                with page.expect_response(
                    lambda item: "admin-ajax.php" in item.url and item.request.method == "POST",
                    timeout=20000,
                ) as ajax_info:
                    response = page.goto(
                        report_url, wait_until="domcontentloaded", timeout=60000
                    )
                ajax_response = ajax_info.value
                print(
                    "MinRepo access-check diagnostic:",
                    "ajax_status=", ajax_response.status,
                    "ajax_url=", ajax_response.url,
                )
                if ajax_response.ok:
                    # The page reloads itself after the access-check POST succeeds.
                    page.wait_for_load_state("domcontentloaded", timeout=30000)
                    page.wait_for_timeout(2000)
            except Exception as access_error:
                print("MinRepo access-check wait:", repr(access_error))
                if "response" not in locals():
                    response = None

            html_before_click = page.content()
            print(
                "MinRepo Chromium detail diagnostic:",
                "status=", response.status if response else None,
                "url=", page.url,
                "html_bytes=", len(html_before_click.encode("utf-8")),
                "html_preview=", re.sub(r"\\s+", " ", html_before_click)[:600],
            )

            # Read MinRepo's own all-machine URL after the access-check has
            # completed, then navigate in the same browser context so its cookies
            # are retained. The link may open a new tab, so clicking it and waiting
            # on the original page can leave us on the detail page.
            link = page.locator('a[href*="kishu=all"]').first
            if link.count() == 0:
                link = page.get_by_role("link", name=re.compile("全台データ一覧")).first
            if link.count() == 0:
                raise RuntimeError("レポート内に「全台データ一覧」リンクが見つかりません。")

            href = link.get_attribute("href")
            if not href:
                raise RuntimeError("全台データ一覧リンクのURLを取得できません。")
            all_machine_url = urljoin(page.url, href)
            print("MinRepo all-machine link diagnostic: href=", all_machine_url)

            all_response = page.goto(
                all_machine_url, wait_until="domcontentloaded", timeout=60000
            )
            response_body = b""
            response_content_type = ""
            if all_response:
                try:
                    response_body = all_response.body()
                    response_content_type = all_response.headers.get("content-type", "")
                except Exception as body_error:
                    print("MinRepo all-machine response body diagnostic:", repr(body_error))
            print(
                "MinRepo all-machine navigation diagnostic:",
                "status=", all_response.status if all_response else None,
                "url=", page.url,
                "response_bytes=", len(response_body),
                "content_type=", response_content_type,
            )
            page.wait_for_load_state("domcontentloaded", timeout=30000)
            page.wait_for_timeout(5000)
            html = page.content()
            soup = BeautifulSoup(html, "html.parser")
            table_count = len(soup.find_all("table"))
            row_count = sum(
                1 for row in soup.select("table tr")
                if len(row.find_all(["td", "th"])) >= 5
            )
            body_text = page.locator("body").inner_text(timeout=10000)[:1200]
            print(
                "MinRepo all-machine page inspection:",
                "title=", page.title(),
                "html_bytes=", len(html.encode("utf-8")),
                "table_count=", table_count,
                "table_rows=", row_count,
                "body_preview=", re.sub(r"\\s+", " ", body_text),
                "html_preview=", re.sub(r"\\s+", " ", html)[:1000],
            )
            if row_count < 300:
                raise RuntimeError(
                    f"全台データページの表を確認できません（表数={table_count}、行数={row_count}）。"
                    "Actionsログのbody_preview/html_previewで返却内容を確認してください。"
                )
            if row_count < 300:
                raise RuntimeError(
                    f"リンククリック後も全台データを十分に読み取れませんでした（{row_count}行）。"
                )
            return soup
        finally:
            browser.close()


def find_report_url(target_date: str, session: requests.Session) -> str:
    """Find the exact day's report from the Island Ashikaga report list."""
    target = datetime.strptime(target_date, "%Y-%m-%d").date()
    date_label = f"{target.month}/{target.day}"
    soup = get_soup(REPORT_LIST_URL, session)

    for link in soup.find_all("a", href=True):
        label = link.get_text(" ", strip=True)
        if re.match(rf"^{re.escape(date_label)}(?:$|[\s（(])", label):
            report_url = urljoin(REPORT_LIST_URL, link["href"])
            if "min-repo.com/" in report_url:
                return report_url

    raise RuntimeError(
        f"みんレポに{target_date}のレポートがまだ掲載されていません。"
        "公開後の再実行が必要です。"
    )


def collect_rows(target_date: str) -> tuple[list[dict], str]:
    # Keep cookies between the report-list, report-detail, and all-machine requests.
    session = requests.Session()
    session.headers.update(HEADERS)
    report_url = find_report_url(target_date, session)

    # Open the normal report first; the all-machine link may rely on its session cookies.
    get_soup(report_url, session)
    data_url = f"{report_url}?kishu=all"
    try:
        soup = get_soup(data_url, session)
    except RuntimeError as request_error:
        print("Plain HTTP could not retrieve the all-machine page:", request_error)
        soup = get_browser_soup(report_url, data_url)

    matches = []
    parsed_count = 0

    # The all-machine page has columns: machine, machine number, medal difference,
    # games, and payout rate. Repeated header rows are skipped automatically.
    for table in soup.find_all("table"):
        for tr in table.find_all("tr"):
            cells = tr.find_all(["td", "th"])
            if len(cells) < 5:
                continue

            machine = cells[0].get_text(" ", strip=True)
            number = parse_int(cells[1].get_text(" ", strip=True))
            diff = parse_int(cells[2].get_text(" ", strip=True))

            if not machine or number is None or diff is None:
                continue

            parsed_count += 1

            if diff <= 0:
                continue
            if any(keyword in machine for keyword in EXCLUDE_KEYWORDS):
                continue

            matches.append({"machine": machine, "number": number, "diff": diff})

    # Protect against silently saving a partial page if the site's layout changes.
    if parsed_count < 300:
        raise RuntimeError(
            f"全台データを十分に読み取れませんでした（{parsed_count}台）。"
            "みんレポのページ構成変更や取得制限の可能性があります。"
        )

    unique = {(row["number"], row["machine"]): row for row in matches}
    result = sorted(unique.values(), key=lambda row: (-row["diff"], row["number"]))
    return result, data_url


def read_history_count(machine: str, number: int, target_date: str) -> int:
    """Count recorded positive days in the 30 calendar days ending target_date."""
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
    rows, source_url = collect_rows(target)

    # Save positive, non-excluded rows so future runs can calculate the rolling count.
    save_history(rows, target)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUT_DIR / f"{target}.csv"
    txt_path = OUT_DIR / f"{target}.txt"

    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f, fieldnames=["machine", "number", "diff", "positive_days_30d"]
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({
                **row,
                "positive_days_30d": read_history_count(
                    row["machine"], row["number"], target
                ),
            })

    lines = [
        f"【アイランド足利店｜{target} 前日プラス台】",
        "※差枚プラスのみ／ジャグラー・沖ドキ除外",
        "※過去30日回数は、保存済み履歴内で同じ機種・同じ台番号がプラスだった日数",
        "",
    ]
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["machine"], []).append(row)

    ordered_groups = sorted(
        grouped.items(),
        key=lambda item: -max(row["diff"] for row in item[1]),
    )
    for group_index, (machine, machine_rows) in enumerate(ordered_groups):
        if group_index:
            lines.append("")
        lines.append(machine)
        for row in machine_rows:
            count = read_history_count(row["machine"], row["number"], target)
            lines.append(
                f'  {row["number"]}番台 +{row["diff"]:,}枚　（過去30日で{count}回プラス差枚）'
            )

    lines.extend(["", f"合計：{len(rows)}台", f"データ元：{source_url}"])
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"Collected {len(rows)} positive machines for {target}")
    print(txt_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
