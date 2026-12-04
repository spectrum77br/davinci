<script setup lang="ts">
// M-417 (03/12/2026): o topo das telas de dentro de Cadastros › Integrações que também abrem de fora
// (Sincronizações, Alertas, pelo sino, e Histórico). Quem vê a aba Integrações na fileira de
// Cadastros (a lista que o RouteTabs mostra a ele) tem o topo de Cadastros (CadastrosTopo): título
// "Cadastros", as fileiras e a barra, sem o título e a frase da tela. Quem não vê segue com o título
// e a frase de antes. Slots: `fileira` (a fileira própria da tela, a 3ª), `barra` (busca e menus),
// `acoes` (os botões que ficavam ao lado do título) e `contador` (por último).
import { computed } from 'vue'
import { allowedTabs, TABS_CADASTROS, TABS_INTEGRACOES } from '~/lib/navGroups'

defineProps<{ titulo: string; frase: string }>()
const auth = useAuthStore()
const naFileira = computed(() => {
  const abas = allowedTabs(TABS_CADASTROS, auth.user as any)
  // com uma aba só, a fileira nem aparece (RouteTabs)
  return abas.length > 1 && abas.some((t) => t.abas === TABS_INTEGRACOES)
})
</script>

<template>
  <CadastrosTopo v-if="naFileira">
    <RouteTabs :tabs="TABS_INTEGRACOES" sub />
    <slot name="fileira" />
    <template v-if="$slots.barra || $slots.acoes || $slots.contador" #barra>
      <slot name="barra" />
      <slot name="acoes" />
      <slot name="contador" />
    </template>
  </CadastrosTopo>
  <template v-else>
    <RouteTabs :tabs="TABS_CADASTROS" />
    <RouteTabs :tabs="TABS_INTEGRACOES" sub />
    <PageHeader :title="titulo" :description="frase">
      <template v-if="$slots.acoes" #actions><slot name="acoes" /></template>
    </PageHeader>
    <slot name="fileira" />
    <div v-if="$slots.barra || $slots.contador" class="flex min-w-0 flex-wrap items-center gap-2">
      <slot name="barra" />
      <slot name="contador" />
    </div>
  </template>
</template>
