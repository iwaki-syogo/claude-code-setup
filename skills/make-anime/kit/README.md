# make-anime キット

手描き 2D アニメの短編を、絵も音も Python のコードだけで作るための土台。「まちぼうけロボ」（80 秒・18 ショット・2026-11-06 完成）のコードを写したもの。

- 元の作品（Otodoke の冒頭アニメ）のフォルダは同梱していない。キットはそのコードだけ
- 入っているのはコード（`.py`）だけ。背景のキャッシュ・ショットの書き出し・音のファイル・実画面やロゴや字体（`assets/`）・調べ物は入っていない。
- 確かめた環境（2026-11-06）: Python 3.12.16・numpy 2.5.4・scipy 1.18.1・pillow 13.0.0・opencv-python-headless 5.0.0.93・ffmpeg 9。macOS の字体を使う所がある。

## 何が入っているか

「種類」の見方: **エンジン** = どの作品でもそのまま使う部品。**例** = 元の作品の舞台・ショット・音の表。新しい作品では書き換える（書き方の手本として読む）。**両方** = 仕組みはエンジン、中の表や設計は例。

| ファイル | 役割 | 種類 |
|---|---|---|
| `new_project.sh` | 新しい作品フォルダを作り、コードを写す | 道具 |
| `README.md` | この説明 | — |
| `lib/__init__.py` | パッケージの印 | — |
| `lib/core.py` | 決まり（1920×1080・30fps）、乱数、イージング、2 コマ打ち、色空間、PNG の読み書き、合成、カメラの切り出し、MP4 書き出し、並列描画 | エンジン |
| `lib/paint.py` | ガッシュ調の背景の道具（ノイズ・紙・マスク・筆の判子・グラデーション・塊の陰影・雲・ピンホールのカメラ・材質・キャッシュ） | エンジン |
| `lib/fx.py` | 仕上げ（色調整・光のにじみ・色収差・周辺減光・粒子）と、舞うもの（花びら・葉・ほこり・雨・雪・ツバメ） | エンジン（色のプリセットはこの作品の色の台本） |
| `lib/ink.py` | 描線とセル塗りの下回り（ハッシュのノイズ・ぼかし・AA マスク・ストレート α の合成） | エンジン |
| `lib/robot.py` | 2.5D トゥーン描画の仕組み（部品を骨組みに付けて投影 → セル塗り＋描線＋影）と、この作品のロボの設計（形・色・表情・ポーズ・小道具・苔と巣） | 両方 |
| `lib/bird.py` | メジロとひな。ロボと同じ線と塗りで描く 2D の絵 | 例（2D キャラの描き方の手本） |
| `lib/sets/__init__.py` | パッケージの印 | — |
| `lib/sets/town.py` | 坂の町（S01）と夏の石段（S07a）の背景と、そのカメラ | 例 |
| `lib/sets/house_ext.py` | 家の外（玄関の夕方・昼・夕焼け、郵便受けの寄り、縁側）の背景 | 例 |
| `lib/sets/summer.py` | 夏の草原（S07d）と電車の中（S07b） | 例 |
| `tools/bg_genkan.py` | 玄関の中（2 つの向き × 3 つの光）を描いて `cache/bg/` に保存 | 例 |
| `tools/bg_window_cherry.py` | 小窓の外の桜（同じ枝で春夏秋冬と夜）と、戸口の逆光の桜 | 例（季節替えの描き方の手本） |
| `tools/bg_town.py` | 町の遠景の初版（`town_spring`）と見本 | 例 |
| `tools/bg_town2.py` | `lib/sets/town.py` を描いて見本と試しの動画を出す | 例 |
| `tools/bg_house_ext.py` | `lib/sets/house_ext.py` を描いて見本を出す | 例 |
| `tools/bg_summer.py` | `lib/sets/summer.py` を描いて見本を出す | 例 |
| `tools/paint_lookdev.py` | 背景の試し描き（玄関・町・花びら） | 例 |
| `tools/robot_sheet.py` | ロボの設定画（形・表情・ポーズ・光・苔・回転・小鳥）と、同じ引数で同じ絵になるかの検査 | 例（キャラを替えたら合わせて直す） |
| `tools/sfx_synth.py` | 効果音・環境音をコードで合成（基本の道具＋この作品の音のレシピ） | 両方 |
| `tools/mix_audio.py` | 曲・環境音・効果音を絵のきっかけに合わせて混ぜ、音の大きさをそろえる | 両方 |
| `tools/assemble.py` | ショットをつなぎ、音を入れ、検査して書き出す | 両方 |
| `shots/__init__.py` | パッケージの印 | — |
| `shots/genkan_common.py` | 玄関の中のショットの共通部品（背景の読み込み、ロボの置き方とカメラ合わせ、合成の順番、確認用画像） | 例（置き方と合成の手本） |
| `shots/closeup_common.py` | ロボの寄り（S05a・S05b・S06a・S08c）の共通部品 | 例 |
| `shots/door_common.py` | 戸の側を見る 2 ショット（S06c・S08b）の共通部品 | 例 |
| `shots/house_common.py` | 家の外のショット（S02a・S02b・S07c・S08a・S09）の共通部品 | 例 |
| `shots/s01.py` | S01 町の遠景・春の朝（多層の視差で寄る、花びら、ツバメ）。いちばん短いショットの手本 | 例 |
| `shots/s02a.py` | S02a 玄関の外・夕方。歩いて来て郵便受けを開ける | 例 |
| `shots/s02b.py` | S02b 郵便受けの寄り → 顔の寄り | 例 |
| `shots/s03.py` | S03 玄関の中・春の朝。座って戸を見て待つ（試作ショット） | 例 |
| `shots/s04.py` | S04 同じ構図の時間経過（季節・日だまり・苔・巣） | 例 |
| `shots/s05a.py` | S05a 苔だらけのロボの寄り。小鳥がスマホをつつく | 例 |
| `shots/s05b.py` | S05b ロボの目線のスマホ（実画面） | 例 |
| `shots/s06a.py` | S06a 顔の大写し。目が点く | 例 |
| `shots/s06b.py` | S06b 立ち上がる | 例 |
| `shots/s06c.py` | S06c 戸を開けて光があふれる → 白へ | 例 |
| `shots/s07a.py` | S07a 石段を横から駆け下りる | 例 |
| `shots/s07b.py` | S07b 電車の中の初版（引退。書き出しは `S07b_v1`） | 例 |
| `shots/s07b_v2.py` | S07b 電車の中の正式版（向かいの席から） | 例 |
| `shots/s07c.py` | S07c 誰もいない玄関先に荷物が置かれていく | 例 |
| `shots/s07d.py` | S07d 草原で寝ころぶ | 例 |
| `shots/s08a.py` | S08a 夕焼けに帰ってスマホを見る | 例 |
| `shots/s08b.py` | S08b 夜の玄関。呼び鈴 → 戸を開けて箱を受け取る | 例 |
| `shots/s08c.py` | S08c 箱を抱きしめる寄り | 例 |
| `shots/s09.py` | S09 縁側の夕暮れ。コピーとロゴで終わる | 例 |
| `audio/scripts/audio_common.py` | 音の読み書き（ffmpeg で読む・24bit WAV）と音の大きさの測定 | エンジン |
| `audio/scripts/make_library.py` | 効果音の素材集 `audio/sfx/`（＋目録 `index.json`）と、ショットごとの環境音 `audio/amb/` を作る | 例（表は作品ごと） |
| `audio/scripts/music_edit.py` | 曲（`audio/candidates/` の mp3）を作品の長さに編集し、拍を絵に合わせる | 例 |
| `audio/scripts/sfx_sheet.py` | 効果音のスペクトログラム一覧（目で見る確認用） | エンジン |

