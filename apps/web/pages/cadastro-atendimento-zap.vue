<script setup lang="ts">
// Cadastros › Atendimento › Zap (M-731, Harry 10/12/2026, Prévia 138, 3 de 3). Os números do WhatsApp,
// que ficavam no topo da aba "Contas e modo" do Atendimento (que saiu). Só ADMINISTRADOR, como hoje
// (a API dá 404 para os outros; middleware `admin`).
// Pedido do dono: "Plataforma e conta no Zap"; "ativado e desativado não precisa ficar dentro de uma
// célula verde"; "Última leitura, apenas o tempo em aberto em horas, centralize"; "testar conexão…
// botão pequeno".
//
// Colunas (todas centralizadas e com a mesma largura): caixinha | Plataforma | Conta (as duas do
// canal do número: canal_id → GET /api/atendimento/canais) | Número | Conexão ("Ativado"/
// "Desativado"; o motivo de hoje no mouse — lib/atendimentoCadastros, `conexaoTexto`) | Última
// leitura (só as horas desde a última mensagem recebida; "—" se nunca leu) | Erro (só o erro em
// aberto, com a Conexão desativada; resumido como em Contas) | Respostas no mês | Envio ("Ativado"/
// "Desativado", texto simples) | Testar conexão (um botão pequeno, só o símbolo).
// Barra: Buscar número… | Layout (caixinha + Filtrar) | Excel | Atualizar | + Incluir e, à
// direita, Selecionar todos | lixeira | "N números · N selecionados".
// Em cima da tabela, a linha FECHADA "▸ Apps da Meta (N)" com TUDO o que existe hoje — a tela
// "Números do WhatsApp" inteira (components/AtendimentoZapNumeros.vue: cadastrar app, webhook, código
// de verificação, chave secreta, contas e tokens, inscrição, os números de cada conta com Etapa,
// Editar, Pausar, Registrar e PIN, Pausar todos, eventos parados e o pedido de exclusão LGPD). Não se
// perde nada. A tabela daqui usa o que aquela tela leu (`carregou`) e o mesmo "Testar conexão".
// + Incluir abre a linha "Apps da Meta": número novo se cadastra pela conta do WhatsApp ("Procurar
// números" → "Cadastrar este número"). A LIXEIRA fica DESLIGADA, com a explicação: não há rota de
// apagar número (o banco não deixa apagar o número com conversas); parar é Pausar ou a etapa
// Desligado. Ficou como pergunta ao Eduardo.
import { computed, nextTick, reactive, ref } from 'vue'
import { AlertCircle, Download, Loader2, PlugZap, Plus, RefreshCw, Search } from 'lucide-vue-next'
import { notaDaPausa, respostasTexto, type NumeroZap, type TelaZap } from '~/components/AtendimentoZapNumeros.vue'
import { comoLista, erroDaApi, fmtDataHora, plataformaInfo, useRelogio, type Canal } from '~/components/AtendimentoPlataforma.vue'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { useSelecaoLote } from '~/composables/useSelecaoLote'
import { csvDoExcel } from '~/lib/acessoGrupos'
import { CONEXAO_ATIVADA, VAZIO, ativadoTexto, conexaoTexto, dicaDoErro, horasDesde, resumoDoErro } from '~/lib/atendimentoCadastros'
import { isoToday } from '~/lib/date'
import { chaveNome, opcoesDeNomes, passaBusca, passaCaixas, type OpcaoFiltro } from '~/lib/importacaoFiltros'

definePageMeta({
  path: '/cadastros/atendimento-zap',
  middleware: ['atendimento', 'admin'],
})

useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Como ler a tabela',
      itens: [
        { termo: 'Plataforma e Conta', texto: 'as da caixa do número no Atendimento.' },
        { termo: 'Conexão', texto: 'Ativado = o número está na API do WhatsApp funcionando. Passe o mouse para ver o motivo.' },
        { termo: 'Última leitura', texto: 'há quantas horas chegou a última mensagem. "—" = nunca chegou.' },
        { termo: 'Apps da Meta', texto: 'a linha fechada em cima da tabela: o app, o webhook, as chaves, os tokens, a inscrição e o cadastro de cada número, como antes.' },
      ],
    },
  ],
})

