import csv
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

import matplotlib.pyplot as plt
import requests

API_URL = "https://apexlegendsstatus.com/lib/php/rankdistrib.php?unranked=yes"
JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
CHART_DIR = ROOT / "charts"
CSV_PATH = DATA_DIR / "rank_history.csv"

RANK_ORDER = [
    "Rookie IV", "Rookie III", "Rookie II", "Rookie I",
    "Bronze IV", "Bronze III", "Bronze II", "Bronze I",
    "Silver IV", "Silver III", "Silver II", "Silver I",
    "Gold IV", "Gold III", "Gold II", "Gold I",
    "Platinum IV", "Platinum III", "Platinum II", "Platinum I",
    "Diamond IV", "Diamond III", "Diamond II", "Diamond I",
    "Master", "Apex Predator",
]
TIERS = ["Rookie", "Bronze", "Silver", "Gold", "Platinum",
         "Diamond", "Master", "Apex Predator"]
RANK_COLORS = {
    "Rookie": "#484852",
    "Bronze": "#cd7f32",
    "Silver": "#aeb6bf",
    "Gold": "#e0b323",
    "Platinum": "#65c7d0",
    "Diamond": "#358de6",
    "Master": "#9f35e6",
    "Apex Predator": "#e31b39",
}


def tier_of(rank):
    return "Apex Predator" if rank == "Apex Predator" else rank.split()[0]


def get_rank_rows(payload, date_str):
    if not isinstance(payload, list):
        raise ValueError("API response was not a JSON list")

    rows = []
    for item in payload:
        name = item.get("name")
        if name not in RANK_ORDER:
            continue
        values = item.get("data", [])
        nonzero = [float(v) for v in values if v is not None and float(v) != 0]
        percentage = nonzero[0] if nonzero else 0.0
        rows.append({
            "date": date_str,
            "rank": name,
            "percentage": percentage,
            "player_count": item.get("totalCount", ""),
        })

    found = {row["rank"] for row in rows}
    missing = [rank for rank in RANK_ORDER if rank not in found]
    if missing:
        raise ValueError(f"Missing rank series in API response: {missing}")
    return rows


def save_csv(rows):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fieldnames = ["date", "rank", "percentage", "player_count"]
    existing = []
    if CSV_PATH.exists():
        with CSV_PATH.open("r", newline="", encoding="utf-8-sig") as file:
            existing = list(csv.DictReader(file))

    # If rerun on the same Japan date, replace that day's snapshot.
    date_str = rows[0]["date"]
    existing = [row for row in existing if row.get("date") != date_str]
    existing.extend(rows)
    order = {rank: index for index, rank in enumerate(RANK_ORDER)}
    existing.sort(key=lambda row: (row["date"], order.get(row["rank"], 999)))

    with CSV_PATH.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(existing)


