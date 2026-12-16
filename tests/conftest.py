"""Small, in-memory PDF inputs for offline document tests."""
import pymupdf
import pytest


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