写さなかったもの: `tools/` に一回きりの戻し・差し替え専用のファイルは無かった（全部写した）。一回きりの部分は `tools/bg_window_cherry.py` の中の `--promote` / `--promote-dry-run`（`GENKAN_EDITS`・`apply_genkan_edits`・`stage_and_compare`・`promote`）で、ファイルごと残してある（`tools/bg_genkan.py` が小窓を描くのにこのファイルを読むため）。

## 使い方

### 1. 作品フォルダを作る

```
~/.claude/skills/make-anime/kit/new_project.sh <slug>
```

- `~/videos/<slug>/` に `lib/ tools/ shots/ audio/scripts/ audio/sfx/ audio/amb/ cache/bg/ renders/ review/ research/ assets/ out/ tmp/` を作り、キットのコードを同じ並びで写す。
- 同じ名前のフォルダがあれば何もせず止まる（exit 1）。slug は英数字と `-` `_` だけ。
- venv は作らない。pip も実行しない。ネットにも出ない。使える Python を表示する。
- 親フォルダは `MAKE_ANIME_VIDEOS_DIR` で変えられる（既定は `~/videos`。無ければ作る）。

### 2. Python の環境

作品フォルダに `.venv` を作る（Python 3.12 で確かめた。Homebrew なら `python3.12`）。

```
cd ~/videos/<slug>
python3.12 -m venv .venv
./.venv/bin/python -m pip install numpy==2.5.4 scipy==1.18.1 pillow==13.0.0 opencv-python-headless==5.0.0.93
```

- 入れる前に、各パッケージの出どころ・依存・インストール時のスクリプト・既知の脆弱性を確かめる（new_project.sh は pip を実行しない）。
- 前の作品の `.venv` を使い回してもよい。作品フォルダに `.venv` が無いとき、`tools/assemble.py` は自分を動かしている Python で `mix_audio.py` を呼ぶ。
- コードの中の使い方の例は `./.venv/bin/python ...` と書いてある。

### 3. 作る順番

1. **BIBLE.md**（作品の正本）: 物語・絵の基準・色の台本・ショット表（ID・フレーム数）・技術の決まり。
2. **キャラクター**: `lib/robot.py` の設計の部分（色 `C_*`・寸法・`_build_parts` と模様・表情・ポーズ・小道具）を作品のキャラに描き替える。描く仕組み（`Camera`・`Light`・`Pose`・`render`）はそのまま。`tools/robot_sheet.py` で設定画を出し、静止画で見て直す。2D の小さいキャラは `lib/bird.py` が手本。
3. **背景**: 舞台ごとに `lib/sets/<舞台>.py`（描く関数）と `tools/bg_<舞台>.py`（描いて見本を出す）を書き、`paint.save_layers()` で `cache/bg/<舞台>/` に描きためる。`layout.json` にカメラ・重ねる順・ロボを置く点・その点の px_per_m を書く。
4. **試作ショット**: 1 本を本番の質で最後まで通す。`shots/s01.py` がいちばん短い手本（`_init` → `frame(f)` → `cues()` → `main`）。
5. **残りのショット**: 共通部品は `shots/<舞台>_common.py` にまとめ、写さず import する。
6. **音**: `tools/sfx_synth.py` にレシピを足す → `audio/scripts/make_library.py` の表を書き替えて素材集と環境音を作る → `audio/scripts/music_edit.py` で曲を編集 → `tools/mix_audio.py` の表を新しいショット表に書き替えて混ぜる。
7. **つなぎ**: `tools/assemble.py` の表を書き替え、`--draft` で仮つなぎ（無いショットは仮の札になる）→ そろったら本番。

作品ごとに書き替える表（中にこの作品の 80 秒・18 ショットが入っている）:

- `tools/assemble.py`: `SHOTS`・`TOTAL`・`BIBLE_START_S`・`FADES`・`INTENDED_HOLDS`、`white_out_colour()` と `build()` の S06c / S07a、表示の「/18」、`check_mix()` の 3,840,000 サンプル（= 80 秒 × 48 kHz）。
- `tools/mix_audio.py`: `LEN`・`SHOTS`・`LOCATION`・`CUT_GROUP`・`BED_LUFS`・`BED_CONTENTS`・`LOOP_LAYER`・`AMBIENCE_WORDS`・`ROOM`・`STEP_SURFACE`・`PEAK_CAP`・`STEM_TARGETS`・`IMPACT_PREFIXES`・`GEN`・`KEYMAP`・`ALIASES`・`HEURISTICS`・`DEFAULTS`・`FAMILY`、ショットを名指しする処理（S03 の時計・S04 の季節・S06c と S08b の戸・S07b のレール）。
- `audio/scripts/make_library.py`: `sfx_table()`・`location_beds()`・`s04_layers()`・`SHOTS`・`HIT_OVERRIDE`。
- `audio/scripts/music_edit.py`: `FILM_LEN`・`SHOTS`・`PRIMARY` などの編集案（曲のファイル名と合わせる拍）。
- `lib/fx.py` の `PRESETS`: 作品の色の台本に合わせて足す（名前はショットから呼ぶ）。

## API

### 共通の決まり

- **コマ**: 1920×1080・30fps（`core.W`・`core.H`・`core.FPS`）。
- **画像**: numpy float32・0..1・**sRGB**（見たままの値）。(H, W, 3) か (H, W, 4)、マスクは (H, W)。塗り・色調整・粒子は sRGB のまま。光のようにふるまうもの（bloom・光の筋）だけ中で線形に直して計算し、sRGB に戻す。
- **α**: 公開の関数と PNG は全部**ストレート**（色に α を掛けていない）。`core.over`・`fx.dof_blur` は中で掛けてから戻す。例外: `bg_window_cherry.paint_doorway_cherry` の rgb は掛け済み（premultiplied）。`RobotFrame.emissive` は足す光（被覆率を掛け済み）。
- **画素の座標**: (x, y)、y は下向き、原点は左上の画素の角。ロボの描画は画素の中心を +0.5 とする。
- **決定性**: 乱数は全部 `core.rng(*key)`（キーから種を作る）か、関数の `seed` 引数（何でもよい hashable）を通す。同じ入力なら、どのプロセスで描いても同じ絵。ロボと小鳥の `drawing_index` は描線のわずかな揺れ（0.35 px 以下）の種だけで、2 コマ打ちなら同じ番号を 2 コマ使う。舞うもの（`fx.Petals` など）はフレーム番号だけで決まる。`fx.finish` の粒子の種はフレーム番号なので、作品全体の通し番号（ショットの開始フレーム＋f）を渡す（ショットごとに同じ粒子にならないように）。
- **キャンバス**: カメラを動かすショットの背景は 1.2〜1.5 倍で描く（例: 2304×1296 = 1.2 倍、2880×1620 = 1.5 倍）。`core.view_crop(img, cx, cy, zoom)` で切り出す（キャンバスの点 (cx, cy) がコマの中心、zoom = 出力の px ÷ キャンバスの px。1920/2304 = 0.833 で 1.2 倍の全体が入る）。
- **背景のキャッシュ**: `cache/bg/<名前>/<層>.png`（RGB・RGBA は 8bit、2 次元のマスクは 16bit グレー）＋ `layout.json`。`paint.save_layers()` は 1 ファイルずつ `<名前>/.tmp_write/` に書いてから置き換える（描き直し中に別のショットが読んでも、書きかけを見ない）。
- **layout.json**: 決まった型は無い。元の作品でよく使ったキー: `canvas`（[W, H]）、`camera`（`paint.Camera.to_dict()`: `pos`・`F`・`R`・`U`・`f`・`cx`・`cy`）、`layer_order`（重ねる順。括弧つきの名前は「ここにロボなどを挟む」）、`note`、ロボを置く点（`seat_point`・`walk_path[]`・`robot_stop`・`robot{camera{scale,target,center,size,yaw,pitch}}`）、その点の px_per_m（`px_per_m_at_seat`・`px_per_m_at_robot` など）、光の向き（`light_dir_world`・`sun_dir_image` など）、`crop`（大きいキャンバスの中の 1920×1080 の位置）、`compose_order`（玄関）。
- **px_per_m とカメラ**: 背景はピンホールのカメラ（`paint.Camera`）、ロボは正射影（`robot.Camera`）。ロボを置く点の「1 m が何 px か」（= f ÷ 奥行き）を layout.json に書き、`robot.Camera(scale=px_per_m, target=<世界の点>, center=<その点の画素>)` にする。玄関では `shots/genkan_common.Rig` が正射影のカメラを背景のカメラに合わせる（向き = 背景のカメラからロボの胸への光線、大きさ = ロボの体の点での最小二乗、座った点 = 背景のその画素にぴったり）。
- **2 つの世界**: 背景の世界は X 右・Y 上・Z 奥で、右 = cross(上, 前) の**左手系**。ロボの世界は**右手系**（+Y 上・床 y=0・yaw 0 で +Z を向く・ロボの左が +X）。玄関では `Rig.to_robot(P) = (P.x - ox, P.y, -(P.z - oz))`（Z を反転）でつなぐ。光の向きも同じように反転する（`bg_dir_to_robot`）。

