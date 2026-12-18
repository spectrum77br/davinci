<script lang="ts">
// Aba "Mensagens" do Atendimento (M-1060, Prévia 186, aprovado pelo dono em 17/12/2026: "Sim, pode
// pedir"). Uma lista só com as mensagens automáticas de EVENTO: as 5 da Amazon (e-mail ao comprador,
// os textos da Logística) e as do chat da Shopee e da TikTok (convite, dúvida, pedido recebido,
// entregue, pós-conclusão, não pago, avaliação). Os dados vêm do GET /api/atendimento/mensagens
// (M-1059, só administrador; a aba também é só dele).
// Barra: Buscar mensagem… (mensagem, situação e texto) | Contas | Plataforma | Layout | Excel e, à
// direita, "N mensagens" (as à vista).
//  - Plataforma: Amazon / Shopee / TikTok.
//  - Contas: as lojas do chat ("Mini · TikTok", A–Z). Com filtro, aparecem as linhas em que uma conta
//    marcada está em enviar e as da Amazon (valem para todas as contas).
//  - Layout e Excel como a aba Métricas (LayoutColunasMenu + useOrdemColunas): ordem, colunas
//    escondidas e filtros guardados neste navegador (atendimento.mensagens.*). O Excel leva as linhas
//    e as colunas à vista, na ordem do Layout.
// Tabela (.tabela-padrao): Plataforma | Situação | Mensagem | Canal | Contas ligadas | Texto | Enviadas
// 7 dias; por Plataforma e depois Mensagem (A–Z). Clicar na linha marca a linha e abre a ficha.
// Nada muda na Logística, nos robôs nem na Caixa.
//
// A FICHA (M-1061, Prévia 186): à direita, 480px, sem fundo escuro (o molde da MarcaAssinaturaJanela),
// "× Fechar" e Esc. Título = a mensagem; embaixo, de onde ela sai; "Situação: <frase>".
//  - Amazon: Ativo ("Sim (vale para todas as contas Amazon)"), Assunto, Texto e os campos; Gravar =
//    PUT /api/logistica/mensagens-cliente/{evento}; "Testar no meu e-mail" = POST …/{evento}/teste, com
//    o texto GRAVADO (com mudança não gravada, travado: "Grave antes de testar").
//  - Shopee/TikTok: uma caixinha por conta (marcada = enviar; não liga, com o motivo ao lado, se a
//    mensagem só simula ou a conta não pode enviar); o texto (as partes "texto"; na avaliação, a
//    resposta pública numa 2ª caixa; cartão e figurinha só como etiqueta); "Ver prévia"; Gravar manda o
//    PATCH /api/atendimento/automacoes/{automacao}/{integration_id} SÓ das contas que mudaram
//    (marcou = enviar; desmarcou = desligado; a conta em simular que não foi mexida fica como está; o
//    texto novo vai só para as contas que tinham o texto mostrado, nas partes DELAS).
//    Sem `atendimento_mexe`: só leitura.
//  - Embaixo, o Histórico: Data | Conta | Pedido | Situação (as 20 últimas).

export type LojaDaMensagem = {
  integration_id: string
  loja: string
  modo: 'desligado' | 'simular' | 'enviar'
  partes: { tipo: string; texto?: string | null; figurinha?: string | null; pacote?: string | null }[]
  pode_enviar: boolean
  por_que_nao_enviar: string[]
  pode_trocar: boolean
}
export type DetalheAmazon = {
  evento: string
  assunto: string
  corpo: string
  ativo: boolean
  enviadas_total: number
  campos: Record<string, string>
}
export type DetalheChat = {
  automacao: string
  campos: Record<string, string>
  so_simulacao: string | null
  travada: boolean
  duoke_nao_manda: boolean
  textos_iguais: boolean
  lojas: LojaDaMensagem[]
}
export type LinhaMensagem = {
  chave: string
  plataforma: 'Amazon' | 'Shopee' | 'TikTok'
  mensagem: string
  situacao: string
  canal: 'E-mail' | 'Chat'
  contas_ligadas: string
  texto: string
  enviadas_7d: number
  detalhe: DetalheAmazon | DetalheChat
}
export type ListaMensagens = { envio_amazon_ligado: boolean; chaves?: Record<string, unknown>; linhas: LinhaMensagem[] }

export const ROTAS = {
  lista: () => '/api/atendimento/mensagens',
  historico: (chave: string, limite = 20) => `/api/atendimento/mensagens/${encodeURIComponent(chave)}/historico?limite=${limite}`,
  amazonGravar: (evento: string) => `/api/logistica/mensagens-cliente/${encodeURIComponent(evento)}`,
  amazonTestar: (evento: string) => `/api/logistica/mensagens-cliente/${encodeURIComponent(evento)}/teste`,
  regra: (automacao: string, integrationId: string) => `/api/atendimento/automacoes/${encodeURIComponent(automacao)}/${encodeURIComponent(integrationId)}`,
  previa: () => '/api/atendimento/automacoes/previa',
}
export const LIMITE_HISTORICO = 20
export type HistoricoLinha = { data: string | null; conta: string; pedido: string; situacao: 'Enviada' | 'Falhou'; tentativas: number }
export type Parte = LojaDaMensagem['partes'][number]
export type CorpoRegra = { modo?: 'desligado' | 'enviar'; partes?: Parte[]; desliguei_no_duoke?: boolean; troca_sem_criterio?: boolean }
export type PassoGravar = { integration_id: string; loja: string; liga: boolean; corpo: CorpoRegra }

