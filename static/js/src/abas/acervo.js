// ═══ ACERVO — uma busca, uma ficha, todo processo (Estado + Prefeitura) — 20/09/2026 ═══
// Busca por nº de processo, CNPJ, fornecedor, órgão ou termo → lista unificada → ficha com
// identidade, documentos (com leitura), OBs do SIAFE, contratos, agentes/assinantes, achados,
// perícias (ficha contábil/jurídica, avaliação 360, leitura estruturada), LAI e ações.
// Delegação por data-acervo (sem global novo no window).
import {$, esc, card, kpi, sec, cover, spin} from '../nucleo/dom.js';
import {J, erroHumano, cardErro} from '../nucleo/http.js';
import {fmtN, fmtR, fmtRc, fmtData} from '../nucleo/formato.js';
import {abrirDossie} from '../ui/index.js';

let _q = '', _esf = 'todos', _ultimaFicha = null;

const GRAU = g => { const s = String(g || '').toUpperCase();
  if (/EXTREMO|ALTO|🔴|CRIT/.test(s)) return 'var(--rose)'; if (/MEDIO|MÉDIO|🟡|ATEN/.test(s)) return 'var(--amber)'; return null; };
const tag = (t, cor) => t ? `<span class="tag" ${cor ? `style="color:${cor};border-color:${cor}"` : ''}>${esc(t)}</span>` : '';
// Selo FIXO do texto do modelo barato da ficha SEI (decisão 8 do dono, 20/11/2026): o texto vem da rota
// (`pericias.selo`, compliance_agent/acervo.SELO_FICHA); se a rota não mandar, o selo aparece assim mesmo.
const SELO_FICHA = 'triagem automática — não conferida';
const _selo = s => `<span class="tag selo-triagem" style="color:var(--amber);border-color:var(--amber)" title="Texto gerado por modelo de linguagem sobre o processo; não foi conferido por pessoa nem pelo Opus. Use como pista, nunca como análise.">⚠ ${esc(s || SELO_FICHA)}</span>`;

function _acervoKpis(st){
  if (!st || !st.ok) return '<div class="dim">Estatísticas do acervo indisponíveis agora (a busca funciona).</div>';
  return `<div class="grid">
      ${kpi(fmtN(st.estado_arvores), 'Processos SEI do Estado (árvore)', null, null, {sobre: 'sei_arvore: processos estaduais com árvore lida e OBs ligadas.'})}
      ${kpi(fmtN(st.estado_catalogo), 'Catálogo SEI estadual (contratação)', null, null, {sobre: 'sei_rj_processo: processos de contratação/controle enumerados pela pesquisa pública do SEI-RJ (82 tipos: dispensa, inexigibilidade, pregão, aditivo, TAC, obras, auditoria).'})}
      ${kpi(fmtN(st.estado_avaliados_360), 'Avaliados 360', null, null, {sobre: 'processo_avaliacao: perícia 360 gravada (achados, lacunas, síntese).'})}
      ${kpi(fmtN(st.estado_obs_com_processo), 'Processos citados em OB (SIAFE)', null, null, {sobre: 'ob_orcamentaria_siafe.processo distinto com prefixo SEI-.'})}
      ${kpi(fmtN(st.pcrj_catalogo), 'Catálogo SEI municipal', null, null, {sobre: 'pcrj_processo: todos os processos públicos enumerados (2020→hoje).'})}
      ${kpi(fmtN(st.pcrj_com_integra), 'Municipais com íntegra', null, null, {sobre: 'pcrj_processo_doc: processos com pelo menos um documento com texto (CCON/conferência).'})}
      ${kpi(fmtN(st.pcrj_emergencias), 'Emergências à incumbente', 'var(--rose)', null, {sobre: 'pcrj_emergencia_sinal: dispensa por emergência a quem já era contratado do órgão.'})}
      ${kpi(fmtN(st.pcrj_ocp_r052), 'Compra-teste (OCP R052)', 'var(--amber)', null, {sobre: 'pcrj_ocp_sinal: 1º contrato pequeno seguido de um muito maior com o mesmo órgão (Open Contracting Partnership, 2024). 🔴 quando o 1º foi contratação direta e o 2º veio em até 1 ano.'})}
    </div>`;
}

/* O ir() insere o HTML DEPOIS que render() devolve (View Transitions): trabalho agendado com setTimeout(0) achava
   #ac-res/#ac-kpis ainda fora do DOM e desistia calado — o clique no fornecedor do TAC abria o Acervo sem buscar
   (24/09/2026). Espera o elemento aparecer (até ~5 s) antes de escrever nele. */
async function _quandoExistir(id, ms = 5000){
  for (let t = 0; t < ms; t += 50) { const o = $(id); if (o) return o; await new Promise(r => setTimeout(r, 50)); }
  return null;
}

