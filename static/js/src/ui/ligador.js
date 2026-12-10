/* LIGADOR — todo processo e todo CNPJ citados no painel levam à ficha (9/12/2026, pedido do dono: «queremos
 * tudo clicável para sabermos as informações todas de cada caso, aba, etc, no detalhe»).
 *
 * O PROBLEMA MEDIDO (tools/painel_auditoria_cliques, 9/12): na aba Casos, 233 números de processo SEI e 65
 * CNPJs apareciam como texto solto — o leitor via o número e não tinha caminho para a ficha. As fichas já
 * existiam (Acervo: processo com documentos, OBs do SIAFE, contratos, achados, perícias; dossiê do CNPJ);
 * faltava a ponte.
 *
 * POR QUE AQUI, e não aba a aba: são ~90 renders. Reescrever cada um seria caro e cada aba nova esqueceria.
 * Esta passada reconhece a entidade pelo FORMATO no texto já pintado e a embrulha num <a> com o contrato de
 * delegação do Acervo (`data-acervo="buscar"|"dossie"`, ligarAcervo) — nenhum global novo, nenhum handler
 * por elemento. Texto que já está dentro de algo clicável (a, button, [data-*] de ação, input) fica intacto.
 *
 * Observador com debounce, como movimento.js/toque.js (o observador SÍNCRONO em #view já derrubou a montagem
 * uma vez — ver marcarValores em entrada.js). As próprias trocas não reentram: o texto embrulhado passa a
 * estar dentro de <a> e o filtro o rejeita.
 */
import { $ } from '../nucleo/dom.js';
import { abrirPessoa } from './pessoa.js';
import { abrirRaiz, abrirUG } from './ug.js';
import { abrirOB } from './ob.js';
import { abrirDetalhe } from './detalhe.js';

const RX = new RegExp([
  String.raw`(?<cnpj>\b\d{2}\.\d{3}\.\d{3}\/\d{4}-\d{2}\b)`,
  String.raw`(?<sei>\b(?:SEI[- ]?)?\d{6}\/\d{6}\/\d{4}\b)`,
  String.raw`(?<pcrj>\b[A-Z]{2,6}-PRO-\d{4}\/\d{3,6}\b)`,
  String.raw`\bUG[ :]?(?<ug>\d{6})\b`,
  String.raw`\b(?<ob>20\d{2}OB\d{3,6})\b`,   // 10/12: nº de OB → ficha da OB (ui/ob.js)   // 10/12: «UG 133100» → ficha da UG (ui/ug.js)
].join('|'), 'g');

const FORA = 'a,button,input,textarea,select,option,script,style,svg,code,pre,nav,header,[contenteditable],'
  + '[data-acervo],[data-drill],[data-ir],[data-cs-abrir],[data-cs-cnpj],[onclick],.lig-auto';

function _ancora(m) {
  const a = document.createElement('a');
  a.href = '#';
  a.className = 'lig-auto';
  const g = m.groups;
  if (g.ob) {
    a.dataset.ob = g.ob;
    a.title = 'Abrir a ficha da Ordem Bancária';
  } else if (g.ug) {
    a.dataset.ug = g.ug;
    a.title = 'Abrir a ficha da UG';
  } else if (g.cnpj) {
    a.dataset.acervo = 'dossie';
    a.dataset.cnpj = g.cnpj;
    a.title = 'Abrir o dossiê da empresa';
  } else {
    const n = (g.sei || g.pcrj).replace(/^SEI[- ]?/, '');
    a.dataset.acervo = 'buscar';
    a.dataset.q = g.sei ? 'SEI-' + n : n;
    a.title = 'Abrir a ficha do processo no Acervo';
  }
  a.textContent = m[0];
  return a;
}

/** Embrulha as entidades soltas dentro de `raiz`. Devolve quantas ligou (a sonda/teste lê). */
export function ligar(raiz) {
  if (!raiz) return 0;
  const alvos = [];
  const w = document.createTreeWalker(raiz, NodeFilter.SHOW_TEXT, {
    acceptNode(n) {
      const t = n.nodeValue;
      if (!t || t.length < 9 || !/\d{4}/.test(t)) return NodeFilter.FILTER_REJECT;   // 9 = «UG 133100»
      const p = n.parentElement;
      if (!p || p.closest(FORA)) return NodeFilter.FILTER_REJECT;
      RX.lastIndex = 0;
      return RX.test(t) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
    },
  });
  for (let n = w.nextNode(); n; n = w.nextNode()) alvos.push(n);
  let feitos = 0;
  for (const n of alvos) {
    const t = n.nodeValue, frag = document.createDocumentFragment();
    let i = 0;
    RX.lastIndex = 0;
    for (const m of t.matchAll(RX)) {
      if (m.index > i) frag.append(t.slice(i, m.index));
      frag.append(_ancora(m));
      i = m.index + m[0].length;
      feitos++;
    }
    if (i < t.length) frag.append(t.slice(i));
    n.replaceWith(frag);
  }
  _linhas(raiz);
  return feitos;
}

/* A LINHA INTEIRA (9/12/2026, auditoria: 3.009 linhas de tabela sem caminho): linha que cita processo ou CNPJ
   ligado fica clicável inteira — o clique fora de link/botão abre a 1ª entidade dela, processo antes de CNPJ
   (o processo leva à ficha que já lista o fornecedor). Só marca; quem age é o ouvinte único abaixo. */
function _linhas(raiz) {
  raiz.querySelectorAll('tbody tr:not(.lig-linha)').forEach(tr => {
    if (tr.querySelector('a.lig-auto[data-acervo="buscar"], a.lig-auto[data-acervo="dossie"]')) tr.classList.add('lig-linha');
  });
}

function _alvoDaLinha(tr) {
  return tr.querySelector('a.lig-auto[data-acervo="buscar"]') || tr.querySelector('a.lig-auto[data-acervo="dossie"]');
}

export function ligadorBoot() {
  const v = $('view');
  if (!v) return;
  let passe = 0;
  new MutationObserver(() => { clearTimeout(passe); passe = setTimeout(() => ligar(v), 120); })
    .observe(v, { childList: true, subtree: true });
  ligar(v);
  v.addEventListener('click', ev => {
    const pes = ev.target.closest && ev.target.closest('[data-pessoa]');
    if (pes) { ev.preventDefault(); abrirPessoa(pes.dataset.pessoa); return; }
    const ugA = ev.target.closest && ev.target.closest('a[data-ug]');
    if (ugA) { ev.preventDefault(); abrirUG(ugA.dataset.ug); return; }
    const rzA = ev.target.closest && ev.target.closest('a[data-raiz]');
    if (rzA) { ev.preventDefault(); abrirRaiz(rzA.dataset.raiz, rzA.dataset.nome || ''); return; }
    const obA = ev.target.closest && ev.target.closest('a[data-ob]');
    if (obA) { ev.preventDefault(); abrirOB(obA.dataset.ob, obA.dataset.obUg || ''); return; }
    const det = ev.target.closest && ev.target.closest('[data-det]');
    if (det && !ev.target.closest('a,button,input,select,textarea,summary,label')
        && !(window.getSelection && String(window.getSelection()).length)) {
      ev.preventDefault(); abrirDetalhe(det.dataset.det); return;
    }
    const tr = ev.target.closest && ev.target.closest('tr.lig-linha');
    if (!tr || ev.target.closest('a,button,input,select,textarea,summary,label')) return;
    if (window.getSelection && String(window.getSelection()).length) return;   // selecionando texto: não navega
    const a = _alvoDaLinha(tr);
    if (a) { ev.preventDefault(); a.click(); }
  });
}
