<script setup lang="ts">
// O botão "Layout ▾" das tabelas no padrão novo (o de Cadastros › Banco e Origem fiscal), como peça
// comum (08/12/2026, para Cadastros › Usuários e Usuários grupos): as caixinhas das colunas, o
// "Filtrar" de cada uma (o quadro abre logo abaixo, vários de uma vez) e a ordem, arrastando a
// linha (a mesma ordem do arrastar pelo cabeçalho: composables/useOrdemColunas). Com filtro
// ligado, o botão fica cheio na cor do tema. Quem guarda tudo é a tela:
//   - `colunas`: todas, já na ordem guardada (a `lista` do useOrdemColunas);
//   - `ocultas` (v-model:ocultas): as chaves escondidas;
//   - `filtros`: coluna -> os valores DESMARCADOS (tudo marcado = sem filtro; valor novo entra
//     marcado); a peça avisa com `filtrar(coluna, desmarcados)`;
//   - `opcoes`: coluna -> os valores para marcar; coluna sem opções não tem "Filtrar";
//   - `ordem`: o que o useOrdemColunas devolveu (original, pegar, classe, estilo, dica);
//   - `ligadas` (M-967) e o slot `quadro-<chave>`: coluna cujo "Filtrar" não é a lista de caixinhas (o
//     período do Histórico). O slot é o que aparece no quadro dela e `ligadas[chave]` diz se filtra.
import { computed, reactive, useSlots } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { EM_BRANCO, caixasLigado, nomeEscondido, type OpcaoFiltro } from '~/lib/importacaoFiltros'

type Coluna = { chave: string, rotulo: string }
type Ordem = {
  original: () => void
  pegar: (chave: string, e: PointerEvent) => void
  classe: (chave: string) => Record<string, boolean>
  estilo: (chave: string) => Record<string, string> | undefined
  dica: string
}

const props = defineProps<{
  colunas: readonly Coluna[]
  ocultas: readonly string[]
  filtros: Record<string, string[]>
  opcoes: Record<string, OpcaoFiltro[]>
  ordem: Ordem
  ligadas?: Record<string, boolean>
}>()
const slots = useSlots()
const emit = defineEmits<{
  (e: 'update:ocultas', v: string[]): void
  (e: 'filtrar', coluna: string, desmarcados: string[]): void
}>()

function mostrar(chave: string, sim: boolean) {
  const resto = props.ocultas.filter((c) => c !== chave)
  emit('update:ocultas', sim ? resto : [...resto, chave])
}
function marcarTodas(sim: boolean) {
  emit('update:ocultas', sim ? [] : props.colunas.map((c) => c.chave))
}

const temQuadro = (chave: string) => !!slots[`quadro-${chave}`]
const temFiltro = (chave: string) => temQuadro(chave) || (props.opcoes[chave]?.length ?? 0) > 0
const filtroLigado = (chave: string) => (temQuadro(chave)
  ? props.ligadas?.[chave] === true
  : caixasLigado(props.filtros[chave], props.opcoes[chave] ?? []))
const ligado = computed(() => props.colunas.some((c) => filtroLigado(c.chave)))

// Quadros do "Filtrar" abertos (vários de uma vez): coluna -> a busca de dentro dele.
const quadros = reactive<Record<string, string>>({})
function alternarQuadro(chave: string) {
  if (chave in quadros) delete quadros[chave]
  else quadros[chave] = ''
}
const VALORES_SEM_BUSCA = 12
const temBusca = (chave: string) => (props.opcoes[chave] ?? []).filter((o) => o.valor !== EM_BRANCO).length > VALORES_SEM_BUSCA
function marcarValor(chave: string, valor: string, sim: boolean) {
  const resto = (props.filtros[chave] ?? []).filter((v) => v !== valor)
  emit('filtrar', chave, sim ? resto : [...resto, valor])
}
function marcarValores(chave: string, sim: boolean) {
  emit('filtrar', chave, sim ? [] : (props.opcoes[chave] ?? []).map((o) => o.valor))
}
</script>

