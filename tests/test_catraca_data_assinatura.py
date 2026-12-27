# -*- coding: utf-8 -*-
"""Data de assinatura impossível (OCR «2222», dia no futuro) não vira data de ato — em nenhum leitor."""
import re
from datetime import date, timedelta
from pathlib import Path

from compliance_agent import foto_quantitativo as F
from compliance_agent.dominio.data_assinatura import possivel
from compliance_agent.padroes import _aditivos_comum as A
from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.sei import instrumento_assinatura as S

RAIZ = Path(__file__).resolve().parents[1]
FUTURO = f"{date.today() + timedelta(days=40):%d/%m/%Y}"
# Usa a assinatura como carimbo de texto (reconhece cópia do mesmo documento), não como data.
SEM_DATA = {"compliance_agent/sei/reuso_documento_execucao.py"}


def _rodape(dia):
    return f"Documento assinado eletronicamente por Fulano de Tal, Fiscal, em {dia}, às 14:28, conforme horário oficial"


def test_regra():
    assert possivel(date(2026, 12, 28), hoje=date(2026, 12, 27))     # nó em UTC
    assert not possivel(date(2026, 12, 31), hoje=date(2026, 12, 27))
    assert not possivel(date(2222, 4, 28)) and not possivel(date(1026, 4, 28)) and not possivel(None)


def test_os_leitores_ignoram_a_data_impossivel():
    for ruim in ("28/04/2222", FUTURO):
        t = _rodape("10/03/2024") + "\n" + _rodape(ruim)
        assert C.data_do_atesto(t) == date(2024, 3, 10)
        assert C.data_do_atesto(_rodape(ruim)) is None
        assert F.data_do_ato(t)[0] == date(2024, 3, 10)
        assert F.data_do_ato(_rodape(ruim)) is None
        assert [a["data"] for a in S.assinaturas(t)] == ["10/03/2024", ""]
        assert A.data_assinatura_apos(_rodape(ruim) + "\n" + _rodape("10/03/2024"), 0) == "2024-03-10"
        assert A.data_assinatura_apos(_rodape(ruim), 0) is None


def test_catraca_todo_leitor_de_assinatura_usa_a_regra():
    le = re.compile(r"(re\.compile\(|r\")[^\n]*\n?[^\n]*assinado(\\s\+| )eletronicamente(\\s\+| )por[^\n]*\n?[^\n]*\\d\{2\}")
    fora = []
    for base in ("compliance_agent", "tools"):
        for p in (RAIZ / base).rglob("*.py"):
            rel, s = str(p.relative_to(RAIZ)), p.read_text(encoding="utf-8")
            if le.search(s) and rel not in SEM_DATA and "dominio.data_assinatura" not in s:
                fora.append(rel)
    assert fora == [], f"lê data de assinatura sem compliance_agent.dominio.data_assinatura: {fora}"
    achou = {str(p.relative_to(RAIZ)) for p in (RAIZ / "compliance_agent").rglob("*.py")
             if le.search(p.read_text(encoding="utf-8"))}
    assert len(achou) >= 5, "a catraca deixou de reconhecer os leitores que existem"