### `lib/core.py`

| 名前 | 意味 |
|---|---|
| `W, H, FPS = 1920, 1080, 30` | コマの大きさと速さ |
| `rng(*key) -> np.random.Generator` / `seed_of(*key) -> int` | キーから決まる乱数（blake2b の 63bit の種） |
| `clamp01(x)`・`lerp(a, b, t)`・`smoothstep(e0, e1, x)`・`remap(x, a0, a1, b0, b1, clamp=True)` | 数の道具 |
| `ease_in(t, p=2)`・`ease_out(t, p=2)`・`ease_in_out(t, p=2)`・`ease_out_back(t, overshoot=1.6)`・`overshoot_settle(t, amount=0.08, cycles=1.5, decay=5.0)` | イージング（t は 0..1）。`overshoot_settle` は重い動きの行き過ぎと戻り |
| `anim_spacing(frame, keys)` | キー `[(frame, value, ease), ...]` の間を補う。ease は `linear`・`in`・`out`・`inout`・`in3`・`out3`・`inout3`・`back`・`settle`・`hold` か関数。区間 i の ease が i → i+1 を決める |
| `hold_frame(frame, step=2, start=0)`・`drawing_index(frame, step=2, start=0)`・`holds(frame, segments)` | 2 コマ・3 コマ打ち。`segments = [(start, end, step)]` で区間ごとに変える |
| `srgb_to_linear(x)`・`linear_to_srgb(x)`・`hex_rgb('#RRGGBB')` | 色 |
| `load_image(path)`・`save_image(path, img, bits=8)`・`to_uint8(img)` | PNG の読み書き（フォルダは作る。bits=16 も可） |
| `premultiply(rgba)`・`unpremultiply(rgba)`・`over(dst, src, opacity=1.0, mask=None)`・`over_at(dst, src, x, y, opacity=1.0)` | 合成。`over_at` は小さい RGBA を整数の位置に貼る（その場で書き換え） |
| `blend_multiply/blend_screen/blend_add(base, color, alpha=1.0)` | 乗算・スクリーン・加算。color は画像か RGB、alpha は数か (H,W) |
| `resize(img, size_wh, interp=None)`・`warp_affine(img, M, size_wh, interp='lanczos', border='reflect')` | 縮小は area、拡大は lanczos。border は `reflect`・`transparent`・`edge` |
| `view_matrix(cx, cy, zoom, out_wh, rot_deg)`・`view_crop(img, cx, cy, zoom, out_wh=(W,H), rot_deg=0.0, border='reflect', interp='lanczos')`・`crop_rect_view(img, rect, out_wh)` | 大きい絵からカメラで切り出す |
| `FFmpegWriter(path, size_wh=(W,H), fps=FPS, crf=12, preset='slow', tune='animation')` | `.write(frame)`・`.close()`・with 文。rgb24 を libx264・yuv420p・音なしで書く |
| `sample_indices(n_total, n=12)`・`contact_sheet(frames, cols=4, thumb_w=480, pad=6, labels=None, bg=0.08)` | 確認用の一覧 |
| `render_frames(fn, frame_list, workers=6, initializer=None, initargs=(), chunksize=1)` | `fn(frame)` を並列に描き、frame_list の順に返す（ジェネレータ） |
| `render_video(fn, frame_list, out_path, workers=6, initializer=None, initargs=(), keep=None, size_wh=(W,H), fps=FPS, chunksize=1)` | 描いて MP4 に書く。`keep` に入れたフレームの完成画像を `{frame: uint8}` で返す（一覧・要のコマ用） |

並列の決まり: workers は 1〜6 に丸める。1 なら同じプロセスで順に描く（initializer もそこで呼ぶ）。2 以上は spawn のプロセスプールで `imap(chunksize)`、結果は順番どおり。`fn` と `initializer` はモジュールの一番外の関数（pickle できること）。`initargs` は pickle してワーカーごとに送られる。ワーカーでは cv2 のスレッドを 1 にする。`fn` は uint8 か float の RGB を返す。`chunksize` は 1 回にワーカーへ渡すフレームの数（S04 は 2 コマ打ちに合わせて 2）。

### `lib/paint.py`

描き方の流れ: 大きな形をマスクと「設計の塗り」（`src`）で作る → `brush_pass` で `src` から色を拾った筆跡を押す（向きは角度・角度の場・消失点）→ `roughen_mask` で縁を崩して合成 → 最後に `apply_paper` を 1 回。

