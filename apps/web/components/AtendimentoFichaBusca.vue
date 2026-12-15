<script setup lang="ts">
// A caixa de busca da aba Produto da Caixa (M-886), a mesma do "Trocar por" e do "Incluir produto":
// o campo, os achados com o disponível (escolha única) e Cancelar / Salvar. Só desenha: quem busca,
// guarda a chave da gravação e manda é o AtendimentoFichaProdutos.
import { quantidadeDaFicha } from '~/lib/fichaPedido'

const q = defineModel<string>('q', { required: true })
defineProps<{
  titulo: string
  aviso: string
  itens: { sku: string; nome: string | null; disponivel: number | null }[]
  nota: string
  escolhido: string
  enviando: boolean
  salvar: string
  salvando: string
}>()
const emit = defineEmits<{
  (e: 'buscar' | 'cancelar' | 'salvar'): void
  (e: 'escolher', sku: string): void
}>()
function digitou(e: Event) {
  q.value = (e.target as HTMLInputElement).value
  emit('buscar')
}
</script>

<template>
  <div class="space-y-1.5" data-ficha-caixa="busca">
    <p class="text-[11px] font-semibold">{{ titulo }}</p>
    <input
      type="text"
      :value="q"
      maxlength="120"
      autocomplete="off"
      placeholder="Nome ou código do produto..."
      aria-label="Nome ou código do produto"
      class="h-7 w-full rounded border bg-background px-2 text-xs focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
      :disabled="enviando"
      data-ficha-busca
      @input="digitou"
      @keydown.enter.prevent
    />
    <p class="text-[11px] text-muted-foreground">{{ aviso }}</p>
    <div v-if="itens.length">
      <label v-for="x in itens" :key="x.sku" class="flex cursor-pointer items-start gap-2 rounded p-1 hover:bg-muted">
        <input type="checkbox" class="mt-0 size-4 shrink-0 accent-primary" :checked="escolhido === x.sku" :disabled="enviando" data-ficha-achado @change="emit('escolher', x.sku)" />
        <span class="min-w-0">
          <span class="line-clamp-2 break-words" :title="x.nome || ''">{{ x.nome || x.sku }}</span>
          <span class="block break-words font-mono text-[11px] text-muted-foreground">{{ x.sku }} · disponível {{ quantidadeDaFicha(x.disponivel) }}</span>
        </span>
      </label>
    </div>
    <p v-if="nota" class="text-muted-foreground">{{ nota }}</p>
    <div class="flex justify-end gap-2">
      <button type="button" class="rounded-md border bg-background px-2 py-1 font-medium hover:bg-muted disabled:opacity-50" :disabled="enviando" data-ficha-cancelar @click="emit('cancelar')">Cancelar</button>
      <button type="button" class="rounded-md bg-primary px-2 py-1 font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50" :disabled="!escolhido || enviando" data-ficha-salvar @click="emit('salvar')">{{ enviando ? salvando : salvar }}</button>
    </div>
  </div>
</template>
