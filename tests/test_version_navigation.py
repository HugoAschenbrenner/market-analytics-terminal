"""The public entry point always launches the modern terminal."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest


@pytest.mark.parametrize("query,page", [
    ({}, "welcome"),
    ({"version": "v1"}, "welcome"),
    ({"version": "v2"}, "welcome"),
    ({"version": "unknown"}, "welcome"),
    ({"page": "markets"}, "markets"),
    ({"page": "analytics"}, "analytics"),
    ({"version": "v1", "page": "security", "security": "NVDA",
      "lang": "fr", "theme": "light"}, "security"),
])
def test_public_route(query, page):
    app = AppTest.from_file(str(Path("app.py").resolve()), default_timeout=40)
    app.query_params.update(query)
    app.run()
    assert not app.exception and not app.error
    ui = app.session_state.terminal.ui
    assert ui.page == page
    assert all('class="mat-version-link"' not in item.value for item in app.markdown)
    assert any('class="desk-brand">MAT</div>' in item.value for item in app.markdown)
    if page == "security":
        assert (ui.language, ui.theme) == ("fr", "light")
        assert any("NVDA" in item.value for item in app.subheader)
