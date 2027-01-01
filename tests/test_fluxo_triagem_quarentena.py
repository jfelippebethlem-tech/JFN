# -*- coding: utf-8 -*-
"""Triagem automática da quarentena (remédio `quarentena`): cada regra com controle positivo E negativo, tirados dos
casos reais da triagem manual de 4/12/2026."""
import json

from compliance_agent.fluxo import remedios
from compliance_agent.fluxo import triagem_quarentena as TQ
from compliance_agent.fluxo.triagem_quarentena import MAX_REABERTURAS, classificar
from tests.fluxo_pg import con, esquema_tmp, precisa_pg  # noqa: F401 — esquema temporário do fluxo
from tests.test_estagio_texto import pg  # noqa: F401 — esquema temporário com captura e texto

AG = "legado:e2_semear:agenda:e2_semear:2026-12-04T13:25:00+00:00"


def test_r1_superado_so_rotina_de_agenda_com_feito_posterior():
    assert classificar("legado:e2_semear", AG, "rc=-15 ", 0, True) == "R1_superado"
    assert classificar("legado:vinculo_ob_modelo", "legado:vinculo_ob_modelo:religar:2026-11-24", "rc=[1]", 0, True) \
        == "R1_superado"                                         # disparo único do religar (O9.0), já refeito pela agenda
    # negativo: sem execução posterior boa é defeito VIVO (a folha do Estado: 8 dias, 0/83) — fica para gente
    assert classificar("legado:folha_estado_historico", AG, "rc=[1] (ver log)", 0, False) is None
    # negativo: chave fixa (rotina por evento) não é «superada» por outro job do tipo — ela é que recebe o evento
    assert classificar("legado:siafe_status_releitura", "legado:siafe_status_releitura", "rc=[1]", 0, True) \
        == "R8_rotina_unica"                                     # 24/12/2026: volta à fila, não é cancelada


def test_r2_trava_ocupada():
    e = "FalhaTransitoria: trava pcrj_sei_ingest.lock ocupada (a rotina já roda fora deste job)"
    assert classificar("legado:pcrj_sei_ingest", "legado:pcrj_sei_ingest", e, 0, False) == "R2_trava_ocupada"
    assert classificar("legado:x", "legado:x:agenda:x", "trava aberta normalmente", 0, False) is None


def test_r3_transitorio_com_teto_de_reaberturas():
    ch = "texto:030001/070864/2026|sei:145750696|29f323be53f5a218"
    assert classificar("texto", ch, "rc=124 /…/fitz FutureWarning", 0, False) == "R3_transitorio"
    assert classificar("capturar", "capturar:x", "ssh: connect to host N port 22: Connection timed out", 1, False) \
        == "R3_transitorio"
    for e in ("Page.goto: net::ERR_SOCKET_NOT_CONNECTED at https://sei.rj.gov.br/sip/", "OSError: [Errno 28] No space left on device"):
        assert classificar("capturar", "capturar:x", e, 0, False) == "R3_transitorio"
    # teto: na MAX_REABERTURAS-ésima volta à quarentena, fica para gente (nunca laço)
    assert classificar("texto", ch, "rc=124", MAX_REABERTURAS, False) is None
    # negativo: erro de conteúdo não é transitório
    assert classificar("texto", ch, "Traceback … KeyError: 'docs'", 0, False) is None
    # rotina de agenda transitória NÃO reabre: o próximo horário roda e o R1 encerra a linha antiga
    assert classificar("legado:e2_semear", AG, "rc=-15 ", 0, False) is None


def test_r3_rotina_que_perdeu_o_lease_volta_uma_vez_se_nao_houve_outro_disparo():
    """23/12/2026: o backup diário morreu com «lease vencido» e o dia ficaria sem cópia."""
    e = "lease vencido com vm1"
    assert classificar("legado:e2_semear", AG, e, 0, False, ultima=True) == "R3_transitorio"
    assert classificar("legado:e2_semear", AG, e, 1, False, ultima=True) is None       # uma vez só
    assert classificar("legado:e2_semear", AG, e, 0, False) is None                    # já houve disparo mais novo
    assert classificar("legado:e2_semear", AG, "rc=1 KeyError", 0, False, ultima=True) is None
    assert classificar("legado:e2_semear", AG, e, 0, True, ultima=True) == "R1_superado"


def test_nunca_toca_fora_de_alcance_nem_conteudo_nem_decisao_do_dono():
    for e in ("[fora_de_alcance] 350019/034297/2026: SEI respondeu RESTRITO … rc=124",
              "330001/000619/2026 sei:134000311: 161.pdf não é a versão 40fc1b8e08ca",
              "integra_330001_000437_2025/007.pdf: sha256 diferente do declarado na migração",
              "calibrar: fonte de conferidos inexistente (None; use --fonte ou JFN_CALIBRAR_FONTE)"):
        assert classificar("arvore", "arvore:p", e, 0, True) is None, e


