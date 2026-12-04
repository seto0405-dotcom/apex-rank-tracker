from __future__ import annotations

import csv
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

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
    """Fetch a MinRepo page; fall back to Chromium when the HTTP response is empty."""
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
    if response.content.strip():
        return BeautifulSoup(response.content, "html.parser")

    print("MinRepo HTTP response was empty; retrying with Chromium.")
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
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:
                pass
            # MinRepo sometimes releases the real page after its AJAX access check.
            try:
                with page.expect_response(
                    lambda item: "admin-ajax.php" in item.url and item.request.method == "POST",
                    timeout=10000,
                ) as ajax_info:
                    page.reload(wait_until="domcontentloaded", timeout=60000)
                print("MinRepo fallback access-check:", ajax_info.value.status)
            except Exception as exc:
                print("MinRepo fallback access-check wait:", repr(exc))
            for attempt in range(1, 4):
                page.wait_for_timeout(1500 * attempt)
                html = page.content()
                if len(html.encode("utf-8")) > 1000 and page.locator("body").inner_text().strip():
                    print(
                        "MinRepo Chromium fallback:",
                        "url=", page.url,
                        "html_bytes=", len(html.encode("utf-8")),
                    )
                    return BeautifulSoup(html, "html.parser")
                print(f"Chromium page still empty; reload attempt {attempt}/3")
                page.reload(wait_until="domcontentloaded", timeout=60000)
            raise RuntimeError(
                "みんレポの一覧ページをHTTP・Chromiumの両方で取得できませんでした。"
            )
        finally:
            browser.close()


