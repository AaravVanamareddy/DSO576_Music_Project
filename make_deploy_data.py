"""Build the large, GitHub-friendly data file used by the hosted Streamlit app.

The full cleaned dataset (spotify_cleaned_full.csv, ~1.18M tracks, ~291 MB) is too big for
GitHub (100 MB file limit) and for Streamlit Community Cloud's memory. This script draws a
reproducible simple random sample of tracks (seed 576) so the distributions match the full
data, keeps only the columns the app uses, and writes spotify_dashboard_data.csv.gz.

Run locally (full CSV beside this script):
    python make_deploy_data.py            # 250,000 tracks (default)
    python make_deploy_data.py 400000     # custom size
Then commit spotify_dashboard_data.csv.gz. Running `streamlit run app.py` locally with the
full CSV present still uses all 1.18M tracks.
"""
from __future__ import annotations

import sys
from pathlib import Path

import analysis as an

ROOT = Path(__file__).resolve().parent
SOURCE_NAMES = ["spotify_cleaned_full.parquet", "spotify_cleaned_full.csv", "spotify_cleaned_full.csv.gz"]
OUT = ROOT / "spotify_dashboard_data.csv.gz"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 250_000

src = next((ROOT / n for n in SOURCE_NAMES if (ROOT / n).is_file()), None)
if src is None:
    sys.exit("spotify_cleaned_full.csv not found beside this script.")

df, report = an.load_tracks(str(src))
print("Loaded:", report)
sample = df.sample(n=min(N, len(df)), random_state=576).sort_values("canonical_track_id")
cols = [c for c in an.REQUIRED + ["explicit_flag", "key", "mode", "time_signature", "streams_source"] if c in sample.columns]
sample[cols].to_csv(OUT, index=False, compression="gzip")

size_mb = OUT.stat().st_size / 1e6
print(f"Wrote {OUT.name}: {len(sample):,} tracks, {size_mb:.1f} MB")
print(f"Actual (non-estimated) stream records kept: {(~sample['streams_total_estimated']).sum():,}")
print("Genre mix (share of tracks) full vs subset:")
print((df["genre_l1"].value_counts(normalize=True).head(10).rename("full").to_frame()
       .join(sample["genre_l1"].value_counts(normalize=True).rename("subset"))).round(3))
if size_mb > 95:
    print("WARNING: file is close to GitHub's 100 MB limit — rerun with a smaller N.")
