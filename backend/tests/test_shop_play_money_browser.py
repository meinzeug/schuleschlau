"""Full isolated Web checkout with a simulated bank event; never use a real payment."""

import json
import os
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
import uvicorn
from conftest import register
from schulpilot import commerce, main
from schulpilot.config import settings
from schulpilot.db import DB, BankOrder, Family
from sqlalchemy.engine import make_url
from test_commerce import check, operator, shop  # noqa: F401 - pytest fixtures


@pytest.mark.skipif(os.getenv("SHOP_LOCAL_BROWSER") != "1", reason="Requires the isolated browser opt-in")
@pytest.mark.usefixtures("shop")
def test_full_browser_play_money(api, mailbox, request, tmp_path, monkeypatch):
    admin = request.getfixturevalue("operator")
    assert settings.environment == "test" and make_url(settings.database_url).get_backend_name() == "sqlite"
    assert (Path(settings.web_dir) / "main.dart.js").is_file()
    user = register(api, mailbox, historical_pilot=False)
    fid = user["families"][0]["id"]
    with DB() as db:
        assert commerce.usage_terms(db, db.get(Family, fid))[1:] == (0, 0)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        monkeypatch.setattr(main, "settings", replace(settings, public_url=base))
        server = uvicorn.Server(uvicorn.Config(main.app, log_level="error", lifespan="off"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(120):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            node = shutil.which("node")
            inp = {"origin": base, "evidence": str(tmp_path)}
            proc = subprocess.Popen(
                [node, "qa/shop_play_money_browser.mjs"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                proc.stdin.write(json.dumps(inp))
                proc.stdin.close()
                for _ in range(1050):
                    if (tmp_path / "browser-order.json").exists() or proc.poll() is not None:
                        break
                    time.sleep(0.1)
                if proc.poll() is not None:
                    raise RuntimeError(proc.stderr.read()[-5000:])
                receipt = json.loads((tmp_path / "browser-order.json").read_text())
                oid = receipt["id"]
                with DB() as db:
                    o = db.get(BankOrder, oid)
                    assert o.family_id == fid and o.status == "awaiting_payment" and o.amount_cents == 990
                    assert commerce.usage_terms(db, db.get(Family, fid))[1:] == (0, 0)
                bad = check(admin, oid, ref="SIMULATED-WRONG-AMOUNT", cents=989)
                assert bad.status_code == 422
                good = check(admin, oid, ref="SIMULATED-BROWSER-PLAY-MONEY", cents=990)
                assert good.status_code == 200, good.text
                assert check(admin, oid, ref="SIMULATED-BROWSER-PLAY-MONEY", cents=990).status_code == 409
                with DB() as db:
                    o = db.get(BankOrder, oid)
                    assert o.status == "paid" and o.ends - o.starts == 30 * 86400
                    assert commerce.usage_terms(db, db.get(Family, fid))[1] > 0
                (tmp_path / "confirmed-play-money").write_text("ok")
                proc.wait(timeout=55)
                assert proc.returncode == 0, proc.stderr.read()[-4000:]
                assert (tmp_path / "browser-paid-ok").exists()
            finally:
                if proc.poll() is None:
                    proc.kill()
        finally:
            server.should_exit = True
            thread.join(timeout=8)