export async function renderAcervo(){
  // Busca primeiro, números depois: as estatísticas custavam 15–25 s a frio e seguravam a aba inteira (auditoria 24/09).
  let h = cover('geral', 'Acervo — todo processo, uma ficha',
    'Digite um nº de processo (Estado ou Prefeitura), um CNPJ, um fornecedor, um órgão ou um termo. A ficha reúne documentos, OBs do SIAFE, contratos, agentes, achados, perícias e LAI de todas as bases da casa — e diz o que ainda não foi coletado.', '🗂️');
  h += `<div id="ac-kpis">${spin('Contando o acervo…')}</div>`;
  setTimeout(async () => { const st = await J('/api/acervo/estatisticas', {tetoMs: 30000}); const o = await _quandoExistir('ac-kpis'); if (o) o.innerHTML = _acervoKpis(st); }, 0);
  h += card(`<form data-acervo-form="1" role="search" style="display:grid;grid-template-columns:3fr 1fr auto;gap:8px;align-items:end">
      <label>O que procurar<br><input id="ac-q" class="inp" style="width:100%" value="${esc(_q)}" placeholder="SEI-080001/000633/2024 · 000700.007924/2026-97 · SME-PRO-2025/38233 · CNPJ · fornecedor · órgão · termo"></label>
      <label>Esfera<br><select id="ac-esf" class="inp"><option value="todos">todas</option><option value="estado" ${_esf === 'estado' ? 'selected' : ''}>Estado</option><option value="prefeitura" ${_esf === 'prefeitura' ? 'selected' : ''}>Prefeitura</option></select></label>
      <button type="submit" class="btn accent">🔎 Buscar</button></form>
    <div id="ac-res" style="margin-top:10px">${_q ? spin() : '<div class="dim">Resultados ordenados por valor pago; clique no nº para abrir a ficha.</div>'}</div>`);
  h += `<div id="ac-ficha" style="margin-top:12px"></div>`;
  h += `<div id="ac-regras" style="margin-top:12px"></div>`;
  setTimeout(async () => { const r = await J('/api/acervo/regras?limite=200', {tetoMs: 30000}); const o = await _quandoExistir('ac-regras'); if (o) o.innerHTML = _secRegrasAcervo(r); }, 0);
  if (_q) setTimeout(() => acervoBuscar(_q, _esf), 0);
  return h;
}

async function acervoBuscar(q, esf){
  _q = q; _esf = esf; const o = await _quandoExistir('ac-res'); if (!o) return;
  o.innerHTML = spin('Buscando "' + esc(q) + '"…');
  const r = await J('/api/acervo/buscar?q=' + encodeURIComponent(q) + '&esfera=' + encodeURIComponent(esf) + '&limite=100', {tetoMs: 60000});
  if (!r || !r.ok) { o.innerHTML = cardErro((r || {}).erro || 'a busca não respondeu'); return; }
  const it = r.hits || [];
  if (!it.length) { o.innerHTML = card('<div class="dim">Nada encontrado nas bases da casa. Nº de processo desconhecido pode ser capturado: Estado → sei_fila_captura; Prefeitura → busca livre no SEI municipal.</div>'); return; }
  o.innerHTML = `<div class="dim" style="margin-bottom:6px">${fmtN(it.length)} resultado(s) · ${esc(r.tipo)}${r.esferas ? ` · Estado ${fmtN(r.esferas.estado)} · Prefeitura ${fmtN(r.esferas.prefeitura)}` : ''}</div>
    <div style="overflow-x:auto"><table class="tb"><thead><tr><th>esfera</th><th>processo</th><th>objeto / tipo</th><th>órgão / fornecedor</th><th>grau</th><th>pago</th><th>docs</th><th>fontes</th></tr></thead><tbody>`
    + it.map(h => `<tr><td>${esc(h.esfera)}</td><td><a href="#" data-acervo="abrir" data-numero="${esc(h.numero)}"><b>${esc(h.numero)}</b></a></td>
      <td>${esc((h.objeto || '').slice(0, 110))}</td><td>${esc((h.fornecedor || h.orgao || '').slice(0, 50))}</td><td>${tag(h.grau, GRAU(h.grau))}${h.n_achados ? ' ' + tag(h.n_achados + ' achado(s)', 'var(--rose)') : ''}</td>
      <td class="num">${h.total_pago != null ? fmtRc(h.total_pago) : '—'}</td><td>${h.n_docs != null ? fmtN(h.n_docs) : '—'}</td><td class="dim">${esc(h.fonte || '')}</td></tr>`).join('')
    + `</tbody></table></div>`;
  if (r.tipo === 'numero' && it.length === 1) acervoAbrir(it[0].numero);
}

function _secDocs(f){
  const docs = f.documentos || [];
  if (!docs.length) return card('<div class="dim">Nenhum documento listado ainda.</div>');
  const comTexto = docs.filter(d => d.texto_path || d.com_texto).length;
  return `<div class="dim" style="margin-bottom:4px">${fmtN(docs.length)} documento(s) · ${fmtN(comTexto)} com texto legível · clique em "ler"</div>
    <div style="overflow-x:auto;max-height:420px;overflow-y:auto"><table class="tb"><thead><tr><th>#</th><th>documento</th><th>tipo / fase</th><th>unidade / data</th><th>chars</th><th></th></tr></thead><tbody>`
    + docs.map(d => `<tr><td>${esc(d.seq)}</td><td>${esc((d.titulo || '').slice(0, 100))}</td><td class="dim">${esc(d.tipo || '')}${d.fase ? ' · ' + esc(d.fase) : ''}</td>
      <td class="dim">${esc(d.unidade || '')}${d.data ? ' · ' + esc(d.data) : ''}</td><td class="num">${d.chars ? fmtN(d.chars) : '—'}${d.ocr ? ' <span class="tag">OCR</span>' : ''}</td>
      <td>${(d.texto_path || d.com_texto) ? `<button type="button" class="btn ghost" data-acervo="ler" data-numero="${esc(f.numero)}" data-seq="${esc(d.seq)}">ler</button>` : (d.url ? `<a class="dim" href="${esc(d.url)}" target="_blank" rel="noopener">fonte</a>` : '<span class="dim">só listado</span>')}</td></tr>`).join('')
    + `</tbody></table></div><div id="ac-doc" style="margin-top:8px"></div>`;
}

