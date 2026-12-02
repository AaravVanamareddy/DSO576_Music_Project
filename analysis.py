"""Reusable, Streamlit-free analysis functions for the Spotify promotion dashboard.

Every function takes plain DataFrames/parameters and returns values or DataFrames,
so the logic can be tested without the UI (see BUILD_SPEC §6).
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------------------
# Column groups and definitions
# --------------------------------------------------------------------------------------
PRIMARY = ["danceability", "energy", "valence", "acousticness", "instrumentalness"]
AUDIO = PRIMARY + ["speechiness", "liveness"]
SCATTER_FEATURES = AUDIO + ["tempo", "loudness", "duration_ms"]
REQUIRED = [
    "canonical_track_id", "title", "track_artist", "genre_l1", "genre_l2", "release_year",
    "track_popularity", "streams_total", "streams_total_estimated",
] + SCATTER_FEATURES
OPTIONAL = ["explicit_flag", "key", "mode", "time_signature", "release_date", "streams_source", "dashboard_eligible"]

KEY_NAMES = ["C", "C♯/D♭", "D", "D♯/E♭", "E", "F", "F♯/G♭", "G", "G♯/A♭", "A", "A♯/B♭", "B"]

# Plain-language definitions (paraphrased from Spotify's Web API audio-features documentation
# and the dataset's own field notes). Shown in the Data Guide tab and as chart tooltips.
FEATURE_INFO = {
    "danceability": ("0–1", "How suitable a track is for dancing, judged from tempo, rhythm stability, beat strength and overall regularity. 0 = least danceable, 1 = most danceable."),
    "energy": ("0–1", "Perceived intensity and activity. Energetic tracks feel fast, loud and busy (e.g. metal ≈ 0.9); calm tracks score low (e.g. a solo piano prelude ≈ 0.1). Built from dynamic range, perceived loudness, timbre and onset rate."),
    "valence": ("0–1", "Musical positiveness. High valence sounds happy, cheerful or euphoric; low valence sounds sad, tense or angry."),
    "acousticness": ("0–1", "Spotify's confidence that the track is acoustic (unplugged instruments rather than electronic production). 1 = high confidence."),
    "instrumentalness": ("0–1", "Likelihood the track has no vocals. 'Ooh'/'aah' count as instrumental; rap and sung lyrics are vocal. Values above 0.5 usually mean an instrumental track."),
    "speechiness": ("0–1", "Presence of spoken words. Above ~0.66 is mostly speech (podcast, poetry); 0.33–0.66 mixes music and speech (much rap); below 0.33 is mostly music."),
    "liveness": ("0–1", "Probability an audience is audible, i.e. a live recording. Above ~0.8 strongly suggests a live track."),
    "tempo": ("BPM", "Estimated speed of the track in beats per minute."),
    "loudness": ("dB", "Average loudness across the track in decibels, typically between −60 and 0 dB. Closer to 0 = louder master."),
    "duration_ms": ("ms", "Track length in milliseconds (shown in minutes in the charts)."),
    "key": ("0–11", "Estimated musical key as a pitch class: 0 = C, 1 = C♯/D♭, … 11 = B."),
    "mode": ("0/1", "Modality: 1 = major, 0 = minor."),
    "explicit_flag": ("True/False", "Whether the track is marked as having explicit lyrics."),
    "track_popularity": ("0–100", "Spotify's popularity score, computed mostly from how many plays a track has and how recent those plays are. It is a relative ranking, not a probability of success."),
    "streams_total": ("count", "Total streams from the source charts. Many values are statistically estimated (see streams_total_estimated); estimated values are not verified plays."),
    "streams_total_estimated": ("True/False", "True when streams_total was estimated rather than taken from a direct chart source."),
    "genre_l1": ("text", "Broad genre label from the team's cleaning workflow (e.g. Pop, Hip-Hop, Rock)."),
    "release_year": ("year", "Year of release; drives the release-period filter."),
}

DATA_CANDIDATES = [
    "spotify_cleaned_full.parquet",
    "spotify_cleaned_full.csv",
    "spotify_cleaned_full.csv.gz",
    "spotify_dashboard_data.csv.gz",
    "spotify_dashboard_data.parquet",
    "spotify_cleaned_sample.csv",
]


# --------------------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------------------
def find_data_file(root: Path) -> Path | None:
    """Return the most complete data file available beside the app."""
    for name in DATA_CANDIDATES:
        p = root / name
        if p.is_file():
            return p
    return None


def _to_bool(series: pd.Series) -> pd.Series:
    return series.astype("string").str.strip().str.lower().isin(["true", "1", "1.0", "yes"])


def load_tracks(path: str) -> tuple[pd.DataFrame, dict]:
    """Read and validate canonical data. Returns (df, load_report)."""
    p = Path(path)
    if p.suffix == ".parquet":
        df = pd.read_parquet(p)
    else:
        header = pd.read_csv(p, nrows=0).columns
        usecols = [c for c in REQUIRED + OPTIONAL if c in header]
        df = pd.read_csv(p, usecols=usecols, low_memory=False)
    missing = sorted(set(REQUIRED) - set(df.columns))
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(missing))
    ids = df["canonical_track_id"]
    if ids.isna().any() or ids.astype(str).str.strip().eq("").any() or ids.duplicated().any():
        raise ValueError("canonical_track_id must be unique and nonmissing")
    df["canonical_track_id"] = ids.astype(str)

    numeric = ["release_year", "track_popularity", "streams_total"] + SCATTER_FEATURES + [
        c for c in ["key", "mode", "time_signature"] if c in df.columns]
    for c in numeric:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("float32" if c not in ("streams_total", "duration_ms") else "float64")
    df["streams_total_estimated"] = _to_bool(df["streams_total_estimated"])
    if "explicit_flag" in df.columns:
        flag = df["explicit_flag"].astype("string").str.strip().str.lower()
        df["explicit_flag"] = flag.map({"true": True, "1": True, "1.0": True, "false": False, "0": False, "0.0": False}).astype("boolean")
    # Keep genres as plain strings: Streamlit's cache_data pickles results, and categorical
    # columns fail to unpickle on some Python/pandas versions.
    for c in ["genre_l1", "genre_l2"]:
        df[c] = df[c].astype(object)

    total = len(df)
    # CR-003: records without a title or artist cannot be identified by a manager -> exclude.
    bad_label = df["title"].isna() | df["track_artist"].isna() | df["title"].astype(str).str.strip().eq("") | df["track_artist"].astype(str).str.strip().eq("")
    if "dashboard_eligible" in df.columns:
        bad_label |= ~_to_bool(df["dashboard_eligible"])
    df = df.loc[~bad_label].reset_index(drop=True)
    report = {
        "file": p.name,
        "rows_in_file": total,
        "rows_excluded_missing_label": int(bad_label.sum()),
        "rows_loaded": len(df),
        "unknown_release_year": int(df["release_year"].isna().sum()),
    }
    return df, report


# --------------------------------------------------------------------------------------
# Cohort definition (BUILD_SPEC §3.1)
# --------------------------------------------------------------------------------------
def base_cohort(df: pd.DataFrame, genre: str, low: int, high: int) -> pd.DataFrame:
    """Genre + release-year filter only. Used for KPIs that do not depend on the success metric."""
    mask = df["release_year"].between(low, high)
    if genre != "All genres":
        mask &= df["genre_l1"] == genre
    return df.loc[mask]


def filter_cohort(df, genre, low, high, metric, exclude_estimated):
    """Comparison cohort: base filters + nonmissing selected metric.
    The 'exclude estimated streams' option only applies when the metric is streams."""
    cohort = base_cohort(df, genre, low, high)
    cohort = cohort.loc[cohort[metric].notna()]
    if metric == "streams_total" and exclude_estimated:
        cohort = cohort.loc[~cohort["streams_total_estimated"]]
    return cohort


def split_success_groups(cohort, metric, fraction):
    ranked = cohort.sort_values([metric, "canonical_track_id"], ascending=[False, True], kind="mergesort")
    n_top = math.ceil(len(ranked) * fraction)
    top, other = ranked.iloc[:n_top], ranked.iloc[n_top:]
    cutoff = top.iloc[-1][metric] if n_top else None
    ranked = ranked.assign(is_top=np.arange(len(ranked)) < n_top)
    return ranked, top, other, cutoff


def median_with_valid_n(frame, column):
    values = frame[column].dropna()
    return (values.median() if len(values) else np.nan), len(values)


def kpis(base, metric, exclude_estimated):
    """KPIs. Median popularity ignores the metric/toggle; median streams honours the toggle only."""
    med_pop, n_pop = median_with_valid_n(base, "track_popularity")
    streams_frame = base.loc[~base["streams_total_estimated"]] if exclude_estimated else base
    med_streams, n_streams = median_with_valid_n(streams_frame, "streams_total")
    with_streams = base.loc[base["streams_total"].notna(), "streams_total_estimated"]
    est_share = with_streams.mean() if len(with_streams) else np.nan
    return {
        "median_popularity": med_pop, "popularity_valid_n": n_pop,
        "median_streams": med_streams, "streams_valid_n": n_streams,
        "estimated_share": est_share,
    }


# --------------------------------------------------------------------------------------
# Insight 1 — what does "success" look like? (distribution of the metric)
# --------------------------------------------------------------------------------------
def metric_distribution(ranked, metric):
    if ranked.empty:
        return pd.DataFrame(columns=["bin_label", "bin_start", "Group", "Tracks"])
    vals = ranked[metric]
    if metric == "track_popularity":
        edges = np.arange(0, 105, 5)
        idx = np.clip(np.digitize(vals, edges) - 1, 0, len(edges) - 2)
        starts = edges[idx]
        labels = [f"{int(s)}–{int(s) + 4}" if s < 95 else "95–100" for s in starts]
    else:
        logv = np.log10(np.clip(vals.to_numpy(dtype=float), 1, None))
        starts = np.floor(logv * 2) / 2  # half-decade bins
        labels = [_fmt_short(10 ** s) + "–" + _fmt_short(10 ** (s + 0.5)) for s in starts]
    tmp = pd.DataFrame({"bin_start": starts, "bin_label": labels, "Group": np.where(ranked["is_top"], "Top", "Other")})
    out = tmp.groupby(["bin_start", "bin_label", "Group"], observed=True).size().rename("Tracks").reset_index()
    return out.sort_values("bin_start")


def _fmt_short(x):
    for div, suf in [(1e9, "B"), (1e6, "M"), (1e3, "K")]:
        if x >= div:
            return f"{x / div:.3g}{suf}"
    return f"{x:.0f}"


# --------------------------------------------------------------------------------------
# Insight 2 — genre landscape (which genres over/under-perform in this period)
# --------------------------------------------------------------------------------------
def genre_landscape(df, low, high, metric, exclude_estimated, fraction, min_n=20):
    """All genres in the year range ranked *together*, then each genre's share of the overall Top group."""
    pool = filter_cohort(df, "All genres", low, high, metric, exclude_estimated)
    if pool.empty:
        return pd.DataFrame()
    ranked, top, _, _ = split_success_groups(pool, metric, fraction)
    g = ranked.groupby("genre_l1", observed=True).agg(
        Tracks=("is_top", "size"), top_rate=("is_top", "mean"), median_metric=(metric, "median"))
    g = g[g["Tracks"] >= min_n].reset_index().rename(columns={"genre_l1": "Genre"})
    g["Top rate (%)"] = g["top_rate"] * 100
    g["Lift vs average"] = g["top_rate"] / fraction
    return g.sort_values("Top rate (%)", ascending=False)


