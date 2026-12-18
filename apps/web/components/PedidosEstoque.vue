<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { ChevronDown, Download, RefreshCw, Search } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { isoToday } from '~/lib/date'
import { avisoEtiquetaRestrita, corteTitulo, periodoExpedicao, podeImprimirEtiqueta, previsaoDia } from '~/lib/expedicaoPedido'
import { erroLinkMega } from '~/lib/linkMega'
import { gerarXlsx, TIPO_XLSX } from '~/lib/planilhaXlsx'

const props = defineProps<{ usuarioId: string }>()
const colunasOperacionais = [
  { chave: 'pedido_marketplace', rotulo: 'Pedido marketplace' },
  { chave: 'data_envio', rotulo: 'Data de envio' },
  { chave: 'loja', rotulo: 'Conta' },
  { chave: 'cliente', rotulo: 'Cliente' },
  { chave: 'status', rotulo: 'Situação' },
  { chave: 'produto', rotulo: 'Produto' },
  { chave: 'sku', rotulo: 'SKU' },
  { chave: 'tag', rotulo: 'Tag de estoque' },
  { chave: 'quantidade', rotulo: 'Quantidade' },
  { chave: 'disponivel', rotulo: 'Saldo disponível' },
  { chave: 'ship_deadline', rotulo: 'Horário de corte' },
  { chave: 'etiqueta_em', rotulo: 'Etiqueta' },
  { chave: 'etiqueta_impressa_em', rotulo: 'Impressão' },
  { chave: 'enviado_em', rotulo: 'Envio' },
  { chave: 'previsao_impressa_em', rotulo: 'Previsão impressa' },
  { chave: 'video', rotulo: 'Vídeo' },
  { chave: 'observacao', rotulo: 'Observação' },
  { chave: 'etiqueta_disponivel', rotulo: 'Imprimir etiqueta' },
  { chave: 'chamado_atraso', rotulo: 'Chamado' },
] as const
type Campo = typeof colunasOperacionais[number]['chave']
type Video = { link: string; salvo_em?: string | null; salvo_por?: string | null }
type Chamado = { chamado?: string | null; resolvido?: boolean; canal?: string | null; status?: string | null; motivo?: string | null }
type Item = Partial<Record<Exclude<Campo, 'video' | 'chamado_atraso' | 'etiqueta_disponivel' | 'quantidade' | 'disponivel'>, string | null>> & {
  quantidade?: number | null
  disponivel?: number | null
  // O nº de hoje do pedido (sem coluna própria): a Marketplace usa quando falta o da plataforma.
  pedido_bling?: string | null
  id: string
  etiqueta_disponivel?: boolean
  etiqueta_restrita?: boolean
  estoque_compartilhado?: boolean
  nf_caixa?: boolean
  video?: Video | null
  pede_video?: boolean
  chamado_atraso?: Chamado | null
  flex?: boolean
  flex_saida?: { cidade?: string; lote?: string } | null
  ship_deadline_agenda?: { vendido_ate: string; envie_ate: string } | null
}
type Pagina = { colunas: string[]; data: Item[]; sem_layout?: boolean }

const { api } = useApi()
const inicio = ref(isoToday())
const fim = ref(inicio.value)
const periodo = computed(() => periodoExpedicao(inicio.value, fim.value))
const busca = ref('')
const pagina = shallowRef<Pagina | null>(null)
const carregando = ref(false)
const erro = ref('')
let consulta: AbortController | null = null
let timer: ReturnType<typeof setInterval> | undefined

async function atualizar() {
  consulta?.abort()
  const atual = new AbortController()
  consulta = atual
  erro.value = ''
  carregando.value = true
  try {
    const resposta = await api<Pagina>('/api/estoque/pedidos/operacao', {
      query: { data_inicio: periodo.value.inicio, data_fim: periodo.value.fim }, signal: atual.signal,
    })
    if (atual.signal.aborted) return
    if (!Array.isArray(resposta?.colunas) || !Array.isArray(resposta?.data)) throw Error()
    pagina.value = resposta
  } catch (e: any) {
    if (atual.signal.aborted) return
    pagina.value = null
    const codigo = e?.data?.detail?.code
    erro.value = codigo === 'catalogo_estoque_indisponivel' ? 'O catálogo de estoque está indisponível. Tente atualizar novamente.'
      : (e?.statusCode ?? e?.status) === 403 ? 'Seu acesso a estes pedidos foi encerrado.'
      : 'Não foi possível carregar os pedidos. Tente atualizar novamente.'
  } finally {
    if (!atual.signal.aborted) carregando.value = false
  }
}
function atualizarSeVisivel() {
  if (!document.hidden && !carregando.value) void atualizar()
}
watch([inicio, fim], () => { pagina.value = null; void atualizar() })
onMounted(() => {
  void atualizar()
  timer = setInterval(atualizarSeVisivel, 60_000)
  document.addEventListener('visibilitychange', atualizarSeVisivel)
})
onBeforeUnmount(() => {
  consulta?.abort()
  clearInterval(timer)
  document.removeEventListener('visibilitychange', atualizarSeVisivel)
})

