"""Spotify Track Promotion Strategy — Streamlit dashboard.

Run: streamlit run app.py
Data (first file found beside app.py is used):
  1. spotify_cleaned_full.parquet / .csv / .csv.gz  – full canonical dataset (~1.18M tracks, local)
  2. spotify_dashboard_data.csv.gz                  – large reproducible subset for the hosted app
                                                     (build it with: python make_deploy_data.py)
  3. spotify_cleaned_sample.csv                     – 50-row smoke-test sample (fallback only)
All comparisons are descriptive; no hit prediction or automated recommendations.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

import analysis as an

ROOT = Path(__file__).resolve().parent
TOP_COLOR, OTHER_COLOR = "#257de0", "#9c9c9c"
POS_COLOR, NEG_COLOR = "#257de0", "#f47230"
GROUP_COLORS = {"Top": TOP_COLOR, "Other": OTHER_COLOR}
SEQ_SCALE = ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
SMALL_COHORT = 100  # below this, results are flagged as fragile

st.set_page_config(page_title="Spotify Track Promotion Strategy", page_icon="🎵", layout="wide")


# --------------------------------------------------------------------------------------
# Data loading (cached once per process; cache_resource avoids copying a 1M-row frame)
# --------------------------------------------------------------------------------------
@st.cache_resource(show_spinner="Loading music data (the full dataset can take ~20 s the first time)...")
def get_data(path: str):
    return an.load_tracks(path)


@st.cache_resource(show_spinner=False)
def artist_list(source: str, _df: pd.DataFrame):
    return sorted(_df["track_artist"].dropna().astype(str).unique().tolist(), key=str.casefold)


@st.cache_resource(show_spinner="Searching...", max_entries=32)
def cached_search(source: str, query: str, metric: str, _df: pd.DataFrame):
    return an.search_tracks(_df, query, metric)


@st.cache_resource(show_spinner="Ranking tracks...", max_entries=2)
def cached_cohort(source, genre, low, high, metric, exclude_est, fraction, _df):
    cohort = an.filter_cohort(_df, genre, low, high, metric, exclude_est)
    return (cohort,) + an.split_success_groups(cohort, metric, fraction)


@st.cache_resource(show_spinner=False, max_entries=16)
def cached_genre_landscape(source, low, high, metric, exclude_est, fraction, _df):
    return an.genre_landscape(_df, low, high, metric, exclude_est, fraction)


found = an.find_data_file(ROOT)
if found is None:
    st.error("No data file found. Put spotify_cleaned_full.csv (preferred), spotify_dashboard_data.csv.gz, "
             "or spotify_cleaned_sample.csv in the same folder as app.py.")
    st.stop()
try:
    data, load_report = get_data(str(found))
except Exception as exc:  # noqa: BLE001
    st.error(f"Data validation failed: {exc}")
    st.stop()

if "shortlist" not in st.session_state:
    st.session_state.shortlist = []


# --------------------------------------------------------------------------------------
# Small UI helpers
# --------------------------------------------------------------------------------------
def fmt_num(x, digits=0):
    return "N/A" if x is None or pd.isna(x) else f"{x:,.{digits}f}"


def fmt_streams(x):
    if x is None or pd.isna(x):
        return "N/A"
    for div, suf in [(1e9, "B"), (1e6, "M"), (1e3, "K")]:
        if abs(x) >= div:
            return f"{x / div:,.1f}{suf}"
    return f"{x:,.0f}"


def takeaway(text: str):
    import re
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)  # markdown bold is not parsed inside the HTML box
    st.markdown(f"<div style='border-left:4px solid {TOP_COLOR};padding:6px 12px;margin:-6px 0 18px 0;"
                f"background:rgba(37,125,224,0.07);border-radius:4px'>💡 <b>What this tells you:</b> {text}</div>",
                unsafe_allow_html=True)


def style_fig(fig, height=380):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=50, b=10), legend_title_text="",
                      hoverlabel=dict(bgcolor="white"), plot_bgcolor="rgba(0,0,0,0)")
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.15)")
    return fig


def info_table(tracks):
    cols = ["canonical_track_id", "title", "track_artist", "genre_l1", "release_year", "track_popularity",
            "streams_total", "streams_total_estimated"]
    out = tracks[cols].rename(columns={
        "canonical_track_id": "ID", "title": "Track", "track_artist": "Artist", "genre_l1": "Genre",
        "release_year": "Year", "track_popularity": "Popularity", "streams_total": "Streams",
        "streams_total_estimated": "Estimated streams"})
    out["Year"] = out["Year"].astype("Int64")
    return out


def add_shortlist(track_id):
    if track_id not in st.session_state.shortlist:
        st.session_state.shortlist.append(track_id)


def remove_shortlist(track_id):
    if track_id in st.session_state.shortlist:
        st.session_state.shortlist.remove(track_id)


def show_profile(row, top, is_in_cohort):
    tid = str(row["canonical_track_id"])
    st.subheader(f"{row['title']} — {row['track_artist']}")
    st.caption("✅ Inside current comparison cohort" if is_in_cohort else
               "↗️ Outside current comparison cohort — compared against the current Top group only")
    minutes = row["duration_ms"] / 60000 if pd.notna(row["duration_ms"]) else np.nan
    st.write(f"**Genre:** {row['genre_l1']}  ·  **Year:** {fmt_num(row['release_year'])}  ·  "
             f"**Popularity:** {fmt_num(row['track_popularity'])}  ·  **Streams:** {fmt_streams(row['streams_total'])}"
             + (" (estimated)" if row["streams_total_estimated"] else "")
             + f"  ·  **Tempo:** {fmt_num(row['tempo'], 0)} BPM  ·  **Length:** "
             + (f"{int(minutes)}:{int(round((minutes % 1) * 60)):02d}" if pd.notna(minutes) else "N/A"))
    st.dataframe(an.compare_track(row, top), hide_index=True, use_container_width=True)
    if tid in st.session_state.shortlist:
        st.button("Remove from shortlist", key="rm_" + tid, on_click=remove_shortlist, args=(tid,))
    else:
        st.button("Add to shortlist", key="add_" + tid, on_click=add_shortlist, args=(tid,))


# --------------------------------------------------------------------------------------
# Header + global filters
# --------------------------------------------------------------------------------------
st.title("🎵 Spotify Track Promotion Strategy")
st.write("Explore historical tracks to see **what successful songs in a genre and period have in common**, "
         "then build a shortlist for **human promotional review** — not to predict hits or allocate budgets.")

is_sample = "sample" in found.name.lower()
is_full = "full" in found.name.lower()
if is_sample:
    st.warning(f"DEMO MODE: only the {load_report['rows_loaded']:,}-row smoke-test sample was found. "
               "Place spotify_cleaned_full.csv or spotify_dashboard_data.csv.gz beside app.py for real results.")
else:
    label = "full canonical dataset" if is_full else "reproducible deployment subset of the full dataset"
    st.success(f"📀 **{load_report['rows_loaded']:,} tracks loaded** from `{found.name}` ({label}). "
               f"{load_report['rows_excluded_missing_label']:,} records without a title/artist were excluded.")

valid_years = data["release_year"].dropna()
if valid_years.empty:
    st.error("No valid release years. Cannot create a year-filtered comparison cohort.")
    st.stop()
y_min, y_max = int(valid_years.min()), int(valid_years.max())

with st.sidebar:
    st.header("Comparison cohort")
    genres = sorted(data["genre_l1"].dropna().astype(str).unique().tolist())
    genre = st.selectbox("Broad genre", ["All genres"] + genres, help="Filters every chart to one genre_l1 label.")
    yrange = st.slider("Release years (inclusive)", min_value=y_min, max_value=y_max,
                       value=(max(y_min, 2000), y_max) if y_max - y_min > 30 else (y_min, y_max))
    metric_choice = st.selectbox("Success metric", ["Popularity (0–100)", "Streams"],
                                 help="Popularity = Spotify's 0–100 score (plays + recency). Streams = total plays; many are estimated.")
    metric = "track_popularity" if metric_choice.startswith("Popularity") else "streams_total"
    fraction = st.selectbox("Top group share", [0.10, 0.20, 0.30], index=1, format_func=lambda x: f"Top {x:.0%}",
                            help="Tracks are ranked by the success metric; the first X% form the 'Top' group, the rest are 'Other'.")
    exclude_est = st.checkbox("Use only actual (non-estimated) streams", disabled=metric != "streams_total",
                              help="Only available when Streams is the success metric. Removes estimated stream values "
                                   "before ranking. Popularity KPIs are not affected.")
    if metric != "streams_total":
        exclude_est = False
    st.caption(f"Unknown release years excluded: {load_report['unknown_release_year']:,}")

metric_label = ("Popularity (0–100)" if metric == "track_popularity"
                else "Actual streams (estimates excluded)" if exclude_est else "Streams (includes estimates)")

base = an.base_cohort(data, genre, yrange[0], yrange[1])
cohort, ranked, top, other, cutoff = cached_cohort(found.name, genre, yrange[0], yrange[1], metric, exclude_est, fraction, data)
k = an.kpis(base, metric, exclude_est)

with st.sidebar:
    st.write(f"**Cohort:** {len(cohort):,} tracks  ·  **Top group:** {len(top):,}")
    st.write(f"**Metric:** {metric_label}")
    if metric == "streams_total" and pd.notna(k["estimated_share"]):
        st.caption(f"Estimated stream values in this genre/period: {k['estimated_share']:.1%}")

if cohort.empty:
    st.info("No tracks match the current filters. Widen the release years or change genre/metric.")
    st.stop()
if len(cohort) < SMALL_COHORT:
    st.warning(f"⚠️ Only **{len(cohort):,} tracks** ({len(top):,} in the Top group) match these filters. "
               "Patterns below are based on very few songs and may not hold — widen the years or genre.")

tab_overview, tab_sound, tab_explorer, tab_artist, tab_shortlist, tab_guide = st.tabs(
    ["📊 Market Overview", "🎧 Sound Insights", "🔎 Track Explorer", "🎤 Artist View", "⭐ Promotion Shortlist", "📖 Data Guide"])

# ======================================================================================
# TAB 1 — Market overview: what success looks like, where (genre) and when (year)
# ======================================================================================
with tab_overview:
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Cohort tracks", f"{len(cohort):,}")
    c2.metric(f"Top {fraction:.0%} tracks", f"{len(top):,}",
              help=f"Cutoff: {metric_label} ≥ {fmt_num(cutoff, 0) if metric == 'track_popularity' else fmt_streams(cutoff)}")
    c3.metric("Median popularity", fmt_num(k["median_popularity"], 1), help=f"Valid N = {k['popularity_valid_n']:,}")
    c4.metric("Median streams" + (" (actual)" if exclude_est else ""), fmt_streams(k["median_streams"]),
              help=f"Valid N = {k['streams_valid_n']:,}")
    c5.metric("Top-group cutoff", fmt_num(cutoff, 0) if metric == "track_popularity" else fmt_streams(cutoff))
    st.caption("Median popularity and streams use the genre + year filters only, so switching the success metric "
               "or the actual-streams option does not change the popularity KPI.")

    # ---- Figure 1: distribution of success ----
    st.subheader("1 · How rare is success? Distribution of the success metric")
    dist = an.metric_distribution(ranked, metric)
    fig = px.bar(dist, x="bin_label", y="Tracks", color="Group", color_discrete_map=GROUP_COLORS,
                 labels={"bin_label": metric_label + (" (log bins)" if metric == "streams_total" else "")},
                 category_orders={"bin_label": list(dict.fromkeys(dist["bin_label"])), "Group": ["Top", "Other"]})
    fig.update_traces(marker_line_width=0)
    st.plotly_chart(style_fig(fig), use_container_width=True)
    med = cohort[metric].median()
    takeaway(f"The typical track in this cohort scores **{fmt_num(med, 0) if metric == 'track_popularity' else fmt_streams(med)}**, "
             f"but a track needs **{fmt_num(cutoff, 0) if metric == 'track_popularity' else fmt_streams(cutoff)}** to reach the "
             f"Top {fraction:.0%}. Use this cutoff as the bar a candidate must clear.")

    left, right = st.columns(2)
    # ---- Figure 2: genre landscape ----
    with left:
        st.subheader("2 · Which genres produce the most Top tracks?")
        gl = cached_genre_landscape(found.name, yrange[0], yrange[1], metric, exclude_est, fraction, data)
        if gl.empty:
            st.info("Not enough tracks per genre in this period.")
        else:
            gl_plot = gl.head(15).sort_values("Top rate (%)")
            gl_plot["Selected"] = np.where(gl_plot["Genre"].astype(str) == genre, "Selected genre", "Other genres")
            fig = px.bar(gl_plot, x="Top rate (%)", y="Genre", orientation="h", color="Selected",
                         color_discrete_map={"Selected genre": NEG_COLOR, "Other genres": TOP_COLOR},
                         hover_data={"Tracks": ":,", "Lift vs average": ":.2f", "Selected": False})
            fig.add_vline(x=fraction * 100, line_dash="dash", line_color="#666666",
                          annotation_text=f"average {fraction:.0%}", annotation_position="top")
            fig.update_layout(showlegend=genre != "All genres")
            st.plotly_chart(style_fig(fig, 460), use_container_width=True)
            best, worst = gl.iloc[0], gl.iloc[-1]
            takeaway(f"All genres are ranked together for {yrange[0]}–{yrange[1]}. **{best['Genre']}** tracks reach the Top "
                     f"group **{best['Lift vs average']:.1f}×** as often as average ({best['Top rate (%)']:.1f}%), while "
                     f"**{worst['Genre']}** reaches it {worst['Top rate (%)']:.1f}% of the time.")
    # ---- Figure 3: release-year trend ----
    with right:
        st.subheader("3 · How does success change by release year?")
        yt = an.year_trend(ranked, metric)
        if yt.empty:
            st.info("Not enough tracks per year to show a trend.")
        else:
            fig = px.line(yt, x="release_year", y="median_metric", markers=True,
                          labels={"release_year": "Release year", "median_metric": f"Median {metric_label}"},
                          hover_data={"Tracks": ":,", "Top rate (%)": ":.1f"},
                          log_y=metric == "streams_total")
            fig.update_traces(line_color=TOP_COLOR, line_width=2, marker_size=8)
            st.plotly_chart(style_fig(fig, 460), use_container_width=True)
            peak = yt.loc[yt["median_metric"].idxmax()]
            busiest = yt.loc[yt["Tracks"].idxmax()]
            takeaway(f"Tracks released in **{int(peak['release_year'])}** have the highest median "
                     f"({fmt_num(peak['median_metric'], 0) if metric == 'track_popularity' else fmt_streams(peak['median_metric'])}). "
                     f"**{int(busiest['release_year'])}** has the most releases ({int(busiest['Tracks']):,})."
                     + (" Note that popularity rewards recent plays, so newer catalog tends to score higher."
                        if metric == "track_popularity" and len(yt) > 1 else ""))

    st.subheader("Top tracks in this cohort")
    st.dataframe(info_table(ranked.head(25)), hide_index=True, use_container_width=True)
    if not gl.empty:
        with st.expander("Genre summary table"):
            st.dataframe(gl[["Genre", "Tracks", "Top rate (%)", "Lift vs average", "median_metric"]]
                         .rename(columns={"median_metric": f"Median {metric_label}"}).round(2),
                         hide_index=True, use_container_width=True)

# ======================================================================================
# TAB 2 — Sound insights: what do Top tracks sound like?
# ======================================================================================
with tab_sound:
    st.caption(f"Every chart compares the **Top {fraction:.0%}** ({len(top):,} tracks) with the **Other** "
               f"{len(other):,} tracks in the current cohort. See the 📖 Data Guide tab for how each feature is measured.")

    # ---- Figure 4: sound signature ----
    st.subheader("4 · Sound signature: how Top tracks differ on each 0–1 audio feature")
    fc = an.feature_comparison(top, other, an.AUDIO)
    DIFF = "Difference (Top − Other)"
    fc_plot = fc.dropna(subset=[DIFF]).sort_values(DIFF)
    fc_plot["Direction"] = np.where(fc_plot[DIFF] >= 0, "Higher in Top", "Lower in Top")
    fc_plot["Definition"] = fc_plot["Feature"].map(lambda f: an.FEATURE_INFO[f][1][:90] + "…")
    fig = px.bar(fc_plot, x=DIFF, y="Feature", orientation="h", color="Direction",
                 labels={DIFF: "Top mean − Other mean (points on the 0–1 scale)"},
                 color_discrete_map={"Higher in Top": POS_COLOR, "Lower in Top": NEG_COLOR},
                 hover_data={"Top mean": ":.3f", "Other mean": ":.3f", "Top valid N": ":,", "Definition": True, "Direction": False})
    fig.add_vline(x=0, line_color="#666666")
    st.plotly_chart(style_fig(fig, 360), use_container_width=True)
    if not fc_plot.empty:
        hi, lo = fc_plot.iloc[-1], fc_plot.iloc[0]
        parts = []
        if hi[DIFF] >= 0.02:
            parts.append(f"**higher {hi['Feature']}** ({hi['Top mean']:.2f} vs {hi['Other mean']:.2f})")
        if lo[DIFF] <= -0.02:
            parts.append(f"**lower {lo['Feature']}** ({lo['Top mean']:.2f} vs {lo['Other mean']:.2f})")
        small = fc_plot.loc[fc_plot[DIFF].abs() < 0.02, "Feature"].tolist()
        takeaway(("Compared with other tracks, Top tracks have " + " and ".join(parts) + ". " if parts
                  else "Top and Other tracks sound almost the same on every 0–1 feature in this cohort. ")
                 + (f"Differences under 0.02 ({', '.join(small)}) are too small to matter in practice." if small else ""))
    with st.expander("Feature means table (Top vs Other, with valid N)"):
        st.dataframe(fc.round(3), hide_index=True, use_container_width=True)

    left, right = st.columns(2)
    # ---- Figure 5: tempo ----
    with left:
        st.subheader("5 · Tempo: where do Top tracks sit on the BPM scale?")
        tp, top_bpm, other_bpm = an.tempo_profile(ranked)
        if tp.empty:
            st.info("No valid tempo values.")
        else:
            fig = px.line(tp.sort_values("Tempo bin (BPM)"), x="Tempo bin (BPM)", y="Share of group (%)", color="Group",
                          color_discrete_map=GROUP_COLORS, markers=True, hover_data={"Tracks": ":,"},
                          category_orders={"Group": ["Top", "Other"]})
            fig.update_traces(line_width=2, marker_size=8)
            st.plotly_chart(style_fig(fig), use_container_width=True)
            wide = tp.pivot(index="Tempo bin (BPM)", columns="Group", values="Share of group (%)").fillna(0)
            gap = (wide.get("Top", 0) - wide.get("Other", 0)).sort_values()
            takeaway(f"Median tempo is **{top_bpm:.0f} BPM** for Top tracks vs **{other_bpm:.0f} BPM** for others. "
                     f"Top tracks are most over-represented at **{int(gap.index[-1])}–{int(gap.index[-1]) + 9} BPM** "
                     f"(+{gap.iloc[-1]:.1f} pts) and most under-represented at **{int(gap.index[0])}–{int(gap.index[0]) + 9} BPM** "
                     f"({gap.iloc[0]:.1f} pts).")
    # ---- Figure 6: duration ----
    with right:
        st.subheader("6 · Song length: which durations reach the Top group most often?")
        du = an.duration_top_rate(ranked)
        if du.empty:
            st.info("No valid duration values.")
        else:
            du_plot = du[du["Enough data"]]
        if not du.empty and du_plot.empty:
            st.info("Fewer than 10 tracks in every length bucket — widen the filters.")
        elif not du.empty:
            fig = px.bar(du_plot, x="Length", y="Top rate (%)", hover_data={"Tracks": ":,"},
                         labels={"Length": "Track length (min:sec)"})
            fig.update_traces(marker_color=TOP_COLOR, marker_line_width=0)
            fig.add_hline(y=fraction * 100, line_dash="dash", line_color="#666666",
                          annotation_text=f"average {fraction:.0%}", annotation_position="top left")
            st.plotly_chart(style_fig(fig), use_container_width=True)
            if not du_plot.empty:
                b = du_plot.loc[du_plot["Top rate (%)"].idxmax()]
                takeaway(f"Tracks lasting **{b['Length']}** reach the Top group **{b['Top rate (%)']:.0f}%** of the time "
                         f"(average {fraction:.0%}). Length buckets with fewer than 10 tracks are hidden.")

    left, right = st.columns(2)
    # ---- Figure 7: key × mode ----
    with left:
        st.subheader("7 · Musical key & mode: which harmonies over-perform?")
        km = an.key_mode_top_rate(ranked)
        if km.empty or km["Top rate (%)"].notna().sum() == 0:
            st.info("Not enough key/mode data in this cohort.")
        else:
            pivot = km.pivot(index="Mode", columns="Key", values="Top rate (%)").reindex(columns=an.KEY_NAMES)
            pivot = pivot.reindex([m for m in ["Major", "Minor"] if m in pivot.index])
            fig = px.imshow(pivot, color_continuous_scale=SEQ_SCALE, aspect="auto", text_auto=".0f",
                            labels={"color": "Top rate (%)", "x": "Key", "y": "Mode"})
            st.plotly_chart(style_fig(fig, 300), use_container_width=True)
            kv = km.dropna(subset=["Top rate (%)"]).sort_values("Top rate (%)")
            b, w = kv.iloc[-1], kv.iloc[0]
            mode_tot = km.assign(n_top=km["top_rate"] * km["Tracks"]).groupby("Mode")[["n_top", "Tracks"]].sum()
            mode_rate = mode_tot["n_top"] / mode_tot["Tracks"] * 100
            takeaway(f"**{b['Key']} {b['Mode'].lower()}** has the highest Top rate ({b['Top rate (%)']:.1f}%, "
                     f"{int(b['Tracks']):,} tracks); **{w['Key']} {w['Mode'].lower()}** the lowest ({w['Top rate (%)']:.1f}%). "
                     + (f"Overall, major-key tracks reach the Top group {mode_rate.get('Major', np.nan):.1f}% of the time vs "
                        f"{mode_rate.get('Minor', np.nan):.1f}% for minor." if len(mode_rate) == 2 else "")
                     + " Cells with fewer than 10 tracks are blank.")
    # ---- Figure 8: lyrics & vocal style ----
    with right:
        st.subheader("8 · Lyrics & vocal style: explicit, rap-heavy or instrumental?")
        ct = an.content_top_rate(ranked).dropna(subset=["Top rate (%)"])
        ct = ct[ct["Tracks"] >= 10]
        if ct.empty:
            st.info("Not enough lyric/vocal data in this cohort.")
        else:
            fig = px.bar(ct, x="Category", y="Top rate (%)", facet_col="Dimension", hover_data={"Tracks": ":,"})
            fig.update_traces(marker_color=TOP_COLOR, marker_line_width=0)
            fig.update_xaxes(matches=None, title_text="")
            fig.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1]))
            fig.add_hline(y=fraction * 100, line_dash="dash", line_color="#666666")
            st.plotly_chart(style_fig(fig, 300), use_container_width=True)
            b = ct.sort_values("Top rate (%)").iloc[-1]
            vs = ct[ct["Dimension"] == "Vocal style"].sort_values("Top rate (%)")
            txt = (f"**{b['Category']}** tracks reach the Top group most often ({b['Top rate (%)']:.0f}% vs the "
                   f"{fraction:.0%} average, {int(b['Tracks']):,} tracks). ")
            if len(vs) >= 2:
                txt += (f"Among vocal styles, **{vs.iloc[-1]['Category']}** leads ({vs.iloc[-1]['Top rate (%)']:.0f}%) and "
                        f"**{vs.iloc[0]['Category']}** trails ({vs.iloc[0]['Top rate (%)']:.0f}%). ")
            ex = ct[ct["Category"] == "Explicit lyrics"]
            if len(ex) and ex.iloc[0]["Tracks"] < 0.01 * len(ranked):
                txt += f"Only {int(ex.iloc[0]['Tracks']):,} tracks are flagged explicit, so treat that bar with caution."
            takeaway(txt)

    # ---- Figure 9: free exploration scatter ----
    st.subheader("9 · Explore any feature against the success metric")
    feature = st.selectbox("Audio feature", an.SCATTER_FEATURES,
                           format_func=lambda f: f"{f} ({an.FEATURE_INFO[f][0]})",
                           help="Full definitions are in the Data Guide tab.")
    st.caption(an.FEATURE_INFO[feature][1])
    eligible = ranked[["canonical_track_id", "title", "track_artist", feature, metric, "is_top"]].dropna(subset=[feature, metric])
    sample = eligible.sample(n=5000, random_state=576) if len(eligible) > 5000 else eligible
    sample = sample.assign(Group=np.where(sample["is_top"], "Top", "Other"))
    if feature == "duration_ms":
        sample = sample.assign(duration_min=sample["duration_ms"] / 60000)
        xcol, xlabel = "duration_min", "Duration (minutes)"
    else:
        xcol, xlabel = feature, f"{feature} ({an.FEATURE_INFO[feature][0]})"
    rho = np.nan
    if len(sample):
        fig = px.scatter(sample, x=xcol, y=metric, color="Group", color_discrete_map=GROUP_COLORS, opacity=0.5,
                         hover_data={"title": True, "track_artist": True, "Group": False},
                         labels={xcol: xlabel, metric: metric_label}, log_y=metric == "streams_total",
                         category_orders={"Group": ["Top", "Other"]},
                         title=f"Displaying {len(sample):,} of {len(eligible):,} valid tracks (random sample for speed; all statistics use every track)")
        st.plotly_chart(style_fig(fig, 420), use_container_width=True)
        rho = eligible[[feature, metric]].corr(method="spearman").iloc[0, 1] if len(eligible) >= 10 else np.nan
    if len(sample) and pd.notna(rho):
        strength = "very weak" if abs(rho) < 0.1 else "weak" if abs(rho) < 0.3 else "moderate" if abs(rho) < 0.5 else "strong"
        takeaway(f"Rank correlation between {feature} and {metric_label} is **{rho:+.2f}** ({strength}) across all "
                 f"{len(eligible):,} tracks — an association, not a cause.")
    elif not len(sample):
        st.info("No valid track pairs for this feature and metric.")

# ======================================================================================
# TAB 3 — Track explorer
# ======================================================================================
with tab_explorer:
    st.subheader("Find a track")
    st.info("Search covers every track in the loaded dataset (including tracks outside the current cohort). "
            "Unreleased tracks cannot be uploaded in this MVP.")
    query = st.text_input("Search track title or artist", key="query")
    hits, n_hits = cached_search(found.name, query, metric, data)
    st.caption(f"{n_hits:,} matches · showing up to 100, sorted by {metric_label}.")
    st.dataframe(info_table(hits.head(100)), hide_index=True, use_container_width=True)
    if len(hits):
        ids = hits["canonical_track_id"].tolist()
        labels = dict(zip(ids, hits["title"].astype(str) + " — " + hits["track_artist"].astype(str)))
        selected = st.selectbox("Inspect track", ids, format_func=lambda x: labels[x])
        row = hits.loc[hits["canonical_track_id"] == selected].iloc[0]
        cohort_ids = set(cohort["canonical_track_id"])
        show_profile(row, top, selected in cohort_ids)

# ======================================================================================
# TAB 4 — Artist view
# ======================================================================================
with tab_artist:
    artists = artist_list(found.name, data)
    term = st.text_input("Search artist (type at least 2 letters)", key="artist_query")
    if len(term.strip()) < 2 and len(artists) > 500:
        st.info(f"{len(artists):,} artists in the dataset — type part of a name to search.")
    else:
        t = term.strip().casefold()
        matching = [a for a in artists if t in a.casefold()][:300]
        if not matching:
            st.info("No matching artists in the dataset.")
        else:
            artist = st.selectbox("Select artist", matching)
            songs = ranked[ranked["track_artist"] == artist]
            all_songs = data[data["track_artist"] == artist]
            ca, cb, cc = st.columns(3)
            ca.metric("Tracks in dataset", f"{len(all_songs):,}")
            cb.metric("Tracks in current cohort", f"{len(songs):,}")
            cc.metric("Of which in Top group", f"{int(songs['is_top'].sum()):,}" if len(songs) else "0")
            if songs.empty:
                st.info("This artist has no tracks in the current comparison cohort. Widen the genre or years.")
            else:
                st.dataframe(info_table(songs.head(100)), hide_index=True, use_container_width=True)
                profile_rows = []
                for f in an.PRIMARY:
                    profile_rows += [{"Feature": f, "Group": "Artist", "Mean": songs[f].mean(), "Valid N": int(songs[f].count())},
                                     {"Feature": f, "Group": "Cohort Top", "Mean": top[f].mean(), "Valid N": int(top[f].count())}]
                fig = px.bar(pd.DataFrame(profile_rows), x="Feature", y="Mean", color="Group", barmode="group", range_y=[0, 1],
                             hover_data=["Valid N"], color_discrete_map={"Artist": NEG_COLOR, "Cohort Top": TOP_COLOR},
                             title="Artist's average sound vs the cohort Top group (0–1 features)")
                st.plotly_chart(style_fig(fig), use_container_width=True)
                a_labels = dict(zip(songs["canonical_track_id"], songs["title"].astype(str)))
                a_choice = st.selectbox("Inspect artist track", list(a_labels), format_func=lambda x: a_labels[x])
                show_profile(songs.loc[songs["canonical_track_id"] == a_choice].iloc[0], top, True)

# ======================================================================================
# TAB 5 — Shortlist
# ======================================================================================
with tab_shortlist:
    st.subheader("Manually selected promotion candidates")
    ids = list(dict.fromkeys(st.session_state.shortlist))
    if not ids:
        st.info("No tracks selected yet. Add tracks in Track Explorer or Artist View.")
    else:
        selected = data[data["canonical_track_id"].isin(ids)].copy()
        selected["In current cohort"] = selected["canonical_track_id"].isin(set(cohort["canonical_track_id"]))
        selected["In Top group"] = selected["canonical_track_id"].isin(set(top["canonical_track_id"]))
        selected = selected.set_index("canonical_track_id").loc[ids].reset_index()
        display_cols = ["canonical_track_id", "title", "track_artist", "genre_l1", "release_year", "track_popularity",
                        "streams_total", "streams_total_estimated", "tempo", "duration_ms"] + an.PRIMARY + ["In current cohort", "In Top group"]
        st.dataframe(selected[display_cols], hide_index=True, use_container_width=True)
        st.caption("Benchmark: current cohort Top-group means (not an automatic recommendation).")
        st.dataframe(an.feature_comparison(top, other, an.PRIMARY)[["Feature", "Top mean", "Top valid N"]].round(3),
                     hide_index=True, use_container_width=True)
        s_labels = dict(zip(selected["canonical_track_id"], selected["title"].astype(str)))
        remove_id = st.selectbox("Remove a track", ids, format_func=lambda x: s_labels.get(x, x))
        if st.button("Remove selected track"):
            remove_shortlist(remove_id)
            st.rerun()
        if st.checkbox("Confirm clear all selections") and st.button("Clear shortlist"):
            st.session_state.shortlist = []
            st.rerun()
        exported = selected[display_cols].copy()
        exported["filter_genre"] = genre
        exported["filter_year_min"] = yrange[0]
        exported["filter_year_max"] = yrange[1]
        exported["filter_success_metric"] = metric
        exported["filter_top_group_share"] = fraction
        exported["filter_exclude_estimated_streams"] = exclude_est
        st.download_button("Download shortlist CSV", exported.to_csv(index=False).encode("utf-8-sig"),
                           file_name="promotion_shortlist.csv", mime="text/csv")

# ======================================================================================
# TAB 6 — Data guide (definitions)
# ======================================================================================
with tab_guide:
    st.subheader("How each measure is defined")
    st.write("Audio features are computed by Spotify's audio analysis and supplied in the Kaggle "
             "*Spotify Music Features Dataset*; definitions below paraphrase Spotify's Web API documentation.")
    guide = pd.DataFrame([{"Field": f, "Scale / unit": u, "Definition": d} for f, (u, d) in an.FEATURE_INFO.items()])
    st.dataframe(guide, hide_index=True, use_container_width=True, height=680)
    st.subheader("How the dashboard defines success")
    st.markdown(f"""
- **Cohort** = tracks matching the genre and release-year filters that have a value for the success metric.
- **Top group** = after sorting the cohort by the success metric (ties broken by track ID), the first
  ⌈share × N⌉ tracks. Everything else is **Other**. Currently: {len(top):,} Top and {len(other):,} Other tracks.
- **Top rate** (charts 2, 6, 7, 8) = % of tracks in a bucket that are in the Top group. If a bucket had no
  advantage it would equal the selected share ({fraction:.0%}); higher means the bucket over-performs.
- **Sound signature** (chart 4) = Top mean − Other mean on the 0–1 scale (e.g. +0.05 = five points higher).
- Missing values are ignored per field and valid N is shown in hover tooltips.
""")
    st.subheader("Data loaded")
    st.json(load_report)

st.divider()
st.caption("Historical descriptive comparison only. Popularity is not a probability; streams may be estimated. "
           "No causal effects, hit predictions, or budget recommendations are implied. The shortlist is stored only "
           "in the current Streamlit session.")
