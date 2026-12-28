"""住民の声の画面（survey）。アンケートの自由記述・パブリックコメント・ワークショップの意見を、
依頼主（市町村など）ごとに分けて取り込み、伏せる → 話題に分ける → 人が直す → 比べる → 報告書にする。

すべて手元のサーバーで動く。意見を外部の AI に送らない（送り先は KRONTEN_OLLAMA だけ）。
"""
__version__ = "1.1.0"
PRODUCT = "Kurage 論点AIマップ"

import os

os.environ.setdefault("KRONTEN_OLLAMA", "http://127.0.0.1:11434")   # 何も決めなければ、この機械の Ollama だけに頼む
