<script setup lang="ts">
// App Uranyx › Smart Cooking › editor da receita nossa: os dados gerais (nome,
// categoria e até 3 outras, dificuldade, descrição, dica do chef) e os
// utensílios da receita (lista própria, que a máquina mostra antes de
// começar). Mexe direto na receita do editor; as faixas são as da tabela 5.2
// do contrato 2, e quem confere é a API do app (as mensagens chegam em
// `porCampo`, com o caminho do campo).
import { X } from 'lucide-vue-next'
import {
  DIFICULDADES_RECEITA_LOCAL, idCampoMaquina, LIMITES_RECEITA_LOCAL, problemasDoCampo,
  type CategoriaMaquina, type ProblemaReceitaMaquina, type ReceitaLocalEntrada, type UtensilioMaquina,
} from '~/lib/appUranyx'

const props = withDefaults(defineProps<{
  receita: ReceitaLocalEntrada
  categorias?: CategoriaMaquina[]
  utensilios?: UtensilioMaquina[]
  porCampo?: Record<string, ProblemaReceitaMaquina[]>
}>(), { categorias: () => [], utensilios: () => [], porCampo: () => ({}) })

const msgs = (campo: string, comFilhos = false) => problemasDoCampo(props.porCampo, campo, comFilhos)

const ordenadas = computed(() => [...(props.categorias ?? [])].sort((a, b) => a.ordem - b.ordem || a.id - b.id))

function nomeCategoria(id: number): string {
  const c = (props.categorias ?? []).find((x) => x.id === id)
  if (!c) return `Categoria ${id}`
  return c.ativa ? c.nome : `${c.nome} (inativa)`
}

// A principal que não está na lista (outro idioma, categoria que sumiu) continua no <select>.
const opcoesPrincipal = computed(() => {
  const lista = ordenadas.value.map((c) => ({ valor: c.id, label: nomeCategoria(c.id) }))
  const atual = props.receita.categoria_id
  if (atual && !lista.some((o) => o.valor === atual)) lista.push({ valor: atual, label: nomeCategoria(atual) })
  return lista
})

const opcoesExtra = computed(() => ordenadas.value.filter((c) => c.id !== props.receita.categoria_id && !props.receita.categorias_extras.includes(c.id)))
const podeMaisExtra = computed(() => props.receita.categorias_extras.length < LIMITES_RECEITA_LOCAL.categorias_extras)

function adicionarExtra(ev: Event) {
  const alvo = ev.target as HTMLSelectElement
  const id = Number(alvo.value)
  alvo.value = ''
  if (!id || !podeMaisExtra.value || props.receita.categorias_extras.includes(id)) return
  props.receita.categorias_extras.push(id)
}

function tirarExtra(i: number) {
  props.receita.categorias_extras.splice(i, 1)
}

// A ordem crescente de id, como o fornecedor manda (a API do app arruma de novo).
function alternarUtensilio(id: number, marcado: boolean) {
  const lista = props.receita.utensilios.filter((x) => x !== id)
  if (marcado) lista.push(id)
  props.receita.utensilios.splice(0, props.receita.utensilios.length, ...lista.sort((a, b) => a - b))
}

const utensiliosOrdenados = computed(() => [...(props.utensilios ?? [])].sort((a, b) => a.ordem - b.ordem || a.id - b.id))
// Utensílio da receita que não está no catálogo (não acontece): aparece para poder tirar.
const desconhecidos = computed(() => props.receita.utensilios.filter((id) => !(props.utensilios ?? []).some((u) => u.id === id)))

const campo = 'h-9 w-full rounded-md border bg-background px-2 text-sm'
const area = 'w-full rounded-md border bg-background px-2 py-1.5 text-sm'
</script>

