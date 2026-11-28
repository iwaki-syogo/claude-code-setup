# video skill — 変更記録 / Changelog

## zod 3 → 4（入力の検査に使う部品の更新）

入力を確かめる部品 zod を `^3.25.76` から `^4.6.6`（lock では 4.6.7）に上げました。公開の警告 [GHSA-mrhx-c7xc-m3w5](https://github.com/advisories/GHSA-mrhx-c7xc-m3w5) の直しです。

### 変わらない所

- エラーの外枠は同じです。入力が間違っているときは、今までどおり終了コード 1 で、stderr に 1 行の JSON `{"status":"error","error":"..."}` を出します。
- `error` の中身は、今までどおり「問題の一覧」を JSON の文字列にした物です。
- このスキル自身が書いた文（例: ``path contains `..` traversal segment``・```every` and `count` are mutually exclusive``・URL や宛先の確かめの文）は変わりません。
- 普通の範囲の値（`extract-frames` の `count`・`maxFrames`（上限 1000）、`speed` の `rate`（0.25〜4）など）の受け付けは変わりません。

### 変わる所

1. **`error` の中の問題の形と、zod の既定の文**

   | 例 | 前（zod 3） | 後（zod 4） |
   |---|---|---|
   | 文字列の所に数字 | `Expected string, received number`（`received` の欄あり） | `Invalid input: expected string, received number`（`received` の欄なし） |
   | 必須の項目が無い | `Required` | `Invalid input: expected string, received undefined` |
   | 選べる値の外（例 `format: "mp3"`） | code `invalid_enum_value`・`Invalid enum value. Expected ..., received 'mp3'` | code `invalid_value`・`Invalid option: expected one of "txt"\|"srt"\|"vtt"\|"json"` |
   | 上限を超える（例 `rate: 10`） | `Number must be less than or equal to 4` | `Too big: expected number to be <=4`（`origin` の欄が増える） |

2. **受け付ける数値の範囲が少し狭くなります**（どちらも普通の使い方では来ない値です）
   - `understand` の `maxFrames` に、安全な整数の範囲（`Number.MAX_SAFE_INTEGER`）を超える値を渡すとエラーになります（前は通っていました）。
   - `extract-frames` の `every` に無限大（JSON の `1e999` など）を渡すとエラーになります（前は通っていました）。

### 利用者がすること

- **組み立て直しが要ります。** `dist/` は git に入っていないので、更新を取り込んだ後に次を実行してください。

  ```bash
  cd ~/.claude/skills/video && pnpm install && pnpm build
  ```

- `error` の中の文や `code`・`received` の欄を読んで分岐している呼び出し側があれば、上の表に合わせて直してください。外枠（`status` が `"error"` か）だけを見ているなら、直しは要りません。

### 戻し方

zod 3 に戻すときは、**依存を変えたコミット `73962b528546cdb250e9aab19780a9955a43111a`**（`package.json` と `pnpm-lock.yaml` の zod を変えた物）を `git revert` で打ち消してください。

- この変更記録を足したコミットは説明の文だけです。それだけを打ち消しても、依存は zod 4 のまま戻りません。
- 依存を戻した後も、利用者の手元の `dist/` は古いままです。上と同じく `cd ~/.claude/skills/video && pnpm install && pnpm build` で組み立て直してください。
- 戻すと、警告 GHSA-mrhx-c7xc-m3w5 の対象に戻ります。

---

### English summary

- **What**: zod `^3.25.76` → `^4.6.6` (4.6.7 in the lockfile) to fix GHSA-mrhx-c7xc-m3w5.
- **Unchanged**: the error envelope (`{"status":"error","error":"..."}` on stderr, exit code 1), the fact that `error` is a JSON-encoded list of issues, this skill's own messages, and the accepted ranges of normal values.
- **Changed**: the shape and default wording of zod's issues inside `error` (e.g. `Required` → `Invalid input: expected string, received undefined`; `invalid_type` issues usually no longer carry a `received` field; `invalid_enum_value` → `invalid_value`; `too_big` gains an `origin` field). `understand.maxFrames` now rejects integers beyond the safe-integer range, and `extract-frames.every` now rejects infinity.
- **Action**: rebuild (`pnpm install && pnpm build` in the skill folder). Update any caller that parses zod's issue text or fields.
- **Rollback**: to go back to zod 3, `git revert` the dependency commit `73962b528546cdb250e9aab19780a9955a43111a` (the one that changes zod in `package.json` and `pnpm-lock.yaml`). Reverting only the commit that added this changelog does not change the dependency. After reverting the dependency commit, rebuild (`pnpm install && pnpm build` in the skill folder), because the existing `dist/` stays as it was. This brings the advisory back.
