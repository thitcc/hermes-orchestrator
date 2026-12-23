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
spacing:
  small: 6px
  medium: 10px
  large: 12px
components:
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

Um único botão nos quatro estados: desligado, fixo destacado, flutuante compacto, flutuante com nomes e esforços. O seletor usa “Qwen 4” e o controle flutuante usa “Qwen”, sem expor o ID local. Se a escolha de líder Qwen for ambígua ou não estiver disponível, conservar a seleção e mostrar o aviso. O catálogo de execução deste plugin é restrito; o catálogo nativo do Hermes continua disponível. Os controles de posição aparecem só no modo flutuante. O reset aparece quando há uma posição salva. High é o padrão nos dois papéis. XHigh só aparece para o executor Neon, com essa mesma grafia no seletor e no rótulo flutuante. Ao mudar de Neon XHigh para outro executor, exibir High.

No modo somente comandos, `/orch hide` oculta o botão fixo ou flutuante e fecha o menu sem deixar espaço reservado. Modelo e esforço nativos continuam independentes. `/orch show` restaura o controle da conversa. Visibilidade não altera a dupla nem liga ou desliga a orquestração.

## Do's and Don'ts

Não duplicar o controle. Nunca mostrar Neon na lista de orquestradores. Não injetar elementos no menu do Hermes, não usar classes internas do compositor nem reescrever o tema global.
