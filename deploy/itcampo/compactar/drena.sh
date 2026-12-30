p=$(pgrep -f "python -m compliance_agent.fluxo supervis" | head -1); [ -z "$p" ] && { echo "supervisor não achado:"; ps -eo pid,args | grep "[c]ompliance_agent.fluxo" | cut -c1-120 | head -5; }
[ -n "$p" ] && { kill -TERM $p; for i in $(seq 1 36); do kill -0 $p 2>/dev/null || break; sleep 10; done; kill -0 $p 2>/dev/null && echo "ainda vivo após 6 min" || echo "supervisor saiu"; }
sync; echo sync ok
