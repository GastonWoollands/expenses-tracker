from collections import Counter



def test_app_has_no_duplicate_routes(monkeypatch):
    """Two handlers on /webhook meant fixing one left the other one live."""
    import main

    routes = Counter((r.path, m) for r in main.app.routes for m in getattr(r, "methods", None) or [])
    assert routes[("/webhook", "POST")] == 1
    assert [r for r, n in routes.items() if n > 1] == []


def test_many_questions_at_once_do_not_use_up_the_database_connections(monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from routers import chatbot

    open_now, most = 0, 0

    @asynccontextmanager
    async def transaction(neon):
        nonlocal open_now, most
        open_now += 1
        most = max(most, open_now)
        yield "db"
        open_now -= 1

    async def reply(db, user_id, question, can_write):
        await asyncio.sleep(0.01)
        return user_id

    monkeypatch.setattr(chatbot, "open_transaction", transaction)
    monkeypatch.setattr(chatbot, "get_neon", lambda: None)
    monkeypatch.setattr(chatbot, "expense_agent", SimpleNamespace(reply=reply))
    monkeypatch.setattr(chatbot, "chats", asyncio.Semaphore(chatbot.MAX_CHATS))

    async def ask(users):
        nonlocal most
        most = 0
        answers = await asyncio.gather(*(
            chatbot.query_expenses(chatbot.QueryRequest(question="?"), SimpleNamespace(uid=user)) for user in users))
        assert [a.answer for a in answers] == users
        return most

    assert asyncio.run(ask(["a"] * 20)) == 1
    chatbot.chat_of.clear()
    assert asyncio.run(ask([str(n) for n in range(20)])) == chatbot.MAX_CHATS
