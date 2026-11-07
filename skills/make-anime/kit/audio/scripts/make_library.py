"""Render the synthesized SFX library (audio/sfx/) and the per-shot ambience beds (audio/amb/).

usage: .venv/bin/python audio/scripts/make_library.py [--sfx] [--amb]   (no flag = both)

Normalisation (documented in audio/sfx/README.md and audio/amb/README.md):
  one-shots: sample peak -3.0 dBFS     loops / beds: integrated loudness -23.0 LUFS (BS.1770, as stored)
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(P, "tools"))
import sfx_synth as S  # noqa: E402
from audio_common import write_wav  # noqa: E402

SFX_DIR = os.path.join(P, "audio", "sfx")
AMB_DIR = os.path.join(P, "audio", "amb")
SR = S.SR
ONESHOT_PEAK = -3.0
# transient ("hit") times the mixer aligns impact frames to; others: envelope maximum within the first 0.6 s
HIT_OVERRIDE = {"intercom_pinpon": 0.0, "door_slide_slam": 0.415, "door_slide_fast": 0.167, "box_handover": 0.36, "box_squeeze": 0.166,
                "power_up_fast": 0.267, "robot_power_up": 1.65, "mailbox_open": 0.47, "wing_flutter": 0.03, "flock_takeoff": 0.0,
                "debris_fall": 0.0, "paper_bag_rustle": 0.0, "eyelid_shutter_1": 0.001, "eyelid_shutter_2": 0.001,
                "rail_clack_front": 0.004, "rail_clack_rear": 0.004}
LOOP_LUFS = -23.0

SHOTS = [("S01", 0.0, 5.0), ("S02a", 5.0, 8.5), ("S02b", 8.5, 11.0), ("S03", 11.0, 16.0), ("S04", 16.0, 27.0),
         ("S05a", 27.0, 31.0), ("S05b", 31.0, 35.0), ("S06a", 35.0, 37.0), ("S06b", 37.0, 41.5), ("S06c", 41.5, 44.0),
         ("S07a", 44.0, 48.5), ("S07b", 48.5, 52.5), ("S07c", 52.5, 55.5), ("S07d", 55.5, 60.0), ("S08a", 60.0, 63.5),
         ("S08b", 63.5, 68.0), ("S08c", 68.0, 71.0), ("S09", 71.0, 80.0)]


def norm_oneshot(x):
    return S.peak_norm(x, ONESHOT_PEAK)


def norm_loop(x):
    g = LOOP_LUFS - S.lufs_integrated(x)
    y = x * 10 ** (g / 20)
    pk = np.abs(y).max()
    if pk > 10 ** (-1.0 / 20):      # keep sample peaks under -1 dBFS (rare for beds)
        y *= 10 ** (-1.0 / 20) / pk
    return y


def loop(gen, dur, xf=1.0):
    return S.loop_seamless(gen(dur + xf), xf)


# ----------------------------------------------------------------------------- SFX table
def sfx_table():
    T = []  # (name, kind, fn, use)
    for v, lab in enumerate("abc"):
        T.append((f"clock_tick_{lab}", "oneshot", lambda v=v: S.clock_tick(v, False), "S03/S04 置き時計の「チク」（3 種を順に回す）"))
        T.append((f"clock_tock_{lab}", "oneshot", lambda v=v: S.clock_tick(v, True), "S03/S04 置き時計の「タク」（約 9 % 低い）"))
    T.append(("clock_ticks_accel_11s", "oneshot", lambda: S.clock_accel()[0], "S04 時間経過: 間隔 1.0 s → 0.12 s に指数的に縮む 11.0 s の列"))
    for k in range(4):
        T.append((f"songbird_{k + 1}", "oneshot", lambda k=k: S.songbird_phrase(200 + k), "S01/S03/S04 春の小鳥のさえずり（スズメ・シジュウカラ風の FM 要素）"))
    for k in range(4):
        T.append((f"mejiro_call_{k + 1}", "oneshot", lambda k=k: S.mejiro_call(k), "S05a/S06b/S07d/S08c/S09 メジロの地鳴き「チィ」1〜3 回"))
    for k in range(2):
        T.append((f"mejiro_warble_{k + 1}", "oneshot", lambda k=k: S.mejiro_warble(0.9, 310 + k), "S05a/S09 メジロのさえずり（速い高音の連なり）"))
    for k in range(2):
        T.append((f"swallow_twitter_{k + 1}", "oneshot", lambda k=k: S.swallow_twitter(400 + k), "S01 ツバメのさえずり（最後に乾いたジュルル）"))
    T.append(("swallow_flyby", "oneshot", lambda: S.flyby(S.swallow_twitter(402), -0.9, 0.9, 0.03), "S01 ツバメが左→右へ横切る（ドップラー＋定パワーのパン）"))
    for k in range(2):
        T.append((f"crow_far_{k + 1}", "oneshot", lambda k=k: S.crow_caw(500 + k, 2 + k), "S02a/S08a 遠くのカラス（使う時は far 残響をかけ小さく）"))
    for k in range(4):
        T.append((f"robot_step_stone_{k + 1}", "oneshot", lambda k=k: S.metal_footstep(k, "stone"), "S02a/S08a ロボの足音（小さな金属の足・石）"))
    for k in range(3):
        T.append((f"robot_step_wood_{k + 1}", "oneshot", lambda k=k: S.metal_footstep(k, "wood"), "S06b/S08b ロボの足音（木の上がり框・床）"))
    for k in range(4):
        T.append((f"robot_run_stone_{k + 1}", "oneshot", lambda k=k: S.run_step(k), "S07a 石段を駆け下りる足音（かかと＋つま先＋こすれ）"))
    for k in range(2):
        T.append((f"eyelid_shutter_{k + 1}", "oneshot", lambda k=k: S.eyelid_shutter(k), "まばたき（目のランプのシャッター）。キューの blinks 用・ごく小さく"))
    T.append(("paper_bag_rustle", "oneshot", lambda: S.paper_bag_rustle(3.5, np.arange(0.1, 3.5, 0.5)), "S02a 買い物袋のがさがさ（0.5 s ごとの歩みに同期した 3.5 s）"))
    for k in range(2):
        T.append((f"paper_bag_short_{k + 1}", "oneshot", lambda k=k: S.paper_bag_rustle(0.5, [0.05], 810 + k), "S02a/S02b 袋の短いがさっ"))
    T.append(("mailbox_open", "oneshot", lambda: S.mailbox_open(), "S02a 郵便受けのふた: きしみ 0.5 s → 0.47 s で軽い金属の当たり"))
    T.append(("mailbox_clank", "oneshot", lambda: S.sheet_metal_clank(1, 0.8), "S02b 郵便受けのふたが閉じる軽い金属音"))
    T.append(("paper_slip", "oneshot", lambda: S.paper_slip(), "S02b 不在票を引き抜く紙の音"))
    T.append(("robot_beep_sad", "oneshot", lambda: S.sad_beep(), "S02b しょんぼり: E6→C6→A5（最後が 2 半音下がる）"))
    for k in range(3):
        T.append((f"peck_glass_{k + 1}", "oneshot", lambda k=k: S.peck_glass(k), "S05a 小鳥がスマホの画面をつつく 1 回"))
    T.append(("peck_glass_seq", "oneshot", lambda: S.peck_sequence(), "S05a つつく 3 回（0 / 0.16 / 0.31 s）"))
    T.append(("screen_wake", "oneshot", lambda: S.screen_wake(), "S05a 画面が点く柔らかい 1 音（E5、通知の旋律ではない）"))
    T.append(("robot_power_up", "oneshot", lambda: S.power_up(), "S06a 起動: うなり 40→110 Hz とモーターの上がる音、1.65 s でリレーのカチッ"))
    for k, (a, b) in enumerate([(170, 260), (210, 330), (140, 200)]):
        T.append((f"servo_whirr_{k + 1}", "oneshot", lambda a=a, b=b, k=k: S.servo_whirr(0.5 + 0.15 * k, a, b, 1400 + k), "S06b/S08b サーボのうなり（関節の動き）"))
    for k, pch in enumerate([1.0, 0.85, 1.15]):
        T.append((f"joint_creak_{k + 1}", "oneshot", lambda pch=pch, k=k: S.joint_creak(0.8, 1500 + k, pch), "S06b 古い関節のきしみ"))
    T.append(("debris_fall", "oneshot", lambda: S.debris_fall(), "S06b 苔・土・葉・ほこりが体から落ちる 2.6 s"))
    T.append(("wing_flutter", "oneshot", lambda: S.wing_beats(10, 14.0, 1700), "S05a/S07d/S08c 小鳥 1 羽の羽ばたき"))
    T.append(("flock_takeoff", "oneshot", lambda: S.flock_takeoff(), "S06b 小鳥たちが一斉に舞い上がる（7 羽、左右に散る）"))
    T.append(("door_slide_slam", "oneshot", lambda: S.sliding_door("slam", 1800), "S06c 引き戸を勢いよく開ける「ガラッ」（戸車＋型板ガラスの揺れ＋止まりの木の当たり）"))
    T.append(("door_slide_gentle", "oneshot", lambda: S.sliding_door("gentle", 1810), "S08a/S08b 引き戸を普通に開け閉め"))
    T.append(("wind_gust_synth", "oneshot", lambda: S.wind_gust(2.2, 1900), "S06c 吹き込む風（300→2000 Hz に上がる帯域ノイズ）。whoosh-cinematic と重ねてもよい"))
    for k in range(3):
        T.append((f"box_set_down_{k + 1}", "oneshot", lambda k=k: S.box_set_down(k, 1.0 - 0.1 * k), "S07c 段ボール箱を石の上に置く「ぼすっ」"))
    T.append(("intercom_pinpon", "oneshot", lambda: S.intercom(), "S08b 呼び鈴「ピンポーン」E6→C6（0.55 s 差）"))
    T.append(("box_handover", "oneshot", lambda: S.box_handover(), "S08b 箱を手渡す（こすれ＋ミトンでつかむ＋中身が少し動く）"))
    T.append(("robot_beep_happy", "oneshot", lambda: S.happy_beep(), "S08c うれしい「ピロリ♪」C6 E6 G6 C7"))
    for k in range(3):
        T.append((f"furin_{k + 1}", "oneshot", lambda k=k: S.furin(k), "S09 縁側の風鈴（2〜4 回打つ）"))
    for k in range(3):
        T.append((f"minmin_{k + 1}", "oneshot", lambda k=k: S.minmin_phrase(2400 + k, 4.5 + 0.5 * k), "S04 夏/S07a/S07d ミンミンゼミ風の 1 フレーズ"))
    for k in range(2):
        T.append((f"higurashi_{k + 1}", "oneshot", lambda k=k: S.higurashi(2600 + k, 5.5), "S08a ヒグラシ風「カナカナ」"))
    T.append(("school_chime_far_4note", "oneshot", lambda: S.westminster_far(1), "S03 遠くの学校のチャイム（前半 4 音のみ）、遠い残響込み・ステレオ"))
    T.append(("school_chime_far_8note", "oneshot", lambda: S.westminster_far(2), "（予備）8 音版"))
    # cue-fitted recipes rendered at their default sizes (the mixer re-synthesises span-fitted ones per cue)
    U = S.unit
    for k in range(2):
        T.append((f"chick_peeps_{k + 1}", "oneshot", lambda k=k: S.chick_peeps(3 + k, 3300 + k), "S04/S05a/S06a ひなの小さく高い声（6.8-8.2 kHz、25-40 ms）"))
    for k in range(3):
        T.append((f"wing_beat_{k + 1}", "oneshot", lambda k=k: U(S.wing_beat(3400 + k)), "S05a/S08c 羽ばたき 1 回（キューの flaps の 1 コマずつ）"))
    for k in range(2):
        T.append((f"tiny_feet_{k + 1}", "oneshot", lambda k=k: U(S.tiny_feet(3500 + k)), "S05a/S08c 小鳥が降り立つ小さな足"))
        T.append((f"lamp_flicker_{k + 1}", "oneshot", lambda k=k: U(S.lamp_flicker(3600 + k)), "S05a/S06a 目のランプのちらつき（小さなカチッ＋ジッ）"))
        T.append((f"antenna_boing_{k + 1}", "oneshot", lambda k=k: U(S.antenna_boing(3700 + k)), "S06a/S08c アンテナのばね（低く短い、やわらかい機械の「びよん」。漫画っぽい揺れなし）"))
        T.append((f"mitten_touch_{k + 1}", "oneshot", lambda k=k: U(S.mitten_touch(4200 + k)), "S06c/S08b ミトンが戸の取っ手に触れる"))
        T.append((f"cloth_rustle_{k + 1}", "oneshot", lambda k=k: U(S.cloth_rustle(0.35, 4400 + k)), "S08b 配達員の袖のこすれ"))
    T.append(("hop_thump_wood", "oneshot", lambda: U(S.hop_thump(4300, "wood")), "S08b/S08c 体重が床に乗る柔らかい当たり（木）"))
    T.append(("hop_thump_stone", "oneshot", lambda: U(S.hop_thump(4310, "stone")), "S08b 体重が土間に乗る柔らかい当たり（石）"))
    T.append(("body_shiver", "oneshot", lambda: U(S.body_shiver(0.12, 3800)), "S06a 起動の震え（ホーローの小さなかたかた）"))
    T.append(("dust_rustle", "oneshot", lambda: U(S.dust_rustle(0.5, 3900)), "S06a ほこりと苔くずが舞う軽い音"))
    T.append(("page_whoosh_soft", "oneshot", lambda: U(S.page_whoosh(0.27, 4000)), "S05b 画面が切り替わるごく弱い空気の音（チャイムではない）"))
    T.append(("screen_hum", "oneshot", lambda: U(S.screen_hum(1.6, 4100)), "S05a 画面の光のかすかなうなり"))
    T.append(("box_shift", "oneshot", lambda: U(S.box_shift(4500)), "S08b 差し出された箱が手の中でたわむ"))
    T.append(("box_squeeze", "oneshot", lambda: U(S.box_squeeze(4600)), "S08c 箱を抱きしめる（段ボールのたわみ→ぎゅっ）"))
    T.append(("rail_clack_front", "oneshot", lambda: U(S.rail_clack(4700, False)), "S07b レールの継ぎ目（前の台車）"))
    T.append(("rail_clack_rear", "oneshot", lambda: U(S.rail_clack(4710, True)), "S07b レールの継ぎ目（後ろの台車、0.16 s 後・低め）"))
    T.append(("door_slide_fast", "oneshot", lambda: U(S.sliding_door_fast(0.167, 1850)), "S06c 5 コマで開け放つ戸: 速いすべり→f33 で木の強い当たり＋ガラス/木の短い揺れ（当たりは 0.167 s）"))
    T.append(("power_up_fast", "oneshot", lambda: U(S.power_up_fit(0.2, 0.6, 0.067, 1310)), "S06a 絵の速さの起動音（f20 から上がり f26 で頂点とリレー）"))
    # loops (seamless)
    T.append(("wind_soft_loop", "loop", lambda: loop(lambda d: S.wind_bed(d, 4000, 200, 900, 0.15), 20.0), "S01/S02/S07c やわらかい風（中心と音量が 0.1-0.3 Hz で揺れる）"))
    T.append(("winter_wind_loop", "loop", lambda: loop(lambda d: S.wind_bed(d, 4100, 400, 2500, 0.2, whistle=True), 20.0), "S04 冬: 高めの風＋細い口笛成分"))
    T.append(("grass_wind_loop", "loop", lambda: loop(lambda d: S.wind_bed(d, 4200, 150, 700, 0.18, leaves=0.9), 20.0), "S07d 夏の草原: 風＋草のそよぎ（2-8 kHz）"))
    T.append(("rain_roof_loop", "loop", lambda: loop(lambda d: S.rain_roof(d, 3100, False), 20.0), "S04 夏の雨（屋根: 低いざーっ＋雨粒＋雨どいのしずく）"))
    T.append(("rain_window_loop", "loop", lambda: loop(lambda d: S.rain_roof(d, 3150, True), 20.0), "S04 夏の雨（窓ガラスに当たる明るい粒）"))
    T.append(("aburazemi_loop", "loop", lambda: loop(lambda d: S.aburazemi_chorus(d, 2500, 6), 16.0), "S04 夏/S07a/S07d アブラゼミ風の「ジー」の合唱"))
    T.append(("suzumushi_loop", "loop", lambda: loop(lambda d: S.pan(S.suzumushi(2700, d, 4450), -0.4) + S.pan(S.suzumushi(2710, d, 4620), 0.5) * 0.7
                                                     + S.pan(S.suzumushi(2720, d, 4300), 0.1) * 0.5, 16.0), "S04 秋/S09 スズムシ「リーン」3 匹"))
    T.append(("evening_insects_loop", "loop", lambda: loop(lambda d: S.pan(S.korogi(2800, d, 4700), -0.5) + S.pan(S.korogi(2810, d, 4500), 0.6) * 0.8
                                                           + S.pan(S.suzumushi(2730, d, 4400), 0.2) * 0.6, 16.0), "S08b/S08c/S09 夜の虫（コオロギ 2＋スズムシ 1）"))
    T.append(("train_interior_loop", "loop", lambda: loop(lambda d: S.train_interior(d, 2900), 12.0), "S07b 電車の中: 継ぎ目の「がたん・ごとん」約 1.05 s ごと＋走行音"))
    T.append(("sea_waves_loop", "loop", lambda: loop(lambda d: S.sea_waves(d, 3000, 7.0, True), 24.0), "S07a/S09 遠い波（6-8 s ごとのうねりと泡）"))
    T.append(("room_tone_loop", "loop", lambda: loop(lambda d: S.room_tone(d, 4300), 20.0), "S03-S06b/S08b/S08c 静かな家の中の空気"))
    T.append(("town_far_loop", "loop", lambda: loop(lambda d: S.town_far(d, 4400), 20.0), "S01/S02/S07c/S09 遠い町のうなり（150 Hz 以下）"))
    return T


# ----------------------------------------------------------------------------- ambience beds
def muffle(x, fc=2200, gain=0.5):
    return S.lp(x, fc, 2) * gain


def birds_far(dur, n, seed, lp_hz=None, gain=(0.3, 1.0), win=None):
    gens = [lambda k, s=seed: S.songbird_phrase(s + k)]
    return S.scatter_calls(dur, gens[0], n, seed, 0.85, 45.0, lp_hz, gain, 2, win)


def location_beds():
    """Each returns (start_s, end_s, stereo array covering [start-1, end+1]) for a continuous location."""
    L = {}
    M = 1.0

    def span(a, b):
        return (b - a) + 2 * M

    # S01 town, spring morning (0-5): wind + far songbirds + town hum + far sea
    d = span(0.0, 5.0)
    bed = (S.wind_bed(d, 5000, 200, 900, 0.2) * 1.0 + birds_far(d, 9, 5100) * 0.08
           + S.town_far(d, 5200) * 0.35 + S.sea_waves(d, 5300, 6.5, True) * 0.25)
    L["town_spring_morning"] = (0.0, 5.0, bed)
    # S02 house exterior, evening (5-11): soft wind, town, sparse far birds
    d = span(5.0, 11.0)
    bed = S.wind_bed(d, 5400, 180, 700, 0.12) * 0.8 + S.town_far(d, 5500) * 0.45 + birds_far(d, 3, 5600, 3000) * 0.05
    L["house_ext_evening"] = (5.0, 11.0, bed)
    # S03 genkan inside, spring morning (11-16): room tone + muffled birds through the door glass
    d = span(11.0, 16.0)
    out_b = muffle(birds_far(d, 6, 5700), 2800, 0.9)
    bed = S.room_tone(d, 5800) * 1.0 + S.reverb(out_b, "genkan", 0.25) * 0.10
    L["genkan_spring"] = (11.0, 16.0, bed)
    # S05a-S06b genkan inside, spring again (27-41.5)
    d = span(27.0, 41.5)
    out_b = muffle(birds_far(d, 12, 5900), 2600, 0.9)
    bed = S.room_tone(d, 6000) * 1.0 + S.reverb(out_b, "genkan", 0.25) * 0.08
    L["genkan_spring_late"] = (27.0, 41.5, bed)
    # S06c door flood (41.5-44): bright outside air rushing in (summer) - the mixer fades it in at the door
    d = span(41.5, 44.0)
    bed = (S.wind_bed(d, 6100, 300, 1600, 0.4, strength=1.2) * 1.0 + S.aburazemi_chorus(d, 6150, 4) * 0.05
           + birds_far(d, 3, 6200) * 0.06)
    L["door_flood"] = (41.5, 44.0, bed)
    # S07a summer stone steps (44-48.5): cicadas (abura chorus + 2 minmin), wind, far sea
    d = span(44.0, 48.5)
    cic = S.aburazemi_chorus(d, 6300, 7) * 0.18
    mm = S.silence(d, 2)
    S.place(mm, S.pan(S.minmin_phrase(6310, 5.0), -0.5), 0.3, 0.35)
    S.place(mm, S.pan(S.minmin_phrase(6320, 4.5), 0.6), 1.9, 0.25)
    bed = cic + S.reverb(mm, "street", 0.2) + S.wind_bed(d, 6330, 200, 1000, 0.25) * 0.5 + S.sea_waves(d, 6340, 6.0, True) * 0.3
    L["steps_summer"] = (44.0, 48.5, bed)
    # S07b train (48.5-52.5)
    d = span(48.5, 52.5)
    L["train"] = (48.5, 52.5, S.train_interior(d, 6400, with_joints=False))   # clacks are laid on the picture's jolts by the mixer
    # S07c house exterior, noon (52.5-55.5): far birds, faint wind, town, far cicadas
    d = span(52.5, 55.5)
    bed = (S.wind_bed(d, 6500, 200, 800, 0.1) * 0.6 + S.town_far(d, 6510) * 0.4 + birds_far(d, 3, 6520, 3500) * 0.05
           + S.lp(S.aburazemi_chorus(d, 6530, 3), 5000, 2) * 0.05)
    L["house_ext_noon"] = (52.5, 55.5, bed)
    # S07d meadow (55.5-60): grass wind, far cicadas, a far minmin
    d = span(55.5, 60.0)
    mm = S.silence(d, 2)
    S.place(mm, S.pan(S.distance(S.minmin_phrase(6610, 5.0), 60), 0.7), 0.8, 0.12)
    bed = (S.wind_bed(d, 6600, 150, 700, 0.18, leaves=0.9) * 1.0 + S.lp(S.aburazemi_chorus(d, 6620, 4), 6000, 2) * 0.07
           + S.reverb(mm, "far", 0.3) + birds_far(d, 2, 6630) * 0.04)
    L["meadow_summer"] = (55.5, 60.0, bed)
    # S08a house exterior, sunset (60-63.5): higurashi far + soft wind + town
    d = span(60.0, 63.5)
    hg = S.silence(d, 2)
    S.place(hg, S.pan(S.distance(S.higurashi(6710, 5.0), 50), -0.4), 0.4, 0.5)
    S.place(hg, S.pan(S.distance(S.higurashi(6720, 4.5), 70), 0.55), 1.6, 0.3)
    bed = S.reverb(hg, "far", 0.35) + S.wind_bed(d, 6700, 180, 700, 0.1) * 0.5 + S.town_far(d, 6730) * 0.4
    L["house_ext_sunset"] = (60.0, 63.5, bed)
    # S08b-S08c genkan inside, night (63.5-71): room tone + lamp hum + muffled night insects
    d = span(63.5, 71.0)
    ins = S.pan(S.korogi(6800, d, 4700), -0.5) + S.pan(S.suzumushi(6810, d, 4450), 0.5) * 0.8
    bed = S.room_tone(d, 6820, 1.0, hum=True) + S.reverb(muffle(ins, 3000, 1.0), "genkan", 0.3) * 0.05
    L["genkan_night"] = (63.5, 71.0, bed)
    # night outside (for the open door in S08b): unmuffled insects + faint night air
    ins2 = S.pan(S.korogi(6830, d, 4700), -0.6) + S.pan(S.suzumushi(6840, d, 4450), 0.4) * 0.8 + S.pan(S.korogi(6850, d, 4500), 0.7) * 0.6
    L["night_outside"] = (63.5, 71.0, ins2 * 0.12 + S.wind_bed(d, 6860, 150, 500, 0.08) * 0.3)
    # S09 veranda dusk (71-80): far waves, evening insects, town, soft wind
    d = span(71.0, 80.0)
    ins = S.pan(S.suzumushi(6900, d, 4450), -0.5) + S.pan(S.korogi(6910, d, 4650), 0.6) * 0.7 + S.pan(S.suzumushi(6920, d, 4300), 0.2) * 0.5
    bed = (S.sea_waves(d, 6930, 7.5, True) * 0.5 + S.reverb(ins, "veranda", 0.2) * 0.07 + S.town_far(d, 6940) * 0.35
           + S.wind_bed(d, 6950, 180, 700, 0.08) * 0.3)
    L["veranda_dusk"] = (71.0, 80.0, bed)
    return L


def s04_layers():
    """S04 (16-27) layers, each covering film 15-28 s; the mixer opens each one only where the picture has it
    (renders/S04_cues.json seasons / sound_hints): birds = spring, rain + cicadas = summer, crickets = autumn,
    wind = winter. Heard from inside the entryway: muffled and with the genkan room."""
    d = 13.0
    out = {}
    out["S04_room"] = S.room_tone(d, 7000)
    out["S04_birds"] = S.reverb(muffle(birds_far(d, 16, 7010), 2800, 1.0), "genkan", 0.25)
    out["S04_rain"] = S.rain_roof(d, 7020, False) * 0.8 + S.rain_roof(d, 7030, True) * 0.35
    # rain on the door glass, close by (renders/S04_cues.json rain_on_glass): its own layer, laid under the rain layer
    out["S04_glass"] = S.reverb(S.rain_roof(d, 7035, True), "genkan", 0.12)
    out["S04_cicadas"] = S.reverb(S.lp(S.aburazemi_chorus(d, 7040, 5), 3500, 2), "genkan", 0.2)
    ins = S.pan(S.suzumushi(7050, d, 4450), -0.4) + S.pan(S.korogi(7060, d, 4600), 0.5) * 0.8
    out["S04_insects"] = S.reverb(muffle(ins, 3200, 1.0), "genkan", 0.25)
    out["S04_winter"] = muffle(S.wind_bed(d, 7080, 400, 2500, 0.25, whistle=True), 2500, 1.0)
    return out


# Default season times inside S04 (film seconds), used when renders/S04_cues.json gives none.
S04_SEASONS_DEFAULT = [("spring", 16.0), ("summer", 17.8), ("autumn", 20.6), ("winter", 23.2), ("spring", 25.6)]


def main():
    args = set(sys.argv[1:]) or {"--sfx", "--amb"}
    meta = {}
    if "--sfx" in args:
        os.makedirs(SFX_DIR, exist_ok=True)
        rows = []
        for name, kind, fn, use in sfx_table():
            x = fn()
            x = norm_oneshot(x) if kind == "oneshot" else norm_loop(x)
            path = os.path.join(SFX_DIR, name + ".wav")
            write_wav(path, x)
            ch = 1 if x.ndim == 1 else 2
            env = np.convolve(np.abs(x if x.ndim == 1 else x.mean(1)), np.ones(96) / 96, "same")
            hit = HIT_OVERRIDE.get(name, round(float(np.argmax(env[:int(0.6 * SR)]) / SR), 4))
            row = {"file": name + ".wav", "kind": kind, "channels": ch, "seconds": round(len(x) / SR, 3), "hit_s": hit,
                   "peak_dbfs": round(float(20 * np.log10(np.abs(x).max())), 2),
                   "lufs_i": round(S.lufs_integrated(x), 1), "lufs_m_max": round(S.lufs_momentary_max(x), 1), "use": use}
            rows.append(row)
            print(f"  sfx {name:28s} {kind:7s} {ch}ch {row['seconds']:6.2f}s pk {row['peak_dbfs']:6.1f}  I {row['lufs_i']:6.1f}  Mmax {row['lufs_m_max']:6.1f}")
        meta["sfx"] = rows
        with open(os.path.join(SFX_DIR, "index.json"), "w") as f:
            json.dump(rows, f, indent=1, ensure_ascii=False)
        write_sfx_readme(rows)
    if "--amb" in args:
        os.makedirs(AMB_DIR, exist_ok=True)
        for old in os.listdir(AMB_DIR):          # regenerate everything (removes renamed S04 layers)
            if old.endswith(".wav"):
                os.remove(os.path.join(AMB_DIR, old))
        rows = []
        L = location_beds()
        loc_of = {"S01": "town_spring_morning", "S02a": "house_ext_evening", "S02b": "house_ext_evening", "S03": "genkan_spring",
                  "S05a": "genkan_spring_late", "S05b": "genkan_spring_late", "S06a": "genkan_spring_late", "S06b": "genkan_spring_late",
                  "S06c": "door_flood", "S07a": "steps_summer", "S07b": "train", "S07c": "house_ext_noon", "S07d": "meadow_summer",
                  "S08a": "house_ext_sunset", "S08b": "genkan_night", "S08c": "genkan_night", "S09": "veranda_dusk"}
        # normalise each location once (so shots of one location keep the same level), then slice per shot
        locn = {k: (a, b, norm_loop(x)) for k, (a, b, x) in L.items()}
        for sid, a, b in SHOTS:
            if sid == "S04":
                continue
            la, lb, x = locn[loc_of[sid]]
            n0 = int(round((a - 1.0 - (la - 1.0)) * SR))
            n1 = int(round((b + 1.0 - (la - 1.0)) * SR))
            seg = x[max(n0, 0):n1]
            write_wav(os.path.join(AMB_DIR, f"{sid}.wav"), seg)
            rows.append({"file": f"{sid}.wav", "location": loc_of[sid], "covers_film_s": [round(a - 1.0, 2), round(b + 1.0, 2)],
                         "seconds": round(len(seg) / SR, 3), "lufs_i": round(S.lufs_integrated(seg), 1)})
        write_wav(os.path.join(AMB_DIR, "night_outside.wav"), locn["night_outside"][2])
        rows.append({"file": "night_outside.wav", "location": "night_outside (door open in S08b)", "covers_film_s": [62.5, 72.0],
                     "seconds": round(len(locn["night_outside"][2]) / SR, 3), "lufs_i": round(S.lufs_integrated(locn["night_outside"][2]), 1)})
        lay = s04_layers()
        for k, x in lay.items():
            y = norm_loop(x)
            write_wav(os.path.join(AMB_DIR, f"{k}.wav"), y)
            rows.append({"file": f"{k}.wav", "location": "S04 season layer", "covers_film_s": [15.0, 28.0], "seconds": round(len(y) / SR, 3),
                         "lufs_i": round(S.lufs_integrated(y), 1)})
        comp = s04_default_composite({k: norm_loop(v) for k, v in lay.items()})   # reference only
        write_wav(os.path.join(AMB_DIR, "S04.wav"), comp)
        rows.append({"file": "S04.wav", "location": "S04 composite with default season times", "covers_film_s": [15.0, 28.0],
                     "seconds": round(len(comp) / SR, 3), "lufs_i": round(S.lufs_integrated(comp), 1)})
        for r in rows:
            print("  amb", r)
        with open(os.path.join(AMB_DIR, "index.json"), "w") as f:
            json.dump(rows, f, indent=1, ensure_ascii=False)
        write_amb_readme(rows)


# S04.wav is only a reference: the mixer composes the layers itself from the picture's cue times.
S04_LAYER_DB = {"birds": -6.0, "rain": 0.0, "glass": -7.0, "cicadas": -3.0, "insects": -4.0, "winter": -5.0}
S04_REF_WINDOWS = {"birds": [(16.0, 18.67), (26.0, 28.0)], "rain": [(18.67, 21.33)], "glass": [(18.67, 21.33)], "cicadas": [(19.17, 21.0)],
                   "insects": [(21.33, 24.0)], "winter": [(24.0, 26.0)]}


def s04_default_composite(lay, xfade=0.33):
    n = len(lay["S04_room"])
    t = np.arange(n) / SR + 15.0
    out = lay["S04_room"] * 10 ** (-4.0 / 20)
    for name, wins in S04_REF_WINDOWS.items():
        g = np.zeros(n)
        for a, b in wins:
            g = np.maximum(g, np.clip((t - (a - xfade / 2)) / xfade, 0, 1) * np.clip(((b + xfade / 2) - t) / xfade, 0, 1))
        out = out + lay[f"S04_{name}"] * (np.sin(np.pi / 2 * g) * 10 ** (S04_LAYER_DB[name] / 20))[:, None]
    return out


def write_sfx_readme(rows):
    lines = ["# 効果音ライブラリ（すべてコードで合成。`tools/sfx_synth.py`）", "",
             "作り直し: `./.venv/bin/python audio/scripts/make_library.py --sfx`（乱数の種は固定。同じ入力なら同じ音）", "",
             "- 48 kHz・24-bit WAV。単発（oneshot）はサンプルピーク −3.0 dBFS にそろえた。ループ（loop）は BS.1770 の統合ラウドネス −23.0 LUFS にそろえた（ファイルのまま測った値。モノは 1 チャンネルとして測る）。",
             "- 残響はほぼ無し（乾いた音）。場所の残響はミックス側（`tools/mix_audio.py`）でかける。例外: `school_chime_far_*`（遠い残響込み）。",
             "- ループは最後の 1 s を頭にクロスフェードしてあり、つなぎ目なく繰り返せる。",
             "- **この合成音を作った Claude は音を聞けない。** レシピは実物の音響の仕組みから組み、数値で確かめただけ。自然かどうかは人の耳で決める。",
             "- 同梱から使ってよいのは `click-soft.mp3`（S05b のタップ）と `whoosh-cinematic.mp3`（S06c の風）だけ。ここには入れていない（ミックスが元の場所から読む）。", "",
             "| ファイル | 種類 | ch | 長さ (s) | ピーク (dBFS) | 統合 (LUFS) | 最大 M (LUFS) | 使い道 |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| `{r['file']}` | {r['kind']} | {r['channels']} | {r['seconds']:.2f} | {r['peak_dbfs']:.1f} | {r['lufs_i']:.1f} | {r['lufs_m_max']:.1f} | {r['use']} |")
    lines += ["", "## 作り方の要点（物理の見立て）", "",
              "- 置き時計: がんぎ車の歯がアンクルに当たる 2 回の衝突（2〜5 ms 差）→ 小さな金属のモード（3.1/4.7/6.4/8.9 kHz）＋木の箱の強く減衰するモード（0.43〜2.9 kHz）。タクは約 9 % 低い。",
              "- 鳥: 位相を積分した FM（周波数の軌跡＋弱い 2・3 倍音）。メジロは 5.5〜7 kHz の細い「チィ」、ツバメは多様な短い音の後に約 72 Hz のパルスの乾いたジュルル。",
              "- 蝉: ミンミンは発音膜のパルス（約 280 Hz）の倍音を 4〜5 kHz の動く共鳴で形づくる加算合成。アブラは 2.5〜7 kHz の帯域ノイズを 55〜80 Hz の不規則な振幅変調で。ヒグラシは 4.6→4.0 kHz の音のパルスを毎秒 11→7 回。",
              "- 鈴虫: 4.2〜4.8 kHz のほぼ純音に 35 Hz の細かい振幅変調、0.3〜0.5 s を 1〜2 s おき。コオロギは 14 ms のパルスを 3〜6 個まとめた鳴き。",
              "- 足音: 接触時間のある衝撃（石 0.9 ms・木 1.6 ms）→ 足の質量の低い当たり＋中空の脚の非整数倍のモード＋路面（石はざらつきと 620 Hz の当たり、木は 240〜1150 Hz の胴鳴り）＋ 15〜35 ms 後の小さな揺れ戻り。",
              "- 引き戸: 戸車の転がり（150〜650 Hz の帯域ノイズに不規則な変調、レールの継ぎ目の小さな突起）＋型板ガラスがかたかた（2.3〜5.2 kHz のガラスのモード）＋止まりで木と木の当たり（95 Hz〜1.3 kHz のモード）とガラスの揺れの束。",
              "- きしみ: スティックスリップ（すべりと引っかかりのパルス列、速さが時間で変わる）を共鳴に通す。蝶番は 0.74〜2.65 kHz、ロボの関節は 0.38〜1.32 kHz。",
              "- 呼び鈴: ソレノイドの棒が 2 本の音板を打つ。E6 と C6、自由棒の部分音（2.756 倍・5.404 倍）、長い減衰、打つたびに小さな機械音。",
              "- 風鈴: ガラスの舌が縁を 2〜4 回打つ。ガラスの鐘の非整数倍の部分音（1 / 2.32 / 3.87 / 0.71 倍）、減衰 約 1.6 s。",
              "- 学校のチャイム: ウェストミンスターの 4 音（E C D G）を管のチャイムの部分音で。2.4 kHz の低域通過と、長く暗い屋外の残響（合成した IR）で遠くに置いた。",
              "- 電子音（しょんぼり・うれしい）: 奇数倍音を急に落とした丸い矩形波ぎみの音だけ。フォルマントも音節の速さの変調も入れていない（声に聞こえないように）。",
              "- 電車: 台車 2 つ × 車軸 2 本が継ぎ目を越える 4 回の低い当たり（72 / 64 Hz）を約 1.05 s ごと＋車輪とレールの走行音＋構造の低いうなり＋窓のかたかた。",
              "- 雨・風・波・草: STFT の領域で時間とともに形の変わるスペクトルをノイズに掛けて作る（中心周波数と音量がゆっくり揺れる）。",
              "- キューに合わせる音（2 回目）: 速い戸（5 コマのすべり→木の強い当たり→跳ね返り→ガラスと木の揺れ）、範囲ぴったりの戸とサーボ、絵の速さの起動音（上がり→頂点でリレー）、"
              "レールの継ぎ目（車輪が隙間に落ちて上がる 2 打、約 35 ms 差）、ひなの声、羽ばたき 1 回、小さな足、ランプのちらつき、アンテナのばね、服のこすれ、箱のたわみ。"
              "当たりのある音は `index.json` の `hit_s`（当たりの時刻）でミックスがコマに合わせる。"]
    with open(os.path.join(SFX_DIR, "README.md"), "w") as f:
        f.write("\n".join(lines) + "\n")


def write_amb_readme(rows):
    lines = ["# 環境音ベッド（ショットごと・ステレオ・すべてコードで合成）", "",
             "作り直し: `./.venv/bin/python audio/scripts/make_library.py --amb`", "",
             "- 各ファイルは **ショットの前後 1 s ずつの余白つき**（例: S03 は film 10.0〜17.0 の 7.0 s）。ミックスは境目で 1 s のクロスフェードをする。",
             "- 同じ場所が続くショット（S02a・S02b、S05a〜S06b、S08b・S08c）は 1 本の場所のベッドを切り出したもの。重なった部分は同じ音なので境目が聞こえない。",
             "- 統合ラウドネスは場所ごとに −23 LUFS にそろえてから切り出した（同じ場所のショットは同じ音量）。ミックスでの音量は `tools/mix_audio.py` の表で決める。",
             "- S04 は層（`S04_room`・`S04_birds`・`S04_rain`・`S04_glass`（ドアのガラスに当たる雨。雨の層の下）・`S04_cicadas`・`S04_insects`・`S04_winter`、film 15〜28 s）を、ミックスが絵の時刻で開け閉めして組む。"
             " `renders/S04_cues.json` の `seasons`・`season_crossfades`・`sound_hints`・`nights` に従う（鳥は春だけ、雨と蝉は夏、虫は秋、風は冬。夜の暗い間は鳥と蝉を 5 dB 下げる）。`S04.wav` は見本。",
             "- S07b（電車）のベッドは継ぎ目の音を抜いた走行音だけ。継ぎ目の「がたん・ごとん」はミックスが絵の揺れ（0.55＋2.08k s、後ろの台車 +0.16 s）に置く。",
             "- 置き時計は S03〜S05b を通した 1 本の音（ミックスが作る。S04 は絵に合わせて速くなり、f300 からゆっくり戻る）。",
             "- `night_outside.wav` は S08b で戸を開けたときに入る外の夜の虫（ミックスが戸の時刻から上げる）。", "",
             "| ファイル | 場所 | 範囲 (film s) | 長さ (s) | 統合 (LUFS) |", "|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| `{r['file']}` | {r['location']} | {r['covers_film_s'][0]}–{r['covers_film_s'][1]} | {r['seconds']:.2f} | {r['lufs_i']:.1f} |")
    with open(os.path.join(AMB_DIR, "README.md"), "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
