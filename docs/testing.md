# Testes locais

Não use o perfil principal para os testes abaixo. Use o Python do Hermes, Node e um `TMPDIR` privado. Em um terminal descartável, a partir da raiz do projeto:

```bash
set -euo pipefail
project=$PWD
source_tree=${HERMES_SOURCE:?use um checkout limpo do Hermes compatível com o Python de teste}
core=$(git -C "$source_tree" rev-parse HEAD)
printf 'Hermes: %s\n' "$core"
lab=$(mktemp -d "$TMPDIR/orch-check.XXXXXXXX")
mkdir -p "$lab/home/test-profile" "$lab/client"
git -C "$source_tree" archive "$core" apps/desktop apps/shared scripts package.json pnpm-lock.yaml pnpm-workspace.yaml | tar -x -C "$lab/client"
python -c 'import pytest; print(pytest.__version__)'  # ambiente de teste do mesmo core
npm ci --prefix tests/ui --ignore-scripts
export HOME="$lab/home" TMPDIR="$lab" HERMES_HOME="$lab/home/test-profile" HERMES_RUNTIME_DIR="$lab/run" CI=1
export HERMES_DISABLE_LAZY_INSTALLS=1 PYTHONPATH="$project:$source_tree" PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
python -m pytest -p no:cacheprovider --tb=short -q tests
python tests/ui/prepare.py "$lab/client"
(cd "$lab/client" && pnpm --filter './apps/desktop...' install --frozen-lockfile --ignore-scripts --reporter=silent)
(cd "$lab/client/apps/desktop" && exec node_modules/.bin/vite --host 127.0.0.1 --port 60351 --strictPort) &
server=$!
trap 'kill "$server" 2>/dev/null || true' EXIT
for i in {1..60}; do
  if curl -fsS http://127.0.0.1:60351/orch.html -o /dev/null 2>/dev/null; then break; fi
  sleep 1
done
curl -fsS http://127.0.0.1:60351/orch.html -o /dev/null
: "${CHROMIUM_PATH:?exporte o caminho absoluto para o Chromium}"
export CHROMIUM_PATH
HO_NATIVE=60351 QA_DIR="$lab/reports" tests/ui/node_modules/.bin/playwright test --config tests/ui/playwright.config.cjs
```

Sem `HO_NATIVE` roda apenas o cenário leve, sem a cópia do Desktop. Os testes de interface exercitam os dois tamanhos de Chromium. O teste nativo usa `loadRuntimePlugin` e `ChatBar` do checkout. A ponte de teste chama o handler Python real de preferências, mas substitui a rede e a troca de modelo. A autoridade do gateway é exercitada separadamente em `test_rpc.py`. `test_native.py` cria o agente filho real com um provedor customizado de teste e substitui a inferência, com sockets bloqueados. Nenhuma dessas provas valida a assinatura, a comunicação com o modelo nem o uso de franquia.

`activity.spec.cjs` usa o ChatBar real com lotes e respostas RPC controlados. Verifica tarefas em fila e ativas, lote finalizado com o líder ainda ocupado, histórico nativo com a gaveta aberta, troca de conversa, detalhes sob demanda, cópia, confirmação de parada, resposta tardia, correlação dos dois IDs e reinício do cursor da sessão. Não usa um modelo externo. O teste de gateway exercita o processo Python à parte. Não interpretar as capturas de teste como resultados de uma revisão real.

## Comandos por conversa

O teste `test_commands.py` exercita o handler registrado, com sessão vinculada e autoridade de teste. `test_rpc.py` verifica as recusas de `slash.exec` e `command.dispatch` para outra identidade e para clientes sem `session:control`. A fixture do compositor injeta o evento `plugin.hermes-orchestrator.changed` após gravar a preferência. A largura compacta não equivale ao aplicativo Mobile.

Para conferir a integração, use um gateway descartável com o plugin habilitado e duas conversas. Envie `/orch status`, `/orch astra high neon high` e `/orch hide` na primeira. Confira a resposta do comando, sem turno de modelo. A segunda deve continuar desligada e visível. Restaure com `/orch show`. Tente `/orch neon low astra high`: o comando deve exibir o uso e preservar a seleção. Confira `/orch off` e `/orch on` depois de reconectar. Teste o encaminhamento separadamente em cada cliente.

## Supervisão e compatibilidade

Para reproduzir uma execução, use o commit informado no resumo do job `resolve` e as dependências desse checkout. Veja a [política de compatibilidade](compatibility.md). Não misture o core de uma versão com os testes da outra. Confira `/orch models` e escolha rotas existentes no perfil descartável: o atalho Astra só funciona quando configurado.

1. Em um gateway de teste, configure um provedor local de fixture com nome de exibição diferente do slug. Selecione o ID exato nos dois papéis. Faça o líder enviar três tarefas distintas com `/orch children 2` e bloqueie a resposta das duas primeiras. Confira que a terceira não iniciou e outra conversa ainda responde.
2. Aguarde duas respostas `running` com o mesmo ID. Desconecte o cliente, libere as tarefas e confira três execuções, ordem de entrada e uma única resposta final na conversa correta. Não habilite injeção de mensagens. Repita cancelando antes de liberar a fila. Teste também a recusa de uma ferramenta de escrita em lote nativo.
3. Em um projeto descartável, teste Neon em revisão e em edição. Confira os arquivos antes e depois e valide uma execução acima do prazo da ferramenta. Distinguir uma CLI de teste de uma tarefa com inferência real. Exercite também a falta de permissão, saída inválida e inatividade.
4. Abra preferências de 0.1.4 com a nova versão, confirme visibilidade e limite herdado, depois reverta e retorne. Uma rota sem representação antiga não pode ativar outro provedor. Um recibo incerto não deve relançar o trabalho.
5. **Multiple reviews:** `ci/gateway.py` uses seven local model fixtures, six slots, native reads and a reconnect. Check that each worker receives the shared goal without the other answers and that results follow team order. Inference is simulated.
6. **Multiple edits:** In the `targeted` scenario, send two distinct tasks to a subset in reverse order. Check the files written by Hermes, send feedback to just one executor, and verify the other file's contents and timestamp. `tests/test_dispatch.py` also checks retries, limits, route changes and mixed native/Neon calls.

