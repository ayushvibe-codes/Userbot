"""Voice: sentence-by-sentence speech, the Hindi voice fallback, and speaking rates."""
import base64
import io
import json
import asyncio
import os
from types import SimpleNamespace
import shutil
import subprocess

import pytest

from bot.media import voice


def test_sentences_keep_whole_sentences_and_respect_the_size():
    text = ' '.join(['यह पहला वाक्य है।'] * 5 + ['This is an English sentence.'] * 12)
    chunks = voice.sentences(text)
    assert len(chunks) > 1
    assert ' '.join(chunks) == text
    for chunk in chunks[:-1]:
        assert chunk[-1] in '.!?\u0964', 'a chunk must end at a sentence boundary'
        assert len(chunk) <= voice.CHUNK_CHARS


def test_sentences_handle_short_and_empty_text():
    assert voice.sentences('hello there') == ['hello there']
    assert voice.sentences('') == ['']


def test_hindi_voice_falls_back_when_the_key_cannot_use_it(monkeypatch):
    calls = []

    def fake_cloud(code, name, text, rate):
        calls.append((name, rate))
        if name == voice.HINDI_TTS_VOICE and 'Chirp' in name:
            raise OSError('voice not available')
        return b'MP3'

    monkeypatch.setattr(voice, 'cloud_audio', fake_cloud)
    monkeypatch.setattr(voice, 'HINDI_TTS_VOICE', 'hi-IN-Chirp3-HD-Aoede')
    out = {}
    voice.mp3_google_cloud('नमस्ते', str(out.setdefault('path', '/tmp/x.mp3')), hindi=True)
    assert calls[0][0] == 'hi-IN-Chirp3-HD-Aoede'
    assert calls[-1] == (voice.HINDI_FALLBACK_VOICE, voice.HINDI_SPEAKING_RATE)


def test_chirp_voice_gets_no_speaking_rate_and_neural_gets_one(monkeypatch):
    seen = []
    monkeypatch.setattr(voice, 'cloud_audio', lambda code, name, text, rate: seen.append(rate) or b'MP3')
    monkeypatch.setattr(voice, 'HINDI_TTS_VOICE', 'hi-IN-Chirp3-HD-Aoede')
    voice.mp3_google_cloud('नमस्ते', '/tmp/a.mp3', hindi=True)
    monkeypatch.setattr(voice, 'HINDI_TTS_VOICE', 'hi-IN-Neural2-A')
    voice.mp3_google_cloud('नमस्ते', '/tmp/b.mp3', hindi=True)
    assert seen == [None, voice.HINDI_SPEAKING_RATE]


def test_english_google_voice_has_no_rate(monkeypatch):
    seen = []
    monkeypatch.setattr(voice, 'cloud_audio', lambda code, name, text, rate: seen.append((code, rate)) or b'MP3')
    voice.mp3_google_cloud('hello', '/tmp/c.mp3', hindi=False)
    assert seen == [('en-US', None)]


def test_edge_hindi_uses_its_voice_and_rate(monkeypatch):
    used = {}

    class FakeCommunicate:
        def __init__(self, text, voice_name, rate=None):
            used.update(voice=voice_name, rate=rate)

        async def save(self, path):
            return None

    import edge_tts
    monkeypatch.setattr(edge_tts, 'Communicate', FakeCommunicate)
    voice.mp3_edge('नमस्ते', '/tmp/d.mp3', hindi=True)
    assert used == {'voice': voice.EDGE_HINDI_VOICE, 'rate': voice.EDGE_HINDI_RATE}


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg is not installed')
def test_long_text_is_spoken_in_parts_and_joined(tmp_path, monkeypatch):
    """Each sentence group becomes its own clip; the clips are joined into one voice file."""
    made, joined = [], []
    text = ('This is a sentence about the weather today. ' * 20).strip()

    def fake_mp3(chunk, path, hindi):
        made.append(path)
        subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=0.2',
                        '-c:a', 'libmp3lame', path], check=True)

    def fake_join(parts, dst):
        joined.extend(parts)
        return voice.join_mp3.__wrapped__(parts, dst) if hasattr(voice.join_mp3, '__wrapped__') else _real_join(parts, dst)

    _real_join = voice.join_mp3
    monkeypatch.setattr(voice, 'join_mp3', fake_join)
    dst = str(tmp_path / 'voice.ogg')
    voice.spoken(text, dst, fake_mp3, hindi=False)
    assert len(made) > 1 and joined == made
    assert (tmp_path / 'voice.ogg').exists()


@pytest.mark.parametrize('query, captioned', [(None, False), ('what is Windows', True)])
def test_only_ask_tts_has_a_caption(fake_client, monkeypatch, query, captioned):
    def fake_synth(source, text, tmp, hindi=False, enhance=False):
        path = os.path.join(tmp, 'voice.ogg')
        with open(path, 'wb') as f:
            f.write(b'OggS')
        return path

    async def nothing(*args, **kwargs):
        return None
    monkeypatch.setattr(voice, 'synth', fake_synth)
    ev = SimpleNamespace(chat_id=1, reply_to_msg_id=None, edit=nothing, delete=nothing)
    asyncio.run(voice.speak(ev, 'hello there', 'google', query=query))
    sent = fake_client.files[0].kwargs
    assert sent['voice_note'] is True and ('caption' in sent) is captioned


