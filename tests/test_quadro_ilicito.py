"""23/12/2026 — quadro de provas: liga o achado grave à hipótese legal sem nunca dar intenção, dano ou autoria por provados."""
import pytest

from compliance_agent import quadro_ilicito as Q
from compliance_agent.knowledge.catalogo_vicios import obter
from compliance_agent.knowledge.tipicidade import PROVAS


def _a(p, ponto, desc="Serviço prestado sem contrato.", grau=2, **k):
    return {"processo": p, "pago": 1000.0, "modelo": "m", "ponto": ponto, "grau": grau, "descricao": desc, "fundamento": "Lei X, art. 1",
            "forca_prova": "direta", "consequencia": "determinacao", "estado": "VERIFICADO", "doc_id": "sei:1", "pagina": 1, **k}


def _mundo(extra, n=200):
    lidos = {f"O{i}" for i in range(n)} | {a["processo"] for a in extra}
    cred = {p: {"cnpj": f"{i:014d}", "nome": f"F{i}", "pago": 1000.0} for i, p in enumerate(sorted(lidos))}
    return cred, lidos


def _els(item, regime):
    return {e["elemento"]: e["estado"] for h in item["hipoteses"] if h["regime"] == regime for e in h["elementos"]}


def test_fato_isolado_nao_tem_sinal_de_intencao_nem_de_dano():
    xs = [_a("P1", "O4", "Serviço indenizado sem contrato.")]
    cred, lidos = _mundo(xs)
    (x,) = Q.montar(xs, cred, {}, lidos)["itens"]
    e = _els(x, "improbidade_dano")
    assert e == {"conduta": "NOS_AUTOS", "dano": "FALTA", "nexo": "FALTA", "dolo": "FALTA"}
    assert not x["sabia"] and x["risco"] is None


def test_nada_alem_de_conduta_e_norma_sai_como_provado():
    xs = [_a(f"P{i}", "O4", "A sindicância confirmou serviço sem contrato.", consequencia="debito", valor_em_risco=50.0) for i in range(5)]
    cred, lidos = _mundo(xs)
    r = Q.montar(xs, cred, {f"P{i}": "ORGAO A" for i in range(5)}, lidos)
    provados = {e["elemento"] for x in r["itens"] for h in x["hipoteses"] for e in h["elementos"] if e["estado"] == "NOS_AUTOS"}
    assert provados == {"conduta", "norma"}
    assert all(_els(x, "improbidade_dano")["dolo"] == "SINAL" and x["sabia"] for x in r["itens"])
    assert [(p["orgao"], p["processos"], p["graves"]) for p in r["padroes"]] == [("ORGAO A", 5, 5)]


def test_rebaixado_na_conferencia_sai_marcado_no_fim_e_fora_dos_graves():
    xs = [_a(f"P{i}", "O4", "A sindicância confirmou serviço sem contrato.") for i in range(5)]
    cred, lidos = _mundo(xs)
    r = Q.montar(xs, cred, {f"P{i}": "ORGAO A" for i in range(5)}, lidos, vereditos={"P0": ("diverge", "a nota é de outro contrato"), "P1": ("confirma", "ok")})
    assert (r["itens"][-1]["processo"], r["itens"][-1]["veredito"], r["itens"][-1]["veredito_motivo"]) == ("P0", "diverge", "a nota é de outro contrato")
    assert r["rebaixados"] == 1 and r["processos"] == 5 and r["padroes"][0]["graves"] == 4
    t = Q.em_texto({**r, "ressalva": ""})
    assert "4 processos com achado grave" in t and "1 rebaixado" in t


def test_guia_de_tributo_e_concessionaria_nao_entram_na_repeticao_de_servico_sem_contrato():
    xs = [_a(f"P{i}", "O4") for i in range(6)]
    cred, lidos = _mundo(xs)
    orgs = {f"P{i}": "ORGAO A" for i in range(6)}
    del cred["P0"]
    cred["P1"]["nome"] = "LIGHT SERVICOS DE ELETRICIDADE S A"
    cred["P2"]["pago"] = 10.0                      # quase tudo foi ao Fisco
    (p,) = Q.montar(xs, cred, orgs, lidos)["padroes"]
    assert p["processos"] == 3 and p["pago"] == 3000.0 and not {"P0", "P1", "P2"} & set(p["lista"])


