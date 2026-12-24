# -*- coding: utf-8 -*-
"""Defeitos medidos em 20/11/2026 no verificador de menções (certeza.db de produção, só leitura):

  · 4 das 4 divergências abertas em `cerebro_registro` eram memórias DATADAS ("medido em 18/11/2026 … R$ X") cujo
    valor era o do registro naquela data — histórico correto acusado como "valor superado";
  · divergência do índice vista UMA vez (19/11 15:30) seguia aberta: com 34 valores superados e teto de 12 buscas
    por ciclo, a superfície `cerebro_indice` nunca era dada por lida — nada curava, e as mesmas 12 eram conferidas;
  · a nota diária da automelhoria transcreve o alarme ("… diz R$ X, vigente R$ …") e o índice a devolvia como
    divergência nova: o alarme se realimentava (a superfície `vault` ignora essa pasta; a do índice não ignorava).

Cada um com controle positivo e negativo. Sem rede, sem tocar em data/."""
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from compliance_agent.certeza import citacoes, config, fatos

FATO = "pericia_contabil:estado:pago_acima_do_contratado_valor"
BRT = timezone(timedelta(hours=-3))


def _em(dia, mes, hora=12):
    return datetime(2026, mes, dia, hora, tzinfo=BRT).timestamp()


@pytest.fixture()
def cz(tmp_path, monkeypatch):
    monkeypatch.setenv("JFN_CERTEZA_DIR", str(tmp_path / "certeza"))
    for k in ("SINCRONIZAR", "CEREBRO", "GATILHOS", "KILL"):
        monkeypatch.delenv(f"JFN_CERTEZA_{k}", raising=False)
    con = fatos.conectar()
    yield con
    con.close()


def _registrar(cz, valor, quando, fid=FATO, superados=()):
    vig = fatos.vigente(cz, fid)
    r = fatos.registrar(cz, {"fato_id": fid, "valor": valor, "unidade": "BRL", "estado": "VERIFICADO", "nivel_prova": 2,
                             "fonte": "perícia contábil", "consulta": "data/pericia_contabil.json › excesso",
                             "data_ref": "2026-11-18T19:00:00", "hash_fonte": str(valor), "produtor": "teste",
                             "rotulo": "Pago acima do contratado", "meta": {"superados": list(superados)}},
                        vig["hash_versao"] if vig else None, agora=quando)
    assert r["status"] in ("novo", "atualizado"), r


@pytest.fixture()
def tres_versoes(cz):
    """18/11 19h → 21.824.089,12 · 19/11 15h → 21.821.329,12 · 19/11 16h → 21.817.629,12 (como na produção)."""
    _registrar(cz, 21824089.12, _em(18, 11, 19))
    _registrar(cz, 21821329.12, _em(19, 11, 15))
    _registrar(cz, 21817629.12, _em(19, 11, 16))
    return cz


def _registro(tmp_path, linhas):
    db = tmp_path / "propagacao.db"
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE cerebro(chave TEXT PRIMARY KEY, conteudo TEXT)")
    con.executemany("INSERT INTO cerebro VALUES (?,?)", linhas)
    con.commit()
    con.close()
    return db


def _varrer_registro(cz, tmp_path, linhas):
    return citacoes.varrer(cz, {"cerebro": {"registro": True}}, prop_db=_registro(tmp_path, linhas))["divergencias"]


# ════════════════════ memória datada: histórico correto não é alarme ════════════════════

def test_memoria_datada_com_o_valor_que_valia_na_data_nao_e_acusada(tres_versoes, tmp_path):
    d = _varrer_registro(tres_versoes, tmp_path, [
        ("jfn:medicao", "JFN — medido em 18/11/2026: o que passa do valor contratado é R$ 21.824.089,12."),
        # data anterior ao registro existir (o commit é de 17/11): vale a primeira versão conhecida
        ("commit:ba010ffc", "JFN — correção em 17/11/2026 (ba010ffc): o excesso global é R$ 21.824.089,12 (JSON de 17/11 13:57)."),
        ("jfn:iso", "Rodada de 2026-11-19: excesso global de R$ 21.821.329,12 às 15h; depois caiu."),
    ])
    assert d == []


