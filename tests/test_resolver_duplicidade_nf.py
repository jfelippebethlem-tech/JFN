# -*- coding: utf-8 -*-
"""Resolver de duplicidade por NOTA FISCAL (NÃO REINVENTAR #4: só a NF fecha a duplicidade de contrato contínuo).

Medido em 11/11/2026: dos 300 pares 🟡 da perícia, 299 tinham T07-DUPLICIDADE-COMP = INDICIO, com 4.865
competências dobradas, 62.151 OBs envolvidas e 26.354 processos SEI distintos — só 696 deles com texto local.
O T07 parava em INDICIO para sempre porque ninguém lia a NF. Aqui: regra determinística primeiro (mesma NF
em 2 processos → CONFIRMADO; NFs e meses distintos → AFASTADO; sem texto → fila de captura), juízo LLM grátis
só onde a regra não decide, e o T07 da perícia LÊ o resultado.
"""
import json
import sqlite3

import pytest

from compliance_agent import auditoria_contrato as ac
from compliance_agent import pericia_sweep as ps
from tools import resolver_duplicidade_nf as R

CNPJ = "13944767000110"
CNPJ_FMT = "13.944.767/0001-10"


def _nf(numero, mes="MARÇO/2026", valor="4.497,00", extra=""):
    return (f"DANFSe v1.0\nDocumento Auxiliar da NFS-e\nNúmero da NFS-e\n{numero}\nCompetência da NFS-e\n01/06/2026\n"
            f"EMITENTE DA NFS-e\nPrestador do Serviço\nCNPJ / CPF / NIF\n{CNPJ_FMT}\n"
            f"Descrição do Serviço\nPrestação de Serviços de Limpeza. Competência {mes} – Posto SEFAZ {extra}\n"
            f"Valor do Serviço\nR$ {valor}\nValor Líquido da NFS-e\nR$ {valor}\n")


def _arquivar(raiz, tag, docs):
    """Monta data/sei_arquivo/<tag>/ no formato do sei_arquivar (manifest + texto/*.txt)."""
    d = raiz / tag
    (d / "texto").mkdir(parents=True)
    man = {"processo": tag.replace("_", "/"), "docs": []}
    for i, (titulo, tipo, texto) in enumerate(docs):
        nome = f"texto/{i:03d}_doc.txt"
        (d / nome).write_text(texto, encoding="utf-8")
        man["docs"].append({"i": str(i), "titulo": titulo, "tipo": tipo, "fase": "", "texto": nome})
    (d / "manifest.json").write_text(json.dumps(man), encoding="utf-8")


def _ob(n, comp, valor, proc, re_=None, status="Contabilizado", data=None):
    mm, aaaa = comp.split("/")
    return {"numero_ob": n, "status": status, "nl": "NL" + n, "re": re_ or ("RE" + n), "pd": "PD" + n,
            "valor": valor, "competencia": comp, "data_emissao": data or f"10/{mm}/{aaaa}", "processo": proc}


# série mensal 01..06/2026 de R$ 30.000,00 com 03/2026 dobrada (2 OBs, REs distintos)
def _serie(proc_a="SEI-040002/001422/2026", proc_b="SEI-040002/001999/2026", valor_b=30000.0):
    obs = [_ob(f"OB{m}", f"{m:02d}/2026", 30000.0, f"SEI-040002/00100{m}/2026") for m in (1, 2, 4, 5, 6)]
    obs.append(_ob("OB3A", "03/2026", 30000.0, proc_a))
    obs.append(_ob("OB3B", "03/2026", valor_b, proc_b))
    # OB ANULADA sem reemissão (T02 INDICIO): o 🟡 real é T07 + T02. "Excluído" não serve mais: no SIAFE é
    # rascunho de preparação (sufixo P), não OB — o T02 o ignora desde 12/11/2026.
    obs.append(_ob("OBX", "05/2026", 7000.0, "", status="Anulado"))
    return obs


@pytest.fixture
def arq(tmp_path, monkeypatch):
    raiz = tmp_path / "sei_arquivo"
    raiz.mkdir()
    cache = tmp_path / "sei_cache"
    cache.mkdir()
    monkeypatch.setattr(R, "ARQUIVO", raiz)
    monkeypatch.setattr(R, "CACHE", cache)
    return raiz


# ───────────────────────── normalização e extração ─────────────────────────
@pytest.mark.parametrize("bruto,tag", [
    ("SEI-040002/001422/2026", "040002_001422_2026"),
    ("SEI 330020/0878/2025", "330020_000878_2025"),
    ("SEI 330020/000211/21", "330020_000211_2021"),
    ("270006/002251/2024", "270006_002251_2024"),
    ("2026NE08640", None), ("E-20/001.00226/2024", None), ("", None), (None, None),
])
def test_tag_do_processo(bruto, tag):
    assert R.tag_processo(bruto) == tag


def test_extrai_nf_da_danfse():
    nfs = R.extrair_nfs([{"titulo": "Nota Fiscal - NF 93 Três Rios (130930879)", "tipo": "outros",
                          "texto": _nf(93)}])
    assert len(nfs) == 1
    nf = nfs[0]
    assert nf["numero"] == "93" and nf["cnpj"] == CNPJ
    assert nf["competencia"] == "03/2026"          # a do serviço, não "Competência da NFS-e 01/06/2026"
    assert nf["valor"] == pytest.approx(4497.0)


@pytest.mark.parametrize("texto,comp", [
    ("Competência: Março/2026", "03/2026"),
    ("referente ao mês de fevereiro de 2025", "02/2025"),
    ("serviços prestados no período de 01/07/2024 a 31/07/2024", "07/2024"),
    ("Competência 11/2023", "11/2023"),
    ("Competência da NFS-e\n01/06/2026", None),
])
def test_competencia_do_texto(texto, comp):
    assert R.competencia_do_texto(texto) == comp


