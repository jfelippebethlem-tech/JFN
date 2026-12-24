# -*- coding: utf-8 -*-
"""24/12/2026: ~1.100 processos RESTRITOS que a pesquisa pública não encontra. O par verificador + CRC que já temos abre o
original pela Conferência (6 de 6 na amostra), mas só era usado sobre a árvore pública. Aqui: a árvore montada com os pares
é PARCIAL (a perícia nunca a lê como processo completo), a colheita lê os textos da esteira e os «não encontrados» são
reconsultados aos poucos. Navegador e Conferência sempre FALSOS."""
import json
import os

import pytest

from compliance_agent.aplicacao.estagios import Contexto
from compliance_agent.aplicacao.estagios import arvore as A
from compliance_agent.aplicacao.estagios import capturar as C
from compliance_agent.aplicacao.estagios import fatos as F
from compliance_agent.fluxo import triagem_quarentena as TQ
from compliance_agent.sei import pesquisa_publica as PP
from tests.fluxo_pg import DSN, con, esquema_tmp, precisa_pg  # noqa: F401 — esquema temporário do fluxo
from tests.test_captura_falhas_caladas import PROC, _e2, _e3, _NavRestrito
from tests.test_estagio_arvore import pg  # noqa: F401 — esquema temporário da captura

RODAPE = ("informando o código verificador {v} e o código CRC 05E0B8EB. Referência: Processo nº SEI-270060/001751/2023 "
          "SEI nº {v}")


def _nav(arvore=None, conteudo=b"<html>ORIGINAL</html>"):
    from compliance_agent.sei.conferencia_autenticidade import Original
    return lambda pares=None: PP.NavegadorPublico(
        sessao=object(), baixar=lambda u: b"%PDF publico", pares=pares,
        consultar_fn=lambda s, p: (PP.classificar(arvore), arvore),
        conferir_fn=lambda par: Original(par=par, conteudo=conteudo + par.verificador.encode(), assinaturas="", n_assinaturas=1))


def _par(c, *numeros):
    for v in numeros:
        c.execute("INSERT INTO crc_par(verificador, crc, processo, restrito) VALUES (%s, '05E0B8EB', %s, true)", (v, PROC))


@precisa_pg
def test_sem_arvore_publica_os_pares_viram_arvore_parcial_e_a_pericia_nao_a_le(pg, monkeypatch, tmp_path):  # noqa: F811
    c, nome = pg
    _par(c, "90000003", "90000004")
    monkeypatch.setattr(A, "obter_navegador", lambda: _NavRestrito())
    monkeypatch.setattr(A, "obter_navegador_publico", _nav())
    ef = _e2(nome, 1)
    assert ef["via"] == PP.VIA_CONFERENCIA and ef["faltantes"] == 2 and ef["estado"] == A.DOC_NOVO
    _, ok = _e3(nome, 1, tmp_path)
    assert ok and {k for k, in c.execute("SELECT doc_id FROM versoes WHERE processo = %s", (PROC,))} == {
        "sei:90000003", "sei:90000004"}
    man = json.loads(next(tmp_path.rglob("manifest.json")).read_text(encoding="utf-8"))
    assert man["completo"] is False and man["origem"] == PP.VIA_CONFERENCIA
    a = F.acervo_do_estagio(c, PROC)                             # tudo o que se sabia baixar veio — e mesmo assim barra
    assert a.fora_da_porta == F.PARCIAL and not a.docs
    assert F.preparar(PROC, set(), set(), con_cap=c).cobertura["leitura"] == F.FORA_DA_PORTA
    # o processo abriu ao público: a árvore de verdade substitui a parcial e a marca sai
    aberta = PP.Arvore([PP.Documento(n, "Parecer", "01/02/2025", "01/02/2025", "U", PP.BASE + n)
                        for n in ("90000003", "90000004", "90000005")])
    monkeypatch.setattr(A, "obter_navegador_publico", _nav(aberta))
    assert _e2(nome, 2)["via"] == PP.VIA
    assert F.acervo_do_estagio(c, PROC).fora_da_porta != F.PARCIAL


@precisa_pg
def test_pares_nao_encolhem_processo_que_ja_teve_arvore(pg, monkeypatch):  # noqa: F811
    from tests.sei_falso import SEIFalso, arvore_falsa
    c, nome = pg
    monkeypatch.setattr(A, "obter_navegador", lambda: SEIFalso(arvore_falsa(5)))
    _e2(nome, 1)
    _par(c, "90000099")
    monkeypatch.setattr(A, "obter_navegador", lambda: _NavRestrito())
    monkeypatch.setattr(A, "obter_navegador_publico", _nav())
    with pytest.raises(A.ForaDeAlcance, match="não o encontra"):
        A._handler({"processo": PROC, "dsn": DSN, "esquema": nome}, Contexto("vm2", "arvore", f"arvore:{PROC}", 2, 1))
    assert c.execute("SELECT count(*) FROM arvore_leitura WHERE processo = %s", (PROC,)).fetchone()[0] == 1