def test_registrado_como_remedio_do_e18():
    assert "quarentena" in remedios.REMEDIOS


def test_r3_queda_de_conexao_do_navegador_e_do_tls():
    """9/12/2026: rajada de logins após religar E2/E3 fez o SEI fechar as conexões do it-campo por ~10 min; as
    capturas foram à quarentena com ERR_CONNECTION_CLOSED / UNEXPECTED_EOF e nenhuma regra as reabria."""
    for e in ("navegação ao login falhou: Page.goto: net::ERR_CONNECTION_CLOSED at https://sei.rj.gov.br/sip/login.php",
              "httpx.ConnectError: [SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol",
              "net::ERR_CONNECTION_RESET", "net::ERR_TIMED_OUT", "curl: (35) Send failure: Broken pipe"):
        assert classificar("capturar", "capturar:080001/001849/2025", e, 0, False) == "R3_transitorio", e
    # negativo: leitura que abriu a sessão e não achou a árvore é ambígua — fica para gente
    assert classificar("capturar", "capturar:x", "login OK\nSEM ÁRVORE (processo não abriu) abrir_processo=falhou",
                       0, False) is None


def test_r3_hd_desmontado_apos_reinicio():
    """9/12/2026: o it-campo reiniciou, /mnt/f (HD2) ficou «No such device» e 643 confirmar_ocr foram à quarentena;
    remontado o HD, o trabalho é o mesmo — volta à fila."""
    e = "OSError: [Errno 19] No such device: '/mnt/f/JFN-Frio/sei_pdfs/integra_020001_000625_2026/017.pdf'"
    assert classificar("confirmar_ocr", "confirmar_ocr:x", e, 0, False) == "R3_transitorio"
    assert classificar("confirmar_ocr", "confirmar_ocr:x", e, 2, False) is None   # teto de reaberturas vale


def test_r3_queda_da_gpu_e_transitorio_declarado_pelo_codigo():
    """11/12/2026: TDR da GPU do it-campo (09/12) — OCR com CUDA 700, leases vencidos e `confirmar_ocr` que o próprio
    localizar_pdf marcou «tento de novo» ficaram «só por gente» (o triador não lia a marca)."""
    for e in ['PP-OCRv6: HTTP 500: {"erro": "OSError: (External) CUDA error(700), an illegal memory access"',
              "lease vencido com itcampo",
              "RuntimeError: integra_x/050.pdf: cópia com o sha certo indexada em itcampo:/mnt/f/…, fora de alcance agora "
              "(HD desligado?) — tento de novo",
              "integra_x/1.pdf: PDF não está em nenhuma raiz nem na porta única (HD desligado?)"]:
        assert classificar("ocr", "ocr:x", e, 0, False) == "R3_transitorio", e
        assert classificar("ocr", "ocr:x", e, MAX_REABERTURAS, False) is None, e      # teto: nunca laço
    # negativo: sha diferente sem cópia certa continua permanente, mesmo citando o HD
    assert classificar("confirmar_ocr", "c:x", "sha256 diferente do declarado (HD desligado?)", 0, False) is None


def test_r3_morte_pelo_governador_por_pressao_de_memoria():
    """16/12/2026: 31 confirmar_ocr na quarentena depois de 5 SIGKILL do governador — a pressão era do nó."""
    e = "morto pelo governador: ['cpu some 0.0 / mem full 7.2 acima da folga', 'mem full 7.2 > 5']"
    assert classificar("confirmar_ocr", "confirmar_ocr:sei:1|abc", e, 0, False) == "R3_transitorio"
    assert classificar("confirmar_ocr", "confirmar_ocr:sei:1|abc", e, MAX_REABERTURAS, False) is None


def test_rsync_queda_de_conexao_e_transitorio_mas_arquivo_ausente_nao():
    from compliance_agent.fluxo.triagem_quarentena import classificar
    erro = "binário a34605fa9718 não está no disco; rsync falhou: vm2-ts rc=12 nc: connection unexpectedly closed"
    assert classificar("texto", "k", erro, 0, False) == "R3_transitorio"
    assert classificar("texto", "k", "rsync falhou: vm2-ts rc=255 ssh", 0, False) == "R3_transitorio"
    assert classificar("texto", "k", "rsync falhou: vm2-ts rc=23 partial", 0, False) is None
    sumiu = "binário 6c4c não está no disco (procurei 1) nem no índice; rsync falhou: vm2-ts rc=23 nc error\nBroken pipe (32)"
    assert classificar("texto", "k", sumiu, 0, False) is None and classificar("texto", "k", sumiu, 0, False, True)
    assert classificar("texto", "k", erro, 2, False) is None          # teto de reaberturas


def test_r4_reabre_so_quando_o_indice_sabe_onde_esta():
    e = "150016/013211/2026 sei:149270614: 701.pdf não é a versão 50661b526942 (sha256 diferente)"
    assert classificar("texto", "texto:x", e, 0, False) is None                      # sem índice: fica para gente
    assert classificar("texto", "texto:x", e, 0, False, True) == "R4_binario_achado"
    assert classificar("texto", "texto:x", e, MAX_REABERTURAS, False, True) is None  # nunca laço
    assert classificar("arvore", "arvore:x", "[fora_de_alcance] RESTRITO", 0, False, True) is None