MERITI = """PREFEITURA DA CIDADE DE SÃO JOÃO DE MERITI
Nota Nº - Série
0000000187 - 1
NOTA FISCAL ELETRÔNICA DE SERVIÇOS
Data da Emissão: 02/02/2024 10:24:05
Competência: 02/2024
PRESTADOR DE SERVIÇOS
Razão Social: CONSORCIO RJ CIDADAO
CNPJ/CPF: 21.602.870/0002-91 IM: 46654
TOMADOR DE SERVIÇOS
CNPJ/CPF: 03.161.283/0001-41 IM:
DISCRIMINAÇÃO DOS SERVIÇOS
MANUTENÇÃO DO PROGRAMA POUPA TEMPO RJ REFERENTE AO MÊS DE JANEIRO,
NO PERÍODO DE 01 A 31 DE JANEIRO DE 2.024.
VALOR TOTAL DA NOTA = R$ 5.082.000,00
"""


def test_nf_municipal_competencia_do_servico_e_filial_do_consorcio():
    """Medido no dry-run de 11/11/2026 (SEI-150001/002101/2024): o campo 'Competência: 02/2024' da NF de Meriti é o
    mês de EMISSÃO; o serviço é janeiro. E o emitente é a filial /0002 do consórcio credor /0001."""
    nfs = R.extrair_nfs([{"titulo": "Nota Fiscal n° 187-1 janeiro 2024 (68310913)", "tipo": "nota_fiscal",
                          "texto": MERITI}])
    assert nfs[0]["numero"] == "187" and nfs[0]["competencia"] == "01/2024" and nfs[0]["comp_desc"]
    assert nfs[0]["valor"] == pytest.approx(5082000.0)
    sem_titulo = R.extrair_nfs([{"titulo": "Nota Fiscal 187", "tipo": "", "texto": MERITI}])
    assert sem_titulo[0]["competencia"] == "01/2024"
    assert R.mesmo_grupo("21602870000291", "21602870000100")


def test_cache_com_corte_fixo_de_400_nao_e_texto(arq, monkeypatch):
    cache = {"conteudo_documentos": [{"doc": str(i), "conteudo": "x" * 400} for i in range(3)]}
    monkeypatch.setattr(R, "_ler_cache", lambda tag: cache)
    assert R.textos_do_processo("080002_017893_2024") == []


def test_processo_de_varios_meses_nao_e_fracionado_pela_soma_de_todas_as_nfs(arq):
    """Processo-continente com NF de jan a mai: a soma das NFs de OUTROS meses não 'cabe' as OBs de um mês."""
    _arquivar(arq, "040002_001422_2026", [
        ("Nota Fiscal - NF 90", "outros", _nf(90, "JANEIRO/2026", "30.000,00")),
        ("Nota Fiscal - NF 91", "outros", _nf(91, "FEVEREIRO/2026", "30.000,00")),
        ("Nota Fiscal - NF 93", "outros", _nf(93, "MARÇO/2026", "30.000,00"))])
    r = R.resolver_par(CNPJ, "200100", _serie(proc_b="SEI-040002/001422/2026"))
    assert r[0]["veredito"] != "AFASTADO", r


def test_mesma_nf_casada_por_valor_em_duas_obs_do_mesmo_processo_e_confirmado(arq):
    _arquivar(arq, "040002_001422_2026", [("Nota Fiscal - NF 93", "outros", _nf(93, valor="30.000,00")),
                                          ("Nota Fiscal - NF 80", "outros", _nf(80, "DEZEMBRO/2025", "12.000,00"))])
    r = R.resolver_par(CNPJ, "200100", _serie(proc_b="SEI-040002/001422/2026"))
    assert r[0]["veredito"] == "CONFIRMADO", r


def test_documento_que_nao_e_nf_nao_vira_nf():
    assert R.extrair_nfs([{"titulo": "Contrato (130930858)", "tipo": "contrato",
                           "texto": "cláusula: a nota fiscal nº 12 deverá ser emitida"}]) == []


# ───────────────────────── camada determinística ─────────────────────────
def test_mesma_nf_em_dois_processos_e_confirmado(arq):
    for tag in ("040002_001422_2026", "040002_001999_2026"):
        _arquivar(arq, tag, [("Nota Fiscal - NF 93 Três Rios", "outros", _nf(93))])
    r = R.resolver_par(CNPJ, "200100", _serie(), favorecido="REDENTOR")
    assert [x["veredito"] for x in r] == ["CONFIRMADO"]
    assert r[0]["competencia"] == "03/2026" and r[0]["camada"] == "deterministica"
    assert "93" in r[0]["motivo"]


def test_nfs_distintas_em_meses_distintos_e_afastado(arq):
    _arquivar(arq, "040002_001422_2026", [("Nota Fiscal - NF 93", "outros", _nf(93, "MARÇO/2026"))])
    _arquivar(arq, "040002_001999_2026", [("Nota Fiscal - NF 88", "outros", _nf(88, "FEVEREIRO/2026"))])
    r = R.resolver_par(CNPJ, "200100", _serie())
    assert r[0]["veredito"] == "AFASTADO", r
    assert "02/2026" in r[0]["motivo"] and "03/2026" in r[0]["motivo"]
    nfs = json.loads(r[0]["nfs_json"])
    assert {n["numero"] for v in nfs.values() for n in v} == {"93", "88"}


