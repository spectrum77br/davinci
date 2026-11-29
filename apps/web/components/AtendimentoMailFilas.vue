<script lang="ts">
// As FILAS do e-mail das lojas (RF5/RF6, 08/10/2026), na aba E-mail do
// /atendimento (a seção "Filas" do AtendimentoMail, a Central do outro dev).
// As filas de E-MAIL (sem loja, sem vínculo, suspeitos, resumos, com erro,
// revisar envio, pastas): só quem MEXE no /atendimento — podem ter e-mail de
// qualquer loja e de endereço interno (a rota recusa os outros com
// `atendimento_so_quem_mexe`).
//
// QUEM SÓ VÊ A ABA (04/11/2026, o Eduardo, do marrocos: "dxa ele ver tdo na aba de
// email dele la as lojas sege so as dele"): `podeLerFilas` carrega e mostra as
// mesmas filas, as pastas e a saúde — a API já recorta pelas lojas dele e pelos
// e-mails sem loja — e, sem `podeMexer`, nenhuma ação aparece: escolher a loja,
// vincular, tirar da fila, reprocessar, Saiu/Não saiu, mudar pastas e palavras.
// A marca de leitura das conversas é a exceção: quem pode ler pode registrar
// que leu, pela mesma rota usada ao abrir a conversa.
//
// O E-MAIL SAIU DA CAIXA (13/10/2026 — o dono: "o e-mail aparece só na aba de
// e-mail; a do chat aparece só no chat"): as conversas de e-mail da ponte não
// estão mais na Caixa do chat. Por isso as filas de CONVERSA ficam aqui, com
// as mesmas regras de quem as via na Caixa (quem vê o /atendimento, no escopo
// da equipe — `podeMexer` falso mostra só elas):
//   Chamados dos sites — os chamados ABERTOS do RF6 (SAC, Atacado, Dúvidas e
//                   sugestões), com os chips do tipo (antes no grupo Site da Caixa);
//   Falta responder — as conversas de e-mail esperando resposta (o cliente
//                   escreveu e ninguém respondeu).
//   Todas as conversas — TODAS as conversas de e-mail, abertas ou (no chip)
//                   fechadas: o histórico que a Caixa achava pela busca e pelo
//                   filtro Fechadas (o chamado fechado, o e-mail já respondido).
//                   Quem só lê também vê: na Caixa ele achava essas mesmas
//                   conversas (as do escopo da equipe); a busca vazia numa
//                   metade oferece a outra ("procurar nas fechadas").
// As três vêm de GET /api/atendimento/conversas?caixa=email (a lista da Caixa,
// só com o e-mail; a busca acha pelo nome, pelo pedido e por QUALQUER protocolo
// do chamado — como achava na Caixa) e os números de GET /api/atendimento/
// email/contagens. "abrir
// a conversa" abre a conversa de e-mail NA PRÓPRIA aba E-mail (a página), nunca
// na Caixa — é lá que se vincula ao pedido, se escolhe a loja e se responde.
//
//   Sem loja      — o endereço/pasta não diz de qual loja é (alias sem
//                   cadastro, de duas lojas, marca ambígua…): escolher a loja
//                   ou a marca (as sugestões são 1 clique; a ficha SEM
//                   integração também vale — o e-mail entra na conversa dela).
//                   "Reprocessar" depois de corrigir o cadastro (Cadastros › Lojas).
//   Sem vínculo   — na conversa de e-mail da loja, sem pedido: vincular ao
//                   pedido (o citado que existe é 1 clique).
//   Suspeitos     — remetente pode ser falso: ler, conferir no Tuta, nunca responder.
//   Resumos       — resumo diário/lista de vários pedidos: só histórico.
//   Com erro      — a ponte não conseguiu ler: reprocessar ou tirar da fila.
//   Revisar envio — a resposta que PODE ter saído (o Mac não teve certeza,
//                   ou pegou e sumiu há mais de 15 min): conferir nos Enviados
//                   do Tuta e marcar Saiu / Não saiu — nunca reenvia (a regra
//                   da Central).
//   Pastas e regras — (não é fila) as pastas de cada caixa e a tabela de
//                   palavras (AtendimentoMailPastas, 09/10/2026): ver todos
//                   que mexem; mudar, admin. Desde 21/10/2026, a CATEGORIA de
//                   cada pasta criada (Venda, Informativo, Chamado).
//   Pastas informativas — (no chip Informativos, para quem mexe; 21/10/2026)
//                   um item por pasta com a categoria Informativo, uma linha
//                   por e-mail (AtendimentoMailInformativos), em cima da lista.
//
// O texto (protegido: links de acesso e códigos fora, nunca HTML) só abre no
// "ver o e-mail" (GET …/emails/{id}). Rotas: routers/atendimento_email.py.
// Funções puras aqui em cima (tests/atendimento-mail-atendimento.cjs).

import type { ConversaResumo, ResumoLoja } from '~/components/AtendimentoPlataforma.vue'
import type { EmailsDaLoja, GrupoDaBarra, SiteDaBarra } from '~/components/AtendimentoLojas.vue'
import { TIPOS_EMAIL, dicaTipoEmail, rotuloTipoEmail } from '~/components/AtendimentoEmailCartao.vue'

export type Fila = 'sem_loja' | 'sem_vinculo' | 'chamados' | 'aguardando' | 'todas' | 'suspeito' | 'resumo' | 'erro' | 'revisar_envio'
// A ordem e os nomes da tela (as chaves = FILAS de mail_atendimento/constantes.py,
// os "chamados" e o "falta responder" das conversas de e-mail e o "revisar envio").
export const FILAS: { value: Fila; label: string; dica: string }[] = [
  { value: 'sem_loja', label: 'Sem conta', dica: 'O endereço que recebeu (e a pasta) não diz de qual conta é: escolha a conta.' },
  { value: 'sem_vinculo', label: 'Sem vínculo', dica: 'Já está na conversa de e-mail da conta, mas sem pedido: vincule ao pedido.' },
  { value: 'chamados', label: 'Chamados dos sites', dica: 'Os chamados abertos dos formulários dos sites (SAC, Atacado, Dúvidas e sugestões): abra a conversa para responder.' },
  { value: 'aguardando', label: 'Falta responder', dica: 'E-mails de conta esperando resposta (o cliente escreveu e ninguém respondeu): abra a conversa para responder.' },
  { value: 'todas', label: 'Todas as conversas', dica: 'Todas as conversas de e-mail (as abertas, ou as fechadas no chip): busque pelo nome, pelo pedido ou pelo protocolo.' },
  { value: 'suspeito', label: 'Suspeitos', dica: 'O remetente pode ser falso: confira no Tuta. Não responda nem clique em links.' },
  { value: 'resumo', label: 'Resumos', dica: 'Resumo diário ou lista com vários pedidos: fica só como histórico.' },
  { value: 'erro', label: 'Com erro', dica: 'A ponte não conseguiu ler este e-mail: reprocesse ou tire da fila.' },
  { value: 'revisar_envio', label: 'Revisar envio', dica: 'A resposta pode ter saído (o Mac não confirmou): confira nos Enviados do Tuta e marque.' },
]

// As filas que são CONVERSAS de e-mail (13/10/2026): quem vê o /atendimento
// vê estas (as mesmas que via na Caixa); as outras são de quem mexe.
export const FILAS_DE_CONVERSA: ReadonlySet<Fila> = new Set<Fila>(['chamados', 'aguardando', 'todas'])
// `lePorInteiro`: quem mexe e quem só vê a aba (`podeLerFilas`) têm todas as filas.
export function filasDaPessoa(lePorInteiro: boolean) {
  return lePorInteiro ? FILAS : FILAS.filter((f) => FILAS_DE_CONVERSA.has(f.value))
}
// A dica da fila para quem só vê: o que é a fila, sem mandar fazer o que ele não faz.
const DICA_DE_QUEM_SO_VE: Partial<Record<Fila, string>> = {
  sem_loja: 'O endereço que recebeu (e a pasta) não diz de qual conta é: quem administra escolhe a conta.',
  sem_vinculo: 'Já está na conversa de e-mail da conta, mas sem pedido: quem administra vincula ao pedido.',
  suspeito: 'O remetente pode ser falso: não responda nem clique em links.',
  erro: 'A ponte não conseguiu ler este e-mail: quem administra reprocessa ou tira da fila.',
  revisar_envio: 'A resposta pode ter saído (o Mac não confirmou): quem administra confere nos Enviados do Tuta.',
  chamados: 'Os chamados dos sites ficam com quem administra.',
}
export function dicaDaFila(f: { value: Fila; dica: string }, podeMexer: boolean): string {
  return podeMexer ? f.dica : DICA_DE_QUEM_SO_VE[f.value] || f.dica
}
// Os TIPOS do chamado dos sites (RF6, 09/10/2026; na Caixa até 13/10/2026):
// os chips da fila "Chamados dos sites", com os códigos da API
// (`ROTULO_TIPO_CAIXA` de mail_atendimento/constantes.py, sobre
// `dados.mail.caixa`). Filtro da lista (`?tipo_chamado=`), não etiqueta.
export const TIPOS_CHAMADO: { value: string; label: string; hint: string }[] = [
  { value: 'sac', label: 'SAC', hint: 'chamados do SAC dos sites (protocolo S: US-26-0001…)' },
  { value: 'atacado', label: 'Atacado', hint: 'chamados de Atacado dos sites (protocolo A: UA-26-0001…)' },
  { value: 'duvidas', label: 'Dúvidas e sugestões', hint: 'chamados de Dúvidas e sugestões dos sites (protocolo DS: UDS-26-0001…)' },
  // 24/11/2026: o laudo de mala avariada da Charlots — um SAC (CS-26-0001…) com "Laudo de avaria aérea" no assunto.
  { value: 'laudo', label: 'Laudo', hint: 'pedidos de laudo de mala avariada por companhia aérea (Charlots, protocolo CS-26-0001…)' },
]
// Os números das filas de conversa (GET /api/atendimento/email/contagens).
// `por_loja` (27/10/2026, `?por_loja=true`): os mesmos números por loja — o
// ampliável de e-mails da barra de lojas da Caixa (AtendimentoLojas).
// `grupos_na_barra`: as pastas que a barra mostra embaixo de cada loja (a
// escolha do dono, na API) com o status de cada uma na ponte; `dias`: a janela.
export type NaoLidasDeEmail = { total: number; aguardando: number; chamados: number; chamados_por_tipo: Record<string, number>; por_tipo_email: Record<string, number> }
export type ContagensDeConversa = { aguardando: number; chamados: number; chamados_por_tipo: Record<string, number>; por_tipo_email?: Record<string, number>; nao_lidas?: NaoLidasDeEmail; por_loja?: EmailsDaLoja[]; grupos_na_barra?: GrupoDaBarra[]; sites_na_barra?: SiteDaBarra[]; dias?: number }
export function juntarContagens(filas: Record<string, number> | null, conversas: ContagensDeConversa | null): Record<string, number> {
  return { ...(filas || {}), ...(conversas ? { chamados: conversas.chamados, aguardando: conversas.aguardando } : {}) }
}

