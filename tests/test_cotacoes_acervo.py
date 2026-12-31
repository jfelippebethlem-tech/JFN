# -*- coding: utf-8 -*-
"""Cotantes lidos dos autos para o P2: só documento próprio, endereço só com sala, contador não é e-mail comum."""
import sqlite3

from compliance_agent.detectores import REGISTRO
from compliance_agent.sei import cotacoes_acervo as C

GRANA, GUARA, ORZ1, ORZ2, QUAT, JESB = ("02768278000139", "10910334000156", "11111111000191", "22222222000191",
                                        "28747577000180", "30903337000170")


def _receita(p):
    con = sqlite3.connect(p)
    con.execute("create table estabelecimentos (cnpj text, cnpj_basico text, telefone1 text, correio_eletronico text,"
                " endereco_norm text, complemento text, situacao_cadastral text, data_situacao text,"
                " data_inicio_atividade text, cnae_principal text)")
    con.execute("create table empresas (cnpj_basico text, natureza_cod text, razao_social text)")
    linhas = [(GRANA, "2124667416", "", "RUA GRANA 298", "", "GRANA 298"),
              (GUARA, "2124667416", "", "RUA X 1", "", "GUARAILHA"),
              (QUAT, "21000", "a@q.com", "AV PASTOR MLK 126", "SAL 1301", "QUATTUOR"),
              (JESB, "21999", "b@j.com", "AV PASTOR MLK 126", "SAL 1316", "JESBAN"),
              ("42498717000155", "", "", "", "", "ESTADO DO RJ"),
              ("31736796000250", "2734216190", "registro@cmmcontabilidade.com.br", "RUA A 1", "", "FORTALEZA"),
              ("57768498000154", "2734216190", "registro@cmmcontabilidade.com.br", "RUA B 2", "", "PADUA")]
    for c, tel, em, end, comp, razao in linhas:
        con.execute("insert into estabelecimentos values (?,?,?,?,?,?,'ATIVA','20100101','20100101','1')", (c, c[:8], tel, em, end, comp))
        con.execute("insert into empresas values (?,?,?)", (c[:8], "1236" if "ESTADO" in razao else "2062", razao))
    con.commit(); con.close()


def _doc(ref, *cnpjs, tipo="pesquisa_precos"):
    return {"ref": ref, "tipo": tipo, "texto": "Proposta " + " ".join(f"CNPJ {c}" for c in cnpjs)}


def test_cnpj_valido():
    assert C.cnpj_valido(GUARA) and not C.cnpj_valido("10910334000157") and not C.cnpj_valido("0" * 14)


def test_telefone_comum_entre_cotacoes_proprias_acende_p2(tmp_path):
    _receita(tmp_path / "r.db")
    cot = C.montar_cotacoes([_doc("Proposta GRANÁ", GRANA, "42498717000155"), _doc("Proposta GUARAILHA", GUARA)],
                            tmp_path / "r.db")
    assert [c["cnpj"] for c in cot] == [GRANA, GUARA], "órgão público (natureza 1xxx) não é cotante"
    r = REGISTRO["P2"].avaliar({"processo": "x", "cotacoes": cot})
    assert r.status == "confirmado" and "telefone" in str(r.evidencia)


def test_documento_com_dois_privados_nao_e_cotacao_de_ninguem(tmp_path):
    """Grupo Orzil: uma página de site com as duas empresas é UMA fonte, não duas cotações."""
    _receita(tmp_path / "r.db")
    assert C.montar_cotacoes([_doc("Pesquisa sites", GRANA, GUARA)], tmp_path / "r.db") == []


def test_mesmo_predio_salas_diferentes_nao_e_vinculo(tmp_path):
    _receita(tmp_path / "r.db")
    cot = C.montar_cotacoes([_doc("Proposta Q", QUAT), _doc("Proposta J", JESB)], tmp_path / "r.db")
    assert len(cot) == 2
    assert REGISTRO["P2"].avaliar({"processo": "x", "cotacoes": cot}).status != "confirmado"


def test_so_documento_de_pesquisa_ou_proposta(tmp_path):
    _receita(tmp_path / "r.db")
    assert C.montar_cotacoes([_doc("Nota de Empenho", GRANA, tipo="empenho"),
                              _doc("Despacho", GUARA, tipo="tramitacao")], tmp_path / "r.db") == []


