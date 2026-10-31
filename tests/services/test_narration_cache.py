"""Narration caching: key stability, account isolation, and decay.

The cache is the only place where one learner's speech could be handed to
another, so the isolation tests are the important ones. The rest pin down the
key: any field that changes the audio must change the key, and any field that
does not must not.
"""

from __future__ import annotations

import hashlib
import json
import time

from deeptutor.services.narration.cache import NarrationCache
from deeptutor.services.narration.contract import NarrationRequest


def _request(**overrides) -> NarrationRequest:
    defaults = dict(
        text="مفهوم کسر را بررسی می‌کنیم.",
        locale="fa-IR",
        voice="fa-IR-DilaraNeural",
        provider="azure_speech",
        model_version="azure-neural-standard",
        output_format="audio-24khz-48kbitrate-mono-mp3",
    )
    defaults.update(overrides)
    return NarrationRequest(**defaults)


def _cache(tmp_path, name="account-a") -> NarrationCache:
    return NarrationCache(tmp_path / name)


# --- the key --------------------------------------------------------------


def test_the_same_request_hashes_the_same():
    assert _request().cache_key() == _request().cache_key()


def test_whitespace_differences_do_not_change_the_key():
    """A provider treats these as one utterance; the cache must too."""

    assert _request(text="سلام   دنیا").cache_key() == _request(text="سلام دنیا").cache_key()


def test_text_changes_the_key():
    assert _request(text="یک").cache_key() != _request(text="دو").cache_key()


def test_voice_changes_the_key():
    assert _request().cache_key() != _request(voice="fa-IR-FaridNeural").cache_key()


def test_provider_changes_the_key():
    assert _request().cache_key() != _request(provider="other").cache_key()


def test_model_version_changes_the_key():
    assert _request().cache_key() != _request(model_version="v2").cache_key()


def test_output_format_changes_the_key():
    assert _request().cache_key() != _request(output_format="riff-24khz-16bit-mono-pcm").cache_key()


def test_prosody_changes_the_key():
    assert _request().cache_key() != _request(rate="-10%").cache_key()
    assert _request().cache_key() != _request(pitch="+5%").cache_key()


def test_locale_changes_the_key():
    assert _request().cache_key() != _request(locale="de-AT").cache_key()


def test_the_key_is_a_sha256_hex_digest():
    key = _request().cache_key()

    assert len(key) == 64
    assert all(character in "0123456789abcdef" for character in key)


# --- storing and reading --------------------------------------------------


def test_a_stored_entry_is_returned_intact(tmp_path):
    cache = _cache(tmp_path)
    key = _request().cache_key()
    audio = b"\xff\xfb\x90\x00" + b"\x00" * 400

    cache.store(key, audio=audio, metadata={"voice": "fa-IR-DilaraNeural", "duration_seconds": 1.5})
    cached = cache.lookup(key)

    assert cached is not None
    assert cached.audio == audio
    assert cached.duration_seconds == 1.5
    assert cached.sha256 == hashlib.sha256(audio).hexdigest()


def test_an_unknown_key_is_a_miss(tmp_path):
    assert _cache(tmp_path).lookup("0" * 64) is None


def test_an_empty_audio_file_is_never_cached(tmp_path):
    import pytest

    from deeptutor.services.narration.cache import NarrationCacheError

    with pytest.raises(NarrationCacheError):
        _cache(tmp_path).store("0" * 64, audio=b"", metadata={})


# --- isolation ------------------------------------------------------------


def test_two_accounts_do_not_share_entries(tmp_path):
    alice = _cache(tmp_path, "alice")
    bob = _cache(tmp_path, "bob")
    key = _request().cache_key()

    alice.store(key, audio=b"\xff\xfb\x90\x00" + b"\x01" * 200, metadata={})

    assert alice.lookup(key) is not None
    assert bob.lookup(key) is None


def test_every_entry_lives_below_the_configured_root(tmp_path):
    cache = _cache(tmp_path)
    key = _request().cache_key()
    cache.store(key, audio=b"\xff\xfb\x90\x00" + b"\x0b" * 100, metadata={})

    assert tmp_path in cache.path_for(key).parents
    assert cache.path_for(key).name == "audio.bin"


# --- decay and damage -----------------------------------------------------


def test_a_stale_entry_is_dropped(tmp_path):
    cache = NarrationCache(tmp_path / "a", max_age_seconds=10)
    key = _request().cache_key()
    cache.store(key, audio=b"\xff\xfb\x90\x00" + b"\x02" * 100, metadata={}, now=time.time() - 60)

    assert cache.lookup(key) is None
    assert not cache.path_for(key).exists()


def test_a_truncated_audio_file_is_treated_as_a_miss(tmp_path):
    cache = _cache(tmp_path)
    key = _request().cache_key()
    cache.store(key, audio=b"\xff\xfb\x90\x00" + b"\x03" * 300, metadata={})
    cache.path_for(key).write_bytes(b"\xff\xfb\x90\x00")

    assert cache.lookup(key) is None
    assert not cache.path_for(key).exists()


def test_a_swapped_audio_file_is_treated_as_a_miss(tmp_path):
    cache = _cache(tmp_path)
    key = _request().cache_key()
    cache.store(key, audio=b"\xff\xfb\x90\x00" + b"\x04" * 300, metadata={})
    # Same length, different bytes: only the digest can catch this.
    cache.path_for(key).write_bytes(b"\xff\xfb\x90\x00" + b"\x05" * 300)

    assert cache.lookup(key) is None


def test_a_record_with_a_different_key_is_ignored(tmp_path):
    cache = _cache(tmp_path)
    key = _request().cache_key()
    cache.store(key, audio=b"\xff\xfb\x90\x00" + b"\x06" * 100, metadata={})
    record_path = cache.path_for(key).with_name("record.json")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["key"] = "f" * 64
    record_path.write_text(json.dumps(record), encoding="utf-8")

    assert cache.lookup(key) is None


def test_invalidate_removes_one_entry(tmp_path):
    cache = _cache(tmp_path)
    key = _request().cache_key()
    cache.store(key, audio=b"\xff\xfb\x90\x00" + b"\x07" * 100, metadata={})

    assert cache.invalidate(key) is True
    assert cache.lookup(key) is None


def test_purge_removes_everything_for_one_account(tmp_path):
    alice = _cache(tmp_path, "alice")
    bob = _cache(tmp_path, "bob")
    key = _request().cache_key()
    alice.store(key, audio=b"\xff\xfb\x90\x00" + b"\x08" * 100, metadata={})
    bob.store(key, audio=b"\xff\xfb\x90\x00" + b"\x09" * 100, metadata={})

    assert alice.purge() == 1
    assert alice.stats()["entries"] == 0
    assert bob.lookup(key) is not None


def test_stats_never_include_the_text(tmp_path):
    cache = _cache(tmp_path)
    key = _request().cache_key()
    cache.store(key, audio=b"\xff\xfb\x90\x00" + b"\x0a" * 100, metadata={"characters": 24})

    stats = cache.stats()
    assert set(stats) == {"entries", "bytes", "root_scoped"}
    assert "کسر" not in json.dumps(stats, ensure_ascii=False)
