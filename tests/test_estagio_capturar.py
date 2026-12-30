# -*- coding: utf-8 -*-
"""E3 `capturar` (O3.3): delta por id_documento (só o que falta), > 40 documentos em lotes até o fim, omitido calado
do "Gerar PDF" pego na conferência (efeito falha) e recapturado SOZINHO na tentativa seguinte, restrito declarado
(não é omitido), arquivo de outro dono recusado, versões sha256 no PG, idempotência e, depois de convergir, o E2 diz
"sem mudança" e o E3 não é acionado. Navegador sempre FALSO (tests/sei_falso.py); PG só em esquema temporário."""
import json
from pathlib import Path

import pytest
import yaml

from compliance_agent.aplicacao.estagios import Contexto, estagio_de
from compliance_agent.aplicacao.estagios import arvore as A
from compliance_agent.aplicacao.estagios import capturar as C
from tests.fluxo_pg import DSN, precisa_pg
from tests.sei_falso import SEIFalso, arvore_falsa
from tests.test_estagio_arvore import PROC, pg  # noqa: F401 — fixture do esquema temporário


def _ctx(tipo: str, ficha: int) -> Contexto:
    return Contexto(no="vm2", tipo=tipo, chave=f"{tipo}:{PROC}", ficha=ficha, tentativa=1)


def _e2(nav, nome, ficha):
    ctx = _ctx("arvore", ficha)
    r = A._handler({"processo": PROC, "dsn": DSN, "esquema": nome}, ctx)
    assert A._efeito({"dsn": DSN, "esquema": nome}, ctx, r)
    return r


def _e3(nome, ficha, raiz):
    ctx = _ctx("capturar", ficha)
    r = C._handler({"processo": PROC, "dsn": DSN, "esquema": nome, "raiz": str(raiz),
                    "evento": {"detalhe": {"lente": ["bombeiros"]}}}, ctx)
    return r, C._efeito({"dsn": DSN, "esquema": nome}, ctx, r)


# ── puro ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _manifesto(tmp_path, docs, ok, donos=None):
    out = tmp_path / "integra_x"
    out.mkdir(parents=True)
    for i in ok:
        (out / f"{i:03d}.pdf").write_bytes(b"%PDF " + str(i).encode())
    (out / "_retomada").mkdir()
    (out / C.DONOS).write_text(json.dumps(donos if donos is not None else
                                               {f"{i:03d}.pdf": str(500_000 + i) for i in ok}))
    (out / "manifest.json").write_text(json.dumps({"completo": True, "docs": [
        {"i": i, "arquivo": f"{i:03d}.pdf", "titulo": x["t"], "id_documento": str(500_000 + i), "ok": i in ok}
        for i, x in enumerate(docs)]}))
    return out


def test_apurar_omitido_restrito_e_arquivo_de_outro_dono(tmp_path):
    docs = arvore_falsa(6)
    out = _manifesto(tmp_path, docs, ok={0, 1, 2}, donos={"000.pdf": "500000", "001.pdf": "999", "002.pdf": "500002"})
    ap = C.apurar(out, ja_tinha={"sei:90000005"}, restritos={"500004"})
    assert [v["doc_id"] for v in ap["versoes"]] == ["sei:90000000", "sei:90000002"]
    assert ap["sem_dono"] == ["sei:90000001"]                          # arquivo de outro documento: não vira versão
    assert [o["doc_id"] for o in ap["omitidos"]] == ["sei:90000001", "sei:90000003"]
    assert ap["restritos"] == ["sei:90000004"]                          # restrito declarado, não omitido
    assert ap["versoes"][0]["sha256"] == C.sha256_arquivo(out / "000.pdf")