def test_telefone_do_contador_e_vinculo_fraco(tmp_path):
    """FORTALEZA AMBIENTAL × ÁGUAS DE PÁDUA: o telefone comum é o da contabilidade que fez os dois cadastros."""
    _receita(tmp_path / "r.db")
    cot = C.montar_cotacoes([_doc("Proposta F", "31736796000250"), _doc("Proposta P", "57768498000154")],
                            tmp_path / "r.db")
    assert all(c["contato"]["telefone"] == "" and c["contador"] for c in cot)
    r = REGISTRO["P2"].avaliar({"processo": "x", "cotacoes": cot})
    assert r.score <= 0.3 and "contador" in r.motivo_refutacao     # fraco: exculpatória regional do P2


# ── cotações do mesmo dono dentro de caderno e mapa (26/12/2026) ─────────────────────────────────────────────────
CADERNO = """HEOS EVENTOS LTDA
CNPJ 40.828.210/0001-97
RUA OLEGARIO DE OLIVEIRA, 112 - SALA 2 / CEP 03627-050
VILA BUENOS AIRES - SÃO PAULO
À Confederação
Valor total: R$ 45.770,00

Aglaiya Produções - CNPJ 40.615.525/0001-56
RUA OLEGARIO DE OLIVEIRA, 112
SÃO PAULO - CEP 03627-050
Valor total: R$ 48.000,00

OUTRA LTDA
CNPJ: 02.768.278/0001-39
AV BRIG FARIA LIMA, 1572 - Sala 1022
Total R$ 39.130,00
"""
MAPA = """RAZÃO SOCIAL
CNPJ
VALOR
OTHON
33.200.049/0014-61
R$ 1.449.966,00
SAVOY
33.200.049/0011-19
R$ 1.595.326,00
HILTON
26.994.986/0001-56
R$ 1.415.336,00
"""


def _um(texto, ref="Orçamento", tipo="outro"):
    return [{"ref": ref, "tipo": tipo, "texto": texto}]


def _p2(cot):
    return REGISTRO["P2"].avaliar({"processo": "x", "cotacoes": cot})


def test_caderno_com_varias_cotacoes_liga_o_mesmo_endereco_do_timbre(tmp_path):
    """Ginástica (300001/001837/2025): as empresas nem estão na base local; o vínculo está no próprio timbre."""
    _receita(tmp_path / "r.db")
    cot = C.montar_cotacoes(_um(CADERNO), tmp_path / "r.db")
    assert [c["cnpj"] for c in cot] == ["40828210000197", "40615525000156", GRANA]
    r = _p2(cot)
    assert r.status == "confirmado" and "endereço" in str(r.evidencia)
    assert "40828210000197" in str(r.evidencia) and GRANA not in str(r.evidencia)
    assert r.score == 0.6 and "item em comum não demonstrado" in str(r.evidencia)


def test_filiais_do_mesmo_cnpj_em_linhas_vizinhas_do_mapa(tmp_path):
    """Vôlei (300001/002020/2026): Othon e Savoy são a mesma empresa e contam como duas cotações."""
    _receita(tmp_path / "r.db")
    r = _p2(C.montar_cotacoes(_um(MAPA, "Mapa de Cotações"), tmp_path / "r.db"))
    assert r.status == "confirmado" and "mesmo CNPJ" in str(r.evidencia)
    assert r.score == 0.6                         # médio: hotéis da rede podem ser consultados às claras


def test_mapa_que_repete_o_mesmo_estabelecimento_nao_e_filial(tmp_path):
    _receita(tmp_path / "r.db")
    t = MAPA.replace("33.200.049/0011-19", "33.200.049/0014-61")
    assert _p2(C.montar_cotacoes(_um(t, "Mapa de Cotações"), tmp_path / "r.db")).status != "confirmado"


def test_torre_com_salas_distintas_no_timbre_nao_liga(tmp_path):
    _receita(tmp_path / "r.db")
    t = CADERNO.replace("112 - SALA 2", "112 - SALA 1202").replace("DE OLIVEIRA, 112\n", "DE OLIVEIRA, 112 - SALA 804\n")
    assert _p2(C.montar_cotacoes(_um(t), tmp_path / "r.db")).status != "confirmado"
    t = CADERNO.replace("112 - SALA 2", "112").replace("AV BRIG FARIA LIMA, 1572 - Sala 1022", "AV X, 9")
    assert _p2(C.montar_cotacoes(_um(t), tmp_path / "r.db")).status != "confirmado", "sem sala não se afirma"