# --------------------------------------------------------------------------------------
# Insight 3 — release-year trend
# --------------------------------------------------------------------------------------
def year_trend(ranked, metric, min_n=10):
    if ranked.empty:
        return pd.DataFrame()
    g = ranked.groupby("release_year").agg(Tracks=("is_top", "size"), median_metric=(metric, "median"), top_rate=("is_top", "mean"))
    g = g[g["Tracks"] >= min_n].reset_index()
    g["release_year"] = g["release_year"].astype(int)
    g["Top rate (%)"] = g["top_rate"] * 100
    return g


# --------------------------------------------------------------------------------------
# Insight 4 — sound signature (all 0–1 features, one chart, relative difference)
# --------------------------------------------------------------------------------------
def feature_comparison(top, other, features=AUDIO):
    rows = []
    for f in features:
        t, o = top[f].mean(), other[f].mean()
        rows.append({
            "Feature": f, "Top mean": t, "Other mean": o,
            "Difference (Top − Other)": t - o if pd.notna(t) and pd.notna(o) else np.nan,
            "Relative difference (%)": (t - o) / o * 100 if pd.notna(t) and pd.notna(o) and o not in (0,) else np.nan,
            "Top valid N": int(top[f].count()), "Other valid N": int(other[f].count()),
        })
    return pd.DataFrame(rows)


