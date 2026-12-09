<script setup lang="ts">
// App Uranyx › Smart Cooking › editor da receita nossa: um passo. Os campos vêm
// do catálogo de modos da API do app (GET maquina/modos, contrato 2, seção
// 6.1): só os modos liberados; o tempo em h:min:s, a temperatura nos degraus da
// máquina dentro da faixa do modo (mais o "0 – sem aquecer" quando vale), a
// velocidade na faixa, o utensílio pela regra do modo (escondido em
// "nenhum", obrigatório em "obrigatorio"). Trocar de modo põe os campos no
// padrão do modo novo. Quem confere é a API do app: as faixas aqui só não
// deixam digitar fora.
import { ArrowDown, ArrowUp, Copy, ImagePlus, Trash2 } from 'lucide-vue-next'
import {
  aplicarPadraoDoModo, camposDoModo, degrausNaFaixa, hmsParaSegundos, idCampoMaquina, LIMITES_RECEITA_LOCAL,
  modoDoCatalogo, modosLiberados, problemasDoCampo, rotuloModoMaquina, rotuloTemperaturaMaquina, segundosParaHms,
  tempoTexto,
  type CatalogoModosMaquina, type HmsMaquina, type PassoLocalMaquina, type ProblemaReceitaMaquina, type UtensilioMaquina,
} from '~/lib/appUranyx'

const props = withDefaults(defineProps<{
  passo: PassoLocalMaquina
  indice: number
  total: number
  catalogo: CatalogoModosMaquina | null
  utensilios?: UtensilioMaquina[]
  porCampo?: Record<string, ProblemaReceitaMaquina[]>
}>(), { utensilios: () => [], porCampo: () => ({}) })
const emit = defineEmits<{
  (e: 'subir'): void
  (e: 'descer'): void
  (e: 'duplicar'): void
  (e: 'tirar'): void
}>()

const AVISO_FOTO_PASSO = 'A máquina nunca recebeu foto de passo: confira numa máquina de teste.'

const base = computed(() => `porcao.passos.${props.indice}`)
const msgs = (campo?: string) => problemasDoCampo(props.porCampo, campo ? `${base.value}.${campo}` : base.value)

const modo = computed(() => modoDoCatalogo(props.catalogo, props.passo.modo))
const campos = computed(() => camposDoModo(modo.value))
const tem = (k: 'tempo_s' | 'temperatura' | 'velocidade') => campos.value.includes(k)
const faixa = (k: 'tempo_s' | 'temperatura' | 'velocidade') => modo.value?.campos?.[k] ?? null

const opcoesModo = computed(() => {
  const lista = modosLiberados(props.catalogo).map((m) => ({ valor: String(m.codigo), label: rotuloModoMaquina(m) }))
  const atual = props.passo.modo
  if (atual && !lista.some((o) => o.valor === atual)) {
    lista.push({ valor: String(atual), label: `${modo.value?.rotulo ?? props.passo.modo_rotulo ?? atual} (não liberado)` })
  }
  return lista
})

function trocarModo(codigo: string) {
  const m = modoDoCatalogo(props.catalogo, codigo)
  if (m) aplicarPadraoDoModo(props.passo, m)
}

// ─── tempo h:min:s ─────────────────────────────────────────────────────────
const hms = computed(() => segundosParaHms(props.passo.tempo_s))
function definirTempo(parte: keyof HmsMaquina, valor: string) {
  const novo = { ...hms.value, [parte]: valor }
  props.passo.tempo_s = hmsParaSegundos(novo)
}
const faixaTempo = computed(() => {
  const f = faixa('tempo_s')
  if (!f) return ''
  return `de ${tempoTexto(f.min)} a ${tempoTexto(f.max)}${f.zero ? `; 0 = ${f.zero}` : ''}`
})

// ─── temperatura ───────────────────────────────────────────────────────────
const degraus = computed(() => {
  const lista = degrausNaFaixa(props.catalogo, modo.value)
  const atual = props.passo.temperatura
  // Valor fora dos degraus (não deveria): continua visível para a pessoa trocar.
  if (typeof atual === 'number' && tem('temperatura') && !lista.includes(atual)) return [...lista, atual].sort((a, b) => a - b)
  return lista
})
const foraDosDegraus = (t: number) => !degrausNaFaixa(props.catalogo, modo.value).includes(t)

