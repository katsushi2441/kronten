#!/usr/bin/env python3
"""見るだけのデモを作る。動いている画面（見本データ）を依頼主のログインで開き、そのまま静的なページとして書き出す。

  KRONTEN_DATA=<見本の置き場> .venv/bin/python scripts/export_demo.py [--out outputs/_demo]
書き出すのは、架空の町の見本だけ。見本のほかの依頼主がある置き場では動かない。
"""
import argparse
import html
import json
import os
import re
import shutil
import sys
import threading
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from kronten.survey import store, web  # noqa: E402

URL = "https://proto.exbridge.jp/kronten/"
TITLE = "住民アンケートの自由記述をAIで分析（Kurage 論点AIマップ デモ）"
DESC = ("住民アンケートの自由記述やパブリックコメントを話題に分け、年代・地区と前回の調査で比べる画面のデモです。氏名や電話番号は伏せ、"
        "AI の分け方を人が直した記録が残ります。架空の町の見本で、画面を見て回れます。")
IMG = "https://proto.exbridge.jp/kronten/ogp.png"
STORE = "https://kappstore.exbridge.jp/app.php?id=10cb19eab638123f#ref=proto-kronten"
TRACK = ('<script>(function(){var s=document.createElement("script");s.src="https://kurage.exbridge.jp/simpletrack.php?url="'
         '+encodeURIComponent(location.href)+"&ref="+encodeURIComponent(document.referrer);s.async=true;document.head.appendChild(s)})();</script>'
         '<script async src="https://www.googletagmanager.com/gtag/js?id=G-BP0650KDFR"></script><script>window.dataLayer=window.dataLayer||[];'
         'function gtag(){dataLayer.push(arguments)}gtag("js",new Date());gtag("config","G-BP0650KDFR");</script>')