def feature_means_long(top, other, features=PRIMARY):
    rows = []
    for f in features:
        rows += [{"Feature": f, "Group": "Top", "Mean": top[f].mean(), "Valid N": int(top[f].count())},
                 {"Feature": f, "Group": "Other", "Mean": other[f].mean(), "Valid N": int(other[f].count())}]
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------
# Insight 5 — tempo distribution (BPM) Top vs Other
# --------------------------------------------------------------------------------------
def tempo_profile(ranked, bin_width=10):
    t = ranked.loc[ranked["tempo"].between(40, 220), ["tempo", "is_top"]]
    if t.empty:
        return pd.DataFrame(), np.nan, np.nan
    b = (t["tempo"] // bin_width * bin_width).astype(int)
    tab = pd.crosstab(b, t["is_top"].map({True: "Top", False: "Other"}))
    share = tab / tab.sum() * 100
    long = share.reset_index().melt(id_vars="tempo", var_name="Group", value_name="Share of group (%)")
    long = long.rename(columns={"tempo": "Tempo bin (BPM)"})
    counts = tab.reset_index().melt(id_vars="tempo", var_name="Group", value_name="Tracks").rename(columns={"tempo": "Tempo bin (BPM)"})
    long = long.merge(counts, on=["Tempo bin (BPM)", "Group"])
    return long, t.loc[t["is_top"], "tempo"].median(), t.loc[~t["is_top"], "tempo"].median()


# --------------------------------------------------------------------------------------
# Insight 6 — song length: which durations reach the Top group most often?
# --------------------------------------------------------------------------------------
DURATION_EDGES = [0, 2, 2.5, 3, 3.5, 4, 5, 7, np.inf]
DURATION_LABELS = ["< 2:00", "2:00–2:30", "2:30–3:00", "3:00–3:30", "3:30–4:00", "4:00–5:00", "5:00–7:00", "7:00+"]


def duration_top_rate(ranked, min_n=10):
    d = ranked.loc[ranked["duration_ms"].notna(), ["duration_ms", "is_top"]]
    if d.empty:
        return pd.DataFrame()
    minutes = d["duration_ms"] / 60000
    bucket = pd.cut(minutes, DURATION_EDGES, labels=DURATION_LABELS, right=False)
    g = d.groupby(bucket, observed=False)["is_top"].agg(Tracks="size", top_rate="mean").reset_index()
    g = g.rename(columns={"duration_ms": "Length"})
    g["Top rate (%)"] = g["top_rate"] * 100
    g["Enough data"] = g["Tracks"] >= min_n
    return g


# --------------------------------------------------------------------------------------
# Insight 7 — musical key × mode heat map
# --------------------------------------------------------------------------------------
def key_mode_top_rate(ranked, min_n=10):
    if "key" not in ranked.columns or "mode" not in ranked.columns:
        return pd.DataFrame()
    k = ranked.loc[ranked["key"].between(0, 11) & ranked["mode"].isin([0, 1]), ["key", "mode", "is_top"]]
    if k.empty:
        return pd.DataFrame()
    g = k.groupby(["key", "mode"])["is_top"].agg(Tracks="size", top_rate="mean").reset_index()
    g["Key"] = g["key"].astype(int).map(dict(enumerate(KEY_NAMES)))
    g["Mode"] = g["mode"].map({1: "Major", 0: "Minor"})
    g["Top rate (%)"] = np.where(g["Tracks"] >= min_n, g["top_rate"] * 100, np.nan)
    return g


# --------------------------------------------------------------------------------------
# Insight 8 — explicit lyrics and vocal style
# --------------------------------------------------------------------------------------
def content_top_rate(ranked):
    """Top rate for explicit vs clean, and for vocal style buckets from speechiness/instrumentalness."""
    rows = []
    if "explicit_flag" in ranked.columns:
        e = ranked.loc[ranked["explicit_flag"].notna()]
        for val, name in [(True, "Explicit lyrics"), (False, "Clean lyrics")]:
            s = e.loc[e["explicit_flag"] == val, "is_top"]
            rows.append({"Dimension": "Lyrics", "Category": name, "Tracks": len(s), "Top rate (%)": s.mean() * 100 if len(s) else np.nan})
    v = ranked.loc[ranked["speechiness"].notna() & ranked["instrumentalness"].notna()]
    style = np.select(
        [v["instrumentalness"] > 0.5, v["speechiness"] > 0.33],
        ["Instrumental", "Rap / spoken-word heavy"], default="Sung vocals")
    for name in ["Sung vocals", "Rap / spoken-word heavy", "Instrumental"]:
        s = v.loc[style == name, "is_top"]
        rows.append({"Dimension": "Vocal style", "Category": name, "Tracks": len(s), "Top rate (%)": s.mean() * 100 if len(s) else np.nan})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------
# Track-level helpers
# --------------------------------------------------------------------------------------
def compare_track(row, top, features=PRIMARY):
    rows = []
    for f in features:
        mean, value = top[f].mean(), row[f]
        rows.append({"Feature": f, "Track": value, "Top mean": mean,
                     "Difference (track − top mean)": value - mean if pd.notna(value) and pd.notna(mean) else np.nan,
                     "Top valid N": int(top[f].count())})
    return pd.DataFrame(rows)


def search_tracks(df, query, metric, limit=500):
    q = query.strip()
    hits = df
    if q:
        mask = df["title"].astype(str).str.contains(q, case=False, regex=False) | df["track_artist"].astype(str).str.contains(q, case=False, regex=False)
        hits = df.loc[mask]
    n = len(hits)
    hits = hits.sort_values([metric, "canonical_track_id"], ascending=[False, True], na_position="last", kind="mergesort")
    return hits.head(limit), n