def test_conferencia_que_falhou_volta_e_resposta_vazia_do_sei_tambem():
    """22/12/2026: 145 `falhou_efeito` nunca eram triados; 28 árvores presas por página vazia da consulta pública."""
    e = 'efeito não conferido: {"lateral_sha": false, "ok": false}'
    assert classificar("texto", "texto:x", e, 0, False, estado="falhou_efeito") == "R5_conferencia"
    assert classificar("texto", "texto:x", e, MAX_REABERTURAS, False, estado="falhou_efeito") is None     # nunca laço
    assert classificar("observar", "observar:x", e, 0, False, estado="falhou_efeito") is None
    assert classificar("texto", "texto:x", e, 0, False) is None                       # em quarentena, segue com gente
    vazia = "json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)"
    assert classificar("arvore", "arvore:x", vazia, 0, False) == "R3_transitorio"


@precisa_pg
def test_r6_pede_a_recaptura_uma_vez_e_so_do_que_nao_existe_em_lugar_nenhum(pg):  # noqa: F811
    con, nome = pg
    sha = {k: k * 64 for k in "abcdef0"}
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de) VALUES "
                "('P', 'sei:a', %s, 0, 'sei:e3', '2026-11-01', 'binario')", (sha["0"],))     # a: há uma versão mais ANTIGA
    for k in "abcde":                               # a perdido · b no índice · c no frio · d com versão nova · e já pedido
        con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de) VALUES "
                    "('P', %s, %s, 0, 'sei:e3', '2026-12-01', 'binario')", (f"sei:{k}", sha[k]))
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de) VALUES "
                "('P', 'sei:d', %s, 0, 'sei:e3', '2026-12-02', 'binario')", (sha["f"],))
    con.execute("INSERT INTO binario_onde(sha256, no, caminho, fonte) VALUES (%s, 'vm2', '/x', 'e3')", (sha["b"],))
    con.execute("INSERT INTO arquivamento(processo, doc_id, sha256, md5, bytes, destino, chave, origem, apagado, job_chave, "
                "ficha) VALUES ('P', 'sei:c', %s, 'm', 1, 'porta_unica', 'k', '/y', true, 'j', 1)", (sha["c"],))
    con.execute("INSERT INTO recaptura_pedida(processo, doc_id, motivo) VALUES ('P', 'sei:e', 'binário perdido')")
    erro = "P sei:a: binário aaaa não está no disco (procurei 1) nem no índice de onde está cada binário (binario_onde)"
    linhas = [(i, "texto", f"texto:P|sei:{k}|{k * 16}", erro, 0, False, sha[k], "quarentena") for i, k in enumerate("abcde")]
    reabertas = []
    assert TQ.pedir_recapturas(con, linhas, lambda c, p: reabertas.append(p), nome) == 1 and reabertas == ["P"]
    assert con.execute("SELECT doc_id FROM recaptura_pedida ORDER BY 1").fetchall() == [("sei:a",), ("sei:e",)]
    assert TQ.pedir_recapturas(con, linhas, lambda c, p: reabertas.append(p), nome) == 0 and reabertas == ["P"]   # sem laço
    assert classificar("texto", linhas[0][2], erro, 0, False, True) == "R4_binario_achado"     # voltou: o job anda sozinho
    # 25/12/2026: o original perdido no arquivamento e na conferência do OCR também se pede
    for k, tipo, dito in (("7", "arquivar", "P sei:7: 7.pdf não é a versão 77 (sha256 diferente)"),
                          ("8", "confirmar_ocr", "sha256 diferente do declarado na migração (nenhuma cópia com o sha certo)")):
        con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de) VALUES "
                    "('P', %s, %s, 0, 'sei:e3', '2026-12-01', 'binario')", (f"sei:{k}", k * 64))
        preso = [(9, tipo, f"{tipo}:P|sei:{k}|{k * 16}", dito, 0, False, k * 64, "quarentena")]
        assert TQ.pedir_recapturas(con, preso, lambda c, p: reabertas.append(p), nome) == 1


