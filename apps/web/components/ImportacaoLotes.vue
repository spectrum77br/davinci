<script setup lang="ts">
// Aba "Lote" da Importação — M-280 (02/12/2026), pedido do dono: "Ao lado de mala, crie "lote"": "um
// resumo de todos os lotes: celular, eletro, mala. Colocar as informações que existem […]. Colocar o
// centro de custo dos produtos." Depois: saldo 0 sem valor realizado, prazo só com o número, DUIMP com
// número e botão do PDF, o mesmo na Simulação.
//
// A página (pages/importacao.vue) só abre a aba (?cat=lote, sem ser departamento: nenhuma rota recebe
// categoria=lote) e recebe daqui quantos lotes há (`total`, o totais.lotes da rota) quando esta aba lê.
// Aqui: a barra e a tabela (M-409, 03/12/2026: sem o título "Lote"; o da página, "Importação", vale).
//  - Barra: [Buscar lote...] [Centro de custo ▾] [Situação ▾] [Layout ▾] [Excel] "14 lotes" (os que
//    estão na tela; M-412, 03/12/2026: tudo da esquerda). Menus com "Marcar todas · Limpar" (as caixas da M-281,
//    ImportacaoCaixas.vue); nada marcado = nenhuma linha; filtro ligado = botão cheio na cor do tema.
//    O Layout (as colunas, menos Lote) fica neste navegador; busca e filtros não. M-474 (04/12/2026):
//    arrastar a linha nele muda a ordem das colunas (a peça comum, composables/useOrdemColunas.ts).
//  - Tabela (.tabela-padrao, cabeçalho de uma linha, tudo no centro e Lote à esquerda): Lote | Centro
//    de custo | Situação | Abertura | Fechamento | Prazo | Valor previsto | Valor realizado | Saldo |
//    Produtos | Quantidade | Transportadora | Taxa | Frete % | Adicional | DUIMP | Simulação, na ordem
//    da rota (GET /api/importacao/lotes/resumo, M-272: centro A–Z e nome em ordem numérica), e a linha
//    "Total" (as linhas da tela). Nada se edita na tabela. As regras estão em lib/importacaoAbaLote.ts.
//  - O nome do lote abre o painel do lote (o da grade, ImportacaoLotePainel.vue, M-275, pelo
//    departamento DO LOTE, com as mesmas permissões e efeitos; rodapé com produtos e quantidade da
//    rota); de novo, fecha; outro, troca. A linha aberta fica em --tema-cabecalho e a tabela encolhe.
//    O botão do PDF (DUIMP e Simulação) abre a janela do PDF (ImportacaoLotePdf.vue), não o painel;
//    inserida a DUIMP, a oferta do pagamento (ImportacaoLotePagamento.vue), como no painel.
//  - O que muda no painel ou na janela aparece na linha e no Total. Relê sozinha a cada 60 s sem
//    perder a rolagem; para com alguém digitando, gravação pendente, menu, painel ou janela aberta ou
//    aba do navegador escondida.
//  - M-680 (09/12/2026): a coluna "Tag" (a Tag do lote, para qual estoque vão os produtos; "—" ou
//    a tag) logo depois de Adicional, com largura, célula, Layout e Excel. As colunas da aba ficam
//    em lib/importacaoAbaLote.ts (fora desta mudança), então a Tag entra aqui (COLUNAS_ABA). O
//    painel recebe as tags_envio (GET /api/importacao/config, lidas ao abrir o 1º painel). Fechado
//    um lote pelo painel, a entrada de estoque é vigiada em todo departamento (antes só Celular e
//    Mala).
// Textos sem "Bling" nem "DI".
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AlertCircle, ChevronDown, Download, Search, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { isoToday } from '~/lib/date'
import { gerarXlsx, TIPO_XLSX, type CelulaPlanilha } from '~/lib/planilhaXlsx'
import { caixasLigado } from '~/lib/importacaoFiltros'
import {
  COLUNAS_LOTE, CHAVE_COLUNAS_OCULTAS_LOTE, OPCOES_SITUACAO,
  avisoFimDaEntrada, filtrarLotes, linhasExcelLotes, nomeArquivoLotes, opcoesCentros,
  textoAdicionalLote, textoCentros, textoContagemLotes, textoDataLote, textoDuimp, textoFreteLote, textoInteiro,
  textoPrazoLote, textoRealizadoLote, textoSaldoLote, textoSituacao, textoTaxaLote, textoTransportadora,
  totalDaTela, type ChaveColunaLote, type LoteDoResumo, type RespostaResumo,
} from '~/lib/importacaoAbaLote'
import {
  nomeDoLote, perguntaPagamento, stockPending, temPdf, textoValor, type LoteImportacao, type TipoPdf,
} from '~/lib/importacaoLote'
import { useOrdemColunas } from '~/composables/useOrdemColunas'

// Quantos lotes há: o totais.lotes da rota; null = a leitura falhou. (Sem número na aba desde a M-409.)
const emit = defineEmits<{ total: [n: number | null] }>()

