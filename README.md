# Kurage 論点AIマップ（kronten）

すでにある声（国会の発言・X の投稿・ニュースのコメント・任意の CSV）から、**話題の地図**と、話題ごとの**論点（賛成か反対かを問える1文）**を作る。誰がどこで言った声か（国会の質疑・政府の答弁・会派・年・ネット）を分けて見られる。

広聴AI（DD2030）がやっている「文章の山から話題の地図を作る」部分に、論点と出典・会派・時期の内訳を足したもの。論点の賛否と合意点は [Kurage 合意点マップ（kconsensus）](../kconsensus) に渡す。

## 住民の声の画面（1.1.0〜）

デモ（架空の町の見本）: https://proto.exbridge.jp/kronten/ ／ 導入一式: https://kappstore.exbridge.jp/app.php?id=10cb19eab638123f

住民アンケートの自由記述やパブリックコメントを、依頼主（市町村など）ごとに分けて、取り込み → 伏せる → 話題に分ける → 人が直す → 比べる → 報告書 まで進める画面。社内の1台で動かし、ブラウザーで開く。意見を外部の AI サービスに送らない。

### 置き方

```bash
python3 -m venv .venv                       # Python 3.10 以上
.venv/bin/pip install -r requirements.txt
ollama pull gemma4:12b-it-qat               # AI（約8GB）。別の機械の Ollama でもよい
export KRONTEN_OLLAMA=http://127.0.0.1:11434
.venv/bin/python -m kronten.survey init      # 最初の管理者を作る（パスワードは画面で聞く）
.venv/bin/python -m kronten.survey serve --port 8090
```

はじめの分析のときに、埋め込みのモデル（約2GB）を取ってくる。

| 環境変数 | 既定 | 中身 |
|---|---|---|
| `KRONTEN_OLLAMA` | `http://127.0.0.1:11434` | AI（Ollama）の場所 |
| `KRONTEN_LLM` | `gemma4:12b-it-qat` | モデル |
| `KRONTEN_DATA` | `data/survey` | 意見の置き場。**控えも個人情報として扱う** |
| `KRONTEN_AI_DAILY` | `500` | 1日に AI へ頼む回数の上限（見本の260件で65回） |
| `KRONTEN_BASE` | なし | `/koe` のように、下の階層で動かすとき |

127.0.0.1 だけで待つ。ほかのパソコンから開くときは、TLS のあるリバースプロキシを前に置く（`X-Forwarded-Proto: https` を渡すと Cookie に Secure が付く）。インターネットから直接開けるようにしない。

### できること・できないこと

- ログインは、管理・担当（受け持ちの依頼主だけ）・依頼主（見せるにした調査を読むだけ）の3種類。受け持ちでない調査は 404。
- CSV（UTF-8・Shift_JIS）と .xlsx。1行に1つの意見。20MB・20,000行まで。元のファイルは残さない。
- 氏名・電話・メール・番地などは、規則と AI の2段で伏せる。**漏れはある**ので人が読み、「この言葉を伏せる」で足す。
- AI が話題の一覧を作り、意見を1件ずつ話題に入れる。人が名前・要約・行き先を直し、確かめた印を付ける。全部に印が付くまで、報告書に【下書き】と出る。
- 前回の調査は、今回の話題に当てはめて比べる。どれにも近くないものは「当てはまらない」に分ける。
- 1つの意見は1つの話題だけ。賛否の集計・紙の読み取り・録音・街の地図への表示は無い。
- **住民の声の画面は、同じ材料でもやり直すと結果が少し変わる**（AI が話題を決めるため）。直し始める前にやり直しを終わらせる。下の「話題の地図」の KMeans とは違う。

見本（架空の町・260件と168件）での実測は [docs/measure.md](docs/measure.md)。

### 試験

```bash
.venv/bin/python -W ignore -m unittest discover -s tests   # AI は偽物に替えて動かす
.venv/bin/python scripts/measure_mask.py                   # 本物の AI で、氏名の伏せ漏れ
KRONTEN_DATA=/tmp/k .venv/bin/python scripts/measure_sample.py   # 本物の AI で、見本を分けて正解と比べる
```

### 前の版から上げるとき

`scripts/build_map.py`・`php/`・作ってある地図と CSV の形は変えていない（試験にも入れてある）。`requirements.txt` を入れ直すだけでよい。CSV は、前は10字未満の行を捨てていたが、2字以上なら残すように変えた。

## 話題の地図の作り方（1本）

```bash
.venv/bin/python scripts/build_map.py --slug kodomo-sns --tracker kodomo-sns --reactions kodomo-sns
.venv/bin/python scripts/build_map.py --slug mydata --theme "テーマ名" --csv data/opinions.csv   # text 列・attribute_* 列
/usr/bin/python3 scripts/shot.py outputs/<slug>/map.html   # 360/390/1280px のはみ出し確認
```

→ `outputs/<slug>/map.json` と `map.html`

## 中身

| 段 | 使うもの | 理由 |
|---|---|---|
| 材料 | 国会トラッカー（xb4g/giin の tracker_speech）・合意点マップの reaction・CSV | 「書いてもらう」入口ではなく、すでにある声を拾う |
| 区切り | 発言を200字前後に区切り、トラッカーの語の**組**を全部含む部分だけ | 1語だけで拾うと施政方針演説の別の話題まで混ざった |
| 埋め込み | intfloat/multilingual-e5-large（fastembed・手元の CPU） | 日本語に強い・外部に送らない |
| まとめ | KMeans（random_state 固定） | 同じ材料なら毎回同じ結果（広聴AIは同じ入力2回で208件中24件ぶれた） |
| 名前・要約・論点 | gemma4:12b-it-qat（0.3 の Ollama・think:false・JSON スキーマで型を縛る） | まとまり1つに1回だけ。`format:"json"` だけだと name に true が入った |

- 埋め込みは `outputs/<slug>/embeddings.npy` に保存し、件数が同じなら読み直す。
- 0.3 の Ollama は kojima で動いているがモデル置き場が ollama ユーザーの持ち物で、新しいモデル（bge-m3 等）を pull できない（2026-10-08）。埋め込みを CPU にしたのはそのため。

## 公開

公開: https://kurage.exbridge.jp/kronten.php/ （`scripts/publish.py` が kronten.php と kronten_data/ を1接続で送る）。MCP: https://kurage.exbridge.jp/kronten.php/mcp （list_maps・get_map・get_topic・search_propositions）。論点を合意点マップへ渡すのは `scripts/to_kconsensus.py`（埋め込みでほぼ同文を除き、gemma4 で「政策として賛否を問えるか・既存と同じ主張か」を判定）。

## 参考にした OSS

- Jigsaw sensemaking-tools（Apache-2.0）：論点（proposition）の生成。Gemini 前提なので考え方だけ使い、gemma4 で作り直した。
- 広聴AI（AGPL-3.0）・Talk to the City：話題の地図。コードは使っていない（AGPL を持ち込まない）。

ライセンス: MIT