def test_controle_positivo_memoria_sem_data_ou_com_data_que_nao_sustenta_o_valor_e_acusada(tres_versoes, tmp_path):
    d = _varrer_registro(tres_versoes, tmp_path, [
        ("derivado:pericia", "Perícia contábil — pago acima do contratado = R$ 21.824.089,12."),               # sem data
        ("jfn:depois", "JFN — conferido em 20/11/2026: pago acima do contratado R$ 21.824.089,12."),           # já havia o vigente
        ("jfn:errado", "JFN — medido em 18/11/2026: pago acima do contratado R$ 21.821.329,12."),              # não valia em 18/11
    ])
    assert sorted((x["local"], x["encontrado"]) for x in d) == [
        ("memória derivado:pericia", "R$ 21.824.089,12"), ("memória jfn:depois", "R$ 21.824.089,12"),
        ("memória jfn:errado", "R$ 21.821.329,12")]
    assert {x["esperado"] for x in d} == {"R$ 21.817.629,12"}


def test_memoria_datada_que_narra_a_correcao_cita_o_anterior_e_o_que_valia_na_data(cz, tmp_path):
    """A memória #471 real: em 18/11 a nota foi corrigida para 2.437.189,45 e o índice ainda servia 2.270.009,39
    (valor de antes do registro existir — `superados` do mapa). Hoje vigora 2.560.162,04."""
    fid = "iss_nao_retido:00801512000157:180100:valor"
    _registrar(cz, 2437189.45, _em(18, 11, 19), fid, superados=[2270009.39])
    _registrar(cz, 2560162.04, _em(19, 11, 18), fid, superados=[2270009.39])
    txt = ("JFN — em 18/11/2026 a nota do caso foi corrigida às 18:40 (ISS não retido: R$ 2.437.189,45) e a busca "
           "ainda devolvia o valor anterior, R$ 2.270.009,39.")
    assert _varrer_registro(cz, tmp_path, [("jfn:cerebro:indice-defasado", txt)]) == []
    # controle: o mesmo valor pré-registro, sem o que valia na data ao lado → acusado
    d = _varrer_registro(cz, tmp_path, [("jfn:x", "Em 19/11/2026 o ISS não retido era R$ 2.270.009,39.")])
    assert [(x["encontrado"], x["esperado"]) for x in d] == [("R$ 2.270.009,39", "R$ 2.560.162,04")]


def test_nota_viva_do_vault_continua_estrita_mesmo_datada(tres_versoes, tmp_path):
    """Nota é documento vivo (o leitor toma o número por atual): data no parágrafo não a isenta — lá o histórico se
    marca com `<!--fato-historico-->`. Só o registro de memórias (imutável, só-acréscimo) lê a data do texto."""
    pasta = tmp_path / "vault"
    pasta.mkdir()
    (pasta / "caso.md").write_text("Medição de 18/11/2026: R$ 21.824.089,12 acima do contratado.\n", encoding="utf-8")
    v = citacoes.varrer(tres_versoes, {"vault": {"pasta": str(pasta), "glob": "*.md"}})
    assert [x["encontrado"] for x in v["divergencias"]] == ["R$ 21.824.089,12"]


# ════════════════════ índice do cérebro: cura por busca feita, rodízio e pasta ignorada ════════════════════

def _muitos_superados(cz, n=5):
    """n fatos, cada um com um valor superado — mais do que o teto de buscas do ciclo."""
    for i in range(n):
        _registrar(cz, 1000000.11 + i, _em(18, 11, 10), f"teste:f{i}:valor")
        _registrar(cz, 2000000.22 + i, _em(19, 11, 10), f"teste:f{i}:valor")


def _velho(q, k):
    return [{"source": "vault", "path": "jfn/x.md", "heading": "", "snippet": f"total R$ {q} no mês"}]


