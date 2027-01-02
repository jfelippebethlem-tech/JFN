# -*- coding: utf-8 -*-
"""Cláusula de edital × julgado do TCU/TCE-RJ, por código e com teste de data (dono, 30/12/2026).

Cada regra diz: o que a cláusula exige, o que a salva (alternativa, justificativa, fase de contratação), qual julgado a contraria e
desde quando. A frase é a unidade; a ressalva vale na frase e na vizinhança ou, quando `ressalva_no_texto`, no edital inteiro.
Resultado é indício para ler, nunca acusação. Não cobre o que o E7 já mede (tetos de capital, atestado, garantia, marca).

Fora de propósito: licença ambiental (247/2009 e 1010/2015, ambos do Plenário, divergem) e garantia de proposta antecipada (447/2018
proibia pela Lei 8.666; 1128/2026 aceita pela 14.133).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

F = re.IGNORECASE


@dataclass(frozen=True)
class Julgado:
    citacao: str                 # "1955/2014-Plenário" | "Súmula TCU 283" | "Súmula TCE-RJ 1" | "Lei 14.133/2021, art. 15, § 1º"
    data: str                    # ISO da sessão
    lei: str = ""                # "14.133" quando o julgado só vale para editais dessa lei


@dataclass(frozen=True)
class Regra:
    id: str
    titulo: str
    exige: re.Pattern
    julgados: tuple[Julgado, ...]
    ressalva: re.Pattern | None = None
    ressalva_no_texto: bool = False
    contexto: re.Pattern | None = field(default=None)       # precisa aparecer na frase ou logo antes
    objeto: re.Pattern | None = None                        # o julgado só trata deste objeto: tem de aparecer no edital
    desmente: re.Pattern | None = None                      # outro ponto do edital diz o contrário: sai marcado, não some
    na_frase: re.Pattern | None = None                      # salva só se estiver na MESMA frase (negação, fase do contrato)
    raro: int = 0                                           # só acusa se o grupo «tema» aparece no máximo N vezes no edital inteiro


def _r(s: str) -> re.Pattern:
    return re.compile(s, F)


_HABILITACAO = _r(r"habilita|qualifica[çc][ãa]o|licitante|proponente|documenta[çc][ãa]o exigida|entrega da proposta")
_DEPOIS = r"vencedor|adjudicat[áa]ri|contratad[ao]\b|assinatura do contrato|execu[çc][ãa]o do contrato|fiscaliza[çc][ãa]o do contrato"
_CONSELHO = r"(?:\b(?:CREA|CAU|CRA|CRM|CRN|COREN|CRQ|CRC|CFT)\b|conselho (?:regional|profissional|de classe)|entidade profissional)"
_DECLARA = (r"declara[çc][ãa]o[^.;]{0,160}(?:conhec|vistoria|visita)|independentemente de vistoria|"
            r"(?:visita|vistoria)[^.;]{0,80}(?:facultativ|n[ãa]o (?:[ée]|ser[áa]) obrigat|dispens|opcional)|"
            r"(?:facult|opt)\w*[^.;]{0,60}(?:visita|vistoria)|n[ãa]o realiza[^.;]{0,30}(?:visita|vistoria)[^.;]{0,120}declara")

_FASE = _r(_DEPOIS)
# a frase relata o que outro documento diz (pedido de esclarecimento, impugnação, estudo): não é a cláusula
_ALHEIO = _r(r"entendemos que|est[áa] correto o (?:nosso )?entendimento|impugnante|questiona(?:mento|-se)|coloca a (?:visita|vistoria)|"
             r"ac[óo]rd[ãa]o (?:n[º°.]? ?)?\d|s[úu]mula (?:n[º°.]? ?)?\d|jurisprud")

REGRAS: tuple[Regra, ...] = (
    Regra("visita_obrigatoria", "Visita técnica obrigatória sem declaração no lugar",
          _r(r"(?:visita|vistoria)[^.;]{0,90}(?:obrigat[óo]ri|condi[çc][ãa]o (?:de|para)[^.;]{0,20}(?:participa|habilita)|"
             r"sob pena de (?:inabilita|desclassifica))"),
          (Julgado("1955/2014-Plenário", "2014-07-23"), Julgado("2126/2016-Plenário", "2016-08-17"),
           Julgado("138/2024-Plenário", "2024-02-07"), Julgado("Súmula TCE-RJ 1", "2018-06-19")),
          ressalva=_r(_DECLARA),
          na_frase=_r(r"imposs[íi]vel|invi[áa]vel|impresso|n[ãa]o (?:\w+ ){0,2}(?:obrigat|consubstancia|constitu|condi)|facultativ|agendamento|cinto de seguran|EPI\b|conv[êe]nio|ativa[çc][ãa]o|"
                      r"laudo de vistoria|vistoria (?:final|cautelar|veicular|do im[óo]vel)|" + _DEPOIS),
          contexto=_r(r"licita|participa|propost|interessad|concorrente"),
          desmente=_r(r"(?:visita|vistoria)[^.;]{0,80}(?:facultativ|n[ãa]o (?:[ée]|ser[áa]) obrigat|opcional)")),
    Regra("visita_pelo_responsavel_tecnico", "Visita só pelo responsável técnico",
          _r(r"(?:visita|vistoria)[^.;]{0,120}(?:realizad|efetuad|feit|execut)\w*[^.;]{0,30}(?:pelo|por)[^.;]{0,25}respons[áa]vel t[ée]cnico"),
          (Julgado("2543/2011-Plenário", "2011-09-21"), Julgado("2835/2016-Plenário", "2016-11-09")),
          ressalva=_r(r"facultativ"),
          na_frase=_r(r"ou (?:outro|qualquer|preposto|representante|por)|preferencialmente|" + _DEPOIS), contexto=_HABILITACAO),
    Regra("quadro_permanente_na_proposta", "Profissional no quadro permanente já na proposta",
          _r(r"(?:possu\w+|disp\w+)[^.;]{0,40}quadro permanente[^.;]{0,60}(?:data|momento)[^.;]{0,50}(?:propost|licita[çc][ãa]o|abertura|habilita|sess[ãa]o)|"
             r"(?:data|momento) (?:d[ae]|prevista)[^.;]{0,50}(?:propost|licita[çc][ãa]o|abertura|habilita|sess[ãa]o)[^.;]{0,60}(?:possu|disp)\w*[^.;]{0,40}quadro permanente"),
          (Julgado("3043/2009-Plenário", "2009-12-09"), Julgado("1084/2015-Plenário", "2015-05-06"), Julgado("Súmula TCE-RJ 10", "2022-11-09")),
          ressalva=_r(r"liame|outros (?:instrumentos|documentos|meios)|contrato de presta[çc][ãa]o de servi[çc]o|contrata[çc][ãa]o futura|"
                      r"independentemente de v[íi]nculo|declara[çc][ãa]o de (?:disponib|compromisso)"),
          desmente=_r(r"(?:quadro permanente|v[íi]nculo)[^§]{0,900}(?:liame|contrato de presta[çc][ãa]o de servi[çc]o|contrata[çc][ãa]o futura|"
                      r"declara[çc][ãa]o de (?:disponib|compromisso))|independentemente de v[íi]nculo")),
    Regra("certidao_de_protesto", "Certidão de protesto na habilitação",
          _r(r"certid[ãa]o\w*[^.;]{0,70}protesto"), (Julgado("1446/2015-Plenário", "2015-06-10"),), contexto=_HABILITACAO),
    Regra("quitacao_no_conselho", "Quitação de anuidade no conselho profissional",
          _r(r"quita[çc][ãa]o[^.;]{0,70}(?:anuidade|" + _CONSELHO + r")|" + _CONSELHO + r"[^.;]{0,60}(?:prova|certid[ãa]o|comprova\w+) de quita[çc][ãa]o"),
          (Julgado("890/2007-Plenário", "2007-05-16"), Julgado("505/2021-Plenário", "2021-03-10"),
           Julgado("1064/2026-Plenário", "2026-04-29", "14.133")),
          na_frase=_FASE, contexto=_HABILITACAO),
    Regra("quitacao_fiscal", "Certidão de quitação fiscal, em vez de regularidade",
          _r(r"(?:certid[ãa]o|prova|comprovante) (?:negativa )?de quita[çc][ãa]o[^.;]{0,50}(?:tribut|fisca|fazend|federa|estadua|municipa|FGTS|INSS)"),
          (Julgado("Súmula TCU 283", "2013-06-26"),), na_frase=_r(_DEPOIS + r"|positiva com efeito"), contexto=_HABILITACAO),
    Regra("cadastro_previo", "Cadastro prévio (SICAF/SIGA) para habilitar",
          _r(r"(?:somente|apenas|s[óo]) poder[ãa]o participar[^.;]{0,140}(?:SICAF|cadastro de fornecedores)[^.;]{0,60}|"
             r"(?:inscri[çc][ãa]o|cadastr\w+)[^.;]{0,40}SICAF[^.;]{0,60}(?:condi[çc][ãa]o|obrigat[óo]ri|sob pena)"),
          (Julgado("Súmula TCU 274", "2012-05-30"),), na_frase=_r(r"n[ãa]o (?:constitui|ser[áa]|tenha|implica)|ou n[ãa]o|credenciament|" + _DEPOIS)),
    Regra("certificacao_iso", "Certificação ISO ou PBQP-H como habilitação",
          _r(r"(?:certifica\w+|certificado)[^.;]{0,60}(?:ISO ?(?:9001|14001|45001|27001|\d{4,5})|PBQP)"),
          (Julgado("1094/2004-Plenário", "2004-08-04"),),
          na_frase=_r(_DEPOIS + r"|produto|equipament|laborat[óo]rio|fabrica|pontua|ou equivalente|ou similar|material"),
          contexto=_r(r"habilita|qualifica[çc][ãa]o t[ée]cnica")),
    Regra("vinculo_com_fabricante", "Carta, credenciamento ou parceria do fabricante na habilitação",
          _r(r"(?:carta|declara[çc][ãa]o|credenciad\w*|autorizad\w*|parceir\w*)[^.;]{0,60}(?:do|pelo|junto ao|da) (?:pr[óo]prio )?fabricante"),
          (Julgado("2938/2010-Plenário", "2010-11-03"), Julgado("920/2022-Plenário", "2022-04-27"),
           Julgado("3023/2026-Plenário", "2026-11-04"), Julgado("Súmula TCE-RJ 21", "2024-05-08")),
          na_frase=_r(_DEPOIS + r"|garantia|assist[êe]ncia|manual|cat[áa]logo|n[ãa]o ser[áa]|dispens|calibra|entrega|evitar|site do|integrad|cooperativ|rela[çc][ãa]o das empresas|exclusiv|de que (?:a solu|o produto|o equip|todo)|n[ãa]o autorizad|concorr[êe]ncia|reitera|pneus|amostra|m[ãa]o de obra"),
          contexto=_r(r"habilita|licitante|participante|proponente")),
    Regra("revenda_autorizada_da_marca", "Só revenda autorizada ou parceira da marca participa ou se habilita",
          _r(r"(?:somente|apenas|s[óo])[^.;]{0,20}revend\w+ (?:autorizad|credenciad)\w*[^.;]{0,80}participar|"
             r"(?:licitante|proponente|habilita[çc][ãa]o|junto com a proposta)[^.;]{0,200}(?:revend\w+ (?:autorizad|credenciad|oficia)|(?:microsoft|autodesk|adobe|oracle|cisco|dell) partner)\w*"),
          (Julgado("920/2022-Plenário", "2022-04-27"), Julgado("3023/2026-Plenário", "2026-11-04")),
          na_frase=_r(r"n[ãa]o (?:ser[áa]|[ée]|h[áa])|vedad|vencedor|adjudicat[áa]ri|assinatura do contrato|garantia|assist[êe]ncia|ve[íi]culo|pneu|quando couber|se for o caso|ampla participa")),
    Regra("firma_reconhecida", "Firma reconhecida em cartório",
          _r(r"firma[s]? (?:devidamente )?reconhecida|reconhecimento de firma"),
          (Julgado("604/2015-Plenário", "2015-03-25"), Julgado("4061/2020-Plenário", "2020-12-08"), Julgado("Súmula TCE-RJ 11", "2023-01-25")),
          ressalva=_r(r"d[úu]vida"), na_frase=_r(r"dispens|n[ãa]o (?:ser[áa]|h[áa]|[ée])|sem (?:a )?necessidade|desnecess|vedad|assinad[ao] digital|conferindo|representante\(?s?\)? legal|" + _DEPOIS), contexto=_HABILITACAO),
    Regra("firma_no_modelo_de_declaracao", "Modelo de declaração do edital pede firma reconhecida",
          _r(r"firmas? reconhecidas?\)? ?(?:CARIMBO|CNPJ)|assinatura[^.;]{0,60}representante[^.;]{0,30}firmas? reconhecidas?"),
          (Julgado("604/2015-Plenário", "2015-03-25"), Julgado("4061/2020-Plenário", "2020-12-08"), Julgado("Súmula TCE-RJ 11", "2023-01-25")),
          ressalva=_r(r"firma[^§]{0,300}(?:somente|apenas|s[óo])[^§]{0,60}d[úu]vida|(?:dispens\w*|desnecess\w*|n[ãa]o ser[áa] exigid\w*)[^.;]{0,40}(?:reconhecimento de )?firma"),
          ressalva_no_texto=True),
    Regra("recuperacao_judicial", "Exclusão de empresa em recuperação judicial",
          _r(r"(?:vedad\w*|n[ãa]o poder[ãa]o|impedid\w*|n[ãa]o ser[áa] (?:admitid|permitid))[^.;]{0,260}recupera[çc][ãa]o (?:judicial|extrajudicial)"),
          (Julgado("1201/2020-Plenário", "2020-05-13"), Julgado("1697/2023-Plenário", "2023-08-16"), Julgado("Súmula TCE-RJ 12", "2023-02-01")),
          ressalva=_r(r"plano|homologad|acolhid|salvo|exceto|ressalvad|aptid|apta|capacidade econ|n[ãa]o ser[áa] causa"), contexto=_HABILITACAO),
    # o art. 69, II, da Lei 14.133 só fala em falência; a falha é o edital não dizer o que acontece com quem tem plano aprovado
    Regra("certidao_negativa_de_recuperacao", "Certidão negativa de recuperação judicial, sem dizer que plano homologado basta",
          _r(r"(?:certid|negativ)[^.;]{0,160}recupera[çc][ãa]o (?:judicial|extrajudicial)"),
          (Julgado("2265/2020-Plenário", "2020-08-26"), Julgado("1697/2023-Plenário", "2023-08-16"), Julgado("Súmula TCE-RJ 12", "2023-02-01")),
          ressalva=_r(r"n[ãa]o ser[áa] causa|recupera[çc][ãa]o (?:judicial|extra)[^§]{0,700}(?:\bplano\b|homologad|acolhid|aptid|\bapta\b|capacidade econ|"
                      r"n[ãa]o (?:implica|acarreta|impede|importa|impedir))|(?:\bplano\b|aptid|\bapta\b)[^§]{0,300}recupera[çc][ãa]o (?:judicial|extra)"),
          ressalva_no_texto=True),
    Regra("propriedade_de_equipamento", "Propriedade ou localização prévia de equipamento ou usina",
          _r(r"(?:comprova\w*|prova|declara[çc][ãa]o|possuir)[^.;]{0,60}(?:propriedade[^.;]{0,50}(?:equipament|m[áa]quina|ve[íi]culo|usina)|usina (?:de asfalto|pr[óo]pria))"),
          (Julgado("608/2008-Plenário", "2008-04-09"), Julgado("3056/2013-Plenário", "2013-11-13"),
           Julgado("1278/2023-Plenário", "2023-06-21")),
          ressalva=_r(r"disponibilidade|compromisso|loca[çc][ãa]o|alugu|ou posse"), na_frase=_FASE, contexto=_HABILITACAO),
    Regra("consorcio_vedado", "Consórcio vedado sem justificativa no texto publicado (procurar no processo)",
          _r(r"(?:vedad\w*|n[ãa]o ser[áa] (?:permitid|admitid)\w*|n[ãa]o poder[ãa]o participar)[^.;]{0,120}cons[óo]rcio"),
          (Julgado("2831/2012-Plenário", "2012-10-17"), Julgado("25/2026-Plenário", "2026-01-21", "14.133")),
          ressalva=_r(r"cons[óo]rcio[^§]{0,900}(?:justifica|motiv|tendo em vista|uma vez que|em raz[ãa]o|considerando|complexidade|vulto)|"
                      r"(?:justifica|motiv)\w*[^§]{0,400}cons[óo]rcio"), ressalva_no_texto=True,
          na_frase=_r(r"mais de um|isoladamente|mesm[ao] (?:item|lote|licita)|cooperativa")),
    Regra("atestado_da_empresa_no_crea", "Atestado da empresa registrado no CREA",
          _r(r"atestad\w*[^.;]{0,60}(?:em nome d[ao] (?:licitante|empresa|proponente)|capacidade t[ée]cnic[ao][- ]operacional)[^.;]{0,160}(?:registrad|averbad|acervad)\w*[^.;]{0,40}(?:CREA|CAU)"),
          (Julgado("1674/2018-Plenário", "2018-07-25"), Julgado("1542/2021-Plenário", "2021-06-30"),
           Julgado("470/2022-Plenário", "2022-03-09")),
          na_frase=_r(r"profissiona|respons[áa]ve(?:l|is) t[ée]cnic|\bCAO\b|acervo operacional|pontua")),
    Regra("registro_no_cra", "Registro no Conselho de Administração",
          _r(r"(?:registr|inscri)\w*[^.;]{0,70}(?:Conselho Regional de Administra[çc][ãa]o|\bCRA\b)"),
          (Julgado("2475/2007-Plenário", "2007-11-21"), Julgado("284/2025-Plenário", "2025-02-12", "14.133")),
          na_frase=_r(_DEPOIS + r"|n[ãa]o ser[áa] exig|administrador (?:respons|com)|profissional com|m[ée]dic"), contexto=_HABILITACAO,
          objeto=_r(r"dedica[çc][ãa]o exclusiva de m[ãa]o de obra|vigil[âa]ncia (?:patrimonial|armada|desarmada)|postos? de (?:trabalho|servi[çc]o)")),
    Regra("numero_minimo_de_atestados", "Número mínimo de atestados",
          _r(r"(?:no m[íi]nimo|pelo menos|m[íi]nimo de) (?:0?[2-9]|dois|duas|tr[êe]s|quatro|cinco)\b(?: ?\([^)]{1,12}\))?[^.;]{0,25}atestado"),
          (Julgado("2462/2007-Plenário", "2007-11-21"), Julgado("825/2019-Plenário", "2019-04-10"),
           Julgado("924/2022-Plenário", "2022-04-27")), ressalva=_r(r"justifica|motiva"), na_frase=_r(r"pontua|pontos")),
    Regra("indice_de_rentabilidade", "Índice de rentabilidade ou lucratividade exigido",
          _r(r"(?:rentabilidade|lucratividade)[^.;]{0,50}(?:maior|superior|igual|m[íi]nim|≥|>)[^.;]{0,20}\d"),
          (Julgado("Súmula TCU 289", "2016-02-24"),), contexto=_r(r"habilita|qualifica[çc][ãa]o|[íi]ndice")),
    Regra("cota_de_aprendizes", "Cota de aprendizes na habilitação",
          _r(r"(?:cota|reserva|cumpr\w*|comprova\w*)[^.;]{0,80}aprendiz"),
          (Julgado("1802/2026-Plenário", "2026-07-08", "14.133"),), 
          na_frase=_r(_DEPOIS + r"|n[ãa]o empreg|menor de|a partir de (?:14|quatorze)|anexo [xvil]+\b|modelo de|declara|ciente|quando (?:aplic|legal)"),
          contexto=_r(r"habilita")),
    # ── segunda leva (30/12/2026) ──
    Regra("somatorio_vedado", "Proibido somar atestados",
          _r(r"(?:vedad\w*|n[ãa]o (?:ser[áa]|ser[ãa]o|se) (?:\w+ )?(?:admit|permit|aceit)\w*|proibid\w*)[^.;]{0,60}(?:somat[óo]rio|soma)\b[^.;]{0,60}atestado|"
             r"atestado[^.;]{0,80}(?:vedad\w*|n[ãa]o (?:ser[áa]|se) (?:admit|permit|aceit)\w*)[^.;]{0,30}(?:somat[óo]rio|soma)\b|"
             # «Não serão admitidos atestados parciais [...] ou ainda somatória de atestados»; «vedado o somatório de acervos técnicos»
             r"(?:vedad\w*|n[ãa]o ser(?:[áa]|[ãa]o) (?:admit|permit|aceit)\w*)[^.;]{0,110}(?:somat[óo]ri[ao]s?|soma) de (?:quantitativos[^.;]{0,40})?(?:atestado|acervo)"),
          (Julgado("1865/2012-Plenário", "2012-07-18"), Julgado("1153/2024-Plenário", "2024-06-12"), Julgado("1466/2025-Plenário", "2025-07-02")),
          ressalva=_r(r"justifica|complexidade|tendo em vista|uma vez que")),
    Regra("atestado_com_nota_fiscal", "Atestado só com nota fiscal ou contrato junto",
          _r(r"atestad[^.;]{0,30}(?:capacidade|t[ée]cnic|aptid)[^.;]{0,120}(?:acompanhad\w*|juntamente|anexad\w*)[^.;]{0,60}(?:notas? fisca|contrato)"),
          (Julgado("944/2013-Plenário", "2013-04-17"), Julgado("1385/2016-Plenário", "2016-06-01"), Julgado("2435/2021-Plenário", "2021-10-06")),
          na_frase=_r(r"dilig[êe]ncia|poder(?:[áa]|[ãa]o)\b|pagamento|cobran[çc]a|se (?:solicitad|necess)|quando solicitad|caso|" + _DEPOIS)),
    Regra("atestado_so_de_orgao_publico", "Atestado aceito só se vier de órgão público",
          _r(r"atestad[^.;]{0,120}(?:emitid|fornecid|expedid|firmad)\w*[^.;]{0,30}(?:pessoas? jur[íi]dicas? de direito p[úu]blico|[óo]rg[ãa]os? p[úu]blicos?)\b"
             r"(?!,? (?:ou|e|e/ou)\b)(?! (?:edital|minuta|termo|estudo|contrato|anexo|aviso) )"),      # o rodapé da página corta «público ou privado»
          (Julgado("Lei 14.133/2021, art. 9º, I", "2021-04-01", "14.133"),),     # sem enunciado do TCU na base: vale a vedação geral de restringir
          na_frase=_r(r"privad|particular|conforme atestad|comprovam a excel|inexigib"), contexto=_HABILITACAO),
    Regra("capital_integralizado", "Capital social integralizado",
          _r(r"capital (?:social )?(?:m[íi]nimo )?(?:devidamente )?(?:registrado e )?integralizado"),
          (Julgado("170/2007-Plenário", "2007-02-14"), Julgado("1101/2020-Plenário", "2020-05-06"), Julgado("610/2025-Plenário", "2025-03-19", "14.133")),
          na_frase=_r(r"garantia|seguradora|banco|institui[çc][ãa]o financeira|" + _DEPOIS), contexto=_HABILITACAO),
    Regra("atestado_com_limite_de_tempo", "Atestado só dos últimos anos, sem motivo no texto",
          _r(r"atestad\w*[^.;]{0,200}(?:[úu]ltimos \S+ ?(?:\([^)]*\) ?)?(?:anos|meses)|emitid\w* h[áa] (?:no m[áa]ximo|menos))|"
             r"comprova\w*[^.;]{0,160}[úu]ltimos \S+ ?(?:\([^)]*\) ?)?(?:anos|meses)[^.;]{0,160}atestad"),
          (Julgado("2205/2014-Segunda Câmara", "2014-05-20"), Julgado("2032/2020-Plenário", "2020-08-05", "13.303")),
          ressalva=_r(r"(?:justific|motiv)\w*[^.;]{0,160}(?:\banos\b|[ée]poca|tempo|recent|tecnologia)"), na_frase=_r(r"pontua|pontos|balan[çc]o|exerc[íi]cio")),
    Regra("escritorio_no_local", "Escritório ou sede na cidade, na habilitação",
          _r(r"(?:possu\w+|comprova\w*|dispor|disp[õo]e)[^.;]{0,60}(?:sede|filial|escrit[óo]rio|estrutura f[íi]sica)[^.;]{0,60}(?:munic[íi]pio|cidade|estado do rio|regi[ãa]o metropolitana|raio de)"),
          (Julgado("769/2013-Plenário", "2013-04-03"),), ressalva=_r(r"justifica|motiva|tendo em vista"),
          na_frase=_r(r"instalar|dispor[áa]|em rela[çc][ãa]o [àa] filial|certid[ãa]o|recibo|nos casos|caso |foro|" + _DEPOIS), contexto=_r(r"habilita|licitante|proponente")),
    Regra("tempo_de_experiencia_do_profissional", "Tempo mínimo de experiência do profissional, na habilitação",
          _r(r"(?:profissional|respons[áa]vel t[ée]cnico|engenheiro|arquiteto)[^.;]{0,120}(?:no m[íi]nimo|m[íi]nim[ao] de|pelo menos)[^.;]{0,20}anos[^.;]{0,30}(?:experi[êe]ncia|atua[çc][ãa]o|exerc[íi]cio)|"
             r"(?:profissional|respons[áa]vel t[ée]cnico|engenheiro|arquiteto)[^.;]{0,120}experi[êe]ncia (?:m[íi]nima|comprovada)[^.;]{0,30}anos"),
          (Julgado("727/2012-Plenário", "2012-03-28"), Julgado("134/2017-Plenário", "2017-02-01")),
          na_frase=_r(r"pontua|pontos|" + _DEPOIS), contexto=_r(r"habilita|qualifica[çc][ãa]o t[ée]cnic")),
    Regra("tempo_de_registro_no_conselho", "Tempo mínimo de registro da empresa no conselho",
          _r(r"registr\w*[^.;]{0,60}" + _CONSELHO + r"[^.;]{0,60}(?:h[áa] (?:mais de|no m[íi]nimo|pelo menos)|no m[íi]nimo|m[íi]nimo de)[^.;]{0,20}(?:anos|meses)"),
          (Julgado("469/2026-Plenário", "2026-03-04", "14.133"),), na_frase=_r(r"forma[çc][ãa]o|profissional|engenheiro civil|" + _DEPOIS), contexto=_HABILITACAO),
    Regra("tres_anos_em_terceirizacao", "Três anos de experiência em postos de trabalho sem justificar",
          _r(r"(?:atestad|experi[êe]ncia|comprova)\w*[^.;]{0,160}(?:m[íi]nimo de|m[íi]nim[ao]|n[ãa]o inferior a|pelo menos)[^.;]{0,20}(?:0?3|tr[êe]s) ?(?:\([^)]*\) )?anos"),
          (Julgado("2585/2024-Plenário", "2024-12-04"),), ressalva=_r(r"justifica|motiva"), na_frase=_r(r"profissional|pontua|menor pre[çc]o|" + _DEPOIS),
          contexto=_r(r"postos? de trabalho|terceiriza|m[ãa]o de obra")),
    Regra("pat_na_habilitacao", "Inscrição no Programa de Alimentação do Trabalhador na habilitação",
          _r(r"(?:inscri[çc][ãa]o|registro|cadastr\w*|comprova\w*)[^.;]{0,60}(?:Programa de Alimenta[çc][ãa]o do Trabalhador|\bPAT\b)"),
          (Julgado("1699/2007-Plenário", "2007-08-22"),), na_frase=_FASE, contexto=_r(r"habilita|qualifica[çc][ãa]o")),
    Regra("taxa_negativa_vedada", "Taxa de administração negativa vedada (frota)",
          _r(r"(?:vedad\w*|n[ãa]o (?:ser[áa]|ser[ãa]o) (?:admitid|aceit|permitid)\w*)[^.;]{0,80}tax\w*[^.;]{0,40}negativ|taxa[^.;]{0,60}n[ãa]o poder[áa] ser negativa"),
          (Julgado("1992/2025-Plenário", "2025-08-27", "14.133"),), na_frase=_r(r"aliment|refei"), contexto=_r(r"frota|ve[íi]culo|combust|manuten")),
    Regra("amostra_de_todos", "Amostra de todos os licitantes ou junto com a proposta",
          _r(r"(?:todos os licitantes|cada licitante|as licitantes dever[ãa]o)[^.;]{0,80}amostra|amostra\w*[^.;]{0,60}(?:juntamente|junto) com a (?:sua )?proposta"),
          (Julgado("808/2003-Plenário", "2003-07-02"), Julgado("2933/2016-Plenário", "2016-11-16"), Julgado("2640/2019-Plenário", "2019-10-30"), Julgado("Súmula TCE-RJ 16", "2023-09-13")),
          na_frase=_r(r"mesmo prazo|inspe[çc]|igualdade|convocad|primeir[oa]|provisoriamente|n[ãa]o ser|acompanhar|" + _DEPOIS)),
    Regra("subcontratacao_total", "Subcontratação integral permitida",
          _r(r"(?:permitid|admitid|autorizad)\w*[^.;]{0,30}subcontrata[çc][ãa]o (?:total|integral)|subcontrata[çc][ãa]o (?:total|integral)[^.;]{0,40}(?:permitid|admitid)"),
          (Julgado("774/2007-Plenário", "2007-05-02"), Julgado("1334/2024-Plenário", "2024-07-03")), na_frase=_r(r"vedad|n[ãa]o |nem ")),
    Regra("cooperativa_barrada_pela_assinatura", "Cooperativa barrada porque «todos os cooperados» teriam de assinar",      # quem assina é a diretoria
          _r(r"cooperativ[^;]{0,420}(?:assinatura|anu[êe]ncia)[^.;]{0,60}de todos os cooperados"),
          (Julgado("22/2003-Plenário", "2003-01-22"), Julgado("2463/2019-Primeira Câmara", "2019-03-19"),
           Julgado("Lei 14.133/2021, art. 9º, I", "2021-04-01", "14.133")),
          na_frase=_r(r"subordina|m[ãa]o.de.obra")),                        # aí vale a Súmula TCU 281
    Regra("atestado_de_outro_objeto", "Atestado de serviço que não é o contratado",      # sobra de outro edital: quem cumpre não é do ramo
          _r(r"atestad[^;]{0,420}?(?:presta|execu[çc]|executad|executou|fornec|instala[çc]|manuten|aptid|experi[êe]ncia|loca[çc])[^;]{0,120}?"
             r"(?P<tema>ar[- ]condicionado|climatiza[çc][ãa]o|elevadores|brigadistas|vigil[âa]ncia (?:patrimonial|armada|desarmada)|"
             r"limpeza (?:predial|hospitalar|urbana)|f[óo]rmulas l[áa]cteas|refei[çc][õo]es|alimenta[çc][ãa]o (?:hospitalar|escolar|preparada)|"
             r"loca[çc][ãa]o de (?:ve[íi]culos|impressoras)|medicamentos|pavimenta[çc][ãa]o|jardinagem|lavanderia|dedetiza[çc][ãa]o|controle de pragas|"
             r"uniformes|gases medicinais|g[êe]neros aliment[íi]cios|servi[çc]os gr[áa]ficos|telefonia|teleatendimento|topografia|"
             r"impermeabiliza[çc][ãa]o|passagens a[ée]reas|publicidade|an[áa]lises cl[íi]nicas|f[áa]brica de software)"),
          (Julgado("Lei 14.133/2021, art. 67, II", "2021-04-01", "14.133"),
           Julgado("Lei 13.303/2016, art. 58, II", "2016-06-30", "13.303")), raro=4),
    Regra("licenca_de_medicamento_em_outra_compra", "Licença sanitária de medicamentos para comprar outra coisa",   # refrator ocular, SES PE 038/26
          _r(r"(?:licen[çc]a|alvar[áa])[^;]{0,260}?(?:comercializa|distribui)[^;]{0,60}?de (?P<tema>medicamentos)"
             r"(?!\s*(?:/|,|e/ou|e|ou)\s*(?:insumos|produtos|correlatos|materia|saneantes|cosm))"),
          (Julgado("Lei 14.133/2021, art. 9º, I", "2021-04-01", "14.133"),), raro=12),
    Regra("declaracao_do_fabricante_na_qualificacao", "Declaração do fabricante de que a empresa é capaz, para se habilitar",
          # texto-padrão da SES: diz «a CONTRATADA deverá apresentar» dentro da qualificação técnica, e a regra do vínculo lia fase de contrato
          _r(r"(?:declara[çc][ãa]o|atestado|carta)[^.;]{0,40}d[oe] (?:pr[óo]prio )?fabricante[^.;]{0,140}(?:comprovando|atestando|informando|declarando)"
             r"[^.;]{0,60}(?:capacidade|habilita[çc]|autoriza)[^.;]{0,40}(?:empresa|licitante|proponente)"),
          (Julgado("2938/2010-Plenário", "2010-11-03"), Julgado("920/2022-Plenário", "2022-04-27"),
           Julgado("3023/2026-Plenário", "2026-11-04"), Julgado("Súmula TCE-RJ 21", "2024-05-08")),
          contexto=_r(r"qualifica[çc][ãa]o t[ée]cnica|habilita[çc][ãa]o"), na_frase=_r(r"exclusiv|n[ãa]o ser[áa]|dispens")),
    Regra("garantia_acima_do_teto", "Garantia de execução acima de 10% do contrato",
          _r(r"garantia(?! (?:de proposta|adicional|complementar))[^.;%]{0,160}?(?<![\d,.])(?:1[1-9]|[2-9]\d)(?:,0+)? ?% ?(?:\([^)]{3,40}\) ?)?[^.;%]{0,20}d[oe] valor[^.;%]{0,30}contrat"),
          (Julgado("1513/2026-Plenário", "2026-06-10", "14.133"), Julgado("Lei 14.133/2021, art. 98", "2021-04-01", "14.133")),
          na_frase=_r(r"subcontrat|grande vulto|art(?:igo|\.)? ?(?:99|145)|antecipa|inexequ|multa|poder[áa] ser elevad|retomada|acr[ée]scim|supress|al[ée]m da garantia|"
                      r"garantia[^.;]{0,30}(?:adicional|complementar)"),                # a do pagamento antecipado: Theatro, pianos (004495/2026)
          # Santa Cabrini 000452/2025: o TR pede 50% e a minuta do contrato, 2%
          desmente=_r(r"garantia de execu[çc][ãa]o[^;%]{0,140}[^\d,.%](?:[1-9]|10)(?:,\d+)? ?% ?(?:\([^)]{3,40}\) ?)?[^.;%]{0,20}(?:valor|contrat)")),
    Regra("pregao_presencial", "Licitação presencial sem motivo no texto",
          _r(r"(?:na|sob a|adotada a) modalidade (?:de )?(?:preg[ãa]o|concorr[êe]ncia),? (?:na forma |sob a forma |em sua forma )?presencial|"
             r"(?:licita[çc][ãa]o|certame|preg[ãa]o|concorr[êe]ncia|sess[ãa]o p[úu]blica) (?:ser[áa] )(?:realizad[oa] )?(?:n[ao]|de|sob a|em) forma presencial"),
          (Julgado("2118/2024-Plenário", "2024-10-09", "14.133"),),
          ressalva=_r(r"presencial[^§]{0,900}(?:justifica|motiv|inviab|desvantag)|(?:justifica|motiv)\w*[^§]{0,400}presencial|(?:modalidade )?preg[ãa]o,? (?:na forma |em sua forma )?eletr[ôo]nic"),
          ressalva_no_texto=True, na_frase=_r(r"decreto|ata de registro|\bou\b")),
    Regra("idoneidade_financeira", "Declaração de idoneidade financeira ou bancária",
          _r(r"(?:declara[çc][ãa]o|atestado|carta)[^.;]{0,40}idoneidade (?:financeira|banc[áa]ria)"),
          (Julgado("2179/2011-Plenário", "2011-08-17"),), na_frase=_FASE, contexto=_HABILITACAO),
    Regra("retencao_por_irregularidade_fiscal", "Pagamento retido ou condicionado à regularidade fiscal",
          _r(r"pagamento\w*[^.;]{0,80}(?:retid|suspens|sustad|bloquead|sobrestad|condicionad)\w*[^.;]{0,160}regularidade (?:fiscal|previdenci|perante|junto|com)"),
          (Julgado("964/2012-Plenário", "2012-04-25"),), na_frase=_r(r"n[ãa]o (?:ser|haver|poder|ficar)|vedad|trabalhista|m[ãa]o de obra"),
          desmente=_r(r"pagamentos? ser[ãa]o (?:realizad|efetuad)\w* normalmente|(?:n[ãa]o|vedad)[^.;]{0,40}reten[çc][ãa]o d[eo] pagamento")),
    # ── terceira leva (30/12/2026) ──
    Regra("carona_sem_justificativa", "Adesão à ata por quem não participou, sem justificativa no texto publicado (procurar no processo)",
          _r(r"(?:n[ãa]o participante|car+ona)[^.;]{0,160}(?:poder[ãa]o|poder[áa]|permitid|admitid)\w*|(?:permitid|admitid|poder[áa])\w*[^.;]{0,100}ades[ãa]o"),
          (Julgado("1297/2015-Plenário", "2015-05-27"), Julgado("2822/2021-Plenário", "2021-11-24"), Julgado("2736/2023-Plenário", "2023-12-13")),
          ressalva=_r(r"(?:ades[ãa]o|car+ona|n[ãa]o participante)[^§]{0,900}(?:justifica|motiv)|(?:justifica|motiv)\w*[^§]{0,400}(?:ades[ãa]o|car+ona)"),
          ressalva_no_texto=True, na_frase=_r(r"vedad|n[ãa]o (?:ser[áa]|poder|[ée] )|fornecedor|banco de horas")),
    Regra("certidao_do_contador", "Certidão de regularidade profissional do contador na habilitação",
          _r(r"certid[ãa]o[^.;]{0,30}(?:regularidade|habilita[çc][ãa]o) profissional[^.;]{0,80}(?:contador|contabilista|contabilidade|CRC)|\bDHP\b[^.;]{0,60}cont[áa]b|"
             r"(?:contador|contabilista)[^.;]{0,80}certid[ãa]o de regularidade"),
          (Julgado("313/2021-Plenário", "2021-02-24"),), na_frase=_FASE, contexto=_HABILITACAO),
    Regra("debito_trabalhista_do_socio", "Certidão trabalhista do sócio",
          _r(r"(?:CNDT|d[ée]bitos trabalhistas)[^.;]{0,80}(?:s[óo]cio|dirigente|administrador)"),
          (Julgado("628/2019-Plenário", "2019-03-20"),), na_frase=_FASE, contexto=_HABILITACAO),
    Regra("infracao_trabalhista", "Certidão de infração trabalhista na habilitação",
          _r(r"certid[ãa]o[^.;]{0,60}(?:infra[çc](?:[ãa]o|[õo]es) trabalhista|il[íi]citos trabalhistas)"),
          (Julgado("470/2022-Plenário", "2022-03-09"),), na_frase=_r(r"\bou\b|optar|em vez d|" + _DEPOIS), contexto=_HABILITACAO),
    Regra("registro_cadastral_obrigatorio", "Certificado de registro cadastral exigido para habilitar",
          _r(r"(?:apresenta\w*|exig\w*|obrigat\w*|dever\w*)[^.;]{0,80}certificado de registro cadastral|certificado de registro cadastral[^.;]{0,60}(?:obrigat|sob pena)"),
          (Julgado("2857/2013-Plenário", "2013-10-23"),),
          na_frase=_r(r"\bou\b|poder[áaã]|substitu|em lugar|facult|caso|dispens|n[ãa]o |" + _DEPOIS), contexto=_HABILITACAO),
    Regra("qualidade_de_software", "CMMI ou MPS.BR na habilitação", _r(r"\bCMMI\b|MPS[.-]?BR"),
          (Julgado("2468/2017-Plenário", "2017-11-08"),), na_frase=_r(r"pontua|" + _DEPOIS), contexto=_r(r"habilita|qualifica[çc][ãa]o t[ée]cnic")),
    Regra("visita_coletiva", "Visita técnica coletiva ou em data única",
          _r(r"(?:licitante|interessad|proponente)[^.;]{0,200}(?:visita|vistoria)[^.;]{0,100}(?:coletiva|conjunta|data [úu]nica|[úu]nica data|em um [úu]nico dia)|"
             r"(?:visita|vistoria)[^.;]{0,60}(?:coletiva|conjunta|data [úu]nica|[úu]nica data)[^.;]{0,120}(?:licitante|interessad|proponente)"),
          (Julgado("2672/2016-Plenário", "2016-10-19"),), na_frase=_r(r"n[ãa]o |imprensa|fiscal|assinatura conjunta|unidade|" + _DEPOIS), contexto=_r(r"licita|participa|propost|interessad")),
    Regra("distancia_da_oficina", "Distância máxima da oficina sem demonstração",
          _r(r"oficina[^.;]{0,160}(?:dist[âa]ncia|raio)[^.;]{0,60}\d+ ?(?:\([^)]*\) ?)?(?:km|quil[ôo]metro)|"
             r"(?:dist[âa]ncia|raio)[^.;]{0,60}\d+ ?(?:\([^)]*\) ?)?(?:km|quil[ôo]metro)[^.;]{0,100}oficina"),
          (Julgado("3008/2026-Plenário", "2026-11-04"),), ressalva=_r(r"justifica|motiva|tendo em vista|em raz[ãa]o"),
          contexto=_r(r"oficina"), objeto=_r(r"manuten[çc][ãa]o[^.;]{0,60}(?:ve[íi]culo|viatura|frota)")),
    Regra("experiencia_sem_interrupcao", "Experiência ininterrupta ou toda num só cliente",
          _r(r"(?:experi[êe]ncia|atestado)[^.;]{0,160}(?:(?:meses|anos?|per[íi]odo)[^.;]{0,30}ininterrupt\w*|ininterrupt\w*[^.;]{0,40}(?:meses|anos)|"
             r"cont[íi]nu[ao] em (?:um )?[úu]nico cliente)|"
             r"n[ãa]o ser(?:[áa]|[ãa]o) (?:admit|permit|aceit)\w*[^.;]{0,40}(?:somat[óo]ri[ao]s?|soma) de per[íi]odos"),
          (Julgado("Lei 14.133/2021, art. 67, § 5º", "2021-04-01", "14.133"),),
          contexto=_r(r"atestado|qualifica[çc][ãa]o t[ée]cnica|capacidade t[ée]cnica"),
          na_frase=_r(r"n[ãa]o (?:havendo|h[áa]|sendo|precis|necessit|[ée] necess|ser[áa] (?:exig|necess))|sucessivos ou n[ãa]o|sem (?:a )?(?:obrigat|necess)|"
                      r"ou n[ãa]o\b|"
                      + _DEPOIS)),
    Regra("raio_maximo_do_deposito", "Galpão, depósito ou cozinha a uma distância máxima, sem demonstração no texto",
          _r(r"(?:galp[ãa]o|dep[óo]sito|armaz[ée]m|local para armazenagem|centro de distribui[çc][ãa]o|cozinha|unidade de produ[çc][ãa]o|base operacional|sede da (?:licitante|contratada|empresa))"
             r"[^.;]{0,200}(?:dist[âa]ncia|raio)[^.;]{0,60}\d+ ?(?:\([^)]*\) ?)?(?:km|quil[ôo]metro)|"
             r"(?:dist[âa]ncia|raio)[^.;]{0,60}\d+ ?(?:\([^)]*\) ?)?(?:km|quil[ôo]metro)[^.;]{0,120}(?:galp[ãa]o|dep[óo]sito|armaz[ée]m|cozinha|unidade de produ[çc][ãa]o)"),
          (Julgado("6233/2009-Primeira Câmara", "2009-11-05"), Julgado("Lei 14.133/2021, art. 9º, I", "2021-04-01", "14.133")),
          na_frase=_r(r"DMT|bota[- ]?fora|estabelecimentos|credenciad|entulho|aterro|jazida|transporte de material|SINAPI|EMOP|caminh[ãa]o basculante")),
    Regra("so_vinculo_empregaticio", "Profissional só com carteira assinada, na habilitação",
          _r(r"(?:comprova\w*|prova)[^.;]{0,80}v[íi]nculo empregat[íi]cio|v[íi]nculo[^.;]{0,60}(?:mediante|por meio d[aeo]|atrav[ée]s d[aeo])[^.;]{0,30}(?:CTPS|carteira de trabalho)"),
          (Julgado("3144/2021-Plenário", "2021-12-15"), Julgado("Súmula TCE-RJ 10", "2022-11-09")),
          ressalva=_r(r"contrato de presta|contrato social|contrato particular|s[óo]cio|futura|declara[çc][ãa]o de|outr[oa]s? (?:forma|meio|instrument)|legisla[çc][ãa]o civil"),
          na_frase=_r(r"independente|sem v[íi]nculo|n[ãa]o |cargas? hor[áa]ria|rela[çc][ãa]o nominal|funcion[áa]rios|in[íi]cio d|" + _DEPOIS), contexto=_r(r"habilita|qualifica[çc][ãa]o t[ée]cnic|licitante")),
    Regra("vinculo_ja_existente", "Vínculo do profissional já existente na habilitação, sem aceitar compromisso futuro",
          _r(r"(?:comprova|demonstra)\w*[^.;]{0,160}(?:v[íi]nculo|quadro)[^.]{0,420}(?:CTPS|carteira de trabalho|contrato (?:social|de (?:trabalho|presta|servi)))|"
             r"(?:CTPS|carteira de trabalho)[^.]{0,250}(?:contrato social|quadro social|contrato de (?:presta|servi))"),
          (Julgado("Súmula TCE-RJ 10", "2022-11-09"),),
          ressalva=_r(r"compromisso|futur[ao]|declara[çc][ãa]o (?:formal )?de (?:disponib|anu[êe]ncia|contrata[çc][ãa]o)|se (?:declarad|sagr)|na data d[ae] (?:assinatura|contrata)|"
                      r"quando da (?:assinatura|contrata)|pr[ée]-?existente|efic[áa]cia condicionada|qualquer outro (?:documento|meio)|outr[oa]s? (?:meio|documento)s? (?:h[áa]b|id[ôo]n|equival)"),
          na_frase=_r(r"vistori|visita|subcontrat|representante|preposto|credenciad|gerente|ou declara[çc][ãa]o|atividade econ[ôo]mica|n[ãa]o |" + _DEPOIS),
          contexto=_r(r"habilita[çc][ãa]o|qualifica[çc][ãa]o t[ée]cnic|licitante")),
    Regra("indice_contabil_fora_do_usual", "Índice contábil acima do usual sem justificativa",
          _r(r"(?:liquidez|solv[êe]ncia)[^.;]{0,100}(?:superior|maior|m[íi]nim\w*|igual|≥|>)[^.;\d]{0,25}(?:1[,.][1-9]|[2-9][,.]\d)|"
             r"endividamento[^.;]{0,100}(?:inferior|menor|m[áa]xim\w*|igual|≤|<)[^.;\d]{0,25}0[,.][1-4]\d?\b"),
          (Julgado("268/2003-Plenário", "2003-03-26"), Julgado("2552/2026-Plenário", "2026-09-16", "14.133")),
          ressalva=_r(r"justifica|motiva"), contexto=_r(r"habilita|qualifica[çc][ãa]o|licitante|[íi]ndice")),
    Regra("garantia_de_proposta_depois_dos_lances", "Garantia de proposta pedida só depois dos lances, contra a orientação da PGE-RJ",
          # a PGE mandou excluir a cláusula enquanto o SIGA não receber a garantia junto com a proposta (Ofício Circular PGE/PG15 01/2026)
          _r(r"garantia d[ea] proposta[^§]{0,400}(?:ap[óo]s|depois d)[^.;]{0,40}(?:encerramento|fim|t[ée]rmino|fase|etapa)[^.;]{0,30}lances|"
             r"(?:ap[óo]s|depois d)[^.;]{0,40}(?:encerramento|fim|t[ée]rmino|fase|etapa)[^.;]{0,30}lances[^.;]{0,200}garantia d[ea] proposta"),
          (Julgado("PGE-RJ, Visto ao Parecer 317/2025/SEIOP", "2025-12-29", "14.133"),),
          objeto=_r(r"\bSIGA\b|compras\.rj\.gov\.br")),
    Regra("galpao_pronto_na_habilitacao", "Licença ou seguro do local de execução já na habilitação",
          # FSERJ, PE 047/26: a de menor lance (R$ 39.000.000,00) caiu por não ter o galpão antes do contrato; venceu a de R$ 39.998.000,00
          _r(r"(?:sede|filial|galp[ãa]o|dep[óo]sito|im[óo]vel|local)[^.;]{0,60}onde ser[ãa]o? (?:executad|prestad|realizad)[^.;]{0,220}licitante[^.;]{0,20}dever[áa] apresentar|"
             r"seguro d[eo] (?:galp[ãa]o|dep[óo]sito|armaz[ée]m)[^.;]{0,20}onde ser[ãa]o? (?:executad|prestad|realizad)"),
          (Julgado("Súmula TCU 272", "2012-05-02"), Julgado("165/2009-Plenário", "2009-02-11")),
          na_frase=_r(r"contratad[ao] (?:dever|apresentar)|vencedor|adjudicat[áa]ri"), contexto=_r(r"habilita|licitante|proponente")),
    Regra("consorcio_registrado_em_cartorio", "Compromisso de consórcio registrado em cartório antes da sessão",
          _r(r"compromisso[^.;]{0,80}cons[óo]rcio[^.;]{0,100}(?:registrad[oa]|(?:com|mediante|devido) registro)[^.;]{0,30}(?:cart[óo]rio|t[íi]tulos e documentos)"),
          (Julgado("3699/2019-Segunda Câmara", "2019-06-04"),),
          na_frase=_r(r"vencedor|adjudicat[áa]ri|assinatura do contrato|celebra[çc][ãa]o do contrato|contratad[ao]|antes d[ae] (?:assinatura|contrata[çc][ãa]o)")),
    Regra("consorcio_com_patrimonio_em_dobro", "Consórcio com o dobro do patrimônio da empresa sozinha (a lei permite de 10% a 30% a mais)",
          _r(r"\b10(?:,0+)? ?%[^;]{0,160}?(?:individua(?:l|is)|isolad)[^;]{0,60}?\b20(?:,0+)? ?%[^;.]{0,60}cons[óo]rcio"),
          (Julgado("Lei 14.133/2021, art. 15, § 1º", "2021-04-01", "14.133"),),
          desmente=_r(r"acr[ée]scimo de \(?[123] ?\d ?%[^.]{0,60}cons[óo]rcio")),      # «acréscimo de 20%» sobre 10% são 12%, não 20%
    Regra("periferico_do_mesmo_fabricante", "Monitor, teclado ou mouse do mesmo fabricante do computador",
          _r(r"(?:monitor|teclado|mouse)\w*[^.;]{0,120}(?:mesm[oa] (?:fabricante|marca)|(?:do|pelo) pr[óo]prio fabricante)"),
          (Julgado("1987/2014-Plenário", "2014-07-30"), Julgado("2922/2017-Segunda Câmara", "2017-03-28")),
          ressalva=_r(r"ou (?:de )?outra marca|em regime de OEM|ou (?:por ele )?homologad|ou similar|ou equivalente"),
          na_frase=_r(r"mesmo modelo")),                         # dois monitores iguais entre si (001363/2025)
    Regra("indices_em_cada_exercicio", "Índices contábeis exigidos em cada um dos dois últimos exercícios",
          _r(r"(?:[íi]ndices?|indicadores)[^;]{0,220}?em (?:cada um d[oe]s?|ambos os|todos os) (?:(?:2|dois) (?:\(dois\) )?)?(?:[úu]ltimos )?exerc[íi]cios"),
          (Julgado("2418/2026-Plenário", "2026-09-09", "14.133"),), contexto=_r(r"liquidez|solv[êe]ncia|inabilita|habilita")),
    Regra("certificado_so_acreditado_no_inmetro", "Móvel de escritório: certificado aceito só de quem é acreditado pelo Inmetro",
          _r(r"(?:certificad|certifica[çc][ãa]o)[^;]{0,200}NBR ?13\.?96[1267][^;]{0,160}?acreditad[oa]s?[^.;]{0,20}inmetro"),       # certificação voluntária
          (Julgado("337/2021-Plenário", "2021-02-24"),),
          ressalva=_r(r"equivalente|reconhecimento m[úu]tuo|reconhecid[oa]s? internacional|\bILAC\b|\bIAF\b|outro meio de prova|ou relat[óo]rio de ensaio")),
    Regra("assistencia_tecnica_local", "Assistência técnica no local, na habilitação",
          _r(r"(?:possu\w+|disp\w+|comprova\w*|declara\w*)[^.;]{0,80}assist[êe]ncia t[ée]cnica[^.;]{0,80}(?:no munic[íi]pio|na cidade|no estado do rio|no rio de janeiro|regi[ãa]o metropolitana)"),
          (Julgado("1001/2026-Plenário", "2026-04-22"),), na_frase=_FASE, contexto=_r(r"habilita|licitante|proponente")),
    Regra("mais_de_um_conselho", "Registro em mais de um conselho profissional",
          _r(r"(?:registr|inscri)\w*[^.;]{0,60}\b(?:CREA|CAU|CRA|CRM|CRN|COREN|CRQ|CRC|CRT|CFT|CRBIO|CRF)\b(?:[-/ ]?RJ)?,? e (?:n[oa] |a[oa] |junto a[oa] )?(?:CREA|CAU|CRA|CRM|CRN|COREN|CRQ|CRC|CRT|CFT|CRBIO|CRF)\b"),
          (Julgado("2769/2014-Plenário", "2014-10-15"), Julgado("1463/2024-Plenário", "2024-07-24"), Julgado("788/2026-Plenário", "2026-04-01", "14.133")),
          na_frase=_r(r"\bou\b|respectiv|conforme o caso|profissiona(?:l|is) (?:de|com)|" + _DEPOIS), contexto=_HABILITACAO),
    # ── quarta leva: orçamento, preço e minuta de contrato (30/12/2026) ──
    Regra("multa_acima_do_teto", "Multa acima de 30% do valor do contrato",
          _r(r"multa[^.;]{0,140}?(?<![\d,.])(?:3[1-9]|[4-9]\d|100)(?:,\d+)? ?%[^.;]{0,60}?(?:do|sobre o) valor (?:total |global |anual |atualizado )*(?:do|da|deste) (?:contrat|ajuste|instrumento)"),
          (Julgado("Lei 14.133/2021, art. 156, § 3º", "2021-04-01", "14.133"),),
          na_frase=_r(r"parcela|FGTS|rescis[óo]ria|empregad"),
          desmente=_r(r"multa[^.;]{0,200}30 ?%[^.;]{0,60}valor")),
    Regra("irpj_csll_no_bdi", "IRPJ ou CSLL dentro do BDI ou da planilha",
          _r(r"\b(?:IRPJ|CSLL|imposto de renda (?:da )?pessoa jur[íi]dica)\b[^.;%]{0,40}\d{1,2}[,.]\d{1,4} ?%"),
          (Julgado("38/2018-Plenário", "2018-01-17"),),
          na_frase=_r(r"reten[çc]|retid|na fonte|n[ãa]o (?:dever|poder|ser|se|integra|inclu)|vedad|exclu|DARF|lucro (?:real|presumido)"),
          contexto=_r(r"\bBDI\b|\bLDI\b|planilha|composi[çc][ãa]o")),
    Regra("inexequivel_sem_ouvir", "Proposta barata desclassificada sem poder provar que é viável",
          _r(r"(?:desclassificad|inexequ[íi]ve)\w*[^.;]{0,200}inferior\w*[^.;%]{0,40}(?:50|70|75|80|85)(?:,0+)? ?%"),
          (Julgado("465/2024-Plenário", "2024-03-20", "14.133"), Julgado("2378/2024-Plenário", "2024-11-06", "14.133")),
          ressalva=_r(r"(?:exequib|exequ[íi]ve)[^.;]{0,160}(?:dilig[êe]ncia|demonstr|comprov|oportunidade|ouvid|aferi)|"
                      r"(?:dilig[êe]ncia|demonstr|comprov|aferi|oportunidade)\w*[^.;]{0,160}(?:exequib|viabilidade d[ao] (?:proposta|pre[çc]o))"),
          ressalva_no_texto=True, na_frase=_r(r"presun|ind[íi]cio|salvo|demonstr|comprov|garantia adicional|nota t[ée]cnica|pontua")),
    Regra("administracao_contratada", "Remuneração por percentual sobre o custo (administração contratada)",
          _r(r"taxa de administra[çc][ãa]o[^.;]{0,60}(?:sobre|incidente|calculad)[^.;]{0,80}(?:custo|despesa|reembols)|(?<!taxa de )(?<!taxa )(?:regime|execu[çc][ãa]o|forma)[^.;]{0,30}administra[çc][ãa]o contratada"),
          (Julgado("1100/2007-Plenário", "2007-06-06"), Julgado("1712/2015-Plenário", "2015-07-15")),
          na_frase=_r(r"n[ãa]o |vedad|cart[ãa]o|combust[íi]vel|frota|vale|est[áa]gi|passagen|abasteci|aux[íi]lio")),
    Regra("pagamento_antecipado_sem_garantia", "Pagamento antecipado sem garantia no texto",
          _r(r"(?:pagamento|parcela)[^.;]{0,30}antecipad\w*|antecipa[çc][ãa]o (?:de|do) pagamento"),
          (Julgado("3233/2020-Plenário", "2020-12-02"), Julgado("1302/2023-Plenário", "2023-06-28")),
          ressalva=_r(r"antecipa[^§]{0,900}(?:garantia|seguro|cau[çc][ãa]o)|(?:garantia|seguro|cau[çc][ãa]o)[^§]{0,300}antecipa"), ressalva_no_texto=True,
          na_frase=_r(r"n[ãa]o |vedad|sem |nenhum|proibid|desconto|juros|compensa[çc]|vencimento|aposentad|benef[íi]cio|sal[áa]rio|f[ée]rias|13|excetuad|descontad|desde que|hip[óo]tese|empregad|modelos? praticad|j[áa] efetuou|cronograma|^\W*\d*\W*antecipa[çc][ãa]o (?:de|do) pagamento\W*$")),
    Regra("preco_irreajustavel_em_continuado", "Preço irreajustável em serviço continuado, sem critério de reajuste",
          _r(r"pre[çc]os?[^.;]{0,60}(?:irreajust[áa]ve|n[ãa]o (?:ser[ãa]o|ser[áa]|sofrer[ãa]o|sofrer[áa]) reajust)\w*"),
          (Julgado("1159/2008-Plenário", "2008-06-18"),), objeto=_r(r"(?:servi[çc]os?|natureza) (?:de natureza )?continuad[oa]s?|servi[çc]os? cont[íi]nuos?"),
          ressalva=_r(r"(?:reajust|repactua)[^§]{0,600}(?:\bIPCA|IGP|INPC|INCC|[íi]ndice|doze meses|12 \(?doze|12 meses|um ano|1 \(um\) ano|anual)"),
          ressalva_no_texto=True, na_frase=_r(r"exce[çt]|salvo|entrega|percentual|tarif")),
    Regra("indicacao_de_terceirizado", "Órgão indica quem a empresa terceirizada contrata",
          _r(r"(?:empregad|profissiona|funcion[áa]ri|trabalhador|colaborador|pessoa)\w*[^.;]{0,80}indicad[oa]s? pel[oa] (?:contratante|administra[çc][ãa]o|secretaria|[óo]rg[ãa]o|SE[A-Z]{1,5}\b)"),
          (Julgado("3001/2011-Plenário", "2011-11-16"), Julgado("35/2019-Plenário", "2019-01-23")),
          na_frase=_r(r"local|endere[çc]o|fiscal|treinad|capacita|acompanhad|servidor|paciente|gestor|curso|vedad|n[ãa]o |acompanhament|supervis"),
          contexto=_r(r"terceiriz|dedica[çc][ãa]o exclusiva|m[ãa]o de obra|posto")),
    # ── quinta leva: julgados das Câmaras do TCU (30/12/2026) ──
    Regra("licenca_ambiental_na_habilitacao", "Licença ambiental já na habilitação, e não só do vencedor",
          _r(r"(?:apresent|comprov|possu|dever|exig)\w*[^.;]{0,120}licen[çc]a (?:ambiental|de opera[çc][ãa]o)"),
          (Julgado("6306/2021-Segunda Câmara", "2021-04-20"),), contexto=_r(r"habilita|qualifica[çc][ãa]o t[ée]cnica|aptid[ãa]o t[ée]cnic|licitante|proponente"),
          na_frase=_r(r"inexigibilidade|condicionantes|\bcaso haja|conforme (?:[oa] )?(?:lei|decreto|resolu[çc][ãa]o)|declara[çc][ãa]o de (?:disponib|que)|obras?\b|relat[óo]rio|medi[çc][ãa]o|manifesto|providenciar|obter|\bLP\b|\bLI\b|" + _DEPOIS)),
    Regra("credenciamento_nos_bombeiros", "Credenciamento nos bombeiros na habilitação, sem motivo no texto",
          _r(r"(?:certificad|registr|cadastr|credenciad)\w*[^.;]{0,60}corpo de bombeiros"),
          (Julgado("818/2025-Segunda Câmara", "2025-02-11", "14.133"),), contexto=_r(r"habilita[çc][ãa]o t[ée]cnica|qualifica[çc][ãa]o|licitante"),
          ressalva=_r(r"decreto|c[óo]digo de seguran|justifica|motiva"), na_frase=_r(r"gerenciador|ata de registro|pre[çc]os? registrad|" + _DEPOIS)),
    Regra("epeat_sem_equivalente", "Certificação EPEAT sem aceitar equivalente",
          _r(r"\bEPEAT\b"), (Julgado("2796/2026-Segunda Câmara", "2026-06-16", "14.133"),),
          ressalva=_r(r"EPEAT[^§]{0,600}(?:equivalente|similar|rotulagem|ou outr)|\bou EPEAT|EPEAT,? ou\b|(?:equivalente|similar|ou outr)[^§]{0,300}EPEAT"), ressalva_no_texto=True),
    Regra("so_produto_nacional", "Só produto de fabricação nacional",
          _r(r"(?:exclusivamente|somente|apenas|obrigatoriamente|dever[ãa]o? ser)[^.;]{0,50}(?:de )?(?:fabrica[çc][ãa]o|proced[êe]ncia|origem|ind[úu]stria) nacional|"
             r"vedad\w*[^.;]{0,60}(?:produt|equipament|bens?)\w*[^.;]{0,20}(?:importad|estrangeir)"),
          (Julgado("3769/2012-Segunda Câmara", "2012-05-31"), Julgado("7514/2022-Primeira Câmara", "2022-10-18")),
          na_frase=_r(r"prefer[êe]ncia|margem|n[ãa]o (?:ser|[ée]) ")),
    # ── súmulas do TCE-RJ (portal do tribunal, 30/12/2026; knowledge/sumulas_tcerj.json) ──
    Regra("alvara_na_habilitacao", "Alvará de localização e funcionamento na habilitação",
          _r(r"alvar[áa][^.;]{0,40}(?:localiza[çc][ãa]o|funcionamento)"),
          (Julgado("Súmula TCE-RJ 8", "2022-10-05"),), na_frase=_r(r"sanit[áa]ri|vigil[âa]ncia|pol[íi]cia|bombeiro|isen[çc]|\bou\b|" + _DEPOIS), contexto=_r(r"habilita|regularidade fiscal")),
    Regra("copia_autenticada_em_cartorio", "Cópia autenticada só em cartório",
          _r(r"c[óo]pias?[^.;]{0,40}autenticad\w*[^.;]{0,40}(?:cart[óo]rio|tabeli)"),
          (Julgado("Súmula TCE-RJ 11", "2023-01-25"),), ressalva=_r(r"d[úu]vida"),
          na_frase=_r(r"servidor|membro|comiss[ãa]o|pregoeir|original|publica[çc][ãa]o|imprensa|eletr[ôo]nic|digital|dispens|n[ãa]o (?:ser|h[áa]|[ée])|" + _DEPOIS),
          contexto=_HABILITACAO),
    Regra("atestado_acima_da_metade", "Atestado com quantidade acima de 50% do licitado",
          _r(r"atestad[^.;]{0,220}(?:m[íi]nim\w*|pelo menos|equivalente a|correspondente a|superior a|igual ou superior a)[^.;\d]{0,30}(?:5[1-9]|[6-9]\d|100) ?%"),
          (Julgado("Súmula TCE-RJ 13", "2023-01-30"),), ressalva=_r(r"justifica|motiva"), na_frase=_r(r"limitad|m[áa]xim|n[ãa]o (?:poder|ser)|pontua|" + _DEPOIS)),
    Regra("impugnacao_ate_o_expediente", "Impugnação eletrônica só até o fim do expediente",
          _r(r"impugna[çc][^.;]{0,260}(?:at[ée] (?:[àa]s )?|das \d{1,2} ?(?:h|:00|horas)?\w* [àa]s )1[2-8] ?(?:h\b|hs\b|:\d\d|horas)"),
          (Julgado("969/2022-Plenário", "2022-05-04"),), contexto=_r(r"e-?mail|eletr[ôo]nic|sistema|internet"),
          na_frase=_r(r"responder|decidir|resposta|presencial|protocolo geral|sess[ãa]o p[úu]blica (?:ser[áa]|ocorr)")),
    Regra("impugnacao_so_presencial", "Impugnação ou recurso só em papel",
          _r(r"(?:impugna[çc]|esclareciment|recurso)[^.;]{0,160}(?:somente|apenas|exclusivamente|unicamente)[^.;]{0,80}(?:protocol|pessoalmente|presencial|por escrito|endere[çc]o)|"
             r"n[ãa]o ser[ãa]o? (?:aceit|admitid|conhecid)\w*[^.;]{0,80}(?:impugna|esclareciment|recurso)[^.;]{0,80}(?:e-?mail|correio eletr[ôo]nico|fax|fac-s[íi]mile)"),
          (Julgado("Súmula TCE-RJ 9", "2022-10-26"),), ressalva=_r(r"(?:por|via|pelo|atrav[ée]s d[eo]|no) (?:e-?mail|correio eletr[ôo]nico|meio eletr[ôo]nico|sistema|endere[çc]o eletr[ôo]nico)|SIGA"),
          na_frase=_r(r"eletr[ôo]nic|e-?mail|sistema|" + _DEPOIS)),
    Regra("cadastro_para_baixar_edital", "Edital só com cadastro prévio ou identificação",
          _r(r"(?:retira|obten[çc]|obter|download|baixar|acesso)[^.;]{0,60}edital[^.;]{0,120}(?:mediante|ap[óo]s|com)[^.;]{0,30}(?:cadastr|identifica|preenchimento|carimbo)"),
          (Julgado("Súmula TCE-RJ 24", "2025-03-19"),), na_frase=_r(r"n[ãa]o |dispens|sem |facult|tamb[ée]m|" + _DEPOIS)),
    Regra("suspensao_alem_do_ente", "Suspensão aplicada por outro ente barra a participação",
          _r(r"(?:suspens(?:as?|os?)\b|suspens[ãa]o (?:tempor[áa]ria|do direito|de licitar|de participa)|impedid\w*)[^.;]{0,140}(?:por|perante|com) (?:qualquer|quaisquer)[^.;]{0,40}(?:[óo]rg[ãa]o|entidade|ente|esfera)"),
          (Julgado("Súmula TCE-RJ 6", "2019-07-31"),), na_frase=_r(r"inid[ôo]ne|do estado do rio|estadual|no [âa]mbito d[oa] estado|n[ãa]o (?:impede|constitui|alcan)|" + _DEPOIS), contexto=_r(r"participa|licita")),
    Regra("visto_no_conselho_local", "Visto do CREA do Rio já na habilitação",
          _r(r"\bvisto (?:d[oe]|n[oa]|junto)\b[^.;]{0,40}(?:CREA|CAU|conselho regional)"),
          (Julgado("1889/2019-Plenário", "2019-08-14"),), na_frase=_r(r"in[íi]cio d|antes d[aeo] (?:assina|execu)|no ato d|quando d|homologa|(?:momento|ocasi[ãa]o|assinatura) d[aeo]|contratante|na contrata[çc]|\d contrata[çc][ãa]o,|prevista no contrato|" + _DEPOIS),
          contexto=_HABILITACAO),
    # ── 02/01/2027: situações dos enunciados do TCU que faltavam (845 enunciados de restrição lidos; medidas em 3.928 editais) ──
    Regra("rede_credenciada_na_habilitacao", "Rede credenciada pronta já na habilitação (vale, cartão ou combustível)",
          _r(r"(?:comprov|apresent|rela[çc][ãa]o|listagem|possu|dispor)\w*[^.;]{0,140}(?:rede (?:de \w+ )?credenciad|estabelecimentos? credenciad|postos? (?:de \w+ )?credenciad)"),
          (Julgado("2962/2012-Plenário", "2012-10-31"), Julgado("1718/2013-Plenário", "2013-07-03"), Julgado("2212/2017-Plenário", "2017-10-04")),
          contexto=_r(r"habilita[çc][ãa]o|qualifica[çc][ãa]o t[ée]cnica"),
          na_frase=_r(r"declara[çc][ãa]o de que|compromet|atestado|execu[çc][ãa]o anterior|mensal|anexo|ap[óo]s |n[ãa]o constitu|" + _DEPOIS)),
    Regra("seguro_na_habilitacao", "Seguro de responsabilidade civil já na habilitação",
          _r(r"(?:ap[óo]lice|proposta|comprova\w*|contrata[çc][ãa]o)[^.;]{0,50}seguro[^.;]{0,40}responsabilidade civil"),
          (Julgado("7806/2018-Segunda Câmara", "2018-08-21"),), contexto=_r(r"habilita|qualifica[çc][ãa]o"), na_frase=_r(_DEPOIS)),
    Regra("laudo_na_habilitacao", "Laudo ou certificado do produto já na habilitação",
          _r(r"(?:apresent|comprov|dever)\w*[^.;]{0,80}(?:laudos?|relat[óo]rios? de ensaio|certificados? de conformidade)[^.;]{0,120}(?:laborat[óo]rio|Inmetro|ABNT|NBR|acreditad|qualidade)"),
          (Julgado("538/2015-Plenário", "2015-03-18"), Julgado("966/2022-Plenário", "2022-05-04"), Julgado("1065/2024-Plenário", "2024-05-29")),
          contexto=_r(r"qualifica[çc][ãa]o t[ée]cnica|documentos? de habilita|habilita[çc][ãa]o t[ée]cnica"),
          na_frase=_r(r"primeir|classificad|amostra|propost|entrega|recebimento|" + _DEPOIS)),
    Regra("boas_praticas_de_fabricacao", "Certificado de boas práticas de fabricação na habilitação",
          _r(r"\bCBPF\b|certificado[^.;]{0,30}boas pr[áa]ticas de fabrica[çc][ãa]o"),
          (Julgado("4788/2016-Primeira Câmara", "2016-07-19"), Julgado("1580/2022-Plenário", "2022-07-06")),
          contexto=_r(r"habilita|qualifica[çc][ãa]o"), na_frase=_r(r"n[ãa]o ser[áa]|dispens|" + _DEPOIS)),
    Regra("registro_no_inpi", "Programa de computador com registro no INPI exigido do licitante",
          _r(r"(?:registr|propriedade|comprova|certificado)\w*[^.;]{0,140}(?:\bINPI\b|Instituto Nacional d[aeo] Propriedade)"),
          (Julgado("512/2009-Plenário", "2009-03-25"),), contexto=_r(r"licitante|habilita|qualifica[çc][ãa]o|condi[çc][ãa]o de contrata|empresa"),
          objeto=_r(r"software|sistema|plataforma"), ressalva=_r(r"justificativa"),
          na_frase=_r(r"pelo contratante|em nome d[ao] contratante|exclusividade|\bBR51|registro de marca|evento")),
    Regra("tecnica_pesa_demais", "Técnica vale 70% ou mais da nota, sem o estudo que justifique no texto",
          _r(r"(?:peso|pondera[çc][ãa]o|proposta|valora[çc][ãa]o)[^.;]{0,60}t[ée]cnic\w*[^.;]{0,80}\b[789]\d ?%"),
          (Julgado("743/2014-Plenário", "2014-03-26"),), objeto=_r(r"t[ée]cnica e pre[çc]o"),
          ressalva=_r(r"estudo (?:t[ée]cnico )?(?:que )?demonstr|justifica[^.;]{0,60}(?:peso|pondera)"), ressalva_no_texto=True, na_frase=_r(r"desconto|inexequ|desclassificad|se justifica")),
    Regra("consorcio_com_limite_de_empresas", "Consórcio com número máximo de empresas, sem motivo no texto",
          _r(r"(?:cons[óo]rcio|consorciad)[^.;]{0,120}(?:no m[áa]ximo|m[áa]ximo de|limitad\w* a|at[ée])[^.;]{0,15}(?:0?[2-5]|duas|tr[êe]s|quatro|cinco)\b[^.;]{0,25}(?:empresas|consorciad|integrantes|participantes|membros)"),
          (Julgado("745/2017-Plenário", "2017-04-12"),), ressalva=_r(r"justifica|motiva|uma vez que|tendo em vista|a fim de|fundament"), na_frase=_r(r"n[ãa]o h[áa]")),
    Regra("placa_mae_do_fabricante", "Placa-mãe ou BIOS do mesmo fabricante do computador",
          _r(r"(?:placa[- ]?m[ãa]e|motherboard|\bBIOS\b)[^.;]{0,160}(?:mesm[ao] (?:fabricante|marca)|(?:pr[óo]pri[ao]|d[ao]) fabricante do (?:equipamento|computador|microcomputador|desktop))"),
          (Julgado("855/2013-Plenário", "2013-04-10"), Julgado("1881/2015-Plenário", "2015-07-29")),
          ressalva=_r(r"\bOEM\b|copyright|direitos? (?:de reprodu|autora)|livre (?:direito|permiss)|ou (?:em regime|projetad)"), na_frase=_r(r"n[ãa]o ser[áa]")),
    Regra("laudo_de_ergonomia", "Laudo de ergonomia do móvel sem aceitar equivalente nem dizer por quê",
          _r(r"laudos?[^.;]{0,80}(?:ergonomi|NR[- ]?17)"),
          (Julgado("2129/2021-Plenário", "2021-09-15"),), ressalva=_r(r"equivalente|similar|essencia|justifica|ou outr"),
          objeto=_r(r"cadeira|mobili[áa]rio|poltrona|\bmesas?\b"), na_frase=_r(r"an[áa]lise ergon[ôo]mica do trabalho|" + _DEPOIS)),
)
_FRASE = re.compile(r"(?<=[.;:])\s+(?=[A-ZÀ-Ú0-9(–•-])")


def ano_do_edital(numero_controle: str) -> int | None:
    m = re.search(r"/(20\d{2})$", numero_controle or "")
    return int(m.group(1)) if m else None


def lei_do_edital(texto: str) -> str:
    """Lei mais citada: é a que rege. Empate ou nenhuma = "" (a verificar)."""
    n = {k: len(re.findall(rx, texto)) for k, rx in (("14.133", r"14\.?133"), ("8.666", r"8\.?666"), ("13.303", r"13\.?303"))}
    k = max(n, key=n.get)
    return k if n[k] and list(n.values()).count(n[k]) == 1 else ""


_DO_MUNICIPIO = _r(r"Prefeitura da Cidade do Rio de Janeiro|Decreto Rio\b|\bCODESP\b|\bRGCAF\b|\bFINCON\b|"
                   r"(?:Controladoria|Procuradoria)[- ]Geral do Munic[íi]pio|Tribunal de Contas do Munic[íi]pio|Di[áa]rio Oficial do Munic[íi]pio")
_DO_ESTADO = _r(r"\bSIGA\b|compras\.rj\.gov|SEI-\d{6}|Procuradoria[- ]Geral do Estado|Tribunal de Contas do Estado|Di[áa]rio Oficial do Estado")


def da_prefeitura(texto: str) -> bool:
    """Edital da Prefeitura do Rio publicado com o CNPJ do Estado: 47 de 3.928 (30/12/2026). Só o timbre perdia 21 e tirava 2 do Estado."""
    municipio = len(_DO_MUNICIPIO.findall(texto or ""))
    return municipio >= 3 and municipio > len(_DO_ESTADO.findall(texto))


def no_tempo(julgados: tuple[Julgado, ...], *, data: str | None = None, ano: int | None = None, lei: str = "") -> dict:
    """A orientação já existia quando a cláusula foi escrita? Vale o julgado aplicável MAIS ANTIGO; sem dia, compara o ano."""
    uteis = sorted((j for j in julgados if not (j.lei and lei and j.lei != lei)), key=lambda j: j.data)
    if not uteis:
        return {"quando": "sem_julgado_da_lei", "julgado": None}
    antes = [j for j in uteis if (j.data <= data if data else ano is not None and int(j.data[:4]) < ano)]
    if antes:
        return {"quando": "posterior_ao_julgado", "julgado": antes[0]}
    if not data and ano is None:
        return {"quando": "sem_data", "julgado": uteis[0]}
    if not data and int(uteis[0].data[:4]) == ano:
        return {"quando": "mesmo_ano", "julgado": uteis[0]}
    return {"quando": "anterior_ao_julgado", "julgado": uteis[0]}        # LINDB, art. 24: vale a orientação da época


_NA_PROPOSTA = _r(r"(?:data|momento)[^.;]{0,40}(?:entrega|apresenta|abertura)[^.;]{0,30}(?:propost|sess)|para (?:fins de )?habilita")

# o cabeçalho da lista diz a fase; vale o último que aparece antes da frase (001328/2026: alvará «para fins de assinatura de contrato»)
_CABECALHO = _r(r"(?P<contrato>para fins de (?:contrata[çc][ãa]o|assinatura)|(?:sagrar|declarad[ao])[^.;:]{0,20}vencedor|no ato da (?:contrata|assinatura)|"
                r"obriga[çc][õo]es d[ao] contratad)|habilita|qualifica[çc]")


def _avaliar(r: Regra, frases: list[str], i: int) -> str:
    """"" = acusa; senão, o filtro que salvou a frase (serve para conferir, hipótese por hipótese, o que foi descartado)."""
    f = frases[i]
    m = r.exige.search(f)
    if m and len(f) > 1500:                      # «frase» de páginas inteiras: só a vizinhança conta (AgeRio 003152/2026)
        f = f[max(0, m.start() - 600):m.end() + 600]
    if _ALHEIO.search(f):
        return "relato"
    if r.contexto and not r.contexto.search(" ".join(frases[max(0, i - 8):i + 1])[-max(1500, len(f)):]):
        return "contexto"
    cabecalhos = list(_CABECALHO.finditer(" ".join(frases[max(0, i - 5):i])))
    if r.contexto and cabecalhos and cabecalhos[-1]["contrato"] and not _HABILITACAO.search(f):
        return "fase"
    if r.na_frase and r.na_frase.search(_FASE.sub("", f) if _NA_PROPOSTA.search(f) else f):
        return "frase"
    if r.ressalva and not r.ressalva_no_texto and r.ressalva.search(" ".join(frases[max(0, i - 1):i + 3])[:max(1500, len(f))]):
        return "ressalva"
    return ""


def _tema_do_edital(tema: str, texto: str, maximo: int) -> bool:
    """O tema pedido no atestado é assunto do próprio edital? Repetido, ou citado como o que se contrata, é."""
    raiz = re.escape(tema.rstrip("s"))
    return (len(re.findall(raiz, texto, F)) > maximo
            or bool(re.search(r"(?:contrata[çc][ãa]o (?:de|para)|aquisi[çc][ãa]o de|registro de pre[çc]os)[^.;]{0,120}" + raiz, texto, F)))


_VISTAS: dict[int, tuple[str, ...]] = {}


def _acionadas(frase: str) -> tuple[str, ...]:
    """Regras cuja exigência aparece na frase. A minuta se repete: das 4,4 milhões de frases do acervo, 1 milhão são distintas."""
    h = hash(frase)
    if h not in _VISTAS:
        _VISTAS[h] = tuple(r.id for r in REGRAS if r.exige.search(frase))
    return _VISTAS[h]


_RODAPE = re.compile(r"([^/]{0,60}?)\(?\d{8,9}\)? SEI SEI-([\d/]+) / pg\. ?\d+")


def _fora_do_edital(u: str, frase: str) -> bool:
    """A frase só aparece no estudo preliminar ou em peça de outro processo? O rodapé do SEI vem DEPOIS do texto da página.

    O estudo do Programa Sentinela cobre 7 licitações, e a cadeira de uma virou achado no pregão das câmeras (000213/2026).
    """
    primeiro = _RODAPE.search(u)
    if not primeiro:
        return False
    achou, p = False, u.find(frase)
    while p >= 0:
        r = _RODAPE.search(u, p)
        if not r or (r[2] == primeiro[2] and not re.search(r"estudo t[ée]cnico preliminar", r[1], F)):
            return False
        achou, p = True, u.find(frase, p + 1)
    return achou


def cruzar(texto: str, *, data: str | None = None, ano: int | None = None, descartes: list | None = None) -> list[dict]:
    """Uma linha por regra que o texto contraria, com o trecho e o teste de data. `descartes` recebe (regra, filtro, trecho)."""
    u = re.sub(r"\s+", " ", texto or "")
    lei, frases, out, onde = lei_do_edital(u), _FRASE.split(u), [], {}
    for i, f in enumerate(frases):
        for regra in _acionadas(f):
            onde.setdefault(regra, []).append(i)
    for r in REGRAS:
        tempo = no_tempo(r.julgados, data=data, ano=ano, lei=lei)
        if tempo["quando"] == "sem_julgado_da_lei" or r.id not in onde or (r.objeto and not r.objeto.search(u)):
            continue
        no_texto = bool(r.ressalva_no_texto and r.ressalva and r.ressalva.search(u))
        reserva = None
        for i in onde[r.id]:
            f = frases[i]
            m = r.exige.search(f)
            trecho = f[max(0, m.start() - 350):m.end() + 550].strip()
            filtro = "texto" if no_texto else _avaliar(r, frases, i)
            if not filtro and r.raro and _tema_do_edital(m["tema"], u, r.raro):
                filtro = "tema"
            if not filtro:
                fora = _fora_do_edital(u, f)
                achado = {"regra": r.id, "titulo": r.titulo, "trecho": trecho, "lei": lei, "fora_do_edital": fora,
                          "contraditorio": bool(r.desmente and r.desmente.search(u)), **tempo}
                if not fora:                     # a cláusula do próprio edital vale mais que a do anexo achada antes
                    reserva = None
                    out.append(achado)
                    break
                reserva = reserva or achado
                continue
            if descartes is not None:
                descartes.append((r.id, filtro, trecho))
        if reserva:
            out.append(reserva)
    return out
