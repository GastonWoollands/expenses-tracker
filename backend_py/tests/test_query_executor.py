import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

from chatbot.query_executor import QueryExecutor


def test_queries_run_inside_a_read_only_transaction():
    state = {"readonly": False}

    class Connection:
        @asynccontextmanager
        async def transaction(self, readonly=False):
            state["readonly"] = readonly
            yield
            state["readonly"] = False

        async def fetch(self, sql, *args):
            assert state["readonly"], "query ran outside a read-only transaction"
            return [{"args": args}]

    @asynccontextmanager
    async def acquire():
        yield Connection()

    async def pool():
        return SimpleNamespace(acquire=acquire)

    executor = QueryExecutor(SimpleNamespace(get_read_only_pool=pool))
    assert asyncio.run(executor.execute("SELECT $1", ["u"])) == [{"args": ("u",)}]