| 名前 | 意味 |
|---|---|
| `noise(hw, scale, seed, octaves=4, persistence=0.5, lacunarity=2.0, aniso=(1,1))` | なめらかな fBm（平均ほぼ 0・幅 ~0.3）。`scale` = 最初の模様の大きさ px |
| `streaks(hw, length, width, angle_deg, seed, octaves=2)` | 向きのあるノイズ |
| `paper(hw, seed)`・`apply_paper(img, tex, amount=0.0105)` | 紙の目（平均 0・標準偏差 1）と、その掛け算（弱く） |
| `poly_mask(hw, polys, ss=4, value=1.0)`・`poly_mask_local(polys, pad=2, clip_hw=None)` | 多角形の AA マスク。`_local` は (mask, bbox) |
| `line_mask(hw, polylines, width=1.5, ss=4, taper=0.0, widths=None)`・`line_mask_local(polylines, width=1.5, clip_hw=None, taper=0.0, widths=None)` | 線の AA マスク。`widths` で頂点ごとの太さ（筆圧） |
| `paint_local(img, mask, bbox, col, alpha=1.0, alpha_img=None)` | bbox の中だけ色を置く（その場で） |
| `resample_polyline(pts, step, closed=False)`・`wobble(pts, amp=0.8, step=24, seed=0, closed=False, keep_ends=True)` | 手の揺れ |
| `roughen_mask(mask, amp=4.0, scale=18.0, seed=0, dry=0.0, dry_angle=0.0, dry_len=30.0)` | 塗りの縁を崩す。`dry` でかすれ |
| `Brush(length, width, seed=0, variants=6, angles=36, dry=0.45, taper=0.35, bend=0.12, softness=0.6)` | 回転ずみの筆の判子 |
| `brush_pass(layer, src, mask, brush, seed, density=1.0, angle=0.0, angle_jitter=0.12, val_jitter=0.035, temp_jitter=0.02, sat_jitter=0.04, var_field=None, var_amount=0.0, opacity=(0.8, 1.0), bbox=None, max_strokes=400000, sample_blur=0.0, sample_offset=0.0, color_fn=None)` | 筆跡を押す（`layer` をその場で）。`angle` はラジアンの数、(H,W) の場、`('vp', (x, y))`（消失点へ） |
| `lin_grad(hw, p0, p1, c0, c1, ease=None)`・`vgrad(hw, y0, y1, c0, c1, ease=None)`・`ramp(t, stops, colors, soft=0.04, noise_field=None, noise_amt=0.0)`・`mix(a, b, t)`・`atmos(img, amount, haze_rgb)` | グラデーション、段のついた色分け、空気遠近 |
| `blob_heightfield(hw, blobs, bbox=None)`・`shade_heightfield(h, light=(0.55,-0.65,0.52), cavity_sigma=6.0, smooth=1.2)`・`crown_blobs(cx, cy, rx, ry, seed, n=40, rmin=0.12, rmax=0.30, flat_bottom=0.25, zscale=0.6, top_bias=0.0)` | 木の冠や茂みの塊（`blobs` = (N,4) の x, y, r, z） |
| `clump_layer(hw, blobs, palette, seed, ...) -> (rgb, mask, tone)`・`clump_local(blobs, palette, seed, ...) -> (rgb, mask, tone, bbox)` | 塊を 4 色の段で塗る（palette = 暗・影・中・明） |
| `cloud_mass(cx, cy, rx, ry, seed, palette, light=(0.55,-0.75,0.42), lumps=0.55, flat=0.35, soft_bottom=0.6, pad=40) -> (rgb, mask, tone, bbox)` | 雲の塊（上はでこぼこ、下は平らで柔らか） |
| `Camera(pos, yaw_deg=0, pitch_deg=0, f=1500, cx=960, cy=540)` | ピンホール。`.project(P) -> (px (N,2), depth)`・`.vp(direction)`・`.ray(px, py)`・`.to_cam(P)`・`.to_dict()`。yaw > 0 で右、pitch > 0 で上。pitch=0 のまま cy を動かすと縦の線がまっすぐ（背景画の 2 点透視） |
| `face_homography(cam, quad3d, tex_wh)`・`warp_texture(tex, Hm, canvas_hw, interp)` | 面ごとに描いた模様を透視で貼る |
| `wood_grain(hw, seed, ring_scale=1.0, along_x=True)`・`boards_tex(hw, board_w, seed, base, ...)`・`plaster_tex(hw, seed, base, amt=0.05)`・`concrete_tex(hw, seed, base, amt=0.06)`・`frosted_glass_tex(hw, seed, cell=22.0)` | 材質（木目・板・漆喰・たたき・型板ガラス） |
| `save_layers(name, layers, layout=None)`・`load_layers(name, names=None)`・`CACHE_BG` | キャッシュ。`load_layers` は `{層名: 配列, 'layout': dict}`。`CACHE_BG` = `<作品>/cache/bg` |

### `lib/fx.py`

| 名前 | 意味 |
|---|---|
| `finish(frame, preset, frame_index, grain_amount=None, vignette_strength=None, bloom_strength=None, ca_px=None, out_uint8=False)` | **全ショットが最後に 1 回だけ呼ぶ**仕上げ。順に: NaN を 0 に → `grade`（`'ui'` は飛ばす）→ `bloom`（0.14）→ 色収差（0.9 px）→ 周辺減光（0.20）→ 粒子（0.008・size 0.5・chroma 0.05） |
| `grade(img, preset)` | 色調整。preset は名前か、同じキーの dict（`lift`・`lift_amt`・`gain`・`gain_amt`・`sat`・`contrast`・`expo`・`warm`） |
| `bloom(img, threshold=0.78, radius=28.0, strength=0.16, tint=(1.0,0.86,0.66), halation=0.06)` | 明るい所のにじみ（線形で計算） |
| `vignette(img, strength=0.20, inner=0.55, outer=1.25)`・`grain(img, frame_index, amount=0.030, size=0.65, chroma=0.25)`・`chromatic_aberration(img, px=0.9)` | 周辺減光（隅は少し冷たく）・粒子（中間調で強い）・色収差 |
| `light_shafts(source, direction, length=600.0, steps=28, decay=0.93, scale=0.25) -> (H,W)` | 光る所のマスクを一方向に引き伸ばした光の筋 |
| `dof_blur(img, radius)` | ぼかし（RGBA は掛け済みにして計算） |
| `Petals(key, n, region, wind=(1.6,0.55), size=(7,15), depth=(0.35,1.0), light=(0.4,-0.7,0.6), colors=None, sway=18.0, spin=(0.05,0.16), margin=80, draw_step=2)` | 花びら。`.draw(img, frame, offset=(0,0), zoom=1.0, near_blur=True, min_depth=0.0, max_depth=1.01, haze=None, haze_amt=0.0)`。3D に回る平らな板を投影（表裏の色、2 コマ打ちで形が変わる） |
| `Leaves(key, n, region, palette='autumn', ...)` | 葉（同じ仕組み。palette は `'autumn'` か `'green'`） |
| `Dust(key, n, region, size=(0.8,2.4), drift=0.25)` | ほこり。`.draw(img, frame, light_mask=None, color=(1,.93,.78), strength=0.9, offset, zoom)` は光の当たる所だけ見える |
| `Rain(key, n, region, angle_deg=12, speed=38, length=(18,46))`・`Snow(key, n, region, size=(1.2,5.5), speed=(0.6,2.2))` | 雨・雪。`.draw(img, frame, color, strength)` |
| `draw_swallow(img, x, y, scale, drawing, heading_deg=0, color=(0.13,0.15,0.22), alpha=1.0, blur=0.0)` | ツバメ（drawing 0..2 = 翼が上・広げ・下） |

`region = (x0, y0, x1, y1)` は出力のコマの px。外の余白で回り込むので流れが途切れない。`offset`・`zoom` で動くカメラに乗せる。`draw` は img をその場で書き換えて返す。

色のプリセット（`PRESETS`。名前は元の作品の色の台本）:

| 名前 | 元の作品で使った所 | 向き |
|---|---|---|
| `spring_morning` | S01・S03・S06b | 春の朝。影を青み（#6F7FA8）に、明るい所を薄い黄に |
| `evening` | S02a・S02b | 夕方。影を紫（#5B4E7E）、明るい所を橙（#FFC58A） |
| `timelapse` | S04・S05a | 時間経過。色を少し抜く |
| `awaken_dark` | S06a・S06c の前半 | 目覚め前の暗がり（少し暗く、暗部 #3A3550） |
| `awaken_gold` | S06c の後半 | 金色の光があふれる（明部 #FFD98A を強く） |
| `summer` | S07a〜S07d | 夏。彩度とコントラストを少し上げる |
| `red_night` | S08b・S08c | 赤い日の夜（電球色 #FFC878、影 #4A3F5E） |
| `finale` | S09 | ラストの夕暮れ（暗部 #2C3466、明部 #F2A86B） |
| `ui` | S05b（実画面） | 色調整をしない（にじみ・色収差・周辺減光・粒子はかかる） |