def test_divergencia_do_indice_cura_quando_a_busca_daquele_valor_volta_limpa_mesmo_sem_ler_tudo(cz, monkeypatch):
    monkeypatch.setattr(config, "TETO_BUSCAS_CEREBRO", 2)
    _muitos_superados(cz)
    sup = {"cerebro": {"busca": True}}
    v = citacoes.varrer(cz, sup, buscar=_velho, agora=1000.0)
    assert len(v["divergencias"]) == 2 and "cerebro_indice" not in v["superficies_lidas"]
    assert citacoes.conciliar(cz, v["divergencias"], v["conferidas"], 1000.0)["abertas"] == 2
    # o índice foi reindexado: as MESMAS buscas voltam limpas → curadas, embora o teto não deixe ler a superfície inteira
    pedidas = []
    for ciclo in range(1, 4):                                   # 5 valores, 2 por ciclo: em 3 ciclos todos foram vistos
        v = citacoes.varrer(cz, sup, buscar=lambda q, k: pedidas.append(q) or [], agora=1000.0 + ciclo)
        r = citacoes.conciliar(cz, v["divergencias"], v["conferidas"], 1000.0 + ciclo)
    assert r["abertas"] == 0
    assert len(set(pedidas)) == 5, "rodízio: o teto por ciclo não pode conferir sempre os mesmos valores"


def test_controle_busca_que_nao_respondeu_nao_cura_a_divergencia_do_indice(cz, monkeypatch):
    monkeypatch.setattr(config, "TETO_BUSCAS_CEREBRO", 2)
    _muitos_superados(cz)
    sup = {"cerebro": {"busca": True}}
    v = citacoes.varrer(cz, sup, buscar=_velho, agora=1000.0)
    citacoes.conciliar(cz, v["divergencias"], v["conferidas"], 1000.0)

    def fora(q, k):
        raise OSError("cérebro fora do ar")
    for ciclo in range(1, 4):
        v = citacoes.varrer(cz, sup, buscar=fora, agora=1000.0 + ciclo)
        r = citacoes.conciliar(cz, v["divergencias"], v["conferidas"], 1000.0 + ciclo)
    assert r["abertas"] == 2 and v["indisponiveis"]


def test_divergencia_aberta_do_indice_e_rebuscada_no_ciclo_seguinte_antes_do_rodizio(cz, monkeypatch):
    """Produção 29/11/2026: 354 valores superados, 12 buscas por ciclo — a volta do rodízio leva ~6 dias. A nota já
    corrigida (e o índice já reindexado) seguia acusada por dias, porque a unidade aberta só voltava na sua vez."""
    monkeypatch.setattr(config, "TETO_BUSCAS_CEREBRO", 2)
    _muitos_superados(cz)
    sup = {"cerebro": {"busca": True}}
    so_f4 = lambda q, k: _velho(q, k) if q.startswith("1.000.004") else []   # noqa: E731
    for ciclo in range(3):                                      # 3 ciclos: todos os 5 valores conferidos uma vez
        v = citacoes.varrer(cz, sup, buscar=so_f4, agora=1000.0 + ciclo)
        citacoes.conciliar(cz, v["divergencias"], v["conferidas"], 1000.0 + ciclo)
    assert [d["fato_id"] for d in citacoes.abertas(cz)] == ["teste:f4:valor"]
    pedidas = []
    v = citacoes.varrer(cz, sup, buscar=lambda q, k: pedidas.append(q) or [], agora=1010.0)
    assert "1.000.004,11" in pedidas, "a unidade aberta tem de ser rebuscada já, não na próxima volta do rodízio"
    assert citacoes.conciliar(cz, v["divergencias"], v["conferidas"], 1010.0)["abertas"] == 0


def _abrir_no_indice(cz, fid, antes, depois):
    _registrar(cz, antes, _em(18, 11, 10), fid)
    _registrar(cz, depois, _em(19, 11, 10), fid)
    v = citacoes.varrer(cz, {"cerebro": {"busca": True}}, buscar=_velho, agora=1000.0)
    citacoes.conciliar(cz, v["divergencias"], v["conferidas"], 1000.0)
    assert (fid, fatos.formatar(antes, "BRL")) in {(d["fato_id"], d["encontrado"]) for d in citacoes.abertas(cz)}


