/* FICHA DE PESSOA (10/12/2026, pedido do dono: «tudo clicável… no detalhe», «não é pra perder informação
 * nenhuma»). Clicar no nome de uma pessoa (`<a data-pessoa="NOME">`) abre, no topo da aba, tudo o que as abas
 * de pessoa sabem dela — Poder, Sócio na folha, Sócio oculto, Agente público — via `/api/pessoa/ficha`, que lê
 * os MESMOS caches dessas abas e devolve cada registro INTEIRO.
 *
 * IDENTIDADE (LGPD + zero margem de erro): as fontes se juntam pelo NOME. Por isso a ficha agrupa pelo CPF
 * MASCARADO de cada fonte — CPF diferente é OUTRA PESSOA e fica em bloco próprio; registro de fonte que não
 * publica CPF fica à parte, com o selo da própria fonte. Nada é escondido: o bloco separado diz por que está
 * separado. Fonte que falhou aparece como INDISPONÍVEL (≠ «sem registro»). */
import { $, card, esc, sec } from '../nucleo/dom.js';
import { J } from '../nucleo/http.js';
import { fmtN, fmtR } from '../nucleo/formato.js';

const _ROT = k => esc(String(k).replace(/_/g, ' '));
const _COR = s => /^VERIFICADO$/i.test(s) ? 'teal' : /PROVAVEL|PROVÁVEL/i.test(s) ? 'amber'
  : /HOMONIMO|HOMÔNIMO/i.test(s) ? 'rose' : 'accent';

/** Valor qualquer → HTML, sem cortar nada (lista longa fica, só recolhida quando passa de 12). */
export function _valor(v, fundo = 0, chave = '') {
  if (v == null || v === '') return '<span class="dim">—</span>';
  if (Array.isArray(v)) {
    if (!v.length) return '<span class="dim">nenhum</span>';
    const itens = v.map(x => `<li>${_valor(x, fundo + 1, chave)}</li>`).join('');
    const lista = `<ul class="pes-lista">${itens}</ul>`;
    return v.length > 12 ? `<details><summary>${fmtN(v.length)} itens</summary>${lista}</details>` : lista;
  }
  if (typeof v === 'object') {
    return `<dl class="pes-dl${fundo ? ' pes-dl-sub' : ''}">${Object.entries(v).map(([k, x]) =>
      `<dt>${_ROT(k)}</dt><dd>${_valor(x, fundo + 1, k)}</dd>`).join('')}</dl>`;
  }
  if (typeof v === 'number') {
    /* ano, UG, código: número cru; dinheiro (total/valor/ob): R$ com duas casas — o resto, milhar. */
    if (/^(ano|ug|codigo|cod_|matricula|cpf|cnpj)/i.test(chave)) return `<span class="num">${esc(String(v))}</span>`;
    if (/total|valor|^ob_|pago|recebid/i.test(chave)) return `<span class="num">${esc(fmtR(v))}</span>`;
    return `<span class="num">${esc(v.toLocaleString('pt-BR'))}</span>`;
  }
  return esc(String(v));
}

function _registro(r) {
  return card(`<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
      <b>${esc(r.rotulo)}</b>${r.selo ? `<span class="tag ${_COR(r.selo)}">${esc(r.selo)}</span>` : ''}
      ${r.cpf_mascarado ? `<span class="num dim">CPF ${esc(r.cpf_mascarado)}</span>` : ''}</div>
    ${r.motivo ? `<div class="dim" style="font-size:12.5px;margin-top:4px">${esc(r.motivo)}</div>` : ''}
    <div style="margin-top:8px">${_valor(r.item)}</div>`);
}

function _grupos(d) {
  const por = new Map();
  for (const r of d.registros) {
    const k = r.cpf_mascarado || '';
    if (!por.has(k)) por.set(k, []);
    por.get(k).push(r);
  }
  const cpfs = d.cpfs || [];
  let h = '';
  cpfs.forEach((c, i) => {
    const t = cpfs.length > 1 ? `Pessoa ${i + 1} — CPF ${c}` : `Mesma pessoa pelo CPF ${c}`;
    h += sec(t, por.get(c).length) + por.get(c).map(_registro).join('');
  });
  const sem = por.get('') || [];
  if (sem.length) {
    h += sec(cpfs.length ? 'Mesmo nome, fonte sem CPF para conferir' : 'Registros (a fonte não publica CPF)', sem.length)
      + `<div class="dim" style="font-size:12.5px;margin-bottom:6px">${cpfs.length
        ? 'Não dá para afirmar que é a mesma pessoa dos blocos acima: estas fontes não trazem CPF. Vale o selo de cada uma.'
        : 'Vale o selo de identidade de cada fonte.'}</div>`
      + sem.map(_registro).join('');
  }
  return h;
}

export async function abrirPessoa(nome) {
  const alvo = $('drill-out') || $('view');
  if (!alvo || !nome) return;
  const velho = $('drill-box');
  if (velho) velho.remove();
  alvo.insertAdjacentHTML('afterbegin', `<div id="drill-box" class="drill-box">
    <button type="button" class="btn ghost" data-drill-fechar="1" style="float:right">Fechar</button>
    ${sec('Ficha de pessoa — ' + esc(nome))}<div class="dim">Juntando as fontes…</div></div>`);
  const box = $('drill-box');
  if (box && box.scrollIntoView) box.scrollIntoView({ block: 'start' });
  const d = await J('/api/pessoa/ficha?nome=' + encodeURIComponent(nome), { tetoMs: 120000 });
  if (!box || !box.isConnected) return;
  let h = `<button type="button" class="btn ghost" data-drill-fechar="1" style="float:right">Fechar</button>`
    + sec('Ficha de pessoa — ' + esc(nome), d && d.registros ? d.registros.length : null);
  if (!d || d.ok === false) {
    h += card(`<div class="warn">Ficha indisponível: ${esc((d && d.erro) || 'sem resposta')}</div>`);
  } else {
    const fontes = (d.fontes || []).map(f => f.estado === 'OK'
      ? `${esc(f.fonte.replace(/_/g, ' '))}: ${fmtN(f.n)}`
      : `<b style="color:var(--amber)">${esc(f.fonte.replace(/_/g, ' '))}: INDISPONÍVEL</b> <span class="dim">(${esc(f.erro || '')})</span>`).join(' · ');
    h += `<div class="dim" style="font-size:12.5px;margin-bottom:8px">Fontes consultadas — ${fontes}</div>`;
    h += d.registros.length ? _grupos(d) : card('<div class="dim">Nenhuma fonte de pessoa traz este nome.</div>');
    h += `<div class="note">${esc(d.ressalva || '')}</div>`;
  }
  box.innerHTML = h;
}

/** `<a data-pessoa>` para um nome — o embrulho que as abas usam no nome da pessoa. */
export const pessoaLink = (nome, texto) => nome
  ? `<a href="#" class="pes-link" data-pessoa="${esc(nome)}" title="Abrir a ficha desta pessoa">${esc(texto || nome)}</a>`
  : esc(texto || '');
