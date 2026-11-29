#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lê cada processo DUAS vezes — por regra e por IA — e confronta as duas leituras.

POR QUE DUAS. A leitura determinística (regex) é barata, reproduzível e não inventa; mas só acha o
que foi previsto, e cala diante de qualquer forma nova de escrever a mesma coisa. A leitura
interpretativa (LLM) generaliza e resume; mas é cara, varia entre chamadas e — este é o risco real
— pode inventar com cara de resposta. Nenhuma das duas basta.

O VALOR NÃO ESTÁ NA MÉDIA DAS DUAS: ESTÁ NA DISCORDÂNCIA. Onde as duas concordam, o fato está
duplamente confirmado e ninguém precisa ler. Onde discordam, ou a regra é estreita ou a IA inventou
— e é exatamente ali que a leitura humana vale o tempo. Este módulo existe para produzir essa fila.

Confrontado contra gabarito conferido à mão em 2026-08-12 (`tools/sei_confronto_llm`): com contexto
suficiente, o modelo `:free` acertou 14 de 14 fatos com **zero invenção**; com contexto cortado,
omitiu 5 e continuou sem inventar. Ou seja, a IA falha por OMISSÃO — que a regra cobre — e a regra
falha por ESTREITEZA — que a IA cobre. As duas juntas fecham o vão.

O SUBJETIVO SAI SEPARADO, e não se mistura com o fato. A IA também responde perguntas de juízo (o
que o processo faz, o que chama atenção, o que falta nos autos). Isso vai para um campo próprio,
`interpretacao`, marcado como opinião a conferir — nunca somado ao que é fato confrontável.

    PYTHONPATH=. .venv/bin/python -m tools.sei_leitura_dupla --processo 030001/075841/2024
    PYTHONPATH=. .venv/bin/python -m tools.sei_leitura_dupla --amostra 5 --gravar
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
import threading
from datetime import datetime
from pathlib import Path

from tools.sei_confronto_llm import texto_do_processo

_REPO = Path(__file__).resolve().parent.parent
_DB = _REPO / "data" / "compliance.db"
_ARQ = _REPO / "data" / "sei_arquivo"
# Marca de "fila vazia" lida pelo `tools/varredura_sei_lane.sh`: com ela recente, o lane não dispara
# Python à toa (laudo de 13/11/2026: ~576 disparos/dia, quase todos `resumo: {}`).
_MARCA_SEM_ALVO = _REPO / "data" / ".varredura_sei.sem_alvo"


def _marcar_sem_alvo(vazio: bool, marca: Path = _MARCA_SEM_ALVO) -> None:
    try:
        if vazio:
            marca.touch()
        else:
            marca.unlink(missing_ok=True)
    except OSError as exc:   # a marca só economiza disparo; sem ela o lane segue como antes
        print(f"[leitura_dupla] marca de fila vazia não gravada: {exc}", file=sys.stderr)


def _esp(p: str) -> str:
    """`fundamenta` → casa também `F U N D A M E N TA` (maiúscula espaçada da extração de PDF)."""
    return r"\s*".join(f"[{c}{c.upper()}]" for c in p)



# ── LEITURA DETERMINÍSTICA ──────────────────────────────────────────────────────────────────────
# Cada padrão devolve o valor MAIS FREQUENTE no processo, não o primeiro: documento administrativo
# repete o dado central em despacho, empenho e contrato, e o que aparece uma vez só costuma ser
# citação de outro processo. Frequência é o desempate honesto — e o módulo guarda quantas vezes,
# para quem quiser conferir.
_PADROES: dict[str, str] = {
    # `00000000 - SEM CONTRATO` é o texto LITERAL do SIAFE para despesa sem instrumento, e é fato
    # fiscal, não ruído: apareceu em 4 dos 15 primeiros processos lidos, e a regra não via nenhum —
    # quem via era a IA. Pagamento sem contrato é justamente o que se quer enxergar.
    # CAIXA ALTA, PELA TERCEIRA VEZ. `CONTRATO Nº3/2026` não casava com `[Cc]ontrato`, que exige o
    # resto minúsculo — o MESMO defeito já corrigido no pregão (`PREGÃO ELETRÔNICO`) e na ata
    # (`ATA DE REGISTRO DE PREÇOS`). Publicação e extrato escrevem em maiúsculas, e era justamente
    # a forma mais comum que a régua não via. Padronizo com `(?i:...)` nos três.
    # JANELA PREGUIÇOSA (`{0,24}?`). Ao tornar o `n` do `nº` opcional — porque a extração às vezes
    # o perde (`CONTRATOº 001/2023`) —, a janela GULOSA passou a comer parte do número:
    # `Contrato nº 443/2025` devolvia `3/2025`. Com `n` obrigatório isso não acontecia, porque a
    # letra ancorava a posição. Mesma armadilha da janela do ARP, duas rodadas atrás.
    "contrato": (r"(?i:contrato)[^\n]{0,24}?(?:(?i:n)[º°o.]{0,3}|[º°]{1,2})\s*(\d{1,4}/20\d{2})"
                 r"|(0{6,8}\s*-\s*SEM CONTRATO)"),
    # O DISPOSITIVO QUE INTERESSA VEM COLADO À LEI. Duas correções medidas na amostra de 2026-08-13,
    # em direções opostas:
    #   · estreita demais — exigia algarismo romano e calava diante de "art. 37, caput" e de
    #     "art. 74" solto, que a IA achou e ela não;
    #   · larga demais — ao aceitar `§`, passou a devolver "art. 5, § 2" (boilerplate de cláusula)
    #     num processo cujo dispositivo real é o art. 74 da Lei 14.133.
    # A âncora que separa os dois casos é a LEI citada por perto: dispositivo de contratação vem
    # sempre com ela ("art. 75, VIII, da Lei nº 14.133/2021"). Sem lei ao redor, é cláusula
    # contratual, não fundamento — e não entra.
    # ARTIGO CITADO ≠ ARTIGO QUE FUNDAMENTA. Medido em 58 leituras: 30 discordâncias no
    # dispositivo, e ao abrir os casos os dois leitores citavam artigos DIFERENTES E AMBOS REAIS —
    # a regra devolvia `art. 90` (rotina de liquidação da Lei 287/79), `art. 124`, `art. 27`,
    # enquanto a IA achava o enquadramento da contratação (art. 75 VIII da 14.133, art. 37 XXI da
    # CF). Documento administrativo cita dezenas de artigos; a frequência elege o mais rotineiro.
    #
    # A MARCA CERTA VEIO DO PRÓPRIO DOCUMENTO, não do meu palpite. Tentei primeiro exigir fórmula
    # de prosa ("com fulcro em", "nos termos do") e o resultado foi ZERO achado — estreitar no
    # escuro é tão ruim quanto não estreitar. Fui ler o texto: o enquadramento vem num CAMPO
    # ESTRUTURADO, `Enquadramento Legal: Lei n 14.133/2021, Art. 75, VIII`. Rótulo de formulário é
    # âncora melhor que retórica de despacho. As fórmulas de prosa ficam como segunda via.
    # DUAS ÂNCORAS QUE SÓ O TEXTO ENSINOU. Lendo os processos em que a IA achava `art. 75, VIII`
    # (dispensa emergencial — o achado que mais importa) e a regra não colhia nada:
    #   · `Emb. Legal Lei n 14.133/2021, Art. 75, VIII` — outro rótulo de formulário (embasamento);
    #   · `F U N D A M E N TA Ç Ã O : Art. 75, inciso VIII` — a extração de PDF do Diário devolve
    #     maiúsculas COM LETRAS ESPAÇADAS, e nenhum regex de palavra inteira casa com isso.
    # `_esp()` monta a alternativa tolerante ao espaçamento, para não perder o caso justamente onde
    # ele é mais caro.
    # TERCEIRA RODADA DE ÂNCORAS, e de novo vieram do texto e não do palpite. Com o leitor novo, a
    # IA passou a citar `arts. 90, 91, 92 da Lei 287/1979` — a autoridade estadual de liquidação e
    # pagamento, que é o fundamento CORRETO de processo de despesa — e a regra não os colhia. As
    # fórmulas que faltavam são as mais comuns da redação administrativa brasileira:
    # `na forma dos artigos`, `em conformidade com o que estabelece`, `requisitos dispostos nos`.
    "dispositivo": (r"(?:[Ee]nquadramento\s+[Ll]egal|[Ee]mb(?:asamento)?\.?\s+[Ll]egal|"
                    + _esp("fundamenta") + r"|com\s+fulcro|nos\s+termos|com\s+fundamento|"
                    r"na\s+forma\s+d|em\s+conformidade\s+com|dispost[oa]s?\s+n|"
                    # `[\s\S]` e não `[^\n]`: o rótulo e o artigo ficam em LINHAS diferentes
                    # (`Enquadramento Legal:\nLei n 14.133/2021, Art. 75, VIII`), e proibir a quebra
                    # de linha zerava justamente o caso mais limpo — o do formulário.
                    r"amparo\s+legal)[\s\S]{0,70}?"
                    r"[Aa]rt(?:igos?|\.)?\s*(\d{1,3})\s*[º°]?\s*,?\s*(?:inciso\s*)?([IVXLC]*|caput)"),
    # A NORMA, EM CAMPO PRÓPRIO — porque `dispositivo` devolve `art. N` e mais nada. Medido em
    # 2026-08-15: dos 1.799 processos com `dispositivo` extraído, **100%** trazem só o artigo, sem
    # a lei. A LLM, do outro lado, nomeia a norma em 425 das 465 linhas de `discordam` (91,4%).
    # `art. 82` da Lei 14.133 e `art. 82` da Lei 287/79 são coisas distintas, e a régua não sabia
    # qual — daí a 2ª maior categoria de divergência do sistema ser ESTRUTURAL, não erro de leitura.
    #
    # Campo NOVO em vez de mudar o formato de `dispositivo`: o comparador itera sobre `_FATOS`, não
    # sobre `_PADROES`, então isto é aditivo — não toca `_mesmo_dispositivo`, o placar nem o
    # `--recomparar`. Trocar `art. 90` por `Lei 287/79, art. 90` mexeria nos três de uma vez.
    "norma": (r"(?:[Ee]nquadramento\s+[Ll]egal|[Ee]mb(?:asamento)?\.?\s+[Ll]egal|[Ff]undamenta\w*|"
              r"com\s+fulcro|nos\s+termos|com\s+fundamento|na\s+forma\s+d|em\s+conformidade\s+com|"
              r"dispost[oa]s?\s+n|amparo\s+legal)[\s\S]{0,90}?"
              r"((?:Lei|LEI|Decreto|DECRETO|Lei\s+Complementar)\s*(?:Federal\s*|Estadual\s*)?"
              r"n?[º°.]?\s*[\d][\d\.]{2,}\s*(?:/\s*\d{2,4})?)"),
    "processos_citados": r"\b(\d{6}/\d{6}(?:\.\d)?/\d{4})\b",
    "cnpjs": r"\b(\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2})\b",
    # O `R$` E O NÚMERO PODEM ESTAR EM COLUNAS DIFERENTES. Medido no `080002/010108/2024`: a IA
    # achava R$ 5.078.755,43 e o maior da regra era R$ 4.518,12 — porque a tabela escreve
    # `R$                            E 5.078.755,43`, e `R\$\s?` não atravessa o espaçamento nem a
    # letra da coluna. Perder cinco milhões por causa de um layout de tabela é caro demais.
    #
    # O formato brasileiro de milhar identifica dinheiro sozinho: `\d{1,3}(\.\d{3})+,\d{2}` casa
    # 5.078.755,43 e 4.518,12 e não casa data, número de processo nem código. Fica como segunda via
    # do `R$`, que continua sendo o sinal mais forte quando existe.
    "valores": r"(?:R\$\s?([\d.]{4,18},\d{2})|\b(\d{1,3}(?:\.\d{3})+,\d{2})\b)",
    # A ATA DE REGISTRO DE PREÇOS ERA INSTRUMENTO INVISÍVEL. Achado ao ler os processos EU MESMO e
    # confrontar com a leitura da LLM grátis: ela responde `contrato: NAO_CONSTA` e está tecnicamente
    # certa — não há contrato —, só que o instrumento existe e é uma ARP. Medido no acervo: **75 de
    # 362 processos (21%) citam uma**, e nenhum dos dois leitores era perguntado sobre ela.
    #
    # Importa para a fiscalização porque "consumo de ata" é uma das rotas clássicas para adquirir
    # sem certame próprio — inclusive carona em ata de outro órgão. Campo que não se pergunta é
    # campo que não aparece, e o que não aparece não se fiscaliza.
    # `(?i:...)` pelo mesmo motivo do pregão: a publicação escreve `ATA DE REGISTRO DE PREÇOS N.º`
    # em caixa alta. O acervo não tinha revelado isso — foi o teste unitário que pegou.
    # A SIGLA TAMBÉM É O INSTRUMENTO. `Adesão a ARP nº 025/2024` é como o extrato contratual
    # escreve — e exigir a expressão por extenso perdia justamente a forma abreviada, que é a usada
    # onde o instrumento aparece de fato (extrato de adesão), não onde ele é explicado.
    # JANELA PREGUIÇOSA (`{0,20}?`). Com `{0,20}` guloso, `Adesão a ARP nº 025/2024 PE Nº 026/2023`
    # devolvia **026/2023** — a regex pulava o número da própria ata e casava o do pregão seguinte.
    # No documento inteiro a frequência mascarava o erro; só o caso isolado, escrito à mão no teste,
    # expôs. Mais uma vez: acervo grande esconde defeito que o exemplo mínimo denuncia.
    # O SIAFE DECLARA quando a despesa NÃO tem embasamento legal: `Emb. Legal não sujeito`, ao lado
    # de `Mod. Licitação 07 - Não Aplicável`. É o caso de anulação de empenho, e é ausência
    # DECLARADA — o sistema afirmando que não há, não dado faltante. Mesma família do
    # `00000000 - SEM CONTRATO`, e merece o mesmo tratamento: sai da fila humana em vez de virar
    # "a regra não achou". Achado lendo os processos à mão.
    # O TERMO DE AJUSTE DE CONTAS TEM NÚMERO PRÓPRIO, e é o TERCEIRO tipo de instrumento do acervo
    # (depois de contrato e ata). Achado lendo o `080002/019603/2024`, que traz DOIS num só processo:
    # `INSTRUMENTO: Termo de Ajuste de Contas nº 1750/2024` e `nº 1907/2024`.
    #
    # Importa porque o TAC é o instrumento do caso 🔴 da FSERJ — indeniza serviço prestado SEM
    # cobertura contratual. Sem número, os TACs eram contáveis só pelo texto do `o_que_e`; com
    # número, viram instrumento rastreável como qualquer outro.
    "tac": (r"(?i:termo\s+de\s+ajuste\s+de\s+contas)[^\n]{0,20}?"
            r"(?:(?i:n)[º°o.]{0,3}|[º°]{1,2})\s*(\d{1,5}/\d{2,4})"),
    "sem_embasamento": r"(?i:emb(?:asamento)?\.?\s+legal\s+n[ãa]o\s+sujeito)",
    # SINGULAR TAMBÉM. `ATA de Registro de Preço nº 001/2018` e `Ata de Registro de Preço nº
    # 29/2022` — o documento escreve dos dois jeitos, e exigir o plural virava ausência. Achado pelo
    # PLACAR: a régua "errava" dois casos do gabarito, e ao abrir eram grafias que ela não cobria.
    "arp": (r"(?:(?i:ata\s+de\s+registro\s+de\s+pre[çc]os?)|\bARP\b)[^\n]{0,20}?"
            r"(?:(?i:n)[º°o.]{0,3}|[º°]{1,2})\s*(\d{1,4}/\d{2,4})"),
    "datas": r"\b(\d{2}/\d{2}/20\d{2})\b",
    # `PREGÃO ELETRÔNICO N.º PE 008/23` — duas coisas que a régua não previa e que o texto ensinou:
    # a sigla `PE` ENTRE o "nº" e o número, e o ano de DOIS dígitos. A régua exigia dígito logo
    # depois do "nº" e ano de quatro, então perdia o certame inteiro. O ano curto só é aceito com a
    # palavra "Pregão" perto (a janela de 30 chars), senão `008/23` casaria com qualquer fração.
    # `(?i:...)` porque o documento escreve `PREGÃO ELETRÔNICO N.º` em CAIXA ALTA e o `[Pp]reg[ãa]o`
    # só admitia o resto minúsculo — a régua perdia justamente a forma mais comum em publicação.
    # `PE Nº 026/2023` — a sigla do Pregão Eletrônico aparece SOZINHA no extrato, sem a palavra
    # "Pregão" por perto, e o certame escapava. Exigir o `nº` logo depois do `PE` é o que impede
    # que a sigla de estado ("PE" de Pernambuco) ou qualquer par de maiúsculas vire certame.
    # `PERP 02/2020` — Pregão Eletrônico para Registro de Preços, sigla de QUATRO letras. A régua
    # aceitava 2 ou 3 (`PE`, `SRP`) e perdia o certame inteiro. E o `nº` nem sempre vem: aqui é
    # `EDITAL DE PREGÃO ELETRÔNICO PERP 02/2020`, com a sigla direto depois do nome da modalidade.
    "pregao": (r"(?:(?i:preg[ãa]o)[^\n]{0,30}?(?:(?:(?i:n)[º°o.]{0,3}|[º°]{1,2})\s*)?(?:[A-Z]{2,4}\s*)?|"
               # O `n` CONTINUA OBRIGATÓRIO neste ramo, e o teste provou o porquê: com ele
               # opcional, `Fornecedor sediado em Recife/PE 2023/2024` virava certame. Aqui a sigla
               # `PE` sozinha não distingue Pregão Eletrônico de Pernambuco — só o `nº` distingue.
               # A tolerância ao `n` perdido vale onde há o NOME do instrumento antes (contrato,
               # ata), não onde a âncora é só uma sigla de duas letras.
               r"\bPE\s*(?i:n)[º°o.]{0,3}\s*)"
               r"(\d{1,4}/(?:20)?\d{2})"),
}