// Os erros do PUT e do teste da Amazon (os textos de MensagensClienteModal.vue).
export const ERROS_AMAZON: Record<string, string> = {
  email_invalido: 'Digite um e-mail válido para receber o teste.',
  teste_nao_vai_para_cliente: 'O teste não pode ir para o endereço do cliente na Amazon. Use um e-mail seu.',
  pedido_nao_encontrado: 'Não achei esse pedido na aba Amazon. Deixe em branco para usar o exemplo.',
  email_falhou: 'O servidor de e-mail não respondeu. Tente de novo em instantes.',
  mensagem_com_link: 'A Amazon não aceita links na mensagem. Tire o endereço (http, www) do texto.',
  mensagem_com_email: 'A Amazon não aceita e-mails na mensagem. Tire o endereço de e-mail do texto.',
  mensagem_com_html: 'A mensagem tem que ser texto puro, sem tags HTML.',
  mensagem_sem_pedido: 'O corpo precisa conter {pedido_amazon}: a Amazon exige o número do pedido em toda mensagem.',
  mensagem_chaves_invalidas: 'Há uma chave mal fechada. Use os campos entre chaves, ex.: {cliente}.',
  admin_only: 'Só administradores editam os textos.',
  envio_desligado: 'O envio está desligado no servidor: a Amazon descartaria a mensagem.',
  evento_desconhecido: 'Evento inválido.',
}
export function erroAmazon(e: any, padrao: string): string {
  const code = e?.data?.detail?.code
  return (typeof code === 'string' && ERROS_AMAZON[code]) || padrao
}
// Por que a conta não liga (ao lado da caixinha).
export const MOTIVO_NAO_LIGA: Record<string, string> = {
  so_simulacao: 'esta mensagem só simula',
  sem_texto: 'ainda sem texto',
  envio_desligado: 'envio das automáticas desligado no servidor',
  envio_geral_desligado: 'envio geral desligado no servidor',
  campanha_sem_auto_reply: 'falta a resposta automática da Shopee',
  shopee_mensagens_desligadas: 'mensagem ao comprador da Shopee desligada no servidor',
  loja_sem_acesso: 'conta sem acesso',
}
export function motivoNaoLiga(d: DetalheChat, loja: LojaDaMensagem): string | null {
  if (d.so_simulacao) return MOTIVO_NAO_LIGA.so_simulacao!
  if (d.travada) return MOTIVO_NAO_LIGA.sem_texto!
  const c = (loja.por_que_nao_enviar || [])[0]
  return c ? MOTIVO_NAO_LIGA[c] || c : null
}

const TIPOS_COM_TEXTO = ['texto', 'resposta_publica']
// As partes de texto (e a resposta pública) juntas com " / " — a mesma conta do servidor.
export function textoDasPartes(partes: readonly Parte[] | null | undefined): string {
  return (partes || [])
    .filter((p) => TIPOS_COM_TEXTO.includes(p.tipo) && (p.texto || '').trim())
    .map((p) => (p.texto || '').trim())
    .join(' / ')
}
// A conta cujo texto a ficha mostra: a 1ª em enviar; senão a 1ª com texto (as contas vêm A–Z).
export function lojaBase(d: DetalheChat): LojaDaMensagem | null {
  return d.lojas.find((l) => l.modo === 'enviar') || d.lojas.find((l) => textoDasPartes(l.partes)) || d.lojas[0] || null
}
// As partes DA CONTA com só os textos trocados pelos editados (o k-ésimo "texto" pelo k-ésimo
// editado; a resposta pública pela editada). Cartão e figurinha ficam.
export function trocarTextos(partes: readonly Parte[], editadas: readonly Parte[]): Parte[] {
  const novos: Record<string, string[]> = {}
  for (const p of editadas) if (TIPOS_COM_TEXTO.includes(p.tipo)) (novos[p.tipo] ||= []).push(p.texto || '')
  const usados: Record<string, number> = {}
  return partes.map((p) => {
    if (!TIPOS_COM_TEXTO.includes(p.tipo)) return { ...p }
    const i = usados[p.tipo] = (usados[p.tipo] ?? -1) + 1
    const t = novos[p.tipo]?.[i]
    return t === undefined ? { ...p } : { ...p, texto: t }
  })
}
// O que o Gravar manda: SÓ as contas que mudaram. Marcou = enviar; desmarcou = desligado; a conta
// em simular que não foi mexida fica como está. Texto novo: só nas contas que tinham o texto
// mostrado, nas partes DELAS (a conta de texto diferente não muda).
export function planoDeGravacao(d: DetalheChat, marcadas: Record<string, boolean>, editadas: readonly Parte[] | null): PassoGravar[] {
  const base = lojaBase(d)
  const textoBase = base ? textoDasPartes(base.partes) : ''
  const textoMudou = !!base && !!editadas && textoDasPartes(editadas) !== textoBase
  const passos: PassoGravar[] = []
  for (const loja of d.lojas) {
    const corpo: CorpoRegra = {}
    const antes = loja.modo === 'enviar'
    const agora = marcadas[loja.integration_id] ?? antes
    if (agora && !antes) corpo.modo = 'enviar'
    if (!agora && antes) corpo.modo = 'desligado'
    if (textoMudou && textoDasPartes(loja.partes) === textoBase) corpo.partes = trocarTextos(loja.partes, editadas!)
    if (Object.keys(corpo).length) passos.push({ integration_id: loja.integration_id, loja: loja.loja, liga: corpo.modo === 'enviar', corpo })
  }
  return passos
}
// As contas de texto diferente do mostrado (o aviso "O texto não é igual em todas as contas").
export function lojasDeOutroTexto(d: DetalheChat): string[] {
  const base = lojaBase(d)
  const textoBase = base ? textoDasPartes(base.partes) : ''
  return d.lojas.filter((l) => textoDasPartes(l.partes) !== textoBase).map((l) => l.loja)
}
export function subtituloDaFicha(l: LinhaMensagem): string {
  if (ehAmazon(l)) {
    const n = (l.detalhe as DetalheAmazon).enviadas_total || 0
    return `Amazon · e-mail ao comprador · ${n} ${n === 1 ? 'enviada' : 'enviadas'} desde o início`
  }
  return `${l.plataforma} · chat da loja · liga e desliga por conta`
}
// O aviso ao desmarcar uma conta em enviar (o de hoje, AtendimentoAutomaticas.vue).
export function avisoDesligar(mensagem: string, loja: string): string {
  return `Tirar "${mensagem}" de ENVIAR em ${loja}?\n\nO DaVinci para de mandar esta mensagem nesta conta. Se ela já foi desligada no Duoke, o comprador fica sem — religue no Duoke antes.`
}
export function rotuloDaParte(tipo: string): string {
  return tipo === 'cartao_pedido' ? 'Cartão do pedido' : tipo === 'figurinha' ? 'Figurinha' : tipo === 'resposta_publica' ? 'Resposta pública' : 'Texto'
}
export const PLATAFORMAS = ['Amazon', 'Shopee', 'TikTok'] as const
export const NENHUMA = 'Nenhuma'
export const VAZIO = '—'
export const AVISO_AMAZON_DESLIGADA = 'Envio da Amazon desligado no servidor'