// ── API: as gravações (do painel e das janelas) contadas enquanto estão no ar ──
// A releitura automática espera elas voltarem (senão a leitura podia chegar antes e mostrar o valor
// velho por um minuto). O `unknown` evita o TS comparar o tipo das rotas do $fetch.
const { api: apiNuxt } = useApi()
const apiBase = apiNuxt as unknown as (path: string, opts?: any) => Promise<any>
let gravacoesEmVoo = 0
// 02/12/2026: quantas gravações já começaram (só sobe), como na página. A releitura que viu o número
// mudar enquanto lia joga a resposta fora: uma gravação que começou e terminou durante a leitura
// (Excluir lote, Fechar lote, Reabrir no painel…) não é apagada pela resposta velha.
let gravacoesIniciadas = 0
function chamar(path: string, opts: any = {}): Promise<any> {
  if (String(opts?.method || 'GET').toUpperCase() === 'GET') return apiBase(path, opts)
  gravacoesEmVoo++
  gravacoesIniciadas++
  return apiBase(path, opts).finally(() => { gravacoesEmVoo-- })
}
const toasts = useToasts()
const auth = useAuthStore()
// Quem grava (o botão "+ PDF" e a janela): importacao.edit; administrador, tudo (como o painel).
const podeEditar = computed(() => Boolean(auth.isAdmin || auth.user?.permissions?.importacao?.edit))

// ── Leitura ───────────────────────────────────────────────────────────────────
const ROTA_RESUMO = '/api/importacao/lotes/resumo'
// M-680: o lote do resumo com a Tag (M-679: `tag` em todo lote; null = não escolhida). Os tipos da
// lib (lib/importacaoAbaLote.ts) ainda não têm o campo.
type LoteDaAba = LoteDoResumo & { tag?: string | null }
const itens = ref<LoteDaAba[]>([])
const lido = ref(false) // já leu uma vez (antes: "Carregando…"; falhou: "Não foi possível ler os lotes.")
const falhou = ref(false)
const carregando = ref(false)
// Erro de uma gravação do painel ou do Excel (em vermelho, acima da tabela).
const aviso = ref<string | null>(null)

function aplicar(r: RespostaResumo) {
  itens.value = Array.isArray(r?.items) ? r.items : []
  lido.value = true
  falhou.value = false
  // 02/12/2026: a lista relida inteira (a tela igual ao servidor): o aviso de antes some. Antes,
  // ficava até sair da aba (o X do aviso também fecha).
  aviso.value = null
  const n = Number(r?.totais?.lotes)
  emit('total', Number.isFinite(n) ? n : itens.value.length)
}
async function ler(): Promise<boolean> {
  carregando.value = true
  try {
    aplicar(await chamar(ROTA_RESUMO))
    return true
  } catch {
    // A primeira leitura falhou: o aviso e a aba sem número. Depois, fica a lista de antes.
    if (!lido.value) {
      falhou.value = true
      emit('total', null)
    }
    return false
  } finally {
    carregando.value = false
  }
}
const recarregar = () => { void ler() }

// ── Busca e filtros (não ficam guardados) ───────────────────────────────────────
// Guardam as DESMARCADAS (tudo marcado = sem filtro; nada = nenhuma linha; centro novo entra marcado).
const busca = ref('')
const centrosDesmarcados = ref<string[]>([])
const situacaoDesmarcada = ref<string[]>([])
const opcoesCentro = computed(() => opcoesCentros(itens.value))
const centroLigado = computed(() => caixasLigado(centrosDesmarcados.value, opcoesCentro.value))
const situacaoLigada = computed(() => caixasLigado(situacaoDesmarcada.value, OPCOES_SITUACAO))
// As linhas da tela, na ordem da rota.
const linhas = computed(() => filtrarLotes(itens.value, {
  busca: busca.value,
  centros: centrosDesmarcados.value,
  situacao: situacaoDesmarcada.value,
}))
const total = computed(() => totalDaTela(linhas.value))
function limparFiltro() {
  busca.value = ''
  centrosDesmarcados.value = []
  situacaoDesmarcada.value = []
}
// O aviso da tabela vazia (sem Total).
const mensagem = computed<'carregando' | 'falhou' | 'vazio' | 'filtro' | null>(() => {
  if (!lido.value) return falhou.value ? 'falhou' : 'carregando'
  if (!itens.value.length) return 'vazio'
  if (!linhas.value.length) return 'filtro'
  return null
})

// ── Colunas (M-680: as da lib e a Tag logo depois de Adicional) ──────────────────
// As colunas, o Layout e o Excel da aba estão em lib/importacaoAbaLote.ts (fora desta mudança): a
// Tag entra aqui, na ordem de fábrica, e o resto continua vindo de lá.
type ChaveColunaAba = ChaveColunaLote | 'tag'
type ChaveLayoutAba = Exclude<ChaveColunaAba, 'lote'>
type ColunaAba = { chave: ChaveColunaAba; rotulo: string; largura: number }
const COLUNA_TAG: ColunaAba = { chave: 'tag', rotulo: 'Tag', largura: 56 }
const COLUNAS_ABA: ReadonlyArray<ColunaAba> = COLUNAS_LOTE.flatMap((c): ColunaAba[] => (c.chave === 'adicional' ? [c, COLUNA_TAG] : [c]))
// O Layout ▾: as colunas na ordem de fábrica, menos Lote (que nunca sai). Começam marcadas.
const COLUNAS_LAYOUT_ABA = COLUNAS_ABA.filter((c) => c.chave !== 'lote') as ReadonlyArray<ColunaAba & { chave: ChaveLayoutAba }>
/** As escondidas guardadas neste navegador: só as do Layout (a Tag inclusive), sem repetir. */
function lerColunasOcultas(texto: string | null | undefined): ChaveLayoutAba[] {
  const validas = new Set<string>(COLUNAS_LAYOUT_ABA.map((c) => c.chave))
  const lidas = String(texto ?? '').split(',').map((s) => s.trim()).filter((s) => validas.has(s))
  return [...new Set(lidas)] as ChaveLayoutAba[]
}
/** A Tag do lote: ".ci"; sem Tag, "—" (na tela e no Excel). */
function textoTag(l: LoteDaAba): string {
  return String(l.tag ?? '').trim() || '—'
}