type ChaveColuna = 'plataforma' | 'conta' | 'numero' | 'conexao' | 'ultima_leitura' | 'erro' | 'respostas' | 'envio' | 'testar'
const COLUNAS: ReadonlyArray<{ chave: ChaveColuna; rotulo: string }> = [
  { chave: 'plataforma', rotulo: 'Plataforma' },
  { chave: 'conta', rotulo: 'Conta' },
  { chave: 'numero', rotulo: 'Número' },
  { chave: 'conexao', rotulo: 'Conexão' },
  { chave: 'ultima_leitura', rotulo: 'Última leitura' },
  { chave: 'erro', rotulo: 'Erro' },
  { chave: 'respostas', rotulo: 'Respostas no mês' },
  { chave: 'envio', rotulo: 'Envio' },
  { chave: 'testar', rotulo: 'Testar conexão' },
]
const DICA_LIXEIRA = 'Desligada por enquanto: ainda não existe como tirar um número do cadastro (o banco não deixa apagar o número que tem conversas). Para parar, use Pausar envio ou a etapa Desligado em Apps da Meta. O Eduardo decide como deve ser.'
const DICA_INCLUIR = 'Abre Apps da Meta: número novo se cadastra pela conta do WhatsApp ("Procurar números" → "Cadastrar este número").'

type ZapExposto = {
  carregar: () => Promise<void>
  testar: (n: NumeroZap) => Promise<void>
  mexe: boolean
  ocupado: string | null
  carregando: boolean
}

const { api } = useApi()
const auth = useAuthStore()
const ehAdmin = useIsAdmin()
// Quem MEXE no Zap: o admin que mexe na caixa (ATENDIMENTO_USUARIOS), como em "Contas e modo".
const isAdmin = computed(() => auth.user?.atendimento_mexe === true && ehAdmin.value)
const agora = useRelogio()

const zap = ref<ZapExposto | null>(null)
const tela = ref<TelaZap | null>(null)
const canais = ref<Canal[]>([])
const erroCanais = ref<string | null>(null)
const carregandoCanais = ref(false)

async function carregarCanais() {
  carregandoCanais.value = true
  erroCanais.value = null
  try {
    canais.value = comoLista<Canal>(await api<unknown>('/api/atendimento/canais'), 'canais')
  } catch (e: any) {
    erroCanais.value = erroDaApi(e, 'Não consegui carregar a plataforma e a conta dos números').texto
  } finally {
    carregandoCanais.value = false
  }
}
onMounted(carregarCanais)
const carregando = computed(() => carregandoCanais.value || !!zap.value?.carregando)

const canalDe = (n: NumeroZap) => (n.canal_id ? canais.value.find((c) => c.id === n.canal_id) : undefined)
const nomePlataforma = (codigo: string | null | undefined) => (codigo ? plataformaInfo(codigo).nome : '')

function textoDaCelula(n: NumeroZap, coluna: ChaveColuna): string {
  switch (coluna) {
    case 'plataforma': return nomePlataforma(canalDe(n)?.plataforma)
    case 'conta': return canalDe(n)?.conta || ''
    case 'numero': return n.display_phone_number || ''
    case 'conexao': return conexaoTexto(n.conexao?.codigo)
    case 'ultima_leitura': return horasDesde(n.ultimo_recebido_em, agora.value)
    case 'erro': return erroDoNumeroEmAberto(n) ? resumoDoErro(n.ultimo_erro) : ''
    case 'respostas': return (n.respostas_mes ?? 0).toLocaleString('pt-BR')
    case 'envio': return ativadoTexto(n.envio_ligado)
    case 'testar': return ''
  }
}
// O erro do número só está EM ABERTO com a Conexão desativada (a saúde de hoje — zap_saude.conexao —,
// não a data da última mensagem: a mesma régua de Contas, conferida na tela logada em 10/12/2026). Com a
// Conexão ativada o erro guardado já passou: "—" na coluna e, no mouse, "Já passou".
const erroDoNumeroEmAberto = (n: NumeroZap) =>
  !CONEXAO_ATIVADA.includes(String(n.conexao?.codigo ?? '')) && !!String(n.ultimo_erro ?? '').trim()
const dicaDoErroDoNumero = (n: NumeroZap) =>
  dicaDoErro({ ultimo_erro: n.ultimo_erro, ultimo_erro_em: n.ultimo_erro_em, ultimo_ok_em: n.ultimo_recebido_em }, erroDoNumeroEmAberto(n), agora.value)
