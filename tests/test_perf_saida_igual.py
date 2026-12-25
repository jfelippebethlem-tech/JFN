# -*- coding: utf-8 -*-
"""As versões rápidas (25/12/2026) dão o mesmo que a escrita simples que substituíram."""
import random
import re
import unicodedata

from compliance_agent.identidade_pessoa import normalizar_nome
from compliance_agent.inatividade import _junta


def _nome_antigo(s):
    s = unicodedata.normalize("NFKD", (s or "").upper())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z ]", " ", s)).strip()


def _junta_antigo(t):
    return re.sub(r"\s+", " ", re.sub(r"-[ \t]*\n\s*", "", t or ""))


def test_nome_normalizado_igual_ao_antigo_em_qualquer_letra():
    letras = [chr(c) for c in range(0x20, 0x3100)]
    assert [c for c in letras if normalizar_nome(c) != _nome_antigo(c)] == []
    sorteio = random.Random(1)
    for _ in range(3000):
        s = "".join(sorteio.choices(letras, k=30))
        assert normalizar_nome(s) == _nome_antigo(s)
    assert normalizar_nome("José d’Ávila Nº 2 – ME") == _nome_antigo("José d’Ávila Nº 2 – ME") and normalizar_nome(None) == ""


def test_junta_igual_ao_antigo():
    sorteio, letras = random.Random(2), " \t\n\r\x0b\x0c\x1c\x85\xa0\u2003\u200b-ab"
    for _ in range(20000):
        t = "".join(sorteio.choices(letras, k=sorteio.randrange(12)))
        assert _junta(t) == _junta_antigo(t), repr(t)
