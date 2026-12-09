<script setup lang="ts">
// Importação — controle de pedidos de importação de malas (China).
//
// Três abas:
//   * Mala      — planilha principal de SKUs × lotes. Cada lote vira
//                 um par de colunas (qtd + total computado).
//   * Resumo    — lançamentos financeiros (lotes fechados + lançamentos
//                 avulsos). Ajustes manuais de frete NÃO entram aqui —
//                 vivem só na aba Frete. Linha de total no rodapé.
//   * Reposição — virou coluna da aba Mala (02/11/2026); o prazo da conta
//                 ("Reposição [N] dias") fica na barra de filtros (M-4).
//
// V1 caveats:
//   * Estoque (estoque_bling) e 30d (vendas_30d) vêm do Bling pela API,
//     só leitura; a Reposição é calculada aqui (utils/reposicao.ts).
//
// M-279 (02/12/2026): as linhas da sub-aba Importação vêm do Estoque (o
// servidor cria a que falta, M-270): Descrição, Produto modelo, Produto
// modelo fabricante, Cor, Código e Custo são só leitura; saíram o "Criar
// produto", a coluna Bling (Enviar), a lixeira do produto e o Recarregar.
// O cabeçalho tem 2 linhas (nome do lote | Quant…); o resto dos dados do
// lote fica no painel do lote (M-275), que o nome do lote abre e fecha. A
// tela se relê sozinha a cada 60 s (releituraAutomatica).
//
// M-281 (02/12/2026): barra nova da sub-aba Importação — [Buscar por SKU ou
// nome...] [Estoque ▾] [Layout ▾] [Excel ▾] "Reposição [N] dias" "68 produtos
// · 3 lotes" e, à direita, [+ Criar lote]. O Layout esconde colunas (fica
// neste navegador) e tem "Filtrar" por Produto modelo, Produto modelo
// fabricante, Cor, Custo, Estoque, 30d e Reposição (as regras em
// lib/importacaoFiltros.ts; as caixas em components/ImportacaoCaixas.vue). O
// Excel ▾ baixa a lista da tela (.xlsx feito aqui) ou um lote (o de antes).
// Saíram "mostrar lotes fechados", "reposição:" e, do alto, "Exportar lote…"
// e "Excel".
//
// M-275 (02/12/2026): o painel do lote (components/ImportacaoLotePainel.vue), à
// direita da grade, abre e fecha pelo nome do lote no cabeçalho. Lá estão os
// dados e as funções do lote que estavam no cabeçalho (DUIMP e o PDF dela,
// datas, Fechar lote/Reabrir, valores, Simulação, Transportadora…Adicional,
// pagamento, entrada de estoque e Excluir lote), com as janelas do PDF
// (ImportacaoLotePdf.vue) e do pagamento (ImportacaoLotePagamento.vue). A página
// só abre e fecha o painel e põe na lista o que ele devolve.
//
// M-280 (02/12/2026): aba "Lote (14)" à direita de Mala, com o resumo de todos
// os lotes (Celular, Eletro e Mala) em components/ImportacaoLotes.vue (título
// "Lote", barra, tabela com o Total e o painel do lote). Endereço ?cat=lote, sem
// ser departamento: nenhuma rota recebe categoria=lote (abaLote). O número da aba
// é o totais.lotes de GET /lotes/resumo, lido com os outros contadores (sem
// número se falhar); com a aba aberta, quem lê é o componente.
//
// M-409 (03/12/2026): no enquadramento da Tabela de Preços — "Importação" em cima
// de tudo (PageHeader), em todas as abas; as duas fileiras de abas sem símbolo nem
// contagem; a página sem recuo próprio; a barra numa linha, com o "+ Criar lote" e
// a contagem logo depois do prazo.
//
// M-410 (03/12/2026): o Layout ganhou "Lote" (as colunas dos lotes em aberto), com
// "Filtrar" pelos lotes em aberto: só as colunas e os produtos dos marcados.
// M-668 (08/12/2026): isso passou para o botão "Lotes ▾" da barra, logo depois do
// Estoque (qualquer lote, aberto ou fechado, e a Situação Aberto/Fechado); "Lote" e
// "Lotes fechados" saíram do Layout.
//
// M-411 (03/12/2026): Resumo, Cotação e Frete com a barra e a tabela no lugar e no
// padrão da sub-aba Importação; datas em dd/mm/aaaa.
//
// M-473 (04/12/2026): a ordem das 8 colunas do Layout (de Produto modelo a Reposição)
// muda arrastando a linha no menu, com a peça comum (composables/useOrdemColunas.ts).
//
// M-519 (06/12/2026): Celular, Eletro e Mala só com os produtos Simples de Compras = Sim
// (o interruptor do Produtos 2, M-518); a regra é do servidor (GET /products e
// /categoria-counts, services/importacao_estoque). A linha de Compras = Não (ou kit) com
// quantidade em lote aberto continua, com a dica "Compras desligado; fica até o lote fechar"
// (dica_compras) e o ícone âmbar na Descrição. A contagem da barra, o Excel da lista e a
// Cotação do Celular saem das linhas que o servidor manda: só as à vista. Nada é apagado.
//
// M-673 (09/12/2026): Descrição, Código e Cor iguais ao Estoque › Produtos — o servidor manda
// `descricao` (o nome do cadastro), `codigo` (o código sem a tag de envio: a019.cd → a019) e
// `cor_cadastro` (a Cor do cadastro), e a tabela mostra como vieram, sem o tituloLimpo: a
// célula, a dica, a ordem A–Z, a largura, o Excel da lista e o filtro Cor acompanham. Campo
// null (o servidor não leu): só nele vale o de antes (nome_estoque, codigo_estoque, cor). O
// código com a tag continua por dentro (lotes, Cotação, Frete, o Excel de um lote, a dica do
// Estoque e a busca).
import { computed, onMounted, reactive, ref, toRaw, watch } from 'vue'
import {
  Pencil, Plus, Trash2, Search, Download, X, AlertCircle, ChevronDown,
} from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { ordenarCategorias } from '~/lib/categorias'
import { isoToday } from '~/lib/date'
import { formatBRNumber } from '~/lib/number'
import { tituloLimpo } from '~/lib/tituloLimpo'
import { gerarXlsx, TIPO_XLSX, type CelulaPlanilha } from '~/lib/planilhaXlsx'
import {
  CHAVE_COLUNAS_OCULTAS, CHAVE_SITUACOES_LOTE_OCULTAS, COLUNAS_LAYOUT, COMPARACOES, FILTROS_CAIXAS, FILTROS_NOMES,
  OPCOES_ESTOQUE, OPCOES_REPOSICAO, OPCOES_SITUACAO_LOTE, PLACEHOLDER_BUSCA, ROTULO_NUMERO,
  caixasLigado, chaveEstoque, chaveNome, chaveReposicao, lerColunasOcultas, lerSituacoesLoteOcultas, nomeArquivoLista,
  numeroLigado, numeroOuVazio, opcoesDeLotes, opcoesDeNomes, passaBusca, passaCaixas, passaNumero, situacaoLoteMarcada,
  textoContagem, textoSemLote,
  type ChaveFiltro, type ChaveLayout, type Comparacao, type FiltroCaixas, type FiltroDeNumero,
  type FiltroNomes, type FiltroNumero, type OpcaoFiltro, type SituacaoLote,
} from '~/lib/importacaoFiltros'
import { lerValor, stockPending, stockProcessed, textoData, type LoteImportacao } from '~/lib/importacaoLote'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { calcularReposicao, explicarReposicao, type ResultadoReposicao } from '~/utils/reposicao'

definePageMeta({
  middleware: ['permission'],
  permission: { resource: 'importacao', action: 'view' },
})

const { api: apiNuxt, url } = useApi()
// M-279 (02/12/2026): toda gravação (POST, PATCH, PUT, DELETE) passa por aqui
// e é contada enquanto está no ar — a releitura automática espera ela voltar
// (senão a leitura podia chegar antes e mostrar o valor velho por um minuto).
// O `unknown` evita o TS comparar o tipo das rotas do $fetch (estoura a pilha).
const apiBase = apiNuxt as unknown as (path: string, opts?: any) => Promise<any>
let gravacoesEmVoo = 0
// 02/12/2026: quantas gravações já começaram (só sobe). A releitura que viu o
// número mudar enquanto lia joga a resposta fora: uma gravação que começou e
// terminou durante a leitura (Criar lote, Fechar lote no painel…) não é
// apagada pela resposta velha.
let gravacoesIniciadas = 0
function api<T>(path: string, opts: any = {}): Promise<T> {
  if (String(opts?.method || 'GET').toUpperCase() === 'GET') return apiBase(path, opts)
  gravacoesEmVoo++
  gravacoesIniciadas++
  return apiBase(path, opts).finally(() => { gravacoesEmVoo-- })
}
const auth = useAuthStore()
const canEdit = computed(() => {
  if (auth.isAdmin) return true
  const p = auth.user?.permissions?.importacao
  return Boolean(p?.edit || p?.delete)
})
const canDelete = computed(() => {
  if (auth.isAdmin) return true
  return Boolean(auth.user?.permissions?.importacao?.delete)
})

// ── Types ─────────────────────────────────────────────────────────
// Aba "reposicao" foi removida — o prazo (tempo_reposicao) se edita no
// campo "Reposição" da barra de filtros da aba Mala. O tempo_estoque
// continua no banco, mas saiu da tela e da conta (M-4, 17/11/2026).
// Sub-tab interno: 'mala' é a aba principal "Compras" (mantido o key
// histórico pra não renomear toda a página; o label mostra "Compras" — M-517,
// 05/12/2026: antes "Importação"; endereço, API e permissão ficam `importacao`).
type Tab = 'mala' | 'resumo' | 'cotacao' | 'certificacoes' | 'frete'
const tab = ref<Tab>('mala')

// ── Categoria (selector top-level, espelha /pricing/tabela) ───────────
// Mesma ordem e mesmo padrão da Tabela de Preços (Eduardo, 05/11/2026). Desde
// a M-23 (23/11/2026) a ordem é a alfabética de todas as telas: Celular,
// Eletro, Mala (lib/categorias.ts). Continua abrindo em Celular. M-409: sem ícone.
type Categoria = 'mala' | 'eletro' | 'celular'
const CATEGORIAS = ordenarCategorias([
  { key: 'celular' as const, label: 'Celular' },
  { key: 'eletro' as const, label: 'Eletro' },
  { key: 'mala' as const, label: 'Mala' },
], (c) => c.key)
// A aba Kit saiu em 05/11/2026 e a Certificações (a mesma tela do menu
// Suprimentos › Certificações) entrou no lugar dela, nas três categorias.
// Aba Frete é específica do Celular (etapa 4) — operacional de
// transportadora, saldo a pagar, ajustes manuais.
const SUBTABS_BY_CATEGORIA: Record<Categoria, readonly Tab[]> = {
  mala: ['mala', 'resumo', 'cotacao', 'certificacoes'],
  eletro: ['mala', 'resumo', 'cotacao', 'certificacoes'],
  celular: ['mala', 'resumo', 'cotacao', 'certificacoes', 'frete'],
}
const route = useRoute()
const router = useRouter()
const categoria = ref<Categoria>(
  (typeof route.query.cat === 'string'
    && (['celular', 'eletro', 'mala'] as const).includes(route.query.cat as Categoria))
    ? (route.query.cat as Categoria)
    : 'celular',
)
// M-280 (02/12/2026): a aba "Lote" (?cat=lote) não é departamento: `categoria`
// fica no último departamento aberto (Celular ao entrar direto pela aba Lote) e
// nada é lido dele enquanto ela está aberta. totalLotes = quantos lotes há (null
// = ainda não leu ou a leitura falhou). M-409 (03/12/2026): nem ele nem a contagem
// dos departamentos (countByCategoria) aparecem mais nas abas; as leituras ficam: a
// categoria-counts também cria as linhas novas (M-270).
const abaLote = ref(route.query.cat === 'lote')
const totalLotes = ref<number | null>(null)
// 02/12/2026: os produtos e a quantidade de cada lote (id), do mesmo resumo
// (aplicarResumoLotes): o rodapé do painel de lote fechado (quantidadesDoPainel).
// `fechado` = o lote estava fechado quando o resumo foi lido: os números lidos
// com o lote aberto não valem depois de "Fechar lote" (a Quant digitada nesse
// meio tempo não entrou neles).
type NumerosDoLote = { produtos: number; quantidade: number; fechado: boolean }
const numerosDosLotes = ref<Record<string, NumerosDoLote>>({})
// 02/12/2026: os lotes reabertos agora cuja lista nova dos produtos ainda não
// chegou (relerLinhasDoLoteReaberto); o rodapé deles fica com os números da rota.
const lotesEsperandoLinhas = ref<string[]>([])
const isEletro = computed(() => categoria.value === 'eletro')
const isCelular = computed(() => categoria.value === 'celular')
// 02/12/2026: saíram isMala e showMalaCols (as colunas só de Mala acabaram
// na M-279; ninguém mais lia as duas).

// Colunas da esquerda da grade da sub-aba Importação — M-279 (02/12/2026),
// as mesmas nos 3 departamentos, nesta ordem, com a largura da prévia (px).
// Só a Descrição gruda ao rolar para o lado (position: sticky, left 0,
// fundo opaco), em Celular, Eletro e Mala; as outras rolam. Descrição,
// Produto modelo, Produto modelo fabricante, Cor, Código e Custo vêm do
// Estoque (GET /products, M-270) e são só leitura; Estoque, 30d e Reposição
// como antes. Depois delas, os lotes. Saíram Produto e SKU digitados (eram
// modelo_bling e sku). M-520 (06/12/2026): saíram DUIMP e NCM (digitadas por
// produto); a DUIMP e o NCM do produto se digitam só no Estoque (cadastro do
// produto). O 1º lote vem logo depois da Reposição, com os 16px de sempre.
// M-473 (04/12/2026): a Descrição é sempre a 1ª; as 8 do Layout ▾ (nome e
// "Filtrar" em COLUNAS_LAYOUT, na ordem de fábrica) mudam de lugar por lá.
const COLUNA_DESCRICAO = { chave: 'descricao', rotulo: 'Descrição', largura: 230 } as const
const larguraDescricao = ref(COLUNA_DESCRICAO.largura as number)
function medirDescricao(textos: readonly string[], minimo: number, recuo = 16): number {
  const contexto = document.createElement('canvas').getContext('2d')
  if (contexto) contexto.font = `12px ${getComputedStyle(document.body).fontFamily || 'sans-serif'}`
  return Math.max(minimo, ...textos.map((texto) => Math.ceil(contexto ? contexto.measureText(texto).width : texto.length * 12) + recuo + 2))
}
onMounted(() => {
  if (typeof document === 'undefined' || typeof document.createElement !== 'function') return
  const medir = () => {
    // O ícone da dica ocupa 16px; a largura vem de todos os produtos do departamento.
    const textos = products.value.map((p) => descricaoDaLinha(p) || '—')
    larguraDescricao.value = medirDescricao(textos, COLUNA_DESCRICAO.largura, products.value.some((p) => p.dica_compras) ? 32 : 16)
  }
  watch([descricoes, () => products.value.map((p) => p.dica_compras)], medir, { immediate: true })
  document.fonts?.ready.then(medir)
})
const LARGURAS = {
  produto_modelo: 92,
  produto_modelo_fabricante: 112,
  cor: 92,
  codigo: 84,
  custo: 62,
  estoque: 60,
  vendas_30d: 44,
  reposicao: 74,
} as const
type ChaveMovel = keyof typeof LARGURAS
type ChaveColuna = 'descricao' | ChaveMovel
const ehMovel = (chave: ChaveLayout): chave is ChaveMovel => chave in LARGURAS
const COLUNAS_MOVEIS = COLUNAS_LAYOUT.flatMap((c) =>
  ehMovel(c.chave) ? [{ ...c, chave: c.chave, largura: LARGURAS[c.chave] }] : [])
// width + min-width juntos em TODAS as colunas: a largura é a mínima e, sobrando
// espaço na moldura, a sobra se reparte na proporção delas (M-409, 03/12/2026).
function larguraColuna(px: number): Record<string, string> {
  return { width: `${px}px`, minWidth: `${px}px` }
}
// M-281 (02/12/2026): as que o Layout ▾ deixa à vista (a Descrição nunca sai), na
// ordem dele (M-473): cabeçalho, células e Excel saem daqui.
const colunasEsquerdaVisiveis = computed(() =>
  [{ ...COLUNA_DESCRICAO, largura: larguraDescricao.value }, ...colunasOrdenadas.value.filter((c) => mostraColuna(c.chave))])
// Cabeçalho em 2 linhas (M-279): na 1ª, as colunas da esquerda (ocupam as
// duas) e o nome de cada lote; na 2ª, Quant | Valor | Custo (Celular) ou
// Quant | Total (Eletro e Mala). Sem lote, uma linha só, com as da esquerda.
// DI, Abertura…Adicional, Fechar, a lixeira e o selo do lote saíram daqui:
// estão no painel do lote (M-275).
const rowspanCabecalho = computed(() => (lotesNaTela.value.length ? 2 : undefined))
const podeVerCertificacoes = computed(() =>
  auth.isAdmin || Boolean(auth.user?.permissions?.financeiro_suprimentos?.view))
const availableSubtabs = computed(() =>
  SUBTABS_BY_CATEGORIA[categoria.value].filter((t) => t !== 'certificacoes' || podeVerCertificacoes.value))
const countByCategoria = ref<Record<string, number>>({})
function subtabLabel(t: Tab): string {
  return t === 'mala' ? 'Compras'
    : t === 'resumo' ? 'Resumo'
    : t === 'cotacao' ? 'Cotação'
    : t === 'frete' ? 'Frete' : 'Certificações'
}
function catQs(): string {
  return `categoria=${categoria.value}`
}

type Config = { categoria: string; tempo_reposicao: number; tempo_estoque: number }
type Product = {
  id: string
  fornecedor: string | null
  modelo_china: string | null
  cor_china: string | null
  fechamento: string | null
  tsa: number | null
  modelo_bling: string | null
  sku: string
  cor: string | null
  custo_bling: string | number
  estoque_bling: number | null
  // Vendas dos últimos 30 dias (unidades). Só o GET /products monta; sem
  // o campo a grade mostra "—" no 30d e na Reposição.
  vendas_30d?: number | null
  // Celular: estoque_bling é a soma dos lotes do produto; aqui cada
  // parcela (balão da célula Estoque). null quando não há o que somar.
  estoque_partes?: Array<{ sku: string; estoque: number | null }> | null
  // consumo diário, memória consumo, reposição estoque, saldo reposição e
  // custo realizado ainda vêm da API, mas saíram da tela em 02/11/2026.
  // M-520 (06/12/2026): duimp e ncm (import_products) também: a API ainda devolve
  // e aceita os dois, mas a tela não lê nem grava mais (são do Estoque).
  nome_gerado: string
  bling_sync_status: string | null
  bling_sync_marked_at: string | null
  bling_product_id: number | null
  bling_sync_error: string | null
  bling_sync_attempted_at: string | null
  bling_sync_done_at: string | null
  lote_quantidades: Record<string, number>
  // Cotação (aba Cotação do Celular, etapa 3).
  valor_usd: string | number | null
  valor_brl_realizado: string | number | null
  frete_type: 'regular' | 'swap' | 'acessorios' | null
  // Paralelo a lote_quantidades — valor_usd por lote (Celular).
  lote_valores_usd: Record<string, string | number | null>
  // Paralelo — custo BRL manual por lote (Celular, lotes sem
  // taxa/frete). Migration 0128. Quando preenchido, substitui a
  // fórmula no realizado do lote.
  lote_custos_manuais: Record<string, string | number | null>
  // Migration 0138 (Celular). Override do SKU destino da entrada de
  // estoque no Bling, por lote. NULL = vai pro SKU do próprio produto.
  // `lote_item_ids` pareado pra o PATCH no dropdown.
  lote_target_skus?: Record<string, string | null>
  lote_item_ids?: Record<string, string>
  // M-270/M-279 (02/12/2026): o que o Estoque diz da linha (só o GET
  // /products manda; vazio = null). codigo_estoque = o código do produto do
  // Estoque (Código); nome_estoque = o nome dele (a Descrição sai dele pelo
  // tituloLimpo); cor = a Cor do Estoque; china = os dados da China
  // ({modelo, cor, fornecedor}); centro_custo = o do produto ou o herdado.
  codigo_estoque?: string | null
  nome_estoque?: string | null
  china?: { modelo: string | null; cor: string | null; fornecedor: string | null } | null
  produto_modelo?: string | null
  produto_modelo_fabricante?: string | null
  centro_custo?: string | null
  // M-519 (06/12/2026): "Compras desligado; fica até o lote fechar" na linha de Compras = Não
  // (ou kit) que só fica por ter quantidade em lote aberto; null nas outras.
  dica_compras?: string | null
  // M-673 (09/12/2026): como o Estoque › Produtos mostra, pelo código exato com a tag —
  // descricao = o nome do cadastro; codigo = o código sem a tag de envio; cor_cadastro = a
  // Cor do cadastro (sem cor, ""). null/ausente = não lido: vale o de antes só nesse campo.
  descricao?: string | null
  codigo?: string | null
  cor_cadastro?: string | null
}
type CotacaoParams = {
  categoria: string
  taxa_cambio: string | number
  frete_regular_pct: string | number
  frete_swap_pct: string | number
  frete_acessorios_pct: string | number
  adicional: string | number
}

// ── Frete (etapa 4) ─────────────────────────────────────────────
type FreteRow = {
  kind: 'item' | 'ajuste'
  id: string
  transportadora: string | null
  lote_id: string | null
  lote_nome: string | null
  abertura: string | null  // YYYY-MM-DD
  fechamento: string | null
  modelo_bling: string | null
  sku: string | null
  quantidade: number | null
  valor_unit: string | number | null
  total: string | number | null
  frete_pct: string | number | null
  saldo: string | number | null
  pago: boolean
  obs: string | null
}
type FreteList = {
  rows: FreteRow[]
  transportadoras: string[]
  total_a_entregar: string | number
  saldo_a_pagar: string | number
}
type Lote = {
  id: string
  // O departamento do lote (o painel do lote é pelo departamento dele; M-275).
  categoria?: string | null
  nome: string
  abertura: string         // YYYY-MM-DD
  fechamento: string | null
  realizado: string | number
  previsto: string | number
  // Override do previsto computed. NULL = usando computed.
  previsto_manual: string | number | null
  saldo: string | number
  prazo: number | null
  is_aberto: boolean
  // Params do custo BRL por lote (Celular — migration 0122). NULL em
  // Mala. Quando NULL em Celular (lotes antigos), o frontend usa
  // cotacaoParams como fallback.
  transportadora?: string | null
  taxa?: string | number | null
  frete_pct?: string | number | null
  adicional?: string | number | null
  // Migration 0138 (Celular). Agregado da entrada de estoque no Bling
  // ao fechar o lote. Frontend usa pra renderizar o badge no header.
  bling_stock_total?: number
  bling_stock_sent?: number
  bling_stock_skipped?: number
  bling_stock_errors?: number
  // Migration 0214 — simulação + DI do lote.
  di_numero?: string | null
  tem_simulacao_pdf?: boolean
  tem_di_pdf?: boolean
  di_pagamento?: Record<string, any> | null
}
type ResumoRow = {
  id: string
  data: string
  lote_id: string | null
  lote_nome: string | null
  saldo: string | number
  obs: string | null
}