export type ItemFila = {
  id: string
  estado: string
  recebido_em: string | null
  pasta: string | null
  plataforma: string | null
  finalidade: string | null
  tipo_email?: string | null
  tipo_email_inferido?: boolean
  caso_id?: string | null
  destaque: boolean
  alias: string | null
  loja: string | null
  integration_id: string | null
  motivo: string | null
  motivo_texto: string | null
  sugestoes: Sugestao[]
  suspeito: boolean
  suspeito_motivos: string[]
  conversa_id: string | null
  pedido: string | null
  pedidos_citados: { pedido: string; existe: boolean; plataforma: string | null }[]
  protocolo: string | null
  alertas: { codigo: string; texto: string }[]
  abrir_no_tuta: string | null
  sem_integracao?: boolean
  assunto?: string | null
  de?: string | null
  // O tipo veio da categoria da pasta (21/10/2026), não do conteúdo.
  tipo_pela_pasta?: boolean
}
// A loja do cadastro (a ficha, com ou sem integração) OU — na marca ambígua
// (o mesmo domínio em duas marcas) — a marca do site.
export type Sugestao = {
  store_info_id: string | null
  marca_id?: string | null
  marca_slug?: string | null
  nome: string | null
  plataforma: string
  integration_id: string | null
  sugestao: boolean
}
export type EnvioARevisar = {
  id: string
  status: string
  codigo: string | null
  de: string | null
  para: string | null
  conversa_id: string | null
  mensagem_id: string | null
  criado_em: string | null
  concluido_em: string | null
  resolucao: string | null
  resolvido_em: string | null
  revisar: boolean
  // O Mac pegou e sumiu (lease de mais de 15 min, sem recibo).
  lease_vencido?: boolean
  recibo_tardio?: string | null
}

// As sugestões que dá para escolher com 1 clique: a ficha (com ou sem
// integração: a sem integração entra na conversa da ficha) ou a marca.
export function sugestoesUteis(e: Pick<ItemFila, 'sugestoes'>): Sugestao[] {
  return (e.sugestoes || []).filter((s) => !!s.store_info_id || !!s.marca_id)
}

// O corpo do POST …/loja para a sugestão (a marca, ou a ficha).
export function corpoDaSugestao(s: Sugestao): { store_info_id: string } | { marca_id: string } {
  return s.marca_id ? { marca_id: s.marca_id } : { store_info_id: s.store_info_id || '' }
}

export function rotuloDaSugestao(s: Sugestao, curto: (p: string) => string): string {
  if (s.marca_id) return `site ${s.nome || s.marca_slug || 'marca'}${s.sugestao ? ' (sugestão)' : ''}`
  const sem = s.integration_id ? '' : ' (sem integração)'
  return `${curto(s.plataforma)} ${s.nome || 'conta'}${sem}${s.sugestao ? ' (sugestão)' : ''}`
}

// As lojas conectadas para "outra loja…" (as da plataforma da pasta primeiro).
export function lojasParaEscolher(lojas: ResumoLoja[], plataforma: string | null | undefined): ResumoLoja[] {
  const conectadas = lojas.filter((l) => !!l.integration_id)
  const p = (plataforma || '').trim()
  if (!p) return conectadas
  return [...conectadas.filter((l) => l.plataforma === p), ...conectadas.filter((l) => l.plataforma !== p)]
}

// Os pedidos citados que EXISTEM na loja: vincular com 1 clique.
export function pedidosQueExistem(e: Pick<ItemFila, 'pedidos_citados'>): string[] {
  return [...new Set((e.pedidos_citados || []).filter((p) => p.existe && p.pedido).map((p) => p.pedido))]
}

// O que cada fila deixa fazer (a rota confere de novo).
// Quem só vê a aba (`podeMexer` falso): nenhuma.
export function acoesDaFila(fila: Fila, isAdmin: boolean, podeMexer = true) {
  return {
    escolherLoja: podeMexer && fila === 'sem_loja',
    vincular: podeMexer && fila === 'sem_vinculo',
    ignorar: podeMexer && (fila === 'sem_loja' || fila === 'resumo' || fila === 'erro'),
    reprocessar: podeMexer && (fila === 'sem_loja' || fila === 'erro'),
    reprocessarFila: podeMexer && fila === 'sem_loja' && isAdmin,
  }
}

// `fechadas` (só em "Todas as conversas"): as fechadas em vez das abertas.
export function urlDaFila(fila: Fila, antesDe?: string | null, tipoChamado?: string | null, busca?: string | null, fechadas?: boolean, tipoEmail?: string | null): string {
  if (fila === 'revisar_envio') return '/api/atendimento/email/envios?estado=revisar'
  if (FILAS_DE_CONVERSA.has(fila)) {
    // A lista da Caixa, só com as conversas de e-mail (`caixa=email`), no escopo.
    const q = new URLSearchParams({ caixa: 'email' })
    if (fila === 'chamados') {
      q.set('plataforma', 'site')
      q.set('filtro', 'todas')
      const tipo = (tipoChamado || '').trim().toLowerCase()
      if (TIPOS_CHAMADO.some((t) => t.value === tipo)) q.set('tipo_chamado', tipo)
    } else if (fila === 'todas') {
      q.set('filtro', fechadas ? 'fechadas' : 'todas')
    } else {
      q.set('filtro', 'aguardando')
    }
    const termo = (busca || '').trim()
    if (termo) q.set('q', termo.slice(0, 200))
    q.set('limite', '50')
    if (TIPOS_EMAIL.some((t) => t.value === tipoEmail)) q.set('tipo_email', tipoEmail!)
    if (antesDe) q.set('antes_de', antesDe)
    return `/api/atendimento/conversas?${q.toString()}`
  }
  const q = new URLSearchParams({ fila })
  if (TIPOS_EMAIL.some((t) => t.value === tipoEmail)) q.set('tipo_email', tipoEmail!)
  if (antesDe) q.set('antes_de', antesDe)
  return `/api/atendimento/email/emails?${q.toString()}`
}

// A linha de uma conversa de e-mail: quem, de qual loja/site e a prévia.
export function lojaDaConversa(c: Pick<ConversaResumo, 'conta' | 'email'>): string {
  return c.email?.marca || c.conta || ''
}

// A pergunta antes de marcar (o "não saiu" libera responder de novo: o cliente pode receber duas vezes).
export function perguntaResolver(saiu: boolean): string {
  return saiu
    ? 'Confirmar que esta resposta aparece nos Enviados do Tuta?'
    : 'Marcar que esta resposta NÃO saiu?\n\nConfira nos Enviados do Tuta antes: se ela saiu e alguém responder de novo, o cliente recebe duas vezes.'
}

// A lista de conversa vazia: o porquê, pela fila (e pela busca).
// `soVe`: o chamado do site não é de loja nenhuma, e a conversa dele fica com o admin.
export function vazioDaConversa(fila: Fila, busca: string, fechadas: boolean, soVe = false): string {
  if (busca) return 'Nada encontrado para essa busca.'
  if (fila === 'chamados') return soVe ? 'Os chamados dos sites não são de uma conta: ficam com quem administra.' : 'Nenhum chamado aberto dos sites.'
  if (fila === 'todas') return fechadas ? 'Nenhuma conversa de e-mail fechada.' : 'Nenhuma conversa de e-mail aberta.'
  return 'Nenhum e-mail esperando resposta.'
}

export const ESTADO_DA_CAIXA: Record<string, string> = {
  online: 'Mac conectado',
  offline: 'Mac desconectado',
  login_required: 'faça login no Mac',
  error: 'conexão precisa de atenção',
}
</script>