<template>
  <PopoverRoot>
    <PopoverTrigger as-child>
      <button
        type="button"
        class="btn btn-sm h-7 py-0"
        :class="ligado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
        data-acao="layout"
        :title="ligado ? 'Escolher as colunas e filtrar as linhas (há filtro ligado)' : 'Escolher as colunas e filtrar as linhas'"
      >
        Layout
        <ChevronDown class="ml-1 h-3 w-3" />
      </button>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        side="bottom"
        align="start"
        :side-offset="4"
        :collision-padding="8"
        data-menu-layout
        class="z-[70] max-h-[var(--reka-popover-content-available-height)] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
      >
        <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
          <button type="button" class="text-primary hover:underline" data-acao="layout-marcar-todas" @click="marcarTodas(true)">Marcar todas</button>
          <span class="text-muted-foreground">·</span>
          <button type="button" class="text-primary hover:underline" data-acao="layout-limpar" @click="marcarTodas(false)">Limpar</button>
          <span class="text-muted-foreground">·</span>
          <button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original" @click="ordem.original()">Ordem original</button>
        </div>
        <div class="border-t pt-1">
          <div
            v-for="c in colunas"
            :key="c.chave"
            :class="ordem.classe(c.chave)"
            :style="ordem.estilo(c.chave)"
            :data-ordem-item="c.chave"
          >
            <div class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" :data-layout-item="c.chave" @pointerdown="ordem.pegar(c.chave, $event)">
              <span class="ordem-alca" :title="ordem.dica" aria-hidden="true"></span>
              <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                <input
                  type="checkbox"
                  class="size-4 shrink-0 accent-primary"
                  :checked="!ocultas.includes(c.chave)"
                  @change="mostrar(c.chave, ($event.target as HTMLInputElement).checked)"
                />
                <span class="truncate">{{ c.rotulo }}</span>
              </label>
              <button
                v-if="temFiltro(c.chave)"
                type="button"
                class="shrink-0 text-[11px] text-primary hover:underline"
                :class="filtroLigado(c.chave) ? 'font-bold' : 'font-medium'"
                :aria-expanded="c.chave in quadros"
                :aria-label="`${filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar'}: ${c.rotulo}`"
                @click="alternarQuadro(c.chave)"
              >
                {{ filtroLigado(c.chave) ? 'Filtro ligado' : 'Filtrar' }}
              </button>
            </div>
            <div v-if="c.chave in quadros && temQuadro(c.chave)" class="mx-1 mb-1 rounded border-[0.75px] bg-muted/40 px-1.5 py-1 text-xs" :data-quadro="c.chave">
              <slot :name="`quadro-${c.chave}`" />
            </div>
            <div v-else-if="c.chave in quadros && temFiltro(c.chave)" class="mx-1 mb-1 rounded border-[0.75px] bg-muted/40 px-1.5 py-1 text-xs" :data-quadro="c.chave">
              <input
                v-if="temBusca(c.chave)"
                v-model="quadros[c.chave]"
                type="text"
                autocomplete="off"
                placeholder="Buscar..."
                :aria-label="`Buscar em ${c.rotulo}`"
                class="h-6 w-full rounded border bg-background px-1.5 text-xs"
              />
              <div class="flex h-6 items-center gap-2">
                <button type="button" class="text-primary hover:underline" @click="marcarValores(c.chave, true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" @click="marcarValores(c.chave, false)">Limpar</button>
              </div>
              <div class="max-h-[132px] overflow-y-auto">
                <label
                  v-for="o in opcoes[c.chave]"
                  v-show="!nomeEscondido(o, quadros[c.chave] ?? '')"
                  :key="o.valor"
                  class="flex h-6 cursor-pointer items-center gap-2"
                  :title="o.rotulo"
                >
                  <input
                    type="checkbox"
                    class="size-4 shrink-0 accent-primary"
                    :checked="!(filtros[c.chave] ?? []).includes(o.valor)"
                    @change="marcarValor(c.chave, o.valor, ($event.target as HTMLInputElement).checked)"
                  />
                  <span class="truncate">{{ o.rotulo }}</span>
                </label>
              </div>
            </div>
          </div>
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>
