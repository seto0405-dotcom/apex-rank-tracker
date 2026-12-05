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
ALL_DATA_DIR = Path("island_ashikaga/all_machines")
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
                "preview=", re.sub(r"\s+", " ", page.locator("body").inner_text()[:500]),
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
                "positive_rows=", sum(1 for row in matches if row["diff"] > 0),
                "all_rows=", len(matches),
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


def verify_report_page_in_browser(candidate: str, date_label: str) -> tuple[bool, list[str]]:
    """Verify the report using Chromium when the plain HTTP response is incomplete."""
    titles: list[str] = []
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
                page.goto(candidate, wait_until="domcontentloaded", timeout=60000)
                try:
                    page.wait_for_load_state("networkidle", timeout=12000)
                except Exception:
                    pass
                # Some MinRepo pages expose the report only after their AJAX access check.
                try:
                    with page.expect_response(
                        lambda item: "admin-ajax.php" in item.url
                        and item.request.method == "POST",
                        timeout=10000,
                    ) as ajax_info:
                        page.reload(wait_until="domcontentloaded", timeout=60000)
                    print("MinRepo report browser access-check:", ajax_info.value.status)
                except Exception as exc:
                    print("MinRepo report browser access-check wait:", repr(exc))
                for attempt in range(3):
                    page.wait_for_timeout(1200 * (attempt + 1))
                    title = page.title().strip()
                    if title:
                        titles.append(title)
                    html = page.content()
                    soup = BeautifulSoup(html, "html.parser")
                    for meta in soup.find_all("meta"):
                        if meta.get("property") in {"og:title", "og:description"} or meta.get("name") in {"twitter:title", "description"}:
                            value = (meta.get("content") or "").strip()
                            if value:
                                titles.append(value)
                    for heading in soup.find_all(["h1", "h2"]):
                        value = heading.get_text(" ", strip=True)
                        if value:
                            titles.append(value)
                    body_text = re.sub(r"\\s+", " ", page.locator("body").inner_text()).strip()
                    # Restrict body matching to the opening section to avoid matching
                    # unrelated recommendations or footer links.
                    if body_text:
                        titles.append(body_text[:1800])
                    normalized = [re.sub(r"\\s+", " ", value).strip() for value in titles]
                    if any("アイランド足利店" in value and date_label in value for value in normalized):
                        return True, normalized[:8]
                    if attempt < 2:
                        page.reload(wait_until="domcontentloaded", timeout=60000)
            except Exception as exc:
                print(f"MinRepo Chromium verification failed for {candidate}: {exc!r}")
            return False, titles[:8]
        finally:
            browser.close()


def find_report_url(target_date: str, session: requests.Session) -> str:
    """Find the exact date's report and verify its hall, using Chromium as fallback."""
    target = datetime.strptime(target_date, "%Y-%m-%d").date()
    date_label = f"{target.month}/{target.day}"
    # Use the date-filtered Tochigi ranking page instead of the hall archive.
    # The hall archive can return an empty response from GitHub Actions even when
    # individual report pages remain available.
    ranking_url = (
        "https://min-repo.com/ranking/?chihou=%E6%A0%83%E6%9C%A8%E7%9C%8C"
        f"&date={target_date}"
    )
    soup = get_soup(ranking_url, session)
    date_pattern = re.compile(rf"(?<!\\d){re.escape(date_label)}(?=$|[^0-9])")

    candidates: list[str] = []
    for link in soup.find_all("a", href=True):
        label = re.sub(r"\\s+", "", link.get_text(" ", strip=True))
        if date_pattern.search(label) and "アイランド足利店" not in label:
            continue
        if not date_pattern.search(label):
            continue
        candidate = urljoin(ranking_url, link["href"])
        if urlsplit(candidate).netloc.endswith("min-repo.com") and candidate not in candidates:
            candidates.append(candidate)

    # A date-only archive match is unsafe: other halls may appear in the same list.
    # First inspect HTTP metadata; if MinRepo returns an incomplete access-check page,
    # use the same Chromium path that successfully loads the machine detail pages.
    for candidate in candidates:
        title_parts: list[str] = []
        try:
            response = session.get(candidate, headers=HEADERS, timeout=30)
            response.raise_for_status()
            detail = BeautifulSoup(response.content, "html.parser")
            if detail.title:
                title_parts.append(detail.title.get_text(" ", strip=True))
            for meta in detail.find_all("meta"):
                if meta.get("property") in {"og:title", "og:description"} or meta.get("name") in {"twitter:title", "description"}:
                    value = (meta.get("content") or "").strip()
                    if value:
                        title_parts.append(value)
            for heading in detail.find_all(["h1", "h2"]):
                title_parts.append(heading.get_text(" ", strip=True))
            normalized = [re.sub(r"\\s+", " ", value).strip() for value in title_parts if value]
            if any("アイランド足利店" in value and date_label in value for value in normalized):
                print(f"Verified report date {target_date} via HTTP: {candidate} title={normalized[:3]}")
                return candidate
        except Exception as exc:
            print(f"MinRepo HTTP verification unavailable for {candidate}: {exc!r}")

        browser_ok, browser_titles = verify_report_page_in_browser(candidate, date_label)
        if browser_ok:
            print(
                f"Verified report date {target_date} via Chromium: {candidate} "
                f"title={browser_titles[:3]}"
            )
            return candidate
        print(
            f"Rejected MinRepo candidate for {target_date}: {candidate} "
            f"http_title={title_parts[:3]} browser_title={browser_titles[:5]}"
        )

    raise RuntimeError(
        f"みんレポ一覧で{target_date}のアイランド足利店レポートを確認できませんでした。"
    )


