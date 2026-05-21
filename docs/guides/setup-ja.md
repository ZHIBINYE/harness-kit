# harness-kit 環境構築手順書

このドキュメントでは、harness-kit を **ローカル開発環境** と **AWS EC2 本番環境** の両方にセットアップする方法を説明します。

本手順書は、マルチユーザープロジェクト管理機能（ADMIN / PROJECT_MANAGER / 開発者の3ロール、プロジェクト可視性、タスクの自動実行）を含む構成を対象としています。

---

## 目次

- [1. システム構成](#1-システム構成)
- [2. ローカル開発環境](#2-ローカル開発環境)
- [3. AWS EC2 本番環境](#3-aws-ec2-本番環境)
- [4. 初期管理者ユーザーの作成](#4-初期管理者ユーザーの作成)
- [5. 動作確認](#5-動作確認)
- [6. トラブルシューティング](#6-トラブルシューティング)

---

## 1. システム構成

| コンポーネント | 役割 | ローカル | EC2本番 |
|---|---|---|---|
| Django バックエンド | REST API + JWT 認証 | `runserver` | gunicorn + systemd |
| React フロントエンド | UI（ブラウザログイン） | Vite dev server | nginx で静的配信 |
| PostgreSQL | データ永続化 | SQLite（任意） | RDS または同居 |
| Redis | Celery ブローカー | filesystem ブローカー（任意） | 必須 |
| Celery ワーカー | Odin タスクの非同期実行 | `dev.sh` で起動 | systemd |
| Odin CLI | スペック分解・タスク実行 | `pip install -e` | 同左 |
| nginx | リバースプロキシ + 静的配信 | 不要 | 必須 |

---

## 2. ローカル開発環境

### 2.1 前提条件

| ソフトウェア | 推奨バージョン |
|---|---|
| Python | 3.12 以上 |
| Node.js | 18 以上 |
| Git | 2.x |

PostgreSQL や Redis は **不要** です。デフォルトで SQLite + filesystem ブローカーが使われます。

### 2.2 セットアップ（最速ルート）

```bash
# リポジトリのクローン
git clone git@github.com:ZHIBINYE/harness-kit.git
cd harness-kit

# ワンコマンドで全部起動
./dev.sh
```

初回のみ約 60 秒かかります（venv 作成、依存パッケージインストール、マイグレーション、エージェント seed）。2 回目以降は約 3 秒で起動します。

`./dev.sh` が自動で以下を実行します:

1. `.venv/` を作成し、Python 依存をインストール
2. `taskit/taskit-frontend/` で `npm install`
3. SQLite データベースを作成し、マイグレーション実行
4. デフォルトエージェント（Claude, Gemini, Qwen 等）を seed
5. バックエンド（http://localhost:8000）とフロントエンド（http://localhost:5173）を起動
6. Celery ワーカーを filesystem ブローカーで起動

`Ctrl-C` で全プロセスが停止します。

### 2.3 動作確認

ブラウザで http://localhost:5173 を開きます。

ローカル開発モードでは `AUTH_ENABLED=False` がデフォルトのため、ログイン画面はスキップされ、すぐにダッシュボードが表示されます。本番と同じ JWT 認証を試したい場合は次節の「認証を有効にする」を参照してください。

### 2.4 認証を有効にする（ローカルで本番相当の挙動を確認したい場合）

`taskit/taskit-backend/.env` を作成:

```env
AUTH_ENABLED=True
JWT_ACCESS_SECONDS=900
JWT_REFRESH_SECONDS=604800
CORS_ALLOWED_ORIGINS=http://localhost:5173
```

`taskit/taskit-frontend/.env` を作成:

```env
VITE_AUTH_ENABLED=true
```

その後、管理者ユーザーを作成:

```bash
cd taskit/taskit-backend
source ../../.venv/bin/activate
python manage.py createadmin --email admin@example.com --password "強力なパスワード"
```

`./dev.sh` を再起動すると、http://localhost:5173 にログイン画面が表示されます。

### 2.5 Odin CLI を使う

```bash
source .venv/bin/activate
cd /path/to/your/project   # スペックを書きたいプロジェクトディレクトリ
odin init --board-id 1 --base-url http://localhost:8000
odin plan spec.md --auto
odin status
```

---

## 3. AWS EC2 本番環境

ここからは、複数ユーザーがブラウザからアクセスして使う本番環境のセットアップ手順です。

### 3.1 EC2 インスタンスの準備

#### 推奨スペック

| 項目 | 推奨値 |
|---|---|
| インスタンスタイプ | `t3.medium`（2 vCPU / 4 GiB）以上 |
| OS | Ubuntu Server 22.04 LTS |
| ストレージ | 30 GiB 以上（gp3） |
| リージョン | 利用者に近いリージョン（例: `ap-northeast-1`） |

PostgreSQL を同一インスタンス上で動かす場合は `t3.large`（2 vCPU / 8 GiB）以上を推奨します。本番用途では RDS の別建てを強く推奨します。

#### セキュリティグループ

以下のインバウンドルールを許可:

| ポート | プロトコル | ソース | 用途 |
|---|---|---|---|
| 22 | TCP | 自分の IP のみ | SSH |
| 80 | TCP | 0.0.0.0/0 | HTTP（Let's Encrypt 用） |
| 443 | TCP | 0.0.0.0/0 | HTTPS |

**注意:** 8000 番ポート（Django）と 5173 番ポート（Vite）は外部公開しないでください。nginx がリバースプロキシとして 443 から接続します。

### 3.2 基本パッケージのインストール

EC2 にログイン後:

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y \
    python3.12 python3.12-venv python3-pip \
    postgresql postgresql-contrib \
    redis-server \
    nginx \
    git curl build-essential \
    certbot python3-certbot-nginx

# Node.js 20.x
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
```

### 3.3 PostgreSQL のセットアップ

同一インスタンスで PostgreSQL を動かす場合:

```bash
sudo -u postgres psql <<EOF
CREATE DATABASE taskit;
CREATE USER taskit WITH ENCRYPTED PASSWORD '強力なDBパスワード';
GRANT ALL PRIVILEGES ON DATABASE taskit TO taskit;
ALTER DATABASE taskit OWNER TO taskit;
\q
EOF
```

RDS を使う場合は、RDS インスタンスを作成し、上記と同じ手順で DB とユーザーを作成してから、後述の `.env` の `DB_HOST` を RDS エンドポイントに設定してください。

### 3.4 Redis のセットアップ

Redis はデフォルト設定でローカルからのみ接続可能です。設定変更は不要です。

```bash
sudo systemctl enable --now redis-server
redis-cli ping   # → PONG が返ればOK
```

### 3.5 アプリケーションのデプロイ

専用ユーザーを作成し、リポジトリをクローン:

```bash
sudo useradd -m -s /bin/bash taskit
sudo -u taskit -i

# 以下、taskit ユーザーで実行
cd ~
git clone https://github.com/ZHIBINYE/harness-kit.git
cd harness-kit

# 仮想環境
python3.12 -m venv .venv
source .venv/bin/activate

# バックエンド依存
pip install -r taskit/taskit-backend/requirements.txt
pip install gunicorn

# Odin CLI
pip install -e ./odin

# フロントエンドのビルド
cd taskit/taskit-frontend
npm ci
npm run build
cd ../..
```

ビルド成果物は `taskit/taskit-frontend/dist/` に出力されます（nginx で配信）。

### 3.6 環境変数の設定

`taskit/taskit-backend/.env` を作成:

```env
# --- Django ---
SECRET_KEY=ランダムな50文字以上の文字列に置き換えてください
DEBUG=False
ALLOWED_HOSTS=your-domain.example.com,EC2のパブリックIP

# --- データベース ---
USE_SQLITE=False
DB_HOST=localhost                    # RDS を使う場合は RDS のエンドポイント
DB_PORT=5432
DB_NAME=taskit
DB_USER=taskit
DB_PASSWORD=強力なDBパスワード
DB_SSLMODE=disable                   # RDS を使う場合は require 推奨

# --- 認証（本番では必ず True） ---
AUTH_ENABLED=True
JWT_ACCESS_SECONDS=900               # 15分
JWT_REFRESH_SECONDS=604800           # 7日
CORS_ALLOWED_ORIGINS=https://your-domain.example.com

# --- Odin 実行 ---
ODIN_EXECUTION_STRATEGY=celery_dag
ODIN_CLI_PATH=/home/taskit/harness-kit/.venv/bin/odin
ODIN_WORKING_DIR=/home/taskit/projects/default

# --- Celery / Redis ---
USE_FILESYSTEM_BROKER=False
CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/0
DAG_EXECUTOR_MAX_CONCURRENCY=3
DAG_EXECUTOR_POLL_INTERVAL=5
```

**重要:**

- `AUTH_ENABLED=True` は本番では必須です。`False` のままだと、ロール・権限チェックが全てバイパスされ、誰でも全プロジェクトを編集できてしまいます。
- `SECRET_KEY` は必ず推測不可能な値にしてください: `python -c "import secrets; print(secrets.token_urlsafe(50))"`
- `ALLOWED_HOSTS` は実際に使うドメインまたは IP に置き換えてください。

`SECRET_KEY` のランダム生成例:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

`taskit/taskit-frontend/.env.production` を作成（フロントエンドのビルド前にも置けます）:

```env
VITE_HARNESS_TIME_API_URL=https://your-domain.example.com
VITE_AUTH_ENABLED=true
```

このファイルを変えた場合はフロントエンドを再ビルドしてください:

```bash
cd taskit/taskit-frontend && npm run build
```

### 3.7 データベースのマイグレーション

```bash
cd /home/taskit/harness-kit/taskit/taskit-backend
source /home/taskit/harness-kit/.venv/bin/activate
python manage.py migrate
python manage.py collectstatic --noinput
```

### 3.8 systemd サービスの設定

#### gunicorn（Django バックエンド）

`/etc/systemd/system/taskit-backend.service`:

```ini
[Unit]
Description=Taskit Django backend (gunicorn)
After=network.target postgresql.service redis-server.service
Requires=postgresql.service redis-server.service

[Service]
Type=notify
User=taskit
Group=taskit
WorkingDirectory=/home/taskit/harness-kit/taskit/taskit-backend
Environment="PATH=/home/taskit/harness-kit/.venv/bin"
EnvironmentFile=/home/taskit/harness-kit/taskit/taskit-backend/.env
ExecStart=/home/taskit/harness-kit/.venv/bin/gunicorn \
    --workers 3 \
    --bind 127.0.0.1:8000 \
    --access-logfile /home/taskit/harness-kit/logs/gunicorn-access.log \
    --error-logfile /home/taskit/harness-kit/logs/gunicorn-error.log \
    config.wsgi:application
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

#### Celery ワーカー（Odin タスク実行）

`/etc/systemd/system/taskit-celery.service`:

```ini
[Unit]
Description=Taskit Celery worker (Odin execution)
After=network.target redis-server.service
Requires=redis-server.service

[Service]
Type=simple
User=taskit
Group=taskit
WorkingDirectory=/home/taskit/harness-kit/taskit/taskit-backend
Environment="PATH=/home/taskit/harness-kit/.venv/bin"
EnvironmentFile=/home/taskit/harness-kit/taskit/taskit-backend/.env
ExecStart=/home/taskit/harness-kit/.venv/bin/celery -A config worker \
    --loglevel=info \
    --concurrency=3 \
    --logfile=/home/taskit/harness-kit/logs/celery.log
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

#### サービスの起動

```bash
sudo mkdir -p /home/taskit/harness-kit/logs
sudo chown -R taskit:taskit /home/taskit/harness-kit/logs

sudo systemctl daemon-reload
sudo systemctl enable --now taskit-backend taskit-celery
sudo systemctl status taskit-backend taskit-celery
```

### 3.9 nginx の設定

`/etc/nginx/sites-available/taskit`:

```nginx
server {
    listen 80;
    server_name your-domain.example.com;

    # Let's Encrypt 認証用
    location /.well-known/acme-challenge/ {
        root /var/www/html;
    }

    location / {
        return 301 https://$server_name$request_uri;
    }
}

server {
    listen 443 ssl http2;
    server_name your-domain.example.com;

    # SSL 証明書（certbot 後に自動で書き換わる）
    ssl_certificate     /etc/letsencrypt/live/your-domain.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/your-domain.example.com/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;

    # フロントエンドの静的ファイル
    root /home/taskit/harness-kit/taskit/taskit-frontend/dist;
    index index.html;

    # API は Django にプロキシ
    location ~ ^/(auth|api|users|boards|tasks|specs|labels|reflections)/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300;
    }

    # アップロードされた添付ファイル
    location /media/ {
        alias /home/taskit/harness-kit/taskit/taskit-backend/media/;
    }

    # Django 管理画面の静的ファイル
    location /static/ {
        alias /home/taskit/harness-kit/taskit/taskit-backend/staticfiles/;
    }

    # フロントエンドの SPA ルーティング
    location / {
        try_files $uri $uri/ /index.html;
    }

    # アップロード上限
    client_max_body_size 25M;
}
```

有効化:

```bash
sudo ln -s /etc/nginx/sites-available/taskit /etc/nginx/sites-enabled/
sudo rm /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl restart nginx
```

### 3.10 SSL 証明書の取得（Let's Encrypt）

ドメインが EC2 の IP に向いていることを確認してから:

```bash
sudo certbot --nginx -d your-domain.example.com
```

自動更新は cron に登録されます。動作確認:

```bash
sudo certbot renew --dry-run
```

---

## 4. 初期管理者ユーザーの作成

EC2 上で実行:

```bash
sudo -u taskit -i
cd ~/harness-kit/taskit/taskit-backend
source ~/harness-kit/.venv/bin/activate
python manage.py createadmin --email admin@your-company.com --password "強力なパスワード"
```

この管理者だけが以下を行えます:

- 新規ユーザーの作成
- ユーザーへの `PROJECT_MANAGER` ロール付与
- プロジェクト（ボード）の作成
- プロジェクトの公開範囲（`PRIVATE` / `TEAM`）の変更
- 各ボードに対する OWNER（プロジェクトマネージャー）の任命

### 権限モデル早見表

| 操作 | ADMIN | OWNER（PM） | MEMBER（開発者） | VIEWER | 非メンバー |
|---|---|---|---|---|---|
| ボード作成 | ✓ | ✗ | ✗ | ✗ | ✗ |
| ボード可視性の変更 | ✓ | ✗ | ✗ | ✗ | ✗ |
| メンバー追加・削除 | ✓ | ✓（自ボード） | ✗ | ✗ | ✗ |
| OWNER ロールの付与 | ✓ | ✗ | ✗ | ✗ | ✗ |
| タスク・スペック編集 | ✓ | ✓ | ✓ | ✗ | ✗ |
| タスクの削除 | ✓ | ✓ | ✗ | ✗ | ✗ |
| TEAM 公開ボードの閲覧 | ✓ | ✓ | ✓ | ✓ | ✓（閲覧のみ） |

---

## 5. 動作確認

### 5.1 サービスの状態確認

```bash
sudo systemctl status taskit-backend taskit-celery nginx postgresql redis-server
```

すべて `active (running)` になっていれば OK です。

### 5.2 ブラウザでアクセス

https://your-domain.example.com を開き、管理者アカウントでログインします。

### 5.3 タスク自動実行のテスト

1. 管理者でボードを作成
2. 自分を OWNER として登録
3. 新しいタスクを `TODO` で作成
4. タスクのステータスを `IN_PROGRESS` に変更
5. 数秒後、`tail -f /home/taskit/harness-kit/logs/celery.log` で Odin がタスクを処理し始めるログが出ることを確認

ログの例:

```
[task:42] Auto-triggered execution for task 42 (history=123)
```

このログが出ていれば、`tasks/signals.py` の `auto_trigger_on_in_progress` シグナルが正しく発火しています。

### 5.4 ログファイルの場所

| ログ | パス |
|---|---|
| Django アプリケーション | `/home/taskit/harness-kit/taskit/taskit-backend/logs/taskit.log` |
| Django 詳細（トレースバック） | `/home/taskit/harness-kit/taskit/taskit-backend/logs/taskit_detail.log` |
| gunicorn アクセス | `/home/taskit/harness-kit/logs/gunicorn-access.log` |
| gunicorn エラー | `/home/taskit/harness-kit/logs/gunicorn-error.log` |
| Celery | `/home/taskit/harness-kit/logs/celery.log` |
| nginx | `/var/log/nginx/access.log`, `/var/log/nginx/error.log` |

---

## 6. トラブルシューティング

### 6.1 ログインしても 403 が返る

`AUTH_ENABLED=True` の環境で `IsAdmin` チェックに失敗している可能性があります。

```bash
sudo -u taskit -i
cd ~/harness-kit/taskit/taskit-backend
source ~/harness-kit/.venv/bin/activate
python manage.py shell -c "
from tasks.models import User
print(User.objects.filter(email='admin@your-company.com').values('email', 'role', 'is_admin'))
"
```

`is_admin=True` かつ `role=ADMIN` になっていない場合は、もう一度 `createadmin` を実行するか、`User` を直接更新してください。

### 6.2 タスクを `IN_PROGRESS` にしても何も起きない

以下の順で確認:

1. **Celery ワーカーが動いているか**
   ```bash
   sudo systemctl status taskit-celery
   ```

2. **`ODIN_EXECUTION_STRATEGY` が設定されているか**
   ```bash
   grep ODIN_EXECUTION_STRATEGY /home/taskit/harness-kit/taskit/taskit-backend/.env
   ```
   未設定だと、シグナルは `get_strategy()` が `None` を返して何もしません。

3. **Odin CLI のパスが正しいか**
   ```bash
   /home/taskit/harness-kit/.venv/bin/odin --version
   ```

4. **タスクのメタデータを直接確認**
   ```bash
   cd ~/harness-kit/taskit/taskit-backend
   python testing_tools/task_inspect.py <task_id> --json
   ```
   `execution_triggered_for_history_id` が設定されていれば、シグナルは発火しています。

### 6.3 マイグレーション 0032 が当たらない

```bash
cd ~/harness-kit/taskit/taskit-backend
source ~/harness-kit/.venv/bin/activate
python manage.py showmigrations tasks | grep 0032
```

`[X]` が付いていない場合:

```bash
python manage.py migrate tasks
```

### 6.4 nginx が 502 Bad Gateway を返す

gunicorn が起動していない、もしくは別ポートで動いている可能性。

```bash
sudo systemctl status taskit-backend
sudo journalctl -u taskit-backend -n 50
ss -tlnp | grep 8000
```

### 6.5 フロントエンドの API URL が間違っている

ビルド時の環境変数が間違っているとブラウザは localhost に向かってしまいます。

```bash
cd /home/taskit/harness-kit/taskit/taskit-frontend
grep VITE_HARNESS_TIME_API_URL .env.production
npm run build
sudo systemctl reload nginx
```

### 6.6 完全再起動

```bash
sudo systemctl restart postgresql redis-server taskit-backend taskit-celery nginx
```

### 6.7 ローカル: `./dev.sh` 起動時に `pyexpat` の `ImportError` が出る

エラー例:

```
ImportError: dlopen(...pyexpat.cpython-314-darwin.so):
  Symbol not found: _XML_SetAllocTrackerActivationThreshold
  Expected in: /usr/lib/libexpat.1.dylib
```

**原因:** Homebrew の Python 3.14 が新しい `libexpat` に対してビルドされていますが、macOS 同梱の古い `/usr/lib/libexpat.1.dylib` が先に解決されているため、`pyexpat` が起動しません。pip すら呼び出せず、`dev.sh` の venv 作成直後の `ensurepip` 段階で失敗します。

**対処:** harness-kit は Python 3.12 で動作確認しています。Python 3.14 はまだ使わないでください。

```bash
# 壊れた venv を削除
rm -rf .venv

# Python 3.12 を明示して再作成
/opt/homebrew/bin/python3.12 -m venv .venv

# dev.sh を再実行（既存の .venv を検出するので作り直しません）
./dev.sh
```

恒久対策として以下のいずれか:

**A. Homebrew の python を 3.12 に固定する（推奨）**

```bash
brew unlink python python@3.14
brew link python@3.12
which python3   # → 3.12 を指していれば成功
```

**B. PATH 順を変えて asdf シムを優先する**

`~/.zshrc` に追記:

```bash
export PATH="$HOME/.asdf/shims:/opt/homebrew/bin:$PATH"
```

---

## 関連ドキュメント

- マルチユーザー機能の設計: `docs/mock-first/multi-user-project-mgmt/tracker.md`
- バックエンド詳細: `taskit/taskit-backend/CLAUDE.md`
- フロントエンド詳細: `taskit/CLAUDE.md`
- Odin CLI: `odin/README.md`
- 哲学・設計原則: `odin/docs/philosophy.md`