@precisa_pg
def test_complemento_da_captura_logada_ignora_a_arvore_parcial(pg, tmp_path):  # noqa: F811
    """O complemento compara a árvore da pública com a logada: a montada com pares não é árvore nenhuma."""
    c, _ = pg
    ctx = Contexto("vm2", "capturar", f"capturar:{PROC}", 1, 1)
    assert C.complemento_publico(c, PROC, ctx, tmp_path, [], None, nav_pub=_nav()({"90000003": "05E0B8EB"})) is None


def test_colheita_le_os_textos_da_esteira(tmp_path):
    from tools import sei_rj_crc_pares as H
    pasta = tmp_path / "sei_texto" / "080002_000001_2026"
    pasta.mkdir(parents=True)
    velho = pasta / "sei_1.aaaa.e4.json"
    velho.write_text(json.dumps({"paginas": [{"texto": RODAPE.format(v="68750465")}]}, ensure_ascii=False), encoding="utf-8")
    os.utime(velho, (1000, 1000))
    (pasta / "sei_2.bbbb.e5.json").write_text(json.dumps({"compostas": ["x", RODAPE.format(v="68750466")]}), encoding="utf-8")
    (pasta / "sei_3.cccc.e4.json").write_text("{corrompido CRC", encoding="utf-8")
    p = H.colher_textos(tmp_path / "sei_texto")
    assert set(p) == {"68750465", "68750466"} and p["68750465"]["processo"] == "270060/001751/2023"
    assert p["68750465"]["achado_em"].startswith(H.MARCA_TEXTO)
    assert set(H.colher_textos(tmp_path / "sei_texto", desde=2000)) == {"68750466"}     # só o que mudou
    dono = tmp_path / "sei_texto" / "270060_001751_2023"
    pasta.rename(dono)
    assert H.colher_textos(tmp_path / "sei_texto") == {}                                # o próprio processo: já lemos
    assert H.colher(tmp_path / "nao_existe") == {}                                      # nó sem o acervo antigo


def _preso(c, proc, erro, estado="quarentena", payload="{}"):
    c.execute("INSERT INTO jobs(tipo, chave, estado, erro_resumo, payload, concluido_em) VALUES ('arvore', %s, %s, %s, %s, "
              "now() - interval '10 days')", (f"arvore:{proc}", estado, erro, payload))


@precisa_pg
def test_reconsulta_reabre_o_que_virou_publico_e_o_que_ganhou_par(con, pg):  # noqa: F811
    c, cap = pg
    fora = "[fora_de_alcance] {}: SEI respondeu RESTRITO (x) e a pesquisa pública {}"
    nao, so = "não o encontra (0 doc)", "só mostra a árvore (9 doc)"
    for p in ("000001/000001/2026", "000001/000002/2026", "000001/000003/2026"):
        _preso(con, p, fora.format(p, nao))
    _preso(con, "000001/000004/2026", fora.format("000001/000004/2026", so))
    c.execute("INSERT INTO crc_par(verificador, crc, processo) VALUES ('90000003', '05E0B8EB', '000001/000003/2026')")
    vistos = []

    def consultar(p):
        vistos.append(p)
        return PP.PUBLICO_COM_DOCS if p == "000001/000002/2026" else PP.NAO_ACHADO
    r = TQ.reconsultar_publica(con, 2, consultar, cap)
    assert vistos == ["000001/000001/2026", "000001/000002/2026"]                       # teto; o do par não gasta consulta
    assert r == {"com_par": 1, "consultados": 2, "reabertos": 2, "falhas": 0}
    est = dict(con.execute("SELECT right(chave, 18), estado FROM jobs").fetchall())
    assert est == {"000001/000001/2026": "quarentena", "000001/000002/2026": "fila", "000001/000003/2026": "fila",
                   "000001/000004/2026": "quarentena"}
    con.execute("UPDATE jobs SET estado = 'quarentena', erro_resumo = %s WHERE chave LIKE '%%000003%%'", (fora.format("x", nao),))
    vistos.clear()
    assert TQ.reconsultar_publica(con, 2, consultar, cap)["com_par"] == 0               # mesmo par, já tentado: sem laço
    assert sorted(vistos) == ["000001/000001/2026", "000001/000003/2026"]


@precisa_pg
def test_reconsulta_volta_ao_processo_de_arvore_parcial(con, pg):  # noqa: F811
    c, cap = pg
    _preso(con, "000001/000005/2026", None, "feito")
    c.execute("INSERT INTO arvore_leitura(processo, tree_hash, n_docs, ids, docs, relacionados, via, paginas, no, lente, "
              "job_chave, ficha) VALUES ('000001/000005/2026','h',1,'[]','[]','[]',%s,1,'vm1','[]','x',1)", (PP.VIA_CONFERENCIA,))
    _preso(con, "000001/000006/2026", None, "feito")

    def cai(p):
        raise RuntimeError("firewall")
    assert TQ.reconsultar_publica(con, 5, cai, cap) == {"com_par": 0, "consultados": 1, "reabertos": 0, "falhas": 1}
    assert TQ.reconsultar_publica(con, 5, lambda p: PP.PUBLICO_COM_DOCS, cap)["reabertos"] == 1
    assert con.execute("SELECT estado FROM jobs WHERE chave LIKE '%%000005%%'").fetchone()[0] == "fila"