def test_apurar_nao_da_o_arquivo_de_um_documento_a_outro(tmp_path):
    """23/12/2026: 070002/009772/2024 sei:114324041 (checklist) gravado como a Ordem Bancária 2025OB0347."""
    import time

    from tools import sei_integra_completa as SI
    assert C.DONOS == Path(SI.RETOMADA) / SI.DONOS                      # a trava lê onde a captura grava
    out = _manifesto(tmp_path, arvore_falsa(3), ok={0, 1, 2})
    sha = [C.sha256_arquivo(out / f"{i:03d}.pdf") for i in range(3)]
    conhecidos = {sha[1]: {"sei:90000000"}, sha[2]: {"sei:90000002"}}
    ap = C.apurar(out, set(), set(), conhecidos, desde=time.time() + 60)
    assert [v["doc_id"] for v in ap["versoes"]] == ["sei:90000000", "sei:90000002"] and ap["sem_dono"] == ["sei:90000001"]
    assert not (out / "001.pdf").exists() and list((out / "_trocados").iterdir()), "sai do lugar (guardado) e será baixado"
    out2 = _manifesto(tmp_path / "b", arvore_falsa(3), ok={0, 1, 2})
    ap = C.apurar(out2, set(), set(), conhecidos, desde=time.time() - 60)
    assert len(ap["versoes"]) == 3, "baixado agora com os mesmos bytes: é o mesmo anexo juntado duas vezes"


def test_papel_de_outro_documento_que_volta_da_retomada_nao_passa_por_baixado(tmp_path):
    """24/12/2026: a árvore ganhou um documento, o arquivo mudou de número e a retomada lhe deu a data de agora."""
    import time

    from tools import sei_integra_completa as S
    docs = arvore_falsa(3)
    out = _manifesto(tmp_path, docs, ok={0, 1, 2})
    sha = C.sha256_arquivo(out / "001.pdf")
    doc = {"id_documento": json.loads((out / "manifest.json").read_text(encoding="utf-8"))["docs"][1]["id_documento"]}
    S._mover(out / "001.pdf", out / S.RETOMADA / f"{doc['id_documento']}.pdf")
    assert S.arquivo_retomado(out, 1, doc) == out / "001.pdf"
    ap = C.apurar(out, set(), set(), {sha: {"sei:90000000"}}, desde=time.time() - 60)
    assert ap["sem_dono"] == ["sei:90000001"] and not (out / "001.pdf").exists()
    S.preparar_retomada(out, [])
    assert not (out / C.RETOMADOS).exists(), "a lista vale só para a rodada que a escreveu"


def test_apurar_sem_manifesto_e_erro(tmp_path):
    with pytest.raises(RuntimeError, match="sem manifesto"):
        C.apurar(tmp_path, set(), set())


def test_registro_e_rotina_inativa_no_fluxo():
    assert estagio_de(f"capturar:{PROC}") is C.ESTAGIO
    rot = yaml.safe_load(open(A.RAIZ / "config" / "fluxo.yaml", encoding="utf-8"))["rotinas"]["capturar_e3"]
    assert rot["estagio"] == "E3" and rot["ativa"] is False and "parada de obras" in rot["bloqueio"]


