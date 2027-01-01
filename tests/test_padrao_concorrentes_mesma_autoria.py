# -*- coding: utf-8 -*-
"""A mesma pessoa assina, ou o mesmo usuário fez, as propostas de duas empresas. Formato das peças citadas; pessoas e números inventados."""
from __future__ import annotations

import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from compliance_agent.forense import origem_arquivos as O
from compliance_agent.padroes import concorrentes_mesma_autoria as A
from compliance_agent.padroes import concorrentes_mesmo_contato as K

X, Y, Z = "36366620", "61591459", "11222333"          # raízes de CNPJ com dígito válido
CNPJ = {X: "36.366.620/0001-96", Y: "61.591.459/0001-00", Z: "11.222.333/0001-81"}
NOMES = {X: ("ALFA SOLUCOES LTDA", "2062"), Y: ("BETA VEICULOS LTDA", "2062"), Z: ("GAMA INDUSTRIA LTDA", "2062")}


def _cpf(base):
    """CPF inventado, com os dígitos calculados na hora (nenhum CPF válido fica escrito no repositório)."""
    for n in (9, 10):
        base += str(sum(int(base[i]) * (n + 1 - i) for i in range(n)) * 10 % 11 % 10)
    return f"{base[:3]}.{base[3:6]}.{base[6:9]}-{base[9:]}"


CPF1, CPF2 = _cpf("123456780"), _cpf("987654320")
PESSOA = O.codigo("fulano inventado")


def proposta(raiz, cpf=CPF1, papel="Representante legal", extra=""):
    return f"{NOMES[raiz][0]} CNPJ {CNPJ[raiz]} PROPOSTA DE PREÇOS valor R$ 10,00 {extra} {papel}: Fulano Inventado, CPF {cpf}"


@pytest.fixture
def roda(monkeypatch):
    """Processos {nº: [(título, texto[, origem])]} → achados, sem banco."""
    monkeypatch.setattr(K, "_NATUREZA", dict(NOMES))
    monkeypatch.setattr(A, "_SEMENTE", {})
    monkeypatch.setattr(A.C, "ler", lambda _p, _m, d, *_a: d["texto_"])
    monkeypatch.setattr(A.C, "docs", lambda man: man["docs"])

    def f(**procs):
        brutos = []
        for tag, docs in procs.items():
            sel = [{"titulo": t, "texto_": x, "origem": o[0] if o else []} for t, x, *o in docs]
            brutos += A._do_processo(SimpleNamespace(name=tag.strip("p")), {"docs": sel}, [d for d in sel if K._TIT.search(d["titulo"])])[0]
        pares, _cob = A._pares(brutos)
        return [A.achado(p, a, b, v) for (p, a, b), v in sorted(pares.items())]
    return f


def arq(cod=PESSOA, palavras=2, tipo="autor", peca=""):
    return [[peca, tipo, cod, palavras, "D:20260820"]]


P1, P2 = "p070002_000408_2023", "p260007_015998_2025"


def test_positivo_a_mesma_pessoa_assina_as_duas_propostas(roda):
    """SEI-260007/013422/2025 (133553733 e 133554271): a mesma procuradora declara «elaboração independente» pelas duas."""
    (z,) = roda(**{P2: [("Proposta (133553733)", proposta(X)), ("Proposta (133554271)", proposta(Y))]})
    assert z["grau"] == "forte" and {z["cnpj_raiz"], z["outra_raiz"]} == {X, Y}
    assert "133553733" in z["prova"] and "133554271" in z["prova"] and "no texto da peça" in z["prova"]
    assert "Fulano" not in json.dumps(z) and CPF1[:7] not in json.dumps(z), "nome e CPF nunca saem"


def test_positivo_o_mesmo_autor_gravado_nos_arquivos(roda):
    """SEI-260007/015998/2025 (139551623 e 139550461): assinantes diferentes, mesmo usuário; nome de uma palavra é médio."""
    um, dois = proposta(X), proposta(Y, CPF2)
    (z,) = roda(**{P2: [("Proposta (139551623)", um, arq()), ("Proposta (139550461)", dois, arq())]})
    assert z["grau"] == "forte" and "gravado no arquivo" in z["prova"] and PESSOA[:6] in z["prova"]
    (z,) = roda(**{P2: [("Proposta (139551623)", um, arq(palavras=1)), ("Proposta (139550461)", dois, arq(palavras=1))]})
    assert z["grau"] == "medio"


