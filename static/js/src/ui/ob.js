/* FICHA DE OB (10/12/2026, dono: «tudo clicável… no detalhe», «não é pra perder informação nenhuma»). Todo número
 * de Ordem Bancária (AAAAOBnnnnn) no painel abre aqui as linhas INTEIRAS do SIAFE (fonte do pagamento, com o
 * veredito da régua _ob_paga) e do espelho TFE (só confronto). O mesmo número existe em várias UGs: com UG no link,
 * só aquela; sem UG, todas. CPF de credor vem mascarado do servidor. */
import { $, card, esc, sec } from '../nucleo/dom.js';
import { J } from '../nucleo/http.js';
import { fmtR } from '../nucleo/formato.js';

function _linha(r) {
  return `<dl class="pes-dl">${Object.entries(r).filter(([k]) => !k.startsWith('_')).map(([k, v]) =>
    `<dt>${esc(k.replace(/_/g, ' '))}</dt><dd>${v == null || v === '' ? '<span class="dim">—</span>'
      : (k === 'valor' && typeof v === 'number') ? `<span class="num">${esc(fmtR(v))}</span>`
      : k.startsWith('ug') && /^\d{6}$/.test(String(v)) ? `<a href="#" data-ug="${esc(String(v))}">${esc(String(v))}</a>`
      : esc(String(v))}</dd>`).join('')}</dl>`;
}

export async function abrirOB(numero, ug) {
  const alvo = $('drill-out') || $('view');
  if (!alvo || !numero) return;
  const velho = $('drill-box');
  if (velho) velho.remove();
  const fechar = `<button type="button" class="btn ghost" data-drill-fechar="1" style="float:right">Fechar</button>`;
  const tit = `OB ${esc(numero)}${ug ? ' · UG ' + esc(ug) : ''}`;
  alvo.insertAdjacentHTML('afterbegin', `<div id="drill-box" class="drill-box">${fechar}${sec(tit)}<div class="dim">Lendo o SIAFE e o espelho…</div></div>`);
  const box = $('drill-box');
  if (box && box.scrollIntoView) box.scrollIntoView({ block: 'start' });
  const d = await J('/api/ob/ficha?numero=' + encodeURIComponent(numero) + (ug ? '&ug=' + encodeURIComponent(ug) : ''), { tetoMs: 60000 });
  if (!box || !box.isConnected) return;
  let h = fechar + sec(tit);
  if (!d || d.ok === false) h += card(`<div class="warn">Ficha indisponível: ${esc((d && d.erro) || 'sem resposta')}</div>`);
  else {
    h += sec('SIAFE — fonte do pagamento', d.siafe.length);
    h += d.siafe.length ? d.siafe.map(r => card(`<div style="margin-bottom:6px">${r._e_pagamento
      ? '<span class="tag teal">PAGAMENTO (régua _ob_paga)</span>'
      : '<span class="tag amber">NÃO conta como pagamento (régua _ob_paga)</span>'}</div>${_linha(r)}`)).join('')
      : card('<div class="warn">INDISPONÍVEL — a coleta do SIAFE da casa não tem esta OB (≠ «não paga»).</div>');
    h += sec('Espelho TFE — só confronto', d.tfe.length);
    h += d.tfe.length ? d.tfe.map(r => card(_linha(r))).join('') : card('<div class="dim">O espelho não lista esta OB.</div>');
    h += `<div class="note">${esc(d.ressalva || '')}</div>`;
  }
  box.innerHTML = h;
}