# ── PostgreSQL ───────────────────────────────────────────────────────────────────────────────────────────────
@precisa_pg
def test_mais_de_40_omitido_calado_volta_e_so_ele_e_recapturado(pg, monkeypatch, tmp_path):  # noqa: F811
    con, nome = pg
    nav = SEIFalso(arvore_falsa(95, restritos=(90,)), omitir_no_pdf={57}, perder_no_laco={57})
    monkeypatch.setattr(A, "obter_navegador", lambda: nav)
    assert _e2(nav, nome, 1).efeito["faltantes"] == 94                   # 95 − 1 restrito
    r1, ok1 = _e3(nome, 1, tmp_path)
    assert nav.lotes[0] == [40, 40, 14]                                  # lotes de 40 até o fim, nunca só o 1º
    assert not ok1 and r1.efeito["omitidos"] == 1 and r1.efeito["restritos"] == 1
    assert r1.efeito["conferencia"]["faltas_recontadas"] == 1 and len(r1.efeito["versoes"]) == 93
    # 26/11/2026: incompleto MAS com progresso nesta posse ⇒ `continua` (o motor reabre sem gastar tentativa)
    assert r1.efeito["conferencia"]["novas_nesta_posse"] == 93 and r1.efeito["conferencia"]["continua"] is True
    assert r1.efeito["marcador"]["omitidos_pelo_pdf"] == 1
    # a tentativa seguinte só busca o que faltou (delta + retomada pelo id)
    r2, ok2 = _e3(nome, 2, tmp_path)
    assert ok2 and nav.baixados[1] == [57] and r2.efeito["omitidos"] == 0
    assert r2.efeito["marcador"]["omitidos_pdf_recuperados_pelo_laco"] == 0
    n = con.execute("SELECT count(*), count(DISTINCT doc_id) FROM versoes WHERE processo = %s AND hash_de = 'binario'",
                    (PROC,)).fetchone()
    assert n == (94, 94)
    aq = con.execute("SELECT count(*) FROM aquisicao WHERE fonte = 'sei:e3'").fetchone()[0]
    assert aq == 2 and r2.eventos[0]["fonte"] == "capturar"
    # convergiu: hash igual e nada faltando ⇒ E2 sem mudança, nenhum evento, E3 não é chamado
    antes = len(nav.baixados)
    r3 = _e2(nav, nome, 3)
    assert r3.efeito["estado"] == A.SEM_MUDANCA and r3.eventos == [] and len(nav.baixados) == antes


def test_captura_sem_novidade_avisa_a_leitura_quando_ainda_falta_texto(monkeypatch, tmp_path):
    """23/12/2026, 030001/002389/2025: gravou 40 documentos, caiu antes do aviso, e a retomada («nada mudou») não avisou."""
    from types import SimpleNamespace

    from compliance_agent.aplicacao.estagios import texto as T
    monkeypatch.setattr(A, "conectar", lambda *_: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(A, "via_vigente", lambda *_: "logada")
    monkeypatch.setattr(A, "obter_navegador", lambda: None)
    monkeypatch.setenv("JFN_E3_COMPLEMENTO_PUBLICO", "0")
    monkeypatch.setattr(C, "capturar", lambda *_: {"aquisicao_id": "e3:x", "versoes": []})
    for deve, esperado in ((True, [("versao_nova", "e3:x")]), (False, [])):
        monkeypatch.setattr(T, "deve_texto", lambda c, p, d=deve: d)
        r = C._handler({"processo": PROC, "raiz": str(tmp_path)}, _ctx("capturar", 1))
        assert [(e["tipo"], e["detalhe"]["aquisicao_id"]) for e in r.eventos] == esperado


@precisa_pg
def test_mesma_posse_e_idempotente_e_efeito_pega_arquivo_trocado(pg, monkeypatch, tmp_path):  # noqa: F811
    con, nome = pg
    nav = SEIFalso(arvore_falsa(12))
    monkeypatch.setattr(A, "obter_navegador", lambda: nav)
    _e2(nav, nome, 1)
    r1, ok1 = _e3(nome, 5, tmp_path)
    r1b, ok1b = _e3(nome, 5, tmp_path)                                    # mesma posse de novo
    assert ok1 and ok1b and nav.baixados[1] == []                         # nada rebaixado
    assert con.execute("SELECT count(*) FROM versoes WHERE processo = %s", (PROC,)).fetchone()[0] == 12
    assert con.execute("SELECT count(*) FROM aquisicao WHERE fonte = 'sei:e3'").fetchone()[0] == 1
    alvo = tmp_path / f"integra_{PROC.replace('/', '_')}" / r1.efeito["versoes"][0][2]
    alvo.write_bytes(b"outro conteudo")
    assert not C._efeito({"dsn": DSN, "esquema": nome}, _ctx("capturar", 5), r1)


@precisa_pg
def test_legado_so_texto_e_baixado(pg, monkeypatch, tmp_path):  # noqa: F811
    """18/12/2026 (dono: «baixar os PDFs»): o texto do legado sem PDF NÃO é guardado — o E8 exige o binário de cada
    peça; antes o delta o pulava e o processo ficava barrado para sempre. Com o PDF, o delta segue só no que falta."""
    con, nome = pg
    docs = arvore_falsa(50)
    nav = SEIFalso(docs)
    monkeypatch.setattr(A, "obter_navegador", lambda: nav)
    _e2(nav, nome, 1)
    ids, _ = A.identidade(docs)
    for k in ids[:45]:                                                    # 45 já no acervo (texto do legado)
        con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de) VALUES "
                    "(%s,%s,%s,100,'sei_arquivo','x','texto')", (PROC, k, "t" + k))
    r, ok = _e3(nome, 1, tmp_path)
    assert ok and sorted(nav.baixados[0]) == list(range(50)) and len(r.efeito["versoes"]) == 50
    assert C.com_binario(con, PROC) == set(ids[:50])
    r2, ok2 = _e3(nome, 2, tmp_path)                                      # com o PDF: nada rebaixado
    assert ok2 and nav.baixados[1] == []