def test_nf_distinta_de_retroativo_e_afastado(arq):
    _arquivar(arq, "040002_001422_2026", [("Nota Fiscal - NF 93", "outros", _nf(93))])
    _arquivar(arq, "040002_001999_2026", [("Nota Fiscal - NF 120", "outros",
                                           _nf(120, extra="Referente retroativo da repactuação 2026"))])
    r = R.resolver_par(CNPJ, "200100", _serie())
    assert r[0]["veredito"] == "AFASTADO", r
    assert "retroativ" in r[0]["motivo"].lower()


def test_processo_unico_com_obs_que_cabem_na_nf_e_afastado(arq):
    """Duas OBs no MESMO processo de pagamento somando ≤ o bruto das NFs dele = um pagamento fracionado."""
    _arquivar(arq, "040002_001422_2026", [("Nota Fiscal - NF 93", "outros", _nf(93, valor="40.000,00")),
                                          ("Nota Fiscal - NF 94", "outros", _nf(94, valor="25.000,00"))])
    obs = _serie(proc_b="SEI-040002/001422/2026")
    r = R.resolver_par(CNPJ, "200100", obs)
    assert r[0]["veredito"] == "AFASTADO", r
    assert "fracion" in r[0]["motivo"].lower()


def test_processo_sem_texto_e_pendente_captura_e_vai_para_a_fila(arq):
    _arquivar(arq, "040002_001422_2026", [("Nota Fiscal - NF 93", "outros", _nf(93))])
    r = R.resolver_par(CNPJ, "200100", _serie())            # 040002_001999_2026 não está no arquivo
    assert r[0]["veredito"] == "PENDENTE_CAPTURA"
    assert r[0]["capturar"] == ["SEI-040002/001999/2026"]
    assert "SEI-040002/001999/2026" in r[0]["motivo"]


def test_texto_do_cache_zst_tambem_conta(arq, monkeypatch):
    _arquivar(arq, "040002_001422_2026", [("Nota Fiscal - NF 93", "outros", _nf(93, "MARÇO/2026"))])
    cache = {"conteudo_documentos": [{"doc": "Nota Fiscal - NF 88 (1)", "conteudo": _nf(88, "FEVEREIRO/2026") + "Tributação municipal. " * 20}]}
    monkeypatch.setattr(R, "_ler_cache", lambda tag: cache if tag == "040002_001999_2026" else None)
    r = R.resolver_par(CNPJ, "200100", _serie())
    assert r[0]["veredito"] == "AFASTADO", r


# ───────────────────────── camada de juízo ─────────────────────────
def _ambiguo(arq):
    """NFs distintas, MESMO mês, sem palavra de retroativo/glosa: a regra não decide."""
    _arquivar(arq, "040002_001422_2026", [("Nota Fiscal - NF 93", "outros", _nf(93))])
    _arquivar(arq, "040002_001999_2026", [("Nota Fiscal - NF 101", "outros", _nf(101)),
                                          ("Despacho", "tramitacao", "Pagamento da parcela do posto extra de Três Rios.")])


def test_sem_llm_o_ambiguo_fica_indeterminado(arq):
    _ambiguo(arq)
    r = R.resolver_par(CNPJ, "200100", _serie(), gerar=None)
    assert r[0]["veredito"] == "INDETERMINADO" and r[0]["camada"] == "deterministica"


def test_juizo_com_citacao_literal_conferida_decide(arq):
    _ambiguo(arq)
    resp = json.dumps({"veredito": "afastado", "nf_por_ob": {"OB3A": "93", "OB3B": "101"},
                       "motivo": "a NF 101 paga posto extra, não o mesmo serviço",
                       "citacao_literal": "Pagamento da parcela do posto  extra de Três Rios"})
    chamadas = []
    r = R.resolver_par(CNPJ, "200100", _serie(), gerar=lambda p, s: chamadas.append(p) or resp)
    assert len(chamadas) == 1 and "101" in chamadas[0] and "93" in chamadas[0]
    assert r[0]["veredito"] == "AFASTADO" and r[0]["camada"] == "juizo"
    assert "posto" in r[0]["citacao"]


def test_juizo_com_citacao_inventada_cai_para_indeterminado(arq):
    _ambiguo(arq)
    resp = json.dumps({"veredito": "confirmado", "nf_por_ob": {}, "motivo": "pago em dobro",
                       "citacao_literal": "a NF 93 foi paga duas vezes"})
    r = R.resolver_par(CNPJ, "200100", _serie(), gerar=lambda p, s: resp)
    assert r[0]["veredito"] == "INDETERMINADO"
    assert "citação" in r[0]["motivo"].lower()


def test_juizo_que_quebra_nao_derruba_e_fica_indeterminado(arq):
    _ambiguo(arq)
    def boom(p, s):
        raise RuntimeError("cota")
    r = R.resolver_par(CNPJ, "200100", _serie(), gerar=boom)
    assert r[0]["veredito"] == "INDETERMINADO"


# ───────────────────────── gravação, fila e CLI ─────────────────────────
def _banco(tmp_path, obs):
    db = tmp_path / "c.db"
    c = sqlite3.connect(db)
    c.execute("""CREATE TABLE ob_orcamentaria_siafe(numero_ob TEXT, status TEXT, nl TEXT, re TEXT, pd TEXT,
        valor REAL, competencia TEXT, data_emissao TEXT, processo TEXT, nome_credor TEXT, credor TEXT,
        ug_emitente TEXT)""")
    c.executemany("INSERT INTO ob_orcamentaria_siafe VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  [(o["numero_ob"], o["status"], o["nl"], o["re"], o["pd"], o["valor"], o["competencia"],
                    o["data_emissao"], o["processo"], "REDENTOR", CNPJ, "200100") for o in obs])
    c.execute("""CREATE TABLE sei_fila_captura (numero_sei TEXT PRIMARY KEY, sei_norm TEXT, motivo TEXT,
        total_pago REAL, n_docs INTEGER, visto_em TEXT)""")
    c.execute("INSERT INTO sei_fila_captura VALUES ('SEI-040002/001999/2026','x','pedido à mão',1,0,'t')")
    c.execute(ps._DDL)
    c.commit()
    c.row_factory = sqlite3.Row
    ps._gravar(c, ps.periciar(CNPJ, "200100", c))
    c.commit()
    c.close()
    return db