def extrair_deterministico(texto: str, ano_proc: int = 0) -> dict:
    """Fatos por REGRA. Devolve `{campo: {valor, ocorrencias, alternativas}}`.

    `alternativas` existe porque um processo cita outros: mostrar só o vencedor esconderia que
    havia dois candidatos próximos — e é justamente aí que a leitura humana decide.
    """
    # FORA DO LOOP, E DE PROPÓSITO. Estas duas defesas nasceram dentro do bloco do `dispositivo` e
    # passaram a ser usadas também pelo `norma`. Deixá-las lá criaria dependência da ORDEM do dict
    # (`norma` antes de `dispositivo` = NameError), e duplicá-las criaria a cópia divergente que já
    # custou caro a esta casa no teto de dispensa. Uma definição, dois usuários.
    _RODAPE = re.compile(r"assinado\s+eletronicamente|hor[áa]rio\s+oficial\s+de\s+Bras[íi]lia|"
                         r"autenticidade\s+deste\s+documento", re.I)
    _FISCAL = re.compile(r"instru[çc][ãa]o\s+normativa|\bRFB\b", re.I)
    out: dict = {}
    for campo, pad in _PADROES.items():
        achados = re.findall(pad, texto or "")
        if campo == "valores" and achados and isinstance(achados[0], tuple):
            achados = [a or b for a, b in achados]
        if campo == "contrato":
            achados = [a or b for a, b in achados] if achados and isinstance(achados[0], tuple) else achados
            achados = ["SEM CONTRATO" if "SEM CONTRATO" in str(x).upper() else x for x in achados]
        if campo == "dispositivo":
            # O RODAPÉ DA ASSINATURA ELETRÔNICA NÃO É O FUNDAMENTO DO PROCESSO. Medido: `art. 28`
            # era o campeão em dezenas de leituras, com a IA calando — e ela estava certa. O texto
            # é `Documento assinado eletronicamente por X ... com fundamento nos art. 28º e 29º do
            # Decreto nº 48.209`, o embasamento da ASSINATURA, que o SEI carimba em TODO documento
            # assinado. Como a régua desempata por frequência, o carimbo vence sempre: quanto mais
            # documentos o processo tem, mais "fundamentado" no decreto de assinatura ele parece.
            # Duas famílias de citação que NÃO fundamentam a despesa, ambas achadas lendo o
            # processo à mão e confrontando com a LLM grátis:
            #   · o RODAPÉ da assinatura eletrônica (art. 28/29 do Decreto 48.209), em todo doc;
            #   · a REGRA TRIBUTÁRIA da planilha de retenção — `FUNDAMENTAÇÃO LEGAL: Art. 2º-A da
            #     Instrução Normativa RFB nº 1234`. É fundamento de RETENÇÃO DE IMPOSTO, não da
            #     despesa, e usa a mesma fórmula ("FUNDAMENTAÇÃO LEGAL"), então entrava limpa.
            # Medido no `420001/002058/2025`: a régua elegia `art. 289` e colhia `art. 2`, enquanto
            # o fundamento real (art. 90 da Lei 287/79, que a IA acertou) nem aparecia na lista.
            # DUAS FAMÍLIAS, DUAS JANELAS — a posição no texto é diferente e misturá-las custou um
            # falso negativo: com janela única de 90 chars à frente, `art. 90 da Lei 287/79` seguido
            # do rodapé era excluído junto.
            #   · RODAPÉ da assinatura: vem ANTES do artigo → olhar 180 chars atrás.
            #   · NORMA TRIBUTÁRIA (`Art. 2º-A da Instrução Normativa RFB`): o marcador vem logo
            #     DEPOIS do artigo, colado → olhar 40 chars à frente, e só isso.
            # A JANELA PRECISA OLHAR PARA OS DOIS LADOS. O rodapé de assinatura vem ANTES do
            # artigo; a norma tributária vem DEPOIS (`Art. 2º-A da Instrução Normativa RFB nº
            # 1234`). Olhar só para trás deixava a citação fiscal entrar limpa.
            # ARTIGO EM ALGARISMO ROMANO. O formulário do SIAFE escreve `Emb. Legal Artigo II,
            # Lei Federal nº 10.520/2002` — o art. 2º da lei do pregão, com o NÚMERO em romano.
            # A régua exigia arábico e perdia o campo inteiro. São 6 processos em 444 (1,4%), e não
            # é ruído: é campo de formulário, então reaparece conforme a cobertura cresce.
            #
            # A guarda contra confundir com INCISO é o `(?!...\d)`: em `art. 75, VIII` o romano vem
            # DEPOIS de um arábico e é inciso; aqui não há arábico algum.
            _ROMANO = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8,
                       "IX": 9, "X": 10}
            achados = [f"art. {_ROMANO[m.group(1).upper()]}"
                       for m in re.finditer(
                           r"(?i:emb(?:asamento)?\.?\s+legal|enquadramento\s+legal|"
                           r"com\s+fundamento|na\s+forma\s+d)[\s\S]{0,50}?"
                           r"(?i:art)(?:igo)?\.?\s+([IVXLC]{1,5})\b(?!\s*[.,]?\s*\d)", texto or "")
                       if m.group(1).upper() in _ROMANO]
            achados += [f"art. {m.group(1)}, {m.group(2)}".rstrip(", ")
                       for m in re.finditer(pad, texto or "")
                       if not _RODAPE.search((texto or "")[max(0, m.start() - 180):m.start()])
                       and not _FISCAL.search((texto or "")[m.start():m.end() + 40])]
        if campo == "norma":
            # A MESMA DEFESA DO `dispositivo`, E POR MEDIÇÃO. Sem ela, `Decreto nº 48.209` — o
            # rodapé "Documento assinado eletronicamente ... com fundamento nos art. 28º e 29º do
            # Decreto nº 48.209" — respondia por **239 das 347** normas colhidas numa amostra de
            # 387 processos (69%). Com a defesa, some do topo e sobra o que fundamenta a despesa:
            # Lei 287/79 (89), Lei 14.133/2021 (52), Lei 8.666 (27), Lei 10.520/2002 (6).
            # A cobertura cai de 89,7% para 62,3%, e essa queda É o sinal de que o lixo saiu.
            achados = [m.group(1) for m in re.finditer(pad, texto or "")
                       if not _RODAPE.search((texto or "")[max(0, m.start() - 180):m.start()])
                       and not _FISCAL.search((texto or "")[max(0, m.start() - 120):m.end() + 120])]
        if campo in ("contrato", "pregao", "arp", "tac"):
            # ANO IMPLAUSÍVEL É LIXO DE EXTRAÇÃO, e lixo que VENCE o campo: `arp=36/0045` e
            # `pregao=091/2073` eram o valor TOPO nos processos onde apareceram, corrompendo a
            # leitura inteira daquele processo. São 3 em ~524 (0,6%) — pouco, mas o descarte não
            # tem contrapartida: nenhum instrumento real tem ano 0045 ou 2073.
            #
            # NÃO filtro ano POSTERIOR ao processo, e isso foi medido antes de decidir: 22 casos
            # (4%) têm instrumento de ano seguinte, e é legítimo — o processo ANTECEDE o contrato
            # que ele cria. Descartá-los seria trocar 3 lixos por 22 acertos.
            def _ano_ok(v: str) -> bool:
                m = re.search(r"/(\d{2,4})$", str(v))
                if not m:
                    return True
                a = int(m.group(1))
                return 1990 <= (2000 + a if len(m.group(1)) == 2 else a) <= 2028

            achados = [x for x in achados if _ano_ok(x)]
        c = Counter(str(x) for x in achados if str(x).strip())
        if not c:
            out[campo] = {"valor": "", "ocorrencias": 0, "alternativas": []}
            continue
        ordenada = c.most_common()
        if campo == "valores":
            # Para dinheiro a frequência é a pergunta errada: o valor que importa é o MAIOR
            # (o total do empenho), e o repetido costuma ser a parcela ou o centavo do rodapé.
            ordenada = sorted(c.items(),
                              key=lambda kv: -float(kv[0].replace(".", "").replace(",", ".")))
        if campo in ("contrato", "pregao") and ano_proc:
            # FREQUÊNCIA SOZINHA ESCOLHE O CONTRATO ERRADO. Medido no `030001/075841/2024`: a regra
            # devolvia `08/2018` — um contrato ANTIGO citado no histórico — enquanto o instrumento
            # do processo é o `31/2024`. Documento administrativo cita o passado mais vezes do que
            # nomeia o presente. O desempate passa a exigir ano >= ano do processo, caindo para a
            # frequência pura só quando nenhum candidato satisfaz.
            recentes = [(v, n) for v, n in ordenada
                        if (m := re.search(r"/(20\d{2})$", v)) and int(m.group(1)) >= ano_proc]
            if recentes:
                ordenada = recentes + [x for x in ordenada if x not in recentes]
        (v, n), *resto = ordenada
        # POSIÇÃO EM QUE A RÉGUA CASOU, e não `texto.find(valor)`. A busca pela string nua acha
        # ocorrência coincidente (um `02/2023` dentro de um número de processo, por exemplo) e
        # mente sobre onde o instrumento aparece — foi assim que a guarda de janela nasceu morta,
        # medindo 0% onde a amostra manual dava 68%. É a MESMA armadilha que já me enganou ao
        # inspecionar contexto: procurar o trecho casado, nunca o valor solto.
        pos = -1
        for _m in re.finditer(pad, texto or ""):
            _cand = _m.group(0)
            if str(v) in _cand or (_m.groups() and str(v) in " ".join(g or "" for g in _m.groups())):
                pos = _m.start()
                break
        out[campo] = {"valor": v, "ocorrencias": n, "pos": pos,
                      # O CORTE ESCONDE FUNDAMENTO LEGÍTIMO. Para o dispositivo a lista de
                      # candidatos É a resposta (o processo fundamenta em vários), então cortar em 4
                      # jogava fora justamente o que a IA tinha achado.
                      # O CORTE ESCONDE CANDIDATO LEGÍTIMO — duas vezes a mesma lição. No
                      # dispositivo, porque o despacho fundamenta em vários; no VALOR, porque um
                      # processo de despesa traz dezenas de cifras e a que a IA elegeu costuma ser
                      # real, só não estava entre as quatro maiores. Guardar mais candidatos não
                      # custa nada (é JSON já gravado) e é o que permite conferir por pertinência.
                      "alternativas": [{"valor": a, "ocorrencias": b}
                                       for a, b in resto[:12 if campo in ("dispositivo", "valores")
                                                         else 4]]}
    return out