def test_captura_fora_da_vm2_e_espelhada_e_conferida(tmp_path, monkeypatch):
    """Religação O9.0 (26/11/2026): o E3 rodava no it-campo e gravava a captura no disco DELE; o E4 roda na VM-2 e não
    achava o manifest.json (todos os jobs de texto falhavam em < 1 s). A captura fora da VM-2 é espelhada nela
    (rsync --checksum) e conferida do outro lado (md5 do manifesto + nº de arquivos) — senão não conta como feita."""
    out = tmp_path / "integra_1_2_2026"
    out.mkdir()
    (out / "manifest.json").write_text('{"docs": []}')
    (out / "d1.pdf").write_bytes(b"%PDF")
    import hashlib
    md5 = hashlib.md5((out / "manifest.json").read_bytes()).hexdigest()
    cmds = []

    def rodar(argv, **k):
        cmds.append(argv)
        class R:
            returncode = 0
            stdout = f"{md5}\n2\n" if argv[0] == "ssh" else ""
            stderr = ""
        return R()
    monkeypatch.setattr(C.subprocess, "run", rodar)
    monkeypatch.setenv("JFN_E3_ESPELHO", "vm2-ts:JFN-worker/data/sei_cache")
    r = C.espelhar(out, no="itcampo")
    assert r["ok"] and r["destino"] == "vm2-ts:JFN-worker/data/sei_cache/integra_1_2_2026"
    assert cmds[0][0] == "rsync" and "--checksum" in cmds[0] and cmds[1][0] == "ssh"
    assert C.espelhar(out, no="vm2") is None                       # já está na VM-2: nada a espelhar
    monkeypatch.setattr(C.subprocess, "run", lambda argv, **k: type("R", (), {"returncode": 0, "stdout": "x\n1\n",
                                                                             "stderr": ""})())
    with pytest.raises(RuntimeError, match="espelho"):
        C.espelhar(out, no="itcampo")                                # md5 divergente: não conta como feita


def test_continua_so_com_progresso_e_sem_defeito():
    """Parcial sem nada novo nesta posse, ou com sha divergente/versão fora do PG, NÃO continua: é falha de verdade."""
    base = {"versoes_no_pg": True, "sha256_recalculado": True, "faltas_recontadas": 5, "arvore_nao_vazia": True,
            "ok": False}
    assert C.continua({**base, "novas_nesta_posse": 3}) is True
    assert C.continua({**base, "novas_nesta_posse": 0}) is False
    assert C.continua({**base, "novas_nesta_posse": 3, "sha256_recalculado": False}) is False
    assert C.continua({**base, "novas_nesta_posse": 3, "ok": True}) is False