def test_rodar_grava_tabela_enfileira_sem_rebaixar_e_repericia(arq, tmp_path):
    _arquivar(arq, "040002_001422_2026", [("Nota Fiscal - NF 93", "outros", _nf(93))])
    obs = _serie(proc_b="SEI-040002/001888/2026")
    db = _banco(tmp_path, obs)
    c = sqlite3.connect(db)
    assert c.execute("SELECT grau FROM pericia_fornecedor").fetchone()[0] == "🟡"
    c.execute("INSERT INTO sei_fila_captura VALUES ('SEI-040002/001888/2026','x','pedido à mão',1,0,'t')")
    c.commit(); c.close()
    out = R.rodar(db=db, gerar=None)
    assert out["pares"] == 1 and out["vereditos"] == {"PENDENTE_CAPTURA": 1}
    c = sqlite3.connect(db)
    row = c.execute("SELECT cnpj,ug,competencia,veredito,camada FROM resolucao_duplicidade").fetchone()
    assert row == (CNPJ, "200100", "03/2026", "PENDENTE_CAPTURA", "deterministica")
    # INSERT OR IGNORE: o pedido à mão não é rebaixado
    assert c.execute("SELECT motivo FROM sei_fila_captura WHERE numero_sei='SEI-040002/001888/2026'"
                     ).fetchone()[0] == "pedido à mão"
    ach = json.loads(c.execute("SELECT achados_json FROM pericia_fornecedor").fetchone()[0])
    t07 = next(a for a in ach if a["codigo"] == "T07-DUPLICIDADE-COMP")
    assert t07["status"] == "INDICIO" and "SEI-040002/001888/2026" in t07["evidencia"]


def test_rodar_afastado_tira_o_par_do_amarelo_no_banco(arq, tmp_path):
    _arquivar(arq, "040002_001422_2026", [("Nota Fiscal - NF 93", "outros", _nf(93, "MARÇO/2026"))])
    _arquivar(arq, "040002_001999_2026", [("Nota Fiscal - NF 88", "outros", _nf(88, "FEVEREIRO/2026"))])
    # sem a OBX anulada (T02): afastado o T07, não resta indício e o par sai do 🟡 (desde 13/11 UM indício já é 🟡)
    db = _banco(tmp_path, [o for o in _serie() if o["numero_ob"] != "OBX"])
    out = R.rodar(db=db, gerar=None)
    assert out["vereditos"] == {"AFASTADO": 1}
    c = sqlite3.connect(db)
    grau, aj = c.execute("SELECT grau, achados_json FROM pericia_fornecedor").fetchone()
    t07 = next(a for a in json.loads(aj) if a["codigo"] == "T07-DUPLICIDADE-COMP")
    assert t07["status"] == "AFASTADO" and grau == "🟢"
    assert R.pares_amarelos(c) == []


def test_rodar_enfileira_processo_novo(arq, tmp_path):
    db = _banco(tmp_path, _serie(proc_a="SEI-040002/001777/2026"))
    R.rodar(db=db, gerar=None)
    c = sqlite3.connect(db)
    motivo = c.execute("SELECT motivo FROM sei_fila_captura WHERE numero_sei='SEI-040002/001777/2026'").fetchone()
    assert motivo and motivo[0].startswith("duplicidade_nf")


def test_dry_run_nao_escreve(arq, tmp_path):
    db = _banco(tmp_path, _serie(proc_a="SEI-040002/001777/2026"))
    out = R.rodar(db=db, gerar=None, dry_run=True)
    assert out["vereditos"] == {"PENDENTE_CAPTURA": 1}
    c = sqlite3.connect(db)
    assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='resolucao_duplicidade'").fetchone()
    assert not c.execute("SELECT 1 FROM sei_fila_captura WHERE numero_sei='SEI-040002/001777/2026'").fetchone()


def test_motivo_da_fila_e_inscricao_em_massa():
    """O drenador põe alvo de CASO à frente de inscrição em massa; esta é em massa."""
    from tools import sei_integra_fila as F
    assert any("duplicidade_nf".startswith(p) for p in F._MOTIVOS_EM_MASSA)


# ───────────────────────── T07 lê a resolução ─────────────────────────
def _t07(obs, resol):
    return ac._t07_duplicidade({"obs": obs, "resolucao_duplicidade": resol})


def _res(veredito, obs=("OB3A", "OB3B"), motivo="m"):
    return {"03/2026": {"veredito": veredito, "motivo": motivo, "camada": "deterministica",
                        "obs": list(obs), "citacao": "NF 93"}}


def test_t07_sem_resolucao_continua_indicio():
    assert _t07(_serie(), {})["status"] == "INDICIO"


def test_t07_confirmado():
    h = _t07(_serie(), _res("CONFIRMADO", motivo="NF 93 em 2 processos"))
    assert h["status"] == "CONFIRMADO" and "NF 93 em 2 processos" in h["evidencia"]