<script setup lang="ts">
import { Check, ChevronDown, ChevronUp, Download, ExternalLink, Loader2, MailCheck, MailWarning, RefreshCw, RotateCcw, ShieldAlert, Trash2, TriangleAlert } from 'lucide-vue-next'
import { erroDaApi, fmtDataHora, plataformaInfo, prazoDe } from '~/components/AtendimentoPlataforma.vue'
import { avisosDeProtecao, destinoDaLoja, remetenteLegivel, tamanhoLegivel, urlDoAnexo, type CartaoEmail } from '~/components/AtendimentoEmailCartao.vue'

const props = defineProps<{
  isAdmin: boolean
  lojas: ResumoLoja[]
  // Mexe no /atendimento: as filas de e-mail e as ações. Falso (quem só lê,
  // 13/10/2026) = só as filas de CONVERSA (os chamados, o falta responder e todas).
  podeMexer?: boolean
  // Só ver (04/11/2026, `atendimento_email_aba`): todas as filas, as pastas e a
  // saúde, recortadas pela API; as ações continuam em `podeMexer`.
  podeLerFilas?: boolean
  podeExcluir?: boolean
  // A página mostra uma conversa de e-mail por cima (a aba E-mail, 13/10/2026):
  // esta tela fica montada, escondida; na volta, a fila e os números de novo.
  pausado?: boolean
  // Sobe a cada tique do polling de 30 s da página (o número da aba E-mail):
  // as filas de conversa acompanham (o watch do `tique`, lá embaixo).
  tique?: number
  // A página já lê estes números na entrada, no polling e na volta da conversa.
  // Compartilhar o resultado mantém a aba e as filas iguais, sem outra consulta.
  contagensDeConversa?: ContagensDeConversa | null
  atualizarContagensDeConversa?: () => Promise<void>
}>()
const emit = defineEmits<{ (e: 'abrirConversa', id: string): void }>()

const { api, url } = useApi()
const toasts = useToasts()

const mexe = computed(() => props.podeMexer !== false)
const le = computed(() => mexe.value || props.podeLerFilas === true)
const exclui = computed(() => props.podeExcluir === true || (props.isAdmin && mexe.value))
const filasVisiveis = computed(() => filasDaPessoa(le.value))
const fila = ref<Fila>(le.value ? 'sem_loja' : 'chamados')
const contagensFilas = ref<Record<string, number> | null>(null)
const contagensConversaLocal = ref<ContagensDeConversa | null>(null)
const contagensCompartilhadas = computed(() => !!props.atualizarContagensDeConversa)
const contagensConversa = computed(() => contagensCompartilhadas.value ? props.contagensDeConversa ?? null : contagensConversaLocal.value)
const contagens = computed(() => juntarContagens(contagensFilas.value, contagensConversa.value))
// Totais mantêm o estado da fila; o aviso conta só o que ainda não foi lido.
// Durante a publicação, não substitui não lidas pelo total da API antiga.
const naoLidas = computed(() => contagensConversa.value?.nao_lidas)
const notificacoes = computed<Record<string, number>>(() => ({
  ...(contagensFilas.value || {}),
  chamados: naoLidas.value?.chamados || 0,
  aguardando: naoLidas.value?.aguardando || 0,
  todas: naoLidas.value?.total || 0,
}))
// As filas de conversa (chamados dos sites, falta responder): linhas da lista.
const conversas = ref<ConversaResumo[]>([])
// O chip do tipo do chamado ('' = todos) e a busca das filas de conversa
// (o que está na caixa de texto × o que filtra: só no Enter/buscar).
const tipoChamado = ref('')
const tipoEmail = ref('')
// "Todas as conversas": as abertas (padrão) ou as fechadas (o chip).
const fechadas = ref(false)
const buscaTexto = ref('')
const busca = ref('')
const itens = ref<ItemFila[]>([])
const proximo = ref<string | null>(null)
const envios = ref<EnvioARevisar[]>([])
const saude = ref<any | null>(null)
const carregando = ref(false)
const erro = ref<string | null>(null)
const ocupado = ref<string | null>(null)
const aberto = ref<string | null>(null)
const detalhe = ref<CartaoEmail | null>(null)
const pedidoDigitado = reactive<Record<string, string>>({})
const lojaEscolhida = reactive<Record<string, string>>({})
let geracao = 0

const acoes = computed(() => acoesDaFila(fila.value, props.isAdmin, mexe.value))
// "Pastas e regras" não é fila: a aba ao lado das filas (a fila fica guardada).
const pastasAbertas = ref(false)
type ItemSelecionado = { id: string; ate?: string }
const selecionados = ref<Record<string, ItemSelecionado>>({})
const quantidadeSelecionada = computed(() => Object.keys(selecionados.value).length)
const todosSelecionados = ref(false)
const progressoExclusao = ref(0)
const totalExclusao = ref(0)
let geracaoSelecao = 0
const filtrosDaSelecao = computed(() => ({
  fila: fila.value,
  tipo_chamado: fila.value === 'chamados' ? tipoChamado.value || null : null,
  tipo_email: tipoEmail.value || null,
  q: FILAS_DE_CONVERSA.has(fila.value) ? busca.value.slice(0, 200) || null : null,
  fechadas: fila.value === 'todas' && fechadas.value,
}))
function limparSelecao() {
  geracaoSelecao++
  selecionados.value = {}
  todosSelecionados.value = false
}
watch(() => JSON.stringify([filtrosDaSelecao.value, pastasAbertas.value, props.pausado, exclui.value]), limparSelecao, { flush: 'sync' })

function selecionarItem(item: ConversaResumo | ItemFila) {
  if (!exclui.value || ocupado.value || carregando.value || pastasAbertas.value || fila.value === 'revisar_envio') return
  const novos = { ...selecionados.value }
  if (novos[item.id]) delete novos[item.id]
  else if (FILAS_DE_CONVERSA.has(fila.value)) {
    const ate = (item as ConversaResumo).email_visto_ate
    if (!ate) { toasts.info('Atualize a fila antes de selecionar esta conversa.'); return }
    novos[item.id] = { id: item.id, ate }
  } else novos[item.id] = { id: item.id }
  selecionados.value = novos
  todosSelecionados.value = false
}

async function selecionarTodos() {
  if (!exclui.value || ocupado.value || carregando.value || pastasAbertas.value || fila.value === 'revisar_envio') return
  const g = geracaoSelecao
  const tipo = FILAS_DE_CONVERSA.has(fila.value) ? 'conversas' : 'emails'
  ocupado.value = 'selecionar:todos'
  try {
    const r = await api<{ tipo: string; itens: ItemSelecionado[] }>('/api/atendimento/email/lixeira-selecao', { method: 'POST', body: { ...filtrosDaSelecao.value } })
    if (g !== geracaoSelecao) return
    if (r.tipo !== tipo || r.itens.some((x) => !x.id || (tipo === 'conversas' && !x.ate))) throw new Error('Seleção inválida')
    selecionados.value = Object.fromEntries(r.itens.map((x) => [x.id, tipo === 'conversas' ? { id: x.id, ate: x.ate } : { id: x.id }]))
    todosSelecionados.value = r.itens.length > 0
    if (!r.itens.length) toasts.info('Não há e-mails nesta seleção.')
  } catch (e: any) {
    if (g !== geracaoSelecao) return
    if (e?.data?.detail?.code === 'email_selecao_grande') toasts.info('A seleção tem mais de 10 mil itens. Use os filtros para selecionar uma parte por vez.')
    else { const er = erroDaApi(e, 'Não consegui selecionar todos os e-mails'); toasts.error(er.texto, er.motivos) }
  } finally {
    ocupado.value = null
  }
}

async function excluirSelecionados() {
  if (!exclui.value || ocupado.value || carregando.value || !quantidadeSelecionada.value || pastasAbertas.value || fila.value === 'revisar_envio') return
  const tipo = FILAS_DE_CONVERSA.has(fila.value) ? 'conversas' : 'emails'
  const alvos = Object.values(selecionados.value)
  if (!confirm(`Enviar ${alvos.length} ${tipo === 'conversas' ? 'conversa(s) selecionada(s), com seus e-mails,' : 'e-mail(s) selecionado(s)'} para a Lixeira do DaVinci?${todosSelecionados.value ? '\nA seleção inclui todas as páginas da fila filtrada.' : ''}\n\nVocê pode restaurá-los em Caixas → Lixeira desta caixa. Os originais continuam no Tuta.`)) return
  const g = geracaoSelecao
  ocupado.value = 'excluir:lote'
  progressoExclusao.value = 0
  totalExclusao.value = alvos.length
  let excluidos = 0
  const falhas: { id: string; code: string }[] = []
  try {
    for (let i = 0; i < alvos.length; i += 100) {
      const r = await api<{ excluidos: string[]; falhas: { id: string; code: string }[] }>('/api/atendimento/email/lixeira-lote', { method: 'POST', body: { tipo, itens: alvos.slice(i, i + 100) } })
      excluidos += r.excluidos.length
      falhas.push(...r.falhas)
      progressoExclusao.value = Math.min(i + 100, alvos.length)
      if (g === geracaoSelecao) {
        const restantes = { ...selecionados.value }
        for (const id of r.excluidos) delete restantes[id]
        selecionados.value = restantes
        todosSelecionados.value = false
      }
    }
    if (excluidos) toasts.success(`${excluidos} ${tipo === 'conversas' ? 'conversa(s) enviada(s)' : 'e-mail(s) enviado(s)'} para a Lixeira do DaVinci`)
    if (falhas.length) {
      const pendentes = falhas.filter((x) => x.code === 'email_envio_pendente').length
      const atualizadas = falhas.filter((x) => x.code === 'email_conversa_mudou').length
      toasts.info(`${falhas.length} item(ns) não excluído(s).${pendentes ? ` ${pendentes} com resposta em envio ou aguardando conferência.` : ''}${atualizadas ? ` ${atualizadas} com atualização recente; limpe a seleção e confira novamente.` : ''}${g === geracaoSelecao ? ' Os itens não excluídos continuam selecionados.' : ' Confira os itens na fila original.'}`)
    }
  } catch (e: any) {
    const er = erroDaApi(e, 'A exclusão foi interrompida. Confira a fila antes de tentar novamente.')
    toasts.error(excluidos ? `${excluidos} item(ns) já enviado(s) para a Lixeira. ${er.texto}` : er.texto, er.motivos)
  } finally {
    if (g === geracaoSelecao) { aberto.value = null; detalhe.value = null }
    await Promise.allSettled([carregar(), carregarContagens()])
    ocupado.value = null
  }
}
function verFila(f: Fila) {
  pastasAbertas.value = false
  fila.value = f
}
const filaInfo = computed(() => FILAS.find((f) => f.value === fila.value) || FILAS[0])