// As colunas, na ordem de fábrica (a do "Ordem original" do Layout).
export const COLUNAS = [
  { chave: 'plataforma', rotulo: 'Plataforma' },
  { chave: 'situacao', rotulo: 'Situação' },
  { chave: 'mensagem', rotulo: 'Mensagem' },
  { chave: 'canal', rotulo: 'Canal' },
  { chave: 'contas_ligadas', rotulo: 'Contas ligadas' },
  { chave: 'texto', rotulo: 'Texto' },
  { chave: 'enviadas_7d', rotulo: 'Enviadas 7 dias' },
] as const
export type ChaveColuna = (typeof COLUNAS)[number]['chave']
// O que fica guardado neste navegador.
export const GUARDA = {
  ocultas: 'atendimento.mensagens.colunasOcultas',
  ordem: 'atendimento.mensagens.colunasOrdem',
  filtros: 'atendimento.mensagens.filtros',
}

export function ehAmazon(l: Pick<LinhaMensagem, 'plataforma'>): boolean {
  return l.plataforma === 'Amazon'
}
export function lojasDaLinha(l: LinhaMensagem): LojaDaMensagem[] {
  return ehAmazon(l) ? [] : ((l.detalhe as DetalheChat).lojas || [])
}

// O texto de cada célula: a tela, a busca, o "Filtrar" e o Excel.
export function textoDaCelula(l: LinhaMensagem, c: ChaveColuna): string {
  switch (c) {
    case 'plataforma': return l.plataforma
    case 'situacao': return l.situacao || VAZIO
    case 'mensagem': return l.mensagem
    case 'canal': return l.canal
    case 'contas_ligadas': return l.contas_ligadas || NENHUMA
    case 'texto': return l.texto || ''
    case 'enviadas_7d': return String(l.enviadas_7d ?? 0)
  }
}

const AZ = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' })
// Por Plataforma (Amazon, Shopee, TikTok) e depois Mensagem (A–Z).
export function ordenarLinhas(linhas: readonly LinhaMensagem[]): LinhaMensagem[] {
  const ordem = (p: string) => {
    const i = (PLATAFORMAS as readonly string[]).indexOf(p)
    return i < 0 ? PLATAFORMAS.length : i
  }
  return [...linhas].sort((a, b) => ordem(a.plataforma) - ordem(b.plataforma) || AZ.compare(a.mensagem, b.mensagem) || AZ.compare(a.chave, b.chave))
}

// As contas do botão Contas: as lojas do chat ("Mini · TikTok"), uma vez cada, A–Z.
export function opcoesDeContas(linhas: readonly LinhaMensagem[]): { valor: string; rotulo: string }[] {
  const vistas = new Map<string, string>()
  for (const l of linhas) {
    for (const loja of lojasDaLinha(l)) {
      if (!vistas.has(loja.integration_id)) vistas.set(loja.integration_id, `${loja.loja} · ${l.plataforma}`)
    }
  }
  return [...vistas].map(([valor, rotulo]) => ({ valor, rotulo })).sort((a, b) => AZ.compare(a.rotulo, b.rotulo))
}
// O filtro Contas: sem conta desmarcada, tudo; com filtro, a Amazon e as linhas em que uma conta
// MARCADA está em enviar.
export function passaContas(l: LinhaMensagem, desmarcadas: readonly string[], todas: readonly string[]): boolean {
  const fora = new Set(desmarcadas)
  if (!todas.some((v) => fora.has(v))) return true
  if (ehAmazon(l)) return true
  return lojasDaLinha(l).some((x) => x.modo === 'enviar' && !fora.has(x.integration_id))
}
export function contadorTexto(n: number): string {
  return `${n} mensage${n === 1 ? 'm' : 'ns'}`
}
// Os filtros guardados: { coluna: desmarcados[] } (o Layout, o Contas e a Plataforma juntos).
export function lerFiltros(texto: string | null | undefined): Record<string, string[]> {
  try {
    const bruto = JSON.parse(texto || '{}')
    if (!bruto || typeof bruto !== 'object' || Array.isArray(bruto)) return {}
    return Object.fromEntries(Object.entries(bruto)
      .filter(([, v]) => Array.isArray(v))
      .map(([k, v]) => [k, (v as unknown[]).map(String)]))
  } catch {
    return {}
  }
}
</script>