def _ciclo_com_teto_curto(cz, monkeypatch, buscar):
    """Mais valores superados do que o teto: a superfície do índice nunca é lida inteira (como na produção)."""
    monkeypatch.setattr(config, "TETO_BUSCAS_CEREBRO", 2)
    _muitos_superados(cz)
    v = citacoes.varrer(cz, {"cerebro": {"busca": True}}, buscar=buscar, agora=2000.0)
    assert "cerebro_indice" not in v["superficies_lidas"]
    citacoes.conciliar(cz, v["divergencias"], v["conferidas"], 2000.0)
    return {(d["fato_id"], d["encontrado"]) for d in citacoes.abertas(cz)}


def test_divergencia_do_indice_cura_quando_o_registro_nao_tem_mais_o_valor_por_superado(cz, monkeypatch):
    """Produção 24/12/2026: `p1.n1` deixou de acusar em 22/12 (responde o `valor_ob`) e saiu da fila de buscas; a
    divergência já aberta nunca mais era rebuscada, logo nunca curava. Idem o valor que VOLTOU a ser o vigente."""
    item = "dossie_couto:brl:ach.D05-240200-64003606000163"
    _abrir_no_indice(cz, f"{item}.p1.n1:valor", 5283132.02, 6635567.34)
    _abrir_no_indice(cz, "teste:voltou:valor", 498981.81, 1758199.52)
    _registrar(cz, 36487599.38, _em(20, 11), f"{item}.valor_ob:valor")          # o item passa a ter quem responda
    _registrar(cz, 498981.81, _em(20, 11), "teste:voltou:valor")                # A → B → A
    abertas = _ciclo_com_teto_curto(cz, monkeypatch, lambda q, k: [])
    assert not {f for f, _ in abertas} & {f"{item}.p1.n1:valor", "teste:voltou:valor"}


def test_controle_divergencia_do_indice_ainda_superada_ou_de_fato_indisponivel_nao_cura(cz, monkeypatch):
    """Só o registro que diz «não é mais superado» cura: valor ainda superado depende da busca; fato sem valor
    (INDISPONÍVEL) não prova nada."""
    _abrir_no_indice(cz, "teste:segue:valor", 3000000.33, 4000000.44)
    _abrir_no_indice(cz, "teste:sumiu:valor", 5000000.55, 6000000.66)
    vigentes = fatos.vigentes
    monkeypatch.setattr(fatos, "vigentes", lambda con: [
        {**f, "valor": None} if f["fato_id"] == "teste:sumiu:valor" else f for f in vigentes(con)])
    abertas = _ciclo_com_teto_curto(cz, monkeypatch, _velho)
    assert {("teste:segue:valor", "R$ 3.000.000,33"), ("teste:sumiu:valor", "R$ 5.000.000,55")} <= abertas


def test_indice_respeita_a_pasta_ignorada_do_vault_o_alarme_nao_se_realimenta(tres_versoes):
    sup = {"vault": {"pasta": "/nao/existe", "ignorar": ["aprendizados/automelhoria"]}, "cerebro": {"busca": True}}
    eco = [{"source": "vault", "path": "aprendizados/automelhoria/2026-11-20.md", "heading": "",
            "snippet": "cerebro_indice: jfn/sinais-criticos.md diz R$ 21.824.089,12, vigente R$"}]
    assert citacoes.varrer(tres_versoes, sup, buscar=lambda q, k: eco)["divergencias"] == []
    nota = [{**eco[0], "path": "jfn/sinais-criticos.md"}]                                   # controle positivo
    d = citacoes.varrer(tres_versoes, sup, buscar=lambda q, k: nota)["divergencias"]
    assert d and {x["tipo"] for x in d} == {"indice_do_cerebro_serve_valor_superado"}