def collect_rows(target_date: str) -> tuple[list[dict], str]:
    session = requests.Session()
    session.headers.update(HEADERS)
    report_url = find_report_url(target_date, session)
    rows, parsed_count = get_browser_category_rows(report_url)
    print(f"Verified individual machines: {parsed_count}")
    return rows, report_url + "（ブラウザで機種別ページを個別取得）"



def read_manual_event_info(target_date: str) -> list[str]:
    """Read manually entered event labels for the report date."""
    event_file = Path("island_ashikaga/events.csv")
    if not event_file.exists():
        print("Manual event file not found; using 掲載情報なし.")
        return []

    events: list[str] = []
    with event_file.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row.get("date", "").strip() != target_date:
                continue
            label = re.sub(r"\s+", " ", row.get("event", "")).strip()
            if label and label not in events:
                events.append(label)
    print(f"Manual event labels for {target_date}: {len(events)}")
    return events



def get_pworld_slot_inventory() -> tuple[dict[str, int], list[str], str] | None:
    """Read the latest slot inventory, preferring PekaSen and falling back to P-WORLD.

    PekaSen publishes a dated machine/count table for this store. P-WORLD is
    retained as a fallback, with its separate lending-rate sections aggregated.
    """
    sources = [
        ("PekaSen", "https://pekasen.com/store/island-ashikaga"),
        ("P-WORLD", "https://www.p-world.co.jp/tochigi/island-ashikaga.htm"),
    ]
    for source_name, url in sources:
        try:
            response = requests.get(url, headers=HEADERS, timeout=30)
            response.raise_for_status()
            soup = BeautifulSoup(response.content, "html.parser")
            page_text = soup.get_text(" ", strip=True)

            updated_date = datetime.now(JST).date().isoformat()
            date_match = re.search(
                r"(20\d{2})年(\d{1,2})月(\d{1,2})日", page_text
            )
            if date_match:
                year, month, day = map(int, date_match.groups())
                updated_date = datetime(year, month, day).date().isoformat()

            inventory: dict[str, int] = {}
            new_badges: list[str] = []

            if source_name == "PekaSen":
                # The first inventory table has the headers 機種 / 台数.
                for table in soup.find_all("table"):
                    rows = table.find_all("tr")
                    if not rows:
                        continue
                    header = " ".join(
                        cell.get_text(" ", strip=True)
                        for cell in rows[0].find_all(["th", "td"])
                    )
                    if "機種" not in header or "台数" not in header:
                        continue
                    for row in rows[1:]:
                        cells = row.find_all(["th", "td"])
                        if len(cells) < 2:
                            continue
                        name_anchor = cells[0].find("a")
                        name = (name_anchor or cells[0]).get_text(" ", strip=True)
                        count_match = re.search(
                            r"(\d+)\s*台", cells[1].get_text(" ", strip=True)
                        )
                        if name and count_match:
                            inventory[name] = inventory.get(name, 0) + int(count_match.group(1))
                    if inventory:
                        break
            else:
                slot_heading = next(
                    (
                        image for image in soup.find_all("img")
                        if "スロット機種" in (image.get("alt") or "").strip()
                    ),
                    None,
                )
                if slot_heading is None:
                    raise RuntimeError("P-WORLDのスロット機種欄を検出できません")
                for item in slot_heading.find_all_next("li"):
                    anchors = item.find_all("a", href=True)
                    if not anchors:
                        continue
                    text = re.sub(r"\s+", " ", item.get_text(" ", strip=True))
                    count_match = re.search(r"(\d+)\s*台", text)
                    if not count_match:
                        continue
                    name = re.sub(
                        r"\s+", " ", anchors[0].get_text(" ", strip=True)
                    ).strip()
                    if not name or name in {"機種情報", "スロット機種"}:
                        continue
                    inventory[name] = inventory.get(name, 0) + int(count_match.group(1))
                    if any(
                        (img.get("alt") or "").strip() == "新台"
                        for img in item.find_all("img")
                    ) and name not in new_badges:
                        new_badges.append(name)

            total_slots = sum(inventory.values())
            if not (300 <= total_slots <= 600 and 30 <= len(inventory) <= 120):
                raise RuntimeError(
                    f"設置台数データが不自然です（{total_slots}台／{len(inventory)}機種）"
                )
            print(
                f"{source_name} slot inventory:",
                "updated=", updated_date,
                "machine_types=", len(inventory),
                "total_slots=", total_slots,
                "new_badges=", len(new_badges),
            )
            return inventory, new_badges, updated_date
        except Exception as exc:
            print(f"{source_name} slot inventory check failed:", repr(exc))

    print("All slot inventory sources failed.")
    return None