def test_t07_afastado_tira_o_par_do_amarelo():
    h = _t07(_serie(), _res("AFASTADO", motivo="NFs de meses distintos"))
    assert h["status"] == "AFASTADO" and "NFs de meses distintos" in h["evidencia"]
    assert ac.auditar_contrato({"obs": _serie()})["grau"] == "🟡"
    # sobra o T02 (OBX anulada sem reemissão): desde 13/11 UM indício já é 🟡
    res = ac.auditar_contrato({"obs": _serie(), "resolucao_duplicidade": _res("AFASTADO")})
    assert res["grau"] == "🟡" and [a["codigo"] for a in res["achados"] if a["status"] == "INDICIO"] == ["T02-STATUS-PAGO"]
    # sem a anulada, nenhum indício resta: 🟢
    sem_t02 = [o for o in _serie() if o["numero_ob"] != "OBX"]
    res = ac.auditar_contrato({"obs": sem_t02, "resolucao_duplicidade": _res("AFASTADO")})
    assert res["grau"] == "🟢", res["resumo"]


def test_t07_pendente_captura_continua_indicio_dizendo_o_que_falta():
    h = _t07(_serie(), _res("PENDENTE_CAPTURA", motivo="capturar SEI-040002/001999/2026"))
    assert h["status"] == "INDICIO" and "SEI-040002/001999/2026" in h["evidencia"]


def test_t07_indeterminado_continua_indicio():
    h = _t07(_serie(), _res("INDETERMINADO", motivo="NFs distintas no mesmo mês"))
    assert h["status"] == "INDICIO" and "NFs distintas no mesmo mês" in h["evidencia"]


def test_t07_resolucao_velha_com_ob_nova_nao_vale():
    """A resolução cobriu OB3A e OB3B; se a competência ganhou OB nova, o veredito não a cobre."""
    obs = _serie() + [_ob("OB3C", "03/2026", 30000.0, "SEI-040002/002000/2026")]
    h = _t07(obs, _res("AFASTADO"))
    assert h["status"] == "INDICIO"


def test_enriquecer_le_a_tabela_e_tolera_ausencia(tmp_path):
    c = sqlite3.connect(tmp_path / "x.db")
    d = ps.enriquecer({"obs": [], "favorecido": "X", "orgao": "200100", "_cnpj": CNPJ}, c)
    assert d.get("resolucao_duplicidade") in (None, {})
    R.garantir_tabela(c)
    R.gravar(c, [{"cnpj": CNPJ, "ug": "200100", "competencia": "03/2026", "veredito": "AFASTADO",
                  "motivo": "m", "nfs_json": "{}", "citacao": "c", "camada": "deterministica",
                  "obs": ["OB3A", "OB3B"]}])
    d = ps.enriquecer({"obs": [], "favorecido": "X", "orgao": "200100", "_cnpj": CNPJ}, c)
    assert d["resolucao_duplicidade"]["03/2026"]["veredito"] == "AFASTADO"
    assert d["resolucao_duplicidade"]["03/2026"]["obs"] == ["OB3A", "OB3B"]


# ── histórico da OB (ordens_bancarias.observacao): processo, contrato, unidade e mês que o gestor digitou ──
def test_ler_historico_extrai_contrato_unidade_mes_e_processo():
    h = R.ler_historico("PG DO (S) DOCUMENTO (S) 2594 CONFORME PROCESSO PRESTAÇÃO DE SERVIÇO DE HOTELARIA HOSPITALAR"
                        " - CONTRATO 424/2022 - COMPETENCIA 03/2023 - UNIDADE HMHS")
    assert h == {"processo": None, "contrato": "424/2022", "unidade": "hmhs", "comp": "03/2023"}
    h = R.ler_historico("PAGAMENTO DO (S) DOCUMENTO (S) 2021NE00281 CONFORME PROCESSO SEI-080001/000746/2021 - "
                        "Contrato de Gestão nº 021/2020. Operacionalização")
    assert h["processo"] == "080001_000746_2021" and h["contrato"] == "21/2020"
    assert R.ler_historico("SERVIÇO DE LIMPEZA NAS UNIDADES DA SEPM. COMP.: 08/2021. OPM: APM RETENÇÃO")["comp"] == "08/2021"


def test_historico_com_dois_contratos_nao_diz_contrato():
    assert R.ler_historico("contrato 1/2020 e contrato 2/2020")["contrato"] is None


def _obh(n, hist, valor=50000.0, proc=""):
    return {"numero_ob": n, "valor": valor, "processo": proc, "historico": hist}


def test_contratos_distintos_no_mesmo_mes_e_afastado_sem_processo():
    obs = [_obh("2023OB1", "SERVIÇO X - CONTRATO 193/2023, NO MES 08/2023, NA UNIDADE UPA CAMPO GRANDE I"),
           _obh("2023OB2", "SERVIÇO X - CONTRATO 201/2023, NO MES 08/2023, NA UNIDADE UPA CAMPO GRANDE I")]
    r = R.resolver_competencia(CNPJ, "08/2023", obs)
    assert r["veredito"] == "AFASTADO" and r["camada"] == "historico_ob" and "193/2023" in r["motivo"]


def test_unidades_distintas_e_afastado_mas_mesma_unidade_escrita_diferente_nao():
    a = [_obh("1", "CONTRATO 5/2023 - COMPETENCIA 03/2023 - UNIDADE HMHS"),
         _obh("2", "CONTRATO 5/2023 - COMPETENCIA 03/2023 - UNIDADE HEAT")]
    assert R.resolver_competencia(CNPJ, "03/2023", a)["veredito"] == "AFASTADO"
    b = [_obh("1", "CONTRATO 5/2023 NO MES 03/2023 NA UNIDADE UPA CAMPO GRANDE I"),
         _obh("2", "CONTRATO 5/2023 NO MES 03/2023 NA UNIDADE UPA C. GRANDE I")]
    assert R.resolver_competencia(CNPJ, "03/2023", b)["veredito"] == "INDETERMINADO"