@precisa_pg
def test_r7_fecha_so_o_trabalho_de_versao_antiga_com_a_atual_andando(pg):  # noqa: F811
    """23/12/2026: 82 de 222 presos eram de PDFs que o SEI já reentregou; a peça seguia pela versão nova."""
    con, nome = pg
    for doc, sha, em in (("a", "1", "01"), ("a", "2", "02"), ("b", "1", "01"), ("b", "2", "02"), ("c", "1", "01")):
        con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de) VALUES "
                    "('P', %s, %s, 0, 'sei:e3', %s, 'binario')", (f"sei:{doc}", sha * 64, f"2026-12-{em}"))
    con.execute(f"INSERT INTO {nome}.jobs(tipo, chave, estado, criado_em) VALUES ('texto', %s, 'feito', now())", (f"texto:P|sei:a|{'2' * 16}",))
    con.execute(f"SET search_path TO {nome}, public")
    linhas = [(1, "confirmar_ocr", f"confirmar_ocr:P|sei:a|{'1' * 16}", "x", 0, False, None, "quarentena"),   # superada
              (2, "texto", f"texto:P|sei:a|{'2' * 16}", "x", 0, False, None, "quarentena"),                   # é a atual
              (3, "texto", f"texto:P|sei:b|{'1' * 16}", "x", 0, False, None, "quarentena"),                   # nova sem caminho
              (4, "texto", f"texto:P|sei:c|{'1' * 16}", "x", 0, False, None, "quarentena"),                   # única versão
              (5, "ocr", f"ocr:P|sei:a|{'1' * 16}", "x", 0, False, None, "falhou_efeito")]
    assert TQ._superadas(con, linhas, nome) == {1}


@precisa_pg
def test_r7_fecha_a_copia_perdida_so_se_ha_outra_do_mesmo_documento_localizada_e_lida(pg):  # noqa: F811
    """23/12/2026: 40 documentos baixados pelas duas vias; a 2ª cópia sumiu e o trabalho dela ficava preso para sempre."""
    con, nome = pg
    # doc: (id da cópia lida, id da perdida, lida localizada?, texto feito?, arquivo também ligado a outro documento?)
    casos = {"a": ("77", "p1", True, True, False), "b": ("77", "77", True, True, False), "c": ("77", "88", True, True, False),
             "d": ("77", "p1", False, True, False), "e": ("77", "p1", True, False, False), "f": ("77", "p1", True, True, True)}
    con.execute(f"SET search_path TO {nome}, public")
    linhas = []
    for i, (k, (lida, perdida, onde, feito, trocado)) in enumerate(casos.items()):
        velha, nova = k * 64, f"{i}" * 64
        for doc, sha, idd, em in ((k, velha, lida, "01"), (k, nova, perdida, "02"), *([("z", velha, "9", "01")] if trocado else [])):
            con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, id_documento) VALUES "
                        "('P', %s, %s, 0, 'sei:e3', %s, 'binario', %s)", (f"sei:{doc}", sha, f"2026-12-{em}", idd))
        if onde:
            con.execute("INSERT INTO binario_onde(sha256, no, caminho, fonte) VALUES (%s, 'vm2', %s, 'e3')", (velha, f"/{k}"))
        if feito:
            con.execute("INSERT INTO jobs(tipo, chave, estado, criado_em) VALUES ('texto', %s, 'feito', now())",
                        (f"texto:P|sei:{k}|{velha[:16]}",))
        linhas.append((i, "texto", f"texto:P|sei:{k}|{nova[:16]}", "x", 0, False, nova, "quarentena"))
    assert TQ._superadas(con, linhas, nome) == {0, 1}
    con.execute("INSERT INTO binario_onde(sha256, no, caminho, fonte) VALUES (%s, 'vm2', '/n', 'e3')", ("0" * 64,))
    assert TQ._superadas(con, linhas, nome) == {1}              # a cópia «perdida» apareceu: o trabalho segue


@precisa_pg
def test_r9_manda_ler_a_copia_guardada_quando_a_pedida_se_perdeu(pg):  # noqa: F811
    """24/12/2026: 902 documentos com o PDF guardado e o trabalho preso na página pública que foi sobrescrita."""
    con, nome = pg
    con.execute(f"SET search_path TO {nome}, public")
    erro = "P x: binário aaaa não está no disco (procurei 2) nem no índice de onde está cada binário (binario_onde)"
    # doc: [(sha, id, dia, localizada?)] das outras cópias; job já existente da 1ª; arquivo ligado a outro documento?
    casos = {"a": ([("1", "77", "01", True), ("2", "p1", "02", True)], None, False),        # PDF antes da página, mesmo mais velho
             "b": ([("3", "77", "01", False)], None, False), "c": ([("4", "77", "01", True)], "feito", False),
             "d": ([("5", "77", "01", True)], None, True), "e": ([("6", "p1", "01", True)], None, False),
             "f": ([("7", "77", "01", True)], "quarentena", False)}
    linhas = []
    for i, (k, (outras, job, trocado)) in enumerate(casos.items()):
        perdida = k * 64
        for doc, sha, idd, em in [(k, perdida, "p1", "09"), *[(k, s * 64, d, e) for s, d, e, _ in outras],
                                  *([("z", outras[0][0] * 64, "9", "01")] if trocado else [])]:
            con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, id_documento) VALUES "
                        "('P', %s, %s, 0, 'sei:e3', %s, 'binario', %s)", (f"sei:{doc}", sha, f"2026-12-{em}", idd))
        for s, _, _, onde in outras:
            if onde:
                con.execute("INSERT INTO binario_onde(sha256, no, caminho, fonte) VALUES (%s, 'vm2', %s, 'e3')", (s * 64, f"/{s}"))
        if job:
            con.execute("INSERT INTO jobs(tipo, chave, estado, criado_em) VALUES ('texto', %s, %s, now())",
                        (f"texto:P|sei:{k}|{outras[0][0] * 16}", job))
        linhas.append((i, "texto", f"texto:P|sei:{k}|{perdida[:16]}", erro, 0, False, perdida, "quarentena"))
    pedidos = []
    assert TQ.ler_outra_copia(con, linhas, lambda c, *x: pedidos.append(x), nome) == 2
    assert pedidos == [("P", "sei:a", "1" * 64), ("P", "sei:e", "6" * 64)]


