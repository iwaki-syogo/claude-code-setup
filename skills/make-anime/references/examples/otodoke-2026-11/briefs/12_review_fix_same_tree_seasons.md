# SendMessage to=<agent-id> desc= summary=桜 v2 を採用、花を増やし同じ枝で四季も描く準備（差し替えは合図後）

v2 is a clear improvement — approved in direction. Next steps, PREPARE ONLY (the S03/S04/S06b renders are running again right now with other fixes; you'll promote after they finish, when I say "promote"):

1) Spring: at 1× in the S03 frame it now reads a little thin/sparse. Make it a fuller bloom: ~1.6–1.8× the flowers, bigger clusters near the branch bases, a couple of clusters overlapping the window bars, but keep sky gaps between clusters and keep the branches readable.
2) Same tree all year: S04 dissolves spring → summer → autumn → winter → spring in this window, so the branch shape must not morph. Paint summer / autumn / winter / night on the SAME skeleton (same seed/joints):
   - summer: dense small green leaf clusters along the branches (leaf dabs, not cotton balls), a little sun on the upper-left leaves, sky mostly hidden but some gaps;
   - autumn: sparse orange/red/yellow leaves, several gaps, 4–6 loose leaves in the air;
   - winter: bare branches, thin snow on the upper edges of the thicker branches, pale sky;
   - night: the same branch as a dark silhouette against the night sky palette (with dim blossom clusters if the night is in spring; check which season the S04/genkan night frames use and match).
   Keep everything else of the window (sky gradients per season, hill line, warm haze) as before.
3) The camellia clipping bug you found (vase + camellia surface 40 missing from the keep-list of the glass hole): prepare the one-line fix, to be applied at promotion together with the genkan_morning + genkan_night room-layer rebuild.
4) Preview: write review/window_seasons_v2.png (old vs new for each season at 3×, plus spring at 1× in an S03 frame). Do NOT modify the live cache, layout.json, or bg_genkan.py now — the renders running right now import bg_genkan (S04 calls window_view_for(season) at render time), so put the new painters in tools/bg_window_cherry.py only.
5) Promotion plan (execute only after my "promote"): switch bg_genkan's window painter to the new one for all seasons, rebuild the genkan_morning and genkan_night layers with the camellia fix, replace window_spring.png atomically, remove window_spring_v2.png, and tell me the exact list of files changed so I can have S03/S04/S06b re-rendered.
Report when the preview is ready.