def test_historico_que_diz_outro_mes_tira_a_ob_da_competencia():
    obs = [_obh("1", "LIMPEZA. COMP.: 07/2021."), _obh("2", "LIMPEZA. COMP.: 08/2021.")]
    r = R.resolver_competencia(CNPJ, "08/2021", obs)
    assert r["veredito"] == "AFASTADO" and "07/2021" in r["motivo"]


def test_mesmo_contrato_mesmo_mes_continua_sem_afastar():
    obs = [_obh("1", "CONTRATO 5/2023 COMPETENCIA 03/2023"), _obh("2", "CONTRATO 5/2023 COMPETENCIA 03/2023")]
    assert R.resolver_competencia(CNPJ, "03/2023", obs)["veredito"] == "INDETERMINADO"


def test_processo_vazio_no_siafe_e_completado_pelo_historico(arq):
    obs = [_obh("1", "CONFORME PROCESSO SEI-080001/000746/2021 - Contrato de Gestão nº 021/2020")]
    R.completar_pelo_historico(obs, {"1": obs[0]["historico"]})
    assert obs[0]["processo"] == "SEI-080001/000746/2021" and obs[0]["processo_fonte"] == "historico"


def test_historicos_le_so_o_mesmo_credor(tmp_path):
    c = sqlite3.connect(tmp_path / "h.db")
    c.execute("CREATE TABLE ordens_bancarias (numero_ob TEXT, ug_codigo TEXT, observacao TEXT, favorecido_cpf TEXT)")
    c.executemany("INSERT INTO ordens_bancarias VALUES (?,?,?,?)",
                  [("1", "296100", "do credor", CNPJ_FMT), ("1", "296100", "de outro", "11.111.111/0001-11")])
    assert R.historicos(c, "296100", CNPJ, ["1"]) == {"1": "do credor"}
    assert R.historicos(sqlite3.connect(":memory:"), "1", CNPJ, ["1"]) == {}


def test_juizo_confirmado_sem_a_nf_repetida_na_citacao_nao_confirma():
    # caso real 11/11/2026: citação existia no texto, mas era o histórico de OUTRA OB com outra NF
    assert not R._confirmacao_sustentada({"A": "79126992", "B": "79126992", "C": "17692"},
                                         "LIQUIDAÇÃO DO DOCUMENTO 17692 CONFORME PROCESSO")
    assert R._confirmacao_sustentada({"A": "NF 250", "B": "250"}, "NOTA FISCAL nº 250 emitida em 03/01/2025")
    assert not R._confirmacao_sustentada({"A": "250", "B": "251"}, "NOTA FISCAL nº 250")
    assert not R._confirmacao_sustentada(None, "NOTA FISCAL nº 250")


def test_mesma_nf_em_obs_de_valores_diferentes_e_parcela_nao_confirma():
    # caso real 11/11/2026: NF 58044 (SAMU) liquidada em 2 NLs, OBs de 243.794,69 e 304.691,00
    npo = {"2024OB24456": "58044", "2024OB24457": "58044"}
    assert not R._confirmacao_sustentada(npo, "Nota Fiscal 58044", {"2024OB24456": 243794.69, "2024OB24457": 304691.0})
    assert R._confirmacao_sustentada(npo, "Nota Fiscal 58044", {"2024OB24456": 304691.0, "2024OB24457": 304691.0})


def test_rodada_so_com_a_regra_nao_apaga_o_juizo(tmp_path):
    c = sqlite3.connect(tmp_path / "j.db")
    R.garantir_tabela(c)
    c.execute("INSERT INTO resolucao_duplicidade VALUES (?,?,?,?,?,?,?,?,?,?)",
              (CNPJ, "1", "03/2026", "AFASTADO", "juízo: x", "{}", "cit", "juizo", json.dumps(["A", "B"]), "t"))
    nova = {"competencia": "03/2026", "veredito": "INDETERMINADO", "camada": "deterministica",
            "motivo": "NFs não fecham pela regra (…) — falta o juízo sobre o texto", "obs": ["B", "A"]}
    assert R._manter_juizo(c, CNPJ, "1", [dict(nova)])[0]["veredito"] == "AFASTADO"
    assert R._manter_juizo(c, CNPJ, "1", [dict(nova, obs=["A", "B", "C"])])[0]["veredito"] == "INDETERMINADO"


# ── camada do processo do CONTRATO (TCE-RJ) ──
def _base_contratos():
    import sqlite3 as _sq
    c = _sq.connect(":memory:")
    c.execute("CREATE TABLE contratos_tcerj (processo TEXT, cnpj TEXT, unidade TEXT)")
    c.execute("CREATE TABLE ob_orcamentaria_siafe (ug_emitente TEXT, processo TEXT)")
    c.execute("INSERT INTO contratos_tcerj VALUES ('SEI-330020/000868/2021','35208086000127','ITERJ - INSTITUTO')")
    c.execute("INSERT INTO ob_orcamentaria_siafe VALUES ('133100','SEI 330020/868/2021')")   # ensina UG→unidade
    return c