@precisa_pg
def test_r7_fecha_o_trabalho_da_ligacao_desfeita_so_se_a_peca_tem_outro_dono(pg):  # noqa: F811
    """23/12/2026: 23 cópias de 260001/000010/2026 presas por uma ligação peça × documento que já tinha sido corrigida."""
    con, nome = pg
    con.execute(f"SET search_path TO {nome}, public")
    # a: separada, com o dono certo · b: separada, sem dono nenhum · c: separada e religada ao mesmo documento · d: nunca separada
    linhas = []
    for i, (k, separada, donos) in enumerate((("a", True, ["z"]), ("b", True, []), ("c", True, ["c", "z"]), ("d", False, ["z"]))):
        sha = k * 64
        if separada:
            con.execute("INSERT INTO versoes_trocadas(processo, doc_id, sha256, dono, linha) VALUES ('P', %s, %s, 'sei:z', '{}')", (f"sei:{k}", sha))
        for d in donos:
            con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de) VALUES "
                        "('P', %s, %s, 0, 'sei:e3', '2026-12-01', 'binario')", (f"sei:{d}", sha))
        linhas.append((i, "arquivar", f"arquivar:P|sei:{k}|{sha[:16]}", "sem aquisição no PG", 0, False, sha, "quarentena"))
    assert TQ._superadas(con, linhas, nome) == {0}


def test_recaptura_do_que_se_perdeu_vai_na_frente_da_fila(monkeypatch):
    from compliance_agent.fluxo import fila
    visto = {}
    monkeypatch.setattr(fila, "enfileirar", lambda con, tipo, chave, payload, **k: visto.update(k, tipo=tipo, payload=payload))
    TQ._reabrir_arvore(None, "330003/001724/2026")
    assert visto["prioridade"] == TQ.PRIORIDADE_PERDIDO and visto["reabrir"] and visto["payload"]["origem"] == "binario_perdido"


def test_rotina_de_linha_unica_volta_ate_o_teto():
    """A releitura das OBs (chave = tipo, sem agenda) ficou em quarentena de 18 a 24/12/2026 sem ninguém reabrir."""
    r = "legado:siafe_status_releitura"
    assert classificar(r, r, "rc=[2] (ver log)", 0, False) == "R8_rotina_unica"
    assert classificar(r, r, "rc=[2] (ver log)", MAX_REABERTURAS, False) is None
    assert classificar(r, r + ":agenda:x:2026-12-20T07:00", "rc=[2]", 0, False) is None
    assert classificar(r, r, "[fora_de_alcance] restrito", 0, False) is None


@precisa_pg
def test_r10_encerra_so_o_documento_que_o_orgao_nunca_subiu(pg):  # noqa: F811
    """24/12/2026: 121875972, 127809761 e 148967523 respondem «não contém anexo» e o trabalho ficava preso como arquivo perdido."""
    con, nome = pg
    con.execute(f"SET search_path TO {nome}, public")
    erro, vazio = "P d: binário x não está no disco (procurei 1)", "placeholder sem link de download (27 car. no frame, 0 links)"
    omit = [{"doc_id": "sei:a", "motivo": vazio}, {"doc_id": "sei:b", "motivo": "download HTTP 500"},
            {"doc_id": "sei:c", "motivo": vazio}]
    con.execute("INSERT INTO aquisicao(id, fonte, detalhe) VALUES ('q1', 'sei:e3', %s)",
                (json.dumps({"processo": "P", "omitidos": omit}),))
    con.execute("INSERT INTO binario_onde(sha256, no, caminho, fonte) VALUES (%s, 'vm2', '/c', 'e3')", ("c" * 64,))
    linhas = [(i, "texto", f"texto:P|sei:{k}|{k * 16}", erro, 0, False, k * 64, "quarentena") for i, k in enumerate("abcd")]
    linhas.append((9, "texto", f"texto:P|sei:a|{'e' * 16}", "KeyError", 0, False, "e" * 64, "quarentena"))   # defeito nosso
    assert TQ._sem_anexo(con, linhas, nome) == {0}                    # b: falha nossa; c: a cópia existe; d: ninguém disse nada