S08a は名前でなく自前の dict（`shots/s08a.py` の `GRADE`）を渡している。S06c は 2 つのプリセットで仕上げた絵を混ぜて切り替えている。

### `lib/ink.py`

| 名前 | 意味 |
|---|---|
| `INK`（#3B2E3A）・`hexc(h)`・`mix(a, b, t)`・`smoothstep(e0, e1, x)` | 線の色と小道具 |
| `vnoise3(x, y, z, seed=0)`・`fbm3(x, y, z, seed=0, octaves=3, lac=2.03, gain=0.5)`・`vnoise2(x, y, seed=0)` | ハッシュの値ノイズ（全体の乱数の状態を使わない） |
| `smooth_field(h, w, cell, seed, amp=1.0)` | なめらかな乱れ（~N(0,1)·amp） |
| `sd_round_rect(x, y, hx, hy, r)`・`gauss(img, sigma)`・`norm_blur(val, mask, sigma)`・`downsample(img, ss)`・`aa_mask(draw_fn, h, w, ss=4)` | 距離場・ぼかし・縮小・cv2 で ss 倍に描いて縮めた AA マスク |
| `over(dst_rgb, dst_a, src_rgb, src_a) -> (rgb, a)`・`paint_layer(rgb, a, color, cov)` | ストレート α の合成（`paint_layer` はその場で） |

### `lib/robot.py`

```python
from lib import robot as R
pose = R.pose_sit_step()
cam  = R.Camera(scale=520, target=(0, 0.30, 0.16), center=(960, 700), size=(1920, 1080))
fr   = R.render(pose, cam, R.light_spring(), face=R.Face('happy'), drawing_index=3)
comp = fr.over(background_rgb)
```

| 名前 | 意味 |
|---|---|
| `Camera(scale=520.0, target=(0,0.55,0), center=(960,540), size=(1920,1080), yaw=0, pitch=0, roll=0)` | 正射影。`scale` = 出力 px / m。世界の点 `target` が画素 `center` に来る。yaw は +Y のまわりを回る（+ でカメラが +X へ）、pitch > 0 は上から見下ろす。`.project(P)`・`.depth_of(P)`（`RobotFrame.depth` と同じ単位 = 前向きの距離 + 20）・`.unproject(x, y, depth)`・`.basis()` |
| `Light(direction=(-0.5,0.72,0.62), key='#FFF6E6', key_tint=0.55, key_gain=1.0, shadow='#8C93B8', shadow_tint=0.20, shadow_gain=1.0, dark_gain=1.0, threshold=0.18, head_threshold=0.05, cast=True, rim_color=None, rim_dir=(0,0.3,-1), rim_width=0.010, rim_gain=1.0)` | 光（`direction` は光の方へ向かうベクトル）。用意: `light_studio()`・`light_spring()`・`light_dusk()`・`light_night()` |
| `shadow_color(rgb, hue_shift=11.0, v_mul=0.80, s_add=0.05)` | ベースの色 → セルの影の色。自分で塗る物を同じ光に乗せるときに使う（2 回で暗部） |
| `Face(expression='neutral', mix_to=None, mix=0.0, eye_glow=1.0, glow_max=1.0, eyelid=0.0, eyelid_lr=None, look=(0,0), dial=128.0, screen_on=False)` | 表情（`EXPRESSIONS` = neutral・surprised・sad・happy・determined・sleep）。`mix_to`・`mix` で中割り |
| `Secondary(antenna_bend=(0,0), antenna_droop=0.0, scarf_wind=(0,0,0), scarf_phase=0.0, scarf_flutter=0.0, antenna_bend_tip=(0,0))` | アンテナとマフラーの遅れの動き |
| `Prop(kind, attach='world', offset=(0,0,0), rot=(0,0,0), size=None, screen_color=None)` | 小道具 `phone`・`parcel`・`shopping_bag`。attach は `hand_L`・`hand_R`・`torso`・`head`・`pelvis`・`world`。置き方の型: `PHONE_HOLD`・`PHONE_UP`・`PHONE_ON_LAP`・`HUG_PARCEL`（`Prop(**PHONE_UP)`） |
| `Pose()` | `root_pos`・`root_rot`(yaw, pitch, roll)・`leg_shift`・`rot`。`.set(joint, pitch, yaw, roll)`・`.set_both(base, ...)`・`.fk()`・`.reach(side, target, pole=None)`（2 本の骨の IK）・`.look_at(target, amount=1.0)`・`.hand_center(side)`・`.lowest_point()`・`.stand_on(ground_y=0.0)`・`.copy()`。関節は `JOINT_NAMES` |
| `pose_stand()`・`pose_sit_step(step_height=0.30, edge_z=0.10)`・`pose_sit_hold_phone(step_height)`・`pose_sit_hold_phone_up(step_height)`・`pose_phone_on_lap(step_height)`・`pose_hug_box()`・`pose_walk(phase, stride_deg=22)`・`pose_lie_on_grass()`・`pose_run(phase, stride_deg=34)` | 名前つきのポーズ（`NAMED_POSES`）。歩き・走りは 8 枚（phase = k/8） |
| `lerp_pose(a, b, t)`・`ease(t)`・`key_interp(keys, t)`・`drawing_t(frame, n_frames, twos=True) -> (drawing_index, t)` | 中割り。`key_interp` は区間ごとに出と入りを遅くする（手描きの間） |
| `rise_keys(step_height)`・`rise_from_sit(t, step_height)`・`open_sliding_door(t, handle_world, slide=0.38)`・`receive_box(t, box_from) -> (pose, Prop)` | 動きの型（予備動作・行き過ぎ入り） |
| `spring_lag(points, stiffness=55.0, damping=7.0, fps=30.0, substeps=8)`・`lag_to_secondary(lag, head_R, gain_antenna=350.0, gain_scarf=5.0, base=None)` | 頭の動きからアンテナとマフラーの遅れを作る（決まったばね） |
| `render(pose, cam, light=None, *, face=None, sec=None, props=(), overgrowth=0.0, nest=0.0, drawing_index=0, receivers=(), ss=2, line_scale=1.0, point_lights=(), clip_near=None, hide=(), moss_detail=0.0, antenna_part=0.0) -> RobotFrame` | 1 枚描く。`receivers` = 影を受ける箱 `(xmin, ymin, zmin, xmax, ymax, zmax)`、`point_lights` = `((世界の点, r0_m), ...)`、`hide` = 描かない部品名、`overgrowth`・`nest` = 苔と巣の育ち 0..1 |
| `RobotFrame` | `rgba`（ストレート α、塗り＋線）・`line`・`emissive`（足す光）・`alpha`・`depth`（空は +inf）・`shadow`（receivers への影、無ければ None）・`masks`（`phone_screen`・`key_shade`・`point_lit_<i>`）・`anchors`（名前 → 画素 [x, y]、`<名前>_depth`、`phone_screen` は 4 隅、`nest`・`nest_rim`）・`bbox`・`timings`。`.over(bg, add_emissive=True)` |
| `MOSS_ANCHORS`・`antenna_rest_points(W)` | 苔の位置（体に固定）、静止したアンテナの点 |

単位と向き: 世界は m・右手系・+Y 上・床 y=0。立ったロボは頭のてっぺん ~0.995 m、アンテナの玉 ~1.14 m。関節角は度で R = Ry(yaw)·Rx(pitch)·Rz(roll)。+pitch は前を下へ（うなずく・前かがみ・垂れた腕は後ろへ）。`_R` の関節は yaw と roll を左右反転するので、同じ数で左右対称になる。止めの間は 1 回描いて使い回し、止めの間にカメラが動くときは描き直さず、描いた層を動かす（描き直すと線が少し変わる）。