def test_autor_visto_em_outro_processo_vale_onde_as_duas_disputam(roda):
    disputa = [("Proposta (139551623)", proposta(X), arq()), ("Proposta (139550461)", proposta(Y, CPF2))]
    noutro = [("Proposta (100000001)", proposta(Y, CPF2), arq())]
    (z,) = roda(**{P2: disputa, P1: noutro})
    assert z["grau"] == "medio" and "do SEI-070002/000408/2023" in z["prova"]
    fraco = [(t, x, *[arq(palavras=1) for _ in o]) for t, x, *o in disputa]
    assert roda(**{P2: fraco, P1: [(noutro[0][0], noutro[0][1], arq(palavras=1))]}) == [], "nome de uma palavra, só noutro processo"
    assert roda(**{P2: [disputa[0]], P1: noutro}) == [], "nunca disputam entre si"


def test_autor_da_peca_certa_dentro_do_zip(roda):
    pacote = "=== a/um.pdf ===\n" + proposta(X) + "\n=== a/dois.pdf ===\n" + proposta(Y, CPF2)
    outro = ("Proposta (100000002)", proposta(Y, CPF2), arq())
    assert len(roda(**{P1: [("Proposta (100000001)", pacote, arq(peca="a/um.pdf")), outro]})) == 1
    assert roda(**{P1: [("Proposta (100000001)", pacote, arq(peca="a/dois.pdf")), outro]}) == []


@pytest.mark.parametrize("papel", ["Contador CRC 1234", "Testemunha", "Responsável técnico CREA"])
def test_negativo_contador_testemunha_e_tecnico(roda, papel):
    """SEI-260007/002345/2026: a pessoa comum é a técnica contábil do balanço."""
    assert roda(**{P1: [("Habilitação (100000001)", proposta(X, papel=papel)), ("Habilitação (100000002)", proposta(Y, papel=papel))]}) == []


def test_negativo_peca_que_cita_a_outra_empresa(roda):
    """SEI-330002/005882/2024: a fabricante declara, na habilitação, que fornece à licitante. SEI-260006/047118/2024: a revenda cita a distribuidora."""
    assert roda(**{P1: [("Proposta (100000001)", proposta(X, extra="fornecerá os equipamentos à BETA VEÍCULOS LTDA")), ("Proposta (100000002)", proposta(Y))]}) == []


def test_negativo_peca_do_orgao_e_modelo_do_edital(roda):
    """SEI-490001/001323/2024 (102055539): análise do órgão sobre cada proposta, com o mesmo autor."""
    a, b = proposta(X), proposta(Y, CPF2)
    assert roda(**{P1: [("Análise técnica - proposta (100000001)", a, arq()), ("Análise técnica - proposta (100000002)", b, arq())]}) == []
    orgao = "Governo do Estado do Rio de Janeiro Secretaria de Habitação "
    assert roda(**{P1: [("Anexo proposta (100000001)", orgao + a, arq()), ("Anexo proposta (100000002)", orgao + b, arq())]}) == []
    assert roda(**{P1: [("Edital (100000009)", "modelo", arq()), ("Proposta (100000001)", a, arq()), ("Proposta (100000002)", b, arq())]}) == []


def test_negativo_credenciamento_consorcio_e_despachante(roda):
    """SEI-080001/026311/2022 (credenciamento) e SEI-330018/001148/2022 (consórcio)."""
    duas = [("Proposta (100000001)", proposta(X)), ("Proposta (100000002)", proposta(Y))]
    assert roda(**{P1: [("Edital de credenciamento (100000009)", ""), *duas]}) == []
    termo = f"Termo de consórcio. O consórcio reúne {CNPJ[X]} ALFA LTDA e {CNPJ[Y]} BETA LTDA"
    assert roda(**{P1: [("Declaração (100000009)", termo), *duas]}) == []
    muitas = {str(i): [("x", "d", 0, "cpf", [])] for i in range(A.MAX_EMPRESAS + 1)}
    pecas = [{"doc": "d", "parte": 0, "empresa": e, "cita": [], "disputa": True, "elos": [("cpf", "c", 9)]} for e in muitas]
    assert A._pares([{"processo": "x", "pecas": pecas, "consorcio": [], "modelo": []}])[0] == {}


def test_negativo_folha_de_uma_no_pacote_da_outra(roda):
    """SEI-070002/000408/2023 (74437885): o texto do pacote traz a assinatura da Átria dentro da proposta da Hawk."""
    pacote = "=== p/x.pdf ===\n" + proposta(X) + "\n=== p/y.pdf ===\n" + proposta(Y)
    assert roda(**{P1: [("Habilitação (71663304)", proposta(X)), ("Proposta (74437885)", pacote)]}) == []


