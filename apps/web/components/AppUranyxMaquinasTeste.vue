<script setup lang="ts">
// App Uranyx › Smart Cooking: as máquinas de teste (contrato 2, seção 6.13).
// Receita "Em teste" só chega a elas. A lista (nome editável, "Tirar" e se a
// máquina já buscou as listas depois da última mudança), as máquinas vistas
// nos últimos 7 dias com "Tornar de teste", "Incluir pelo MAC" (antes da fase
// 2 o nosso servidor não vê máquina nenhuma) e o "Forçar atualização das
// máquinas" (seção 6.14).
import { FlaskConical, Loader2, Plus, RefreshCw, Trash2 } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { useAppUranyx } from '~/composables/useAppUranyx'
import {
  buscouDepois, dataHora, erroAppUranyx, macMaquina, MAC_MAQUINA,
  type ForcarAtualizacaoMaquina, type MaquinaTeste, type MaquinasTesteMaquina,
} from '~/lib/appUranyx'

const emit = defineEmits<{ (e: 'mudou'): void }>()

const { chamar } = useAppUranyx()
const toasts = useToasts()

const dados = ref<MaquinasTesteMaquina | null>(null)
const carregando = ref(false)
const erro = ref<string | null>(null)
// O device_id que está gravando (incluir, renomear, tirar).
const gravando = ref<string | null>(null)
const forcando = ref(false)

const novoMac = ref('')
const novoNome = ref('')
const erroNovo = ref<string | null>(null)
// Os nomes como estão nos campos (sem salvar ainda).
const nomes = reactive<Record<string, string>>({})

const NOME_MAX = 60

async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    const r = await chamar<MaquinasTesteMaquina>('maquina/maquinas-teste')
    dados.value = {
      maquinas: Array.isArray(r?.maquinas) ? r.maquinas : [],
      vistas: Array.isArray(r?.vistas) ? r.vistas : [],
      tocadas_em: r?.tocadas_em ?? null,
    }
    for (const m of dados.value.maquinas) nomes[m.device_id] = m.nome ?? ''
  } catch (e: any) {
    erro.value = erroAppUranyx(e, 'Não deu para carregar as máquinas de teste').texto
  } finally {
    carregando.value = false
  }
}

const vistasForaDaLista = computed(() => (dados.value?.vistas ?? []).filter((v) => !v.de_teste))
const macNovoNormal = computed(() => macMaquina(novoMac.value))
const macNovoValido = computed(() => MAC_MAQUINA.test(macNovoNormal.value))

function trocarItem(item: MaquinaTeste) {
  if (!dados.value) return
  const i = dados.value.maquinas.findIndex((m) => m.device_id === item.device_id)
  if (i >= 0) dados.value.maquinas.splice(i, 1, item)
  else dados.value.maquinas.push(item)
  nomes[item.device_id] = item.nome ?? ''
}

async function gravar(deviceId: string, nome?: string): Promise<boolean> {
  gravando.value = deviceId
  try {
    const item = await chamar<MaquinaTeste>(`maquina/maquinas-teste/${encodeURIComponent(deviceId)}`, {
      method: 'PUT',
      body: nome === undefined ? {} : { nome: nome.trim().slice(0, NOME_MAX) },
    })
    trocarItem(item)
    return true
  } catch (e: any) {
    const er = erroAppUranyx(e, 'Não deu para gravar a máquina de teste')
    const texto = er.campos.device_id || er.campos.nome || er.texto
    if (deviceId === macNovoNormal.value) erroNovo.value = texto
    toasts.error('Não deu para gravar a máquina de teste', texto)
    return false
  } finally {
    gravando.value = null
  }
}

async function incluir() {
  erroNovo.value = null
  if (!macNovoValido.value) {
    erroNovo.value = 'Use o MAC da máquina: 12 caracteres de 0-9 e A-F, como CCC4B262080D.'
    return
  }
  const mac = macNovoNormal.value
  if (await gravar(mac, novoNome.value)) {
    toasts.success('Máquina de teste incluída', `${mac}: as receitas em teste passam a chegar nela.`)
    novoMac.value = ''
    novoNome.value = ''
    await carregar()
    emit('mudou')
  }
}

