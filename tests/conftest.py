"""Small, in-memory PDF inputs for offline document tests."""
import pymupdf
import pytest

from agents import trace_log


@pytest.fixture(scope="session", autouse=True)
def isolate_agent_traces(tmp_path_factory):
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(trace_log, "AGENT_RUNS_PATH", tmp_path_factory.mktemp("agent-traces") / "agent_runs.jsonl")
        yield


@pytest.fixture
def digital_pdf():
    def render(*pages):
        with pymupdf.open() as pdf:
            for text in pages:
                page = pdf.new_page()
                if text:
                    page.insert_text((50, 80), text)
            return pdf.tobytes()
    return render