// As contagens são ajuda: a fila aberta mostra o erro dela. As das filas de
// e-mail só para quem lê as filas (a rota recusa os outros); as das conversas, todos.
function carregarContagensDeConversa(): Promise<void> {
  if (props.atualizarContagensDeConversa) return props.atualizarContagensDeConversa()
  return api<ContagensDeConversa>('/api/atendimento/email/contagens').then((r) => { contagensConversaLocal.value = r }).catch(() => {})
}
async function carregarContagens(conversaJaSolicitada = false) {
  const pedidos: Promise<void>[] = conversaJaSolicitada && contagensCompartilhadas.value ? [] : [carregarContagensDeConversa()]
  if (le.value) {
    pedidos.push(api<Record<string, number>>('/api/atendimento/email/filas').then((r) => { contagensFilas.value = r }).catch(() => {}))
  }
  await Promise.all(pedidos)
}
async function carregarSaude() {
  if (!le.value) return
  try {
    saude.value = await api('/api/atendimento/email/saude')
  } catch {
    saude.value = null
  }
}
// A lista tem mais que a 1ª página (o "carregar mais"): o polling não relê.
let paginasExtras = false
// `automatico` (o polling): a falha não mostra erro — a lista fica e o próximo tique tenta de novo.
async function carregar(mais = false, automatico = false) {
  const g = ++geracao
  const f = fila.value
  carregando.value = true
  if (!automatico) erro.value = null
  if (!mais) paginasExtras = false
  try {
    if (f === 'revisar_envio') {
      const r = await api<{ itens: EnvioARevisar[] }>(urlDaFila(f))
      if (g !== geracao) return
      envios.value = r.itens || []
    } else if (FILAS_DE_CONVERSA.has(f)) {
      const r = await api<{ itens: ConversaResumo[]; proximo: string | null }>(urlDaFila(f, mais ? proximo.value : null, f === 'chamados' ? tipoChamado.value : null, busca.value, f === 'todas' && fechadas.value, tipoEmail.value))
      if (g !== geracao) return
      conversas.value = mais ? [...conversas.value, ...(r.itens || []).filter((x) => !conversas.value.some((y) => y.id === x.id))] : r.itens || []
      proximo.value = r.proximo || null
      if (mais) paginasExtras = true
    } else {
      const r = await api<{ itens: ItemFila[]; proximo: string | null }>(urlDaFila(f, mais ? proximo.value : null, null, null, false, tipoEmail.value))
      if (g !== geracao) return
      itens.value = mais ? [...itens.value, ...(r.itens || []).filter((x) => !itens.value.some((y) => y.id === x.id))] : r.itens || []
      for (const i of itens.value) lojaEscolhida[i.id] ??= ''
      proximo.value = r.proximo || null
      if (mais) paginasExtras = true
    }
    // O automático que deu certo tira o erro de antes.
    if (automatico) erro.value = null
  } catch (e: any) {
    if (g === geracao && !automatico) erro.value = erroDaApi(e, 'Não consegui carregar a fila de e-mail').texto
  } finally {
    if (g === geracao) carregando.value = false
  }
}
// As pastas informativas (o chip Informativos, para quem mexe): em cima da
// lista; relidas no "atualizar" e na volta da conversa (o `sinal`).
const informativosAbertos = computed(() => le.value && tipoEmail.value === 'informativo' && !pastasAbertas.value && fila.value !== 'revisar_envio')
const sinalInformativos = ref(0)
async function atualizar() {
  if (ocupado.value) return
  limparSelecao()
  sinalInformativos.value++
  await Promise.all([carregar(), carregarContagens(), carregarSaude()])
}
watch(fila, () => {
  aberto.value = null
  detalhe.value = null
  itens.value = []
  envios.value = []
  conversas.value = []
  proximo.value = null
  void carregar()
})
// O chip do tipo do chamado: a lista dos chamados de novo, desde o começo.
function escolherTipo(t: string) {
  tipoChamado.value = tipoChamado.value === t ? '' : t
  conversas.value = []
  proximo.value = null
  void carregar()
}
function escolherTipoEmail(t: string) {
  tipoEmail.value = tipoEmail.value === t ? '' : t
  conversas.value = []
  itens.value = []
  proximo.value = null
  void carregar()
}
// O chip Abertas/Fechadas de "Todas as conversas": a lista de novo, desde o começo.
function verFechadas(v: boolean) {
  if (fechadas.value === v) return
  fechadas.value = v
  conversas.value = []
  proximo.value = null
  void carregar()
}
// A busca (nome, pedido, protocolo): a lista de novo, desde o começo.
function buscar() {
  busca.value = buscaTexto.value.trim()
  conversas.value = []
  proximo.value = null
  void carregar()
}
onMounted(() => { void Promise.all([carregar(), carregarContagens(true), carregarSaude()]) })
// Voltou da conversa de e-mail (respondeu, fechou, vinculou): a fila e os
// números relidos, como depois de uma ação aqui — a lista recomeça da 1ª página.
watch(() => props.pausado, (pausado, antes) => {
  if (antes && !pausado) {
    sinalInformativos.value++
    void Promise.all([carregar(), carregarContagens(true)])
  }
})
// O polling de 30 s da página (o `tique`, 13/10/2026): o número da aba E-mail
// sobe e os das filas de CONVERSA e a lista aberta delas acompanham — o e-mail
// saiu da Caixa, que se relê sozinha; sem isto a aba dizia 2 e "Falta
// responder" ficava em 1. Escondida (`pausado`), nada. A lista só sem o
// "carregar mais" (reler voltaria para a 1ª página), sem ação no meio e sem
// leitura em andamento. As filas de E-MAIL (sem loja, suspeitos…) seguem
// relidas na ação, na volta da conversa e no "atualizar", como sempre.
watch(() => props.tique, () => {
  if (props.pausado) return
  if (!contagensCompartilhadas.value) void carregarContagensDeConversa()
  if (pastasAbertas.value || !FILAS_DE_CONVERSA.has(fila.value)) return
  if (paginasExtras || ocupado.value || carregando.value || quantidadeSelecionada.value) return
  void carregar(false, true)
})

async function abrir(item: ItemFila) {
  if (aberto.value === item.id) {
    aberto.value = null
    detalhe.value = null
    return
  }
  aberto.value = item.id
  detalhe.value = null
  try {
    const d = await api<CartaoEmail>(`/api/atendimento/email/emails/${encodeURIComponent(item.id)}`)
    if (aberto.value === item.id) detalhe.value = d
  } catch (e: any) {
    if (aberto.value === item.id) {
      aberto.value = null
      const er = erroDaApi(e, 'Não consegui abrir o e-mail')
      toasts.error(er.texto, er.motivos)
    }
  }
}

// A leitura é local ao DaVinci. Usa o limite da lista para não consumir uma
// mensagem que chegou durante o clique; não responde nem fecha o chamado.
async function marcarComoLido(c: ConversaResumo) {
  if (ocupado.value || carregando.value || c.email_lido === true) return
  ocupado.value = `lido:${c.id}`
  try {
    let ate = c.email_visto_ate
    if (!ate) {
      // Compatibilidade durante a publicação: a API antiga só informa o
      // horário de chegada no detalhe, nunca em ultima_mensagem_em.
      const d = await api<{ visto_ate?: string | null }>(`/api/atendimento/conversas/${encodeURIComponent(c.id)}`)
      ate = d.visto_ate
    }
    if (!ate) {
      toasts.info('Esta conversa ainda não tem mensagens para marcar como lidas.')
      return
    }
    const r = await api<{ conversa?: ConversaResumo | null }>(`/api/atendimento/conversas/${encodeURIComponent(c.id)}/visto`, { method: 'POST', body: { ate } })
    if (r.conversa?.id === c.id) {
      conversas.value = conversas.value.map((item) => item.id === c.id ? { ...item, ...r.conversa } : item)
    } else {
      await carregar()
    }
    toasts.success('Marcado como lido no DaVinci')
    await carregarContagens()
  } catch (e: any) {
    const er = erroDaApi(e, 'Não consegui marcar o e-mail como lido')
    toasts.error(er.texto, er.motivos)
  } finally {
    ocupado.value = null
  }
}

