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
spacing:
  small: 6px
  medium: 10px
  large: 12px
components:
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

A direção aprovada é a da rodada 4. O modo desligado é o inicial. A tela de demonstração mostra uma dupla já ativa; não transportar o estado de demonstração para uma conversa real.

## Colors

O Desktop fornece `--ui-bg-elevated`, `--ui-text-primary`, `--ui-text-secondary`, `--ui-stroke-secondary` e `--ui-accent`. O realce deriva do tema. O estado desligado não tem preenchimento próprio.

## Typography

Herdar a família do Hermes. Texto da dupla a 12 px, menu a 13 px e título a 14 px. Exibir o esforço ao lado de cada modelo somente no resumo flutuante.

## Layout

Controle fixo de 30 px antes do seletor de modelo, sem unificar modelo e esforço. Reservar 36 px somente quando fixo. Menu máximo de 365 px, com margem na janela. No toque, seletores e botão flutuante têm pelo menos 44 px de altura.

## Elevation & Depth

O menu e o indicador móvel são popovers nativos para evitar recorte pelo compositor. Sombra discreta derivada do fundo do tema.

## Shapes

Traço SVG de rota. Cantos de 9 px na barra e 15 px no menu. Indicador móvel circular ou em cápsula.

## Motion

Arraste direto, sem inércia, após 4 px. Guardar proporções por conversa. Cancelar não grava. Setas ajustam a posição, Shift amplia o passo e Home restaura. Escape fecha e devolve o foco.

## Components

Um único botão nos quatro estados: desligado, fixo destacado, flutuante compacto, flutuante com nomes e esforços. O flutuante oferece o resumo e a opção de restaurar a posição salva. O seletor nativo do Hermes permanece separado.

Na 0.2.0, cada papel mostra o provedor alinhado à direita do título. Agrupar o catálogo por origem, sem confundir assinatura com API. Mostrar o ID do modelo e reservar 100 px para o esforço, com 6 px entre os campos. Preservar a seleção indisponível com aviso, sem substituí-la. Neon é exclusivo de execução e oferece XHigh. Nos demais, seguir os níveis disponíveis ou Default quando não houver ajuste. High é a sugestão inicial.

**Max concurrent children** ocupa toda a última linha. Mostrar `Hermes default (N)` com o teto atual, nunca um valor fixo. Oferecer números positivos até esse teto e manter a opção de voltar a herdar. Estados de referência: Desktop com Astra High → Neon High e limite herdado; toque com um modelo local → Neon e limite explícito.

No modo somente comandos, `/orch hide` oculta o botão fixo ou flutuante e fecha o menu sem deixar espaço reservado. Modelo e esforço nativos continuam independentes. `/orch show` restaura o controle da conversa. Visibilidade não altera a dupla nem liga ou desliga a orquestração.

## Do's and Don'ts

Não duplicar o controle. Nunca mostrar Neon na lista de orquestradores. Não injetar elementos no menu do Hermes, não usar classes internas do compositor nem reescrever o tema global.