_LIMITE_S = 150   # teto por janela; acima disso o lote anda sem ela (ver `extrair_interpretativo`)
_JANELA = 40_000   # onde a resposta ainda vem completa e em ~2 s (ver `extrair_interpretativo`)


# ── LEITURA INTERPRETATIVA ──────────────────────────────────────────────────────────────────────
# O CONJUNTO DE CAMPOS TEM DE CASAR COM O TIPO DE PROCESSO. Medido nos 23 primeiros: **29 das 56
# divergências eram `nenhum_dos_dois`** — nem regra nem IA acharam, porque a maioria do acervo é
# processo de PAGAMENTO e ANULAÇÃO DE EMPENHO, que não tem pregão nem contrato próprio. Perguntar
# só por contrato e pregão enche a fila de campos que aquele processo nunca teve, e isso não é
# divergência: é pergunta errada.
#
# `valor` e `favorecido` existem em praticamente todo processo de despesa, e são justamente o que
# a fiscalização persegue — quem recebeu e quanto.
_FATOS = {
    "contrato": "número do contrato que ampara os pagamentos",
    # PRINCÍPIO GERAL NÃO É FUNDAMENTO DO PROCESSO. Medido nas 126 discordâncias do campo: a IA
    # respondia `art. 37, caput` ou `art. 37, XXI` da Constituição — correto e inútil, porque é o
    # princípio que ampara TODA contratação pública — enquanto o documento citava `art. 90 da Lei
    # 287/79` (autoridade de liquidação) ou `art. 75, VIII da 14.133` (dispensa emergencial).
    # A pergunta passa a exigir o dispositivo ESCRITO nos autos, e a recusar a generalização.
    "dispositivo": ("dispositivo legal citado NOS AUTOS para esta despesa (artigo e inciso, com a "
                    "lei). NÃO responda princípio geral como art. 37 da Constituição: quero o "
                    "dispositivo específico que o documento invoca — enquadramento da contratação "
                    "(ex.: art. 75, VIII da Lei 14.133) ou autoridade de liquidação/pagamento "
                    "(ex.: art. 90 da Lei 287/1979). Se o documento não citar nenhum, NAO_CONSTA"),
    "pregao": "número do pregão/licitação citado, se houver",
    "valor": "o MAIOR valor em reais que aparece no processo",
    "favorecido": "o CNPJ do favorecido/credor do pagamento",
    "arp": "número da Ata de Registro de Preços consumida, se houver (formato NNN/AAAA)",
    "tac": "número do Termo de Ajuste de Contas, se houver (formato NNNN/AAAA)",
}
_JUIZO = {
    "o_que_e": "em uma frase, o que este processo faz",
    "chama_atencao": "o que num processo assim mereceria conferência de um fiscal, citando o "
                     "trecho que sustenta cada ponto",
    "o_que_falta": "que documento ESPERADO para esse tipo de processo não aparece nos autos",
}
_SISTEMA = (
    "Você lê processos administrativos brasileiros para fins de fiscalização. Responda SOMENTE JSON. "
    "Nos campos de FATO use EXATAMENTE o texto do documento e responda \"NAO_CONSTA\" se não houver "
    "— nunca invente. Nos campos de JUÍZO, cite o trecho dos autos que sustenta cada afirmação; se "
    "não houver base no texto, diga que não há."
)


def extrair_interpretativo(texto: str, proc: str, *, gerar=None) -> dict:
    if gerar is None:
        # O `nous` EXISTE — só não é um "provedor" do free_llm. Está em `tools/sei_ficha.py`
        # (`_nous_cred` + `STEPFUN`), chamado direto por HTTP. Foi por isso que meu
        # `FREE_LLM_PREFER=nous` não significava nada: eu procurava um nome de provedor onde havia
        # uma função dedicada. A regra da casa estava certa e implementada; quem não a leu fui eu.
        #
        # É ele que o sweep canônico usa, e o comentário de lá diz o porquê: "SÓ o nous
        # stepfun:free (100% grátis/sem limite — diretriz do dono: gemini FORA do sweep)". Sem
        # limite é justamente o que a cascata não tinha: o cerebras estourou 429 cinquenta vezes e
        # cada leitura passou a percorrer doze provedores.
        #
        # 21/11/2026: na frente, SÓ os grátis que passaram na bancada (≥ Sonnet pelo Opus, zero invenção por código —
        # `_APROVADOS_LEITURA`); o caminho de antes fica como reserva, na mesma ordem.
        gerar = _encadear(*_gerar_aprovados(), _gerar_nous() or _gerar_cadeia_curta())
    return _interpretar(texto, proc, gerar)