def test_r11_word_antigo_volta_so_para_a_vm1():
    from compliance_agent.aplicacao.estagios.texto import SO_NA_VM1
    e = f"122847649.html: arquivo do Office de 90 bytes sem texto legível — {SO_NA_VM1}"
    assert classificar("texto", "texto:P|a|b", e, 0, False) == "R11_word_antigo"
    assert classificar("texto", "texto:P|a|b", e, MAX_REABERTURAS, False) is None
    assert classificar("texto", "texto:P|a|b", e.split(" — ")[0], 0, False) is None      # a VM-1 também não leu


@precisa_pg
def test_triar_aplica_r10_com_o_motivo_e_r11_com_a_maquina(con, monkeypatch):  # noqa: F811
    from compliance_agent.aplicacao.estagios.capturar import SEM_ANEXO
    from compliance_agent.aplicacao.estagios.texto import SO_NA_VM1
    from compliance_agent.fluxo import fila
    for k, e in (("a", "não está no disco (procurei 1)"), ("b", f"x.html: sem texto legível — {SO_NA_VM1}")):
        fila.enfileirar(con, "texto", f"texto:P|{k}|1", {"nos": ["itcampo"]})
        con.execute("UPDATE jobs SET estado = 'quarentena', erro_resumo = %s, concluido_em = now() - interval '1 day' "
                    "WHERE chave = %s", (e, f"texto:P|{k}|1"))
    ida = con.execute("SELECT id FROM jobs WHERE chave = 'texto:P|a|1'").fetchone()[0]
    monkeypatch.setattr(TQ, "_sem_anexo", lambda c, linhas: {ida})
    assert TQ.triar(con, aplicar=True)["por_regra"] == {"R10_sem_anexo": 1, "R11_word_antigo": 1}
    a, b = con.execute("SELECT estado, erro_resumo, payload FROM jobs ORDER BY chave").fetchall()
    assert a[0] == "cancelado" and SEM_ANEXO in a[1]
    assert b[0] == "fila" and b[2]["nos"] == ["vm1"]


def test_r13_arquivo_com_senha_antigo_ganha_a_marca_uma_vez():
    e = "011.pdf: PDF com senha; só abre com a senha de quem o emitiu"
    assert classificar("texto", "texto:P|a|b", e, 0, False) == "R13_com_senha"
    assert classificar("texto", "texto:P|a|b", "[fora_de_alcance] " + e, 0, False) is None
    assert classificar("texto", "texto:P|a|b", "011.pdf: não abre como documento", 0, False) is None


def test_disparo_de_rotina_que_saiu_do_yaml_ou_ja_rodou_depois_e_encerrado():
    erro = "rotina 'x' não está no config/fluxo.yaml"
    linha = lambda i, tipo, depois: (i, tipo, f"{tipo}:agenda:x", erro, 0, depois, None, "quarentena")  # noqa: E731
    assert TQ._rotina_fora_do_yaml([linha(1, "legado:rotina_que_nao_existe", False), linha(2, "legado:ocr_adiantar", True),
                                    linha(3, "legado:ocr_adiantar", False)]) == {1, 2}


@precisa_pg
def test_r12_volta_uma_vez_por_leitor_e_o_word_vai_so_a_vm1(con):  # noqa: F811
    from compliance_agent.aplicacao.estagios.texto import SO_NA_VM1
    from compliance_agent.fluxo import fila
    casos = {"a": "FzErrorFormat: code=7: cycle in page tree", "b": f"x.html: sem texto legível — {SO_NA_VM1}",
             "c": "KeyError: 'docs'", "d": "011.pdf: PDF com senha; só abre com a senha de quem o emitiu"}
    for k, e in casos.items():
        fila.enfileirar(con, "texto", f"texto:P|{k}|1", {"nos": ["itcampo"]})
        con.execute("UPDATE jobs SET estado = 'quarentena', erro_resumo = %s, concluido_em = now() - interval '1 day', "
                    "payload = payload || %s::jsonb WHERE chave = %s",
                    (e, json.dumps({"triagem": {"n": MAX_REABERTURAS, "em": "2999-01-01"}}), f"texto:P|{k}|1"))
    assert TQ.triar(con, aplicar=True)["por_regra"] == {"R12_leitor_novo": 2, "R13_com_senha": 1}
    a, b, c, d = con.execute("SELECT estado, erro_resumo, payload FROM jobs ORDER BY chave").fetchall()
    assert a[0] == "fila" and a[2]["leitor"] == TQ.LEITOR and "so_nos" not in a[2]
    assert b[0] == "fila" and b[2]["nos"] == b[2]["so_nos"] == ["vm1"]
    assert c[0] == "quarentena" and d[0] == "quarentena" and d[1].startswith("[fora_de_alcance] ")
    con.execute("UPDATE jobs SET estado = 'quarentena', erro_resumo = %s, concluido_em = now() - interval '1 day' "
                "WHERE chave = 'texto:P|a|1'", (casos["a"],))
    assert "R12_leitor_novo" not in TQ.triar(con, aplicar=True)["por_regra"]          # sem laço