// As preferências ordenam e ocultam apenas as colunas concedidas nesta resposta.
const prefixo = `pedidos.estoque.${props.usuarioId}`
const ordem = useOrdemColunas(colunasOperacionais, { chave: `${prefixo}.ordem` })
const permitidas = computed(() => ordem.lista.value.filter(c => pagina.value?.colunas.includes(c.chave)))
const ocultas = ref<Campo[]>([])
onMounted(() => {
  try {
    const salvas: unknown = JSON.parse(localStorage.getItem(`${prefixo}.ocultas`) || '[]')
    if (Array.isArray(salvas)) ocultas.value = colunasOperacionais.filter(c => salvas.includes(c.chave)).map(c => c.chave)
  } catch { /* o layout desta visita também funciona sem armazenamento */ }
  watch(ocultas, valor => {
    try { localStorage.setItem(`${prefixo}.ocultas`, JSON.stringify(valor)) } catch { /* só nesta visita */ }
  })
})
function mostrar(campo: Campo, visivel: boolean) {
  ocultas.value = visivel ? ocultas.value.filter(k => k !== campo) : [...ocultas.value, campo]
}
const visiveis = computed(() => pagina.value?.sem_layout ? colunasOperacionais.filter(c => pagina.value?.colunas.includes(c.chave)) : permitidas.value.filter(c => !ocultas.value.includes(c.chave)))
const situacoes: Record<string, string> = { enviado: 'Enviado', nao_enviado: 'Não enviado', previsao: 'Previsão' }
const formatoHora = new Intl.DateTimeFormat('pt-BR', {
  timeZone: 'America/Sao_Paulo', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit',
})
function dataHora(valor?: string | number | null) {
  if (!valor) return '—'
  const data = new Date(valor)
  return Number.isFinite(data.getTime()) ? formatoHora.format(data) : '—'
}
function linkVideo(video?: Video | null) {
  const link = video?.link?.trim()
  return link && !erroLinkMega(link) ? (/^https?:\/\//i.test(link) ? link : `https://${link}`) : ''
}
function chamado(info?: Chamado | null) {
  if (!info) return '—'
  if (info.resolvido) return 'Encerrado'
  if (info.chamado) return `Nº ${info.chamado}`
  if (info.canal !== 'robo') return 'Abrir manualmente'
  if (info.status === 'pendente') return 'Robô na fila'
  return info.status === 'falhou' ? 'Falha do robô' : 'Robô'
}
function videoTitulo(video: Video | null | undefined) {
  return video ? [video.salvo_em ? dataHora(video.salvo_em) : '', video.salvo_por].filter(Boolean).join(' · ') : ''
}
function statusEnvio(item: Item) {
  if (item.status === 'previsao') return previsaoDia(item) === 'amanha' ? 'Previsão · amanhã' : 'Previsão · hoje'
  return item.status ? (situacoes[item.status] || item.status) : '—'
}
function dica(item: Item, campo: Campo) {
  if (campo === 'ship_deadline' && item.ship_deadline && item.status !== 'enviado') return corteTitulo(item)
  const saida = item.flex_saida
  if (campo === 'loja' && item.flex && saida?.cidade && saida.lote) return `Envio Flex de ${saida.cidade}, estoque .${saida.lote}.`
}
function dicaEtiqueta(item: Item) {
  const texto = ['Selecionar a etiqueta na operação do pedido.']
  if (item.estoque_compartilhado) texto.push('Confira o estoque compartilhado antes de imprimir.')
  if (item.nf_caixa) texto.push('A última página da impressão vai dentro da caixa.')
  return texto.join(' ')
}
function celula(item: Item, campo: Campo): string | number {
  if (campo === 'video') return linkVideo(item.video) ? 'Ver vídeo' : item.pede_video ? 'Vídeo obrigatório' : '—'
  if (campo === 'chamado_atraso') return chamado(item.chamado_atraso)
  if (campo === 'etiqueta_disponivel') {
    if (item.etiqueta_restrita) return avisoEtiquetaRestrita
    return podeImprimirEtiqueta(item) ? 'Disponível' : 'Aguardando'
  }
  if (campo === 'enviado_em') return item.status === 'enviado' ? (item.enviado_em ? dataHora(item.enviado_em) : 'Enviado') : statusEnvio(item)
  if (campo === 'ship_deadline') return item.status === 'enviado' ? '—' : dataHora(item.ship_deadline)
  if (campo === 'previsao_impressa_em') return item.status === 'previsao' ? dataHora(item.previsao_impressa_em) : '—'
  if (campo === 'etiqueta_em' || campo === 'etiqueta_impressa_em') return dataHora(item[campo])
  if (campo === 'pedido_marketplace') return item.pedido_marketplace || item.pedido_bling || '—'
  const valor = item[campo]
  if (valor == null || valor === '') return '—'
  if (typeof valor === 'number') return valor
  if (campo === 'status') return statusEnvio(item)
  if (campo === 'data_envio') return valor.slice(0, 10).split('-').reverse().join('/')
  if (campo === 'loja' && item.flex) return `${valor} · Flex`
  return valor
}
// 09/12/2026 (Marco): a Operação saiu de dentro de Pedidos; o atalho abre a aba Pedidos do Controle de Estoque.
function caminhoOperacao(item?: Item) {
  const params = new URLSearchParams({ aba: 'pedidos', data_inicio: periodo.value.inicio, data_fim: periodo.value.fim })
  const numero = item?.pedido_marketplace || item?.pedido_bling
  if (numero) params.set('pedido', String(numero))
  return `/controle-estoque?${params}`
}
const linhas = computed(() => {
  if (!permitidas.value.length) return []
  const itens = pagina.value?.data || []
  const termo = busca.value.trim().toLocaleLowerCase('pt-BR')
  // O nº de hoje também acha o pedido (ex.: "314711" acha o 2612162AWPSD54), mesmo sem coluna própria.
  return termo
    ? itens.filter(item => (item.pedido_bling || '').toLocaleLowerCase('pt-BR').includes(termo)
      || permitidas.value.some(c => String(celula(item, c.chave)).toLocaleLowerCase('pt-BR').includes(termo)))
    : itens
})
const quantidadePedidos = computed(() => {
  if (!pagina.value?.colunas.includes('pedido_bling')) return null
  return new Set(linhas.value.map(item => item.pedido_bling).filter(Boolean)).size
})
function excel() {
  if (!visiveis.value.length || !linhas.value.length) return
  const dados = [visiveis.value.map(c => c.rotulo), ...linhas.value.map(item => visiveis.value.map(c => celula(item, c.chave)))]
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([gerarXlsx(dados, 'Pedidos') as BlobPart], { type: TIPO_XLSX }))
  link.download = `pedidos-estoque-${periodo.value.inicio}-${periodo.value.fim}.xlsx`
  link.click()
  URL.revokeObjectURL(link.href)
}
</script>