def test_telefone_de_escritorio_ou_coworking_nao_liga(tmp_path):
    """O mesmo telefone em mais de 5 empresas da Receita é de contabilidade ou coworking, mesmo com e-mail neutro."""
    _receita(tmp_path / "r.db")
    con = sqlite3.connect(tmp_path / "r.db")
    for i in range(6):
        con.execute("insert into estabelecimentos values (?,?,?,?,?,?,'ATIVA','20100101','20100101','1')",
                    (f"9000000{i}000100", f"9000000{i}", "2124667416", "", "", ""))
    con.commit(); con.close()
    cot = C.montar_cotacoes([_doc("Proposta GRANÁ", GRANA), _doc("Proposta GUARAILHA", GUARA)], tmp_path / "r.db")
    assert len(cot) == 2 and _p2(cot).score <= 0.3


def test_telefone_do_orgao_repetido_em_todas_as_cotacoes_nao_liga(tmp_path):
    _receita(tmp_path / "r.db")
    b = "".join(f"EMP {i}\nCNPJ {c}\nTel (21) 3333-4444\nTotal R$ 1.000,0{i}\n\n" for i, c in enumerate(
        ("40.828.210/0001-97", "40.615.525/0001-56", "02.768.278/0001-39", "26.994.986/0001-56")))
    cot = C.montar_cotacoes(_um(b), tmp_path / "r.db")
    assert len(cot) == 4 and _p2(cot).status != "confirmado"


def _grupo(v2):
    """Duas empresas do mesmo telefone em linhas vizinhas do mapa."""
    return (f"A\n02.768.278/0001-39\nR$ 60.900,00\nB\n10.910.334/0001-56\nR$ {v2}\nC\n26.994.986/0001-56\nR$ 433.554,14\n")


def test_mesmo_dono_no_mesmo_item_do_mapa_e_forte_e_em_itens_diferentes_e_fraco(tmp_path):
    """LOTHAR Facilities (R$ 60.900,00) e Segurança (R$ 432.016,00) são vizinhas no mapa, mas de itens diferentes."""
    _receita(tmp_path / "r.db")
    mapa = lambda v: _p2(C.montar_cotacoes(_um(_grupo(v), "Mapa de Cotações"), tmp_path / "r.db"))  # noqa: E731
    assert mapa("62.000,00").score == 0.85
    r = mapa("432.016,00")
    assert r.score == 0.3 and "itens diferentes" in str(r.evidencia)


def test_cliente_de_atestado_tecnico_nao_e_cotante(tmp_path):
    """SEI-030001/088366/2024: as duas padarias eram contratantes das ART/TRT anexadas ao orçamento, não cotantes."""
    _receita(tmp_path / "r.db")
    art = "".join(f"Empresa contratada: Contratante: EMP {i} LTDA CPF/CNPJ: {c}\nEndereço: RUA B {i}\nValor do contrato: R$ 2.000,00\n"
                  for i, c in enumerate(("02.768.278/0001-39", "10.910.334/0001-56")))
    assert _p2(C.montar_cotacoes(_um(art), tmp_path / "r.db")).status != "confirmado"


def test_telefone_de_preenchimento_nao_liga(tmp_path):
    """SEI-270131/000596/2023: (21) 2222-2222 no cadastro de duas empresas é campo preenchido por preencher."""
    _receita(tmp_path / "r.db")
    con = sqlite3.connect(tmp_path / "r.db")
    con.execute("update estabelecimentos set telefone1='2122222222' where cnpj in (?,?)", (GRANA, GUARA))
    con.commit(); con.close()
    cot = C.montar_cotacoes([_doc("Proposta GRANÁ", GRANA), _doc("Proposta GUARAILHA", GUARA)], tmp_path / "r.db")
    assert len(cot) == 2 and _p2(cot).status != "confirmado"


def test_relatorio_de_banco_de_precos_nao_e_caderno_de_cotacoes(tmp_path):
    """SEI-270061/000389/2022: preço homologado em outro órgão; o e-mail é da UASG, não das duas fornecedoras."""
    _receita(tmp_path / "r.db")
    b = "".join(f"DADOS DO FORNECEDOR\nCNPJ/CPF: {c}\nDADOS DO ÓRGÃO\nNúmero da UASG: 987985 - PREFEITO@X.PR.GOV.BR\nValor R$ 1,00\n"
                for c in ("40828210000197", "40615525000156"))
    assert C.montar_cotacoes(_um(b), tmp_path / "r.db") == []


