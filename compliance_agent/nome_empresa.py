# -*- coding: utf-8 -*-
"""Chave única de nome de EMPRESA: iguala grafias da mesma empresa e nunca duas empresas parecidas."""
from __future__ import annotations

import re
import unicodedata

_RE_FORMA = re.compile(r"( (LTDA|EIRELI|ME|EPP|S A|SA|LIMITADA|SS))+$")


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^A-Z0-9 ]", " ", unicodedata.normalize("NFKD", s.upper()).encode("ascii", "ignore").decode()).split())


def nome_empresa(nome: str | None) -> str:
    """Nome sem acento, forma jurídica, «inscrita no…» e espaços: o que faz de duas grafias a mesma empresa."""
    s = _norm(re.sub(r"\binscrit[ao]\b.*$", "", nome or "", flags=re.I))
    s = re.sub(r"\b(LTDA|EIRELI)\b.*$", r"\1", re.sub(r"\bLT ?D ?A\b", "LTDA", s))
    return re.sub(r"\b(E|DE|DO|DA|DOS|DAS)\b| ", "", _RE_FORMA.sub("", s))