def test_espelho_com_arquivos_antigos_la_conta(tmp_path, monkeypatch):
    """29/11: a pasta na VM-2 guarda documentos de capturas anteriores (27 lá × 4 aqui) e a conferência por Nº TOTAL
    reprovava captura certa (md5 igual). Vale: md5 do manifesto igual + TODOS os arquivos daqui presentes lá."""
    out = tmp_path / "integra_1_2_2026"
    out.mkdir()
    (out / "manifest.json").write_text('{"docs": []}')
    (out / "d1.pdf").write_bytes(b"%PDF")
    import hashlib
    md5 = hashlib.md5((out / "manifest.json").read_bytes()).hexdigest()
    vistos = {}

    def rodar(argv, **k):
        vistos["input"] = k.get("input")
        presentes = len((k.get("input") or "").split()) if argv[0] == "ssh" else 0
        class R:
            returncode = 0
            stdout = f"{md5}\n{presentes}\n" if argv[0] == "ssh" else ""     # lá há 27, mas os 2 daqui estão
            stderr = ""
        return R()
    monkeypatch.setattr(C.subprocess, "run", rodar)
    monkeypatch.setenv("JFN_E3_ESPELHO", "vm2-ts:JFN-worker/data/sei_cache")
    assert C.espelhar(out, no="itcampo")["ok"]
    assert sorted(vistos["input"].split()) == ["d1.pdf", "manifest.json"]
    monkeypatch.setattr(C.subprocess, "run", lambda argv, **k: type("R", (), {"returncode": 0, "stdout": f"{md5}\n1\n",
                                                                             "stderr": ""})())
    with pytest.raises(RuntimeError, match="espelho"):
        C.espelhar(out, no="itcampo")                                # falta um arquivo daqui lá: não conta


@precisa_pg
def test_complemento_pela_pesquisa_publica_traz_o_que_a_logada_perdeu(pg, monkeypatch, tmp_path):  # noqa: F811
    """29/11/2026, dono: «completo = esgotadas todas as nossas vias»; medido: a via logada tinha 81 documentos de
    SEI-150001/004088/2025 e a pública 174 (50 já existiam na captura). O E3 complementa pela pública numa aquisição
    PRÓPRIA (pasta e id distintos) e as duas conferem."""
    con, nome = pg
    monkeypatch.setenv("JFN_E3_COMPLEMENTO_PUBLICO", "1")
    logada, publica = SEIFalso(arvore_falsa(5)), SEIFalso(arvore_falsa(7))
    monkeypatch.setattr(A, "obter_navegador", lambda: logada)
    monkeypatch.setattr(A, "obter_navegador_publico", lambda pares=None: publica)
    _e2(logada, nome, 1)
    r, ok = _e3(nome, 1, tmp_path)
    comp = r.efeito["complemento_publico"]
    assert ok and comp["faltavam_na_logada"] == 2 and len(comp["versoes"]) == 2
    assert comp["aquisicao_id"] != r.efeito["aquisicao_id"] and comp["outdir"].endswith("__publica")
    assert con.execute("SELECT count(DISTINCT doc_id) FROM versoes WHERE processo = %s AND hash_de = 'binario'",
                       (PROC,)).fetchone()[0] == 7
    outdirs = {x for (x,) in con.execute("SELECT detalhe->>'outdir' FROM aquisicao WHERE fonte = 'sei:e3'")}
    assert len(outdirs) == 2                                            # a logada não foi sobrescrita
    # nada mais a complementar: a 2ª posse não cria aquisição pública nova
    r2, ok2 = _e3(nome, 2, tmp_path)
    assert ok2 and "complemento_publico" not in r2.efeito


