from types import SimpleNamespace
from fastapi import HTTPException
import pytest
from app import rag
from app.vectors import CloudInferenceUnavailable


def test_abstains_when_retrieval_has_no_evidence(monkeypatch):
    monkeypatch.setattr(rag, "search", lambda *args, **kwargs: [])
    result = rag.answer("What is the policy?", "user-a", "kb-a", {})
    assert result == {"answer": rag.ABSTAIN, "sources": []}


def test_only_retrieved_citation_markers_survive(monkeypatch):
    monkeypatch.setattr(rag, "search", lambda *args, **kwargs: [{"score": .9, "filename": "guide.pdf", "page_number": 2, "text": "Returns are accepted for 30 days."}])
    class FakeGroq:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Returns are accepted for 30 days [1]. Unsupported detail [8]."))])))
    monkeypatch.setattr(rag, "Groq", FakeGroq)
    monkeypatch.setattr(rag.get_settings(), "groq_api_key", "test-key")
    result = rag.answer("How long?", "user-a", "kb-a", {})
    assert "[1]" in result["answer"]
    assert "[8]" not in result["answer"]
    assert result["sources"] == [{"index": 1, "filename": "guide.pdf", "page_number": 2}]


def test_relevance_threshold_abstains(monkeypatch):
    monkeypatch.setattr(rag, "search", lambda *args, **kwargs: [{"score": .01, "filename": "guide.pdf", "text": "unrelated"}])
    result = rag.answer("What is the policy?", "user-a", "kb-a", {})
    assert result["answer"] == rag.ABSTAIN


def test_retrieval_reports_actionable_cloud_inference_error(monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise CloudInferenceUnavailable("Enable Qdrant Cloud Inference for this cluster.")

    monkeypatch.setattr(rag, "search", unavailable)
    with pytest.raises(HTTPException) as error:
        rag.answer("What does it say?", "user-a", "kb-a", {}, has_documents=True)
    assert error.value.status_code == 503
    assert "Enable Qdrant Cloud Inference" in error.value.detail