type CotFabricante = {
  id: string
  nome: string
  obs1: string | null
  obs2: string | null
  obs3: string | null
  obs4: string | null
  ordem: number
}
type CotProduto = { id: string; nome: string; ordem: number }
type CotValor = {
  id: string
  fabricante_id: string
  produto_id: string
  capacidade: string | null
  valor_real: string | number | null
  valor_usd: string | number | null
}
type CotacaoGrid = {
  fabricantes: CotFabricante[]
  produtos: CotProduto[]
  valores: CotValor[]
}

// ── State ─────────────────────────────────────────────────────────
const products = ref<Product[]>([])
const lotes = ref<Lote[]>([])
const resumo = ref<{ items: ResumoRow[]; total: string | number }>({ items: [], total: 0 })
const config = ref<Config>({ categoria: 'mala', tempo_reposicao: 150, tempo_estoque: 60 })
const cotacao = ref<CotacaoGrid>({ fabricantes: [], produtos: [], valores: [] })

// Cotação Celular (etapa 3) — params globais + recálculo reativo do
// previsto BRL por produto. params é singleton-por-categoria, mas
// guardamos só o da categoria atual aqui (recarrega ao trocar).
const cotacaoParams = ref<CotacaoParams>({
  categoria: 'celular',
  taxa_cambio: 5.10,
  frete_regular_pct: 0.16,
  frete_swap_pct: 0.06,
  frete_acessorios_pct: 0.20,
  adicional: 12.00,
})

// Frete (aba Frete do Celular, etapa 4).
const frete = ref<FreteList>({
  rows: [],
  transportadoras: [],
  total_a_entregar: 0,
  saldo_a_pagar: 0,
})
const freteFiltroTransp = ref<string>('')
const freteOcultaPagos = ref<boolean>(true)
const freteAjusteModalOpen = ref(false)
// Quando setado, o modal entra em modo EDIT (PATCH /resumo/{id}).
// null = modo CREATE (POST /lote_ajuste).
const ajusteEditId = ref<string | null>(null)
const freteAjusteForm = reactive<{
  transportadora: string; abertura: string; saldo: string; obs: string;
  lote_nome: string
}>({
  transportadora: '', abertura: isoToday(),
  saldo: '', obs: '', lote_nome: '',
})

function resetAjusteForm() {
  ajusteEditId.value = null
  freteAjusteForm.transportadora = ''
  freteAjusteForm.abertura = isoToday()
  freteAjusteForm.saldo = ''
  freteAjusteForm.obs = ''
  freteAjusteForm.lote_nome = ''
}

function openCreateAjuste() {
  resetAjusteForm()
  freteAjusteModalOpen.value = true
}

function openEditAjuste(r: FreteRow) {
  if (r.kind !== 'ajuste') return
  ajusteEditId.value = r.id
  freteAjusteForm.transportadora = r.transportadora ?? ''
  freteAjusteForm.abertura = r.abertura ?? isoToday()
  freteAjusteForm.saldo = r.saldo == null ? '' : String(r.saldo)
  freteAjusteForm.obs = r.obs ?? ''
  freteAjusteForm.lote_nome = r.lote_nome ?? ''
  freteAjusteModalOpen.value = true
}

function closeAjusteModal() {
  freteAjusteModalOpen.value = false
  resetAjusteForm()
}

async function deleteAjuste(r: FreteRow) {
  if (r.kind !== 'ajuste') return
  const saldoStr = r.saldo == null ? '' : `US$ ${Number(r.saldo).toFixed(2)}`
  const msg = `Excluir esse ajuste?\n\nTransportadora: ${r.transportadora ?? '—'}\n`
    + `Data: ${r.abertura ?? '—'}\nSaldo: ${saldoStr}\n\nNão dá pra desfazer.`
  if (!window.confirm(msg)) return
  try {
    await api(`/api/importacao/resumo/${r.id}`, { method: 'DELETE' })
    await reloadFrete()
  } catch (e: any) {
    errorText.value = e?.data?.detail?.code || 'erro_delete_ajuste'
  }
}

// O endereço da leitura da aba Frete com os filtros dela (a releitura
// automática usa o mesmo).
function freteUrl(): string {
  const qs = new URLSearchParams({ categoria: categoria.value })
  if (freteFiltroTransp.value) qs.set('transportadora', freteFiltroTransp.value)
  if (freteOcultaPagos.value) qs.set('pago', 'false')
  return `/api/importacao/frete?${qs.toString()}`
}
async function reloadFrete() {
  if (categoria.value !== 'celular') return
  try {
    frete.value = await api<FreteList>(freteUrl())
  } catch (e: any) {
    errorText.value = e?.data?.detail?.code || 'erro_frete'
  }
}

async function toggleFretePago(r: FreteRow) {
  if (r.kind !== 'item' || !canEdit.value) return
  const novo = !r.pago
  r.pago = novo  // otimista
  try {
    await api(`/api/importacao/lote_item/${r.id}`, {
      method: 'PATCH', body: { pago: novo },
    })
    await reloadFrete()
  } catch (e: any) {
    r.pago = !novo  // revert
    errorText.value = e?.data?.detail?.code || 'erro_pago'
  }
}

async function salvarFreteAjuste() {
  const saldoNum = Number(String(freteAjusteForm.saldo).replace(',', '.'))
  if (!freteAjusteForm.transportadora.trim() || !freteAjusteForm.abertura
      || !Number.isFinite(saldoNum)) {
    errorText.value = 'transportadora, abertura e saldo são obrigatórios'
    return
  }
  try {
    if (ajusteEditId.value) {
      // Edit: PATCH /resumo/{id}. `data` em vez de `abertura` (schema
      // do Resumo). `lote_nome` é opcional e patchable.
      await api(`/api/importacao/resumo/${ajusteEditId.value}`, {
        method: 'PATCH',
        body: {
          transportadora: freteAjusteForm.transportadora.trim(),
          data: freteAjusteForm.abertura,
          saldo: saldoNum,
          lote_nome: freteAjusteForm.lote_nome.trim() || null,
          obs: freteAjusteForm.obs.trim() || null,
        },
      })
    } else {
      await api('/api/importacao/lote_ajuste', {
        method: 'POST',
        body: {
          transportadora: freteAjusteForm.transportadora.trim(),
          abertura: freteAjusteForm.abertura,
          saldo: saldoNum,
          lote_nome: freteAjusteForm.lote_nome.trim() || null,
          obs: freteAjusteForm.obs.trim() || null,
          categoria: categoria.value,
        },
      })
    }
    closeAjusteModal()
    await reloadFrete()
  } catch (e: any) {
    errorText.value = e?.data?.detail?.code || 'erro_ajuste'
  }
}

// Cells map: cellKey(produto_id, fabricante_id) → { capacidade, valor_real, valor_usd }
// as strings (inputs bind to strings; we coerce numbers on persist). Rebuilt
// from cotacao.valores on every load and topped-up on the fly when the user
// types into an empty cell (the row only gets POSTed if at least one field
// has a value — empty cells stay client-side until they get content).
const cotCells = reactive<Record<string, { capacidade: string; valor_real: string; valor_usd: string }>>({})
function cotCellKey(prodId: string, fabId: string): string {
  return `${prodId}::${fabId}`
}
function getCotCell(prodId: string, fabId: string) {
  const k = cotCellKey(prodId, fabId)
  if (!cotCells[k]) cotCells[k] = { capacidade: '', valor_real: '', valor_usd: '' }
  return cotCells[k]
}
function rebuildCotCells(valores: CotValor[]) {
  for (const k of Object.keys(cotCells)) delete cotCells[k]
  for (const v of valores) {
    cotCells[cotCellKey(v.produto_id, v.fabricante_id)] = {
      capacidade: v.capacidade ?? '',
      valor_real: v.valor_real == null ? '' : String(v.valor_real),
      valor_usd: v.valor_usd == null ? '' : String(v.valor_usd),
    }
  }
}

const loading = ref(false)
const errorText = ref<string | null>(null)
const saveTimers = reactive<Record<string, ReturnType<typeof setTimeout>>>({})

// PATCHes em voo do dropdown de SKU destino. Antes de bater "fechamento"
// no backend (que dispara o push pro Bling), drenamos todas pra garantir
// que a escolha do operador chegou no DB primeiro. Sem isso o job pode
// rodar com target_sku antigo e o estoque vai pro lugar errado, ficando
// "sent" e bloqueando re-envio por idempotência.
const pendingItemTargetPatches = new Map<string, Promise<unknown>>()
// Busca da barra (M-281: em codigo_estoque, sku, nome_estoque e Descrição, sem
// diferenciar maiúscula nem acento). Fica ao trocar de departamento.
const search = ref('')

// ── Layout ▾ (M-281, 02/12/2026) ─────────────────────────────────
// Caixinhas Produto modelo, Produto modelo fabricante, Cor, Código, Custo,
// Estoque, 30d e Reposição (lib/importacaoFiltros.ts, COLUNAS_LAYOUT): começam
// marcadas; a escolha fica neste navegador, uma chave só para os 3 departamentos
// (guarda as desmarcadas). A Descrição não sai. M-520: DUIMP e NCM (que ficavam
// fora do Layout) saíram da tabela. M-668 (08/12/2026): "Lote" (M-410) e "Lotes
// fechados" saíram do Layout (são do botão "Lotes ▾" da barra); essas duas chaves,
// se já guardadas no navegador, são ignoradas, e o "Limpar" daqui não esconde lote.
const colunasOcultas = ref<ChaveLayout[]>([])
function mostraColuna(chave: string): boolean {
  return !colunasOcultas.value.includes(chave as ChaveLayout)
}
function mostrarColuna(chave: ChaveLayout, sim: boolean) {
  const resto = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = sim ? resto : [...resto, chave]
}
// "Marcar todas · Limpar" do alto do menu: só as caixinhas das colunas.
function marcarColunasLayout(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS_LAYOUT.map((c) => c.chave)
}
// Lido só depois de montar (no servidor não há localStorage).
onMounted(() => {
  try {
    colunasOcultas.value = lerColunasOcultas(localStorage.getItem(CHAVE_COLUNAS_OCULTAS))
  } catch { /* navegador sem armazenamento: tudo à mostra */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_COLUNAS_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
})
// M-473: a ordem das 8 colunas (marcadas ou não), arrastando a linha no menu; fica
// neste navegador, uma chave só para os 3 departamentos. As caixinhas não mexem nela.
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS_MOVEIS, { chave: 'importacao.colunasOrdem' })
// O menu são as 8, na ordem da tabela (M-668: Lote e Lotes fechados, que ficavam parados no fim, saíram).

// ── Filtros (Estoque ▾, Lotes ▾ e o "Filtrar" do Layout ▾; M-281) ────
// Não ficam guardados: zeram ao recarregar a página ou trocar de departamento
// (a busca fica). Caixas guardam as DESMARCADAS (tudo marcado = sem filtro;
// nada = nenhuma linha; nome novo entra marcado); Custo e 30d, a comparação
// (Igual a já marcado) e o valor. O Estoque do botão da barra e o do Layout
// são o mesmo estado (um muda o outro; os dois acendem). Vários "Filtrar"
// podem ficar abertos ao mesmo tempo.
const filtrosCaixas = ref<Partial<Record<FiltroCaixas, string[]>>>({})
const numeroVazio = (): Record<FiltroDeNumero, FiltroNumero> => ({
  custo: { op: 'eq', texto: '' },
  vendas_30d: { op: 'eq', texto: '' },
})
const filtrosNumero = ref<Record<FiltroDeNumero, FiltroNumero>>(numeroVazio())
const filtrosAbertos = ref<ChaveFiltro[]>([])
const ehFiltroCaixas = (f: ChaveFiltro): f is FiltroCaixas => (FILTROS_CAIXAS as readonly string[]).includes(f)
const ehFiltroNomes = (f: ChaveFiltro): f is FiltroNomes => (FILTROS_NOMES as readonly string[]).includes(f)
// Os nomes do departamento (todas as linhas, não só as à vista), A–Z.
const opcoesNomes = computed<Record<FiltroNomes, OpcaoFiltro[]>>(() => ({
  produto_modelo: opcoesDeNomes(products.value.map((p) => p.produto_modelo)),
  produto_modelo_fabricante: opcoesDeNomes(products.value.map((p) => p.produto_modelo_fabricante)),
  cor: opcoesDeNomes(products.value.map((p) => corDaLinha(p))),
}))
// M-668: todos os lotes do departamento (abertos e fechados) contam no filtro Lote: desmarcado
// pelo nome, mesmo escondido pela Situação, liga o filtro dos produtos. As caixas do menu Lotes
// (só os da Situação marcada, A–Z) são opcoesLoteMenu, mais abaixo.
const opcoesLote = computed(() => opcoesDeLotes(lotes.value))
function opcoesDoFiltro(f: ChaveFiltro): readonly OpcaoFiltro[] {
  if (f === 'estoque') return OPCOES_ESTOQUE
  if (f === 'reposicao') return OPCOES_REPOSICAO
  if (f === 'lote') return opcoesLote.value
  return ehFiltroNomes(f) ? opcoesNomes.value[f] : []
}
function desmarcadasDe(f: ChaveFiltro): string[] {
  return (ehFiltroCaixas(f) && filtrosCaixas.value[f]) || []
}
function definirDesmarcadas(f: ChaveFiltro, valores: string[]) {
  if (ehFiltroCaixas(f)) filtrosCaixas.value = { ...filtrosCaixas.value, [f]: valores }
}
function placeholderDe(f: ChaveFiltro): string | undefined {
  return ehFiltroNomes(f) ? PLACEHOLDER_BUSCA[f] : undefined
}
function filtroLigado(f: ChaveFiltro): boolean {
  if (f === 'custo' || f === 'vendas_30d') return numeroLigado(filtrosNumero.value[f])
  return caixasLigado(desmarcadasDe(f), opcoesDoFiltro(f))
}
// Menus abertos (seguram a releitura automática).
const menuEstoqueAberto = ref(false)
const menuLotesAberto = ref(false)
const menuLayoutAberto = ref(false)
// Botões cheios na cor do tema: o Estoque com o filtro dele; o Layout com
// qualquer filtro dele (o Estoque também; M-668: o de lotes não é mais dele); o
// Lotes, mais abaixo (lotesLigado).
const estoqueLigado = computed(() => filtroLigado('estoque'))
const layoutLigado = computed(() => COLUNAS_LAYOUT.some((c) => c.filtro && filtroLigado(c.filtro)))
function filtroAberto(f: ChaveFiltro): boolean {
  return filtrosAbertos.value.includes(f)
}
function alternarFiltroAberto(f: ChaveFiltro) {
  filtrosAbertos.value = filtroAberto(f) ? filtrosAbertos.value.filter((x) => x !== f) : [...filtrosAbertos.value, f]
}
function definirComparacao(f: ChaveFiltro, op: Comparacao) {
  if (f === 'custo' || f === 'vendas_30d') filtrosNumero.value = { ...filtrosNumero.value, [f]: { ...filtrosNumero.value[f], op } }
}
function definirNumero(f: ChaveFiltro, texto: string) {
  if (f === 'custo' || f === 'vendas_30d') filtrosNumero.value = { ...filtrosNumero.value, [f]: { ...filtrosNumero.value[f], texto } }
}
function zerarFiltros() {
  filtrosCaixas.value = {}
  filtrosNumero.value = numeroVazio()
  filtrosAbertos.value = []
}
// Em que caixa a linha cai em cada filtro de caixas (null = sem número: não
// passa no Estoque ligado).
function chaveDaLinha(p: Product, f: FiltroCaixas): string | null {
  if (f === 'estoque') return chaveEstoque(p.estoque_bling)
  if (f === 'reposicao') return chaveReposicao(reposicaoDe(p)?.valor)
  // Lote: a linha cabe em vários; '' = passa (id de lote nunca é vazio).
  if (f === 'lote') return linhasDosLotes.value?.has(p.id) ? '' : null
  // M-673: o filtro Cor confere a Cor que a célula mostra (a do cadastro).
  return chaveNome(f === 'cor' ? corDaLinha(p) : p[f])
}
const custoDaLinha = (p: Product): number | null =>
  p.custo_bling == null || p.custo_bling === '' ? null : Number(p.custo_bling)