function _secAchados(f){
  const a = f.achados || [];
  let h = '';
  if (a.length) h += `<div style="overflow-x:auto"><table class="tb"><thead><tr><th>fonte</th><th>código</th><th>grau</th><th>o que diz</th><th>apoio</th></tr></thead><tbody>`
    + a.map(x => `<tr><td class="dim">${esc(x.fonte)}</td><td><b>${esc(x.codigo || '')}</b></td><td>${tag(x.grau, GRAU(x.grau))}${x.score != null ? ' ' + esc(x.score) : ''}</td><td>${esc((x.diz || '').slice(0, 220))}</td><td class="dim">${esc((x.apoio || '').slice(0, 160))}</td></tr>`).join('') + `</tbody></table></div>`;
  else h += '<div class="dim">Nenhum achado gravado para este processo (não é ausência de problema: ver cobertura).</div>';
  return h;
}

/* Perícia legível (auditoria 24/09: JSON cru num <pre>). Item = frase com citações "[Doc: título — "trecho"]":
   a frase fica em texto corrido e cada citação vira evidência destacada, com o documento de origem. */
const _RX_CIT = /\[Doc:\s*([^\]—]+?)\s*—\s*[“"]?([^\]]*?)[”"]?\]/g;
const _item = t => {
  const s = String(t ?? ''); const cits = [...s.matchAll(_RX_CIT)];
  const corpo = esc(s.replace(_RX_CIT, '').replace(/\s+e\s*$/, '').replace(/^\s*e\s+/, '').trim());
  return `<li style="margin:4px 0">${corpo || '<span class="dim">(ver evidência)</span>'}${cits.map(m =>
    `<div class="dim" style="border-left:2px solid var(--bd2);padding-left:8px;margin:3px 0 0 2px;font-size:12.5px"><b>${esc(m[1].trim())}</b> — “${esc(m[2].trim())}”</div>`).join('')}</li>`;
};
const _rot = k => ({achados: 'Achados', conclusao: 'Conclusão', recomendacoes: 'Recomendações', riscos: 'Riscos', lacunas: 'Lacunas',
  fundamentos: 'Fundamentos', grau: 'Grau', nivel_risco: 'Nível de risco'})[k] || String(k).replace(/_/g, ' ');
function _rico(v){
  if (v == null || v === '') return '';
  if (typeof v === 'string') { const j = (() => { try { return JSON.parse(v); } catch (e) { return null; } })(); if (j && typeof j === 'object') return _rico(j); return `<div>${esc(v)}</div>`; }
  if (Array.isArray(v)) return v.length ? `<ol style="margin:6px 0 6px 18px;padding:0">${v.map(x => typeof x === 'object' && x ? `<li>${_rico(x)}</li>` : _item(x)).join('')}</ol>` : '';
  if (typeof v === 'object') return Object.entries(v).filter(([, x]) => x != null && x !== '' && !(Array.isArray(x) && !x.length))
    .map(([k, x]) => `<div style="margin-top:6px"><div style="font-weight:600">${esc(_rot(k))}</div>${typeof x === 'object' ? _rico(x) : `<div>${esc(String(x))}</div>`}</div>`).join('');
  return `<div>${esc(String(v))}</div>`;
}

/* Perícia × SIAFE (24/09/2026): a perícia lê o TRECHO; o SIAFE sabe se houve pagamento. 2.082 perícias diziam
   "sem OB no trecho" com OB contabilizada no mesmo processo — a ficha responde sozinha o que ficou em "verificar". */
const _VEREDITO = {
  respondido_pelo_siafe: ['SIAFE responde', 'var(--green)'], pago_bate_liquidado: ['pago = liquidado', 'var(--green)'],
  pago_diverge_liquidado: ['pago ≠ liquidado', 'var(--amber)'], sem_ob_nas_duas_fontes: ['sem OB nas duas fontes', 'var(--rose)'],
};
function _secReconciliacao(f){
  const r = f.reconciliacao || [];
  if (!r.length) return '';
  return card(`<div style="font-weight:700">Perícia × SIAFE</div>`
    + r.map(x => { const [rotulo, cor] = _VEREDITO[x.veredito] || [x.veredito, null];
      return `<div style="margin:8px 0">${tag(rotulo, cor)} ${esc(x.diz)}</div>`; }).join('')
    + `<div class="dim">A perícia lê o trecho do processo; o SIAFE é a fonte do pagamento (só OB Contabilizada). Nenhuma das duas, sozinha, conclui irregularidade.</div>`);
}

/* Duas camadas (25/09/2026): a REGRA (cronologia_do_ato — datas escritas dentro das peças, determinística)
   e, por cima, a LEITURA do analista (Claude leu os autos inteiros): o que a regra não vê, com parecer. */
