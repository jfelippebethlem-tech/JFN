import io
import json
import sqlite3
import zipfile
from datetime import date

import pytest

from compliance_agent import bolsas_cientificas as B

UERJ, UENF = "FUNDACAO UNIVERSIDADE DO ESTADO RJ", "UNIVERSIDADE EST DO NORTE FLUMINENSE DARCY RIBEIRO"
CAB_CAPES = "AN_REFERENCIA;NM_BOLSISTA;NR_DOCUMENTO;SG_IES_ORIGEM;SG_UF_IES_ORIGEM;DS_NIVEL;QT_BOLSA_ANO;VL_BOLSA_ANO\n"
CAPES = CAB_CAPES + ("2025;ANA TESTE;***.111.111-**;UERJ;RJ;MESTRADO;10;21000,00\n"
                     "2025;BIA TESTE;***.222.222-**;UERJ;RJ;MESTRADO;2;4200,00\n"
                     "2025;BRUNO OUTRO;***.999.999-**;UFRJ;RJ;MESTRADO;12;25200,00\n")
QUADRO = """BOLSAS DE INICIAÇÃO: CONCESSÃO A ALUNOS DE GRADUAÇÃO E DO ENSINO MÉDIO
    UERJ - 2022
    ÓRGÃO      I.C. (PIBIC)   I.C. (PIBIC-AF)  I.C. (PIBIC-EM)  I.D.T.I (PIBITI)  I.C. Jr
    TOTAL          96     131      2      5      8      1     243
    UERJ          365     413      7     38     34     12     869
"""
RELATORIO = """Relatório de Gestão PROPPG 2024
Chamada CNPq N° 11/2024 (PIBIC-Af) 2024-2027. Aprovação inicial de 5 (cinco) bolsas, concedido um total de 25 (vinte e cinco) bolsas.
Aprovação de 23 (vinte e três) bolsas de IT. Aprovação de 155 (cento e
cinquenta e cinco) bolsas de IC.
"""
TABELA = "   Iniciação Científica            R$ 700,00\n   Mestrado          R$ 2.100,00\n"


def _folha(caminho=":memory:"):
    con = sqlite3.connect(caminho)
    con.execute("CREATE TABLE registros_folha (cpf, nome, orgao_nome, cargo, competencia, remuneracao_bruta, fonte)")
    linhas = [("XX111111XXX", "Ana Teste", UERJ, "PROFESSOR ADJUNTO", 14000.0), ("XX333333XXX", "Caio Teste", UERJ, "PROFESSOR TITULAR", 28000.0),
              ("XX444444XXX", "Davi Teste", UERJ, "TÉCNICO UNIVERSITÁRIO II", 7000.0), ("XX555555XXX", "Eva Teste", UERJ, "CHEFE SECAO", 9000.0)]
    for comp in ("2026-11", "2026-12"):
        con.executemany("INSERT INTO registros_folha VALUES (?,?,?,?,?,?,'gesperj_estado')", [(c, n, o, k, comp, v) for c, n, o, k, v in linhas])
    return con


def test_capes_soma_so_as_universidades_e_confirma_docente_por_cpf_parcial_e_nome():
    docentes = {("111111", "ANA TESTE"), ("222222", "OUTRO NOME"), ("000000", "BIA TESTE")}
    ac = B.novo_acumulado()
    B.ler_capes(io.StringIO(CAPES), docentes, ac)
    linhas, confirmados = B.resumir_capes(ac)
    assert [(x["instituicao"], x["modalidade"], x["quantidade"], x["bolsas_mes"], x["valor_pago"], x["valor_medio_mensal"], x["esfera"])
            for x in linhas] == [("UERJ", "Mestrado", 2, 12, 25200.0, 2100.0, "federal")]
    assert confirmados == {"2025": 1}          # só o nome ou só o CPF parcial não confirmam


def test_capes_2022_em_latin1_so_com_instituicao_de_estudo_soma_dois_arquivos(tmp_path):
    cab = CAB_CAPES.replace("ORIGEM", "ESTUDO")
    ac = B.novo_acumulado()
    for i, linha in enumerate(("2022;JOÃO TESTE;***.111.111-**;UERJ;RJ;PÓS-DOUTORADO;1;5.200,00\n",
                               "2022;LIA TESTE;***.222.222-**;UERJ;RJ;PÓS-DOUTORADO;2;10.400,00\n")):
        arq = tmp_path / f"{i}.csv"
        arq.write_bytes((cab + linha).encode("latin-1"))
        B.ler_arquivo_capes(arq, {("111111", "JOAO TESTE")}, ac)
    linhas, confirmados = B.resumir_capes(ac)
    assert [(x["modalidade"], x["quantidade"], x["valor_pago"], x["instituicao_pela"]) for x in linhas] == [
        ("Pós-doutorado", 2, 15600.0, "estudo")]
    assert confirmados == {"2022": 1}


def test_valor_com_ponto_ou_virgula_decimal_e_teto_de_sanidade():
    assert [B.reais(x) for x in ("26.400,00", "41600.00", "3100,00", "")] == [26400.0, 41600.0, 3100.0, 0.0]
    with pytest.raises(ValueError):
        B.reais("1,234.50")
    ac = B.novo_acumulado()
    B.ler_capes(io.StringIO(CAB_CAPES + "2023;ANA TESTE;***.111.111-**;UERJ;RJ;DOUTORADO;1;310000,00\n"), set(), ac)
    with pytest.raises(ValueError, match="média mensal"):
        B.resumir_capes(ac)