def test_contrato_unico_vira_processo_da_ob_sem_processo():
    c = _base_contratos()
    mapas = R.mapa_contratos(c)
    assert mapas[0] == {"133100": "ITERJ - INSTITUTO"}
    obs = [{"numero_ob": "2022OB1", "competencia": "01/07/2022", "processo": None},
           {"numero_ob": "2022OB2", "competencia": "01/07/2022", "processo": "SEI-330005/000008/2024"}]
    R.completar_pelo_contrato(obs, "35208086000127", "133100", mapas)
    assert obs[0]["processo"] == "SEI-330020/000868/2021" and obs[0]["processo_fonte"] == "contrato_tcerj"
    assert obs[1]["processo"] == "SEI-330005/000008/2024" and "processo_fonte" not in obs[1]


def test_contrato_aberto_depois_da_competencia_nao_serve_e_dois_candidatos_nao_chuta():
    c = _base_contratos()
    obs = [{"numero_ob": "x", "competencia": "05/2020", "processo": ""}]
    R.completar_pelo_contrato(obs, "35208086000127", "133100", R.mapa_contratos(c))
    assert not obs[0]["processo"]                                  # processo de 2021 não cobre 2020
    c.execute("INSERT INTO contratos_tcerj VALUES ('SEI-330020/000900/2021','35208086000127','ITERJ - INSTITUTO')")
    obs = [{"numero_ob": "y", "competencia": "03/2022", "processo": None}]
    R.completar_pelo_contrato(obs, "35208086000127", "133100", R.mapa_contratos(c))
    assert obs[0]["processo"] is None                              # 2 contratos: ambíguo, não escolhe


def test_sem_tabela_de_contratos_nao_quebra():
    import sqlite3 as _sq
    assert R.mapa_contratos(_sq.connect(":memory:")) == ({}, {})


# ── camada do processo da NOTA DE EMPENHO (SIAFE) ──
def test_empenho_unico_do_credor_no_ano_vira_processo_e_truncado_fica_fora():
    import sqlite3 as _sq
    c = _sq.connect(":memory:")
    c.execute("CREATE TABLE ne_siafe (credor TEXT, ug_emitente TEXT, exercicio INTEGER, processo TEXT)")
    c.execute("INSERT INTO ne_siafe VALUES ('35208086000127','133100',2023,'SEI-330020/000868/2021')")
    c.execute("INSERT INTO ne_siafe VALUES ('35208086000127','133100',2023,'SEI-330005/0002')")   # truncado: ignora
    c.execute("INSERT INTO ne_siafe VALUES ('11111111000111','133100',2023,'SEI-330020/000001/2023')")
    c.execute("INSERT INTO ne_siafe VALUES ('11111111000111','133100',2023,'SEI-330020/000002/2023')")
    m = R.mapa_empenhos(c)
    obs = [{"numero_ob": "a", "competencia": "06/2023", "processo": None}]
    R.completar_pelo_empenho(obs, "35208086000127", "133100", m)
    assert obs[0]["processo"] == "SEI-330020/000868/2021" and obs[0]["processo_fonte"] == "empenho_siafe"
    obs = [{"numero_ob": "b", "competencia": "06/2023", "processo": None}]
    R.completar_pelo_empenho(obs, "11111111000111", "133100", m)
    assert obs[0]["processo"] is None                         # dois processos no ano: ambíguo
    obs = [{"numero_ob": "c", "competencia": "06/2022", "processo": None}]
    R.completar_pelo_empenho(obs, "35208086000127", "133100", m)
    assert obs[0]["processo"] is None                         # outro exercício: não serve


# ── camada da BUSCA NO SEI (processo de pagamento do credor) ──
def test_busca_candidato_unico_vira_processo_e_varios_decide_pela_nf(monkeypatch):
    m = {("35208086000127", "133100", 2022): ["SEI-330020/000100/2022"],
         ("35208086000127", "133100", 2021): ["SEI-330020/000200/2021", "SEI-330020/000300/2021"]}
    obs = [{"numero_ob": "a", "competencia": "01/07/2022", "processo": None, "valor": 100.0}]
    R.completar_pela_busca(obs, "35208086000127", "133100", m)
    assert obs[0]["processo"] == "SEI-330020/000100/2022" and obs[0]["processo_fonte"] == "busca_sei"
    nfs = {"330020_000300_2021": [{"cnpj": "35208086000127", "valor": 500.0, "liquido": None}]}
    monkeypatch.setattr(R, "textos_do_processo", lambda t: t)
    monkeypatch.setattr(R, "extrair_nfs", lambda t: nfs.get(t, []))
    obs = [{"numero_ob": "b", "competencia": "11/2021", "processo": "", "valor": 500.0},
           {"numero_ob": "c", "competencia": "11/2021", "processo": "", "valor": 777.0}]
    R.completar_pela_busca(obs, "35208086000127", "133100", m)
    assert obs[0]["processo"] == "SEI-330020/000300/2021" and obs[0]["processo_fonte"] == "busca_sei_nf"
    assert not obs[1]["processo"]                       # nenhuma NF com o valor: não escolhe


def test_pares_inclui_verde_com_t07_e_poe_nunca_resolvido_na_frente():
    import sqlite3 as _sq
    c = _sq.connect(":memory:")
    c.execute("CREATE TABLE pericia_fornecedor (cnpj TEXT, ug TEXT, favorecido TEXT, achados_json TEXT, grau TEXT, "
              "total_pago REAL)")
    c.execute("CREATE TABLE resolucao_duplicidade (cnpj TEXT, ug TEXT)")
    t07 = json.dumps([{"codigo": "T07-DUPLICIDADE-COMP", "status": "INDICIO"}])
    c.executemany("INSERT INTO pericia_fornecedor VALUES (?,?,?,?,?,?)", [
        ("A", "1", "a", t07, "🟡", 900.0), ("B", "1", "b", t07, "🟢", 500.0),
        ("C", "1", "c", json.dumps([]), "🟢", 999.0), ("D", "1", "d", t07, "🟢", 100.0)])
    c.execute("INSERT INTO resolucao_duplicidade VALUES ('A','1')")
    assert [p[0] for p in R.pares_amarelos(c)] == ["B", "D", "A"]
    assert [p[0] for p in R.pares_amarelos(c, limit=1)] == ["B"]