def _registrar_trace(provedor: str, ok: bool, ms: int, erro: str = "") -> None:
    """Alimenta o `llm_trace.db` da casa também pelo caminho do nous — degrada em silêncio."""
    try:
        from compliance_agent.llm.free_llm import _trace
        _trace(provedor, ok, ms, erro)
    except (ImportError, OSError, RuntimeError) as exc:
        print(f"  ⚠️  trace indisponível ({type(exc).__name__})", file=sys.stderr)


def _gerar_nous(modelo_fixo: str | None = None):
    """A IA do volume de SEI. Devolve `None` (sem token) para o chamador cair na cadeia curta.
    `modelo_fixo`: um modelo do nous já aprovado na bancada (sem troca automática — se ele falhar, a cadeia segue)."""
    try:
        from tools.sei_ficha import _MAX_TOKENS as _TETO, _nous_cred, marcar_morto, modelo_morto, modelo_sweep
        tok, base = _nous_cred()
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        print(f"  ⚠️  nous indisponível ({type(exc).__name__}) — caio na cadeia curta", file=sys.stderr)
        return None
    if not tok:
        return None

    def gerar(prompt: str, sistema: str) -> str:
        import time

        import httpx
        # REGISTRAR NO TRACE DA CASA. Ao trocar o sweep para o nous eu criei um buraco de
        # observabilidade sem perceber: o nous é chamado por HTTP direto, não passa por
        # `best_free_chat`, e por isso sumiu do `data/llm_trace.db`. Foi exatamente esse trace que
        # me deixou diagnosticar a cascata de doze provedores (437 chamadas, 12% de sucesso) —
        # perder a medição do caminho PRINCIPAL seria trocar o diagnóstico pela sorte.
        _ini = time.monotonic()
        _erro = ""
        # `max_tokens` alto de propósito: stepfun é modelo de RACIOCÍNIO e gasta tokens no campo
        # `reasoning` ANTES do `content`. Teto baixo devolve content vazio com finish_reason
        # 'length', que chega aqui como "JSON inválido" — a mesma lição que o sei_ficha já pagou.
        modelo = modelo_fixo or modelo_sweep()
        while True:  # modelo do catálogo grátis morreu -> próximo da lista (sei_ficha.MODELOS_SWEEP)
            r = httpx.post(f"{base}/chat/completions", timeout=200,
                           headers={"Authorization": f"Bearer {tok}"},
                           json={"model": modelo, "temperature": 0.1, "max_tokens": _TETO, "top_p": 0.9,
                                 "messages": [{"role": "system", "content": sistema},
                                              {"role": "user", "content": prompt}]})
            if (modelo_fixo or r.status_code < 400 or not modelo_morto(r.status_code, r.text)
                    or not (modelo := marcar_morto(modelo, r.status_code, r.text))):
                break
        try:
            r.raise_for_status()
            _esc = (r.json().get("choices") or [{}])[0]
            saida = (_esc.get("message") or {}).get("content") or ""
            if not saida:
                # 09/11/2026: 47 de 259 leituras voltaram vazias com erro em branco no trace — era o
                # raciocínio do beam estourando o teto (8000, igual ao que o sei_ficha já tinha subido p/ 20000).
                _erro = f"content vazio (finish={_esc.get('finish_reason')})"
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            _erro = f"{type(exc).__name__}: {exc}"[:120]
            saida = ""
        _registrar_trace("nous", bool(saida), int((time.monotonic() - _ini) * 1000), _erro)
        return saida

    return gerar


# CADEIA SÓ DE GRATUITOS COM GUARDA REAL (§4.1 — "nunca assumir free tier"; 20/11/2026). Até aqui a cadeia era
# `setdefault("FREE_LLM_ONLY", "cerebras,zai,cohere,gemini")`: o Gemini está DESLIGADO por cobrança (a chave tem billing
# e créditos de trial não cobrem a API) e o Cerebras saiu em 09/11 (era crédito único); o `setdefault` ainda cedia a
# um FREE_LLM_ONLY do ambiente, e lista que o filtro esvaziasse caía na cascata INTEIRA (Gemini incluído). Aqui a
# lista é fechada e chamada provedor a provedor: zai e cohere com teto mensal server-side (`free_llm._MONTH_CAP`),
# openrouter com a guarda que força `:free`. Nenhum disponível → "" → a leitura sai INDISPONÍVEL, nunca paga.
# 21/11/2026: cohere SAIU — na bancada (100 processos, Opus da assinatura) acertou 81,4% contra 88,0% do Sonnet nos
# mesmos processos; a regra do dono é "grátis só entra se ≥ Sonnet". zai ficou INDISPONÍVEL na bancada (estourou os
# 150 s) e segue como estava, sem medição que o tire.
_GRATIS_LEITURA = ("zai", "openrouter")
_NUNCA = frozenset({"gemini", "cerebras"})

# APROVADOS NA BANCADA (dono 20/11: "grátis só entra na tarefa se ≥ Sonnet, ambos julgados pelo Opus, e zero erro
# grave"). Bancada de 20–21/11/2026: 100 processos da fila do acervo, prompt/janela/parser DESTE módulo, conferência
# literal por código contra a fonte + Opus da assinatura no que o código não decide; comparação PAREADA nos 76–77
# processos 100% adjudicados:
#   particle-ai/particle-1:free   93,1% × Sonnet 88,6% (27 × 40 erros), 0 invenção · mediana 20,7 s
#   qwen/qwen4-max:free (nous)    90,0% × Sonnet 88,0% (37 × 42 erros), 0 invenção · mediana 106 s; 429 "fair-share"
# Fora: as 4 Nemotron `:free` (inventaram valor/dispositivo contra a fonte), cohere e dots-3-note (< Sonnet; o dots
# saiu do catálogo do OpenRouter em 21/11). Scripts e resultados: ~/.local/state/jfn-bancada-free-20261120/.
# 29/11/2026: qwen4-max:free SUMIU da Nous (só a versão paga, US$ 1,425/4,275 por 1M) — fora (§4.1; jfn-brain 2200)
_APROVADOS_LEITURA = (("openrouter", "particle-ai/particle-1:free"),)
_TIMEOUT_OPENROUTER_S = 60      # mediana 20,7 s na bancada; a janela inteira tem `_LIMITE_S` = 150 s para a cadeia toda


def _gerar_openrouter_free(modelo: str):
    """Um modelo `:free` ESPECÍFICO do OpenRouter, pela porta única `free_llm._requisicao` (força `:free`, sem raciocínio).
    `None` sem chave; modelo sem `:free` é recusado (§4.1 — a chave tem teto 0, mas a guarda não depende disso)."""
    from compliance_agent.llm import free_llm as F
    if not modelo.endswith(":free"):
        raise ValueError(f"modelo não-grátis na leitura dupla: {modelo}")
    if not F.openrouter_available():
        return None

    def gerar(prompt: str, sistema: str = "") -> str:
        import time

        import httpx
        ini = time.monotonic()
        erro = ""
        saida = ""
        msgs = ([{"role": "system", "content": sistema}] if sistema else []) + [{"role": "user", "content": prompt}]
        chave = F._openrouter_key()          # rodízio: a 1ª chave do pool sem cota diária estourada (22/11/2026)
        cab, carga = F._requisicao(F.OPENROUTER_BASE, chave, modelo, msgs, 8000, None)
        try:
            r = httpx.post(f"{F.OPENROUTER_BASE}/chat/completions", headers=cab, json=carga,
                           timeout=_TIMEOUT_OPENROUTER_S)
            if r.status_code >= 400:
                erro = f"HTTP {r.status_code}"
                F.notar_openrouter(chave, r.status_code, r.text)   # 429 diário tira a chave; a próxima assume
            else:
                esc = (r.json().get("choices") or [{}])[0]
                saida = (esc.get("message") or {}).get("content") or ""
                if not saida:
                    erro = f"content vazio (finish={esc.get('finish_reason')})"
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            erro = f"{type(exc).__name__}: {exc}"[:120]
        F._trace("openrouter", bool(saida), int((time.monotonic() - ini) * 1000), erro, modelo=modelo)
        return saida
    return gerar


def _gerar_aprovados() -> list:
    """Os geradores dos `_APROVADOS_LEITURA`, na ordem; `None` onde falta credencial (o `_encadear` pula)."""
    out = []
    for prov, modelo in _APROVADOS_LEITURA:
        out.append(_gerar_openrouter_free(modelo) if prov == "openrouter" else _gerar_nous(modelo))
    return out


def _encadear(*geradores):
    """O primeiro gerador que devolver texto vence; vazio, `None` ou erro → o próximo. Nada responde → ""
    (a leitura sai INDISPONÍVEL, nunca inventada nem paga)."""
    vivos = [g for g in geradores if g is not None]

    def gerar(prompt: str, sistema: str = "") -> str:
        for g in vivos:
            try:
                r = g(prompt, sistema)
            except Exception as exc:  # noqa: BLE001 — um provedor fora não derruba a leitura; o próximo tenta
                print(f"  ⚠️  gerador da leitura falhou ({type(exc).__name__}) — próximo", file=sys.stderr)
                continue
            if (r or "").strip():
                return r
        return ""
    return gerar


def _gerar_cadeia_curta():
    """Rede de segurança quando o nous não tem token: SÓ `_GRATIS_LEITURA`, nunca a cascata geral do `free_llm`."""
    from compliance_agent.llm import free_llm as F
    ordem = [p for p in _GRATIS_LEITURA if p not in _NUNCA and not F.desligado(p)]

    def gerar(prompt: str, sistema: str = "") -> str:
        import time

        import httpx
        for p in ordem:
            if F._em_cooldown(p):
                continue
            ini = time.monotonic()
            try:
                if p == "openrouter":
                    if not F.openrouter_available():
                        continue
                    r = F.openrouter_chat(prompt, system=sistema)
                else:
                    if not F.extra_available(p):     # inclui o teto mensal (§4.1)
                        continue
                    r = F.extra_chat(p, prompt, system=sistema)
            except (OSError, RuntimeError, ValueError, KeyError, TypeError, httpx.HTTPError) as e:
                # provedor fora: o próximo, e o erro fica no trace
                F._trace(p, False, int((time.monotonic() - ini) * 1000), f"{type(e).__name__}: {e}")
                F._marcar_cooldown(p, e)
                continue
            F._trace(p, bool((r or "").strip()), int((time.monotonic() - ini) * 1000))
            if (r or "").strip():
                return r
        return ""
    return gerar