// ── Lotes ▾ (M-668, 08/12/2026; antes, "Lote" e "Lotes fechados" do Layout, M-410) ──
// O botão "Lotes" da barra, logo depois do Estoque, com dois grupos de caixinhas:
//  - LOTE: uma por lote do departamento cuja Situação está marcada (A–Z). A escolha
//    guarda os ids DESMARCADOS (filtrosCaixas.lote: lote novo entra marcado) e zera
//    como os outros filtros (recarregar ou trocar de departamento);
//  - SITUAÇÃO: Aberto e Fechado (is_aberto). Guarda as desmarcadas neste navegador,
//    uma chave só para os 3 departamentos: fica ao recarregar e ao trocar de
//    departamento, e nunca apaga a escolha por nome.
// Sem lote desmarcado pelo nome, a Situação só esconde colunas (os produtos ficam
// todos). Com algum lote do departamento desmarcado pelo nome (mesmo escondido pela
// Situação), liga o filtro dos produtos: só os com Quant em algum lote à vista.
const situacoesLoteOcultas = ref<SituacaoLote[]>([])
function marcarSituacaoLote(situacao: SituacaoLote, sim: boolean) {
  const resto = situacoesLoteOcultas.value.filter((s) => s !== situacao)
  situacoesLoteOcultas.value = sim ? resto : [...resto, situacao]
}
function marcarLote(id: string, sim: boolean) {
  const resto = desmarcadasDe('lote').filter((v) => v !== id)
  definirDesmarcadas('lote', sim ? resto : [...resto, id])
}
// "Marcar todas · Limpar" do alto do menu. Marcar todas: todos os lotes e as duas
// Situações (desliga tudo). Limpar: desmarca todos os lotes do departamento (os
// escondidos pela Situação também); a Situação fica.
function marcarTodosLotes(sim: boolean) {
  if (sim) situacoesLoteOcultas.value = []
  definirDesmarcadas('lote', sim ? [] : lotes.value.map((l) => l.id))
}
// Lida só depois de montar (no servidor não há localStorage), como as colunas do Layout.
onMounted(() => {
  try {
    situacoesLoteOcultas.value = lerSituacoesLoteOcultas(localStorage.getItem(CHAVE_SITUACOES_LOTE_OCULTAS))
  } catch { /* navegador sem armazenamento: as duas marcadas */ }
  watch(situacoesLoteOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_SITUACOES_LOTE_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
})
// As caixas do grupo LOTE e o texto dele sem nenhuma.
const opcoesLoteMenu = computed(() => opcoesDeLotes(lotes.value, situacoesLoteOcultas.value))
const semLoteNoMenu = computed(() => textoSemLote(situacoesLoteOcultas.value))
// Botão cheio: alguma Situação ou algum lote desmarcado.
const lotesLigado = computed(() => situacoesLoteOcultas.value.length > 0 || filtroLigado('lote'))
// Os lotes à vista, com coluna na tela (e no Excel ▾): a Situação marcada E não
// desmarcado na lista, na ordem de sempre (a da rota).
const lotesNaTela = computed(() => lotes.value.filter((l) =>
  situacaoLoteMarcada(l, situacoesLoteOcultas.value) && !desmarcadasDe('lote').includes(l.id)))
// Filtrada pelo nome, com um lote só (ou nenhum) à vista, a tabela não estica.
const gradeJusta = computed(() => filtroLigado('lote') && lotesNaTela.value.length <= 1)
// As linhas que passam: com Quant diferente de zero em algum lote à vista (null =
// filtro desligado: nenhum lote desmarcado pelo nome). Só são refeitas quando o filtro
// muda ou os produtos são relidos (toRaw: digitar uma Quant não refaz), e a linha do
// cursor fica: ninguém perde a linha em que está digitando.
const lotesMarcados = computed(() => filtroLigado('lote') ? lotesNaTela.value.map((l) => l.id).join(' ') : null)
const linhasDosLotes = computed<Set<string> | null>(() => {
  if (lotesMarcados.value == null) return null
  const ids = lotesMarcados.value.split(' ')
  const doCursor = typeof document === 'undefined' ? undefined
    : document.activeElement?.closest<HTMLElement>('tr[data-produto]')?.dataset.produto
  return new Set(toRaw(products.value).map((p) => toRaw(p))
    .filter((p) => p.id === doCursor || ids.some((id) => Number(p.lote_quantidades?.[id] || 0) !== 0))
    .map((p) => p.id))
})
// Antes de redesenhar:
//  - o lote apagado sai da escolha por nome (M-668: só isso; o filtro não zera mais
//    sozinho quando o último lote marcado fecha, e a Situação nunca apaga a escolha);
//  - a coluna que sai da tela com gravação pendente grava antes.
watch([opcoesLote, lotesNaTela], (_agora, [, naTelaAntes]) => {
  const existem = new Set(opcoesLote.value.map((o) => o.valor))
  const escolha = desmarcadasDe('lote')
  if (escolha.some((id) => !existem.has(id))) definirDesmarcadas('lote', escolha.filter((id) => existem.has(id)))
  const ficam = new Set(lotesNaTela.value.map((l) => l.id))
  gravarCelulasDosLotes(naTelaAntes.map((l) => l.id).filter((id) => !ficam.has(id)))
})

// Colunas da grade da aba Importação: as da esquerda (as mesmas nas três
// categorias) + as de cada lote (Celular: quant | valor | custo; Mala/Eletro:
// quant | total). É o colspan da linha "nenhum produto". M-279 (02/12/2026): sem
// as colunas Bling (Enviar) e excluir. M-520 (06/12/2026): sem DUIMP e NCM.
// M-281: só as colunas da esquerda à vista (Layout).
const colunasGrade = computed(() =>
  colunasEsquerdaVisiveis.value.length + lotesNaTela.value.length * (isCelular.value ? 3 : 2),
)

// ── Painel do lote (o nome do lote abre e fecha) ──────────────────
// M-279 (02/12/2026): o nome do lote, na 1ª linha do cabeçalho, é um link:
// abre o painel do lote; no mesmo lote (pelo id), fecha; em outro, troca.
// Trocar de departamento ou de sub-aba, ou excluir o lote, fecha. O painel
// (os dados que saíram do cabeçalho) é o da M-275 e lê este id.
const painelLoteId = ref<string | null>(null)
function alternarPainelLote(lote: Lote) {
  painelLoteId.value = painelLoteId.value === lote.id ? null : lote.id
}
function fecharPainelLote() {
  painelLoteId.value = null
}
// M-275 (02/12/2026): o lote do painel, sempre o da lista (a lista nova da
// releitura ou da gravação chega ao painel). Sumiu da lista (excluído em outro
// lugar), o painel fecha.
const painelLote = computed<Lote | null>(() =>
  (painelLoteId.value && lotes.value.find((l) => l.id === painelLoteId.value)) || null)
watch(painelLote, (l) => {
  if (!l && painelLoteId.value && !loading.value) fecharPainelLote()
})
// M-668 (08/12/2026): o lote do painel saiu da vista (a Situação dele ou o nome
// desmarcado no menu Lotes; ou fechado pelo próprio painel com "Fechado"
// desmarcado): o painel fecha.
watch(lotesNaTela, (naTela) => {
  if (painelLoteId.value && !naTela.some((l) => l.id === painelLoteId.value)) fecharPainelLote()
})
// Rodapé do painel: os produtos com quantidade no lote e a soma das quantidades
// (todos os produtos do departamento, não só os que a busca ou o filtro deixam).
// 02/12/2026: lote fechado, os números da rota do resumo (numerosDosLotes), os
// mesmos da aba Lote: a linha só com quantidade em lote fechado pode sair da
// grade. Lote aberto (a linha com quantidade nele nunca sai), a grade, que já
// muda enquanto a Quant é digitada.
// Depois de "Fechar lote", só os números lidos com o lote já fechado: até o
// resumo novo chegar, a grade (que tem todas as linhas dele, aberto até agora).
// Depois de "Reabrir", os números da rota até a lista nova dos produtos chegar
// (as linhas que só tinham quantidade em lote fechado ainda não estão na grade).
const quantidadesDoPainel = computed(() => {
  const id = painelLoteId.value
  const daRota = id ? numerosDosLotes.value[id] : undefined
  if (daRota && ((painelLote.value?.fechamento && daRota.fechado) || lotesEsperandoLinhas.value.includes(id!))) {
    return { produtos: daRota.produtos, pecas: daRota.quantidade }
  }
  let produtos = 0
  let pecas = 0
  if (id) {
    for (const p of products.value) {
      const q = Number(p.lote_quantidades?.[id] || 0)
      if (q > 0) {
        produtos++
        pecas += q
      }
    }
  }
  return { produtos, pecas }
})

// ── Excel ▾ (M-281, 02/12/2026; no lugar do "Exportar lote…" + "Excel" do
// alto) ── "Baixar em Excel": "A lista como está na tela" (marcada toda vez
// que o menu abre) ou "Um lote", com os lotes à vista (escolha única); "Baixar"
// fica apagado sem lote escolhido.
const menuExcelAberto = ref(false)
const excelModo = ref<'lista' | 'lote'>('lista')
const excelLoteId = ref('')
function aoAbrirFecharExcel(aberto: boolean) {
  menuExcelAberto.value = aberto
  if (aberto) {
    excelModo.value = 'lista'
    excelLoteId.value = ''
  }
}
function escolherLoteExcel(id: string) {
  excelModo.value = 'lote'
  excelLoteId.value = id
}
const podeBaixarExcel = computed(() =>
  excelModo.value === 'lista' || lotesNaTela.value.some((l) => l.id === excelLoteId.value))
async function baixarExcel() {
  if (!podeBaixarExcel.value || exportandoLote.value) return
  if (excelModo.value === 'lista') baixarListaExcel()
  else await exportarLote(excelLoteId.value)
  menuExcelAberto.value = false
}
function baixarBlob(blob: Blob, nome: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = nome
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 60_000)
}
// A lista como está na tela: .xlsx feito aqui (como o das Certificações), com
// as linhas e as colunas à vista, na ordem da tela; os lotes como "AG299
// Quant", "AG299 Valor", "AG299 Custo" (Celular) ou "AG299 Total". Números de
// verdade (Custo, Valor, Custo do lote e Total em centavos, como a tela
// mostra); o que a tela mostra "—" ou vazio vai em branco. M-520 (06/12/2026):
// sem DUIMP e NCM (saíram da tela); o Excel de um lote não muda.
const centavosOuVazio = (v: unknown): number | '' => {
  const n = numeroOuVazio(v)
  return n === '' ? '' : Math.round(n * 100) / 100
}
function celulaExcel(row: Product, chave: ChaveColuna): CelulaPlanilha {
  switch (chave) {
    case 'descricao': return descricaoDaLinha(row)
    case 'produto_modelo': return row.produto_modelo ?? ''
    case 'produto_modelo_fabricante': return row.produto_modelo_fabricante ?? ''
    case 'cor': return corDaLinha(row)
    case 'codigo': return codigoDaLinha(row)
    case 'custo': return centavosOuVazio(row.custo_bling)
    case 'estoque': return numeroOuVazio(row.estoque_bling)
    case 'vendas_30d': return numeroOuVazio(row.vendas_30d)
    case 'reposicao': return numeroOuVazio(reposicaoDe(row)?.valor)
  }
}
function linhasExcelLista(): CelulaPlanilha[][] {
  const colunas = colunasEsquerdaVisiveis.value
  const lts = lotesNaTela.value
  const cab: CelulaPlanilha[] = colunas.map((c) => c.rotulo)
  for (const l of lts) {
    const nome = l.nome.toUpperCase()
    cab.push(`${nome} Quant`)
    if (isCelular.value) cab.push(`${nome} Valor`, `${nome} Custo`)
    else cab.push(`${nome} Total`)
  }
  const linhas: CelulaPlanilha[][] = [cab]
  for (const row of filteredProducts.value) {
    const linha: CelulaPlanilha[] = colunas.map((c) => celulaExcel(row, c.chave))
    for (const l of lts) {
      linha.push(numeroOuVazio(row.lote_quantidades?.[l.id]))
      if (isCelular.value) {
        linha.push(centavosOuVazio(row.lote_valores_usd?.[l.id]))
        linha.push(l.taxa != null && l.frete_pct != null
          ? centavosOuVazio(custoBRL(row, l))
          : centavosOuVazio(row.lote_custos_manuais?.[l.id]))
      } else {
        linha.push(centavosOuVazio(loteTotal(row, l.id)))
      }
    }
    linhas.push(linha)
  }
  return linhas
}
function baixarListaExcel() {
  try {
    const bytes = gerarXlsx(linhasExcelLista(), 'Compras')
    baixarBlob(new Blob([bytes as BlobPart], { type: TIPO_XLSX }), nomeArquivoLista(categoria.value, isoToday()))
  } catch {
    errorText.value = 'Não foi possível gerar o Excel.'
  }
}
// Um lote: o arquivo de sempre (GET /lotes/{id}/excel) — uma linha por
// produto DA CATEGORIA do lote, todos os SKUs, mesmo os sem quantidade nesse
// lote (qtd/total em branco quando não há compra). Blob cru (não usa api())
// pra baixar o arquivo via <a download> com o Content-Disposition.
const exportandoLote = ref(false)
async function exportarLote(loteId: string) {
  if (!loteId || exportandoLote.value) return
  exportandoLote.value = true
  try {
    const resp = await fetch(url(`/api/importacao/lotes/${loteId}/excel`), {
      credentials: 'include',
    })
    if (!resp.ok) throw new Error(String(resp.status))
    const blob = await resp.blob()
    const cd = resp.headers.get('Content-Disposition') || ''
    const m = cd.match(/filename="?([^";]+)"?/)
    baixarBlob(blob, m ? m[1] : 'lote.xlsx')
  } catch {
    errorText.value = 'Falha ao exportar o Excel do lote.'
  } finally {
    exportandoLote.value = false
  }
}

// ── Simulação + DUIMP por lote (migration 0214) ──────────────────────
// M-275 (02/12/2026): o baixar dos PDFs, o anexar da DUIMP e a janela do
// pagamento saíram daqui para o painel do lote (ImportacaoLotePainel.vue, com
// ImportacaoLotePdf.vue e ImportacaoLotePagamento.vue): o PDF abre dentro da
// tela (sem baixar), insere-se e apaga-se ali, na DUIMP e na Simulação.

// ── Reposição (02/11/2026, tarefas do Eduardo; M-4 em 17/11/2026) ─
// A conta de utils/reposicao.ts com um prazo só, o "Reposição" da barra
// de filtros (o mesmo valor da Tabela de Preços):
//   Reposição = Estoque − vendas 30d × Reposição ÷ 30
// com o necessário arredondado para cima. Negativo = falta (é quanto
// comprar, em vermelho). Não desconta o que já está em lote aberto.
// O tempo de estoque saiu da conta (era reposição + estoque): vai 0.
// Calculada aqui, então muda na hora ao mexer no prazo.
// Sem vendas_30d no produto fica "—": contar como zero daria sobra falsa.
function prazoDias(v: unknown): number | null {
  // v-model.number devolve '' com o campo apagado.
  return v === '' || v == null ? null : Number(v)
}
function reposicaoDe(row: Product): ResultadoReposicao | null {
  if (row.vendas_30d == null) return null
  return calcularReposicao(
    row.estoque_bling, row.vendas_30d,
    prazoDias(config.value.tempo_reposicao), 0,
  )
}
function textoReposicao(row: Product): string {
  const r = reposicaoDe(row)
  if (!r) return '—'
  return r.valor < 0 ? `−${-r.valor}` : String(r.valor)
}
// O `!` vem de quando a regra .grid-table td.calc pintava o texto de cinza;
// a regra saiu (M-240, 02/12/2026) e o `!` ficou, inofensivo. M-240: negativo
// em vermelho, sem negrito (o negrito ficou só no Total).
function classeReposicao(row: Product): string {
  const r = reposicaoDe(row)
  return r && r.valor < 0 ? '!text-red-700 dark:!text-red-400' : ''
}
function tituloReposicao(row: Product): string {
  if (row.vendas_30d == null) return 'Sem as vendas dos últimos 30 dias.'
  return explicarReposicao(reposicaoDe(row), row.estoque_bling, row.vendas_30d)
}
const formulaReposicao = computed(() => {
  const rep = prazoDias(config.value.tempo_reposicao) ?? '?'
  return `Reposição = Estoque − vendas 30d × ${rep} ÷ 30`
})
// O arredondamento é só da parte das vendas: "o resultado arredondado para
// cima" leria −10,5 como −10, e a conta dá −11.
const tituloColunaReposicao = computed(() =>
  `${formulaReposicao.value}; a parte das vendas é arredondada para cima. `
  + 'Negativo (vermelho) = falta: é quanto comprar. Positivo = sobra além do prazo. '
  + 'Não desconta o que já está em lote aberto.',
)
// Estoque: no Celular é a soma das tags do código (o balão lista cada uma).
// M-279 (02/12/2026): os textos sem "Bling" e sem "lote".
const tituloColunaEstoque = computed(() =>
  isCelular.value ? 'Estoque, somando as tags do código.' : 'Estoque do código.',
)
function tituloEstoque(row: Product): string {
  if (row.estoque_bling == null) return 'Sem estoque lido.'
  const partes = row.estoque_partes ?? []
  if (partes.length === 1) return `Estoque: ${partes[0].sku} ${partes[0].estoque ?? '—'}`
  if (partes.length > 1) {
    const soma = partes.map((p) => `${p.sku} ${p.estoque ?? '—'}`).join(' + ')
    return `Estoque: ${soma} = ${row.estoque_bling}`
  }
  const codigo = row.codigo_estoque || row.sku
  return codigo ? `Estoque: ${codigo} ${row.estoque_bling}` : `Estoque: ${row.estoque_bling}`
}
// Balão do cabeçalho das colunas da esquerda (as outras ficam sem).
function tituloCabecalho(chave: ChaveColuna): string | undefined {
  if (chave === 'estoque') return tituloColunaEstoque.value
  if (chave === 'vendas_30d') return 'Vendas dos últimos 30 dias (unidades). Kit e conjunto contam em cada peça.'
  if (chave === 'reposicao') return tituloColunaReposicao.value
  return undefined
}