def test_anexo_da_ob_que_cita_a_nf_vence_o_casamento_por_valor(monkeypatch):
    """18/11/2026 — único 🔴 da base (FERREIRAS UP, UG 154100, 12/2024) era falso: as OB 2024OB02435 e 02436 têm o
    MESMO valor (R$ 94.999,98, serviço de valor fixo) e o resolvedor casou as duas, pelo valor, com a NF 78 (de
    março/2025). Os anexos das próprias OB no SEI dizem NF 53 e NF 55. O documento que cita a OB manda."""
    docs = [
        {"titulo": "Nota Fiscal NF 78 06 apresentações", "tipo": "", "texto": "x"},
        {"titulo": "Anexo OB dezembro 2024 NF 00000055", "tipo": "",
         "texto": "Ordem Bancária 2024OB02436 Valor 94.999,98 Nota Fiscal NF 00000055"},
        {"titulo": "Anexo OB dezembro 2024 NF 00000053", "tipo": "",
         "texto": "Ordem Bancária 2024OB02435 Valor 94.999,98 Nota Fiscal NF 00000053"},
    ]
    nf78 = {"numero": "78", "cnpj": "48211105000116", "competencia": "03/2025", "comp_desc": False,
            "valor": 94999.98, "liquido": 0.0, "titulo": "Nota Fiscal NF 78", "benigno": ""}
    monkeypatch.setattr(R, "textos_do_processo", lambda t: docs)
    monkeypatch.setattr(R, "extrair_nfs", lambda d: [nf78])
    monkeypatch.setattr(R, "afastado_pelo_historico", lambda comp, obs: None)
    obs = [{"numero_ob": "2024OB02435", "valor": 94999.98, "processo": "SEI-180002/001723/2024"},
           {"numero_ob": "2024OB02436", "valor": 94999.98, "processo": "SEI-180002/001723/2024"}]
    r = R.resolver_competencia("48211105000116", "12/2024", obs)
    assert r["veredito"] != "CONFIRMADO", r
    nfs = json.loads(r["nfs_json"])
    assert {n["numero"] for n in nfs["2024OB02435"] if n["da_ob"]} == {"53"}
    assert {n["numero"] for n in nfs["2024OB02436"] if n["da_ob"]} == {"55"}


def test_anexos_das_duas_obs_citando_a_mesma_nf_confirma(monkeypatch):
    """Controle positivo do teste acima: as duas OBs, no mesmo processo, com anexo citando a MESMA NF = duplicidade."""
    docs = [{"titulo": "Anexo OB A", "tipo": "", "texto": "Ordem Bancária 2024OB00001 Nota Fiscal NF 00000053"},
            {"titulo": "Anexo OB B", "tipo": "", "texto": "Ordem Bancária 2024OB00002 Nota Fiscal NF 53"}]
    monkeypatch.setattr(R, "textos_do_processo", lambda t: docs)
    monkeypatch.setattr(R, "extrair_nfs", lambda d: [])
    monkeypatch.setattr(R, "afastado_pelo_historico", lambda comp, obs: None)
    obs = [{"numero_ob": "2024OB00001", "valor": 10.0, "processo": "SEI-180002/001723/2024"},
           {"numero_ob": "2024OB00002", "valor": 10.0, "processo": "SEI-180002/001723/2024"}]
    r = R.resolver_competencia("48211105000116", "12/2024", obs)
    assert r["veredito"] == "CONFIRMADO", r


def test_confirmado_volta_ao_resolvedor_e_vai_na_frente():
    """18/11/2026: o 🔴 com T07 CONFIRMADO nunca era reconferido — regra corrigida não o alcançava."""
    import sqlite3 as _sq
    c = _sq.connect(":memory:")
    c.execute("CREATE TABLE pericia_fornecedor (cnpj TEXT, ug TEXT, favorecido TEXT, achados_json TEXT, grau TEXT, "
              "total_pago REAL)")
    conf = json.dumps([{"codigo": "T07-DUPLICIDADE-COMP", "status": "CONFIRMADO"}])
    ind = json.dumps([{"codigo": "T07-DUPLICIDADE-COMP", "status": "INDICIO"}])
    c.executemany("INSERT INTO pericia_fornecedor VALUES (?,?,?,?,?,?)", [
        ("A", "1", "a", ind, "🟡", 900.0), ("R", "1", "r", conf, "🔴", 10.0), ("Z", "1", "z", "[]", "🟢", 999.0)])
    assert [p[0] for p in R.pares_amarelos(c)] == ["R", "A"]


def test_a_conta_demorada_nao_prende_a_escrita_do_banco(arq, tmp_path, monkeypatch):
    """25/12/2026: a transação ficava aberta por 20 pares (minutos) e as outras rotinas morriam em «database is locked»."""
    db = _banco(tmp_path, _serie())
    real, livres = R.ps.periciar, []

    def periciar(*a, **k):
        outra = sqlite3.connect(db, timeout=0)
        outra.execute("CREATE TABLE IF NOT EXISTS prova(x)")
        livres.append(outra.execute("INSERT INTO prova VALUES (1)").rowcount)
        outra.commit(); outra.close()
        return real(*a, **k)
    monkeypatch.setattr(R.ps, "periciar", periciar)
    R.rodar(db=db, gerar=None)
    assert livres == [1]
