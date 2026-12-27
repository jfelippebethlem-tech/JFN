# -*- coding: utf-8 -*-
"""mrosc_atesto_contra_relatorio — controles com trechos literais (NATA doc 23; Bem Viver docs 102 × 104)."""
from compliance_agent.padroes.mrosc_atesto_contra_relatorio import (_processo, atesto_pleno, avaliar_documento,
                                                                     negacao_citada, quadro_sem_conclusao)

NATA_23 = ("visto que a definição das localidades necessita atender às demandas já mapeadas pela Secretaria em "
           "conformidade com as políticas públicas instituídas, contudo, os polos ainda não foram efetivamente "
           "implantados. Neste período ... 3. CONCLUSÃO Do acima exposto, ATESTAMOS a execução INTEGRAL e "
           "SATISFATÓRIA da etapa do Termo de Colaboração referente à competência da segunda parcela")

BEMVIVER_102 = ("A OSC parceira desenvolveu as atividades realizadas atendendo o cumprimento das metas, considerando o "
                "impacto do benefício social obtido")
BEMVIVER_104 = ("FASE ETAPAS STATUS IMPLANTAÇÃO Etapa: Definição dos Polos Iniciada – Em andamento Etapa: Aquisições de "
                "Serviços e Profissionais Iniciada – Em andamento Etapa: Aquisições de Materiais Iniciada – Em andamento "
                "... A etapa de contratação será concluída concomitante a estruturação de todos os Polos.")


def test_positivo_mesmo_documento():
    r = avaliar_documento(NATA_23)
    assert r and "atestamos a execucao integral" in r["atesto"] and "nao foram efetivamente implantad" in r["nega"]


def test_positivo_cruzado_atesto_e_quadro_sem_conclusao():
    assert atesto_pleno(BEMVIVER_102)
    assert quadro_sem_conclusao(BEMVIVER_104)


def test_negativo_atesto_parcial():
    t = NATA_23.replace("ATESTAMOS a execução INTEGRAL e SATISFATÓRIA", "ATESTAMOS parcialmente a execução INTEGRAL e SATISFATÓRIA")
    assert avaliar_documento(t) is None


def test_negativo_atesto_sem_negacao():
    t = "Os polos foram implantados. ATESTAMOS a execução INTEGRAL e SATISFATÓRIA da etapa."
    assert avaliar_documento(t) is None


def test_negativo_quadro_com_etapa_concluida():
    t = "Etapa: Definição dos Polos Concluída Etapa: Capacitação Iniciada – Em andamento Etapa: Divulgação Em andamento"
    assert quadro_sem_conclusao(t) is None


def test_negativo_nao_cumpriu_integralmente_e_constatacao_nao_atesto():
    # INTAS SEI-310003/000389/2025 doc 82 (FP de 19/11): constatação do descumprimento, não atesto.
    t = ("a organização da sociedade civil parceira não cumpriu integralmente as metas I e II, deixando de realizar "
         "parcela substancial das ações. Parte significativa das atividades previstas não foi realizada conforme o "
         "cronograma estabelecido, assim como não houve a entrega dos produtos")
    assert avaliar_documento(t) is None


# ECOS × SEDSODH, SEI-310001/002247/2025 (27/12/2026): a gestora cita pelo número o relatório que nega a implantação.
ECOS_GESTORA = ("relatório da Comissão de Monitoramento (id. 141048339) atestou o comprometimento dos serviços. 11. Portanto, "
                "a referida Instituição ter apresentado, de maneira satisfatória, o que foi proposto no Plano de Trabalho "
                "inicial, cumprindo todas as metas e etapas previstas, APROVO o repasse da parcela de abril de 2026")
ECOS_MONITORAMENTO = ("A implementação das duas Residências Inclusivas estava inicialmente prevista para os dias 09/06/2026 e "
                      "30/06/2026. Contudo, não foi possível cumprir o cronograma estabelecido, em razão das dificuldades de "
                      "articulação com o Município")
CAMPO_MONITORAMENTO = ("As duas Residências Inclusivas foram implementadas pela OSC CAMPO em 17/07/2026, ocasião em que foi "
                       "realizada a transferência de 19 (dezenove) residentes para as novas unidades.")


def _rodar(monkeypatch, tmp_path, docs):
    from compliance_agent.padroes import mrosc_atesto_contra_relatorio as M
    monkeypatch.setattr(M, "eh_parceria", lambda man: True)
    monkeypatch.setattr(M.C, "ler", lambda pasta, man, d, teto=None: d["texto"])
    pasta = tmp_path / "310001_002247_2025"
    pasta.mkdir()
    return _processo(pasta, {"docs": docs}, docs)[0]


def test_positivo_gestora_cita_o_relatorio_que_nega(monkeypatch, tmp_path):
    achados = _rodar(monkeypatch, tmp_path, [
        {"i": 3, "titulo": "Relatório de Monitoramento (141048339)", "texto": ECOS_MONITORAMENTO},
        {"i": 60, "titulo": "Relatório de Gestor (141692183)", "texto": ECOS_GESTORA}])
    assert len(achados) == 1 and achados[0]["grau"] == "forte"
    assert "141692183" in achados[0]["prova"] and "141048339" in achados[0]["prova"]


def test_negativo_relatorio_citado_confirma_a_implantacao(monkeypatch, tmp_path):
    assert _rodar(monkeypatch, tmp_path, [
        {"i": 3, "titulo": "Relatório de Monitoramento (141048339)", "texto": CAMPO_MONITORAMENTO},
        {"i": 60, "titulo": "Relatório de Gestor (141692183)", "texto": ECOS_GESTORA}]) == []


def test_negativo_relatorio_que_nega_mas_nao_foi_citado(monkeypatch, tmp_path):
    assert _rodar(monkeypatch, tmp_path, [
        {"i": 3, "titulo": "Relatório de Monitoramento (99999999)", "texto": ECOS_MONITORAMENTO},
        {"i": 60, "titulo": "Relatório de Gestor (141692183)", "texto": ECOS_GESTORA}]) == []


def test_negacao_citada_so_do_objeto():
    assert negacao_citada(ECOS_MONITORAMENTO)
    assert negacao_citada("Há algumas manutenções necessárias, não foi possível contato com o fornecedor") is None