@precisa_pg
def test_r14_reabre_a_arvore_uma_vez_quando_so_a_publica_atendeu(pg):  # noqa: F811
    con, nome = pg
    con.execute(f"SET search_path TO {nome}, public")
    for doc, sha, idd in (("a", "1", "77"), ("a", "2", "p1"), ("b", "3", "88"), ("b", "4", "88")):
        con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, id_documento) VALUES "
                    "('P', %s, %s, 0, 'sei:e3', '2026-12-01', 'binario', %s)", (f"sei:{doc}", sha * 64, idd))
    for s in "24":                                  # «a»: só a pública guardada · «b»: outra cópia da logada guardada
        con.execute("INSERT INTO binario_onde(sha256, no, caminho, fonte) VALUES (%s, 'vm2', %s, 'e3')", (s * 64, f"/{s}"))
    for doc in "ab":
        con.execute("INSERT INTO recaptura_pedida(processo, doc_id, motivo) VALUES ('P', %s, 'binário perdido')", (f"sei:{doc}",))
    con.execute("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS payload jsonb NOT NULL DEFAULT '{}'")   # a fila do apoio é mínima
    linhas = []
    for doc, s in (("a", "1"), ("b", "3")):
        ch = f"arquivar:P|sei:{doc}|{s * 16}"
        jid = con.execute("INSERT INTO jobs(tipo, chave, estado, criado_em) VALUES ('arquivar', %s, 'quarentena', now()) "
                          "RETURNING id", (ch,)).fetchone()[0]
        linhas.append((jid, "arquivar", ch, "1.pdf não é a versão 11 (sha256 diferente)", 0, False, s * 64, "quarentena"))
    reabertas = []
    assert TQ.recapturar_logada(con, linhas, lambda c, p: reabertas.append(p), nome) == 1 and reabertas == ["P"]
    assert TQ.recapturar_logada(con, linhas, lambda c, p: reabertas.append(p), nome) == 0 and reabertas == ["P"]


@precisa_pg
def test_r15_rele_uma_vez_o_que_a_regra_anterior_descartou(pg):  # noqa: F811
    con, nome = pg
    con.execute(f"SET search_path TO {nome}, public")
    con.execute("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS payload jsonb NOT NULL DEFAULT '{}'")
    for col in ("tentativas int", "dono text", "prazo timestamptz", "concluido_em timestamptz", "disponivel_em timestamptz", "erro_tipo text"):
        con.execute(f"ALTER TABLE jobs ADD COLUMN IF NOT EXISTS {col}")
    # a: descartado e guardado · b: descartado, arquivo perdido · c: já relido e válido · d: nunca foi inválido
    for doc, s, perfis, guardado in (("a", "1", ["invalida"], 1), ("b", "2", ["invalida"], 0), ("c", "3", ["invalida", "nativa"], 1),
                                     ("d", "4", ["nativa"], 1)):
        for i, perfil in enumerate(perfis):
            con.execute("INSERT INTO transformacao(processo, doc_id, tipo, entrada_sha, saida_sha, parametros) VALUES "
                        "('P', %s, 'texto_nativo', %s, %s, jsonb_build_object('perfil', %s::text))", (doc, s * 64, f"t{i}", perfil))
        if guardado:
            con.execute("INSERT INTO binario_onde(sha256, no, caminho, fonte) VALUES (%s, 'vm2', %s, 'e3')", (s * 64, f"/{s}"))
        con.execute("INSERT INTO jobs(tipo, chave, estado, criado_em) VALUES ('texto', %s, 'feito', now())", (f"texto:P|{doc}|{s * 16}",))
    assert TQ.reler_invalidos(con, nome) == 1
    assert con.execute("SELECT chave FROM jobs WHERE estado = 'fila'").fetchall() == [(f"texto:P|a|{'1' * 16}",)]
    # 30/12/2026, 180001/002393/2026: quem releu ainda estava com o código antigo, e o pedido já valia como «relido pela regra nova»
    con.execute("UPDATE jobs SET estado = 'feito'")
    assert TQ.reler_invalidos(con, nome) == 1
    from compliance_agent.aplicacao.estagios.texto import REGRA_INVALIDO
    con.execute("UPDATE jobs SET estado = 'feito'")
    con.execute("UPDATE transformacao SET parametros = parametros || jsonb_build_object('regra_invalido', %s::text) WHERE doc_id = 'a'", (REGRA_INVALIDO,))
    assert TQ.reler_invalidos(con, nome) == 0                                          # leu com a regra nova e continuou inválido: sem laço


