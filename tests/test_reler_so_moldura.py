# -*- coding: utf-8 -*-
"""Releitura das folhas digitalizadas lidas só pelo rodapé do SEI (26/12/2026)."""
import json

from compliance_agent.fluxo import fila
from compliance_agent.fluxo import grafo as G
from compliance_agent.fluxo import planejador as P
from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401 — fixtures
from tools import reler_so_moldura as R


def _lista(tmp_path):
    f = tmp_path / "l.jsonl"
    f.write_text("\n".join(json.dumps(x) for x in (
        ["1/2/2026 sei:1", "aa" * 32, 9, [1, 2], [3]], ["1/2/2026 sei:2", "bb" * 32, 4, [], []],
        ["3/4/2026 sei:3", "cc" * 32, "FileNotFoundError"], ["3/4/2026 sei:4", "dd" * 32, 5, [5], []])), encoding="utf-8")
    return str(f)


def test_lista_soma_as_folhas_e_deixa_fora_o_erro_e_o_documento_sem_folha(tmp_path):
    assert R.carregar(_lista(tmp_path)) == {"aa" * 32: 3, "dd" * 32: 1}


def test_contrato_atesto_e_nota_vem_antes_do_valor():
    docs = [("rico", "sei:1", "a", "Anexo projeto"), ("medio", "sei:2", "b", "Nota Fiscal 12"), ("pobre", "sei:3", "c", "Contrato 5/2025"),
            ("sem", "sei:4", "d", "Atesto do fiscal"), ("rico", "sei:5", "e", "Guia de ISS 38ª Medição")]
    r = R.ordenar(docs, dict.fromkeys("abcde", 1), {"rico": 9e6, "medio": 5e3, "pobre": 10.0})
    assert [x["processo"] for x in r] == ["medio", "pobre", "sem", "rico", "rico"] and r[2]["ob_paga"] is None      # sem OB não é zero


class Con:
    def __init__(self, no_ar):
        self.no_ar, self.linhas = no_ar, []

    def execute(self, sql, par=()):
        self.linhas = [("1/2/2026", "sei:1", "aa" * 32, "Contrato")] if sql == R.SQL_DOCS else [(1,)] if self.no_ar and sql == R.SQL_NO_AR else []
        return self

    def fetchall(self):
        return self.linhas

    def fetchone(self):
        return self.linhas[0] if self.linhas else None

    def close(self):
        pass


def _roda(monkeypatch, tmp_path, no_ar, *args):
    jobs = []
    monkeypatch.setattr(fila, "conectar", lambda *a, **k: Con(no_ar))
    monkeypatch.setattr(fila, "enfileirar", lambda con, tipo, chave, payload, **k: jobs.append((chave, payload["origem"], k["reabrir"])) or 1)
    monkeypatch.setattr(R, "ob_paga", lambda db, ps: {})
    return R.main([_lista(tmp_path), *args]), jobs


def test_ensaio_nao_grava_e_executar_so_com_a_leitura_nova_no_ar(monkeypatch, tmp_path):
    assert _roda(monkeypatch, tmp_path, True) == (0, [])
    assert _roda(monkeypatch, tmp_path, False, "--executar") == (2, [])
    chave = "texto:1/2/2026|sei:1|" + "aa" * 8
    assert _roda(monkeypatch, tmp_path, True, "--executar") == (0, [(chave, "so_moldura", True)])
    assert _roda(monkeypatch, tmp_path, True, "--executar", "--sem-reler-fatos") == (0, [(chave, P.SEM_FATOS, True)])


@precisa_pg
def test_sem_reler_fatos_segue_do_texto_ao_ocr_e_a_confirmacao_sem_abrir_o_e8(con):  # noqa: F811
    """O id do pedido passa do E4 ao E5 e ao E6; nenhum dos três reabre `fatos`, e o evento guarda a marca."""
    g, sha, k = G.carregar(), "a" * 64, "270006/000236/2026|sei:1"
    gp, ct, term = g.grafo_planejador(), g.contrato(), g.terminais()

    def rodada(corr):
        for fonte, tipo in (("texto", "texto_novo"), ("texto", "pagina_escaneada"), ("ocr", "texto_novo"), ("ocr", "numero_ia"),
                            ("confirmar_ocr", "confirmado"), ("confirmar_ocr", "a_conferir")):
            fila.emitir(con, fonte, tipo, k, {"sha256": sha, "paginas": [1], "correlation_id": corr})
        P.propagar_eventos(con, gp, ct, terminais=term)
        return dict(con.execute("SELECT tipo, correlation_id FROM jobs").fetchall())

    jobs = rodada(P.SEM_FATOS)
    assert "fatos" not in jobs and jobs["ocr"] == jobs["confirmar_ocr"] == P.SEM_FATOS
    marcados = con.execute("SELECT count(*) FROM eventos WHERE detalhe->'encerrado' ? %s", (P.SEM_FATOS_MOTIVO,)).fetchone()[0]
    assert marcados == 4
    assert "fatos" in rodada("so_moldura")                          # o pedido comum segue reabrindo