// ── Layout ▾: as colunas, menos Lote; a escolha fica neste navegador ─────────────
const colunasOcultas = ref<ChaveLayoutAba[]>([])
function mostra(chave: ChaveColunaAba): boolean {
  return chave === 'lote' || !colunasOcultas.value.includes(chave)
}
function mostrarColuna(chave: ChaveLayoutAba, sim: boolean) {
  const resto = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = sim ? resto : [...resto, chave]
}
function marcarColunas(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS_LAYOUT_ABA.map((c) => c.chave)
}
// M-474: a ordem das 17 (marcadas ou não; M-680: com a Tag), arrastando a linha no menu; fica neste
// navegador (a ordem guardada antes da Tag a recebe logo depois de Adicional). As caixinhas não
// mexem nela.
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS_LAYOUT_ABA, { chave: 'importacao.lotes.colunasOrdem' })
// O Lote (a 1ª de COLUNAS_ABA) parado na frente: cabeçalho, células, Total e Excel saem daqui.
const colunasVisiveis = computed<ColunaAba[]>(() =>
  [...COLUNAS_ABA.slice(0, 1), ...colunasOrdenadas.value].filter((c) => mostra(c.chave)))
function largura(px: number): Record<string, string> {
  return { width: `${px}px`, minWidth: `${px}px` }
}

// Menus abertos (seguram a releitura automática).
const menuCentroAberto = ref(false)
const menuSituacaoAberto = ref(false)
const menuLayoutAberto = ref(false)
const CHEIO = 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground'

// ── Painel do lote (o nome abre; de novo, fecha; outro, troca) ───────────────────
const painelId = ref<string | null>(null)
const painelLote = computed<LoteDaAba | null>(() =>
  (painelId.value && itens.value.find((l) => l.id === painelId.value)) || null)
function alternarPainel(l: LoteDoResumo) {
  painelId.value = painelId.value === l.id ? null : l.id
}
function fecharPainel() {
  painelId.value = null
}
// M-680: as opções do menu da Tag no painel (tags_envio do GET /api/importacao/config, a lista de
// Cadastros › Tag de envio, a mesma nos 3 departamentos). Lidas uma vez, ao abrir o 1º painel (pelo
// departamento do lote; nunca categoria=lote); falhou, tenta de novo no próximo.
const tagsEnvio = ref<string[] | null>(null)
let lendoTags = false
async function lerTagsEnvio(dep: string) {
  if (tagsEnvio.value || lendoTags) return
  lendoTags = true
  try {
    const qs = ['celular', 'eletro', 'mala'].includes(dep) ? `?categoria=${dep}` : ''
    const cfg = await chamar(`/api/importacao/config${qs}`)
    if (Array.isArray(cfg?.tags_envio)) tagsEnvio.value = cfg.tags_envio.map((t: unknown) => String(t))
  } catch { /* o menu fica só com a Tag do lote */ } finally {
    lendoTags = false
  }
}
watch(painelId, (id) => {
  if (id) void lerTagsEnvio(String(painelLote.value?.categoria ?? '').trim().toLowerCase())
})

// O que o painel e as janelas devolvem (o lote como o servidor respondeu) entra na linha; o que só
// o resumo tem (centros, produtos e quantidade) fica.
function atualizar(novo: LoteImportacao) {
  const i = itens.value.findIndex((l) => l.id === novo.id)
  if (i < 0) return
  const antigo = itens.value[i]
  itens.value[i] = {
    ...antigo,
    ...novo,
    centros_custo: antigo.centros_custo,
    produtos: antigo.produtos,
    quantidade: antigo.quantidade,
  }
}
function aoErro(mensagemErro: string) {
  aviso.value = mensagemErro
}
function aoExcluido(l: Pick<LoteImportacao, 'id'>) {
  if (painelId.value === l.id) fecharPainel()
  itens.value = itens.value.filter((x) => x.id !== l.id)
  emit('total', itens.value.length)
}