def test_gemini_sends_the_style_apart_from_the_text_and_reads_wav(tmp_path, monkeypatch):
    seen, used = {}, []

    def fake_urlopen(req, timeout=None):
        seen.update(url=req.full_url, body=json.loads(req.data))
        audio = base64.b64encode(b'RIFF0000WAVE').decode()
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {'data': audio}}]}}]}).encode())
    monkeypatch.setattr(voice.urllib.request, 'urlopen', fake_urlopen)
    monkeypatch.setattr(voice.providers, 'all_keys', lambda: [('k', 'p')])
    monkeypatch.setattr(voice, 'to_voice', lambda src, dst: used.append(src))
    voice.tts_gemini('hello [laugh]', str(tmp_path / 'v.ogg'))
    part = seen['body']['contents'][0]['parts'][0]
    assert 'gemini-3.8-flash-tts:' in seen['url'] and part['text'] == 'hello <laugh>'
    assert 'Indian' in part['speech_metadata']['style'] and used[0].endswith('.wav')


def test_default_voice_falls_back_but_a_chosen_gemini_does_not(tmp_path, monkeypatch):
    used = []

    def down(*args):
        raise RuntimeError('quota')
    monkeypatch.setattr(voice, 'tts_gemini', down)
    monkeypatch.setattr(voice, 'tts_google', lambda *a: used.append('google'))
    voice.tts_auto('hi', str(tmp_path / 'v.ogg'))
    assert used == ['google'] and voice.split_tts('hi')[0] == 'auto'
    assert voice.split_tts('gemini hi')[0] == 'gemini'


def test_enhanced_cues_become_inline_sounds_and_style():
    script = '[shocked] अच्छा? [laughs] Lol! [smiles] see [sic] [sarcastic] हाँ [chuckles]'
    transcript, moods = voice.perform(script, 'accha lol see [sic] haan')
    assert transcript == 'अच्छा? <laugh> Lol! see [sic] हाँ <chuckle>'
    assert moods == ['shocked', 'sarcastic']


@pytest.mark.parametrize('answer', [TimeoutError('slow'), '', '[laughs]', 'word ' * 100])
def test_enhancement_failure_keeps_the_raw_text(monkeypatch, answer):
    def quick(*args):
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(voice.providers, 'gemini_quick', quick)
    assert voice.enhance_text('kya hua bhai') is None


@pytest.mark.parametrize('source, enhance, expected', [('auto', True, True), ('gemini', True, True),
                                                       ('google', True, False), ('edge', True, False),
                                                       ('gemini', False, False)])
def test_only_tts_with_gemini_is_enhanced(tmp_path, monkeypatch, source, enhance, expected):
    seen = []
    monkeypatch.setitem(voice.TTS_FUNCS, source, lambda *a: seen.append(a[3:] == (True,)))
    voice.synth(source, 'hi', str(tmp_path), False, enhance)
    assert seen == [expected]


def test_auto_fallback_gets_the_original_words(tmp_path, monkeypatch):
    got = []

    def down(*args):
        raise RuntimeError('quota')
    monkeypatch.setattr(voice, 'tts_gemini', down)
    monkeypatch.setattr(voice, 'tts_google', lambda text, *a: got.append(text))
    voice.tts_auto('kya hua', str(tmp_path / 'v.ogg'), False, True)
    assert got == ['kya hua']


@pytest.mark.parametrize('finish, ok', [('STOP', True), ('MAX_TOKENS', False)])
def test_quick_call_is_single_and_rejects_cut_off_answers(monkeypatch, finish, ok):
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append((json.loads(req.data), timeout))
        return io.BytesIO(json.dumps({'candidates': [{'finishReason': finish,
                                                      'content': {'parts': [{'text': 'hello'}]}}]}).encode())
    monkeypatch.setattr(voice.providers.urllib.request, 'urlopen', fake_urlopen)
    monkeypatch.setattr(voice.providers, 'all_keys', lambda: [('quick-key', 'quick-project')])
    monkeypatch.setattr(voice.providers, 'save_usage', lambda: None)
    monkeypatch.setattr(voice.providers, 'reserve', lambda *a: (('quick-key', 'gemini-3.5-flash-lite',
                                                                 {'strikes': 0}, [0, 0]), 0))
    if ok:
        assert voice.providers.gemini_quick('s', 'c', 'gemini-3.5-flash-lite', 700, 8) == 'hello'
    else:
        with pytest.raises(ValueError):
            voice.providers.gemini_quick('s', 'c', 'gemini-3.5-flash-lite', 700, 8)
    config = calls[0][0]['generationConfig']
    assert len(calls) == 1 and calls[0][1] == 8 and config['maxOutputTokens'] == 700
    assert config['thinkingConfig'] == {'thinkingLevel': 'MINIMAL'}