<script setup lang="ts">
import { Download, Eye, Loader2, Save, Search, Send } from 'lucide-vue-next'
import { erroDaAutomacao } from '~/components/AtendimentoAutomaticas.vue'
import { erroDaApi, fmtDataHora } from '~/components/AtendimentoPlataforma.vue'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { csvDoExcel } from '~/lib/acessoGrupos'
import { isoToday } from '~/lib/date'
import { chaveNome, opcoesDeNomes, passaBusca, passaCaixas, type OpcaoFiltro } from '~/lib/importacaoFiltros'

const { api } = useApi()
const auth = useAuthStore()
// Mexer nas automáticas do chat: quem está em ATENDIMENTO_USUARIOS (a API daria 403 aos outros).
const mexe = computed(() => auth.user?.atendimento_mexe === true)

// ── o que vem do servidor ────────────────────────────────────────────────────
const lista = ref<ListaMensagens | null>(null)
const carregando = ref(false)
const erro = ref<string | null>(null)
let geracao = 0
// true = releu (a lista na tela é a do servidor agora).
async function carregar(): Promise<boolean> {
  const g = ++geracao
  carregando.value = true
  erro.value = null
  try {
    const r = await api<ListaMensagens>(ROTAS.lista())
    if (g !== geracao) return false
    lista.value = r
    return true
  } catch (e: any) {
    if (g !== geracao) return false
    erro.value = erroDaApi(e, 'Não consegui carregar as mensagens').texto
    return false
  } finally {
    if (g === geracao) carregando.value = false
  }
}
onMounted(carregar)

// ── colunas (Layout) ─────────────────────────────────────────────────────────
const colunasOcultas = ref<string[]>([])
const ordem = useOrdemColunas(COLUNAS, { chave: GUARDA.ordem })
const colunasOrdenadas = ordem.lista
const cabecalhoDaColuna = ordem.cabecalho
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))

// ── busca e filtros ──────────────────────────────────────────────────────────
// Guardam as DESMARCADAS (tudo marcado = sem filtro; valor novo entra marcado). `_plataforma` e
// `_contas` são os botões da barra; o resto, o "Filtrar" de cada coluna no Layout.
const FILTRO_PLATAFORMA = '_plataforma'
const FILTRO_CONTAS = '_contas'
const busca = ref('')
const filtros = reactive<Record<string, string[]>>({})
const todas = computed(() => ordenarLinhas(lista.value?.linhas || []))
const opPlataforma = computed<OpcaoFiltro[]>(() => PLATAFORMAS.map((p) => ({ valor: p, rotulo: p })))
const opContas = computed<OpcaoFiltro[]>(() => opcoesDeContas(todas.value))
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, opcoesDeNomes(todas.value.map((l) => textoDaCelula(l, c.chave)))]),
) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
function passaFiltros(l: LinhaMensagem): boolean {
  return COLUNAS.every((c) => passaCaixas(chaveNome(textoDaCelula(l, c.chave)), filtros[c.chave], opcoes.value[c.chave] ?? []))
}
const naTela = computed(() => todas.value.filter((l) =>
  passaCaixas(l.plataforma, filtros[FILTRO_PLATAFORMA], opPlataforma.value)
  && passaContas(l, filtros[FILTRO_CONTAS] || [], opContas.value.map((o) => o.valor))
  && passaBusca([l.mensagem, l.situacao, l.texto], busca.value)
  && passaFiltros(l)))

// Ocultas e filtros neste navegador (a ordem, o useOrdemColunas guarda).
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(GUARDA.ocultas) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
    Object.assign(filtros, lerFiltros(localStorage.getItem(GUARDA.filtros)))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(GUARDA.ocultas, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
  watch(filtros, (v) => {
    try {
      localStorage.setItem(GUARDA.filtros, JSON.stringify(v))
    } catch { /* vale só nesta visita */ }
  }, { deep: true })
})

// ── a linha marcada e a ficha (M-1061) ───────────────────────────────────────
const selecionada = ref<string | null>(null)
const aberta = computed(() => (lista.value?.linhas || []).find((l) => l.chave === selecionada.value) || null)
const amz = computed(() => (aberta.value && ehAmazon(aberta.value) ? aberta.value.detalhe as DetalheAmazon : null))
const det = computed(() => (aberta.value && !ehAmazon(aberta.value) ? aberta.value.detalhe as DetalheChat : null))
const ocupado = ref(false)
const erroFicha = ref<{ texto: string; motivos: string[] } | null>(null)
const okFicha = ref<string | null>(null)

// Amazon: o formulário e o teste.
const formAmz = reactive({ ativo: true, assunto: '', corpo: '' })
const emailTeste = ref('')
const mudouAmz = computed(() => !!amz.value && (formAmz.ativo !== amz.value.ativo || formAmz.assunto !== amz.value.assunto || formAmz.corpo !== amz.value.corpo))

// Chat: as caixinhas das contas, as partes em edição e a confirmação de ligar.
const marcadas = reactive<Record<string, boolean>>({})
const editadas = ref<Parte[]>([])
const desligueiNoDuoke = ref(false)
const trocaSemCriterio = ref(false)
const criterioFalhou = ref<string[]>([])
const previa = ref<{ partes: Parte[]; motivos: string[] } | null>(null)

const historico = ref<HistoricoLinha[] | null>(null)
const historicoErro = ref<string | null>(null)