function tituloDaCelula(n: NumeroZap, coluna: ChaveColuna): string | undefined {
  switch (coluna) {
    case 'numero': return n.nome_na_barra || n.verified_name || undefined
    case 'conexao': return n.conexao?.frase || undefined
    case 'ultima_leitura': return n.ultimo_recebido_em ? fmtDataHora(n.ultimo_recebido_em) : undefined
    case 'erro': return dicaDoErroDoNumero(n) || undefined
    case 'respostas': return respostasTexto(n)
    case 'envio': return notaDaPausa(n, n.envio_pausa_em ? fmtDataHora(n.envio_pausa_em) : '') || undefined
    default: return undefined
  }
}

const AZ = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' })
const todos = computed(() => [...(tela.value?.numeros || [])].sort((a, b) =>
  AZ.compare(textoDaCelula(a, 'plataforma'), textoDaCelula(b, 'plataforma'))
  || AZ.compare(textoDaCelula(a, 'conta'), textoDaCelula(b, 'conta'))
  || AZ.compare(a.display_phone_number || '', b.display_phone_number || '')
  || AZ.compare(a.id, b.id)))

// ── colunas (Layout) ─────────────────────────────────────────────────────────
const CHAVE_OCULTAS = 'cadastros.atendimento.zap.colunasOcultas'
const colunasOcultas = ref<string[]>([])
const ordem = useOrdemColunas(COLUNAS, { chave: 'cadastros.atendimento.zap.colunasOrdem' })
const colunasOrdenadas = ordem.lista
const cabecalhoDaColuna = ordem.cabecalho
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
})

// ── busca e "Filtrar" ────────────────────────────────────────────────────────
const busca = ref('')
const filtros = reactive<Record<string, string[]>>({})
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, c.chave === 'testar' ? [] : opcoesDeNomes(todos.value.map((n) => textoDaCelula(n, c.chave)))]),
) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
const visiveis = computed(() => todos.value.filter((n) =>
  passaBusca([n.display_phone_number, n.display_phone_number?.replace(/\D/g, ''), n.nome_na_barra, n.verified_name, canalDe(n)?.conta], busca.value)
  && COLUNAS.every((col) => col.chave === 'testar' || passaCaixas(chaveNome(textoDaCelula(n, col.chave)), filtros[col.chave], opcoes.value[col.chave] ?? []))))

// ── seleção (a peça da M-550) com a lixeira desligada ────────────────────────
const selecao = useSelecaoLote<NumeroZap>({
  itens: visiveis,
  idDe: (n) => n.id,
  nomeDe: (n) => n.display_phone_number || n.id,
  singular: 'número',
  plural: 'números',
  genero: 'o',
  limparAo: [busca, () => JSON.stringify(filtros)],
  podeMarcar: true,
  excluir: {
    pode: false,
    dica: DICA_LIXEIRA,
    // Nunca chamada (pode: false): não há rota de apagar número.
    umPorUm: async () => { throw new Error(DICA_LIXEIRA) },
  },
})
function atualizar() {
  selecao.limpar()
  void carregarCanais()
  return zap.value?.carregar()
}

// ── Testar conexão: o mesmo da tela de Apps da Meta (o resultado aparece lá e num aviso) ──
const testando = (n: NumeroZap) => zap.value?.ocupado === `testar:${n.id}`
function testar(n: NumeroZap) {
  return zap.value?.testar(n)
}

