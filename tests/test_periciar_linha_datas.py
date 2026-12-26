"""26/12/2026: quando a linha do tempo não cabe, ela era cortada da data mais antiga para a mais nova, e o perito recebia
os anexos velhos no lugar do pagamento. Agora a vaga vai primeiro às datas que decidem; o que fica de fora é contado."""
import re

import pytest

from compliance_agent.aplicacao.estagios import periciar as P
from tests.test_estagio_periciar import PROC, _prep


def _d(valor, desc, doc="d1"):
    return {"tipo": "data", "valor": valor, "doc_id": doc, "descricao": desc, "citacao": f"{desc} em {valor}"}


ANTIGAS = [_d(f"{1 + i % 28:02d}/{1 + i % 12:02d}/{2005 + i % 9}", f"validade da certidão nº {i} da empresa", f"v{i}")
           for i in range(200)]
DECIDEM = [_d("10/03/2026", "data de assinatura do contrato 5/2026"), _d("12/03/2026", "ordem de início dos serviços"),
           _d("20/02/2026", "sessão pública do pregão"), _d("15/03/2026", "data de emissão da NE 2026NE00012"),
           _d("02/04/2026", "data de emissão da nota fiscal nº 3890"), _d("05/04/2026", "data do atesto do fiscal"),
           _d("09/04/2026", "data de emissão da NL 2026NL00033"), _d("14/04/2026", "data de emissão da OB 2026OB00044")]


def test_o_que_decide_entra_o_resto_e_contado_e_a_ordem_e_cronologica():
    fatos = ANTIGAS + DECIDEM
    antes = P.partes_fatos(fatos, set())[0]
    assert not any("OB 2026OB00044" in x for x in antes)                    # o defeito: só anexo velho
    linha, fora = P.linha_enviada(fatos)
    txt = "\n".join(linha)
    assert all(f["descricao"] in txt for f in DECIDEM)
    datas = [m[1] for x in linha if (m := re.match(r"- (\d{4}-\d\d-\d\d) ", x))]
    assert datas == sorted(datas) and len(datas) + fora == len(fatos)
    assert f"não couberam {fora} de {len(fatos)} datas" in txt and f"{fora} demais" in txt
    assert len(txt) <= len("\n".join(antes)) <= P.TETO_FATOS_FATIA          # o envio não cresce


def test_cabendo_tudo_nada_muda():
    assert P.linha_enviada(DECIDEM) == (P.partes_fatos(DECIDEM, set())[0], 0)
    assert P.linha_enviada([]) == (P.partes_fatos([], set())[0], 0)


def test_um_tipo_numeroso_nao_expulsa_os_outros():
    obs = [_d(f"{1 + i % 28:02d}/{1 + i % 12:02d}/2027", f"data de emissão da OB 2027OB{i:05d}") for i in range(300)]
    linha, _ = P.linha_enviada(obs + DECIDEM)
    assert all(f["descricao"] in "\n".join(linha) for f in DECIDEM[:-1])     # a última é OB, mais antiga que as 300


@pytest.mark.parametrize("desc,tipo", [
    ("data de emissão da OB 2026OB00044", "pagamento"), ("data de emissão da NL", "liquidação"),
    ("Data de emissão da nota de liquidação", "liquidação"), ("emissão da nota de empenho", "empenho"),
    ("data e hora de emissão da NFS-e", "nota fiscal"), ("data de assinatura do termo aditivo", "contrato e aditivo"),
    ("vigência do contrato 5/2020", "demais"), ("validade da certidão federal", "demais"),
    ("data da assinatura eletrônica do despacho de pagamento", "demais"), ("sessão pública de abertura das propostas", "sessão"),
    ("data do atestado", "demais"), ("", "demais"), (None, "demais")])
def test_tipo_da_data(desc, tipo):
    assert P.tipo_da_data(desc) == tipo


def test_a_chave_do_laudo_e_das_fatias_nao_muda(tmp_path, monkeypatch):
    """Laudo vigente e fatia já paga: a mesma chave com a seleção nova, com o corte antigo e sem o interruptor."""
    fatos = ANTIGAS + DECIDEM
    monkeypatch.setenv(P.ENV_LINHA_CACHE, "1")
    novo = _prep(tmp_path / "a", monkeypatch, fatos=fatos)
    monkeypatch.setattr(P, "linha_enviada", lambda fs: (P.partes_fatos(fs, set())[0], 0))
    antigo = _prep(tmp_path / "b", monkeypatch, fatos=fatos)
    monkeypatch.setenv(P.ENV_LINHA_CACHE, "0")
    sem = _prep(tmp_path / "c", monkeypatch, fatos=fatos)
    assert novo.chave == antigo.chave == sem.chave
    assert [f.chave for f in novo.fatias] == [f.chave for f in antigo.fatias] == [f.chave for f in sem.fatias]
    tl = [d.texto for d in novo.fatias[0].documentos if d.documento_id == P.DOC_LINHA][0]
    assert "2026OB00044" in tl and tl != antigo.fatias[0].documentos[0].texto and PROC == novo.processo
    assert novo.cobertura["datas_fora_da_linha"] == novo.fatias[0].fatos_fora - 1     # que conta também o cabeçalho
