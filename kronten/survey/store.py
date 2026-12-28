"""保存先（SQLite 1つ）。依頼主（client）ごとに分け、よその依頼主の行は user の権限で読めない。"""
import datetime as dt
import hashlib
import hmac
import json
import os
import secrets
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def data_dir():
    d = os.environ.get("KRONTEN_DATA") or os.path.join(ROOT, "data", "survey")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


SCHEMA = """
CREATE TABLE IF NOT EXISTS client(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, created_at TEXT);
CREATE TABLE IF NOT EXISTS account(id INTEGER PRIMARY KEY, login TEXT NOT NULL UNIQUE, name TEXT NOT NULL, pw TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('admin','staff','viewer')), active INTEGER NOT NULL DEFAULT 1, created_at TEXT);
CREATE TABLE IF NOT EXISTS account_client(account_id INTEGER NOT NULL, client_id INTEGER NOT NULL, PRIMARY KEY(account_id,client_id));
CREATE TABLE IF NOT EXISTS session(token TEXT PRIMARY KEY, account_id INTEGER NOT NULL, csrf TEXT NOT NULL, expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS login_fail(login TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS project(id INTEGER PRIMARY KEY, client_id INTEGER NOT NULL REFERENCES client(id), name TEXT NOT NULL,
  year TEXT DEFAULT '', question TEXT DEFAULT '', kind TEXT DEFAULT '住民アンケートの自由記述', attrs TEXT DEFAULT '[]',
  shared INTEGER NOT NULL DEFAULT 0, status TEXT DEFAULT 'new', job_note TEXT DEFAULT '', job_error TEXT DEFAULT '',
  analyzed_at TEXT DEFAULT '', llm TEXT DEFAULT '', created_at TEXT);
CREATE TABLE IF NOT EXISTS topic(id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
  name TEXT, summary TEXT, propositions TEXT DEFAULT '[]', ai_name TEXT DEFAULT '', ai_summary TEXT DEFAULT '', ai_propositions TEXT DEFAULT '[]',
  checked_by TEXT DEFAULT '', checked_at TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS voice(id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE, seq INTEGER,
  text TEXT NOT NULL, attrs TEXT DEFAULT '{}', kind TEXT DEFAULT 'normal', masked TEXT DEFAULT '{}', ai_masked INTEGER DEFAULT 0,
  topic_id INTEGER, ai_topic_id INTEGER, quote_ok INTEGER DEFAULT 1, x REAL, y REAL, emb BLOB);
CREATE INDEX IF NOT EXISTS voice_p ON voice(project_id, topic_id);
CREATE TABLE IF NOT EXISTS edit_log(id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
  at TEXT, who TEXT, what TEXT, before TEXT, after TEXT);
CREATE TABLE IF NOT EXISTS ai_usage(day TEXT PRIMARY KEY, calls INTEGER NOT NULL DEFAULT 0);
"""


