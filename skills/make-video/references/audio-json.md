# audio.json

プロジェクト直下に置く、音のすべての指定です。`vk voice` と `vk mix` と `vk verify` が読みます。

```json
{
  "limit_seconds": 180,
  "voice": { "style_id": 1878365376, "speed": 1.1, "start": 0.25, "gap": 0.12, "tail": 1.3 },
  "lines": [
    { "id": "hook", "text": "荷物、いつ届くか分かりますか？" },
    { "id": "brand", "text": "Otodoke なら一目で分かります。", "say": "オトドケなら一目で分かります。", "gap_after": 0.6 },
    { "id": "press", "text": "ボタンを一度押すだけです。", "marks": { "tap": "一度" } }
  ],
  "sfx": [
    { "name": "whoosh-short", "line": "brand", "offset": -0.06 },
    { "name": "click", "line": "press", "mark": "tap" },
    { "name": "chime", "line": "press", "offset": 1.5 }
  ],
  "music": { "id": 33, "offset": "auto", "margin_db": 15, "lift": 2.4, "fade_out": 0.9 }
}
```

| 項目 | 意味 |
| --- | --- |
| `limit_seconds` | 尺の上限。`voice` が警告し、`verify` が不合格にする |
| `voice.style_id` | 声。既定はコハク ノーマル。一覧は `aivis-tts.py --list` |
| `voice.speed` | 話す速さ。広告は 1.1、デモ動画は 1.05、説明の長い動画は 1.0 が目安 |
| `voice.start` / `gap` / `tail` | 最初の無音 / 行の間 / 最後の余白（秒） |
| `lines[].id` | 行の名前（英小文字で始める）。場面と効果音はこれで指す。行を足しても番号のようにずれない |
| `lines[].text` | 台本の文 |
| `lines[].marks` | 行の中の言葉に付ける印。`{"tap": "一度"}` と書くと読みから位置を探す。見つからなければ止まるので、エラーの読みを見てカナで書き直す。誤差は 0.1〜0.2 秒ほどの推定 |
| `say` | 実際に読ませる文。誤読の修正用。`text` は記録と照合に使う |
| `at` | この行を始める秒。画面の操作に合わせて固定したいとき |
| `gap_after` | この行の後の間。1.2 秒以上あると音楽が自動で持ち上がる |
| `style_id` / `speed`（行ごと） | その行だけ声や速さを変える |
| `duration` | ナレーションなしの動画の長さ。ありのときは尺の下限 |
| `sfx[].name` | 効果音の名前。下の一覧から |
| `sfx[].line` + `mark` | その行の印に合わせる。これを基本にする |
| `sfx[].line` + `offset` | 行の開始（`mark` があれば印）から何秒後か。負も可 |
| `sfx[].at` | 絶対秒。台本を直すとずれるので、ナレーションなしの動画だけで使う |
| `sfx[].volume` | 省略を推奨。素材の音量を測って声より 8 dB 下（声に重なるなら 12 dB 下）に揃える |
| `music.id` | `vk music-fetch` した曲。不要なら `"music": null` |
| `music.offset` | 曲のどこから使うか。`auto` は音量が安定した区間 |
| `music.margin_db` | 声より何 dB 下げるか。既定 15、`verify` は 12 未満で警告、8 未満で不合格 |
| `music.lift` | 声のない所で音楽を上げる倍率 |

## 場面を台本に結びつける

場面の要素に秒数でなく行の名前を書きます。`vk mix` が `data-start` と `data-duration` を書き込みます。

```html
<div id="s-hook" class="clip scene" data-line="hook" data-track-index="0">...</div>
<div id="s-demo" class="clip scene" data-line="brand" data-to-line="press" data-track-index="0">...</div>
<div id="badge" class="clip" data-line="press" data-mark="tap" data-line-offset="0.1" data-track-index="3">...</div>
```

| 属性 | 意味 |
| --- | --- |
| `data-line` | この行の開始から出す。最初の行の場面は自動で 0 秒から始まる |
| `data-to-line` | この行の次の行が始まるまで出す。省略時は `data-line` と同じ。最後の行なら動画の終わりまで |
| `data-mark` | 行の中の印から出す |
| `data-line-offset` | そこから何秒ずらすか。負も可 |

**場面全体を表す要素には `class="scene"` を付けます。** `verify` はこれを見て、語りの間に場面が欠けていないかを確かめます。

アニメーションは `window.__t` の秒数で書きます。名前を間違えるとエラーで止まります。

```js
const T = window.__t;
tl.fromTo("#s-demo .title", { opacity: 0 }, { opacity: 1, duration: 0.4 }, T["brand"] + 0.1);
tl.to("#badge", { scale: 1, duration: 0.3 }, T["press.tap"]);
tl.to("#s-demo .cta", { opacity: 1, duration: 0.3 }, T["press.end"] - 0.5);
```

`T["total"]` は動画の長さです。`vk mix` の実行前は `window.__t` がないので、`vk build --no-render` を通してから確認します。

## 1 分以上の動画

場面をサブコンポジションに分けても同じ書き方で動きます（確認済み）。`index.html` の親要素に `data-line` と `class="clip scene"` を付けます。

```html
<div id="s-close" class="clip scene" data-line="close" data-composition-id="close" data-composition-src="compositions/close.html" data-track-index="0"></div>
```

場面ファイルの中のタイムラインは、その場面の開始を 0 秒として書きます。`window.__t` も読めるので、長さは `T["close.end"] - T["close"]` で求めます。

## 効果音

`whoosh-short`（素早い切り替え）、`click`（ボタン）、`pop`（要素の出現）、`ping`（数字や要点）、`chime`（前向きな締め）、`sparkle`（強調）、`notification`（通知）、`impact-bass-1`（ロゴの着地）、`typing` / `key-press`（入力）、`riser`（盛り上げ。10 秒）、`whoosh-cinematic`（大きな場面転換）、`error`（失敗）、`glitch-1` 〜 `3`。

`whoosh` は `whoosh-short` と、`click-soft` は `click` と同じファイルです。

## 作られるもの

| ファイル | 内容 |
| --- | --- |
| `assets/vo.wav`, `cues.json` | ナレーションと各行の秒数・読み仮名 |
| `assets/bgm.wav`, `assets/sfx/` | 長さに切った曲、使う効果音 |
| `CREDITS.md` | 使った素材のライセンス |
| `review/` | `verify` の結果、全体と切り替わりの一覧画像、`check` と書き出しのログ |
| `.cache/` | 声と聞き取りのキャッシュ。消しても作り直せる |
