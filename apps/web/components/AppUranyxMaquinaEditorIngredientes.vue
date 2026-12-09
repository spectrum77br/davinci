<script setup lang="ts">
// App Uranyx › Smart Cooking › editor da receita nossa: os grupos de
// ingredientes (nome, subir, descer, tirar, "+ grupo") e, em cada um, os
// ingredientes: do catálogo (busca em AppUranyxMaquinaBuscaIngrediente, com o
// ícone e a categoria dele) ou novo (com a categoria de ingrediente, seção
// 6.4), a quantidade em texto (com ½ ¼ ¾, como o fornecedor: "1½") e a
// unidade. Mexe direto na receita do editor.
import { ArrowDown, ArrowUp, Plus, Search, Trash2 } from 'lucide-vue-next'
import {
  chaveItemMaquina, idCampoMaquina, juntarFracao, LIMITES_RECEITA_LOCAL, moverItem, nomeGrupoPadraoMaquina,
  novoIngredienteMaquina, problemasDoCampo, UNIDADES_INGREDIENTE_SUGERIDAS, urlArquivoMaquina,
  type CategoriaIngredienteMaquina, type IngredienteCatalogoMaquina, type IngredienteLocalMaquina,
  type ProblemaReceitaMaquina, type ReceitaLocalEntrada,
} from '~/lib/appUranyx'

const props = withDefaults(defineProps<{
  receita: ReceitaLocalEntrada
  idioma: string
  categorias?: CategoriaIngredienteMaquina[]
  porCampo?: Record<string, ProblemaReceitaMaquina[]>
}>(), { categorias: () => [], porCampo: () => ({}) })

const grupos = computed(() => props.receita.porcao.grupos)
const msgs = (campo: string, comFilhos = false) => problemasDoCampo(props.porCampo, campo, comFilhos)
const caminho = (gi: number, ii?: number, campo?: string) =>
  ['porcao', 'grupos', gi, ...(ii === undefined ? [] : ['ingredientes', ii]), ...(campo ? [campo] : [])].join('.')
const chave = (o: object) => chaveItemMaquina(toRaw(o))

// O ingrediente com a busca aberta (a chave dele) e as unidades que o catálogo
// sugeriu para cada um escolhido.
const buscandoEm = ref<number | null>(null)
const unidadesDoCatalogo = new WeakMap<object, string[]>()

const categoriasOrdenadas = computed(() => [...(props.categorias ?? [])].sort((a, b) => a.id - b.id))

function categoriaDe(id: number): CategoriaIngredienteMaquina | undefined {
  return (props.categorias ?? []).find((c) => c.id === id)
}

function icone(x: IngredienteLocalMaquina): string | null {
  return urlArquivoMaquina(x.icone || categoriaDe(x.categoria_id)?.icone)
}

function unidades(x: IngredienteLocalMaquina): string[] {
  return [...new Set([...(unidadesDoCatalogo.get(toRaw(x)) ?? []), ...UNIDADES_INGREDIENTE_SUGERIDAS])]
}

function escolher(x: IngredienteLocalMaquina, item: IngredienteCatalogoMaquina) {
  x.ingrediente_id = item.id
  x.nome = item.nome
  x.categoria_id = item.categoria_id
  x.categoria_nome = item.categoria_nome
  x.icone = item.icone
  if (!x.unidade && item.unidades?.length) x.unidade = item.unidades[0]
  unidadesDoCatalogo.set(toRaw(x), item.unidades ?? [])
  buscandoEm.value = null
}

function novo(x: IngredienteLocalMaquina, nome: string) {
  x.ingrediente_id = null
  x.nome = nome
  x.categoria_nome = categoriaDe(x.categoria_id)?.nome ?? ''
  x.icone = ''
  buscandoEm.value = null
}

function cancelarBusca(gi: number, ii: number) {
  const x = grupos.value[gi]?.ingredientes[ii]
  buscandoEm.value = null
  // A linha que acabou de entrar e ficou vazia sai.
  if (x && !x.nome.trim() && x.ingrediente_id == null) grupos.value[gi].ingredientes.splice(ii, 1)
}

function mudarCategoria(x: IngredienteLocalMaquina) {
  x.categoria_nome = categoriaDe(x.categoria_id)?.nome ?? ''
}

function fracao(x: IngredienteLocalMaquina, f: string) {
  x.quantidade = juntarFracao(x.quantidade, f)
}