### `lib/bird.py`

| 名前 | 意味 |
|---|---|
| `draw_bird(pose='perch', size_px=90, drawing_index=0, facing=1, light=(-0.55,0.75,0.45), shadow_mult=(1,1,1), ss=3) -> (rgba, info)` | 1 枚描く。`POSES` = perch・head_turn・hop・peck・flap0・flap1・flap2（羽ばたきは 3 枚）。`size_px` = 尾の先からくちばしの先までの出力 px（40〜300）。`info` = `foot`・`eye`・`beak`（タイルの中の画素）・`size` |
| `draw_chick(size_px=60, gape=0.0, tilt=0.0, blink=False, drawing_index=0, facing=1, light, shadow_mult, ss=3) -> (rgba, info)` | ひなの頭と首（`info['foot']` = 首の下。巣の縁で隠す） |
| `sheet(path)` | 確認用の一覧 |

`info['foot']` が止まる点（ロボの `anchors['nest']`・手・スマホ）に来るように貼る。影は `robot.shadow_color` で、ロボと同じ光に乗る。

### `tools/sfx_synth.py`（48 kHz・numpy と scipy だけ・種は固定）

| 名前 | 意味 |
|---|---|
| `SR = 48000`・`rng(seed)`・`tvec(dur)`・`silence(dur, ch=1)` | 基本 |
| `bp(x, lo, hi, order=4, zero_phase=False)`・`lp(x, fc, order=4)`・`hp(x, fc, order=4)`・`env_exp(n, t60)`・`env_ar(n, att, rel, curve=1.0)`・`fade(x, fin=0.002, fout=0.01)` | フィルターと包絡 |
| `place(dst, src, t0, gain=1.0)`・`pan(mono, p)`・`to_stereo(x)`・`unit_peak(x)`・`peak_norm(x, dbfs=-3.0)` | 置く（その場で足す）・定パワーのパン（p は -1 左 .. +1 右、配列で動かせる）・正規化 |
| `kweight(x)`・`lufs_integrated(x)`・`lufs_momentary_max(x)`・`lufs_short_series(x, hop=0.1)` | 音の大きさ（ITU-R BS.1770-4） |
| `shaped_noise(dur, mag_fn, seed, ch=1, nfft=2048, hop=512, loopable=False)`・`smooth_random(t, rate_hz, seed, lo=0.0, hi=1.0)`・`loop_seamless(x, xfade=1.0)` | STFT で形を作るノイズ・ゆっくりした乱れ・つなぎ目の無いループ |
| `resonator(x, f, t60, gain=1.0)`・`modal(exc, freqs, t60s, amps)`・`contact_pulse(dur, tau, n_total=None, noise_amt=0.0, seed=0)` | 当たる音（共鳴の足し合わせ） |
| `make_ir(rt60=0.5, ...)`・`ir_preset(name)`・`reverb(x, preset, wet=0.25, dry=1.0)`・`tail_pad(x, sec)`・`distance(x, metres, ref=1.0)` | 作った残響（`genkan`・`street`・`far`・`train`・`plate`・`veranda`）と距離 |
| `tone(freq_traj, amp_env, harmonics=(1.0,), phase0=0.0)`・`soft_square(freq_traj, amp_env, n_odd=5, roll=1.6)` | 音程のある音 |
| `unit(fn_out)` | (信号, 当たりの時刻) の組から信号だけ取る |
| レシピ | 時計（`clock_tick`・`clock_accel`）、鳥（`bird_chirp`・`songbird_phrase`・`mejiro_call`・`mejiro_warble`・`swallow_twitter`・`flyby`・`crow_caw`・`chick_peeps`・`wing_beat(s)`・`flock_takeoff`・`tiny_feet`）、ロボ（`metal_footstep`・`run_step`・`robot_beep`・`sad_beep`・`happy_beep`・`power_up`・`power_up_fit`・`servo_whirr`・`joint_creak`・`eyelid_shutter`・`lamp_flicker`・`antenna_boing`・`body_shiver`・`mitten_touch`・`hop_thump`）、物（`paper_*`・`hinge_creak`・`sheet_metal_clank`・`mailbox_open`・`peck_glass`・`peck_sequence`・`screen_wake`・`screen_hum`・`sliding_door*`・`box_*`・`intercom`・`furin`・`debris_fall`・`dust_rustle`・`crumb_patter`・`cloth_rustle`・`page_whoosh`・`rail_clack`）、環境（`wind_gust`・`wind_bed`・`rain_roof`・`room_tone`・`town_far`・`sea_waves`・`train_interior`・`westminster_far`・`scatter_calls`）、虫（`minmin_phrase`・`aburazemi_chorus`・`higurashi`・`suzumushi`・`korogi`）。いくつかは (信号, 当たりの時刻 s) を返す |

誰も耳で聞いていない（この合成音を作った Claude は音を聞けない）。数値と波形だけで作ったので、自然かどうかは人の耳で決める。

### `tools/mix_audio.py`

```
python tools/mix_audio.py [--music primary|alt] [--defaults-only] [--no-crow]
```

- 読む: `audio/sfx/index.json` と `audio/sfx/*.wav`（`make_library.py` が作る。**読み込んだ時点で index.json が要る**）、`audio/amb/<ID>.wav`（＋ `S04_*.wav`・`night_outside.wav`）、`audio/music_edit.wav`（alt は `music_edit_alt.wav`。ちょうど `LEN` 秒・48 kHz）、`renders/<ID>_cues.json`、`@名前` の音 = `BUNDLED_SFX_DIR`（既定: hyperframes プラグインの同梱 SFX）の `<名前>.mp3`。
- 書く: `audio/mix.wav`（48 kHz・ステレオ・24bit）、`audio/stems/{music,amb,sfx}.wav`（32bit float・リミッター前・全体の音量を掛けた後）、`audio/cue_sheet.md`（きっかけ 1 つずつ何になったか）、`audio/analysis/mix_report.json`、`audio/analysis/mix_spectrogram.png`、`review/audio_overview.png`。alt は `_alt` 付き。標準出力に要約の JSON 1 行と `note:` の行（assemble.py が読む）。

きっかけのファイル `renders/<ID>_cues.json`（ショットのスクリプトが書く。ID がショット表にあるファイルだけ読む。`S07b_v2_cues.json` などは「無視した」と一覧に出る）:

```json
{"shot": "S01", "fps": 30, "frames": 150, "global_start_frame": 0,
 "events": [{"frame": 32, "sfx": "swallow_flyby"}, {"frame": 70, "sfx": "robot_step_stone_3", "gain_db": -3, "pan": 0.2}],
 "holds": [[0, 35, "door"], [50, 80, "clock"]],
 "notes": "ambience: town_far_loop + sea_waves_loop"}
```

