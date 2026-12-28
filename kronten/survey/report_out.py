"""報告書（Word）と集計表（Excel）。人が確かめていない話題があるあいだは「下書き」と書く。"""
import io
import json

from . import PRODUCT, __version__, analyze, store

STEPS = [("氏名・電話番号などを伏せる", "規則と AI（{llm}）で伏せ、人が確かめる"),
         ("話題の一覧を作り、意見を1件ずつ話題に入れる", "AI（{llm}）が分け、人が直す。見本の選び方と図、前回との比べは埋め込みモデル（multilingual-e5-large）"),
         ("要約・論点の案", "AI（{llm}）が案を出し、人が直す"),
         ("件数・割合の集計", "AI は使わず、プログラムで数える")]


def facts(con, p):
    pid = p["id"]
    ts = store.topics(con, pid)
    one = lambda q: con.execute(q, (pid,)).fetchone()[0]  # noqa: E731
    masked = {}
    for r in con.execute("SELECT masked FROM voice WHERE project_id=?", (pid,)):
        for k, v in json.loads(r[0]).items():
            masked[k] = masked.get(k, 0) + v
    return {"topics": ts, "n": one("SELECT COUNT(*) FROM voice WHERE project_id=?"), "none": one("SELECT COUNT(*) FROM voice WHERE project_id=? AND kind='none'"),
            "short": one("SELECT COUNT(*) FROM voice WHERE project_id=? AND kind='short'"),
            "moved": one("SELECT COUNT(*) FROM voice WHERE project_id=? AND topic_id IS NOT ai_topic_id"),
            "masked": masked, "draft": not ts or any(not t["checked_by"] for t in ts), "attrs": json.loads(p["attrs"])}


def quote_attrs(con, pid, v):
    """代表の声に添える属性。同じ組み合わせの人が少ないときは、だれの声か分かってしまうので出さない。"""
    n = con.execute("SELECT COUNT(*) FROM voice WHERE project_id=? AND attrs=?", (pid, v["attrs"])).fetchone()[0]
    return "・".join(x for x in json.loads(v["attrs"]).values() if x) if n >= analyze.SMALL else ""


def _p(x):
    return "－" if x is None else f"{x}%"