<template>
  <section class="space-y-3" aria-label="Lista de pedidos do estoque">
    <div class="flex flex-wrap items-center gap-2 text-xs">
      <label class="relative">
        <Search class="absolute left-2 top-2 size-3.5 text-muted-foreground" />
        <input v-model="busca" type="search" class="h-8 w-64 rounded-md border bg-background pl-7 pr-2" placeholder="Buscar pedido, SKU ou produto..." aria-label="Buscar nos pedidos">
      </label>
      <label class="flex items-center gap-1">Expedição de <input v-model="inicio" type="date" class="h-8 rounded-md border bg-background px-2" aria-label="Expedição de"></label>
      <label class="flex items-center gap-1">até <input v-model="fim" type="date" class="h-8 rounded-md border bg-background px-2" aria-label="Expedição até"></label>
      <PopoverRoot v-if="!pagina?.sem_layout">
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm h-8" :disabled="!permitidas.length">Layout <ChevronDown class="ml-1 size-3" /></button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent align="start" :side-offset="4" :collision-padding="8" class="z-[70] max-h-[var(--reka-popover-content-available-height)] w-60 overflow-y-auto rounded-md border bg-background p-2 shadow-lg">
            <div class="flex items-center gap-2 border-b pb-1.5 text-xs text-primary">
              <button type="button" @click="ocultas = []">Marcar todas</button>
              <button type="button" @click="ocultas = permitidas.map(c => c.chave)">Limpar</button>
              <button type="button" @click="ordem.original()">Ordem original</button>
            </div>
            <div>
              <div v-for="c in permitidas" :key="c.chave" :data-ordem-item="c.chave" :class="ordem.classe(c.chave)" :style="ordem.estilo(c.chave)">
                <div class="ordem-linha flex h-7 items-center gap-2 rounded px-1 hover:bg-muted/50" @pointerdown="ordem.pegar(c.chave, $event)">
                  <span class="ordem-alca" :title="ordem.dica" aria-hidden="true" />
                  <label class="flex flex-1 items-center gap-2 text-xs">
                    <input type="checkbox" class="accent-primary" :checked="!ocultas.includes(c.chave)" @change="mostrar(c.chave, ($event.target as HTMLInputElement).checked)">
                    {{ c.rotulo }}
                  </label>
                </div>
              </div>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <button type="button" class="btn btn-sm h-8" :disabled="!linhas.length || !visiveis.length" @click="excel"><Download class="mr-1 size-3.5" /> Excel</button>
      <button type="button" class="btn btn-primary btn-sm h-8" :disabled="carregando" @click="atualizar"><RefreshCw class="mr-1 size-3.5" /> Atualizar</button>
      <NuxtLink class="btn btn-sm h-8" :to="caminhoOperacao()" title="Separação, impressão de etiquetas e registro de vídeos">Operar pedidos</NuxtLink>
      <span v-if="pagina" class="ml-auto text-muted-foreground" aria-label="Contagem da lista">
        <template v-if="quantidadePedidos !== null">{{ quantidadePedidos }} {{ quantidadePedidos === 1 ? 'pedido' : 'pedidos' }} · </template>
        {{ linhas.length }} {{ linhas.length === 1 ? 'item' : 'itens' }}
      </span>
    </div>
    <p v-if="erro" role="alert" class="text-sm text-destructive">
      {{ erro }}
    </p>
    <p v-else-if="!pagina" role="status" class="text-sm text-muted-foreground">Carregando pedidos…</p>
    <p v-else-if="!visiveis.length" class="text-sm text-muted-foreground">{{ permitidas.length ? 'Selecione as colunas em Layout.' : 'Nenhuma coluna disponível para este acesso.' }}</p>
    <div v-else class="overflow-x-auto rounded-md border">
      <table class="grid-table w-full text-xs" aria-label="Pedidos do estoque">
        <thead class="bg-muted"><tr>
          <th v-for="c in visiveis" :key="c.chave" v-bind="pagina?.sem_layout ? {} : ordem.cabecalho(c.chave)" scope="col" class="whitespace-nowrap px-3 py-2 text-left">{{ c.rotulo }}</th>
        </tr></thead>
        <tbody class="divide-y">
          <tr v-for="item in linhas" :key="item.id" class="hover:bg-muted/40">
            <td v-for="c in visiveis" :key="c.chave" class="px-3 py-2">
              <a v-if="c.chave === 'video' && linkVideo(item.video)" :href="linkVideo(item.video)" target="_blank" rel="noopener noreferrer" :title="videoTitulo(item.video)" class="text-primary underline">Ver vídeo</a>
              <NuxtLink v-else-if="c.chave === 'video' && item.pede_video" :to="caminhoOperacao(item)" class="text-primary underline">Vídeo obrigatório</NuxtLink>
              <NuxtLink v-else-if="c.chave === 'etiqueta_disponivel' && podeImprimirEtiqueta(item)" :to="caminhoOperacao(item)" class="text-primary underline" :title="dicaEtiqueta(item)">Imprimir etiqueta</NuxtLink>
              <NuxtLink v-else-if="c.chave === 'chamado_atraso' && item.chamado_atraso" :to="caminhoOperacao(item)" class="text-primary underline" :title="item.chamado_atraso.motivo || undefined">{{ chamado(item.chamado_atraso) }}</NuxtLink>
              <span v-else :title="dica(item, c.chave)">{{ celula(item, c.chave) }}</span>
            </td>
          </tr>
          <tr v-if="!linhas.length"><td :colspan="visiveis.length" class="p-4 text-center text-muted-foreground">Nenhum item para este filtro.</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
