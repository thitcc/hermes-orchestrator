---
version: alpha
name: Hermes Orchestrator
description: Um controle por conversa no Hermes Desktop. Amostras da referência Ayu, não cores fixas no plugin.
colors:
  primary: "#BFBDB6"
  secondary: "#AFADA7"
  accent: "#C4C2FF"
  surface: "#1A1C1F"
  tint: "#28283A"
typography:
  label:
    fontFamily: Mona Sans
    fontSize: 12px
    fontWeight: 625
  body:
    fontFamily: Mona Sans
    fontSize: 13px
    fontWeight: 400
rounded:
  button: 9px
  menu: 15px
  pill: 30px
  field: 8px
  segment: 7px
spacing:
  small: 6px
  medium: 10px
  large: 12px
  icon: 16px
  executor: 38px
  effort: 76px
components:
  executor-row:
    height: "{spacing.executor}"
    typography: "{typography.body}"
    textColor: "{colors.primary}"
    rounded: "{rounded.field}"
  executor-effort:
    width: "{spacing.effort}"
    textColor: "{colors.secondary}"
    typography: "{typography.label}"
  execution-mode:
    rounded: "{rounded.button}"
    textColor: "{colors.accent}"
    backgroundColor: "{colors.tint}"
    height: 28px
  trigger-icon:
    size: "{spacing.icon}"
    textColor: "{colors.secondary}"
  trigger-icon-active:
    size: "{spacing.icon}"
    textColor: "{colors.accent}"
  taskbar-option:
    rounded: "{rounded.segment}"
    textColor: "{colors.secondary}"
    height: 28px
  taskbar-option-selected:
    rounded: "{rounded.segment}"
    backgroundColor: "{colors.tint}"
    textColor: "{colors.accent}"
    typography: "{typography.label}"
  taskbar-option-touch:
    rounded: "{rounded.segment}"
    height: 44px
  exception-filter:
    backgroundColor: "{colors.tint}"
    textColor: "{colors.accent}"
    typography: "{typography.label}"
    rounded: "{rounded.field}"
  confirmation-touch:
    height: 44px
    typography: "{typography.label}"
    rounded: "{rounded.field}"
  retention-note:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.secondary}"
    typography: "{typography.body}"
  batch-summary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.accent}"
    typography: "{typography.label}"
    height: 32px
  task-detail:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.secondary}"
    typography: "{typography.body}"
    padding: "{spacing.small}"
  catalog-field:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.primary}"
    rounded: "{rounded.field}"
    height: 36px
  catalog-touch:
    height: 44px
    rounded: "{rounded.field}"
  inactive:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.secondary}"
    rounded: "{rounded.button}"
  floating:
    backgroundColor: "{colors.tint}"
    textColor: "{colors.accent}"
    rounded: "{rounded.pill}"
    typography: "{typography.label}"
  settings:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.primary}"
    rounded: "{rounded.menu}"
    typography: "{typography.body}"
    padding: "{spacing.medium}"
---

## Overview

A rodada 4 definiu o controle por conversa. A rodada 5 acrescentou o acompanhamento na barra e o seletor por papel. A rodada 6 mantém essa estrutura e acrescenta resultados, parada do lote e retenção pessoal. O modo desligado é o inicial. A tela de demonstração mostra uma dupla já ativa; não transportar o estado de demonstração para uma conversa real.

## Colors

O Desktop fornece `--ui-bg-elevated`, `--ui-text-primary`, `--ui-text-secondary`, `--ui-stroke-secondary` e `--ui-accent`. O realce deriva do tema. O estado desligado não tem preenchimento próprio.

## Typography

Herdar a família do Hermes. Texto do resumo a 12 px, menu a 13 px e título a 14 px. Em `Multiple`, usar 13 px para o modelo, 11,5 px para o provedor e 12 px para o esforço.

## Layout

Controle fixo de 30 px antes do seletor de modelo, sem unificar modelo e esforço. Reservar 36 px somente quando fixo. Menu máximo de 365 px, com margem na janela. No toque, seletores e botão flutuante têm pelo menos 44 px de altura.

O painel `Orchestration` ocupa `composer.top`, dentro da moldura do compositor, abaixo da gaveta nativa e antes do texto. Não cobrir a mensagem nem alterar `Tasks` e `Subagents`. A lista rola de forma independente até 360 px ou 43% da altura visível. Em colunas de até 610 px, quebrar a linha de atividade abaixo do título e limitar a lista a 350 px ou 41% da altura. Reservar alvos de 44 px no toque.

## Elevation & Depth

