# -*- coding: utf-8 -*-
"""cotacao_de_responsavel_tecnico_para_cargo_comum — despachos de 080002/024038/2026 e 080002/025119/2026."""
from compliance_agent.padroes import cotacao_de_responsavel_tecnico_para_cargo_comum as P

CAB = "solicitamos a utilização dos seguintes cargos como pesquisa por similaridade: "


def test_positivo_despacho_do_hemorio():
    t = CAB + '"BIOLOGO DIARISTA RT" como\\n"BIOLOGO/ FARMACEUTICO/BIOMÉDICO DIARISTA 40H" "ENFERMEIRO GERAL DIARISTA 40H" como "ENFERMEIRO CCIH PL SD12X36H"'
    assert P.trocas(t) == [("BIOLOGO DIARISTA RT", "BIOLOGO/ FARMACEUTICO/BIOMÉDICO DIARISTA 40H")]
    assert P.trocas(CAB + '“ASSISTENTE SOCIAL ONCO DIARISTA RT” como “ASSISTENTE SOCIAL DIARISTA 40H”')


def test_negativos():
    """RT dos dois lados, RT só no cargo pago (referência mais barata), sigla dentro de palavra e frase sem pesquisa de preços."""
    assert P.trocas(CAB + '"BIOLOGO RT" como "FARMACEUTICO RT"') == []
    assert P.trocas(CAB + '"ENFERMEIRO CME DIARISTA 40H" como "ENFERMEIRO INTENSIVISTA 40H RT"') == []
    assert P.trocas(CAB + '"SUPERVISOR 12X36 DIURNO" como "VIGILANTE DIURNO LÍDER"') == []
    assert P.trocas(CAB + '"FISIOTERAPEUTA PL12H" como "FISIOTERAPEUTA PL24H"') == []
    assert P.trocas('o servidor "JOAO RT" como "fiscal do contrato"') == []