def test_mapa_em_colunas_nao_da_o_contato_da_vizinha(tmp_path):
    """SEI-080001/006467/2024: CNPJs numa linha e contatos em outra; o primeiro telefone não é do último CNPJ."""
    _receita(tmp_path / "r.db")
    b = ("40.828.210/0001-97 40.615.525/0001-56\nContato: A Contato: B\nFone: (21) 3575-4100 Fone: (21) 3611-2415\nR$ 10,00 R$ 11,00\n"
         "26.994.986/0001-56 40.828.210/0001-97\nContato: C Contato: A\nFone: (11) 3777-7502 Fone: (21) 3575-4100\nR$ 9,00 R$ 10,00\n"
         "02.768.278/0001-39 10.910.334/0001-56\nContato: D Contato: E\nFone: (21) 3575-4100 Fone: (21) 3000-0001\nR$ 9,00 R$ 10,00\n")
    cot = C.montar_cotacoes(_um(b), tmp_path / "r.db")
    assert not [c for c in cot if c["contato"].get("telefone") in ("2135754100", "1137777502")]


def test_cliente_com_ficha_completa_nao_e_cotante(tmp_path):
    """SEI-300001/001180/2024: a proponente aparecia como cotante e dividia o telefone com quem lhe vendeu."""
    _receita(tmp_path / "r.db")
    b = ("GRANA\nCNPJ 02.768.278/0001-39\nTotal R$ 5.000,00\nCLIENTE: NOME EMPRESARIAL: GUARA\nNOME DE FANTASIA: G\nCNPJ: 10.910.334/0001-56\n"
         "Total R$ 5.000,00\n")
    assert [c["cnpj"] for c in C.montar_cotacoes(_um(b), tmp_path / "r.db")] == [GRANA]


def test_timbre_com_outro_endereco_nao_apaga_o_vinculo_do_cadastro(tmp_path):
    """Visual × Criarte (300002/000431/2024): a carta traz outro endereço e outro telefone; o cadastro é o mesmo."""
    _receita(tmp_path / "r.db")
    con = sqlite3.connect(tmp_path / "r.db")
    for c in ("17578560000120", "17534095000126"):
        con.execute("insert into estabelecimentos values (?,?,?,?,?,?,'ATIVA','20100101','20100101','1')",
                    (c, c[:8], "", "", "MARECHAL BITENCOURT 154", "APT 303 BLC 1"))
        con.execute("insert into empresas values (?,?,?)", (c[:8], "3999", "ASSOC " + c[:4]))
    con.commit(); con.close()
    b = ("VISUAL\nCNPJ: 17.578.560/0001-20\nTel: (21) 96835-6573\nRua Marechal Bittencourt nº 154, Apto 303\nTotal: R$ 60.000,00\n\n"
         "CRIARTE\nCNPJ: 17.534.095/0001-26\nRua Caçú nº 150, Apto 101\nTel: (21) 96821-7785\nTotal: R$ 69.600,00\n")
    r = _p2(C.montar_cotacoes(_um(b), tmp_path / "r.db"))
    assert r.status == "confirmado" and "endereço idêntico" in str(r.evidencia)


def test_telefone_do_cadastro_usado_por_muitas_empresas_continua_fora(tmp_path):
    """O cadastro volta a contar, com o mesmo teto do timbre: telefone de escritório não liga ninguém."""
    _receita(tmp_path / "r.db")
    con = sqlite3.connect(tmp_path / "r.db")
    for n in range(C.TETO_USO_CONTATO + 3):
        c = ("17578560000120", "17534095000126")[n] if n < 2 else f"9{n:07d}000100"
        con.execute("insert into estabelecimentos values (?,?,?,?,?,?,'ATIVA','20100101','20100101','1')", (c, c[:8], "2135761621", "", "", ""))
        con.execute("insert into empresas values (?,?,?)", (c[:8], "3999", f"ASSOC {n}"))
    con.commit(); con.close()
    b = ("VISUAL\nCNPJ: 17.578.560/0001-20\nTel: (21) 96835-6573\nTotal: R$ 60.000,00\n\n"
         "CRIARTE\nCNPJ: 17.534.095/0001-26\nTel: (21) 96821-7785\nTotal: R$ 69.600,00\n")
    assert "telefone idêntico" not in str(_p2(C.montar_cotacoes(_um(b), tmp_path / "r.db")).evidencia)


