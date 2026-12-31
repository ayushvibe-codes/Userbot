"""Utilities: .tr language handling."""


def test_tr_takes_a_language_name_or_code_first():
    from bot.utilities import translate
    assert translate.parse_tr('hindi good morning') == ('hi', 'good morning')
    assert translate.parse_tr('hindi', 'replied text') == ('hi', 'replied text')
    assert translate.parse_tr('good morning') == ('en', 'good morning')
    assert translate.parse_tr('', 'replied text') == ('en', 'replied text')


def test_translation_falls_back_to_second_service(monkeypatch):
    from bot.utilities import translate

    def google_down(text, lang):
        raise OSError('HTTP Error 403: Forbidden')

    monkeypatch.setattr(translate, '_google', google_down)
    monkeypatch.setattr(translate, '_mymemory', lambda text, lang: 'नमस्ते')
    assert translate.translate_text('hello', 'hi') == 'नमस्ते'


def test_translation_reports_failure_only_when_every_service_fails(monkeypatch):
    import pytest
    from bot.utilities import translate

    def down(text, lang):
        raise OSError('offline')

    monkeypatch.setattr(translate, '_google', down)
    monkeypatch.setattr(translate, '_mymemory', down)
    with pytest.raises(OSError):
        translate.translate_text('hello', 'hi')


def test_translation_uses_the_ai_key_when_free_services_fail(monkeypatch):
    from bot.utilities import translate

    def down(text, lang):
        raise OSError('blocked')

    monkeypatch.setattr(translate, '_google', down)
    monkeypatch.setattr(translate, '_mymemory', down)
    monkeypatch.setattr(translate, '_ai', lambda text, lang: 'नमस्ते')
    assert translate.translate_text('hello', 'hi') == 'नमस्ते'