O menu e o indicador móvel são popovers nativos para evitar recorte pelo compositor. Sombra discreta derivada do fundo do tema.

## Shapes

Traço SVG de rota. Cantos de 9 px na barra e 15 px no menu. Indicador móvel circular ou em cápsula.

## Motion

Arraste direto, sem inércia, após 4 px. Guardar proporções por conversa. Cancelar não grava. Setas ajustam a posição, Shift amplia o passo e Home restaura. Escape fecha e devolve o foco.

## Components

Um único botão nos quatro estados: desligado, fixo destacado, flutuante compacto, flutuante com nomes e esforços. O flutuante oferece o resumo e a opção de restaurar a posição salva. O seletor nativo do Hermes permanece separado.

**Bird** começa desligado. O interruptor mostra uma prévia do Fold ao lado do nome, antes de `Personal settings`. Quando ligado, troca apenas o desenho do botão pelo pássaro de papel. Ambos os ícones medem 16 × 16 px e herdam a cor do botão (`currentColor`). Preservar o nome acessível, o realce e a área de toque. A escolha vale para todas as conversas neste Desktop, mesmo com a orquestração desligada. Se o armazenamento local recusar a gravação, manter o ícone anterior e avisar no menu.

Manter provedor, modelo e esforço visíveis para cada papel. Agrupar o catálogo por origem, sem confundir assinatura com API. Mostrar o ID do modelo e reservar 90 px para o esforço (80 px no toque), com 6 px entre os campos. Preservar a seleção indisponível com aviso, sem substituí-la. Neon é exclusivo de execução e oferece XHigh. Nos demais, seguir os níveis disponíveis ou Default quando não houver ajuste. High é a sugestão inicial.

**Maximum parallel executors** combina o indicador `Hermes default` e um contador entre − e +. Mostrar o teto atual quando herdado, nunca um valor fixo. Oferecer números positivos até esse teto e manter a opção de voltar a herdar. Estados de referência: Desktop com Astra High → Neon High e limite herdado; toque com um modelo local → Neon e limite explícito.

No modo somente comandos, `/orch hide` oculta o botão fixo ou flutuante e fecha o menu sem deixar espaço reservado. Modelo e esforço nativos continuam independentes. `/orch show` restaura o controle da conversa. Visibilidade não altera a dupla nem liga ou desliga a orquestração.

### Execução por conversa · rodada 8

Entre `Leader` e o limite de paralelismo, mostrar `Executors` com `Single` (padrão) e `Multiple`. Em versões anteriores do backend, manter o controle de executor único. Ao ativar `Multiple` pela primeira vez, pedir a segunda rota; cancelar a escolha não altera o modo. Cada linha reserva espaço para modelo e provedor, seletor de esforço e remoção. Os campos têm altura mínima de 38 px e o esforço tem largura mínima de 76 px. No toque, garantir alvos de pelo menos 44 px.

Aceitar de 2 a 32 rotas, sem repetir o mesmo provedor e modelo com outro esforço. Se restar uma só rota, voltar a `Single` com esse modelo e esforço. O número no ícone e no resumo flutuante indica quantos executores foram selecionados, não quantas tarefas estão ativas.

Com `multiple_version: 2` na resposta de configurações, explicar abaixo de `Add executor` que o líder pode atribuir tarefas iguais ou diferentes a um, alguns ou todos os executores. Avisar que eles podem editar arquivos. Junto ao limite de paralelismo, lembrar que cada execução conta para o consumo. Se a orquestração estiver desligada ou o limite indisponível, manter esse aviso junto à explicação da equipe. Sem essa capacidade, como na v0.4.4, manter o aviso de tarefa idêntica, somente leitura e consumo por execução. Não deduzir a capacidade de `summary_version`.

O limite é um teto. Não prever quantas tarefas entrarão na fila a partir do tamanho da equipe. Se outra janela alterar a configuração da conversa, fechar os seletores de modelo e esforço abertos na versão anterior, tanto em `Single` quanto em `Multiple`. Sem acesso ao limite do Hermes, mostrar `Limits unavailable` e um travessão no contador, desabilitar os ajustes e ocultar a opção de restaurar o padrão. Em `Multiple`, mostrar `No new tasks can start.` no lugar do teto.

Na barra, identificar cada resultado pelo modelo, provedor e esforço da execução original. O título pode ser abreviado, mas a dica, o nome acessível e o detalhe expandido devem incluir o ID completo do modelo. Quebrar IDs longos em várias linhas no detalhe. Preservar a ordem da seleção mesmo quando as tarefas terminam fora de ordem. Apresentar falhas por linha, sem preencher a resposta ausente com a de outro modelo. A síntese do líder fica na conversa, separada das respostas. Não criar uma segunda barra nem duplicar respostas no armazenamento de resumos.