def test_quem_e_cliente_em_duas_cartas_nao_vira_cotante_na_terceira(tmp_path):
    """SEI-300001/001180/2024: outra carta traz a proponente sem o rótulo, e ela 'dividia' telefone com a fornecedora."""
    _receita(tmp_path / "r.db")
    carta = "GRANA\nCNPJ 02.768.278/0001-39\nTotal R$ 5.000,00\nCLIENTE: GUARA\nCNPJ: 10.910.334/0001-56\nTotal R$ 1,00\n"
    solta = "PROPOSTA À G\nNOME: GUARA\nCNPJ: 10.910.334/0001-56\nTotal R$ 7,00\nQUAT\nCNPJ 28.747.577/0001-80\nTotal R$ 7,00\n"
    cot = C.montar_cotacoes(_um(carta) + _um(carta) + _um(solta), tmp_path / "r.db")
    assert [c["cnpj"] for c in cot] == [GRANA, QUAT]


def test_empresa_e_controladora_na_mesma_habilitacao_nao_sao_cotantes(tmp_path):
    """SEI-270014/000001/2022: o balanço publicado da controladora está anexado à proposta da empresa."""
    _receita(tmp_path / "r.db")
    b = ("GRANA\nCNPJ: 02.768.278/0001-39\nTel (21) 2765-0110\nTotal R$ 5.000,00\n\nDiário Comercial\nGUARA\n"
         "CNPJ nº 10.910.334/0001-56\nRelatório da Diretoria: apresentamos as Demonstrações Financeiras do exercício\n"
         "Tel (21) 2765-0110\nCapital R$ 9.000,00\n")
    assert [c["cnpj"] for c in C.montar_cotacoes(_um(b), tmp_path / "r.db")] == [GRANA]


def test_topo_da_carta_seguinte_nao_vira_contato_de_quem_assinou(tmp_path):
    """SEI-270064/000809/2022: abaixo da assinatura da Sirona vem o cabeçalho da Dent Serv."""
    _receita(tmp_path / "r.db")
    b = ("Cordialmente,\n_____________________\nQUAT LTDA\nCNPJ: 28.747.577/0001-80\nFulano – Negócios\n\n"
         "Sede: Rua Basílio da Gama, 11 Sl. 211\nTel: (21) 2269-5327\nEmail: jes@outlook.com\nTotal R$ 3.332,00\n\n"
         "JESBAN\nCNPJ: 30.903.337/0001-70\nTel: (21) 2269-5327\nEmail: jes@outlook.com\nTotal R$ 3.400,00\n")
    cot = C.montar_cotacoes(_um(b), tmp_path / "r.db")
    assert [c["cnpj"] for c in cot] == [QUAT, JESB] and _p2(cot).status != "confirmado"


def test_uma_proposta_com_dois_cnpjs_de_faturamento_e_um_cotante(tmp_path):
    """SEI-330001/000247/2025: o mesmo fornecedor fatura parte por uma empresa e parte por outra, na mesma proposta."""
    _receita(tmp_path / "r.db")
    b = ("Faturamento: Guilhem Comércio - CNPJ: 02.768.278/0001-39\nR$ 803.951,59\n"
         "Faturamento: Guilhem Móveis - CNPJ: 10.910.334/0001-56\nR$ 91.000,00\n"
         "CNPJ: 02.768.278/0001-39 I.E.: 1\nR$ 1,00\nCNPJ: 10.910.334/0001-56 I.E.: 2\nFone (11) 2947-5391\nR$ 2,00\n")
    assert [c["cnpj"] for c in C.montar_cotacoes(_um(b), tmp_path / "r.db")] == [GRANA]


def _socios(p, *linhas):
    con = sqlite3.connect(p)
    con.execute("create table socios_receita (cnpj_basico text, doc_socio text, nome_norm text, data_entrada text)")
    con.execute("create table socios_reverso (cnpj_basico text, doc_socio text, nome_norm text)")
    for basico, doc, nome, entrada in linhas:
        if entrada:
            con.execute("insert into socios_receita values (?,?,?,?)", (basico, doc, nome, entrada))
        else:
            con.execute("insert into socios_reverso values (?,?,?)", (basico, doc, nome))
    con.commit(); con.close()


def _par(tmp_path):
    return [_doc("Proposta Q", QUAT), _doc("Proposta J", JESB)], tmp_path / "r.db", tmp_path / "s.db"