def _interpretar(texto: str, proc: str, gerar) -> dict:
    """As janelas, a salvação de resposta cortada e o teto de tempo — dado um leitor já escolhido."""
    campos = "\n".join(f'- "{k}": {v}' for k, v in {**_FATOS, **_JUIZO}.items())
    # LER EM JANELAS, NÃO DE UMA GOLADA. A latência não cresce com o texto: ela DESABA num
    # precipício. Medido no provedor: 40.000 chars → 1,6 s com JSON completo (170 chars de
    # resposta); 120.000 → **452 s**, e a resposta encolhe para 25 chars. Acima de ~100k o modelo
    # degrada e devolve quase nada, então mandar o processo inteiro é mais lento E pior — pagava-se
    # 9 minutos por uma resposta amputada.
    #
    # A janela cobre o mesmo texto em pedaços digeríveis e para na primeira que responder o
    # essencial: documento administrativo repete o cabeçalho, e o contrato/dispositivo costuma
    # estar no começo. As demais só entram se faltou campo.
    # UM PROCESSO LENTO NÃO PODE TRAVAR O LOTE. Medido: o mesmo caminho de código levou 2,4 s num
    # processo e passou de 600 s em outro — a variância é POR PROCESSO (o modelo gera resposta longa
    # para autos complexos), não por provedor nem por tamanho de prompt, hipóteses que já testei e
    # refutei. `best_free_chat` não aceita timeout e a chamada bloqueia, então o limite tem de vir
    # daqui: a doutrina da casa "um processo ruim não derruba o lote" vale para o TEMPO também.
    #
    # Janela estourada vira janela sem resposta — segue para a próxima, e o que já foi colhido
    # continua valendo (é a mesma lógica da salvação de resposta cortada).
    def _com_limite(prompt: str) -> str:
        # THREAD DESCARTÁVEL, NÃO POOL. Duas armadilhas, ambas medidas:
        #
        # 1. Com `with ThreadPoolExecutor(...)`, o `__exit__` faz `shutdown(wait=True)` e ESPERA a
        #    thread lenta: com limite de 3 s o processo levou 60 s, o teto era enfeite.
        # 2. Com pool de módulo (4 trabalhadores), as chamadas ABANDONADAS ocupam os trabalhadores.
        #    A partir da quarta, tudo entra em fila — e o tempo de FILA conta no teto, criando
        #    estouro em cascata. Medido: 10 janelas estouradas para 2 processos lidos.
        #
        # Uma thread nova por chamada, `daemon=True`: a abandonada não segura trabalhador nenhum
        # nem impede o processo de encerrar, e morre sozinha pelos timeouts de HTTP da cadeia.
        caixa: dict = {}

        def _correr():
            try:
                caixa["r"] = gerar(prompt, _SISTEMA) or ""
            except (RuntimeError, OSError, ValueError) as exc:
                # A cadeia grátis levanta RuntimeError quando todos os provedores caem; rede e
                # parse cobrem o resto. Guardar o motivo em vez de engolir: leitura sem resposta
                # tem de dizer POR QUE, senão vira o mesmo silêncio que o `nao_parseei` mascarava.
                caixa["erro"] = f"{type(exc).__name__}: {exc}"

        t = threading.Thread(target=_correr, daemon=True)
        t.start()
        t.join(_LIMITE_S)
        if t.is_alive():
            print(f"  ⏱️  {proc}: janela passou de {_LIMITE_S}s — sigo sem ela", file=sys.stderr)
            return ""
        return caixa.get("r", "")

    bruto = ""
    vistos = 0          # quanto texto a IA REALMENTE leu (ver `fora_da_janela_da_ia`)
    for ini in range(0, max(len(texto), 1), _JANELA):
        pedaco = texto[ini:ini + _JANELA]
        if len(pedaco) < 200 and ini:
            break
        bruto = _com_limite(f"PROCESSO {proc} (trecho {ini // _JANELA + 1}):\n\n{pedaco}"
                            f"\n\nResponda em JSON:\n{campos}")
        vistos = ini + len(pedaco)
        if bruto and sum(f'"{k}"' in bruto for k in _FATOS) >= 3:
            break
    if not bruto:
        return {"estado": "indisponivel", "motivo": "IA sem cota — NÃO mediu (≠ nada a apontar)"}
    # UM PROCESSO RUIM NÃO DERRUBA O LOTE. Um modelo `:free` devolveu JSON com vírgula faltando e o
    # `json.loads` estourou no meio da amostra, matando os cinco processos seguintes. A doutrina já
    # é da casa (o sweep do SEI a aplica); faltava aqui. Resposta impossível de ler vira
    # `nao_parseei`, que é um ESTADO — e estado se conta, exceção derruba.
    d = {}
    try:
        from compliance_agent.llm.json_resposta import extrair_json
        d = extrair_json(bruto) or {}
    except ImportError:
        m = re.search(r"\{.*\}", bruto, re.S)
        try:
            d = json.loads(m.group(0)) if m else {}
        except ValueError:
            d = {}
    except ValueError:
        d = {}
    if not isinstance(d, dict) or not d:
        # RESPOSTA CORTADA NÃO É RESPOSTA PERDIDA. Medido em 37 processos: **9 (24%) caíam em
        # `nao_parseei` — e ao abrir o bruto, o modelo tinha respondido CERTO.** O JSON começa
        # correto e é cortado no meio porque `chama_atencao` (lista de objetos) estoura o limite de
        # saída antes de fechar a chave. Eu descartava contrato, dispositivo e pregão já
        # preenchidos por causa de um `}` que faltou.
        #
        # A salvação é conservadora: só aceita par `"campo": "valor"` com a aspa de fechamento
        # PRESENTE — sem ela o valor pode estar cortado no meio, e meio valor é pior que nenhum.
        # Vira `ok_parcial`, não `ok`: quem lê o laudo tem de saber que veio de resposta truncada.
        salvos = {}
        for k in {**_FATOS, **_JUIZO}:
            if m := re.search(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)"' % re.escape(k), bruto):
                salvos[k] = m.group(1)
        if salvos:
            return {"estado": "ok_parcial", "chars_vistos": vistos,
                    "fatos": {k: salvos.get(k, "") for k in _FATOS},
                    "interpretacao": {k: salvos.get(k, "") for k in _JUIZO},
                    "salvos_de_resposta_cortada": sorted(salvos)}
        return {"estado": "nao_parseei", "bruto": bruto[:300]}
    return {"estado": "ok", "chars_vistos": vistos,
            "fatos": {k: d.get(k, "") for k in _FATOS},
            "interpretacao": {k: d.get(k, "") for k in _JUIZO}}


def _norm(v) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^0-9A-Za-z]", "", t).upper()


def _dispositivo(v: str) -> tuple:
    """(lei, artigo, inciso) — dispositivo legal não se compara por texto, se compara por peça."""
    t = str(v or "")
    lei = m.group(1).replace(".", "") if (m := re.search(r"(?:Lei|LEI)[^\d]{0,12}(\d[\d.]{2,9})", t)) else ""
    art = m.group(1) if (m := re.search(r"[Aa]rt(?:igos?|\.)?\s*(\d{1,3})", t)) else ""
    inc = m.group(1).upper() if (m := re.search(
        r"[Aa]rt(?:igos?|\.)?\s*\d{1,3}\s*[º°]?\s*,?\s*(?:inciso\s*)?\b([IVXLC]{1,6})\b", t)) else ""
    return (lei, art, inc)


def _mesmo_dispositivo(a: str, b: str) -> bool:
    """MESMA RESPOSTA ESCRITA DIFERENTE NÃO É BRIGA. `art. 75, VIII` e
    `Lei nº 14.133/2021, Art. 75º, VIII` são o mesmo dispositivo — e caíam como discordância porque
    o `º` vira `O` na normalização e quebra a comparação por substring. Eram **19 das 23 brigas**.

    A comparação certa é por peça. A LEI entra na conta quando os dois a citam: art. 75 da 14.133 e
    art. 75 da 8.666 são dispositivos diferentes, e tratá-los como iguais seria pior que o defeito
    original. Quando só um lado cita a lei, comparam-se artigo e inciso — o que o texto deu.
    """
    la, aa, ia_ = _dispositivo(a)
    lb, ab, ib = _dispositivo(b)
    if not aa or not ab or aa != ab:
        return False
    if la and lb and la != lb:
        return False
    return not (ia_ and ib) or ia_ == ib


def pagamento_do_processo(proc: str) -> dict:
    """O que o processo PAGOU, pela Ordem Bancária — não pelo que o texto diz.

    MEDIDO, e é por isso que este bloco existe: extrair o favorecido do texto por regex acerta **36%**
    (13 de 36 processos com OB vinculada, conferido contra `ordens_bancarias`). A variante por
    vizinhança ganha um caso — 39%, ruído. E o TETO de qualquer régua de texto é **58%**: em 42% dos
    processos o CNPJ de quem recebeu não está escrito ali. Não é régua estreita, é fonte errada.

    A regra nº 2 da casa já dizia onde está a verdade: **OB = pagamento**. Com a junção por
    `numero_sei` consertada (era 0,2% do acervo, agora 62%), a fonte canônica ficou alcançável.

    O confronto muda de natureza para melhor: em vez de duas leituras do mesmo texto, passa a ser o
    que o processo DIZ contra o que foi PAGO — que é a pergunta da fiscalização.

    FONTE: SIAFE, só OB paga (`_ob_paga`, Guia de Devolução descontada) — `correlacao_sei.obs_por_processo`. Até
    20/11/2026 lia o espelho TFE e o árbitro `_ob_arbitra` comparava com OB cancelada/anulada.
    """
    from compliance_agent.correlacao_sei import obs_por_processo
    obs = obs_por_processo(proc)
    if not obs:
        return {"tem_ob": False}
    porc: Counter = Counter()
    for o in obs:
        porc[(str(o.get("favorecido_cpf") or ""), str(o.get("favorecido_nome") or ""))] += o.get("valor") or 0
    (cpf, nome), val = max(porc.items(), key=lambda kv: kv[1])
    return {"tem_ob": True, "n_obs": len(obs), "total": sum(o.get("valor") or 0 for o in obs),
            "maior_favorecido": cpf, "maior_favorecido_nome": nome, "maior_valor": val,
            "n_favorecidos": len(porc),
            # O CONJUNTO, não só o maior. Um processo do acervo paga 1.199 favorecidos (repasse do
            # PNAE às escolas): ali "o favorecido" não tem resposta única, e cobrar da IA o MAIOR
            # fabricaria briga onde ela acertou um dos legítimos. A conferência certa é pertinência.
            "favorecidos": {re.sub(r"\D", "", c) for c, _ in porc}}


def _valor_num(v):
    """`R$ 1.038.330,00`, `1038330.00` e `233014.52` → float. `None` quando não é número."""
    t = re.sub(r"[^\d,.]", "", str(v or ""))
    if not t:
        return None
    t = t.replace(".", "").replace(",", ".") if "," in t else t.replace(",", "")
    try:
        return float(t)
    except ValueError:
        return None