def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect():
    p = os.path.join(data_dir(), "kronten.sqlite")
    con = sqlite3.connect(p, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA secure_delete=ON")   # 消した声がファイルの中に残らないように
    return con


def init():
    con = connect()
    con.executescript(SCHEMA)
    con.execute("UPDATE project SET status='failed', job_error='途中でサーバーが止まりました。もう一度始めてください。' WHERE status='running'")
    con.commit()
    con.close()
    os.chmod(os.path.join(data_dir(), "kronten.sqlite"), 0o600)


# ---- 合言葉とログイン
def pw_hash(pw):
    salt = secrets.token_bytes(16)
    return salt.hex() + "$" + hashlib.scrypt(pw.encode(), salt=salt, n=16384, r=8, p=1).hex()


def pw_ok(pw, stored):
    salt, h = stored.split("$")
    return hmac.compare_digest(hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex(), h)


def add_account(con, login, name, pw, role, clients=()):
    if len(pw) < 10:
        raise ValueError("パスワードは10文字以上にしてください")
    if role == "viewer" and len(clients) != 1:
        raise ValueError("依頼主のログインには、依頼主を1つだけ選んでください")
    aid = con.execute("INSERT INTO account(login,name,pw,role,created_at) VALUES(?,?,?,?,?)",
                      (login, name, pw_hash(pw), role, now())).lastrowid
    con.executemany("INSERT INTO account_client VALUES(?,?)", [(aid, c) for c in clients])
    con.commit()
    return aid


DUMMY = pw_hash("dummy-password")


def login(con, login_id, pw):
    """(token, None) か (None, 理由)。続けて間違えたら15分止める。"""
    since = (dt.datetime.now() - dt.timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
    con.execute("DELETE FROM login_fail WHERE at<?", (since,))
    if con.execute("SELECT COUNT(*) FROM login_fail WHERE login=?", (login_id,)).fetchone()[0] >= 8:
        con.commit()
        return None, "続けて間違えたので、15分ほど止めています。"
    a = con.execute("SELECT * FROM account WHERE login=? AND active=1", (login_id,)).fetchone()
    if not pw_ok(pw, a["pw"] if a else DUMMY) or not a:
        con.execute("INSERT INTO login_fail VALUES(?,?)", (login_id, now()))
        con.commit()
        return None, "ログインIDかパスワードが違います。"
    tok = secrets.token_urlsafe(32)
    con.execute("DELETE FROM login_fail WHERE login=?", (login_id,))
    con.execute("DELETE FROM session WHERE expires<?", (now(),))
    con.execute("INSERT INTO session VALUES(?,?,?,?)", (hashlib.sha256(tok.encode()).hexdigest(), a["id"], secrets.token_urlsafe(24),
                (dt.datetime.now() + dt.timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S")))
    con.commit()
    return tok, None


def user_of(con, tok):
    if not tok:
        return None
    r = con.execute("SELECT a.id,a.login,a.name,a.role,s.csrf FROM session s JOIN account a ON a.id=s.account_id "
                    "WHERE s.token=? AND s.expires>? AND a.active=1", (hashlib.sha256(tok.encode()).hexdigest(), now())).fetchone()
    return dict(r) if r else None


def logout(con, tok):
    con.execute("DELETE FROM session WHERE token=?", (hashlib.sha256((tok or "").encode()).hexdigest(),))
    con.commit()


# ---- 見てよい範囲。画面も書き出しも、必ずここを通して読む
def clients_of(con, u):
    if u["role"] == "admin":
        return con.execute("SELECT * FROM client ORDER BY name").fetchall()
    return con.execute("SELECT c.* FROM client c JOIN account_client ac ON ac.client_id=c.id WHERE ac.account_id=? ORDER BY c.name", (u["id"],)).fetchall()


def projects_of(con, u):
    ids = [c["id"] for c in clients_of(con, u)]
    if not ids:
        return []
    q = f"SELECT p.*, c.name client FROM project p JOIN client c ON c.id=p.client_id WHERE p.client_id IN ({','.join('?' * len(ids))})"
    if u["role"] == "viewer":
        q += " AND p.shared=1"
    return con.execute(q + " ORDER BY c.name, p.year DESC, p.id DESC", ids).fetchall()


def project(con, u, pid):
    """見てよい調査だけ返す。無いときも、よその依頼主のときも、同じ None（あることも知らせない）。"""
    return next((p for p in projects_of(con, u) if p["id"] == pid), None)


def log(con, pid, who, what, before="", after=""):
    con.execute("INSERT INTO edit_log(project_id,at,who,what,before,after) VALUES(?,?,?,?,?,?)", (pid, now(), who, what, str(before), str(after)))


# ---- AI を呼ぶ回数の上限（1日）
class AiLimit(RuntimeError):
    pass


def ai_limit():
    return int(os.environ.get("KRONTEN_AI_DAILY", "500"))


def ai_count(con):
    r = con.execute("SELECT calls FROM ai_usage WHERE day=?", (dt.date.today().isoformat(),)).fetchone()
    return r[0] if r else 0


def ai_take(con):
    day = dt.date.today().isoformat()
    con.execute("INSERT OR IGNORE INTO ai_usage VALUES(?,0)", (day,))
    n = con.execute("UPDATE ai_usage SET calls=calls+1 WHERE day=? AND calls<?", (day, ai_limit())).rowcount
    con.commit()
    if not n:
        raise AiLimit(f"今日の AI の上限（{ai_limit()}回）に達しました。明日、続きから始められます。")


def topics(con, pid):
    out = []
    for t in con.execute("SELECT t.*, (SELECT COUNT(*) FROM voice v WHERE v.topic_id=t.id) size FROM topic t WHERE project_id=? ORDER BY size DESC, id", (pid,)):
        d = dict(t)
        d["propositions"] = json.loads(d["propositions"] or "[]")
        d["ai_propositions"] = json.loads(d["ai_propositions"] or "[]")
        d["edited"] = d["name"] != d["ai_name"] or d["summary"] != d["ai_summary"] or d["propositions"] != d["ai_propositions"]
        out.append(d)
    return out
