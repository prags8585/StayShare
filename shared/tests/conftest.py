import pytest

from stayshare_common.tracing import set_trace_sink


@pytest.fixture(autouse=True)
def trace_sink():
    """Capture trace steps in memory instead of Mongo."""
    steps: list[dict] = []

    async def sink(doc):
        steps.append(doc)

    set_trace_sink(sink)
    yield steps
    set_trace_sink(None)