def test_negativo_empresa_que_so_tem_uma_declaracao_solta(roda):
    """SEI-080007/017976/2022 (60261279): carta de outra empresa do mesmo diretor no processo de um contrato, sem disputa."""
    assert roda(**{P1: [("Declaração (100000001)", proposta(X)), ("Proposta (100000002)", proposta(Y))]}) == []


def test_mesma_marca_no_nome_e_medio(roda, monkeypatch):
    """SEI-330002/028957/2024 (102187556 e 116330646): duas empresas do mesmo grupo."""
    monkeypatch.setitem(K._NATUREZA, Y, ("ALFA RIO LTDA", "2062"))
    (z,) = roda(**{P1: [("Proposta (100000001)", proposta(X)), ("Proposta (100000002)", proposta(Y).replace("BETA VEICULOS", "ALFA RIO"))]})
    assert z["grau"] == "medio"


# ---- origem gravada no arquivo

def _pdf(**meta):
    import pymupdf
    d = pymupdf.open()
    d.new_page()
    d.set_metadata(meta)
    return d.tobytes()


def _xlsx():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", "<x/>")
        z.writestr("docProps/core.xml", "<c><dc:creator>Dono Do Modelo</dc:creator><cp:lastModifiedBy>Fulano Inventado</cp:lastModifiedBy></c>")
        z.writestr("docProps/app.xml", "<a><Application>Microsoft Excel</Application></a>")
        z.writestr("xl/workbook.xml", '<w><x15ac:absPath url="C:\\Users\\finventado\\Desktop\\"/></w>')
    return b.getvalue()


def test_origem_de_pdf_planilha_e_zip_sai_so_em_codigo(tmp_path):
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("lote/p.pdf", _pdf(author="Fulano  Inventado", creator="Microsoft Word", producer="Word"))
        z.writestr("lote/c.xlsx", _xlsx())
    (tmp_path / "a.zip").write_bytes(zb.getvalue())
    o = O.origem(tmp_path / "a.zip")
    assert {(p, t, c) for p, t, c, *_ in o} == {("lote/p.pdf", "autor", PESSOA), ("lote/c.xlsx", "salvou", PESSOA), ("lote/c.xlsx", "pasta", O.codigo("finventado"))}
    assert "nventado" not in json.dumps(o)


@pytest.mark.parametrize("meta", [{"author": "Usuario", "creator": "Word"}, {"author": "Fulano Inventado", "creator": "Canon iR"},
                                  {"author": "Fulano Inventado", "creator": "PScript5.dll", "title": "about_blank"}, {"author": "Secretaria de Saude", "creator": "Word"}])
def test_origem_que_nao_diz_quem_escreveu(tmp_path, meta):
    """Nome de fábrica, digitalização, e-mail impresso pelo servidor (SEI-080001/001322/2024) e órgão."""
    (tmp_path / "a.pdf").write_bytes(_pdf(**meta))
    assert O.origem(tmp_path / "a.pdf") == []


def test_data_do_arquivo_fica_mesmo_sem_autor(tmp_path):
    """1º/01/2027: 1 em cada 10 originais tem data e só 1 em 50 tem autor; sem esta linha a data se perdia com o original."""
    (tmp_path / "a.pdf").write_bytes(_pdf(author="Usuario", creator="Word", creationDate="D:20260820101500-03'00'"))
    assert O.origem(tmp_path / "a.pdf") == [["", "data", "", 0, "D:20260820101500-03'00'"]]
    (tmp_path / "b.pdf").write_bytes(_pdf(author="Fulano Inventado", creator="Word", creationDate="D:20260820101500-03'00'"))
    assert [x[1] for x in O.origem(tmp_path / "b.pdf")] == ["autor"]                    # a data já vai na linha do autor


def test_negativo_linha_so_de_data_nao_liga_empresas(roda):
    so_data = [["", "data", "", 0, "D:20260820101500"]]
    assert roda(**{P1: [("Proposta (100000001)", proposta(X), so_data), ("Proposta (100000002)", proposta(Y, CPF2), so_data)]}) == []


def test_arquivo_estragado_ou_ausente_nao_derruba_a_extracao(tmp_path):
    (tmp_path / "a.zip").write_bytes(b"PK\x03\x04 cortado")
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4 cortado")
    assert [O.origem(tmp_path / n) for n in ("a.zip", "a.pdf", "nada.pdf")] == [[], [], []]