def test_socio_comum_pelo_cadastro_e_forte_quando_as_entradas_antecedem_o_processo(tmp_path):
    """Kaleo × Golden Arte (300002/000431/2024): telefone e endereço diferentes, mesma pessoa à frente das duas."""
    _receita(tmp_path / "r.db")
    _socios(tmp_path / "s.db", (QUAT[:8], "***123456**", "ANA", "20201127"), (JESB[:8], "***123456**", "ANA", "20121010"))
    r = REGISTRO["P2"].avaliar({"processo": "300002/000431/2024", "cotacoes": C.montar_cotacoes(*_par(tmp_path))})
    assert r.status == "confirmado" and r.score == 0.85 and "sócio" in str(r.evidencia)
    assert "ANA" not in str(r.evidencia) and "123456" not in str(r.evidencia), "o nome fica fora da evidência"


def test_socio_que_entrou_depois_ou_sem_data_nao_e_forte(tmp_path):
    """IGAETEC × IPACCE: a presidência comum é de 2026, e as cotações, de 2024."""
    _receita(tmp_path / "r.db")
    for n, entrada in enumerate(("20260820", "")):
        base = tmp_path / f"s{n}.db"
        _socios(base, (QUAT[:8], "***123456**", "ANA", "20121010"), (JESB[:8], "***123456**", "ANA", entrada))
        cot = C.montar_cotacoes(_par(tmp_path)[0], tmp_path / "r.db", base)
        r = REGISTRO["P2"].avaliar({"processo": "300002/000431/2024", "cotacoes": cot})
        assert (r.status, r.score) == (("confirmado", 0.3) if entrada else ("confirmado", 0.6))


def test_homonimo_com_outro_documento_nao_e_socio_comum(tmp_path):
    _receita(tmp_path / "r.db")
    _socios(tmp_path / "s.db", (QUAT[:8], "***123456**", "ANA", "20121010"), (JESB[:8], "***999999**", "ANA", "20121010"))
    assert _p2(C.montar_cotacoes(*_par(tmp_path))).status != "confirmado"


def test_faturamento_em_outra_ordem_no_segundo_documento_continua_um_cotante(tmp_path):
    """SEI-330001/000247/2025: 93097998 lista Comércio e Móveis; 100606133, Móveis e Comércio."""
    _receita(tmp_path / "r.db")
    a, b = "Faturamento: Guilhem C - CNPJ: 02.768.278/0001-39\n", "Faturamento: Guilhem M - CNPJ: 10.910.334/0001-56\n"
    docs = [{"ref": f"Proposta {n}", "tipo": "pesquisa_precos", "texto": t + "R$ 1.000,00\n"} for n, t in enumerate((a + b, b + a))]
    assert [c["cnpj"] for c in C.montar_cotacoes(docs, tmp_path / "r.db")] == [GRANA]


def test_preco_de_sistema_oficial_site_ou_fornecedor_inerte_nao_e_cotacao(tmp_path):
    """150001/000194/2026 (sistemas oficiais), 030001/004250/2024 (inertes) e 260006/023056/2026 (apostilamento)."""
    _receita(tmp_path / "r.db")
    for ref in ("Pesquisa de Preços - Sistemas Oficiais de Governo", "Pesquisa de Preços - Fornecedores Inertes",
                "Pesquisa de Preços - Sites dominio amplo ou especializados", "Proposta, TA 03, Apostilamento e publicações"):
        assert C.montar_cotacoes([_doc(ref, QUAT), _doc(ref, JESB)], tmp_path / "r.db") == [], ref


def test_companhia_aberta_nao_entra_no_cruzamento_de_socios(tmp_path):
    """080001/006467/2024: Magazine Luiza e KaBuM, varejo com a mesma diretoria e preço de vitrine."""
    _receita(tmp_path / "r.db")
    con = sqlite3.connect(tmp_path / "r.db")
    con.execute("update empresas set natureza_cod='2046' where cnpj_basico=?", (QUAT[:8],)); con.commit(); con.close()
    _socios(tmp_path / "s.db", (QUAT[:8], "***123456**", "ANA", "20121010"), (JESB[:8], "***123456**", "ANA", "20121010"))
    assert _p2(C.montar_cotacoes(*_par(tmp_path))).status != "confirmado"


