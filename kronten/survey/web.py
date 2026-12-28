"""画面。標準ライブラリだけの小さな HTTP サーバー。社内の LAN か、HTTPS の中継の後ろで動かす（KRONTEN_BASE に中継のパス）。"""
import email.parser
import email.policy
import html
import json
import os
import sqlite3
import urllib.parse
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import PRODUCT, __version__, analyze, imports, mask, report_out, store

STATIC = os.path.join(os.path.dirname(__file__), "static")
BASE = os.environ.get("KRONTEN_BASE", "").rstrip("/")
KINDS = ["住民アンケートの自由記述", "パブリックコメントの意見", "ワークショップの意見", "窓口や電話で聞いた意見"]
COLORS = ["#0a9a8f", "#e07a2e", "#4a6fd1", "#c2417a", "#6a9a1f", "#8a55c7", "#d4a017", "#2a8bb5", "#b5482a", "#3f7f5f", "#7a6a55", "#5a5ad1", "#a0336a", "#2f9e7e"]


def e(s):
    return html.escape(str("" if s is None else s), quote=True)


class Bad(Exception):
    """画面に出す、入力の間違い。"""


class NotFound(Exception):
    pass


def shell(u, title, body, notice=None, p=None, tab=""):
    nav = ""
    if u:
        items = [(f"{BASE}/", "調査の一覧")]
        if u["role"] == "admin":
            items.append((f"{BASE}/admin", "依頼主とログイン"))
        nav = "".join(f'<a href="{h}">{t}</a>' for h, t in items)
        nav += (f'<form class=inline method=post action="{BASE}/logout"><input type=hidden name=csrf value="{e(u["csrf"])}">'
                f'<button class="btn sec sm">ログアウト（{e(u["name"])}）</button></form>')
    sub = ""
    if p:
        tabs = [("", "話題"), ("voices", "意見の一覧"), ("cross", "属性で比べる"), ("years", "前回と比べる"), ("log", "直した記録")]
        if u["role"] != "viewer":
            tabs.insert(0, ("import", "取り込み"))
        sub = (f'<p class=sub>{e(p["client"])}</p><h1>{e(p["name"])} <span class=sub>{e(p["year"])}</span></h1><nav class="tabs ptabs">'
               + "".join(f'<a class="{"on" if k == tab else ""}" href="{BASE}/p/{p["id"]}{"/" + k if k else ""}">{t}</a>' for k, t in tabs) + "</nav>")
    n = f'<div class="notice {"ok" if notice[0] == "ok" else ""}">{e(notice[1])}</div>' if notice else ""
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>{e(title)} | {PRODUCT}</title><link rel="stylesheet" href="{BASE}/static/style.css"><link rel="icon" href="{BASE}/static/mascot.png"></head>
<body><header class="top"><div class="topin"><a class="brand" href="{BASE}/"><img src="{BASE}/static/logo-mark-128.png" width="36" height="36" alt="株式会社エクスブリッジ"><img class="mascot" src="{BASE}/static/mascot.png" width="34" height="38" alt="Kurage">{PRODUCT}<small>住民の声</small></a><nav class="tabs">{nav}</nav></div></header>
<main>{sub}{n}{body}</main>
<footer class="foot">{PRODUCT} {__version__}。話題の名前・要約・論点は AI の案です。人が意見の文と見比べて確かめてください。件数は意見の数で、住民全体の割合ではありません。</footer></body></html>"""


def csrf(u):
    return f'<input type=hidden name=csrf value="{e(u["csrf"])}">'


def edit(u):
    return u["role"] in ("admin", "staff")


def options(pairs, sel=None):
    return "".join(f'<option value="{e(k)}"{" selected" if str(k) == str(sel) else ""}>{e(t)}</option>' for k, t in pairs)


def pp(x):
    return "－" if x is None else f"{x}%"


# ---- 画面
def page_login(msg=""):
    return shell(None, "ログイン", f'<div class="card login"><h1>ログイン</h1>{"<p class=notice>" + e(msg) + "</p>" if msg else ""}<form method=post action="{BASE}/login">'
                 '<p><label>ログインID<br><input type=text name=login autocomplete=username required></label></p>'
                 '<p><label>パスワード<br><input type=password name=password autocomplete=current-password required></label></p><button class=btn>ログイン</button></form></div>')


def page_list(con, u, notice=None):
    ps = store.projects_of(con, u)
    b = ["<h1>調査の一覧</h1>"]
    last = None
    for p in ps:
        if p["client"] != last:
            b.append(f"<h2>{e(p['client'])}</h2>")
            last = p["client"]
        n = con.execute("SELECT COUNT(*) FROM voice WHERE project_id=?", (p["id"],)).fetchone()[0]
        st = {"new": "取り込み前", "imported": "分析前", "running": "分析中", "done": "分析済み", "failed": "止まった"}[p["status"]]
        b.append(f'<div class="card row"><div><a href="{BASE}/p/{p["id"]}"><b>{e(p["name"])}</b></a> <span class=sub>{e(p["year"])}・{e(p["kind"])}</span></div>'
                 f'<div class=sub>{n:,}件・{st}{"・依頼主に公開中" if p["shared"] and edit(u) else ""}</div></div>')
    if not ps:
        b.append("<p class=muted>見られる調査がまだありません。</p>")
    if edit(u):
        cs = store.clients_of(con, u)
        if cs:
            b.append(f'<h2>調査を作る</h2><form class="card fgrid" method=post action="{BASE}/new">{csrf(u)}'
                     f'<label>依頼主<select name=client>{options((c[0], c[1]) for c in cs)}</select></label>' +
                     '<label>調査の名前<input type=text name=name required maxlength=80 placeholder="第3次総合計画 住民アンケート"></label>'
                     '<label>年度<input type=text name=year maxlength=20 placeholder="2026年度"></label>'
                     f'<label>種類<select name=kind>{options((k, k) for k in KINDS)}</select></label>'
                     '<label class=w>質問の文・テーマ<input type=text name=question maxlength=200 placeholder="これからのまちづくりについて、ご意見をお書きください"></label>'
                     '<div class=w><button class=btn>作る</button></div></form>')
        else:
            b.append("<p>先に「依頼主とログイン」で依頼主を作ってください。</p>")
    return shell(u, "調査の一覧", "".join(b), notice)


def page_admin(con, u, notice=None):
    cs = con.execute("SELECT * FROM client ORDER BY name").fetchall()
    b = [f'<h1>依頼主とログイン</h1><h2>依頼主</h2><div class=card><ul>{"".join("<li>" + e(c[1]) + "</li>" for c in cs) or "<li>まだありません</li>"}</ul>'
         f'<form method=post action="{BASE}/admin/client">{csrf(u)}<input type=text name=name required maxlength=60 placeholder="◯◯町"> <button class="btn sm">依頼主を足す</button></form></div>',
         '<h2>ログイン</h2><div class=tw><table><tr><th>ID</th><th>名前</th><th>できること</th><th>見られる依頼主</th><th></th></tr>']
    role = {"admin": "管理（全部）", "staff": "担当（受け持ちの依頼主）", "viewer": "依頼主（公開した調査を見るだけ）"}
    for a in con.execute("SELECT * FROM account ORDER BY role, login").fetchall():
        own = "全部" if a["role"] == "admin" else "、".join(c["name"] for c in store.clients_of(con, dict(a)))
        btn = "" if a["id"] == u["id"] else (f'<form class=inline method=post action="{BASE}/admin/toggle">{csrf(u)}<input type=hidden name=id value={a["id"]}>'
                                             f'<button class="btn sec sm">{"止める" if a["active"] else "使えるようにする"}</button></form>')
        b.append(f'<tr><td>{e(a["login"])}</td><td>{e(a["name"])}</td><td>{role[a["role"]]}</td><td>{e(own)}</td><td>{btn}</td></tr>')
    b.append(f'</table></div><h2>ログインを足す</h2><form class="card fgrid" method=post action="{BASE}/admin/account">{csrf(u)}'
             '<label>ログインID<input type=text name=login required maxlength=40></label><label>名前<input type=text name=name required maxlength=40></label>'
             '<label>パスワード（10文字以上）<input type=password name=password required minlength=10 autocomplete=new-password></label>'
             f'<label>できること<select name=role>{options(role.items())}</select></label>'
             f'<div class=w>見られる依頼主: {"".join(f"<label class=ck><input type=checkbox name=clients value={c[0]}> {e(c[1])}</label>" for c in cs)}</div><div class=w><button class=btn>足す</button></div></form>')
    return shell(u, "依頼主とログイン", "".join(b), notice)


def svg_map(con, p, ts):
    vs = con.execute("SELECT x,y,topic_id FROM voice WHERE project_id=? AND x IS NOT NULL", (p["id"],)).fetchall()
    if len(vs) < 3:
        return ""
    W, H = 860, 420
    xs, ys = [v["x"] for v in vs], [v["y"] for v in vs]
    fx = lambda x: 24 + (x - min(xs)) / ((max(xs) - min(xs)) or 1) * (W - 48)  # noqa: E731
    fy = lambda y: 24 + (y - min(ys)) / ((max(ys) - min(ys)) or 1) * (H - 48)  # noqa: E731
    no = {t["id"]: i for i, t in enumerate(ts)}
    o = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="話題の近さの図">']
    o += [f'<circle cx="{fx(v["x"]):.1f}" cy="{fy(v["y"]):.1f}" r="4" fill="{COLORS[no[v["topic_id"]] % 14]}" opacity=".5"/>' for v in vs if v["topic_id"] in no]
    for t in ts:
        m = [v for v in vs if v["topic_id"] == t["id"]]
        if m:
            x, y = fx(sum(v["x"] for v in m) / len(m)), fy(sum(v["y"] for v in m) / len(m))
            o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="14" fill="#fff" stroke="{COLORS[no[t["id"]] % 14]}" stroke-width="3"/>'
                     f'<text x="{x:.1f}" y="{y + 5:.1f}" font-size="14" font-weight="700" text-anchor="middle" fill="#1f2a37">{no[t["id"]] + 1}</text>')
    return ('<h2>話題の近さ</h2><div class="card chart">' + "".join(o) + '</svg><p class=sub>1つの点が1つの意見です。近い点は意味が近い意見で、番号は下の話題と同じです。街の地図ではありません。</p></div>')


def page_topics(con, u, p, notice=None):
    ts = store.topics(con, p["id"])
    f = report_out.facts(con, p)
    b = []
    if p["status"] == "running":
        b.append(f'<meta http-equiv="refresh" content="5"><div class=notice>分析中です。{e(p["job_note"])}</div>')
    if p["status"] == "failed":
        b.append(f'<div class=notice>{e(p["job_error"])}</div>')
    if not f["n"]:
        b.append(f'<p>まだ意見がありません。{"「取り込み」から CSV か Excel を入れてください。" if edit(u) else ""}</p>')
    b.append(f'<div class=kpi><div><small>取り込んだ意見</small><b>{f["n"]:,}</b><small>うち「特になし」など {f["none"]}</small></div><div><small>話題</small><b>{len(ts)}</b><small>人が確かめた {sum(1 for t in ts if t["checked_by"])}</small></div>'
             f'<div><small>伏せた所</small><b>{sum(f["masked"].values())}</b><small>氏名・電話など</small></div><div><small>人が移した意見</small><b>{f["moved"]}</b><small>AI の分け方から</small></div></div>')
    if edit(u) and f["n"] and p["status"] != "running":
        warn = '<label class=ck><input type=checkbox name=again value=1 required> 話題をはじめから作り直す（人が直した名前と分け方は消えます。記録は残ります）</label>' if ts else ""
        b.append(f'<div class=card style="margin-top:12px"><form method=post action="{BASE}/p/{p["id"]}/run">{csrf(u)}{warn}<label>話題の数 <input type=number name=k min=2 max=30 placeholder="自動" style="width:90px"></label> <button class=btn>{"もう一度分析する" if ts else "分析を始める"}</button>'
                 f' <span class=sub>今日の AI の回数 {store.ai_count(con)}／{store.ai_limit()}</span></form></div>')
    if ts:
        others = [o for o in store.projects_of(con, u) if o["client_id"] == p["client_id"] and o["id"] != p["id"] and o["status"] == "done"]
        sel = f'<select name=with><option value="">前回との比較を入れない</option>{options((o["id"], o["name"] + " " + o["year"]) for o in others)}</select>' if others else ""
        b.append(f'<div class="card" style="margin-top:12px"><b>報告書</b>{"（下書き。確かめていない話題があります）" if f["draft"] else ""}<form class=inline method=get action="{BASE}/p/{p["id"]}/report.docx"> {sel} <button class="btn sm">Word で出す</button> <button class="btn sm" formaction="{BASE}/p/{p["id"]}/report.xlsx">Excel で出す</button></form></div>')
        b.append(svg_map(con, p, ts))
        b.append("<h2>話題</h2>")
        n = sum(t["size"] for t in ts)
        for i, t in enumerate(ts):
            qs = "".join(f"<li>{e(v['text'][:160])}</li>" for v in analyze.quotes(con, t["id"], 3))
            b.append(f'<div class=card style="margin-bottom:10px;border-left:6px solid {COLORS[i % 14]}"><h3 style="margin-top:0">{i + 1}. <a href="{BASE}/p/{p["id"]}/topic/{t["id"]}">{e(t["name"])}</a> <span class=sub>{t["size"]}件（{pp(analyze.pct(t["size"], n))}）</span>'
                     f' <span class="status {"st-applied" if t["checked_by"] else "st-pending"}">{"確かめた" if t["checked_by"] else "AI の案（未確認）"}</span></h3><p>{e(t["summary"])}</p>'
                     + "".join(f"<p class=prop>論点の案: {e(x)}</p>" for x in t["propositions"]) + f"<ul class=q>{qs}</ul></div>")
        dup = analyze.duplicates(con, p["id"])
        if dup:
            b.append("<h2>同じ文で届いた意見</h2><div class=card><ul>" + "".join(f"<li>{d['n']}件: {e(d['text'][:120])}</li>" for d in dup) + "</ul><p class=sub>1件ずつ数えています。まとめて出された意見の扱いは、依頼主と決めてください。</p></div>")
    if edit(u):
        b.append(f'<h2>この調査の扱い</h2><div class=card><form class=inline method=post action="{BASE}/p/{p["id"]}/share">{csrf(u)}<input type=hidden name=on value={0 if p["shared"] else 1}>'
                 f'<button class="btn sec sm">{"依頼主に見せるのをやめる" if p["shared"] else "依頼主のログインに見せる"}</button></form> '
                 f'<form class=inline method=post action="{BASE}/p/{p["id"]}/delete">{csrf(u)}<label class=ck>消すときは調査の名前を入れる <input type=text name=confirm></label> <button class="btn warn sm">意見ごと消す</button></form></div>')
    return shell(u, p["name"], "".join(b), notice, p, "")


def page_import(con, u, p, notice=None, st=None):
    b = [f'<h2>CSV・Excel を取り込む</h2><div class=card><form method=post enctype="multipart/form-data" action="{BASE}/p/{p["id"]}/upload">{csrf(u)}<input type=file name=file accept=".csv,.xlsx" required> <button class=btn>見本を見る</button></form>'
         f'<p class=sub>1行目が見出し、2行目から1行に1つの意見。20MB・{imports.MAX_ROWS:,}行まで。氏名や電話の列は、取り込む列に選ばないでください。元のファイルは保存せず、伏せたあとの文だけを残します。</p></div>']
    if st:
        tok, head, body = st
        g, attrs = imports.guess(head, body)
        ti = head.index(g)
        b.append(f'<h2>取り込む列を選ぶ（{len(body):,}行）</h2><form class=card method=post action="{BASE}/p/{p["id"]}/commit">{csrf(u)}<input type=hidden name=tok value="{tok}">'
                 f'<p><label>意見の列 <select name=text>{options(((h, h) for h in head), g)}</select></label></p><p>比べるのに使う列: '
                 + "".join(f'<label class=ck><input type=checkbox name=attrs value="{e(h)}" {"checked" if h in attrs else ""}> {e(h)}</label>' for h in head) + "</p>"
                 "<h3>伏せたあとの見本（はじめの5行）</h3><ul class=q>" + "".join(f"<li>{e(mask.by_rules(r[ti])[0][:200])}</li>" for r in body[:5]) + "</ul><button class=btn>取り込む</button></form>")
    return shell(u, "取り込み", "".join(b), notice, p, "import")


def page_voices(con, u, p, qs, notice=None):
    ts = store.topics(con, p["id"])
    tid, q, only = qs.get("topic", ""), qs.get("q", "").strip(), qs.get("only", "")
    w, a = ["project_id=?"], [p["id"]]
    if tid.isdigit():
        w.append("topic_id=?")
        a.append(int(tid))
    if q:
        w.append("text LIKE ? ESCAPE '\\'")
        a.append("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    if only == "masked":
        w.append("text LIKE '%〔%'")
    if only == "moved":
        w.append("topic_id IS NOT ai_topic_id")
    if only == "none":
        w.append("kind='none'")
    page = max(1, int(qs.get("page", "1")) if qs.get("page", "1").isdigit() else 1)
    n = con.execute(f"SELECT COUNT(*) FROM voice WHERE {' AND '.join(w)}", a).fetchone()[0]
    vs = con.execute(f"SELECT * FROM voice WHERE {' AND '.join(w)} ORDER BY seq LIMIT 50 OFFSET ?", a + [(page - 1) * 50]).fetchall()
    opt = lambda s: options(((t["id"], t["name"]) for t in ts), s)  # noqa: E731
    b = [f'<form class=card method=get><select name=topic><option value="">すべての話題</option>{opt(tid)}</select> <select name=only>'
         + options([("", "すべて"), ("masked", "伏せた所がある"), ("moved", "人が移した"), ("none", "意見なし")], only)
         + f'</select> <input type=text name=q value="{e(q)}" placeholder="言葉で探す"> <button class="btn sm">絞る</button> <span class=sub>{n:,}件</span></form>']
    if edit(u):
        b.append(f'<form class=card style="margin-top:10px" method=post action="{BASE}/p/{p["id"]}/hide">{csrf(u)}<label>伏せ漏れを見つけたら、この調査の全部の意見で伏せる: <input type=text name=word minlength=2 maxlength=40 required></label> <button class="btn sm">この言葉を伏せる</button></form>')
    b.append((f'<form method=post action="{BASE}/p/{p["id"]}/move">{csrf(u)}' if edit(u) else "<div>") + f'<div class=tw style="margin-top:10px"><table><tr>{"<th></th>" if edit(u) else ""}<th>番号</th><th>意見</th><th>話題</th></tr>')
    names = {t["id"]: t["name"] for t in ts}
    for v in vs:
        at = "・".join(x for x in json.loads(v["attrs"]).values() if x)
        tag = "" if v["quote_ok"] else " <span class=status>代表に載せない</span>"
        mv = " <span class='status st-pending'>人が移した</span>" if v["topic_id"] != v["ai_topic_id"] else ""
        ck = f"<td><input type=checkbox name=v value={v['id']}></td>" if edit(u) else ""
        b.append(f"<tr>{ck}<td class=n>{v['seq']}</td><td>{e(v['text'])}<br><span class=sub>{e(at)}</span>{tag}</td><td>{e(names.get(v['topic_id'], '－'))}{mv}</td></tr>")
    b.append("</table></div>")
    if edit(u) and ts:
        b.append(f'<p>選んだ意見を <select name=to>{opt("")}<option value=new>新しい話題を作って</option></select> <input type=text name=newname maxlength=30 placeholder="新しい話題の名前"> <button class="btn sm" name=act value=move>へ移す</button>'
                 ' <button class="btn sec sm" name=act value=quote>代表の声に載せない／戻す</button></p>')
    b.append(("</form>" if edit(u) else "</div>") + "<p>" + " ".join(f'<a class="btn sec sm" href="?{e(urllib.parse.urlencode({"topic": tid, "q": q, "only": only, "page": x}))}">{t}</a>' for x, t in ([(page - 1, "前の50件")] if page > 1 else []) + ([(page + 1, "次の50件")] if page * 50 < n else [])) + "</p>")
    return shell(u, "意見の一覧", "".join(b), notice, p, "voices")


def page_topic(con, u, p, t, notice=None):
    ro = "" if edit(u) else "disabled"
    b = [f'<h2>{e(t["name"])} <span class=sub>{t["size"]}件</span></h2>' + (f'<form class="card fgrid" method=post action="{BASE}/p/{p["id"]}/topic/{t["id"]}">{csrf(u)}' if edit(u) else '<div class="card fgrid">') +
         f'<label class=w>話題の名前<input type=text name=name value="{e(t["name"])}" maxlength=40 required {ro}></label><label class=w>要約<textarea name=summary rows=3 maxlength=400 {ro}>{e(t["summary"])}</textarea></label>'
         f'<label class=w>論点の案（1行に1つ）<textarea name=props rows=3 maxlength=400 {ro}>{e(chr(10).join(t["propositions"]))}</textarea></label>']
    if edit(u):
        b.append('<div class=w><button class=btn name=act value=check>意見の文と見比べて確かめた</button> <button class="btn sec" name=act value=save>保存だけする</button></div>')
    b.append("</form>" if edit(u) else "</div>")
    if t["edited"]:
        b.append(f'<p class=sub>AI の最初の案: {e(t["ai_name"] or "（人が作った話題）")} ／ {e(t["ai_summary"])}</p>')
    if t["checked_by"]:
        b.append(f'<p class=sub>確かめた人: {e(t["checked_by"])}（{e(t["checked_at"][:16])}）</p>')
    b.append('<h2>代表の声</h2><ul class="card q">' + "".join(f"<li>{e(v['text'])}</li>" for v in analyze.quotes(con, t["id"], 8)) + f'</ul><p><a class="btn sec sm" href="{BASE}/p/{p["id"]}/voices?topic={t["id"]}">この話題の意見を全部見る</a></p>')
    if edit(u):
        o = options((x["id"], x["name"]) for x in store.topics(con, p["id"]) if x["id"] != t["id"])
        if o:
            b.append(f'<h2>ほかの話題とまとめる</h2><form class=card method=post action="{BASE}/p/{p["id"]}/topic/{t["id"]}/merge">{csrf(u)}この話題の意見を <select name=to>{o}</select> <button class="btn sm">に入れる</button></form>')
    return shell(u, t["name"], "".join(b), notice, p, "")


def page_cross(con, u, p, qs):
    attrs = json.loads(p["attrs"])
    if not attrs:
        return shell(u, "属性で比べる", "<p>比べられる列（年代・地区など）を取り込んでいません。</p>", None, p, "cross")
    a = qs.get("attr") if qs.get("attr") in attrs else attrs[0]
    x = analyze.cross(con, p["id"], a)
    b = ['<form class=card method=get><select name=attr onchange="this.form.submit()">' + options(((k, k) for k in attrs), a) + '</select> <button class="btn sm">比べる</button></form>'
         '<div class=tw style="margin-top:10px"><table class=heat><tr><th>話題</th>' + "".join(f"<th>{e(g)}<br><small>{n}件</small></th>" for g, n in x["groups"]) + "</tr>"]
    for t, cells in x["rows"]:
        b.append(f'<tr><td style="text-align:left">{e(t["name"])}</td>' + "".join(
            f'<td style="background:rgba(47,111,209,{min(.6, (q or 0) / 60):.2f})">{pp(q)}<br><small>{c}件</small></td>' for c, q in (cells[g] for g, _ in x["groups"])) + "</tr>")
    b.append(f'</table></div><p class=sub>割合は、その区分の意見の中での割合です。{analyze.SMALL}件より少ない区分は、だれの声か分かってしまうので割合を出しません。{"区分が多いので、件数の多い20だけ出しています。" if x["omitted"] else ""}</p>')
    return shell(u, "属性で比べる", "".join(b), None, p, "cross")


def page_years(con, u, p, qs):
    others = [o for o in store.projects_of(con, u) if o["client_id"] == p["client_id"] and o["id"] != p["id"] and o["status"] == "done"]
    if not others or p["status"] != "done":
        return shell(u, "前回と比べる", "<p>同じ依頼主の、分析の終わった調査が2つ要ります。</p>", None, p, "years")
    o = next((x for x in others if str(x["id"]) == qs.get("with")), others[0])
    y = analyze.years(con, p["id"], o["id"])
    b = ['<form class=card method=get><select name=with>' + options(((x["id"], x["name"] + " " + x["year"]) for x in others), o["id"]) + '</select> <button class="btn sm">比べる</button></form>'
         f'<div class=tw style="margin-top:10px"><table><tr><th>話題（今回）</th><th class=n>{e(o["year"] or "前回")}（{y["old"]}件）</th><th class=n>{e(p["year"] or "今回")}（{y["now"]}件）</th></tr>']
    for r in y["rows"]:
        b.append(f'<tr><td>{e(r["topic"]["name"])}</td><td class=n>{pp(r["old"][1])}<br><small>{r["old"][0]}件</small></td><td class=n>{pp(r["now"][1])}<br><small>{r["now"][0]}件</small></td></tr>')
    b.append(f'<tr><td>今回の話題に当てはまらない</td><td class=n>{pp(y["outside"][1])}<br><small>{y["outside"][0]}件</small></td><td class=n>－</td></tr></table></div>'
             '<p class=sub>前回の意見を、意味の近さで今回の話題に当てはめて数えています。質問の文・配り方・答えた人が違えば、差は意見の変化とは限りません。</p>')
    if y["outside_examples"]:
        b.append("<h2>今回の話題に当てはまらない前回の意見（例）</h2><ul class='card q'>" + "".join(f"<li>{e(t)}</li>" for t in y["outside_examples"]) + "</ul>")
    return shell(u, "前回と比べる", "".join(b), None, p, "years")


def page_log(con, u, p):
    rows = con.execute("SELECT * FROM edit_log WHERE project_id=? ORDER BY id DESC LIMIT 500", (p["id"],)).fetchall()
    return shell(u, "直した記録", "<div class=tw><table><tr><th>日時</th><th>だれが</th><th>何を</th><th>前</th><th>後</th></tr>" + "".join(
        "<tr>" + "".join(f"<td>{e(r[k])}</td>" for k in ("at", "who", "what", "before", "after")) + "</tr>" for r in rows) + "</table></div>", None, p, "log")


# ---- 書き込み（どれも、調査を見てよい担当かどうかを先に確かめてから呼ばれる）
def do_move(con, u, p, form):
    ids = [int(x) for x in form.get("v", []) if x.isdigit()]
    if not ids:
        raise Bad("意見を選んでください。")
    vs = con.execute(f"SELECT id,seq,topic_id,quote_ok FROM voice WHERE project_id=? AND id IN ({','.join('?' * len(ids))})", [p["id"]] + ids).fetchall()
    if one(form, "act") == "quote":
        for v in vs:
            con.execute("UPDATE voice SET quote_ok=? WHERE id=?", (0 if v["quote_ok"] else 1, v["id"]))
        store.log(con, p["id"], u["name"], "代表の声に載せるかを変えた", "", "番号 " + "、".join(str(v["seq"]) for v in vs))
        con.commit()
        return f"{len(vs)}件を変えました。"
    names = {t["id"]: t["name"] for t in store.topics(con, p["id"])}
    to = one(form, "to")
    if to == "new":
        nm = one(form, "newname").strip()
        if not nm:
            raise Bad("新しい話題の名前を入れてください。")
        to = con.execute("INSERT INTO topic(project_id,name,summary) VALUES(?,?,'')", (p["id"], nm)).lastrowid
        names[to] = nm
    elif not to.isdigit() or int(to) not in names:
        raise Bad("移す先の話題を選んでください。")
    to = int(to)
    touched = {to} | {v["topic_id"] for v in vs}
    for v in vs:
        con.execute("UPDATE voice SET topic_id=? WHERE id=?", (to, v["id"]))
        store.log(con, p["id"], u["name"], f"意見 {v['seq']} を移した", names.get(v["topic_id"], "－"), names[to])
    # 中身が変わった話題は、確かめ直しにする
    con.executemany("UPDATE topic SET checked_by='', checked_at='' WHERE id=?", [(t,) for t in touched if t])
    con.commit()
    return f"{len(vs)}件を「{names[to]}」へ移しました。中身の変わった話題は、もう一度確かめてください。"


def do_topic(con, u, p, t, form):
    new = {"name": one(form, "name").strip()[:40], "summary": one(form, "summary").strip()[:400],
           "propositions": [x.strip() for x in one(form, "props").splitlines() if x.strip()][:5]}
    if not new["name"]:
        raise Bad("話題の名前を入れてください。")
    for k, lab in (("name", "話題の名前"), ("summary", "要約"), ("propositions", "論点の案")):
        if new[k] != t[k]:
            store.log(con, p["id"], u["name"], lab + "を直した", " ／ ".join(t[k]) if k == "propositions" else t[k], " ／ ".join(new[k]) if k == "propositions" else new[k])
    ck = one(form, "act") == "check"
    changed = any(new[k] != t[k] for k in new)
    con.execute("UPDATE topic SET name=?, summary=?, propositions=?, checked_by=?, checked_at=? WHERE id=?",
                (new["name"], new["summary"], json.dumps(new["propositions"], ensure_ascii=False),
                 u["name"] if ck else "" if changed else t["checked_by"], store.now() if ck else "" if changed else t["checked_at"], t["id"]))
    if ck:
        store.log(con, p["id"], u["name"], "話題を確かめた", "", new["name"])
    con.commit()
    return "確かめたことを記録しました。" if ck else "保存しました。"


def do_merge(con, u, p, t, form):
    to = next((x for x in store.topics(con, p["id"]) if str(x["id"]) == one(form, "to") and x["id"] != t["id"]), None)
    if not to:
        raise Bad("まとめる先の話題を選んでください。")
    con.execute("UPDATE voice SET topic_id=? WHERE topic_id=? AND project_id=?", (to["id"], t["id"], p["id"]))
    con.execute("DELETE FROM topic WHERE id=?", (t["id"],))
    con.execute("UPDATE topic SET checked_by='', checked_at='' WHERE id=?", (to["id"],))
    store.log(con, p["id"], u["name"], "話題をまとめた", t["name"], to["name"])
    con.commit()
    return to["id"]


def do_hide(con, u, p, form):
    w = one(form, "word").strip()
    if len(w) < 2:
        raise Bad("2文字以上の言葉を入れてください。")
    n = 0
    for v in con.execute("SELECT id,text,masked FROM voice WHERE project_id=? AND instr(text,?)>0", (p["id"], w)).fetchall():
        t, c = mask.hide(v["text"], w)
        m = json.loads(v["masked"])
        m["人が伏せた"] = m.get("人が伏せた", 0) + c
        n += c
        con.execute("UPDATE voice SET text=?, masked=? WHERE id=?", (t, json.dumps(m, ensure_ascii=False), v["id"]))
    k = 0
    for t in store.topics(con, p["id"]):   # AI の要約に名前が写っていることもある
        c = {f: t[f].replace(w, "〔氏名〕") for f in ("name", "summary", "ai_name", "ai_summary")}
        c["propositions"], c["ai_propositions"] = (json.dumps([x.replace(w, "〔氏名〕") for x in t[f]], ensure_ascii=False) for f in ("propositions", "ai_propositions"))
        k += con.execute("UPDATE topic SET name=:name,summary=:summary,ai_name=:ai_name,ai_summary=:ai_summary,propositions=:propositions,ai_propositions=:ai_propositions WHERE id=:id", {**c, "id": t["id"]}).rowcount
    con.execute("UPDATE edit_log SET before=replace(before,?,'〔氏名〕'), after=replace(after,?,'〔氏名〕') WHERE project_id=?", (w, w, p["id"]))
    store.log(con, p["id"], u["name"], "言葉を伏せた", "", f"{n}か所")   # 伏せた言葉そのものは記録に書かない
    con.commit()
    return f"{n}か所を伏せました。"


def one(form, k):
    return (form.get(k) or [""])[0]


class H(BaseHTTPRequestHandler):
    server_version = "kronten"
    sys_version = ""

    def log_message(self, fmt, *a):
        pass

    def send(self, body, status=200, ctype="text/html; charset=utf-8", extra=()):
        body = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        for k, v in [("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("X-Frame-Options", "DENY"), ("Referrer-Policy", "same-origin"),
                     ("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"), *extra]:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def go(self, to, msg=None, extra=()):
        if msg:
            to += ("&" if "?" in to else "?") + "msg=" + urllib.parse.quote(msg)
        self.send("", 303, extra=[("Location", BASE + to), *extra])

    def token(self):
        try:
            c = SimpleCookie(self.headers.get("Cookie", "")).get("kronten_s")
        except Exception:  # noqa: BLE001
            return ""
        return c.value if c else ""

    def form(self):
        """(値, ファイル)。urlencoded と multipart の両方。"""
        n = int(self.headers.get("Content-Length") or 0)
        if n > imports.MAX_BYTES + 100000:
            self.close_connection = True
            raise Bad("ファイルが大きすぎます（20MBまで）。")
        raw, ct = self.rfile.read(n), self.headers.get("Content-Type", "")
        if ct.startswith("multipart/form-data"):
            m = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(b"Content-Type: " + ct.encode() + b"\r\n\r\n" + raw)
            f, files = {}, {}
            for part in m.iter_parts():
                k = part.get_param("name", header="content-disposition")
                if part.get_filename() is not None:
                    files[k] = (part.get_filename(), part.get_payload(decode=True) or b"")
                else:
                    f.setdefault(k, []).append((part.get_payload(decode=True) or b"").decode("utf-8", "replace"))
            return f, files
        return urllib.parse.parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True), {}

    def do_GET(self):
        self.handle_any(self.get)

    do_HEAD = do_GET

    def do_POST(self):
        self.handle_any(self.post)

    def handle_any(self, fn):
        u = None
        url = urllib.parse.urlsplit(self.path)
        path = url.path[len(BASE):] if BASE and url.path.startswith(BASE) else url.path
        qs = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        con = store.connect()
        try:
            u = store.user_of(con, self.token())
            fn(con, u, [x for x in path.split("/") if x], qs)
        except NotFound:
            self.send(shell(u, "見つかりません", f'<h1>ページがありません</h1><p><a href="{BASE}/">調査の一覧へ</a></p>'), 404)
        except (Bad, ValueError) as ex:
            con.rollback()
            self.send(shell(u, "入力を確かめてください", f'<h1>入力を確かめてください</h1><p>{e(ex)}</p><p><a href="javascript:history.back()">前の画面に戻る</a></p>'), 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            con.rollback()
            self.send(shell(u, "エラー", "<h1>うまく動きませんでした</h1><p>もう一度お試しください。続くときは、サーバーの記録を担当に見てもらってください。</p>"), 500)
        finally:
            con.close()

    def pick(self, con, u, s):
        p = store.project(con, u, int(s)) if s.isdigit() else None
        if not p:
            raise NotFound
        return p

    def pick_topic(self, con, p, s):
        t = next((t for t in store.topics(con, p["id"]) if str(t["id"]) == s), None)
        if not t:
            raise NotFound
        return t

    def get(self, con, u, a, qs):
        if a[:1] == ["static"] and len(a) == 2:
            f = os.path.join(STATIC, os.path.basename(a[1]))
            if not os.path.isfile(f):
                raise NotFound
            return self.send(open(f, "rb").read(), 200, {"css": "text/css; charset=utf-8", "png": "image/png"}.get(f.rsplit(".", 1)[-1], "application/octet-stream"))
        if a == ["login"]:
            return self.send(page_login())
        if not u:
            return self.go("/login")
        note = ("ok", qs["msg"][:200]) if qs.get("msg") else None
        if not a:
            return self.send(page_list(con, u, note))
        if a == ["admin"] and u["role"] == "admin":
            return self.send(page_admin(con, u, note))
        if a[0] != "p" or len(a) < 2:
            raise NotFound
        p = self.pick(con, u, a[1])
        r = a[2:]
        if not r:
            return self.send(page_topics(con, u, p, note))
        if r == ["import"] and edit(u):
            return self.send(page_import(con, u, p, note))
        if r == ["voices"]:
            return self.send(page_voices(con, u, p, qs, note))
        if r[0] == "topic" and len(r) == 2:
            return self.send(page_topic(con, u, p, self.pick_topic(con, p, r[1]), note))
        if r == ["cross"]:
            return self.send(page_cross(con, u, p, qs))
        if r == ["years"]:
            return self.send(page_years(con, u, p, qs))
        if r == ["log"]:
            return self.send(page_log(con, u, p))
        if r in (["report.docx"], ["report.xlsx"]):
            other = None
            if qs.get("with"):
                other = self.pick(con, u, qs["with"])
                if other["client_id"] != p["client_id"]:
                    raise NotFound
            fn, ct = ((report_out.docx, "wordprocessingml.document") if r[0].endswith("docx") else (report_out.xlsx, "spreadsheetml.sheet"))
            return self.send(fn(con, p, other), 200, "application/vnd.openxmlformats-officedocument." + ct,
                             [("Content-Disposition", f"attachment; filename=\"{r[0]}\"; filename*=UTF-8''{urllib.parse.quote(p['name'] + '.' + r[0].split('.')[1])}")])
        raise NotFound

    def post(self, con, u, a, qs):
        form, files = self.form()
        if a == ["login"]:
            tok, err = store.login(con, one(form, "login"), one(form, "password"))
            if err:
                return self.send(page_login(err), 401)
            sec = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            return self.go("/", extra=[("Set-Cookie", f"kronten_s={tok}; HttpOnly; SameSite=Lax; Path={BASE or '/'}; Max-Age=43200{sec}")])
        if not u:
            return self.go("/login")
        if one(form, "csrf") != u["csrf"]:
            raise Bad("画面を開き直してから、もう一度お試しください。")
        if a == ["logout"]:
            store.logout(con, self.token())
            return self.go("/login")
        if not edit(u):
            raise NotFound
        if a[:1] == ["admin"]:
            if u["role"] != "admin":
                raise NotFound
            return self.post_admin(con, u, a, form)
        if a == ["new"]:
            c = next((c for c in store.clients_of(con, u) if str(c["id"]) == one(form, "client")), None)
            if not c or not one(form, "name").strip():
                raise Bad("依頼主と調査の名前を入れてください。")
            pid = con.execute("INSERT INTO project(client_id,name,year,question,kind,created_at) VALUES(?,?,?,?,?,?)",
                              (c["id"], one(form, "name").strip()[:80], one(form, "year").strip()[:20], one(form, "question").strip()[:200],
                               one(form, "kind") if one(form, "kind") in KINDS else KINDS[0], store.now())).lastrowid
            con.commit()
            return self.go(f"/p/{pid}/import")
        if a[:1] != ["p"] or len(a) < 3:
            raise NotFound
        p, r = self.pick(con, u, a[1]), a[2:]
        here = f"/p/{p['id']}"
        if p["status"] == "running" and r != ["share"]:
            raise Bad("分析中です。終わってからお試しください。")
        if r == ["upload"]:
            if "file" not in files or not files["file"][1]:
                raise Bad("ファイルを選んでください。")
            return self.send(page_import(con, u, p, None, imports.stage(p["id"], *files["file"])))
        if r == ["commit"]:
            s = imports.commit(con, p["id"], one(form, "tok"), one(form, "text"), form.get("attrs", []), u["name"])
            return self.go(here, f"{s['in']}件を取り込みました。伏せた所は {sum(s['masked'].values())} か所です。")
        if r == ["run"]:
            if store.topics(con, p["id"]) and one(form, "again") != "1":
                raise Bad("作り直してよいかの欄に印を付けてください。")
            k = one(form, "k")
            analyze.start(p["id"], u["name"], int(k) if k.isdigit() and 2 <= int(k) <= 30 else None)
            return self.go(here)
        if r == ["move"]:
            return self.go(here + "/voices", do_move(con, u, p, form))
        if r == ["hide"]:
            return self.go(here + "/voices", do_hide(con, u, p, form))
        if r == ["share"]:
            on = one(form, "on") == "1"
            con.execute("UPDATE project SET shared=? WHERE id=?", (int(on), p["id"]))
            store.log(con, p["id"], u["name"], "依頼主に見せた" if on else "依頼主に見せるのをやめた")
            con.commit()
            return self.go(here, "変えました。")
        if r == ["delete"]:
            if one(form, "confirm").strip() != p["name"]:
                raise Bad("消す調査の名前が違います。")
            con.execute("DELETE FROM project WHERE id=?", (p["id"],))
            con.commit()
            con.execute("VACUUM")
            return self.go("/", "意見ごと消しました。")
        if r[0] == "topic" and len(r) in (2, 3):
            t = self.pick_topic(con, p, r[1])
            if len(r) == 3 and r[2] == "merge":
                return self.go(f"{here}/topic/{do_merge(con, u, p, t, form)}", "まとめました。もう一度確かめてください。")
            if len(r) == 2:
                return self.go(f"{here}/topic/{t['id']}", do_topic(con, u, p, t, form))
        raise NotFound

    def post_admin(self, con, u, a, form):
        try:
            if a == ["admin", "client"]:
                if not one(form, "name").strip():
                    raise Bad("依頼主の名前を入れてください。")
                con.execute("INSERT INTO client(name,created_at) VALUES(?,?)", (one(form, "name").strip()[:60], store.now()))
                con.commit()
                return self.go("/admin", "依頼主を足しました。")
            if a == ["admin", "account"]:
                role = one(form, "role")
                ids = {str(c["id"]) for c in store.clients_of(con, u)}
                if role not in ("admin", "staff", "viewer") or not one(form, "login").strip():
                    raise Bad("入力を確かめてください。")
                store.add_account(con, one(form, "login").strip()[:40], one(form, "name").strip()[:40], one(form, "password"), role,
                                  [] if role == "admin" else [int(x) for x in form.get("clients", []) if x in ids])
                return self.go("/admin", "ログインを足しました。")
        except sqlite3.IntegrityError:
            raise Bad("同じ名前がもうあります。")
        if a == ["admin", "toggle"]:
            if one(form, "id") == str(u["id"]):
                raise Bad("自分のログインは止められません。")
            con.execute("UPDATE account SET active=1-active WHERE id=?", (one(form, "id"),))
            con.execute("DELETE FROM session WHERE account_id=?", (one(form, "id"),))
            con.commit()
            return self.go("/admin", "変えました。")
        raise NotFound


def make_server(host, port):
    store.init()
    return ThreadingHTTPServer((host, port), H)