// ── Entrada de estoque: fechado um lote, os contadores a cada 4 s (como a grade) ──
// 02/12/2026: a vigia lê só os lotes do departamento do lote vigiado (GET /lotes?categoria=, a
// leitura leve da grade, sem a do Estoque que o resumo faz), nunca categoria=lote; pula a vez com a
// aba do navegador escondida. M-680 (09/12/2026): em todo departamento (antes só Celular e Mala):
// o fechamento lança a entrada de estoque em Celular, Eletro e Mala.
const vigiados = ref<Record<string, number>>({}) // id → quando começou
let vigiaTimer: ReturnType<typeof setTimeout> | null = null
let montado = false
function aoFechamento(novo: LoteImportacao) {
  atualizar(novo)
  const dep = String(novo.categoria ?? '').trim().toLowerCase()
  if (novo.fechamento && dep && !vigiados.value[novo.id]) {
    vigiados.value = { ...vigiados.value, [novo.id]: Date.now() }
    agendarVigia(2500)
  }
}
function pararVigia(id: string) {
  const resto = { ...vigiados.value }
  delete resto[id]
  vigiados.value = resto
}
function agendarVigia(ms = 4000) {
  if (vigiaTimer || !montado || !Object.keys(vigiados.value).length) return
  vigiaTimer = setTimeout(() => { void passoVigia() }, ms)
}
async function passoVigia() {
  if (vigiaTimer) clearTimeout(vigiaTimer)
  vigiaTimer = null
  if (!montado) return
  if (typeof document !== 'undefined' && document.visibilityState !== 'visible') {
    agendarVigia()
    return
  }
  // Os departamentos dos lotes vigiados (M-680: qualquer um): uma leitura de cada.
  const depDe = (id: string) => String(itens.value.find((l) => l.id === id)?.categoria ?? '').trim().toLowerCase()
  const deps = new Set<string>()
  for (const id of Object.keys(vigiados.value)) {
    const dep = depDe(id)
    if (dep) deps.add(dep)
  }
  const lidos: LoteImportacao[] = []
  const depsLidos = new Set<string>()
  await Promise.all([...deps].map(async (dep) => {
    try {
      const ls = await chamar(`/api/importacao/lotes?categoria=${dep}`)
      if (Array.isArray(ls)) {
        lidos.push(...ls)
        depsLidos.add(dep)
      }
    } catch { /* tenta de novo */ }
  }))
  if (!montado) return
  for (const id of Object.keys(vigiados.value)) {
    const novo = lidos.find((l) => l.id === id)
    // Lido o departamento e o lote não veio: foi excluído em outro lugar; para em silêncio.
    if (!novo && depsLidos.has(depDe(id))) { pararVigia(id); continue }
    // Só os contadores (e o fechamento) do lote vigiado: o resto da tela fica como está.
    if (novo) {
      atualizar({
        ...(itens.value.find((l) => l.id === id) ?? novo),
        fechamento: novo.fechamento,
        is_aberto: novo.is_aberto,
        bling_stock_total: novo.bling_stock_total,
        bling_stock_sent: novo.bling_stock_sent,
        bling_stock_skipped: novo.bling_stock_skipped,
        bling_stock_errors: novo.bling_stock_errors,
      } as LoteImportacao)
    }
    const l = itens.value.find((x) => x.id === id)
    // Sumiu ou foi reaberto: para em silêncio.
    if (!l || !l.fechamento) { pararVigia(id); continue }
    const fim = avisoFimDaEntrada(nomeDoLote(l), l)
    if (fim && stockPending(l) === 0) {
      toasts[fim.tipo](fim.titulo, fim.texto)
      pararVigia(id)
      continue
    }
    if (Date.now() - vigiados.value[id] > 20 * 60_000) {
      toasts.warning(
        `Lote ${nomeDoLote(l)}: entrada de estoque ainda em andamento`,
        'Passou de 20 min — acompanhe pelo painel do lote ou recarregue a página.',
      )
      pararVigia(id)
    }
  }
  agendarVigia()
}

// ── Janela do PDF (o botão da DUIMP e da Simulação na tabela) e do pagamento ────────
const janela = ref<{ id: string; tipo: TipoPdf } | null>(null)
const loteDaJanela = computed(() => (janela.value && itens.value.find((l) => l.id === janela.value!.id)) || null)
const pagamentoId = ref<string | null>(null)
const loteDoPagamento = computed(() => (pagamentoId.value && itens.value.find((l) => l.id === pagamentoId.value)) || null)
function abrirPdf(l: LoteDoResumo, tipo: TipoPdf) {
  if (!temPdf(l, tipo) && !podeEditar.value) return
  janela.value = { id: l.id, tipo }
}
function fecharJanela() {
  janela.value = null
}
// Inserida a DUIMP, a oferta do pagamento (como no painel): já lançado, nada; sem o número, o aviso;
// senão, a pergunta e a janela do pagamento.
function oferecerPagamento(novo: LoteImportacao) {
  if (!montado || !podeEditar.value || novo.di_pagamento?.status === 'ok') return
  if (!String(novo.di_numero ?? '').trim()) {
    toasts.warning('Falta o nº da DUIMP', 'Preencha o nº da DUIMP no lote para poder lançar o pagamento.')
    return
  }
  if (confirm(perguntaPagamento(novo))) {
    janela.value = null
    pagamentoId.value = novo.id
  }
}
function aoPdf(tipo: TipoPdf, novo: LoteImportacao, info: { inserido: boolean }) {
  atualizar(novo)
  if (tipo === 'duimp' && info.inserido) oferecerPagamento(novo)
}
const aoPdfDuimp = (novo: LoteImportacao, info: { inserido: boolean }) => aoPdf('duimp', novo, info)
const aoPdfSimulacao = (novo: LoteImportacao, info: { inserido: boolean }) => aoPdf('simulacao', novo, info)
// A janela é montada de novo a cada lote e tipo (key): a função fica a do tipo dela, mesmo que a
// resposta chegue depois de a janela fechar.
const aoPdfDaJanela = computed(() => (janela.value?.tipo === 'simulacao' ? aoPdfSimulacao : aoPdfDuimp))
// O lote sumiu da lista (excluído aqui ou em outro lugar): o painel e as janelas dele fecham.
watch(itens, (ls) => {
  if (!lido.value) return
  const existe = (id: string | null | undefined) => !!id && ls.some((l) => l.id === id)
  if (painelId.value && !existe(painelId.value)) fecharPainel()
  if (janela.value && !existe(janela.value.id)) fecharJanela()
  if (pagamentoId.value && !existe(pagamentoId.value)) pagamentoId.value = null
})