const _GR = {vermelho: ['🔴', 'var(--rose)'], amarelo: ['🟡', 'var(--amber)'], verde: ['🟢', 'var(--green)']};
function _secCronologia(f){
  const c = f.cronologia;
  if (!c || c.grau === 'nao_aplicavel') return '';
  const [ic, cor] = _GR[c.grau] || ['', null];
  return sec('Cronologia dos atos — regra') + card(`<div style="font-weight:700">${ic} ${tag(c.grau, cor)} datas lidas dentro das peças</div>`
    + ((c.achados || []).map(a => `<div style="margin:8px 0">${tag((_GR[a.grau] || [''])[0] + ' ' + a.tipo.replace(/_/g, ' '), (_GR[a.grau] || [])[1])} ${esc(a.diz)}<div class="dim">${esc(a.fundamento || '')}</div></div>`).join('')
       || `<div class="dim">${esc(c.resumo || '')}</div>`)
    + `<div class="dim">${esc(c.ressalva || '')}</div>`);
}
function _secNoturnas(f){
  const r = (f.regras_noturnas || []).filter(x => !/^(cronologia|inexigibilidade|aditivos):/.test(x.regra));
  if (!r.length) return '';
  return sec('Varredura noturna — regra') + card(r.map(a => `<div style="margin:6px 0">${tag((_GR[a.grau] || [''])[0] + ' ' + a.regra.split(':')[1].replace(/_/g, ' '), (_GR[a.grau] || [])[1])} ${esc(a.diz)}</div>`).join('')
    + `<div class="dim">Regras pesadas (hash de fotos, cláusulas do edital) rodam às 05:30 sobre o acervo inteiro.</div>`);
}
function _secInexig(f){
  const c = f.inexigibilidade;
  if (!c || c.grau === 'nao_aplicavel' || !(c.achados || []).length) return '';
  const [ic, cor] = _GR[c.grau] || ['', null];
  return sec('Inexigibilidade — regra') + card(`<div style="font-weight:700">${ic} ${tag(c.grau, cor)} os próprios autos sustentam a inviabilidade de competição?</div>`
    + c.achados.map(a => `<div style="margin:8px 0">${tag((_GR[a.grau] || [''])[0] + ' ' + a.tipo.replace(/_/g, ' '), (_GR[a.grau] || [])[1])} ${esc(a.diz)}`
      + (a.trecho ? `<div class="dim">“${esc(a.trecho)}” — ${esc(a.fonte || '')}</div>` : '') + `<div class="dim">${esc(a.fundamento || '')}</div></div>`).join(''));
}
function _secAditivos(f){
  const a = f.aditivos_regra;
  if (!a || !(a.aditivos || []).length) return '';
  const [ic, cor] = _GR[a.grau] || ['', null];
  return sec('Aditivos — regra', a.aditivos.length) + card(`<div style="font-weight:700">${ic} ${tag(a.grau, cor)} ${esc(a.diz || 'aditivos lidos por documento')}</div>`
    + `<div style="overflow-x:auto"><table class="tb"><thead><tr><th>aditivo</th><th>contrato</th><th>natureza</th><th class="right">valor</th><th class="right">total após</th></tr></thead><tbody>`
    + a.aditivos.map(x => `<tr><td>${esc(x.numero || x.titulo || '')}</td><td>${esc(x.contrato || '—')}</td><td>${esc(x.tipo || '—')}</td>
        <td class="num right">${x.valor != null ? fmtR(x.valor) : '—'}</td><td class="num right">${x.total_apos != null ? fmtR(x.total_apos) : '—'}</td></tr>`).join('')
    + `</tbody></table></div><div class="dim">${esc(a.fundamento || '')}</div>`);
}
/* Replicação (25/09/2026): as regras que a leitura processo a processo ensinou, rodadas no acervo inteiro. */
function _secRegrasAcervo(r){
  if (!r || !r.ok) return card(`<div class="warn">INDISPONÍVEL — ${erroHumano((r || {}).erro || 'regras do acervo não responderam')}</div>`);
  if (!r.disponivel) return '';
  const pr = Object.entries(r.por_regra || {}).map(([k, v]) => `${esc(k.replace(/_/g, ' '))}: <b>${fmtN(v)}</b>`).join(' · ');
  return sec('Regras acesas no acervo', r.total) + card(`<div class="dim">${fmtN(r.processos_lidos)} processos lidos por regra em ${esc(fmtData(r.gerado_em))} · ${pr}</div>`
    + `<div style="overflow-x:auto;margin-top:8px"><table class="tb"><thead><tr><th>processo</th><th>regra</th><th style="text-align:left">o que diz</th><th>parecer</th></tr></thead><tbody>`
    + r.itens.map(it => it.regras.map((g, i) => `<tr>${i ? '<td></td>' : `<td><a href="#" data-acervo="abrir" data-numero="${esc(it.numero)}"><b>${esc(it.numero)}</b></a></td>`}
        <td>${tag((_GR[g.grau] || [''])[0] + ' ' + g.regra.split(':')[1].replace(/_/g, ' '), (_GR[g.grau] || [])[1])}</td>
        <td style="text-align:left" class="dim">${esc(g.diz.slice(0, 260))}</td><td>${i ? '' : (it.lido_pelo_analista ? '✔ lido' : '—')}</td></tr>`).join('')).join('')
    + `</tbody></table></div>`);
}
function _secFamilia(f){
  const fa = f.familia;
  if (!fa || !fa.disponivel || (!(fa.cita || []).length && !(fa.citado_por || []).length)) return '';
  const lin = xs => xs.map(x => `<tr><td>${x.no_acervo ? `<a href="#" data-acervo="abrir" data-numero="${esc(x.numero)}"><b>${esc(x.numero)}</b></a>` : esc(x.numero)}</td>
      <td class="dim">${esc(x.tipo || (x.no_acervo ? 'no acervo' : 'fora do acervo'))}</td><td class="num right">${fmtN(x.n_docs)}</td></tr>`).join('');
  const tab = (tit, xs) => xs.length ? `<div style="font-weight:700;margin-top:6px">${tit}</div><div style="overflow-x:auto"><table class="tb"><thead><tr><th>processo</th><th>tipo</th><th class="right">docs que citam</th></tr></thead><tbody>${lin(xs)}</tbody></table></div>` : '';
  return sec('Processos ligados') + card(`<div class="dim">Contratação, pagamentos e aditivos se explicam juntos: a leitura íntegra passa por estes (página coletiva do D.O. fora).</div>`
    + tab('Este processo cita', fa.cita || []) + tab('É citado por', fa.citado_por || []));
}
function _secLeitura(f){
  const l = f.leitura_analista;
  if (!l) return '';
  const [ic, cor] = _GR[l.grau] || ['', null];
  const lista = (xs) => (xs || []).map(x => `<li>${esc(x)}</li>`).join('');
  return sec('Leitura do analista — parecer') + card(`<div style="font-weight:700">${ic} ${tag(l.grau, cor)} ${esc(l.leitor || '')}</div>`
    + `<p style="margin:8px 0"><b>Parecer:</b> ${esc(l.parecer || '')}</p>`
    + ((l.linha_do_tempo || []).length ? `<div style="overflow-x:auto"><table class="tb"><thead><tr><th>quando</th><th style="text-align:left">ato</th></tr></thead><tbody>`
       + l.linha_do_tempo.map(([q, a]) => `<tr><td class="dim" style="white-space:nowrap">${esc(q)}</td><td style="text-align:left">${esc(a)}</td></tr>`).join('') + `</tbody></table></div>` : '')
    + (l.achados || []).map(a => `<div style="margin:6px 0">${(_GR[a.grau] || [''])[0]} ${esc(a.diz)} <span class="dim">— ${esc(a.fundamento || '')}</span></div>`).join('')
    + ((l.conexoes || []).length ? `<div style="margin-top:8px"><b>Conexões</b><ul>${lista(l.conexoes)}</ul></div>` : '')
    + ((l.verificar || []).length ? `<div><b>A verificar</b><ul>${lista(l.verificar)}</ul></div>` : '')
    + `<div class="dim">${esc(l.ressalvas || '')}${l.caso ? ' · caso: ' + esc(l.caso) : ''}</div>`);
}