def fname(path):
    """/p/2/voices?topic=5 → p2-voices-topic5.html"""
    if path in ("/", ""):
        return "index.html"
    u = urllib.parse.urlsplit(path)
    s = u.path.strip("/").replace("p/", "p", 1).replace("/", "-")
    q = "-".join(k + v for k, v in urllib.parse.parse_qsl(u.query))
    q = re.sub(r"[^0-9A-Za-z]", lambda m: "%02x" % ord(m.group(0)) if ord(m.group(0)) < 256 else "u%x" % ord(m.group(0)), q)
    return s + (f"-{q}" if q else "") + ("" if s.endswith((".docx", ".xlsx")) else ".html")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "outputs", "_demo"))
    out = ap.parse_args().out
    srv = web.make_server("127.0.0.1", 0)
    con = store.connect()
    cs = con.execute("SELECT * FROM client").fetchall()
    assert len(cs) == 1 and "見本" in cs[0]["name"], "見本だけの置き場で動かしてください"
    ps = con.execute("SELECT * FROM project ORDER BY year DESC").fetchall()
    con.execute("UPDATE project SET shared=1")
    con.execute("DELETE FROM session WHERE account_id IN (SELECT id FROM account WHERE login='demo-viewer')")
    con.execute("DELETE FROM account_client WHERE account_id IN (SELECT id FROM account WHERE login='demo-viewer')")
    con.execute("DELETE FROM account WHERE login='demo-viewer'")
    pw = store.secrets.token_urlsafe(16)
    aid = store.add_account(con, "demo-viewer", "見本を見る人", pw, "viewer", [cs[0]["id"]])
    tok, _ = store.login(con, "demo-viewer", pw)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def get(p):
        return urllib.request.urlopen(urllib.request.Request(base + p, headers={"Cookie": "kronten_s=" + tok}), timeout=60).read()
    pages = ["/"]
    for p in ps:
        pid = p["id"]
        pages += [f"/p/{pid}", f"/p/{pid}/voices", f"/p/{pid}/years", f"/p/{pid}/log", f"/p/{pid}/cross"]
        pages += [f"/p/{pid}/cross?" + urllib.parse.urlencode({"attr": a}) for a in json.loads(p["attrs"])]
        for t in store.topics(con, pid):
            pages += [f"/p/{pid}/topic/{t['id']}", f"/p/{pid}/voices?topic={t['id']}"]
    newest = ps[0]["id"]
    other = ps[1]["id"] if len(ps) > 1 else ""
    files = {f"/p/{newest}/report.docx": f"/p/{newest}/report.docx?with={other}", f"/p/{newest}/report.xlsx": f"/p/{newest}/report.xlsx?with={other}"}
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    known = {p: fname(p) for p in pages}
    for p in pages:
        h = get(p).decode()
        n = known[p]
        t = html.escape(TITLE if p == "/" else re.search(r"<title>(.*?) \|", h).group(1) + "｜" + TITLE.split("（")[0] + "（デモ）")
        canon = URL if p == "/" else URL + n
        head = (f'<meta name="robots" content="index,follow,max-image-preview:large"><meta name="description" content="{html.escape(DESC)}"><link rel="canonical" href="{canon}">'
                f'<meta property="og:type" content="website"><meta property="og:title" content="{t}"><meta property="og:description" content="{html.escape(DESC)}"><meta property="og:url" content="{canon}">'
                f'<meta property="og:image" content="{IMG}"><meta name="twitter:card" content="summary_large_image">{TRACK}')
        h = re.sub(r'<meta name="robots"[^>]*>', head, h)
        h = re.sub(r"<title>.*?</title>", f"<title>{t}</title>", h)
        # ログアウト・読むだけの人に効かない操作は外し、属性の切り替えはリンクにする
        h = re.sub(r'<form class=inline method=post action="/logout">.*?</form>', "", h, flags=re.S)
        h = re.sub(r'<form class=card method=get>.*?</form>', lambda m: links(m.group(0), p, known), h, flags=re.S)
        h = re.sub(r'<form class=inline method=get action="/p/(\d+)/report.docx">.*?</form>',
                   lambda m: (f' <a class="btn sm" href="p{newest}-report.docx">Word を見る</a> <a class="btn sm" href="p{newest}-report.xlsx">Excel を見る</a>' if int(m.group(1)) == newest else ""), h, flags=re.S)
        h = re.sub(r'<input type=hidden name=csrf[^>]*>', "", h)
        h = re.sub(r'<p> *(?:<a class="btn sec sm" href="\?[^"]*">[^<]*</a> *)+</p>', "<p class=sub>デモでは、はじめの50件だけを出しています。</p>", h)

        def rel(m):
            u = html.unescape(m.group(2))
            if u.startswith("/static/"):
                return f'{m.group(1)}="{u[1:]}"'
            if u in known:
                return f'{m.group(1)}="{known[u]}"'
            return m.group(0)
        h = re.sub(r'(href|src)="(/[^"]*)"', rel, h)
        bar = ('<div class="notice" style="max-width:1100px;margin:10px auto">見るだけのデモです。町の名前も意見も、すべて架空の見本です。取り込み・分析・直す操作は入っていません。'
               f' <a href="{STORE}">商品ページ（Kurage App Store）</a></div>')
        h = h.replace("<main>", bar + "<main>", 1)
        left = re.findall(r'(?:href|action)="/[^"]*"', h)
        assert not left, (p, left)
        assert 'href="/p' not in h and 'action="/logout' not in h, p
        open(os.path.join(out, n), "w", encoding="utf-8").write(h)
    for name, p in files.items():
        open(os.path.join(out, fname(name)), "wb").write(get(p))
    shutil.copytree(web.STATIC, os.path.join(out, "static"))
    shutil.copy(os.path.join(ROOT, "demo", "ogp.png"), os.path.join(out, "ogp.png"))
    con.execute("DELETE FROM session WHERE account_id=?", (aid,))
    con.execute("DELETE FROM account_client WHERE account_id=?", (aid,))
    con.execute("DELETE FROM account WHERE id=?", (aid,))
    con.commit()
    srv.shutdown()
    print(len(pages), "ページ＋", len(files), "ファイル →", out)


def links(form, page, known):
    """選んで絞る欄を、書き出してあるページへのリンクに替える。"""
    path = page.split("?")[0]
    m = re.search(r"<select name=(\w+)", form)
    if not m:
        return ""
    if m.group(1) == "with":
        return ""
    sel = form[form.index(m.group(0)):form.index("</select>")]
    o = []
    for v, t in re.findall(r'<option value="([^"]*)"[^>]*>([^<]*)', sel):
        u = path if not v else path + "?" + urllib.parse.urlencode({m.group(1): html.unescape(v)})
        if u in known:
            o.append(f'<a class="btn {"" if u == page else "sec"} sm" href="{known[u]}">{t}</a>')
    return '<div class="card">' + " ".join(o) + "</div>"


if __name__ == "__main__":
    main()