<template>
  <section class="space-y-4 rounded-xl border bg-card p-4" aria-label="Dados gerais">
    <h2 class="text-sm font-semibold">Dados gerais</h2>

    <label :id="idCampoMaquina('nome')" class="block space-y-1 text-sm">
      <span class="flex items-center justify-between text-muted-foreground">
        Nome <span class="text-xs tabular-nums">{{ receita.nome.length }}/{{ LIMITES_RECEITA_LOCAL.nome }}</span>
      </span>
      <input v-model="receita.nome" :maxlength="LIMITES_RECEITA_LOCAL.nome" :class="campo" />
      <AppUranyxMaquinaProblemas compacto :lista="msgs('nome')" />
    </label>

    <div class="grid gap-3 sm:grid-cols-2">
      <label :id="idCampoMaquina('categoria_id')" class="space-y-1 text-sm">
        <span class="text-muted-foreground">Categoria</span>
        <select v-model.number="receita.categoria_id" :class="campo">
          <option v-for="o in opcoesPrincipal" :key="o.valor" :value="o.valor">{{ o.label }}</option>
        </select>
        <AppUranyxMaquinaProblemas compacto :lista="msgs('categoria_id')" />
      </label>
      <label :id="idCampoMaquina('dificuldade')" class="space-y-1 text-sm">
        <span class="text-muted-foreground">Dificuldade</span>
        <select v-model="receita.dificuldade" :class="campo">
          <option v-for="d in DIFICULDADES_RECEITA_LOCAL" :key="d.valor" :value="d.valor">{{ d.label }}</option>
        </select>
        <AppUranyxMaquinaProblemas compacto :lista="msgs('dificuldade')" />
      </label>
    </div>

    <div :id="idCampoMaquina('categorias_extras')" class="space-y-1 text-sm">
      <span class="text-muted-foreground">Outras categorias (até {{ LIMITES_RECEITA_LOCAL.categorias_extras }}): a máquina também mostra a receita nelas</span>
      <div class="flex flex-wrap items-center gap-1.5">
        <span v-for="(id, i) in receita.categorias_extras" :key="id" class="pill-info inline-flex items-center gap-1">
          {{ nomeCategoria(id) }}
          <button type="button" :aria-label="`Tirar ${nomeCategoria(id)}`" @click="tirarExtra(i)"><X class="size-3" /></button>
        </span>
        <select
          v-if="podeMaisExtra && opcoesExtra.length"
          class="h-8 rounded-md border bg-background px-2 text-sm"
          aria-label="Acrescentar categoria"
          @change="adicionarExtra"
        >
          <option value="">+ outra categoria</option>
          <option v-for="c in opcoesExtra" :key="c.id" :value="c.id">{{ nomeCategoria(c.id) }}</option>
        </select>
        <span v-if="!receita.categorias_extras.length && !(podeMaisExtra && opcoesExtra.length)" class="text-xs text-muted-foreground">nenhuma</span>
      </div>
      <AppUranyxMaquinaProblemas compacto :lista="msgs('categorias_extras', true)" />
    </div>

    <label :id="idCampoMaquina('descricao')" class="block space-y-1 text-sm">
      <span class="flex items-center justify-between text-muted-foreground">
        Descrição <span class="text-xs tabular-nums">{{ receita.descricao.length }}/{{ LIMITES_RECEITA_LOCAL.descricao }}</span>
      </span>
      <textarea v-model="receita.descricao" rows="4" :maxlength="LIMITES_RECEITA_LOCAL.descricao" :class="area" />
      <AppUranyxMaquinaProblemas compacto :lista="msgs('descricao')" />
    </label>
    <label :id="idCampoMaquina('dica_do_chef')" class="block space-y-1 text-sm">
      <span class="flex items-center justify-between text-muted-foreground">
        Dica do chef <span class="text-xs tabular-nums">{{ receita.dica_do_chef.length }}/{{ LIMITES_RECEITA_LOCAL.dica_do_chef }}</span>
      </span>
      <textarea v-model="receita.dica_do_chef" rows="3" :maxlength="LIMITES_RECEITA_LOCAL.dica_do_chef" :class="area" />
      <AppUranyxMaquinaProblemas compacto :lista="msgs('dica_do_chef')" />
    </label>

    <div :id="idCampoMaquina('utensilios')" class="space-y-1.5 text-sm">
      <span class="text-muted-foreground">Utensílios da receita</span>
      <p class="text-xs text-muted-foreground">
        A lista que a máquina mostra antes de começar (é própria: não precisa repetir os dos passos). A espátula está em 221
        das 227 receitas do fornecedor.
      </p>
      <div class="grid gap-1.5 sm:grid-cols-2">
        <label v-for="u in utensiliosOrdenados" :key="u.id" class="flex items-center gap-2 rounded-md border px-2 py-1.5">
          <input
            type="checkbox"
            class="size-4"
            :checked="receita.utensilios.includes(u.id)"
            @change="alternarUtensilio(u.id, ($event.target as HTMLInputElement).checked)"
          />
          <span class="min-w-0 flex-1">
            {{ u.rotulo }}
            <span class="text-xs text-muted-foreground">{{ u.nome }}<template v-if="u.nome_idioma && u.nome_idioma !== u.nome"> · {{ u.nome_idioma }}</template></span>
          </span>
          <span class="text-xs text-muted-foreground tabular-nums" :title="`Em ${u.usos_receita} receitas e ${u.usos_passo} passos`">{{ u.usos_receita }}</span>
        </label>
        <label v-for="id in desconhecidos" :key="`x${id}`" class="flex items-center gap-2 rounded-md border border-dashed px-2 py-1.5">
          <input type="checkbox" class="size-4" checked @change="alternarUtensilio(id, false)" />
          <span>Utensílio nº {{ id }} (fora do catálogo)</span>
        </label>
      </div>
      <p v-if="!utensilios?.length" class="text-xs text-muted-foreground">O catálogo de utensílios não carregou.</p>
      <AppUranyxMaquinaProblemas compacto :lista="msgs('utensilios', true)" />
    </div>
  </section>
</template>
