---
name: create-webapp
description: Create a full-stack web application with Next.js, TypeScript, and Tailwind CSS. Use when the user wants to build a new web app, website, or web project from scratch.
argument-hint: [app-name] [description]
allowed-tools: [Read, Write, Edit, Glob, Grep, WebSearch]
---

# Web App Creation Skill

Create a full-stack web application based on the user's requirements.

## Tech Stack

- **Framework**: Next.js (App Router)
- **Language**: TypeScript (strict mode)
- **Styling**: Tailwind CSS
- **Package Manager**: Use the one specified by the user, default to npm

## Steps

### 1. Requirements Gathering

Before writing any code, clarify with the user:
- What the app does (core functionality)
- Target users
- Key pages/features needed
- Whether a database is needed (and which one: Prisma + SQLite/PostgreSQL, Drizzle, etc.)
- Whether authentication is needed (NextAuth.js, Clerk, etc.)
- Any external APIs or integrations

### 2. Project Setup

Create the project in the user's working directory:

```bash
npx create-next-app@latest <app-name> --typescript --tailwind --eslint --app --src-dir --import-alias "@/*"
```

### 3. Project Structure

Follow this structure:

```
src/
├── app/
│   ├── layout.tsx          # Root layout
│   ├── page.tsx            # Home page
│   ├── globals.css         # Global styles
│   ├── (routes)/           # Route groups
│   │   └── [feature]/
│   │       ├── page.tsx
│   │       └── loading.tsx
│   └── api/                # API routes
│       └── [endpoint]/
│           └── route.ts
├── components/
│   ├── ui/                 # Reusable UI components (Button, Card, Input, etc.)
│   └── [feature]/          # Feature-specific components
├── lib/                    # Utility functions, API clients, constants
├── hooks/                  # Custom React hooks
└── types/                  # TypeScript type definitions
```

### 4. Coding Standards

- Use Server Components by default, add `"use client"` only when needed
- Use `fetch` with Next.js caching for data fetching in Server Components
- Use Server Actions for form submissions and mutations
- Validate inputs with Zod at API boundaries
- Use semantic HTML elements
- Ensure responsive design (mobile-first with Tailwind breakpoints)
- Add proper metadata for SEO (`metadata` export in layout/page)
- Handle loading states with `loading.tsx` or Suspense
- Handle errors with `error.tsx` boundaries
- Write code comments in English

### 5. UI/UX Guidelines

- Clean, modern design with consistent spacing
- Use Tailwind's color palette consistently
- Add hover/focus/active states for interactive elements
- Ensure accessibility (proper labels, ARIA attributes, keyboard navigation)
- Use `next/image` for optimized images
- Use `next/link` for client-side navigation
- Add smooth transitions where appropriate

### 6. Database Setup (if needed)

When a database is required:
- Default to Prisma + SQLite for prototyping
- Define schema in `prisma/schema.prisma`
- Create seed script in `prisma/seed.ts`
- Put DB client in `src/lib/db.ts`

### 7. アプリ情報ファイル

After creating the app, generate `アプリ情報.md` in the project root.
Write this file entirely in Japanese, in a readable list format. Do NOT use markdown tables.

Template:

```markdown
# <アプリ名>

<アプリの説明を1〜2行で>

作成日: YYYY-MM-DD
技術: Next.js / TypeScript / Tailwind CSS


## URL

- ローカル: http://localhost:3000
- 本番: 未デプロイ
- リポジトリ: 未作成


## アカウント・認証情報

<サービスごとにまとめる。なければ「なし」>

### <サービス名>
- URL: <ログインURL>
- メール: <メールアドレス>
- パスワード: <パスワード管理ツールの項目名（値はここに書かない）>


## APIキー

<使用しているAPIキーの場所を記載。なければ「なし」>

- <サービス名>: `.env` の `KEY_NAME`


## コマンド

- 開発サーバー: `npm run dev`
- ビルド: `npm run build`
- 本番サーバー: `npm run start`


## メモ

<その他の重要な情報>
```

**Important rules:**
- ALWAYS create this file (`アプリ情報.md`) for every new project
- Write in Japanese, use list format, do NOT use markdown tables
- Update it whenever new URLs, credentials, or services are added during the session
- Also append a summary entry to the central registry file at `~/projects/PROJECTS.md`

The central registry `PROJECTS.md` format (also in Japanese, no tables):

```markdown
# プロジェクト一覧

---

## <アプリ名>
- パス: ./<folder-name>
- ローカル: http://localhost:3000
- 本番: 未デプロイ
- 作成日: YYYY-MM-DD

---
```

If `PROJECTS.md` doesn't exist yet, create it. If it exists, append a new entry.

### 7.5. Data Integrity (if API routes exist)

When the app has entities that reference other entities (e.g. Task.tag → Tag.value):

- **Server-side validation on all mutation paths**: Never rely solely on UI controls (select dropdowns). Validate at every API endpoint (POST, PUT, bulk import) that the reference value is valid.
- **Create a shared validation helper** (e.g. `src/lib/validation.ts`) so all routes use the same logic.
- **Auto-correct common mistakes**: If the user submits a display label instead of an internal key (e.g. "Urgent" instead of "urgent"), attempt case-insensitive label-to-value resolution before rejecting.
- **User-friendly error messages**: On rejection, tell the user exactly what's wrong and list valid options. For CSV imports, include the row number and task title.
- **Protect reference deletion**: Before deleting a referenced entity (e.g. a tag), check if any records still use it. Reject with a message listing affected records.
- **CSV export clarity**: When exporting data that contains reference keys, include an adjacent human-readable label column (e.g. `tagLabel` next to `tag`) so users don't confuse internal keys with display names.
- **Document in project CLAUDE.md**: Add a "参照整合性ルール" section listing which fields are references, where validation lives, and how to add new reference fields.

### 8. After Scaffolding

Once the app is created:
1. Start the dev server and verify it works
2. Show the user how to run the app (`npm run dev`)
3. Summarize what was created and suggest next steps

## Communication

- Respond to the user in Japanese
- Write all code comments and commit messages in English