function maisIngrediente(gi: number) {
  const g = grupos.value[gi]
  if (!g || g.ingredientes.length >= LIMITES_RECEITA_LOCAL.ingredientes_grupo) return
  const x = novoIngredienteMaquina()
  g.ingredientes.push(x)
  buscandoEm.value = chave(g.ingredientes[g.ingredientes.length - 1])
}

function tirarIngrediente(gi: number, ii: number) {
  grupos.value[gi]?.ingredientes.splice(ii, 1)
}

function maisGrupo() {
  if (grupos.value.length >= LIMITES_RECEITA_LOCAL.grupos) return
  grupos.value.push({ nome: grupos.value.length ? '' : nomeGrupoPadraoMaquina(props.idioma), ingredientes: [] })
}

function tirarGrupo(gi: number) {
  const g = grupos.value[gi]
  if (!g) return
  if (g.ingredientes.length && !window.confirm(`Tirar o grupo "${g.nome || `grupo ${gi + 1}`}" com ${g.ingredientes.length} ${g.ingredientes.length === 1 ? 'ingrediente' : 'ingredientes'}?`)) return
  grupos.value.splice(gi, 1)
}

const total = computed(() => grupos.value.reduce((n, g) => n + g.ingredientes.length, 0))

const campo = 'h-8 w-full rounded-md border bg-background px-2 text-sm'
const botao = 'inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40'
</script>

