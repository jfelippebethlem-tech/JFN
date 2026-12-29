# Linha final da rodada no stdout (o log que a esteira confere): os roteiros escrevem as etapas num log próprio e saíam
# com rc 0 mesmo com etapa quebrada. 124 = teto de tempo da fatia (o que foi gravado fica); outro rc ≠ 0 = falha.
# Uso, depois de definir LOG: resumo_etapas NOME "$LOG"
resumo_etapas(){
  _RE_NOME=$1; _RE_LOG=$2; _RE_INI=$(( $(cat "$2" 2>/dev/null | wc -l) + 1 ))
  exec 3>&1
  trap _resumo_etapas EXIT
}
_resumo_etapas(){
  local t; t=$(tail -n +"$_RE_INI" "$_RE_LOG" 2>/dev/null | grep -a '^\[.* rc=[0-9]')
  local ok teto ruins
  ok=$(grep -ac ' rc=0\b' <<<"$t"); teto=$(grep -ac ' rc=124\b' <<<"$t")
  ruins=$(grep -a ' rc=[0-9]' <<<"$t" | grep -av ' rc=\(0\|124\)\b' | wc -l)
  echo "$_RE_NOME: fim — $ok etapa(s) ok, $teto no teto de tempo, $ruins com falha" >&3
}
