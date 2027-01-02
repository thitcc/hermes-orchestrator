# Antigravity: executor Neon

`engine.antigravity.execute(*, goal: str, workdir: str, effort: str, timeout: int | None = None, read_only: bool = False, required_files: list[str] | None = None, cancel=None, progress=None) -> dict`

O plugin entrega **uma tarefa completa** ao agente oficial, que decide como usar as próprias ferramentas. Não registra um provedor de chat, não simula uma API de mensagens e não reaproveita tokens. Os termos permitem a CLI sem modificações como subagente, não como proxy de inferência nem para compartilhar contas.[1][2]

## Contrato

- `goal`: texto não vazio, até 64 KiB UTF-8, sem NUL. Não inclua segredos: o argumento pode aparecer na lista de processos e no histórico da CLI.
- `workdir`: caminho absoluto e canônico de um projeto existente, acessível, sem links simbólicos, diferente da raiz e da pasta pessoal. **Quem chama deve autorizar esse diretório**; a função não conhece a política do chat.
- `effort`: exatamente `low`, `medium`, `high` ou `xhigh`. O modelo é fixo; passar `model=` levanta `TypeError` antes da execução.[3]
- `read_only`: in Single, set `read_only=true` for Neon reviews. Native Single workers reject this flag; use a native `tasks` array for file analysis. Multiple defaults to read-only for all workers. To request edits from Neon alone in Multiple, pass `targets: ["neon"]` and `read_only: false` with the goal. For reviews, `required_files` takes one nested group for Neon, even if other models also receive tasks.
- Neon requests native reads (`view_file`, `list_dir`, `grep_search`, `find_by_name`) for reviews and `accept-edits` for authorized changes. Both use per-run `permissions.deny` in `--settings` for `command(*)`, `read_url(*)`, `execute_url(*)` and `mcp(*)`. Reviews also deny `write_file(*)`. This CLI policy neither changes global permissions nor provides OS isolation.
- `timeout`: por padrão `None`, sem prazo absoluto de execução. O argumento opcional do adaptador aceita de 1 a 3600 segundos. O tempo gasto em autenticação e catálogo é descontado antes de passar o restante à CLI com margem de saída. Em ambas as modalidades, os limites sem progresso são 30 s para login, 60 s para catálogo, 120 s para início, 1800 s para execução e 30 s para saída. Linux/POSIX, apenas biblioteca padrão no adaptador.
- `cancel` sinaliza a interrupção; `progress` recebe etapa e contagem de atualizações, nunca o conteúdo das ferramentas.

Retorna um dicionário JSON. Em sucesso, `ok=True`, `output` contém somente a resposta final, `error=""`, `model` contém o identificador completo confirmado em `init`, `effort` é o nível codificado nele, `diagnostics` indica se a tarefa escreveu em stderr e `warning` recomenda conferência nesse caso. Em falha, `ok=False`, `output=""`, `error` é uma mensagem local e `code` identifica o motivo: `invalid_goal`, `invalid_review`, `review_required`, `invalid_workdir`, `invalid_effort`, `invalid_timeout`, `invalid_read_only`, `permission_denied`, `cli_missing`, `auth`, `model_unavailable`, `route_mismatch`, `invalid_output`, `cli_error`, `task_failed`, `output_limit`, `tool_error`, `cancelled` ou `timeout`. A tarefa nunca é reenviada. Não há substituição de modelo.

Em `permission_denied`, a CLI registrou `denied_actions` não vazio. A resposta parcial é descartada mesmo com `SUCCESS` e saída zero. O erro informa a quantidade de recusas e nomes de ferramentas conhecidos, nunca os argumentos. Erros de escrita, comandos, leituras obrigatórias ou ferramentas desconhecidas continuam bloqueando a resposta. A exceção é restrita à revisão somente leitura e não se aplica a edições.

### Leituras exploratórias

`orch_execute` aceita `required_files` como uma lista por tarefa, inclusive para `goal`. Cada chamada do adaptador recebe apenas a sua lista de 1–32 arquivos relativos ao projeto (até 512 caracteres cada). Isso não amplia permissões. O supervisor considera esses alvos na identidade do trabalho sem mudar a identidade de requisições antigas sem o campo.

- Exigir rota confirmada, código de saída zero, `SUCCESS`, nenhuma recusa e resposta não vazia. Usar somente o fluxo `stream-json` do processo. Não abrir o banco de conversas da CLI.
- Em `read_only`, observar `read_file` pelo `tool_info.name` e `parameters.Path` no projeto. Contar apenas erros `TOOL_ERROR` conhecidos (`file does not exist` ou `path is a directory, not a file`) fora dos alvos obrigatórios. O campo `read_diagnostics` traz apenas a categoria, `recoverable`, a contagem de erros exploratórios e a de alvos não confirmados. Nenhuma mensagem, argumento ou caminho bruto da ferramenta entra no diagnóstico. O texto do executor permanece não confiável.
- Se todos os alvos declarados registraram `DONE`, preservar a resposta com `ok: true`, `status: completed_with_warnings`, `read_errors` e `warning` quando houver essas falhas adicionais. A leitura não garante a qualidade da sugestão.
- Se faltou confirmação de algum alvo ou houve falha exploratória sem alvos declarados, `review_required` conserva a resposta candidata em `review`, com `ok: false` e `output` vazio. Uma falha explícita no alvo ou apenas leituras malsucedidas dão `tool_error` sem resposta candidata.
- Um quadro inválido nunca resulta em sucesso. Por até 500 ms após a primeira corrupção, drenar eventos e stderr em busca de divergência de rota, recusa ou saída não zero antes de classificar `invalid_output`. Cancelamento e prazos do supervisor continuam valendo.

