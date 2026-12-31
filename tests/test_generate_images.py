"""AI pictures: .gen makes pictures with Cloudflare Workers AI, sends the prompt as multipart, and tracks the daily allowance."""
import asyncio
import base64
import email
import io
import json
import urllib.error

import pytest
from PIL import Image

from bot.ai import imagegen
from bot.core import ui


@pytest.fixture(autouse=True)
def cloudflare_env(tmp_path, monkeypatch):
    monkeypatch.setattr(imagegen, 'USAGE_FILE', str(tmp_path / 'imagegen_usage.json'))
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID', 'acct123')
    monkeypatch.setenv('CLOUDFLARE_API_TOKEN', 'tok456')


def _png():
    buf = io.BytesIO()
    Image.new('RGB', (32, 32), 'teal').save(buf, 'PNG')
    return buf.getvalue()


class _Resp(io.BytesIO):
    def __init__(self, data, ctype='application/json'):
        super().__init__(data)
        self.headers = {'Content-Type': ctype}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _json_picture(png):
    return _Resp(json.dumps({'success': True, 'result': {'image': base64.b64encode(png).decode()}}).encode())


def test_request_is_multipart_with_the_prompt_as_a_field(monkeypatch):
    png, sent = _png(), {}

    def fake(req, timeout=None):
        sent['url'], sent['type'], sent['body'] = req.full_url, req.get_header('Content-type'), req.data
        sent['auth'] = req.get_header('Authorization')
        return _json_picture(png)
    monkeypatch.setattr(imagegen.urllib.request, 'urlopen', fake)
    imagegen.generate('a red fox', lambda line: None)
    assert sent['url'].endswith('/accounts/acct123/ai/run/@cf/black-forest-labs/flux-2-klein-4b')
    assert sent['type'].startswith('multipart/form-data; boundary=')
    assert b'name="prompt"' in sent['body'] and b'a red fox' in sent['body']
    assert sent['auth'] == 'Bearer tok456'


def test_multipart_body_parses_back_to_the_fields():
    body, ctype = imagegen.multipart_body({'prompt': 'a cat, with ünïcode'})
    message = email.message_from_bytes(b'Content-Type: ' + ctype.encode() + b'\r\n\r\n' + body)
    assert message.is_multipart()
    assert message.get_payload()[0].get_payload(decode=True) == 'a cat, with ünïcode'.encode('utf-8')


def test_json_picture_is_decoded_unchanged(monkeypatch):
    png = _png()
    monkeypatch.setattr(imagegen.urllib.request, 'urlopen', lambda req, timeout=None: _json_picture(png))
    data, ext, label = imagegen.generate('a fox', lambda line: None)
    assert data == png and ext == '.png'
    assert label.startswith('Cloudflare Workers AI')


def test_raw_picture_response_is_accepted(monkeypatch):
    png = _png()
    monkeypatch.setattr(imagegen.urllib.request, 'urlopen', lambda req, timeout=None: _Resp(png, 'image/png'))
    data, _, _ = imagegen.generate('a fox', lambda line: None)
    assert data == png


def test_bad_request_is_reported_with_cloudflare_reason(monkeypatch):
    def bad(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, 'Bad', None, io.BytesIO(
            b'{"errors": [{"message": "required properties at / are multipart"}]}'))
    monkeypatch.setattr(imagegen.urllib.request, 'urlopen', bad)
    with pytest.raises(imagegen.GenError, match='HTTP 400: required properties'):
        imagegen.generate('a fox', lambda line: None)
    assert imagegen.cloudflare_today()['failed'] == 1


def test_no_gemini_is_used_when_cloudflare_fails(monkeypatch):
    calls = []

    def fail(req, timeout=None):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 500, 'Err', None, io.BytesIO(b'{}'))
    monkeypatch.setattr(imagegen.urllib.request, 'urlopen', fail)
    with pytest.raises(imagegen.GenError):
        imagegen.generate('a fox', lambda line: None)
    assert len(calls) == 1 and all('googleapis' not in c for c in calls)


def test_missing_cloudflare_keys_say_what_to_set(monkeypatch):
    monkeypatch.delenv('CLOUDFLARE_ACCOUNT_ID')
    with pytest.raises(imagegen.GenError, match='CLOUDFLARE_ACCOUNT_ID'):
        imagegen.generate('a fox', lambda line: None)


