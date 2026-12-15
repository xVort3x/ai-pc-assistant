"""Phase 5: the developer rows (hash, uuid, epoch, port, colour, cron)."""
from __future__ import annotations

from pcassistant.core import devtools


def test_hash_is_sha256_first_with_the_others_beside_it():
    a = devtools.answer("hash hello")
    assert a.value == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    assert "MD5" in a.detail and "SHA-1" in a.detail


def test_hash_of_empty_text_is_not_matched():
    assert devtools.answer("hash ") is None


def test_uuid_and_multi_uuid_are_version_four():
    one = devtools.answer("uuid")
    assert one.value[14] == "4"
    three = devtools.answer("uuid 3")
    lines = three.value.splitlines()
    assert len(lines) == 3 and all(l[14] == "4" for l in lines)


def test_epoch_reads_seconds_and_milliseconds_the_same():
    seconds = devtools.answer("epoch 1700000000")
    millis = devtools.answer("epoch 1700000000000")
    assert seconds.title == millis.title
    assert "UTC" in seconds.detail


def test_port_names_the_service_and_rejects_nonsense():
    assert "https" in devtools.answer("port 443").detail
    assert devtools.answer("port 99999") is None


def test_colour_gives_rgb_for_short_and_long_hex():
    assert devtools.answer("color #f80").value == "rgb(255, 136, 0)"
    assert devtools.answer("colour ff8800").value == "rgb(255, 136, 0)"
    assert devtools.answer("color #zzz") is None


def test_cron_explains_each_field():
    a = devtools.answer("cron */5 * * * *")
    assert "every 5 minutes" in a.value


def test_a_plain_search_is_not_a_dev_tool():
    assert devtools.answer("quarterly report") is None
