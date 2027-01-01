# -*- coding: utf-8 -*-
"""A/B por BRAÇO da perícia (E11), fatia a fatia — obrigatório antes de ligar qualquer corte de cota (plano 12/12/2026).

REFERÊNCIA DE GRAÇA: a resposta já gravada da MESMA fatia em `<esquema>.laudo_fatias` (mesma `chave` = mesma entrada:
documentos, fatos, eixos, versão). Só o braço novo gasta a assinatura. Braço `ruido` = o mesmo modelo de novo: é a
régua de quanto duas leituras iguais divergem.

    python -m tools.ab_pericia_bracos selecionar --processo 080001/040636/2026 [--idx 39,247] [--n 12]
    python -m tools.ab_pericia_bracos rodar --braco sonnet --lote 12      # GASTA a assinatura (respeita a trava)
    python -m tools.ab_pericia_bracos relatorio [--detalhe]

Critério (dono 29/11 e 11/12): graus iguais ≥ 95%, ZERO grave perdido (|Δgrau| ≥ 2), achados e prosa ≥ referência.
Estado em `data/ab_pericia_bracos.json`. Nada é gravado no PG.
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
ESTADO = Path(os.environ.get("JFN_AB_ESTADO") or RAIZ / "data" / "ab_pericia_bracos.json")   # uma amostra por arquivo
SONNET, OPUS = "claude-sonnet-5-5", "claude-opus-5-5"
# braço → o que muda. `modelo` troca o juiz; `env` liga um interruptor do motor/da perícia só durante a chamada.
BRACOS = {
    "ruido": {},
    "sem_espacado": {"env": {"JFN_PERICIA_SEM_LETRA_ESPACADA": "1"}},
    "lacunas_enxutas": {"env": {"JFN_PERICIA_LACUNAS_ENXUTAS": "1"}},
    # 01/01/2027: roteiro próprio do TAC; `tac_hoje` é a mesma fatia com a configuração que roda hoje
    "tac_hoje": {"env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1"}, "esgotados": True},
    "tac_roteiro": {"env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1",
                    "JFN_PERICIA_TAC_ROTEIRO": "1"}, "esgotados": True},
    "tac_roteiro2": {"env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1",
                     "JFN_PERICIA_TAC_ROTEIRO": "1"}, "esgotados": True},       # só acrescenta; a 1ª (`tac_roteiro`) reprovou
    "ruido2": {},                                  # 2ª tiragem do mesmo modelo: a largura do ruído entre leituras
    "marca_curta2": {"env": {"JFN_PROMPT_MARCA_CURTA": "pericia_integral"}},
    "sonnet": {"modelo": SONNET},
    "juiz_atual": {"modelo": "claude-opus-5-6"},   # = periciar.JUIZ_PADRAO (conferido no teste): a vigia do Sonnet
    "esforco_medium": {"env": {"JFN_CLAUDE_ESFORCO": "pericia_integral=medium"}},
    "esforco_low": {"env": {"JFN_CLAUDE_ESFORCO": "pericia_integral=low"}},
    "indice": {"env": {"JFN_PERICIA_INDICE": "1"}},
    "marca_curta": {"env": {"JFN_PROMPT_MARCA_CURTA": "pericia_integral"}},
    # 14/12: o estado «eixo já cheio» vem das fatias ANTERIORES gravadas do mesmo processo (o que a produção veria)
    "lacunas_esgotadas": {"env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1"}, "esgotados": True},
    "producao": {"env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1"}, "esgotados": True},     # base = o que roda hoje
    "producao2": {"env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1"}, "esgotados": True},
    # 14/12/2026: cauda dos processos grandes julgada pelo Haiku (1/3 do peso do Sonnet, 1/5 do Opus) × a produção de hoje
    "prod3": {"env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1"}, "esgotados": True},
    "prod3b": {"env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1"}, "esgotados": True},
    "haiku": {"modelo": "claude-haiku-5-5",
              "env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1"}, "esgotados": True},
    "haiku_low": {"modelo": "claude-haiku-5-5", "env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1",
                  "JFN_CLAUDE_ESFORCO": "pericia_integral=low"}, "esgotados": True},
    "haiku_medium": {"modelo": "claude-haiku-5-5", "env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1",
                     "JFN_PERICIA_PONTOS_CURTOS": "1", "JFN_CLAUDE_ESFORCO": "pericia_integral=medium"}, "esgotados": True},
    "haiku2": {"modelo": "claude-haiku-5-5",
               "env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1"}, "esgotados": True},
    "pontos_curtos": {"env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1"}, "esgotados": True},
    "pontos_curtos2": {"env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1"},
                       "esgotados": True},
    # 24/12/2026: do 4º achado do mesmo ponto em diante, grau 1 do mesmo tipo vem só com a prova (71% repetem ponto)
    "base56": {"esgotados": True},                 # = a produção de hoje, de novo: a régua do ruído
    "repetidos": {"env": {"JFN_PERICIA_REPETIDOS_CURTOS": "1"}, "esgotados": True},
    # 26/12/2026: frase nova no fim de uma regra do prompt (`regras`: {regra: frase}); compara com o `base56`
    # medido em 18 fatias: r8 REPROVADO (o recolhimento em atraso grave caiu a 1 nas 3 tiragens; a base manteve 2 em 2 de 3)
    "r8_reforco": {"esgotados": True, "regras": {"R8": (
        "Divergência que outra peça pode explicar (número de empenho, aditivo, razão social) é `indeterminado` com diligência, não "
        "achado. NE com o campo \"Reforço <outra NE>\" pertence ao mesmo empenho: número diferente entre as duas não é divergência. "
        "Nunca escreva \"fatia\" na descrição: diga \"nas peças lidas\".")}},
    "r1_formal": {"esgotados": True, "regras": {"R1": (
        "Erro de digitação, campo em branco ou modelo sem preencher, sem efeito em valor, prazo ou competência, vai em `lacunas` e "
        "não dá nota 1.")}},
    "linha_cache": {"env": {"JFN_PERICIA_LINHA_CACHE": "1"}},      # ideia 2 da cota (16/12): mesmo texto, outro lugar
    # ideia 6 (16/12): o bloco de fatos muda de propósito (a chave da fatia também) — a fatia é a do mesmo índice
    "fatos_reserva": {"env": {"JFN_PERICIA_FATOS_RESERVA": "1"}, "por_idx": True},
    # 16/12/2026, dono: «faz a bancada do codex e gemini no it-campo». Juiz de FORA da assinatura Claude (ChatGPT do
    # dono pelo `codex exec` no it-campo): o MESMO texto que o gateway mandaria (máscara de CPF + datamarking), na
    # mesma configuração do braço `haiku` para comparar na mesma amostra. Não gasta a cota Claude (peso 0).
    "codex": {"externo": "codex", "env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1"},
              "esgotados": True},
    # mesmo pedido: o Gemini CLI está barrado pelo Google (29/11); o que está logado é o gemini.google.com no Chromium
    # da VM-1 (Google AI Plus: só o 4 Hydrogen liberado; Neon e Carbon com cadeado). Raciocínio «Alto», chat momentâneo.
    "gemini": {"externo": "gemini", "env": {"JFN_PERICIA_LACUNAS_ESGOTADAS": "1", "JFN_PERICIA_PONTOS_CURTOS": "1"},
               "esgotados": True},
}
# 16/12/2026: sem UTF-8 nos dois sentidos o PowerShell trocava todo acento por «?» na ida (o Codex lia «contrata??o» e
# marcava todo eixo incerto) e na volta
CODEX_PS = (r"[Console]::InputEncoding = [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false; "
            r"$OutputEncoding = [Console]::OutputEncoding; "
            r"Get-ChildItem Env: | Where-Object Name -like 'OPENAI*' | Remove-Item; "
            r"$d = Join-Path $env:TEMP 'jfn_banca'; New-Item -ItemType Directory -Force $d | Out-Null; "
            r'$p = [Console]::In.ReadToEnd(); $p | & "$env:APPDATA\npm\codex.cmd" exec --skip-git-repo-check '
            r"--sandbox read-only -C $d -o $d\ult.txt - 2>&1 | Out-Null; Get-Content -Raw -Encoding UTF8 $d\ult.txt; "
            r"Remove-Item $d\ult.txt")


EXTERNOS = {"codex": ["ssh", "-o", "BatchMode=yes", "it-campo", CODEX_PS],
            "gemini": ["ssh", "-o", "BatchMode=yes", "vm1", "/opt/stealth/venv/bin/python ~/JFN/tools/gemini_web.py "
                       "--modo 'Ajuda no dia a dia' --raciocinio Alto --prazo 840"]}


def prompt_externo(P, sis: str, instr: str, documentos: list) -> tuple[str, dict]:
    """O par (sistema, prompt) que `juiz_assinatura` → gateway montaria, num texto só, e o mapa da máscara. CPF com DV
    válido que sobre depois da máscara ⇒ ValueError e nada sai da casa."""
    from compliance_agent.adaptadores.llm import gateway as G
    from compliance_agent.adaptadores.llm import prompt_seguro as PS
    sis_c, instr_c = P.prefixo_do_processo(sis, instr)
    instr_c, docs = P.linha_no_prefixo(instr_c, documentos)
    mapa: dict[str, str] = {}
    s, p, d = G._mascarar_entrada(sis_c, instr_c, P.sem_letra_espacada(docs), mapa)
    if G._expostos(s, p, d):
        raise ValueError("CPF com DV válido sobrou depois da máscara — nada foi enviado")
    token = PS.novo_token("\n".join([x.texto for x in d] + [str(v) for x in d for v in x.metadados.values()])) if d else None
    s, p = PS.montar(s, p, d, token=token, compacto=bool(d) and PS.compacta(P.TAREFA))
    return f"{s}\n\n{p}", mapa


def juiz_externo(P, nome: str, rodar=None, timeout: int = 900):
    """Juiz com a assinatura de FORA (`EXTERNOS`: codex no it-campo, gemini no navegador da VM-1). Devolve o mesmo `Julgamento` do juiz Claude; sem resposta ⇒
    texto vazio (vira «resposta inválida» na amostra, nunca grau)."""
    import subprocess
    from compliance_agent.adaptadores.llm import gateway as G
    rodar = rodar or subprocess.run

    def julgar(sis: str, instr: str, documentos: list):
        texto, mapa = prompt_externo(P, sis, instr, documentos)
        try:
            r = rodar(EXTERNOS[nome], input=texto.encode("utf-8"),
                      capture_output=True, timeout=timeout)
            saida = r.stdout.decode("utf-8", "replace").lstrip("\ufeff")
        except subprocess.TimeoutExpired:
            saida = ""
        return P.Julgamento(texto=G.M.desmascarar(saida, mapa), motor=f"{nome}@{EXTERNOS[nome][3]}")
    return julgar


def _ler() -> dict:
    try:
        return json.loads(ESTADO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"itens": []}


def _gravar(d: dict) -> None:
    ESTADO.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def com_frases(regras: str, frases: dict[str, str]) -> str:
    """O texto das REGRAS com cada frase no fim da sua regra. Regra que não existe ⇒ KeyError (braço mudo não é teste)."""
    linhas = regras.split("\n")
    for regra, frase in frases.items():
        i = next((i for i, x in enumerate(linhas) if x.startswith(f"{regra}. ")), None)
        if i is None:
            raise KeyError(regra)
        linhas[i] += " " + frase
    return "\n".join(linhas)


def resumo(contrib: dict | None) -> dict | None:
    """O que se compara de uma contribuição de fatia (`periciar.interpretar`): graus, pontos decididos, achados, prosa."""
    if not isinstance(contrib, dict):
        return None
    eixos = {n: e for n, e in contrib.items() if isinstance(e, dict)}
    achados = [a for e in eixos.values() for a in (e.get("achados") or [])]
    return {"graus": {n: e.get("grau") for n, e in eixos.items()},
            "pontos": sum(1 for e in eixos.values() for v in (e.get("pontos") or {}).values()
                          if v not in ("indeterminado", "nao_se_aplica", None)),
            "achados": len(achados),
            "prosa": sum(len(str(a.get("descricao") or "")) for a in achados),
            "lacunas": sum(len(e.get("lacunas") or []) for e in eixos.values()),
            "diligencias": sum(len(e.get("diligencias") or []) for e in eixos.values()),
            "onde": [[a.get("ponto"), a.get("grau"), a.get("doc_id")] for a in achados],      # na ordem de `descricoes`
            "descricoes": [str(a.get("descricao") or "")[:300] for a in achados],
            "lacunas_txt": [str(x)[:200] for e in eixos.values() for x in (e.get("lacunas") or [])],
            "diligencias_txt": [str(x)[:200] for e in eixos.values() for x in (e.get("diligencias") or [])]}


def comparar(ref: dict, novo: dict) -> dict:
    """Graus por eixo (sem achado = 0), iguais e GRAVES (|Δ| ≥ 2 — 🔴×⚪)."""
    pares = [(ref["graus"].get(n) or 0, g or 0) for n, g in novo["graus"].items() if n in ref["graus"]]   # None = sem achado
    return {"pares": len(pares), "iguais": sum(a == b for a, b in pares), "graves": sum(abs(a - b) >= 2 for a, b in pares),
            "perdidos": sum(a - b >= 2 for a, b in pares)}


def _entrada(P, processo: str):
    """A MESMA montagem do handler do E11 (`periciar._handler`), sem gravar nada."""
    from compliance_agent.aplicacao.estagios import fatos as E8
    from compliance_agent.aplicacao.estagios import pericia_ficha as PF
    from compliance_agent.aplicacao.estagios import pericia_funil as FUNIL
    fonte = E8.abrir_fonte(os.environ.get(E8.ENV_FONTE))
    try:
        ob, ficha = P.ob_paga_siafe(processo, fonte), PF.ficha(fonte, processo)
        modelo = P.modelo_da_triagem(processo, fonte)
        datas_ob, obs_valores = FUNIL.datas_ob_siafe(processo, fonte), FUNIL.valores_ob_siafe(processo, fonte)
        ob_por_credor = FUNIL.ob_por_credor_siafe(processo, fonte)
        cadeia = FUNIL.cadeia_empenho_siafe(processo, fonte)
    finally:
        fonte.close()
    fatos = P.fatos_pg(processo, None)
    regras = FUNIL.regras_processo(fatos, ob_paga=ob, datas_ob=datas_ob, obs_valores=obs_valores,
                                   ob_por_credor=ob_por_credor, cnpj=None, cadeia=cadeia,
                                   cadastro=functools.partial(FUNIL.cadastro_da_fonte, os.environ.get(E8.ENV_FONTE)),
                                   contratos_siga=(ficha.get("vigencia") or {}).get("contratos"))
    cap = E8._conectar_captura({})
    try:
        p = P.preparar(processo, fatos, con_cap=cap, textos_lidos={}, origem=P.origem_da_ficha(ficha))
    finally:
        cap.close()
    return p, {"ob_paga": ob, "ficha": ficha, "regras": regras, "sinais": PF.sinais(processo),
               "cerebro": P.contexto_cerebro(processo)}, modelo


def selecionar(processo: str, idx: list[int], n: int) -> int:
    from compliance_agent.aplicacao.estagios import periciar as P
    p, _extra, modelo = _entrada(P, processo)
    pg = P.conectar(None, None)
    d = _ler()
    ja = {(i["processo"], i["chave"]) for i in d["itens"]}
    novos = 0
    try:
        for f in p.fatias:
            if novos >= n and f.idx not in idx:
                continue
            if idx and f.idx not in idx and novos >= n - len(idx):
                continue
            salvo = P.fatia_salva(pg, f.chave)
            if salvo is None or (processo, f.chave) in ja:
                continue                      # sem referência gravada com a MESMA entrada: não é comparável
            motor = pg.execute("SELECT motor FROM laudo_fatias WHERE chave = %s", (f.chave,)).fetchone()[0]
            d["itens"].append({"processo": processo, "idx": f.idx, "chave": f.chave, "modelo_triagem": modelo,
                               "motor_ref": motor, "ref": resumo(salvo),
                               "bracos": {}})
            novos += 1
    finally:
        pg.close()
    _gravar(d)
    print(f"{processo}: {len(p.fatias)} fatia(s) remontada(s), {novos} selecionada(s) com referência gravada")
    return 0


def _tokens_desde(pos: int) -> list[dict]:
    from tools.ab_pericia_funil import _tokens_desde as t
    return t(pos)


def peso(tokens: list[dict]) -> float:
    from tools.gasto_assinatura import PESO
    total = 0.0
    for t in tokens:
        ent, sai, grava, rele = PESO["opus" if "opus" in t["modelo"] else "sonnet" if "sonnet" in t["modelo"] else "haiku"]
        total += (t["in"] * ent + t["cw"] * grava + t["cr"] * rele + t["out"] * sai) / 1e6
    return round(total, 4)


def rodar(braco: str, lote: int) -> int:
    from dotenv import load_dotenv
    load_dotenv(RAIZ / ".env")
    from compliance_agent.aplicacao.estagios import periciar as P
    from compliance_agent.llm import claude_motor as M
    cfg = BRACOS[braco]
    d = _ler()
    feitos, cache = 0, {}
    antes = {k: os.environ.get(k) for k in cfg.get("env", {})}
    os.environ.update(cfg.get("env", {}))
    regras = P.REGRAS
    P.REGRAS = com_frases(regras, cfg.get("regras", {}))
    try:
        for it in d["itens"]:
            if feitos >= lote:
                break
            if braco in it["bracos"]:
                continue
            m = None if cfg.get("externo") else M.motivo_desligado(tarefa=P.TAREFA)
            if m:
                print(f"parado pela trava da assinatura: {m}")
                break
            if it["processo"] not in cache:
                cache = {it["processo"]: _entrada(P, it["processo"])}        # um processo por vez na memória
            p, extra, _modelo = cache[it["processo"]]
            f = next((x for x in p.fatias if (x.idx == it["idx"] if cfg.get("por_idx") else x.chave == it["chave"])), None)
            if f is None:
                it["bracos"][braco] = {"erro": "fatia mudou desde a seleção (entrada diferente)"}
                continue
            modelo = cfg.get("modelo") or it["motor_ref"].split("@")[0]
            esg = rep = None
            if cfg.get("esgotados"):
                pg = P.conectar(None, None)
                try:
                    antes_dela = [c for x in p.fatias if x.idx < f.idx if (c := P.fatia_salva(pg, x.chave)) is not None]
                    esg, rep = P.esgotados(antes_dela), P.pontos_repetidos(antes_dela)
                finally:
                    pg.close()
            sis, instr = P.montar_prompt(p, f, **extra, esgotados=esg, repetidos=rep)
            pos = M._log_arq().stat().st_size if M._log_arq().exists() else 0
            ini = time.monotonic()
            juiz = juiz_externo(P, cfg["externo"]) if cfg.get("externo") else P.juiz_assinatura(None, modelo)
            r = juiz(sis, instr, f.documentos)
            if r is None:
                print("sem cota (juiz devolveu None)")
                break
            novo = resumo(P.interpretar(r.texto, p, f, ob_paga=extra["ob_paga"]))
            tokens = _tokens_desde(pos)
            it["bracos"][braco] = ({"erro": "resposta inválida", "tokens": tokens, "bruto": (r.texto or "")[:6000]}
                                   if novo is None else
                                   {**novo, "motor": r.motor, "segundos": round(time.monotonic() - ini, 1),
                                    "tokens": tokens, "peso": peso(tokens), **comparar(it["ref"], novo)})
            feitos += 1
            _gravar(d)
            b = it["bracos"][braco]
            print(f"{it['processo']} fatia {it['idx']}: ref {it['ref']['achados']} achado(s) × {braco} "
                  f"{b.get('achados')} · graus iguais {b.get('iguais')}/{b.get('pares')} · peso {b.get('peso')}")
    finally:
        P.REGRAS = regras
        for k, v in antes.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return relatorio(False)


def relatorio(detalhe: bool) -> int:
    d = _ler()
    print(f"{len(d['itens'])} fatia(s) selecionada(s)")
    for braco in BRACOS:
        its = [(i, i["bracos"][braco]) for i in d["itens"] if braco in i["bracos"] and "erro" not in i["bracos"][braco]]
        erros = sum(1 for i in d["itens"] if "erro" in i["bracos"].get(braco, {}))
        if not its and not erros:
            continue
        pares, iguais = sum(b["pares"] for _, b in its), sum(b["iguais"] for _, b in its)
        print(f"\n== {braco}: {len(its)} fatia(s), {erros} erro(s)")
        print(f"   graus iguais {iguais}/{pares} ({100 * iguais / pares:.0f}%)" if pares else "   sem grau comparável",
              f"· graves {sum(b['graves'] for _, b in its)} · graves PERDIDOS {sum(b['perdidos'] for _, b in its)}")
        for campo in ("achados", "pontos", "prosa", "lacunas", "diligencias"):
            print(f"   {campo}: ref {sum(i['ref'].get(campo, 0) for i, _ in its)} × braço "
                  f"{sum(b.get(campo, 0) for _, b in its)}")
        sai = [sum(t["out"] for t in b["tokens"]) for _, b in its]
        print(f"   tokens de saída do braço: {sum(sai)} ({sum(sai) // max(len(sai), 1)}/fatia)")
        print(f"   peso do braço: {sum(b['peso'] for _, b in its):.3f}")
        if detalhe:
            for i, b in its:
                print(f"   -- {i['processo']} fatia {i['idx']} ({i['motor_ref']} → {b['motor']})")
                for rot, lista in (("ref", i["ref"]["descricoes"]), (braco, b["descricoes"])):
                    for t in lista:
                        print(f"      [{rot}] {t}")
    return 0


# ══ automático (dono 12/12/2026: «quando os A/B terminarem, liga o que passar… tudo tem que ser automático») ══════
# Interruptor da perícia publicado DESLIGADO entra aqui com o braço que o mede e a amostra. A rotina `ab_pericia_auto`
# roda os braços que faltam (dentro da faixa da assinatura), decide pelo critério abaixo e liga o que passar; o
# veredito (passou ou não, com os números) vai ao segundo cérebro e ao próprio arquivo da amostra. Decidido não roda de
# novo. Novo corte de cota = nova linha aqui, nunca pedido ao dono.
PENDENTES = {
    "sem_espacado": {"interruptor": "pericia_sem_letra_espacada", "estado": "data/ab_pericia_bracos_espacado.json",
                     "processo": "080001/029084/2026", "n": 12},
    "lacunas_enxutas": {"interruptor": "pericia_lacunas_enxutas", "estado": "data/ab_pericia_bracos.json"},
    # 16/12/2026, dono: «testes pra isso estão liberados». Opus, 24 fatias, linha do tempo de 5.963 caracteres
    "linha_cache": {"interruptor": "pericia_linha_cache", "estado": "data/ab_pericia_bracos_linha.json",
                    "processo": "030001/004885/2026", "n": 12},
    "fatos_reserva": {"interruptor": "pericia_fatos_reserva", "estado": "data/ab_pericia_bracos_fatos.json",
                      "processo": "030001/004885/2026", "n": 12},
}
MIN_FATIAS = 8


def decidir(d: dict, braco: str) -> tuple[bool | None, str]:
    """(passou?, números). None = amostra insuficiente. Critério: graus iguais ≥ 95%, zero grave perdido, achados e
    prosa dentro da faixa do ruído de DUAS tiragens (achados ≥ menor ruído − max(1, 10%); prosa ≥ 85% do menor)."""
    its = [i for i in d["itens"] if all(b in i["bracos"] and "erro" not in i["bracos"][b]
                                         for b in ("ruido", "ruido2", braco))]
    if len(its) < MIN_FATIAS:
        return None, f"{len(its)} fatia(s) com os 3 braços (mínimo {MIN_FATIAS})"
    soma = {b: {k: sum(i["bracos"][b].get(k, 0) for i in its) for k in
                ("pares", "iguais", "perdidos", "achados", "prosa", "peso", "lacunas", "diligencias")}
            for b in ("ruido", "ruido2", braco)}
    x, r1, r2 = soma[braco], soma["ruido"], soma["ruido2"]
    graus = x["iguais"] / x["pares"] if x["pares"] else 1.0
    ach_min, prosa_min = min(r1["achados"], r2["achados"]), min(r1["prosa"], r2["prosa"])
    ok = (graus >= 0.95 and x["perdidos"] == 0 and x["achados"] >= ach_min - max(1, round(0.1 * ach_min))
          and x["prosa"] >= 0.85 * prosa_min)
    # 13/12/2026: o prefixo cacheável passou na qualidade com peso +24,3% e foi LIGADO — corte de cota que pesa mais
    # que as duas tiragens de ruído não liga
    ok = ok and x["peso"] <= max(r1["peso"], r2["peso"])
    peso_ruido = (r1["peso"] + r2["peso"]) / 2
    txt = (f"{len(its)} fatias · graus iguais {x['iguais']}/{x['pares']} ({100 * graus:.0f}%) · graves perdidos "
           f"{x['perdidos']} · achados {x['achados']} × ruído {r1['achados']}/{r2['achados']} · prosa {x['prosa']} × "
           f"{r1['prosa']}/{r2['prosa']} · lacunas+diligências {x['lacunas'] + x['diligencias']} × "
           f"{r1['lacunas'] + r1['diligencias']} · peso {x['peso']:.2f} × {peso_ruido:.2f} "
           f"({100 * (x['peso'] / peso_ruido - 1) if peso_ruido else 0:+.1f}%)")
    return ok, txt


def _registrar_veredito(braco: str, interruptor: str, ok: bool, txt: str) -> None:
    from compliance_agent import cerebro_compartilhado as CC
    from compliance_agent.fluxo import fila, interruptores as I
    if ok:
        con = fila.conectar()
        I.definir(con, interruptor, "1", por="ab-automatico", motivo=f"A/B {braco}: {txt}"[:500])
    texto = (f"A/B automático da perícia ({time.strftime('%d/%m/%Y')}): braço {braco} "
             f"{'PASSOU — interruptor ' + interruptor + ' LIGADO' if ok else 'REPROVADO — ' + interruptor + ' fica desligado'}. {txt}")
    import sqlite3
    try:                                    # o veredito já está no arquivo da amostra; o cérebro é a cópia
        CC.registrar(f"ab-pericia-{braco}", texto, "experiencial", "perícia E11 — cota", con=CC.conectar())
    except (sqlite3.Error, OSError, RuntimeError, ValueError) as e:
        print(f"cérebro: não registrou ({type(e).__name__}: {e})")


def _periciados_recentes(exceto: str, n: int = 8) -> list[str]:
    from compliance_agent.aplicacao.estagios import periciar as P
    pg = P.conectar(None, None)
    try:
        return [r[0] for r in pg.execute("SELECT processo FROM laudo_fatias WHERE processo <> %s GROUP BY processo "
                                         "ORDER BY max(em) DESC LIMIT %s", (exceto, n))]
    finally:
        pg.close()


def automatico(lote: int = 40) -> int:
    """Roda o que falta de cada PENDENTE, decide e liga o que passar. rc 75 = algo ficou para depois (cota/trava);
    rc 2 = pendente sem amostra (nunca rodaria)."""
    global ESTADO
    from compliance_agent.llm import claude_motor as M
    os.environ.setdefault(M.ENV_ESCOPO, M.ESCOPO_AB)     # a trava de ritmo cede só com a autorização do dono em data/
    adiado = sem_amostra = False
    for braco, cfg in PENDENTES.items():
        ESTADO = RAIZ / cfg["estado"]
        d = _ler()
        if braco in d.get("decisoes", {}):
            continue
        if not d["itens"] and cfg.get("processo"):
            selecionar(cfg["processo"], [], cfg.get("n", 12))     # 16/12: ia com um 4º argumento (TypeError)
            if not _ler()["itens"]:
                # 16/12/2026: os fatos do processo da config mudaram depois do laudo (a chave da fatia leva o bloco de
                # fatos) → nenhuma fatia comparável; amostra dos processos periciados por último
                for proc in _periciados_recentes(cfg["processo"]):
                    falta = cfg.get("n", 12) - len(_ler()["itens"])
                    if falta <= 0:
                        break
                    selecionar(proc, [], falta)
            if not _ler()["itens"]:
                print(f"{braco}: nenhuma fatia gravada com a entrada de hoje (a referência volta quando o E11 periciar"
                      " de novo) — fica para o próximo ciclo")
                adiado = True
                continue
        if not _ler()["itens"]:                  # sem amostra não há o que rodar: defeito de configuração, não espera
            print(f"{braco}: SEM AMOSTRA ({cfg['estado']} vazio e sem `processo` selecionável) — corrigir PENDENTES")
            sem_amostra = True
            continue
        for b in ("ruido", "ruido2", braco):
            d = _ler()
            if any(b not in i["bracos"] for i in d["itens"]):
                rodar(b, lote)
        d = _ler()
        if any(b not in i["bracos"] for i in d["itens"] for b in ("ruido", "ruido2", braco)):
            print(f"{braco}: braços incompletos (trava da assinatura) — fica para o próximo ciclo")
            adiado = True
            continue
        ok, txt = decidir(d, braco)
        print(f"{braco}: {'PASSOU' if ok else 'reprovado' if ok is False else 'insuficiente'} — {txt}")
        if ok is None:
            adiado = True
            continue
        d.setdefault("decisoes", {})[braco] = {"passou": ok, "numeros": txt, "em": time.strftime("%Y-%m-%d %H:%M"),
                                               "interruptor": cfg["interruptor"]}
        _gravar(d)
        _registrar_veredito(braco, cfg["interruptor"], ok, txt)
    return 2 if sem_amostra else 75 if adiado else 0


# ══ vigia (dono 22/12/2026: «sonnet 5.6 pras perícias, opus pras automelhorias… automelhoria de calibração») ══════════
# A conferência (E12) só olha o achado que EXISTE; o que o Sonnet não viu ninguém via. Todo dia o Opus relê fatias
# sorteadas do Sonnet, sem saber da resposta dele, e a diferença vai ao cérebro: é a matéria-prima da próxima régua
# (`config/pericia_calibragem_sonnet.txt`), que só muda depois de medida em fatias inéditas.
VIGIA = "data/ab_pericia_vigia.json"


def placar_vigia(d: dict) -> dict:
    """Do ponto de vista do Opus: grave que o Sonnet não graduou (perdido) ou deu 1 (rebaixado), e o que só um viu."""
    r = {"fatias": 0, "graves": 0, "perdidos": 0, "rebaixados": 0, "achados_opus": 0, "achados_sonnet": 0, "casos": []}
    for i in d["itens"]:
        o = i["bracos"].get("juiz_atual") or {}
        if not o or "erro" in o:
            continue
        r["fatias"] += 1
        r["achados_opus"] += o["achados"]
        r["achados_sonnet"] += i["ref"]["achados"]
        for eixo, g in o["graus"].items():
            if (g or 0) < 2:
                continue
            s = i["ref"]["graus"].get(eixo) or 0
            r["graves"] += 1
            r["perdidos"] += s == 0
            r["rebaixados"] += s == 1
            if s < 2:
                r["casos"].append(f"{i['processo']} fatia {i['idx']} {eixo}: Opus {g} × Sonnet {s}")
    return r


def vigiar(n: int = 12) -> int:
    """rc 75 = parou na trava da assinatura; o que faltou roda amanhã."""
    global ESTADO
    import sqlite3

    from compliance_agent import cerebro_compartilhado as CC
    from compliance_agent.aplicacao.estagios import periciar as P
    ESTADO = RAIZ / VIGIA
    pg = P.conectar(None, None)
    try:             # md5 da chave = sorteio que não depende do resultado; uma fatia por processo
        sorteadas = pg.execute(
            "SELECT processo, idx FROM (SELECT DISTINCT ON (processo) processo, idx, md5(chave) s FROM laudo_fatias "
            "WHERE motor LIKE %s AND em > now() - interval '2 days' ORDER BY processo, md5(chave)) x ORDER BY s LIMIT %s",
            (P.MODELO_SIMPLES + "%", 3 * n)).fetchall()
    finally:
        pg.close()
    falta = n - sum(1 for i in _ler()["itens"] if "juiz_atual" not in i["bracos"])
    for processo, idx in sorteadas:
        if falta <= 0:
            break
        antes = len(_ler()["itens"])
        selecionar(processo, [idx], 1)
        falta -= len(_ler()["itens"]) - antes
    rodar("juiz_atual", n)
    d = _ler()
    r = placar_vigia(d)
    d["placar"] = {**r, "em": time.strftime("%Y-%m-%d %H:%M")}
    _gravar(d)
    txt = (f"Vigia do Sonnet na perícia ({time.strftime('%d/%m/%Y')}, acumulado): {r['fatias']} fatias sorteadas e relidas "
           f"pelo Opus · graves do Opus {r['graves']}, perdidos {r['perdidos']}, rebaixados {r['rebaixados']} · achados "
           f"Sonnet {r['achados_sonnet']} × Opus {r['achados_opus']}. " + "; ".join(r["casos"][-8:]))
    print(txt)
    try:
        CC.registrar("vigia-sonnet-pericia", txt, "experiencial", "perícia E11 — calibração", con=CC.conectar())
    except (sqlite3.Error, OSError, RuntimeError, ValueError) as e:
        print(f"cérebro: não registrou ({type(e).__name__}: {e})")
    return 75 if any("juiz_atual" not in i["bracos"] for i in d["itens"]) else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("selecionar")
    s.add_argument("--processo", required=True)
    s.add_argument("--idx", default="")
    s.add_argument("--n", type=int, default=12)
    r = sub.add_parser("rodar")
    r.add_argument("--braco", required=True, choices=sorted(BRACOS))
    r.add_argument("--lote", type=int, default=12)
    au = sub.add_parser("automatico")
    au.add_argument("--lote", type=int, default=40)
    v = sub.add_parser("vigiar")
    v.add_argument("--n", type=int, default=12)
    t = sub.add_parser("relatorio")
    t.add_argument("--detalhe", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "selecionar":
        return selecionar(a.processo, [int(x) for x in a.idx.split(",") if x.strip()], a.n)
    if a.cmd == "rodar":
        return rodar(a.braco, a.lote)
    if a.cmd == "vigiar":
        return vigiar(a.n)
    if a.cmd == "automatico":
        return automatico(a.lote)
    return relatorio(a.detalhe)


if __name__ == "__main__":
    sys.exit(main())
