# apex-rank-tracker

Daily collection of Apex Legends ranked distribution from Apex Legends Status.

## Outputs
- `data/rank_history.csv`: daily percentages and player counts for all 26 sub-ranks.
- `charts/latest.png`: latest chart with percentage labels.
- `charts/YYYY-MM-DD.png`: dated chart image.

## Schedule
GitHub Actions runs daily at 00:05 Japan time (15:05 UTC). You can also run it manually from the Actions tab using **Run workflow**.

## Notes
- The script uses the public JSON endpoint provided by Apex Legends Status.
- The CSV stores one snapshot per Japan calendar date. Rerunning on the same date replaces that date's rows.
- Scheduled GitHub Actions runs can be delayed occasionally.
