# -*- coding: utf-8 -*-
"""Bancada com juiz de fora da assinatura Claude (16/12/2026): o CPF não sai da casa e volta desmascarado."""
import subprocess
from dataclasses import dataclass
from types import SimpleNamespace

from compliance_agent.adaptadores.llm.prompt_seguro import Documento
from tools import ab_pericia_bracos as AB



def _cpf(base: str) -> str:
    """CPF com DV válido montado aqui (o gancho de commit barra CPF válido literal no repositório)."""
    d = [int(c) for c in base]
    for n in (10, 11):
        r = sum(x * p for x, p in zip(d, range(n, 1, -1))) * 10 % 11
        d.append(0 if r == 10 else r)
    s = "".join(map(str, d))
    return f"{s[:3]}.{s[3:6]}.{s[6:9]}-{s[9:]}"


CPF = _cpf("123456789")


@dataclass
class _J:
    texto: str
    motor: str


P = SimpleNamespace(TAREFA="pericia_integral", Julgamento=_J, prefixo_do_processo=lambda s, i: (s, i),
                    linha_no_prefixo=lambda i, d: (i, d), sem_letra_espacada=lambda d: d)


def test_cpf_mascarado_na_ida_e_desmascarado_na_volta():
    enviado = {}

    def rodar(cmd, input, capture_output, timeout):
        enviado["texto"] = input.decode("utf-8")
        marca = next(t for t in enviado["texto"].split() if t.startswith("[CPF"))   # o rótulo que o modelo veria
        return SimpleNamespace(stdout=f'{{"ok": "{marca}"}}'.encode("utf-8"))

    j = AB.juiz_externo(P, "codex", rodar=rodar)("sistema", "instrução", [Documento("d1", f"fiscal CPF {CPF} atestou")])
    assert CPF not in enviado["texto"] and "<<<DADOS" in enviado["texto"]
    assert CPF in j.texto and j.motor == "codex@it-campo"
    assert AB.juiz_externo(P, "gemini", rodar=rodar)("s", "i", [Documento("d1", f"CPF {CPF}")]).motor == "gemini@vm1"


def test_tempo_esgotado_vira_resposta_vazia():
    def rodar(*a, **k):
        raise subprocess.TimeoutExpired("ssh", 1)
    assert AB.juiz_externo(P, "codex", rodar=rodar)("s", "i", [Documento("d1", "texto")]).texto == ""


def test_codex_le_e_devolve_utf8():
    assert AB.CODEX_PS.startswith("[Console]::InputEncoding") and "UTF8Encoding" in AB.CODEX_PS
