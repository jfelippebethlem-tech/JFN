# -*- coding: utf-8 -*-
"""Propostas ou orçamentos de empresas diferentes que são a mesma peça: percentual fixo, mesmos preços, mesmo número e mesma data.

ORIGEM. Dono, 23/12/2026: «é comum conluio de empresas fazerem documentos muito semelhantes, com escritas e erros semelhantes e percentuais fixos de
diferença nas planilhas». A comparação (`sei/propostas_autos`, detector J9) só rodava dentro da perícia, um processo por vez; aqui passa pelo acervo inteiro.
Em 1º/01/2027 ganhou o número do orçamento: em SEI-150011/000087/2026 duas empresas entregaram «ORÇAMENTO Nº 01 -19 – FEVREIRO 2026», da mesma data, com o
mesmo erro de grafia, por R$ 8.600,00 e R$ 3.600,00 (documentos 129100968 e 129101650).

SINAL, entre peças de CNPJ diferentes no mesmo processo:
  · percentual fixo ou fator constante em 5 itens ou mais;
  · preços unitários iguais, ou 40% dos valores com centavos repetidos (concorrentes de verdade: até 11%);
  · o mesmo número de orçamento com a mesma data, que o órgão não escreve em peça dele;
  · 2 erros de digitação iguais ou mais, em frase que o órgão escreveu certo, e um terço dos erros da peça que tem menos (`propostas_autos.mesmos_erros`).
  · 5 palavras coladas iguais ou mais («completacom»), que o órgão escreveu separadas, e metade das que tem a peça com menos (`propostas_autos.mesmas_coladas`).
  forte = percentual fixo, fator constante ou dois sinais no mesmo par; medio = um sinal só, ou percentual fixo em planilha
  de postos de trabalho (o piso salarial é o mesmo, e a diferença pode ser só a dos encargos).
FORA (por código, em `propostas_autos`): lista de preço oficial nas duas (SUS, EMOP, SINAPI); lotes diferentes; a mesma empresa em duas partes; formulário e preço do próprio edital; o que 3 ou mais empresas trazem (convenção, tabela oficial); versão refeita
da mesma empresa; mapa montado pelo órgão; pacotes que trazem as mesmas cotações dentro; trecho igual sozinho.
INOCENTES NÃO EXCLUÍDAS: tabela de fabricante comum; mesmo grupo econômico declarado; programa de orçamento com modelo pronto; erro de uma versão
anterior do termo de referência, corrigida depois de enviada.
MEDIÇÃO (1º/01/2027, 42.922 pastas, 1.696 com duas propostas de CNPJ lido): 50 achados na primeira passada, 27 deles o mesmo par de laboratórios com preço
da tabela SUS, que saiu. Conferidos nos autos: 080001/011663/2024 (83 itens a +2,98%), 100005/007407/2025 (três empresas), 040014/019624/2025.
ITEM B3 DO DONO, medido em 02/01/2027: 240 processos da VM-1 com 2 empresas ou mais, 1.230 pares. Erros iguais: 0 acesos; os 44 pares com algum
erro em comum eram leitura ruim da imagem ou texto do órgão, então a regra não tem acerto real medido. Mesma ordem de itens: 37 pares, quase todos na ordem do próprio
órgão, e não entrou. Mesmos centavos com preços diferentes: 0 pares.
IRMÃS: `concorrentes_mesma_autoria`, `concorrentes_mesmo_contato`, `cotantes_ligados`, `cotacoes_diferenca_fixa`.
Norma: Lei 14.133/2021 art. 23; Lei 12.529/2011 art. 36, §3º, I, d; Código Penal art. 337-F.
"""
from __future__ import annotations

import collections
import re

from compliance_agent.padroes import _pagamento_comum as C
from compliance_agent.sei import propostas_autos as PA

ID = "propostas_gemeas"
_FORTES = {"markup_uniforme", "markup_linear"}


def _do_processo(pasta, man, sel):
    props = [d for d in sel if PA.interessa(str(d.get("titulo") or ""))]
    if not props:
        return [], {}
    orgao = [d for d in sel if d not in props and PA.RX_DO_ORGAO.search(PA.nz(str(d.get("titulo") or "")))]
    docs = [((re.findall(r"\((\d{6,})\)", str(d.get("titulo") or "")) or [f"doc {d.get('i')}"])[-1], str(d.get("titulo") or ""), C.ler(pasta, man, d, PA.CHARS_MAX) or "") for d in (*props, *orgao)]
    try:
        r = PA.do_processo(docs)
    except (ValueError, ZeroDivisionError, KeyError) as e:
        print(f"{ID}: {pasta.name} não comparado: {type(e).__name__}")
        return [], {"comparacao_falhou": 1}
    cob = {"processos_com_2_propostas": int(len(r["empresas"]) >= 2), "propostas_sem_cnpj": r["sem_empresa"]}
    return ([{"processo": C.processo(pasta.name), "indicios": r["indicios"], "empresas": len(r["empresas"])}] if r["indicios"] else []), cob


def montar(b: dict) -> dict:
    pares = collections.defaultdict(list)
    for i in b["indicios"]:
        pares[(i["doc_a"], i["doc_b"])].append(i)
    ordem = sorted(pares.values(), key=lambda v: (-len({i["tipo"] for i in v} & _FORTES), -len(v)))
    forte = any({i["tipo"] for i in v if not i.get("postos")} & _FORTES or len({i["tipo"] for i in v} - {"frases_identicas"}) >= 2 for v in ordem)
    return {
        "processo": b["processo"], "fato": " ".join(sorted({d for k in pares for d in k})), "grau": "forte" if forte else "medio", "valor_pago_ob": b.get("valor_pago_ob"), "credor": b.get("credor"),
        "pares": len(ordem), "tipos": sorted({i["tipo"] for i in b["indicios"]}), "docs": sorted({d for k in pares for d in k})[:20],
        "prova": " | ".join(f"{v[0]['a'][:60]} ({v[0]['doc_a']}) × {v[0]['b'][:60]} ({v[0]['doc_b']}): " + "; ".join(PA._DIZ[i["tipo"]](i) for i in v)
                            for v in ordem[:3]) + (f" | e mais {len(ordem) - 3} par(es)" if len(ordem) > 3 else ""),
        "porque": ("cotação e proposta servem para mostrar preços formados em separado; duas peças com o mesmo número, a mesma lista ou uma diferença fixa "
                   "indicam origem comum. Não prova que o órgão ou a contratada soubessem. Inocentes não excluídas: tabela de fabricante comum, mesmo grupo "
                   "econômico declarado, programa de orçamento com modelo pronto. Requerer os arquivos originais e os e-mails de envio"),
        "fonte": "propostas e cotações nos autos (data/sei_arquivo)"}


def varrer(so: list[str] | None = None, limite: int | None = None) -> dict:
    brutos, cob, _ = C.varrer_acervo(None, _do_processo, so, limite)
    C.completar_com_ob(brutos)
    return C.resultado(ID, cob.get("processos_com_2_propostas", 0), cob, [montar(b) for b in brutos], "data/sei_arquivo")
