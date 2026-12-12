<script setup lang="ts">
// M-755 (Prévia 144, 11/12/2026): a fileira de abas de Cadastros › Contas — Contas | Celular | E-mail |
// Plataforma | Servidor (TABS_CADASTROS_CONTAS, lib/navGroups) —, logo abaixo da primeira fileira, nas
// telas /store-info, /cadastros/lojas-celular, lojas-email, lojas-servidor e /cadastros/plataforma
// (M-756). Mesmo desenho das outras fileiras (RouteTabs); cada pessoa vê só as abas que pode abrir e,
// com uma só, a fileira some (como já acontecia).
import { TABS_CADASTROS_CONTAS } from '~/lib/navGroups'
</script>

<template>
  <RouteTabs :tabs="TABS_CADASTROS_CONTAS" aria-label="Abas de Contas" data-abas-contas />
</template>