@precisa_pg
def test_complemento_publico_so_baixa_o_que_falta_mesmo_com_identidade_propria(pg, monkeypatch, tmp_path):  # noqa: F811
    """12/12/2026 MEDIDO: a pública dá `p<nº>` e outro título ao mesmo documento; o plano lia «retificado» e rebaixava
    o processo inteiro (25.428 de 30.792 versões já existiam pela logada). Só os 2 que faltam descem."""
    con, nome = pg
    monkeypatch.setenv("JFN_E3_COMPLEMENTO_PUBLICO", "1")
    logada = SEIFalso(arvore_falsa(5))
    publica = SEIFalso([{"t": f"Despacho ({90_000_000 + k})", "u": f"https://sei/publico?doc={k}",
                         "id_documento": f"p{90_000_000 + k}", "restrito": False} for k in range(7)])
    monkeypatch.setattr(A, "obter_navegador", lambda: logada)
    monkeypatch.setattr(A, "obter_navegador_publico", lambda pares=None: publica)
    _e2(logada, nome, 1)
    r, ok = _e3(nome, 1, tmp_path)
    comp = r.efeito["complemento_publico"]
    assert ok and comp["faltavam_na_logada"] == 2 and len(comp["versoes"]) == 2
    assert sorted(publica.baixados[-1]) == [5, 6]
    assert con.execute("SELECT count(*) FROM versoes WHERE processo = %s AND hash_de = 'binario'",
                       (PROC,)).fetchone()[0] == 7                      # nenhuma 2ª versão do que a logada já tinha
    # a pública retifica um título que ELA já tinha capturado: esse desce de novo; o resto continua guardado
    publica.docs[5] = {**publica.docs[5], "t": f"Despacho retificado ({90_000_005})"}
    logada.docs.append({"t": "Oficio novo (90000099)", "u": "controlador.php?acao=arvore_visualizar&id_documento=599999",
                        "restrito": False})
    publica.docs.append({"t": "Oficio (90000099)", "u": "https://sei/publico?doc=99", "id_documento": "p90000099",
                         "restrito": False})
    publica.docs.append({"t": "Anexo (90000100)", "u": "https://sei/publico?doc=100", "id_documento": "p90000100",
                         "restrito": False})
    _e2(logada, nome, 2)
    r2, ok2 = _e3(nome, 2, tmp_path)
    assert ok2 and sorted(publica.baixados[-1]) == [5, 8]
    # 23/12/2026: a pasta pública nova só traz o que faltava; os binários da anterior ficam e são achados pelo conteúdo
    from compliance_agent.aplicacao.estagios import binario_onde as BO
    for _doc, sha, _arq in comp["versoes"]:
        p = BO.buscar(con, sha, tmp_path)
        assert p is not None and "_anteriores" in p.parts, "o PDF da captura anterior se perdeu"


def test_apurar_leva_o_motivo_do_documento_pulado(tmp_path):
    """9/12/2026: 20 capturas em falhou_efeito com 1 documento faltando e o motivo perdido no stdout da captura."""
    import json
    docs = arvore_falsa(2)
    out = _manifesto(tmp_path, docs, ok={0}, donos={"000.pdf": "500000"})
    man = json.loads((out / "manifest.json").read_text())
    man["docs"][1]["motivo"] = "sem texto (0 car.; via=None, anexo=0 bytes)"
    (out / "manifest.json").write_text(json.dumps(man))
    ap = C.apurar(out, ja_tinha=set(), restritos=set())
    assert ap["omitidos"][0]["motivo"].startswith("sem texto")


@precisa_pg
def test_documento_que_nunca_vem_vira_irrecuperavel_na_terceira_tentativa(pg, monkeypatch, tmp_path):  # noqa: F811
    """14/12/2026: anexo sem texto extraível/sem link deixava a captura em `falhou_efeito` para sempre. Depois de 3
    aquisições em que foi TENTADO, ele segue declarado omitido (com o motivo) e a conferência fecha."""
    con, nome = pg
    motivo = "sem texto (0 car.; via=None, anexo=0 bytes): tipo sem texto extraível (content-type application/zip)"
    nav = SEIFalso(arvore_falsa(6), sem_texto={4: motivo})
    monkeypatch.setattr(A, "obter_navegador", lambda: nav)
    _e2(nav, nome, 1)
    r1, ok1 = _e3(nome, 1, tmp_path)
    assert not ok1 and r1.efeito["conferencia"]["faltas_recontadas"] == 1
    assert r1.efeito["conferencia"]["irrecuperaveis"] == 0
    r2, ok2 = _e3(nome, 2, tmp_path)
    assert not ok2 and r2.efeito["conferencia"]["faltas_recontadas"] == 1
    r3, ok3 = _e3(nome, 3, tmp_path)
    assert ok3 and r3.efeito["conferencia"]["irrecuperaveis"] == 1 and r3.efeito["conferencia"]["faltas_recontadas"] == 0
    assert r3.efeito["omitidos"] == 1                                      # continua declarado