def test_fato_que_a_fonte_nao_produz_mais_nao_acusa_mencao(tres_versoes):
    """16/12/2026: fatos posicionais aposentados (a fonte não os emite mais) seguiam «vigentes» e o histórico deles
    acusava menção ao valor de outro contrato."""
    cz = tres_versoes
    no = fatos.vigente(cz, FATO)["no"]
    texto = "O excesso foi de R$ 21.824.089,12 no total."
    assert citacoes.mencoes(texto, citacoes.alvos(cz))                   # controle: reconfirmado = vigente, acusa
    cz.execute("INSERT OR REPLACE INTO extracao VALUES (?,?,?,?,NULL)", (no, "0", _em(19, 11, 16) + 86400, 1))
    assert citacoes.alvos(cz) == [] and citacoes.mencoes(texto, citacoes.alvos(cz)) == []


# ════════════════════ 22/12/2026: ruído do verificador na fila (78 «divergências» de menção) ════════════════════

def test_numero_por_posicao_no_texto_do_achado_nao_acusa_quem_acusa_e_o_valor_ob(cz):
    """Produção 21/12: `p4.n1` («1º número citado no texto») foi de 94.194,84 para 235.487,10 porque o texto passou a
    citar outra OB — e a peça que cita o Termo 005/2026 (94.194,84, certo) era acusada. E a mesma menção ao total
    saía até 5 vezes (titulo.n1, inoc.n1, inoc.n4, p4.n2 e valor_ob)."""
    item = "dossie_couto:brl:ach.D14-00700484000181-2023-11-29"
    for campo, antes, depois in (("p4.n1", 94194.84, 235487.10), ("prova2", 47097.42, 94194.84),
                                 ("titulo.n1", 235487.10, 376779.36), ("valor_ob", 235487.10, 376779.36)):
        _registrar(cz, antes, _em(22, 11), f"{item}.{campo}:valor")
        _registrar(cz, depois, _em(9, 12), f"{item}.{campo}:valor")
    alv = citacoes.alvos(cz)
    assert citacoes.mencoes("| 005/2026 | abril e maio de 2026 | 94.194,84 |", alv) == []
    m = citacoes.mencoes("As cinco ordens somam R$ 235.487,10.", alv)          # controle positivo: acusado, uma vez só
    assert [(x["fato_id"], x["esperado"]) for x in m] == [(f"{item}.valor_ob:valor", "R$ 376.779,36")]


def test_numero_por_posicao_sem_valor_ob_no_item_continua_acusando(cz):
    """Critério agregado e item fora dos portões só têm o número do texto: calar o fato perderia a divergência."""
    fid = "dossie_couto:brl:regua.D17.n1:valor"
    _registrar(cz, 74156241.73, _em(22, 11), fid)
    _registrar(cz, 230395560.87, _em(9, 12), fid)
    assert [x["fato_id"] for x in citacoes.mencoes("Total de R$ 74.156.241,73.", citacoes.alvos(cz))] == [fid]


def test_contagem_em_tabela_exige_fornecedor_e_assunto_na_mesma_linha():
    """Nota gerada `automelhoria-licoes`: «1 processos» na linha da pesquisa de preços, ISS e o fornecedor em outras
    linhas da mesma tabela → acusava o fato do ISS de quem a linha não cita."""
    alvo = [{"fato_id": "iss_nao_retido:1:166100:processos", "unidade": "contagem", "vigente": 2.0, "superados": [1.0],
             "versoes": [], "pre_registro": [], "medida": "processos", "apelidos": ["ALFA"], "termos": ["ISS"]}]
    cab = "| Regra | Origem |\n|---|---|\n"
    assert citacoes.mencoes(cab + "| ISS retido | ALFA |\n| pesquisa de preços | 1 processos na fonte |\n", alvo) == []
    m = citacoes.mencoes(cab + "| ISS retido, ALFA | 1 processos |\n", alvo)     # controle positivo: tudo na linha
    assert [(x["linha"], x["encontrado"]) for x in m] == [(3, "1")]
    assert citacoes.mencoes("ISS não retido da ALFA: em 1\nprocessos.\n", alvo)   # prosa segue por parágrafo
