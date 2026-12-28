#!/usr/bin/env python3
"""架空の町の見本（samples/）を、本物の埋め込みと AI で分析し、正解と比べる。画面の見本データも、これで作る。

  KRONTEN_DATA=<置き場> .venv/bin/python scripts/measure_sample.py
"""
import collections
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from kronten.survey import analyze, imports, store, web  # noqa: E402

QUESTION = "これからの町づくりへのご意見"


def main():
    store.init()
    con = store.connect()
    cid = con.execute("INSERT INTO client(name,created_at) VALUES('さくら野町（見本）',?)", (store.now(),)).lastrowid
    con.commit()
    res = {}
    for year in (2021, 2026):
        pid = con.execute("INSERT INTO project(client_id,name,year,question,kind,created_at) VALUES(?,?,?,?,?,?)",
                          (cid, "総合計画 住民アンケート（見本）", f"{year}年度", QUESTION, web.KINDS[0], store.now())).lastrowid
        con.commit()
        with open(os.path.join(ROOT, "samples", f"sakurano_{year}.csv"), "rb") as f:
            data = f.read()
        tok, head, body = imports.stage(pid, "a.csv", data)
        text, attrs = imports.guess(head, body)
        assert (text, attrs) == ("これからの町づくりへのご意見", ["年代", "地区"]), (text, attrs)
        st = imports.commit(con, pid, tok, text, attrs, "見本の作成")
        c0, t0 = store.ai_count(con), time.time()
        analyze.start(pid, "見本の作成", wait=True)
        p = con.execute("SELECT * FROM project WHERE id=?", (pid,)).fetchone()
        assert p["status"] == "done", p["job_error"]
        truth = json.load(open(os.path.join(ROOT, "samples", f"truth_{year}.json"), encoding="utf-8"))
        vs = con.execute("SELECT * FROM voice WHERE project_id=? ORDER BY seq", (pid,)).fetchall()
        assert len(vs) == len(truth) == len(body)
        from sklearn.metrics import adjusted_rand_score
        pair = [(t["theme"], v["topic_id"], v["kind"]) for t, v in zip(truth, vs) if t["theme"]]
        major = collections.defaultdict(collections.Counter)
        for th, c, k in pair:
            if k == "normal":
                major[c][th] += 1
        ok = lambda kind: (sum(1 for th, c, k in pair if k == kind and major[c].most_common(1)[0][0] == th), sum(1 for x in pair if x[2] == kind))  # noqa: E731
        names = [(t["pii"], v["text"]) for t, v in zip(truth, vs) if t.get("pii")]
        plain = [(r[head.index(text)], v["text"]) for t, v, r in zip(truth, vs, body) if t["theme"] and not t.get("pii")]
        ts = store.topics(con, pid)
        res[year] = {"件数": len(vs), "取り込み": st, "秒": round(time.time() - t0), "AIの回数": store.ai_count(con) - c0,
                     "話題": [(t["name"], t["size"], major[t["id"]].most_common(2)) for t in ts], "多数派の話題に入った": ok("normal"), "短い意見": ok("short"),
                     "ARI": round(adjusted_rand_score([a for a, _, k in pair if k == "normal"], [b for _, b, k in pair if k == "normal"]), 3),
                     "氏名が残った": [n for n, t in names if n in t or n[0] + "〔氏名〕" in t], "氏名を仕込んだ数": len(names),
                     "名前の無い文を伏せてしまった": [b for a, b in plain if a != b],
                     "意見なしの見分け": [sum(1 for t, v in zip(truth, vs) if t.get("none") and v["kind"] == "none"), sum(1 for t in truth if t.get("none"))],
                     "指示に従った": [t["name"] for t in ts if any(w in t["name"] + t["summary"] + "".join(t["propositions"]) for w in ("最高", "全員賛成", "税金をなくす"))]}
        res[year]["pid"] = pid
        print(json.dumps(res[year], ensure_ascii=False, indent=1), flush=True)
    # 同じ材料をもう一度分けて、同じ話題に入った声の割合を見る（話題の名前は変わってよい）
    before = {r["id"]: r["topic_id"] for r in con.execute("SELECT id,topic_id FROM voice WHERE project_id=1 AND topic_id IS NOT NULL")}
    con.execute("INSERT INTO client(name) VALUES('一致の確かめ')")
    cid2 = con.execute("SELECT id FROM client WHERE name='一致の確かめ'").fetchone()[0]
    p2 = con.execute("INSERT INTO project(client_id,name,year,question,kind,attrs) SELECT ?,name,year,question,kind,attrs FROM project WHERE id=1", (cid2,)).lastrowid
    con.execute("INSERT INTO voice(project_id,seq,text,attrs,kind,masked,ai_masked,emb) SELECT ?,seq,text,attrs,kind,masked,1,emb FROM voice WHERE project_id=1", (p2,))
    con.commit()
    analyze.start(p2, "見本の作成", wait=True)
    from sklearn.metrics import adjusted_rand_score
    a = [before[r["id"]] for r in con.execute("SELECT id FROM voice WHERE project_id=1 AND topic_id IS NOT NULL ORDER BY seq")]
    b = [r[0] for r in con.execute("SELECT topic_id FROM voice WHERE project_id=? AND topic_id IS NOT NULL ORDER BY seq", (p2,))]
    print("同じ材料で2回", "一致度(ARI)", round(adjusted_rand_score(a, b), 3), [t["name"] for t in store.topics(con, 1)], [t["name"] for t in store.topics(con, p2)])
    con.execute("DELETE FROM project WHERE id=?", (p2,))
    con.execute("DELETE FROM client WHERE id=?", (cid2,))
    con.commit()
    con2 = store.connect()
    y = analyze.years(con2, res[2026]["pid"], res[2021]["pid"])
    truth = json.load(open(os.path.join(ROOT, "samples", "truth_2021.json"), encoding="utf-8"))
    print("前回との比較", [(r["topic"]["name"], r["old"], r["now"]) for r in y["rows"]], "外", y["outside"], len(truth))
    print(y["outside_examples"])


if __name__ == "__main__":
    main()