def read_history():
    history = defaultdict(dict)
    if not CSV_PATH.exists():
        return history
    with CSV_PATH.open("r", newline="", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            try:
                history[row["date"]][row["rank"]] = float(row["percentage"])
            except (KeyError, ValueError):
                continue
    return history


def aggregate_tiers(rank_values):
    totals = {tier: 0.0 for tier in TIERS}
    for rank, value in rank_values.items():
        if rank in RANK_ORDER:
            totals[tier_of(rank)] += value
    return totals


def make_latest_chart(rows, date_str):
    CHART_DIR.mkdir(parents=True, exist_ok=True)
    values_by_rank = {row["rank"]: row["percentage"] for row in rows}
    values = [values_by_rank[rank] for rank in RANK_ORDER]
    colors = [RANK_COLORS[tier_of(rank)] for rank in RANK_ORDER]

    plt.rcParams["font.family"] = "DejaVu Sans"
    fig, ax = plt.subplots(figsize=(17, 8.5), dpi=180)
    x = list(range(len(RANK_ORDER)))
    bars = ax.bar(x, values, color=colors, width=0.72,
                  edgecolor="#222222", linewidth=0.45)
    ax.bar_label(bars, labels=[f"{value:.3f}%" for value in values],
                 padding=4, fontsize=8)
    ax.set_title(f"Apex Legends Ranked Distribution — {date_str}",
                 fontsize=18, weight="bold", pad=18)
    ax.set_ylabel("Player share (%)")
    ax.set_xlabel("Rank / Sub-rank", labelpad=12)
    ax.set_xticks(x)
    ax.set_xticklabels(RANK_ORDER, rotation=55, ha="right", fontsize=8)
    ax.set_ylim(0, max(max(values) * 1.22, 1))
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    for boundary in [3.5, 7.5, 11.5, 15.5, 19.5, 23.5]:
        ax.axvline(boundary, color="#777777", linewidth=0.8, alpha=0.5)
    fig.text(0.5, 0.015,
             "Source: Apex Legends Status | Percentages shown above each bar",
             ha="center", fontsize=8, color="#555555")
    fig.tight_layout(rect=[0.02, 0.06, 0.99, 0.96])
    fig.savefig(CHART_DIR / "latest.png", bbox_inches="tight", facecolor="white")
    fig.savefig(CHART_DIR / f"{date_str}.png", bbox_inches="tight", facecolor="white")
    plt.close(fig)


def make_change_chart(history):
    dates = sorted(history)
    output = CHART_DIR / "daily_change.png"
    if len(dates) < 2:
        print("Daily change chart skipped: need at least two different dates.")
        return

    previous = aggregate_tiers(history[dates[-2]])
    latest = aggregate_tiers(history[dates[-1]])
    changes = [latest[tier] - previous[tier] for tier in TIERS]

    fig, ax = plt.subplots(figsize=(12, 6.5), dpi=180)
    colors = ["#2e9d62" if value >= 0 else "#d94b4b" for value in changes]
    bars = ax.bar(TIERS, changes, color=colors, edgecolor="#333333", linewidth=0.5)
    ax.axhline(0, color="#333333", linewidth=0.9)
    labels = [f"{value:+.3f} pp" for value in changes]
    ax.bar_label(bars, labels=labels, padding=4, fontsize=9)
    ax.set_title(f"Rank share change: {dates[-2]} → {dates[-1]}",
                 fontsize=15, weight="bold", pad=14)
    ax.set_ylabel("Change in share (percentage points)")
    ax.grid(axis="y", linestyle="--", alpha=0.3)
    ax.set_axisbelow(True)
    ax.tick_params(axis="x", rotation=25)
    fig.tight_layout()
    fig.savefig(output, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def make_trend_chart(history, days):
    dates = sorted(history)[-days:]
    filename = f"trend_{days}days.png"
    output = CHART_DIR / filename
    if not dates:
        print(f"{filename} skipped: no history available.")
        return

    fig, ax = plt.subplots(figsize=(13, 7), dpi=180)
    for tier in TIERS:
        values = [aggregate_tiers(history[date])[tier] for date in dates]
        ax.plot(dates, values, marker="o", linewidth=2,
                markersize=4, label=tier, color=RANK_COLORS[tier])

    ax.set_title(f"Apex Legends Ranked Distribution — Latest {len(dates)} snapshots",
                 fontsize=15, weight="bold", pad=14)
    ax.set_ylabel("Player share (%)")
    ax.set_xlabel("Japan date")
    ax.grid(True, linestyle="--", alpha=0.3)
    ax.set_axisbelow(True)
    ax.legend(ncol=4, fontsize=9)
    ax.tick_params(axis="x", rotation=35)
    fig.tight_layout()
    fig.savefig(output, bbox_inches="tight", facecolor="white")
    plt.close(fig)



def make_x_post(history):
    """Create a copy-ready Japanese X post from the latest rank snapshot."""
    dates = sorted(history)
    if not dates:
        print("X post skipped: no history available.")
        return

    latest_date = dates[-1]
    latest = aggregate_tiers(history[latest_date])
    ranked = sorted(latest.items(), key=lambda item: item[1], reverse=True)
    highest_tier, highest_value = ranked[0]

    lines = [
        f"【Apexランク分布】{latest_date}",
        "ランク帯別の割合：",
        " / ".join(f"{tier} {value:.2f}%" for tier, value in ranked),
        f"最多ランク帯：{highest_tier}（{highest_value:.2f}%）",
    ]

    if len(dates) >= 2:
        previous_date = dates[-2]
        previous = aggregate_tiers(history[previous_date])
        changes = {tier: latest[tier] - previous[tier] for tier in TIERS}
        increased = max(changes.items(), key=lambda item: item[1])
        decreased = min(changes.items(), key=lambda item: item[1])
        lines.append(
            f"前日比（{previous_date}→{latest_date}）："
            f"最大増加 {increased[0]} {increased[1]:+.2f}pt / "
            f"最大減少 {decreased[0]} {decreased[1]:+.2f}pt"
        )
    else:
        lines.append("前日比：比較用データは明日以降に表示されます。")

    lines.extend([
        "出典：Apex Legends Status",
        "#ApexLegends #Apexランク",
    ])

    CHART_DIR.mkdir(parents=True, exist_ok=True)
    output = CHART_DIR / "x_post.txt"
    output.write_text("\\n".join(lines) + "\\n", encoding="utf-8")
    print(f"Created X post text: {output}")

def main():
    now = datetime.now(JST)
    date_str = now.strftime("%Y-%m-%d")

    response = requests.get(
        API_URL, timeout=30,
        headers={"User-Agent": "apex-rank-tracker/1.0"}
    )
    response.raise_for_status()
    rows = get_rank_rows(response.json(), date_str)

    save_csv(rows)
    make_latest_chart(rows, date_str)

    history = read_history()
    make_change_chart(history)
    make_trend_chart(history, 7)
    make_trend_chart(history, 30)
    make_x_post(history)

    print(f"Saved {len(rows)} rank rows for {date_str}")
    print(f"Percentage total: {sum(row['percentage'] for row in rows):.3f}%")
    print(f"Available daily snapshots: {len(history)}")


if __name__ == "__main__":
    main()