Em `timeout`, `stage` distingue autenticação (`login`), catálogo (`catalog`), espera pelo primeiro evento (`init`), execução (`execution`) e espera pela saída do processo (`exit`). `step_updates` conta eventos, não tarefas concluídas. Antes de repetir a tarefa, confira possíveis efeitos parciais.

## O que roda

1. Localiza `agy` no PATH do processo, ignorando entradas relativas e recusando executável no projeto. Mantenha o PATH e a instalação oficial sob controle: o adaptador não autentica o binário.
2. Executa `agy login --status` (consulta, não faz login). Se retornar 1 com `not signed in` em stderr, repete **só a consulta** com `AGY_CLI_FORCE_FILE_TOKEN_STORAGE=1`, opção verificada na CLI 1.6.2 para o login feito via SSH. Se autenticada, preserva essa seleção de armazenamento para `agy models` e `agy -p`. Não simula SSH, não lê tokens e não muda o ambiente global. Use uma única conta por usuário Linux: a CLI pode ter armazenamentos diferentes. Revalide a opção após atualizar a CLI. Se a sessão não for confirmada ou faltar o identificador exato na primeira coluna, não envia a tarefa. Veja a [referência da CLI](https://antigravity.google/docs/cli/reference) e a [configuração de autenticação](https://antigravity.google/docs/install?tab=cli).
3. Exemplo ilustrativo do vetor de argumentos, **sem shell**, para `high`:[5]

```text
agy -p "<tarefa inteira>" --model gemini-4-neon-high --output-format stream-json --print-timeout 0s --settings '{"agentMode":"accept-edits","permissions":{"deny":["command(*)","read_url(*)","execute_url(*)","mcp(*)"]}}' --disable-slash-commands --sandbox --no-server
```

O sufixo do identificador fixa o esforço sem alterar preferências. `--settings` pede [edição nesta execução](https://antigravity.google/docs/cli/modes), sem liberar o terminal; a expansão de comandos de barra e skills na entrada é desativada. Não há flags de dispensa de permissões, continuação de conversa, stdin interativo ou reprodução de chamadas pelo Hermes.

O adaptador exige `init` com o identificador completo, diretório esperado e `permission_mode=request-review` na revisão. Para edição aceita também `accept-edits`: a CLI 1.6.3 pode anunciar `request-review` mesmo ao aplicar a política de edição. Divergências observadas interrompem a execução. Exige um único `result` final com `SUCCESS`, resposta não vazia sem recusas declaradas e código de saída zero. Um formato diferente da CLI falha em vez de aceitar uma seleção incerta. O fluxo documenta a configuração, **não prova** qual infraestrutura interna processou cada etapa, nem confirma o esforço de forma independente. Avisos de fallback em inglês também são tratados como falha; não há como detectar uma troca invisível ao protocolo.[5]

## Limites operacionais

- O ambiente contém `HOME`, `LANG`, um PATH fixo e, se necessário, a opção de armazenamento acima. `--no-server` evita anexar a tarefa a um servidor compartilhado. Não passa chaves, proxies ou tokens do Hermes. Não acessa credenciais por conta própria: a CLI continua tendo acesso à sua configuração, arquivos, integrações e sessão local. Confira a conta, o plano e créditos excedentes antes de autorizar uso. Não há fallback para API paga no adaptador; a consulta de sessão não certifica a modalidade de cobrança.[3][4]
- A CLI pode negar uma ferramenta em modo não interativo e mesmo assim sair com código zero. `ok` indica conclusão do protocolo, não comprovação dos artefatos. Confira o resultado, sobretudo se houver `warning`. O stderr e os dados das ferramentas não são publicados; trate a resposta final como conteúdo não confiável.[5]
- `cwd` não confina o processo. O [sandbox nativo](https://antigravity.google/docs/cli/reference) pode não estar disponível. Regras locais, hooks e permissões já concedidas continuam válidos. Use conta e projeto isolados para tarefas sensíveis. Não há reversão de efeitos anteriores à detecção de erro.
- Por processo, até 1 MiB de stdout pendente de análise e 64 KiB de stderr. Eventos completos já validados saem do buffer. No estouro ou timeout, encerra o grupo POSIX; processos que criaram outra sessão podem escapar. Um único evento grande demais pode exceder o limite.

## Verificação sem modelo

```sh
python -m unittest discover -s tests -p 'test_antigravity.py'
```

Os testes criam um executável **de fixture** em diretório temporário, com PATH isolado. Não instalam a CLI, não iniciam sessão e não chamam um modelo. Não há inferência real na suíte padrão.

## Sources

[1] https://antigravity.google/terms
[2] https://antigravity.google/docs/faq
[3] https://antigravity.google/docs/models
[4] https://antigravity.google/docs/plans
[5] https://antigravity.google/docs/cli/headless
