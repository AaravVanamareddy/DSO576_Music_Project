# DSO 576 - Spotify Track Promotion Strategy

A Streamlit decision-support MVP for a music-label marketing manager. It helps a
manager compare **historical tracks already in the supplied dataset** with a
consistent genre, release-year, and success-metric cohort, then save a
human-reviewed promotion shortlist. It is descriptive only: it does not predict
hits, prove causation, or allocate promotional spend.

## Submission links

- **Live dashboard:** https://dso576-music-hazel.streamlit.app/
- **Demo video:** https://drive.google.com/file/d/1o8ccVIEPARoY3KrSHUtta_lXU5y0sRM1/view?usp=drive_link
- **Team repository:** https://github.com/AaravVanamareddy/DSO576_Music_Project

## Intended user and decision

The intended user is a music-label marketing manager preparing a promotion
review. They can set a broad-genre and inclusive release-year cohort, select
Popularity or Streams as the descriptive success metric, compare the Top group
with other historical tracks, inspect a dataset track or artist, and export a
manually selected shortlist for further review.

Candidate eligibility is deliberately limited to tracks already in the loaded
canonical dataset. Unreleased tracks or tracks outside that dataset cannot be
searched, uploaded, or compared in this MVP.

## Run locally (full dataset)

1. Use Python 3.10+ and install the dependencies:

   ```bash
   python -m pip install -r requirements.txt
   ```

2. Copy the full cleaned file `spotify_cleaned_full.csv` (~1.18M tracks, ~291 MB,
   produced by the team cleaning workflow) into this folder. It is git-ignored
   because GitHub rejects files over 100 MB.

3. Start the application:

   ```bash
   streamlit run app.py
   ```

   The green banner at the top confirms how many tracks were loaded
   (about 1.18M tracks for the full file). The first load
   takes ~20 s; afterwards it is cached.

4. Build the deployment data file and commit it:

   ```bash
   python make_deploy_data.py          # writes spotify_dashboard_data.csv.gz (250,000 tracks)
   ```

The app picks the first file it finds: `spotify_cleaned_full.*` → 
`spotify_dashboard_data.csv.gz` → `spotify_cleaned_sample.csv` (50-row demo only).

## Dashboard contents

| Tab | Figure / table | What it teaches |
|---|---|---|
| Market Overview | 1 · Success-metric distribution with Top/Other split | How skewed success is and the cutoff a track must clear |
| Market Overview | 2 · Top rate by genre | Which genres over/under-produce Top tracks in the period |
| Market Overview | 3 · Median success by release year | Era and recency effects |
| Market Overview | Top-25 track table + genre summary table | Concrete benchmark tracks |
| Sound Insights | 4 · Sound signature (Top − Other difference, 7 audio features) | Which audio qualities distinguish Top tracks |
| Sound Insights | 5 · Tempo distribution (BPM) | The tempo range where Top tracks cluster |
| Sound Insights | 6 · Top rate by song length | Which durations over-perform |
| Sound Insights | 7 · Key × mode heat map | Whether harmony (major/minor, key) matters |
| Sound Insights | 8 · Lyrics & vocal style | Explicit vs clean; sung vs rap vs instrumental |
| Sound Insights | 9 · Free feature-vs-success scatter + rank correlation | Explore any single attribute |
| Track Explorer / Artist View / Shortlist | Search, profile vs Top group, export | Candidate review workflow |
| Data Guide | Definitions of every field and of "Top group", "Top rate" | How energy, danceability, etc. are measured |

Each chart has a "What this tells you" sentence computed from the current filters.
Calculation logic lives in `analysis.py` (no Streamlit dependency) and the UI in `app.py`.

## Data scope and limitations

- Source: Kaggle Spotify Music Features Dataset, as described in
  `BUILD_SPEC (1).md`. `canonical_track_id` equals `spotify_id`.
- Local runs use the full canonical dataset. The hosted app uses
  `spotify_dashboard_data.csv.gz`, a reproducible simple random sample of
  250,000 tracks (seed 576) from the full data, because Streamlit Community
  Cloud and GitHub cannot hold the 291 MB file. Genre mix and distributions
  match the full data (printed by `make_deploy_data.py`).
- Records without a title or artist are excluded at load time (count shown in
  the banner and Data Guide).
- Popularity, audio attributes and streams can be missing; tooltips show valid N.
  Most stream totals are estimated. "Use only actual (non-estimated) streams"
  applies only when Streams is the success metric and never changes the
  popularity KPI. A warning appears when fewer than 100 tracks match the filters.
- No Spotify API, audio playback, predictive model, causal inference, or budget
  recommendation. The shortlist lives only in the active Streamlit session.

## Deployment

The publicly accessible Streamlit deployment is served from the personal
hosting fork `HazelYuan461/DSO576_Music_Project`, branch `main`, with `app.py`
as its entry point. The team repository above remains the required code
submission link.


## Opening the app
The app is hosted on Streamlit Community Cloud's free tier, so it sleeps
when idle. If you see "Your app is waking up," wait a few seconds and it
will load.
