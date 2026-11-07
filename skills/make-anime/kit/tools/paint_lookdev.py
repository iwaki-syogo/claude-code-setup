"""paint_lookdev.py - renders the background look-dev review outputs.

Usage:  .venv/bin/python tools/paint_lookdev.py genkan|town|petals|all
Outputs: review/paint/*.png, review/paint/petals_test.mp4, cache/bg/<name>/

Scene modules (importable by shot scripts after sys.path.insert(0, <P>/tools)):
  bg_genkan.build()                     paints + caches cache/bg/genkan_morning/ (~6-10 s)
  bg_genkan.compose(L, sun_mask=None, shafts_amt=0.22, window='window_spring'|RGBA, glass=None)
  bg_genkan.sun_mask_for(sun_dir) -> (sun_mask, shafts)   ~0.3 s, for moving sun patches (S04)
  bg_genkan.window_view_for('spring'|'summer'|'autumn'|'winter') -> RGBA window layer (~0.1 s)
  bg_genkan.make_camera()               the S03 camera (paint.Camera) for placing 3-D props
  bg_town.build()                       paints + caches cache/bg/town_spring/ (~16 s)
  bg_town.render_view(L, layout, t)     S01 push-in with parallax, t in 0..1 (~0.1 s) -> RGB 1920x1080
"""
from __future__ import annotations

import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
from lib import core, paint, fx  # noqa: E402

REV = os.path.join(ROOT, "review", "paint")


def compose_genkan(L, **kw):
    """Kept for compatibility: see bg_genkan.compose()."""
    import bg_genkan
    return bg_genkan.compose(L, **kw)


def do_genkan():
    import bg_genkan
    t = time.time()
    res = bg_genkan.build_all()
    t_bg = time.time() - t
    x, y, w, h = bg_genkan.CROP
    def L_(name):
        L, lo = res[name]
        return dict(L, layout=lo)
    # --- S03 morning
    L = L_("genkan_morning")
    full = bg_genkan.compose(L)
    core.save_image(os.path.join(REV, "genkan_morning_full.png"), full)
    t = time.time()
    frame = full[y:y + h, x:x + w].copy()
    shaft = L["shafts"][y:y + h, x:x + w] + L["sun_mask"][y:y + h, x:x + w] * 0.3
    fx.Dust("genkan_dust", 260, (0, 0, w, h)).draw(frame, 0, light_mask=np.clip(shaft * 2.2, 0, 1), strength=0.7)
    fin = fx.finish(frame, "spring_morning", 0)
    t_fin = time.time() - t
    core.save_image(os.path.join(REV, "genkan_morning_frame.png"), fin)
    before = os.path.join(os.environ.get("LOOKDEV_SCRATCH", REV), "wood_before.png")
    if os.path.exists(before):
        b_ = core.load_image(before)
        a_ = fin[280:1080, 0:1150]
        core.save_image(os.path.join(REV, "genkan_wood_before_after.png"),
                        core.contact_sheet([b_, a_], cols=2, thumb_w=1150, labels=["before", "after"]))
    seas = []
    for season in ("spring", "summer", "autumn", "winter"):
        im = bg_genkan.compose(L, window=bg_genkan.window_view_for(season))[y:y + h, x:x + w]
        seas.append(fx.finish(im, "spring_morning", 0)[0:540, 0:960])
    core.save_image(os.path.join(REV, "genkan_seasons_test.png"),
                    core.contact_sheet(seas, cols=2, thumb_w=960, labels=["spring", "summer", "autumn", "winter"]))
    # --- S03 night
    L = L_("genkan_night")
    core.save_image(os.path.join(REV, "genkan_night_frame.png"),
                    fx.finish(bg_genkan.compose(L)[y:y + h, x:x + w], "red_night", 0))
    # --- door view: morning closed / open, night (open = the opening left clear for the sleeve/hand)
    L = L_("genkan_door_view_morning")
    core.save_image(os.path.join(REV, "genkan_door_view_morning.png"),
                    fx.finish(bg_genkan.compose(L, door_open=0.0)[y:y + h, x:x + w], "spring_morning", 0))
    core.save_image(os.path.join(REV, "genkan_door_view_morning_open.png"),
                    fx.finish(bg_genkan.compose(L, door_open=1.0, sun_mask=L["sun_mask_open"], shafts=L["shafts_open"],
                                                shafts_amt=0.3)[y:y + h, x:x + w], "awaken_gold", 0))
    L = L_("genkan_door_view_night")
    core.save_image(os.path.join(REV, "genkan_door_view_night.png"),
                    fx.finish(bg_genkan.compose(L, door_open=1.0)[y:y + h, x:x + w], "red_night", 0))
    core.save_image(os.path.join(REV, "genkan_door_view_night_closed.png"),
                    fx.finish(bg_genkan.compose(L, door_open=0.0)[y:y + h, x:x + w], "red_night", 0))
    lo = res["genkan_morning"][1]
    print(f"genkan: 4 sets painted in {t_bg:.1f}s, S03 finish frame {t_fin:.2f}s")
    print("seat", lo["seat_point_s03"], "step", lo["step_edge_line_s03"], "light", lo["light_dir_image"])


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("genkan", "all"):
        do_genkan()
    if what in ("town", "all"):
        import bg_town
        bg_town.lookdev(REV)
    if what in ("petals", "all"):
        import bg_town
        bg_town.petals_test(REV)