// ── + Incluir: abre a linha "Apps da Meta" ───────────────────────────────────
const appsAbertos = ref(false)
const appsEl = ref<HTMLDetailsElement | null>(null)
async function incluir() {
  appsAbertos.value = true
  await nextTick()
  appsEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

// ── Excel: o que está na tela (sem a coluna do botão) ────────────────────────
function baixarExcel() {
  const colunas = colunasVisiveis.value.filter((c) => c.chave !== 'testar')
  if (!colunas.length || !visiveis.value.length) return
  const linhas: string[][] = [
    colunas.map((c) => c.rotulo),
    ...visiveis.value.map((n) => colunas.map((c) => textoDaCelula(n, c.chave) || VAZIO)),
  ]
  const url = URL.createObjectURL(new Blob([csvDoExcel(linhas)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-atendimento-zap-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- O topo de Cadastros: o título, as três fileiras (Cadastros › Atendimento › Zap) e a barra. -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <template #barra>
        <div class="relative min-w-[180px] max-w-xs flex-1" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="busca"
            type="text"
            autocomplete="off"
            placeholder="Buscar número…"
            aria-label="Buscar número"
            class="h-7 w-full rounded border border-input bg-background py-0 pl-7 pr-2 text-sm"
          />
        </div>
        <LayoutColunasMenu v-model:ocultas="colunasOcultas" :colunas="colunasOrdenadas" :filtros="filtros" :opcoes="opcoes" :ordem="ordem" @filtrar="filtrar" />
        <button type="button" class="btn btn-sm h-7 py-0" :disabled="!visiveis.length" title="Baixar o que está na tela (linhas filtradas e colunas visíveis)" data-acao="excel" @click="baixarExcel">
          <Download class="mr-1 h-4 w-4" /> Excel
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <button type="button" class="btn btn-sm h-7 py-0" :disabled="!zap?.mexe" :title="zap?.mexe ? DICA_INCLUIR : 'Só o administrador que mexe no atendimento, com o cadastro do Zap ligado no servidor'" data-acao="incluir" @click="incluir">
          <Plus class="mr-1 h-4 w-4" /> Incluir
        </button>
        <SelecaoLoteBarra :selecao="selecao" />
      </template>
    </CadastrosTopo>

    <div v-if="erroCanais" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erroCanais }}
      <button type="button" class="ml-2 text-xs underline" @click="carregarCanais">tentar de novo</button>
    </div>

    <!-- ▸ Apps da Meta (N): fechada; dentro, a tela "Números do WhatsApp" inteira, como era. -->
    <details ref="appsEl" class="rounded border-[0.75px] bg-background px-3 py-2" data-apps-da-meta :open="appsAbertos" @toggle="appsAbertos = ($event.target as HTMLDetailsElement).open">
      <summary class="cursor-pointer select-none text-sm font-medium" data-apps-da-meta-titulo>Apps da Meta ({{ tela?.apps.length ?? 0 }})</summary>
      <div class="pt-3">
        <AtendimentoZapNumeros ref="zap" :pode-mexer="isAdmin" @carregou="(t: TelaZap) => (tela = t)" />
      </div>
    </details>

    <!-- Tabela no padrão do tema (.tabela-padrao): as colunas centralizadas e com a mesma largura. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))]" data-tabela-numeros>
      <table class="tabela-padrao w-full min-w-[960px] table-fixed border-collapse">
        <colgroup>
          <col class="w-8" data-coluna="selecao" />
          <col v-for="c in colunasVisiveis" :key="c.chave" :data-coluna="c.chave" />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-[5px] text-center"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!visiveis.length">
            <td :colspan="colunasVisiveis.length + 1" class="py-6 text-center text-muted-foreground">
              <template v-if="!tela"><Loader2 class="mr-1.5 inline size-4 animate-spin" />Carregando...</template>
              <template v-else-if="!tela.numeros.length">Nenhum número cadastrado ainda — o cadastro é em Apps da Meta.</template>
              <template v-else>Nenhuma linha</template>
            </td>
          </tr>
          <tr v-for="n in visiveis" :key="n.id" :data-linha="n.id">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao">
              <SelecaoLoteCaixa :selecao="selecao" :item="n" />
            </td>
            <td
              v-for="col in colunasVisiveis"
              :key="col.chave"
              class="h-[34px] truncate whitespace-nowrap px-2 py-0 text-center tabular-nums"
              :data-celula="col.chave"
              :title="tituloDaCelula(n, col.chave)"
            >
              <button
                v-if="col.chave === 'testar'"
                type="button"
                class="inline-flex size-6 items-center justify-center rounded border border-input bg-background hover:bg-muted disabled:opacity-50"
                :disabled="!zap?.mexe || testando(n)"
                :title="zap?.mexe ? 'Testar conexão' : 'Só o administrador que mexe no atendimento, com o cadastro do Zap ligado no servidor'"
                :aria-label="`Testar conexão de ${n.display_phone_number}`"
                data-acao="testar"
                @click="testar(n)"
              >
                <Loader2 v-if="testando(n)" class="size-3.5 animate-spin" />
                <PlugZap v-else class="size-3.5" />
              </button>
              <template v-else>{{ textoDaCelula(n, col.chave) || VAZIO }}</template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