// ─── utensílio ─────────────────────────────────────────────────────────────
const regraUtensilio = computed(() => modo.value?.utensilio?.regra ?? 'opcional')
const utensiliosOrdenados = computed(() => [...(props.utensilios ?? [])].sort((a, b) => a.ordem - b.ordem || a.id - b.id))
const utensilioDesconhecido = computed(() => {
  const id = props.passo.utensilio_id
  return !!id && !(props.utensilios ?? []).some((u) => u.id === id)
})

// O resumo no cabeçalho: "Manual · 1 min · 60 °C · vel. 2".
const resumo = computed(() => {
  const partes: string[] = []
  if (tem('tempo_s')) partes.push(tempoTexto(props.passo.tempo_s))
  if (tem('temperatura')) partes.push(props.passo.temperatura ? `${props.passo.temperatura} °C` : 'sem aquecer')
  if (tem('velocidade')) partes.push(`vel. ${props.passo.velocidade ?? 0}`)
  return partes.join(' · ')
})

const verFoto = ref(!!props.passo.foto)
watch(() => props.passo.foto, (f) => {
  if (f) verFoto.value = true
})

const campo = 'h-8 w-full rounded-md border bg-background px-2 text-sm'
const botao = 'inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40'
</script>

<template>
  <div :id="idCampoMaquina(base)" class="space-y-3 rounded-lg border bg-background p-3">
    <div class="flex flex-wrap items-center gap-2">
      <span class="text-sm font-semibold">Passo {{ indice + 1 }}</span>
      <span v-if="modo" class="pill-muted" :title="modo.device_mode">{{ modo.rotulo }}</span>
      <span v-if="modo && !modo.testado" class="pill-warning" title="Nenhuma receita do fornecedor usa: prove numa máquina de teste. Não publica.">nunca testado</span>
      <span v-if="resumo" class="text-xs text-muted-foreground">{{ resumo }}</span>
      <span class="ml-auto flex items-center gap-0.5">
        <button type="button" :class="botao" :disabled="indice === 0" aria-label="Subir o passo" @click="emit('subir')"><ArrowUp class="size-4" /></button>
        <button type="button" :class="botao" :disabled="indice === total - 1" aria-label="Descer o passo" @click="emit('descer')"><ArrowDown class="size-4" /></button>
        <button type="button" :class="botao" aria-label="Duplicar o passo" title="Duplicar" @click="emit('duplicar')"><Copy class="size-4" /></button>
        <button type="button" :class="botao" aria-label="Tirar o passo" @click="emit('tirar')"><Trash2 class="size-4" /></button>
      </span>
    </div>
    <AppUranyxMaquinaProblemas compacto :lista="msgs()" />

    <div class="grid gap-3 sm:grid-cols-2">
      <label :id="idCampoMaquina(`${base}.modo`)" class="space-y-1 text-sm">
        <span class="text-xs text-muted-foreground">Modo</span>
        <select :value="passo.modo ?? ''" :class="campo" @change="trocarModo(($event.target as HTMLSelectElement).value)">
          <option v-if="!passo.modo" value="" disabled>escolha o modo</option>
          <option v-for="o in opcoesModo" :key="o.valor" :value="o.valor">{{ o.label }}</option>
        </select>
        <span v-if="modo?.descricao" class="block text-xs text-muted-foreground">{{ modo.descricao }}</span>
        <AppUranyxMaquinaProblemas compacto :lista="msgs('modo')" />
      </label>

      <label v-if="regraUtensilio !== 'nenhum'" :id="idCampoMaquina(`${base}.utensilio_id`)" class="space-y-1 text-sm">
        <span class="text-xs text-muted-foreground">Utensílio{{ regraUtensilio === 'obrigatorio' ? '' : ' (opcional)' }}</span>
        <select v-model.number="passo.utensilio_id" :class="campo">
          <option v-if="regraUtensilio !== 'obrigatorio' || !passo.utensilio_id" :value="0" :disabled="regraUtensilio === 'obrigatorio'">
            {{ regraUtensilio === 'obrigatorio' ? 'escolha o utensílio' : 'sem utensílio' }}
          </option>
          <option v-for="u in utensiliosOrdenados" :key="u.id" :value="u.id">{{ u.rotulo }} · {{ u.nome }}</option>
          <option v-if="utensilioDesconhecido" :value="passo.utensilio_id">nº {{ passo.utensilio_id }} (fora do catálogo)</option>
        </select>
        <AppUranyxMaquinaProblemas compacto :lista="msgs('utensilio_id')" />
      </label>
    </div>

    <div v-if="campos.length" class="grid gap-3 sm:grid-cols-3">
      <div v-if="tem('tempo_s')" :id="idCampoMaquina(`${base}.tempo_s`)" class="space-y-1 text-sm">
        <span class="text-xs text-muted-foreground">Tempo (h : min : s)</span>
        <span class="flex items-center gap-1">
          <input :value="hms.h" type="number" min="0" max="24" step="1" class="h-8 w-14 rounded-md border bg-background px-1.5 text-sm" aria-label="Horas" @input="definirTempo('h', ($event.target as HTMLInputElement).value)" />
          <span>:</span>
          <input :value="hms.m" type="number" min="0" max="59" step="1" class="h-8 w-14 rounded-md border bg-background px-1.5 text-sm" aria-label="Minutos" @input="definirTempo('m', ($event.target as HTMLInputElement).value)" />
          <span>:</span>
          <input :value="hms.s" type="number" min="0" max="59" step="1" class="h-8 w-14 rounded-md border bg-background px-1.5 text-sm" aria-label="Segundos" @input="definirTempo('s', ($event.target as HTMLInputElement).value)" />
        </span>
        <span class="block text-xs text-muted-foreground">{{ faixaTempo }}</span>
        <AppUranyxMaquinaProblemas compacto :lista="msgs('tempo_s')" />
      </div>

      <label v-if="tem('temperatura')" :id="idCampoMaquina(`${base}.temperatura`)" class="space-y-1 text-sm">
        <span class="text-xs text-muted-foreground">Temperatura</span>
        <select v-model.number="passo.temperatura" :class="campo">
          <option v-for="t in degraus" :key="t" :value="t">{{ rotuloTemperaturaMaquina(t, faixa('temperatura')) }}{{ foraDosDegraus(t) ? ' (fora dos degraus)' : '' }}</option>
        </select>
        <AppUranyxMaquinaProblemas compacto :lista="msgs('temperatura')" />
      </label>

      <label v-if="tem('velocidade')" :id="idCampoMaquina(`${base}.velocidade`)" class="space-y-1 text-sm">
        <span class="text-xs text-muted-foreground">Velocidade ({{ faixa('velocidade')?.min }} a {{ faixa('velocidade')?.max }})</span>
        <input
          v-model.number="passo.velocidade"
          type="number"
          :min="faixa('velocidade')?.min"
          :max="faixa('velocidade')?.max"
          step="1"
          :class="campo"
        />
        <AppUranyxMaquinaProblemas compacto :lista="msgs('velocidade')" />
      </label>
    </div>

    <label :id="idCampoMaquina(`${base}.descricao`)" class="block space-y-1 text-sm">
      <span class="flex items-center justify-between text-xs text-muted-foreground">
        Descrição <span class="tabular-nums">{{ passo.descricao.length }}/{{ LIMITES_RECEITA_LOCAL.passo_descricao }}</span>
      </span>
      <textarea v-model="passo.descricao" rows="3" :maxlength="LIMITES_RECEITA_LOCAL.passo_descricao" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm" />
      <AppUranyxMaquinaProblemas compacto :lista="msgs('descricao')" />
    </label>

    <div :id="idCampoMaquina(`${base}.foto`)" class="space-y-1">
      <button v-if="!verFoto" type="button" class="inline-flex items-center gap-1 text-xs text-muted-foreground underline" @click="verFoto = true">
        <ImagePlus class="size-3.5" /> foto do passo (opcional)
      </button>
      <template v-else>
        <span class="text-xs text-muted-foreground">Foto do passo (opcional)</span>
        <AppUranyxMaquinaFotoMaquina
          :caminho="passo.foto"
          rotulo="Foto do passo"
          :aviso="AVISO_FOTO_PASSO"
          @update:caminho="(c) => (passo.foto = c)"
        />
      </template>
      <AppUranyxMaquinaProblemas compacto :lista="msgs('foto')" />
    </div>
  </div>
</template>