def test_datauerj_separa_quem_financia_e_recusa_soma_que_nao_fecha():
    linhas = B.ler_datauerj(QUADRO)
    assert {(x["financiador"], x["modalidade"]): x["quantidade"] for x in linhas}[("UERJ", "Iniciação científica")] == 365
    assert sum(x["quantidade"] for x in linhas if x["esfera"] == "estadual") == 377
    assert B.ler_datauerj(QUADRO.replace("869", "870")) == []


def test_uenf_le_as_cotas_e_nao_inventa_sem_o_texto():
    assert {(x["modalidade"], x["financiador"]): x["quantidade"] for x in B.ler_uenf(RELATORIO)} == {
        ("Iniciação científica", "CNPq (PIBIC)"): 155, ("Iniciação científica", "CNPq (PIBIC ações afirmativas)"): 25,
        ("Iniciação tecnológica", "CNPq (PIBITI)"): 23}
    assert B.ler_uenf("Relatório de Gestão 2024 sem cotas") == []


def test_salario_por_categoria_na_competencia_fechada():
    sal = B.salarios(_folha(), date(2026, 12, 29))
    assert [(s["categoria"], s["competencia"], s["vinculos"], s["mediana"]) for s in sal] == [
        ("docente", "2026-11", 2, 21000.0), ("técnico", "2026-11", 1, 7000.0)]          # dezembro em curso e chefia fora
    comp = B.comparar(sal, [], B.ler_faperj(TABELA))
    assert [(c["categoria"], c["bolsa_mensal"], c["salario_mediano_em_bolsas"], c["esfera_da_bolsa"]) for c in comp] == [
        ("docente", 700.0, 30.0, "estadual"), ("técnico", 700.0, 10.0, "estadual")]


class _Rede:
    def __init__(self):
        self.fora, self.baixados = set(), 0

    def json(self, url):
        if url == B.CAPES_API:
            return {"result": {"results": [{"name": "2022-a-2025-bolsistas-dos-programas-da-diretoria-de-programas-e-bolsas-no-pais-dpb",
                                            "resources": [{"format": "CSV", "url": "u/dpb-2025.csv", "last_modified": "2026-06-29T0"}]}]}}
        nome = "DataUERJ.pdf" if url == B.UERJ_API else "Relatorio-de-gestao-PROPPG-2024.pdf"
        return [{"source_url": "u/" + nome, "modified": "2026-06-01"}]

    def marca(self, url):
        if "despesas-favorecidos/" in url and not url.endswith("202611"):
            raise OSError("404")
        return "m1"

    def baixar(self, url, destino):
        if any(x in url for x in self.fora):
            raise OSError("fora do ar")
        self.baixados += 1
        if "favorecidos" in url:
            csv = ('"Código Favorecido";"Nome Favorecido";"Nome Órgão";"Valor Recebido"\n'
                   '"***.111.111-**";"ANA TESTE";"Conselho Nacional de Desenvolvimento Científico e Tecnológico";"1.500,00"\n'
                   '"***.333.333-**";"CAIO TESTE";"Fundação Oswaldo Cruz";"10,00"\n')
            with zipfile.ZipFile(destino, "w") as z:
                z.writestr("a.csv", csv.encode("latin-1"))
        else:
            destino.write_text(CAPES if url.endswith(".csv") else QUADRO if "UERJ" in url else RELATORIO if "PROPPG" in url else TABELA,
                               encoding="utf-8")


def test_coleta_grava_agregado_sem_pessoa_e_so_baixa_o_que_mudou(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(B, "_texto_pdf", lambda p: p.read_text(encoding="utf-8"))
    (tmp_path / "bolsas_universidades.json").write_text('{"serie": [1]}', encoding="utf-8")
    rede, leitura, escrita, hoje = _Rede(), _folha(), sqlite3.connect(":memory:"), date(2026, 12, 29)
    r = B.coletar(rede, leitura, escrita, hoje)
    assert (r["conferidas"], r["novas"], r["erros"]) == (5, 5, {})
    assert escrita.execute("SELECT count(*) FROM bolsas_cientificas WHERE coletado_em IS NOT NULL").fetchone()[0] == r["linhas"] == 10
    painel = json.loads((tmp_path / "bolsas_universidades.json").read_text(encoding="utf-8"))
    bloco = painel["bolsas_cientificas"]
    assert painel["serie"] == [1] and bloco["disponivel"]
    assert bloco["docentes_com_recurso_federal"]["cnpq"]["no_periodo"] == [
        {"instituicao": "UERJ", "docentes_na_folha": 2, "receberam_do_cnpq": 1, "meses": ["2026-11"]}]
    saida = (tmp_path / "bolsas_cientificas.json").read_text(encoding="utf-8") + json.dumps(painel)
    assert not any(x in saida.upper() for x in ("ANA TESTE", "BIA TESTE", "CAIO", "111111", "111.111"))
    antes = rede.baixados
    r2 = B.coletar(rede, leitura, escrita, hoje)
    assert (r2["novas"], rede.baixados) == (0, antes)


def test_fonte_fora_mantem_o_dado_anterior_e_acusa(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(B, "_texto_pdf", lambda p: p.read_text(encoding="utf-8"))
    rede, leitura, escrita = _Rede(), _folha(), sqlite3.connect(":memory:")
    B.coletar(rede, leitura, escrita, date(2026, 12, 29))
    marca = rede.marca
    rede.marca = lambda url: "m2" if url == B.FAPERJ_URL else marca(url)
    rede.fora = {"faperj"}
    r = B.coletar(rede, leitura, escrita, date(2026, 12, 29))
    assert list(r["erros"]) == ["faperj"] and r["conferidas"] == 4
    assert B.montar(leitura, date(2026, 12, 29))["valores_faperj"]["Iniciação Científica"] == 700.0
