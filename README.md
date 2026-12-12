# AI Agent Builder

AI Agent Builder は、自然な言葉で書いた依頼を **Agent Skill** に変換します。Agent Skill とは、Claude Code・Codex・Cursor
などの AI コーディングツールがインストールして使える小さなパッケージ（`SKILL.md`、Python スクリプト、ユニットテスト、
評価ケース）です。Skill は利用者が選んだモデル（既定はローカルの Ollama）が作成し、静的チェックを受け、隔離された
Docker サンドボックスで実行され、実際の失敗をもとに修正されます。最終的な状態（ステータス）はチェックの結果だけで
決まり、モデルが決めることはありません。

![概要](docs/screenshots/overview.png)

> 英語版：[README.en.md](README.en.md)。詳細ドキュメント（docs/ 以下）の多くは英語です。日本語のクイックスタート: [docs/ja/QUICKSTART.md](docs/ja/QUICKSTART.md)

## 目次

[ビジョン](#ビジョン) · [課題](#課題) · [主な機能](#主な機能) · [Skill 生成の仕組み](#skill-生成の仕組み) ·
[静的検証](#静的検証) · [サンドボックス](#docker-サンドボックス) · [自動修正](#自動修正) · [ステータス](#ステータス) ·
[verified の意味と限界](#verified-が意味することしないこと) · [スクリーンショット](#スクリーンショット) · [アーキテクチャ](#アーキテクチャ) ·
[技術スタック](#技術スタック) · [前提条件](#前提条件) · [インストール](#インストール) · [環境設定](#環境設定) ·
[バックエンドの起動](#バックエンドの起動) · [フロントエンドの起動](#フロントエンドの起動) · [テスト](#テストの実行) ·
[Skill の生成とエクスポート](#skill-の生成とエクスポート) · [API](#api-エンドポイント) · [セキュリティモデル](#セキュリティモデル) ·
[ワークフロー](docs/workflows.md) · [VS Code 拡張機能](apps/vscode/README.md) · [デモモード](#デモモード) ·
[NAS Project Memory](#nas-project-memorysimulation) · [制限事項とロードマップ](#制限事項とロードマップ) ·
[リポジトリ構成](#リポジトリ構成) · [ライセンス](#コントリビューションとライセンス)

## ビジョン

生成されたコードには根拠が伴うべきです。AI ツールが利用者のプロジェクトで実行する Skill は、何をチェックしたか、何が
合格し、何が失敗し、何がまだテストされていないかを示すべきです。そうすれば、人が信頼するかどうかを判断できます。

## 課題

言語モデルに「コードの中から X を見つけるツール」を頼むと、一見正しそうなコードが返ってきます。それが本当に動くのか、
空の入力を扱えるのか、説明どおりの動作をするのかは、たいてい後になって利用者のマシンで判明します。AI Agent Builder は
その発見をビルドの段階に移します。Skill はエクスポートできるようになる前に、サンドボックスの中でテストと評価ケースに
対して実行されます。

## 主な機能

- 自然言語の依頼から完全な Skill パッケージを作成。既定はローカルモデル（API キー不要、クラウド不要）。自分のキーで
  OpenAI 互換サーバーを使うこともできます。無料かつオープン：有料プランなし、機能制限なし、テレメトリなし。
- すべてのパッケージを静的検証：構造、マニフェスト、スキーマ、危険な指示、シークレット、Python のポリシー。
- ユニットテストと評価ケースを、厳しく制限された Docker コンテナで実行。
- 実際の失敗（静的チェック、トレースバック、失敗したケース）を与える、回数に上限のある修正ループ。
- 客観的なステータス（`validation_failed`・`validated`・`verified`）と、バージョンごとの完全なレポート。
- Studio UI：パイプラインのライブ表示、コードワークスペース、実際のファイルから作られる **Skill Flow** 図、バージョン別の
  評価、Claude Code・Codex・Cursor 向けのインストールコマンド付きエクスポート。英語と日本語に対応。
- 公開用 **デモモード**：匿名で互いに隔離された訪問者セッション（利用制限付き）を、作者のマシンから提供。
- **NAS Project Memory ハーネス（SIMULATION）**：UGREEN Skill のワークフローを、許可されたローカルフォルダ上で読み取り専用・
  決定的に実行。回答には引用が付き、根拠のない引用はレビュアーが却下します。NAS への接続ではありません。
- **業務ワークフロー**（[docs/workflows.md](docs/workflows.md)）：自動化を自然言語で説明するか、ビジュアルなノードエディタで
  組み立てます（トリガー、Skill、AI ステップ、データ変換、条件分岐、API リクエスト、データベース、通知、出力）。4 層の
  決定的な検証（静的・セキュリティ・テスト実行・人による承認）、変更不可のバージョン、ノード単位の結果と MOCKED 表示付きの
  テスト実行、承認済みの本番実行、実行履歴、n8n のインポート／エクスポート。ワークフローの Skill ノードは、`/v1` API と
  同じサンドボックス経路で実際の Skill を実行します。
- **VS Code / Cursor 拡張機能**（[apps/vscode](apps/vscode/README.md)）：エディタから Skill の生成・表示・検証・インストール
  （書き込む前に、作成されるファイルの一覧をダイアログで承認）と、ワークフローのテスト実行ができます。

## Skill 生成の仕組み

```mermaid
flowchart LR
  R[依頼] --> S[仕様<br/>スキーマ・ルール・エラー時の扱い]
  S --> C[評価ケース<br/>仕様だけから作成]
  C --> G[コード<br/>scripts/main.py]
  G --> T[ユニットテスト<br/>仕様だけから作成]
  T --> V[静的検証]
  V -->|合格| X[サンドボックス：テスト＋評価ケース]
  V -->|不合格| F[修正]
  X -->|すべて合格| OK[verified]
  X -->|失敗あり| F
  F --> V
  X -->|修正の上限に達した／改善なし| VAL[validated]
  V -->|修正不可能| VF[validation_failed]
```

1. **仕様**：モデルが名前、説明、種類、指示、`rules`、`error_cases`、入力と出力の JSON スキーマを返します。入力には
   データそのもの（`{"files": {パス: テキスト}}` または文書の文字列）を渡し、ファイルパスは渡しません。
2. **評価ケース**は仕様だけから作成され、実際の `input_schema` に従います。3 件以上ある場合、最後の 1 件は
   **ホールドアウト**で、コードを書くモデルには一切見せません。
3. **コード**は、仕様と公開されている入力例から書かれます。
4. **ユニットテスト**はコードを見ずに仕様から書かれるため、コードのバグをそのまま写すことができません。
5. 静的検証、サンドボックス実行、評価がステータスを決め、その間で修正ループが動きます。

すべての段階は保存され、Studio にライブで表示されます。詳細：[docs/skills.md](docs/skills.md)

## 静的検証

コードを実行しない、決定的なチェックです（`apps/api/app/skills/validation.py`）。

| 対象 | チェック内容 |
|---|---|
| 構造 | 安全な相対パス、サイズ上限、`SKILL.md` と `manifest.json` の存在 |
| マニフェスト | スキーマ、slug、セマンティックバージョン、権限、互換性、外部依存なし |
| 指示 | Markdown 内の破壊的なコマンド、パイプでのダウンロード実行、権限昇格、プロンプトインジェクションの文言がないこと |
| シークレット | 各種プロバイダのキー形式、ハードコードされた認証情報 |
| Python | 構文、許可された import（標準ライブラリのみ）、禁止された呼び出し（`eval`・`exec`・`subprocess`・`os.system`・ファイル書き込みなど）、存在しない標準ライブラリ属性（ハルシネーション） |
| コード Skill | `run(data)` エントリポイント、入力は `data` からのみ読む、`run()` を呼んで実際にアサーションするテストが 3 件以上、`input_schema` に合ったテスト入力、期待値が空でない評価ケースが 2 件以上 |

静的検証は多層防御であり、素早いフィードバックです。セキュリティの境界では**ありません**。境界はサンドボックスです。

## Docker サンドボックス

生成されたコードは、実行のたびに新しいコンテナで動きます（`apps/api/app/skills/sandbox.py`）。

```text
docker run -i --rm --network none --read-only --tmpfs /tmp:size=32m
  --memory 256m --memory-swap 256m --cpus 1 --pids-limit 64
  --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges
  python:3.12-slim  timeout <N>  python -I ...
```

- ホストのフォルダはマウントしません。パッケージは tar アーカイブとして流し込み、ホストの環境変数は渡しません。
- 評価の期待値とホールドアウトの印はコンテナに入りません。出力の判定はホスト側で行います。
- 出力のサイズはホスト側で制限され、失敗は分類されます（`timeout`・`memory`・`load_error`・`infrastructure` など）。
- Docker が使えない場合、どの Skill も `verified` にはなりません。

セキュリティモデルと既知の課題：[docs/SECURITY.md](docs/SECURITY.md)

## 自動修正

あるラウンドが失敗すると、モデルには失敗したチェックとその直し方のヒント、テストのトレースバック、そして失敗した
公開評価ケースごとの入力・期待値・実際の出力が渡されます（ホールドアウトは隠したままです）。ルール：

- 修正は最大 3 ラウンド。2 ラウンド続けて同じ失敗になった場合や、コードでは直せない失敗の場合は早めに止めます。
- テストファイル自体が壊れていない限りテストは固定され、モデルがテストを弱めて合格させることはできません。

## ステータス

| ステータス | 意味 | エクスポート |
|---|---|---|
| `validation_failed` | 静的チェックが少なくとも 1 つ失敗 | 不可 |
| `validated` | 静的チェックはすべて合格。ただし動作は**証明されていない**（テストや評価ケースが失敗した、サンドボックスが使えなかった、または指示だけの Skill） | 可（警告付き） |
| `verified` | コード Skill で validated であり、かつサンドボックス内で：ユニットテスト 3 件以上がすべて合格し、すべての評価ケース（ホールドアウトを含む）がエラーなく、`output_schema` に合致し、2 回の実行で同じ結果になり、期待値を満たした | 可 |

## verified が意味すること、しないこと

`verified` は、その Skill が**自分用に用意された検証一式**（同じモデルが仕様から書いたユニットテストと評価ケース）に合格した
ことを意味します。あらゆる入力に対して正しく動くことを保証するものでは**ありません**。

実測例（2026-11-14、CPU 上の `qwen2.5-coder` 7B、人が書いた入力による独立したオラクル）：CSV ヘッダーの Skill は `verified`
でしたが、引用符付きのヘッダーやヘッダーだけのファイルで誤りがありました（自分のテストがそこを扱っていなかったため）。
TODO/FIXME の Skill は `verified` で、オラクルのすべてのケースで正しく動きました。プロンプトでデータ形式の境界ケースを求める
ようにした後、さらに 2 回の CSV の実行はテストがバグを見つけたため、正直に `validated` で終わりました。根拠：
[docs/evidence/E2E_REAL_OLLAMA_2026-11-14.md](docs/evidence/E2E_REAL_OLLAMA_2026-11-14.md)。エクスポートした Skill を
実行する前に、必ずコードを読んでください。

## スクリーンショット

すべて実データで動いているアプリの画面です：人が書いた参照 Skill 5 件と、ローカルマシンの `qwen2.5-coder` が生成した
Skill 3 件（2026-11-16 撮影）。

| | |
|---|---|
| **Agent Studio**：実際の実行、その各段階、正直な `validated` の結果<br>![Agent Studio](docs/screenshots/agent-studio-real-run.png) | **コードワークスペース**：Skill のファイル<br>![Code Workspace](docs/screenshots/code-workspace.png) |
| **Skill Flow**：ファイルから導いた構造。スキャンで推定した項目は「おおよそ」と表示<br>![Skill Flow](docs/screenshots/skill-flow.png) | **検証レポート**：基準とサンドボックスの根拠<br>![Validation](docs/screenshots/validation-report.png) |
| **評価**：生成された Skill のバージョン別合格率<br>![Evaluations](docs/screenshots/evaluations.png) | **エクスポート**：ZIP の中身とインストールコマンド<br>![Export](docs/screenshots/export.png) |
| **マイエージェント**：サンプルにはラベルが付きます<br>![My Agents](docs/screenshots/my-agents.png) | **モバイル**<br>![Mobile overview](docs/screenshots/mobile-overview.png) |

## アーキテクチャ

```mermaid
flowchart LR
  subgraph Clients[クライアント]
    UI[React + TypeScript Studio<br/>React Flow のワークフローエディタを含む]
    VS[VS Code / Cursor 拡張機能]
  end
  subgraph Host[あなたのマシン]
    API[FastAPI<br/>Skill パイプライン・検証・エクスポート<br/>ワークフローの検証とランタイム]
    DB[(PostgreSQL)]
    FS[(Skill パッケージ<br/>STORAGE_DIR)]
    OL[モデルサーバー<br/>Ollama（既定）または<br/>OpenAI 互換サーバー]
    DK[[Docker サンドボックス<br/>実行ごとに 1 コンテナ]]
  end
  UI -- /api --> API
  VS -- ローカル HTTP --> API
  API --> DB
  API --> FS
  API --> OL
  API -- docker run --> DK
```

Studio（`app.main`）は 1 人で使うローカル専用のアプリです。公開デモは独自のデータベースとストレージを持つ別プロセス
（`app.demo.app`）です。設計メモ：[docs/architecture.md](docs/architecture.md)、[docs/adr/](docs/adr/)

## 技術スタック

| レイヤー | 技術 |
|---|---|
| フロントエンド | React 19、TypeScript、Vite、Tailwind CSS 4、TanStack Query、React Flow |
| バックエンド | Python 3.12、FastAPI、SQLAlchemy、Alembic、Pydantic |
| データベース | PostgreSQL（テストでは SQLite） |
| モデル | 既定は Ollama（`qwen2.5-coder:latest`）。任意の OpenAI 互換サーバー（ローカル、または自分のキーでホスト型）も可 |
| サンドボックス | Docker、`python:3.12-slim` |
| テスト | pytest、Vitest、Playwright |

## 前提条件

| コンポーネント | バージョン |
|---|---|
| Node.js / npm | 22 以上 / 10 以上 |
| [uv](https://docs.astral.sh/uv/) | 最近のもの（Python 3.12 と API の依存関係をインストール） |
| Docker | Docker Desktop または Engine。`docker pull python:3.12-slim` |
| [Ollama](https://ollama.com) | 0.40 以上と `ollama pull qwen2.5-coder`（約 4.7 GB）。別の OpenAI 互換サーバーを使う場合は不要 |
| ハードウェア | RAM 16 GB 推奨。GPU があると生成がずっと速くなります（CPU でも動き、Skill 1 件に数分） |

## インストール

ゼロからの詳しい手順とトラブルシューティング（英語）：[docs/INSTALL.md](docs/INSTALL.md)

```bash
git clone https://github.com/tanakaseidy3103/AI-Agent-Builder.git
cd AI-Agent-Builder
npm install                     # フロントエンドのワークスペース
cd apps/api && uv sync && cd ../..
docker pull python:3.12-slim
ollama pull qwen2.5-coder
```

## 環境設定

```bash
cp .env.example apps/api/.env   # このファイルは絶対にコミットしないでください
```

| 変数 | 既定値 | 用途 |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://aab:change-me@127.0.0.1:5433/aab` | Studio のデータベース |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | モデルサーバー（Ollama） |
| `OLLAMA_API_KEY` | 空 | 認証付きプロキシの後ろにあるリモートのモデルサーバーを使う場合のみ |
| `LLM_MODEL` | `qwen2.5-coder:latest` | 生成に使うモデル |
| `LLM_PROVIDER` | `ollama` | `ollama`、または任意の OpenAI 互換サーバー（LM Studio・llama.cpp・vLLM、または自分のキーで使うホスト型）なら `openai_compatible` |
| `LLM_BASE_URL` / `LLM_API_KEY` | 空 | `openai_compatible` のときのみ：サーバーの `/v1` の URL と自分のキー（そこにだけ送信され、ログには残りません） |
| `LLM_TIMEOUT_S` / `LLM_SEED` | `300` / `42` | モデル呼び出し 1 回の制限時間、再現性のための固定シード |
| `LLM_NUM_CTX` / `LLM_NUM_PREDICT` | `8192` / `3072` | コンテキストの長さ、出力トークンの上限 |
| `STORAGE_DIR` | `data` | Skill パッケージの保存先 |
| `SANDBOX_IMAGE` | `python:3.12-slim` | サンドボックスのイメージ |
| `STUDIO_LOCAL_ONLY` | `true` | Studio のルートはループバック（同じマシン）からの接続にのみ応答 |
| `ALLOWED_HOSTS` | `localhost, 127.0.0.1, [::1]` | Host ヘッダーの許可リスト（DNS リバインディング対策） |
| `MAX_REQUEST_BYTES` / `MAX_RUN_INPUT_BYTES` | `2000000` / `1000000` | HTTP ボディの上限 / 実行入力の上限 |
| `MAX_REPAIR_ROUNDS` / `MAX_CONCURRENT_GENERATIONS` | `3` / `2` | Skill ごとの修正回数 / 同時に実行できる生成の数 |
| `RATE_LIMIT_PER_MINUTE` | `30` | API キーごとの `/v1` リクエスト数（1 分あたり） |
| `PROJECT_MEMORY_FOLDERS` | 空（無効） | NAS Project Memory SIMULATION 用のフォルダ許可リスト `id=path;id2=path` |
| `WORKFLOW_HTTP_ALLOWLIST` | 空 | ワークフローの HTTP ノードが呼び出せるホスト名。空なら実際の HTTP 呼び出しは行いません |
| `WORKFLOW_TIMEOUT_S` / `WORKFLOW_HTTP_TIMEOUT_S` | `120` / `10` | ワークフロー 1 回の制限時間 / HTTP リクエスト 1 回の制限時間 |
| `WORKFLOW_NODE_OUTPUT_BYTES` / `MAX_CONCURRENT_WORKFLOW_RUNS` | `262144` / `4` | ノード出力の上限 / 待機中＋実行中のワークフロー数の上限 |

デモモードは `apps/api/.env.demo` の `DEMO_*` 変数を使います（[テンプレート](apps/api/.env.demo.example)）。

**プライバシー：** Ollama などローカルのモデルサーバーなら、データはマシンの外に出ません。ホスト型のプロバイダを使う場合、
プロンプト、Skill のコード、AI ステップに渡すワークフローのデータはそのプロバイダに送られ、その規約に従います。

## バックエンドの起動

```bash
docker compose up -d db                              # PostgreSQL（127.0.0.1:5433）
cd apps/api
.venv/Scripts/python.exe -m alembic upgrade head     # macOS/Linux：.venv/bin/python
.venv/Scripts/python.exe -m uvicorn app.main:app --port 8000
```

API はコンテナではなくホスト上で動かしてください。ホストの `docker` コマンドでサンドボックスのコンテナを起動するためです。
ヘルスチェック：`GET /health`（死活）、`GET /health/ready`（データベース・サンドボックス・モデル）。
任意：`curl -X POST http://localhost:8000/studio/reference/seed` で参照 Skill 5 件を取り込めます。

Windows で `python.exe` が「アプリケーション制御ポリシーによってブロック」される場合（Smart App Control）の回避方法は
[docs/INSTALL.md](docs/INSTALL.md#troubleshooting) を参照してください。

## フロントエンドの起動

```bash
npm run dev:web                 # http://localhost:5173（/api をポート 8000 に転送）
```

## テストの実行

```bash
cd apps/api && .venv/Scripts/python.exe -m pytest -q          # バックエンド。Docker がないと Docker のテストはスキップ
npm test && npm run build                                     # Web・VS Code 拡張機能・contracts のテストと本番ビルド
cd apps/web && npx playwright test                            # ブラウザテスト（デスクトップ＋モバイル、モック LLM の API）
cd apps/web && npm run e2e:demo                               # 公開デモモードのビルド
cd packages/sdk-python && PYTHONPATH=. python -m pytest tests -q   # Python SDK
cd apps/api && .venv/Scripts/python.exe -u scripts/e2e_real_ollama.py   # 実モデル＋サンドボックス＋独立オラクル
```

ローカル検証結果（2026-12-12、ブランチ `feature/vscode-first-experience`、Windows 11、Docker 29.9.2、実際のサンドボックス。実モデルによる
生成は実行しておらず、モデルの応答はすべて FakeProvider か `MOCKED LLM` と表示されるスクリプトサーバーのものです）。
Playwright、デモモード、UGREEN Skill、クリーンインストール、CI の各結果は 2026-12-03 時点の記録です：

| テスト | 結果 |
|---|---|
| バックエンド（`pytest`） | 459 件合格、1 件スキップ（Windows で管理者権限が必要なシンボリックリンクのテスト） |
| Web ＋ VS Code 拡張機能 ＋ contracts | 100 ＋ 10 ＋ 1 件合格、本番ビルド OK |
| Python SDK、UGREEN Skill パッケージ | 6 件合格、29 件合格 |
| Playwright（ローカル、デスクトップ＋モバイル、実 API とサンドボックス、モック LLM） | 81 件合格、失敗 0、45 件スキップ（実モデル・スクリーンショット用のオプトイン、データ依存の 2 件、モバイルプロジェクトでのデスクトップ専用テスト） |
| Playwright デモモード | 16 件合格、2 件スキップ（オプトインの UX ツアー） |
| VS Code 1.150 上での拡張機能 | 統合テスト 13 ステップすべて合格 |
| ゼロからのクリーンインストール | 合格（[docs/INSTALL.md](docs/INSTALL.md#verified-clean-installation-2026-12-03)） |
| GitHub Actions | api・sdk-python・web・ブラウザ E2E のジョブがすべて成功 |

未実施（BLOCKED。合格には数えていません）：このノート PC での実ローカルモデルによる生成、Cursor での拡張機能、
実際に動いている n8n に対するインポート／エクスポート。

最新の結果と各レイヤーが証明すること：[docs/TESTING.md](docs/TESTING.md)

## Skill の生成とエクスポート

1. **Agent Studio** を開き、作りたい Skill を説明して（またはサンプルを選んで）**エージェントを作成**を押します。
2. 各段階の進行を確認します。ローカルモデルでは数分かかります。
3. 結果を開きます。**ファイル**、**Flow**、**テスト**、**検証**、**修正**のタブに根拠が表示されます。
4. **エクスポート**で ZIP をダウンロードできます。既存のコピーを上書きしないインストールコマンドも表示されます。例：
   `~/.claude/skills/`（Claude Code）や `~/.agents/skills/`（Codex）。インストール後はツールを再起動してください。

生成した Skill は、ローカルの `/v1` API（API キーを使用）や `packages/sdk-python` の Python SDK からも呼び出せます。

## API エンドポイント

| ルート | アクセス | 用途 |
|---|---|---|
| `POST /studio/skills/plan`、`POST /studio/skills/generate`、`GET /studio/jobs/{id}` | Studio（ローカル） | Skill の計画と生成、ジョブの追跡 |
| `GET /studio/skills`、`GET /studio/versions/{id}`、`POST /studio/versions/{id}/validate` | Studio（ローカル） | Skill の一覧、バージョンとレポートの取得、再検証 |
| `GET /studio/versions/{id}/export/{target}`、`GET /studio/versions/{id}/install/{target}` | Studio（ローカル） | ZIP とインストールコマンド（`claude-code`・`codex`・`cursor`・`canonical`） |
| `POST /studio/api-keys`、`GET /studio/audit`、`GET /studio/evaluations` | Studio（ローカル） | API キー、監査ログ、評価履歴 |
| `GET /studio/agents`、`GET /studio/events`、WebSocket | Studio（ローカル） | パイプラインの役割とイベントのライブ表示 |
| `GET /studio/project-memory/folders`、`POST /studio/project-memory/ask` | ループバックのみ、既定で無効 | NAS Project Memory SIMULATION |
| `/studio/workflows/*`、`/studio/executions/*`、`/studio/notifications` | Studio（ローカル） | ワークフロー：生成、インポート／エクスポート、検証、バージョン、承認、テスト実行と本番実行、履歴（[一覧](docs/workflows.md#api-local-only-studio-same-guard-as-the-rest-of-the-studio)） |
| `GET /v1/skills`、`POST /v1/skills/{slug}/run`、`GET /v1/runs/{id}` | `Authorization: Bearer <API キー>` | 保存済みの Skill をサンドボックスで実行 |
| `GET /health`、`GET /health/ready` | 公開 | 死活確認、準備状態 |

```bash
curl -X POST http://127.0.0.1:8000/v1/skills/<slug>/run -H "Authorization: Bearer <あなたの API キー>"      -H "content-type: application/json" -d '{"input": {}}'
```

## セキュリティモデル

- Studio のルートは同じマシンからの接続にのみ応答し、他サイトからのブラウザリクエストを拒否します。ユーザーアカウントはありません。
- 生成されたコードは Docker サンドボックスの中だけで動きます：ネットワークなし、読み取り専用のファイルシステム、非 root、
  すべての capability を削除、CPU・メモリ・プロセス数・時間の制限。ホスト上では決して実行されません。
- 静的チェックは、実行前に危険な指示、シークレット、リスクのある Python を拒否します（品質ゲートであり、セキュリティの
  境界ではありません）。
- API キーはハッシュ化して保存され、失効できます。Skill の実行はログに記録されます。
- ワークフローは宣言的で、コードを実行しません。HTTP ノードは `WORKFLOW_HTTP_ALLOWLIST` のホストにしか接続しません。
- デモモードは独自のデータと制限を持つ別プロセスで、管理・インストール・`/v1`・Project Memory のルートを持ちません。
- 詳細と残っているリスク：[docs/SECURITY.md](docs/SECURITY.md)。脆弱性の報告方法：[SECURITY.md](SECURITY.md)

## デモモード

作者のマシンから製品を公開で見せるための、訪問者向けに安全なバックエンド（`app.demo.app`）です。

- 匿名セッション。訪問者には自分のジョブと読み取り専用のサンプルだけが見えます。
- プロンプトの長さ、セッションごとの生成数、IP ごとのセッション数、キューの長さ、ジョブ時間に上限があり、生成は 1 件ずつ。
- 発表用の任意のアクセスコード。このプロセスには管理・インストール・`/v1` のルートがありません。
- 1 つのプロセスでビルド済みのサイトと API を同じオリジンで提供し、Cloudflare Quick Tunnel で公開できます。

詳細：[docs/DEMO.md](docs/DEMO.md)、公開の選択肢：[docs/DEPLOY.md](docs/DEPLOY.md)、Windows 用スクリプト：
[deploy/homelab/](deploy/homelab/)。自分でインスタンスをホストする方法：[docs/SELF_HOSTING.md](docs/SELF_HOSTING.md)

## NAS Project Memory（SIMULATION）

`apps/api/app/nas/` は、UGREEN Skill の読み取りワークフローをローカルフォルダ上で実行します：Planner → Researcher（文書化された
読み取り操作 `ug-filesystem ls/find/cat`、`ug-knowledge collect-evidence` をローカルアダプタが提供）→ Analyst（決定事項、タスク、
担当者、期限、リスク、要件、矛盾、重複のルール）→ Reviewer（確定したすべての主張は、フォルダ内に実在するテキストを引用する
必要があります）。モデルは呼び出さず、サンプルプロジェクトで約 15 ms です。

```bash
cd apps/api && python scripts/project_memory_sim.py   # サンプルプロジェクト。SIMULATION と明記された引用付きの回答を表示
```

**これは UGREEN との連携ではありません。** NAS 上では Skill は Uliya の中で動き、プラットフォームのエキスパートが処理を行います。
Skill Kit には端末外から使える API が文書化されていないため、`UliyaAdapter` は動作を偽らずに拒否します。設計、セキュリティモデル、
テスト、課題：[docs/NAS_PROJECT_MEMORY.md](docs/NAS_PROJECT_MEMORY.md)

## 制限事項とロードマップ

- 生成されるコードの品質はモデルに左右されます。CPU 上の 7B モデルでは `verified` はまれで（2026-11-06 のベンチマーク C で
  0/42）、テストされていない入力では誤ることがあります（上記参照）。生成には数分かかります。
- Studio にはユーザーアカウントやマルチテナントの分離がありません。公開してよいのはデモモードだけです。
- 生成ジョブとワークフローの実行は API のプロセス内で動くため、再起動すると中断されます。
- Cursor：エクスポートアダプタと拡張機能は Cursor 向けに作られていますが、どちらもまだ Cursor では実行していません
  （開発マシンに未インストール）。拡張機能は VS Code 1.148 でテスト済みです。
- ワークフロー：ループ、Webhook／スケジュールのトリガー、メール／チャットの通知、n8n API との連携はありません。n8n の
  インポート／エクスポートは n8n の形式で手書きした文書でテストしたもので、実際に動いている n8n では確認していません
  （[詳細](docs/workflows.md#not-implemented)）。
- OpenAI 互換プロバイダは、ローカルの互換サーバーでテストしています。有料のホスト型プロバイダへの実際の呼び出しは行っていません。

一覧：[docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md)。ロードマップ：[ROADMAP.md](ROADMAP.md)

## UGREEN Hackathon 2026

[hackathons/ugreen-2026/](hackathons/ugreen-2026/) には、AI NAS をテーマにした UGREEN Hackathon 2026 で UGREEN 独自の Skill 形式
（NAS のエキスパートに処理を委ねる Markdown）で書かれた Skill、**NAS Project Memory** が入っています。このリポジトリの
コードとは独立しており、まだ NAS 上では動かしていません（決勝進出者は UGREEN AI NAS へのリモートアクセスが 1 日与えられます）。
上記のローカルハーネスは、その読み取りワークフローを SIMULATION としてのみテストします。

## リポジトリ構成

```text
apps/api/               FastAPI バックエンド：パイプライン、検証、サンドボックス、Studio とデモの API、テスト
apps/api/app/nas/       NAS Project Memory SIMULATION ハーネス（読み取り専用、ローカルフォルダ）
apps/api/app/workflows/ ワークフローのスキーマ、検証、ランタイム、AI 生成、n8n のインポート／エクスポート
apps/web/               React の Studio、Vitest のユニットテスト、Playwright の E2E テスト
apps/vscode/            VS Code / Cursor 拡張機能（ローカル API の薄いクライアント）とそのテスト
packages/contracts/     共有の JSON Schema コントラクト
packages/sdk-python/    /v1 API 用の Python SDK
skills/reference/       ベンチマークとサンプルとして使う、人が書いた参照 Skill 5 件
deploy/                 デプロイ用テンプレートと Windows ホームラボ用スクリプト
docs/                   アーキテクチャ、Skill 形式、セキュリティ、テスト、デプロイ、ベンチマーク、根拠資料
docs/ja/                日本語のドキュメント
docs/screenshots/       この README で使っている最新のスクリーンショット
hackathons/             UGREEN Hackathon 2026 の Skill と提出資料
```

## コントリビューションとライセンス

AI Agent Builder は無料でローカルファーストです：有料プランなし、機能制限なし、テレメトリなし、有料 AI プロバイダの必須化なし。
まずは [CONTRIBUTING.md](CONTRIBUTING.md)、[行動規範](CODE_OF_CONDUCT.md)、[ロードマップ](ROADMAP.md) をご覧ください。
ゼロからのインストール：[docs/INSTALL.md](docs/INSTALL.md)。自分でホストする方法：[docs/SELF_HOSTING.md](docs/SELF_HOSTING.md)。
セキュリティの報告：[SECURITY.md](SECURITY.md)（公開の Issue ではなく、非公開で報告してください）。

**ライセンス：** まだ決まっていないため、現時点ではすべての権利が作者に留保されています。MIT と Apache 2.0 の比較検討は
[docs/OPEN_SOURCE_READINESS.md](docs/OPEN_SOURCE_READINESS.md) にあります。
