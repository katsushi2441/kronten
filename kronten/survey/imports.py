"""CSV・Excel の読み込み。取り込む前に見本を見せるため、いったん staging に置き、取り込むか1時間たったら消す。"""
import csv
import io
import json
import os
import re
import secrets
import time
import zipfile

from . import mask, store

MAX_ROWS = 20000
MAX_BYTES = 20 * 1024 * 1024
NONE = re.compile(r"^[\s　]*(?:特に?|とくに)?(?:なし|無し|ない|無い|ありません|ございません|無回答|未記入|わからない|分かりません|[-－ー―/／.．・]+)?(?:です)?[。．\s　]*$")


def _staging():
    d = os.path.join(store.data_dir(), "staging")
    os.makedirs(d, mode=0o700, exist_ok=True)
    for f in os.listdir(d):
        p = os.path.join(d, f)
        if time.time() - os.path.getmtime(p) > 3600:
            os.remove(p)
    return d


def read_table(name, data):
    """(見出しの列, 行の列)。読めないときは ValueError（画面に出す日本語）。"""
    if len(data) > MAX_BYTES:
        raise ValueError("ファイルが大きすぎます（20MBまで）。")
    if data[:2] == b"PK":
        import openpyxl
        try:
            if sum(i.file_size for i in zipfile.ZipFile(io.BytesIO(data)).infolist()) > 300 * 1024 * 1024:
                raise ValueError("Excel の中身が大きすぎます。")
            ws = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
            rows = []
            for r in ws.iter_rows(values_only=True):
                rows.append(["" if c is None else (str(int(c)) if isinstance(c, float) and c.is_integer() else str(c)) for c in r])
                if len(rows) > MAX_ROWS + 1:
                    break
        except ValueError:
            raise
        except Exception:  # noqa: BLE001
            raise ValueError("Excel のファイルを読めませんでした。.xlsx で保存し直してください。")
    elif name.lower().endswith(".xls"):
        raise ValueError("古い形式の .xls は読めません。.xlsx か CSV で保存し直してください。")
    else:
        for enc in ("utf-8-sig", "cp932"):
            try:
                txt = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError("文字コードを読めませんでした。UTF-8 か Shift_JIS の CSV にしてください。")
        rows = list(csv.reader(io.StringIO(txt)))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise ValueError("1行目に見出し、2行目から意見を入れてください。")
    if len(rows) > MAX_ROWS + 1:
        raise ValueError(f"1回に取り込めるのは {MAX_ROWS:,} 行までです。")
    head = [c.strip() or f"列{i + 1}" for i, c in enumerate(rows[0])]
    if len(set(head)) != len(head):
        raise ValueError("見出しに同じ名前の列があります。名前を変えてください。")
    body = [(r + [""] * len(head))[:len(head)] for r in rows[1:]]
    return head, body


def guess(head, body):
    """意見の列（いちばん長い文の列）と、属性の列（値の種類が少ない列）の案。"""
    avg = [sum(len(r[i]) for r in body) / len(body) for i in range(len(head))]
    text = max(range(len(head)), key=lambda i: (head[i] == "text") * 1000 + avg[i])
    attrs = [h for i, h in enumerate(head) if i != text and 1 < len({r[i] for r in body}) <= min(30, max(2, len(body) // 3))
             and not re.search(r"氏名|名前|電話|メール|住所|番号|ID|id", h)]
    return head[text], attrs


def stage(pid, name, data):
    head, body = read_table(name, data)
    tok = secrets.token_hex(16)
    p = os.path.join(_staging(), tok + ".json")
    with open(os.open(p, os.O_WRONLY | os.O_CREAT, 0o600), "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "head": head, "body": body}, f, ensure_ascii=False)
    return tok, head, body


def staged(pid, tok):
    p = os.path.join(_staging(), tok + ".json")
    if not re.fullmatch(r"[0-9a-f]{32}", tok or "") or not os.path.exists(p):
        raise ValueError("取り込みの途中のファイルがありません。もう一度選んでください。")
    with open(p, encoding="utf-8") as f:
        d = json.load(f)
    if d["pid"] != pid:
        raise ValueError("取り込みの途中のファイルがありません。もう一度選んでください。")
    return d["head"], d["body"]


def drop(tok):
    p = os.path.join(_staging(), tok + ".json")
    if re.fullmatch(r"[0-9a-f]{32}", tok or "") and os.path.exists(p):
        os.remove(p)


def commit(con, pid, tok, text_col, attr_cols, who):
    head, body = staged(pid, tok)
    if text_col not in head:
        raise ValueError("意見の列を選んでください。")
    attr_cols = [a for a in attr_cols if a in head and a != text_col]
    ti = head.index(text_col)
    ai = [(a, head.index(a)) for a in attr_cols]
    seq = con.execute("SELECT COALESCE(MAX(seq),0) FROM voice WHERE project_id=?", (pid,)).fetchone()[0]
    st = {"in": 0, "blank": 0, "none": 0, "short": 0, "masked": {}}
    for r in body:
        t = r[ti].strip()
        if not t:
            st["blank"] += 1
            continue
        t, n = mask.by_rules(t)
        kind = "none" if NONE.match(t) else "short" if len(t) < 10 else "normal"
        for k, v in n.items():
            st["masked"][k] = st["masked"].get(k, 0) + v
        if kind in ("none", "short"):
            st[kind] += 1
        seq += 1
        st["in"] += 1
        con.execute("INSERT INTO voice(project_id,seq,text,attrs,kind,masked) VALUES(?,?,?,?,?,?)",
                    (pid, seq, t, json.dumps({a: mask.by_rules(r[i].strip())[0] for a, i in ai}, ensure_ascii=False), kind, json.dumps(n, ensure_ascii=False)))
    old = json.loads(con.execute("SELECT attrs FROM project WHERE id=?", (pid,)).fetchone()[0])
    con.execute("UPDATE project SET attrs=?, status=CASE WHEN status='new' THEN 'imported' ELSE status END WHERE id=?",
                (json.dumps(old + [a for a in attr_cols if a not in old], ensure_ascii=False), pid))
    store.log(con, pid, who, "取り込み", "", f"{st['in']}件（空欄 {st['blank']}・意見なし {st['none']}・10字未満 {st['short']}）伏せた所 {st['masked']}")
    con.commit()
    drop(tok)
    return st