// ── Excel: a lista da tela com o Total (.xlsx feito aqui, como o das Certificações) ───
function baixarBlob(blob: Blob, nome: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = nome
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 60_000)
}
/**
 * A planilha (as colunas à vista, na ordem da tela, e o Total): a da lib (linhasExcelLotes), que não
 * conhece a Tag (célula vazia), com a Tag de cada lote posta aqui ("—" ou a tag). M-680.
 */
function linhasExcel(lotes: ReadonlyArray<LoteDaAba>, colunas: ReadonlyArray<ColunaAba>): CelulaPlanilha[][] {
  const tabela = linhasExcelLotes(lotes, colunas as ReadonlyArray<{ chave: ChaveColunaLote; rotulo: string }>)
  const i = colunas.findIndex((c) => c.chave === 'tag')
  if (i >= 0) lotes.forEach((l, j) => { tabela[j + 1][i] = textoTag(l) })
  return tabela
}
function baixarExcel() {
  try {
    const bytes = gerarXlsx(linhasExcel(linhas.value, colunasVisiveis.value), 'Lotes')
    baixarBlob(new Blob([bytes as BlobPart], { type: TIPO_XLSX }), nomeArquivoLotes(isoToday()))
  } catch {
    aviso.value = 'Não foi possível gerar o Excel.'
  }
}

// O texto da linha Total em cada coluna (Produtos sem total).
function textoTotal(chave: ChaveColunaAba): string {
  if (chave === 'lote') return 'Total'
  if (chave === 'previsto') return textoValor(total.value.previsto)
  if (chave === 'realizado') return textoValor(total.value.realizado)
  if (chave === 'saldo') return textoValor(total.value.saldo)
  if (chave === 'quantidade') return textoInteiro(total.value.quantidade)
  return ''
}