function _secPericias(f){
  const p = f.pericias || {}; let h = _secReconciliacao(f);
  if (p.contabil || p.juridica || p.red_flags) {
    h += `<div class="grid two">${p.contabil ? card(`<div style="font-weight:700">Perícia contábil (ficha) ${_selo(p.selo)}</div>${_rico(p.contabil)}`) : ''}${p.juridica ? card(`<div style="font-weight:700">Perícia jurídica (ficha) ${_selo(p.selo)}</div>${_rico(p.juridica)}`) : ''}</div>`;
    if (p.red_flags) h += card(`<div style="font-weight:700">Red flags da ficha ${tag(p.nivel_risco, GRAU(p.nivel_risco))} ${_selo(p.selo)}</div>${_rico(p.red_flags)}<div class="dim">modelo: ${esc(p.fonte_modelo || '—')} · ${esc(p.atualizado_em || '')}</div>`);
  }
  const a = f.avaliacao_360;
  if (a) {
    h += card(`<div style="font-weight:700">Avaliação 360 ${tag(a.grau, GRAU(a.grau))} · score ${esc(a.score100)} · ${esc(a.faixa || '')} · vencedor ${esc(a.cnpj_vencedor || '—')} · ${esc(a.avaliado_em || '')}</div>
      ${(a.lacunas || []).length ? `<div style="margin-top:6px"><b>Lacunas</b>: ${esc((a.lacunas || []).map(l => typeof l === 'string' ? l : (l.diz || l.codigo || JSON.stringify(l))).join(' · ').slice(0, 600))}</div>` : ''}
      ${a.sintese ? `<details><summary>síntese do conjunto</summary>${_rico(a.sintese)}</details>` : ''}`);
  }
  if (p.leitura_estruturada && Object.keys(p.leitura_estruturada).length) {
    h += card(`<div style="font-weight:700">Leitura estruturada dos documentos obtidos</div><div style="overflow-x:auto"><table class="tb"><thead><tr><th>campo</th><th>valores</th></tr></thead><tbody>`
      + Object.entries(p.leitura_estruturada).map(([k, v]) => `<tr><td><b>${esc(k)}</b></td><td>${esc([...new Set(v.map(x => x.valor))].slice(0, 12).join(' · ').slice(0, 300))}</td></tr>`).join('') + `</tbody></table></div>`);
  }
  return h || '<div class="dim">Sem perícia gravada — use "Avaliar 360" (Estado) ou aguarde a leitura estruturada (Prefeitura).</div>';
}

