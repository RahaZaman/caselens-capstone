def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_login_logout_and_401(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.post("/api/v1/auth/login", json={"username": "reviewer", "password": "wrong"}).status_code == 401
    r = client.post("/api/v1/auth/login", json={"username": "reviewer", "password": "reviewer-pw"})
    assert r.status_code == 200 and r.json()["role"] == "reviewer"
    assert client.get("/api/v1/auth/me").json()["username"] == "reviewer"
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_seed_is_idempotent():
    from app import db, seed_demo

    seed_demo.seed()
    seed_demo.seed()
    assert db.query_one("SELECT COUNT(*) n FROM users")["n"] == 3
    assert db.query_one("SELECT COUNT(*) n FROM evidence WHERE case_id IS NULL")["n"] == 3
    n_chunks = db.query_one("SELECT COUNT(*) n FROM chunks WHERE scope='reference'")["n"]
    n_fts = db.query_one("SELECT COUNT(*) n FROM chunks_fts")["n"]
    assert n_chunks == n_fts > 10
