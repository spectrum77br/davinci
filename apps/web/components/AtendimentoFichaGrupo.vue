<script setup lang="ts">
// Um grupo da ficha do pedido (painel da direita da Caixa, M-886): o título pequeno em maiúsculas e
// as linhas, rótulo à esquerda e valor à direita. Vazio é "—". O `acao` fica ao lado do título; o
// resto do grupo (uma tabela, um botão) vem no slot, embaixo.
import { VAZIO, type CampoDaFicha } from '~/lib/fichaPedido'

defineProps<{ titulo: string; campos?: CampoDaFicha[] }>()
const texto = (v: CampoDaFicha['valor']) => (v === null || v === undefined || v === '' ? VAZIO : String(v))
</script>

<template>
  <section class="space-y-1.5 py-3 first:pt-0 last:pb-0">
    <div class="flex items-center justify-between gap-2">
      <h3 class="text-[11px] font-bold uppercase leading-4 tracking-wide text-muted-foreground">{{ titulo }}</h3>
      <slot name="acao" />
    </div>
    <dl v-if="campos?.length" class="space-y-1 text-xs leading-4">
      <div v-for="c in campos" :key="c.rotulo" class="flex items-start justify-between gap-3">
        <dt class="shrink-0 text-muted-foreground">{{ c.rotulo }}</dt>
        <dd class="min-w-0 whitespace-pre-line break-words text-right" :class="{ 'font-mono text-[11px]': c.mono, 'font-semibold': c.forte, 'text-red-600 dark:text-red-400': c.vermelho }">{{ texto(c.valor) }}</dd>
      </div>
    </dl>
    <slot />
  </section>
</template>