def compare_slot_inventory(
    inventory: dict[str, int], check_date: str
) -> tuple[list[str], str]:
    """Save today's P-WORLD inventory and compare it with the prior snapshot."""
    inventory_dir = Path("island_ashikaga/inventory")
    inventory_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = inventory_dir / f"{check_date}.csv"

    previous_files = sorted(
        path for path in inventory_dir.glob("????-??-??.csv")
        if path.stem < check_date
    )
    previous: dict[str, int] = {}
    previous_date = ""
    if previous_files:
        previous_path = previous_files[-1]
        previous_date = previous_path.stem
        with previous_path.open(newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                name = row.get("machine", "").strip()
                try:
                    count = int(row.get("count", "0"))
                except ValueError:
                    continue
                if name:
                    previous[name] = count

    with snapshot_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["machine", "count"])
        writer.writeheader()
        for name, count in sorted(inventory.items()):
            writer.writerow({"machine": name, "count": count})

    if not previous:
        return ["初回記録のため、前回との台数比較はまだありません"], ""

    changes: list[str] = []
    for name, count in sorted(inventory.items()):
        old_count = previous.get(name, 0)
        if count > old_count:
            if old_count == 0:
                changes.append(f"新規導入：{name}（{count}台）")
            else:
                changes.append(
                    f"増台：{name}（+{count - old_count}台／{old_count}台→{count}台）"
                )
    for name, old_count in sorted(previous.items()):
        if name not in inventory and old_count > 0:
            changes.append(f"撤去：{name}（{old_count}台→0台）")

    if not changes:
        changes.append("前回確認時から設置台数の変化はありません")
    return changes, previous_date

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


def find_report_urls(target_dates: list[str], session: requests.Session) -> dict[str, str]:
    """Resolve historical report URLs from date-filtered prefecture pages and verify each hall."""
    found: dict[str, str] = {}
    for day in target_dates:
        date = datetime.strptime(day, "%Y-%m-%d").date()
        date_label = f"{date.month}/{date.day}"
        ranking_url = (
            "https://min-repo.com/ranking/?chihou=%E6%A0%83%E6%9C%A8%E7%9C%8C"
            f"&date={day}"
        )
        try:
            soup = get_soup(ranking_url, session)
        except Exception as exc:
            print(f"Could not load date-filtered ranking for {day}: {exc!r}")
            continue

        candidates: list[str] = []
        for link in soup.find_all("a", href=True):
            label = re.sub(r"\\s+", "", link.get_text(" ", strip=True))
            if date_label not in label or "アイランド足利店" not in label:
                continue
            url = urljoin(ranking_url, link["href"])
            if urlsplit(url).netloc.endswith("min-repo.com") and url not in candidates:
                candidates.append(url)

        for url in candidates:
            verified = False
            try:
                response = session.get(url, headers=HEADERS, timeout=20)
                response.raise_for_status()
                detail = BeautifulSoup(response.content, "html.parser")
                parts = []
                if detail.title:
                    parts.append(detail.title.get_text(" ", strip=True))
                parts.extend(h.get_text(" ", strip=True) for h in detail.find_all(["h1", "h2"]))
                page_text = " ".join(list(detail.stripped_strings)[:100])
                verified = any(
                    "アイランド足利店" in part and date_label in part for part in parts
                ) or ("アイランド足利店" in page_text and date_label in page_text)
            except Exception as exc:
                print(f"HTTP verification unavailable for historical report {day}: {url}: {exc!r}")

            if not verified:
                verified, titles = verify_report_page_in_browser(url, date_label)
                print(f"Historical Chromium verification {day}: {verified} {titles[:3]}")

            if verified:
                found[day] = url
                print(f"Verified historical report {day}: {url}")
                break
            print(f"Rejected non-Island report for {day}: {url}")

        if day not in found:
            print(f"No verified Island Ashikaga report for {day}")
    print(
        f"Verified historical report links: {len(found)}/{len(target_dates)} dates",
        "missing=", ",".join(day for day in target_dates if day not in found),
    )
    return found