async function acervoAbrir(numero){
  const o = $('ac-ficha'); if (!o) return;
  o.innerHTML = spin('Reunindo tudo sobre ' + esc(numero) + '…');
  const f = await J('/api/acervo/processo?numero=' + encodeURIComponent(numero), {tetoMs: 90000});
  if (!f || !f.ok) { o.innerHTML = cardErro((f || {}).erro || 'ficha indisponível'); return; }
  _ultimaFicha = f;
  const id = f.identidade || {}, cob = f.cobertura || {};
  let h = sec(`${f.esfera === 'estado' ? 'Estado' : 'Prefeitura'} · ${esc(f.numero)}`);
  h += card(`<div style="font-weight:700;font-size:15px">${esc(id.objeto || id.tipo || '(sem objeto na base)')}</div>
    <div class="dim" style="margin-top:4px">${[id.modalidade, id.fundamento_legal, id.unidade || id.orgao, id.situacao, id.lifecycle, id.sistema].filter(Boolean).map(esc).join(' · ')}</div>
    <div style="margin-top:6px">${tag(id.nivel_risco, GRAU(id.nivel_risco))} ${f.avaliacao_360 ? tag('360: ' + f.avaliacao_360.grau, GRAU(f.avaliacao_360.grau)) : ''} ${f.n_achados ? tag(f.n_achados + ' achado(s)', 'var(--rose)') : ''} ${id.disponivel_na_pesquisa_publica === 0 ? tag('indisponível na pesquisa pública', 'var(--amber)') : ''}</div>
    ${id.resumo ? `<div style="margin-top:8px">${_selo(id.resumo_selo)} ${esc(String(id.resumo).slice(0, 900))}</div>` : ''}
    <div style="margin-top:8px"><b>Cobertura:</b> ${Object.entries(cob).map(([k, v]) => `<span class="tag">${esc(k)}: ${esc(v)}</span>`).join(' ')}</div>
    <div class="btns" style="margin-top:8px">${(f.acoes || []).map(a => a.metodo === 'dossie'
      ? `<button type="button" class="btn ghost" data-acervo="dossie" data-cnpj="${esc(a.cnpj)}" data-nome="${esc(a.nome || '')}">${esc(a.rotulo)}</button>`
      : `<button type="button" class="btn ghost" data-acervo="acao" data-rota="${esc(a.rota)}" data-body='${esc(JSON.stringify(a.body))}'>${esc(a.rotulo)}</button>`).join(' ')}
      <span id="ac-acao-out" class="dim"></span></div>`);
  const obs = f.obs || {};
  if (obs.n || (obs.lista || []).length) {
    h += sec('Pagamentos ligados ao processo', obs.n) + card(`<div class="dim">${esc(obs.fonte)}</div><div class="num" style="font-size:20px;font-weight:800">${fmtR(obs.total)}</div>`
      + (obs.n_nao_pagas ? `<div class="warn" style="margin-top:6px">${fmtN(obs.n_nao_pagas)} OB(s) anulada(s)/excluída(s) somando ${fmtR(obs.valor_nao_pago)} — fora do total pago.</div>` : '')
      + ((obs.por_credor || []).length ? `<div style="overflow-x:auto"><table class="tb"><thead><tr><th>credor</th><th class="right">OBs</th><th class="right">total pago</th><th>período</th><th>UGs</th></tr></thead><tbody>`
        + obs.por_credor.map(c => `<tr><td>${esc(c.nome_credor || c.credor)}<div class="dim">${esc(c.credor || '')}</div></td><td class="right">${fmtN(c.n)}</td><td class="num right">${fmtR(c.total)}</td><td class="dim">${esc(c.primeira || '')} → ${esc(c.ultima || '')}</td><td class="dim">${esc(c.ugs || '')}</td></tr>`).join('') + `</tbody></table></div>` : '')
      + ((obs.lista || []).length ? `<details style="margin-top:8px"><summary>Cada ordem bancária (${fmtN(obs.lista.length)}${obs.lista.length >= 400 ? ', as 400 mais recentes' : ''})</summary>
        <div style="overflow-x:auto;max-height:420px"><table class="tb"><thead><tr><th>OB</th><th>emissão</th><th>UG</th><th>credor</th><th class="right">valor</th><th>status</th></tr></thead><tbody>`
        + obs.lista.map(o => `<tr><td>${esc(o.numero_ob || '')}</td><td class="dim">${esc(o.data_emissao || '')}</td><td class="dim">${esc(o.ug_emitente || '')}</td><td>${esc(o.nome_credor || o.credor || '')}</td>
          <td class="num right">${fmtR(o.valor)}</td><td>${o.status === 'Contabilizado' ? '<span class="dim">pago</span>' : tag(o.status, 'var(--rose)')}</td></tr>`).join('') + `</tbody></table></div></details>` : ''));
  }
  if ((f.tac || []).length) {
    const soma = f.tac.reduce((t, x) => t + (x.valor || 0), 0);
    h += sec('Termos de Ajuste de Contas (DOERJ)', f.tac.length) + card(`<div class="dim">Pagamento de serviço prestado SEM contrato (Decreto 47.283/2020). Valor PUBLICADO no extrato — pagamento é OB, acima.</div>
      <div class="num" style="font-size:20px;font-weight:800">${fmtR(soma)}</div>
      <div style="overflow-x:auto"><table class="tb"><thead><tr><th>DOERJ</th><th>TAC nº</th><th>fornecedor</th><th>órgão</th><th class="right">valor publicado</th><th>objeto</th></tr></thead><tbody>`
      + f.tac.map(x => `<tr><td class="dim">${esc(fmtData(x.data_doe))}</td><td>${esc(x.numero_tac || '')}</td><td>${esc(x.fornecedor || '(não lido)')}${x.cnpj ? `<div class="dim">${esc(x.cnpj)}</div>` : ''}</td>
        <td class="dim">${esc((x.orgao || '').slice(0, 40))}</td><td class="num right">${x.valor != null ? fmtR(x.valor) : '—'}</td><td class="dim">${esc((x.objeto || '').slice(0, 140))}</td></tr>`).join('')
      + `</tbody></table></div><div class="dim" style="margin-top:6px">Fonte: DOERJ (PDF integral) → doerj_tac.</div>`);
  }
  if ((f.contratos || []).length) {
    h += sec('Contratos e fornecedores', f.contratos.length) + `<div style="overflow-x:auto"><table class="tb"><thead><tr><th>fonte</th><th>fornecedor</th><th>órgão</th><th>forma / objeto</th><th>valor</th><th>pago</th><th>vigência</th><th></th></tr></thead><tbody>`
      + f.contratos.map(c => `<tr><td class="dim">${esc(c.fonte || '')}</td><td>${esc(c.nome || '')}<div class="dim">${esc(c.cnpj || '')}</div></td><td class="dim">${esc((c.orgao || '').slice(0, 40))}</td><td>${esc(((c.forma_contratacao ? c.forma_contratacao + ': ' : '') + (c.objeto || '')).slice(0, 120))}</td>
        <td class="num">${c.valor != null ? fmtRc(c.valor) : '—'}</td><td class="num">${c.total_pago != null ? fmtRc(c.total_pago) : '—'}</td><td class="dim">${esc(c.vigencia_ini || '')}${c.vigencia_fim ? ' → ' + esc(c.vigencia_fim) : ''}</td>
        <td>${c.url_ccon ? `<a href="${esc(c.url_ccon)}" target="_blank" rel="noopener">anexos</a>` : ''}</td></tr>`).join('') + `</tbody></table></div>`;
  }
  const vg = f.vigencia;
  if (vg && (vg.contratos || []).length) {
    const ROT = {VIGENTE_COM_EXECUCAO: ['vigente · com OB recente', 'var(--emerald, #16a34a)'], VIGENTE_SEM_EXECUCAO_RECENTE: ['vigente · sem OB nos últimos ' + (vg.janela_execucao_dias || 180) + ' dias', 'var(--amber)'],
      ENCERRADO_PRAZO: ['encerrado (prazo vencido)', 'var(--slate, #64748b)'], ENCERRADO_STATUS: ['encerrado', 'var(--slate, #64748b)'], CANCELADO: ['cancelado', 'var(--slate, #64748b)'],
      A_INICIAR: ['a iniciar', 'var(--sky, #0284c7)'], COMPRA_PONTUAL: ['compra pontual (não é contrato continuado)', 'var(--slate, #64748b)'], NAO_FORMALIZADO: ['não formalizado', 'var(--amber)'],
      INDETERMINADO_SEM_VIGENCIA: ['INDETERMINADO — SIGA sem vigência', 'var(--amber)'], INDETERMINADO_DATA_INVALIDA: ['INDETERMINADO — data impossível', 'var(--amber)']};
    const iso2br = d => d ? d.slice(8, 10) + '/' + d.slice(5, 7) + '/' + d.slice(0, 4) : '—';
    h += sec('Vigência dos contratos — situação em ' + iso2br(vg.hoje), vg.contratos.length) + card(`<div style="font-weight:700">${esc(vg.situacao)}</div>
      <div class="dim">Fonte: ${esc(vg.fonte || '')}. Vigente = status do SIGA vigente e prazo cobrindo hoje; «com OB recente» = OB paga ao CNPJ do contrato pela mesma UG nos últimos ${esc(vg.janela_execucao_dias || 180)} dias (2º sinal, não prova de execução). Sem vigência no SIGA = INDETERMINADO, nunca presumido.</div>
      <div style="overflow-x:auto"><table class="tb"><thead><tr><th>contratação</th><th>situação</th><th>fornecedor</th><th>tipo</th><th>vigência</th><th class="right">valor</th><th>última OB ao contratado</th><th>TCE-RJ</th></tr></thead><tbody>`
      + vg.contratos.map(c => { const r = ROT[c.classe] || [c.classe, 'var(--slate, #64748b)'];
        const t = c.tce ? (c.tce.concorda ? '<span class="dim">confere</span>' : tag('diverge: ' + (c.tce.tce_status || '') + ' até ' + iso2br(c.tce.tce_fim), 'var(--amber)')) : '<span class="dim">sem registro</span>';
        return `<tr><td>${esc(c.contratacao)}</td><td>${tag(r[0], r[1])}</td><td>${esc(c.fornecedor || '')}<div class="dim">${esc(c.cnpj || '')}</div></td><td class="dim">${esc((c.tipo || '').slice(0, 40))}</td>
          <td class="dim">${iso2br(c.inicio)} → ${iso2br(c.fim)}</td><td class="num right">${fmtRc(c.valor)}</td><td class="dim">${c.ultima_ob_ao_contratado ? iso2br(c.ultima_ob_ao_contratado) : '—'}</td><td>${t}</td></tr>`; }).join('')
      + `</tbody></table></div>`);
  } else if (vg) h += sec('Vigência dos contratos') + card(`<div class="dim">${esc(vg.situacao)}${vg.motivo ? ' — ' + esc(vg.motivo) : ''}</div>`);
  h += _secCronologia(f) + _secInexig(f) + _secNoturnas(f) + _secAditivos(f) + _secLeitura(f) + _secFamilia(f);
  h += sec('Achados', (f.achados || []).length) + _secAchados(f);
  h += sec('Perícias') + _secPericias(f);
  if ((f.agentes || []).length) {
    h += sec('Agentes públicos no processo', f.agentes.length) + `<div style="overflow-x:auto"><table class="tb"><thead><tr><th>nome</th><th>papel</th><th>cargo / lotação</th><th>detalhe</th></tr></thead><tbody>`
      + f.agentes.map(a => `<tr><td><b>${esc(a.nome || '')}</b></td><td>${esc(a.papel || '')}</td><td class="dim">${esc(a.cargo || '')}</td><td class="dim">${esc(a.n_assinaturas ? a.n_assinaturas + ' assinatura(s) · ' + (a.primeira || '') + ' → ' + (a.ultima || '') : (a.contexto || a.contrato || a.origem || ''))}</td></tr>`).join('') + `</tbody></table></div>`;
  }
  const cv = f.consulta_ao_vivo;
  if (cv && cv.pendente) h += sec('Consulta ao vivo — SEI.RIO') + card('<div class="dim">Pedida — a VM-2 consulta a pesquisa pública do SEI.RIO em até ~3 min.</div>');
  else if (cv) {
    const docs = cv.documentos || [], ass = cv.assinaturas || [], and = cv.andamentos || [];
    h += sec('Consulta ao vivo — SEI.RIO', docs.length) + card(`<div class="dim">${esc(cv.fonte || 'pesquisa pública SEI.RIO')} · consultado em ${esc(fmtData(cv.consultado_em))}${cv.tipo_processo ? ' · ' + esc(cv.tipo_processo) : ''}${cv.n_registros != null ? ` · ${fmtN(cv.n_registros)} registro(s) declarados` : ''}${cv.encontrado === false ? ' · <b>não encontrado na pesquisa pública</b>' : ''}</div>`
      + (docs.length ? `<details open style="margin-top:6px"><summary>Árvore — ${fmtN(docs.length)} documento(s)</summary><div style="overflow-x:auto;max-height:420px"><table class="tb"><thead><tr><th>nº</th><th>tipo</th><th>data</th><th>inclusão</th><th>unidade</th></tr></thead><tbody>`
        + docs.map(x => `<tr><td>${esc(x.numero || '')}</td><td>${esc(x.tipo || '')}</td><td class="dim">${esc(x.data || '')}</td><td class="dim">${esc(x.inclusao || '')}</td><td class="dim">${esc(x.unidade || '')}</td></tr>`).join('') + `</tbody></table></div></details>` : '')
      + (ass.length ? `<details style="margin-top:6px"><summary>Quem assinou — ${fmtN(ass.length)} assinatura(s)</summary><div style="overflow-x:auto;max-height:360px"><table class="tb"><thead><tr><th>documento</th><th>tipo</th><th>matrícula</th><th>quando</th><th>unidade</th></tr></thead><tbody>`
        + ass.map(x => `<tr><td>${esc(x.documento || '')}</td><td>${esc(x.tipo || '')}</td><td>${esc(x.matricula || '')}</td><td class="dim">${esc(x.quando || '')}</td><td class="dim">${esc(x.unidade || '')}</td></tr>`).join('') + `</tbody></table></div></details>` : '')
      + (and.length ? `<details style="margin-top:6px"><summary>Andamentos — ${fmtN(and.length)}</summary><div style="overflow-x:auto;max-height:360px"><table class="tb"><tbody>`
        + and.map(x => `<tr><td class="dim">${esc(x.quando || '')}</td><td class="dim">${esc(x.unidade || '')}</td><td>${esc((x.descricao || '').slice(0, 200))}</td></tr>`).join('') + `</tbody></table></div></details>` : ''));
  }
  h += sec('Documentos', (f.documentos || []).length) + _secDocs(f);
  if ((id.andamentos || []).length) {
    h += sec('Andamentos (últimos)', id.andamentos.length) + `<div style="max-height:260px;overflow:auto"><table class="tb"><tbody>` + id.andamentos.map(a => `<tr><td class="dim">${esc(a.quando)}</td><td class="dim">${esc(a.unidade)}</td><td>${esc((a.descricao || '').slice(0, 160))}</td></tr>`).join('') + `</tbody></table></div>`;
  }
  if ((f.lai || []).length) {
    h += sec('Pedidos LAI', f.lai.length) + `<table class="tb"><tbody>` + f.lai.map(l => `<tr><td>#${l.id}</td><td>${esc(l.status)}</td><td>${esc(l.protocolo || '—')}</td><td class="dim">${esc(l.prazo_resposta || '')}</td><td class="dim">${esc(l.criado_em || '')}</td></tr>`).join('') + `</tbody></table>`;
  }
  o.innerHTML = h;
  o.scrollIntoView({behavior: 'smooth', block: 'start'});
}