@precisa_pg
def test_sei_diz_que_nao_ha_anexo_fecha_na_primeira(pg, monkeypatch, tmp_path):  # noqa: F811
    """24/12/2026: «Documento não contém anexo.» é resposta do SEI (o órgão não subiu o arquivo), não falha de captura."""
    con, nome = pg
    motivo = "sem texto (0 car.; via=None, anexo=0 bytes): placeholder sem link de download (27 car. no frame, 0 links)"
    nav = SEIFalso(arvore_falsa(6), sem_texto={4: motivo + ": «Documento não contém anexo.»"})
    monkeypatch.setattr(A, "obter_navegador", lambda: nav)
    _e2(nav, nome, 1)
    r, ok = _e3(nome, 1, tmp_path)
    c = r.efeito["conferencia"]
    assert ok and c["irrecuperaveis"] == 1 and c["faltas_recontadas"] == 0 and r.efeito["omitidos"] == 1
    falta = {o["doc_id"] for (d,) in con.execute("SELECT detalhe->'omitidos' FROM aquisicao") for o in d or []}
    proc = con.execute("SELECT detalhe->>'processo' FROM aquisicao WHERE fonte = 'sei:e3' LIMIT 1").fetchone()[0]
    assert C.motivos_irrecuperaveis(con, proc, falta) == dict.fromkeys(falta, C.SEM_ANEXO) and falta
    assert C.motivos_irrecuperaveis(con, proc, {"sei:0"}) == {}


@precisa_pg
def test_pdf_cortado_na_origem_para_de_ser_pedido_na_terceira_captura_igual(pg, monkeypatch, tmp_path):  # noqa: F811
    """30/12/2026: três PDFs que o SEI entrega sem o fim; cada captura trazia os mesmos bytes e reprovava."""
    con, nome = pg
    nav = SEIFalso(arvore_falsa(6))
    monkeypatch.setattr(A, "obter_navegador", lambda: nav)
    _e2(nav, nome, 1)
    _r, ok = _e3(nome, 1, tmp_path)
    assert ok
    proc, doc, sha = con.execute("SELECT processo, doc_id, sha256 FROM versoes ORDER BY doc_id LIMIT 1").fetchone()
    con.execute("INSERT INTO transformacao(processo, doc_id, tipo, entrada_sha, saida_sha, parametros) VALUES (%s, %s, 'texto_nativo', %s, 'x', "
                "'{\"perfil\": \"invalida\", \"invalido\": \"PDF cortado na transferência (sem o marcador de fim)\"}')", (proc, doc, sha))
    assert C.motivos_irrecuperaveis(con, proc, {doc}) == {}
    fechou = [_e3(nome, f, tmp_path)[1] for f in (2, 3, 4)]
    assert fechou == [False, False, True]
    assert C.motivos_irrecuperaveis(con, proc, {doc})[doc].startswith(C.CORTADO)


@precisa_pg
def test_janela_esgotada_nao_conta_como_tentativa(pg, monkeypatch, tmp_path):  # noqa: F811
    con, nome = pg
    nav = SEIFalso(arvore_falsa(6), sem_texto={4: "não tentado: janela da captura esgotada — a próxima passada retoma"})
    monkeypatch.setattr(A, "obter_navegador", lambda: nav)
    _e2(nav, nome, 1)
    for f in (1, 2, 3, 4):
        r, ok = _e3(nome, f, tmp_path)
    assert not ok and r.efeito["conferencia"]["irrecuperaveis"] == 0