def docx(con, p, other=None):
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt
    f = facts(con, p)
    d = Document()
    for s in ("Normal", "Title", "Heading 1", "Heading 2"):
        st = d.styles[s]
        st.font.name = "Yu Gothic"
        st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "游ゴシック")
    d.styles["Normal"].font.size = Pt(10.5)

    def table(rows, head, widths=()):
        t = d.add_table(rows=1, cols=len(head))
        t.style = "Table Grid"
        t.autofit = not widths
        for c, x in zip(t.rows[0].cells, head):
            c.text = ""
            c.paragraphs[0].add_run(str(x)).bold = True
        for r in rows:
            for c, x in zip(t.add_row().cells, r):
                c.text = str(x)
        for c, w in zip(t.columns, widths):
            c.width = Cm(w)
        for r in t.rows:
            for c, w in zip(r.cells, widths):
                c.width = Cm(w)
            for c in r.cells:
                for q in c.paragraphs:
                    q.paragraph_format.space_after = Pt(1)
                    for x in q.runs:
                        x.font.size = Pt(9)
        d.add_paragraph()

    d.add_heading(p["name"] + (f"（{p['year']}）" if p["year"] else ""), 0)
    if f["draft"]:
        left = sum(1 for t in f["topics"] if not t["checked_by"])
        d.add_paragraph().add_run(f"【下書き】人が確かめていない話題が {left} 件あります。確かめるまで、提出する報告書として使わないでください。").bold = True
    d.add_paragraph(f"依頼主: {p['client']}\n種類: {p['kind']}\n質問・テーマ: {p['question'] or '－'}\n分析した日時: {p['analyzed_at'] or '－'}")
    d.add_heading("1. 集まった意見", 1)
    table([("取り込んだ意見", f"{f['n']}件"), ("うち「特になし」など", f"{f['none']}件（話題には入れていません）"), ("うち10字未満の短い意見", f"{f['short']}件（捨てずに話題へ入れています）"),
           ("伏せた所", "、".join(f"{k} {v}か所" for k, v in f["masked"].items()) or "なし")], ("項目", "内容"))
    d.add_paragraph("件数は意見の数です。住民全体の割合や、賛成・反対の割合を表すものではありません。1つの意見は1つの話題に入れています。")
    dup = analyze.duplicates(con, p["id"])
    if dup:
        d.add_paragraph("同じ文で届いた意見（1件ずつ数えています）:")
        for x in dup:
            d.add_paragraph(f"{x['n']}件: {x['text'][:120]}", style="List Bullet")
    d.add_heading("2. 話題の一覧", 1)
    n = sum(t["size"] for t in f["topics"])
    table([(t["name"], f"{t['size']}件", _p(analyze.pct(t["size"], n)), t["summary"]) for t in f["topics"]], ("話題", "件数", "割合", "要約"), (3.6, 1.6, 1.6, 8.4))
    d.add_heading("3. 話題ごとの意見", 1)
    for t in f["topics"]:
        d.add_heading(f"{t['name']}（{t['size']}件）", 2)
        d.add_paragraph(t["summary"])
        if t["propositions"]:
            d.add_paragraph("論点の案: " + " ／ ".join(t["propositions"]))
        for v in analyze.quotes(con, t["id"]):
            a = quote_attrs(con, p["id"], v)
            d.add_paragraph(v["text"] + (f"（{a}）" if a else ""), style="List Bullet")
        d.add_paragraph("確かめた人: " + (f"{t['checked_by']}（{t['checked_at'][:16]}）" if t["checked_by"] else "まだ"))
    d.add_heading("4. 属性ごとの違い", 1)
    if not f["attrs"]:
        d.add_paragraph("属性の列は取り込んでいません。")
    for a in f["attrs"]:
        x = analyze.cross(con, p["id"], a)
        if len(x["groups"]) > 8:
            d.add_paragraph(f"「{a}」は区分が多いため、集計表（Excel）に載せています。")
            continue
        d.add_heading(a, 2)
        table([[t["name"]] + [f"{c}件\n{_p(q)}" for c, q in (cells[g] for g, _ in x["groups"])] for t, cells in x["rows"]],
              ["話題"] + [f"{g}\n（{m}件）" for g, m in x["groups"]])
    d.add_paragraph(f"割合は、その区分の意見の中での割合です。{analyze.SMALL}件より少ない区分は割合を出していません。")
    if other:
        y = analyze.years(con, p["id"], other["id"])
        d.add_heading("5. 前回との違い", 1)
        table([(r["topic"]["name"], f"{r['old'][0]}件（{_p(r['old'][1])}）", f"{r['now'][0]}件（{_p(r['now'][1])}）") for r in y["rows"]]
              + [("今回の話題に当てはまらない", f"{y['outside'][0]}件（{_p(y['outside'][1])}）", "－")],
              ("話題", f"{other['name']}（{y['old']}件）", f"今回（{y['now']}件）"))
        d.add_paragraph("前回の意見を、意味の近さで今回の話題に当てはめて数えたものです。質問の文・配り方・答えた人が違えば、差は意見の変化とは限りません。")
    d.add_heading("6. AI を使ったところ" if other else "5. AI を使ったところ", 1)
    table([(a, b.format(llm=p["llm"] or "－")) for a, b in STEPS], ("作業", "使ったものと確かめ方"))
    d.add_paragraph(f"AI は自社のサーバーの中で動かし、意見を外部の AI サービスに送っていません（{PRODUCT} {__version__}）。人が別の話題へ移した意見は {f['moved']}件、"
                    f"名前・要約・論点を直した話題は {sum(1 for t in f['topics'] if t['edited'])}件です。直した記録は集計表（Excel）にあります。")
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def xlsx(con, p, other=None):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    f = facts(con, p)
    wb = Workbook()
    wb.remove(wb.active)

    def sheet(name, head, rows, wide=()):
        ws = wb.create_sheet(name)
        for r in [head] + rows:
            ws.append([x if isinstance(x, (int, float)) or x is None else "" for x in r])
            for c, x in zip(ws[ws.max_row], r):
                if isinstance(x, str):
                    c.value = x
                    c.data_type = "s"      # 「=」で始まる意見を、Excel の式として動かさない
                c.alignment = Alignment(wrap_text=True, vertical="top")
        for c in ws[1]:
            c.font = Font(bold=True)
        ws.freeze_panes = "A2"
        for i in range(len(head)):
            ws.column_dimensions[ws.cell(1, i + 1).column_letter].width = 60 if i in wide else 18
        return ws

    n = sum(t["size"] for t in f["topics"])
    sheet("話題", ["話題", "件数", "割合（%）", "要約", "論点の案", "確かめた人", "AI の最初の案"],
          [[t["name"], t["size"], analyze.pct(t["size"], n), t["summary"], "\n".join(t["propositions"]), t["checked_by"] or "まだ", t["ai_name"]] for t in f["topics"]], (3, 4))
    names = {t["id"]: t["name"] for t in f["topics"]}
    sheet("意見の一覧", ["番号", "話題", "意見"] + f["attrs"] + ["種類", "人が移した"],
          [[v["seq"], names.get(v["topic_id"], ""), v["text"]] + [json.loads(v["attrs"]).get(a, "") for a in f["attrs"]]
           + [{"none": "意見なし", "short": "10字未満"}.get(v["kind"], ""), "移した" if v["topic_id"] != v["ai_topic_id"] else ""]
           for v in con.execute("SELECT * FROM voice WHERE project_id=? ORDER BY seq", (p["id"],))], (2,))
    for i, a in enumerate(f["attrs"], 1):
        x = analyze.cross(con, p["id"], a)
        head = ["話題"] + [y for g, m in x["groups"] for y in (f"{g}（{m}件）", f"{g} %")]
        sheet(f"属性{i}", [f"{a}"] + head[1:], [[t["name"]] + [y for g, _ in x["groups"] for y in cells[g]] for t, cells in x["rows"]])
    if other:
        y = analyze.years(con, p["id"], other["id"])
        sheet("前回との違い", ["話題", "前回 件数", "前回 %", "今回 件数", "今回 %"],
              [[r["topic"]["name"], *r["old"], *r["now"]] for r in y["rows"]] + [["今回の話題に当てはまらない", *y["outside"], None, None]])
    sheet("直した記録", ["日時", "だれが", "何を", "前", "後"],
          [[r["at"], r["who"], r["what"], r["before"], r["after"]] for r in con.execute("SELECT * FROM edit_log WHERE project_id=? ORDER BY id", (p["id"],))], (3, 4))
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