_CREA = ("Documento assinado digitalmente. Verificação em: https://docflow.crea-rj.org.br/docflow/digitalSignChecker.jsf. Utilize o "
         "código: YDRZ-GS3S-RAFE-SKOT\n 4 de 6\nEste documento foi assinado digitalmente por Fulana de Tal da Silva Sauro\n")
_JUNTA = ("Junta Comercial do Estado do Rio de Janeiro\nEmpresa: ALFA S/A\nNIRE: 333.0026182-6 Protocolo: 00-2022/346789-8 Data do "
          "protocolo: 02/05/2022\nCERTIFICO O ARQUIVAMENTO em 12/05/2022 SOB O NÚMERO 00004886235 e demais constantes do termo de\n"
          "autenticação.\nAutenticação: 1C02D03B41FCD63D4113816F2ED3DE3AF5E5E1566D8DE0E3C57A757DCB1772B5\nPara validar o documento "
          "acesse http://www.jucerja.rj.gov.br/servicos/chanceladigital, informe o nº de protocolo.\nPag. 07/34\n")
_CENAD = ("O presente documento digital foi conferido com o original e assinado digitalmente por FULANA, em terça-feira, 30 de maio de "
          "2023 10:00:36 GMT-03:00, CNS: 02.461-2 - 2º TABELIONATO DE\nNOTAS/ES, nos termos da medida provisória N. 2.200-2 de 24 de "
          "agosto de 2001. Sua autenticidade deverá ser confirmada no endereço eletrônico www.cenad.org.br/autenticidade. O presente "
          "documento digital pode ser\nconvertido em papel por meio de autenticação no Tabelionato de Notas. Provimento nº 100/2020 CNJ "
          "- artigo 22.\n")
_RCPJ = ("Este documento foi registrado e assinado digitalmente pelo Registro Civil das Pessoas Jurídicas do Rio de Janeiro em 06/12/2023\n"
         "Para verificar a assinatura digital, use programa visualizador como Adobe Acrobat Reader ou acesse verificador.iti.gov.br\n"
         "RCPJ-RJ\n06/12/2023-4\nEEMN52163PJT\nfl.: 1/8\n")
_MT = ("Junta Comercial do Estado de Mato Grosso\nCertifico registro sob o nº 51203082739 em 28/01/2026 da Empresa ALFA LTDA, CNPJ\n"
       "05969071000110 e protocolo 260140007 - 21/01/2026. Autenticação: 4EC1349F4EB031EBB1CEEE1AE379BB482B3D749. Fulana de Tal\n"
       "- Secretária-Geral. Para validar este documento, acesse http://www.jucemat.mt.gov.br/ e informe nº do protocolo e o código de\n"
       "segurança mY9I Esta cópia foi autenticada digitalmente e assinada em 28/01/2026 por Fulana de Tal Secretária-Geral.\npág. 3/18\n")


def test_chancela_eletronica_sobre_folha_digitalizada_vai_ao_ocr():
    from compliance_agent.aplicacao.estagios import texto as T
    clausula = "CLÁUSULA TERCEIRA. O capital social é de R$ 25.000.000,00, dividido em quotas de R$ 1,00 cada uma. " * 4
    for carimbo in (_CREA, _JUNTA, _JUNTA * 2, _CENAD, _RCPJ, _MT):
        assert len(carimbo) >= 220
        assert T.perfil_pagina(carimbo, 1.0) == T.ESCANEADA, carimbo[:40]
        assert T.perfil_pagina(carimbo + clausula, 1.0) == T.NATIVA            # o texto da folha fica, e a folha é nativa
        assert T.perfil_pagina(clausula + carimbo, 1.0) == T.NATIVA
    meio = _JUNTA + clausula + _JUNTA
    assert clausula.strip() in T.ocr_docs.texto_proprio(meio)                  # a cláusula entre duas chancelas não some


def test_varrer_acha_so_a_folha_escondida(tmp_path):
    import json
    d = tmp_path / "330001_000247_2025"
    d.mkdir()
    pag = {"perfil": "nativa", "tracos": 0, "chars": 300}
    (d / "a.e4.json").write_text(json.dumps({"doc_id": "sei:1", "entrada_sha": "ab" * 32, "paginas": [
        {"pagina": 1, "perfil": "nativa", "imagem": 1.0, "texto": _CREA}, {**pag, "pagina": 2, "imagem": 0.05, "texto": _CREA},
        {**pag, "pagina": 3, "imagem": 1.0, "texto": "Atesto que a empresa executou os serviços abaixo. " * 9}]}), encoding="utf-8")
    assert list(R.varrer(str(tmp_path))) == [["sei:1", "ab" * 32, 3, [], [1]]]