async function tornarDeTeste(deviceId: string) {
  if (await gravar(deviceId, '')) {
    toasts.success('Máquina de teste incluída', `${deviceId}: as receitas em teste passam a chegar nela.`)
    await carregar()
    emit('mudou')
  }
}

async function renomear(m: MaquinaTeste) {
  if (gravando.value === m.device_id) return
  const nome = (nomes[m.device_id] ?? '').trim()
  if (nome === (m.nome ?? '')) return
  if (await gravar(m.device_id, nome)) toasts.success('Nome salvo', `${m.device_id}: ${nome || 'sem nome'}`)
}

async function tirar(m: MaquinaTeste) {
  if (!window.confirm(`Tirar ${m.nome || m.device_id} das máquinas de teste? As receitas em teste deixam de chegar nela.`)) return
  gravando.value = m.device_id
  try {
    await chamar(`maquina/maquinas-teste/${encodeURIComponent(m.device_id)}`, { method: 'DELETE' })
    if (dados.value) dados.value.maquinas = dados.value.maquinas.filter((x) => x.device_id !== m.device_id)
    toasts.success('Máquina tirada dos testes', m.nome || m.device_id)
    await carregar()
    emit('mudou')
  } catch (e: any) {
    toasts.error('Não deu para tirar a máquina', erroAppUranyx(e, 'Não deu para tirar a máquina').texto)
  } finally {
    gravando.value = null
  }
}

async function forcar() {
  if (forcando.value) return
  forcando.value = true
  try {
    const r = await chamar<ForcarAtualizacaoMaquina>('maquina/forcar-atualizacao', { method: 'POST' })
    toasts.success('Atualização forçada', `${r?.categorias ?? 0} categorias marcadas: toda máquina busca as listas de novo na próxima conferência.`)
    if (dados.value) dados.value.tocadas_em = r?.quando ?? dados.value.tocadas_em
  } catch (e: any) {
    toasts.error('Não deu para forçar a atualização', erroAppUranyx(e, 'Não deu para forçar a atualização').texto)
  } finally {
    forcando.value = false
  }
}

// "buscou as receitas em …": em âmbar se foi antes da última mudança.
function situacaoBusca(m: MaquinaTeste) {
  return buscouDepois(m.ultima_busca_receitas, dados.value?.tocadas_em)
}

defineExpose({ carregar })

// No fim: o onMounted dos testes roda na hora.
onMounted(() => {
  void carregar()
})
</script>