function prepararFicha() {
  erroFicha.value = null
  previa.value = null
  desligueiNoDuoke.value = false
  trocaSemCriterio.value = false
  criterioFalhou.value = []
  if (amz.value) {
    Object.assign(formAmz, { ativo: amz.value.ativo, assunto: amz.value.assunto, corpo: amz.value.corpo })
    if (!emailTeste.value) emailTeste.value = auth.user?.email || ''
  }
  for (const k of Object.keys(marcadas)) delete marcadas[k]
  if (det.value) {
    for (const l of det.value.lojas) marcadas[l.integration_id] = l.modo === 'enviar'
    editadas.value = (lojaBase(det.value)?.partes || []).map((p) => ({ ...p }))
  }
}
async function carregarHistorico(chave: string) {
  historico.value = null
  historicoErro.value = null
  try {
    const r = await api<HistoricoLinha[]>(ROTAS.historico(chave, LIMITE_HISTORICO))
    if (selecionada.value === chave) historico.value = r
  } catch (e: any) {
    if (selecionada.value === chave) historicoErro.value = erroDaApi(e, 'Não consegui carregar o histórico').texto
  }
}
function abrir(l: LinhaMensagem) {
  // Gravando: a resposta é desta ficha (não troca de mensagem no meio).
  if (ocupado.value) return
  selecionada.value = l.chave
  okFicha.value = null
  prepararFicha()
  void carregarHistorico(l.chave)
}
function fechar() {
  if (ocupado.value) return
  selecionada.value = null
}
function aoTeclar(ev: KeyboardEvent) {
  if (ev.key === 'Escape' && selecionada.value) fechar()
}
onMounted(() => window.addEventListener('keydown', aoTeclar))
onBeforeUnmount(() => window.removeEventListener('keydown', aoTeclar))

// Gravou: relê a lista (Contas ligadas, Texto e textos_iguais mudam) e a ficha. Se uma conta falhou
// no meio (`refazer` falso) ou a lista não releu, a ficha fica como a pessoa deixou: o que não foi
// gravado continua marcado e editado, para tentar de novo.
async function depoisDeGravar(msg: string, refazer = true) {
  const releu = await carregar()
  if (releu && refazer) prepararFicha()
  okFicha.value = msg
  if (selecionada.value) void carregarHistorico(selecionada.value)
}

async function gravarAmazon() {
  if (!amz.value || ocupado.value) return
  ocupado.value = true
  erroFicha.value = null
  okFicha.value = null
  try {
    await api(ROTAS.amazonGravar(amz.value.evento), { method: 'PUT', body: { assunto: formAmz.assunto, corpo: formAmz.corpo, ativo: formAmz.ativo } })
    await depoisDeGravar('Gravado.')
  } catch (e: any) {
    erroFicha.value = { texto: erroAmazon(e, 'Não consegui gravar o texto.'), motivos: [] }
  } finally {
    ocupado.value = false
  }
}
async function testarAmazon() {
  if (!amz.value || ocupado.value || mudouAmz.value) return
  ocupado.value = true
  erroFicha.value = null
  okFicha.value = null
  try {
    await api(ROTAS.amazonTestar(amz.value.evento), { method: 'POST', body: { email: emailTeste.value.trim() } })
    okFicha.value = `Teste enviado para ${emailTeste.value.trim()}.`
  } catch (e: any) {
    erroFicha.value = { texto: erroAmazon(e, 'Não consegui enviar o teste.'), motivos: [] }
  } finally {
    ocupado.value = false
  }
}

const plano = computed(() => (det.value ? planoDeGravacao(det.value, marcadas, editadas.value) : []))
const ligando = computed(() => plano.value.filter((p) => p.liga))
const pedeDuoke = computed(() => !!det.value && !det.value.duoke_nao_manda && ligando.value.length > 0)
const pedeCriterio = computed(() => !!det.value && !det.value.duoke_nao_manda && ligando.value.some((p) => {
  const l = det.value!.lojas.find((x) => x.integration_id === p.integration_id)
  return !l?.pode_trocar || criterioFalhou.value.includes(p.integration_id)
}))
const podeGravarChat = computed(() => mexe.value && plano.value.length > 0 && (!pedeDuoke.value || desligueiNoDuoke.value) && (!pedeCriterio.value || trocaSemCriterio.value))
const outroTexto = computed(() => (det.value && !det.value.textos_iguais ? lojasDeOutroTexto(det.value) : []))

function marcarConta(l: LojaDaMensagem, sim: boolean, ev?: Event) {
  if (!sim && l.modo === 'enviar' && marcadas[l.integration_id] && aberta.value && !confirm(avisoDesligar(aberta.value.mensagem, l.loja))) {
    if (ev?.target) (ev.target as HTMLInputElement).checked = true
    return
  }
  marcadas[l.integration_id] = sim
}
function mudarTexto(i: number, texto: string) {
  const p = editadas.value[i]
  if (p) p.texto = texto
}
async function verPrevia() {
  if (!det.value) return
  const base = lojaBase(det.value)
  erroFicha.value = null
  try {
    previa.value = await api<{ partes: Parte[]; motivos: string[] }>(ROTAS.previa(), {
      method: 'POST',
      body: { automacao: det.value.automacao, integration_id: base?.integration_id ?? null, partes: editadas.value.map((p) => ({ ...p })) },
    })
  } catch (e: any) {
    erroFicha.value = erroDaAutomacao(e, 'Não consegui montar a prévia')
  }
}
async function gravarChat() {
  if (!det.value || !podeGravarChat.value || ocupado.value) return
  const d = det.value
  ocupado.value = true
  erroFicha.value = null
  okFicha.value = null
  let feitas = 0
  try {
    for (const p of plano.value) {
      const corpo: CorpoRegra = { ...p.corpo }
      if (p.liga && !d.duoke_nao_manda) {
        corpo.desliguei_no_duoke = true
        if (pedeCriterio.value) corpo.troca_sem_criterio = true
      }
      try {
        await api(ROTAS.regra(d.automacao, p.integration_id), { method: 'PATCH', body: corpo })
        feitas++
      } catch (e: any) {
        if (e?.data?.detail?.code === 'criterio_nao_passou') {
          criterioFalhou.value = [...criterioFalhou.value, p.integration_id]
          trocaSemCriterio.value = false
        }
        const er = erroDaAutomacao(e, 'Não consegui gravar')
        erroFicha.value = { texto: `${p.loja}: ${er.texto}`, motivos: er.motivos }
        break
      }
    }
    if (feitas) {
      const falhou = erroFicha.value
      const falhas = criterioFalhou.value
      await depoisDeGravar(`Gravado em ${feitas} ${feitas === 1 ? 'conta' : 'contas'}.`, !falhou)
      if (falhou) {
        erroFicha.value = falhou
        criterioFalhou.value = falhas
        okFicha.value = null
      }
    }
  } finally {
    ocupado.value = false
  }
}

