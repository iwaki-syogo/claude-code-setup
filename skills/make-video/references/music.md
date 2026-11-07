# 音楽の出どころ

曲を増やす前に読みます。「無料」と「広告に使える」は別のことです。

## 使ってよい: Mixkit（Envato 運営）

Stock Music Free License の全文を 2026-11-03 に確認しました。https://mixkit.co/license/#musicFree

- 許可: 商用・非商用。ウェブと SNS、動画配信、ポッドキャスト、広告での使用（"including internet-based video on demand services, podcasts and advertisements"）。表記は不要。
- 禁止: CD/DVD、ゲーム、テレビ・ラジオ放送、リミックスや音楽だけの作品への組み込み、自作と偽ること、権利管理サービス（Content ID など）への登録。
- 申し立て: YouTube で申し立てが来たら team@mixkit.co に転送する、と書かれている。**来ないとは保証されていない。**
- 規約本体 https://mixkit.co/terms/ （2025-10-02 版）: 無保証、第三者の権利の確認は利用者の責任。
- 取得: ログイン不要。一覧ページの JSON に曲の URL とライセンス名がある。`vk music-fetch` は `Mixkit Stock Music Free License` 以外を拒否する。

テレビ CM にするなら Mixkit の曲は使えません。曲を替えます。

規約は変わります。広告に出す前に、上のページが変わっていないか見直します。

## 使わない

- **Pixabay の曲:** ライセンス自体は商用可だが、確かめた 8 曲のうち 7 曲が「Content ID Registered」、残る 1 曲は AI 生成だった。広告に申し立てが来るおそれがある（2026-11-03）。
- **HeyGen の音楽カタログ:** 理由は SKILL.md の「やらないこと」。
- **MusicGen（手元での AI 生成）:** 公開モデルは非商用ライセンスのはずで（使う前に要確認）、未導入。
- **FreePD:** 閉鎖済み。

## 新しい出どころを足すとき

1. ライセンスの全文を読む。一覧ページの要約で済ませない。一部のサイトはモーダルに本文を出すので、取得できなければ画面を撮って読む
2. 「広告」「Content ID」「再配布」の記載を確かめる
3. ここに日付つきで書き、`videokit.py` の取得処理と `CREDITS.md` の文言を足す

## 曲の選び方

`vk music-search --genre "Corporate Music"` でジャンルを絞り、`--local` で取得済みの曲とテンポを出します。タグは corporate、happy、upbeat、business、electronic、ambient などです。`music-fetch` は音量の安定した区間、テンポ、歌の疑いを記録します。whisper が 30 秒で 9 語以上を聞き取ったら歌入りを疑い、ナレーションの下では避けます（器楽でも数語は誤検出します）。Claude は曲を聞けないので、選定は仮決めで、最後はユーザーの耳で決めます。

| id | 曲 | 備考 |
| --- | --- | --- |
| 33 | Motivating Mornings / Ahjay Stelino | 約 122 BPM。アプリの紹介動画の主案として使った（2026-11-03） |
