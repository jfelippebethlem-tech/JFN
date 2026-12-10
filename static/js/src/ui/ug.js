/* FICHA DE UG (10/12/2026, pedido do dono: «tudo clicável… no detalhe», «não é pra perder informação nenhuma»).
 * Todo «UG 133100» citado no painel vira link (ui/ligador.js) e abre aqui, no topo da aba, a ficha de
 * `/api/ug/ficha`: pagamento por exercício (OB PAGA do SIAFE — a terceiros, mesma régua do catálogo de UGs, e o
 * pago a código interno À PARTE), janela de datas da base, TODOS os credores e TODAS as perícias da UG.
 * CNPJ citado vira link do dossiê pelo próprio ligador; CPF de credor já vem mascarado do servidor (LGPD). */
import { $, card, esc, sec } from '../nucleo/dom.js';
import { J } from '../nucleo/http.js';
import { fmtN, fmtR } from '../nucleo/formato.js';

const _LIM = 60;   // acima disto a tabela fica recolhida (inteira, nunca cortada)

function _tabela(cab, linhas, titulo) {
  if (!linhas.length) return card('<div class="dim">Nenhum registro.</div>');
  const t = `<table><thead><tr>${cab.map(c => `<th>${c}</th>`).join('')}</tr></thead><tbody>${linhas.join('')}</tbody></table>`;
  return linhas.length > _LIM ? card(`<details><summary style="cursor:pointer">Ver ${fmtN(linhas.length)} ${titulo}</summary>${t}</details>`) : card(t);
}

function _corpo(d) {
  const p = d.pagamento || {};
  let h = `<div class="dim" style="font-size:12.5px;margin-bottom:8px">${esc(p.fonte || '')} · base de ${esc((p.janela || [])[0] || '—')} a ${esc((p.janela || [])[1] || '—')}</div>`;
  if (p.estado !== 'VERIFICADO') h += card('<div class="warn">Pagamento INDISPONÍVEL: a base do SIAFE não tem OB paga desta UG (≠ R$ 0,00).</div>');
  else {
    h += sec('Pagamento por exercício', (p.por_exercicio || []).length);
    h += _tabela(['exercício', 'OB a terceiros', 'pago a terceiros', 'OB a código interno', 'pago a código interno'],
      (p.por_exercicio || []).map(a => `<tr><td>${esc(String(a.exercicio))}</td><td class="right">${fmtN(a.n_ob)}</td><td class="right num">${fmtR(a.total)}</td><td class="right">${fmtN(a.n_ob_outros)}</td><td class="right num">${fmtR(a.total_outros)}</td></tr>`)
        .concat([`<tr><td><b>Total</b></td><td class="right"><b>${fmtN(p.n_ob)}</b></td><td class="right num"><b>${fmtR(p.total)}</b></td><td class="right"><b>${fmtN(p.n_ob_outros)}</b></td><td class="right num"><b>${fmtR(p.total_outros)}</b></td></tr>`]),
      'exercícios');
    h += `<div class="dim" style="font-size:12px">${esc(p.regua || '')}</div>`;
  }
  const cr = d.credores || [];
  h += sec('Credores pagos pela UG', cr.length);
  h += _tabela(['credor', 'nome', 'OB', 'pago', 'primeira', 'última'], cr.map(c =>
    `<tr><td class="num">${esc(c.credor || '')}${c.terceiro ? '' : ' <span class="tag">código interno</span>'}</td><td>${esc(c.nome || '')}</td><td class="right">${fmtN(c.n_ob)}</td><td class="right num">${fmtR(c.total)}</td><td>${esc(c.primeira || '')}</td><td>${esc(c.ultima || '')}</td></tr>`), 'credores');
  const pe = d.pericias || {};
  const graus = Object.entries(pe.por_grau || {}).map(([g, n]) => `${esc(g)} ${fmtN(n)}`).join(' · ');
  h += sec('Perícias de fornecedor nesta UG', pe.n || 0);
  if (graus) h += `<div class="dim" style="font-size:12.5px;margin-bottom:6px">${graus} — ${esc(pe.fonte || '')}</div>`;
  h += _tabela(['grau', 'fornecedor', 'CNPJ', 'score', 'pago (perícia)', 'resumo'], (pe.itens || []).map(x =>
    `<tr><td>${esc(x.grau || '⚪')}</td><td>${esc(x.favorecido || '')}</td><td class="num">${esc(x.cnpj || '')}</td><td class="right">${fmtN(x.score)}</td><td class="right num">${fmtR(x.total_pago)}</td><td class="dim" style="font-size:12px">${esc(x.resumo || '')}</td></tr>`), 'perícias');
  return h + `<div class="note">${esc(d.ressalva || '')}</div>`;
}

