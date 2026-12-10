<script setup lang="ts">
// Gerentes (M-718, 10/12/2026, Prévia 132): o Gerente de uma área SEM o layout (sem o menu, a barra
// de cima e a moldura do ERP), para a aba "Gerente" das telas do DaVinci ERP, que o mostram num
// iframe da mesma origem (apps/api/app/erp_local/static/gerente.js). Endereço:
// /gerente?area=estoque[&aba=resumo]. O acesso: o login de sempre (middleware auth) e, dentro,
// lib/gerentes.ts (o servidor confere de novo em cada rota).
import { computed } from 'vue'
import { ehAreaGerente } from '~/lib/gerentes'

definePageMeta({ layout: false })
useHead({ title: 'Gerente — DaVinci' })

const route = useRoute()
const area = computed(() => (ehAreaGerente(route.query.area) ? route.query.area : null))
const aba = computed(() => (typeof route.query.aba === 'string' ? route.query.aba : ''))
</script>

<template>
  <div class="min-h-screen bg-background text-foreground px-3 py-3" data-pagina-gerente>
    <GerenteArea v-if="area" :area="area" :aba="aba" />
    <p v-else class="text-sm text-muted-foreground">Área inválida.</p>
  </div>
</template>