def read_history_entries(
    machine: str, number: int, target_date: str, report_urls: dict[str, str]
) -> list[tuple[str, str]]:
    """Return every recorded positive date and its machine-specific MinRepo URL."""
    end_date = datetime.strptime(target_date, "%Y-%m-%d").date()
    start_date = end_date - timedelta(days=29)
    entries: list[tuple[str, str]] = []
    for offset in range(30):
        day = (start_date + timedelta(days=offset)).isoformat()
        path = HISTORY_DIR / f"{day}.csv"
        if not path.exists():
            continue
        with path.open(newline="", encoding="utf-8-sig") as f:
            for old in csv.DictReader(f):
                if old.get("machine") == machine and old.get("number") == str(number):
                    if int(old.get("diff", "0")) > 0:
                        report_url = report_urls.get(day)
                        if report_url:
                            entries.append((day, f"{report_url}?num={number}"))
                    break
    return entries


def save_history(rows: list[dict], target_date: str) -> None:
    """Save all collected rows; positive-day calculations filter diff > 0."""
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    path = HISTORY_DIR / f"{target_date}.csv"
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["machine", "number", "diff"], extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def save_all_data(rows: list[dict], target_date: str, report_url: str) -> None:
    """Save all collected machines, including negative and zero differences."""
    ALL_DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = ALL_DATA_DIR / f"{target_date}.csv"
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["machine", "number", "diff", "graph_url", "report_url"])
        writer.writeheader()
        for row in rows:
            writer.writerow({
                "machine": row["machine"],
                "number": row["number"],
                "diff": row["diff"],
                "graph_url": f"{report_url}?num={row['number']}",
                "report_url": report_url,
            })