// ── Descrição, Custo e a ordem das linhas (M-279, 02/12/2026) ──────
// Descrição = o nome do produto no Estoque (nome_estoque) pela regra do
// Estoque (lib/tituloLimpo.ts, a cópia do product-title.js): sem a cor que
// a Cor já mostra e sem o trecho do fabricante (o parêntese "(DT - DTLG014
// - DT17)") que os dados da China já guardam. O nome inteiro fica na dica.
// M-281 (02/12/2026), como no Estoque: com a coluna Cor escondida (Layout), a
// cor volta para a Descrição; com a Produto modelo fabricante escondida, o
// trecho do fabricante também.
// M-515 (06/12/2026): no Centro de custo Mala, a regra da mala (sem as
// palavras do Produto modelo e sem o parêntese do fabricante, menos a
// característica), só com as colunas Produto modelo e Produto modelo
// fabricante à vista; escondida alguma, a Descrição de antes. Aqui só há
// produto simples (nunca o "Kit Malas").
// M-673 (09/12/2026): com a `descricao` do servidor (o nome do cadastro do Estoque › Produtos), a
// Descrição é ela como veio, sem o tituloLimpo e sem depender das colunas à vista; a regra de
// cima só vale na linha em que o servidor não leu o cadastro (descricao null).
function descricaoDe(row: Product, { comCor = true, comChina = true, comModelo = true } = {}): string {
  if (row.descricao != null) return row.descricao
  const nome = (row.nome_estoque ?? '').trim()
  if (!nome) return ''
  const produto = comModelo && comChina ? { modelo: row.produto_modelo, centro: row.centro_custo, composto: false } : null
  return tituloLimpo(nome, comCor ? row.cor : '', [], comChina ? row.china : null, produto).texto
}
const opcoesDescricao = computed(() => ({
  comCor: mostraColuna('cor'),
  comChina: mostraColuna('produto_modelo_fabricante'),
  comModelo: mostraColuna('produto_modelo'),
}))
const descricoes = computed(() => new Map(products.value.map((p) => [p.id, descricaoDe(p, opcoesDescricao.value)])))
function descricaoDaLinha(row: Product): string {
  return descricoes.value.get(row.id) ?? descricaoDe(row, opcoesDescricao.value)
}
// A dica da Descrição: o texto da célula (M-673; sem a `descricao` do servidor, o nome inteiro de
// antes) e, na linha de Compras desligado que fica pelo lote aberto (M-519), a dica dela embaixo.
// Sem nenhum dos dois, sem dica.
function tituloDescricao(row: Product): string | undefined {
  const texto = row.descricao != null ? descricaoDaLinha(row) : row.nome_estoque
  return [texto, row.dica_compras].filter(Boolean).join('\n') || undefined
}
// M-673: o Código e a Cor da célula, da dica, do Excel da lista, da ordem e do filtro Cor — os
// do cadastro (`codigo` sem a tag de envio, `cor_cadastro`); null = não lido: os de antes.
function codigoDaLinha(row: Product): string {
  return row.codigo != null ? row.codigo : (row.codigo_estoque ?? '')
}
function corDaLinha(row: Product): string {
  return row.cor_cadastro != null ? row.cor_cadastro : (row.cor ?? '')
}
// Custo do Estoque (custo_bling), só leitura: "630,00", sem R$; vazio "—".
function textoCusto(row: Product): string {
  const v = row.custo_bling
  if (v == null || v === '') return '—'
  const n = Number(v)
  if (!Number.isFinite(n)) return '—'
  return n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
// Custo digitado do produto no lote (lote sem taxa/frete), no campo: "1.250",
// "63,5"; vazio "".
function textoCustoManual(v: string | number | null | undefined): string {
  return v == null ? '' : formatBRNumber(Number(v), 2)
}
// Valor (US$) do produto no lote, no campo: "90,00".
function textoValorLote(v: string | number | null | undefined): string {
  if (v == null || v === '') return ''
  const n = Number(v)
  if (!Number.isFinite(n)) return ''
  return n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
// Linhas em ordem A–Z da Descrição, com os números na ordem (12.64 antes de
// 12.128); empate, a Cor e depois o Código. Sem Descrição, no fim.
const ordemTexto = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' })
function compararLinhas(a: Product, b: Product): number {
  const da = descricaoDaLinha(a)
  const db = descricaoDaLinha(b)
  if (!da !== !db) return da ? -1 : 1
  return ordemTexto.compare(da, db)
    || ordemTexto.compare(corDaLinha(a), corDaLinha(b))
    || ordemTexto.compare(codigoDaLinha(a) || a.sku || '', codigoDaLinha(b) || b.sku || '')
}
const produtosEmOrdem = computed(() => [...products.value].sort(compararLinhas))

// M-281 (02/12/2026): a busca (em codigo_estoque, sku, nome_estoque e
// Descrição, sem diferenciar maiúscula nem acento) e os filtros juntos (e),
// valendo mesmo com a coluna escondida. Linha sem número não passa em filtro
// de número (Custo, 30d) nem no Estoque ligado; a Reposição "—" é o "Sem dado".
const filteredProducts = computed(() => {
  const busca = search.value
  const caixas = FILTROS_CAIXAS.filter((f) => filtroLigado(f))
  const numeros = filtrosNumero.value
  return produtosEmOrdem.value.filter((p) =>
    passaBusca([p.codigo_estoque, p.sku, p.nome_estoque, descricaoDaLinha(p)], busca)
    && caixas.every((f) => passaCaixas(chaveDaLinha(p, f), desmarcadasDe(f), opcoesDoFiltro(f)))
    // Custo comparado em centavos, como a célula mostra ("630,00").
    && passaNumero(custoDaLinha(p), numeros.custo, 2)
    && passaNumero(p.vendas_30d, numeros.vendas_30d))
})
// Botão "Limpar filtro" da grade vazia: há produto, mas a busca ou um filtro
// esconderam todos. Limpa tudo: a busca e os filtros (as colunas do Layout
// ficam). Filtro novo aqui também tem que zerar lá. M-668: e faz o "Marcar todas"
// do menu Lotes (as duas Situações voltam; só neste clique: trocar de departamento
// zera a escolha por nome e deixa a Situação).
function limparFiltro() {
  search.value = ''
  zerarFiltros()
  situacoesLoteOcultas.value = []
}

// ── Cotação Celular: cálculo do previsto + autosave ──────────────
// Fórmula validada pelo operador 2026-06-02:
//   previsto = valor_usd * (1 + frete_pct) * taxa_cambio + adicional
// Sempre calculado em tempo real — NÃO persistir o previsto.
function calcularPrevisto(prod: Product): number | null {
  const usdRaw = prod.valor_usd
  const usd = usdRaw == null || usdRaw === '' ? null : Number(usdRaw)
  if (usd == null || !Number.isFinite(usd) || usd <= 0) return null
  const frete = (prod.frete_type ?? 'regular') as 'regular' | 'swap' | 'acessorios'
  const pctRaw = cotacaoParams.value[`frete_${frete}_pct` as const]
  const pct = Number(pctRaw)
  const cambio = Number(cotacaoParams.value.taxa_cambio)
  const adic = Number(cotacaoParams.value.adicional)
  if (!Number.isFinite(pct) || !Number.isFinite(cambio) || !Number.isFinite(adic)) return null
  return usd * (1 + pct) * cambio + adic
}

// Custo BRL pras sub-cells dinâmicas por lote da aba Importação Celular.
// Diferença vs calcularPrevisto: usa params do PRÓPRIO LOTE (taxa,
// frete_pct, adicional), não os globais da Cotação. Cada remessa pode
// ter câmbio/frete diferentes. Fallback pra cotacaoParams quando os
// campos do lote ainda estão null (lote criado antes da migration 0122).
//
// Custo só existe quando o item DESSE lote tem qty E valor_usd
// preenchidos. Sem fallback pro prod.valor_usd geral — era o bug que
// mostrava custo "hipotético" mesmo sem compra real naquele lote.
function custoBRL(prod: Product, lote: Lote): number | null {
  const qty = Number(prod.lote_quantidades?.[lote.id] ?? 0)
  if (!(qty > 0)) return null
  const perLote = prod.lote_valores_usd?.[lote.id]
  if (perLote == null || perLote === '') return null
  const usd = Number(perLote)
  if (!Number.isFinite(usd) || usd <= 0) return null
  const cambio = Number(lote.taxa ?? cotacaoParams.value.taxa_cambio)
  const frete = Number(lote.frete_pct ?? cotacaoParams.value.frete_regular_pct)
  const adic = Number(lote.adicional ?? cotacaoParams.value.adicional)
  if (!Number.isFinite(cambio) || !Number.isFinite(frete) || !Number.isFinite(adic)) return null
  return usd * cambio * (1 + frete) + adic
}

// A chave sai quando o timer dispara (M-279, 02/12/2026): sobrou chave =
// gravação da Cotação pendente, e a releitura automática espera.
const _cotacaoSaveTimers: Record<string, ReturnType<typeof setTimeout>> = {}

// M-411 (03/12/2026): o valor dos campos que gravam ao sair (na grade, Valor e Custo do
// lote; M-409). A resposta do campo de antes redesenha a tela, e o :value comum apagava
// o que se digitava no seguinte.
const vValor = {
  getSSRProps: ({ value }: { value: unknown }) => ({ value: String(value ?? '') }), // o HTML do servidor
  beforeMount(el: HTMLInputElement, { value }: { value: unknown }) {
    el.value = String(value ?? '')
  },
  updated(el: HTMLInputElement, { value, oldValue }: { value: unknown; oldValue: unknown }) {
    if (document.activeElement === el && el.value !== String(oldValue ?? '')) return
    if (el.value !== String(value ?? '')) el.value = String(value ?? '')
  },
}

function scheduleSaveCotacaoParam<K extends keyof CotacaoParams>(field: K, value: string) {
  // Aceita inputs em formato BR (vírgula) ou decimal puro.
  const normalized = String(value).replace(',', '.').trim()
  const n = normalized === '' ? null : Number(normalized)
  if (n == null || !Number.isFinite(n)) return
  ;(cotacaoParams.value as any)[field] = n
  const key = `param_${String(field)}`
  const qs = catQs() // M-411: o departamento de quando se digitou, não o de quando grava
  if (_cotacaoSaveTimers[key]) clearTimeout(_cotacaoSaveTimers[key])
  _cotacaoSaveTimers[key] = setTimeout(async () => {
    delete _cotacaoSaveTimers[key]
    try {
      const out = await api<CotacaoParams>(
        `/api/importacao/cotacao/params?${qs}`,
        { method: 'PATCH', body: { [field]: n } },
      )
      // M-411: só o campo que gravou (o seguinte pode estar esperando a vez dele).
      cotacaoParams.value = { ...cotacaoParams.value, [field]: out[field] }
    } catch (e: any) {
      errorText.value = `Falha ao salvar ${String(field)}: ${e?.data?.detail?.code || 'erro'}`
    }
  }, 600)
}

function scheduleSaveCotacaoProduto(
  prod: Product,
  field: 'valor_usd' | 'valor_brl_realizado' | 'frete_type',
  value: any,
) {
  let normalized: any = value
  if (field !== 'frete_type') {
    const s = String(value).replace(',', '.').trim()
    normalized = s === '' ? null : Number(s)
    if (normalized != null && !Number.isFinite(normalized)) return
  }
  ;(prod as any)[field] = normalized
  const key = `prod_${prod.id}_${field}`
  if (_cotacaoSaveTimers[key]) clearTimeout(_cotacaoSaveTimers[key])
  _cotacaoSaveTimers[key] = setTimeout(async () => {
    delete _cotacaoSaveTimers[key]
    try {
      await api(`/api/importacao/cotacao/produto/${prod.id}`, {
        method: 'PATCH', body: { [field]: normalized },
      })
    } catch (e: any) {
      errorText.value = `Falha ao salvar ${String(field)}: ${e?.data?.detail?.code || 'erro'}`
    }
  }, 600)
}

// ── Loaders ───────────────────────────────────────────────────────
// M-280 (02/12/2026): o número da aba Lote — o totais.lotes do resumo dos
// lotes (GET /lotes/resumo, sem categoria), lido com os outros contadores. Nunca
// falha: sem a leitura, null (a aba fica sem número) e o resto segue.
// 02/12/2026: do mesmo resumo, os produtos e a quantidade de cada lote (os da
// rota, que contam todos os itens): o rodapé do painel de lote FECHADO aberto
// pela grade usa estes, como a aba Lote (a linha só com quantidade em lote
// fechado pode sair do GET /products, M-270 item 4). Lote aberto: a grade.
const ROTA_RESUMO_LOTES = '/api/importacao/lotes/resumo'
function totalDoResumo(r: unknown): number | null {
  const n = Number((r as { totais?: { lotes?: unknown } } | null)?.totais?.lotes)
  return Number.isFinite(n) ? n : null
}
// A leitura que deu certo: o número da aba e os números de cada lote.
function aplicarResumoLotes(r: unknown) {
  totalLotes.value = totalDoResumo(r)
  const itens = (r as { items?: unknown } | null)?.items
  const mapa: Record<string, NumerosDoLote> = {}
  if (Array.isArray(itens)) {
    for (const it of itens as Array<{ id?: unknown; produtos?: unknown; quantidade?: unknown; fechamento?: unknown }>) {
      if (it?.id == null) continue
      mapa[String(it.id)] = {
        produtos: Number(it.produtos) || 0,
        quantidade: Number(it.quantidade) || 0,
        fechado: it.fechamento != null && it.fechamento !== '',
      }
    }
  }
  numerosDosLotes.value = mapa
}
// null = a leitura falhou.
async function lerResumoLotes(): Promise<unknown | null> {
  try {
    return await api<unknown>(ROTA_RESUMO_LOTES)
  } catch {
    return null
  }
}
// Depois de criar ou excluir um lote (e de mudar a quantidade num lote
// fechado, de fechar ou reabrir um lote): o número da aba e os do rodapé.
// Falhou, fica o de antes (como na releitura: erro calado, sem piscar).
// 02/12/2026: só a leitura mais nova entra (a resposta velha que chega depois
// não desfaz a nova: fechar o lote durante a leitura de antes, por exemplo).
let leiturasDoResumo = 0
async function atualizarResumoLotes() {
  const vez = ++leiturasDoResumo
  const r = await lerResumoLotes()
  if (r != null && vez === leiturasDoResumo) aplicarResumoLotes(r)
}
// 02/12/2026: os números de um lote no resumo saem (ficaram velhos); o rodapé
// dele conta pela grade até o resumo ser lido de novo.
function esquecerNumerosDoLote(loteId: string) {
  if (!(loteId in numerosDosLotes.value)) return
  const resto = { ...numerosDosLotes.value }
  delete resto[loteId]
  numerosDosLotes.value = resto
}
async function loadAll() {
  loading.value = true
  errorText.value = null
  const qs = catQs()
  try {
    const [cfg, ps, ls, rs, ct, counts, resumoLotes] = await Promise.all([
      api<Config>(`/api/importacao/config?${qs}`),
      api<Product[]>(`/api/importacao/products?${qs}`),
      api<Lote[]>(`/api/importacao/lotes?${qs}`),
      api<{ items: ResumoRow[]; total: string | number }>(`/api/importacao/resumo?${qs}`),
      api<CotacaoGrid>(`/api/importacao/cotacao?${qs}`),
      api<Record<string, number>>('/api/importacao/categoria-counts'),
      lerResumoLotes(),
    ])
    if (resumoLotes != null) aplicarResumoLotes(resumoLotes)
    else totalLotes.value = null
    config.value = cfg
    products.value = ps
    lotes.value = ls
    resumo.value = rs
    cotacao.value = ct
    rebuildCotCells(ct.valores)
    countByCategoria.value = counts
    // Cotação params — só relevante pra celular nesta etapa. Endpoint
    // auto-cria a row na 1ª chamada com defaults, então é seguro chamar
    // sempre (operador acaba inicializando ao abrir a aba pela 1ª vez).
    if (categoria.value === 'celular') {
      try {
        cotacaoParams.value = await api<CotacaoParams>(`/api/importacao/cotacao/params?${qs}`)
      } catch { /* deixa defaults — UI mostra valores razoáveis */ }
      // Frete (etapa 4): carrega ao montar; futuras edições no
      // filtro/toggle disparam reloadFrete() direto.
      await reloadFrete()
    }
  } catch (e: any) {
    errorText.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    loading.value = false
  }
}
// M-280 (02/12/2026): entrando direto pela aba Lote (?cat=lote), só o contador
// dos departamentos; os lotes (e o número da aba) quem lê é o componente da aba.
async function loadContadores() {
  try {
    countByCategoria.value = await api<Record<string, number>>('/api/importacao/categoria-counts')
  } catch { /* as abas ficam com 0 */ }
}
if (abaLote.value) await loadContadores()
else await loadAll()

// Troca de categoria: reseta a sub-tab se não existir na nova, atualiza
// a URL (?cat=) e recarrega tudo.
// M-280 (02/12/2026): saindo da aba Lote, o departamento é sempre relido (o que
// mudou no painel do lote lá vale aqui); para o mesmo departamento de antes, sem
// zerar os filtros (não trocou de departamento).
function setCategoria(c: Categoria) {
  if (abaLote.value) {
    abaLote.value = false
    if (!SUBTABS_BY_CATEGORIA[c].includes(tab.value)) tab.value = 'mala'
    if (c !== categoria.value) {
      categoria.value = c // o watch(categoria) faz o resto
      return
    }
    void router.replace({ query: { ...route.query, cat: c } })
    void loadAll()
    return
  }
  if (c === categoria.value) return
  if (!SUBTABS_BY_CATEGORIA[c].includes(tab.value)) tab.value = 'mala'
  categoria.value = c
}
// A aba Lote: fecha o painel do lote da grade (o da aba é outro) e muda o
// endereço para ?cat=lote. A sub-aba fica guardada para a volta.
function abrirAbaLote() {
  if (abaLote.value) return
  fecharPainelLote()
  abaLote.value = true
  void router.replace({ query: { ...route.query, cat: 'lote' } })
}
watch(categoria, (c) => {
  // M-279: o painel do lote fecha (o lote é do departamento que saiu).
  fecharPainelLote()
  // M-281: os filtros zeram (os nomes são do outro departamento); a busca e
  // as colunas do Layout ficam. M-668: a escolha dos lotes pelo nome zera junto; a
  // Situação (Aberto, Fechado) fica.
  zerarFiltros()
  void router.replace({ query: { ...route.query, cat: c } })
  void loadAll()
})

// M-520 (06/12/2026): saíram scheduleSave e persistProduct (o PATCH
// /api/importacao/products/{id} 0,5 s depois de digitar): só DUIMP e NCM se
// digitavam na linha do produto, e as duas saíram da tela (são do Estoque). A
// rota continua no servidor, sem tela. Quant, Valor, Custo e a setinha do destino
// gravam como antes (adiarCelula e setLoteItemTargetSku, mais abaixo).

async function loadProductsOnly() {
  try {
    products.value = await api<Product[]>(`/api/importacao/products?${catQs()}`)
  } catch { /* ignore */ }
}

// 02/12/2026: "Reabrir" no painel. As linhas que só tinham quantidade em lote
// fechado saíram do GET /products (M-270 item 4); com o lote aberto de novo,
// voltam para a grade, e a Quant delas se digita. A lista é relida na hora (a
// releitura de 60 s pula com o painel aberto); até ela chegar, o rodapé fica
// com os números da rota (quantidadesDoPainel). Chegou sem nada mudar na tela
// enquanto lia (gravação, digitação): entra inteira. Senão, só as linhas que
// faltam entram; as que estão na grade ficam como estão (o que está sendo
// digitado ou gravado nelas não volta ao valor velho). Erro: calado, a grade
// fica como estava.
async function relerLinhasDoLoteReaberto(loteId: string) {
  lotesEsperandoLinhas.value = [...lotesEsperandoLinhas.value, loteId]
  const antes = { digitacoes, gravacoes: gravacoesIniciadas, categoria: categoria.value }
  try {
    const lidos = await api<Product[]>(`/api/importacao/products?${catQs()}`)
    if (!Array.isArray(lidos) || categoria.value !== antes.categoria || abaLote.value || loading.value) return
    if (!gravacaoPendente() && digitacoes === antes.digitacoes && gravacoesIniciadas === antes.gravacoes) {
      products.value = lidos
      return
    }
    const naGrade = new Set(products.value.map((p) => p.id))
    const faltam = lidos.filter((p) => !naGrade.has(p.id))
    // A grade põe em ordem (produtosEmOrdem): entram no fim da lista.
    if (faltam.length) products.value = [...products.value, ...faltam]
  } catch { /* fica a grade de antes */ } finally {
    const i = lotesEsperandoLinhas.value.indexOf(loteId)
    if (i >= 0) lotesEsperandoLinhas.value = lotesEsperandoLinhas.value.filter((_, j) => j !== i)
  }
}

// M-279 (02/12/2026): saíram da tela o "+ Criar produto" (e a janela dele),
// o "Enviar" da coluna Bling e a lixeira do produto: as linhas vêm do
// Estoque (M-270). As rotas (criar, enviar e apagar produto) continuam no
// servidor, sem tela.

// ── Mala: lote actions ────────────────────────────────────────────
async function addLote() {
  const nome = prompt('Nome do novo lote (ex: ml27):')?.trim()
  if (!nome) return
  const abertura = isoToday()
  try {
    const lote = await api<Lote>('/api/importacao/lotes', {
      method: 'POST',
      body: { nome, abertura, categoria: categoria.value },
    })
    lotes.value = [lote, ...lotes.value]
    // 02/12/2026: o número da aba "Lote (N)" muda na hora (antes, só na
    // releitura de 60 s, que pula com cursor em campo, menu ou painel).
    void atualizarResumoLotes()
  } catch (e: any) {
    errorText.value = `Falha ao criar lote: ${e?.data?.detail?.code || 'erro'}`
  }
}

// ── Painel do lote: o que ele devolve (M-275, 02/12/2026) ──────────
// O painel grava sozinho (PATCH, DELETE e os PDFs, pelas rotas de sempre) e
// devolve o lote como o servidor respondeu; aqui ele entra na lista. As
// gravações do painel passam pelo `api` desta página (contadas: a releitura
// automática espera). Antes: fecharLote, removeLote, schedulePatchLote,
// onFretePctChange e persistLote, com os campos no cabeçalho da grade.
function aoAtualizarLote(atualizado: LoteImportacao) {
  const idx = lotes.value.findIndex((l) => l.id === atualizado.id)
  if (idx >= 0) lotes.value[idx] = atualizado as Lote
}
// A data de fechamento mudou (fechou, reabriu ou trocou): o Resumo tem linha
// nova (ao fechar). Fechou Celular ou Mala: o servidor começa a lançar a
// entrada de estoque; vigia o progresso (painel do lote) e avisa no fim.
// 02/12/2026: e os números do rodapé do painel (o resumo dos lotes) são relidos
// na hora (a releitura de 60 s pula com o painel aberto). Reabriu: a lista dos
// produtos também (relerLinhasDoLoteReaberto).
function aoMudarFechamento(atualizado: LoteImportacao) {
  aoAtualizarLote(atualizado)
  void loadResumoOnly()
  void atualizarResumoLotes()
  if (!atualizado.fechamento) void relerLinhasDoLoteReaberto(atualizado.id)
  const dep = String(atualizado.categoria || categoria.value)
  if (atualizado.fechamento && (dep === 'celular' || dep === 'mala')) {
    watchStockPush(atualizado.id, atualizado.nome)
  }
}
// Excluído: sai da lista; o painel dele fecha (as quantidades dele sumiram
// dos produtos, que são relidos).
// 02/12/2026: e o número da aba "Lote (N)" muda na hora.
function aoExcluirLote(excluido: Pick<Lote, 'id'>) {
  if (painelLoteId.value === excluido.id) fecharPainelLote()
  lotes.value = lotes.value.filter((l) => l.id !== excluido.id)
  void loadProductsOnly()
  void atualizarResumoLotes()
}
function aoErroLote(mensagem: string) {
  errorText.value = mensagem
}
// Fechar o lote lança a entrada de estoque: as setinhas de destino (SKU
// destino do item) ainda no ar têm que chegar antes, senão o estoque vai para o
// destino velho e fica "enviado" (não reenvia).
async function drenarDestinos() {
  if (pendingItemTargetPatches.size > 0) {
    await Promise.allSettled(Array.from(pendingItemTargetPatches.values()))
  }
}

// M-410 (03/12/2026): as gravações das células dos lotes (Quant, Valor e Custo) que
// esperam os 0,4 s (a chave é a do saveTimers): a coluna que vai sair da tela grava
// antes. Valor e Custo só entram aqui ao sair do campo: com o cursor nele, sai (só os
// da grade: os campos do painel do lote têm o mesmo data-lote, e o painel continua).
const celulasPendentes = new Map<string, { loteId: string; gravar: () => void }>()
function adiarCelula(key: string, loteId: string, persistir: () => unknown) {
  if (saveTimers[key]) clearTimeout(saveTimers[key])
  const gravar = () => {
    clearTimeout(saveTimers[key])
    celulasPendentes.delete(key)
    void persistir()
  }
  celulasPendentes.set(key, { loteId, gravar })
  saveTimers[key] = setTimeout(gravar, 400)
}
function gravarCelulasDosLotes(ids: string[]) {
  if (!ids.length || typeof document === 'undefined') return
  const campo = document.activeElement as HTMLElement | null
  if (campo?.dataset?.lote && ids.includes(campo.dataset.lote) && campo.closest('tr[data-produto]')) campo.blur()
  for (const c of [...celulasPendentes.values()]) if (ids.includes(c.loteId)) c.gravar()
}

// ── Mala: lote item (qty cell) ────────────────────────────────────
function scheduleLoteItem(prod: Product, loteId: string, qty: number) {
  // Optimistic local update of the dict the FE renders from.
  prod.lote_quantidades = { ...prod.lote_quantidades, [loteId]: qty }
  adiarCelula(`item_${prod.id}_${loteId}`, loteId, () => persistLoteItem(prod, loteId, qty))
}
async function persistLoteItem(prod: Product, loteId: string, qty: number) {
  const key = `item_${prod.id}_${loteId}`
  delete saveTimers[key]
  try {
    const r = await api<RespostaItem>(`/api/importacao/lotes/${loteId}/items`, {
      method: 'PUT',
      body: { product_id: prod.id, quantidade: qty },
    })
    // Lote previsto changed → refresh lotes.
    // 02/12/2026: sem reler a lista inteira dos produtos. A lista nova trocava
    // o valor das Quant ainda sendo digitadas em outras linhas (com o cursor no
    // campo) pelo do servidor, e o próximo dígito gravava o número errado. Só o
    // item desta linha muda (juntarItemGravado: o id do item, que o seletor de
    // SKU destino do Celular usa).
    juntarItemGravado(prod.id, loteId, r)
    void loadLotesOnly()
    // Lote fechado: os números do rodapé do painel vêm do resumo (relido).
    // 02/12/2026: lote aberto, o rodapé conta pela grade; os números dele no
    // resumo ficaram velhos e saem (não voltam ao rodapé se ele for fechado).
    if (lotes.value.find((l) => l.id === loteId)?.fechamento) void atualizarResumoLotes()
    else esquecerNumerosDoLote(loteId)
  } catch (e: any) {
    errorText.value = `Falha ao salvar quantidade: ${e?.data?.detail?.code || 'erro'}`
  }
}
// A resposta do PUT /lotes/{id}/items: com item_id, o item ficou (criado ou
// mudado); sem item_id e com quantidade 0, o servidor apagou o item (quantidade
// 0 sem valor), e com ele o valor, o custo digitado e o destino daquele lote.
// Outra resposta: nada muda. Entra na linha como está agora (a releitura pode
// ter trocado o objeto); o valor e o custo que ainda vão ser gravados na mesma
// célula (timer pendente) ficam como estão na tela.
type RespostaItem = { item_id?: string | null; quantidade?: number | null } | null | undefined
function juntarItemGravado(prodId: string, loteId: string, r: RespostaItem) {
  const linha = products.value.find((p) => p.id === prodId)
  if (!linha || !r) return
  const sem = <T,>(d: Record<string, T> | undefined): Record<string, T> => {
    const copia = { ...(d || {}) }
    delete copia[loteId]
    return copia
  }
  if (r.item_id) {
    linha.lote_item_ids = { ...(linha.lote_item_ids || {}), [loteId]: String(r.item_id) }
    return
  }
  if (r.quantidade !== 0) return
  linha.lote_item_ids = sem(linha.lote_item_ids)
  linha.lote_target_skus = sem(linha.lote_target_skus)
  if (!saveTimers[`item_valor_${prodId}_${loteId}`]) linha.lote_valores_usd = sem(linha.lote_valores_usd)
  if (!saveTimers[`item_custo_${prodId}_${loteId}`]) linha.lote_custos_manuais = sem(linha.lote_custos_manuais)
}

// Aba Importação Celular: valor USD por (produto, lote). Reusa o
// endpoint PUT /lotes/{id}/items mantendo `quantidade` atual e
// adicionando `valor_usd`. Body vazia → null no DB (limpa o valor).
// M-279 (02/12/2026): o campo mostra "90,00" (pt-BR), então lê vírgula
// decimal e ponto de milhar ("1.234,56"); texto que não é número não grava.
// 02/12/2026: leitura estrita ("9o" não vira 9) e, quando não é número, o
// campo volta ao valor gravado e o aviso diz por quê (antes, o texto ficava no
// campo parecendo gravado). Lida com lerValor (a do Valor realizado do painel
// do lote), porque o campo mostra o milhar com ponto ("1.200,00"): vírgula é
// decimal e ponto seguido de 3 dígitos é milhar ("1.250" = 1.250, como o campo
// mostra; "90.5" = 90,5). Antes, "1.250" gravava 1,25 sem aviso.
function scheduleLoteItemValor(prod: Product, loteId: string, raw: string, alvo?: HTMLInputElement | null) {
  const s = String(raw).trim()
  const lido = lerValor(s)
  if (lido != null && Number.isNaN(lido)) {
    if (alvo) alvo.value = textoValorLote(prod.lote_valores_usd?.[loteId])
    errorText.value = `Valor: "${s}" não é um número.`
    return
  }
  const novo = lido
  // Optimistic update.
  prod.lote_valores_usd = { ...(prod.lote_valores_usd || {}), [loteId]: novo }
  if (alvo) alvo.value = textoValorLote(novo) // Enter: com o cursor ainda nele, o v-valor não escreve
  const key = `item_valor_${prod.id}_${loteId}`
  adiarCelula(key, loteId, async () => {
    delete saveTimers[key]
    const qty = prod.lote_quantidades?.[loteId] || 0
    try {
      const r = await api<RespostaItem>(`/api/importacao/lotes/${loteId}/items`, {
        method: 'PUT',
        body: { product_id: prod.id, quantidade: qty, valor_usd: novo },
      })
      // 02/12/2026: o id do item (o valor pode criar o item antes da Quant).
      juntarItemGravado(prod.id, loteId, r)
      // Realizado/saldo do lote depende disso → recarrega.
      void loadLotesOnly()
    } catch (e: any) {
      errorText.value = `Falha ao salvar valor USD: ${e?.data?.detail?.code || 'erro'}`
    }
  })
}
// Aba Importação Celular: custo BRL manual por (produto, lote) — usado
// só em lotes sem taxa/frete (ex: i48, acessórios em massa). Persiste
// via PATCH /lote_item/{id} (já existia pra `pago`, migration 0128 abriu
// pro custo_manual também). raw vazio → null (limpa).
// 02/12/2026: a mesma leitura estrita do Valor (US$), que entende o milhar com
// ponto que o campo mostra ("1.250"). O que não é número ("6o0", "63,5o") não
// grava: o campo volta ao valor gravado e o aviso diz por quê (antes, o
// parseFloat gravava 6 e 63,5, sem aviso).
function scheduleLoteItemCustoManual(prod: Product, loteId: string, raw: string, alvo?: HTMLInputElement | null) {
  const s = String(raw).trim()
  const lido = lerValor(s)
  if (lido != null && Number.isNaN(lido)) {
    if (alvo) alvo.value = textoCustoManual(prod.lote_custos_manuais?.[loteId])
    errorText.value = `Custo: "${s}" não é um número.`
    return
  }
  const novo = lido
  prod.lote_custos_manuais = { ...(prod.lote_custos_manuais || {}), [loteId]: novo }
  if (alvo) alvo.value = textoCustoManual(novo)
  const key = `item_custo_${prod.id}_${loteId}`
  adiarCelula(key, loteId, async () => {
    delete saveTimers[key]
    try {
      // O PATCH endpoint é por item_id, não por (lote, product). Precisamos
      // primeiro garantir que o item existe — usa o upsert PUT com a
      // quantidade atual (mantém) e depois o PATCH com custo_manual.
      const qty = prod.lote_quantidades?.[loteId] || 0
      const upserted = await api<{ item_id?: string }>(
        `/api/importacao/lotes/${loteId}/items`,
        { method: 'PUT', body: { product_id: prod.id, quantidade: qty } },
      )
      const itemId = upserted?.item_id
      if (itemId) {
        await api(`/api/importacao/lote_item/${itemId}`, {
          method: 'PATCH', body: { custo_manual: novo },
        })
      } else {
        // Fallback: o upsert antigo não retornava item_id. Refetch da
        // lista de lotes/produtos pra obter o id e tentar de novo via
        // próxima edição. Por hora avisa o operador.
        errorText.value = 'Não foi possível salvar o custo manual — recarregue a página.'
      }
      void loadLotesOnly()
    } catch (e: any) {
      errorText.value = `Falha ao salvar custo manual: ${e?.data?.detail?.code || 'erro'}`
    }
  })
}
// Aba Importação Celular: cache de variantes de SKU por item_id. Lazy
// load no focus do dropdown (POR ITEM, porque o "prefixo base" muda
// entre produtos). Migration 0138.
const variantsByItem = ref<Record<string, Array<{ sku: string; name: string | null }>>>({})

async function loadSkuVariants(itemId: string) {
  if (!itemId || variantsByItem.value[itemId]) return
  try {
    const r = await api<{ variants: Array<{ sku: string; name: string | null }> }>(
      `/api/importacao/lote_item/${itemId}/sku-variants`,
    )
    variantsByItem.value = { ...variantsByItem.value, [itemId]: r.variants || [] }
  } catch {
    variantsByItem.value = { ...variantsByItem.value, [itemId]: [] }
  }
}

// Opções do dropdown de destino. Combina: SKU do produto + SKU
// atualmente selecionado (se diferente) + variantes carregadas (lazy).
// Set garante dedupe. Cobre o caso "variantes ainda não carregadas mas
// já existe target_sku setado" — a opção atual aparece de qualquer jeito.
function loteItemSkuOptions(prod: Product, loteId: string): string[] {
  const itemId = prod.lote_item_ids?.[loteId] || ''
  const current = prod.lote_target_skus?.[loteId] || prod.sku
  const all = new Set<string>()
  if (prod.sku) all.add(prod.sku)
  if (current) all.add(current)
  for (const v of variantsByItem.value[itemId] || []) {
    if (v.sku) all.add(v.sku)
  }
  return Array.from(all).sort()
}

// Persiste a escolha do SKU destino no item. raw vazio → null (limpa
// override, volta a usar o SKU do próprio ImportProduct).
async function setLoteItemTargetSku(
  prod: Product, loteId: string, itemId: string, raw: string,
) {
  const novo = raw && raw.trim() && raw.trim() !== prod.sku ? raw.trim() : null
  prod.lote_target_skus = { ...(prod.lote_target_skus || {}), [loteId]: novo }
  const req = api(`/api/importacao/lote_item/${itemId}`, {
    method: 'PATCH', body: { bling_stock_target_sku: novo },
  }).catch((e: any) => {
    errorText.value = `Falha ao salvar SKU destino: ${e?.data?.detail?.code || 'erro'}`
  })
  pendingItemTargetPatches.set(itemId, req)
  try {
    await req
  } finally {
    if (pendingItemTargetPatches.get(itemId) === req) {
      pendingItemTargetPatches.delete(itemId)
    }
  }
}

async function loadLotesOnly() {
  try { lotes.value = await api<Lote[]>(`/api/importacao/lotes?${catQs()}`) } catch { /* ignore */ }
}

// ── Bling stock push: progresso ao vivo + aviso de conclusão ──────
// Fechar lote celular/mala dispara o job que lança as entradas no
// Bling item a item (commit por item no worker → os contadores
// bling_stock_* do GET /lotes avançam em tempo real). Aqui: poll de
// 4s enquanto o lote vigiado tiver item pendente; ao zerar, toast com
// o resumo. Retoma sozinho após F5 no meio do push (watch imediato).
const toasts = useToasts()
const stockWatchSet = ref<Record<string, true>>({})
const stockWatchTimers: Record<string, ReturnType<typeof setTimeout>> = {}

// stockProcessed e stockPending vêm de lib/importacaoLote.ts (M-275: o painel
// do lote usa as mesmas contas na linha Entrada de estoque, com o "lançando"
// enquanto este navegador vigia o lote, stockWatchSet).
function stopStockWatch(loteId: string) {
  const t = stockWatchTimers[loteId]
  if (t) { clearTimeout(t); delete stockWatchTimers[loteId] }
  if (stockWatchSet.value[loteId]) {
    const next = { ...stockWatchSet.value }
    delete next[loteId]
    stockWatchSet.value = next
  }
}
function watchStockPush(loteId: string, nome: string) {
  if (!import.meta.client) return
  if (stockWatchSet.value[loteId]) return
  stockWatchSet.value = { ...stockWatchSet.value, [loteId]: true }
  const startedAt = Date.now()
  const tick = async () => {
    delete stockWatchTimers[loteId]
    await loadLotesOnly()
    const l = lotes.value.find((x) => x.id === loteId)
    // Lote sumiu (trocou de categoria) ou foi reaberto → para em silêncio.
    if (!l || !l.fechamento) { stopStockWatch(loteId); return }
    if ((l.bling_stock_total ?? 0) > 0 && stockPending(l) === 0) {
      const sent = l.bling_stock_sent ?? 0
      const skipped = l.bling_stock_skipped ?? 0
      const errs = l.bling_stock_errors ?? 0
      if (errs > 0) {
        toasts.error(
          `Lote ${nome}: entrada de estoque com ${errs} erro${errs > 1 ? 's' : ''}`,
          `${sent} enviados, ${skipped} pulados, ${errs} com erro. Reabra e feche o lote de novo pra retentar só os que falharam.`,
        )
      } else if (skipped > 0) {
        toasts.warning(
          `Lote ${nome}: entrada de estoque (parcial)`,
          `${sent} enviados, ${skipped} pulados (sem quantidade ou código não encontrado).`,
        )
      } else {
        toasts.success(
          `Lote ${nome}: entrada de estoque lançada ✓`,
          `${sent} ${sent === 1 ? 'item enviado' : 'itens enviados'}.`,
        )
      }
      stopStockWatch(loteId)
      return
    }
    if (Date.now() - startedAt > 20 * 60_000) {
      toasts.warning(
        `Lote ${nome}: entrada de estoque ainda em andamento`,
        'Passou de 20 min — acompanhe pelo painel do lote ou recarregue a página.',
      )
      stopStockWatch(loteId)
      return
    }
    stockWatchTimers[loteId] = setTimeout(tick, 4000)
  }
  stockWatchTimers[loteId] = setTimeout(tick, 2500)
}
// Push em andamento detectado em qualquer reload da lista (F5 no meio,
// ou fechamento feito por outro usuário/navegador) → começa a vigiar.
watch(lotes, (ls) => {
  for (const l of ls) {
    if (l.fechamento && stockProcessed(l) > 0 && stockPending(l) > 0) {
      watchStockPush(l.id, l.nome)
    }
  }
}, { immediate: true })
onBeforeUnmount(() => {
  for (const id of Object.keys(stockWatchTimers)) clearTimeout(stockWatchTimers[id])
})
async function loadResumoOnly() {
  try {
    resumo.value = await api<{ items: ResumoRow[]; total: string | number }>(
      `/api/importacao/resumo?${catQs()}`,
    )
  } catch { /* ignore */ }
}

// ── Resumo: add manual entry ──────────────────────────────────────
const newResumo = reactive({
  data: isoToday(),
  lote_nome: '',
  saldo: '',
  obs: '',
})
const addingResumo = ref(false)
async function addResumo() {
  if (!newResumo.saldo || isNaN(Number(newResumo.saldo))) {
    errorText.value = 'saldo inválido'
    return
  }
  try {
    await api('/api/importacao/resumo', {
      method: 'POST',
      body: {
        categoria: categoria.value,
        data: newResumo.data,
        lote_nome: newResumo.lote_nome.trim() || null,
        saldo: Number(newResumo.saldo),
        obs: newResumo.obs.trim() || null,
      },
    })
    newResumo.lote_nome = ''
    newResumo.saldo = ''
    newResumo.obs = ''
    addingResumo.value = false
    await loadResumoOnly()
  } catch (e: any) {
    errorText.value = `Falha ao incluir lançamento: ${e?.data?.detail?.code || 'erro'}`
  }
}
async function removeResumo(row: ResumoRow) {
  if (!confirm('Excluir esse lançamento?')) return
  try {
    await api(`/api/importacao/resumo/${row.id}`, { method: 'DELETE' })
    await loadResumoOnly()
  } catch (e: any) {
    errorText.value = `Falha ao excluir: ${e?.data?.detail?.code || 'erro'}`
  }
}

// ── Config (parâmetros da fórmula de reposição) ───────────────────
// Editado no campo "Reposição" da barra de filtros da aba Mala (a caixa
// âmbar com tempo de reposição + tempo de estoque saiu no M-4). A coluna
// Reposição é calculada no front e já muda enquanto o prazo é digitado;
// o @change só grava (PATCH) — nada na grade depende de recarregar os
// produtos.
// O mesmo prazo também se edita na Tabela de Preços (mesma row): o PATCH
// leva SÓ o prazo mexido, senão regravaria o tempo_estoque com o valor de
// quando esta tela abriu. A resposta traz a row como está no servidor.
type CampoPrazo = 'tempo_reposicao'
async function saveConfig(campo: CampoPrazo) {
  try {
    // Config é por categoria (migration 0132): a categoria vai por query
    // string, pra qual row alterar.
    config.value = await api<Config>(`/api/importacao/config?${catQs()}`, {
      method: 'PATCH',
      body: { [campo]: config.value[campo] },
    })
  } catch (e: any) {
    // O servidor recusa prazo vazio, quebrado ou fora de 0–999 (422). A
    // Reposição usa o prazo da tela: volta ao que está salvo, senão a grade
    // mostra uma conta que o servidor (e a Tabela de Preços) não tem.
    errorText.value = e?.status === 422
      ? 'Prazo inválido: use um número inteiro de dias, de 0 a 999. Voltou ao que está salvo.'
      : `Falha ao salvar config: ${e?.data?.detail?.code || 'erro'}`
    try {
      config.value = await api<Config>(`/api/importacao/config?${catQs()}`)
    } catch { /* fica o da tela; o aviso acima já está à vista */ }
  }
}

// ── Formatters ────────────────────────────────────────────────────
function fmtMoney(v: string | number | null | undefined): string {
  if (v == null || v === '') return '—'
  const n = Number(v)
  if (!Number.isFinite(n)) return '—'
  return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' })
}
// USD com prefixo "US$" — usado na aba Frete (valores em dólar). O
// `style: currency / currency: USD` produz "US$1,234.56"; queremos
// "US$ 1.234,56" no padrão BR. Por isso formatamos o número à mão.
function fmtUsd(v: string | number | null | undefined): string {
  if (v == null || v === '') return '—'
  const n = Number(v)
  if (!Number.isFinite(n)) return '—'
  return `US$ ${n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}
function loteTotal(prod: Product, loteId: string): number {
  const q = prod.lote_quantidades[loteId] || 0
  return q * Number(prod.custo_bling || 0)
}

// M-240 (02/12/2026): saiu a cor de fundo alternada dos lotes (loteBgClass,
// bege/cinza pela paridade do número). Os lotes ficam sem cor; o começo de
// cada lote é marcado por 16px de espaço (.lote-inicio), sem linha.

// ── Cotação: handlers ─────────────────────────────────────────────
// Autosave pattern mirrors the Mala tab: 500ms debounce per (row, field).
// Fabricante and produto edits go to PATCH; cell edits go to PUT (upsert).

function scheduleCotFab(fab: CotFabricante, field: keyof CotFabricante, value: any) {
  ;(fab as any)[field] = value
  const key = `cot_fab_${fab.id}_${String(field)}`
  if (saveTimers[key]) clearTimeout(saveTimers[key])
  saveTimers[key] = setTimeout(() => { void persistCotFab(fab, field) }, 500)
}
async function persistCotFab(fab: CotFabricante, field: keyof CotFabricante) {
  delete saveTimers[`cot_fab_${fab.id}_${String(field)}`]
  try {
    await api(`/api/importacao/cotacao/fabricantes/${fab.id}`, {
      method: 'PATCH',
      body: { [field]: (fab as any)[field] },
    })
  } catch (e: any) {
    errorText.value = `Falha ao salvar fabricante: ${e?.data?.detail?.code || 'erro'}`
  }
}

function scheduleCotProduto(p: CotProduto, value: string) {
  p.nome = value
  const key = `cot_prod_${p.id}`
  if (saveTimers[key]) clearTimeout(saveTimers[key])
  saveTimers[key] = setTimeout(() => { void persistCotProduto(p) }, 500)
}
async function persistCotProduto(p: CotProduto) {
  delete saveTimers[`cot_prod_${p.id}`]
  try {
    await api(`/api/importacao/cotacao/produtos/${p.id}`, {
      method: 'PATCH',
      body: { nome: p.nome },
    })
  } catch (e: any) {
    errorText.value = `Falha ao salvar produto: ${e?.data?.detail?.code || 'erro'}`
  }
}

function scheduleCotCell(
  prodId: string,
  fabId: string,
  field: 'capacidade' | 'valor_real' | 'valor_usd',
  value: string,
) {
  const cell = getCotCell(prodId, fabId)
  cell[field] = value
  const key = `cot_cell_${prodId}_${fabId}`
  if (saveTimers[key]) clearTimeout(saveTimers[key])
  saveTimers[key] = setTimeout(() => { void persistCotCell(prodId, fabId) }, 400)
}
async function persistCotCell(prodId: string, fabId: string) {
  delete saveTimers[`cot_cell_${prodId}_${fabId}`]
  const cell = getCotCell(prodId, fabId)
  try {
    await api('/api/importacao/cotacao/valores', {
      method: 'PUT',
      body: {
        fabricante_id: fabId,
        produto_id: prodId,
        capacidade: cell.capacidade.trim() === '' ? null : cell.capacidade,
        valor_real: cell.valor_real === '' ? null : Number(cell.valor_real),
        valor_usd: cell.valor_usd === '' ? null : Number(cell.valor_usd),
      },
    })
  } catch (e: any) {
    errorText.value = `Falha ao salvar célula: ${e?.data?.detail?.code || 'erro'}`
  }
}

const addingCotFab = ref(false)
async function addCotFabricante() {
  if (addingCotFab.value) return
  addingCotFab.value = true
  try {
    const fab = await api<CotFabricante>(`/api/importacao/cotacao/fabricantes?${catQs()}`, { method: 'POST' })
    cotacao.value.fabricantes = [...cotacao.value.fabricantes, fab]
  } catch (e: any) {
    errorText.value = `Falha ao criar fabricante: ${e?.data?.detail?.code || 'erro'}`
  } finally {
    addingCotFab.value = false
  }
}
async function removeCotFabricante(fab: CotFabricante) {
  if (!confirm(`Excluir fabricante "${fab.nome || '(sem nome)'}"? Isso apaga TODAS as cotações dele.`)) return
  try {
    await api(`/api/importacao/cotacao/fabricantes/${fab.id}`, { method: 'DELETE' })
    cotacao.value.fabricantes = cotacao.value.fabricantes.filter((f) => f.id !== fab.id)
    // Clean stale cell entries for this fabricante.
    for (const k of Object.keys(cotCells)) {
      if (k.endsWith(`::${fab.id}`)) delete cotCells[k]
    }
  } catch (e: any) {
    errorText.value = `Falha ao excluir fabricante: ${e?.data?.detail?.code || 'erro'}`
  }
}

const addingCotProd = ref(false)
async function addCotProduto() {
  if (addingCotProd.value) return
  addingCotProd.value = true
  try {
    const prod = await api<CotProduto>(`/api/importacao/cotacao/produtos?${catQs()}`, { method: 'POST' })
    cotacao.value.produtos = [...cotacao.value.produtos, prod]
  } catch (e: any) {
    errorText.value = `Falha ao incluir produto: ${e?.data?.detail?.code || 'erro'}`
  } finally {
    addingCotProd.value = false
  }
}
async function removeCotProduto(prod: CotProduto) {
  if (!confirm(`Excluir produto "${prod.nome || '(sem nome)'}"?`)) return
  try {
    await api(`/api/importacao/cotacao/produtos/${prod.id}`, { method: 'DELETE' })
    cotacao.value.produtos = cotacao.value.produtos.filter((p) => p.id !== prod.id)
    for (const k of Object.keys(cotCells)) {
      if (k.startsWith(`${prod.id}::`)) delete cotCells[k]
    }
  } catch (e: any) {
    errorText.value = `Falha ao excluir produto: ${e?.data?.detail?.code || 'erro'}`
  }
}

// ── Releitura automática (M-279, 02/12/2026) ──────────────────────
// O Recarregar saiu: a tela se relê sozinha a cada 60 s, com as leituras que
// ele fazia, só as da sub-aba à vista (Certificações tem as dela e fica de
// fora). Moldes: controle-estoque.vue e logistica.vue. Pula a vez com a aba
// do navegador escondida, com leitura em andamento, com menu, painel do lote
// ou janela aberta, com o cursor num campo ou com gravação pendente (célula,
// lote ou Cotação: o timer que ainda não disparou ou a gravação no ar). Se
// alguém começou a digitar enquanto lia, a resposta é jogada fora. Não liga o
// `loading` (nada pisca), não mexe em rolagem, filtro, busca nem no que foi
// digitado, e erro fica calado (a próxima vez tenta de novo). A de 10 s (dos
// produtos com o "Enviar" pendente) saiu junto com a coluna Bling; a da
// entrada de estoque (4 s, watchStockPush) continua.
const RELEITURA_MS = 60_000
const relendo = ref(false)
// A raiz da tela: os menus abertos (aria-expanded="true") contam só aqui
// dentro (o menu lateral tem grupos abertos o tempo todo).
const raiz = ref<HTMLElement | null>(null)
// Sobe a cada tecla ou escolha em qualquer campo (input/change no documento):
// a leitura que começou antes dela é descartada.
let digitacoes = 0
function notarDigitacao() {
  digitacoes++
}
function gravacaoPendente(): boolean {
  return Object.keys(saveTimers).length > 0
    || Object.keys(_cotacaoSaveTimers).length > 0
    || pendingItemTargetPatches.size > 0
    || gravacoesEmVoo > 0
}
// Painel do lote, a janela desta tela (ajuste de frete) e, pelo DOM, um menu
// aberto na tela ou uma janela (aria-modal, <dialog open>). M-275: as janelas
// do PDF e do pagamento são do painel do lote (aberto, já pula; e são
// aria-modal).
// M-281: os menus Estoque ▾, Layout ▾ e Excel ▾ da barra também (pelo estado
// deles e pelo aria-expanded do botão). M-668: e o Lotes ▾.
function janelaOuMenuAberto(): boolean {
  if (painelLoteId.value || freteAjusteModalOpen.value) return true
  if (menuEstoqueAberto.value || menuLotesAberto.value || menuLayoutAberto.value || menuExcelAberto.value) return true
  if (raiz.value?.querySelector('[aria-expanded="true"]')) return true
  if (typeof document === 'undefined') return false
  return !!document.querySelector('[aria-modal="true"], dialog[open]')
}
function cursorEmCampo(): boolean {
  if (typeof document === 'undefined') return false
  const el = document.activeElement as HTMLElement | null
  return !!el && (['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) || el.isContentEditable)
}
// Por que a vez é pulada (null = lê). O texto só serve ao teste.
function motivoParaPular(): string | null {
  if (!abaLote.value && tab.value === 'certificacoes') return 'certificacoes'
  if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return 'aba escondida'
  if (loading.value || relendo.value) return 'lendo'
  if (janelaOuMenuAberto()) return 'janela'
  if (cursorEmCampo()) return 'campo'
  if (gravacaoPendente()) return 'gravando'
  return null
}
// As leituras do Recarregar (loadAll) que a sub-aba à vista usa; o contador
// dos departamentos (nas abas do alto) em todas. M-280 (02/12/2026): e o número
// da aba Lote (o resumo dos lotes), com os outros contadores. Com a aba Lote
// aberta, só o contador dos departamentos: os lotes (e o número dela) o
// componente da aba relê (ImportacaoLotes.vue), e nada do departamento é lido.
function leiturasDaAba(): Record<string, string> {
  const qs = catQs()
  const urls: Record<string, string> = { counts: '/api/importacao/categoria-counts' }
  if (abaLote.value) return urls
  urls.lotesResumo = ROTA_RESUMO_LOTES
  if (tab.value === 'mala') {
    urls.config = `/api/importacao/config?${qs}`
    urls.products = `/api/importacao/products?${qs}`
    urls.lotes = `/api/importacao/lotes?${qs}`
  } else if (tab.value === 'resumo') {
    urls.resumo = `/api/importacao/resumo?${qs}`
  } else if (tab.value === 'cotacao') {
    if (isCelular.value) {
      urls.products = `/api/importacao/products?${qs}`
      urls.cotacaoParams = `/api/importacao/cotacao/params?${qs}`
    } else {
      urls.cotacao = `/api/importacao/cotacao?${qs}`
    }
  } else if (tab.value === 'frete' && isCelular.value) {
    urls.frete = freteUrl()
  }
  return urls
}
async function releituraAutomatica(): Promise<string> {
  const pulo = motivoParaPular()
  if (pulo) return pulo
  const urls = leiturasDaAba()
  const antes = {
    digitacoes, gravacoes: gravacoesIniciadas, categoria: categoria.value, tab: tab.value, abaLote: abaLote.value,
  }
  relendo.value = true
  try {
    const chaves = Object.keys(urls)
    const respostas = await Promise.allSettled(chaves.map((k) => api<any>(urls[k])))
    // Enquanto lia: alguém digitou, gravou, pôs o cursor num campo, trocou de
    // departamento, de sub-aba ou o filtro do Frete, ou a tela recarregou.
    // 02/12/2026: ou uma gravação começou (mesmo já terminada: Criar lote,
    // Fechar lote no painel…; a resposta velha a apagaria), ou abriu o painel,
    // um menu ou uma janela (como a aba Lote).
    if (digitacoes !== antes.digitacoes || gravacoesIniciadas !== antes.gravacoes || gravacaoPendente()
      || cursorEmCampo() || loading.value || janelaOuMenuAberto()
      || categoria.value !== antes.categoria || tab.value !== antes.tab || abaLote.value !== antes.abaLote
      || (urls.frete && freteUrl() !== urls.frete)) return 'descartada'
    const r: Record<string, any> = {}
    chaves.forEach((k, i) => {
      const x = respostas[i]
      if (x.status === 'fulfilled') r[k] = x.value
    })
    if (r.config) config.value = r.config
    if (r.products) products.value = r.products
    if (r.lotes) lotes.value = r.lotes
    if (r.resumo) resumo.value = r.resumo
    if (r.cotacao) {
      cotacao.value = r.cotacao
      rebuildCotCells(r.cotacao.valores)
    }
    if (r.cotacaoParams) cotacaoParams.value = r.cotacaoParams
    if (r.frete) frete.value = r.frete
    if (r.counts) countByCategoria.value = r.counts
    // Falhou: fica o número de antes (erro calado, sem piscar a aba).
    if (r.lotesResumo) aplicarResumoLotes(r.lotesResumo)
    if (Object.keys(r).length !== chaves.length) return 'relida em parte'
    // 02/12/2026: relida inteira (a tela igual ao servidor), o aviso vermelho de
    // antes some, como fazia o Recarregar (que saiu na M-279). O X também fecha.
    errorText.value = null
    return 'relida'
  } catch {
    return 'erro'
  } finally {
    relendo.value = false
  }
}
let releituraTimer: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  releituraTimer = setInterval(() => { void releituraAutomatica() }, RELEITURA_MS)
  document.addEventListener('input', notarDigitacao, true)
  document.addEventListener('change', notarDigitacao, true)
})
onBeforeUnmount(() => {
  if (releituraTimer) clearInterval(releituraTimer)
  releituraTimer = null
  document.removeEventListener('input', notarDigitacao, true)
  document.removeEventListener('change', notarDigitacao, true)
})
// Trocar de sub-aba fecha o painel do lote (trocar de departamento também:
// watch(categoria), acima).
watch(tab, () => fecharPainelLote())
</script>

<template>
  <!-- M-409 (03/12/2026): o enquadramento da Tabela de Preços (pages/pricing/[tab].vue):
       sem recuo próprio, o título em cima e 16px entre as fileiras (20 depois do título).
       Os −3px embaixo: a tabela na altura cheia (calc(100vh − 290px), em 268,5) passava
       2,5px da janela com o recuo do <main>, e a página ganhava barra de rolagem. -->
  <div ref="raiz" class="space-y-4 lg:-mb-[3px]">
    <PageHeader title="Compras" />

    <!-- Selector top-level de categoria (Celular / Eletro / Mala — M-23) e a aba Lote
         (M-280: o resumo de todos os lotes, ?cat=lote, sem ser departamento). M-240
         (02/12/2026): abas no padrão do tema (.abas-padrao/.aba-padrao/.aba-ativa, do
         globals.css). M-409: sem símbolo e sem contagem. -->
    <div class="abas-padrao">
      <button
        v-for="cat in CATEGORIAS"
        :key="cat.key"
        type="button"
        class="aba-padrao"
        :class="{ 'aba-ativa': !abaLote && categoria === cat.key }"
        @click="setCategoria(cat.key)"
      >
        {{ cat.label }}
      </button>
      <button
        type="button"
        class="aba-padrao"
        :class="{ 'aba-ativa': abaLote }"
        data-aba="lote"
        @click="abrirAbaLote"
      >
        Lote
      </button>
    </div>

    <!-- M-280 (02/12/2026): com a aba Lote aberta, só ela (barra e tabela, em
         components/ImportacaoLotes.vue): sem sub-abas, sem "+ Criar lote" e sem
         nada do departamento. Ela devolve quantos lotes há (`total`). -->
    <ImportacaoLotes v-if="abaLote" @total="(n: number | null) => (totalLotes = n)" />

    <template v-else>
    <!-- As sub-abas, no padrão do tema (M-240, 02/12/2026), numa fileira só delas
         (M-409: o título subiu). M-279 (02/12/2026): o Recarregar saiu de todas; a
         tela se relê sozinha a cada 60 s (releituraAutomatica). M-281 (02/12/2026):
         o "Exportar lote…" e o "Excel" do alto viraram o Excel ▾ da barra da
         sub-aba Importação. -->
    <div class="abas-padrao">
      <button
        v-for="t in availableSubtabs"
        :key="t"
        type="button"
        class="aba-padrao"
        :class="{ 'aba-ativa': tab === t }"
        @click="tab = t"
      >
        {{ subtabLabel(t) }}
      </button>
    </div>

    <!-- 02/12/2026: o aviso some quando a tela se relê inteira (releituraAutomatica)
         ou no X. -->
    <div v-if="errorText" class="text-sm text-destructive flex items-center gap-2" data-aviso-erro>
      <AlertCircle class="size-3.5" /> {{ errorText }}
      <button
        type="button"
        class="inline-flex items-center rounded hover:opacity-70"
        title="Fechar o aviso"
        aria-label="Fechar o aviso"
        data-acao="fechar-aviso"
        @click="errorText = null"
      >
        <X class="size-3.5" />
      </button>
    </div>

    <!-- ─── TAB MALA ─────────────────────────────────────────────── -->
    <div v-if="tab === 'mala'" class="space-y-[13px]">
      <!-- Barra (M-281, 02/12/2026), sem a moldura cinza de antes, no padrão da
           Tabela de Preços (tudo com 28px): [Buscar por SKU ou nome...] (384px; em
           tela menor, a largura que couber) [Estoque ▾] [Lotes ▾] [Layout ▾] [Excel ▾]
           "Reposição [N] dias" [+ Criar lote] (quem edita) e "68 produtos · 4 lotes"
           (os à vista), tudo da esquerda, com 8px (M-409, 03/12/2026). Não cabendo,
           quebra a linha. Saíram "mostrar lotes fechados" (é a Situação do menu
           Lotes, M-668) e o "reposição:" (é o "Filtrar" da Reposição no Layout).
           Botão com filtro ligado: cheio na cor do tema. -->
      <div class="flex flex-wrap items-center gap-2" data-barra-importacao>
        <div class="relative flex-1 min-w-[200px] max-w-sm">
          <Search class="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
          <input
            v-model="search"
            type="search"
            placeholder="Buscar por SKU ou nome..."
            class="h-7 w-full border rounded pl-7 pr-2 py-0 text-sm bg-background"
            data-campo="busca-importacao"
          />
        </div>
        <!-- Estoque ▾: o mesmo filtro do "Filtrar" da linha Estoque do Layout. -->
        <PopoverRoot :open="menuEstoqueAberto" @update:open="(v: boolean) => (menuEstoqueAberto = v)">
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="estoqueLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
              data-acao="estoque"
              :data-filtro-ligado="estoqueLigado ? '1' : undefined"
              title="Filtrar as linhas pelo Estoque"
            >
              Estoque
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-estoque
              class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
            >
              <ImportacaoCaixas
                chave="estoque"
                :opcoes="opcoesDoFiltro('estoque')"
                :desmarcadas="desmarcadasDe('estoque')"
                @update:desmarcadas="(v: string[]) => definirDesmarcadas('estoque', v)"
              />
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <!-- Lotes ▾ (M-668, 08/12/2026), igual ao Estoque: um só "Marcar todas · Limpar"
             no alto e dois grupos. LOTE: uma caixinha por lote do departamento cuja
             Situação está marcada (A–Z, nome em maiúsculas, "Aberto"/"Fechado" em
             cinza à direita; rola depois de 168px). SITUAÇÃO: Aberto e Fechado. Só a
             Situação esconde colunas; lote desmarcado pelo nome filtra os produtos
             pelos lotes à vista. Cheio com alguma Situação ou lote desmarcado. -->
        <PopoverRoot :open="menuLotesAberto" @update:open="(v: boolean) => (menuLotesAberto = v)">
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="lotesLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
              data-acao="lotes"
              :data-filtro-ligado="lotesLigado ? '1' : undefined"
              title="Filtrar os lotes pela Situação ou pelo nome"
            >
              Lotes
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-lotes
              class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="flex h-6 items-center gap-2 px-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-acao="lotes-marcar-todas" @click="marcarTodosLotes(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="lotes-limpar" @click="marcarTodosLotes(false)">Limpar</button>
              </div>
              <div class="border-t pt-0.5">
                <div class="flex h-6 items-center px-1 text-[11px] font-bold uppercase tracking-[0.55px] text-muted-foreground">Lote</div>
                <div class="max-h-[168px] overflow-y-auto">
                  <label
                    v-for="o in opcoesLoteMenu"
                    :key="o.valor"
                    class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 text-xs hover:bg-muted/50"
                  >
                    <input
                      type="checkbox"
                      class="size-4 shrink-0 accent-primary"
                      :checked="!desmarcadasDe('lote').includes(o.valor)"
                      :data-opcao-filtro="`lote:${o.valor}`"
                      @change="marcarLote(o.valor, ($event.target as HTMLInputElement).checked)"
                    />
                    <span class="min-w-0 flex-1 truncate" :title="o.rotulo">{{ o.rotulo }}</span>
                    <span class="shrink-0 text-muted-foreground">{{ o.situacao }}</span>
                  </label>
                  <div v-if="!opcoesLoteMenu.length" class="flex h-6 items-center px-1 text-xs text-muted-foreground">{{ semLoteNoMenu }}</div>
                </div>
              </div>
              <div class="mt-1 border-t pt-0.5">
                <div class="flex h-6 items-center px-1 text-[11px] font-bold uppercase tracking-[0.55px] text-muted-foreground">Situação</div>
                <label
                  v-for="o in OPCOES_SITUACAO_LOTE"
                  :key="o.valor"
                  class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 text-xs hover:bg-muted/50"
                >
                  <input
                    type="checkbox"
                    class="size-4 shrink-0 accent-primary"
                    :checked="!situacoesLoteOcultas.includes(o.valor)"
                    :data-opcao-filtro="`situacao:${o.valor}`"
                    @change="marcarSituacaoLote(o.valor, ($event.target as HTMLInputElement).checked)"
                  />
                  <span class="truncate">{{ o.rotulo }}</span>
                </label>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <!-- Layout ▾: as caixinhas das colunas (lembradas neste navegador) e o
             "Filtrar" de cada uma, menos Código; a caixa do filtro abre logo
             abaixo e várias podem ficar abertas (o menu rola por dentro). No
             visual do Layout do Estoque › Produtos. M-473: arrastar a linha muda
             a ordem das colunas; a caixa aberta do Filtrar anda junto (o mesmo
             bloco). M-668 (08/12/2026): "Lote" (com o Filtrar dele, M-410) e
             "Lotes fechados" saíram daqui: são do botão "Lotes ▾" da barra. -->
        <PopoverRoot :open="menuLayoutAberto" @update:open="(v: boolean) => (menuLayoutAberto = v)">
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="layoutLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
              data-acao="layout"
              :data-filtro-ligado="layoutLigado ? '1' : undefined"
              :title="layoutLigado ? 'Escolher as colunas e filtrar as linhas (há filtro ligado)' : 'Escolher as colunas e filtrar as linhas'"
            >
              Layout
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-layout
              class="z-[70] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
              style="max-height: max(240px, var(--reka-popover-content-available-height))"
            >
              <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-acao="layout-marcar-todas" @click="marcarColunasLayout(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-limpar" @click="marcarColunasLayout(false)">Limpar</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original" @click="ordemOriginal()">Ordem original</button>
              </div>
              <div class="border-t pt-1">
                <div
                  v-for="c in colunasOrdenadas"
                  :key="c.chave"
                  :class="classeDaColuna(c.chave)"
                  :style="estiloDaColuna(c.chave)"
                  :data-ordem-item="c.chave"
                >
                  <div
                    class="flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50 ordem-linha"
                    :data-layout-item="c.chave"
                    @pointerdown="pegarColuna(c.chave, $event)"
                  >
                    <span class="ordem-alca" :title="dicaDaAlca" aria-hidden="true"></span>
                    <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="mostraColuna(c.chave)"
                        :data-campo="`layout-${c.chave}`"
                        @change="mostrarColuna(c.chave, ($event.target as HTMLInputElement).checked)"
                      />
                      <span class="truncate">{{ c.rotulo }}</span>
                    </label>
                    <button
                      v-if="c.filtro"
                      type="button"
                      class="ml-auto shrink-0 text-[11px] text-primary hover:underline"
                      :class="filtroLigado(c.filtro) ? 'font-bold' : 'font-medium'"
                      :data-filtrar="c.filtro"
                      :aria-expanded="filtroAberto(c.filtro) ? 'true' : 'false'"
                      @click="alternarFiltroAberto(c.filtro)"
                    >
                      {{ filtroLigado(c.filtro) ? 'Filtro ligado' : 'Filtrar' }}
                    </button>
                  </div>
                  <div
                    v-if="c.filtro && filtroAberto(c.filtro)"
                    class="mb-1.5 ml-7 mr-1 mt-0.5 rounded border-[0.75px] p-1.5 bg-muted/40"
                    :data-caixa-filtro="c.filtro"
                  >
                    <ImportacaoCaixas
                      v-if="ehFiltroCaixas(c.filtro)"
                      :chave="c.filtro"
                      :opcoes="opcoesDoFiltro(c.filtro)"
                      :desmarcadas="desmarcadasDe(c.filtro)"
                      :placeholder-busca="placeholderDe(c.filtro)"
                      @update:desmarcadas="(v: string[]) => definirDesmarcadas(c.filtro!, v)"
                    />
                    <!-- Custo e 30d: Igual a (já marcado), Maior que ou Menor que e
                         o valor (R$ no Custo; Vendas no 30d). Vazio ou inválido =
                         sem filtro; vírgula é decimal, ponto é milhar. -->
                    <template v-else>
                      <div role="radiogroup" :aria-label="`Comparar ${c.rotulo}`">
                        <label
                          v-for="o in COMPARACOES"
                          :key="o.valor"
                          class="flex h-6 cursor-pointer items-center gap-2 px-1 text-xs"
                        >
                          <input
                            type="radio"
                            class="size-4 shrink-0 accent-primary"
                            :name="`importacao-comparar-${c.filtro}`"
                            :value="o.valor"
                            :checked="filtrosNumero[c.filtro as FiltroDeNumero].op === o.valor"
                            :data-comparacao="`${c.filtro}:${o.valor}`"
                            @change="definirComparacao(c.filtro!, o.valor)"
                          />
                          {{ o.rotulo }}
                        </label>
                      </div>
                      <label class="mt-1 flex items-center gap-2 px-1 text-xs">
                        <span>{{ ROTULO_NUMERO[c.filtro as FiltroDeNumero] }}</span>
                        <input
                          type="text"
                          inputmode="decimal"
                          autocomplete="off"
                          maxlength="12"
                          class="h-7 w-[88px] rounded border bg-background px-1.5 text-xs"
                          :placeholder="c.filtro === 'custo' ? '0,00' : '0'"
                          :value="filtrosNumero[c.filtro as FiltroDeNumero].texto"
                          :aria-label="`${c.rotulo}: ${ROTULO_NUMERO[c.filtro as FiltroDeNumero]}`"
                          :data-campo="`filtro-${c.filtro}-valor`"
                          @input="definirNumero(c.filtro!, ($event.target as HTMLInputElement).value)"
                        />
                      </label>
                    </template>
                  </div>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <!-- Excel ▾: a lista como está na tela (.xlsx feito aqui) ou um lote (o
             arquivo do servidor, como o "Exportar lote…" de antes). -->
        <PopoverRoot :open="menuExcelAberto" @update:open="aoAbrirFecharExcel">
          <PopoverTrigger as-child>
            <button type="button" class="btn btn-sm h-7 py-0" data-acao="excel" title="Baixar em Excel">
              <Download class="h-4 w-4 mr-1" /> Excel
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-excel
              class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="flex h-6 items-center px-1 text-[11px] font-semibold text-muted-foreground">Baixar em Excel</div>
              <label class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 text-xs hover:bg-muted/50">
                <input
                  type="radio"
                  class="size-4 shrink-0 accent-primary"
                  name="importacao-excel-modo"
                  value="lista"
                  :checked="excelModo === 'lista'"
                  data-excel-modo="lista"
                  @change="excelModo = 'lista'"
                />
                A lista como está na tela
              </label>
              <label class="flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" :class="lotesNaTela.length ? 'cursor-pointer' : 'cursor-not-allowed text-muted-foreground'">
                <input
                  type="radio"
                  class="size-4 shrink-0 accent-primary"
                  name="importacao-excel-modo"
                  value="lote"
                  :checked="excelModo === 'lote'"
                  :disabled="!lotesNaTela.length"
                  data-excel-modo="lote"
                  @change="excelModo = 'lote'"
                />
                Um lote
              </label>
              <div v-if="lotesNaTela.length" class="ml-6 max-h-48 overflow-y-auto" role="radiogroup" aria-label="Lote">
                <label
                  v-for="l in lotesNaTela"
                  :key="`excel-${l.id}`"
                  class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 text-xs hover:bg-muted/50"
                >
                  <input
                    type="radio"
                    class="size-4 shrink-0 accent-primary"
                    name="importacao-excel-lote"
                    :value="l.id"
                    :checked="excelModo === 'lote' && excelLoteId === l.id"
                    :data-excel-lote="l.id"
                    @change="escolherLoteExcel(l.id)"
                  />
                  <span class="truncate uppercase">{{ l.nome }}</span>
                </label>
              </div>
              <div class="mt-1 border-t px-1 pt-2">
                <button
                  type="button"
                  class="btn btn-sm btn-primary h-7 w-full py-0"
                  data-acao="excel-baixar"
                  :disabled="!podeBaixarExcel || exportandoLote"
                  @click="baixarExcel"
                >
                  <Download class="h-4 w-4 mr-1" /> Baixar
                </button>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <!-- Prazo da Reposição (config por categoria, o mesmo da Tabela de
             Preços). A coluna Reposição é calculada no front (reposicaoDe)
             e muda enquanto o prazo é digitado; o @change grava só ele
             (saveConfig). A conta aparece no balão. -->
        <label
          class="inline-flex items-center gap-1 text-xs"
          data-prazo-reposicao
          :title="tituloColunaReposicao"
        >
          <span class="text-muted-foreground">Reposição</span>
          <input
            type="number"
            min="0"
            class="campo-barra h-7 w-14 border rounded px-2 text-center bg-background"
            v-model.number="config.tempo_reposicao"
            :disabled="!canEdit"
            @change="saveConfig('tempo_reposicao')"
          />
          <span class="text-muted-foreground">dias</span>
        </label>
        <!-- M-279 (02/12/2026): o "+ Criar produto" saiu (as linhas vêm do Estoque). -->
        <button
          v-if="canEdit"
          type="button"
          class="btn btn-sm btn-primary h-7 py-0"
          data-acao="criar-lote"
          @click="addLote"
        >
          <Plus class="h-4 w-4 mr-1" /> Criar lote
        </button>
        <span class="text-xs text-muted-foreground" data-contagem>{{ textoContagem(filteredProducts.length, lotesNaTela.length) }}</span>
      </div>

      <!-- A tabela rola por dentro da moldura (altura máxima em .grade-e-painel, a
           partir de 1024px de largura; M-409), com o cabeçalho e a Descrição
           parados (position: sticky precisa da rolagem vertical aqui). Em tela
           estreita, quem rola é a página.
           M-240 (02/12/2026): tabela no padrão do tema (.tabela-padrao) e uma
           moldura só, a de fora (0,75px, raio 4px).
           M-275 (02/12/2026): a grade e o painel do lote lado a lado
           (.grade-e-painel): aberto, a grade encolhe e o painel (318px) fica à
           direita; em tela estreita, o painel fica por cima da grade. -->
      <div class="grade-e-painel">
      <div class="border-[0.75px] rounded overflow-auto">
        <table class="tabela-padrao grid-table estoque-grid text-xs border-collapse" :class="{ 'grade-justa': gradeJusta }">
          <thead class="thead-sticky">
            <!-- M-279 (02/12/2026): cabeçalho em 2 linhas, sem traço entre elas
                 (a regra da M-268 no globals.css: o traço de dentro do cabeçalho
                 fica na cor dele; as da esquerda, com rowspan, mantêm o de baixo).
                 Na 1ª, as colunas da esquerda (ocupam as duas) e o nome de cada
                 lote (maiúsculas, negrito do cabeçalho, sublinhado: abre e fecha
                 o painel do lote; aberto, nas cores da .aba-ativa); na 2ª, Quant |
                 Valor | Custo (Celular) ou Quant | Total (Eletro e Mala). Sem
                 lote, uma linha só. DI, Abertura…Adicional, Fechar, a lixeira e o
                 selo do lote saíram: estão no painel. Só a Descrição gruda ao
                 rolar para o lado (z-30: por cima das outras do cabeçalho).
                 M-409: o título "Descrição" à esquerda, em cima do texto. -->
            <tr :class="lotesNaTela.length ? 'cab-1' : 'cab-unica'">
              <!-- M-281: só as colunas que o Layout deixa à vista. -->
              <th
                v-for="col in colunasEsquerdaVisiveis"
                :key="col.chave"
                :rowspan="rowspanCabecalho"
                class="col-head"
                :class="col.chave === 'descricao' ? 'col-descricao sticky left-0 z-30' : ''"
                :style="larguraColuna(col.largura)"
                :title="tituloCabecalho(col.chave)"
                v-bind="cabecalhoDaColuna(col.chave)"
              >{{ col.rotulo }}</th>
              <!-- M-520 (06/12/2026): DUIMP e NCM (digitadas por produto) saíram; o
                   1º lote vem logo depois da Reposição (ou da última coluna à vista). -->
              <th
                v-for="lote in lotesNaTela"
                :key="`lote-nome-${lote.id}`"
                :colspan="isCelular ? 3 : 2"
                class="lote-nome lote-inicio"
              >
                <button
                  type="button"
                  class="lote-link uppercase underline"
                  :class="{ 'aba-ativa': painelLoteId === lote.id }"
                  :aria-expanded="painelLoteId === lote.id ? 'true' : 'false'"
                  :title="`Abrir ou fechar o painel do lote ${lote.nome}`"
                  :data-lote-nome="lote.id"
                  @click="alternarPainelLote(lote)"
                >{{ lote.nome }}</button>
              </th>
            </tr>
            <tr v-if="lotesNaTela.length" class="cab-2">
              <!-- Sub-cabeçalho de cada lote, em cima das células do corpo. -->
              <template v-for="lote in lotesNaTela" :key="`lote-rh-${lote.id}`">
                <th class="col-quant lote-inicio">Quant</th>
                <template v-if="isCelular">
                  <th class="col-valor">Valor</th>
                  <th class="col-custo">Custo</th>
                </template>
                <th v-else class="col-total">Total</th>
              </template>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!loading && filteredProducts.length === 0">
              <td :colspan="colunasGrade" class="text-muted-foreground">
                <!-- Texto grudado à esquerda: a linha tem a largura de todos
                     os lotes (no Celular, milhares de px) e, centralizado,
                     ficava fora da tela. Sobrou produto fora da lista = a
                     busca ou um filtro esconderam todos ("Limpar filtro"
                     limpa tudo, M-281). M-279: as linhas vêm do Estoque (sem
                     "Criar produto"). -->
                <div class="sticky left-0 w-fit px-2 py-3">
                  <template v-if="products.length">
                    Nenhum produto com esse filtro.
                    <button
                      type="button"
                      class="ml-1 underline hover:text-foreground"
                      @click="limparFiltro"
                    >Limpar filtro</button>
                  </template>
                  <template v-else>Nenhum produto.</template>
                </div>
              </td>
            </tr>
            <!-- M-240 (02/12/2026): sem listra e sem hover próprio; a linha inteira
                 com o mouse vem da .tabela-padrao. M-279 (02/12/2026): Descrição,
                 Produto modelo, Produto modelo fabricante, Cor, Código e Custo vêm
                 do Estoque, só leitura (texto; vazio "—"). A Descrição fica à
                 esquerda, numa linha só com "…" (o nome inteiro na dica) e é a
                 única que gruda ao rolar para o lado (fundo branco opaco). Estoque,
                 30d e Reposição como antes; os campos dos lotes se digitam (M-520,
                 06/12/2026: DUIMP e NCM saíram). M-281 (02/12/2026): cada coluna
                 da esquerda (menos a Descrição) só com a caixinha dela marcada no
                 Layout; M-473: na ordem dele, cada célula embaixo do título dela. -->
            <tr v-for="row in filteredProducts" :key="row.id" :data-produto="row.id">
              <!-- Estoque e 30d vêm da API, só leitura: Estoque = o do código
                   (no Celular, a soma das tags — o balão lista cada uma); 30d =
                   vendas dos últimos 30 dias (0 é dado: não vendeu). Reposição =
                   a conta com o prazo da barra de filtros, feita aqui
                   (reposicaoDe); negativa em vermelho. -->
              <template v-for="col in colunasEsquerdaVisiveis" :key="col.chave">
                <td v-if="col.chave === 'descricao'" class="col-descricao sticky left-0 bg-background z-10 whitespace-nowrap" :style="larguraColuna(col.largura)" :title="tituloDescricao(row)">
                  <!-- M-519: Compras desligado (ou kit) com quantidade em lote aberto: o ícone
                       âmbar e a dica, até o lote fechar. -->
                  <div class="whitespace-nowrap"><span
                    v-if="row.dica_compras"
                    class="dica-compras mr-1 inline-flex align-middle text-amber-600 dark:text-amber-400"
                    data-dica-compras
                    role="img"
                    :aria-label="row.dica_compras"
                  ><AlertCircle class="size-3" /></span>{{ descricaoDaLinha(row) || '—' }}</div>
                </td>
                <td v-else-if="col.chave === 'produto_modelo'"><div class="texto-corte" :title="row.produto_modelo || undefined">{{ row.produto_modelo || '—' }}</div></td>
                <td v-else-if="col.chave === 'produto_modelo_fabricante'"><div class="texto-corte" :title="row.produto_modelo_fabricante || undefined">{{ row.produto_modelo_fabricante || '—' }}</div></td>
                <td v-else-if="col.chave === 'cor'"><div class="texto-corte" :title="corDaLinha(row) || undefined">{{ corDaLinha(row) || '—' }}</div></td>
                <td v-else-if="col.chave === 'codigo'"><div class="texto-corte" :title="codigoDaLinha(row) || undefined">{{ codigoDaLinha(row) || '—' }}</div></td>
                <td v-else-if="col.chave === 'custo'" class="whitespace-nowrap">{{ textoCusto(row) }}</td>
                <td v-else-if="col.chave === 'estoque'" :title="tituloEstoque(row)">{{ row.estoque_bling ?? '—' }}</td>
                <td v-else-if="col.chave === 'vendas_30d'">{{ row.vendas_30d ?? '—' }}</td>
                <td v-else-if="col.chave === 'reposicao'" :class="classeReposicao(row)" :title="tituloReposicao(row)">{{ textoReposicao(row) }}</td>
              </template>
              <!-- Per-lote cells align directly under the last-row
                   sub-headers. Mala: 2 cells (quant + total). Celular:
                   3 cells (quant + valor USD editável + custo BRL
                   computed via custoBRL(prod, lote)). -->
              <template v-for="lote in lotesNaTela" :key="`cell-${row.id}-${lote.id}`">
                <td class="lote-quant-cell lote-inicio">
                  <div class="quant-cell-wrap">
                    <input
                      type="number"
                      class="cell-input"
                      :class="{ 'quant-input-cel': isCelular && row.lote_item_ids?.[lote.id] && (row.lote_quantidades[lote.id] || 0) > 0 }"
                      :value="row.lote_quantidades[lote.id] ?? ''"
                      :disabled="!canEdit"
                      @input="(e) => scheduleLoteItem(row, lote.id, Number((e.target as HTMLInputElement).value) || 0)"
                    />
                    <!-- Seletor de SKU destino DENTRO da célula da quantidade.
                         Native <select> reduzido a uma setinha no canto (não
                         clipa em overflow, ao contrário de popover custom).
                         Clicar abre a lista de destinos; o número continua
                         editável. Caret fica âmbar quando há override ativo
                         (target != SKU do produto). Só Celular + item_id +
                         qty>0 (permite corrigir mesmo com lote fechado). -->
                    <select
                      v-if="isCelular
                        && row.lote_item_ids?.[lote.id]
                        && (row.lote_quantidades[lote.id] || 0) > 0"
                      class="quant-dest-overlay"
                      :class="{ 'has-override': !!row.lote_target_skus?.[lote.id] && row.lote_target_skus[lote.id] !== row.sku }"
                      :value="row.lote_target_skus?.[lote.id] || row.sku"
                      :disabled="!canEdit"
                      :title="`Destino: ${row.lote_target_skus?.[lote.id] || row.sku} (clique para mudar)`"
                      @focus="() => loadSkuVariants(row.lote_item_ids![lote.id])"
                      @change="(e) => setLoteItemTargetSku(row, lote.id, row.lote_item_ids![lote.id], (e.target as HTMLSelectElement).value)"
                    >
                      <option v-for="sku in loteItemSkuOptions(row, lote.id)" :key="sku" :value="sku">{{ sku }}</option>
                    </select>
                  </div>
                </td>
                <template v-if="isCelular">
                  <!-- Valor (US$) no formato pt-BR ("90,00"); grava ao sair. -->
                  <td>
                    <input
                      v-valor="textoValorLote(row.lote_valores_usd?.[lote.id])"
                      inputmode="decimal" class="cell-input" :data-lote="lote.id"
                      :disabled="!canEdit"
                      @change="(e) => scheduleLoteItemValor(row, lote.id, (e.target as HTMLInputElement).value, e.target as HTMLInputElement)"
                    />
                  </td>
                  <!-- Lote sem taxa/frete (ex: I48) → custo BRL é
                       digitado manual. Senão → calculado via fórmula. -->
                  <td
                    v-if="lote.taxa != null && lote.frete_pct != null"
                    class="whitespace-nowrap"
                  >
                    {{ fmtMoney(custoBRL(row, lote)) }}
                  </td>
                  <td v-else>
                    <input
                      v-valor="textoCustoManual(row.lote_custos_manuais?.[lote.id])"
                      inputmode="decimal"
                      class="cell-input" placeholder="0,00" :data-lote="lote.id"
                      :disabled="!canEdit"
                      @change="(e) => scheduleLoteItemCustoManual(row, lote.id, (e.target as HTMLInputElement).value, e.target as HTMLInputElement)"
                    />
                  </td>
                </template>
                <td v-else class="whitespace-nowrap">{{ fmtMoney(loteTotal(row, lote.id)) }}</td>
              </template>
            </tr>
          </tbody>
        </table>
      </div>
      <!-- Painel do lote (M-275): pelo departamento do lote; grava sozinho e
           devolve o lote (aoAtualizarLote…). Fechar o painel ou trocar de lote
           grava o que ficou digitado. -->
      <ImportacaoLotePainel
        v-if="painelLote"
        :lote="painelLote"
        :produtos="quantidadesDoPainel.produtos"
        :pecas="quantidadesDoPainel.pecas"
        :vigiando="!!stockWatchSet[painelLote.id]"
        :api="api"
        :antes-de-fechar="drenarDestinos"
        @atualizado="aoAtualizarLote"
        @fechamento="aoMudarFechamento"
        @excluido="aoExcluirLote"
        @erro="aoErroLote"
        @recarregar="loadLotesOnly"
        @fechar="fecharPainelLote"
      />
      </div>
    </div>

    <!-- ─── TAB RESUMO ───────────────────────────────────────────── -->
    <!-- M-411 (03/12/2026): Resumo, Cotação e Frete com a barra (28px, da esquerda) e a
         tabela (.moldura-aba) no lugar das da sub-aba Importação. -->
    <div v-if="tab === 'resumo'" class="space-y-[13px]">
      <div class="flex min-h-[28px] flex-wrap items-center gap-2" data-barra="resumo">
        <button
          v-if="canEdit"
          type="button"
          class="btn btn-sm btn-primary h-7 py-0"
          @click="addingResumo = !addingResumo"
        >
          <Plus class="h-4 w-4 mr-1" /> Incluir lançamento
        </button>
        <span class="text-xs text-muted-foreground">{{ resumo.items.length }} lançamento(s)</span>
      </div>

      <div v-if="addingResumo" class="border rounded-md p-3 bg-muted/20 space-y-2 max-w-xl">
        <div class="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs">
          <label>Data <input v-model="newResumo.data" type="date" class="w-full h-7 border rounded px-2 bg-background" /></label>
          <label>Lote (livre) <input v-model="newResumo.lote_nome" type="text" placeholder="ml25" class="w-full h-7 border rounded px-2 bg-background" /></label>
          <label>Saldo (R$) <input v-model="newResumo.saldo" type="number" step="0.01" class="w-full h-7 border rounded px-2 bg-background text-right" /></label>
          <label>Obs <input v-model="newResumo.obs" type="text" class="w-full h-7 border rounded px-2 bg-background" /></label>
        </div>
        <div class="flex gap-2">
          <button class="rounded-md bg-primary text-primary-foreground px-3 py-1 text-sm" @click="addResumo">Salvar</button>
          <button class="rounded-md border px-3 py-1 text-sm" @click="addingResumo = false">Cancelar</button>
        </div>
      </div>

      <!-- M-240 (02/12/2026): .tabela-padrao (cabeçalho na cor do tema, célula
           branca 12px/400, sem listra nem linha vertical) e uma moldura só.
           Tudo no centro, menos a Data (1ª coluna); negrito só no Total. -->
      <div class="moldura-aba border-[0.75px] rounded overflow-auto">
        <table class="tabela-padrao grid-table w-full text-xs border-collapse">
          <thead class="thead-sticky">
            <tr>
              <th class="w-32">Data</th>
              <th class="w-28">Lote</th>
              <th class="w-40">Saldo (R$)</th>
              <th>Obs</th>
              <th v-if="canDelete" class="w-8"></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in resumo.items" :key="row.id">
              <td>{{ textoData(row.data) }}</td>
              <td>{{ row.lote_nome || '—' }}</td>
              <td class="whitespace-nowrap" :class="Number(row.saldo) < 0 ? 'text-emerald-700' : ''">
                {{ fmtMoney(row.saldo) }}
              </td>
              <td>{{ row.obs || '—' }}</td>
              <td v-if="canDelete">
                <button class="text-muted-foreground hover:text-destructive" @click="removeResumo(row)">
                  <Trash2 class="size-3" />
                </button>
              </td>
            </tr>
          </tbody>
          <tfoot>
            <tr class="font-semibold">
              <td colspan="2">Total</td>
              <td class="whitespace-nowrap">{{ fmtMoney(resumo.total) }}</td>
              <td :colspan="canDelete ? 2 : 1"></td>
            </tr>
          </tfoot>
        </table>
      </div>
    </div>

    <!-- ─── TAB COTAÇÃO ──────────────────────────────────────────
         Tabela INDEPENDENTE — não puxa de import_products, sem fórmulas.
         Cabeçalho com 6 linhas por fabricante:
           1) nome do fabricante (colspan=3 + botão excluir)
           2..5) obs1..obs4 (colspan=3 cada, editáveis)
           6) sub-cabeçalho capacidade | R$ | USD
         Coluna fixa de produto à esquerda (rowspan=6). Per-célula upsert
         direto (PUT /cotacao/valores) — célula vazia em todos os 3 campos
         é deletada server-side. -->
    <div v-if="tab === 'cotacao' && categoria !== 'celular'" class="space-y-[13px]">
      <div class="flex min-h-[28px] flex-wrap items-center gap-2" data-barra="cotacao">
        <button
          v-if="canEdit"
          type="button"
          class="btn btn-sm btn-primary h-7 py-0"
          :disabled="addingCotProd"
          @click="addCotProduto"
        >
          <Plus class="h-4 w-4 mr-1" /> Incluir Produto
        </button>
        <button
          v-if="canEdit"
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="addingCotFab"
          @click="addCotFabricante"
        >
          <Plus class="h-4 w-4 mr-1" /> Criar Fabricante
        </button>
        <span class="text-xs text-muted-foreground">
          {{ cotacao.produtos.length }} produto(s) · {{ cotacao.fabricantes.length }} fabricante(s)
        </span>
      </div>

      <!-- M-240 (02/12/2026): .tabela-padrao e uma moldura só; sem border-l
           por fabricante (o começo de cada um é marcado por 16px de espaço,
           .fab-inicio); nome do fabricante sem maiúsculas forçadas. -->
      <div class="moldura-aba border-[0.75px] rounded overflow-auto">
        <table class="tabela-padrao cot-table text-xs border-collapse">
          <thead class="thead-sticky">
            <!-- Row 1: nome do fabricante -->
            <tr>
              <th rowspan="6" class="cot-prod-head">Produto</th>
              <template v-for="fab in cotacao.fabricantes" :key="`fab-head-${fab.id}`">
                <th colspan="3" class="cot-fab-name fab-inicio">
                  <div class="flex items-center gap-1">
                    <input
                      class="cot-input text-center flex-1"
                      :value="fab.nome"
                      :disabled="!canEdit"
                      placeholder="nome do fabricante"
                      @input="(e) => scheduleCotFab(fab, 'nome', (e.target as HTMLInputElement).value)"
                    />
                    <button
                      v-if="canDelete"
                      class="text-muted-foreground hover:text-destructive shrink-0"
                      :title="`Excluir fabricante ${fab.nome}`"
                      @click="removeCotFabricante(fab)"
                    >
                      <Trash2 class="size-3" />
                    </button>
                  </div>
                </th>
              </template>
              <th v-if="canDelete" rowspan="6" class="w-8"></th>
            </tr>
            <!-- Rows 2..5: obs1..obs4 -->
            <tr v-for="i in 4" :key="`obs-row-${i}`">
              <template v-for="fab in cotacao.fabricantes" :key="`fab-obs${i}-${fab.id}`">
                <td colspan="3" class="cot-fab-obs fab-inicio">
                  <input
                    class="cot-input"
                    :value="(fab as any)[`obs${i}`] ?? ''"
                    :disabled="!canEdit"
                    :placeholder="`obs ${i}`"
                    @input="(e) => scheduleCotFab(fab, (`obs${i}` as keyof CotFabricante), (e.target as HTMLInputElement).value)"
                  />
                </td>
              </template>
            </tr>
            <!-- Row 6: sub-headers -->
            <tr>
              <template v-for="fab in cotacao.fabricantes" :key="`fab-subh-${fab.id}`">
                <th class="cot-sub-head fab-inicio">Capacidade</th>
                <th class="cot-sub-head">R$</th>
                <th class="cot-sub-head">USD</th>
              </template>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!loading && cotacao.produtos.length === 0">
              <td :colspan="1 + cotacao.fabricantes.length * 3 + (canDelete ? 1 : 0)" class="py-6 text-center text-muted-foreground">
                Nenhum produto. Clique em "Incluir Produto" para começar.
              </td>
            </tr>
            <tr v-for="prod in cotacao.produtos" :key="prod.id">
              <td class="cot-prod-cell">
                <input
                  class="cot-input"
                  :value="prod.nome"
                  :disabled="!canEdit"
                  placeholder="nome do produto"
                  @input="(e) => scheduleCotProduto(prod, (e.target as HTMLInputElement).value)"
                />
              </td>
              <template v-for="fab in cotacao.fabricantes" :key="`cell-${prod.id}-${fab.id}`">
                <td class="fab-inicio">
                  <input
                    class="cot-input"
                    :value="getCotCell(prod.id, fab.id).capacidade"
                    :disabled="!canEdit"
                    @input="(e) => scheduleCotCell(prod.id, fab.id, 'capacidade', (e.target as HTMLInputElement).value)"
                  />
                </td>
                <td>
                  <input
                    type="number"
                    step="0.01"
                    class="cot-input"
                    :value="getCotCell(prod.id, fab.id).valor_real"
                    :disabled="!canEdit"
                    @input="(e) => scheduleCotCell(prod.id, fab.id, 'valor_real', (e.target as HTMLInputElement).value)"
                  />
                </td>
                <td>
                  <input
                    type="number"
                    step="0.01"
                    class="cot-input"
                    :value="getCotCell(prod.id, fab.id).valor_usd"
                    :disabled="!canEdit"
                    @input="(e) => scheduleCotCell(prod.id, fab.id, 'valor_usd', (e.target as HTMLInputElement).value)"
                  />
                </td>
              </template>
              <td v-if="canDelete">
                <button class="text-muted-foreground hover:text-destructive" @click="removeCotProduto(prod)" :title="`Excluir ${prod.nome || 'produto'}`">
                  <Trash2 class="size-3" />
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ─── TAB COTAÇÃO (Celular) ────────────────────────────────
         UI distinta da Cotação de Mala (matriz fabricantes×produtos).
         Pra celular, calcula previsto = usd*(1+frete)*câmbio + adic
         em tempo real, sem persistir. Params globais editáveis no
         topo + tabela 115 produtos com 3 inputs por linha. -->
    <div v-if="tab === 'cotacao' && categoria === 'celular'" class="space-y-[13px]">
      <div
        class="flex min-h-[28px] flex-wrap items-center gap-2"
        data-barra="cotacao"
        title="Parâmetros da fórmula (salvam ao sair do campo)"
      >
        <label class="inline-flex items-center gap-1 text-xs">
          <span class="text-muted-foreground">Taxa USD→BRL</span>
          <input
            v-valor="cotacaoParams.taxa_cambio"
            type="number" step="0.0001" min="0"
            class="campo-barra h-7 w-[72px] border rounded px-2 text-center bg-background"
            :disabled="!canEdit"
            @change="(e) => scheduleSaveCotacaoParam('taxa_cambio', (e.target as HTMLInputElement).value)"
          />
        </label>
        <label class="inline-flex items-center gap-1 text-xs">
          <span class="text-muted-foreground">Adicional (R$)</span>
          <input
            v-valor="cotacaoParams.adicional"
            type="number" step="0.01" min="0"
            class="campo-barra h-7 w-[72px] border rounded px-2 text-center bg-background"
            :disabled="!canEdit"
            @change="(e) => scheduleSaveCotacaoParam('adicional', (e.target as HTMLInputElement).value)"
          />
        </label>
        <label class="inline-flex items-center gap-1 text-xs">
          <span class="text-muted-foreground">Frete regular (0–1)</span>
          <input
            v-valor="cotacaoParams.frete_regular_pct"
            type="number" step="0.0001" min="0" max="1"
            class="campo-barra h-7 w-[72px] border rounded px-2 text-center bg-background"
            :disabled="!canEdit"
            @change="(e) => scheduleSaveCotacaoParam('frete_regular_pct', (e.target as HTMLInputElement).value)"
          />
        </label>
        <label class="inline-flex items-center gap-1 text-xs">
          <span class="text-muted-foreground">Frete swap (0–1)</span>
          <input
            v-valor="cotacaoParams.frete_swap_pct"
            type="number" step="0.0001" min="0" max="1"
            class="campo-barra h-7 w-[72px] border rounded px-2 text-center bg-background"
            :disabled="!canEdit"
            @change="(e) => scheduleSaveCotacaoParam('frete_swap_pct', (e.target as HTMLInputElement).value)"
          />
        </label>
        <label class="inline-flex items-center gap-1 text-xs">
          <span class="text-muted-foreground">Frete acessórios (0–1)</span>
          <input
            v-valor="cotacaoParams.frete_acessorios_pct"
            type="number" step="0.0001" min="0" max="1"
            class="campo-barra h-7 w-[72px] border rounded px-2 text-center bg-background"
            :disabled="!canEdit"
            @change="(e) => scheduleSaveCotacaoParam('frete_acessorios_pct', (e.target as HTMLInputElement).value)"
          />
        </label>
      </div>

      <!-- M-240 (02/12/2026): .tabela-padrao e uma moldura só; tudo no centro,
           menos o Produto (1ª coluna); campos como texto. -->
      <div class="moldura-aba border-[0.75px] rounded overflow-auto">
        <table class="tabela-padrao grid-table w-full text-xs border-collapse">
          <thead class="thead-sticky">
            <tr>
              <th>Produto</th>
              <th style="width: 130px">SKU</th>
              <th style="width: 120px">Valor (R$)</th>
              <th style="width: 100px">USD</th>
              <th style="width: 130px">Tipo frete</th>
              <th style="width: 130px">Previsto (R$)</th>
            </tr>
          </thead>
          <tbody>
            <!-- Todos os produtos da categoria: a busca e o filtro de
                 reposição são da aba Importação e não aparecem aqui.
                 M-519: só os que o servidor manda (Compras = Sim, ou com
                 quantidade em lote aberto). -->
            <tr v-if="!loading && products.length === 0">
              <td colspan="6" class="py-6 text-center text-muted-foreground">
                Nenhum produto na categoria celular.
              </td>
            </tr>
            <tr v-for="prod in products" :key="prod.id">
              <td>{{ prod.modelo_bling || '—' }}</td>
              <td>{{ prod.sku || '—' }}</td>
              <td>
                <input
                  v-valor="prod.valor_brl_realizado"
                  type="number" step="0.01" class="cell-input" :disabled="!canEdit"
                  @change="(e) => scheduleSaveCotacaoProduto(prod, 'valor_brl_realizado', (e.target as HTMLInputElement).value)"
                />
              </td>
              <td>
                <input
                  v-valor="prod.valor_usd"
                  type="number" step="0.01" class="cell-input" :disabled="!canEdit"
                  @change="(e) => scheduleSaveCotacaoProduto(prod, 'valor_usd', (e.target as HTMLInputElement).value)"
                />
              </td>
              <td>
                <select
                  class="cell-input"
                  :value="prod.frete_type ?? 'regular'" :disabled="!canEdit"
                  @change="(e) => scheduleSaveCotacaoProduto(prod, 'frete_type', (e.target as HTMLSelectElement).value)"
                >
                  <option value="regular">Regular</option>
                  <option value="swap">Swap</option>
                  <option value="acessorios">Acessórios</option>
                </select>
              </td>
              <td class="whitespace-nowrap">
                {{ fmtMoney(calcularPrevisto(prod)) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ─── TAB CERTIFICAÇÕES ─────────────────────────────────────
         A mesma tela do menu Suprimentos › Certificações (05/11/2026,
         no lugar da antiga aba Kit). Uma lista só para as três
         categorias: as certificações não são separadas por categoria.
         M-612: o departamento vai junto só para trocar dele limpar a seleção. -->
    <CertificacoesPainel v-if="tab === 'certificacoes'" embutido :departamento="categoria" />

    <!-- ─── TAB FRETE (Celular, etapa 4) ─────────────────────────
         Agrega items dos lotes + ajustes manuais. `valor_unit` e
         `frete_pct` derivam de ImportProduct (aba Cotação) — não há
         input por linha aqui exceto o checkbox `pago`. -->
    <div v-if="tab === 'frete' && categoria === 'celular'" class="space-y-[13px]">
      <!-- Cards de resumo no topo. -->
      <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div class="border rounded-md p-3 bg-amber-50 dark:bg-amber-900/20">
          <div class="text-[10px] uppercase tracking-wide text-amber-700 dark:text-amber-300 font-semibold">
            Total a entregar (US$)
          </div>
          <div class="text-lg font-semibold mt-1">{{ fmtUsd(frete.total_a_entregar) }}</div>
          <div class="text-[10px] text-muted-foreground">lotes ainda sem fechamento</div>
        </div>
        <div class="border rounded-md p-3 bg-red-50 dark:bg-red-900/20">
          <div class="text-[10px] uppercase tracking-wide text-red-700 dark:text-red-300 font-semibold">
            Saldo a pagar (US$)
          </div>
          <div class="text-lg font-semibold mt-1">{{ fmtUsd(frete.saldo_a_pagar) }}</div>
          <div class="text-[10px] text-muted-foreground">lotes fechados + ajustes, ainda não pagos</div>
        </div>
      </div>

      <!-- Filtros + botão de ajuste. -->
      <div class="flex min-h-[28px] flex-wrap items-center gap-2 text-xs" data-barra="frete">
        <label class="inline-flex items-center gap-1">
          <span class="text-muted-foreground">Transportadora:</span>
          <select
            class="h-7 border rounded px-2 bg-background"
            v-model="freteFiltroTransp" @change="reloadFrete"
          >
            <option value="">— todas —</option>
            <option v-for="t in frete.transportadoras" :key="t" :value="t">{{ t }}</option>
          </select>
        </label>
        <label class="inline-flex items-center gap-1">
          <input type="checkbox" class="accent-primary" v-model="freteOcultaPagos" @change="reloadFrete" />
          <span>oculta pagos</span>
        </label>
        <button
          v-if="canEdit"
          type="button"
          class="btn btn-sm btn-primary h-7 py-0"
          @click="openCreateAjuste"
        >
          <Plus class="h-4 w-4 mr-1" /> Ajuste manual
        </button>
      </div>

      <!-- M-240 (02/12/2026): .tabela-padrao e uma moldura só; tudo no centro,
           menos Transportadora (1ª coluna). -->
      <div class="moldura-aba moldura-frete border-[0.75px] rounded overflow-auto">
        <table class="tabela-padrao grid-table w-full text-xs border-collapse">
          <thead class="thead-sticky">
            <tr>
              <th>Transportadora</th>
              <th>Lote</th>
              <th>Abertura</th>
              <th>Fechamento</th>
              <th>Modelo</th>
              <th>Qtd</th>
              <th>Valor unit. (US$)</th>
              <th>Total (US$)</th>
              <th>Frete %</th>
              <th>Saldo (US$)</th>
              <th>Pago</th>
              <th>Ações</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!loading && frete.rows.length === 0">
              <td colspan="12" class="py-6 text-center text-muted-foreground">
                Nenhum item — crie um lote (aba Compras) ou um ajuste manual.
              </td>
            </tr>
            <!-- M-240 (02/12/2026): sem listra e sem o fundo âmbar do ajuste
                 (célula branca). O ajuste se distingue pelo "—" no Pago e pelos
                 botões de Ações (só para quem edita); a coluna Lote só diz
                 "(ajuste)" quando o ajuste vem sem lote (com lote, mostra o nome
                 do lote, como um item). -->
            <tr v-for="r in frete.rows" :key="`${r.kind}-${r.id}`">
              <td>{{ r.transportadora || '—' }}</td>
              <td>{{ r.lote_nome || (r.kind === 'ajuste' ? '(ajuste)' : '—') }}</td>
              <td>{{ textoData(r.abertura) }}</td>
              <td>{{ r.kind === 'item' && !r.fechamento ? 'Pendente' : textoData(r.fechamento) }}</td>
              <td>
                <span v-if="r.modelo_bling">{{ r.modelo_bling }}</span>
                <span v-else>{{ r.obs || '(sem modelo)' }}</span>
              </td>
              <td>{{ r.quantidade ?? '—' }}</td>
              <td class="whitespace-nowrap">{{ r.valor_unit == null ? '—' : fmtUsd(r.valor_unit) }}</td>
              <td class="whitespace-nowrap">{{ r.total == null ? '—' : fmtUsd(r.total) }}</td>
              <td>
                <span v-if="r.frete_pct != null">{{ (Number(r.frete_pct) * 100).toFixed(1).replace('.', ',') }}%</span>
                <span v-else>—</span>
              </td>
              <!-- Saldo aparece como projeção (lote aberto) ou débito
                   (fechado + !pago). Vermelho SÓ pra dívida real
                   — abertos e pagos ficam em cor neutra pra não dar
                   falsa impressão de débito. M-240 (02/12/2026): sem
                   negrito; a cor neutra é a preta da célula. -->
              <td
                class="whitespace-nowrap"
                :class="r.saldo != null && r.fechamento != null && !r.pago && Number(r.saldo) > 0
                  ? 'text-red-700'
                  : ''"
              >
                {{ r.saldo == null ? 'Pendente' : fmtUsd(r.saldo) }}
              </td>
              <td>
                <input
                  v-if="r.kind === 'item'"
                  type="checkbox" :checked="r.pago" :disabled="!canEdit"
                  @change="toggleFretePago(r)"
                />
                <span v-else class="text-muted-foreground">—</span>
              </td>
              <!-- Ações: só em ajustes manuais (linhas de item já têm
                   o checkbox Pago e são gerenciadas pela aba Importação). -->
              <td>
                <div v-if="r.kind === 'ajuste' && canEdit" class="inline-flex items-center gap-1">
                  <button
                    class="rounded p-1 hover:bg-muted text-muted-foreground hover:text-foreground"
                    title="Editar ajuste"
                    @click="openEditAjuste(r)"
                  >
                    <Pencil class="size-3.5" />
                  </button>
                  <button
                    class="rounded p-1 hover:bg-red-50 hover:text-red-700"
                    title="Excluir ajuste"
                    @click="deleteAjuste(r)"
                  >
                    <Trash2 class="size-3.5" />
                  </button>
                </div>
                <span v-else class="text-muted-foreground">—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Modal: Ajuste manual de frete (create ou edit conforme `ajusteEditId`). -->
      <div v-if="freteAjusteModalOpen"
        class="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4"
        @click.self="closeAjusteModal">
        <div class="bg-background rounded-lg shadow-xl w-full max-w-md">
          <div class="flex items-center justify-between border-b px-4 py-3">
            <h3 class="font-semibold text-sm">
              {{ ajusteEditId ? 'Editar ajuste de frete' : 'Ajuste manual de frete' }}
            </h3>
            <button class="text-muted-foreground hover:text-foreground"
              @click="closeAjusteModal">
              <X class="size-4" />
            </button>
          </div>
          <div class="p-4 space-y-3 text-sm">
            <label class="flex flex-col gap-1">
              <span class="text-[10px] text-muted-foreground">Transportadora *</span>
              <input v-model="freteAjusteForm.transportadora"
                class="h-8 border rounded px-2 bg-background" placeholder="ex: Cargo X" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[10px] text-muted-foreground">Data *</span>
              <input v-model="freteAjusteForm.abertura" type="date"
                class="h-8 border rounded px-2 bg-background" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[10px] text-muted-foreground">
                Saldo (US$) * — negativo se for desconto/crédito
              </span>
              <input v-model="freteAjusteForm.saldo" type="number" step="0.01"
                class="h-8 border rounded px-2 bg-background text-right" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[10px] text-muted-foreground">Identificador do ajuste</span>
              <input v-model="freteAjusteForm.lote_nome"
                class="h-8 border rounded px-2 bg-background"
                placeholder="ex: AJ-001 (opcional)" />
            </label>
            <label class="flex flex-col gap-1">
              <span class="text-[10px] text-muted-foreground">Observação</span>
              <input v-model="freteAjusteForm.obs"
                class="h-8 border rounded px-2 bg-background"
                placeholder="motivo, referência etc." />
            </label>
          </div>
          <div class="flex gap-2 justify-end border-t px-4 py-3">
            <button class="rounded-md border px-3 py-1 text-sm"
              @click="closeAjusteModal">Cancelar</button>
            <button class="rounded-md bg-primary text-primary-foreground px-3 py-1 text-sm"
              @click="salvarFreteAjuste">
              {{ ajusteEditId ? 'Salvar' : 'Criar' }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- M-275 (02/12/2026): a janela do pagamento da DUIMP saiu daqui: é do
         painel do lote (ImportacaoLotePagamento.vue). -->
    </template>
  </div>
</template>

<style scoped>
/* M-240 (02/12/2026): Importação no padrão novo das tabelas. Cabeçalho (cor do
 * tema, 11px/700, no centro, quebra entre palavras), célula branca 12px/400
 * preta, traço horizontal rgb(229,231,235), sem linha vertical e a linha
 * inteira com o mouse vêm da .tabela-padrao (globals.css, M-235). Aqui saíram,
 * na origem, a grade em toda célula, o fundo cinza/amarelo das células, as
 * cores e o divisor de 2px dos lotes, a sombra depois da Reposição, o traço
 * escuro entre as linhas e as regras do modo escuro. Fica só o que é desta
 * tela: larguras, recuos, alinhamentos e os campos como texto. */
.grid-table {
  /* width:auto + min-width keeps horizontal scroll natural when there
   * are many columns. Sem isso (w-full sozinho), as colunas dos lotes
   * comprimem pro min-content e o scroll trava antes do último lote.
   * Mesmo padrão de .cot-table / .kit-table. min-width:100% preenche
   * o container quando há poucos lotes (Mala). */
  width: auto;
  min-width: 100%;
}
/* M-657: a sobra da moldura fica depois das colunas. Sem esta célula visual,
 * table-layout:auto repartia a sobra também com a Descrição e sua largura
 * mudava ao filtrar lotes. Não é dado, não entra no Excel nem na contagem. */
.estoque-grid > thead > tr::after,
.estoque-grid > tbody > tr::after {
  content: '';
  display: table-cell;
  width: 100%;
  padding: 0;
}
.estoque-grid > thead > tr::after {
  background-color: hsl(var(--tema-cabecalho));
}
/* M-410 (03/12/2026): filtrada por lote, com um só (ou nenhum), fica na largura das
 * colunas; a moldura, na largura toda. */
.estoque-grid.grade-justa {
  min-width: 0;
}
/* M-275 (02/12/2026): a grade e o painel do lote (318px, componente
 * ImportacaoLotePainel) lado a lado. A grade (o 1º filho, a moldura com a
 * rolagem) ocupa o resto e encolhe quando o painel abre; em tela estreita o
 * painel fica por cima dela (regra no componente; daí o position: relative).
 * M-409 (03/12/2026): a partir de 1024px de largura, a grade rola por dentro e o
 * painel abre na mesma altura (--altura-grade, lida lá). */
.grade-e-painel {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.grade-e-painel > :first-child {
  flex: 1 1 0%;
  min-width: 0;
}
@media (min-width: 1024px) {
  .grade-e-painel {
    --altura-grade: max(240px, calc(100vh - 290px));
  }
  .grade-e-painel > :first-child {
    max-height: var(--altura-grade);
  }
}
/* M-411 (03/12/2026): a moldura da tabela do Resumo, da Cotação e do Frete (esta embaixo
 * dos dois quadros) rola por dentro, como a grade acima; linha de 34px. */
@media (min-width: 1024px) {
  .moldura-aba {
    max-height: max(240px, calc(100vh - 290px));
  }
  .moldura-frete {
    max-height: max(240px, calc(100vh - 410px));
  }
}
.moldura-aba > table > :is(tbody, tfoot) > tr {
  height: 34px;
}
/* Recuo lateral de 3px; a borda é a da .tabela-padrao (só o traço de baixo). */
.grid-table th,
.grid-table td {
  padding: 2px 3px;
  vertical-align: middle;
}
/* M-411: a 1ª coluna, à esquerda, com 8px (menos a linha de aviso, de uma célula só; na
 * Cotação de Eletro e Mala, o campo já dá os 8px). */
.moldura-aba > .grid-table > * > tr > :first-child:not(:only-child),
.cot-table th.cot-prod-head {
  padding-left: 8px;
}
/* Começo de cada lote (rótulos, Quant do sub-cabeçalho e Quant do corpo):
 * 16px de espaço no lugar da linha vertical. */
.grid-table th.lote-inicio,
.grid-table td.lote-inicio {
  padding-left: 16px;
}
/* Sticky <thead>: cabeçalho inteiro (8 linhas + lotes) fica fixo no topo
 * ao rolar. Substitui o sticky por-célula que existia em .col-head — o
 * thead inteiro viaja junto agora, então as 8 linhas dos lotes
 * (abertura/fechamento/previsto/realizado/saldo/prazo/quant) ficam
 * sempre visíveis. O fundo opaco de cada <th>/<td> é o do cabeçalho da
 * .tabela-padrao, então não fica transparente sobre o body. As colunas
 * fixas do corpo (Celular) têm fundo branco opaco pelo bg-background. */
.thead-sticky {
  position: sticky;
  top: 0;
  /* 20 (não 10): empatava com as colunas sticky do corpo (z-10) e
   * era coberto ao rolar vertical na aba Celular. Bate com o padrão
   * da Tabela de Preços (thead z-20, corpo z-10). */
  z-index: 20;
}
/* Campos da tabela como texto simples: sem fundo, sem borda e sem seta; a
 * letra e o alinhamento são os da célula (12px, no centro; o Produto à
 * esquerda). A caixinha só aparece no foco. */
.cell-input {
  width: 100%;
  border: 0;
  background: transparent;
  padding: 2px 3px;
  font-size: inherit;
  color: inherit;
  text-align: inherit;
}
select.cell-input {
  -webkit-appearance: none;
  -moz-appearance: none;
  appearance: none;
  text-align-last: center;
  cursor: pointer;
}
.cell-input:focus {
  outline: 1px solid hsl(var(--primary));
  background: hsl(var(--background));
}
/* Sem edição (só ver): mesma letra preta da célula (M-240, 02/12/2026: sem o
 * cinza de 70%); só o cursor diz que não edita. A permissão não muda. */
.cell-input:disabled {
  cursor: not-allowed;
  opacity: 1;
  background: transparent;
}
/* Sem as setinhas dos campos de número (tabela, Cotação e, na barra, o prazo da Reposição
 * e os parâmetros da Cotação, M-409 e M-411: com elas o número saía do centro). M-279: os campos do lote saíram do
 * cabeçalho (estão no painel do lote). */
.cell-input::-webkit-outer-spin-button,
.cell-input::-webkit-inner-spin-button,
.cot-input::-webkit-outer-spin-button,
.cot-input::-webkit-inner-spin-button,
.campo-barra::-webkit-outer-spin-button,
.campo-barra::-webkit-inner-spin-button {
  -webkit-appearance: none;
  margin: 0;
}
.cell-input[type='number'],
.cot-input[type='number'],
.campo-barra {
  -moz-appearance: textfield;
  appearance: textfield;
}

/* ── Cabeçalho em 2 linhas (M-279, 02/12/2026) ──────────────────────
 * 1ª linha: as colunas da esquerda (rowspan 2) e o nome de cada lote; 2ª:
 * Quant | Valor | Custo (Celular) ou Quant | Total (Eletro e Mala). Alturas
 * da prévia: 24 + 22 (sem lote, a linha única tem as duas: 46); linha do
 * corpo 34 (M-409, 03/12/2026; era 27). Cor, letra (11px/700), centro e quebra só entre palavras vêm da
 * .tabela-padrao; o traço entre as duas linhas some pela regra da M-268. */
.col-head {
  vertical-align: middle;
}
.estoque-grid > thead > tr.cab-1 {
  height: 24px;
}
.estoque-grid > thead > tr.cab-2 {
  height: 22px;
}
.estoque-grid > thead > tr.cab-unica {
  height: 46px;
}
.estoque-grid > tbody > tr {
  height: 34px;
}
/* Sem traço entre as 2 linhas: o de baixo do nome do lote fica na cor do
 * cabeçalho. É a regra da M-268 (globals.css), repetida aqui para valer
 * mesmo antes dela chegar; as da esquerda (rowspan) e a 2ª linha mantêm o
 * traço cinza de baixo, o que separa o cabeçalho do corpo. */
.estoque-grid > thead > tr.cab-1 > th.lote-nome {
  border-bottom-color: hsl(var(--tema-cabecalho));
}
/* Nome do lote: link sublinhado em maiúsculas (classes uppercase e underline
 * no botão), no negrito do cabeçalho; aberto, nas cores da .aba-ativa (fundo
 * e letra do botão vêm dela: aqui nada de fundo nem cor). */
.lote-link {
  padding: 0 6px;
  border-radius: 4px;
  cursor: pointer;
  white-space: nowrap;
}
/* Texto das colunas só de leitura numa linha só, cortado com "…" na largura
 * da coluna (M-409: a de verdade, com a sobra; width 0 + min-width 100% = o texto
 * não alarga a coluna). A Descrição é a única coluna que gruda ao rolar para o
 * lado (sticky left-0 no template; fundo opaco: o do cabeçalho em cima, o branco,
 * bg-background, no corpo) e fica à esquerda, título e texto, com 8px de recuo. */
.texto-corte {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  width: 0;
  min-width: 100%;
}
.estoque-grid th.col-descricao,
.estoque-grid td.col-descricao {
  padding-left: 8px;
  text-align: left;
}
/* Sub-cabeçalho do lote, no centro, com a largura da prévia: Quant 74 (+ os
 * 16 do começo do lote = 90), Valor 62, Custo ou Total 90. width + min-width
 * juntos: em table-layout:auto o browser pode comprimir colunas sem `width`
 * explícito, deixando a tabela mais curta que a soma dos `min-width` e
 * travando o scroll antes do último lote (Celular tem 15 lotes × 3 = 45
 * colunas). */
.col-quant,
.col-valor,
.col-custo,
.col-total {
  text-align: center;
}
.col-quant {
  width: 90px;
  min-width: 90px;
}
.col-valor {
  width: 62px;
  min-width: 62px;
}
.col-custo,
.col-total {
  width: 90px;
  min-width: 90px;
}

/* Célula de quantidade do body. O input de qty ocupa a célula inteira; o
 * seletor de SKU destino (só Celular) vira um caret sobreposto no canto
 * direito — clica no número e abre a lista de destinos sem deslocar o
 * layout (native select evita clipping do overflow da tabela). */
.quant-cell-wrap {
  position: relative;
  width: 100%;
}
.quant-cell-wrap > .cell-input {
  width: 100%;
  box-sizing: border-box;
}
/* deixa espaço à direita pro caret do seletor de destino não cobrir o número */
.quant-input-cel {
  padding-right: 14px;
}
/* seletor sobreposto: invisível exceto pelo caret no canto direito.
 * appearance:none + texto transparente → só o caret (background) aparece;
 * o select cobre só a faixa do caret pra não bloquear a edição do número.
 * M-240: a setinha do destino continua (é o menu, não a seta do campo). */
.quant-dest-overlay {
  position: absolute;
  top: 0;
  right: 0;
  height: 100%;
  width: 16px;
  border: 0;
  margin: 0;
  padding: 0;
  background: transparent;
  color: transparent;
  cursor: pointer;
  -webkit-appearance: none;
  -moz-appearance: none;
  appearance: none;
  /* caret desenhado via background (não usa o nativo, que ficaria escondido) */
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='8' height='8' viewBox='0 0 8 8'%3E%3Cpath fill='%2394a3b8' d='M0 2l4 4 4-4z'/%3E%3C/svg%3E");
  background-repeat: no-repeat;
  background-position: center;
}
.quant-dest-overlay > option {
  color: hsl(var(--foreground));
  background: hsl(var(--background));
}
/* destino != SKU padrão → caret âmbar pra sinalizar override */
.quant-dest-overlay.has-override {
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='8' height='8' viewBox='0 0 8 8'%3E%3Cpath fill='%23d97706' d='M0 2l4 4 4-4z'/%3E%3C/svg%3E");
}
.quant-dest-overlay:disabled {
  cursor: default;
  opacity: 0.4;
}

/* ── Cotação table ─────────────────────────────────────────────── */
/* M-240 (02/12/2026): cabeçalho, letra, traço e hover da .tabela-padrao; sem
 * border-l por fabricante (16px de espaço no começo de cada um, .fab-inicio)
 * e sem fundo próprio (nome, obs, sub-cabeçalho e Produto). */
.cot-table {
  /* width:auto + min-width keeps horizontal scroll natural when there
   * are many fabricantes; the parent .overflow-x-auto handles the
   * scrollbar. Fixed widths per col so the layout stays predictable. */
  width: auto;
  min-width: 100%;
  border-collapse: collapse;
}
.cot-table th,
.cot-table td {
  padding: 2px 4px;
  vertical-align: middle;
}
.cot-table th.fab-inicio,
.cot-table td.fab-inicio {
  padding-left: 16px;
}
/* M-411: as 6 linhas do cabeçalho ficam paradas, e o traço (da cor delas) entre uma e outra
 * não acompanhava a rolagem: apareciam riscos brancos. */
.cot-table > thead > tr:not(:last-child) > :not([rowspan]) {
  border-bottom: 0;
}
.cot-prod-head {
  width: 200px;
  min-width: 200px;
  text-align: left; /* M-411 */
  /* Sticky left so the produto column stays visible when scrolling
   * horizontally through many fabricantes. Fundo opaco: o do cabeçalho
   * da .tabela-padrao. */
  position: sticky;
  left: 0;
  z-index: 2;
}
.cot-prod-cell {
  /* fixa: fundo branco opaco (a linha com o mouse pinta por cima) */
  background: hsl(var(--background));
  width: 200px;
  min-width: 200px;
  position: sticky;
  left: 0;
  z-index: 1;
}
.cot-fab-name {
  min-width: 240px;
}
/* obs do fabricante: dado (400), sem fundo. */
.cot-fab-obs {
  font-weight: 400;
}
.cot-sub-head {
  text-align: center;
  min-width: 80px;
}
.cot-input {
  width: 100%;
  border: 0;
  background: transparent;
  padding: 2px 4px;
  font-size: inherit;
  color: inherit;
  text-align: inherit;
}
.cot-input:focus {
  outline: 1px solid hsl(var(--primary));
  background: hsl(var(--background));
}
/* Sem edição: letra preta da célula (M-240, 02/12/2026: sem o cinza de 70%). */
.cot-input:disabled {
  cursor: not-allowed;
  opacity: 1;
}
.cot-input::placeholder {
  color: hsl(var(--muted-foreground));
  font-style: italic;
}
</style>