async function marcarTodosComoLidos() {
  if (ocupado.value || carregando.value || pastasAbertas.value || !FILAS_DE_CONVERSA.has(fila.value) || !conversas.value.length) return
  const body = {
    fila: fila.value,
    tipo_chamado: fila.value === 'chamados' ? tipoChamado.value || null : null,
    tipo_email: tipoEmail.value || null,
    q: busca.value.slice(0, 200) || null,
    fechadas: fila.value === 'todas' && fechadas.value,
  }
  ocupado.value = 'lidos:todos'
  try {
    const r = await api<{ conversas: number }>('/api/atendimento/email/marcar-todos-lidos', { method: 'POST', body })
    toasts.success(r.conversas ? `${r.conversas} conversa(s) marcada(s) como lidas no DaVinci` : 'Todos os e-mails desta seleção já estão lidos')
    await Promise.all([carregar(), carregarContagens()])
  } catch (e: any) {
    const er = erroDaApi(e, 'Não consegui marcar todos como lidos')
    toasts.error(er.texto, er.motivos)
  } finally {
    ocupado.value = null
  }
}

async function excluirConversa(c: ConversaResumo) {
  if (!exclui.value || ocupado.value || carregando.value) return
  if (!confirm('Enviar os e-mails desta conversa para a Lixeira do DaVinci? Você pode restaurá-los em Caixas → Lixeira desta caixa. Os originais continuam no Tuta.')) return
  ocupado.value = `excluir:${c.id}`
  try {
    let ate = c.email_visto_ate
    if (!ate) ate = (await api<{ visto_ate?: string | null }>(`/api/atendimento/conversas/${encodeURIComponent(c.id)}`)).visto_ate
    if (!ate) {
      toasts.info('Esta conversa ainda não tem e-mails para excluir.')
      return
    }
    await api(`/api/atendimento/email/conversas/${encodeURIComponent(c.id)}/lixeira`, { method: 'POST', body: { ate } })
    const restantes = { ...selecionados.value }
    delete restantes[c.id]
    selecionados.value = restantes
    todosSelecionados.value = false
    toasts.success('E-mails enviados para a Lixeira do DaVinci')
    await Promise.all([carregar(), carregarContagens()])
  } catch (e: any) {
    if (e?.data?.detail?.code === 'email_conversa_mudou') {
      toasts.info('A conversa recebeu uma atualização. Confira a lista antes de excluir novamente.')
      await carregar()
    } else if (e?.data?.detail?.code === 'email_envio_pendente') {
      toasts.info('Há uma resposta em envio ou aguardando conferência. Resolva esse envio antes de excluir.')
    } else {
      const er = erroDaApi(e, 'Não consegui excluir os e-mails')
      toasts.error(er.texto, er.motivos)
    }
  } finally {
    ocupado.value = null
  }
}

function excluirEmail(e: ItemFila) {
  if (!exclui.value || ocupado.value) return
  if (!confirm('Enviar este e-mail para a Lixeira do DaVinci? Você pode restaurá-lo em Caixas → Lixeira desta caixa. O original continua no Tuta.')) return
  return acao(`excluir:${e.id}`, async () => {
    await api(`/api/mail/messages/${encodeURIComponent(e.id)}/trash`, { method: 'POST', body: {} })
    if (aberto.value === e.id) { aberto.value = null; detalhe.value = null }
  }, 'E-mail enviado para a Lixeira do DaVinci')
}

// Toda ação: uma por vez, com o aviso e a fila relida (o e-mail sai dela).
async function acao(chave: string, fn: () => Promise<unknown>, ok: string) {
  if (ocupado.value) return
  ocupado.value = chave
  try {
    await fn()
    limparSelecao()
    toasts.success(ok)
    await Promise.all([carregar(), carregarContagens()])
  } catch (e: any) {
    const er = erroDaApi(e, 'Não deu certo')
    toasts.error(er.texto, er.motivos)
  } finally {
    ocupado.value = null
  }
}

function escolherLoja(e: ItemFila, corpo: { store_info_id?: string; integration_id?: string; marca_id?: string }) {
  return acao(`loja:${e.id}`, () => api(`/api/atendimento/email/emails/${encodeURIComponent(e.id)}/loja`, { method: 'POST', body: corpo }), 'E-mail ligado à conta')
}
function vincular(e: ItemFila, pedido: string | undefined) {
  const p = (pedido || '').trim()
  if (!p) return
  return acao(`vinc:${e.id}`, () => api(`/api/atendimento/email/emails/${encodeURIComponent(e.id)}/vincular`, { method: 'POST', body: { pedido: p } }), `E-mail vinculado ao pedido ${p}`)
}
function ignorar(e: ItemFila) {
  if (!confirm('Tirar este e-mail da fila? Ele continua na caixa inteira (e fica registrado quem tirou).')) return
  return acao(`ign:${e.id}`, () => api(`/api/atendimento/email/emails/${encodeURIComponent(e.id)}/ignorar`, { method: 'POST' }), 'Tirado da fila')
}
function reprocessar(e: ItemFila) {
  return acao(`rep:${e.id}`, () => api(`/api/atendimento/email/emails/${encodeURIComponent(e.id)}/reprocessar`, { method: 'POST' }), 'Passou de novo pela ponte')
}
function reprocessarFila() {
  if (!confirm('Passar de novo pela ponte toda a fila "sem conta" (e os com erro)? Use depois de corrigir o cadastro das contas.')) return
  return acao('reprocessar', async () => {
    const r = await api<{ total: number; resolvidos: number }>('/api/atendimento/email/reprocessar', { method: 'POST' })
    toasts.info(`${r?.resolvidos ?? 0} de ${r?.total ?? 0} acharam a conta`)
  }, 'Fila reprocessada')
}
function resolver(v: EnvioARevisar, saiu: boolean) {
  if (!confirm(perguntaResolver(saiu))) return
  return acao(`env:${v.id}`, () => api(`/api/atendimento/email/envios/${encodeURIComponent(v.id)}/resolver`, { method: 'POST', body: { saiu } }), saiu ? 'Marcada: a resposta saiu' : 'Marcada: a resposta não saiu (dá para responder de novo)')
}

const caixasDaSaude = computed<any[]>(() => saude.value?.caixas || [])
const lojasSemCaixa = computed<any[]>(() => saude.value?.lojas_sem_caixa_lida || [])
const verLojasSemCaixa = ref(false)
const lojasSemIntegracao = computed<any[]>(() => saude.value?.lojas_sem_integracao || [])
const verLojasSemIntegracao = ref(false)
const curto = (p: string) => plataformaInfo(p).curto
</script>