def _ob_arbitra(v_regra, v_ia, pago: dict) -> bool:
    """A Ordem Bancária dá razão à IA, e por larga margem?

    MEDIDO nas 116 discordâncias de valor: nas 81 arbitráveis, a OB corrobora a **IA em 76 e a régua
    em 2**. A causa é estrutural e apareceu ao ler o texto: a régua responde "o maior número do
    documento", e processo de despesa carrega QUADRO ORÇAMENTÁRIO inteiro. No `080002/020895/2024`
    ela devolvia R$ 174.084.499,56 — o `TOTAL` de uma tabela de orçamento —, enquanto a IA dizia
    R$ 6.615.200,00 e a OB do processo somava R$ 6.535.472,00.

    Com árbitro canônico não há o que um humano decida: a regra nº 2 da casa diz que OB é a verdade
    sobre o que se pagou. Exijo margem LARGA (o dobro de proximidade) para não arbitrar empate.
    """
    if not pago.get("tem_ob") or not pago.get("total"):
        return False
    ob = pago["total"]
    a, b = _valor_num(v_regra), _valor_num(v_ia)
    if a is None or b is None:
        return False
    # PERTO, NÃO APENAS MAIS PERTO. A versão anterior exigia só que a IA vencesse a régua na
    # distância até a OB — e "vencer" não é "acertar". Medido em 2026-08-21: das 913 linhas com este
    # selo, **215 (23,5%)** tinham a IA a mais de 3× (ou menos de 1/3) da OB; o pior caso dava
    # `ia_corroborada_pela_ob` a R$ 96.139.630,32 contra uma OB de R$ 1.471.290,59 — 65× de
    # distância, com selo de CONFIRMAÇÃO.
    #
    # O estado se chama "corroborada pela OB": corroborar exige proximidade ABSOLUTA. Quando a IA
    # também está longe, ninguém acertou — e o caso é da fila humana, não de arquivamento silencioso.
    # Foi assim que o `080002/017280/2024` ganhou etiqueta de R$ 13.032.755,52 (valor anual de OUTRO
    # lote, de OUTRO processo, colhido de publicação coletiva do D.O.) sobre uma OB de R$ 585.651,42.
    if ob <= 0 or not (ob / 3 <= b <= ob * 3):
        return False
    return abs(b - ob) < abs(a - ob) * 0.5


def _empate_no_topo(campo_det: dict) -> bool:
    """A régua ELEGEU ou apenas DESEMPATOU?

    O extrator escolhe o candidato mais frequente. Quando a alternativa aparece tantas vezes quanto
    a vencedora, esse "mais frequente" não existe: o vencedor saiu da ordem de varredura, que é
    arbitrária. Medido no acervo: em `pregao`, 34,9% dos vencedores estão empatados e 58,3% vencem
    com UMA ocorrência; em `tac`, 27,4% e 43,2%.
    """
    if not isinstance(campo_det, dict) or not campo_det.get("valor"):
        return False
    n = campo_det.get("ocorrencias") or 0
    alts = campo_det.get("alternativas") or []
    if not n or not alts:
        return False
    topo_alt = max((a.get("ocorrencias") or 0) for a in alts)
    # SEM CONTAGEM NÃO HÁ EMPATE. Quando o campo não traz `ocorrencias`, "não sei quantas vezes"
    # não é "apareceram o mesmo tanto" — e tratar ausência de dado como empate anistiava
    # divergência legítima. Um teste que já existia pegou isto na primeira execução.
    return topo_alt > 0 and topo_alt >= n


def _na_lista(v_ia, campo_det: dict) -> bool:
    """O valor da IA está entre os candidatos que a regra colheu? Compara SÓ DÍGITOS.

    `_norm` preserva letras, então `R$ 4.100.955,10` virava `R410095510` e nunca casava com o
    `410095510` da regra — mesmo com o valor estando na lista. Dinheiro se compara por dígito: o
    cifrão, o ponto de milhar e a vírgula decimal são grafia, não conteúdo. Medido: o leitor novo
    devolve ora `R$ 4.100.955,10`, ora `233014.52` (padrão americano), e as duas grafias têm de
    encontrar o mesmo número.
    """
    so_digitos = lambda x: re.sub(r"\D", "", str(x or ""))   # noqa: E731
    alvo = so_digitos(v_ia)
    if not alvo:
        return False
    return any(so_digitos(x) == alvo for x in
               [campo_det.get("valor", "")] + [a["valor"] for a in campo_det.get("alternativas", [])])


def comparar(det: dict, ia: dict, pago: dict, texto: str = "") -> dict:
    """Só a COMPARAÇÃO das duas leituras — sem ler nada, sem chamar IA.

    Existe separada porque as RÉGUAS MUDAM E AS LEITURAS NÃO. Cada conserto do comparador (ausência
    concorde, dispositivo por pertinência, `SEM CONTRATO` = `NAO_CONSTA`) só valia para os processos
    lidos DEPOIS dele: a tabela virava um mosaico de réguas, e somar linhas medidas com réguas
    diferentes é somar o que não se soma.

    As duas leituras já estão gravadas. Recomparar custa ZERO chamada de IA — só reprocessa o que
    está no banco. Ver `--recomparar`.
    """
    acordo, discordancia, ausencia = {}, {}, {}
    _DE_PARA = {"valor": "valores", "favorecido": "cnpjs"}   # o nome da pergunta ≠ o do padrão
    # `arp` casa direto: mesmo nome na pergunta e no padrão.
    fatos_ia = ia.get("fatos") or {}
    for campo in _FATOS:
        # CAMPO QUE A IA NUNCA FOI PERGUNTADA NÃO É CAMPO QUE ELA PERDEU. Ao acrescentar `arp` e
        # `tac` ao formulário, as leituras ANTIGAS passaram a exibir tudo que a régua achava como
        # `so_regra` — 196 linhas de fila que não são divergência nenhuma, só ausência de pergunta.
        #
        # A marca é a CHAVE FALTANDO: o extrator preenche todo campo perguntado (mesmo vazio), então
        # chave ausente significa "esta leitura é anterior ao campo". O `--recomparar` não conserta
        # isso — ele reaplica a régua, não refaz a pergunta —, e por isso o estado tem de dizer a
        # verdade em vez de fingir divergência.
        if ia.get("estado") in ("ok", "ok_parcial") and campo not in fatos_ia:
            ausencia[campo] = {"regra": det.get(_DE_PARA.get(campo, campo), {}).get("valor", ""),
                               "ia": "", "estado": "nao_perguntado",
                               "ocorrencias_regra": 0}
            continue
        v_det = det.get(_DE_PARA.get(campo, campo), {}).get("valor", "")
        v_ia = fatos_ia.get(campo, "")
        n_det, n_ia = _norm(v_det), _norm(v_ia)
        # CAMPO NUMÉRICO EXIGE NÚMERO. A IA respondeu "Pregão Eletrônico" — a modalidade, não o
        # número — e isso entrava como se fosse achado que a regra perdeu. Sem dígito e sem o token
        # de ausência do SIAFE, não é resposta para `contrato`/`pregao`.
        # E MÁSCARA NÃO É NÚMERO: a IA devolveu "0XX/2023" — placeholder do próprio documento —
        # e com dígito ele passaria como resposta.
        _mascara = bool(re.search(r"[Xx]{2,}", str(v_ia)))
        _sem_digito = campo in ("contrato", "pregao") and (
            _mascara or (not re.search(r"\d", str(v_ia))
                         and "SEM CONTRATO" not in str(v_ia).upper()))
        if not n_ia or _sem_digito or n_ia in ("NONE", "NULL", "NA") or "NAOCONSTA" in n_ia:
            # "SEM CONTRATO" E "NAO_CONSTA" SÃO A MESMA RESPOSTA. O primeiro é o literal do SIAFE
            # (`00000000 - SEM CONTRATO`, o sistema declarando que não há instrumento); o segundo é
            # a IA dizendo que não achou. Os dois afirmam ausência de contrato — e eu contava como
            # "a regra achou algo que a IA perdeu", jogando na fila humana uma concordância.
            # ORDEM IMPORTA, e o teste provou: este ramo captura TODO caso em que a IA calou, então
            # uma verificação posta num `elif` mais abaixo nunca roda. O `Emb. Legal não sujeito`
            # tinha de entrar AQUI — recomparar 409 leituras com zero mudanças foi o sinal de que o
            # ramo estava morto.
            # A IA NÃO PODE PERDER O QUE NÃO LEU. Medido em 60 casos de `pregao so_regra`: **41
            # (68%) tinham o valor ALÉM dos 40k que a IA lê** — um deles no caractere 129.161. A
            # assimetria é do desenho: a IA para na primeira janela que responde, a régua varre
            # 150k. Chamar isso de "a IA perdeu" é medir o leitor pela minha decisão de custo.
            _vistos = ia.get("chars_vistos") or 0
            _pos = det.get(_DE_PARA.get(campo, campo), {}).get("pos", -1)
            estado = ("fora_da_janela_da_ia"
                      # TODO CAMPO LIDO DO TEXTO, não só os instrumentos. Deixei `dispositivo` e
                      # `valor` de fora na primeira versão sem motivo, e o dado desmentiu: num caso
                      # real o fundamento estava no caractere 110.032 com a IA tendo lido 80.000.
                      # `favorecido` fica fora de propósito — ali a régua lê da Ordem Bancária, não
                      # do texto, e posição não significa nada.
                      if (campo in ("contrato", "pregao", "arp", "tac", "dispositivo", "valor")
                          and n_det and _vistos and _pos >= _vistos)
                      else "ausencia_declarada" if campo == "contrato" and "SEMCONTRATO" in n_det
                      else "ausencia_declarada"
                      if (campo == "dispositivo" and not n_det
                          and det.get("sem_embasamento", {}).get("ocorrencias"))
                      # SILÊNCIO DO TEXTO NÃO É BRIGA QUANDO A FONTE JÁ RESOLVEU. Em 46 casos — a
                      # maior categoria da fila — o lado da "regra" era a ORDEM BANCÁRIA, que na
                      # regra nº 2 da casa é a verdade sobre quem recebeu, e a IA apenas não achou
                      # o CNPJ escrito no processo (muitos não o escrevem). Mandar isso para a fila
                      # de leitura humana é pedir que alguém confira o que já está confirmado pela
                      # fonte canônica: o que o texto cala, a OB já disse.
                      # lê de `favorecido_ob`, não de `cnpjs`: a OB passou a viver em campo separado
                      # para não contaminar a medição do leitor (ver `confrontar`). O estado
                      # continua valendo — o que o texto cala, a OB já disse —, e agora ele vale
                      # mesmo quando o texto NÃO traz CNPJ nenhum, que é justamente o caso comum.
                      else "so_fonte_canonica" if (campo == "favorecido"
                                                   and pago.get("tem_ob"))
                      else "so_regra" if n_det else "nenhum_dos_dois")
        # A OB ARBITRA A RESPOSTA DA IA — E ISSO VEM ANTES DE `so_ia`. Ordem consertada quando a OB
        # saiu de `cnpjs` para `favorecido_ob`: com o texto silencioso, `n_det` fica vazio e o ramo
        # `not n_det` capturava tudo como "só a IA falou", jogando fora a arbitragem. Mas a OB SABE
        # quem recebeu, mesmo que o texto cale — e usá-la para julgar a IA não contamina medida
        # nenhuma, porque ela julga a IA, não é a resposta da RÉGUA. Foi a distinção que faltava:
        # a OB como ÁRBITRO é legítima; a OB como resposta da régua era circular.
        elif campo == "favorecido" and pago.get("tem_ob") and \
                re.sub(r"\D", "", str(v_ia)) in pago["favorecidos"]:
            estado = "acordo"     # acertou UM dos que de fato receberam — basta
        elif campo == "favorecido" and pago.get("tem_ob"):
            estado = "discordam"  # a OB diz quem recebeu, e não foi quem a IA apontou
        elif not n_det:
            estado = "so_ia"
        elif campo == "valor" and _ob_arbitra(v_det, v_ia, pago):
            estado = "ia_corroborada_pela_ob"
        elif campo == "valor" and _na_lista(v_ia, det.get("valores", {})):
            # ARITMÉTICA DECIDE, NÃO O HUMANO. Era a maior categoria da fila (72 linhas). O padrão:
            # o valor da IA estava entre os candidatos da REGRA, só não era o maior — os dois leram
            # os mesmos números e discordaram do RANQUE. Só que "qual é o maior" tem resposta
            # objetiva: se ambos viram R$ 6.644.000,00 e R$ 6.615.200,00, não há o que um humano
            # decida. Fila é para dúvida, não para conferir conta.
            #
            # Quando o valor da IA NÃO está na lista, aí sim ficaram: leram números diferentes, e
            # isso é ou régua cega ou invenção do modelo — as duas merecem o olho.
            estado = "ia_errou_o_maior"
        elif (campo in ("contrato", "pregao", "arp")
              and _na_lista(v_ia, det.get(_DE_PARA.get(campo, campo), {}))
              and len({a["valor"] for a in
                       det.get(_DE_PARA.get(campo, campo), {}).get("alternativas", [])}) >= 1):
            # A PERGUNTA NÃO TEM RESPOSTA ÚNICA EM METADE DO ACERVO. Medido em 467 leituras:
            # **49% dos processos citam mais de um contrato distinto**, 29% mais de um pregão, 16%
            # mais de uma ata. Um processo trazia quatro atas, quatro pregões e um TAC — é compêndio
            # de extratos, não um instrumento só.
            #
            # Quando os dois leitores escolhem do MESMO conjunto, não discordam sobre o documento:
            # respondem uma pergunta mal posta. Mandar isso para a fila humana é pedir que alguém
            # decida qual dos quatro contratos "é" o contrato — decisão que o próprio processo não
            # tomou. Mesmo tratamento dado ao favorecido de 1.199 recebedores.
            estado = "varios_instrumentos"
        elif campo == "dispositivo" and (
                _mesmo_dispositivo(v_det, v_ia)
                # PERTINÊNCIA, NÃO IDENTIDADE — a mesma lição que resolveu o `favorecido`. Um
                # despacho fundamenta em VÁRIOS dispositivos (o procedimental e o substantivo), e
                # exigir que os dois leitores elejam o mesmo produz briga onde há concordância: a
                # regra dizia `art. 28` (o decreto de execução), a IA dizia `art. 37, XXI` da CF, e
                # ambos estavam escritos no processo. Medido: com identidade, 1 acordo em 30.
                #
                # Conferido nos candidatos que a REGRA colheu — se o artigo da IA está entre eles,
                # os dois leram o mesmo documento e escolheram ênfases diferentes, o que não é
                # divergência de leitura. Fora da lista, aí sim é briga.
                or any(_mesmo_dispositivo(a["valor"], v_ia)
                       for a in det.get("dispositivo", {}).get("alternativas", []))):
            estado = "acordo"
        elif n_det in n_ia or n_ia in n_det:
            estado = "acordo"
        elif campo in ("contrato", "pregao", "arp", "tac") and _empate_no_topo(
                det.get(_DE_PARA.get(campo, campo), {})):
            # A RÉGUA NÃO ELEGEU — DESEMPATOU. Quando a alternativa tem tantas ocorrências quanto a
            # vencedora, o "valor" da régua saiu de desempate arbitrário, não de medida, e pôr isso
            # na fila humana é pedir que alguém arbitre uma briga que o texto não tem.
            #
            # Medido em 2026-08-15 no `080002/000803/2025`: TAC `1840/2024` com UMA ocorrência e
            # cinco alternativas com uma cada — empate quíntuplo. Pior, o vencedor era de OUTRA
            # empresa (ANDRÔMEDA, processo `016649/2024`), colhido de um extrato do D.O. que publica
            # 27 Termos de Ajuste de Contas de uma vez.
            #
            # ESCOPO DELIBERADAMENTE ESTREITO. No acervo, 566 das 1.537 linhas de `discordam` (36,8%)
            # têm vencedor empatado, mas 245 são `valor` e 144 `dispositivo` — perguntas de natureza
            # diferente, que merecem estudo próprio antes de mudar. Aqui só entram os INSTRUMENTOS
            # (77 linhas), onde a pluralidade já é doutrina medida: 49% dos processos citam mais de
            # um contrato distinto.
            estado = "varios_instrumentos"
        else:
            estado = "discordam"
        # OS DOIS DIZEREM "NÃO EXISTE" NÃO É DIVERGÊNCIA. Medido em 31 processos: das 77 linhas na
        # fila, **61 eram a IA respondendo `NAO_CONSTA` com a regra vazia** — a MESMA resposta, posta
        # na fila de leitura humana como se os leitores brigassem. Isso inflava a divergência e
        # afogava o sinal de verdade, que são as 16 linhas onde alguém achou algo.
        #
        # Mas também não é acordo: acordo é os dois acharem o MESMO valor. Concordar sobre ausência
        # é o terceiro estado — o mesmo veredito de três valores que o painel já usa (OK/FALHOU/NÃO
        # MEDI): declarar que não há o que comparar em vez de fingir um dos dois extremos.
        destino = (acordo if estado == "acordo"
                   else ausencia if estado in ("nenhum_dos_dois", "ausencia_declarada",
                                               "so_fonte_canonica", "ia_errou_o_maior",
                                               "ia_corroborada_pela_ob", "nao_perguntado",
                                               "varios_instrumentos", "fora_da_janela_da_ia")
                   else discordancia)
        destino[campo] = {
            "regra": v_det, "ia": v_ia, "estado": estado,
            "ocorrencias_regra": det.get(campo, {}).get("ocorrencias", 0)}
    return {"acordo": acordo, "discordancia": discordancia, "ausencia_concorde": ausencia}


