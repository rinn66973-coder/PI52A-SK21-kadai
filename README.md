# まなボード

定期テスト前の高校生が、わからない問題を写真で質問し合える掲示板です。
Flask + Azure App Service + Table Storage + Blob Storage で動きます。

## ファイル構成

```
app.py              … Flask のアプリ本体（ページと機能）
storage.py          … 保存先（Azure の Table / Blob、またはパソコンのフォルダ）
requirements.txt    … 必要な Python ライブラリ
requirements.md     … 要件定義（課題の提出物）
templates/          … HTML のテンプレート
static/             … CSS と使い方ページ（about.html）
static-site/        … 必須2だけを先に公開するための「静的サイト版」
.github/workflows/  … GitHub に push したら自動で公開する設定
```

## 1. パソコンで動かす

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   Mac: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

ブラウザで http://localhost:5000 を開きます。
`AZURE_STORAGE_CONNECTION_STRING` を設定していないときは、`data/` フォルダに保存されます。

## 2. ストレージアカウントを作る（発展 3・6・7）

1. Azure ポータル → 「ストレージ アカウント」→「作成」
2. 作成後、「セキュリティとネットワーク」→「アクセス キー」→ key1 の **接続文字列** をコピー
3. テーブル（`posts`、`replies`）とコンテナー（`images`）は、アプリが最初に動いたときに自動で作ります
   - コンテナーは非公開のままで大丈夫です。画像はアプリが読み出して表示します（SAS トークンは使いません）

## 3. App Service を作る（必須 2）

1. Azure ポータル → 「App Service」→「作成」→「Web アプリ」
   - 公開：コード / ランタイム スタック：Python 3.12 / OS：Linux / 料金プラン：Free F1 か Basic B1
2. 作成後、「設定」→「環境変数」→「アプリ設定」に追加して「適用」
   | 名前 | 値 |
   | --- | --- |
   | `AZURE_STORAGE_CONNECTION_STRING` | 2 でコピーした接続文字列 |
   | `SCM_DO_BUILD_DURING_DEPLOYMENT` | `true` |
3. スタートアップ コマンドは空欄で大丈夫です（App Service が `app.py` を見つけて gunicorn で起動します）

## 4. GitHub から自動で公開する（発展 4）

1. GitHub で **Public** のリポジトリを作り、このフォルダの中身を push する
2. App Service →「設定」→「構成」→「全般設定」→「SCM 基本認証の発行資格情報」を **オン** にして保存
3. App Service の「概要」→「発行プロファイルのダウンロード」
4. GitHub のリポジトリ →「Settings」→「Secrets and variables」→「Actions」
   - **Secrets** タブ：`AZURE_WEBAPP_PUBLISH_PROFILE` に、ダウンロードしたファイルの中身を全部貼り付ける
   - **Variables** タブ：`AZURE_WEBAPP_NAME` に App Service の名前を入れる
5. ダウンロードした発行プロファイルのファイルは、**リポジトリのフォルダに入れずに削除**する
6. main に push する（または「Actions」タブから手動で実行）と、公開されます

> 「デプロイ センター」から GitHub をつなぐ方法でも公開できます。その場合は Azure が自動で別の workflow ファイルを作るので、`.github/workflows/deploy.yml` は削除してください（2つあると2回公開されます）。

## 時間がないとき：必須 2 だけ先に公開する

`static-site/` フォルダは、HTML と CSS だけの使い方ページです。
VS Code の Azure App Service 拡張機能で、このフォルダを右クリック →「Deploy to Web App」すると、静的サイトとして公開できます。
Azure CLI なら、`static-site` フォルダの中で `az webapp up --html --name <アプリ名>` でも公開できます。

## 秘密の情報の扱い

- 接続文字列・SAS トークン・発行プロファイルは、**コードにも、リポジトリにも入れない**
- 接続文字列は App Service の「環境変数」、発行プロファイルは GitHub の「Secrets」にだけ保存する
- `.gitignore` で `.env` と `*.PublishSettings` を Git に入らないようにしている