- フレームはショットの中の 0 から、`fps`（無ければ 30）で数える。
- `events`: 1 件 = `frame`（または `frames: [...]`）＋ 名前（`sfx`・`key`・`name`・`file` のどれか。パスと拡張子は落とす）＋ 任意で `gain_db`・`pan`（-1 左 .. +1 右）。`events` があると、そのショットの予定の効果音を**全部置き換える**（環境音は残る）。名前の引き方（この順）: ループの名前（環境音の層として扱い、二重にしない）→ 時計の音（1 本の時計のアクセント）→ S07b のレール → 素材集のファイル名（無ければ番号だけ違う同じ名前。ただし素材集に無く `KEYMAP` の音のキーと同じ名前ならそちら）→ `KEYMAP` のキー → 名前が近いキー（「推測」として一覧に出す）→ どれでもなければ無音にして **UNMAPPED CUES** に出す（黙って捨てない）。
- `events` 以外のキー: パス（`door_slide`・`tap.touch_down`・`bird.flaps`・`sound_hints.rain` など）で `KEYMAP` を引く。値は フレーム・フレームの列・`[start, end]`・`[start, end]` の列・dict や dict の列（下のキーをたどる。`frame`/`at`/`start`/`f` と `end`/`to`/`stop`）・一部のヒントは「... 100-150」という文字列。当たりの音は素材集の `hit_s`（測った当たりの時刻）をそのフレームに合わせる（先に鳴らし始める）。区間の音は `[start, end]` に長さを合わせる。それ以外はそのフレームから鳴らす。`events` があるショットでは、ほかのキーは絵の時刻として扱う（環境音と時計の制御だけ効く）。
- 音にならないキー: `shot`・`fps`・`frames`・`global_start_frame`・`id`・`version`・`clock`・`notes`・`note`・`camera*`・`holds`・`screen*` など（`KEYMAP` で「metadata」「silence」「covered by」と決めてある）。
- `holds`: `[[start, end(, 名前)], ...]`。assemble.py が「わざと止めた所」として扱い、止まった絵の検査で問題にしない。
- 規則の中の音の名前: 素材集の名前、`gen:<名前>`（`GEN`: 区間に合わせてその場で合成）、`@<名前>`（同梱の mp3）、`cyc:<頭>:<n>`、`step:`（そのショットの床の足音）、`hop:`。
- 素材集の目録 `audio/sfx/index.json`: 1 件 = `file`・`kind`（`oneshot` / `loop`）・`channels`・`seconds`・`hit_s`・`peak_dbfs`・`lufs_i`・`lufs_m_max`・`use`。

音の大きさ（値の正本はコードの定数）: 全体は integrated **-16.0 LUFS** にそろえ、真のピークは **-2.0 dBTP 以下**（4 倍オーバーサンプリング。仕様は -1.5 dBTP 以下）。リミッターはどこでも 2.0 dB まで（`LIMITER_BUDGET_DB`。超えそうなら効果音を下げるか曲を一瞬下げる）。曲は混ぜる前に -17 LUFS。環境音は場所ごとの integrated（`BED_LUFS`、-28.5〜-41）。効果音は種類ごとの瞬間最大 LUFS（`STEM_TARGETS`、無ければ -30）、1 音のピークは -5 dBFS まで（例外は `PEAK_CAP`）。素材集は 1 発の音がピーク -3.0 dBFS、ループと環境音が -23.0 LUFS（`make_library.py`）。曲の太鼓などで integrated より 15 dB 以上飛び出す所は `music_edit.py` が小さく下げる（`PEAK_PLR_MAX`）。

### `tools/assemble.py`

```
python tools/assemble.py [--draft] [--skip-mix] [--no-small] [--name NAME]
```

- 本番: `SHOTS` の全ショットが `renders/<ID>.mp4` にそろい、正しくなければ止まる（exit 2）。`--draft`: 無い・合わないショットを暗い仮の札（`out/draft_cards/`）にしてつなぐ。出力の名前に `_draft` が付く。
- 先に `tools/mix_audio.py` を走らせる（`--skip-mix` で今の `audio/mix.wav` を使う）。`mix.wav` が 48 kHz・ステレオ・3,840,000 サンプルでなければ止まる。
- `--name`: 出力の名前（既定は作品フォルダの名前）。`--no-small`: 小さい版を作らない。
- 1 回の読み込み・1 回の書き出し（2 つの出力を 1 つの ffmpeg で作る）。入力のショットは APFS の複製（`cp -c`）を `out/.snap/` に取ってから使い、終わったら消す（書き出し中に別の誰かが描き直しても入力が変わらない）。

### `tools/bg_window_cherry.py`

| 名前 | 意味 |
|---|---|
| `paint_window_season(cam, win_glass, season, canvas_wh=(2304,1296), seed=1106)` | 小窓の層（キャンバスの大きさの RGBA・ストレート α）。`season` = spring・summer・autumn・winter・night（`SEASONS`）。`cam` = 背景の `paint.Camera`、`win_glass` = 窓ガラスの 4 隅の世界座標（`bg_genkan.win_glass_world()`） |
| `paint_cherry_view(cam, win_glass, canvas_wh, seed)` | 春の版（古い名前） |
| `paint_doorway_cherry(hw, open_box, seed=611) -> (rgb 掛け済み (bh,bw,3), alpha (bh,bw), (bx, by))` | 戸口の外の逆光の桜。`(bx, by)` に合成する |
| CLI（引数なし） | `review/window_seasons_v2.png` に初版との比べ（玄関のキャッシュが要る。キャッシュには書かない） |
| `--promote-dry-run` / `--promote` | この作品で 1 回だけ使った移行の道具。新しい作品では使わない |

描き方の要点: 季節ごとに別の枝を描くと季節替えの溶暗で枝が変形して見えるので、枝・節・花の付く所を `seed` で 1 つに固定し、季節では枝に付くものだけを替える。木は窓の画素の箱の中を 4 倍で描き（掛け済み）、面積平均で縮める。

## 書き出しの決まり

- **ショット**: `renders/<ID>.mp4` = 1920×1080・30fps・H.264（libx264・`-preset slow`・`-tune animation`・CRF 12）・yuv420p・音なし・ショット表どおりのフレーム数ちょうど（`core.render_video` / `FFmpegWriter`）。色のタグは付けない（ffmpeg が BT.601 の行列で変換する。つなぐときに BT.709 へ直す）。書きかけを読ませないため、`renders/<ID>.tmp.mp4` に書いてから `os.replace` するショットもある（S05a・S05b・S06a など）。
- **確認用**: `review/<ID>_sheet.png` = 等間隔 12 コマ（`core.sample_indices(N, 12)`）を 4 列・幅 480 で並べ、`f<番号>` のラベル。要のコマ（たいてい 3 枚）を原寸で `review/<ID>_f<番号>.png`（S01・S07a・S07b・S07d は 3 桁、ほかは 4 桁）。`--keys` で要のコマだけ描いて見るショットもある。
- **きっかけ**: `renders/<ID>_cues.json`（上の形）。描いたフレームから計算して書く。
- **つなぎ**（`tools/assemble.py`）:
  - `out/<name>.mp4` = 1920×1080・30fps・H.264 CRF 16（slow・animation）・yuv420p・BT.709 のタグ・AAC 192k・48 kHz・ステレオ・faststart・メタデータなし。
  - `out/<name>_small.mp4` = 1280×720・CRF 27・最大 2000 kbps・AAC 128k。25,000,000 バイトを超えたら、出来上がった本編から 1500 kbps で作り直す。
  - タグの無いショットは BT.601 → BT.709 に変換し、BT.709 のタグを各コマに押す（ffmpeg 9 はコマのタグを使うので `setparams`）。
  - 編集: 切り替えは全部カット。冒頭は黒から 6 コマで出る。S07a は S06c の最後の白（測った色）から 8 コマで出る。
  - `review/final_sheet.png`（2 秒ごと・8 列・タイムコード）、`review/final_transitions.png`（カットごとに「前の最後・後の 1 枚目・2 枚目」）。
  - `out/verify.json`（`_draft` 付きもある）: `mode`・`generated`・`present`・`missing_or_wrong`・`shots[]`（`id`・`path`・`start_frame`・`frames_expected`・`film_range`・`problems`・`warnings`・`convert_601_to_709`・`size_bytes`・`modified`・`snapshot`・`snapshot_source`・`probe`・`status`・`card`）・`main`（`file`・`size_bytes`・`container_duration_s`・`video{codec,width,height,fps,frames,duration_s,start_s,pix_fmt,color}`・`audio{codec,sample_rate,channels,bit_rate,duration_s,start_s}`・`av_start_offset_s`・`complete`・`loudness{integrated_lufs,lra_lu,true_peak_dbtp}`）・`freezes_over_1.5s[]` と `black_over_1.5s[]`（`start_s`・`end_s`・`seconds`・`kind`（check / intended hold / placeholder）・`shots`）・`intended_holds[]`・`mix`（`refreshed`・`summary`・`notes`・`wav`・`limiter_budget_db`・`limiter_top5`・`limiter_budget_trims`・`music_peak_taming`・`cue_files_read`・`overview_png`）・`unmapped_cues`・`heuristic_cues`・`inputs_snapshotted`・`small`（`main` と同じ形＋`under_25MB`・`note`）・`review`・`encode_seconds`・`ffmpeg_cmd`。
  - 検査: ショットごとに 1920×1080・30/1 の固定フレームレート・フレーム数・90 秒以内に書き換わっていないか・pix_fmt・SAR・音の有無・色空間。出来上がりは `TOTAL` コマ（この作品は 2400）と音の長さ・音の大きさ・1.5 秒以上止まった絵と黒（わざと止めた所は除く）。コマか音が足りなければ exit 3。