def test_processo_anexado_na_arvore_publica_nao_reprova_o_complemento(monkeypatch, tmp_path):
    """26/12/2026: a pública lista o processo ANEXADO como linha da árvore, sem link (1.361 linhas em 484 processos); a captura
    completa ficava reprovada para sempre. O documento com link que não veio continua reprovando."""
    out = tmp_path / "integra_x__publica"
    out.mkdir()
    docs = [{"i": 0, "titulo": "Ofício (129344601)", "id_documento": "p129344601", "ok": True},
            {"i": 1, "titulo": "Administrativo: Correspondência (SEI-080007/001406/2024)",
             "id_documento": "pSEI-080007/001406/2024", "ok": False, "restrito": True}]
    (out / "manifest.json").write_text(json.dumps({"docs": docs}))

    class Con:
        def execute(self, sql, par=()):
            if "count(*)" in sql:
                r = [(0,)]
            else:
                r = [({},)] if "FROM aquisicao" in sql else []
            return type("R", (), {"fetchone": lambda _s: r[0] if r else None, "__iter__": lambda _s: iter(r),
                                  "fetchall": lambda _s: r})()
    monkeypatch.setattr(C, "com_binario", lambda con, p: {"sei:129344601"})
    monkeypatch.setattr(C, "restritos_da_arvore", lambda con, p: set())
    monkeypatch.setattr(A, "identidade_capturada", lambda con, p: {})
    monkeypatch.setattr(C, "irrecuperaveis", lambda con, p, f: set())
    ef = {"aquisicao_id": "e3:x", "processo": PROC, "outdir": str(out), "versoes": []}
    c = C.conferir(Con(), ef)
    assert c["ok"] and c["faltas_recontadas"] == 0, c
    docs.append({"i": 2, "titulo": "Anexo (129344602)", "id_documento": "p129344602", "ok": False})
    (out / "manifest.json").write_text(json.dumps({"docs": docs}))
    c = C.conferir(Con(), ef)
    assert not c["ok"] and c["faltas_recontadas"] == 1


@precisa_pg
def test_nome_por_posicao_cede_ao_numero_da_arvore_vigente(pg, monkeypatch, tmp_path):  # noqa: F811
    """28/12/2026, SEI-150016/133668/2025: o e-mail lido sem número ficou `pos:178`; a árvore nova trouxe o número e a captura
    reprovou para sempre por um documento que já tinha."""
    con, nome = pg
    docs = arvore_falsa(6)
    com_numero = docs[4]["t"]
    docs[4]["t"] = "E-mail Correção da NF"
    nav = SEIFalso(docs)
    monkeypatch.setattr(A, "obter_navegador", lambda: nav)
    _e2(nav, nome, 1)
    assert _e3(nome, 1, tmp_path)[1]
    docs[4]["t"] = com_numero                                              # a árvore vigente passa a trazer o número…
    _e2(nav, nome, 2)
    docs[4]["t"] = "E-mail Correção da NF"                                 # …e a da captura segue sem ele
    r, ok = _e3(nome, 2, tmp_path)
    assert ok, r.efeito["conferencia"]
    assert "sei:90000004" in {k for k, *_ in r.efeito["versoes"]} and r.efeito["omitidos"] == 0


@precisa_pg
def test_documento_que_a_via_nem_lista_e_declarado_omitido(pg, monkeypatch, tmp_path):  # noqa: F811
    """28/12/2026: a árvore vigente (da pesquisa pública) tinha um anexo que a logada não mostra; nada era declarado e a
    captura reprovava sem fim."""
    con, nome = pg
    nav = SEIFalso(arvore_falsa(6))
    monkeypatch.setattr(A, "obter_navegador", lambda: nav)
    _e2(nav, nome, 1)
    nav.docs = nav.docs[:5]
    r1, ok1 = _e3(nome, 1, tmp_path)
    assert not ok1 and r1.efeito["omitidos"] == 1
    _e3(nome, 2, tmp_path)
    r3, ok3 = _e3(nome, 3, tmp_path)
    assert ok3 and r3.efeito["conferencia"]["irrecuperaveis"] == 1 and r3.efeito["omitidos"] == 1
