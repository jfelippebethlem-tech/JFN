"""Ficha de pessoa (/api/pessoa/ficha): junta as fontes pelo nome, não perde campo, separa CPF diferente e
declara fonte quebrada como INDISPONÍVEL (≠ «sem registro»)."""
import json

import rotas.pessoa as ip


def _fontes(monkeypatch, fontes):
    monkeypatch.setattr(ip, "_ficha_fontes", lambda: fontes)


def _chamar(nome):
    return json.loads(ip.api_pessoa_ficha(nome=nome).body)


def test_junta_por_nome_normalizado_e_guarda_o_registro_inteiro(monkeypatch):
    item = {"nome": "José da Silva", "verificacao": "VERIFICADO", "vinculos": [{"orgao": "X"}], "extra": 7}
    _fontes(monkeypatch, {
        "poder": lambda: ({"itens": [item, {"nome": "OUTRO NOME"}]}, {"itens": "Poder"}),
        "socio_oculto": lambda: ({"achados": [{"socio": "JOSE DA SILVA", "doc": "***.111.222-**", "selo": "VERIFICADO"}]},
                                 {"achados": "Sócio oculto"}),
    })
    d = _chamar("jose  da silva")
    assert d["ok"] and d["nome"] == "JOSE DA SILVA"
    assert [r["rotulo"] for r in d["registros"]] == ["Poder", "Sócio oculto"]
    assert d["registros"][0]["item"] == item            # nada cortado
    assert d["registros"][0]["cpf_mascarado"] == ""     # Poder não publica CPF
    assert d["cpfs"] == ["***.111.222-**"]


def test_cpf_diferente_vira_duas_pessoas_e_doc_que_nao_e_cpf_mascarado_nao_conta(monkeypatch):
    _fontes(monkeypatch, {"s": lambda: ({"l": [
        {"nome": "ANA LIMA", "cpf_mascarado": "***.111.222-**"},
        {"nome": "ANA LIMA", "cpf_mascarado": "***.999.888-**"},
        {"nome": "ANA LIMA", "doc": "12345678000199"}]}, {"l": "S"})})
    d = _chamar("ANA LIMA")
    assert d["cpfs"] == ["***.111.222-**", "***.999.888-**"]
    assert d["registros"][2]["cpf_mascarado"] == ""


def test_fonte_quebrada_e_indisponivel_nao_some(monkeypatch):
    def quebra():
        raise RuntimeError("banco travado")
    _fontes(monkeypatch, {"a": quebra, "b": lambda: ({"ok": False, "erro": "frio"}, {}),
                          "c": lambda: ({"l": []}, {"l": "C"})})
    d = _chamar("ANA LIMA")
    est = {f["fonte"]: f["estado"] for f in d["fontes"]}
    assert est == {"a": "INDISPONIVEL", "b": "INDISPONIVEL", "c": "OK"}


def test_nome_de_uma_palavra_e_recusado():
    r = ip.api_pessoa_ficha(nome="ANA")
    assert r.status_code == 400


def test_grupo_de_parentes_casa_pelo_membro_e_vem_inteiro(monkeypatch):
    grupo = {"sobrenome": "LESSA", "selo": "INDETERMINADO",
             "membros": [{"nome": "RAPHAEL DA MOTA LESSA", "cpf_frag": "460027"}, {"nome": "OUTRO LESSA"}]}
    _fontes(monkeypatch, {"nepotismo": lambda: ({"hipoteses": [grupo]}, {"hipoteses": "Nepotismo"}),
                          "comis": lambda: ({"comissionados": [{"nome_pcrj": "Raphael da Mota Lessa",
                                                                "identidade": "PROVAVEL"}]},
                                            {"comissionados": "Comissionado"})})
    d = _chamar("RAPHAEL DA MOTA LESSA")
    assert [r["rotulo"] for r in d["registros"]] == ["Nepotismo", "Comissionado"]
    assert d["registros"][0]["item"] == grupo
    assert d["registros"][0]["cpf_mascarado"] == "***.460.027-**"
    assert d["registros"][1]["selo"] == "PROVAVEL"
