# Testes locais

Não use o perfil principal para os testes abaixo. Use o Python do Hermes, Node e um `TMPDIR` privado. Em um terminal descartável, a partir da raiz do projeto:

```bash
set -euo pipefail
project=$PWD
source_tree=$HOME/.hermes/hermes-agent
lab=$(mktemp -d "$TMPDIR/orch-check.XXXXXXXX")
mkdir -p "$lab/home/.hermes" "$lab/client"
git -C "$source_tree" archive a6a705983d77be85fa50121eb5f7768f4f6c321d apps/desktop apps/shared scripts package.json pnpm-lock.yaml pnpm-workspace.yaml | tar -x -C "$lab/client"
python -m pip install --target "$lab/testlibs" pytest==9.2.0
npm ci --prefix tests/ui --ignore-scripts
export HOME="$lab/home" TMPDIR="$lab" HERMES_HOME="$lab/home/.hermes" HERMES_RUNTIME_DIR="$lab/run" CI=1
export PYTHONPATH="$lab/testlibs:$project" PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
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

## Comandos por conversa

O teste `test_commands.py` exercita o handler registrado, com sessão vinculada e autoridade de teste. `test_rpc.py` verifica as recusas de `slash.exec` e `command.dispatch` para outra identidade e para clientes sem `session:control`. A fixture do compositor injeta o evento `plugin.hermes-orchestrator.changed` após gravar a preferência. A largura compacta não equivale ao aplicativo Mobile.

Para conferir a integração, use um gateway descartável com o plugin habilitado e duas conversas. Envie `/orch status`, `/orch astra high neon high` e `/orch hide` na primeira. Confira a resposta do comando, sem turno de modelo. A segunda deve continuar desligada e visível. Restaure com `/orch show`. Tente `/orch neon low astra high`: o comando deve exibir o uso e preservar a seleção. Confira `/orch off` e `/orch on` depois de reconectar. Teste o encaminhamento separadamente em cada cliente.

## Instalação e manutenção

Use um perfil de teste. Rode `python -m hermes_cli.main plugins validate "$project" --json`. Confira separadamente os avisos sobre APIs internas e seletores do compositor. Teste os dois links do README em instalações limpas: a raiz deve oferecer o agente e a interface; o subdiretório deve oferecer apenas a interface. Verifique que duas conversas novas iniciam com a orquestração desativada e que habilitar uma não afeta a outra.

Edite `desktop/plugin.js` e copie o resultado com `cp desktop/plugin.js ui/hermes-orchestrator/plugin.js` antes dos testes. O instalador Git precisa de uma entrada autônoma com o nome exato do plugin. `tests/test_public.py` exige que as duas entradas sejam idênticas. Nunca publique dados dos perfis de teste nem logs de sessões reais.
