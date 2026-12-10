/* DETALHE DA LINHA (10/12/2026, dono: «tudo clicável… cada caso, aba, etc, no detalhe», «não é pra perder
 * informação nenhuma»). Tabela que resume um registro (Propagação, Motores, Conformidade…) marca a linha com
 * `detalheAttr(registro, título)`; o clique na linha abre, no topo da aba, o registro INTEIRO que veio do servidor —
 * todos os campos, todas as listas, nada cortado (o resumo da tabela continua como está). Delegação no ligador. */
import { $, esc, sec, card } from '../nucleo/dom.js';
import { _valor } from './pessoa.js';

const _REG = new Map();
let _seq = 0;

/** Atributos para o <tr>: guarda o registro e devolve ` data-det="n" class="det-linha"`. */
export function detalheAttr(registro, titulo) {
  _seq += 1;
  _REG.set(String(_seq), { registro, titulo });
  if (_REG.size > 20000) _REG.delete(_REG.keys().next().value);   // teto de memória: some o mais antigo
  return ` data-det="${_seq}" title="Clique para ver o registro completo"`;
}

export function abrirDetalhe(id) {
  const d = _REG.get(String(id));
  const alvo = $('drill-out') || $('view');
  if (!d || !alvo) return;
  const velho = $('drill-box');
  if (velho) velho.remove();
  alvo.insertAdjacentHTML('afterbegin', `<div id="drill-box" class="drill-box">
    <button type="button" class="btn ghost" data-drill-fechar="1" style="float:right">Fechar</button>
    ${sec(esc(d.titulo || 'Registro completo'))}${card(_valor(d.registro))}
    <div class="note">Registro completo como veio do servidor — nenhum campo omitido.</div></div>`);
  const box = $('drill-box');
  if (box && box.scrollIntoView) box.scrollIntoView({ block: 'start' });
}
