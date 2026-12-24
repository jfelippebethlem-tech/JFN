"""O Diário Oficial não pode perder texto: nem o fim de um bloco grande, nem o segundo bloco que começa igual ao primeiro."""
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from compliance_agent.collectors import doerj as D
from compliance_agent.database.models import Base, PublicacaoDOERJ

DIA = date(2026, 12, 8)


@pytest.fixture
def coletor():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[PublicacaoDOERJ.__table__])
    c = D.DOERJCollector.__new__(D.DOERJCollector)
    c._session = sessionmaker(bind=eng)()
    return c


def _textos(c):
    return sorted(t for (t,) in c._session.query(PublicacaoDOERJ.texto))


def test_bloco_grande_guarda_o_fim():
    t = "PORTARIA Nº 1 " + "x" * 250_000 + " Termo de Ajuste de Contas nº 3891/2026"
    assert D._pub_dict(t, DIA, "u", titulo="T")["texto"].endswith("3891/2026")


def test_mesmo_titulo_com_texto_diferente_fica_e_repetido_nao(coletor):
    a, b = (D._pub_dict(f"DECRETO Nº 41.614/2008 {x}", DIA, "u", titulo="DECRETO nº 41.614 — Parte I") for x in ("primeiro", "segundo"))
    coletor._salvar_publicacoes([a, b])
    coletor._salvar_publicacoes([dict(a, texto=a["texto"].replace(" ", "  ")), b])       # 2ª coleta do dia, só o espaço mudou
    assert len(_textos(coletor)) == 2


def test_versao_cortada_e_completada_no_mesmo_registro(coletor):
    t = "EDITAL Nº 2 " + "y" * 250_000
    coletor._session.add(PublicacaoDOERJ(data_publicacao=DIA, titulo="E", texto=t[:D.CORTE_ANTIGO]))
    coletor._session.commit()
    coletor._salvar_publicacoes([D._pub_dict(t, DIA, "u", titulo="E")])
    assert _textos(coletor) == [t]