// ── Excel ────────────────────────────────────────────────────────────────────
// O que está na tela: as linhas filtradas e as colunas visíveis, na ordem do Layout.
function baixarExcel() {
  const colunas = colunasVisiveis.value
  if (!colunas.length || !naTela.value.length) return
  const linhas: string[][] = [
    colunas.map((c) => c.rotulo),
    ...naTela.value.map((l) => colunas.map((c) => textoDaCelula(l, c.chave) || VAZIO)),
  ]
  const url = URL.createObjectURL(new Blob([csvDoExcel(linhas)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `atendimento-mensagens-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

function classeDaCelula(c: ChaveColuna, l: LinhaMensagem): string {
  if (c === 'enviadas_7d') return 'text-right tabular-nums'
  if (c === 'texto') return 'max-w-[360px] truncate text-left'
  if (c === 'contas_ligadas' && (l.contas_ligadas || NENHUMA) === NENHUMA) return 'text-left text-muted-foreground'
  return 'text-left'
}
</script>

<template>
  <div class="space-y-3" data-aba-mensagens>
    <div v-if="lista && !lista.envio_amazon_ligado" class="rounded border border-amber-300 bg-amber-50 px-3 py-1 text-xs text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-200" data-aviso="amazon-desligada">
      {{ AVISO_AMAZON_DESLIGADA }}
    </div>

    <!-- A barra, no padrão da Vendas: 28px (h-7), da esquerda; à direita, "N mensagens". -->
    <div class="flex flex-wrap items-center gap-2" data-barra-mensagens>
      <div class="relative min-w-[180px] max-w-xs flex-1" data-campo-busca>
        <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
        <input
          v-model="busca"
          type="text"
          autocomplete="off"
          placeholder="Buscar mensagem…"
          aria-label="Buscar mensagem"
          class="h-7 w-full rounded border border-input bg-background py-0 pl-7 pr-2 text-sm"
        />
      </div>
      <AtendimentoCaixaFiltroBotao
        rotulo="Contas"
        acao="mensagens-contas"
        baixo
        dica="Marque as contas: aparecem as mensagens ligadas nelas e as da Amazon (valem para todas as contas)"
        :opcoes="opContas"
        :desmarcados="filtros[FILTRO_CONTAS] || []"
        @update:desmarcados="(v: string[]) => filtrar(FILTRO_CONTAS, v)"
      />
      <AtendimentoCaixaFiltroBotao
        rotulo="Plataforma"
        acao="mensagens-plataforma"
        baixo
        dica="Amazon, Shopee ou TikTok"
        :opcoes="opPlataforma"
        :desmarcados="filtros[FILTRO_PLATAFORMA] || []"
        @update:desmarcados="(v: string[]) => filtrar(FILTRO_PLATAFORMA, v)"
      />
      <LayoutColunasMenu v-model:ocultas="colunasOcultas" :colunas="colunasOrdenadas" :filtros="filtros" :opcoes="opcoes" :ordem="ordem" @filtrar="filtrar" />
      <button type="button" class="btn btn-sm h-7 py-0" :disabled="!naTela.length || !colunasVisiveis.length" title="Baixar o que está na tela (linhas filtradas e colunas visíveis)" data-acao="excel" @click="baixarExcel">
        <Download class="mr-1 h-4 w-4" /> Excel
      </button>
      <span class="ml-auto text-sm tabular-nums text-muted-foreground" data-contador>{{ contadorTexto(naTela.length) }}</span>
    </div>

    <div v-if="erro" class="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-400" role="alert">
      {{ erro }} <button type="button" class="ml-2 text-xs underline" @click="carregar">tentar de novo</button>
    </div>

    <div class="overflow-x-auto rounded border-[0.75px] lg:max-h-[max(240px,calc(100vh-260px))] lg:overflow-auto" data-tabela-mensagens>
      <table class="tabela-padrao w-full border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-[5px]"
              :class="c.chave === 'enviadas_7d' ? 'text-right' : 'text-left'"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!naTela.length">
            <td :colspan="Math.max(1, colunasVisiveis.length)" class="py-6 text-center text-muted-foreground">
              <template v-if="carregando && !lista"><Loader2 class="mr-1.5 inline size-4 animate-spin" />Carregando...</template>
              <template v-else>Nenhuma mensagem</template>
            </td>
          </tr>
          <tr
            v-for="l in naTela"
            :key="l.chave"
            class="cursor-pointer"
            :class="selecionada === l.chave ? 'linha-selecionada bg-primary/10' : 'hover:bg-muted/40'"
            :aria-selected="selecionada === l.chave"
            :data-mensagem="l.chave"
            @click="abrir(l)"
          >
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-0"
              :class="classeDaCelula(c.chave, l)"
              :data-celula="c.chave"
              :title="c.chave === 'texto' && l.texto ? l.texto : undefined"
            >{{ textoDaCelula(l, c.chave) || VAZIO }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- A FICHA (M-1061): à direita, 480px, sem fundo escuro; × Fechar e Esc. -->
    <aside
      v-if="aberta"
      class="fixed inset-y-0 right-0 z-[60] flex w-[480px] max-w-[100vw] flex-col border-l-[0.75px] border-border bg-background text-xs text-foreground shadow-xl"
      role="dialog"
      aria-labelledby="mensagem-ficha-titulo"
      data-ficha-mensagem
    >
      <div class="flex items-start justify-between gap-3 px-4 pb-3 pt-4">
        <div class="min-w-0">
          <h2 id="mensagem-ficha-titulo" class="text-base font-semibold leading-6" data-ficha-titulo>{{ aberta.mensagem }}</h2>
          <p class="mt-0.5 text-xs text-muted-foreground" data-ficha-sub>{{ subtituloDaFicha(aberta) }}</p>
          <p class="mt-1 text-xs" data-ficha-situacao>Situação: {{ aberta.situacao || VAZIO }}</p>
        </div>
        <button type="button" class="btn btn-sm h-7 shrink-0 py-0" data-acao="fechar" @click="fechar">× Fechar</button>
      </div>

      <div class="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 pb-4">
        <!-- Amazon: e-mail ao comprador, vale para todas as contas -->
        <template v-if="amz">
          <label class="flex items-center gap-2 text-xs" data-campo="ativo">
            <span class="w-14 text-muted-foreground">Ativo</span>
            <input v-model="formAmz.ativo" type="checkbox" class="size-4 accent-primary" />
            Sim (vale para todas as contas Amazon)
          </label>
          <label class="block text-xs text-muted-foreground">
            Assunto
            <input v-model="formAmz.assunto" type="text" class="mt-1 h-8 w-full rounded border border-input bg-background px-2 text-xs text-foreground" data-campo="assunto" />
          </label>
          <label class="block text-xs text-muted-foreground">
            Texto
            <textarea v-model="formAmz.corpo" rows="9" class="mt-1 w-full rounded border border-input bg-background px-2 py-1.5 text-xs text-foreground" data-campo="corpo" />
          </label>
          <div data-campos>
            <p class="text-xs font-semibold">Campos que o texto pode usar</p>
            <ul class="mt-1 space-y-0.5">
              <li v-for="(desc, campo) in amz.campos" :key="campo" class="text-xs"><code class="font-mono">{{ '{' + campo + '}' }}</code> <span class="text-muted-foreground">{{ desc }}</span></li>
            </ul>
          </div>
          <div class="flex justify-end">
            <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="ocupado || !mudouAmz" data-acao="gravar-amazon" @click="gravarAmazon">
              <Save class="mr-1 size-4" /> Gravar
            </button>
          </div>
          <div class="space-y-1 rounded border p-2" data-teste>
            <label class="block text-xs text-muted-foreground">
              E-mail
              <input v-model="emailTeste" type="email" autocomplete="off" class="mt-1 h-8 w-full rounded border border-input bg-background px-2 text-xs text-foreground" data-campo="email-teste" />
            </label>
            <div class="flex items-center gap-2">
              <button type="button" class="btn btn-sm h-7 py-0" :disabled="ocupado || mudouAmz || !emailTeste.trim()" data-acao="testar-amazon" @click="testarAmazon">
                <Send class="mr-1 size-4" /> Testar no meu e-mail
              </button>
              <span v-if="mudouAmz" class="text-xs text-amber-700 dark:text-amber-300" data-aviso="grave-antes">Grave antes de testar</span>
            </div>
          </div>
        </template>

        <!-- Shopee/TikTok: o chat da loja, liga e desliga por conta -->
        <template v-else-if="det">
          <p v-if="!mexe" class="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-xs text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-200" data-aviso="so-leitura">Só leitura: quem muda as mensagens do chat são as pessoas do atendimento.</p>
          <div data-contas>
            <p class="text-xs font-semibold">Contas</p>
            <p v-if="!det.lojas.length" class="text-xs text-muted-foreground">Nenhuma conta desta plataforma.</p>
            <div class="mt-1 grid grid-cols-2 gap-x-3 gap-y-1">
              <label v-for="l in det.lojas" :key="l.integration_id" class="flex items-start gap-1.5 text-xs" :data-conta="l.integration_id">
                <input
                  type="checkbox"
                  class="mt-0.5 size-4 shrink-0 accent-primary"
                  :checked="marcadas[l.integration_id]"
                  :disabled="!mexe || ocupado || (!marcadas[l.integration_id] && l.modo !== 'enviar' && !!motivoNaoLiga(det, l))"
                  @change="marcarConta(l, ($event.target as HTMLInputElement).checked, $event)"
                />
                <span class="min-w-0">
                  {{ l.loja }}
                  <span v-if="l.modo === 'simular'" class="text-muted-foreground"> · simulando</span>
                  <span v-if="l.modo !== 'enviar' && motivoNaoLiga(det, l)" class="block text-[11px] text-muted-foreground" data-motivo>{{ motivoNaoLiga(det, l) }}</span>
                </span>
              </label>
            </div>
          </div>
          <div v-if="outroTexto.length" class="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-xs text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-200" data-aviso="textos-diferentes">
            O texto não é igual em todas as contas. Com outro texto: {{ outroTexto.join(', ') }}.
          </div>
          <div class="space-y-2" data-partes>
            <template v-for="(p, i) in editadas" :key="i">
              <label v-if="p.tipo === 'texto' || p.tipo === 'resposta_publica'" class="block text-xs text-muted-foreground">
                {{ rotuloDaParte(p.tipo) }}
                <textarea
                  :value="p.texto || ''"
                  rows="5"
                  :disabled="!mexe || ocupado"
                  class="mt-1 w-full rounded border border-input bg-background px-2 py-1.5 text-xs text-foreground disabled:opacity-70"
                  :data-campo="`parte-${p.tipo}`"
                  @input="mudarTexto(i, ($event.target as HTMLTextAreaElement).value)"
                />
              </label>
              <span v-else class="mr-1 inline-flex h-5 items-center rounded border bg-muted px-1.5 text-[11px] text-muted-foreground" data-etiqueta-parte>{{ rotuloDaParte(p.tipo) }}</span>
            </template>
          </div>
          <p v-if="Object.keys(det.campos || {}).length" class="text-xs text-muted-foreground" data-campos>
            Campos: <code v-for="(desc, campo) in det.campos" :key="campo" class="mr-1 font-mono" :title="desc">{{ '{' + campo + '}' }}</code>
          </p>
          <!-- Ligar uma conta: as confirmações de hoje (AtendimentoAutomaticas). -->
          <div v-if="pedeDuoke" class="space-y-1 rounded border border-amber-300 bg-amber-50 p-2 text-xs text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-200" data-confirmar-ligar>
            <label class="flex items-start gap-1.5">
              <input v-model="desligueiNoDuoke" type="checkbox" class="mt-0.5 size-4 accent-primary" data-campo="desliguei-no-duoke" />
              Desliguei estas contas no Duoke: {{ ligando.map((p) => p.loja).join(', ') }}
            </label>
            <label v-if="pedeCriterio" class="flex items-start gap-1.5">
              <input v-model="trocaSemCriterio" type="checkbox" class="mt-0.5 size-4 accent-primary" data-campo="troca-sem-criterio" />
              Sei que o critério não passou e quero ligar mesmo assim
            </label>
          </div>
          <div class="flex flex-wrap items-center justify-end gap-2">
            <button type="button" class="btn btn-sm h-7 py-0" :disabled="ocupado || !editadas.length" data-acao="ver-previa" @click="verPrevia">
              <Eye class="mr-1 size-4" /> Ver prévia
            </button>
            <button v-if="mexe" type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="ocupado || !podeGravarChat" data-acao="gravar-chat" @click="gravarChat">
              <Save class="mr-1 size-4" /> Gravar
            </button>
          </div>
          <div v-if="previa" class="space-y-1 rounded border bg-muted/30 p-2" data-previa>
            <p v-for="(p, i) in previa.partes" :key="i" class="whitespace-pre-wrap text-xs">
              <span v-if="p.tipo !== 'texto'" class="text-muted-foreground">{{ rotuloDaParte(p.tipo) }}: </span>{{ p.texto || '' }}
            </p>
            <ul v-if="previa.motivos.length" class="list-disc pl-4 text-xs text-red-600 dark:text-red-400">
              <li v-for="m in previa.motivos" :key="m">{{ m }}</li>
            </ul>
          </div>
        </template>

        <p v-if="okFicha" role="status" class="text-xs font-semibold text-emerald-600" data-ok>{{ okFicha }}</p>
        <div v-if="erroFicha" role="alert" class="text-xs text-destructive" data-erro-ficha>
          {{ erroFicha.texto }}
          <ul v-if="erroFicha.motivos.length" class="list-disc pl-4">
            <li v-for="m in erroFicha.motivos" :key="m">{{ m }}</li>
          </ul>
        </div>

        <!-- O histórico: as 20 últimas -->
        <div class="space-y-1 pt-1" data-historico>
          <p class="text-xs font-semibold">Histórico</p>
          <p v-if="historicoErro" class="text-xs text-destructive">{{ historicoErro }}</p>
          <p v-else-if="!historico" class="text-xs text-muted-foreground"><Loader2 class="mr-1 inline size-3.5 animate-spin" />Carregando...</p>
          <p v-else-if="!historico.length" class="text-xs text-muted-foreground">Nenhuma enviada ainda.</p>
          <table v-else class="tabela-padrao w-full border-collapse">
            <thead>
              <tr>
                <th class="h-[30px] px-2 py-1 text-left">Data</th>
                <th class="h-[30px] px-2 py-1 text-left">Conta</th>
                <th class="h-[30px] px-2 py-1 text-left">Pedido</th>
                <th class="h-[30px] px-2 py-1 text-left">Situação</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(h, i) in historico" :key="i" data-historico-linha>
                <td class="h-[30px] whitespace-nowrap px-2 py-0 text-left tabular-nums">{{ fmtDataHora(h.data) }}</td>
                <td class="h-[30px] whitespace-nowrap px-2 py-0 text-left">{{ h.conta }}</td>
                <td class="h-[30px] whitespace-nowrap px-2 py-0 text-left tabular-nums">{{ h.pedido }}</td>
                <td class="h-[30px] whitespace-nowrap px-2 py-0 text-left" :class="h.situacao === 'Falhou' ? 'text-red-600 dark:text-red-400' : ''" :title="h.tentativas ? `${h.tentativas} tentativa(s)` : undefined">{{ h.situacao }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </aside>
  </div>
</template>
