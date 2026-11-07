---
name: app-distribution
description: TestFlight upload, App Store Connect API operations, and App Store submission. Use when the user wants to upload a build to TestFlight, submit for App Store review, manage builds, set metadata, or perform any App Store Connect operations.
allowed-tools: [Read, Write, Edit, Bash, Glob, Grep, WebSearch]
---

# App Distribution Skill

iOS アプリの TestFlight アップロード、App Store Connect API 操作、App Store 審査提出を自動化する。

## When This Skill Activates

- 「TestFlight にアップロード」「テストフライトに上げて」
- 「審査に提出」「App Store に出して」
- 「ビルド番号を上げて」
- 「スクリーンショットをアップロード」
- 「メタデータを更新」
- App Store Connect の操作全般

## Prerequisites

各プロジェクトに以下が必要:

1. **ASC API を呼ぶ小さなスクリプト**（例: `scripts/asc_api.py`。JWT の作成と GET / POST / PATCH だけ）— 各自で用意する（このリポジトリには含めていない）
2. **`ExportOptions.plist`** — Xcode エクスポート設定
3. **ASC API キー** — キー ID・発行者 ID・.p8 キーファイル（値と鍵ファイルはリポに入れず、置き場所だけをプロジェクトの CLAUDE.md に書く）

## Workflows

### 1. TestFlight Upload

```
手順:
1. ビルド番号をインクリメント（CURRENT_PROJECT_VERSION）
   - Widget 等の Extension も同じバージョンにすること
   - Info.plist で $(CURRENT_PROJECT_VERSION) を使うのがベスト
2. git commit & push
3. xcodebuild archive
4. xcodebuild -exportArchive（ExportOptions.plist 使用）
   ⚠️ EXPORT SUCCEEDED は ASC へのバイナリ送信完了のみ。TestFlight 配信完了ではない
5. ASC API でビルドが VALID になるまで待機（GET /v1/builds でポーリング）
6. 輸出コンプライアンス設定（Info.plist に ITSAppUsesNonExemptEncryption がないプロジェクトの場合）
   - PATCH /v1/builds/{buildId} で usesNonExemptEncryption: false を設定
7. アプリ固有のベータグループを取得:
   - GET /v1/builds/{buildId}/app → appId を取得
   - GET /v1/apps/{appId}/betaGroups でそのアプリのグループ一覧を取得
   ⚠️ グローバルの GET /v1/betaGroups は全アプリのグループが含まれるため使わない
8. 全 Internal Testers グループにビルドを追加:
   - POST /v1/betaGroups/{groupId}/relationships/builds
   - body: { data: [{ type: "builds", id: buildId }] }
   - 204 レスポンスで成功
9. 配信状態を確認:
   - GET /v1/builds/{buildId}/buildBetaDetail
   - internalBuildState: IN_BETA_TESTING を確認
10. IN_BETA_TESTING 確認後に「TestFlight 配信完了」と報告
```

### 2. App Store Submission

```
審査提出に必要な項目:
- [x] ビルドの選択
- [x] 年齢レーティング（全項目設定必須、型に注意: string="NONE" vs bool=False）
- [x] カテゴリ設定
- [x] Copyright 設定
- [x] コンテンツ権利宣言
- [x] 価格設定（appPriceSchedules API）
- [x] スクリーンショット（iPhone 6.7" + iPad Pro 12.9" 必須）
- [x] アプリの説明・キーワード
- [x] サポート URL
- [x] 審査用連絡先・テスト手順
- [ ] プライバシーデータ使用量 ← API 非対応、Web ポータルで手動設定
```

### 3. Screenshot Upload

```
iPhone 6.7": 1290x2796（APP_IPHONE_67）
iPad Pro 12.9": 2048x2732（APP_IPAD_PRO_3GEN_129）

手順:
1. スクリーンショットセットを作成（POST /appScreenshotSets）
2. スクリーンショット予約を作成（POST /appScreenshots）
3. uploadOperations で返された URL にチャンクアップロード
4. uploaded=true で PATCH してコミット
```

## ASC API Reference

### Authentication
- JWT (ES256) トークン、20分有効
- キー ID・発行者 ID・.p8 キーファイルが必要

### Key Endpoints

| 操作 | メソッド | エンドポイント |
|------|----------|---------------|
| アプリ一覧 | GET | /v1/apps |
| ビルド一覧 | GET | /v1/builds |
| バージョン確認 | GET | /v1/apps/{id}/appStoreVersions |
| ビルド選択 | PATCH | /v1/appStoreVersions/{id}/relationships/build |
| 年齢レーティング | PATCH | /v1/ageRatingDeclarations/{id} |
| カテゴリ設定 | PATCH | /v1/appInfos/{id} |
| 価格設定 | POST | /v1/appPriceSchedules |
| スクリーンショット | POST | /v1/appScreenshotSets, /v1/appScreenshots |
| 審査提出 | POST | /v1/reviewSubmissions + /v1/reviewSubmissionItems |
| ベータグループ | POST | /v1/betaGroups/{id}/relationships/builds |