<template>
  <div class="space-y-3" data-mail-filas>
    <!-- as caixas que a ponte lê (a saúde) -->
    <div v-if="caixasDaSaude.length || lojasSemCaixa.length || lojasSemIntegracao.length" class="space-y-1 rounded-lg border p-3 text-xs" data-mail-saude>
      <div v-for="c in caixasDaSaude" :key="c.mailbox_id" class="flex flex-wrap items-center gap-x-2 gap-y-0.5">
        <span class="font-medium">{{ c.nome }}</span>
        <span class="text-muted-foreground">{{ c.visibilidade === 'empresa' ? 'da empresa' : 'privada' }}</span>
        <span :class="c.estado === 'online' ? 'text-emerald-700 dark:text-emerald-300' : 'text-amber-800 dark:text-amber-300'">{{ ESTADO_DA_CAIXA[c.estado] || c.estado }}</span>
        <span :class="c.ponte_ligada ? '' : 'text-muted-foreground'">{{ c.ponte_ligada ? `ponte ligada desde ${fmtDataHora(c.ponte_desde)}` : 'ponte desligada (nada vai ao Atendimento)' }}</span>
        <span class="text-muted-foreground">· envio {{ c.envio?.ligado ? (c.envio?.modo === 'teste' ? 'em teste' : 'ligado') : 'desligado' }}</span>
        <span v-if="c.envios_a_conferir" class="text-amber-800 dark:text-amber-300">· {{ c.envios_a_conferir }} a conferir</span>
        <span v-if="c.pastas_sem_revisar" class="text-amber-800 dark:text-amber-300">· {{ c.pastas_sem_revisar }} pasta(s) nova(s)</span>
        <span v-if="c.pastas_sem_categoria" class="text-amber-800 dark:text-amber-300" title="pastas criadas que receberam e-mail na última semana e não têm categoria: o e-mail fica guardado sem ligar (escolha em Pastas e regras)" data-saude-sem-categoria>· {{ c.pastas_sem_categoria }} pasta(s) sem categoria guardando e-mail</span>
      </div>
      <div v-if="lojasSemCaixa.length" class="text-amber-800 dark:text-amber-300">
        {{ lojasSemCaixa.length }} conta(s) com e-mail no cadastro que nenhuma caixa lida recebe.
        <button type="button" class="underline" @click="verLojasSemCaixa = !verLojasSemCaixa">{{ verLojasSemCaixa ? 'esconder' : 'ver' }}</button>
        <ul v-if="verLojasSemCaixa" class="mt-0.5 list-inside list-disc text-muted-foreground">
          <li v-for="l in lojasSemCaixa" :key="l.store_info_id">{{ plataformaInfo(l.plataforma).curto }} {{ l.nome }}<template v-if="l.endereco"> · {{ l.endereco }}</template></li>
        </ul>
      </div>
      <div v-if="lojasSemIntegracao.length" class="text-muted-foreground" data-lojas-sem-integracao>
        {{ lojasSemIntegracao.length }} conta(s) do cadastro sem integração (nem ligada nem com o mesmo nome): o e-mail delas entra na conversa da conta, sem a API. Ligue em Cadastros › Contas.
        <button type="button" class="underline" @click="verLojasSemIntegracao = !verLojasSemIntegracao">{{ verLojasSemIntegracao ? 'esconder' : 'ver' }}</button>
        <ul v-if="verLojasSemIntegracao" class="mt-0.5 list-inside list-disc">
          <li v-for="l in lojasSemIntegracao" :key="l.store_info_id">{{ plataformaInfo(l.plataforma).curto }} {{ l.nome }}<template v-if="l.endereco"> · {{ l.endereco }}</template></li>
        </ul>
      </div>
    </div>

    <div class="flex flex-wrap items-center gap-1 border-b pb-1" role="tablist" aria-label="Filas de e-mail">
      <button
        v-for="f in filasVisiveis"
        :key="f.value"
        type="button"
        role="tab"
        :aria-selected="!pastasAbertas && fila === f.value"
        class="inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs"
        :class="!pastasAbertas && fila === f.value ? 'bg-muted font-medium' : 'text-muted-foreground hover:bg-muted/60'"
        :title="dicaDaFila(f, mexe)"
        :data-fila="f.value"
        @click="verFila(f.value)"
      >
        {{ f.label }}
        <span v-if="notificacoes[f.value]" class="rounded-full bg-background px-1.5 text-[10px] tabular-nums ring-1 ring-border" :title="FILAS_DE_CONVERSA.has(f.value) ? `${notificacoes[f.value]} conversa(s) de e-mail não lida(s)` : `${notificacoes[f.value]} e-mail(s) nesta fila`" :data-notificacao-fila="f.value">{{ notificacoes[f.value] }}</span>
      </button>
      <button
        v-if="le"
        type="button"
        role="tab"
        :aria-selected="pastasAbertas"
        class="inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs"
        :class="pastasAbertas ? 'bg-muted font-medium' : 'text-muted-foreground hover:bg-muted/60'"
        title="As pastas de cada caixa (a categoria de cada pasta criada: o que liga) e as palavras que dizem a plataforma"
        data-fila="pastas"
        @click="pastasAbertas = true"
      >Pastas e regras</button>
      <button v-if="!pastasAbertas" type="button" class="ml-auto inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground" :disabled="carregando || !!ocupado" @click="atualizar">
        <RefreshCw class="size-3.5" :class="{ 'animate-spin': carregando }" /> atualizar
      </button>
    </div>

    <!-- pastas e regras (não é fila) -->
    <AtendimentoMailPastas v-if="pastasAbertas" :is-admin="isAdmin && mexe" />

    <div v-if="!pastasAbertas" class="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
      <span>{{ dicaDaFila(filaInfo, mexe) }}</span>
      <button v-if="FILAS_DE_CONVERSA.has(fila)" type="button" class="ml-auto inline-flex items-center gap-1 rounded border px-3 py-1.5 text-foreground hover:bg-muted disabled:opacity-50" :disabled="!!ocupado || carregando || !conversas.length" title="Marca todas as conversas desta fila que correspondem aos filtros e à busca, incluindo as próximas páginas." data-marcar-todos-email-lidos @click="marcarTodosComoLidos">
        <Loader2 v-if="ocupado === 'lidos:todos'" class="size-3.5 animate-spin" /><MailCheck v-else class="size-3.5" />{{ ocupado === 'lidos:todos' ? 'Marcando…' : 'Marcar todos como lidos' }}
      </button>
      <button v-if="acoes.reprocessarFila" type="button" class="ml-auto inline-flex items-center gap-1 rounded border px-2 py-0.5 text-foreground hover:bg-muted" :disabled="!!ocupado" title="depois de corrigir o cadastro (Cadastros › Contas), passa a fila de novo pela ponte" @click="reprocessarFila">
        <RotateCcw class="size-3.5" /> reprocessar a fila
      </button>
    </div>

    <div v-if="erro && !pastasAbertas" class="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-700 dark:text-red-300">{{ erro }}</div>

    <div v-if="exclui && !pastasAbertas && fila !== 'revisar_envio'" class="flex flex-wrap items-center gap-2 rounded-md border bg-muted/30 px-3 py-2 text-xs" role="group" aria-label="Seleção de e-mails" data-selecao-email>
      <button type="button" class="inline-flex items-center gap-1 rounded border bg-background px-3 py-1.5 hover:bg-muted disabled:opacity-50" :disabled="!!ocupado || carregando" @click="selecionarTodos" data-selecionar-todos-emails><Loader2 v-if="ocupado === 'selecionar:todos'" class="size-3.5 animate-spin" />{{ ocupado === 'selecionar:todos' ? 'Selecionando…' : 'Selecionar todos' }}</button>
      <span aria-live="polite">{{ quantidadeSelecionada }} selecionado(s){{ todosSelecionados ? ' · todas as páginas desta fila e filtros' : '' }}</span>
      <button v-if="quantidadeSelecionada" type="button" class="underline disabled:opacity-50" :disabled="!!ocupado" @click="limparSelecao">Limpar seleção</button>
      <button type="button" class="ml-auto inline-flex items-center gap-1 rounded border border-destructive/40 px-3 py-1.5 text-destructive hover:bg-destructive/10 disabled:opacity-50" :disabled="!quantidadeSelecionada || !!ocupado || carregando" @click="excluirSelecionados" data-excluir-selecionados-emails><Loader2 v-if="ocupado === 'excluir:lote'" class="size-3.5 animate-spin" /><Trash2 v-else class="size-3.5" />{{ ocupado === 'excluir:lote' ? `Excluindo… ${progressoExclusao}/${totalExclusao}` : 'Excluir selecionados' }}</button>
    </div>

    <div v-if="!pastasAbertas && fila !== 'revisar_envio'" class="space-y-1">
      <div class="flex flex-wrap items-center gap-1 text-[11px]" role="group" aria-label="tipo de e-mail" data-chips-tipo-email>
        <button type="button" class="rounded-full border px-2 py-0.5" :class="!tipoEmail ? 'border-primary bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-muted'" :aria-pressed="!tipoEmail" data-tipo-email="" @click="escolherTipoEmail('')">Todos</button>
        <button v-for="t in TIPOS_EMAIL" :key="t.value" type="button" class="rounded-full border px-2 py-0.5" :class="tipoEmail === t.value ? 'border-primary bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-muted'" :aria-pressed="tipoEmail === t.value" :data-tipo-email="t.value" @click="escolherTipoEmail(t.value)">
          {{ t.label }}<span v-if="fila === 'todas' && !fechadas && naoLidas?.por_tipo_email[t.value]" class="ml-1 tabular-nums" :title="`${naoLidas.por_tipo_email[t.value]} conversa(s) de e-mail não lida(s)`">{{ naoLidas.por_tipo_email[t.value] }}</span>
        </button>
      </div>
      <p class="text-[11px] text-muted-foreground">Nas pastas criadas, o tipo vem da categoria da pasta (Pastas e regras); a Entrada segue como hoje, pelo conteúdo. Os avisos de pastas em “só contar” continuam na Central de e-mail.</p>
    </div>

    <!-- as pastas informativas (21/10/2026): um item por pasta, uma linha por e-mail -->
    <template v-if="informativosAbertos">
      <AtendimentoMailInformativos :sinal="sinalInformativos" :so-ve="!mexe" />
      <p class="text-[11px] text-muted-foreground" data-informativos-abaixo>Abaixo, “{{ filaInfo.label }}” com o tipo Informativo: os e-mails da Entrada (que liga como hoje) e os de antes da categoria por pasta.</p>
    </template>

    <!-- revisar envio -->
    <template v-if="pastasAbertas" />
    <template v-else-if="fila === 'revisar_envio'">
      <div v-if="carregando && !envios.length" class="flex justify-center py-8"><Loader2 class="size-5 animate-spin" /></div>
      <div v-else-if="!envios.length" class="py-8 text-center text-xs text-muted-foreground">Nenhuma resposta esperando conferência.</div>
      <ul v-else class="space-y-2">
        <li v-for="v in envios" :key="v.id" class="space-y-1 rounded-lg border border-amber-500/40 p-2.5 text-xs" :data-envio="v.id">
          <div class="font-medium">{{ v.lease_vencido ? `O Mac pegou esta resposta e sumiu (há mais de 15 min): pode ter saído — ${mexe ? 'confira nos Enviados do Tuta e marque' : 'quem administra confere nos Enviados do Tuta'}.` : `Pode ter saído — ${mexe ? 'confira nos Enviados do Tuta e marque' : 'quem administra confere nos Enviados do Tuta'}.` }}</div>
          <div class="break-all">{{ v.de || '?' }} → {{ v.para || '?' }}</div>
          <div class="text-muted-foreground">{{ fmtDataHora(v.criado_em) }}<template v-if="v.codigo"> · {{ v.codigo }}</template></div>
          <div class="flex flex-wrap items-center gap-1.5 pt-0.5">
            <button v-if="v.conversa_id" type="button" class="rounded border px-2 py-0.5 hover:bg-muted" @click="emit('abrirConversa', v.conversa_id)">abrir a conversa</button>
            <button v-if="mexe" type="button" class="rounded border px-2 py-0.5 text-emerald-700 hover:bg-emerald-500/10 disabled:opacity-50 dark:text-emerald-300" :disabled="!!ocupado" data-resolver-saiu @click="resolver(v, true)">Saiu</button>
            <button v-if="mexe" type="button" class="rounded border px-2 py-0.5 text-red-700 hover:bg-red-500/10 disabled:opacity-50 dark:text-red-300" :disabled="!!ocupado" data-resolver-nao-saiu @click="resolver(v, false)">Não saiu</button>
            <Loader2 v-if="ocupado === `env:${v.id}`" class="size-3.5 animate-spin" />
          </div>
        </li>
      </ul>
    </template>

    <!-- as filas de CONVERSA de e-mail (13/10/2026): os chamados dos sites, o que falta responder e todas -->
    <template v-else-if="FILAS_DE_CONVERSA.has(fila)">
      <form class="flex items-center gap-1.5 text-xs" role="search" data-busca-conversa-email @submit.prevent="buscar">
        <input v-model="buscaTexto" type="search" class="h-7 w-64 max-w-full rounded border bg-background px-1.5" placeholder="buscar: nome, pedido ou protocolo" aria-label="buscar nas conversas de e-mail" />
        <button type="submit" class="rounded border px-2 py-0.5 hover:bg-muted disabled:opacity-50" :disabled="carregando">buscar</button>
        <button v-if="busca" type="button" class="text-muted-foreground underline" @click="buscaTexto = ''; buscar()">limpar</button>
      </form>
      <div v-if="fila === 'chamados'" class="flex flex-wrap items-center gap-1 text-[11px]" role="group" aria-label="tipo do chamado" data-chips-chamado>
        <button
          type="button"
          class="rounded-full border px-2 py-0.5 transition-colors"
          :class="!tipoChamado ? 'border-primary bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-muted'"
          :aria-pressed="!tipoChamado"
          title="todos os chamados abertos dos sites"
          data-tipo-chamado=""
          @click="escolherTipo('')"
        >Todos</button>
        <button
          v-for="t in TIPOS_CHAMADO"
          :key="t.value"
          type="button"
          class="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 transition-colors"
          :class="tipoChamado === t.value ? 'border-teal-600 bg-teal-500/15 text-teal-800 dark:text-teal-300' : 'text-muted-foreground hover:bg-muted'"
          :aria-pressed="tipoChamado === t.value"
          :title="contagensConversa ? `${t.hint} — ${contagensConversa.chamados_por_tipo?.[t.value] ?? 0} aberto(s), ${naoLidas?.chamados_por_tipo[t.value] || 0} não lido(s)` : t.hint"
          :data-tipo-chamado="t.value"
          @click="escolherTipo(t.value)"
        >
          {{ t.label }}
          <span
            v-if="naoLidas?.chamados_por_tipo[t.value]"
            class="min-w-[16px] rounded-full bg-teal-600 px-1 text-center text-[10px] font-semibold tabular-nums text-white"
            :title="`${naoLidas.chamados_por_tipo[t.value]} chamado(s) não lido(s)`"
            :data-notificacao-chamado="t.value"
          >{{ naoLidas.chamados_por_tipo[t.value] }}</span>
        </button>
      </div>
      <div v-if="fila === 'todas'" class="flex flex-wrap items-center gap-1 text-[11px]" role="group" aria-label="abertas ou fechadas" data-chips-situacao>
        <button
          v-for="op in [{ v: false, label: 'Abertas', dica: 'as conversas de e-mail abertas (respondidas ou não)' }, { v: true, label: 'Fechadas', dica: 'as conversas de e-mail fechadas (resolvidas)' }]"
          :key="op.label"
          type="button"
          class="rounded-full border px-2 py-0.5 transition-colors"
          :class="fechadas === op.v ? 'border-primary bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-muted'"
          :aria-pressed="fechadas === op.v"
          :title="op.dica"
          :data-situacao="op.v ? 'fechadas' : 'abertas'"
          @click="verFechadas(op.v)"
        >{{ op.label }}</button>
      </div>
      <div v-if="carregando && !conversas.length" class="flex justify-center py-8"><Loader2 class="size-5 animate-spin" /></div>
      <div v-else-if="!conversas.length" class="py-8 text-center text-xs text-muted-foreground">
        {{ vazioDaConversa(fila, busca, fechadas, !mexe && le) }}
        <!-- a busca em "Todas as conversas" não achou nas abertas (ou nas fechadas): a outra metade é 1 clique -->
        <button v-if="fila === 'todas' && busca" type="button" class="ml-1 underline hover:text-foreground" data-buscar-na-outra @click="verFechadas(!fechadas)">procurar nas {{ fechadas ? 'abertas' : 'fechadas' }}</button>
      </div>
      <ul v-else class="space-y-2">
        <li v-for="c in conversas" :key="c.id" class="space-y-1 rounded-lg border p-2.5 text-xs" :data-conversa-email="c.id">
          <div class="flex flex-wrap items-center gap-1.5">
            <input v-if="exclui" type="checkbox" class="size-4 accent-primary" :checked="!!selecionados[c.id]" :disabled="!!ocupado || carregando || !c.email_visto_ate" :aria-label="`Selecionar conversa de ${c.comprador_nome || 'Cliente'}`" @change="selecionarItem(c)" data-selecionar-conversa-email />
            <span v-if="rotuloTipoEmail(c.email?.tipo_email)" class="rounded bg-muted px-1.5 py-px text-[11px] text-muted-foreground" :title="dicaTipoEmail(c.email?.tipo_email_inferido)" data-conversa-tipo-email>{{ rotuloTipoEmail(c.email?.tipo_email) }}</span>
            <span v-if="c.email?.caso_id" class="rounded bg-teal-500/15 px-1.5 py-px text-[11px] text-teal-800 dark:text-teal-300" data-conversa-caso-email>Chamado {{ c.email.caso_id }}</span>
            <span v-if="c.email?.protocolo && !c.email?.caso_id" class="rounded bg-teal-500/15 px-1.5 py-px text-[11px] text-teal-800 dark:text-teal-300">{{ c.email.protocolo }}</span>
            <span v-if="c.email?.tipo_rotulo" class="rounded bg-muted px-1.5 py-px text-[11px] text-muted-foreground">{{ c.email.tipo_rotulo }}</span>
            <span class="text-muted-foreground">{{ [plataformaInfo(c.plataforma).curto, lojaDaConversa(c)].filter(Boolean).join(' ') }}</span>
            <span v-if="prazoDe(c)" class="rounded px-1.5 py-px text-[11px]" :class="prazoDe(c)!.cls" :title="prazoDe(c)!.titulo">{{ prazoDe(c)!.texto }}</span>
            <span v-else-if="c.aguardando_resposta" class="rounded bg-red-500/15 px-1.5 py-px text-[11px] text-red-700 dark:text-red-300">falta responder</span>
            <span class="ml-auto text-muted-foreground">{{ fmtDataHora(c.ultima_mensagem_em) }}</span>
          </div>
          <div class="break-words font-medium">{{ c.comprador_nome || (c.pedido_marketplace ? `Pedido ${c.pedido_marketplace}` : 'Cliente') }}</div>
          <div v-if="c.ultima_mensagem_resumo" class="line-clamp-2 break-words text-muted-foreground">{{ c.ultima_mensagem_resumo }}</div>
          <div class="flex flex-wrap items-center gap-2 pt-1">
            <button type="button" class="underline" data-abrir-conversa-email @click="emit('abrirConversa', c.id)">abrir a conversa</button>
            <span v-if="c.email_lido === true" class="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-300" title="Lido no DaVinci" data-email-lido><Check class="size-3.5" />Lido</span>
            <button v-else type="button" class="inline-flex items-center gap-1 rounded border px-2 py-1 hover:bg-muted disabled:opacity-50" :disabled="!!ocupado || carregando" title="Marca a leitura no DaVinci; o chamado continua aberto e a resposta pendente permanece." data-marcar-email-lido @click="marcarComoLido(c)">
              <Loader2 v-if="ocupado === `lido:${c.id}`" class="size-3.5 animate-spin" /><MailCheck v-else class="size-3.5" />{{ ocupado === `lido:${c.id}` ? 'Marcando…' : 'Marcar como lido' }}
            </button>
            <span v-if="c.email?.alias" class="ml-auto break-all text-muted-foreground">para {{ c.email.alias }}</span>
            <button v-if="exclui" type="button" class="inline-flex items-center gap-1 rounded border px-2 py-1 text-destructive hover:bg-destructive/10 disabled:opacity-50" :disabled="!!ocupado || carregando" data-excluir-conversa-email @click="excluirConversa(c)"><Loader2 v-if="ocupado === `excluir:${c.id}`" class="size-3.5 animate-spin" /><Trash2 v-else class="size-3.5" />Excluir</button>
          </div>
        </li>
      </ul>
      <div v-if="proximo" class="flex justify-center">
        <button type="button" class="rounded border px-3 py-1 text-xs hover:bg-muted disabled:opacity-50" :disabled="carregando" @click="carregar(true)">carregar mais</button>
      </div>
    </template>

    <!-- as filas de e-mail -->
    <template v-else>
      <div v-if="carregando && !itens.length" class="flex justify-center py-8"><Loader2 class="size-5 animate-spin" /></div>
      <div v-else-if="!itens.length" class="py-8 text-center text-xs text-muted-foreground">Nada nesta fila.</div>
      <ul v-else class="space-y-2">
        <li v-for="e in itens" :key="e.id" class="space-y-1 rounded-lg border p-2.5 text-xs" :data-email-fila="e.id">
          <div class="flex flex-wrap items-center gap-1.5">
            <input v-if="exclui" type="checkbox" class="size-4 accent-primary" :checked="!!selecionados[e.id]" :disabled="!!ocupado || carregando" :aria-label="`Selecionar e-mail ${e.assunto || 'sem assunto'}`" @change="selecionarItem(e)" data-selecionar-email-fila />
            <span v-if="rotuloTipoEmail(e.tipo_email)" class="rounded bg-muted px-1.5 py-px text-[11px] text-muted-foreground" :title="dicaTipoEmail(e.tipo_email_inferido, e.tipo_pela_pasta, e.pasta)" data-fila-tipo-email>{{ rotuloTipoEmail(e.tipo_email) }}</span>
            <span v-if="e.caso_id" class="rounded bg-teal-500/15 px-1.5 py-px text-[11px] text-teal-800 dark:text-teal-300">Chamado {{ e.caso_id }}</span>
            <span class="rounded px-1.5 py-px text-[11px]" :class="e.destaque ? 'bg-red-500/15 text-red-700 dark:text-red-300' : 'bg-muted text-muted-foreground'">{{ e.pasta || 'sem pasta' }}</span>
            <span class="text-muted-foreground">{{ fmtDataHora(e.recebido_em) }}</span>
            <span v-if="e.loja" class="text-muted-foreground">· {{ plataformaInfo(e.plataforma).curto }} {{ e.loja }}</span>
            <span v-if="e.protocolo && !e.caso_id" class="rounded bg-teal-500/15 px-1.5 py-px text-[11px] text-teal-800 dark:text-teal-300">{{ e.protocolo }}</span>
            <ShieldAlert v-if="e.suspeito" class="size-3.5 text-red-600" aria-label="remetente pode ser falso" />
            <a v-if="mexe && e.abrir_no_tuta" :href="e.abrir_no_tuta" target="_blank" rel="noopener noreferrer" class="ml-auto inline-flex items-center gap-0.5 underline" title="abre no Tuta (lá fica lido)"><ExternalLink class="size-3" />Abrir no Tuta</a>
          </div>
          <div class="break-words font-medium">{{ e.assunto || '(sem assunto)' }}</div>
          <div class="break-all text-muted-foreground">De {{ e.de || '—' }} · para {{ destinoDaLoja(e.alias, e.loja) }}</div>
          <div v-if="e.motivo_texto" class="flex items-start gap-1 text-amber-800 dark:text-amber-300"><MailWarning class="mt-px size-3.5 shrink-0" />{{ e.motivo_texto }}</div>
          <div v-for="a in e.alertas" :key="a.codigo" class="flex items-start gap-1 text-amber-800 dark:text-amber-300"><TriangleAlert class="mt-px size-3 shrink-0" />{{ a.texto }}</div>
          <div v-if="e.suspeito && e.suspeito_motivos?.length" class="text-red-700 dark:text-red-300">Pode ser golpe: {{ e.suspeito_motivos.join('; ') }}.</div>

          <!-- sem loja: escolher a loja -->
          <div v-if="acoes.escolherLoja" class="flex flex-wrap items-center gap-1.5 pt-1">
            <button
              v-for="s in sugestoesUteis(e)"
              :key="s.store_info_id || s.marca_id || ''"
              type="button"
              class="rounded border px-2 py-0.5 hover:bg-muted disabled:opacity-50"
              :class="s.sugestao ? 'border-dashed' : ''"
              :title="s.marca_id ? 'o domínio está em mais de uma marca: confirme a marca' : s.sugestao ? 'sugestão pelo remetente — confirme que é esta' : 'a conta do endereço que recebeu'"
              :disabled="!!ocupado"
              data-sugestao-loja
              @click="escolherLoja(e, corpoDaSugestao(s))"
            >{{ rotuloDaSugestao(s, curto) }}</button>
            <select v-model="lojaEscolhida[e.id]" class="h-7 rounded border bg-background px-1.5" aria-label="escolher outra conta">
              <option value="">outra conta…</option>
              <option v-for="l in lojasParaEscolher(lojas, e.plataforma)" :key="l.integration_id || ''" :value="l.integration_id || ''">{{ plataformaInfo(l.plataforma).curto }} · {{ l.conta }}</option>
            </select>
            <button type="button" class="rounded border px-2 py-0.5 hover:bg-muted disabled:opacity-50" :disabled="!lojaEscolhida[e.id] || !!ocupado" @click="escolherLoja(e, { integration_id: lojaEscolhida[e.id] })">ligar</button>
          </div>

          <!-- sem vínculo: vincular ao pedido -->
          <div v-if="acoes.vincular && e.conversa_id" class="flex flex-wrap items-center gap-1.5 pt-1">
            <button
              v-for="p in pedidosQueExistem(e)"
              :key="p"
              type="button"
              class="rounded border px-2 py-0.5 hover:bg-muted disabled:opacity-50"
              title="o pedido citado no e-mail, que existe nesta conta"
              :disabled="!!ocupado"
              @click="vincular(e, p)"
            >pedido {{ p }}</button>
            <input v-model="pedidoDigitado[e.id]" class="h-7 w-48 rounded border bg-background px-1.5" placeholder="nº do pedido na plataforma" aria-label="número do pedido" />
            <button type="button" class="rounded border px-2 py-0.5 hover:bg-muted disabled:opacity-50" :disabled="!pedidoDigitado[e.id] || !!ocupado" @click="vincular(e, pedidoDigitado[e.id])">vincular ao pedido</button>
          </div>

          <div class="flex flex-wrap items-center gap-2 pt-1">
            <button type="button" class="inline-flex items-center gap-0.5 underline" :aria-expanded="aberto === e.id" @click="abrir(e)">
              <component :is="aberto === e.id ? ChevronUp : ChevronDown" class="size-3" />{{ aberto === e.id ? 'fechar o e-mail' : 'ver o e-mail' }}
            </button>
            <button v-if="e.conversa_id" type="button" class="underline" @click="emit('abrirConversa', e.conversa_id)">abrir a conversa</button>
            <button v-if="exclui" type="button" class="inline-flex items-center gap-1 rounded border px-2 py-1 text-destructive hover:bg-destructive/10 disabled:opacity-50" :disabled="!!ocupado" data-excluir-email-fila @click="excluirEmail(e)"><Trash2 class="size-3.5" />Excluir</button>
            <button v-if="acoes.reprocessar" type="button" class="underline disabled:opacity-50" :disabled="!!ocupado" title="de novo pela ponte (depois de corrigir o cadastro)" @click="reprocessar(e)">reprocessar</button>
            <button v-if="acoes.ignorar" type="button" class="ml-auto text-muted-foreground underline disabled:opacity-50" :disabled="!!ocupado" @click="ignorar(e)">{{ fila === 'sem_loja' ? 'não é de conta nenhuma' : 'tirar da fila' }}</button>
          </div>

          <div v-if="aberto === e.id" class="space-y-1.5 rounded-md border bg-background p-2" data-email-fila-aberto>
            <div v-if="!detalhe" class="flex justify-center py-3"><Loader2 class="size-4 animate-spin" /></div>
            <template v-else>
              <div class="break-all text-[11px]"><span class="text-muted-foreground">De</span> {{ remetenteLegivel(detalhe) }}</div>
              <div v-if="detalhe.reply_to?.length" class="text-amber-800 dark:text-amber-300">Pede a resposta para outro endereço: {{ detalhe.reply_to.join(', ') }}</div>
              <div v-for="(p, i) in avisosDeProtecao(detalhe)" :key="i" class="text-[11px] text-muted-foreground">{{ p }}</div>
              <pre class="max-h-[320px] overflow-y-auto whitespace-pre-wrap break-words font-sans text-xs leading-relaxed">{{ detalhe.texto || '(e-mail sem texto)' }}</pre>
              <div v-if="detalhe.anexos?.length" class="space-y-0.5">
                <a v-for="an in detalhe.anexos" :key="an.id" :href="url(urlDoAnexo(an.id))" class="flex max-w-full items-center gap-1 underline" rel="noopener noreferrer">
                  <Download class="size-3 shrink-0" aria-hidden="true" /><span class="truncate">{{ an.filename || 'anexo' }}</span><span class="shrink-0 text-muted-foreground">{{ tamanhoLegivel(an.tamanho) }}</span>
                </a>
              </div>
            </template>
          </div>
        </li>
      </ul>
      <div v-if="proximo" class="flex justify-center">
        <button type="button" class="rounded border px-3 py-1 text-xs hover:bg-muted disabled:opacity-50" :disabled="carregando" @click="carregar(true)">carregar mais</button>
      </div>
    </template>
  </div>
</template>