- **音の大きさの目標**: `tools/mix_audio.py` の節の「音の大きさ」のとおり（値の正本はコードの定数）。つないだ後の AAC で測った値が `verify.json` の `main.loudness`・`small.loudness` に入る。

## 元の作品から変えた所

場所に頼らないための直しだけ。ほかは 1 文字も変えていない（元のフォルダで動かしたときの結果は、s07b・s07d の一時フォルダの名前以外は同じ）。行番号は元のファイルの行。

| ファイル（元の行） | 前 | 後 |
|---|---|---|
| `tools/assemble.py`（8〜10、説明文） | `outputs (final):  out/otodoke-intro-handdrawn.mp4, out/otodoke-intro-handdrawn_small.mp4, ...` | `--name NAME` の行を足し、`outputs (final):  out/<name>.mp4, out/<name>_small.mp4, ...` |
| `tools/assemble.py`（37） | `PY = os.path.join(P, ".venv", "bin", "python")` | 同じ行の後に `if not os.path.exists(PY): PY = sys.executable`（作品フォルダに `.venv` が無いときは自分を動かしている Python で mix_audio.py を呼ぶ） |
| `tools/assemble.py`（451〜456、`main()`） | `out_main = os.path.join(OUT, f"otodoke-intro-handdrawn{suf}.mp4")`、`_small` も同じ | `ap.add_argument("--name", default=os.path.basename(P), help=...)` を足し、`f"{args.name}{suf}.mp4"`・`f"{args.name}{suf}_small.mp4"` |
| `tools/mix_audio.py`（66） | `BUNDLED = os.path.expanduser("~/.claude/plugins/cache/hyperframes/hyperframes/0.9.2/skills/media-use/audio/assets/sfx/")` | `BUNDLED = os.environ.get("BUNDLED_SFX_DIR") or os.path.expanduser("...同じ...")`（1 行の注釈つき。版の番号が入った場所なので、環境変数で差し替えられるように） |
| `shots/s07b.py`（40） | `os.path.join(tempfile.gettempdir(), "otodoke_s07b")` | `os.path.join(tempfile.gettempdir(), os.path.basename(P) + "_s07b")` |
| `shots/s07d.py`（37） | `os.path.join(tempfile.gettempdir(), "otodoke_s07d")` | `os.path.join(tempfile.gettempdir(), os.path.basename(P) + "_s07d")` |

ほかのファイルは、もともと根を `os.path.dirname(...(__file__))` で決めていたので変えていない（絶対パスは無かった）。

## 既知の弱点

- **mix_audio.py は読み込んだ時点で `audio/sfx/index.json` を読む**ので、素材集の無い新しい作品では `--help` も通らない（FileNotFoundError）。先に `make_library.py --sfx` か自分の素材集で目録を作る。
- **表が中にある**: assemble.py・mix_audio.py・make_library.py・music_edit.py は 80 秒・18 ショットの表と、ショットを名指しする処理を持つ（「作品ごとに書き替える表」）。`assemble.build()` は `recs["S07a"]` を直接さわるので、S07a の無い表ではそのまま KeyError になる。表示の「/18」は固定。
- **メモリ**: `render_frames` の `initargs`（背景の層・ロボの絵）はワーカーごとに複製される。S04 は 1 ワーカー約 1.6 GB（3 本で約 5 GB）。重いショットは workers を 3〜4 にしてある（寄りは `CLOSEUP_WORKERS`、既定 4）。2304×1296 の RGBA float32 は 1 層 48 MB。
- **スレッド**: ワーカーで `OMP_NUM_THREADS=1` を設定するのは numpy を読んだ後なので効かないことがある。重いショットはファイルの先頭（numpy の import より前）で OMP・OPENBLAS・MKL・VECLIB を 1 にしている（`closeup_common.py`・`s03.py` など）。新しいショットもそうする。
- **色**: ショットの MP4 はタグなし（BT.601 の行列）。つなぎで BT.709 に直すが、ショットの MP4 をほかの道具で直接見ると色が少しずれて見える。
- **書きかけ**: `core.render_video` は出力先に直接書く。assemble.py は 90 秒以内に書き換わったファイルに注意を出し、複製を取ってから使う。`.tmp.mp4` に書いて `os.replace` する形にそろえると安全。
- **キャッシュの精度**: `save_layers` は RGB・RGBA の層を 8bit で保存する（2 次元のマスクだけ 16bit）。描いた float の値はそのままは戻らない。
- **`tools` は `__init__.py` の無い名前空間パッケージ**（`from tools import bg_genkan`）。`tools` という名前のパッケージが site-packages にあると、そちらが先に読まれる。
- **字体と素材**: macOS の `/System/Library/Fonts/`（Helvetica.ttc・Arial.ttf）を直接開く所がある。assemble.py の太字は `assets/fonts/poppins/Poppins-ExtraBold.ttf`（無ければ Arial）、`house_ext.py` は `assets/fonts/notosansjp/NotoSansJP-Variable.ttf` を前提にする。S05a・S05b・S07b・S08a は `assets/ui/` の実画面、S09 は `assets/logo/wordmark_hd.png` を読む。キットに素材は無いので、例のショットはそのままでは描けない（書き方の手本として読む）。
- **一時フォルダ**: s07b.py・s07d.py・s07b_v2.py はシステムの一時フォルダにロボの層を置く（`S07_TMP` で変えられる）。s07b_v2.py は `<一時フォルダ>/s07b_v2_layers` を毎回消して作り直すので、同じ Mac で 2 つの作品が同時に動かすとぶつかる。
- **説明と中身のずれ**: `fx.py` の説明は `'ui'` を「粒子と周辺減光だけ」と書くが、実際はにじみと色収差もかかる。
- **確認用の名前**: 要のコマの番号が 3 桁（S01・S07a・S07b・S07d）と 4 桁（ほか）で混ざっている。
- **一回きりの道具**: `bg_window_cherry.py --promote` は `tools/bg_genkan.py` の文字列を書き換え、`tmp/window_v2_staging_<pid>/` に描き直して差し替える。この作品では適用済み。新しい作品では使わない。
- **音は誰も耳で聞いていない**: 数値と波形の絵だけで決めている。曲の良し悪しと効果音の自然さは人の耳で確かめる。