def test_repeticao_que_todo_orgao_tem_nao_e_sinal():
    xs = [_a(f"O{i}", "O4", grau=1) for i in range(0, 200, 2)] + [_a(f"P{i}", "O4") for i in range(4)]
    cred, lidos = _mundo(xs)
    r = Q.montar(xs, cred, {f"P{i}": "ORGAO A" for i in range(4)} | {f"O{i}": "B" if i < 100 else "C" for i in range(200)}, lidos)
    assert r["padroes"] == [] and all(_els(x, "improbidade_dano")["dolo"] == "FALTA" for x in r["itens"])


def test_risco_e_o_maior_valor_e_nao_a_soma_e_valor_ausente_nao_vira_dano():
    xs = [_a("P1", "O6", consequencia="debito", valor_em_risco=v, discriminante="ver a NF") for v in (100.0, 100.0, 40.0)] \
        + [_a("P2", "X5", consequencia="glosa", valor_em_risco=None)] + [_a("P3", "O6", consequencia="determinacao", valor_em_risco=900.0)]
    cred, lidos = _mundo(xs)
    r = {x["processo"]: x for x in Q.montar(xs, cred, {}, lidos)["itens"]}
    assert r["P1"]["risco"] == 100.0 and r["P1"]["tira_duvida"] == ["ver a NF"] and _els(r["P1"], "ressarcimento_empresa")["dano"] == "SINAL"
    assert r["P2"]["risco"] is None and _els(r["P2"], "ressarcimento_empresa")["dano"] == "FALTA"
    assert r["P3"]["risco"] is None and _els(r["P3"], "ressarcimento_empresa")["dano"] == "FALTA"


def test_concessionaria_nao_ganha_hipotese_de_favorecimento_e_vai_ao_fim():
    xs = [_a("P1", "O4"), _a("P2", "O4")]
    cred, lidos = _mundo(xs)
    cred["P1"]["nome"] = "RIO+ SANEAMENTO BL3 S.A"
    r = Q.montar(xs, cred, {}, lidos)["itens"]
    assert [x["processo"] for x in r] == ["P2", "P1"] and {h["regime"] for h in r[1]["hipoteses"]} == {"controle_externo"}


def test_grau_1_e_ordem_de_fases_com_contrato_ficam_fora():
    xs = [_a("P1", "O4", grau=1), _a("P2", "C3", "O parecer é posterior à assinatura."), _a("P3", "C3", "Serviço prestado sem contrato.")]
    cred, lidos = _mundo(xs)
    r = Q.montar(xs, cred, {}, lidos)
    assert [x["processo"] for x in r["itens"]] == ["P3"] and r["sem_hipotese"] == 1


@pytest.mark.parametrize("ponto,desc,vicio", [
    ("O4", "Reconheceu multa e juros por recolher com atraso o INSS retido.", "execucao_financeira_anomala"),
    ("O4", "Dívida reconhecida via TAC, com multa, sem cobertura contratual.", "pagamento_fora_contrato_tac"),
    ("O4", "Multa e juros por mora própria são despesa sem cobertura contratual.", "execucao_financeira_anomala"),
    ("C8", "A Nota de Empenho traz no campo Contrato 'SEM CONTRATO' e vincula à ata.", None),
    ("O4", "Pago por TAC, com registro 'SEM CONTRATO' na NE.", "pagamento_fora_contrato_tac"),
    ("J1", "A UERJ invocou o regime de bolsa e o Judiciário declarou nulo o vínculo.", None),
    ("J1", "O serviço vem sendo mantido por TAC.", "pagamento_fora_contrato_tac"),
    ("J1", "A inexigibilidade não prova a exclusividade.", "contratacao_direta_indevida"),
    ("C8", "A fatura cobra alimentos em contrato de viagens.", None), ("C3", "O parecer é posterior à assinatura.", None),
    ("C5", "O catálogo oferta processador abaixo do especificado.", None), ("C5", "O TR escolhe o fornecedor por preferência.", "especificacao_dirigida"),
    ("P2", "ICMS sobre demanda não utilizada.", None), ("O2", "Empenho posterior ao serviço.", None)])
