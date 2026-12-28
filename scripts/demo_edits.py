#!/usr/bin/env python3
"""見本に「人が直して確かめた」ところを足す（画面と報告書の見本のため）。架空の町の見本だけで使う。

  KRONTEN_DATA=<見本の置き場> .venv/bin/python scripts/demo_edits.py
意見の文で行き先を決めるので、AI が付けた話題の名前が変わっても動く。最後の3つの話題は、わざと確かめないまま残す（【下書き】の見本）。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from kronten.survey import store, web  # noqa: E402

WHO = {"name": "見本の担当"}
# (意見の一部, 行き先の話題の名前に入っている言葉)
MOVES = [("買い物に行くたびに遠くなる", ("商業", "買い物", "店")), ("監視されているようで", ("高齢", "見守り", "福祉")),
         ("ボランティアの方々の活動には", ("高齢", "見守り", "福祉")), ("佐々木", ("道路",)), ("側溝がふさがって", ("道路",)),
         ("新しい学校で仲良く", ("通学", "学校")), ("この変化を受け入れて", ("商業", "買い物", "店"))]


def main():
    con = store.connect()
    cs = con.execute("SELECT name FROM client").fetchall()
    assert len(cs) == 1 and "見本" in cs[0]["name"], "見本だけの置き場で動かしてください"
    p = con.execute("SELECT * FROM project ORDER BY year DESC LIMIT 1").fetchone()
    pid = p["id"]
    for text, words in MOVES:
        v = con.execute("SELECT v.*, t.name FROM voice v JOIN topic t ON t.id=v.topic_id WHERE v.project_id=? AND instr(v.text,?)>0 LIMIT 1", (pid, text)).fetchone()
        to = next((t for w in words for t in store.topics(con, pid) if w in t["name"]), None)
        if v and to and v["topic_id"] != to["id"]:
            print(web.do_move(con, WHO, p, {"v": [str(v["id"])], "act": ["move"], "to": [str(to["id"])]}))
    ts = [t for t in store.topics(con, pid)]
    for t in ts[:-3]:
        name = t["name"].replace("公共交通機関の整備", "バスなど公共交通").replace("ゴミ", "ごみ")
        web.do_topic(con, WHO, p, t, {"name": [name], "summary": [t["summary"].replace("ゴミ", "ごみ")], "props": ["\n".join(t["propositions"])], "act": ["check"]})
    print("確かめた話題", len(ts) - 3, "／", len(ts))


if __name__ == "__main__":
    main()
