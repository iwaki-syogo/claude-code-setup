# SendMessage to=<agent-id> desc= summary=玄関の直しと夜・逆向きの追加

Director review of review/paint/* — the infrastructure is excellent (API, speed, determinism), and the genkan's light design (door glass, sun patches, shafts on the wall) is the right idea. Please do this revision pass on files you own. Other agents will now build on your libs (read-only), so keep the public API stable; adding functions is fine.

Global (fx/paint):
1. The image is far too noisy/grainy — it reads as dirty, not as a clean theatrical anime still. In fx.finish reduce grain to ~35% of the current strength (luminance-dependent, finer), and in paint reduce apply_paper / paper tooth to ~30%. Anime backgrounds are clean: visible but deliberate brushwork, not noise.
2. Edges: man-made objects (wood frames, step edge, cabinet, walls) need crisp anti-aliased edges; only organic forms (foliage, clouds, cloth) get broken edges. Right now many hard-surface edges look soft/blurred.

Genkan (genkan_morning):
3. The indigo noren in the back doorway has two white circles that read as a face (two eyes) — remove them: plain indigo noren with a small subtle white crest/line near the bottom corner, or just plain.
4. Wood: the procedural grain on the floor boards, step and cabinet looks regular/CG. Repaint as painted planks: each plank a flat base colour with slight per-plank variation, 2–3 broad tonal strokes along its length, only 1–2 thin sparse darker grain lines, thin dark gaps between planks, a crisp highlight line on the step edge (that one is good). Slightly desaturate the very orange sunlit wood (keep it warm).
5. Back wall: large flat plaster areas are monotonous — add very subtle large-scale value variation and one or two faint stains; keep it calm. The round straw object on the wall must read as a straw hat on a hook (or remove it); the red stick should read as a shoehorn hanging on a nail (or remove).
6. Small props (clock, vase, flower, slip, sandals): keep them simple but add 2–3 brush strokes each so they don't look flat-vector.

New variants of the same set (same camera, same layer conventions, layout.json updated):
7. genkan_night — S08b: night, the outside is deep blue (#34406B) through the door glass, a warm bulb (#FFC878) hanging from the ceiling in the hallway (above the step, between the cabinet and the door) lights the room; warm pools of light, deep blue-violet shadows.
8. genkan_door_view — reverse angle for S06c and S08b: camera in the hallway ~1.6 m behind the seat point, ~0.9 m high, looking at the sliding front door (door centered, slightly right of center), the step edge in the lower foreground, the 土間 between; the robot will stand in the foreground-left facing the door (from behind, ~650 px tall). Morning (S06c, the door will slide open: provide the two door panels as separate layers + the outside view behind them = bright golden spring light with blossoms, overexposed) and night (S08b: outside deep blue, a delivery person's navy sleeve and hand will come in through the opening — leave the door opening area clear). Give the door panels' slide axis in layout.json.

Re-render review/paint/genkan_morning_frame.png, a before/after crop pair of the wood, genkan_night_frame.png, genkan_door_view_morning.png (door closed and door open versions) and genkan_door_view_night.png. Time budget ~60 minutes. Same concise report.
