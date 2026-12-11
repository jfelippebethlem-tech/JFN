---
name: jfn-publicar
description: "Use ao commitar e publicar qualquer mudança no repo JFN (VM-1): commit fora do main, detect-changes, portão, ff e push por SHA. Também quando o commit levou arquivo alheio ou o push/portão falhou."
---
# Publicar no JFN (fluxo único)

Os nós (VM-2, it-campo) puxam do main LOCAL da VM-1; o portão empacota a árvore de trabalho. Por isso:

1. **Antes de editar:** GitNexus impact no símbolo (`node .gitnexus/run.cjs impact <simbolo> --repo .`); HIGH → avisar.
2. **Teste que reproduz primeiro**, no máximo 3 arquivos de teste por pytest na VM-1 (`tools/testar_na_vm2.sh` para mais).
   PG: `set -a; . ~/.config/jfn/pg_evidencias.env; set +a`.
3. **Commit fora do main, só os SEUS arquivos** (a ~/JFN tem data/ modificado por outros e o índice pode vir com
   arquivo alheio já preparado):
   ```bash
   git switch --detach -q && git add <meus> && git commit -q --file=<msg> -- <meus>
   git diff --stat HEAD~1 HEAD        # conferir: só os meus
   ```
   Levou alheio? `git reset --soft HEAD~1` e refazer com `-- <meus>`.
4. `node .gitnexus/run.cjs detect-changes --scope all --repo .`
5. `python -m tools.portao testar <base> <sha>` (≈2–6 min). Reprovou na catraca de excepts → exceção específica.
6. `git switch -q main && git merge -q --ff-only <sha>` — nunca commit no main, nunca editar durante a cadeia.
7. Push por SHA em comando SEPARADO, sem `timeout` e sem mensagem por stdin no mesmo comando:
   `git push origin "<sha>:refs/heads/main"`.
8. Mudou rota/servidor → `systemctl --user restart jfn` e MEDIR a rota depois. VM-2 e it-campo pegam no deploy
   (a cada 6 h, jobs `legado:deploy_vm2` / `legado:deploy_itcampo`).
   Deploy fora de hora: `fila.enfileirar(..., prioridade=15)` — sem prioridade o job fica em 100 e espera atrás da
   perícia por horas (11/12). Conferir por efeito: `git -C ~/JFN-worker log -1` no nó = SHA publicado.

Mensagem: semântica (`fix:`/`feat:`), o porquê com número medido, trailer Co-Authored-By + Claude-Session.
Cada commit dispara `graphify update` (carga sobe por ~20 min): espere antes de Chromium/DuckDB na VM-1.