def test_filial_de_companhia_aberta_fora_da_base_local_tambem_nao_cruza_socios(tmp_path):
    """300002/000786/2023: a filial 47.960.950/1088-36 (Magazine Luiza) é de outro estado e não está na base de estabelecimentos do RJ."""
    _receita(tmp_path / "r.db")
    con = sqlite3.connect(tmp_path / "r.db")
    con.execute("update empresas set natureza_cod='2046' where cnpj_basico=?", (QUAT[:8],))
    con.execute("delete from estabelecimentos where cnpj=?", (QUAT,)); con.commit(); con.close()
    _socios(tmp_path / "s.db", (QUAT[:8], "***123456**", "ANA", "20121010"), (JESB[:8], "***123456**", "ANA", "20121010"))
    docs = [_doc("Caderno de cotações", QUAT, JESB)]
    docs[0]["texto"] = "".join(f"EMPRESA {n}\nCNPJ: {c}\nR$ 1.000,00\n" for n, c in enumerate((QUAT, JESB)))
    cot = C.montar_cotacoes(docs, tmp_path / "r.db", tmp_path / "s.db")
    assert {c["cnpj"] for c in cot} == {QUAT, JESB} and [c["cnpj"] for c in cot if c.get("socios")] == [JESB]


ILHA, EBIKON, EBIKON_LTDA, BLAUBERG = "07968932000171", "55418566000120", "60915706000105", "32834222000104"


def _fora(tmp_path, cnpj, texto):
    _receita(tmp_path / "r.db")
    con = sqlite3.connect(tmp_path / "r.db")
    for c, end, sit, desde, inicio, cnae in (
            (ILHA, "ESTRADA DA CACUIA 1235 CACUIA 21921001", "INAPTA", "20260512", "20060424", "4530703"),
            (EBIKON, "RUA CAETANO DA SILVA 144 CASCADURA 21381370", "BAIXADA", "20250502", "20240606", "4329103"),
            (EBIKON_LTDA, "RUA CAETANO DA SILVA 00144 CASCADURA 21381370", "ATIVA", "20250520", "20250520", "4329103"),
            (BLAUBERG, "RUA Z 9 CENTRO 28000000", "INAPTA", "20190220", "20190220", "7830200")):
        con.execute("insert into estabelecimentos values (?,?,'','',?,'',?,?,?,?)", (c, c[:8], end, sit, desde, inicio, cnae))
        con.execute("insert into empresas values (?,'2062','X')", (c[:8],))
    con.commit(); con.close()
    docs = [{"ref": "Proposta", "tipo": "pesquisa_precos", "texto": f"CNPJ {cnpj} {texto}"}, _doc("Proposta QUATTUOR", QUAT)]
    cot = C.montar_cotacoes(docs, tmp_path / "r.db")
    return cot[0]["fora_de_atividade"], REGISTRO["P2"].avaliar({"processo": "x/2026", "cotacoes": cot})


def test_cotante_inapta_na_data_da_cotacao(tmp_path):
    """Datas da Ilha 2000 (SAMU, SEI-080002/007349/2026); texto montado: nos autos a carta não traz o CNPJ."""
    f, r = _fora(tmp_path, ILHA, "nos termos da Lei de 21/06/1993. Rio de Janeiro, 07 de julho de 2026")
    assert f == {"situacao": "INAPTA", "desde": "20260512", "cotou_em": "20260707", "sucessora": ""}
    assert r.status == "confirmado" and "07/07/2026, INAPTA desde 12/05/2026" in str(r.evidencia)


def test_cotou_antes_da_inaptidao_ou_sem_data_nao_acende(tmp_path):
    for i, t in enumerate(("Rio de Janeiro, 20 de dezembro de 2024", "sem data", "proposta de 01/12/2024, reapresentada em 07/07/2026")):
        (tmp_path / str(i)).mkdir()
        f, r = _fora(tmp_path / str(i), ILHA, t)
        assert f is None and r.status == "descartado", t


def test_inaptidao_lancada_na_data_da_abertura_nao_acende(tmp_path):
    f, _ = _fora(tmp_path, BLAUBERG, "Rio de Janeiro, 06 de março de 2023")
    assert f is None


def test_cnpj_baixado_com_sucessora_no_mesmo_endereco_e_fraco(tmp_path):
    f, r = _fora(tmp_path, EBIKON, "Rio de Janeiro, 31 de Agosto 2026")
    assert f["sucessora"] == EBIKON_LTDA and "papel antigo" in r.motivo_refutacao and r.score <= 0.3