def confrontar(proc: str, *, max_chars: int = 250_000, gerar=None) -> dict:
    """Lê pelos dois caminhos e devolve o laudo com a FILA DE DISCORDÂNCIA."""
    texto = texto_do_processo(proc, max_chars=max_chars)
    if not texto:
        return {"ok": False, "processo": proc, "erro": "processo não está no acervo"}
    _m = re.search(r"/(\d{4})$", proc)
    det = extrair_deterministico(texto, ano_proc=int(_m.group(1)) if _m else 0)
    ia = extrair_interpretativo(texto, proc, gerar=gerar)
    pago = pagamento_do_processo(proc)
    if pago.get("tem_ob"):
        # A OB PREPONDERA sobre o regex para dinheiro e favorecido — é a fonte canônica da casa.
        #
        # MAS EM CAMPO SEPARADO, e isto é conserto de uma CIRCULARIDADE que me enganou por semanas.
        # Enquanto o valor da OB SOBRESCREVIA `cnpjs`, o placar comparava o favorecido da régua com
        # um gabarito que vem da MESMA OB: 75% das comparações eram a OB contra ela mesma, e eu
        # publicava "régua 93% × LLM 70%". Com a régua lendo o TEXTO, o número inverte para
        # **LLM 64% × régua 47%** — a LLM grátis lê o favorecido MELHOR que o regex, em todas as
        # unidades com amostra.
        # O dado da OB não se perde: fica em `favorecido_ob`, onde é fato declarado e continua
        # servindo ao comparador (`so_fonte_canonica`) sem contaminar a medição do leitor.
        det["favorecido_ob"] = {"valor": pago["maior_favorecido"], "ocorrencias": pago["n_obs"],
                                "fonte": "ordem bancária", "alternativas": []}
        # O `valor` NÃO entra por aqui, e isto é conserto de um erro meu da rodada anterior: eu pus
        # o TOTAL PAGO no lado da regra enquanto a IA segue perguntada pelo MAIOR VALOR NO TEXTO.
        # São perguntas diferentes, então a discordância era garantida por construção — 32 das 58
        # linhas. O total pago não se perdeu: vive no bloco `pagamento`, onde é fato declarado em
        # vez de briga fabricada.
    r = comparar(det, ia, pago, texto)
    acordo, discordancia, ausencia = r["acordo"], r["discordancia"], r["ausencia_concorde"]
    return {"ok": True, "processo": proc, "chars": len(texto), "truncado": len(texto) >= max_chars,
            "deterministico": det, "ia": ia, "pagamento": pago,
            "acordo": acordo, "discordancia": discordancia,
            "ausencia_concorde": ausencia,
            "n_acordo": len(acordo), "n_discordancia": len(discordancia),
            "n_ausencia": len(ausencia),
            "ressalva": ("Acordo entre regra e IA é fato duplamente confirmado; ausência concorde é "
                         "campo que o processo não tem (não é briga entre leitores); discordância é fila "
                         "de leitura humana, não veredito. O campo `interpretacao` é OPINIÃO a "
                         "conferir e nunca vira achado sozinho.")}


# CARIMBO DA RÉGUA. As primeiras 31 linhas foram medidas contando "os dois dizem que não existe"
# como DIVERGÊNCIA — 61 das 77 linhas da fila eram isso. A régua mudou; as linhas antigas não. Somar
# as duas no painel seria misturar medidas silenciosamente, que é o vício de mentir por omissão.
# O carimbo deixa a rota DECLARAR quantas vieram da régua velha em vez de fingir que é tudo igual.
REGUA = "2026-08-13/ausencia-concorde"


def _gravar(con: sqlite3.Connection, laudo: dict) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS sei_leitura_dupla (
        numero_sei TEXT PRIMARY KEY, chars INTEGER, truncado INTEGER,
        n_acordo INTEGER, n_discordancia INTEGER, deterministico TEXT, ia TEXT,
        discordancia TEXT, lido_em TEXT)""")
    existentes = {r[1] for r in con.execute("PRAGMA table_info(sei_leitura_dupla)")}
    for col, tipo in (("n_ausencia", "INTEGER"), ("ausencia_concorde", "TEXT"), ("regua", "TEXT")):
        if col not in existentes:
            con.execute(f"ALTER TABLE sei_leitura_dupla ADD COLUMN {col} {tipo}")
    # HISTÓRICO ANTES DE SOBRESCREVER. `INSERT OR REPLACE` apagava a leitura anterior, e com ela a
    # única forma de saber que um campo MUDOU de valor entre duas leituras do mesmo processo.
    # Medido em 2026-08-15 no `080002/000803/2025`: completar o arquivo de 33 para 40 documentos fez
    # a régua trocar o TAC de `158/2024` (correto, do despacho) por `1840/2024` — que é de OUTRA
    # empresa, num extrato do D.O. que publica 27 TACs de uma vez. Arquivo MAIOR, leitura PIOR, e
    # nada disso vira erro: a cobertura segue 100% e o campo segue preenchido. Sem histórico, a
    # troca só aparece se alguém tiver guardado o "antes" à mão antes de reler.
    con.execute("""CREATE TABLE IF NOT EXISTS sei_leitura_dupla_hist (
        numero_sei TEXT, chars INTEGER, truncado INTEGER, deterministico TEXT, ia TEXT,
        lido_em TEXT, arquivado_em TEXT)""")
    con.execute("""INSERT INTO sei_leitura_dupla_hist
        (numero_sei, chars, truncado, deterministico, ia, lido_em, arquivado_em)
        SELECT numero_sei, chars, truncado, deterministico, ia, lido_em, ?
          FROM sei_leitura_dupla WHERE numero_sei = ?""",
                (datetime.now().isoformat(timespec="seconds"), laudo["processo"]))
    con.execute("""INSERT OR REPLACE INTO sei_leitura_dupla
        (numero_sei, chars, truncado, n_acordo, n_discordancia, deterministico, ia,
         discordancia, lido_em, n_ausencia, ausencia_concorde, regua)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (laudo["processo"], laudo["chars"], int(laudo["truncado"]), laudo["n_acordo"],
                 laudo["n_discordancia"], json.dumps(laudo["deterministico"], ensure_ascii=False),
                 json.dumps(laudo["ia"], ensure_ascii=False),
                 json.dumps(laudo["discordancia"], ensure_ascii=False),
                 datetime.now().isoformat(timespec="seconds"), laudo["n_ausencia"],
                 json.dumps(laudo["ausencia_concorde"], ensure_ascii=False), REGUA))
    con.commit()