def get_browser_category_rows(report_url: str) -> tuple[list[dict], int]:
    """Use one Chromium session to pass MinRepo's access check and read machine pages."""
    matches: list[dict] = []
    parsed_count = 0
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
            try:
                with page.expect_response(
                    lambda item: "admin-ajax.php" in item.url and item.request.method == "POST",
                    timeout=20000,
                ) as ajax_info:
                    page.goto(report_url, wait_until="domcontentloaded", timeout=60000)
                ajax_response = ajax_info.value
                print("MinRepo access-check:", ajax_response.status, ajax_response.url)
                if ajax_response.ok:
                    page.wait_for_load_state("domcontentloaded", timeout=30000)
                    page.wait_for_timeout(1500)
            except Exception as exc:
                print("MinRepo access-check wait:", repr(exc))

            links: dict[str, str] = {}
            detail_html = ""
            # MinRepo may keep serving the short access-check document after its
            # AJAX response succeeds. Wait for the actual report links and retry.
            for page_attempt in range(1, 4):
                try:
                    page.wait_for_function(
                        "document.querySelectorAll('a[href*=\\\"kishu=\\\"]').length > 20",
                        timeout=12000,
                    )
                except Exception:
                    print(f"Report links not ready; reload attempt {page_attempt}/3")
                    page.goto(report_url, wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_timeout(2500 * page_attempt)
                detail_html = page.content()
                detail_soup = BeautifulSoup(detail_html, "html.parser")
                links.clear()
                for anchor in detail_soup.select('a[href*="kishu="]'):
                    href = anchor.get("href", "")
                    full_url = urljoin(page.url, href)
                    query = parse_qs(urlsplit(full_url).query)
                    names = query.get("kishu", [])
                    if names and names[0].strip().lower() != "all":
                        machine = names[0].strip()
                        # Exclude numeric suffix pages (0-9) and the z suffix.
                        if machine and not (machine.isdigit() or machine.lower() == "z"):
                            links[machine] = full_url
                if len(links) >= 20:
                    break

            print(
                "MinRepo browser detail:",
                "url=", page.url,
                "html_bytes=", len(detail_html.encode("utf-8")),
                "category_links=", len(links),
                "preview=", re.sub(r"\\s+", " ", page.locator("body").inner_text()[:500]),
            )
            if len(links) < 20:
                raise RuntimeError(
                    f"ブラウザで機種別リンクを取得できません（{len(links)}件）。"
                )

            # The main report also contains one-machine "variety" rows.
            # These machines do not have their own ?kishu= category page.
            variety_rows = 0
            for table in detail_soup.find_all("table"):
                header = " ".join(
                    cell.get_text(" ", strip=True)
                    for cell in table.find_all("tr")[:2]
                )
                if not all(label in header for label in ("機種", "台番", "差枚")):
                    continue
                for tr in table.find_all("tr"):
                    cells = tr.find_all(["td", "th"])
                    if len(cells) < 5:
                        continue
                    machine = cells[0].get_text(" ", strip=True)
                    number = parse_int(cells[1].get_text(" ", strip=True))
                    diff = parse_int(cells[2].get_text(" ", strip=True))
                    if not machine or number is None or diff is None:
                        continue
                    if not (100 <= number <= 999):
                        continue
                    if any(keyword in machine for keyword in EXCLUDE_KEYWORDS):
                        continue
                    variety_rows += 1
                    parsed_count += 1
                    if diff > 0:
                        matches.append({
                            "machine": machine,
                            "number": number,
                            "diff": diff,
                        })
            print("MinRepo variety rows:", variety_rows)

            failed: list[str] = []
            for index, (machine, machine_url) in enumerate(links.items(), start=1):
                if any(keyword in machine for keyword in EXCLUDE_KEYWORDS):
                    continue
                try:
                    machine_rows = 0
                    last_error = None
                    for attempt in range(1, 4):
                        try:
                            response = page.goto(
                                machine_url, wait_until="domcontentloaded", timeout=45000
                            )
                            if response and response.status >= 400:
                                raise RuntimeError(f"HTTP {response.status}")
                            page.wait_for_timeout(800 if attempt == 1 else 1500)
                            machine_soup = BeautifulSoup(page.content(), "html.parser")
                            found_rows = []
                            for table in machine_soup.find_all("table"):
                                for tr in table.find_all("tr"):
                                    cells = tr.find_all(["td", "th"])
                                    if len(cells) < 4:
                                        continue
                                    number = parse_int(cells[0].get_text(" ", strip=True))
                                    diff = parse_int(cells[1].get_text(" ", strip=True))
                                    if number is None or diff is None or not (100 <= number <= 999):
                                        continue
                                    found_rows.append((number, diff))
                            if found_rows:
                                machine_rows = len(found_rows)
                                for number, diff in found_rows:
                                    parsed_count += 1
                                    if diff > 0:
                                        matches.append({
                                            "machine": machine,
                                            "number": number,
                                            "diff": diff,
                                        })
                                break
                            last_error = RuntimeError("台別テーブル0件")
                        except Exception as attempt_error:
                            last_error = attempt_error
                            print(
                                f"Retry {attempt}/3 for {machine}:",
                                repr(attempt_error),
                            )
                        page.wait_for_timeout(1200 * attempt)
                    if machine_rows == 0:
                        raise last_error or RuntimeError("台別テーブル0件")
                    print(
                        f"Machine page {index}/{len(links)}: {machine} "
                        f"rows={machine_rows}"
                    )
                except Exception as exc:
                    failed.append(f"{machine}: {exc}")
                    print("Machine page failed:", machine, repr(exc))

            print(
                "MinRepo category summary:",
                "categories=", len(links),
                "parsed_rows=", parsed_count,
                "positive_rows=", len(matches),
                "failed=", len(failed),
                "failed_sample=", " | ".join(failed[:10]),
            )
            # Some machine types are excluded, so validate against a lower
            # threshold than the store's full 434-machine count.
            if parsed_count < 250 or failed:
                raise RuntimeError(
                    f"機種別データが不完全です（取得={parsed_count}台、"
                    f"機種リンク={len(links)}件、失敗={len(failed)}件）。"
                )
            unique = {(row["number"], row["machine"]): row for row in matches}
            result = sorted(unique.values(), key=lambda row: (-row["diff"], row["number"]))
            return result, parsed_count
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
    session = requests.Session()
    session.headers.update(HEADERS)
    report_url = find_report_url(target_date, session)
    rows, parsed_count = get_browser_category_rows(report_url)
    print(f"Verified individual machines: {parsed_count}")
    return rows, report_url + "（ブラウザで機種別ページを個別取得）"



def fetch_event_info(target_date: str) -> tuple[list[str], str]:
    """Read event/coverage labels with browser and independent-source fallbacks."""
    event_url = "https://hall-navi.com/hole_view?ec=event&hid=326082200000005010"
    target = datetime.strptime(target_date, "%Y-%m-%d").date()
    date_label = f"{target.month}/{target.day}"
    date_pattern = re.compile(rf"^{re.escape(date_label)}(?:\\s*[(（].*[)）])?$")

    def parse_hall_navi(html: str) -> list[str]:
        soup = BeautifulSoup(html, "html.parser")
        lines = [
            re.sub(r"\\s+", " ", line).strip()
            for line in soup.get_text("\\n", strip=True).splitlines()
        ]
        start_index = next(
            (i for i, line in enumerate(lines) if date_pattern.match(line)),
            None,
        )
        if start_index is None:
            return []
        events: list[str] = []
        for line in lines[start_index + 1:]:
            if re.match(r"^\\d{1,2}/\\d{1,2}(?:\\s*[(（].*[)）])?$", line):
                break
            if not line or line in events:
                continue
            if line.startswith(("店舗HP", "住所", "電話", "パチンコ台数", "スロット台数")):
                break
            if len(line) <= 100 and (
                "取材" in line or "来店" in line or "イベント" in line
                or "特定日" in line or "旧イベ" in line
            ):
                events.append(line)
        return events

    # First try the normal lightweight request.
    try:
        response = requests.get(event_url, headers=HEADERS, timeout=30)
        response.raise_for_status()
        events = parse_hall_navi(response.text)
        if events:
            print("Event source: Hall-Navi requests")
            return events, event_url
    except Exception as exc:
        print("Hall-Navi requests unavailable:", repr(exc))

    # Hall-Navi sometimes blocks requests (403); retry with a real Chromium session.
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            try:
                context = browser.new_context(
                    locale="ja-JP",
                    timezone_id="Asia/Tokyo",
                    user_agent=HEADERS["User-Agent"],
                    extra_http_headers={"Accept-Language": HEADERS["Accept-Language"]},
                )
                page = context.new_page()
                page.goto(event_url, wait_until="domcontentloaded", timeout=60000)
                try:
                    page.wait_for_load_state("networkidle", timeout=12000)
                except Exception:
                    pass
                page.wait_for_timeout(1800)
                events = parse_hall_navi(page.content())
                if events:
                    print("Event source: Hall-Navi Chromium")
                    return events, event_url
                print("Hall-Navi Chromium did not expose the target date.")
            finally:
                browser.close()
    except Exception as exc:
        print("Hall-Navi Chromium unavailable:", repr(exc))

    # Independent fallback: Slo-Map. Only accept a page that explicitly contains
    # the exact target date, to avoid accidentally using today's schedule.
    slo_url = f"https://slo-map.com/halls/2923?date={target_date}"
    try:
        response = requests.get(
            slo_url,
            headers={
                **HEADERS,
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                              "AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/131.0.0.0 Safari/537.36",
            },
            timeout=30,
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        text = soup.get_text("\\n", strip=True)
        full_date = f"{target.year}/{target.month}/{target.day}"
        lines = [re.sub(r"\\s+", " ", line).strip() for line in text.splitlines()]
        marker = next(
            (i for i, line in enumerate(lines)
             if full_date in line and "イベントが予定されています" in line),
            None,
        )
        if marker is not None:
            events = []
            for line in lines[marker + 1:marker + 18]:
                if not line or line in ("おすすめ", "英語取材", "旧イベ"):
                    continue
                cleaned = re.sub(r"[A-Z]ランク$", "", line).strip()
                cleaned = re.sub(r"^[A-Z]$", "", cleaned).strip()
                if (
                    cleaned and len(cleaned) <= 100
                    and any(word in cleaned for word in
                            ("取材", "来店", "イベント", "旧イベ", "特定日"))
                ):
                    if cleaned not in events:
                        events.append(cleaned)
            if events:
                print("Event source: Slo-Map")
                return events, slo_url
        print("Slo-Map did not contain an exact target-date event block.")
    except Exception as exc:
        print("Slo-Map fallback unavailable:", repr(exc))

    raise RuntimeError(f"{target_date}の取材・イベント情報を取得できませんでした。")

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
        writer = csv.DictWriter(f, fieldnames=["machine", "number", "diff"], extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    now = datetime.now(JST)
    target = (now.date() - timedelta(days=1)).isoformat()
    rows, source_url = collect_rows(target)
    report_url = source_url.split("（", 1)[0]
    for row in rows:
        row["graph_url"] = f"{report_url}?num={row['number']}"

    # Save positive, non-excluded rows so future runs can calculate the rolling count.
    save_history(rows, target)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUT_DIR / f"{target}.csv"
    txt_path = OUT_DIR / f"{target}.txt"
    md_path = OUT_DIR / f"{target}.md"

    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f, fieldnames=["machine", "number", "diff", "positive_days_30d", "graph_url"]
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({
                **row,
                "positive_days_30d": read_history_count(
                    row["machine"], row["number"], target
                ),
                "graph_url": row["graph_url"],
            })

    target_day_label = datetime.strptime(target, "%Y-%m-%d").strftime("%-m/%-d")
    try:
        event_items, event_source_url = fetch_event_info(target)
        event_status = "取得済み"
    except Exception as event_error:
        event_items = []
        event_source_url = "https://hall-navi.com/hole_view?ec=event&hid=326082200000005010"
        event_status = f"取得できず（{event_error}）"
    event_display = event_items or ["掲載情報なし"]
    lines = [
        f"【アイランド足利店｜{target} 前日プラス台】",
        "【取材名・イベント（特定日）】",
        *[f"・{item}" for item in event_display],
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
                f'　{target_day_label}：{row["graph_url"]}'
            )

    lines.extend(["", f"合計：{len(rows)}台", f"データ元：{source_url}"])
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Markdown report uses the data date as the clickable link label.
    md_lines = [
        f"# アイランド足利店｜{target} 前日プラス台",
        "",
        "## 取材名・イベント（特定日）",
        *[f"- {item}" for item in event_display],
        "",
        "- 差枚プラスのみ／ジャグラー・沖ドキ除外",
        "- 過去30日回数は保存済み履歴内で同じ機種・同じ台番号がプラスだった日数",
        "",
    ]
    for group_index, (machine, machine_rows) in enumerate(ordered_groups):
        if group_index:
            md_lines.append("")
        md_lines.append(f"## {machine}")
        for row in machine_rows:
            count = read_history_count(row["machine"], row["number"], target)
            md_lines.append(
                f'- {row["number"]}番台 +{row["diff"]:,}枚　（過去30日で{count}回プラス差枚「[{target_day_label}]({row["graph_url"]})」）'
            )
    md_lines.extend(["", f"合計：{len(rows)}台", f"データ元：{source_url}"])
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(f"Collected {len(rows)} positive machines for {target}")
    print(txt_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