### Multiple tool calls

Use the exact `executor` keys from `orch_status.executors`. The following examples assume the chat has `opus` and `neon` selected. Only the leader calls `orch_execute`; users can describe the work in chat.

| Input | Expected behavior |
| --- | --- |
| `{"goal":"Review the importer"}` | All selected executors review without editing. |
| `{"targets":["opus","neon"],"tasks":["Write tests in tests/import.py","Implement src/import.py"],"read_only":false}` | Pair each task with its target before dispatch. Only group independent work. |
| `{"targets":["neon"],"goal":"Fix the empty input case in src/import.py. Return an empty list.","read_only":false}` | A new assignment for Neon alone. Even one target returns a `results` array with route identity. |

For a running job, use only `job_id` to wait. A follow-up is a new goal with the relevant context, not a continuation of a child's private transcript. For a Neon review, supply one `required_files` group for Neon alone. A write without explicit targets, an unknown or repeated target, or mismatched task and target counts must fail before starting any worker.

## Regressões da 0.4.2

Em um gateway descartável, configure `tool_loop_guardrails.hard_stop_enabled: true` e `tool_loop_guardrails.hard_stop_after.same_tool_failure: 3`. Em paralelo com uma resposta normal, faça o outro executor pedir três leituras de arquivos inexistentes distintos. Repita com `delegation.max_iterations` em 3 e em 4 para provocar a parada na última chamada e antes do limite. Confira `ok=false`, `completed=2`, um sucesso e uma falha no resultado, em `/orch jobs` e no painel. Nenhum executor deve ser relançado.

## Regressões da 0.4.1

- Em `test_dispatch.py`, compare configuração ausente, leitura sem recuperação e última cópia válida. Com limite dois e três tarefas, a falha sem recuperação não cria recibo nem inicia executores. Após a recuperação, o mesmo pedido deve ser novo e começar com uma tarefa na fila.
- Durante a preparação, reduza o limite ou torne-o indisponível. O lote deve respeitar o menor teto observado ou ser recusado. Se a falha vier depois da admissão, confirme o mesmo ID na repetição, acompanhamento, cancelamento autorizado e continuidade da fila original. Zero nos limites de `orch_status` indica indisponibilidade para novas execuções, não uma alteração na preferência salva.

## Regressões da 0.4.0

- Em `test_fresh_review_per_admission`, mudar o arquivo de `v1` para `v2` e manter o objetivo. Outra admissão recebe `v2`; consultar o primeiro ID recupera `v1`. Uma tentativa duplicada com outro título não dispara o executor.
- `test_admission.py` disputa o mesmo recibo com dois supervisores e confere a consulta SQL da 0.3.0 após duas admissões. O processo antigo encontra o último ID. Não use dois gateways no mesmo perfil real.
- O teste de RPC usa a autoridade do Hermes e inclui os clientes sem controle de sessão. A preferência é do perfil. A listagem de históricos é da conversa. Compare a resposta com e sem `history: true` para manter clientes antigos compatíveis.
- Compare as contagens em `orch_execute`, `orch_status`, `/orch jobs` e `activity`. Mantenha o limite de seis segundos no gateway: o tempo gasto em validação e admissão já consome a janela da ferramenta. Não limite a duração do executor para fazer o teste passar.

## Regressões de revisão e controle

- Crie arquivos de teste com valores aleatórios diferentes. Peça ao líder um único lote de revisões Neon somente leitura, uma por arquivo, e uma consulta adicional a um arquivo opcional ausente. Não dê o gabarito ao líder. Observe as chamadas sem recusar, reescrever ou completar solicitações no lugar dele. Verifique `required_files`, um único `job_id`, ordem dos resultados, limite de filhos, avisos e a íntegra dos arquivos antes e depois.
- Separe sucesso com aviso de resposta candidata: retire a declaração dos alvos e verifique `review_required`. Uma falha explícita no alvo, uma escrita malsucedida, recusa ou troca de rota não pode produzir conteúdo aproveitável. Não salve eventos privados como fixtures.
- Altere o esforço do líder após uma execução. A ferramenta deve recusar o cancelamento até a reconciliação e não devolver a resposta ao cancelar. Verifique também que uma rota Qwen antiga não troca o modelo da conversa antes da seleção explícita.

## Instalação e manutenção

Use um perfil de teste. Rode `python -m hermes_cli.main plugins validate "$project" --json`. Confira separadamente os avisos sobre APIs internas e seletores do compositor. Teste os dois links do README em instalações limpas: a raiz deve oferecer o agente e a interface; o subdiretório deve oferecer apenas a interface. Verifique que duas conversas novas iniciam com a orquestração desativada e que habilitar uma não afeta a outra.

Edite `desktop/plugin.js` e copie o resultado com `cp desktop/plugin.js ui/hermes-orchestrator/plugin.js` antes dos testes. O instalador Git precisa de uma entrada autônoma com o nome exato do plugin. `tests/test_public.py` exige que as duas entradas sejam idênticas. Nunca publique dados dos perfis de teste nem logs de sessões reais.