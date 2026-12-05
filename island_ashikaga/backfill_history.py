from __future__ import annotations

from datetime import datetime, timedelta, timezone
import time

import requests

from main import (
    HEADERS,
    ALL_DATA_DIR,
    HISTORY_DIR,
    find_report_url,
    get_browser_category_rows,
    save_all_data,
    save_history,
)

JST = timezone(timedelta(hours=9))


def main() -> None:
    target = datetime.now(JST).date() - timedelta(days=1)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update(HEADERS)

    completed = 0
    skipped = 0
    failed: list[str] = []

    # The daily collector already saves target (yesterday). Fill the previous
    # 29 calendar days so the rolling 30-day count has historical coverage.
    for offset in range(1, 30):
        day = (target - timedelta(days=offset)).isoformat()
        all_data_path = ALL_DATA_DIR / f"{day}.csv"
        if all_data_path.exists():
            skipped += 1
            continue

        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                report_url = find_report_url(day, session)
                rows, parsed_count = get_browser_category_rows(report_url)
                save_history(rows, day)
                save_all_data(rows, day, report_url)
                completed += 1
                print(
                    f"Backfilled {day}: all_rows={len(rows)}, "
                    f"positive_rows={sum(1 for row in rows if row['diff'] > 0)}, "
                    f"parsed_rows={parsed_count}, attempt={attempt}"
                )
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                print(f"Backfill attempt {attempt}/3 failed for {day}: {exc}")
                if attempt < 3:
                    time.sleep(5 * attempt)

        if last_error is not None:
            failed.append(f"{day}: {last_error}")
            print(f"Backfill failed for {day}: {last_error}")

    print(
        "Historical backfill summary:",
        f"completed={completed}",
        f"already_present={skipped}",
        f"failed={len(failed)}",
    )
    if failed:
        print("Backfill failures:", " | ".join(failed))


if __name__ == "__main__":
    main()