def _recomparar(con: sqlite3.Connection) -> int:
    """Reaplica a régua de HOJE ao que já foi lido — zero chamada de IA.

    As réguas mudam e as leituras não. Sem isto, cada conserto do comparador só valia para os
    processos lidos depois dele e a tabela virava um mosaico: 125 linhas medidas por réguas
    diferentes, somadas no mesmo KPI do painel.
    """
    linhas = con.execute("SELECT numero_sei, deterministico, ia FROM sei_leitura_dupla").fetchall()
    mudou = igual = reext = 0
    for proc, detj, iaj in linhas:
        try:
            det, ia = json.loads(detj or "{}"), json.loads(iaj or "{}")
        except ValueError:
            continue                      # linha ilegível não derruba a varredura
        # REEXTRAIR TAMBÉM SAI DE GRAÇA. Só a leitura INTERPRETATIVA custa chamada de IA; a
        # determinística é regex sobre o texto que já está no acervo. Sem isto, conserto de
        # EXTRATOR (como o `R$` separado do número por coluna de tabela, que escondia R$ 5,07 mi)
        # só valeria para o que ainda não foi lido — e o acervo voltaria a ser um mosaico, agora de
        # extratores em vez de réguas.
        if (texto := texto_do_processo(proc, max_chars=150_000)):
            _m = re.search(r"/(\d{4})$", proc)
            det = extrair_deterministico(texto, ano_proc=int(_m.group(1)) if _m else 0)
            reext += 1
        r = comparar(det, ia, pagamento_do_processo(proc))
        antes = con.execute("SELECT n_acordo, n_discordancia FROM sei_leitura_dupla "
                            "WHERE numero_sei=?", (proc,)).fetchone()
        n_ac, n_di, n_au = (len(r["acordo"]), len(r["discordancia"]), len(r["ausencia_concorde"]))
        if antes and (antes[0], antes[1]) == (n_ac, n_di):
            igual += 1
        else:
            mudou += 1
            # HISTÓRICO TAMBÉM AQUI — E SÓ DE QUEM MUDOU. O histórico nasceu em `_gravar` e deixou
            # descoberto justamente o caminho que mexe em 2.603 linhas de uma vez: `_recomparar` faz
            # UPDATE direto. Medido em 2026-08-15: a fila de discordância foi de 1.537 para 1.587
            # num recomparar, e DECOMPOR essa subida ficou impossível — os vereditos anteriores já
            # tinham sido sobrescritos. "Movimento do placar é composição" só é verificável se o
            # estado anterior sobreviver.
            #
            # Guardar as 2.603 a cada passada incharia a tabela sem informação: quem não mudou não
            # tem o que contar. As que mudaram são exatamente as que interessam.
            con.execute("""CREATE TABLE IF NOT EXISTS sei_leitura_dupla_hist (
                numero_sei TEXT, chars INTEGER, truncado INTEGER, deterministico TEXT, ia TEXT,
                lido_em TEXT, arquivado_em TEXT)""")
            con.execute("""INSERT INTO sei_leitura_dupla_hist
                (numero_sei, chars, truncado, deterministico, ia, lido_em, arquivado_em)
                SELECT numero_sei, chars, truncado, deterministico, ia, lido_em, ?
                  FROM sei_leitura_dupla WHERE numero_sei = ?""",
                        (datetime.now().isoformat(timespec="seconds"), proc))
        con.execute("UPDATE sei_leitura_dupla SET n_acordo=?, n_discordancia=?, n_ausencia=?, "
                    "discordancia=?, ausencia_concorde=?, regua=?, deterministico=? "
                    "WHERE numero_sei=?",
                    (n_ac, n_di, n_au, json.dumps(r["discordancia"], ensure_ascii=False),
                     json.dumps(r["ausencia_concorde"], ensure_ascii=False), REGUA,
                     json.dumps(det, ensure_ascii=False), proc))
    con.commit()
    print(f"recomparados {len(linhas)}: {mudou} mudaram de veredito, {igual} já estavam na régua "
          f"de hoje · {reext} tiveram a extração determinística refeita (custo zero de IA)")
    return 0


def _pendentes(con: sqlite3.Connection, n: int) -> list[str]:
    """Processos do acervo ainda sem leitura dupla — os maiores primeiro (mais texto, mais fato)."""
    # LEITURA QUE FALHOU NÃO É LEITURA FEITA. Quem caiu em `nao_parseei` ficou gravado na tabela e,
    # por estar lá, nunca mais voltaria à fila — 9 processos (24%) sumiriam do acervo em silêncio,
    # justamente os que a salvação de resposta cortada agora recupera. `indisponivel` (IA sem cota)
    # entra pelo mesmo motivo: não medimos, e não medir não é nada a apontar.
    try:
        lidos = {r[0] for r in con.execute(
            "SELECT numero_sei FROM sei_leitura_dupla "
            "WHERE ia NOT LIKE '%\"nao_parseei\"%' AND ia NOT LIKE '%\"indisponivel\"%'")}
    except sqlite3.Error:
        lidos = set()
    cands = []
    for d in _ARQ.iterdir():
        if not d.is_dir():
            continue
        p = d.name.split("_")
        if len(p) < 3:
            continue
        proc = f"{p[0]}/{p[1]}/{p[2]}"
        if proc in lidos:
            continue
        t = d / "texto"
        tam = sum(f.stat().st_size for f in t.glob("*.txt")) if t.is_dir() else 0
        # PASTA SEM TEXTO É FILA DE CAPTURA, NÃO DE LEITURA. Medido em 11/11/2026: 111 dos 115
        # pendentes tinham 0 byte de texto; `confrontar` devolve "não está no acervo" sem gravar, e
        # as 4 fatias retentavam a cada 10 min (400.786 linhas desse erro no log). A íntegra
        # (`sei_integra_fila._arquivado_ok`) já devolve pasta sem texto à captura; com o texto
        # chegando, o processo volta para cá sozinho.
        if tam == 0:
            continue
        cands.append((tam, proc))
    cands.sort(reverse=True)
    return [p for _, p in cands[:n]]


def main(argv: list[str] | None = None) -> int:  # pragma: no cover
    ap = argparse.ArgumentParser()
    ap.add_argument("--processo")
    ap.add_argument("--amostra", type=int, default=0, help="N processos ainda não lidos")
    ap.add_argument("--gravar", action="store_true")
    ap.add_argument("--max-chars", type=int, default=250_000)
    # FATIA PARA RODAR EM PARALELO SEM DUPLICAR. A leitura é presa a REDE (chamada de IA), não a
    # CPU: com um lote só, a VM fica em load 1,5 e o acervo de 2.357 levaria ~4 dias. Dois lotes
    # simultâneos, porém, chamariam `_pendentes` e receberiam A MESMA lista — trabalho e chamada de
    # IA em dobro pelo mesmo processo. A fatia `i/n` reparte a fila de forma determinística.
    ap.add_argument("--recomparar", action="store_true",
                    help="recompara o que já foi lido, com a régua de hoje — sem chamar IA")
    ap.add_argument("--fatia", help="i/n — lê só a fatia i de n (ex.: 0/2 e 1/2 em paralelo)")
    a = ap.parse_args(argv)
    con = sqlite3.connect(str(_DB), timeout=120)
    con.execute("PRAGMA busy_timeout=60000")
    try:
        if a.recomparar:
            return _recomparar(con)
        if a.processo:
            alvos = [a.processo]
        elif a.fatia:
            i, n = (int(x) for x in a.fatia.split("/"))
            if not 0 <= i < n:
                raise SystemExit(f"--fatia {a.fatia}: i tem de estar em [0, n)")
            todos = _pendentes(con, (a.amostra or 3) * n)
            _marcar_sem_alvo(not todos)
            alvos = todos[i::n]
        else:
            alvos = _pendentes(con, a.amostra or 3)
            _marcar_sem_alvo(not alvos)
        tot = Counter()
        seco = 0            # leituras seguidas sem resposta (ver a pausa por cota, abaixo)
        for proc in alvos:
            try:
                r = confrontar(proc, max_chars=a.max_chars)
            except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
                print(f"  ⚠️  {proc}: {type(exc).__name__}: {str(exc)[:70]} — segue o lote")
                tot["erro"] += 1
                continue
            if not r.get("ok"):
                print(f"  ⚠️  {proc}: {r.get('erro')}"); continue
            est = r["ia"].get("estado")
            # PAUSA LONGA EM VEZ DE MOER A SECO. Quando a cadeia inteira está fora (cota do dia
            # estourada), insistir custa minutos por leitura e não produz nada — 12% de sucesso em
            # 437 chamadas. Três leituras seguidas sem resposta é sinal de cota, não de processo
            # ruim: o lote para e o loop retoma mais tarde, quando a cota renovar.
            seco = seco + 1 if est in ("indisponivel", "nao_parseei") else 0
            if seco >= 3:
                print("\n⏸️  três leituras seguidas sem resposta — a cadeia grátis está fora. "
                      "Parando o lote para retomar quando a cota renovar.")
                tot["parou_por_cota"] = 1
                break
            tot["processos"] += 1; tot["acordo"] += r["n_acordo"]
            tot["discordancia"] += r["n_discordancia"]; tot["ausencia"] += r["n_ausencia"]
            tot[f"ia:{est}"] += 1
            print(f"\n{proc} · {r['chars']:,} chars".replace(",", ".")
                  + (" (TRUNCADO)" if r["truncado"] else "") + f" · IA: {est}")
            for campo, d in {**r["acordo"], **r["discordancia"]}.items():
                marca = {"acordo": "✅", "discordam": "❗", "so_regra": "📏",
                         "so_ia": "🤖", "nenhum_dos_dois": "➖"}[d["estado"]]
                print(f"   {marca} {campo:12} regra={str(d['regra'])[:26]!r}")
                print(f"      {'':12} ia   ={str(d['ia'])[:60]!r}")
            interp = (r["ia"].get("interpretacao") or {})
            if interp.get("o_que_e"):
                print(f"   🧠 {str(interp['o_que_e'])[:150]}")
            if a.gravar:
                _gravar(con, r)
        print(f"\nresumo: {dict(tot)}")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
