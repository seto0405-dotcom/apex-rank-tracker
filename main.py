import csv
import json
import os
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
RANK_COLORS = {
    "Rookie": "#484852",
    "Bronze": "#cd7f32",
    "Silver": "#C0C0C0",
    "Gold": "#FFD700",
    "Platinum": "#b1f4fa",
    "Diamond": "#358de6",
    "Master": "#9f35e6",
    "Apex Predator": "#e31b39",
}

def get_rank_rows(payload, date_str):
    if not isinstance(payload, list):
        raise ValueError("API response was not a JSON list")

    rows = []
    for item in payload:
        name = item.get("name")
        if name not in RANK_ORDER:
            continue

        values = item.get("data", [])
        # Each rank series normally has one non-zero value at its own position.
        nonzero = [float(v) for v in values if v is not None and float(v) != 0]
        percentage = nonzero[0] if nonzero else 0.0
        count = item.get("totalCount", "")
        rows.append({
            "date": date_str,
            "rank": name,
            "percentage": percentage,
            "player_count": count,
        })

    found = {r["rank"] for r in rows}
    missing = [r for r in RANK_ORDER if r not in found]
    if missing:
        raise ValueError(f"Missing rank series in API response: {missing}")
    return rows

def save_csv(rows):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fieldnames = ["date", "rank", "percentage", "player_count"]
    existing = []
    if CSV_PATH.exists():
        with CSV_PATH.open("r", newline="", encoding="utf-8") as f:
            existing = list(csv.DictReader(f))

    # Replace that day's rows if the workflow is rerun; avoid duplicate snapshots.
    date_str = rows[0]["date"]
    existing = [r for r in existing if r.get("date") != date_str]
    existing.extend(rows)
    order = {rank: i for i, rank in enumerate(RANK_ORDER)}
    existing.sort(key=lambda r: (r["date"], order.get(r["rank"], 999)))

    with CSV_PATH.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(existing)

def make_chart(rows, date_str):
    CHART_DIR.mkdir(parents=True, exist_ok=True)
    values_by_rank = {r["rank"]: r["percentage"] for r in rows}
    values = [values_by_rank[r] for r in RANK_ORDER]
    colors = []
    for rank in RANK_ORDER:
        tier = "Apex Predator" if rank == "Apex Predator" else rank.split()[0]
        colors.append(RANK_COLORS[tier])

    plt.rcParams["font.family"] = "DejaVu Sans"
    fig, ax = plt.subplots(figsize=(17, 8.5), dpi=180)
    x = list(range(len(RANK_ORDER)))
    bars = ax.bar(x, values, color=colors, width=0.72, edgecolor="#222222", linewidth=0.45)
    ax.bar_label(bars, labels=[f"{v:.3f}%" for v in values], padding=4, fontsize=8)
    ax.set_title(f"Apex Legends Ranked Distribution — {date_str}", fontsize=18, weight="bold", pad=18)
    ax.set_ylabel("Player share (%)")
    ax.set_xlabel("Rank / Sub-rank", labelpad=12)
    ax.set_xticks(x)
    ax.set_xticklabels(RANK_ORDER, rotation=55, ha="right", fontsize=8)
    ymax = max(values) * 1.22 if values else 1
    ax.set_ylim(0, max(ymax, 1))
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    for boundary in [3.5, 7.5, 11.5, 15.5, 19.5, 23.5]:
        ax.axvline(boundary, color="#777777", linewidth=0.8, alpha=0.5)
    fig.text(0.5, 0.015, "Source: Apex Legends Status | Percentages shown above each bar",
             ha="center", fontsize=8, color="#555555")
    fig.tight_layout(rect=[0.02, 0.06, 0.99, 0.96])
    fig.savefig(CHART_DIR / "latest.png", bbox_inches="tight", facecolor="white")
    fig.savefig(CHART_DIR / f"{date_str}.png", bbox_inches="tight", facecolor="white")
    plt.close(fig)

def main():
    now = datetime.now(JST)
    date_str = now.strftime("%Y-%m-%d")
    response = requests.get(API_URL, timeout=30, headers={"User-Agent": "apex-rank-tracker/1.0"})
    response.raise_for_status()
    payload = response.json()
    rows = get_rank_rows(payload, date_str)
    save_csv(rows)
    make_chart(rows, date_str)
    print(f"Saved {len(rows)} rank rows for {date_str}")
    print(f"Percentage total: {sum(r['percentage'] for r in rows):.3f}%")

if __name__ == "__main__":
    main()