// ── Releitura automática (60 s) ───────────────────────────────────────────────────
// Pula com a aba do navegador escondida, já lendo, menu, painel ou janela aberta, cursor num campo ou
// gravação no ar; se alguém digitou ou uma gravação começou enquanto lia (mesmo já terminada), a
// resposta é jogada fora. Não liga o "Carregando…" (nada pisca) e não mexe em rolagem, busca, filtros
// nem Layout; erro calado.
const RELEITURA_MS = 60_000
const relendo = ref(false)
const raiz = ref<HTMLElement | null>(null)
let digitacoes = 0
function notarDigitacao() {
  digitacoes++
}
function cursorEmCampo(): boolean {
  if (typeof document === 'undefined') return false
  const el = document.activeElement as HTMLElement | null
  return !!el && (['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) || el.isContentEditable)
}
function janelaOuMenuAberto(): boolean {
  if (painelId.value || janela.value || pagamentoId.value) return true
  if (menuCentroAberto.value || menuSituacaoAberto.value || menuLayoutAberto.value) return true
  if (raiz.value?.querySelector('[aria-expanded="true"]')) return true
  if (typeof document === 'undefined') return false
  return !!document.querySelector('[aria-modal="true"], dialog[open]')
}
// Por que a vez é pulada (null = lê). O texto só serve ao teste.
function motivoParaPular(): string | null {
  if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return 'aba escondida'
  if (carregando.value || relendo.value) return 'lendo'
  if (janelaOuMenuAberto()) return 'janela'
  if (cursorEmCampo()) return 'campo'
  if (gravacoesEmVoo > 0) return 'gravando'
  return null
}
async function releituraAutomatica(): Promise<string> {
  const pulo = motivoParaPular()
  if (pulo) return pulo
  const antes = { digitacoes, gravacoes: gravacoesIniciadas }
  relendo.value = true
  try {
    const r = await chamar(ROTA_RESUMO)
    if (digitacoes !== antes.digitacoes || gravacoesIniciadas !== antes.gravacoes || gravacoesEmVoo > 0
      || cursorEmCampo() || carregando.value || janelaOuMenuAberto()) return 'descartada'
    aplicar(r)
    return 'relida'
  } catch {
    return 'erro'
  } finally {
    relendo.value = false
  }
}
let releituraTimer: ReturnType<typeof setInterval> | null = null

onMounted(() => {
  montado = true
  try {
    colunasOcultas.value = lerColunasOcultas(localStorage.getItem(CHAVE_COLUNAS_OCULTAS_LOTE))
  } catch { /* navegador sem armazenamento: tudo à mostra */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_COLUNAS_OCULTAS_LOTE, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
  void ler()
  releituraTimer = setInterval(() => { void releituraAutomatica() }, RELEITURA_MS)
  document.addEventListener('input', notarDigitacao, true)
  document.addEventListener('change', notarDigitacao, true)
})
onBeforeUnmount(() => {
  montado = false
  if (releituraTimer) clearInterval(releituraTimer)
  releituraTimer = null
  if (vigiaTimer) clearTimeout(vigiaTimer)
  vigiaTimer = null
  document.removeEventListener('input', notarDigitacao, true)
  document.removeEventListener('change', notarDigitacao, true)
})

// Para o teste (tests/importacao-m280.cjs): a releitura, o porquê do pulo e um passo da vigia.
defineExpose({ releituraAutomatica, motivoParaPular, passoVigia })
</script>

<template>
  <div ref="raiz" class="space-y-[13px]" data-aba-lote>
    <!-- Barra no padrão da sub-aba Importação (M-281), tudo com 28px, da esquerda, com 8px (M-412,
         03/12/2026): [Buscar lote...] (384px; em tela menor, a largura que couber) [Centro de custo ▾]
         [Situação ▾] [Layout ▾] [Excel] "14 lotes" (os da tela). Em tela estreita, quebra a linha.
         Filtro ligado: botão cheio na cor do tema. -->
    <div class="flex flex-wrap items-center gap-2" data-barra-lotes>
      <div class="relative flex-1 min-w-[200px] max-w-sm">
        <Search class="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
        <input
          v-model="busca"
          type="search"
          placeholder="Buscar lote..."
          autocomplete="off"
          class="h-7 w-full border rounded pl-7 pr-2 py-0 text-sm bg-background"
          data-campo="busca-lote"
        />
      </div>
      <!-- Centro de custo ▾: os dos lotes, A–Z, e "(em branco)" no fim (se houver). -->
      <PopoverRoot :open="menuCentroAberto" @update:open="(v: boolean) => (menuCentroAberto = v)">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="centroLigado ? CHEIO : ''"
            data-acao="centro-custo"
            :data-filtro-ligado="centroLigado ? '1' : undefined"
            title="Filtrar os lotes pelo Centro de custo"
          >
            Centro de custo
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-centro-custo
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <ImportacaoCaixas
              chave="centro_custo"
              :opcoes="opcoesCentro"
              :desmarcadas="centrosDesmarcados"
              @update:desmarcadas="(v: string[]) => (centrosDesmarcados = v)"
            />
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <!-- Situação ▾: Aberto, Fechado. -->
      <PopoverRoot :open="menuSituacaoAberto" @update:open="(v: boolean) => (menuSituacaoAberto = v)">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="situacaoLigada ? CHEIO : ''"
            data-acao="situacao"
            :data-filtro-ligado="situacaoLigada ? '1' : undefined"
            title="Filtrar os lotes pela Situação"
          >
            Situação
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-situacao
            class="z-[70] w-56 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <ImportacaoCaixas
              chave="situacao"
              :opcoes="OPCOES_SITUACAO"
              :desmarcadas="situacaoDesmarcada"
              @update:desmarcadas="(v: string[]) => (situacaoDesmarcada = v)"
            />
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <!-- Layout ▾: as colunas na ordem da tela, menos Lote (começam marcadas; lembradas neste
           navegador). No visual do Layout da sub-aba Importação. M-474: arrastar a linha muda a
           ordem das colunas. -->
      <PopoverRoot :open="menuLayoutAberto" @update:open="(v: boolean) => (menuLayoutAberto = v)">
        <PopoverTrigger as-child>
          <button type="button" class="btn btn-sm h-7 py-0" data-acao="layout-lotes" title="Escolher as colunas da tabela">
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
            data-menu-layout-lotes
            class="z-[70] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            style="max-height: max(240px, var(--reka-popover-content-available-height))"
          >
            <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
              <button type="button" class="text-primary hover:underline" data-acao="layout-lotes-marcar-todas" @click="marcarColunas(true)">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-lotes-limpar" @click="marcarColunas(false)">Limpar</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-lotes-ordem-original" @click="ordemOriginal()">Ordem original</button>
            </div>
            <div class="border-t pt-0.5">
              <div
                v-for="c in colunasOrdenadas"
                :key="c.chave"
                :class="classeDaColuna(c.chave)"
                :style="estiloDaColuna(c.chave)"
                :data-ordem-item="c.chave"
              >
                <div class="ordem-linha h-6 rounded text-xs hover:bg-muted/50" @pointerdown="pegarColuna(c.chave, $event)">
                  <span class="ordem-alca" :title="dicaDaAlca" aria-hidden="true"></span>
                  <label class="flex h-6 cursor-pointer items-center gap-2 px-1">
                    <input
                      type="checkbox"
                      class="size-4 shrink-0 accent-primary"
                      :checked="mostra(c.chave)"
                      :data-campo="`layout-lotes-${c.chave}`"
                      @change="mostrarColuna(c.chave, ($event.target as HTMLInputElement).checked)"
                    />
                    <span class="truncate">{{ c.rotulo }}</span>
                  </label>
                </div>
              </div>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <!-- Excel: a lista da tela com o Total ("lotes-2026-12-02.xlsx"). -->
      <button type="button" class="btn btn-sm h-7 py-0" data-acao="excel-lotes" title="Baixar a lista da tela em Excel" @click="baixarExcel">
        <Download class="h-4 w-4 mr-1" /> Excel
      </button>
      <span class="text-xs text-muted-foreground" data-contagem-lotes>{{ textoContagemLotes(linhas.length) }}</span>
    </div>

    <!-- 02/12/2026: o aviso some quando a lista se relê inteira, ou no X. -->
    <div v-if="aviso" class="text-sm text-destructive flex items-center gap-2" data-aviso-lotes>
      <AlertCircle class="size-3.5" /> {{ aviso }}
      <button
        type="button"
        class="inline-flex items-center rounded hover:opacity-70"
        title="Fechar o aviso"
        aria-label="Fechar o aviso"
        data-acao="fechar-aviso-lotes"
        @click="aviso = null"
      >
        <X class="size-3.5" />
      </button>
    </div>

    <!-- A tabela e o painel do lote lado a lado: aberto, a tabela encolhe e o painel (318px) fica à
         direita; em tela estreita, por cima dela (regra no painel). -->
    <div class="lotes-e-painel">
      <div class="border-[0.75px] rounded overflow-auto" data-moldura-lotes>
        <table class="tabela-padrao tabela-lotes text-xs border-collapse">
          <thead class="thead-fixo">
            <tr>
              <th
                v-for="c in colunasVisiveis"
                :key="c.chave"
                :style="largura(c.largura)"
                :data-coluna="c.chave"
                v-bind="cabecalhoDaColuna(c.chave)"
              >{{ c.rotulo }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="mensagem">
              <td :colspan="colunasVisiveis.length" class="text-muted-foreground" data-mensagem-lotes>
                <div class="sticky left-0 w-fit px-2 py-3">
                  <template v-if="mensagem === 'carregando'">Carregando…</template>
                  <template v-else-if="mensagem === 'falhou'">Não foi possível ler os lotes.</template>
                  <template v-else-if="mensagem === 'vazio'">Nenhum lote.</template>
                  <template v-else>
                    Nenhum lote com esse filtro.
                    <button type="button" class="ml-1 underline hover:text-foreground" data-acao="limpar-filtro-lotes" @click="limparFiltro">Limpar filtro</button>
                  </template>
                </div>
              </td>
            </tr>
            <!-- Nada se edita na tabela. A linha do lote aberto no painel fica em --tema-cabecalho. -->
            <tr
              v-for="l in linhas"
              :key="l.id"
              :data-lote="l.id"
              :aria-selected="painelId === l.id ? 'true' : undefined"
              :class="{ 'linha-aberta': painelId === l.id }"
            >
              <!-- M-474: as células na ordem do Layout ▾, cada uma embaixo do título dela. -->
              <!-- DUIMP: o número e, ao lado, o botão do PDF, alinhados nas linhas. O botão abre a
                   janela do PDF (não o painel): selo "PDF" (tem arquivo) ou tracejado "+ PDF" (quem
                   grava); quem só vê, sem arquivo, "—". -->
              <template v-for="c in colunasVisiveis" :key="c.chave">
                <td v-if="c.chave === 'lote'">
                  <button
                    type="button"
                    class="lote-link uppercase underline"
                    :aria-expanded="painelId === l.id ? 'true' : 'false'"
                    :title="`Abrir ou fechar o painel do lote ${nomeDoLote(l)}`"
                    :data-lote-nome="l.id"
                    @click="alternarPainel(l)"
                  >{{ nomeDoLote(l) }}</button>
                </td>
                <td v-else-if="c.chave === 'centro_custo'" class="whitespace-nowrap" :title="textoCentros(l) === '—' ? undefined : textoCentros(l)">{{ textoCentros(l) }}</td>
                <td v-else-if="c.chave === 'situacao'">{{ textoSituacao(l) }}</td>
                <td v-else-if="c.chave === 'abertura'" class="whitespace-nowrap">{{ textoDataLote(l.abertura) }}</td>
                <td v-else-if="c.chave === 'fechamento'" class="whitespace-nowrap">{{ textoDataLote(l.fechamento) }}</td>
                <td v-else-if="c.chave === 'prazo'">{{ textoPrazoLote(l) }}</td>
                <td v-else-if="c.chave === 'previsto'" class="whitespace-nowrap">{{ textoValor(l.previsto) }}</td>
                <td v-else-if="c.chave === 'realizado'" class="whitespace-nowrap">{{ textoRealizadoLote(l) }}</td>
                <td v-else-if="c.chave === 'saldo'" class="whitespace-nowrap">{{ textoSaldoLote(l) }}</td>
                <td v-else-if="c.chave === 'produtos'">{{ textoInteiro(l.produtos ?? 0) }}</td>
                <td v-else-if="c.chave === 'quantidade'">{{ textoInteiro(l.quantidade ?? 0) }}</td>
                <td v-else-if="c.chave === 'transportadora'" class="whitespace-nowrap">{{ textoTransportadora(l) }}</td>
                <td v-else-if="c.chave === 'taxa'">{{ textoTaxaLote(l) }}</td>
                <td v-else-if="c.chave === 'frete_pct'">{{ textoFreteLote(l) }}</td>
                <td v-else-if="c.chave === 'adicional'">{{ textoAdicionalLote(l) }}</td>
                <!-- M-680: a Tag do lote ("—" ou a tag). -->
                <td v-else-if="c.chave === 'tag'" class="whitespace-nowrap" data-celula-tag>{{ textoTag(l) }}</td>
                <td v-else-if="c.chave === 'duimp'">
                  <div class="duimp-celula">
                    <span class="duimp-numero" :title="l.di_numero || undefined" data-duimp-numero>{{ textoDuimp(l) }}</span>
                    <button
                      v-if="temPdf(l, 'duimp')"
                      type="button"
                      class="selo-pdf"
                      :title="`Abrir o PDF da DUIMP do lote ${nomeDoLote(l)}`"
                      data-pdf="duimp"
                      @click="abrirPdf(l, 'duimp')"
                    >PDF</button>
                    <button
                      v-else-if="podeEditar"
                      type="button"
                      class="selo-pdf-vazio"
                      :title="`Inserir o PDF da DUIMP do lote ${nomeDoLote(l)}`"
                      data-pdf="duimp"
                      @click="abrirPdf(l, 'duimp')"
                    >+ PDF</button>
                    <span v-else class="sem-pdf" data-pdf-vazio="duimp">—</span>
                  </div>
                </td>
                <td v-else-if="c.chave === 'simulacao'">
                  <button
                    v-if="temPdf(l, 'simulacao')"
                    type="button"
                    class="selo-pdf"
                    :title="`Abrir o PDF da Simulação do lote ${nomeDoLote(l)}`"
                    data-pdf="simulacao"
                    @click="abrirPdf(l, 'simulacao')"
                  >PDF</button>
                  <button
                    v-else-if="podeEditar"
                    type="button"
                    class="selo-pdf-vazio"
                    :title="`Inserir o PDF da Simulação do lote ${nomeDoLote(l)}`"
                    data-pdf="simulacao"
                    @click="abrirPdf(l, 'simulacao')"
                  >+ PDF</button>
                  <span v-else data-pdf-vazio="simulacao">—</span>
                </td>
              </template>
            </tr>
          </tbody>
          <!-- Total das linhas da tela: Valor previsto, Valor realizado, Saldo (soma dos saldos) e
               Quantidade; Produtos sem total. Negrito e --tema-cabecalho. -->
          <tfoot v-if="linhas.length">
            <tr class="linha-total" data-linha-total>
              <td v-for="c in colunasVisiveis" :key="`total-${c.chave}`" class="whitespace-nowrap" :data-total="c.chave">{{ textoTotal(c.chave) }}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      <!-- O painel do lote (o da grade, M-275), pelo departamento do lote; rodapé com produtos e
           quantidade da rota. Grava sozinho e devolve o lote (atualizar…). -->
      <ImportacaoLotePainel
        v-if="painelLote"
        :lote="painelLote"
        :produtos="Number(painelLote.produtos) || 0"
        :pecas="Number(painelLote.quantidade) || 0"
        :vigiando="!!vigiados[painelLote.id]"
        :api="chamar"
        :tags-envio="tagsEnvio"
        @atualizado="atualizar"
        @fechamento="aoFechamento"
        @excluido="aoExcluido"
        @erro="aoErro"
        @recarregar="recarregar"
        @fechar="fecharPainel"
      />
    </div>

    <ImportacaoLotePdf
      v-if="janela && loteDaJanela"
      :key="`${janela.id}-${janela.tipo}`"
      :lote="loteDaJanela"
      :tipo="janela.tipo"
      :pode-editar="podeEditar"
      :api="chamar"
      @atualizado="aoPdfDaJanela"
      @fechar="fecharJanela"
    />
    <ImportacaoLotePagamento
      v-if="loteDoPagamento"
      :lote="loteDoPagamento"
      :api="chamar"
      @atualizado="atualizar"
      @recarregar="recarregar"
      @fechar="pagamentoId = null"
    />
  </div>
</template>

<style scoped>
/* M-280 (02/12/2026): a tabela e o painel do lote (318px, ImportacaoLotePainel) lado a lado, como a
 * grade da sub-aba Importação. A tabela (o 1º filho, a moldura com a rolagem) ocupa o resto e encolhe
 * quando o painel abre; em tela estreita o painel fica por cima (regra no componente dele).
 * M-412 (03/12/2026): a partir de 1024px de largura, a tabela rola por dentro e o painel abre na mesma
 * altura (--altura-grade, lida lá), como na grade; uma fileira de abas a menos, 50px a mais. */
.lotes-e-painel {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.lotes-e-painel > :first-child {
  flex: 1 1 0%;
  min-width: 0;
}
@media (min-width: 1024px) {
  .lotes-e-painel {
    --altura-grade: max(240px, calc(100vh - 240px));
  }
  .lotes-e-painel > :first-child {
    max-height: var(--altura-grade);
  }
}
/* Em tela estreita a página rola: o painel, por cima da tabela (a conta é a largura dele e o vão),
 * acompanha a rolagem; senão, aberto por um lote de baixo, ficava fora da tela. */
@media (max-width: 1023px) {
  .lotes-e-painel > .painel-lote {
    position: sticky;
    top: 64px;
    margin-left: -330px;
  }
}
/* Cor, letra, centro, traço e linha com o mouse vêm da .tabela-padrao (Lote à esquerda: a 1ª
 * coluna). Aqui só larguras, recuo e o cabeçalho parado ao rolar para baixo. */
.tabela-lotes {
  width: auto;
  min-width: 100%;
}
.tabela-lotes th,
.tabela-lotes td {
  padding: 2px 6px;
  vertical-align: middle;
}
.tabela-lotes th:first-child,
.tabela-lotes td:first-child {
  padding-left: 8px;
}
.tabela-lotes > tbody > tr {
  height: 34px;
}
.thead-fixo {
  position: sticky;
  top: 0;
  z-index: 20;
}
/* A linha do lote aberto no painel. */
.tabela-lotes > tbody > tr.linha-aberta > td {
  background-color: hsl(var(--tema-cabecalho));
}
/* Total: negrito, na cor do cabeçalho do tema, parado embaixo ao rolar. */
.tabela-lotes > tfoot > tr.linha-total > td {
  position: sticky;
  bottom: 0;
  z-index: 10;
  height: 34px;
  font-weight: 700;
  background-color: hsl(var(--tema-cabecalho));
  color: hsl(var(--tema-cabecalho-texto));
}
/* Nome do lote: link sublinhado em maiúsculas. */
.lote-link {
  padding: 0;
  font-weight: inherit;
  cursor: pointer;
  white-space: nowrap;
}
/* DUIMP: o número e o botão do PDF, alinhados nas linhas (o botão sempre no mesmo lugar). */
.duimp-celula {
  display: grid;
  grid-template-columns: 118px 44px;
  align-items: center;
  justify-content: center;
  gap: 6px;
}
.duimp-numero {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-align: center;
}
/* O botão do PDF (o mesmo do painel): selo azul-claro "PDF" (tem arquivo) ou tracejado "+ PDF".
   M-610 (07/12/2026): o desenho (.selo-pdf / .selo-pdf-vazio) mudou para o globals.css, para
   Compras › Certificações usar o mesmo; aqui nada muda. */
.sem-pdf {
  text-align: center;
}
</style>