<template>
  <section class="space-y-3 rounded-xl border bg-card p-4" aria-label="Máquinas de teste">
    <div class="flex flex-wrap items-center gap-2">
      <h2 class="flex items-center gap-1.5 text-sm font-semibold">
        <FlaskConical class="size-4" /> Máquinas de teste
        <span v-if="dados" class="pill-muted tabular-nums">{{ dados.maquinas.length }}</span>
      </h2>
      <span class="text-xs text-muted-foreground">Receita "Em teste" só chega a elas.</span>
      <Button type="button" size="sm" variant="ghost" class="ml-auto" :disabled="carregando" @click="carregar">
        <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> atualizar
      </Button>
    </div>

    <div v-if="erro" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">{{ erro }}</div>
    <p v-if="!dados && carregando" class="text-xs text-muted-foreground">carregando…</p>

    <template v-if="dados">
      <p v-if="!dados.maquinas.length" class="text-xs text-muted-foreground">
        Nenhuma máquina de teste: uma receita em teste não chega a ninguém.
      </p>
      <ul v-else class="divide-y text-sm">
        <li v-for="m in dados.maquinas" :key="m.device_id" class="flex flex-wrap items-center gap-2 py-2">
          <code class="font-mono text-xs">{{ m.device_id }}</code>
          <input
            v-model="nomes[m.device_id]"
            class="h-8 w-48 max-w-full rounded-md border bg-background px-2 text-sm"
            :maxlength="NOME_MAX"
            placeholder="nome (ex.: Bancada SP)"
            :aria-label="`Nome da máquina ${m.device_id}`"
            :disabled="gravando === m.device_id"
            @keydown.enter.prevent="renomear(m)"
            @blur="renomear(m)"
          />
          <span class="text-xs text-muted-foreground">
            <template v-if="m.ultima_chamada">chamou {{ dataHora(m.ultima_chamada) }} · {{ m.chamadas_7d }} em 7 dias<template v-if="m.idiomas_7d.length"> · {{ m.idiomas_7d.join(', ') }}</template></template>
            <template v-else>ainda não chamou o nosso servidor</template>
          </span>
          <span
            v-if="situacaoBusca(m) === 'antes'"
            class="text-xs text-amber-700 dark:text-amber-400"
            :title="`Última mudança: ${dataHora(dados.tocadas_em)}`"
          >buscou as receitas em {{ dataHora(m.ultima_busca_receitas) }}: ainda não buscou desde a última mudança</span>
          <span v-else-if="situacaoBusca(m) === 'depois'" class="text-xs text-emerald-700 dark:text-emerald-400">buscou as receitas em {{ dataHora(m.ultima_busca_receitas) }}</span>
          <span v-else class="text-xs text-muted-foreground">nunca buscou as receitas aqui</span>
          <Button type="button" size="sm" variant="ghost" class="ml-auto" :disabled="gravando === m.device_id" @click="tirar(m)">
            <Loader2 v-if="gravando === m.device_id" class="mr-1 size-4 animate-spin" />
            <Trash2 v-else class="mr-1 size-4" /> Tirar
          </Button>
        </li>
      </ul>

      <div class="space-y-1">
        <span class="text-xs font-medium">Incluir pelo MAC</span>
        <div class="flex flex-wrap items-center gap-2">
          <input
            v-model="novoMac"
            class="h-8 w-40 rounded-md border bg-background px-2 font-mono text-sm"
            placeholder="CCC4B262080D"
            maxlength="17"
            aria-label="MAC da máquina"
            @keydown.enter.prevent="incluir"
          />
          <input v-model="novoNome" class="h-8 w-48 max-w-full rounded-md border bg-background px-2 text-sm" :maxlength="NOME_MAX" placeholder="nome (opcional)" aria-label="Nome da máquina nova" @keydown.enter.prevent="incluir" />
          <Button type="button" size="sm" variant="outline" :disabled="!novoMac.trim() || gravando !== null" @click="incluir">
            <Plus class="mr-1 size-4" /> Incluir
          </Button>
        </div>
        <p v-if="erroNovo" class="text-xs text-red-600 dark:text-red-400">{{ erroNovo }}</p>
      </div>

      <div class="space-y-1">
        <span class="text-xs font-medium">Máquinas vistas (7 dias)</span>
        <p v-if="!dados.vistas.length" class="text-xs text-muted-foreground">
          Nenhuma: até o nosso servidor responder a máquina (fase 2), ele não vê ninguém. Inclua pelo MAC.
        </p>
        <p v-else-if="!vistasForaDaLista.length" class="text-xs text-muted-foreground">Todas as vistas já são de teste.</p>
        <ul v-else class="divide-y text-xs">
          <li v-for="v in vistasForaDaLista" :key="v.device_id" class="flex flex-wrap items-center gap-2 py-1">
            <code class="font-mono">{{ v.device_id }}</code>
            <span class="text-muted-foreground">{{ dataHora(v.ultima_chamada) }} · {{ v.chamadas }} {{ v.chamadas === 1 ? 'chamada' : 'chamadas' }}<template v-if="v.idiomas.length"> · {{ v.idiomas.join(', ') }}</template></span>
            <button type="button" class="ml-auto underline disabled:opacity-50" :disabled="gravando !== null" @click="tornarDeTeste(v.device_id)">Tornar de teste</button>
          </li>
        </ul>
      </div>

      <div class="flex flex-wrap items-center gap-2 border-t pt-3">
        <Button type="button" size="sm" variant="outline" :disabled="forcando" @click="forcar">
          <Loader2 v-if="forcando" class="mr-1 size-4 animate-spin" />
          <RefreshCw v-else class="mr-1 size-4" /> Forçar atualização das máquinas
        </Button>
        <span class="text-xs text-muted-foreground">
          Faz toda máquina buscar as listas de novo na próxima conferência.<template v-if="dados.tocadas_em"> Última mudança: {{ dataHora(dados.tocadas_em) }}.</template>
        </span>
      </div>
    </template>
  </section>
</template>
