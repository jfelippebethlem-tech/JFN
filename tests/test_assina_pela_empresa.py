# -*- coding: utf-8 -*-
"""Servidor que assina o contrato pela empresa (caso Domingos Lourenço, 24/12/2026). Os falsos vieram da conferência à mão."""
import sqlite3

import pytest

from compliance_agent import assina_pela_empresa as AE

CPF = ".".join(("111", "444", "777")) + "-35"          # CPF de exemplo, montado para não parecer dado real no repositório
CNPJ = "11.222.333/0001-81"
PREAMBULO = (f"TERMO ADITIVO QUE ENTRE SI CELEBRAM O ESTADO, representado pelo Secretário BELTRANO DE SOUZA LIMA, CPF {CPF}, E A CLINICA "
             f"EXEMPLO LTDA, inscrita no CNPJ {CNPJ}, neste ato representada por FULANO DA SILVA PINTO, médico, CPF nº {CPF}, resolvem. ")
ASSINA = "Documento assinado eletronicamente por {}, {}, em 26/03/2026, às 14:16."


def _r(t):
    return [(cnpj, cpf6, ctx.startswith("POR FULANO DA SILVA PINTO"), em, ext) for cnpj, cpf6, ctx, em, ext in AE.representantes(t)]


def test_representante_que_assinou_como_externo():
    t = PREAMBULO + ASSINA.format("Fulano da Silva Pinto", "Usuário Externo")
    assert _r(t) == [("11222333000181", "444777", True, "2026-03-26", True)]
    assert not any(ch.isdigit() for ch in AE.representantes(t)[0][2])


def test_nome_de_duas_palavras_como_o_do_caso_de_origem():
    t = PREAMBULO.replace("FULANO DA SILVA PINTO", "FULANO PINTO") + ASSINA.format("Fulano Pinto", "Usuário Externo")
    assert AE.representantes(t)[0][4] is True


def test_contrato_assinado_no_papel_entra_marcado():
    assert _r(PREAMBULO + ASSINA.format("Beltrano de Souza Lima", "Secretário")) == [("11222333000181", "444777", True, "2026-03-26", False)]


@pytest.mark.parametrize("texto", [
    PREAMBULO + ASSINA.format("Fulano da Silva Pinto", "Secretário"),                            # assinou pelo Estado
    PREAMBULO + ASSINA.format("Fulano da Silva Pinto", "Presidente, Substituto"),                # cargo com vírgula
    PREAMBULO.replace("777-35", "777-36") + ASSINA.format("Fulano da Silva Pinto", "Usuário Externo"),   # CPF mal lido
])
def test_quem_assina_pelo_estado_ou_cpf_ruim_nao_entra(texto):
    assert AE.representantes(texto) == []


@pytest.fixture
def fonte(monkeypatch):
    c = sqlite3.connect(":memory:")
    c.executescript("CREATE TABLE registros_folha(nome, cpf, orgao_nome, cargo, vinculo, matricula, competencia, fonte);"
                    "CREATE TABLE empresas_min(cnpj_basico, razao_social, natureza_cod);"
                    "CREATE TABLE ob_orcamentaria_siafe(ug_emitente, credor, valor);"
                    "INSERT INTO empresas_min VALUES('11222333','CLINICA EXEMPLO','2062');"
                    "INSERT INTO ob_orcamentaria_siafe VALUES('296100','11222333000181',100.0);")
    for m in ("2026-06", "2026-11"):
        c.execute("INSERT INTO registros_folha VALUES('OUTRO SERVIDOR','XX000000XXX','SAUDE','MEDICO','EFETIVO','1',?,?)", (m, AE.FONTE))
    monkeypatch.setattr("compliance_agent.dominio.pagamento.ob_paga_sql", lambda con: "1=1")
    monkeypatch.setattr("compliance_agent.credor_generico.raizes_publicas", lambda con: {"99999999"})
    monkeypatch.setattr("compliance_agent.socio_na_folha.ugs_do_vinculo", lambda orgao, f: ["296100"] if orgao == "SAUDE" else [])
    monkeypatch.setattr(AE, "aposentado_desde", lambda *a: None)
    return c


