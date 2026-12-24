#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Busca SEI por TEXTO LIVRE (campo 'q' do form avançado) com a mecânica PROVADA do _ler_cracked
(#sbmPesquisar UMA vez + expect_navigation). Lista os processos onde o termo aparece — usado p/
enumerar os processos de pagamento/execução da MGS no ITERJ (ciclos 2022-2023, unidade 330020/330005).
VM-guarded. Uso: sei_busca_mgs.py "MGS CLEAN" [--docs]   (--docs = Considerar Documentos)."""
import asyncio
import json
import os
import sys
import time
from pathlib import Path
RAIZ = Path(__file__).resolve().parent.parent        # era /home/ubuntu/JFN fixo: nas outras máquinas nem importava
sys.path.insert(0, str(RAIZ))
from tools.vm_guard import preflight, cleanup_orphans

import re
TERMO = next((a for a in sys.argv[1:] if not a.startswith("--")), "MGS CLEAN")
# LIGADO POR PADRÃO: o índice de texto livre do SEI é sobre DOCUMENTOS. Desmarcado, ele varre só
# metadado de processo e devolve zero para QUALQUER termo — foi o que manteve o #10 aberto.
# `--sem-docs` mantém o comportamento antigo, para quem quiser exatamente isso.
DOCS = "--sem-docs" not in sys.argv
ORGAO = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--orgao=")), "")  # regex p/ texto da opção
DE = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--de=")), "")       # dd/mm/aaaa
ATE = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--ate=")), "")
LISTAORGAOS = "--listorgaos" in sys.argv
INTERESSADO = "--interessado" in sys.argv  # busca ESTRUTURADA por Contato/Interessado (não full-text)


# ── o que a tela devolve, medido ao vivo em 2026-08-11 ──────────────────────────────────────────
# O #10 do handoff ficou um dia aberto porque três coisas se somaram, e nenhuma era "seletor mudou":
#
# 1. O ÍNDICE DO SEI É SOBRE DOCUMENTOS. Com `Considerar Documentos` desmarcado — o padrão desta
#    ferramenta — a busca por texto livre varre só metadado de processo e devolve ZERO para
#    qualquer coisa, inclusive o controle positivo. Marcada, "LIMPEZA" devolve 213.563.
# 2. A CONTAGEM TEM OUTRO FORMATO. O parser procurava `Lista de Processos ... (N registros)`; a
#    tela devolve `<div class="pesquisaBarraD">Exibindo 1 - 10 de 213.563</div>`.
# 3. "Nenhum resultado encontrado" É TEMPLATE ESCONDIDO — vem no HTML mesmo com 213.563 achados.
#    Lê-lo como veredito é publicar ausência que não existe.
_RE_EXIBINDO = re.compile(
    r"Exibindo\s*([\d.]+)\s*-\s*([\d.]+)\s*de\s*([\d.]+)", re.IGNORECASE)
_RE_PROTOCOLO = re.compile(
    r'<a[^>]*class="protocoloNormal"[^>]*title="([^"]*)"[^>]*>\s*(SEI-\d{6}/\d{6}/\d{4})\s*</a>',
    re.IGNORECASE)


def _num(s: str) -> int:
    return int(re.sub(r"\D", "", s or "0") or 0)


def parse_resultado(html: str) -> dict:
    """Lê a tela de resultado. Distingue ZERO LEGÍTIMO de NÃO CONSEGUI LER — as duas respostas
    saíam iguais (`n_total: 0`, `n_registros: null`), e é por isso que o #10 ficou sem causa.

    Estados:
        com_resultado  a barra de contagem existe e é > 0
        sem_resultado  a barra existe e é 0, ou a página traz a barra vazia — zero apurado
        nao_parseei    não achei a barra: sessão caída ou layout novo (falha do método). NUNCA é zero.
    """
    h = html or ""
    m = _RE_EXIBINDO.search(h)
    procs: dict[str, str] = {}
    for titulo, num in _RE_PROTOCOLO.findall(h):
        procs.setdefault(num, (titulo or "").strip()[:120])
    if m:
        total = _num(m.group(3))
        return {"estado": "com_resultado" if total else "sem_resultado", "total": total,
                "exibindo": (_num(m.group(1)), _num(m.group(2))), "processos": procs}
    if 'class="pesquisaBarra"' in h:
        # a barra existe e não traz contagem: a tela do SEI a omite quando não há nada
        return {"estado": "sem_resultado", "total": 0, "exibindo": (0, 0), "processos": procs}
    return {"estado": "nao_parseei", "total": None, "exibindo": None, "processos": procs}


INICIO = time.monotonic()
PARCIAIS = ("teto_de_paginas", "erro_na_paginacao", "pagina_nao_virou", "prazo")
_JS_PROXIMA = r"""()=>{const a=[...document.querySelectorAll('a')].find(e=>/pr[oó]xim|seguinte|^›$|^»$/i.test(((e.innerText||'')+' '+(e.title||'')).trim())&&!/desabilit|disabled/i.test(e.className||''));if(a){a.click();return true;}return false;}"""


async def paginar(pg, colher, achados: dict, laudo: dict, paginas: int, prazo: float, espera_s: float = 90) -> str:
    """Percorre as páginas e diz COMO acabou. Só «ultima_pagina» (e «pagina_sem_novos», sem contagem na tela) é lista inteira.

    24/12/2026: depois do clique esperava 2,5 s fixos; se a página demorava, relia a anterior, não via processo novo e dava a
    lista por completa. Agora a página só conta quando «Exibindo X - Y de Z» anda. E página sem processo novo não é o fim: a
    busca lista DOCUMENTOS, e dez deles podem ser do mesmo processo. Passou do prazo, devolve o que já achou, como parcial."""
    from playwright.async_api import Error as PWErro
    visto, total = laudo["exibindo"], laudo["total"]
    for _ in range(paginas):
        if visto and total is not None and visto[1] >= total:
            return "ultima_pagina"
        if time.monotonic() > prazo:
            return "prazo"
        antes = len(achados)
        try:
            if not await pg.evaluate(_JS_PROXIMA):
                return "ultima_pagina"
        except PWErro:
            return "erro_na_paginacao"
        limite = min(time.monotonic() + espera_s, prazo)
        while True:
            await pg.wait_for_timeout(1500)
            try:
                novo = parse_resultado(await pg.content())
            except PWErro:                            # página trocando: o conteúdo ainda não existe
                novo = {"exibindo": None, "processos": {}}
            if not visto or (novo["exibindo"] and novo["exibindo"][0] > visto[0]):
                break
            if time.monotonic() > limite:
                return "pagina_nao_virou"
        visto = novo["exibindo"] or visto
        await colher()
        for num, tipo in novo["processos"].items():
            achados.setdefault(num, tipo)
        # PERSISTÊNCIA INCREMENTAL. O JSON final só era gravado no fim; quando um timeout externo matava a paginação no
        # meio (18/09/2026: 40 min de varredura perdidos), todas as páginas já colhidas iam junto.
        try:
            (RAIZ / "data" / "busca_parcial.json").write_text(
                json.dumps({"termo": TERMO, "parcial": True, "n_ate_agora": len(achados),
                            "todos": dict(sorted(achados.items()))}, ensure_ascii=False, indent=1))
        except OSError as e:                          # nunca derrubar a busca por causa do rastro
            print(f"[aviso] parcial não gravou: {type(e).__name__}: {e}", file=sys.stderr)
        if total is None and len(achados) == antes:
            return "pagina_sem_novos"
    return "ultima_pagina" if visto and total is not None and visto[1] >= total else "teto_de_paginas"


async def main():
    from playwright.async_api import async_playwright
    from tools.sei_session import abrir_sessao
    async with async_playwright() as pw:
        b, ctx, pg, ok = await abrir_sessao(pw)  # reusa a sessão salva (sem flap do WAF)
        try:
            if not ok:
                print(json.dumps({"ok": False, "erro": "login"})); return
            # abrir Pesquisa (clique REAL preserva sessão)
            await pg.evaluate(r"""()=>{const e=[...document.querySelectorAll('a')].find(a=>/^pesquisa$/i.test((a.innerText||'').trim())||/protocolo_pesquisar\b/i.test(a.href||a.getAttribute('onclick')||''));if(e)e.click();}""")
            await pg.wait_for_timeout(5000)
            if LISTAORGAOS:
                ops = await pg.evaluate(r"""()=>{const s=document.getElementById('selOrgaoPesquisa');return s?[...s.options].map(o=>o.text.trim()).filter(Boolean):[];}""")
                print(json.dumps({"ok": True, "orgaos": ops}, ensure_ascii=False, indent=1)); return
            # MODO INTERESSADO: campo Contato + autocomplete + checkbox Interessado (lista só processos onde MGS é parte)
            inter_dbg = None
            if INTERESSADO:
                await pg.evaluate(r"""(t)=>{const c=document.getElementById('txtContato');
                  if(c){c.value=t;c.focus();c.dispatchEvent(new Event('input',{bubbles:true}));c.dispatchEvent(new KeyboardEvent('keyup',{bubbles:true,key:'a'}));}}""", TERMO)
                await pg.wait_for_timeout(4000)  # espera o AJAX do autocomplete
                inter_dbg = await pg.evaluate(r"""(t)=>{
                  const T=t.toUpperCase().replace(/[^0-9A-Z]/g,'').slice(0,8);
                  const cand=[...document.querySelectorAll('ul.ui-autocomplete li, li.ui-menu-item, div.ajax_result a, a, li, div')]
                    .filter(e=>{const s=(e.innerText||'').toUpperCase().replace(/[^0-9A-Z ]/g,'');return s&&(s.includes('MGS')||s.includes('19088605'))&&s.length<140;});
                  if(cand.length){cand[0].click();return {sel:(cand[0].innerText||'').trim().slice(0,90)};}
                  return {sel:null, amostra:[...document.querySelectorAll('li,div.ajax_result a')].map(e=>(e.innerText||'').trim()).filter(Boolean).slice(0,8)};}""", TERMO)
                await pg.wait_for_timeout(500)
                await pg.evaluate(r"""()=>{const c=document.getElementById('chkSinInteressado'); if(c&&!c.checked)c.click();}""")
            # setup: radio Processos + texto q + Órgão (filtra/limpa) + Restringir DESMARCADO + Docs + datas
            setup = await pg.evaluate(r"""(o)=>{
              const hit=[];
              const rp=document.getElementById('optProcessos'); if(rp&&!rp.checked){rp.click();hit.push('optProcessos');}
              const q=document.getElementById('q'); if(q&&!o.inter){q.value=o.termo;q.dispatchEvent(new Event('input',{bubbles:true}));hit.push('q');}
              const so=document.getElementById('selOrgaoPesquisa');
              if(so){[...so.options].forEach(x=>x.selected=false);
                if(o.orgao){const re=new RegExp(o.orgao,'i');let n=0;[...so.options].forEach(x=>{if(re.test(x.text)){x.selected=true;n++;}});hit.push('orgao:sel='+n);}
                else hit.push('orgao:limpo');
                so.dispatchEvent(new Event('change',{bubbles:true}));}
              const ro=document.getElementById('chkSinRestringirOrgao'); if(ro&&ro.checked){ro.click();hit.push('restringir:off');}
              const cd=document.getElementById('chkSinConsiderarDocumentos');
              if(cd){ if(o.docs&&!cd.checked){cd.click();hit.push('docs:on');} if(!o.docs&&cd.checked){cd.click();hit.push('docs:off');} }
              if(o.de){const e=document.getElementById('txtDataInicio'); if(e){e.value=o.de;e.dispatchEvent(new Event('input',{bubbles:true}));hit.push('de');}}
              if(o.ate){const e=document.getElementById('txtDataFim'); if(e){e.value=o.ate;e.dispatchEvent(new Event('input',{bubbles:true}));hit.push('ate');}}
              return hit;
            }""", {"termo": TERMO, "docs": DOCS, "orgao": ORGAO, "de": DE, "ate": ATE, "inter": INTERESSADO})
            await pg.wait_for_timeout(800)
            # diagnóstico do submit: o botão #sbmPesquisar existe mesmo?
            diag = await pg.evaluate(r"""()=>{
              const b=document.querySelector('#sbmPesquisar');
              const todos=[...document.querySelectorAll('button,input[type=submit],input[type=button]')]
                .filter(e=>/pesquisar/i.test(e.value||e.innerText||'')).map(e=>(e.id||e.value||e.innerText||'').trim().slice(0,30));
              return {tem_sbmPesquisar:!!b, botoes_pesquisar:todos};
            }""")
            # submit PROVADO: #sbmPesquisar uma vez + expect_navigation
            # 24/12/2026: 35 s era pouco para CNPJ em texto livre em órgão grande: a página guardada ainda era o formulário
            try:
                async with pg.expect_navigation(wait_until="domcontentloaded", timeout=180000):
                    await pg.evaluate(r"""()=>{const b=document.querySelector('#sbmPesquisar');if(b){b.click();return;}const f=document.querySelector('#frmProtocoloPesquisa,form[action*=protocolo_pesquisar],form[action*=pesquisa]');if(f)f.submit();}""")
            except Exception as exc:  # sem navegação a espera por presença abaixo decide; fica o rastro
                print(f"[busca_mgs] submit sem navegação: {str(exc)[:120]}", file=sys.stderr)
            try:
                await pg.wait_for_load_state("networkidle", timeout=25000)
            except Exception as exc:
                print(f"[busca_mgs] rede não assentou em 25 s: {str(exc)[:120]}", file=sys.stderr)
            # ESPERAR PELA PRESENÇA, NÃO PELO RELÓGIO. A lição já é da casa (o falso INDISPONÍVEL
            # em massa da árvore do SEI saiu exatamente disto): `networkidle` + `sleep(3)` é aposta,
            # e sob carga a aposta perde. A barra de resultado é a PROVA de que a tela chegou —
            # ela existe tanto com resultado quanto sem. Medido em 2026-08-12: a busca por
            # "AGILE CORP" voltou `nao_parseei` com este bloco em espera fixa, enquanto "LIMPEZA"
            # passou; a diferença era o tempo do Solr, não a existência do termo.
            from playwright.async_api import TimeoutError as _PWTimeout
            try:
                await pg.wait_for_selector(".pesquisaBarra, table.pesquisaResultado", timeout=60000)
            except _PWTimeout:
                # a falta da barra vira `nao_parseei` adiante, que NÃO é zero. Captura ESPECÍFICA:
                # Captura genérica aqui esconderia sessão caída e erro de seletor no mesmo
                # balde — e a catraca da casa conta TEXTO, então nem citá-la por extenso.
                await pg.wait_for_timeout(3000)
            laudo = parse_resultado(await pg.content())
            # UMA SEGUNDA CHANCE, e só uma: `nao_parseei` costuma ser tela que ainda não pintou.
            # Insistir mais que isto viraria martelo — e zero inconclusivo já tem estado próprio.
            if laudo["estado"] == "nao_parseei":
                await pg.wait_for_timeout(8000)
                laudo = parse_resultado(await pg.content())
            if laudo["estado"] == "nao_parseei":
                # GRAVA A PÁGINA QUE NÃO FOI LIDA. Sem isto, `nao_parseei` é honesto e inútil: diz
                # que não deu, não diz o quê. O diagnóstico à mão via a tela normalmente enquanto a
                # ferramenta não — e sem o HTML dela o próximo passo vira adivinhação.
                try:
                    _d = RAIZ / "data" / "sei_buscas"
                    _d.mkdir(parents=True, exist_ok=True)
                    _slug = re.sub(r"[^A-Za-z0-9]+", "_", TERMO)[:40] or "termo"
                    (_d / f"_naoparseei_{_slug}.html").write_text(await pg.content(), encoding="utf-8")
                    (_d / f"_naoparseei_{_slug}.url").write_text(
                        f"{pg.url}\nframes={[f.url[:120] for f in pg.frames]}", encoding="utf-8")
                except OSError as _exc:
                    # NUNCA MUDO. A catraca da casa pegou este `pass` no meu próprio push, e com
                    # razão: gravar o diagnóstico é o que salva o próximo passo — falhar em gravar
                    # e não dizer transforma a instrumentação em nada.
                    print(json.dumps(
                        {"aviso": f"não consegui gravar a página do nao_parseei: {_exc}"},
                        ensure_ascii=False), file=sys.stderr)
            reg = laudo["total"]
            # pares tipo↔número, percorrendo TODAS as páginas
            achados: dict[str, str] = {}

            async def colher():
                for _ in range(3):
                    try:
                        await pg.wait_for_load_state("domcontentloaded", timeout=10000)
                    except Exception:
                        pass
                    try:
                        return await _colher_eval()
                    except Exception:
                        await pg.wait_for_timeout(2000)
                return None

            async def _colher_eval():
                pares = await pg.evaluate(r"""()=>{
                  const out=[]; let tipo='';
                  // só a lista: o formulário tem milhares de opções, e innerText em cada elemento custava minutos na VM-1
                  const areas=[...document.querySelectorAll('.pesquisaResultado')];
                  (areas.length?areas:[document]).flatMap(r=>[...r.querySelectorAll('a,span,td,div')]).forEach(e=>{
                    const s=(e.innerText||'').replace(/\s+/g,' ').trim();
                    const m=s.match(/(?:(.+?)\s+N[ºo°]\s*)?SEI[- ]?(\d{6}\/\d{6}\/\d{4})/);
                    if(m){ if(m[1])tipo=m[1].trim().slice(0,70); out.push([m[2], (m[1]||tipo||'').trim().slice(0,70)]); }
                  });
                  return out;}""")
                for num, tipo in pares:
                    achados.setdefault(num, tipo or achados.get(num, ""))

            await colher()
            # Teto de páginas configurável (SEI_BUSCA_PAGINAS, padrão 5 = comportamento antigo).
            # Capado originalmente porque 20×networkidle travava; com 369 registros, porém, 5
            # páginas = 70 resultados e a lista PARECE completa sem ser — foi o que me enganou
            # em 18/09/2026. Quem precisa do universo inteiro sobe o teto explicitamente.
            # COMO A PAGINAÇÃO ACABOU vai no resultado: lista colhida até o TETO é PARCIAL e não autoriza afirmar
            # ausência nem "candidato único" (20/11/2026: o teto era gravado como resultado final).
            fim_paginacao = await paginar(pg, colher, achados, laudo, int(os.environ.get("SEI_BUSCA_PAGINAS", "5")),
                                          INICIO + float(os.environ.get("SEI_BUSCA_PRAZO_S", "inf")))
            pagamentos = {n: t for n, t in achados.items() if re.search(r"pagament", t, re.I)}
            # o que a página DIZ, ao lado do que nós colhemos: se `estado` é `nao_parseei`, um
            # `n_total: 0` não é zero — é leitura falha, e quem consome tem de saber a diferença.
            achados.update({k: v for k, v in laudo["processos"].items() if k not in achados})
            _saida = {"ok": True, "termo": TERMO, "modo": ("interessado" if INTERESSADO else "fulltext"),
                      "estado": laudo["estado"], "exibindo": laudo["exibindo"],
                              "considerar_docs": DOCS, "setup": setup, "interessado_dbg": inter_dbg,
                              "diag_submit": diag, "n_registros": reg, "n_total": len(achados),
                              "fim_paginacao": fim_paginacao,
                              "parcial": fim_paginacao in PARCIAIS,
                              "n_pagamentos": len(pagamentos),
                              "pagamentos": dict(sorted(pagamentos.items())),
                              "todos": dict(sorted(achados.items()))}
            _registrar({k: v for k, v in _saida.items() if k != "todos"}
                       | {"n_todos": len(achados)})
            print(json.dumps(_saida, ensure_ascii=False, indent=1))
        finally:
            await b.close()


def _registrar(payload: dict) -> None:
    """Grava SEMPRE o resultado em disco, inclusive a recusa do guard.

    Quem chama esta ferramenta pelo sweep lê o `n_total` do stdout e descarta o resto. Quando o
    CONTROLE POSITIVO não retorna, o ciclo aborta corretamente — mas sem nada em disco não há como
    saber POR QUÊ (guard? sessão tomada? seletor?). Medido em 2026-08-10 às 18:52: a busca abortou
    dizendo "controle positivo não devolveu contagem válida" e o motivo se perdeu com o stdout.
    """
    import datetime
    import re as _re
    try:
        base = RAIZ / "data" / "sei_buscas"
        base.mkdir(parents=True, exist_ok=True)
        slug = _re.sub(r"[^A-Za-z0-9]+", "_", TERMO)[:40] or "termo"
        payload = dict(payload)
        payload["quando"] = datetime.datetime.now().isoformat(timespec="seconds")
        (base / f"_ultimo_{slug}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as exc:
        # registro é diagnóstico e nunca derruba a busca — mas falhar CALADO aqui seria o mesmo
        # defeito que este registro existe para consertar
        print(json.dumps({"aviso": f"não consegui gravar o diagnóstico: {exc}"}, ensure_ascii=False),
              file=sys.stderr)


if __name__ == "__main__":
    ok, motivo = preflight()
    if not ok:
        recusa = {"ok": False, "vm_guard": motivo}
        _registrar(recusa)
        print(json.dumps(recusa)); sys.exit(1)
    cleanup_orphans()
    try:
        asyncio.run(main())
    finally:
        cleanup_orphans()