export async function abrirUG(ug) {
  const alvo = $('drill-out') || $('view');
  if (!alvo || !ug) return;
  const velho = $('drill-box');
  if (velho) velho.remove();
  const fechar = `<button type="button" class="btn ghost" data-drill-fechar="1" style="float:right">Fechar</button>`;
  alvo.insertAdjacentHTML('afterbegin', `<div id="drill-box" class="drill-box">${fechar}${sec('UG ' + esc(ug))}<div class="dim">Lendo o SIAFE e as perícias desta UG…</div></div>`);
  const box = $('drill-box');
  if (box && box.scrollIntoView) box.scrollIntoView({ block: 'start' });
  const d = await J('/api/ug/ficha?ug=' + encodeURIComponent(ug), { tetoMs: 120000 });
  if (!box || !box.isConnected) return;
  box.innerHTML = fechar + sec(`UG ${esc(ug)}${d && d.nome ? ' — ' + esc(d.nome) : ''}`)
    + (!d || d.ok === false ? card(`<div class="warn">Ficha indisponível: ${esc((d && d.erro) || 'sem resposta')}</div>`) : _corpo(d));
}

/* FICHA POR RAIZ DE CNPJ (10/12/2026): onde o painel só tem a raiz (8 dígitos) — Comunidades, holding do Sócio
 * oculto. Cadastro da Receita + cada CNPJ da raiz pago no SIAFE; o CNPJ completo vira link do dossiê (ligador). */
export async function abrirRaiz(raiz, nome) {
  const alvo = $('drill-out') || $('view');
  if (!alvo || !raiz) return;
  const velho = $('drill-box');
  if (velho) velho.remove();
  const fechar = `<button type="button" class="btn ghost" data-drill-fechar="1" style="float:right">Fechar</button>`;
  const tit = `${esc(nome || 'Empresa')} — raiz ${esc(raiz)}`;
  alvo.insertAdjacentHTML('afterbegin', `<div id="drill-box" class="drill-box">${fechar}${sec(tit)}<div class="dim">Lendo o cadastro e o SIAFE…</div></div>`);
  const box = $('drill-box');
  if (box && box.scrollIntoView) box.scrollIntoView({ block: 'start' });
  const d = await J('/api/empresa/raiz?raiz=' + encodeURIComponent(raiz), { tetoMs: 60000 });
  if (!box || !box.isConnected) return;
  let h = fechar + sec(tit);
  if (!d || d.ok === false) { box.innerHTML = h + card(`<div class="warn">Ficha indisponível: ${esc((d && d.erro) || 'sem resposta')}</div>`); return; }
  const c = d.cadastro;
  h += c ? card(`<dl class="pes-dl"><dt>razão social</dt><dd>${esc(c.razao_social || '—')}</dd><dt>natureza</dt><dd>${esc(c.natureza_cod || '—')}</dd>
      <dt>capital social</dt><dd class="num">${fmtR(c.capital_social)}</dd><dt>porte</dt><dd>${esc(c.porte_txt || '—')}</dd><dt>base da Receita</dt><dd>${esc(c.fonte_mes || '—')}</dd></dl>`)
    : card('<div class="dim">Raiz sem cadastro na base da Receita da casa.</div>');
  const p = d.pagamento || {};
  h += sec('CNPJs desta raiz pagos no SIAFE', (p.cnpjs || []).length);
  h += (p.cnpjs || []).length ? _tabela(['CNPJ', 'nome', 'OB', 'pago', 'UGs', 'primeira', 'última'], p.cnpjs.map(x =>
      `<tr><td class="num">${esc(x.cnpj)}</td><td>${esc(x.nome || '')}</td><td class="right">${fmtN(x.n_ob)}</td><td class="right num">${fmtR(x.total)}</td><td class="right">${fmtN(x.n_ugs)}</td><td>${esc(x.primeira || '')}</td><td>${esc(x.ultima || '')}</td></tr>`), 'CNPJs')
    : card('<div class="warn">Pagamento INDISPONÍVEL: nenhum CNPJ desta raiz tem OB paga na base (≠ R$ 0,00).</div>');
  box.innerHTML = h + `<div class="note">${esc(p.fonte || '')}. ${esc(d.ressalva || '')}</div>`;
}