### Age Rating Attributes (型に注意)

**String 型** (値: "NONE", "INFREQUENT_OR_MILD", "FREQUENT_OR_INTENSE"):
- alcoholTobaccoOrDrugUseOrReferences, contests, gamblingSimulated
- horrorOrFearThemes, matureOrSuggestiveThemes, medicalOrTreatmentInformation
- profanityOrCrudeHumor, sexualContentGraphicAndNudity, sexualContentOrNudity
- violenceCartoonOrFantasy, violenceRealistic, violenceRealisticProlongedGraphicOrSadistic
- gunsOrOtherWeapons

**Boolean 型**:
- gambling, unrestrictedWebAccess, lootBox
- parentalControls, healthOrWellnessTopics, userGeneratedContent
- ageAssurance, messagingAndChat, advertising

### Review Submission (新 API)

旧 `appStoreVersionSubmissions` は非推奨。以下を使用:
```
1. POST /v1/reviewSubmissions (app relationship)
2. POST /v1/reviewSubmissionItems (version relationship)
3. 状態が READY_FOR_REVIEW → WAITING_FOR_REVIEW に遷移
```

### Price Schedule (無料アプリ)

```python
# 無料の場合、appPricePoints で customerPrice=0 のポイントを使用
POST /v1/appPriceSchedules
{
    "data": {
        "type": "appPriceSchedules",
        "relationships": {
            "app": {"data": {"type": "apps", "id": APP_ID}},
            "baseTerritory": {"data": {"type": "territories", "id": "JPN"}},
            "manualPrices": {"data": [{"type": "appPrices", "id": "${price1}"}]}
        }
    },
    "included": [{
        "type": "appPrices",
        "id": "${price1}",
        "relationships": {
            "appPricePoint": {"data": {"type": "appPricePoints", "id": FREE_PRICE_POINT_ID}}
        }
    }]
}
```

## Known Limitations

1. **プライバシーデータ使用量**: API 非対応。App Store Connect Web ポータルで手動設定が必要
2. **iPad スクリーンショット**: iPad シミュレーターで XCUITest がクラッシュする場合がある。iPhone でテストを実行し、iPad は simctl screenshot で個別に撮影する
3. **ビルド番号**: Widget Extension の CFBundleVersion も親アプリと一致させる必要がある（$(CURRENT_PROJECT_VERSION) を使用）
4. **ビルド処理待ち**: アップロード後、VALID になるまで数分〜数十分かかる。filter[app] ではなく全ビルドから検索する方が確実
5. **TestFlight 配信**: `xcodebuild -exportArchive` の `EXPORT SUCCEEDED` は ASC へのアップロード完了を意味するだけで、テスターへの配信とは異なる。ベータグループへの追加 + `IN_BETA_TESTING` 確認まで必須
6. **ベータグループ取得**: グローバル `/v1/betaGroups` エンドポイントは全アプリのグループを返す。別アプリのグループIDを使うと 403 エラーになる。必ず `/v1/apps/{appId}/betaGroups` を使用

## Error Handling

| エラー | 原因 | 対処 |
|--------|------|------|
| 403 appStoreVersionSubmissions | 旧 API | reviewSubmissions を使用 |
| 409 ATTRIBUTE.UNKNOWN | 不正なフィールド名 | API ドキュメントで正しい名前を確認 |
| 409 ATTRIBUTE.TYPE | 型の不一致 | string vs bool を確認 |
| 409 STATE_ERROR | 必須項目の未設定 | associatedErrors で詳細を確認 |
| CFBundleVersion mismatch warning | Extension のバージョン不一致 | Info.plist で $(CURRENT_PROJECT_VERSION) を使用 |
| 403 betaGroups | 別アプリのグループIDを使用 | /v1/apps/{appId}/betaGroups でアプリ固有のグループを取得 |

## Template: New Project Setup

新しいプロジェクトで ASC 操作を有効にするには:

1. App Store Connect API を呼ぶ小さなスクリプトを各自で用意する（このリポジトリには含めていない。Prerequisites の 1）。キー ID・発行者 ID は環境変数などで渡し、.p8 はリポの外に置く
2. `ExportOptions.plist` を作成（teamID、signingStyle を設定）
3. プロジェクトの CLAUDE.md に以下を追加:

```markdown
## App Store Connect
- App ID: (ASC API で確認)
- Bundle ID: com.example.AppName
- チーム ID: <Apple Developer のチーム ID>
```