def _folha(c, *meses):
    for m in meses:
        c.execute("INSERT INTO registros_folha VALUES('FULANO DA SILVA PINTO','XX444777XXX','SAUDE','MEDICO','EFETIVO','28354451-1',?,?)", (m, AE.FONTE))


def _ass(em="2026-07-10", cnpj="11222333000181"):
    return [("080001/000001/2026", "1", cnpj, "444777", "POR FULANO DA SILVA PINTO MEDICO CPF N", em, True)]


def test_servidor_da_ativa_que_assina_pela_empresa_entra(fonte):
    _folha(fonte, "2026-06", "2026-11")
    x = AE.cruzar(fonte, _ass())["itens"][0]
    assert x["mesmo_orgao"] and x["provado_na_data"] and x["pago"] == 100.0


def test_contrato_anterior_a_folha_entra_sem_prova_da_data(fonte):
    _folha(fonte, "2026-06", "2026-11")
    assert AE.cruzar(fonte, _ass("2025-01-03"))["itens"][0]["provado_na_data"] is False


def test_mes_com_a_folha_pela_metade_nao_e_o_comeco_dela(fonte):
    _folha(fonte, "2026-06", "2026-11")
    for m in ("2026-06", "2026-11"):
        fonte.execute("INSERT INTO registros_folha VALUES('MAIS UM','XX000001XXX','SAUDE','MEDICO','EFETIVO','2',?,?)", (m, AE.FONTE))
    fonte.execute("INSERT INTO registros_folha VALUES('OUTRO SERVIDOR','XX000000XXX','SAUDE','MEDICO','EFETIVO','1','2026-05',?)", (AE.FONTE,))
    assert AE.cruzar(fonte, _ass("2026-03-26"))["itens"]


def test_saem_aposentado_exonerado_orgao_e_estatal(fonte, monkeypatch):
    _folha(fonte, "2026-06")                                              # saiu depois de junho e assinou em agosto
    assert AE.cruzar(fonte, _ass("2026-08-03"))["fora"]["fora_do_cargo"] == 1
    assert AE.cruzar(fonte, _ass("2026-06-03", "99999999000100"))["fora"]["estatal"] == 1
    fonte.execute("UPDATE empresas_min SET natureza_cod = '2038'")
    assert AE.cruzar(fonte, _ass("2026-06-03"))["fora"]["estatal"] == 1
    fonte.execute("UPDATE empresas_min SET natureza_cod = '2062'")
    monkeypatch.setattr(AE, "aposentado_desde", lambda *a: {"desde": "2022-03-11"})
    r = AE.cruzar(fonte, _ass("2026-06-03"))
    assert not r["itens"] and r["fora"]["aposentado"] == 1
    assert AE.cruzar(fonte, _ass(None))["fora"]["sem_data"] == 1
    assert AE.cruzar(fonte, _ass("2026-06-03", "55555555000100"))["fora"]["sem_cadastro"] == 1


def test_homonimo_com_outro_cpf_nao_casa(fonte):
    _folha(fonte, "2026-06", "2026-11")
    assert not AE.cruzar(fonte, [("p", "1", "11222333000181", "999999", "POR FULANO DA SILVA PINTO", "2026-07-10", True)])["servidores_e_empresas"]


def test_quadro_filtra_por_empresa_e_por_processo(fonte):
    from compliance_agent.quadro_ilicito import filtrar
    _folha(fonte, "2026-06", "2026-11")
    r = {"itens": [], "padroes": [], "assina_pela_empresa": AE.cruzar(fonte, _ass())}
    assert len(filtrar(r, "11222333")["assina_pela_empresa"]["itens"]) == len(filtrar(r, processo="080001/000001/2026")["assina_pela_empresa"]["itens"]) == 1
    assert filtrar(r, "99888777")["assina_pela_empresa"]["itens"] == []
    assert filtrar({"itens": [], "padroes": []}, "99888777")["assina_pela_empresa"] is None        # nunca rodou: INDISPONÍVEL