async function acervoLer(numero, seq){
  const o = $('ac-doc'); if (!o) return;
  o.innerHTML = spin('lendo documento ' + esc(seq) + '…');
  const d = await J('/api/acervo/documento?numero=' + encodeURIComponent(numero) + '&seq=' + encodeURIComponent(seq), {tetoMs: 30000});
  if (!d || !d.ok) { o.innerHTML = cardErro((d || {}).erro || 'sem texto'); return; }
  o.innerHTML = card(`<div style="font-weight:700">${esc(d.titulo || seq)}</div><pre style="white-space:pre-wrap;font-size:12px;max-height:520px;overflow:auto">${esc(d.texto || '')}</pre>`);
}

async function acervoAcao(rota, body){
  const o = $('ac-acao-out'); if (o) o.textContent = 'acionando…';
  try {
    const d = await J(rota, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body), tetoMs: 120000});
    if (o) o.textContent = (d && (d.mensagem || d.resumo || d.msg || d.status || (d.ok ? 'ok' : erroHumano(d.erro || 'falhou')))) || 'sem resposta';
    // consulta ao vivo do SEI.RIO: a VM-2 responde em minutos — reabre a ficha sozinha quando a resposta chegar
    if (rota === '/api/pcrj/consultar' && d && d.ok) {
      for (let t = 0; t < 18; t++) {
        await new Promise(r => setTimeout(r, 20000));
        const f = await J('/api/acervo/processo?numero=' + encodeURIComponent(d.numero), {tetoMs: 60000});
        if (f && f.consulta_ao_vivo && !f.consulta_ao_vivo.pendente) { acervoAbrir(d.numero); return; }
        const oo = $('ac-acao-out'); if (!oo) return; oo.textContent = `aguardando a VM-2 consultar o SEI.RIO… (${(t + 1) * 20} s)`;
      }
    }
  } catch (e) { if (o) o.textContent = erroHumano(String(e)); }
}

/* Delegação por data-acervo — sem nome novo no window (teto de globais do painel). */
export function ligarAcervo(){
  document.addEventListener('submit', ev => {
    const f = ev.target.closest && ev.target.closest('[data-acervo-form]');
    if (!f) return;
    ev.preventDefault();
    acervoBuscar(($('ac-q')?.value || '').trim(), $('ac-esf')?.value || 'todos');
  });
  document.addEventListener('click', ev => {
    const b = ev.target.closest && ev.target.closest('[data-acervo]');
    if (!b) return;
    ev.preventDefault();
    const a = b.dataset.acervo;
    if (a === 'buscar') { _q = b.dataset.q || ''; _esf = b.dataset.esf || 'todos'; if (typeof window.ir === 'function') window.ir('g_acervo'); }
    else if (a === 'abrir') acervoAbrir(b.dataset.numero);
    else if (a === 'ler') acervoLer(b.dataset.numero, b.dataset.seq);
    else if (a === 'acao') acervoAcao(b.dataset.rota, JSON.parse(b.dataset.body || '{}'));
    else if (a === 'dossie') abrirDossie(b.dataset.cnpj, b.dataset.nome);
  });
}