def test_o_texto_decide_o_vicio(ponto, desc, vicio):
    assert Q.vicio_do(_a("P", ponto, desc)) == vicio


@pytest.mark.parametrize("frase,sim", [
    ("O ofício garante de antemão o pagamento por indenização.", True), ("A Assessoria de Contabilidade constatou juros e sugeriu prosseguir.", True),
    ("A sindicância confirmou a prestação sem cobertura.", True), ("O empenho é posterior ao serviço.", False),
    ("Não há parecer nos autos.", False), ("A contabilidade certificou a regularidade da liquidação.", False)])
def test_sinal_de_que_ja_se_sabia(frase, sim):
    assert bool(Q._frase(Q._RX_SABIA, "Fato anterior. " + frase)) is sim


def test_filtro_texto_e_vocabulario():
    xs = [_a("080002/000001/2026", "O4"), _a("080002/000002/2026", "J1")]
    cred, lidos = _mundo(xs)
    r = {**Q.montar(xs, cred, {}, lidos), "ressalva": Q.RESSALVA}
    so = Q.filtrar(r, processo="SEI-080002/000001/2026")
    assert so["processos"] == 1 and "080002/000001/2026" in Q.em_texto(so) and Q.RESSALVA in Q.em_texto(so)
    assert "não prova regularidade" in Q.em_texto(Q.filtrar(r, cnpj="99999999000199"))
    with pytest.raises(ValueError):
        Q.filtrar(r, cnpj="12")
    assert set(Q.ROTULO) == set(PROVAS) and all(obter(v) for v in Q.NOME)


def test_cache_do_quadro_cai_quando_o_codigo_muda():
    """23/12/2026: a tela nova pediu `cadeias` e recebeu por 30 min o resultado gravado pelo código anterior."""
    from pathlib import Path

    from rotas import investigacao as I
    base = Path(I.__file__).resolve().parents[1] / "compliance_agent"
    for chave, modulo in (("pericia_ilicitos:v3", "tac_pago"), ("pericia_ilicitos:v3", "quadro_ilicito"), ("pericia_reincidencia:v2", "reincidencia")):
        assert I._codigo_mudou_em(chave) >= (base / f"{modulo}.py").stat().st_mtime
    assert I._codigo_mudou_em("outra:v1") == 0.0


def test_culpa_grave_do_agente_so_com_documento_que_mostra_que_ja_se_sabia():
    xs = [_a(f"P{i}", "O6", "Preço acima do de mercado.", consequencia="debito", valor_em_risco=50.0) for i in range(5)] \
        + [_a("S1", "O6", "O parecer jurídico alertou para o preço e o pagamento seguiu.", consequencia="debito", valor_em_risco=50.0)] \
        + [_a("S2", "O6", "A contabilidade constatou juros e multa no pagamento.", consequencia="debito", valor_em_risco=50.0)]
    cred, lidos = _mundo(xs)
    r = {x["processo"]: x for x in Q.montar(xs, cred, {f"P{i}": "ORGAO A" for i in range(5)}, lidos)["itens"]}
    assert _els(r["S2"], "ressarcimento_agente")["culpa_grave"] == "FALTA"       # apurar no próprio ato não é aviso prévio
    assert _els(r["P1"], "ressarcimento_agente")["culpa_grave"] == "FALTA" and _els(r["P1"], "improbidade_dano")["dolo"] == "SINAL"
    assert _els(r["S1"], "ressarcimento_agente")["culpa_grave"] == "SINAL"
    assert _els(r["S1"], "ressarcimento_empresa")["recebimento"] == "SINAL"
