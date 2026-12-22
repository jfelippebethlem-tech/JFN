# -*- coding: utf-8 -*-
"""Navegador FIXO por sessão (dono, 15/11/2026: "o it campo tá indo e vindo no SEI sem ser cuidadoso, apenas abrindo e
fechando tudo... faça direito" e "de um jeito que eu consiga usar o computador").

Antes: cada processo lançava um Chromium novo, logava e fechava — janelas piscando na tela do dono e um login por
processo no SEI. Agora, com SEI_CDP_URL, a captura conecta no navegador da sessão (aberto e logado), usa UMA aba e
fecha só a aba; login só quando a sessão do SEI expirou."""
from __future__ import annotations

import asyncio

import tools.sei_reader as SR


class _Pg:
    def __init__(self, url_final):
        self.url, self._final, self.fechada = "about:blank", url_final, False

    async def goto(self, url, **kw):
        self.url = self._final

    async def wait_for_timeout(self, ms):
        pass

    async def evaluate(self, js, *a):
        return True          # menu do SEI pintado (a página em si é testada em test_sei_sessao_fixa_recusada)

    async def close(self):
        self.fechada = True


class _Ctx:
    def __init__(self):
        self.rotas = []

    async def route(self, padrao, h):
        self.rotas.append(padrao)


class _B:
    def __init__(self):
        self.contexts, self.fechado = [_Ctx()], False

    async def close(self):
        self.fechado = True


class _Chromium:
    def __init__(self):
        self.cdp, self.lancou = None, False
        self.b = _B()

    async def connect_over_cdp(self, url, **kw):
        self.cdp = url
        return self.b

    async def launch(self, **kw):
        self.lancou = True
        return self.b


class _PW:
    def __init__(self):
        self.chromium = _Chromium()


def test_com_cdp_conecta_no_navegador_da_sessao_e_nao_lanca_outro(monkeypatch):
    monkeypatch.setenv("SEI_CDP_URL", "http://127.0.0.1:9301")
    pw = _PW()
    b, ctx, fixo = asyncio.run(SR.navegador_sei(pw))
    assert fixo and pw.chromium.cdp == "http://127.0.0.1:9301" and not pw.chromium.lancou
    assert ctx.rotas, "o corte do visualizador de PDF vale também no navegador fixo"


def test_fechar_no_navegador_fixo_fecha_so_a_aba(monkeypatch):
    b, pg = _B(), _Pg("x")
    asyncio.run(SR.fechar_sei(b, pg, fixo=True))
    assert pg.fechada and not b.fechado
    b2, pg2 = _B(), _Pg("x")
    asyncio.run(SR.fechar_sei(b2, pg2, fixo=False))
    assert b2.fechado


def test_ja_logado_pela_url_final():
    assert asyncio.run(SR.ja_logado(_Pg("https://sei.rj.gov.br/sei/controlador.php?acao=procedimento_controlar")))
    assert not asyncio.run(SR.ja_logado(_Pg("https://sei.rj.gov.br/sip/login.php?sigla_orgao_sistema=ERJ")))
    assert not asyncio.run(SR.ja_logado(_Pg("chrome-error://chromewebdata/")))


def test_limpeza_de_orfaos_preserva_o_navegador_fixo():
    import tools.itcampo_sei_paralelo as P
    import tools.vm_guard as G
    from pathlib import Path
    cmd = " ".join(P.comando_navegador(Path("/s/s1"), "integras", 1, "/x/chrome"))
    assert G.PRESERVE_FIXO in cmd


def _pw_com_aba_orfa(monkeypatch):
    orfa, branca = _Pg("x"), _Pg("x")
    orfa.url = "https://sei.rj.gov.br/sei/controlador.php?acao=procedimento_trabalhar"
    pw = _PW()
    pw.chromium.b.contexts[0].pages = [orfa, branca]
    monkeypatch.setattr(SR, "garantir_fixo", lambda k, exe, args=None: f"http://127.0.0.1:{9500 + k}")
    pw.chromium.executable_path = "chrome"
    return pw, orfa, branca


def test_vaga_nova_fecha_a_aba_que_um_job_morto_deixou(monkeypatch, tmp_path):
    """22/12/2026: 8 vagas livres com 7 abas órfãs no it-campo; uma ocupava 3 GB + 1,9 GB de troca."""
    monkeypatch.delenv("SEI_CDP_URL", raising=False)
    monkeypatch.setenv(SR.ENV_FIXO_VAGAS, "1")
    monkeypatch.setenv("JFN_SEI_FIXO_DIR", str(tmp_path))
    monkeypatch.setattr(SR, "_SLOT_FIXO", None)
    pw, orfa, branca = _pw_com_aba_orfa(monkeypatch)
    asyncio.run(SR.navegador_sei(pw))
    assert orfa.fechada and not branca.fechada            # a branca segura a janela aberta
    minha = _Pg("x")
    minha.url = "https://sei.rj.gov.br/sei/"
    pw.chromium.b.contexts[0].pages = [minha, branca]
    asyncio.run(SR.navegador_sei(pw))                     # 2ª chamada do MESMO processo: a aba é dele
    assert not minha.fechada


def test_navegador_da_sessao_por_cdp_nao_tem_aba_fechada(monkeypatch):
    monkeypatch.setenv("SEI_CDP_URL", "http://127.0.0.1:9301")
    pw, orfa, _ = _pw_com_aba_orfa(monkeypatch)
    asyncio.run(SR.navegador_sei(pw))
    assert not orfa.fechada