def test_used_up_allowance_is_tracked_and_skipped_until_reset(monkeypatch):
    calls = []

    def used_up(req, timeout=None):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 429, 'Too Many', None, io.BytesIO(
            b'{"errors": [{"message": "you have used up your daily free allocation of 10,000 neurons"}]}'))
    monkeypatch.setattr(imagegen.urllib.request, 'urlopen', used_up)
    with pytest.raises(imagegen.GenError, match='allowance'):
        imagegen.generate('a fox', lambda line: None)
    assert imagegen.cloudflare_today()['allowance_used_up'] is True
    with pytest.raises(imagegen.GenError, match='resets at 00:00 UTC'):
        imagegen.generate('again', lambda line: None)
    assert len(calls) == 1                       # the second request was not sent at all
    assert any('allowance used up' in line for line in imagegen.status_lines())


def test_made_pictures_are_counted_for_today(monkeypatch):
    png = _png()
    monkeypatch.setattr(imagegen.urllib.request, 'urlopen', lambda req, timeout=None: _json_picture(png))
    imagegen.generate('one', lambda line: None)
    imagegen.generate('two', lambda line: None)
    assert imagegen.cloudflare_today()['made'] == 2
    assert any('today 2 made' in line for line in imagegen.status_lines())


class _Ev:
    chat_id = 1
    reply_to_msg_id = None

    def __init__(self):
        self.deleted, self.shown = False, []

    async def get_reply_message(self):
        return None

    async def edit(self, text, **kwargs):
        self.shown.append(text)

    async def delete(self):
        self.deleted = True


def test_gen_sends_a_photo_with_the_image_generated_caption(fake_client, monkeypatch, no_delays):
    png = _png()
    monkeypatch.setattr(imagegen.urllib.request, 'urlopen', lambda req, timeout=None: _json_picture(png))
    monkeypatch.setattr(ui, 'arg_of', lambda e: 'a red fox')
    ev = _Ev()
    asyncio.run(imagegen.gen_cmd(ev))
    sent = fake_client.files[0]
    assert not sent.kwargs.get('force_document')           # a photo, not a file
    assert sent.kwargs['caption'].startswith('Image Generated ⚡\na red fox')
    entities = sent.kwargs['formatting_entities']
    assert any(type(e).__name__ == 'MessageEntityBlockquote' and e.collapsed for e in entities)
    assert ev.deleted


def test_gen_never_names_the_provider(fake_client, monkeypatch, no_delays):
    monkeypatch.setattr(imagegen.urllib.request, 'urlopen', lambda req, timeout=None: _json_picture(_png()))
    monkeypatch.setattr(ui, 'arg_of', lambda e: 'a red fox')
    ev = _Ev()
    asyncio.run(imagegen.gen_cmd(ev))
    shown = ' '.join(ev.shown) + fake_client.files[0].kwargs['caption']
    assert 'Cloudflare' not in shown and 'flux' not in shown


def test_gen_failure_is_shown_and_nothing_is_uploaded(fake_client, monkeypatch):
    monkeypatch.delenv('CLOUDFLARE_API_TOKEN')
    monkeypatch.setattr(ui, 'arg_of', lambda e: 'a fox')
    ev = _Ev()
    asyncio.run(imagegen.gen_cmd(ev))
    assert fake_client.files == []
    assert any('CLOUDFLARE_API_TOKEN' in s for s in ev.shown)


def test_gen_as_a_reply_to_a_photo_edits_it(fake_client, monkeypatch, no_delays):
    buf = io.BytesIO()
    Image.new('RGB', (1600, 900), 'red').save(buf, 'JPEG')
    sent = {}

    def fake(req, timeout=None):
        sent['body'] = req.data
        return _json_picture(_png())
    monkeypatch.setattr(imagegen.urllib.request, 'urlopen', fake)
    monkeypatch.setattr(ui, 'arg_of', lambda e: 'make it blue')

    class Photo:
        photo, raw_text, file = object(), '', None

        async def download_media(self, kind):
            return buf.getvalue()

    class Ev(_Ev):
        async def get_reply_message(self):
            return Photo()
    asyncio.run(imagegen.gen_cmd(Ev()))
    assert b'name="input_image_0"' in sent['body'] and b'name="width"\r\n\r\n1024' in sent['body']
    assert fake_client.files[0].kwargs['caption'].startswith('Image Edited ⚡')
    small, width, height = imagegen.prepare_source(buf.getvalue())
    assert max(Image.open(io.BytesIO(small)).size) < 512 and (width, height) == (1024, 576)