@precisa_pg
def test_r9_o_mesmo_papel_juntado_duas_vezes_e_lido(pg):  # noqa: F811
    """30/12/2026: a cópia boa estava guardada, mas ligada a dois anexos de mesmo título, e ninguém mandava ler."""
    con, nome = pg
    con.execute(f"SET search_path TO {nome}, public")
    # (título do documento preso, título do outro que tem os mesmos bytes): só o primeiro par é o mesmo papel
    pares = {"a": ("Anexo Ordens Bancárias (131247590)", "Anexo ordens bancárias (131170051)"),
             "b": ("Anexo Ordens Bancárias (131247591)", "Anexo Comprovantes (131170052)"),
             "c": ("Despacho 131247592", "Despacho 131170053"), "d": (None, None)}
    linhas = []
    for i, (k, (meu, outro)) in enumerate(pares.items()):
        perdida, boa = k * 64, str(i) * 64
        for doc, sha, idd, tit in ((k, perdida, "p1", meu), (k, boa, "77", meu), (f"z{k}", boa, "9", outro)):
            con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de, id_documento, titulo) VALUES "
                        "('P', %s, %s, 0, 'sei:e3', '2026-12-01', 'binario', %s, %s)", (f"sei:{doc}", sha, idd, tit))
        con.execute("INSERT INTO binario_onde(sha256, no, caminho, fonte) VALUES (%s, 'vm2', %s, 'e3')", (boa, f"/{i}"))
        linhas.append((i, "texto", f"texto:P|sei:{k}|{perdida[:16]}", "binário aaaa não está no disco (procurei 2)", 0, False,
                       perdida, "quarentena"))
    pedidos = []
    assert TQ.ler_outra_copia(con, linhas, lambda c, *x: pedidos.append(x), nome) == 1 and pedidos == [("P", "sei:a", "0" * 64)]
    con.execute("INSERT INTO jobs(tipo, chave, estado, criado_em) VALUES ('texto', %s, 'feito', now())", (f"texto:P|sei:a|{'0' * 16}",))
    assert TQ._superadas(con, linhas, nome) == {0}


def test_pedidos_em_serie_leem_a_configuracao_uma_vez(monkeypatch):
    """1º/01/2027: cada pedido relia o yaml da esteira (0,7 s); 682 pedidos estouravam o prazo da triagem e nada era curado."""
    from compliance_agent.fluxo import fila
    from compliance_agent.fluxo import grafo as G
    lidos, feitos, original = [], [], G.carregar
    monkeypatch.setattr(G, "carregar", lambda c=None: lidos.append(1) or original(c))
    monkeypatch.setattr(fila, "enfileirar", lambda *a, **k: feitos.append(a[2]))
    G.carregar_grafo_cache.cache_clear()
    for i in range(5):
        TQ._pedir_leitura(None, f"330003/00000{i}/2026", "sei:1", "a" * 64)
        TQ._reabrir_arvore(None, f"330003/00000{i}/2026")
    assert len(feitos) == 10 and len(lidos) == 1


@precisa_pg
def test_original_perdido_so_no_arquivamento_tambem_se_pede(pg):  # noqa: F811
    """01/01/2027, 140001/004232/2026: o E7 diz o mesmo com outras palavras e ninguém pedia o arquivo de novo."""
    con, nome = pg
    sha = "26" * 32
    con.execute("INSERT INTO versoes(processo, doc_id, sha256, chars, origem, vista_em, hash_de) VALUES "
                "('P', 'sei:z', %s, 0, 'sei:e3', '2026-12-01', 'binario')", (sha,))
    linha = (9, "arquivar", f"arquivar:P|sei:z|{sha[:16]}",
             "RuntimeError: P sei:z: original 262626262626 não está no disco e não há arquivamento", 0, False, sha, "quarentena")
    reabertas = []
    assert TQ.pedir_recapturas(con, [linha], lambda c, p: reabertas.append(p), nome) == 1 and reabertas == ["P"]


def test_folha_funda_demais_volta_com_o_leitor_novo():
    assert TQ._RX_RELER.search("RuntimeError: code=5: layer/clip nesting too deep")


@precisa_pg
def test_rotina_de_agenda_que_falhou_no_efeito_sai_quando_o_horario_seguinte_deu_certo(con):  # noqa: F811
    """01/01/2027: a falha de efeito de um horário ficava aberta para sempre, e o sensor do motor a repetia já consertada."""
    from compliance_agent.fluxo import fila
    for tipo in ("legado:a", "legado:b"):
        fila.enfileirar(con, tipo, f"{tipo}:agenda:x:1", {})
        con.execute("UPDATE jobs SET estado = 'falhou_efeito', concluido_em = now() - interval '2 day' WHERE tipo = %s", (tipo,))
    fila.enfileirar(con, "legado:a", "legado:a:agenda:x:2", {})
    con.execute("UPDATE jobs SET estado = 'feito', concluido_em = now() WHERE chave = 'legado:a:agenda:x:2'")
    assert TQ.triar(con, aplicar=True)["por_regra"] == {"R1_superado": 1}
    assert dict(con.execute("SELECT tipo, estado FROM jobs WHERE chave LIKE '%%:1'").fetchall()) == {
        "legado:a": "cancelado", "legado:b": "falhou_efeito"}