### Visibilidade da barra · rodada 7

Entre `Bird` e `Personal settings`, exibir `Taskbar` com três opções exclusivas. Usar texto de 12 px, fundo de realce e peso 625 na opção selecionada. Cada opção tem pelo menos 44 px de largura e 28 px de altura (44 px no toque). Permitir navegação pelas setas, foco visível e quebra do grupo para a linha seguinte quando faltar espaço. A descrição abaixo muda com a seleção.

`All` é o padrão. `Active only` mostra o trabalho em andamento, inclusive a revisão confirmada pelo líder, e oculta `Previous orchestration`. `Hidden` oculta a barra mesmo em execução. A escolha vale para todas as conversas e janelas neste dispositivo. Em caso de erro de gravação, manter a escolha anterior e avisar. A barra pode voltar durante o turno pelo mesmo seletor. Não alterar o botão, a supervisão, a fila, a retenção ou as gavetas do Hermes.

### Supervisão

- **Orchestration:** título destacado com tarefas encerradas/total, duração, contagem em execução e na fila, última atividade observada e avisos. Começar recolhido. Em lotes simultâneos, somar apenas os ativos; nunca somar a lista nativa de subagentes.
- **Tarefa:** ícone e texto indicam o estado. Uma tarefa na fila não tem sessão nem duração de execução. O detalhe expõe o objetivo, o prompt público completo sob demanda e a ação de copiar. Para um filho confirmado, abrir a visualização da sessão Hermes. Para o Neon, mostrar atividade do CLI. Solicitar confirmação antes de interromper uma tarefa; diferenciar pedido de parada, cancelamento confirmado e interrupção externa.
- **Fim do lote:** usar `Leader working` apenas se a conversa estiver ocupada e o Hermes confirmar o mesmo identificador de turno com estado `started`. Em `All`, recolher em `Previous orchestration` quando o turno termina. `Previous tasks` continua sob controle do Hermes, inclusive quando a gaveta está fechada no celular.
- **Falha de conexão:** ocultar os detalhes e oferecer atualização sem repetir a tarefa. Não estimar porcentagens nem inferir progresso a partir da passagem do tempo.

### Resultados e exceções

- A fração conta tarefas encerradas, não sucessos. Exibir êxitos sem aviso, avisos, falhas, cancelamentos e interrupções com texto, além da cor. Não completar métricas ausentes com zeros. O filtro de atenção mantém os índices originais das tarefas.
- Duração do lote inclui fila e congela no último desfecho. Ao expandir, distinguir pico observado, teto configurado e fila inicial. Não somar durações ou picos de lotes diferentes.
- Desligar ou ocultar não cancela o trabalho admitido. Manter a supervisão enquanto houver execução ou fila. Confirmar a parada no lote certo e informar falhas no próprio contexto. `Stopping` não é `Cancelled`. Preservar o resultado que chegar antes da parada efetiva.
- `Reused` identifica a consulta explícita de uma resposta anterior, nunca uma espera, um resumo salvo ou um novo pedido. `Summary only` mostra a data e os agregados disponíveis, sem oferecer detalhes inexistentes. `Receipt only` e `Outcome unknown` não comprovam sucesso.

### Preferência pessoal

`Save execution summaries` começa desligado. Identificar a abrangência no perfil e os 30 dias contados do encerramento. Desligar não apaga resumos anteriores. Confirmar a limpeza em uma ação separada e preservar recibos e histórico do Hermes. Na navegação por teclado, comunicar expansão e fechamento, devolver o foco e tornar erros de gravação perceptíveis. Usar os mesmos tokens de texto, fundo e realce do compositor.

### Catálogo

A busca filtra por modelo e provedor. Sem filtro, expandir o provedor selecionado e mostrar os favoritos compatíveis acima dos grupos. Sem favoritos utilizáveis, remover a seção e o filtro. As estrelas são de leitura: não alteram o Desktop. Dentro de cada provedor, ordenar por lançamento decrescente, desempatar por nome e deixar modelos sem data por último. Não usar a data de uso. Nunca misturar duas origens de cobrança ou reduzir o ID real para gravar uma escolha.

## Do's and Don'ts

Não duplicar o controle. Nunca mostrar Neon na lista de orquestradores. Não injetar elementos no menu do Hermes, não usar classes internas do compositor nem reescrever o tema global.