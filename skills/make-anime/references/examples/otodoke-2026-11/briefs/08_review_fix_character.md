# SendMessage to=<agent-id> desc= summary=ロボの直し（影色・マフラー・脚ほか）

Director review of review/robot/* — good work: on-model in the turntable, appealing face, expressions and overgrowth read well. Please do this revision pass (same files you own; re-render the same review images; keep determinism and speed).

Priority A (must):
1. Shadow color is too cold and grey (the cream head's shadow looks like grey metal and drains the appeal, see spring morning in lighting.png). Rule: shadow tone = base color in HSV with V×0.80, S×1.15 (at least +0.05), hue rotated 10–15° toward blue-violet; then apply the light's shadow tint only as a gentle multiply. Cream should land near a soft lavender-beige (#C4B4BE-ish), mint near #6FA7A0, scarf red near #A82A35. The second dark tone only in deep creases. Also make the face less half-in-shadow under a key light coming from the side-front (terminator about N·L < 0.05 for the head). Add review/robot/shadow_before_after.png.
2. Scarf redesign — it must read as a knitted scarf at a glance; the tail now reads like a red glove/sock and the wrap hides under the head. Visible thick wrap ring (~0.07 m tall) just under the head rim with thin darker vertical knit-rib lines; a small knot at the front-left; two flat tails from the knot (a longer ~0.30 m one hanging over the chest a bit to the side, a shorter ~0.18 m one); tail width ~0.09 m with a gentle S-curve; fringe of 7–9 thin tassel strands drawn as thin lines (not finger-like blocks). Add review/robot/scarf_closeup.png.
3. Legs read as navy trousers. Make them mechanical: short accordion/bellows tubes like the neck, warm dark grey #4E5866 with 4–5 ring lines, ending in rounded cream enamel boots #EFE7D2 with a thin dark sole line. Keep them short and stubby.
4. Remove the crescent "dent" mark on the forehead (it reads as an eyebrow).

Priority B (should):
5. Default 'stand': slight elbow bend (10–15°), arms a little away from the body, head tilt 3–5°, weight on one leg — no symmetric straight-arm stance.
6. Phone: add 'sit_hold_phone_up' (both mittens hold the phone at chest height, screen tilted ~35° toward the face so a front-low camera also sees it) and 'phone_on_lap' (phone lying screen-up on the thighs, hands resting beside it; for shot S05a where the bird pecks the phone). Screen corners in anchors as before.
7. Bird for close-ups (in S05a it is ~200 px): thinner varied lines (~1.3 px at 200 px), feathered wing shapes with 3–4 primary tips instead of blocks, clear white eye ring, olive-green back, yellow throat, greyish-white belly; fix the flap drawings. Hand-drawn, not sticker-like. Re-render bird.png at 2 sizes (200 px and 60 px).

Priority C (if time remains):
8. Motion presets for shot scripts (key poses + an interpolation helper meant for drawings on twos): rise_from_sit(t) with anticipation (lean forward, sink 2 cm), push up, 1.5 cm overshoot, settle; open_sliding_door(t, handle_world_point) (right arm reaches the handle and slides it along +X); receive_box(t) (both arms forward, take the box, pull it to the chest); lie_on_grass (on its back, arms spread, head tilted); run(phase) (8-drawing small hopping run, readable from the back). Add review/robot/motion_keys.png (key poses side by side).

Return within ~60 minutes with the same kind of concise report (what changed, file list, remaining weak points).
