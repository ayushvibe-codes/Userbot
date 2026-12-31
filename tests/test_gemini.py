"""Gemini requests: thinking levels, body shape, and media parts."""
import io
import json
from bot.ai import providers
import base64


def test_request_on_the_wire_carries_the_fixed_body(monkeypatch):
    sent = {}

    class Response(io.BytesIO):
        pass

    def fake_urlopen(req, timeout=None):
        sent['url'] = req.full_url
        sent['body'] = json.loads(req.data)
        return Response(json.dumps({'candidates': [{'content': {'parts': [{'text': 'ok'}]}}],
                                    'usageMetadata': {}}).encode())

    monkeypatch.setattr(providers.urllib.request, 'urlopen', fake_urlopen)
    answer = providers.gemini('sys', 'hi', [('key-abcdef', 'project-1')], models=['gemini-3.8-flash'], fast=True)
    assert answer == 'ok'
    assert sent['url'].endswith('/models/gemini-3.8-flash:generateContent')
    assert sent['body']['generationConfig']['thinkingConfig'] == {'thinkingLevel': 'LOW'}
    assert 'minimal' not in json.dumps(sent['body'])


def test_body_shape_and_token_limit():
    body = providers.gemini_body('be brief', 'hello', 123, 'gemini-3.8-flash', False)
    assert body['system_instruction'] == {'parts': [{'text': 'be brief'}]}
    assert body['contents'] == [{'parts': [{'text': 'hello'}]}]
    assert body['generationConfig']['maxOutputTokens'] == 123
    json.dumps(body)


def test_gemini_2_5_sends_no_thinking_config():
    body = providers.gemini_body('sys', 'hi', None, 'gemini-2.5-flash', False)
    assert 'thinkingConfig' not in body['generationConfig']


def test_levels_are_uppercase_enum_names():
    for model in ('gemini-3.8-flash', 'gemini-3.5-flash-lite', 'gemini-3.6-flash'):
        level = providers.thinking_config(model, fast=True)['thinkingLevel']
        assert level == level.upper() and level in ('MINIMAL', 'LOW', 'MEDIUM', 'HIGH')


def test_lite_model_uses_minimal():
    assert providers.thinking_config('gemini-3.5-flash-lite', fast=False) == {'thinkingLevel': 'MINIMAL'}


def test_gemini_3_flash_uses_low_never_minimal():
    cfg = providers.thinking_config('gemini-3.8-flash', fast=True)
    assert cfg == {'thinkingLevel': 'LOW'}


def test_media_costs_more_tokens_than_text():
    assert providers.media_tokens([]) == 0
    assert providers.media_tokens([('image/png', b'x')]) == 1000
    assert providers.media_tokens([('audio/ogg', b'x' * 6400)]) > 90


def test_gemini_body_without_media_is_text_only():
    parts = providers.gemini_body('sys', 'hi', None, 'gemini-3.8-flash', False)['contents'][0]['parts']
    assert parts == [{'text': 'hi'}]


def test_gemini_body_puts_media_before_the_text():
    body = providers.gemini_body('sys', 'read it', None, 'gemini-3.8-flash', False,
                                  media=[('audio/ogg', b'\x01\x02')])
    parts = body['contents'][0]['parts']
    assert parts[0] == {'inline_data': {'mime_type': 'audio/ogg', 'data': base64.b64encode(b'\x01\x02').decode()}}
    assert parts[1] == {'text': 'read it'}
