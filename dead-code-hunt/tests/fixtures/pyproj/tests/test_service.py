"""Tests for the fixture service: outside the scanned tree."""


def test_pad_id_is_zero():
    from app.models import Tokenizer

    tok = Tokenizer(vocab=["a"])
    assert tok.pad_id == 0
