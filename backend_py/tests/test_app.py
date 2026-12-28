from collections import Counter



def test_app_has_no_duplicate_routes(monkeypatch):
    """Two handlers on /webhook meant fixing one left the other one live."""
    import main

    routes = Counter((r.path, m) for r in main.app.routes for m in getattr(r, "methods", None) or [])
    assert routes[("/webhook", "POST")] == 1
    assert [r for r, n in routes.items() if n > 1] == []