def main() -> None:
    now = datetime.now(JST)
    target = (now.date() - timedelta(days=1)).isoformat()

    # MinRepo may publish the previous day's report late. If yesterday is not
    # listed yet, use the newest available report from the preceding 7 days
    # instead of silently leaving the old report untouched.
    last_error: Exception | None = None
    for offset in range(0, 8):
        candidate = (now.date() - timedelta(days=1 + offset)).isoformat()
        try:
            rows, source_url = collect_rows(candidate)
            target = candidate
            if offset:
                print(
                    f"Yesterday's report is not published yet; "
                    f"using latest available report date {target}."
                )
            break
        except RuntimeError as exc:
            last_error = exc
            print(f"Report unavailable for {candidate}: {exc}")
    else:
        raise RuntimeError(
            "直近7日間のレポートを取得できませんでした。"
        ) from last_error

    report_url = source_url.split("（", 1)[0]
    all_rows = rows
    for row in all_rows:
        row["graph_url"] = f"{report_url}?num={row['number']}"

    # Keep the full daily dataset separate; legacy reports remain positive-only.
    save_history(all_rows, target)
    save_all_data(all_rows, target, report_url)
    rows = [row for row in all_rows if row["diff"] > 0]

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
    history_days = [
        (datetime.strptime(target, "%Y-%m-%d").date() - timedelta(days=offset)).isoformat()
        for offset in range(30)
    ]
    archive_session = requests.Session()
    archive_session.headers.update(HEADERS)
    report_urls = find_report_urls(history_days, archive_session)
    report_urls[target] = report_url
    print(f"Resolved historical report links: {len(report_urls)}/30 dates")
    # Event labels are entered manually in island_ashikaga/events.csv.
    event_items = read_manual_event_info(target)
    event_display = event_items or ["掲載情報なし"]
    pworld_inventory = get_pworld_slot_inventory()
    if pworld_inventory is None:
        new_slot_display = ["未確認（P-WORLDを取得できませんでした）"]
        inventory_check_date = datetime.now(JST).date().isoformat()
    else:
        slot_inventory, new_badge_machines, inventory_check_date = pworld_inventory
        inventory_changes, previous_inventory_date = compare_slot_inventory(
            slot_inventory, inventory_check_date
        )
        new_slot_display = [
            f"確認日：{inventory_check_date}",
            *inventory_changes,
            *[f"P-WORLD新台表示：{name}" for name in new_badge_machines],
        ]
        if previous_inventory_date:
            new_slot_display.insert(1, f"比較対象：{previous_inventory_date}の保存データ")
        new_slot_display.append(
            f"設置台数合計：{sum(slot_inventory.values())}台／機種数：{len(slot_inventory)}機種"
        )
    lines = [
        f"【アイランド足利店｜{target} 前日プラス台】",
        "【スロット新台入替】",
        *[f"・{item}" for item in new_slot_display],
        "確認元：https://www.p-world.co.jp/tochigi/island-ashikaga.htm",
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
            entries = read_history_entries(
                row["machine"], row["number"], target, report_urls
            )
            date_links = "　".join(
                f"{datetime.strptime(day, '%Y-%m-%d').month}/{datetime.strptime(day, '%Y-%m-%d').day}：{url}"
                for day, url in entries
            )
            lines.append(
                f'  {row["number"]}番台 +{row["diff"]:,}枚　（過去30日で{len(entries)}回プラス差枚）'
                f'　{date_links}'
            )

    lines.extend(["", f"合計：{len(rows)}台", f"データ元：{source_url}"])
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Markdown report uses the data date as the clickable link label.
    md_lines = [
        f"# アイランド足利店｜{target} 前日プラス台",
        "",
        "## スロット新台入替",
        *[f"- {item}" for item in new_slot_display],
        "- 確認元：[P-WORLD アイランド足利店](https://www.p-world.co.jp/tochigi/island-ashikaga.htm)",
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
            entries = read_history_entries(
                row["machine"], row["number"], target, report_urls
            )
            linked_dates = " ".join(
                f'「[{datetime.strptime(day, "%Y-%m-%d").month}/{datetime.strptime(day, "%Y-%m-%d").day}]({url})」'
                for day, url in entries
            )
            md_lines.append(
                f'- {row["number"]}番台 +{row["diff"]:,}枚　（過去30日で{len(entries)}回プラス差枚 {linked_dates}）'
            )
    md_lines.extend(["", f"合計：{len(rows)}台", f"データ元：{source_url}"])
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # Create a short X post draft for manual review and posting.
    x_post_path = OUT_DIR / f"{target}-x-post.txt"
    report_page_url = (
        f"https://github.com/slot-data-jp/slot-performance-tracker/blob/main/"
        f"island_ashikaga/output/{target}.md"
    )
    top_rows = rows[:3]
    x_lines = [
        f"\U0001F4CA\u3010{target_day_label} \u30A2\u30A4\u30E9\u30F3\u30C9\u8DB3\u5229\u5E97 \u5DEE\u679A\u30D7\u30E9\u30B9\u3011",
        "",
    ]
    medals = ["\U0001F947", "\U0001F948", "\U0001F949"]
    for index, row in enumerate(top_rows):
        machine_name = row["machine"].replace("Lパチスロ", "").replace("スマスロ ", "")
        x_lines.append(
            f"{medals[index]} {machine_name} {row['number']}番台 +{row['diff']:,}枚"
        )
    x_lines.extend([
        "",
        f"\U0001F4CC \u5DEE\u679A\u30D7\u30E9\u30B9\u306F\u5408\u8A08{len(rows)}\u53F0",
        "\u203B\u8ABF\u67FB\u5BFE\u8C61\u6A5F\u7A2E\u306E\u307F\uFF08\u30B8\u30E3\u30B0\u30E9\u30FC\u30FB\u6C96\u30C9\u30AD\u9664\u5916\uFF09",
        "\u25BC\u5168\u53F0\u30C7\u30FC\u30BF\u306F\u3053\u3061\u3089",
        report_page_url,
        "",
        "#\u30A2\u30A4\u30E9\u30F3\u30C9\u8DB3\u5229\u5E97 #\u30D1\u30C1\u30B9\u30ED #\u5DEE\u679A",
    ])
    x_post_path.write_text("\n".join(x_lines) + "\n", encoding="utf-8")
    print(f"X post draft created: {x_post_path}")

    print(f"Collected {len(rows)} positive machines for {target}")
    print(txt_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
