"""python -m kronten.survey init            … 最初の管理者を作る（パスワードは画面で聞く。KRONTEN_ADMIN_PASSWORD でも渡せる）
python -m kronten.survey serve [--host 127.0.0.1] [--port 8090]
"""
import argparse
import getpass
import os

from . import store, web


def main():
    ap = argparse.ArgumentParser(prog="python -m kronten.survey")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("--login", default="admin")
    i.add_argument("--name", default="管理者")
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8090)
    a = ap.parse_args()
    if a.cmd == "init":
        store.init()
        con = store.connect()
        if con.execute("SELECT 1 FROM account WHERE login=?", (a.login,)).fetchone():
            raise SystemExit(f"{a.login} はもうあります。")
        pw = os.environ.get("KRONTEN_ADMIN_PASSWORD") or getpass.getpass("管理者のパスワード（10文字以上）: ")
        try:
            store.add_account(con, a.login, a.name, pw, "admin")
        except ValueError as e:
            raise SystemExit(str(e))
        print(f"管理者 {a.login} を作りました。")
        return
    srv = web.make_server(a.host, a.port)
    print(f"{web.PRODUCT}（住民の声）: http://{a.host}:{srv.server_address[1]}{web.BASE}/  Ctrl+C で停止", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
