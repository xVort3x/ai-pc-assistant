"""gtranslate: the Google Translate client as the engine (no network)."""
from __future__ import annotations

import pytest

from pcassistant.core import gtranslate


def test_free_parses_the_single_endpoint_shape(monkeypatch):
    def fake_get(url, data=None):
        assert "translate.googleapis.com/translate_a/single" in url
        assert "client=gtx" in url and "tl=Spanish" in url and "q=hola" in url
        return [[ "Hola", "Hello", None, None, 10]], None, "es", "en"

    monkeypatch.setattr(gtranslate, "_get", fake_get)
    text, detected = gtranslate.free("hola", "Spanish", "auto")
    assert text == "Hola" and detected == "es"


def test_free_joins_multiple_sentences(monkeypatch):
    def fake_get(url, data=None):
        return [[ "Hola", "Hello", None, None, 10],
                [ "World", None, None, None, 5]], None, "es", "en"

    monkeypatch.setattr(gtranslate, "_get", fake_get)
    text, _ = gtranslate.free("hola mundo", "Spanish", "auto")
    assert text == "HolaWorld"


def test_free_raises_on_garbage(monkeypatch):
    monkeypatch.setattr(gtranslate, "_get", lambda url, data=None: [42])
    with pytest.raises(gtranslate.TranslateError):
        gtranslate.free("hola", "Spanish")


def test_translate_uses_key_when_set(monkeypatch):
    monkeypatch.setattr(gtranslate, "cloud", lambda text, target, source, key: ("Hola", "es"))
    text, detected = gtranslate.translate("hola", "Spanish", "auto", key="k")
    assert (text, detected) == ("Hola", "es")


def test_translate_requires_target():
    with pytest.raises(gtranslate.TranslateError):
        gtranslate.translate("hola", "")


def test_translate_requires_text():
    assert gtranslate.translate("", "Spanish") == ("", "")


def test_cloud_parses_the_v2_shape(monkeypatch):
    def fake_get(url, data=None):
        assert "key=k" in url
        return {"data": {"translations": [{"translatedText": "Hola &amp; hola",
                                             "detectedSourceLanguage": "es"}]}}

    monkeypatch.setattr(gtranslate, "_get", fake_get)
    text, detected = gtranslate.cloud("hola", "Spanish", "es", "k")
    assert text == "Hola & hola" and detected == "es"