<template>
  <section :id="idCampoMaquina('porcao.grupos')" class="space-y-4 rounded-xl border bg-card p-4" aria-label="Ingredientes">
    <div class="flex flex-wrap items-center gap-2">
      <h2 class="text-sm font-semibold">Ingredientes</h2>
      <span class="text-xs text-muted-foreground">{{ total }} {{ total === 1 ? 'ingrediente' : 'ingredientes' }} em {{ grupos.length }} {{ grupos.length === 1 ? 'grupo' : 'grupos' }}</span>
    </div>
    <AppUranyxMaquinaProblemas compacto :lista="msgs('porcao.grupos')" />

    <div
      v-for="(g, gi) in grupos"
      :id="idCampoMaquina(caminho(gi))"
      :key="chave(g)"
      class="space-y-2 rounded-lg border p-3"
    >
      <div class="flex items-end gap-2">
        <label :id="idCampoMaquina(caminho(gi, undefined, 'nome'))" class="block flex-1 space-y-1 text-sm">
          <span class="text-xs text-muted-foreground">Grupo {{ gi + 1 }}</span>
          <input v-model="g.nome" :maxlength="LIMITES_RECEITA_LOCAL.grupo_nome" :class="campo" placeholder="Ingredientes" />
        </label>
        <button type="button" :class="botao" :disabled="gi === 0" aria-label="Subir o grupo" @click="moverItem(grupos, gi, gi - 1)"><ArrowUp class="size-4" /></button>
        <button type="button" :class="botao" :disabled="gi === grupos.length - 1" aria-label="Descer o grupo" @click="moverItem(grupos, gi, gi + 1)"><ArrowDown class="size-4" /></button>
        <button type="button" :class="botao" aria-label="Tirar o grupo" @click="tirarGrupo(gi)"><Trash2 class="size-4" /></button>
      </div>
      <AppUranyxMaquinaProblemas compacto :lista="[...msgs(caminho(gi)), ...msgs(caminho(gi, undefined, 'nome')), ...msgs(caminho(gi, undefined, 'ingredientes'))]" />

      <div
        v-for="(x, ii) in g.ingredientes"
        :id="idCampoMaquina(caminho(gi, ii))"
        :key="chave(x)"
        class="space-y-1 rounded-md bg-muted/20 p-2"
      >
        <div class="grid grid-cols-[1.5rem_1fr] items-center gap-2 sm:grid-cols-[1.5rem_1fr_9rem_9rem_auto]">
          <img v-if="icone(x)" :src="icone(x) || undefined" alt="" class="size-6" loading="lazy" />
          <span v-else class="size-6 rounded bg-muted" aria-hidden="true" />
          <input
            :id="idCampoMaquina(caminho(gi, ii, 'nome'))"
            v-model="x.nome"
            :maxlength="LIMITES_RECEITA_LOCAL.ingrediente_nome"
            :class="campo"
            :aria-label="`Nome do ingrediente ${ii + 1}`"
            placeholder="Ingrediente"
          />
          <span class="col-span-2 flex items-center gap-1 sm:col-span-1">
            <input
              :id="idCampoMaquina(caminho(gi, ii, 'quantidade'))"
              v-model="x.quantidade"
              :maxlength="LIMITES_RECEITA_LOCAL.ingrediente_quantidade"
              :class="campo"
              :aria-label="`Quantidade do ingrediente ${ii + 1}`"
              placeholder="qtd."
            />
            <button v-for="f in ['½', '¼', '¾']" :key="f" type="button" class="h-8 rounded border px-1.5 text-sm hover:bg-muted" :title="`Acrescentar ${f}`" @click="fracao(x, f)">{{ f }}</button>
          </span>
          <span class="col-span-2 sm:col-span-1">
            <input
              :id="idCampoMaquina(caminho(gi, ii, 'unidade'))"
              v-model="x.unidade"
              :list="`unidades-ingrediente-${chave(x)}`"
              :maxlength="LIMITES_RECEITA_LOCAL.ingrediente_unidade"
              :class="campo"
              :aria-label="`Unidade do ingrediente ${ii + 1}`"
              placeholder="unidade"
            />
            <datalist :id="`unidades-ingrediente-${chave(x)}`">
              <option v-for="u in unidades(x)" :key="u" :value="u" />
            </datalist>
          </span>
          <span class="col-span-2 flex items-center justify-end gap-0.5 sm:col-span-1">
            <button type="button" :class="botao" :disabled="ii === 0" aria-label="Subir o ingrediente" @click="moverItem(g.ingredientes, ii, ii - 1)"><ArrowUp class="size-4" /></button>
            <button type="button" :class="botao" :disabled="ii === g.ingredientes.length - 1" aria-label="Descer o ingrediente" @click="moverItem(g.ingredientes, ii, ii + 1)"><ArrowDown class="size-4" /></button>
            <button type="button" :class="botao" aria-label="Tirar o ingrediente" @click="tirarIngrediente(gi, ii)"><Trash2 class="size-4" /></button>
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-2 pl-8 text-xs text-muted-foreground">
          <template v-if="x.ingrediente_id != null">
            <span>do catálogo, nº {{ x.ingrediente_id }}<template v-if="x.categoria_nome || categoriaDe(x.categoria_id)"> · {{ categoriaDe(x.categoria_id)?.rotulo || x.categoria_nome }}</template></span>
          </template>
          <template v-else>
            <span class="pill-info">novo</span>
            <label :id="idCampoMaquina(caminho(gi, ii, 'categoria_id'))" class="flex items-center gap-1">
              categoria
              <select v-model.number="x.categoria_id" class="h-7 rounded-md border bg-background px-1 text-xs" @change="mudarCategoria(x)">
                <option v-for="c in categoriasOrdenadas" :key="c.id" :value="c.id">{{ c.rotulo || c.nome || `nº ${c.id}` }}</option>
                <option v-if="!categoriaDe(x.categoria_id)" :value="x.categoria_id">nº {{ x.categoria_id }}</option>
              </select>
            </label>
          </template>
          <button type="button" class="inline-flex items-center gap-1 underline" @click="buscandoEm = buscandoEm === chave(x) ? null : chave(x)">
            <Search class="size-3" /> {{ x.ingrediente_id != null ? 'trocar pelo catálogo' : 'buscar no catálogo' }}
          </button>
        </div>
        <AppUranyxMaquinaBuscaIngrediente
          v-if="buscandoEm === chave(x)"
          :idioma="idioma"
          :inicial="x.nome"
          class="ml-8"
          @escolher="(item) => escolher(x, item)"
          @novo="(nome) => novo(x, nome)"
          @cancelar="cancelarBusca(gi, ii)"
        />
        <AppUranyxMaquinaProblemas compacto :lista="msgs(caminho(gi, ii), true)" />
      </div>

      <button
        type="button"
        class="inline-flex items-center gap-1 text-sm font-medium underline disabled:opacity-50"
        :disabled="g.ingredientes.length >= LIMITES_RECEITA_LOCAL.ingredientes_grupo"
        @click="maisIngrediente(gi)"
      >
        <Plus class="size-4" /> ingrediente
      </button>
    </div>

    <button
      type="button"
      class="inline-flex items-center gap-1 text-sm font-medium underline disabled:opacity-50"
      :disabled="grupos.length >= LIMITES_RECEITA_LOCAL.grupos"
      @click="maisGrupo"
    >
      <Plus class="size-4" /> grupo
    </button>
  </section>
</template>
