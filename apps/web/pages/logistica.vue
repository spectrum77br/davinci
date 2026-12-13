<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { Plus, RefreshCw, X, Search, Send, ImagePlus, ChevronLeft, ChevronRight, Copy, NotebookPen, ArrowLeftRight, MessageCircle, Megaphone, MapPin, Mail, Ban, ExternalLink, Download, Truck, PackageX } from 'lucide-vue-next'
import { isoToday } from '~/lib/date'
import { avisoCepDivergente, consultarUmTracken as consultarTrackenDe, tituloCepDivergente, type TrackenAlvo, type TrackenResultado } from '~/lib/tracken'
import { AVISO_CONFIGURACAO_ANTIGA_DA_REGRA, CHAVE_MENSAGEM_REGRA, linkDaRegra, quemRecebeDaRegra, textoVaiPara, type QuemRecebeRegras } from '~/lib/enviosThreema'
import type { FlexPedidoSemPeca } from '~/components/LogisticaFlexPedidosSemPeca.vue'
import { numeroLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { usePlataformas } from '~/composables/usePlataformas'

definePageMeta({
  middleware: ['permission'],
  // 17/11/2026 (Novos procedimentos 7): Notas fiscais saiu do menu e virou a
  // aba "Notas fiscais" daqui (?tab=notas; /notas-fiscais redireciona). Quem
  // só tem a permissão de Notas fiscais continua chegando nelas: vê a
  // Logística só com essa aba, sem carregar nada das outras (a API recusaria).
  permissionAny: [
    { resource: 'logistica', action: 'view' },
    { resource: 'notas_fiscais', action: 'view' },
  ],
})

const { api } = useApi()
// Quem vê o quê na barra de abas: as abas de marketplace e a Status são da
// Logística; a aba Notas fiscais, da permissão Notas fiscais (a de antes).
const podeLogistica = useCan('logistica', 'view')
const podeNotas = useCan('notas_fiscais', 'view')
const canEdit = useCan('logistica', 'edit')
const isAdmin = useIsAdmin()
const toasts = useToasts()

// Botão "Mostrar tudo": ligado = inclui também os pedidos que o painel
// normalmente esconde (resolvidos/desconsiderados). Só muda a exibição.
const mostrarTudo = ref(false)
// Modal do botão INFORMAR (admin-only) — relatório via Threema.
const informarOpen = ref(false)
// Aba Amazon: Informar (lista de Envio próprio em trânsito + quem recebe os
// avisos do robô) e Mensagens ao cliente (textos dos e-mails ao comprador).
const informarAmazonOpen = ref(false)
const mensagensClienteOpen = ref(false)
// "Igual ao Margem": admins + o gerente veem quem recebe e usam o "Enviar
// agora" do Informar da aba Amazon. Escolher quem recebe (o relatório e os
// avisos do robô) é só de admin, em Cadastros › Envios Threema (tarefa 16).
// A mesma lista libera as Mensagens ao cliente (e-mails ao comprador, não é
// Threema). Espelha _EMAILS_EXTRAS['logistica_amazon'] no backend
// (routers/informar.py, que só libera ler e enviar) — mudou lá, muda aqui.
const _auth = useAuthStore()
const INFORMAR_AMAZON_USERS = ['sa.geral@tutamail.com']
const canInformarAmazon = computed(() => {
  const email = _auth.user?.email?.toLowerCase()
  return isAdmin.value || (!!email && INFORMAR_AMAZON_USERS.includes(email))
})

// Abas por marketplace + a aba Status (playbook único, compartilhado). A chave
// (Status Plataforma) é a mesma pra todas — só o ML enriquece a assinatura hoje.
// "Flex" (02/10/2026) não é um marketplace: é uma VISÃO A MAIS que junta os
// pedidos Flex do ML (Envios Flex) e da Shopee (Entrega Direta) — eles
// continuam nas abas ML/Shopee com o selo "Flex" (backend: ?envio=flex).
// M-766 (11/12/2026): só as 5 plataformas que a Logística lê ganham aba (Magalu,
// Shein, Site ou uma nova do cadastro, não), com o Nome e a ordem do cadastro
// (Cadastros › Contas › Plataforma). A chave da aba e o ?plataforma= continuam o
// código. 26/11/2026: da Temu, só a Barbosa (a única com a Open API ligada) entra.
const LOGISTICA_PLATAFORMAS = ['ml', 'shopee', 'amazon', 'tiktok', 'temu'] as const
type PlataformaLogistica = (typeof LOGISTICA_PLATAFORMAS)[number]
type PlataformaTab = PlataformaLogistica | 'flex'
// O texto que a Logística GRAVA em `logistica.plataforma` (caso e regra) — não muda
// (M-766/M-767): o Nome do cadastro é só o que aparece.
const ROTULO_GRAVADO: Record<PlataformaLogistica, string> = {
  ml: 'Mercado Livre', shopee: 'Shopee', amazon: 'Amazon', tiktok: 'TikTok', temu: 'Temu',
}
const ROTULO_GRAVADO_FLEX: Partial<Record<PlataformaLogistica, string>> = {
  ml: 'Mercado Livre Flex', shopee: 'Shopee Flex',
}
const _plataformas = usePlataformas()
const PLATAFORMA_TABS = computed<Array<{ key: PlataformaTab; label: string }>>(() => [
  ...LOGISTICA_PLATAFORMAS.map((key, i) => ({ key, label: _plataformas.nome(key, ROTULO_GRAVADO[key]), i }))
    .sort((a, b) => _plataformas.ordem(a.key) - _plataformas.ordem(b.key) || a.i - b.i)
    .map(({ key, label }) => ({ key, label })),
  { key: 'flex', label: 'Flex' },
])
// Os apelidos com que cada uma aparece gravada (os mesmos de isMl/isShopee/
// isTiktok/isAmazon/isTemu e de logistica_rules.APELIDOS_POR_CODIGO). Não mudam.
const APELIDOS_LOGISTICA: Record<PlataformaLogistica, string[]> = {
  ml: ['mercado livre', 'mercadolivre', 'ml'],
  shopee: ['shopee'],
  amazon: ['amazon'],
  tiktok: ['tiktok', 'tik tok', 'tiktok shop'],
  temu: ['temu'],
}
function textoPlataforma(v: string | null | undefined): string {
  return (v || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().split(/\s+/).filter(Boolean).join(' ')
}
// O código (ml, shopee, amazon, tiktok, temu, outro do cadastro) do texto gravado,
// ou null. Reconhece o código, os apelidos e o Nome do cadastro, sem diferenciar
// maiúscula, acento ou espaço sobrando (espelho de logistica_rules.codigo_da_plataforma).
function codigoDaPlataforma(texto: string | null | undefined): string | null {
  const t = textoPlataforma(texto)
  if (!t) return null
  const cadastro = _plataformas.lista()
  // hasOwnProperty, não `in` (que acha 'constructor' no protótipo) nem Object.hasOwn (Safari < 15.4)
  if (Object.prototype.hasOwnProperty.call(APELIDOS_LOGISTICA, t) || cadastro.some((p) => p.codigo === t)) return t
  for (const k of LOGISTICA_PLATAFORMAS) if (APELIDOS_LOGISTICA[k].includes(t)) return k
  return cadastro.find((p) => textoPlataforma(p.nome) === t)?.codigo ?? null
}
// O que aparece no lugar do texto gravado (Excel e cartão do caso): o Nome do
// cadastro quando o texto é reconhecido; senão, o texto como está.
function plataformaExibida(texto: string | null | undefined): string {
  const codigo = codigoDaPlataforma(texto)
  return codigo ? _plataformas.nome(codigo, texto || '') : texto || ''
}
// Quem vê o Flex: admin + cairo SA e churchill (05/11 e 11/11/2026; antes a lista `flex_usuarios` do .env).
// /api/flex/acesso responde 200 só para eles; para os outros a aba Flex não
// aparece e o selo/aviso "Flex" some dos pedidos (a API da Logística também já
// manda a linha sem o tipo de envio).
const podeVerFlex = ref(false)
// De onde o motoboy do Flex sai (aba Flex › Local de saída — editável por
// admin; São Bernardo do Campo / .sp de fábrica): os textos seguem o local.
const flexLocal = ref<{ cidade: string; lote: string }>({ cidade: 'São Bernardo do Campo', lote: 'sp' })
const ABAS_VISIVEIS = computed(() => PLATAFORMA_TABS.value.filter((t) => t.key !== 'flex' || podeVerFlex.value))
// O servidor desenha com a lista de reserva e a do cadastro pode chegar antes da hidratação, que
// acerta o texto mas não a classe (aba marcada no lugar errado depois de reordenar o cadastro).
// Depois de montar, as abas de plataforma são redesenhadas: a :key muda (como na Conciliação, M-764).
const montado = ref(false)
onMounted(() => { montado.value = true })
async function verificarFlex(): Promise<boolean> {
  try {
    const acesso = await api<{ cidade?: string; lote?: string }>('/api/flex/acesso')
    if (acesso?.cidade) flexLocal.value = { cidade: acesso.cidade, lote: acesso.lote || 'sp' }
    podeVerFlex.value = true
  } catch {
    podeVerFlex.value = false
  }
  return podeVerFlex.value
}
// A aba Flex mudou algo (aprovou, acertou estoque, trocou o local de saída):
// relê o resumo e o local — os textos da Logística seguem o local novo.
async function aoMudarFlex() {
  await Promise.all([carregarResumoFlex(), verificarFlex()])
}
// 'notas' = aba Notas fiscais (components/NotasFiscaisPainel, 17/11/2026).
const tab = ref<PlataformaTab | 'status' | 'notas'>(podeLogistica.value ? 'ml' : 'notas')

// Aba Amazon: "Delivery by Amazon" (DBA) e "Envio próprio" numa tabela só
// (Vinicius, 13/11/2026 — antes eram duas sub-abas, como no Seller Central).
// A coluna Envio, logo depois da Data, diz de quem é a entrega, e o filtro
// Envio mostra um lado só. O canal vem do backend (`amazon_canal`:
// dba/proprio/fba; FBA conta como DBA — a Amazon entrega). Sem sinal nenhum é
// DBA, o normal da operação (Vinicius 15/09); Envio próprio é sempre
// identificado de forma positiva (MFN sem EasyShip ou serviço dos Correios no Bling).
type AmazonSub = 'dba' | 'proprio'
const amazonEnvioFilter = ref<'' | AmazonSub>('')
function amazonSubDe(c: { amazon_canal?: string | null }): AmazonSub {
  return c.amazon_canal === 'proprio' ? 'proprio' : 'dba'
}
const AMAZON_ENVIO_LABEL: Record<AmazonSub, string> = { dba: 'DBA', proprio: 'Envio próprio' }
const AMAZON_ENVIO_TITLE: Record<AmazonSub, string> = {
  dba: 'Delivery by Amazon: a Amazon coleta e entrega',
  proprio: 'Envio próprio: postamos nos Correios e respondemos pela entrega',
}
// Prazo da Amazon e previsão dos Correios só valem no Envio próprio: o prazo
// vem preenchido no DBA também, mas lá quem entrega (e responde) é a Amazon.
function ehEnvioProprio(c: Logistica): boolean {
  return isAmazon(c) && c.amazon_canal === 'proprio'
}

// Aba Flex: duas sub-abas, no mesmo padrão da Amazon. "Pedidos Flex" é a
// lista de sempre (mesmas colunas, filtros e ações); "Anúncios Flex" é a tela
// do Flex por anúncio (components/LogisticaFlexAnuncios: modo, aprovação,
// sincronizar, emergência). Os pedidos Flex sem peça ficam em Pedidos Flex
// (LogisticaFlexPedidosSemPeca, 16/11/2026).
type FlexSub = 'pedidos' | 'anuncios'
const flexSub = ref<FlexSub>('pedidos')
const flexAnuncios = computed(() => tab.value === 'flex' && flexSub.value === 'anuncios')

type MeliStatus = Record<string, string>

// Uma linha do balãozinho da coluna "Status Plataforma".
// `em` = ISO-8601 UTC; `fonte` = plataforma (data oficial do canal) | aprox
// (melhor estimativa que o canal deu) | davinci (quando o sistema viu mudar).
type StatusDetalhe = {
  campo: string
  rotulo: string
  valor: string
  em: string | null
  fonte: string | null
}

type Logistica = {
  id: string
  data: string | null
  pedido_bling: string | null
  pedido_marketplace: string | null
  plataforma: string | null
  conta: string | null
  // Itens do pedido (nome + SKU) vindos do espelho do Bling — coluna "Produto".
  produtos?: Array<{ sku: string | null; nome: string | null; quantidade: number | null }>
  meli_status: MeliStatus
  status_plataforma: string
  // Assinatura aberta campo a campo + desde quando cada um está assim (backend).
  status_detalhe?: StatusDetalhe[]
  rastreio: string | null
  localizacao: string | null
  // Quando os CORREIOS se moveram (17track). Vazio = a localização exibida
  // ainda é o proxy do marketplace, não o rastreio físico.
  localizacao_at?: string | null
  // Quando PERGUNTAMOS os Correios (mesmo sem evento novo) — é isto que
  // prova que o robô está vivo enquanto o pacote está parado.
  rastreio_lido_em?: string | null
  status_lido_em?: string | null
  divergencia: string | null
  status_bling: string | null
  chamado: string | null
  // Abertura automática do chamado pelo motor (a cada 5 min): última tentativa
  // e motivo da recusa do ML (vazio = nunca tentou / abriu). Só leitura.
  chamado_auto_at: string | null
  chamado_auto_erro: string | null
  // Ticket do pedido na aba Chamados (o aberto mais recente; senão o encerrado
  // mais recente). Responde "já abriram chamado?" enquanto a linha não tem
  // protocolo — na Amazon o SAFE-T é aberto na mão e não tem API. Só leitura.
  chamado_aba: {
    id: string
    chamado: string | null
    canal: string
    origem: string
    resolvido: boolean
    data: string | null
    created_at: string
  } | null
  // ---- Amazon (projeto de 15/09/2026) ----
  amazon_canal?: 'dba' | 'proprio' | 'fba' | null
  amazon_canal_label?: string
  servico_envio?: string | null
  // ---- Flex (02/10/2026) ----
  // Tipo de envio cru da plataforma (ML `self_service`; Shopee "90022 · Shopee
  // Entrega Direta") e se é Flex. null = ainda não lido. Selo "Flex".
  envio_tipo?: string | null
  envio_flex?: boolean | null
  // M-373: a cidade e a tag de onde o pedido sai (só com a tag por conta valendo).
  flex_saida?: { cidade: string; lote: string }
  // Coluna "Tracken" da aba Flex (13/11/2026): o que a transportadora do Flex
  // (TRACKen) diz do pacote. Só vem para quem vê o Flex.
  tracken?: TrackenInfo | null
  // Aba Flex (30/11/2026): só quando o CEP do Bling não é o da entrega que a
  // loja diz (o cliente mudou o endereço depois da compra). "00000-000".
  cep_divergente?: { bling: string; entrega: string; nf_segura?: boolean } | null
  postagem_data?: string | null
  // Previsão dos Correios (Bling) e data máxima da Amazon (LatestDeliveryDate).
  previsao_correios?: string | null
  prazo_entrega_amazon?: string | null
  entregue_em?: string | null
  problema_correios?: string | null
  // Pacote de VOLTA (devolução) — as colunas Rastreio/Localização são da IDA.
  // Vem da aba Acompanhamento (manual vence o automático). `volta_grave` =
  // apreensão, extravio, roubo… (perda do produto).
  volta_rastreio?: string | null
  volta_localizacao?: string | null
  volta_localizacao_em?: string | null
  volta_grave?: boolean
  cliente_nome?: string | null
  cliente_email?: string | null
  // Última leitura do pedido no Bling (serviço, rastreio, contato). No Envio
  // próprio sem …BR é o "Bling lido há X" da Localização.
  bling_enriquecido_em?: string | null
  aviso_previsao_correios_at?: string | null
  aviso_prazo_amazon_3d_at?: string | null
  aviso_prazo_amazon_vencido_at?: string | null
  mensagens_cliente?: Array<{
    evento: string
    evento_label: string
    assunto: string
    enviado_em: string | null
    erro: string | null
    tentativas: number
  }>
  // Suspensão de entrega no Melhor Envio pelo robô: pendente | solicitada | falhou.
  suspensao_status?: string | null
  suspensao_em?: string | null
  suspensao_detalhe?: string | null
  observacao: string | null
  // Casador da aba Status (backend): regra que casa com a chave deste pedido.
  acao_match: boolean
  acao_status_id: string | null
  acao_resumo: string[]
  // acao_monitorar=alguma regra casada pede monitoramento; acao_resolvido=chegou
  // ao fim da cadeia de status. Ocultamos a linha quando resolvido E sem monitorar.
  acao_monitorar: boolean
  acao_resolvido: boolean
  created_by: string | null
  created_at: string
  updated_at: string
}

type Opcoes = {
  field_order: string[]
  field_labels: Record<string, string>
  field_options: Record<string, string[]>
  status_bling_options: string[]
}

type Candidato = { status_bling: string; matches: number }

const rows = ref<Logistica[]>([])
const loading = ref(false)
const error = ref<string | null>(null)

const opcoes = ref<Opcoes>({ field_order: [], field_labels: {}, field_options: {}, status_bling_options: [] })

// Duas cargas ao mesmo tempo (a do setup, sempre em ML, e a da aba que o link
// `?tab=…` pede no onMounted): vale só a ÚLTIMA pedida. Antes a resposta lenta
// do ML chegava depois e a aba Shopee mostrava pedidos do ML (visto em 11/11/2026).
let refreshSeq = 0
async function refresh() {
  // A aba Notas fiscais carrega sozinha (o painel); quem só tem Notas fiscais
  // não lê nada da Logística.
  if (tab.value === 'notas' || !podeLogistica.value) return
  const seq = ++refreshSeq
  loading.value = true
  error.value = null
  try {
    // Cada aba de marketplace filtra server-side pela plataforma. A aba Status
    // usa outro carregador (refreshStatus); aqui caímos em ML só por garantia.
    // A aba Flex pede só os pedidos Flex (ML + Shopee); o filtro Plataforma
    // dela é na tela, sobre a lista já carregada.
    const plat = tab.value === 'status' ? 'ml' : tab.value
    const url = plat === 'flex' ? '/api/logistica?envio=flex' : `/api/logistica?plataforma=${plat}`
    carregarResumoFlex()
    const dados = await api<Logistica[]>(url)
    if (seq === refreshSeq) rows.value = dados
  } catch (e: any) {
    if (seq === refreshSeq) error.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    if (seq === refreshSeq) loading.value = false
  }
}

// Recarrega os pedidos E as chaves da aba Status ao mesmo tempo. Como o casador
// (acao_resumo/acao_match) e o destaque vermelho vêm do backend por pedido, ao
// cadastrar uma regra nova na aba Status basta recarregar aqui: as linhas já
// casadas somem do vermelho e ganham as ações, sem esperar o status do ML mudar.
//
// Com permissão de edição, o botão também DISPARA o motor em segundo plano:
// re-enriquece o Status Plataforma dos pedidos PENDENTES do painel (as 4 abas
// de marketplace) e aplica no Bling a mudança de situação dos que já têm regra.
// Roda em background (pode passar do timeout do Cloudflare) e a lista se
// atualiza sozinha no poll. O MESMO motor também roda sozinho a cada 5 min no
// servidor (cron) — o botão vale pra "quero agora, sem esperar o próximo tick".
// "rastreio Correios": registra no 17track o que ainda não está e puxa a
// localização física. O cron faz igual a cada 15 min — o botão é pra não
// esperar. `sem_quota` = a conta do 17track ficou sem saldo e NADA atualiza até
// recarregar lá; sem esse aviso o operador ficaria clicando sem entender.
const atualizandoRastreio = ref(false)
// Faixa fixa no topo: enquanto o 17track estiver sem saldo NADA de Correios
// atualiza, e um toast que some não daria conta de explicar isso.
const correiosSemSaldo = ref(false)
const SEM_SALDO_TEXTO =
  'Os Correios pararam de atualizar: a conta do 17track está sem saldo. Enquanto isso a coluna Localização mostra o que o marketplace informa, que costuma atrasar. Para voltar ao normal é preciso comprar créditos em 17track.net (entrar na conta → Quota).'

async function carregarStatusCorreios() {
  try {
    const s = await api<{ sem_quota: boolean }>('/api/logistica/17track/status')
    correiosSemSaldo.value = !!s?.sem_quota
  } catch {
    // status é só informativo — falhar aqui não pode atrapalhar a tela.
  }
}

async function atualizarRastreio() {
  if (!canEdit.value || atualizandoRastreio.value) return
  atualizandoRastreio.value = true
  try {
    const res = await api<{
      linhas: number
      pendentes: number
      registrados: number
      atualizados: number
      sem_quota: boolean
    }>('/api/logistica/17track/register', { method: 'POST' })
    correiosSemSaldo.value = !!res?.sem_quota
    if (res?.sem_quota) {
      toasts.error('Correios sem saldo no 17track', SEM_SALDO_TEXTO)
    } else if (!res?.registrados && !res?.atualizados) {
      toasts.info('Tudo em dia', 'Nenhum rastreio novo para registrar e nenhuma novidade dos Correios.')
    } else {
      toasts.info(
        'Correios atualizados',
        `${res?.registrados || 0} rastreio(s) começaram a ser seguidos, ${res?.atualizados || 0} localização(ões) nova(s).`,
      )
    }
    await refresh()
  } catch (e: any) {
    // O trabalho roda em lotes com teto; se a resposta demorar demais ele
    // continua no servidor — dizer "deu erro" seria mentira.
    toasts.info(
      'Ainda processando',
      'A atualização dos Correios continua rodando no servidor. Recarregue a página em alguns minutos.',
    )
  } finally {
    atualizandoRastreio.value = false
  }
}

const recarregando = ref(false)
async function recarregar() {
  // O motor (enriquece Status Plataforma + aplica status no Bling) roda pras 4
  // abas de marketplace (ML, Shopee, TikTok, Amazon). Na aba Status o botão só
  // repuxa os pedidos e as chaves da aba Status.
  if (!canEdit.value || tab.value === 'status') {
    await Promise.all([refresh(), refreshStatus()])
    return
  }
  if (
    !confirm(
      'Recarregar vai atualizar o Status Plataforma dos pedidos pendentes do painel (todas as abas) e aplicar no Bling a mudança de situação dos que já têm regra definida. Continuar?',
    )
  )
    return
  recarregando.value = true
  let jobId: string | null = null
  try {
    const res = await api<{ enqueued: boolean; job_id?: string | null }>(
      '/api/logistica/recarregar',
      { method: 'POST' },
    )
    jobId = res?.job_id || null
    toasts.info('Recarregando em segundo plano', 'Leva uns 2-3 minutos; a lista atualiza sozinha.')
  } catch (e: any) {
    toasts.error('Não foi possível recarregar', e?.data?.detail?.code || e?.message || 'erro')
    recarregando.value = false
    return
  }
  // Repuxa a lista a cada 10s e acompanha o job pelo job_id até ele REALMENTE
  // terminar (teto de 10 min). O poll fixo de 4 min de antes parava cedo em
  // recarga longa e sem nenhum aviso — o botão parecia "não fazer nada". Agora
  // o spinner dura o job e no fim sai um toast com o resumo (ou o erro).
  for (let i = 0; i < 60; i++) {
    await new Promise((r) => setTimeout(r, 10000))
    await Promise.all([refresh(), refreshStatus()])
    if (!jobId) {
      if (i >= 23) break // sem job_id pra acompanhar: mantém o teto antigo de 4 min
      continue
    }
    try {
      const st = await api<{ status: string; resumo?: Record<string, number> | null }>(
        `/api/logistica/recarregar/${jobId}`,
      )
      if (st.status === 'complete') {
        const r = st.resumo
        if (r && r.pulado_ja_rodando) {
          // Já havia uma recarga rodando (o cron dos 5 min ou outro clique) —
          // este clique pegou carona nela em vez de rodar tudo de novo à toa.
          toasts.info(
            'Já tinha uma recarga em andamento',
            'Aproveitei a que estava rodando — a lista continua atualizando sozinha.',
          )
        } else if (r) {
          const atualizados =
            (r.enrich_updated || 0) +
            (r.shopee_enrich_updated || 0) +
            (r.tiktok_enrich_updated || 0) +
            (r.amazon_enrich_updated || 0)
          toasts.success('Recarregado', [
            `${atualizados} pedidos com Status Plataforma atualizado`,
            `${r.status_aplicados || 0} mudanças de status aplicadas no Bling`,
            `${r.cleanup || 0} pedidos finalizados removidos da lista`,
          ])
        } else {
          toasts.success('Recarregado', 'Lista atualizada.')
        }
        break
      }
      if (st.status === 'failed') {
        toasts.error('O recarregar falhou no servidor', 'Tenta de novo; se repetir, me avisa.')
        break
      }
      if (st.status === 'not_found') {
        // O servidor perdeu o registro do job (reinício/atualização do sistema
        // no meio, por exemplo). Não dá pra afirmar que falhou — só que não dá
        // mais pra acompanhar. Aviso neutro: a lista continua se atualizando
        // sozinha (poll de 30s) e, se nada mudar, é só clicar de novo.
        toasts.info(
          'Perdi o acompanhamento da recarga',
          'O servidor reiniciou no meio. A lista continua atualizando sozinha; se nada mudar, clica em Recarregar de novo.',
        )
        break
      }
    } catch {
      // Consulta de andamento falhou (rede etc.) → segue o poll; a lista
      // continua atualizando de qualquer jeito.
    }
  }
  recarregando.value = false
}

// ---- Busca + filtros (client-side sobre as linhas já carregadas) ----
const search = ref('')
const contaFilter = ref('all')
const statusBlingFilter = ref('all')
const dataInicioFilter = ref('')
const dataFimFilter = ref('')
// Só na aba Flex (ela junta ML e Shopee): '' = as duas.
const flexPlataformaFilter = ref<'' | 'ml' | 'shopee'>('')

const contas = computed(() =>
  [...new Set(rows.value.map((c) => c.conta).filter((v): v is string => !!v))].sort((a, b) =>
    a.localeCompare(b, 'pt-BR', { sensitivity: 'base' }),
  ),
)
const statusBlings = computed(() =>
  [...new Set(rows.value.map((c) => c.status_bling).filter((v): v is string => !!v))].sort((a, b) =>
    a.localeCompare(b, 'pt-BR', { sensitivity: 'base' }),
  ),
)

// ---- Padrão de Chamados/Conciliação (11/11/2026) ----
// A lista passa por camadas: `baseRows` (tudo menos Status Bling e cartão),
// depois o Status Bling (etiquetas) e o cartão clicado. Os cartões contam sem o
// filtro de cartão e as etiquetas sem o de Status Bling — clicar num não zera
// o outro (mesma régua do resumo do Chamados).
type CartaoFiltro =
  | 'all' | 'sem_regra' | 'monitorar' | 'problemas' | 'chamado'
  | 'prazo' | 'previsao' | 'divergencia' | 'correios_parado' | 'problemas_sem_chamado'
const cartaoFiltro = ref<CartaoFiltro>('all')
// Chamado aberto = o ticket da aba Chamados ainda não encerrado (o backend manda
// o aberto mais recente; sem aberto, o encerrado) — inclui o "robô abrindo".
// Sem ticket na aba, vale o protocolo anotado na linha.
function temChamadoAberto(c: Logistica): boolean {
  if (c.chamado_aba) return !c.chamado_aba.resolvido
  return !!(c.chamado || '').trim()
}
// Vinicius, 11/11/2026: "coisa que está no status Problemas e não tem chamado
// não tem ninguém olhando, tá parado, perdido" — vai no topo do Onde agir hoje.
function problemaSemChamado(c: Logistica): boolean {
  return normKey(c.status_bling) === 'problemas' && !temChamadoAberto(c)
}
// Vinicius 12/11/2026 (303624 dizia "pendente: abrir chamado" com o chamado já
// aberto e até pago): a coluna Chamado só repete o painel de Chamados — "Aberto"
// (tem chamado aberto lá, alguém está cuidando), "Encerrado" (fechado de vez lá; M-824, 12/12/2026:
// era "Concluído") ou nada.
// Se já foi aberto na plataforma e com qual número é com quem olha o painel de
// Chamados; o número fica no Raio-X.
function situacaoChamado(c: Logistica): 'Aberto' | 'Encerrado' | null {
  if (temChamadoAberto(c)) return 'Aberto'
  if (c.chamado_aba?.resolvido) return 'Encerrado'
  return null
}
const COR_SITUACAO_CHAMADO: Record<'Aberto' | 'Encerrado', string> = {
  Aberto: 'bg-blue-100 text-blue-800 dark:bg-blue-950/50 dark:text-blue-300',
  Encerrado: 'bg-muted text-muted-foreground',
}
// "A acompanhar" esconde o que chegou ao fim da cadeia (resolvido) sem pedir
// monitoramento — MENOS o Problemas sem chamado aberto: em 11/11 eram 4 do ML
// (chamado encerrado, Bling ainda em Problemas) e 1 do TikTok que ninguém via.
function escondido(c: Logistica): boolean {
  return c.acao_resolvido && !c.acao_monitorar && !problemaSemChamado(c)
}
// Aba Amazon (DBA e Envio próprio juntos): coluna Envio e as colunas do Envio próprio.
const ehAmazonTab = computed(() => tab.value === 'amazon')
// Temu (26/11/2026): mesma "data máxima de entrega" da Amazon — passou, a Temu
// reembolsa o cliente (306833). Coluna própria "Entregar até" na aba.
const ehTemuTab = computed(() => tab.value === 'temu')
// Aba Flex: a coluna "Tracken" (a transportadora do Flex, 13/11/2026).
const ehFlexTab = computed(() => tab.value === 'flex')
type TrackenEvento = { em: string | null; descricao: string | null; observacao: string | null }
type TrackenInfo = {
  achado: boolean
  remessa: string | null
  status: string | null
  ultimo_evento: string | null
  ultimo_em: string | null
  previsao: string | null
  entregue_em: string | null
  recebedor: string | null
  observacao: string | null
  tentativas: number
  problema: boolean
  historico: TrackenEvento[]
  lido_em: string | null
  erro: string | null
}
// Resposta de uma ação na linha (status, chamado…) não traz o Tracken nem o
// nome do cliente que veio do Bling (coluna Cliente da aba Flex): fica o que a
// linha já tinha.
function comTracken(nova: Logistica, velha: Logistica | undefined): Logistica {
  let out = nova.tracken === undefined || (nova.tracken === null && velha?.tracken)
    ? { ...nova, tracken: velha?.tracken ?? null }
    : nova
  // O aviso do CEP (30/11/2026) também só vem na lista.
  if (!out.cep_divergente && velha?.cep_divergente) out = { ...out, cep_divergente: velha.cep_divergente }
  if (velha?.flex_saida) out = { ...out, flex_saida: velha.flex_saida }
  return !out.cliente_nome && velha?.cliente_nome ? { ...out, cliente_nome: velha.cliente_nome } : out
}
function trackenCor(c: Logistica): string {
  const t = c.tracken
  if (!t) return ''
  if (t.entregue_em) return 'text-emerald-700 dark:text-emerald-400'
  if (t.problema) return 'text-red-600 dark:text-red-400'
  return 'text-foreground'
}
function trackenTitulo(c: Logistica): string {
  const t = c.tracken
  if (!t) return 'Ainda não consultado na transportadora (a aba Flex consulta ao abrir e de 30 em 30 min)'
  if (!t.achado) return `${t.erro || 'A transportadora ainda não tem este pedido'}${t.lido_em ? ` — conferido ${fmtDataHora(t.lido_em)}` : ''}`
  const linhas = (t.historico || []).map((e) => `${e.em ? fmtDataHora(e.em) : '—'} · ${e.descricao || ''}${e.observacao ? ` (${e.observacao})` : ''}`)
  return [`Remessa ${t.remessa || '—'} · ${t.status || ''}`, ...linhas, t.lido_em ? `conferido ${fmtDataHora(t.lido_em)}` : ''].filter(Boolean).join('\n')
}
// Quem consulta o Tracken é a TELA (13/11/2026): o Tracken fica atrás do
// Cloudflare e responde 403 ao nosso servidor (fora do Brasil); do navegador
// responde (CORS liberado; corpo em text/plain = sem preflight). O DaVinci dá a
// lista (pedido, rastreio e os dois CEPs: o da entrega e o do Bling — lib/tracken
// busca primeiro com o da entrega), a tela consulta e devolve a resposta crua, que
// o servidor interpreta e grava (routers/logistica: /tracken/alvos e /resultado).
const TRACKEN_INTERVALO_MS = 30 * 60 * 1000
// O Tracken (Cloudflare) BLOQUEIA o IP de quem consulta rápido demais (16/11/2026:
// 5 consultas com 3 s entre elas passaram, a 6ª levou 429 "error 1015" e o IP
// ficou bloqueado ~2 min; 8 com 13 s entre elas passaram). A resposta 429 vem sem
// CORS, então aqui ela aparece como "Failed to fetch". Por isso:
// - UMA consulta por vez, 13 s entre quaisquer duas (inclusive as tentativas do
//   mesmo pedido e o "Atualizar" do Raio-X, que entra na mesma fila);
// - UMA leitura por vez no sistema todo: a tela pede a vez com um código
//   (`leitura`); com outra tela lendo, não lê (o refresco da lista mostra o que
//   a outra gravou) — duas abas na mesma internet somariam consultas;
// - no bloqueio (ou sem internet), espera a pausa e tenta o pedido mais uma vez;
//   se continuar, o pedido vai para o fim da fila (o que se sabia dele fica) e a
//   leitura para — a próxima recomeça por quem ficou de fora.
const TRACKEN_ESPACO_MS = 13 * 1000
const TRACKEN_PAUSA_MS = 130 * 1000
const TRACKEN_TEMPO_MAX_MS = 20 * 1000
// Leitura cortada (bloqueio, outra tela lendo): a próxima tentativa sozinha vem antes dos 30 min.
const TRACKEN_RETOMAR_MS = 4 * 60 * 1000
let trackenLivreEm = 0
let trackenFila: Promise<void> = Promise.resolve()
let trackenParar = false
const dormir = (ms: number) => new Promise<void>((r) => setTimeout(r, ms))
// A vez de consultar o Tracken: uma de cada vez, com a folga (ou a pausa do bloqueio).
function vezDoTracken(): Promise<void> {
  const vez = trackenFila.then(async () => {
    // Relê a cada volta: um bloqueio no meio da espera estica a pausa.
    for (let falta = trackenLivreEm - Date.now(); falta > 0; falta = trackenLivreEm - Date.now()) await dormir(falta)
    trackenLivreEm = Date.now() + TRACKEN_ESPACO_MS
  })
  trackenFila = vez
  return vez
}
// null = o Tracken bloqueou, não respondeu ou a tela fechou: nada a dizer do pedido.
// Com os dois CEPs, busca primeiro com o da entrega (lib/tracken).
function consultarUmTracken(a: TrackenAlvo): Promise<TrackenResultado | null> {
  return consultarTrackenDe(a, {
    vez: vezDoTracken,
    parar: () => trackenParar,
    bloqueou: () => { trackenLivreEm = Date.now() + TRACKEN_PAUSA_MS },
    fetch: (input, init) => fetch(input, init),
    tempoMaxMs: TRACKEN_TEMPO_MAX_MS,
  })
}
// Bloqueou: espera a pausa (a vez já está atrás dela) e tenta o pedido mais uma vez.
async function lerUmTracken(a: TrackenAlvo): Promise<TrackenResultado | null> {
  const x = await consultarUmTracken(a)
  if (x || trackenParar) return x
  return await consultarUmTracken(a)
}
function codigoLeitura(): string {
  try {
    return crypto.randomUUID()
  } catch {
    return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
  }
}
const consultandoTracken = ref(false)
const trackenProgresso = ref('')
const trackenLendoIds = ref<string[]>([])
let ultimaConsultaTracken = 0
// `ids` = o botão "Atualizar" do Raio-X (roda junto com a leitura de todos,
// na mesma fila, sem pedir a vez); sem `ids` = todos (botão do topo = `tudo`;
// sozinho = silencioso).
async function consultarTracken(ids?: string[], silencioso = false) {
  const raio = !!ids?.length
  if (raio ? ids!.some((i) => trackenLendoIds.value.includes(i)) : consultandoTracken.value) return
  if (raio) trackenLendoIds.value = [...trackenLendoIds.value, ...ids!]
  else consultandoTracken.value = true
  const leitura = raio ? null : codigoLeitura()
  const gravar = (x: TrackenResultado) =>
    api<{ gravados: number; achados: number; avisados?: number }>('/api/logistica/tracken/resultado', { method: 'POST', body: { itens: [x], leitura } })
  try {
    const q = new URLSearchParams()
    if (raio) q.set('ids', ids!.join(','))
    else {
      q.set('leitura', leitura!)
      if (!silencioso) q.set('tudo', 'true')
    }
    const alvos = await api<TrackenAlvo[]>(`/api/logistica/tracken/alvos?${q}`)
    const r = { gravados: 0, achados: 0, avisados: 0 }
    let lidos = 0
    let nao = 0
    let erros = 0
    let cortado = false
    for (const [i, a] of alvos.entries()) {
      if (trackenParar) break
      if (!raio) trackenProgresso.value = `${i + 1}/${alvos.length}`
      const x = await lerUmTracken(a)
      if (!x) {
        cortado = true
        // Vai para o fim da fila (o que se sabia do pedido fica): um pedido que
        // sempre falha não trava a leitura de todos.
        if (!trackenParar) await gravar({ logistica_id: a.logistica_id, erro: 'o Tracken não respondeu (bloqueio por excesso de consultas ou sem internet)' }).catch(() => {})
        break
      }
      lidos++
      if (x.lista && !x.lista.length) nao++
      if (x.erro) erros++
      // Grava um por um: a leitura leva minutos e a aba pode ser fechada no meio.
      const g = await gravar(x)
      r.gravados += g.gravados
      r.achados += g.achados
      r.avisados += g.avisados || 0
    }
    if (!raio) ultimaConsultaTracken = cortado ? Date.now() - TRACKEN_INTERVALO_MS + TRACKEN_RETOMAR_MS : Date.now()
    if (trackenParar) return
    if (lidos || cortado) await refresh()
    if (!silencioso) {
      const partes = [`${r.achados} na transportadora`]
      if (nao) partes.push(`${nao} ainda não está(ão) lá`)
      if (erros) partes.push(`${erros} com erro`)
      if (cortado) {
        partes.push(`o Tracken parou de responder (bloqueio por excesso de consultas ou sem internet) — ${alvos.length - lidos} ficaram para a próxima leitura`)
        toasts.warning(`Tracken: ${lidos} de ${alvos.length} pedido(s) Flex conferido(s)`, partes.join(' · '))
      } else {
        toasts.success(`Tracken: ${alvos.length} pedido(s) Flex conferido(s)`, partes.join(' · '))
      }
    }
    // "Não conseguiu entregar" automático (16/11/2026): avisa mesmo na leitura silenciosa.
    if (r.avisados) {
      toasts.success(
        `Flex: ${r.avisados} pedido(s) com tentativa sem entrega`,
        'Chamado aberto e mensagem ao cliente enviada sozinho — veja o resultado na aba Chamados.',
      )
    }
  } catch (e: any) {
    if (e?.data?.detail?.code === 'tracken_outra_tela') {
      ultimaConsultaTracken = Date.now() - TRACKEN_INTERVALO_MS + TRACKEN_RETOMAR_MS
      if (!silencioso) toasts.info('Tracken', 'Outra tela já está consultando o Tracken agora — os resultados aparecem aqui sozinhos em alguns minutos.')
    } else if (!silencioso) toasts.error('Tracken', e?.data?.detail?.code || e?.message || 'erro')
  } finally {
    if (leitura) api('/api/logistica/tracken/fim', { method: 'POST', body: { leitura } }).catch(() => {})
    if (raio) trackenLendoIds.value = trackenLendoIds.value.filter((i) => !ids!.includes(i))
    else {
      consultandoTracken.value = false
      trackenProgresso.value = ''
    }
  }
}
// Sozinho: ao abrir a aba Flex e de 30 em 30 min enquanto ela está aberta (o
// timer confere de 5 em 5 min; aba do navegador escondida não consulta).
function trackenAuto() {
  if (tab.value !== 'flex' || !podeVerFlex.value) return
  if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return
  if (Date.now() - ultimaConsultaTracken < TRACKEN_INTERVALO_MS) return
  consultarTracken(undefined, true)
}
let trackenTimer: ReturnType<typeof setInterval> | null = null
watch([tab, podeVerFlex], () => trackenAuto())
onMounted(() => {
  trackenTimer = setInterval(trackenAuto, 5 * 60 * 1000)
})
onBeforeUnmount(() => {
  if (trackenTimer) clearInterval(trackenTimer)
  trackenParar = true
})
function noCartao(c: Logistica, k: CartaoFiltro): boolean {
  switch (k) {
    case 'sem_regra': return precisaAtencao(c)
    case 'monitorar': return !!c.acao_monitorar
    case 'problemas': return normKey(c.status_bling) === 'problemas'
    case 'chamado': return !!(c.chamado || c.chamado_aba)
    case 'prazo': return ehEnvioProprio(c) && prazoVencido(c)
    case 'previsao': return ehEnvioProprio(c) && previsaoVencida(c)
    case 'divergencia': return !!c.divergencia
    case 'correios_parado': return ehCorreios(c.rastreio) && !c.entregue_em && leituraVelha(c)
    case 'problemas_sem_chamado': return problemaSemChamado(c)
    default: return true
  }
}
const mostrarSel = computed({
  get: () => (mostrarTudo.value ? 'tudo' : 'acompanhar'),
  set: (v: string) => { mostrarTudo.value = v === 'tudo' },
})

const baseRows = computed(() => {
  const q = search.value.trim().toLowerCase()
  const di = dataInicioFilter.value
  const df = dataFimFilter.value
  return rows.value.filter((c) => {
    // Painel de pendências: some quando já chegou ao fim da cadeia de status no
    // Bling (resolvido) E a regra casada não pede monitoramento — nada a fazer.
    // "Mostrar tudo" ligado ignora essa regra e exibe também os escondidos.
    if (!mostrarTudo.value && escondido(c)) return false
    // Aba Amazon: filtro Envio (DBA / Envio próprio; vazio = os dois).
    if (tab.value === 'amazon' && amazonEnvioFilter.value && amazonSubDe(c) !== amazonEnvioFilter.value) return false
    // Aba Flex: filtro Plataforma (mesmos rótulos que o backend aceita).
    if (tab.value === 'flex' && flexPlataformaFilter.value === 'ml' && !isMl(c)) return false
    if (tab.value === 'flex' && flexPlataformaFilter.value === 'shopee' && !isShopee(c)) return false
    if (contaFilter.value !== 'all' && (c.conta || '') !== contaFilter.value) return false
    if (di && (!c.data || c.data < di)) return false
    if (df && (!c.data || c.data > df)) return false
    if (q) {
      const hay = [
        c.pedido_bling,
        c.pedido_marketplace,
        c.conta,
        c.rastreio,
        c.chamado,
        c.localizacao,
        c.volta_rastreio,
        c.volta_localizacao,
        c.divergencia,
        c.status_bling,
        c.status_plataforma,
        c.cliente_nome,
        c.servico_envio,
        // Busca também por produto: nome e SKU dos itens do pedido.
        ...(c.produtos || []).flatMap((p) => [p.nome, p.sku]),
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  })
})
function noStatusBling(c: Logistica): boolean {
  return statusBlingFilter.value === 'all' || (c.status_bling || '') === statusBlingFilter.value
}
// Base dos cartões (sem o filtro de cartão) e das etiquetas (sem o de Status Bling).
const semCartaoRows = computed(() => baseRows.value.filter(noStatusBling))
const semStatusRows = computed(() => baseRows.value.filter((c) => noCartao(c, cartaoFiltro.value)))
const filteredRows = computed(() => semCartaoRows.value.filter((c) => noCartao(c, cartaoFiltro.value)))

const cartoes = computed(() => {
  const base = semCartaoRows.value
  const n = (k: CartaoFiltro) => base.filter((c) => noCartao(c, k)).length
  const lista: Array<{ k: CartaoFiltro; label: string; n: number; cor: string; dica: string; sub?: string }> = [
    { k: 'all', label: mostrarTudo.value ? 'Pedidos' : 'A acompanhar', n: base.length, cor: '', dica: 'mostrar todos' },
    { k: 'sem_regra', label: 'Sem regra (decidir)', n: n('sem_regra'), cor: 'text-amber-600', dica: 'combinação que nenhuma regra da aba Status cobre' },
    { k: 'monitorar', label: 'Monitorar', n: n('monitorar'), cor: 'text-blue-600', dica: 'a regra da aba Status pede acompanhar' },
    { k: 'problemas', label: 'Problemas no Bling', n: n('problemas'), cor: 'text-red-600', dica: 'Status Bling = Problemas' },
    { k: 'chamado', label: 'Com chamado', n: n('chamado'), cor: 'text-slate-700 dark:text-slate-300', dica: 'tem protocolo ou chamado na aba Chamados' },
  ]
  if (ehAmazonTab.value) {
    lista.push({ k: 'prazo', label: 'Prazo Amazon vencido', n: n('prazo'), cor: 'text-red-600', dica: 'Envio próprio que passou a data máxima da Amazon e não foi entregue', sub: 'só Envio próprio' })
  }
  return lista
})
function filtrarCartao(k: CartaoFiltro) {
  cartaoFiltro.value = cartaoFiltro.value === k ? 'all' : k
}

// Cor do Status Bling (chip da tabela e bolinha das etiquetas).
const SB_COR: Record<string, string> = {
  problemas: 'bg-red-100 text-red-800 dark:bg-red-950/50 dark:text-red-300',
  entregue: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300',
  atendido: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300',
  'em andamento': 'bg-blue-100 text-blue-800 dark:bg-blue-950/50 dark:text-blue-300',
  'aguardando devolução': 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300',
  'aguardando cancelamento': 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300',
  manutenção: 'bg-violet-100 text-violet-800 dark:bg-violet-950/50 dark:text-violet-300',
  'em aberto': 'bg-sky-100 text-sky-800 dark:bg-sky-950/50 dark:text-sky-300',
}
const SB_DOT: Record<string, string> = {
  problemas: 'bg-red-600', entregue: 'bg-emerald-600', atendido: 'bg-slate-400', 'em andamento': 'bg-blue-600',
  'aguardando devolução': 'bg-amber-500', 'aguardando cancelamento': 'bg-amber-500', manutenção: 'bg-violet-500', 'em aberto': 'bg-sky-500',
}
function corStatusBling(s: string | null | undefined): string {
  return SB_COR[normKey(s)] || 'bg-muted text-foreground'
}
const statusPills = computed(() => {
  const cont = new Map<string, number>()
  for (const r of semStatusRows.value) cont.set(r.status_bling || '', (cont.get(r.status_bling || '') || 0) + 1)
  return [...cont.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([s, n]) => ({ s, n, rotulo: s || 'sem status', dot: SB_DOT[normKey(s)] || 'bg-slate-300' }))
})
function filtrarStatusBling(s: string) {
  statusBlingFilter.value = statusBlingFilter.value === s ? 'all' : s
}

// Raio-X: a linha clicada abre à direita (antes abria direto o "Editar caso").
const raioId = ref<string | null>(null)
const raioRow = computed(() => (raioId.value ? rows.value.find((r) => r.id === raioId.value) || null : null))
function abrirRaio(c: Logistica) {
  raioId.value = raioId.value === c.id ? null : c.id
}
// Botão "Atualizar status" do Raio-X: o mesmo de antes, da plataforma da linha.
function podeAtualizarStatus(c: Logistica): boolean {
  return canEdit.value && !!c.pedido_marketplace && (isMl(c) || isShopee(c) || isTiktok(c) || isAmazon(c) || isTemu(c))
}
// 17/11/2026 (Vinicius, pedido 305553): o ⟳ também fica na coluna Status da
// tabela, sem abrir o Raio-X. Avisa o resultado — sem o aviso, status que não
// mudou parecia clique que não fez nada.
async function atualizarStatusPlataforma(c: Logistica) {
  const consultar = isMl(c)
    ? atualizarMeli
    : isShopee(c)
      ? atualizarShopee
      : isTiktok(c)
        ? atualizarTiktok
        : isAmazon(c)
          ? atualizarAmazon
          : isTemu(c)
            ? atualizarTemu
            : null
  if (!consultar || refreshingMeli.value.has(c.id)) return
  const antes = assinatura(c)
  if (!(await consultar(c))) {
    toasts.error('Não foi possível consultar o status', error.value || '')
    return
  }
  const linha = rows.value.find((r) => r.id === c.id)
  const depois = linha ? assinatura(linha) : ''
  if (depois !== antes) toasts.success('Status atualizado', `${antes || '—'} → ${depois || '—'}`)
  else toasts.info('Status conferido agora', `Continua: ${depois || '—'}`)
}
const TITULO_ATUALIZAR_STATUS =
  'Consultar agora o status na plataforma (o robô também relê sozinho a cada 30 min)'
const RAIO_BTN =
  'inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-semibold hover:bg-muted disabled:opacity-50'

// "Onde agir hoje": o que é um a um (ocorrência grave, Flex sem peça,
// suspensão que falhou) abre o Raio-X; o resto vira grupo e filtra o cartão.
type AgirItem = {
  chave: string; dot: string; titulo: string; detalhe: string; acao: string
  cartao?: CartaoFiltro; linha?: Logistica; dica?: string; grave?: boolean
}
const agirItens = computed<AgirItem[]>(() => {
  const base = baseRows.value
  const out: AgirItem[] = []
  const pedidoDe = (c: Logistica) => c.pedido_bling || c.pedido_marketplace || 'pedido'
  // Primeiro de tudo: Problemas sem chamado aberto (ninguém olhando).
  const semChamado = base.filter(problemaSemChamado)
  if (semChamado.length) {
    out.push({
      chave: 'g-problemas_sem_chamado',
      dot: 'bg-red-600',
      titulo: `Problemas sem chamado · ${semChamado.length}`,
      detalhe: `ninguém olhando · ${semChamado.slice(0, 3).map(pedidoDe).join(' · ')}${semChamado.length > 3 ? ' …' : ''}`,
      dica: `Status Bling "Problemas" e nenhum chamado aberto:\n${semChamado.map((c) => `${pedidoDe(c)} · ${c.conta || '—'}`).join('\n')}`,
      acao: 'Ver',
      cartao: 'problemas_sem_chamado',
      grave: true,
    })
  }
  for (const c of base.filter((r) => r.volta_grave).slice(0, 3)) {
    out.push({ chave: `grave-${c.id}`, dot: 'bg-red-600', titulo: `${pedidoDe(c)} · ${c.volta_localizacao || 'ocorrência grave'}`, detalhe: `${c.conta || '—'} · pacote da devolução`, acao: 'Abrir', linha: c })
  }
  for (const c of base.filter((r) => flexAlerta(r)).slice(0, 2)) {
    out.push({ chave: `flex-${c.id}`, dot: 'bg-red-600', titulo: `${pedidoDe(c)} · Flex sem peça em ${flexCidade(c)}`, detalhe: flexAlerta(c) || '', acao: 'Abrir', linha: c })
  }
  for (const c of base.filter((r) => r.suspensao_status === 'falhou').slice(0, 2)) {
    out.push({ chave: `susp-${c.id}`, dot: 'bg-red-600', titulo: `${pedidoDe(c)} · suspensão falhou`, detalhe: resumoDetalheRobo(c.suspensao_detalhe) || 'tentar de novo', acao: 'Abrir', linha: c })
  }
  const grupo = (k: CartaoFiltro, dot: string, titulo: string, detalhe: (rs: Logistica[]) => string) => {
    const rs = base.filter((c) => noCartao(c, k))
    if (rs.length) out.push({ chave: `g-${k}`, dot, titulo: `${titulo} · ${rs.length}`, detalhe: detalhe(rs), acao: 'Ver', cartao: k })
  }
  const lista = (rs: Logistica[]) => rs.slice(0, 3).map(pedidoDe).join(' · ') + (rs.length > 3 ? ' …' : '')
  if (ehAmazonTab.value) {
    grupo('prazo', 'bg-red-600', 'Prazo da Amazon vencido', () => 'Envio próprio: a Amazon pode reembolsar o cliente')
    grupo('previsao', 'bg-amber-500', 'Previsão da transportadora vencida', lista)
  }
  grupo('sem_regra', 'bg-amber-500', 'Sem regra', () => 'combinação nova: decidir na aba Status')
  // Problemas COM chamado aberto não entram: alguém já está no caso (aba
  // Chamados) — o cartão "Problemas no Bling" continua mostrando todos.
  grupo('divergencia', 'bg-amber-500', 'Divergência', () => 'a plataforma e o rastreio dizem coisas diferentes')
  grupo('correios_parado', 'bg-amber-500', 'Correios parados', () => `sem movimento há mais de ${LEITURA_VELHA_DIAS} dias`)
  grupo('monitorar', 'bg-blue-600', 'Monitorar', () => 'a regra pede acompanhar')
  return out
})
function agir(a: AgirItem) {
  if (a.linha) raioId.value = a.linha.id
  else if (a.cartao) filtrarCartao(a.cartao)
}
const tituloTabela = computed(() => {
  const nome = tab.value === 'flex' ? 'Pedidos Flex' : PLATAFORMA_TABS.value.find((t) => t.key === tab.value)?.label || ''
  const sub = tab.value === 'amazon' && amazonEnvioFilter.value ? ` · ${AMAZON_ENVIO_LABEL[amazonEnvioFilter.value]}` : ''
  return `${nome}${sub} — ${mostrarTudo.value ? 'todos os pedidos' : 'casos a acompanhar'}`
})
function produtoTitulo(c: Logistica): string {
  return (c.produtos || []).map((p) => `${p.nome || '—'}${p.quantidade && p.quantidade > 1 ? ` ×${p.quantidade}` : ''}${p.sku ? ` (${p.sku})` : ''}`).join('\n')
}

function limparFiltros() {
  search.value = ''
  contaFilter.value = 'all'
  statusBlingFilter.value = 'all'
  dataInicioFilter.value = ''
  dataFimFilter.value = ''
  flexPlataformaFilter.value = ''
  amazonEnvioFilter.value = ''
  cartaoFiltro.value = 'all'
}

// Contadores do filtro Envio da Amazon (mesma base do painel: respeita "Mostrar tudo").
const amazonCounts = computed(() => {
  const n: Record<AmazonSub, number> = { dba: 0, proprio: 0 }
  for (const c of rows.value) {
    if (!mostrarTudo.value && escondido(c)) continue
    n[amazonSubDe(c)]++
  }
  return n
})
// Contador da sub-aba "Pedidos Flex" (mesma base: respeita "Mostrar tudo").
const flexPedidosCount = computed(() =>
  tab.value !== 'flex'
    ? 0
    : rows.value.filter((c) => mostrarTudo.value || !escondido(c)).length,
)

// ---- Flex: avisos que vêm da tela de anúncios (02/10/2026) ----
// Pedido Flex sem peça em SP (o robô de prioridade não trocou o lote): a
// linha mostra o aviso embaixo do selo, em qualquer aba. E quantos anúncios
// esperam aprovação para ligar o Flex — vai no rótulo da sub-aba. Só leitura;
// se a API do Flex falhar, a Logística segue normal sem os avisos.
const flexAlertas = ref<Record<string, string>>({})
// A lista inteira vai para o quadro "Pedidos Flex sem peça", embaixo da lista
// de Pedidos Flex (16/11/2026: saiu da sub-aba Anúncios Flex).
const flexPedidosSemPeca = ref<FlexPedidoSemPeca[]>([])
const flexAguardando = ref(0)
// Só depois de montar: o refresh() também roda no setup (SSR e de novo na
// hidratação) e um aviso chegando no meio da hidratação deixaria o HTML do
// servidor diferente do navegador. O onMounted liga e chama a primeira vez.
let flexMontado = false
async function carregarResumoFlex() {
  if (!flexMontado || !podeVerFlex.value || !['ml', 'shopee', 'flex'].includes(tab.value)) return
  try {
    const [pedidos, anuncios] = await Promise.all([
      api<FlexPedidoSemPeca[]>('/api/flex/pedidos?so_alerta=true&abertos=true'),
      tab.value === 'flex'
        ? api<{ resumo?: { aguardando: number } }>('/api/flex/anuncios?limit=1')
        : Promise.resolve(null),
    ])
    const mapa: Record<string, string> = {}
    for (const p of pedidos || []) {
      if (!p.numero) continue
      if (p.acerto_pendente)
        mapa[p.numero] =
          `Saiu pelo Flex sem passar pelo .${p.lote || flexLocal.value.lote}: o Bling baixou outro lote. ` +
          `Acerte o estoque no Bling (transferência para o .${p.lote || flexLocal.value.lote}) e marque "Estoque acertado" no quadro Pedidos Flex sem peça, embaixo da lista.`
      else if (p.alerta) mapa[p.numero] = p.alerta
    }
    flexAlertas.value = mapa
    flexPedidosSemPeca.value = pedidos || []
    if (anuncios) flexAguardando.value = anuncios.resumo?.aguardando || 0
  } catch {
    // informativo — sem os avisos a tela continua funcionando
  }
}
function flexAlerta(c: Logistica): string | null {
  return (c.pedido_bling && flexAlertas.value[c.pedido_bling]) || null
}
// De onde sai o pedido do aviso (M-373: com a tag por conta valendo, a cidade vem nele).
function flexCidade(c: Logistica): string {
  return flexPedidosSemPeca.value.find((p) => p.numero === c.pedido_bling)?.cidade || flexLocal.value.cidade
}
function flexSeloTitulo(c: Logistica): string {
  const { cidade, lote } = c.flex_saida || flexLocal.value
  const base = `Envio Flex: sai de ${cidade} (estoque .${lote}) e é entregue no mesmo dia ou no dia seguinte (Mercado Livre Envios Flex / Shopee Entrega Direta).`
  return c.envio_tipo ? `${base}\nTipo de envio na plataforma: ${c.envio_tipo}` : base
}
// Clique num pedido do quadro "sem peça em SP": a lista de Pedidos Flex já
// busca o pedido.
function buscarPedidoFlex(numero: string) {
  flexSub.value = 'pedidos'
  search.value = numero
  if (typeof window !== 'undefined') window.scrollTo({ top: 0, behavior: 'smooth' })
}
function irParaSemPeca() {
  if (typeof document !== 'undefined') document.getElementById('flex-pedidos-sem-sp')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

// ---- Prazos da Amazon (só leitura) ----
// Datas "YYYY-MM-DD" comparadas em dia local (sem fuso): quantos dias faltam.
function diasAte(dia: string | null | undefined): number | null {
  if (!dia) return null
  const [y, m, d] = dia.slice(0, 10).split('-').map(Number)
  if (!y || !m || !d) return null
  const alvo = new Date(y, m - 1, d)
  const hoje = new Date()
  const base = new Date(hoje.getFullYear(), hoje.getMonth(), hoje.getDate())
  return Math.round((alvo.getTime() - base.getTime()) / 86400000)
}
function fmtDia(dia: string | null | undefined): string {
  if (!dia) return ''
  const [y, m, d] = dia.slice(0, 10).split('-')
  return y && m && d ? `${d}/${m}/${y}` : dia
}
// ISO-datetime → "dd/mm" (fmtDate só entende data pura "YYYY-MM-DD").
function fmtQuando(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' })
}
function previsaoVencida(c: Logistica): boolean {
  if (c.entregue_em) return false
  const dias = diasAte(c.previsao_correios)
  return dias !== null && dias < 0
}
function prazoVencido(c: Logistica): boolean {
  if (c.entregue_em) return false
  const dias = diasAte(c.prazo_entrega_amazon)
  return dias !== null && dias < 0
}
// "faltam 3 dias" / "vence hoje" / "vencido há 2 dias" — depois disso a Amazon
// reembolsa o cliente, por isso o vermelho.
function prazoResumo(c: Logistica): string {
  const dias = diasAte(c.prazo_entrega_amazon)
  if (dias === null) return ''
  if (dias < 0) return dias === -1 ? 'vencido há 1 dia' : `vencido há ${-dias} dias`
  if (dias === 0) return 'vence hoje'
  return dias === 1 ? 'falta 1 dia' : `faltam ${dias} dias`
}
function avisosResumo(c: Logistica): string {
  const partes: string[] = []
  if (c.aviso_previsao_correios_at) partes.push(`previsão vencida ${fmtQuando(c.aviso_previsao_correios_at)}`)
  if (c.aviso_prazo_amazon_3d_at) partes.push(`3 dias ${fmtQuando(c.aviso_prazo_amazon_3d_at)}`)
  if (c.aviso_prazo_amazon_vencido_at) partes.push(`vencido ${fmtQuando(c.aviso_prazo_amazon_vencido_at)}`)
  return partes.length ? `Threema: ${partes.join(' · ')}` : ''
}
function mensagensResumo(c: Logistica): string {
  const ms = c.mensagens_cliente || []
  if (!ms.length) return ''
  return ms
    .map((m) => (m.enviado_em ? `${m.evento_label} ${fmtQuando(m.enviado_em)}` : `${m.evento_label} (falhou)`))
    .join(' · ')
}

// ---- Botão "Excel" ----
// Baixa as linhas que o painel está mostrando: TODAS as páginas, com os
// filtros da tela (Mostrar tudo, Envio DBA × Envio próprio, conta, status
// Bling, período, busca) e as mesmas colunas da tabela, na mesma ordem. O texto
// de cada célula sai daqui (mesmas funções da tabela); o servidor só escreve o
// .xlsx. Vazio na planilha = "—" na tela.
type ExcelColuna = {
  titulo: string
  tipo?: 'data'
  valor: (c: Logistica) => string | null | undefined
}
const exportandoExcel = ref(false)
function emLinhas(...partes: Array<string | null | undefined>): string {
  return partes.filter(Boolean).join('\n')
}
function excelColunas(): ExcelColuna[] {
  // Aba Amazon: DBA e Envio próprio juntos — coluna Envio e as do Envio próprio
  // (no DBA elas saem vazias, como o "—" da tela).
  const amazon = tab.value === 'amazon'
  const flex = tab.value === 'flex'
  const cols: ExcelColuna[] = [
    { titulo: 'Data', tipo: 'data', valor: (c) => c.data },
    ...(amazon ? [{ titulo: 'Envio', valor: (c: Logistica) => AMAZON_ENVIO_LABEL[amazonSubDe(c)] }] : []),
    { titulo: 'Pedido Bling', valor: (c) => c.pedido_bling },
    { titulo: 'Pedido Marketplace', valor: (c) => c.pedido_marketplace },
    { titulo: 'Plataforma', valor: (c) => `${plataformaExibida(c.plataforma)}${c.envio_flex && podeVerFlex.value ? ' · Flex' : ''}` },
    {
      titulo: 'Produto',
      valor: (c) =>
        emLinhas(...(c.produtos || []).map((p) => `${p.nome || '—'}${p.quantidade && p.quantidade > 1 ? ` ×${p.quantidade}` : ''}`)),
    },
    { titulo: 'SKU', valor: (c) => emLinhas(...(c.produtos || []).map((p) => p.sku || '—')) },
    { titulo: 'Conta', valor: (c) => c.conta },
    // Aba Flex (16/11/2026): Cliente depois da Conta e sem Localização, como na tabela.
    ...(flex ? [{ titulo: 'Cliente', valor: (c: Logistica) => c.cliente_nome }] : []),
    { titulo: 'Status Plataforma', valor: (c) => assinatura(c) },
    {
      // A data que aparece embaixo da chave (sem o "há X", que envelhece no arquivo).
      titulo: 'Status desde',
      valor: (c) => {
        const top = statusUltimaData(c)
        return top ? `${top.fonte && top.fonte !== 'plataforma' ? '~' : ''}${fmtDataHora(top.em)}` : ''
      },
    },
    { titulo: 'Rastreio', valor: (c) => c.rastreio },
    ...(flex
      ? []
      : [{
          titulo: 'Localização',
          valor: (c: Logistica) => (proprioSemRastreio(c) && c.localizacao ? `Destino: ${c.localizacao}` : c.localizacao),
        }]),
    { titulo: 'Devolução (volta)', valor: (c) => voltaTexto(c) },
  ]
  if (amazon) {
    cols.push(
      {
        titulo: 'Previsão transportadora',
        valor: (c) => {
          if (c.entregue_em) return `entregue ${fmtDataHora(c.entregue_em)}`
          if (!ehEnvioProprio(c) || !c.previsao_correios) return ''
          return emLinhas(fmtDia(c.previsao_correios), previsaoVencida(c) ? 'previsão vencida' : null)
        },
      },
      {
        titulo: 'Entregar até (Amazon)',
        valor: (c) =>
          !ehEnvioProprio(c) ? '' : emLinhas(
            c.prazo_entrega_amazon ? fmtDia(c.prazo_entrega_amazon) : null,
            c.prazo_entrega_amazon && !c.entregue_em ? prazoResumo(c) : null,
            avisosResumo(c),
            mensagensResumo(c) ? `✉ cliente: ${mensagensResumo(c)}` : null,
          ),
      },
    )
  }
  cols.push(
    { titulo: 'Divergência', valor: (c) => c.divergencia },
    { titulo: 'Status Bling', valor: (c) => c.status_bling },
  )
  if (amazon) cols.push({ titulo: 'Suspensão', valor: (c) => suspensaoResumo(c) })
  cols.push({
    titulo: 'Chamado',
    valor: (c) => emLinhas(chamadoAbaResumo(c)?.texto || c.chamado, chamadoAutoAviso(c)),
  })
  return cols
}
function excelAbaNome(): string {
  const nome = PLATAFORMA_TABS.value.find((t) => t.key === tab.value)?.label
  if (tab.value === 'amazon') {
    const amazon = nome || ROTULO_GRAVADO.amazon
    return amazonEnvioFilter.value === 'proprio' ? `${amazon} Envio próprio` : amazonEnvioFilter.value === 'dba' ? `${amazon} DBA` : amazon
  }
  return nome || 'Logística'
}
async function exportarExcel() {
  const linhas = filteredRows.value
  if (exportandoExcel.value || !linhas.length) return
  exportandoExcel.value = true
  try {
    const cols = excelColunas()
    const aba = excelAbaNome()
    const blob = await api<Blob>('/api/logistica/export.xlsx', {
      method: 'POST',
      body: {
        aba,
        colunas: cols.map((col) => ({ titulo: col.titulo, tipo: col.tipo || 'texto' })),
        linhas: linhas.map((c) => cols.map((col) => col.valor(c) || null)),
      },
      responseType: 'blob' as any,
    })
    const nome = aba
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
    const href = URL.createObjectURL(blob as any)
    const a = document.createElement('a')
    a.href = href
    a.download = `logistica_${nome}_${isoToday()}.xlsx`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(href)
  } catch (e: any) {
    toasts.error('Não foi possível gerar o Excel', e?.data?.detail?.code || e?.message || 'erro')
  } finally {
    exportandoExcel.value = false
  }
}

// ---- Paginação (client-side, 50 por página; muitas linhas travam o DOM) ----
const PAGE_SIZE = 50
const page = ref(1)
const totalPages = computed(() => Math.max(1, Math.ceil(filteredRows.value.length / PAGE_SIZE)))
const pagedRows = computed(() =>
  filteredRows.value.slice((page.value - 1) * PAGE_SIZE, page.value * PAGE_SIZE),
)
const pageStart = computed(() =>
  filteredRows.value.length ? (page.value - 1) * PAGE_SIZE + 1 : 0,
)
const pageEnd = computed(() => Math.min(page.value * PAGE_SIZE, filteredRows.value.length))
function goToPage(p: number) {
  page.value = Math.min(Math.max(1, p), totalPages.value)
}
// Filtros mudaram → volta pra 1ª página.
watch([search, contaFilter, statusBlingFilter, dataInicioFilter, dataFimFilter, amazonEnvioFilter, flexPlataformaFilter, cartaoFiltro, mostrarTudo], () => {
  page.value = 1
})
// Recarregou dados / página ficou fora do intervalo → corrige.
watch(totalPages, (tp) => {
  if (page.value > tp) page.value = tp
})

const filtrosAtivos = computed(
  () =>
    !!search.value.trim() ||
    contaFilter.value !== 'all' ||
    statusBlingFilter.value !== 'all' ||
    !!dataInicioFilter.value ||
    !!dataFimFilter.value ||
    cartaoFiltro.value !== 'all' ||
    (tab.value === 'amazon' && !!amazonEnvioFilter.value) ||
    (tab.value === 'flex' && !!flexPlataformaFilter.value),
)

async function loadOpcoes() {
  try {
    opcoes.value = await api<Opcoes>('/api/logistica/opcoes')
  } catch {
    // sem opções o formulário ainda funciona (selects vazios)
  }
}

// 12/11/2026 (revisão do Flex): com `?tab=flex` a página carregava antes a
// lista do Mercado Livre (~3 s) e só no onMounted conferia o Flex — a aba Flex
// aparecia uns 5 s depois e, nesse meio-tempo, a tela era a do ML ("a aba Flex
// sumiu"). Agora confere o Flex primeiro e já abre nela (a lista que carrega é
// a dos pedidos Flex, pequena).
const queryInicial = useRoute().query
// `?tab=notas` (o link antigo /notas-fiscais redireciona para cá): abre direto
// na aba Notas fiscais, sem carregar antes a lista do Mercado Livre. Quem não
// tem a permissão de Notas fiscais cai no Mercado Livre, como numa aba
// desconhecida.
if (queryInicial.tab === 'notas' && podeNotas.value) tab.value = 'notas'
const abrirNoFlex = podeLogistica.value && queryInicial.tab === 'flex' ? await verificarFlex() : false
if (abrirNoFlex) {
  tab.value = 'flex'
  if (queryInicial.sub === 'anuncios' || queryInicial.sub === 'pedidos') flexSub.value = queryInicial.sub
}
if (podeLogistica.value) await Promise.all([refresh(), loadOpcoes()])

// ---- Modal (create + edit compartilham o mesmo formulário) ----
const modalOpen = ref(false)
const editingId = ref<string | null>(null)
const saving = ref(false)
const formErr = ref<string | null>(null)

function emptyForm() {
  const meli: MeliStatus = {}
  for (const f of opcoes.value.field_order) meli[f] = ''
  return {
    data: '',
    pedido_bling: '',
    pedido_marketplace: '',
    plataforma: '',
    conta: '',
    meli_status: meli,
    rastreio: '',
    localizacao: '',
    status_bling: '',
    chamado: '',
    observacao: '',
  }
}

const form = reactive(emptyForm())

function resetForm(src?: Logistica) {
  const base = emptyForm()
  form.data = src?.data || ''
  form.pedido_bling = src?.pedido_bling || ''
  form.pedido_marketplace = src?.pedido_marketplace || ''
  form.plataforma = src?.plataforma || ''
  form.conta = src?.conta || ''
  form.rastreio = src?.rastreio || ''
  form.localizacao = src?.localizacao || ''
  form.status_bling = src?.status_bling || ''
  form.chamado = src?.chamado || ''
  form.observacao = src?.observacao || ''
  const meli = { ...base.meli_status }
  if (src?.meli_status) for (const k of Object.keys(meli)) meli[k] = src.meli_status[k] || ''
  form.meli_status = meli
}

function openNew() {
  editingId.value = null
  resetForm()
  formErr.value = null
  candidatos.value = []
  modalOpen.value = true
}

function openEdit(c: Logistica) {
  editingId.value = c.id
  resetForm(c)
  formErr.value = null
  modalOpen.value = true
  suggest()
}

function closeModal() {
  modalOpen.value = false
  editingId.value = null
}

// Linha aberta no "Editar caso": o pacote de VOLTA não é campo do formulário
// (vem da devolução, lido da plataforma) — o modal só mostra. Sem isto o
// 293379 abria com "Localização: Pedido entregue" e nada da apreensão (20/10).
const editingRow = computed(() =>
  editingId.value ? rows.value.find((r) => r.id === editingId.value) || null : null,
)
const editingTemVolta = computed(
  () => !!(editingRow.value?.volta_rastreio || editingRow.value?.volta_localizacao),
)
const rotuloLocalizacaoModal = computed(() => {
  const r = editingRow.value
  if (!r || !editingTemVolta.value) return 'Localização'
  return idaSeparada(r) || !r.volta_localizacao ? 'Localização (ida)' : 'Localização (devolução)'
})

function payload() {
  const meli: MeliStatus = {}
  for (const f of opcoes.value.field_order) {
    const v = (form.meli_status[f] || '').trim()
    if (v) meli[f] = v
  }
  return {
    data: form.data || null,
    pedido_bling: form.pedido_bling.trim() || null,
    pedido_marketplace: form.pedido_marketplace.trim() || null,
    plataforma: form.plataforma.trim() || null,
    conta: form.conta.trim() || null,
    meli_status: meli,
    rastreio: form.rastreio.trim() || null,
    localizacao: form.localizacao.trim() || null,
    status_bling: form.status_bling.trim() || null,
    chamado: form.chamado.trim() || null,
    observacao: form.observacao.trim() || null,
  }
}

async function save() {
  saving.value = true
  formErr.value = null
  try {
    if (editingId.value) {
      await api(`/api/logistica/${editingId.value}`, { method: 'PATCH', body: payload() })
    } else {
      await api('/api/logistica', { method: 'POST', body: payload() })
    }
    closeModal()
    await refresh()
  } catch (e: any) {
    formErr.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    saving.value = false
  }
}

// ---- Sugestão de Status Bling (ao vivo, conforme os status do Meli) ----
const candidatos = ref<Candidato[]>([])
let suggestTimer: any = null

async function suggest() {
  const meli: MeliStatus = {}
  for (const f of opcoes.value.field_order) {
    const v = (form.meli_status[f] || '').trim()
    if (v) meli[f] = v
  }
  if (Object.keys(meli).length === 0) {
    candidatos.value = []
    return
  }
  try {
    const r = await api<{ candidatos: Candidato[] }>('/api/logistica/sugestao', {
      method: 'POST',
      body: { meli_status: meli },
    })
    candidatos.value = r.candidatos
  } catch {
    candidatos.value = []
  }
}

watch(
  () => ({ ...form.meli_status }),
  () => {
    if (!modalOpen.value) return
    clearTimeout(suggestTimer)
    suggestTimer = setTimeout(suggest, 250)
  },
  { deep: true },
)

// ---- Helpers de exibição ----
function fmtDate(s: string | null) {
  if (!s) return '—'
  const [y, m, d] = s.split('-').map((n) => Number(n))
  if (!y || !m || !d) return s
  return new Date(y, m - 1, d).toLocaleDateString('pt-BR')
}

// "STATUS PLATAFORMA" = assinatura em PT vinda do backend (traduz os status do
// Meli). Fallback pro join local dos tokens crus se o backend não mandar.
function assinatura(c: Logistica): string {
  if (c.status_plataforma) return c.status_plataforma
  const order = opcoes.value.field_order.length
    ? opcoes.value.field_order
    : Object.keys(c.meli_status || {})
  const parts = order.map((f) => c.meli_status?.[f]).filter(Boolean)
  return parts.join(' | ')
}

// ---- Datas do Status Plataforma ------------------------------------------
// Cada campo da assinatura carrega DESDE QUANDO está naquele valor (o backend
// carimba em logistica.status_datas). "~" na frente = data aproximada: o canal
// não datou aquele campo específico, é a melhor estimativa que ele deu.

function fmtDataHora(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return d.toLocaleString('pt-BR', {
    day: '2-digit', month: '2-digit', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  })
}

// ---- Pacote de volta (devolução) -------------------------------------------
// 20/10, pedido 293379: a Localização mostrava "Pedido entregue" (a IDA) com o
// pacote da devolução apreendido havia 15 dias. A volta aparece em cima, e a
// ida passa a ser "Ida: …".
function voltaTexto(c: Logistica): string {
  if (!c.volta_localizacao && !c.volta_rastreio) return ''
  const partes = [c.volta_rastreio, c.volta_localizacao].filter(Boolean)
  const quando = c.volta_localizacao_em ? ` (${fmtDataHora(c.volta_localizacao_em)})` : ''
  return `${partes.join(' — ')}${quando}`
}
// Shopee com a ida entregue: o backend já escreve a volta na própria
// Localização (é ela que as regras "Localização contém" leem) — aí não há
// "Ida:" separada pra mostrar.
function idaSeparada(c: Logistica): boolean {
  return !!c.volta_localizacao && (c.localizacao || '').trim() !== c.volta_localizacao.trim()
}
function voltaTitulo(c: Logistica): string {
  const linhas = [`Pacote da devolução: ${c.volta_localizacao || 'sem evento ainda'}`]
  if (c.volta_localizacao_em) linhas.push(`Último evento em ${fmtDataHora(c.volta_localizacao_em)}`)
  if (c.volta_rastreio) linhas.push(`Código da volta: ${c.volta_rastreio}`)
  if (c.volta_grave) linhas.push('Ocorrência grave: o produto pode estar perdido — veja a devolução na plataforma.')
  return linhas.join('\n')
}

// Rastreio dos Correios termina em BR (ex. AD828496989BR) — mesma regra do
// backend (`logistica_track.is_correios`). Só esses têm leitura física.
function ehCorreios(rastreio: string | null | undefined): boolean {
  const r = (rastreio || '').trim().toUpperCase()
  return r.length >= 4 && r.endsWith('BR')
}

// Pacote a caminho cuja última leitura dos Correios é de mais de 3 dias atrás é
// justamente o que trava sem ninguém ver — pinta de âmbar, igual à Divergência.
const LEITURA_VELHA_DIAS = 3
function leituraVelha(c: Logistica): boolean {
  if (!c.localizacao_at) return false
  const d = new Date(c.localizacao_at)
  if (Number.isNaN(d.getTime())) return false
  const dias = (Date.now() - d.getTime()) / 86400000
  return dias > LEITURA_VELHA_DIAS
}

// "há 8 dias" / "há 3 h" / "há 12 min" — o que o operador realmente quer saber
// olhando pra um pedido parado.
function fmtDesde(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const seg = Math.floor((Date.now() - d.getTime()) / 1000)
  if (seg < 0) return ''
  if (seg < 60) return 'agora há pouco'
  if (seg < 3600) return `há ${Math.floor(seg / 60)} min`
  if (seg < 86400) return `há ${Math.floor(seg / 3600)} h`
  const dias = Math.floor(seg / 86400)
  return dias === 1 ? 'há 1 dia' : `há ${dias} dias`
}

// Data mais recente entre os campos = "quando esse status mudou pela última
// vez". É o que aparece embaixo da assinatura, sem precisar passar o mouse.
function statusUltimaData(c: Logistica): StatusDetalhe | null {
  const linhas = (c.status_detalhe || []).filter((l) => l.em)
  if (!linhas.length) return null
  return linhas.reduce((a, b) =>
    new Date(b.em as string).getTime() > new Date(a.em as string).getTime() ? b : a,
  )
}

function statusResumoData(c: Logistica): string {
  const top = statusUltimaData(c)
  if (!top) return ''
  const aprox = top.fonte && top.fonte !== 'plataforma' ? '~' : ''
  const desde = fmtDesde(top.em)
  // "desde": é quando o status MUDOU, não a última leitura (17/11, 305553: o
  // "há 9 dias" era lido como "ninguém consulta faz 9 dias"). Sem o ano quando
  // é o ano corrente: a coluna é estreita e o "há X" ficava cortado.
  const d = new Date(top.em as string)
  if (Number.isNaN(d.getTime())) return ''
  const quando = d.toLocaleString('pt-BR', {
    day: '2-digit', month: '2-digit',
    ...(d.getFullYear() === new Date().getFullYear() ? {} : { year: 'numeric' as const }),
    hour: '2-digit', minute: '2-digit',
  }).replace(',', '')
  return `desde ${aprox}${quando}${desde ? ` · ${desde}` : ''}`
}

// Tooltip da coluna "Status Plataforma": uma linha por campo da assinatura, com
// o rótulo do campo, o valor em PT e desde quando está assim. O backend manda
// tudo pronto em `status_detalhe` (ele sabe os campos de cada plataforma);
// o fallback antigo cobre resposta velha de cache, sem data.
// Campo extra do ML que o backend manda cru (fora da assinatura).
const ROTULO_EXTRA: Record<string, string> = { return_destino: 'Destino da devolução' }
const VALOR_EXTRA: Record<string, Record<string, string>> = {
  return_destino: { seller_address: 'endereço da conta', warehouse: 'galpão do ML' },
}

interface StatusLinha {
  quando: string // "10/11/2026 11:33" ('' = sem data)
  aprox: boolean // "~": a plataforma não datou este campo
  rotulo: string
  valor: string
}

// Vinicius 12/11: no Raio-X o status vem com a data e a hora NA FRENTE e na
// ordem em que aconteceu (antes vinha na ordem dos campos: 10/11, 21/10, 09/11…).
// Mais antigo em cima; campo sem data vai pro fim.
function statusLinhas(c: Logistica): StatusLinha[] {
  const det = c.status_detalhe || []
  return det
    .map((l, i) => {
      const t = l.em ? new Date(l.em).getTime() : NaN
      return {
        i,
        t: Number.isNaN(t) ? Infinity : t,
        quando: fmtDataHora(l.em),
        aprox: !!(l.em && l.fonte && l.fonte !== 'plataforma'),
        rotulo: ROTULO_EXTRA[l.campo] || l.rotulo,
        valor: VALOR_EXTRA[l.campo]?.[l.valor] || l.valor,
      }
    })
    .sort((a, b) => a.t - b.t || a.i - b.i)
    .map(({ quando, aprox, rotulo, valor }) => ({ quando, aprox, rotulo, valor }))
}

function statusTooltip(c: Logistica): string {
  const det = statusLinhas(c)
  if (det.length) {
    const linhas = det.map((l) => `${l.quando ? `${l.aprox ? '~' : ''}${l.quando} — ` : ''}${l.rotulo}: ${l.valor}`)
    if (det.some((l) => l.aprox)) {
      linhas.push('', '~ data aproximada: a plataforma não informa a hora exata deste campo.')
    }
    return linhas.join('\n')
  }
  const fo = opcoes.value.field_order
  const labels = opcoes.value.field_labels
  const ms = c.meli_status || {}
  const naoVazios = fo.filter((f) => String(ms[f] ?? '').trim())
  if (!naoVazios.length) return ''
  const partesPt = (c.status_plataforma || '').split(' | ')
  return naoVazios
    .map((f, i) => `${labels[f] || f}: ${partesPt[i] ?? String(ms[f] ?? '')}`)
    .join('\n')
}

function isMl(c: Logistica): boolean {
  return ['mercado livre', 'mercadolivre', 'ml'].includes(
    (c.plataforma || '').trim().toLowerCase(),
  )
}

function isShopee(c: Logistica): boolean {
  return (c.plataforma || '').trim().toLowerCase() === 'shopee'
}

function isTiktok(c: Logistica): boolean {
  return ['tiktok', 'tik tok', 'tiktok shop'].includes(
    (c.plataforma || '').trim().toLowerCase(),
  )
}

function isAmazon(c: Logistica): boolean {
  return (c.plataforma || '').trim().toLowerCase() === 'amazon'
}

function isTemu(c: Logistica): boolean {
  return (c.plataforma || '').trim().toLowerCase() === 'temu'
}

// Envio próprio ainda SEM o código dos Correios: a etiqueta sai no Bling
// (Melhor Envio) e o motor só relê cada linha de hora em hora, então logo
// depois de etiquetar a Localização mostra só a cidade de destino que a
// Amazon informou — que parece posição do pacote sem ser (Vinicius,
// 21/09/2026: 298196 e 298281 etiquetados juntos, um ganhou o código 8 min
// depois e o outro 33). Aqui a célula diz isso com todas as letras e o ⟳ lê
// o Bling na hora.
function proprioSemRastreio(c: Logistica): boolean {
  return isAmazon(c) && c.amazon_canal === 'proprio' && !ehCorreios(c.rastreio)
}
const DESTINO_TITLE =
  'A cidade é o endereço de entrega informado pela Amazon, não a posição do pacote: ' +
  'o código dos Correios desta etiqueta (que vem do Bling) ainda não chegou aqui.'
// Sem carimbo o DaVinci nunca leu o pedido no Bling (linha nova, ou fora da
// janela de 60 dias do motor) — não dá pra afirmar que o Bling não tem a etiqueta.
function blingLidoResumo(c: Logistica): string {
  const desde = fmtDesde(c.bling_enriquecido_em)
  return desde ? `sem etiqueta no Bling ainda · Bling lido ${desde}` : 'Bling ainda não lido'
}
function tituloAtualizarLocalizacao(c: Logistica): string {
  return ehCorreios(c.rastreio)
    ? 'Consultar os Correios agora pelo 17track (pode gastar 1 crédito)'
    : 'Buscar o código dos Correios no Bling e consultar o 17track'
}

// Copia a "chave" (assinatura do Status Plataforma, ex. "Pago | Pendente | Programado").
async function copiarChave(c: Logistica) {
  const chave = assinatura(c)
  if (!chave) return
  try {
    await navigator.clipboard.writeText(chave)
    toasts.success('Chave copiada', chave)
  } catch {
    toasts.error('Não foi possível copiar')
  }
}

// Copia o rastreio: na aba Flex fica na coluna Tracken (no Tracken, a busca à
// mão é por ele); nas outras abas, na coluna Localização (18/11/2026).
async function copiarRastreio(c: Logistica) {
  if (!c.rastreio) return
  try {
    await navigator.clipboard.writeText(c.rastreio)
    toasts.success('Rastreio copiado', c.rastreio)
  } catch {
    toasts.error('Não foi possível copiar')
  }
}

// Puxa a assinatura do Meli (8 campos) da API do ML pra uma linha.
const refreshingMeli = ref<Set<string>>(new Set())
async function atualizarMeli(c: Logistica) {
  refreshingMeli.value = new Set(refreshingMeli.value).add(c.id)
  try {
    const updated = await api<Logistica>(`/api/logistica/${c.id}/atualizar-meli`, {
      method: 'POST',
    })
    const i = rows.value.findIndex((r) => r.id === c.id)
    if (i >= 0) rows.value[i] = comTracken(updated, rows.value[i])
    return true
  } catch (e: any) {
    const code = e?.data?.detail?.code || e?.message || 'erro'
    error.value = code
    return false
  } finally {
    const s = new Set(refreshingMeli.value)
    s.delete(c.id)
    refreshingMeli.value = s
  }
}

// Puxa o order_status da Shopee (API v2) pra uma linha.
async function atualizarShopee(c: Logistica) {
  refreshingMeli.value = new Set(refreshingMeli.value).add(c.id)
  try {
    const updated = await api<Logistica>(`/api/logistica/${c.id}/atualizar-shopee`, {
      method: 'POST',
    })
    const i = rows.value.findIndex((r) => r.id === c.id)
    if (i >= 0) rows.value[i] = comTracken(updated, rows.value[i])
    return true
  } catch (e: any) {
    const code = e?.data?.detail?.code || e?.message || 'erro'
    error.value = code
    return false
  } finally {
    const s = new Set(refreshingMeli.value)
    s.delete(c.id)
    refreshingMeli.value = s
  }
}

// Puxa o status do pedido TikTok (Order API 202309) + rastreio pra uma linha.
async function atualizarTiktok(c: Logistica) {
  refreshingMeli.value = new Set(refreshingMeli.value).add(c.id)
  try {
    const updated = await api<Logistica>(`/api/logistica/${c.id}/atualizar-tiktok`, {
      method: 'POST',
    })
    const i = rows.value.findIndex((r) => r.id === c.id)
    if (i >= 0) rows.value[i] = comTracken(updated, rows.value[i])
    return true
  } catch (e: any) {
    const code = e?.data?.detail?.code || e?.message || 'erro'
    error.value = code
    return false
  } finally {
    const s = new Set(refreshingMeli.value)
    s.delete(c.id)
    refreshingMeli.value = s
  }
}

// Botão ⟳ da coluna Localização: consulta os Correios AGORA pelo 17track
// (registra o número se preciso, força a releitura e espera até ~40 s). O
// 17track sozinho só pergunta aos Correios de 6 em 6 a 12 em 12 horas.
const refreshingRastreio = ref<Set<string>>(new Set())
async function atualizarLocalizacao(c: Logistica) {
  refreshingRastreio.value = new Set(refreshingRastreio.value).add(c.id)
  try {
    const r = await api<{ resultado: string; detalhe: string | null; linha: Logistica }>(
      `/api/logistica/${c.id}/atualizar-rastreio`,
      { method: 'POST' },
    )
    const i = rows.value.findIndex((x) => x.id === c.id)
    if (i >= 0) rows.value[i] = comTracken(r.linha, rows.value[i])
    switch (r.resultado) {
      case 'atualizado':
        toasts.success('Localização atualizada', r.linha.localizacao || '')
        break
      case 'consultando':
        toasts.info(
          'Consultando os Correios',
          'O 17track foi acionado agora. A linha atualiza sozinha em instantes.',
        )
        break
      case 'encerrado':
        toasts.info(
          'Rastreio encerrado',
          'O 17track já fechou este rastreio (entregue ou expirado); não virá leitura nova.',
        )
        break
      case 'sem_quota':
        correiosSemSaldo.value = true
        toasts.error('Correios sem saldo no 17track', SEM_SALDO_TEXTO)
        break
      case 'recusado':
        toasts.error('O 17track recusou este número', r.detalhe || 'Confira se o rastreio está certo.')
        break
      case 'sem_rastreio_no_bling':
        toasts.info(
          'Bling ainda sem código',
          'O Bling ainda não tem o código dos Correios deste pedido — confira a etiqueta no Melhor Envio.',
        )
        break
      default:
        toasts.error('17track fora do ar', r.detalhe || 'Tente de novo em instantes.')
    }
  } catch (e: any) {
    const code = e?.data?.detail?.code || e?.message || 'erro'
    if (code === 'logistica_bling_erro') {
      toasts.error('Bling não respondeu', 'Não deu pra ler o pedido no Bling agora. Tente de novo em instantes.')
    } else {
      toasts.error('Não foi possível atualizar a localização', code)
    }
  } finally {
    const s = new Set(refreshingRastreio.value)
    s.delete(c.id)
    refreshingRastreio.value = s
  }
}

// Botão "Suspender entrega" (Amazon Envio próprio, rastreio dos Correios,
// ainda não entregue): pede ao robô (executor local, perfil logado no Melhor
// Envio) que clique em Meus envios › Ações do envio › Suspender entrega.
// Irreversível no Melhor Envio e o frete não volta — por isso a confirmação.
const suspendendo = ref<Set<string>>(new Set())
function podeSuspender(c: Logistica): boolean {
  return (
    canEdit.value &&
    c.amazon_canal === 'proprio' &&
    ehCorreios(c.rastreio) &&
    !c.entregue_em &&
    !['pendente', 'solicitada'].includes(c.suspensao_status || '')
  )
}
function suspensaoResumo(c: Logistica): string {
  if (!c.suspensao_status) return ''
  if (c.suspensao_status === 'pendente') return 'suspensão: na fila do robô'
  if (c.suspensao_status === 'solicitada') return `suspensão solicitada ${fmtQuando(c.suspensao_em)}`
  return `suspensão falhou: ${resumoDetalheRobo(c.suspensao_detalhe)}`
}
// O robô devolve um JSON com o que viu; pra tela basta o motivo.
function resumoDetalheRobo(raw: string | null | undefined): string {
  if (!raw) return 'sem detalhe'
  try {
    const j = JSON.parse(raw)
    return String(j.reason || j.detail || raw).slice(0, 160)
  } catch {
    return raw.slice(0, 160)
  }
}
async function suspenderEntrega(c: Logistica) {
  const ok = window.confirm(
    `Pedir ao Melhor Envio a suspensão da entrega do pedido ${c.pedido_bling || ''} (rastreio ${c.rastreio})?\n\n` +
      'O pacote volta para você quando chegar na agência de destino. No Melhor Envio isso não pode ser desfeito e o frete não é devolvido.',
  )
  if (!ok) return
  suspendendo.value = new Set(suspendendo.value).add(c.id)
  try {
    const updated = await api<Logistica>(`/api/logistica/${c.id}/suspender-entrega`, { method: 'POST' })
    const i = rows.value.findIndex((x) => x.id === c.id)
    if (i >= 0) rows.value[i] = comTracken(updated, rows.value[i])
    // 18/11/2026: o servidor pede direto na API do Melhor Envio e já volta com o
    // resultado; só sem o acesso ao ME ele cai na fila do robô (pendente).
    if (updated.suspensao_status === 'solicitada')
      toasts.success('Suspensão pedida ao Melhor Envio', 'Eles repassam à transportadora; o rastreio dos Correios mostra quando for recebida.')
    else if (updated.suspensao_status === 'falhou')
      toasts.error('O Melhor Envio não aceitou a suspensão', resumoDetalheRobo(updated.suspensao_detalhe))
    else toasts.success('Suspensão enviada ao robô', 'O executor vai clicar no Melhor Envio e a linha mostra o resultado.')
  } catch (e: any) {
    const code = e?.data?.detail?.code || e?.message || 'erro'
    toasts.error('Não foi possível pedir a suspensão', code)
  } finally {
    const s = new Set(suspendendo.value)
    s.delete(c.id)
    suspendendo.value = s
  }
}

// Puxa o pedido Temu (status, prazo de entrega e rastreio) pela Open API.
async function atualizarTemu(c: Logistica) {
  refreshingMeli.value = new Set(refreshingMeli.value).add(c.id)
  try {
    const updated = await api<Logistica>(`/api/logistica/${c.id}/atualizar-temu`, {
      method: 'POST',
    })
    const i = rows.value.findIndex((r) => r.id === c.id)
    if (i >= 0) rows.value[i] = comTracken(updated, rows.value[i])
    return true
  } catch (e: any) {
    error.value = e?.data?.detail?.code || e?.message || 'erro ao consultar a Temu'
    return false
  } finally {
    const s = new Set(refreshingMeli.value)
    s.delete(c.id)
    refreshingMeli.value = s
  }
}

// Puxa o status do pedido Amazon (OrderStatus + EasyShip) pra uma linha.
async function atualizarAmazon(c: Logistica) {
  refreshingMeli.value = new Set(refreshingMeli.value).add(c.id)
  try {
    const updated = await api<Logistica>(`/api/logistica/${c.id}/atualizar-amazon`, {
      method: 'POST',
    })
    const i = rows.value.findIndex((r) => r.id === c.id)
    if (i >= 0) rows.value[i] = comTracken(updated, rows.value[i])
    return true
  } catch (e: any) {
    const code = e?.data?.detail?.code || e?.message || 'erro'
    error.value = code
    return false
  } finally {
    const s = new Set(refreshingMeli.value)
    s.delete(c.id)
    refreshingMeli.value = s
  }
}

// ================= Aba Status =================
type LogisticaStatus = {
  id: string
  plataforma: string | null
  status_plataforma: string | null
  status_atual: string | null
  // Condição: palavras (separadas por ";") que precisam aparecer na Localização
  // do pedido. Vazio = sem condição. Com condição que casa, a regra passa na
  // frente das regras sem condição da mesma chave (backend: logistica_match).
  localizacao_contem: string | null
  alterar_status_bling: string | null
  monitoramento: boolean
  abrir_chamado: boolean
  abrir_reembolso: boolean
  mensagem_chamado: string | null
  mensagem_bling: string | null
  mensagem_threema: string | null
  // O 👤 de antes, congelado (reserva de emergência): quem recebe agora se
  // escolhe em Cadastros › Envios Threema (tarefa 16, F4/C11).
  threema_recipients: string | null
  anexos: Anexo[]
  created_by: string | null
  created_at: string
  updated_at: string
  // M-793: o que o POST/PATCH avisa ("Situação X acrescentada na regra
  // existente (…)") e as regras que saíram por serem iguais a esta.
  avisos?: string[]
  removidas?: string[]
}

type Anexo = {
  id: string
  filename: string
  content_type: string
  size_bytes: number
  created_at: string
}

// Campos de texto editáveis inline (mensagem_chamado usa textarea).
type StatusTextField =
  | 'plataforma'
  | 'status_plataforma'
  | 'localizacao_contem'
  | 'alterar_status_bling'
  | 'mensagem_chamado'
  | 'mensagem_bling'
  | 'mensagem_threema'

const statusRows = ref<LogisticaStatus[]>([])
const statusLoading = ref(false)
const statusError = ref<string | null>(null)
let statusLoaded = false

async function refreshStatus() {
  statusLoading.value = true
  statusError.value = null
  // quem recebe a Mensagem Threema de cada regra (as etiquetas), em paralelo
  void loadThreemaRegras()
  try {
    statusRows.value = await api<LogisticaStatus[]>('/api/logistica/status')
    statusLoaded = true
  } catch (e: any) {
    statusError.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    statusLoading.value = false
  }
}

// Plataforma de uma regra: escolhida numa lista, com os MESMOS rótulos que o
// backend grava em `logistica.plataforma` (o casador compara sem maiúscula, então
// "mercado livre" antigo casa igual). Vazio = geral (vale pra todas).
// As abas que são marketplace e, para quem vê o Flex, "Shopee Flex" e "Mercado
// Livre Flex" (13/11/2026): o pedido Flex casa SÓ a regra Flex — sem ela fica
// vermelho (backend `logistica_match.plataforma_da_regra`). A aba "Flex" em si
// é uma visão (ML + Shopee), não uma plataforma de regra.
// M-767 (11/12/2026): o TEXTO da opção vem do cadastro ("ML", "ML Flex", "Shopee
// Flex"), na ordem do cadastro; o VALOR gravado continua o rótulo de hoje (as 7:
// "Mercado Livre", "Shopee", "Amazon", "TikTok", "Temu", "Mercado Livre Flex",
// "Shopee Flex") — o casador (logistica_match) e os robôs veem as mesmas regras.
const STATUS_PLATAFORMA_BASE: string[] = LOGISTICA_PLATAFORMAS.map((k) => ROTULO_GRAVADO[k])
const STATUS_PLATAFORMA_FLEX: string[] = ['Shopee Flex', 'Mercado Livre Flex']
type OpcaoPlataforma = { value: string; label: string }
// Rótulo gravado (uma das 7) → o que aparece.
const NOME_DA_REGRA = computed(() => {
  const m = new Map<string, string>()
  for (const t of PLATAFORMA_TABS.value) {
    if (t.key === 'flex') continue
    m.set(ROTULO_GRAVADO[t.key], t.label)
    const flex = ROTULO_GRAVADO_FLEX[t.key]
    if (flex) m.set(flex, `${t.label} Flex`)
  }
  return m
})
const STATUS_PLATAFORMA_OPCOES = computed<OpcaoPlataforma[]>(() => {
  const abas = PLATAFORMA_TABS.value.filter((t): t is { key: PlataformaLogistica; label: string } => t.key !== 'flex')
  const base = abas.map((t) => ({ value: ROTULO_GRAVADO[t.key], label: t.label }))
  if (!podeVerFlex.value) return base
  const flex = abas.flatMap((t) => {
    const v = ROTULO_GRAVADO_FLEX[t.key]
    return v ? [{ value: v, label: `${t.label} Flex` }] : []
  })
  return [...base, ...flex]
})
// Só acerta maiúscula/minúscula das 7; NÃO converte apelido nem código (a regra
// antiga não é regravada com outro texto).
function plataformaCanonica(v: string | null | undefined): string {
  const p = (v || '').trim()
  return (
    [...STATUS_PLATAFORMA_BASE, ...STATUS_PLATAFORMA_FLEX].find((o) => o.toLowerCase() === p.toLowerCase()) || p
  )
}
// O nome que aparece para a Plataforma gravada numa regra (cartões, filtro, tabela,
// Juntar): o do cadastro só quando o texto é uma das 7 ("Mercado Livre" → "ML",
// "Mercado Livre Flex" → "ML Flex"); outro texto fica como está, com "(texto
// antigo)" se colidir com um nome do cadastro (não fica igual a outro cartão).
function plataformaRegraNome(v: string | null | undefined): string {
  const p = plataformaCanonica(v)
  if (!p) return ''
  const nome = NOME_DA_REGRA.value.get(p)
  if (nome) return nome
  const k = p.toLowerCase()
  const colide =
    [...NOME_DA_REGRA.value.values()].some((n) => n.toLowerCase() === k) ||
    _plataformas.lista().some((x) => (x.nome || '').trim().toLowerCase() === k)
  return colide ? `${p} (texto antigo)` : p
}
// Valor antigo digitado à mão que não é nenhuma das opções continua na lista com o
// próprio texto (não some da regra sem ninguém ver); "(texto antigo)" se o texto for
// igual ao nome de uma opção (ex.: regra antiga "ML" com o ml chamado "ML").
function opcoesComValorAntigo(opcoes: OpcaoPlataforma[], p: string): OpcaoPlataforma[] {
  if (!p || opcoes.some((o) => o.value === p)) return opcoes
  const nome = NOME_DA_REGRA.value.get(p)
  const colide = opcoes.some((o) => o.label.toLowerCase() === p.toLowerCase())
  return [...opcoes, { value: p, label: nome || (colide ? `${p} (texto antigo)` : p) }]
}
function plataformaOpcoesPara(v: string | null | undefined): OpcaoPlataforma[] {
  return opcoesComValorAntigo(STATUS_PLATAFORMA_OPCOES.value, plataformaCanonica(v))
}
// Novo caso / Editar caso (M-767): a Plataforma vira lista — as 5 das abas (Nome e
// ordem do cadastro), gravando o rótulo de hoje para o caso cair na aba certa. Sem
// as variantes Flex e sem plataforma sem aba (o caso sumiria da tela). O valor antigo
// fora da lista aparece com o próprio texto e só muda se a pessoa escolher.
const casoPlataformaOpcoes = computed<OpcaoPlataforma[]>(() =>
  opcoesComValorAntigo(
    PLATAFORMA_TABS.value
      .filter((t): t is { key: PlataformaLogistica; label: string } => t.key !== 'flex')
      .map((t) => ({ value: ROTULO_GRAVADO[t.key], label: t.label })),
    form.plataforma,
  ),
)
// A Plataforma da regra que vale para o pedido (espelho do backend): o Flex
// usa "Shopee Flex" / "Mercado Livre Flex". Só quem vê o Flex recebe `envio_flex`.
function plataformaRegraDe(c: Logistica): string {
  if (c.envio_flex === true) {
    if (isShopee(c)) return 'Shopee Flex'
    if (isMl(c)) return 'Mercado Livre Flex'
  }
  return c.plataforma || ''
}

// "Status Atual" pode ter VÁRIOS estados do Bling — a regra vale pra qualquer
// um deles. A API guarda/devolve separados por ";" (o mesmo separador do
// backend, `logistica_match.SEPARADOR_STATUS_ATUAL`); os nomes voltam na grafia
// do catálogo pra marcar certo no seletor.
function statusAtuaisDe(v: string | null | undefined): string[] {
  const base = opcoes.value.status_bling_options
  return (v || '')
    .split(';')
    .map((p) => p.trim())
    .filter(Boolean)
    .map((p) => base.find((b) => b.toLowerCase() === p.toLowerCase()) || p)
}

// Filtro por plataforma na aba Status ('' = todas; '__geral__' = regras sem
// plataforma, que valem pra todas). Só filtra a listagem — não muda as regras.
const statusFiltroPlataforma = ref('')
const statusPlataformas = computed(() => {
  const vistos = new Map<string, string>()
  let temGeral = false
  for (const s of statusRows.value) {
    const p = (s.plataforma || '').trim()
    if (!p) {
      temGeral = true
      continue
    }
    const k = p.toLowerCase()
    if (!vistos.has(k)) vistos.set(k, p)
  }
  return { nomes: [...vistos.values()].sort((a, b) => a.localeCompare(b)), temGeral }
})
// Cartões da aba Status (12/11, padrão de Chamados/Conciliação): quantas regras
// por plataforma; clicar filtra (clicar de novo tira o filtro).
const statusCartoes = computed(() => {
  const cont = new Map<string, number>()
  let geral = 0
  for (const s of statusRows.value) {
    const k = (s.plataforma || '').trim().toLowerCase()
    if (k) cont.set(k, (cont.get(k) || 0) + 1)
    else geral++
  }
  const out = [{ k: '', label: 'Todas as regras', n: statusRows.value.length }]
  for (const nome of statusPlataformas.value.nomes) {
    out.push({ k: nome.toLowerCase(), label: plataformaRegraNome(nome) || nome, n: cont.get(nome.toLowerCase()) || 0 })
  }
  if (geral) out.push({ k: '__geral__', label: 'Geral (sem plataforma)', n: geral })
  return out
})
// Busca pela chave (Status Plataforma) — dá pra colar a chave copiada do painel
// e conferir se a regra existe cadastrada letra por letra.
const statusBusca = ref('')
const statusRowsFiltradas = computed(() => {
  const f = statusFiltroPlataforma.value
  const q = statusBusca.value.trim().toLowerCase()
  let rows = statusRows.value
  if (f === '__geral__') rows = rows.filter((s) => !(s.plataforma || '').trim())
  else if (f) rows = rows.filter((s) => (s.plataforma || '').trim().toLowerCase() === f)
  if (q) rows = rows.filter((s) => (s.status_plataforma || '').toLowerCase().includes(q))
  return rows
})

// Palavras da condição "Localização contém" (mesmo separador do backend).
function palavrasLocalizacao(v: string | null | undefined): string[] {
  return (v || '').split(';').map((p) => p.trim()).filter(Boolean)
}
const LOCALIZACAO_CONTEM_TITLE =
  'A regra só vale quando a Localização do pedido tem uma destas palavras (sem diferenciar maiúscula nem acento; separe por ";"). ' +
  'Quando casa, ela passa na frente das regras sem condição do mesmo Status Plataforma, só nos Status Atual que ela lista; ' +
  'nos outros, a regra sem condição continua valendo. Vazio = sem condição. ' +
  'Nas regras Flex (Shopee Flex / Mercado Livre Flex) vale o que a coluna Tracken mostra (status e último evento da transportadora).'

watch(tab, (t) => {
  // Notas fiscais: o painel carrega os envios dele (nada da Logística).
  if (t === 'notas') return
  if (t === 'status') {
    if (!statusLoaded) refreshStatus()
  } else {
    // Troca de aba de marketplace → recarrega os pedidos daquela plataforma.
    page.value = 1
    refresh()
  }
  raioId.value = null
  cartaoFiltro.value = 'all'
})

// ---- Atualização automática (30s) ----
// A recarga e os crons atualizam o BANCO de todo mundo, mas cada navegador só
// mostrava a foto de quando a página abriu — quem não clicou em Recarregar
// ficava vendo dado velho. Este timer repuxa a aba ativa a cada 30s pra tela
// de TODOS ficar sempre atualizada sozinha. Ele NÃO roda o motor (isso segue
// só no botão Recarregar): apenas relê o que já está no banco. Pula quando a
// aba do navegador está em segundo plano, quando já tem busca/ação em
// andamento e quando há modal ou edição aberta, pra não atropelar o que a
// pessoa está digitando.
const AUTO_REFRESH_MS = 30000
let autoRefreshTimer: ReturnType<typeof setInterval> | null = null

function autoRefreshTick() {
  if (tab.value === 'notas') return
  if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return
  if (recarregando.value || modalOpen.value || informarOpen.value || informarAmazonOpen.value || mensagensClienteOpen.value) return
  // Alguma ação por linha em andamento (enviar chamado, aplicar no Bling,
  // atualizar status, salvar campo da aba Status)? Deixa pro próximo tick.
  if (
    refreshingMeli.value.size > 0 ||
    refreshingRastreio.value.size > 0 ||
    suspendendo.value.size > 0 ||
    sendingChamado.value.size > 0 ||
    aplicandoBling.value.size > 0 ||
    aplicandoStatus.value.size > 0 ||
    statusBusy.value.size > 0
  )
    return
  if (tab.value === 'status') {
    if (statusLoading.value || editing.value || showStatusForm.value) return
    refreshStatus()
  } else {
    if (loading.value) return
    refresh()
  }
}

// Pré-carrega a aba Status pra ela abrir instantânea (o vermelho do painel
// NÃO depende mais dela: vem pronto do backend em acao_match).
onMounted(() => {
  // Só Notas fiscais (sem a Logística): nada das abas da Logística carrega.
  if (!podeLogistica.value) return
  // `?tab=…&q=…` na URL: é assim que a ocorrência do robô "Ocorrência grave
  // nos Correios" (Ouvidoria › Robôs) abre a aba do pedido já filtrada, em vez
  // de largar a pessoa na aba ML sem filtro. Aba desconhecida (uma plataforma
  // que ainda não tem aba aqui) é ignorada — a busca vale do mesmo jeito.
  const query = useRoute().query
  const tabQuery = typeof query.tab === 'string' ? query.tab : ''
  const buscaQuery = typeof query.q === 'string' ? query.q : ''
  // A aba Flex só abre pelo link depois de saber se a pessoa vê o Flex.
  if (tabQuery === 'status' || PLATAFORMA_TABS.value.some((t) => t.key === tabQuery && t.key !== 'flex')) {
    tab.value = tabQuery as PlataformaTab | 'status'
  }
  if (buscaQuery) search.value = buscaQuery
  // `&sub=proprio`: a ocorrência do "Vigia Robô Melhor Envio" é de Envio
  // próprio — abre a aba Amazon já com o filtro Envio = Envio próprio.
  if (query.sub === 'proprio' || query.sub === 'dba') amazonEnvioFilter.value = query.sub
  // `?tab=flex&sub=anuncios`: abre direto a tela dos anúncios Flex.
  if (query.sub === 'anuncios' || query.sub === 'pedidos') flexSub.value = query.sub
  if (!statusLoaded) refreshStatus()
  carregarStatusCorreios()
  flexMontado = true
  verificarFlex().then((ve) => {
    if (!ve) return
    if (tabQuery === 'flex') tab.value = 'flex'
    else carregarResumoFlex()
  })
  autoRefreshTimer = setInterval(autoRefreshTick, AUTO_REFRESH_MS)
})

onBeforeUnmount(() => {
  if (autoRefreshTimer) clearInterval(autoRefreshTimer)
  autoRefreshTimer = null
})

function normKey(s: string | null | undefined): string {
  return (s || '').trim().toLowerCase()
}
// Vermelho: a linha tem chave (Status Plataforma) mas NENHUMA regra da aba
// Status vale pra COMBINAÇÃO real dela (chave + plataforma + situação atual no
// Bling) — regra de outra plataforma ou de outro estado não conta. É o backend
// quem decide (acao_match), com o MESMO casador que executa as ações. Linha já
// resolvida (só aparece no "Mostrar tudo") não pinta: não há decisão pendente.
function precisaAtencao(c: Logistica): boolean {
  return !!normKey(assinatura(c)) && !c.acao_match && !c.acao_resolvido
}

// ---- Edição inline (uma célula por vez) ----
const editing = ref<{ id: string; field: StatusTextField } | null>(null)
const editValue = ref('')
const statusBusy = ref<Set<string>>(new Set())

function isEditing(s: LogisticaStatus, field: StatusTextField) {
  return editing.value?.id === s.id && editing.value?.field === field
}

function startEdit(s: LogisticaStatus, field: StatusTextField) {
  if (!canEdit.value || isEditing(s, field)) return
  editing.value = { id: s.id, field }
  editValue.value =
    field === 'plataforma' ? plataformaCanonica(s.plataforma) : (s[field] as string | null) || ''
}

function cancelEdit() {
  editing.value = null
}

function setStatusBusy(id: string, on: boolean) {
  const next = new Set(statusBusy.value)
  if (on) next.add(id)
  else next.delete(id)
  statusBusy.value = next
}

// M-793: o servidor junta sozinho a regra que ficou igual a outra (fica a mais
// antiga, com as Situações das duas) e barra com 409 a que contradiz outra —
// a frase do servidor (detail.message) é o que aparece, não o código.
function erroDaRegra(e: any): string {
  return e?.data?.detail?.message || e?.data?.detail?.code || e?.message || 'erro'
}

function mostrarAvisosDaRegra(avisos: string[] | undefined) {
  if (avisos?.length) toasts.info('Regra gravada', avisos.join(' '))
}

// Relê as regras depois de gravar (a junção pode ter tirado uma e mudado a
// Situação de outra), sem o "carregando" da lista.
let releituraRegrasSeq = 0
// M-793: a edição recusada (409) redesenha a linha: o :checked / :value igual ao
// de antes não volta sozinho a caixinha clicada nem o texto digitado.
const statusLinhaVersao = ref<Record<string, number>>({})
async function relerRegras() {
  const meu = ++releituraRegrasSeq
  try {
    const rows = await api<LogisticaStatus[]>('/api/logistica/status')
    if (meu === releituraRegrasSeq) statusRows.value = rows
  } catch (e: any) {
    statusError.value = erroDaRegra(e)
  }
}

async function patchStatusField(id: string, body: Record<string, unknown>) {
  setStatusBusy(id, true)
  statusError.value = null
  try {
    const updated = await api<LogisticaStatus>(`/api/logistica/status/${id}`, {
      method: 'PATCH',
      body,
    })
    const i = statusRows.value.findIndex((r) => r.id === id)
    if (i >= 0) {
      // M-793: juntou e quem ficou foi outra (a mais antiga) — esta linha sai; a
      // que ficou já está na lista (a releitura abaixo põe as Situações dela).
      if (updated.id !== id && statusRows.value.some((r) => r.id === updated.id)) statusRows.value.splice(i, 1)
      else statusRows.value[i] = updated
    }
    mostrarAvisosDaRegra(updated.avisos)
    await relerRegras()
  } catch (e: any) {
    statusError.value = erroDaRegra(e)
    // A caixinha clicada (ou o texto) volta ao que está gravado: nada gravou.
    await relerRegras()
    statusLinhaVersao.value = { ...statusLinhaVersao.value, [id]: (statusLinhaVersao.value[id] || 0) + 1 }
  } finally {
    setStatusBusy(id, false)
  }
}

async function commitEdit(s: LogisticaStatus) {
  if (!editing.value) return
  const field = editing.value.field
  const val = editValue.value.trim()
  editing.value = null
  const cur = (s[field] as string | null) || ''
  if (val === cur) return
  await patchStatusField(s.id, { [field]: val || null })
}

async function toggleStatusBool(
  s: LogisticaStatus,
  field: 'monitoramento' | 'abrir_chamado' | 'abrir_reembolso',
) {
  if (!canEdit.value) return
  await patchStatusField(s.id, { [field]: !s[field] })
}

// ---- Modal "Novo status" ----
const showStatusForm = ref(false)
const statusSaving = ref(false)
// O 409 da regra que contradiz outra aparece dentro do modal (M-793).
const statusFormErro = ref<string | null>(null)
const statusForm = ref({
  plataforma: '',
  status_plataforma: '',
  status_atual: [] as string[],
  localizacao_contem: '',
  alterar_status_bling: '',
  monitoramento: false,
  abrir_chamado: false,
  abrir_reembolso: false,
  mensagem_chamado: '',
  mensagem_bling: '',
  mensagem_threema: '',
})

function openStatusForm() {
  statusForm.value = {
    plataforma: '',
    status_plataforma: '',
    status_atual: [],
    localizacao_contem: '',
    alterar_status_bling: '',
    monitoramento: false,
    abrir_chamado: false,
    abrir_reembolso: false,
    mensagem_chamado: '',
    mensagem_bling: '',
    mensagem_threema: '',
  }
  statusFormErro.value = null
  showStatusForm.value = true
}

async function saveStatusForm() {
  statusSaving.value = true
  statusError.value = null
  statusFormErro.value = null
  try {
    const f = statusForm.value
    const created = await api<LogisticaStatus>('/api/logistica/status', {
      method: 'POST',
      body: {
        plataforma: f.plataforma.trim() || null,
        status_plataforma: f.status_plataforma.trim() || null,
        status_atual: f.status_atual,
        localizacao_contem: f.localizacao_contem.trim() || null,
        alterar_status_bling: f.alterar_status_bling.trim() || null,
        monitoramento: f.monitoramento,
        abrir_chamado: f.abrir_chamado,
        abrir_reembolso: f.abrir_reembolso,
        mensagem_chamado: f.mensagem_chamado.trim() || null,
        mensagem_bling: f.mensagem_bling.trim() || null,
        mensagem_threema: f.mensagem_threema.trim() || null,
      },
    })
    // A resposta é a regra que ficou: a nova ou, se ela era igual a outra, a
    // mais antiga com as Situações das duas (M-793).
    if (!statusRows.value.some((r) => r.id === created.id)) statusRows.value.unshift(created)
    showStatusForm.value = false
    mostrarAvisosDaRegra(created.avisos)
    await relerRegras()
  } catch (e: any) {
    statusFormErro.value = erroDaRegra(e)
  } finally {
    statusSaving.value = false
  }
}

// ---- Incluir e excluir várias regras (M-560) ----
// M-560 (06/12/2026, pedido do dono; regra 18 do PADRAO-ESTETICO): saiu a coluna Ações (a
// lixeira de cada regra, com "Remover este status?") e a aba usa a peça comum de seleção da
// M-550 (composables/useSelecaoLote.ts): caixinha na frente de cada regra (tabela e cartões do
// celular), "+ Incluir" na barra depois do Atualizar (no lugar do "novo status": abre o mesmo
// "Novo status") e, à direita dos filtros, Selecionar todos | lixeira | "261 regras · 0
// selecionadas" ×. A lixeira remove as marcadas pela rota de lote
// (POST /api/logistica/status/excluir-varios), que faz em CADA regra a remoção de hoje (a do
// DELETE de uma). A remoção de hoje não confere uso, então a janela não tem detalhe por regra.
// A mesma permissão de hoje (logistica:edit). O total é o das regras com o chip/Plataforma e a
// busca de agora; trocar o chip, a Plataforma, a busca ou a aba e o Atualizar limpam a seleção
// (a releitura automática de 30 s e a do fim da lixeira não limpam).
const DICA_SEM_EDITAR = 'Sem permissão para editar a Logística'
// "Shopee · TESTE-XYZ-1" — como a tabela mostra a Plataforma e o Status Plataforma.
function nomeDaRegra(s: LogisticaStatus): string {
  return `${plataformaRegraNome(s.plataforma) || 'Geral'} · ${s.status_plataforma || '—'}`
}
const rotaRegras = rotaDeLote<LogisticaStatus>({ api, url: '/api/logistica/status/excluir-varios', idDe: (s) => s.id })
const selecaoStatus = useSelecaoLote<LogisticaStatus>({
  itens: statusRowsFiltradas,
  idDe: (s) => s.id,
  nomeDe: nomeDaRegra,
  singular: 'regra',
  plural: 'regras',
  genero: 'a', // "261 regras · 0 selecionadas"
  limparAo: [statusFiltroPlataforma, statusBusca, tab],
  excluir: {
    pode: canEdit,
    dica: DICA_SEM_EDITAR,
    frase: (l) => (l.length === 1 ? '1 regra será removida:' : `${numeroLote(l.length)} regras serão removidas:`),
    botao: 'Remover',
    verbo: 'removid', // "1 removida", "2 removidas"
    andando: 'Removendo',
    lote: rotaRegras.lote,
  },
  aoTerminar: () => refreshStatus(),
})
// O Atualizar da aba Status limpa a seleção (a releitura automática não).
function atualizarStatus() {
  selecaoStatus.limpar()
  void refreshStatus()
}

// ---- Mensagem Threema (notifica as pessoas do problema) ----
// Quem recebe a Mensagem de cada regra vem de Cadastros › Envios Threema
// (tarefa 16, F4/C11 — "só ADM altera quem recebe", decisão do dono em
// 23/11): a lista própria da regra ou a padrão do envio. O 👤 virou etiquetas
// de leitura (com o link da regra para o admin) e o "Enviar" mostra para quem
// vai, sem escolha avulsa; quem tem logistica:edit continua mandando.
const threemaRegras = ref<QuemRecebeRegras | null>(null)
let threemaRegrasSeq = 0
async function loadThreemaRegras() {
  const meu = ++threemaRegrasSeq
  try {
    const q = await api<QuemRecebeRegras>(
      `/api/threema/envios/${CHAVE_MENSAGEM_REGRA}/quem-recebe/regras`,
    )
    if (meu === threemaRegrasSeq) threemaRegras.value = q
  } catch {
    // sem a lista, as etiquetas mostram "—" e o servidor decide ao mandar
    if (meu === threemaRegrasSeq) threemaRegras.value = null
  }
}

const threemaModal = reactive({
  open: false,
  status: null as LogisticaStatus | null,
  sending: false,
})
// Quem recebe a regra do modal (null = não carregou: o servidor decide).
const threemaQuemDoModal = computed(() =>
  threemaModal.status ? quemRecebeDaRegra(threemaRegras.value, threemaModal.status.id) : null,
)
// "Vai para: A, B (lista própria da regra)" do modal de envio (na
// configuração antiga, "👤 de antes" / "lista do servidor").
const threemaVaiPara = computed(() =>
  threemaModal.status ? textoVaiPara(threemaQuemDoModal.value) : null,
)

async function enviarThreema(s: LogisticaStatus) {
  if (!s.mensagem_threema) return
  threemaModal.status = s
  threemaModal.open = true
  // a lista pode ter mudado no Cadastro desde que a aba abriu
  await loadThreemaRegras()
}

// O que o servidor recusou, em frase (o "sem ninguém" traz a frase dele).
function erroThreema(e: any): string {
  const d = e?.data?.detail
  return d?.message || d?.code || e?.message || 'erro'
}

async function confirmarThreemaModal() {
  const s = threemaModal.status
  if (!s) return
  threemaModal.sending = true
  setStatusBusy(s.id, true)
  statusError.value = null
  try {
    const r = await api<{ sent: string[]; failed: string[]; avisos?: string[] }>(
      `/api/logistica/status/${s.id}/enviar-threema`,
      { method: 'POST' },
    )
    if (r.failed.length) {
      toasts.error(`Enviado a ${r.sent.length}, falhou ${r.failed.length}`, r.failed.join(', '))
    } else {
      toasts.success('Mensagem Threema enviada', `${r.sent.length} destinatário(s)`)
    }
    threemaModal.open = false
  } catch (e: any) {
    statusError.value = e?.data?.detail?.code || e?.message || 'erro'
    toasts.error('Não foi possível enviar', erroThreema(e))
    // ninguém para receber: a lista mudou — recarrega as etiquetas
    void loadThreemaRegras()
  } finally {
    threemaModal.sending = false
    setStatusBusy(s.id, false)
  }
}

// Enviar Threema a partir de uma LINHA do marketplace (aba Amazon/Shopee/etc):
// o servidor acha a regra casada (coligação), injeta Pedido/Loja da própria
// linha e manda para quem recebe a regra em Cadastros › Envios Threema.
async function enviarThreemaPedido(c: Logistica) {
  if (!confirm(`Enviar aviso Threema do pedido ${c.pedido_marketplace || c.pedido_bling || ''} (conta ${c.plataforma || '—'})?\nVai para quem recebe a regra em Cadastros › Threema.`)) return
  refreshingMeli.value = new Set(refreshingMeli.value).add(c.id)
  try {
    const r = await api<{ sent: string[]; failed: string[] }>(
      `/api/logistica/${c.id}/enviar-threema`,
      { method: 'POST' },
    )
    if (r.failed.length) {
      toasts.error(`Enviado a ${r.sent.length}, falhou ${r.failed.length}`, r.failed.join(', '))
    } else {
      toasts.success('Mensagem Threema enviada', `${r.sent.length} destinatário(s)`)
    }
    // Enviou → o aviso foi feito: o pedido resolve e some do painel.
    if (r.sent.length) await refresh()
  } catch (e: any) {
    toasts.error('Não foi possível enviar', erroThreema(e))
  } finally {
    const s = new Set(refreshingMeli.value)
    s.delete(c.id)
    refreshingMeli.value = s
  }
}

// Botãozinho ⟳ ao lado de "✉ cliente: …" (coluna Entregar até): manda DE NOVO
// a mesma mensagem pro comprador daquele pedido — Vinicius, 22/09/2026: "vai
// que não enviou, eu aperto o botão". É o mesmo caminho do "Mandar para o
// comprador de um pedido" do modal Mensagens ao cliente: chega no cliente de
// verdade, por isso pergunta antes. O cartão de rastreio vai junto, remontado
// na hora (o histórico dos Correios pode ter andado desde a primeira vez).
const ERRO_MENSAGEM_CLIENTE: Record<string, string> = {
  admin_only: 'Só administradores mandam mensagem ao comprador.',
  envio_desligado: 'O envio está desligado no servidor: a Amazon descartaria a mensagem.',
  pedido_nao_encontrado: 'Não achei esse pedido Bling na aba Amazon.',
  pedido_nao_e_envio_proprio: 'Esse pedido não é de Envio próprio — só eles recebem mensagem nossa.',
  pedido_sem_email_do_comprador: 'Esse pedido não tem o endereço de retransmissão da Amazon.',
  email_falhou: 'O servidor de e-mail não respondeu. Tente de novo em instantes.',
  evento_desconhecido: 'Evento inválido.',
}
const reenviandoMensagem = ref<Set<string>>(new Set())
function chaveMensagem(c: Logistica, evento: string) {
  return `${c.id}:${evento}`
}
async function reenviarMensagemCliente(c: Logistica, m: { evento: string; evento_label: string }) {
  const pedido = (c.pedido_bling || '').trim()
  if (!pedido) {
    toasts.error('Sem número do pedido Bling', 'não dá pra reenviar por aqui')
    return
  }
  const ok = window.confirm(
    `Enviar de novo "${m.evento_label}" ao comprador do pedido ${c.pedido_marketplace || pedido}?\n\n` +
      'A mensagem chega no cliente de verdade, com o cartão de rastreio — não é teste. ' +
      'Para só conferir o texto, use "Enviar teste" no modal Mensagens ao cliente.',
  )
  if (!ok) return
  const chave = chaveMensagem(c, m.evento)
  reenviandoMensagem.value = new Set(reenviandoMensagem.value).add(chave)
  try {
    const r = await api<{ destinatario: string; cartao: boolean }>(
      `/api/logistica/mensagens-cliente/${m.evento}/enviar-agora`,
      { method: 'POST', body: { pedido_bling: pedido } },
    )
    toasts.success(
      'Mensagem enviada de novo',
      `${r.destinatario}${r.cartao ? ' · com o cartão de rastreio' : ' · sem o cartão (o 17track não tem evento desse rastreio)'}`,
    )
    await refresh()
  } catch (e: any) {
    const code = e?.data?.detail?.code || ''
    toasts.error(
      'Não foi possível enviar',
      ERRO_MENSAGEM_CLIENTE[code] || 'Não consegui enviar. Recarregue a página e tente de novo.',
    )
  } finally {
    const s = new Set(reenviandoMensagem.value)
    s.delete(chave)
    reenviandoMensagem.value = s
  }
}

// ---- Incluir e remover vários casos (M-580) ----
// M-580 (07/12/2026, pedido do dono; regra 18 do PADRAO-ESTETICO): saiu o "remover" da janela do
// caso (com "Remover este caso?") e os Casos das abas Mercado Livre, Shopee, Amazon, TikTok, Temu
// e Flex usam a peça comum de seleção da M-550 (composables/useSelecaoLote.ts): caixinha na frente
// de cada caso (1ª coluna da tabela, cabeçalho vazio, e cartões do celular), "+ Incluir" na barra
// depois do Atualizar (no lugar do "novo caso": abre o mesmo "Novo caso") e, à direita dos
// filtros, Selecionar todos | lixeira | "6 casos · 0 selecionados" ×. A linha abre o Raio-X (e o
// cartão do celular, o "Editar caso") como hoje; a caixinha só marca. A lixeira remove do
// acompanhamento os marcados pela rota de lote (POST /api/logistica/excluir-varios), que faz em
// CADA caso a remoção de hoje (a do DELETE de um: a mesma permissão, a mesma cerca da equipe, os
// mesmos efeitos). A janela mostra o chamado ligado a cada caso ("com chamado N" / "sem chamado",
// do servidor: o "só conferir" da mesma rota) e o Remover só liga quando ele chega. A mesma
// permissão de hoje (logistica:edit; não há permissão própria de remover). O total é o dos casos
// com a aba, o cartão, os filtros e a busca de agora (todas as páginas); "Selecionar todos" marca
// os da página. Trocar a aba, o cartão, um filtro, a busca ou a página e o Atualizar limpam a
// seleção (a releitura automática de 30 s e a do fim da lixeira não limpam): nunca remove caso
// escondido.
// O que a remoção de hoje faz com o pedido e o chamado (routers/logistica._remover_caso): só a
// linha do acompanhamento sai; o pedido e o chamado da aba Chamados ficam; a importação
// (services/logistica_ingest: 60 dias, menos Cancelado/Resolvido/Perdimento) põe de volta o pedido
// vivo, sem as anotações do caso.
const EFEITO_REMOVER_CASO =
  'O pedido do cliente e o chamado ligado não mudam. Se o pedido é dos últimos 60 dias e não está Cancelado, Resolvido ou Perdimento, o robô o põe de volta na lista na próxima rodada, sem as anotações do caso.'
// "05/12/2026 · 2000012345678 · inova" — data · Nº na plataforma · conta.
function nomeDoCaso(c: Logistica): string {
  return `${fmtDate(c.data)} · ${(c.pedido_marketplace || '').trim() || '—'} · ${(c.conta || '').trim() || '—'}`
}
const rotaCasos = rotaDeLote<Logistica>({ api, url: '/api/logistica/excluir-varios', idDe: (c) => c.id })
const selecaoCasos = useSelecaoLote<Logistica>({
  itens: pagedRows,
  idDe: (c) => c.id,
  nomeDe: nomeDoCaso,
  singular: 'caso',
  plural: 'casos',
  genero: 'o', // "6 casos · 0 selecionados"
  total: () => filteredRows.value.length,
  limparAo: [
    tab, flexSub, cartaoFiltro, statusBlingFilter, contaFilter, search, dataInicioFilter, dataFimFilter,
    amazonEnvioFilter, flexPlataformaFilter, mostrarTudo, page,
  ],
  excluir: {
    rotulo: 'Remover', // "Remover selecionados", o botão "Remover", "2 removidos", "Removendo…"
    pode: canEdit,
    dica: DICA_SEM_EDITAR,
    frase: (l) => (l.length === 1 ? '1 caso será removido do acompanhamento:' : `${numeroLote(l.length)} casos serão removidos do acompanhamento:`),
    detalhe: rotaCasos.detalhe, // "com chamado N" / "sem chamado"
    lote: rotaCasos.lote,
  },
  aoTerminar: () => refresh(),
})
// O Atualizar dos Casos limpa a seleção e faz o de hoje (a releitura automática não limpa).
async function atualizarCasos() {
  selecaoCasos.limpar()
  await recarregar()
}

// ---- Anexos de imagem na "Mensagem do Chamado" ----
function anexoUrl(id: string) {
  // Relativo → o cookie de sessão vai junto no <img src>/<a href>.
  return `/api/logistica/anexos/${id}`
}

async function uploadAnexo(s: LogisticaStatus, ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = '' // permite re-selecionar o mesmo arquivo
  if (!file) return
  setStatusBusy(s.id, true)
  statusError.value = null
  try {
    const fd = new FormData()
    fd.append('file', file)
    const anexo = await api<Anexo & { status_id?: string; removidas?: string[]; avisos?: string[] }>(
      `/api/logistica/status/${s.id}/anexos`,
      { method: 'POST', body: fd },
    )
    if (!Array.isArray(s.anexos)) s.anexos = []
    s.anexos.push(anexo)
    // M-793: a imagem conta nas ações — a regra pode ter se juntado a outra.
    if (anexo.removidas?.length) {
      mostrarAvisosDaRegra(anexo.avisos)
      await relerRegras()
    }
  } catch (e: any) {
    statusError.value = erroDaRegra(e)
  } finally {
    setStatusBusy(s.id, false)
  }
}

async function removeAnexo(s: LogisticaStatus, anexoId: string) {
  if (!confirm('Remover esta imagem?')) return
  setStatusBusy(s.id, true)
  statusError.value = null
  try {
    await api(`/api/logistica/anexos/${anexoId}`, { method: 'DELETE' })
    s.anexos = (s.anexos || []).filter((a) => a.id !== anexoId)
    // M-793: sem a imagem a regra pode ter ficado igual a outra e se juntado.
    await relerRegras()
  } catch (e: any) {
    statusError.value = erroDaRegra(e)
  } finally {
    setStatusBusy(s.id, false)
  }
}

// ---- Enviar chamado direto pro ML (aba Mercado Livre) ----
const CHAMADO_ERROS: Record<string, string> = {
  logistica_sem_mensagem_chamado:
    'Sem regra na aba Status que case com o Status Plataforma deste pedido — cadastre a mensagem do chamado.',
  logistica_nao_ml: 'Só pedidos do Mercado Livre.',
  logistica_sem_pedido: 'Pedido sem número de marketplace.',
  logistica_sem_integracao: 'Conta sem integração ML configurada.',
  logistica_sem_reclamacao:
    'Pedido sem reclamação aberta pelo comprador — só dá pra abrir chamado no painel do Mercado Livre.',
  logistica_reclamacao_encerrada: 'Reclamação já encerrada no Mercado Livre.',
  logistica_reclamacao_sem_acao:
    'O Mercado Livre não liberou falar com o mediador neste chamado.',
  encaminhado_ao_robo:
    'Encaminhado ao robô (aba Chamados, canal robô): no Mercado Livre pelo formulário de ajuda, na TikTok e na Shopee pelo Seller Center. O protocolo volta pra cá quando abrir.',
  chamado_manual_na_aba:
    'Já existe chamado deste pedido registrado à mão na aba Chamados, ainda sem protocolo — preencha o nº lá e ele aparece aqui.',
  chamado_resolvido_na_aba: 'O chamado deste pedido foi encerrado na aba Chamados sem protocolo — nada a abrir.',
  chamado_de_outra_origem:
    'Já existe chamado aberto deste pedido em outra aba (Devoluções/Vendas/Margem) — o robô não abre um segundo.',
  robo_sem_protocolo:
    'O robô disse que abriu, mas não trouxe o nº do chamado — confira na aba Chamados e preencha o protocolo.',
}
const sendingChamado = ref<Set<string>>(new Set())
// Coluna Chamado sem protocolo na linha: o que a aba Chamados diz do pedido.
// Aberto sem nº = alguém ainda precisa abrir na plataforma (Amazon: SAFE-T no
// Seller Center); aberto com nº = já foi (o motor copia o nº pra linha em até
// 5 min); encerrado = fechado na aba. Vazio = nunca teve ticket.
function chamadoAbaResumo(c: Logistica): { texto: string; tom: 'pendente' | 'ok' | 'encerrado' } | null {
  if (c.chamado || !c.chamado_aba) return null
  const t = c.chamado_aba
  const quando = t.data ? fmtDia(t.data) : fmtQuando(t.created_at)
  const desde = quando ? ` desde ${quando}` : ''
  if (!t.resolvido) {
    if (t.chamado) return { texto: `${t.chamado} (aba Chamados)`, tom: 'ok' }
    if (t.canal === 'robo') return { texto: `pendente: robô abrindo${desde}`, tom: 'pendente' }
    const oque = isAmazon(c) ? 'abrir SAFE-T' : 'abrir chamado'
    return { texto: `pendente: ${oque}${desde} (aba Chamados)`, tom: 'pendente' }
  }
  if (t.chamado) return { texto: `${t.chamado} · encerrado na aba Chamados`, tom: 'encerrado' }
  return { texto: `encerrado na aba Chamados sem nº${desde}`, tom: 'encerrado' }
}
// O motor tentou abrir sozinho e o ML recusou: mostra o motivo (mesma tabela
// de erros do botão) e quando foi — o robô tenta de novo em 6 h.
function chamadoAutoAviso(c: Logistica): string | null {
  if (c.chamado || !c.chamado_auto_erro) return null
  const motivo = CHAMADO_ERROS[c.chamado_auto_erro] || c.chamado_auto_erro
  const quando = c.chamado_auto_at ? ` (robô tentou ${fmtDataHora(c.chamado_auto_at)})` : ''
  return `${motivo}${quando}`
}
async function enviarChamado(c: Logistica) {
  if (
    !confirm(
      'Isto abre a mediação do Mercado Livre nesta reclamação (o ML entra como mediador — ação irreversível) e manda a mensagem da regra pro ML. Continuar?',
    )
  )
    return
  sendingChamado.value = new Set(sendingChamado.value).add(c.id)
  error.value = null
  try {
    const updated = await api<Logistica>(`/api/logistica/${c.id}/enviar-chamado`, {
      method: 'POST',
    })
    const i = rows.value.findIndex((r) => r.id === c.id)
    if (i >= 0) rows.value[i] = comTracken(updated, rows.value[i])
  } catch (e: any) {
    const code = e?.data?.detail?.code
    error.value =
      (code && CHAMADO_ERROS[code]) ||
      e?.data?.detail?.erro ||
      code ||
      e?.message ||
      'erro'
  } finally {
    const s = new Set(sendingChamado.value)
    s.delete(c.id)
    sendingChamado.value = s
  }
}

// ---- Botão "Não conseguiu entregar" (aba Flex, Vinicius 16/11/2026) ----
// Abre o chamado na loja (aba Chamados → a IA de Chamado abre no ML pelo Fale
// conosco; na Shopee vai com instrução pra ela abrir pelo Assistente do
// Vendedor) e manda a mensagem ao cliente (chat da Shopee / pós-venda do ML).
// A pessoa confere e edita os dois textos antes; nada sai sozinho.
type FlexNaoEntreguePreview = {
  plataforma: 'ml' | 'shopee'
  plataforma_label: string
  canal_mensagem: string
  limite_cliente: number | null
  cliente_nome: string | null
  motivo: string | null
  tentativa_em: string | null
  tentativas: number
  texto_chamado: string
  texto_cliente: string
  chamado_acao: 'aberto' | 'acrescentado' | 'instrucao'
  chamado_id: string | null
  avisos: Array<{ em: string; texto: string }>
}
type FlexNaoEntregueResposta = {
  linha: Logistica
  chamado_id: string
  chamado_acao: 'aberto' | 'acrescentado' | 'instrucao'
  mensagem_status: 'enviada' | 'falhou' | 'incerta' | 'nao_pedida'
  mensagem_erro: string | null
}
const FLEX_NAO_ENTREGUE_ERROS: Record<string, string> = {
  nao_e_flex: 'Este pedido não é Flex do Mercado Livre ou da Shopee.',
  sem_texto_chamado: 'Escreva o texto do chamado.',
  sem_texto_cliente: 'Escreva a mensagem ao cliente (ou desmarque o envio).',
  texto_grande_demais: 'Texto grande demais.',
  texto_cliente_ml_grande: 'No Mercado Livre a mensagem ao cliente tem no máximo 350 letras.',
  texto_cliente_ml_caractere: 'O Mercado Livre não aceita emoji e alguns símbolos na mensagem ao cliente.',
}
const naoEntregue = reactive({
  open: false,
  linha: null as Logistica | null,
  carregando: false,
  enviando: false,
  erro: '' as string,
  preview: null as FlexNaoEntreguePreview | null,
  textoChamado: '',
  textoCliente: '',
  mandarMensagem: true,
})
// Pedido que o Tracken já deu como entregue não mostra o botão.
function podeNaoEntregue(c: Logistica): boolean {
  return canEdit.value && podeVerFlex.value && c.envio_flex === true && (isMl(c) || isShopee(c)) && !!c.pedido_marketplace && !c.tracken?.entregue_em
}
// Só os caracteres que a mensagem pós-venda do ML aceita (ISO-8859-1). Travessão,
// aspas curvas e reticências o servidor troca pelos simples (normalizar_ml).
const ML_TROCAS: Record<string, string> = {
  '\u2014': '-', '\u2013': '-', '\u2012': '-', '\u2011': '-', '\u2010': '-', '\u2212': '-',
  '\u201c': '"', '\u201d': '"', '\u201e': '"', '\u2018': "'", '\u2019': "'", '\u201a': "'",
  '\u2026': '...', '\u2022': '-', '\u200b': '', '\u202f': ' ',
}
function normalizarMl(t: string): string {
  return [...t].map((ch) => ML_TROCAS[ch] ?? ch).join('')
}
function soLatin1(t: string): boolean {
  return [...t].every((ch) => (ch.codePointAt(0) || 0) <= 0xff)
}
const naoEntregueClienteTexto = computed(() =>
  naoEntregue.preview?.plataforma === 'ml' ? normalizarMl(naoEntregue.textoCliente).trim() : naoEntregue.textoCliente.trim(),
)
function fecharNaoEntregue() {
  if (!naoEntregue.enviando) naoEntregue.open = false
}
const naoEntregueClienteErro = computed(() => {
  const p = naoEntregue.preview
  if (!p || !naoEntregue.mandarMensagem) return ''
  const t = naoEntregueClienteTexto.value
  if (!t) return 'Escreva a mensagem ao cliente (ou desmarque o envio).'
  if (p.limite_cliente && t.length > p.limite_cliente) return `No Mercado Livre a mensagem tem no máximo ${p.limite_cliente} letras.`
  if (p.plataforma === 'ml' && !soLatin1(t)) return 'O Mercado Livre não aceita emoji e alguns símbolos.'
  return ''
})
const NAO_ENTREGUE_CHAMADO_COMO: Record<FlexNaoEntreguePreview['chamado_acao'], (p: FlexNaoEntreguePreview) => string> = {
  aberto: (p) =>
    p.plataforma === 'ml'
      ? 'O chamado entra na aba Chamados e a IA de Chamado abre no Mercado Livre pelo Fale conosco.'
      : 'O chamado entra na aba Chamados e vai com uma instrução para a IA de Chamado abrir na Shopee pelo Assistente do Vendedor.',
  acrescentado: () =>
    'Este pedido já tem um chamado esperando a IA abrir no Mercado Livre: o texto abaixo entra no fim da abertura.',
  instrucao: (p) =>
    `Este pedido já tem o chamado deste botão: o texto abaixo vai como instrução para a IA de Chamado levar à ${p.plataforma_label} no mesmo atendimento (ou abrir, se ainda não abriu).`,
}
async function abrirNaoEntregue(c: Logistica) {
  Object.assign(naoEntregue, {
    open: true,
    linha: c,
    carregando: true,
    enviando: false,
    erro: '',
    preview: null,
    textoChamado: '',
    textoCliente: '',
    mandarMensagem: true,
  })
  try {
    const p = await api<FlexNaoEntreguePreview>(`/api/logistica/${c.id}/flex-nao-entregue`)
    if (naoEntregue.linha?.id !== c.id) return
    naoEntregue.preview = p
    naoEntregue.textoChamado = p.texto_chamado
    naoEntregue.textoCliente = p.texto_cliente
  } catch (e: any) {
    const code = e?.data?.detail?.code
    naoEntregue.erro = (code && FLEX_NAO_ENTREGUE_ERROS[code]) || code || e?.message || 'erro'
  } finally {
    naoEntregue.carregando = false
  }
}
async function confirmarNaoEntregue() {
  const c = naoEntregue.linha
  const p = naoEntregue.preview
  if (!c || !p || naoEntregue.enviando) return
  if (!naoEntregue.textoChamado.trim() || naoEntregueClienteErro.value) return
  naoEntregue.enviando = true
  naoEntregue.erro = ''
  try {
    const r = await api<FlexNaoEntregueResposta>(`/api/logistica/${c.id}/flex-nao-entregue`, {
      method: 'POST',
      body: {
        texto_chamado: naoEntregue.textoChamado,
        texto_cliente: naoEntregue.mandarMensagem ? naoEntregue.textoCliente : '',
        mandar_mensagem: naoEntregue.mandarMensagem,
      },
    })
    const i = rows.value.findIndex((x) => x.id === c.id)
    if (i >= 0) rows.value[i] = comTracken(r.linha, rows.value[i])
    naoEntregue.open = false
    const chamado = r.chamado_acao === 'aberto' ? 'Chamado aberto na aba Chamados' : 'Chamado do pedido atualizado'
    if (r.mensagem_status === 'enviada') toasts.success(chamado, `Mensagem enviada ao cliente pelo ${p.canal_mensagem}.`)
    else if (r.mensagem_status === 'nao_pedida') toasts.success(chamado, 'Sem mensagem ao cliente.')
    else if (r.mensagem_status === 'incerta') toasts.error(`${chamado} · mensagem sem confirmação`, r.mensagem_erro || '')
    else toasts.error(`${chamado} · a mensagem ao cliente NÃO saiu`, `${r.mensagem_erro || ''} — mande à mão.`)
  } catch (e: any) {
    const code = e?.data?.detail?.code
    naoEntregue.erro =
      code === 'acabou_de_avisar'
        ? `Este pedido acabou de ser avisado${e?.data?.detail?.em ? ` (${fmtDataHora(e.data.detail.em)})` : ''}. Confira na aba Chamados antes de mandar de novo — espere uns minutos.`
        : (code && FLEX_NAO_ENTREGUE_ERROS[code]) || code || e?.message || 'erro'
  } finally {
    naoEntregue.enviando = false
  }
}

// ---- Abrir chamado no Melhor Envio (Amazon Envio próprio, 18/11/2026) ----
// Vinicius: "nos Amazon envio próprio … a gente clica, Abrir chamado, vem os
// motivos do Melhor Envio e a gente abre o chamado". Os motivos e as travas
// (48 h depois da entrega, prazo da acareação) vêm do próprio ME; o servidor
// abre lá e já cria o chamado da aba Chamados, então a coluna fica "Aberto".
type MeComo = 'acareacao' | 'atraso' | 'comprovante' | 'site' | 'descricao'
type MeMotivo = { slug: string; nome: string; como: MeComo }
type MeAbertura = {
  envio: { id: string; rastreio: string; status: string | null; protocolo: string | null }
  motivos: MeMotivo[]
  url_site: string
}
type MeConsulta = {
  situacao: string | null
  liberado: boolean
  titulo: string | null
  texto: string | null
  info: string | null
  detalhes: Array<{ chave: string; titulo: string; valor: string }>
  aceita_anexos: boolean
}
const ME_DESCRICAO_MIN = 10
const ME_DESCRICAO_MAX = 2048
const ME_RECEBEDOR_MIN = 6
const ME_RECEBEDOR_MAX = 120
const ME_ANEXOS_MAX = 10
const ME_ANEXO_MAX = 3 * 1024 * 1024
const ME_ANEXO_TIPOS = ['image/jpeg', 'image/png', 'image/gif', 'application/pdf']
const ME_TEXTO_ACAREACAO =
  'Bom dia, o cliente entrou em contato e informa que não recebeu o produto. Pedimos a acareação da entrega junto aos Correios.'
const abrirMe = reactive({
  open: false,
  linha: null as Logistica | null,
  carregando: false,
  consultando: false,
  enviando: false,
  erro: '',
  dados: null as MeAbertura | null,
  motivo: '',
  consulta: null as MeConsulta | null,
  recebedor: 'Não informado',
  descricao: '',
  anexos: [] as File[],
})
// O botão: Amazon Envio próprio com rastreio dos Correios e sem chamado nenhum
// (com chamado a coluna já mostra Aberto/Encerrado, como nas outras abas).
function podeAbrirChamadoMe(c: Logistica): boolean {
  return canEdit.value && ehEnvioProprio(c) && ehCorreios(c.rastreio) && !situacaoChamado(c)
}
const meMotivoAtual = computed(() => abrirMe.dados?.motivos.find((m) => m.slug === abrirMe.motivo) || null)
const meComo = computed<MeComo | null>(() => meMotivoAtual.value?.como || null)
async function abrirChamadoMe(c: Logistica) {
  Object.assign(abrirMe, {
    open: true,
    linha: c,
    carregando: true,
    consultando: false,
    enviando: false,
    erro: '',
    dados: null,
    motivo: '',
    consulta: null,
    recebedor: 'Não informado',
    descricao: '',
    anexos: [],
  })
  try {
    const d = await api<MeAbertura>(`/api/logistica/${c.id}/melhor-envio/abrir`)
    if (abrirMe.linha?.id !== c.id) return
    abrirMe.dados = d
  } catch (e: any) {
    abrirMe.erro = e?.data?.detail?.mensagem || e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    abrirMe.carregando = false
  }
}
function fecharAbrirMe() {
  if (!abrirMe.enviando) abrirMe.open = false
}
watch(
  () => abrirMe.motivo,
  async (slug) => {
    abrirMe.consulta = null
    abrirMe.erro = ''
    const c = abrirMe.linha
    const como = meComo.value
    if (como === 'acareacao' && !abrirMe.descricao.trim()) abrirMe.descricao = ME_TEXTO_ACAREACAO
    if (!c || !slug || !como || !['acareacao', 'atraso', 'comprovante'].includes(como)) return
    abrirMe.consultando = true
    try {
      const r = await api<MeConsulta>(
        `/api/logistica/${c.id}/melhor-envio/abrir/consulta?tipo=${encodeURIComponent(slug)}`,
      )
      if (abrirMe.motivo === slug) abrirMe.consulta = r
    } catch (e: any) {
      if (abrirMe.motivo === slug) abrirMe.erro = e?.data?.detail?.mensagem || e?.message || 'erro'
    } finally {
      if (abrirMe.motivo === slug) abrirMe.consultando = false
    }
  },
)
function escolherAnexosMe(ev: Event) {
  const input = ev.target as HTMLInputElement
  const novos = [...(input.files || [])]
  input.value = ''
  abrirMe.anexos = [...abrirMe.anexos, ...novos].slice(0, ME_ANEXOS_MAX)
}
// O que falta para o botão "Abrir" (as mesmas regras do site do ME).
const meFalta = computed(() => {
  const como = meComo.value
  if (!abrirMe.dados || !como) return 'Escolha o motivo.'
  if (como === 'site') return 'Esse motivo tem formulário próprio: abra pelo site do Melhor Envio.'
  if (['acareacao', 'atraso', 'comprovante'].includes(como)) {
    if (abrirMe.consultando || !abrirMe.consulta) return 'Consultando o Melhor Envio…'
    if (!abrirMe.consulta.liberado) return abrirMe.consulta.titulo || 'O Melhor Envio não libera esse motivo agora.'
  }
  const d = abrirMe.descricao.trim()
  if (['acareacao', 'descricao'].includes(como) && (d.length < ME_DESCRICAO_MIN || d.length > ME_DESCRICAO_MAX))
    return `A descrição precisa ter de ${ME_DESCRICAO_MIN} a ${ME_DESCRICAO_MAX} letras.`
  if (como === 'acareacao') {
    const r = abrirMe.recebedor.trim()
    if (r && (r.length < ME_RECEBEDOR_MIN || r.length > ME_RECEBEDOR_MAX))
      return `O nome de quem recebeu precisa ter de ${ME_RECEBEDOR_MIN} a ${ME_RECEBEDOR_MAX} letras.`
    const ruim = abrirMe.anexos.find((f) => !ME_ANEXO_TIPOS.includes(f.type) || f.size > ME_ANEXO_MAX)
    if (ruim) return `${ruim.name}: só jpg, png, gif ou pdf de até 3 MB.`
  }
  return ''
})
async function confirmarAbrirMe() {
  const c = abrirMe.linha
  const como = meComo.value
  if (!c || !como || abrirMe.enviando || meFalta.value) return
  abrirMe.enviando = true
  abrirMe.erro = ''
  try {
    const fd = new FormData()
    fd.append('tipo', abrirMe.motivo)
    if (['acareacao', 'descricao', 'atraso'].includes(como) && abrirMe.descricao.trim()) fd.append('descricao', abrirMe.descricao.trim())
    if (como === 'acareacao') {
      if (abrirMe.recebedor.trim()) fd.append('recebedor', abrirMe.recebedor.trim())
      for (const f of abrirMe.anexos) fd.append('files', f)
    }
    const updated = await api<Logistica>(`/api/logistica/${c.id}/melhor-envio/abrir`, { method: 'POST', body: fd })
    const i = rows.value.findIndex((x) => x.id === c.id)
    if (i >= 0) rows.value[i] = comTracken(updated, rows.value[i])
    abrirMe.open = false
    toasts.success(
      `Chamado ${updated.chamado_aba?.chamado || ''} aberto no Melhor Envio`.replace('  ', ' '),
      'Já está na aba Chamados; a IA de Chamado acompanha as respostas.',
    )
  } catch (e: any) {
    abrirMe.erro = e?.data?.detail?.mensagem || e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    abrirMe.enviando = false
  }
}

const MENSAGEM_BLING_ERROS: Record<string, string> = {
  logistica_sem_mensagem_bling:
    'Sem regra na aba Status com Mensagem Bling que case com o Status Plataforma deste pedido.',
  logistica_sem_pedido_bling: 'Linha sem número de pedido Bling.',
  logistica_pedido_bling_nao_achado: 'Pedido não encontrado no Bling.',
  logistica_sem_integracao_bling: 'Integração Bling não configurada.',
}
const aplicandoBling = ref<Set<string>>(new Set())
async function aplicarMensagemBling(c: Logistica) {
  aplicandoBling.value = new Set(aplicandoBling.value).add(c.id)
  error.value = null
  try {
    // 1) dry-run: mostra o que SERIA escrito nas Observações antes de confirmar.
    const prev = await api<{ observacoes_novo: string }>(
      `/api/logistica/${c.id}/mensagem-bling/preview`,
      { method: 'POST' },
    )
    if (
      !confirm(
        `Vai anexar nas Observações do pedido no Bling (linha nova no topo, nada é sobrescrito):\n\n${prev.observacoes_novo}\n\nConfirmar?`,
      )
    )
      return
    // 2) aplica de verdade (PUT do pedido inteiro sanitizado).
    await api(`/api/logistica/${c.id}/mensagem-bling`, { method: 'POST' })
    toasts.success('Mensagem Bling aplicada', c.pedido_bling || '')
  } catch (e: any) {
    const code = e?.data?.detail?.code
    const msg =
      (code && MENSAGEM_BLING_ERROS[code]) || e?.data?.detail?.erro || code || e?.message || 'erro'
    error.value = msg
    toasts.error('Não foi possível aplicar', msg)
  } finally {
    const s = new Set(aplicandoBling.value)
    s.delete(c.id)
    aplicandoBling.value = s
  }
}

// ---- Executor: Alterar Status Bling (muda a situação do pedido no Bling) ----
const STATUS_BLING_ERROS: Record<string, string> = {
  logistica_sem_status_bling:
    'Sem regra na aba Status com "Alterar Status Bling" que case com o Status Plataforma deste pedido.',
  logistica_status_bling_desconhecido: 'A situação alvo não existe no catálogo do Bling.',
  logistica_status_atual_divergente:
    'O pedido não está no "Status Atual" que a regra exige — a mudança não foi aplicada pra não regredir.',
  logistica_promocao_sem_envio_confirmado:
    'A plataforma ainda não confirmou que o pacote saiu (Amazon: EasyShip coletado ou, no Envio próprio, o rastreio dos Correios com movimentação) — não foi marcado como "Em andamento".',
  logistica_status_override_humano:
    'O sistema já levou este pedido a esse status e alguém o tirou de lá — não reaplica enquanto o Status Plataforma não mudar.',
  logistica_sem_pedido_bling: 'Linha sem número de pedido Bling.',
  logistica_pedido_bling_nao_achado: 'Pedido não encontrado no Bling.',
  logistica_sem_integracao_bling: 'Integração Bling não configurada.',
}
// A regra casada pede mudança de status quando o resumo tem "Status Bling → X".
function temStatusBlingAcao(c: Logistica): boolean {
  return c.acao_resumo.some((a) => a.startsWith('Status Bling'))
}
const aplicandoStatus = ref<Set<string>>(new Set())
async function aplicarStatusBling(c: Logistica) {
  aplicandoStatus.value = new Set(aplicandoStatus.value).add(c.id)
  error.value = null
  try {
    // 1) dry-run: mostra a transição da regra (Status Atual -> Alvo) antes de confirmar.
    const prev = await api<{
      situacao_de: string | null
      situacao_alvo: string
      situacao_atual_nome: string | null
      ja_no_alvo: boolean
      override_humano: boolean
      aplicavel: boolean
    }>(`/api/logistica/${c.id}/alterar-status-bling/preview`, { method: 'POST' })
    // O preview lê a situação viva do Bling e o backend já sincronizou o
    // status_bling da linha; reflete no painel em qualquer ramo (nada a fazer/fora
    // do fluxo/confirmar) pra a coluna se auto-corrigir sem esperar recarregar.
    if (prev.situacao_atual_nome) c.status_bling = prev.situacao_atual_nome
    if (prev.ja_no_alvo) {
      toasts.info('Nada a fazer', `Pedido já está em "${prev.situacao_alvo}".`)
      return
    }
    // O robô já levou o pedido ao alvo e alguém tirou dali: o robô não reaplica,
    // mas quem aperta o botão decide (01/10, TikTok 296856 — antes caía no
    // "Fora do fluxo", que não fazia sentido).
    if (prev.override_humano) {
      const atualNome = prev.situacao_atual_nome || '(desconhecida)'
      if (
        !confirm(
          `O robô já tinha mudado este pedido para "${prev.situacao_alvo}" e depois alguém voltou para "${atualNome}".\n\n` +
            `Mudar mesmo assim?\n\n${atualNome}  →  ${prev.situacao_alvo}`,
        )
      )
        return
      await api(`/api/logistica/${c.id}/alterar-status-bling`, {
        method: 'POST',
        query: { forcar: true },
      })
      c.status_bling = prev.situacao_alvo
      toasts.success('Status Bling alterado', `${c.pedido_bling || ''} → ${prev.situacao_alvo}`)
      return
    }
    // A regra tem "Status Atual" (o "de") mas o pedido não está nele → não muda
    // pra não regredir (ex.: já Entregue, regra "Em andamento → Entregue").
    if (!prev.aplicavel) {
      const atualNome = prev.situacao_atual_nome || '(desconhecida)'
      toasts.info(
        'Fora do fluxo',
        `A regra é "${prev.situacao_de} → ${prev.situacao_alvo}", mas o pedido está em "${atualNome}". Nada a fazer.`,
      )
      return
    }
    // "De" = o Status Atual da regra (o fluxo esperado); cai no atual do Bling se
    // a regra não exige um "de" específico.
    const de = prev.situacao_de || prev.situacao_atual_nome || '(desconhecida)'
    if (
      !confirm(
        `Vai mudar a situação do pedido no Bling:\n\n${de}  →  ${prev.situacao_alvo}\n\nConfirmar?`,
      )
    )
      return
    // 2) aplica de verdade (PATCH da situação, não reenvia o pedido).
    await api(`/api/logistica/${c.id}/alterar-status-bling`, { method: 'POST' })
    c.status_bling = prev.situacao_alvo
    toasts.success('Status Bling alterado', `${c.pedido_bling || ''} → ${prev.situacao_alvo}`)
  } catch (e: any) {
    const code = e?.data?.detail?.code
    const msg =
      (code && STATUS_BLING_ERROS[code]) || e?.data?.detail?.erro || code || e?.message || 'erro'
    error.value = msg
    toasts.error('Não foi possível alterar', msg)
  } finally {
    const s = new Set(aplicandoStatus.value)
    s.delete(c.id)
    aplicandoStatus.value = s
  }
}
</script>

<template>
  <!-- 11/11/2026: padrão de Chamados/Conciliação — cabeçalho numa linha, filtros em
       pílulas, cartões que filtram, etiquetas do Status Bling, tabela agrupada e,
       à direita, "Onde agir hoje" + Raio-X da linha clicada. -->
  <div class="min-w-0 space-y-2.5">
    <div class="flex flex-wrap items-center gap-3 rounded-md border bg-card px-3 py-1.5">
      <h1 class="text-[15px] font-bold">Logística</h1>
      <div class="flex flex-wrap items-center gap-3.5 text-xs font-semibold">
        <div :key="montado ? 'abas' : 'abas-servidor'" class="flex flex-wrap gap-0.5">
          <template v-if="podeLogistica">
            <button
              v-for="t in ABAS_VISIVEIS"
              :key="t.key"
              type="button"
              class="border-b-2 px-2.5 py-1"
              :class="tab === t.key ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'"
              @click="tab = t.key"
            >
              {{ t.label }}
              <span v-if="tab === t.key && !flexAnuncios" class="font-medium text-muted-foreground">{{ baseRows.length }}</span>
            </button>
            <button
              type="button"
              class="border-b-2 px-2.5 py-1"
              :class="tab === 'status' ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'"
              @click="tab = 'status'"
            >
              Status
            </button>
          </template>
          <!-- 17/11/2026 (Novos procedimentos 7): a tela Notas fiscais saiu do
               menu e virou esta aba, a última. Só para quem tem a permissão de
               Notas fiscais (a de antes). -->
          <button
            v-if="podeNotas"
            type="button"
            class="border-b-2 px-2.5 py-1"
            :class="tab === 'notas' ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'"
            data-aba-notas-fiscais
            @click="tab = 'notas'"
          >
            Notas fiscais
          </button>
        </div>
        <!-- Flex: Pedidos × Anúncios -->
        <div v-if="tab === 'flex'" class="inline-flex rounded-md border p-px" role="tablist">
          <button
            type="button"
            class="rounded px-2.5 py-1"
            :class="flexSub === 'pedidos' ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground'"
            title="Pedidos Flex do Mercado Livre e da Shopee (também aparecem nas abas de cada plataforma, com o selo Flex)"
            @click="flexSub = 'pedidos'"
          >
            Pedidos Flex <span class="font-medium opacity-70">{{ flexPedidosCount }}</span>
          </button>
          <button
            type="button"
            class="rounded px-2.5 py-1"
            :class="flexSub === 'anuncios' ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground'"
            title="Em quais anúncios o Flex está ligado, o que o sistema quer e o porquê — aprovar, sincronizar e emergência"
            @click="flexSub = 'anuncios'"
          >
            Anúncios Flex
            <span
              v-if="flexAguardando"
              class="ml-1 rounded-full bg-amber-400 px-1.5 text-[11px] font-semibold text-amber-950"
              :title="`${flexAguardando} anúncio(s) esperando sua aprovação para ligar o Flex`"
            >{{ flexAguardando }}</span>
          </button>
        </div>
        <!-- Pedido Flex sem peça em SP: aviso fixo (o robô NÃO trocou o lote). -->
        <button
          v-if="tab === 'flex' && Object.keys(flexAlertas).length && flexSub === 'pedidos'"
          type="button"
          class="inline-flex items-center gap-1 rounded-md border border-rose-300 bg-rose-50 px-2.5 py-1 text-rose-800 hover:bg-rose-100 dark:border-rose-700 dark:bg-rose-950/40 dark:text-rose-300"
          :title="`Ver o quadro dos pedidos Flex sem peça em ${flexLocal.cidade} (embaixo da lista)`"
          @click="irParaSemPeca"
        >
          {{ Object.keys(flexAlertas).length }} pedido(s) Flex sem peça em {{ flexLocal.cidade }}
        </button>
      </div>
      <div class="ml-auto flex flex-wrap items-center justify-end gap-1.5 text-xs font-semibold">
        <!-- 12/11/2026: os botões da sub-aba Anúncios Flex (Atualizar, Sincronizar,
             Ligar/Desligar selecionados) vêm para esta linha — o componente
             LogisticaFlexAnuncios teleporta para cá (antes ocupavam uma linha só deles). -->
        <div v-if="flexAnuncios" id="flex-acoes-topo" class="flex flex-wrap items-center justify-end gap-1.5" />
        <template v-if="tab !== 'status' && tab !== 'notas' && !flexAnuncios">
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 hover:bg-muted disabled:opacity-50"
            :disabled="loading || statusLoading || recarregando"
            title="Relê as plataformas e recarrega a lista (a tela também se atualiza sozinha a cada 30 s)"
            @click="atualizarCasos"
          >
            <RefreshCw class="size-3.5" :class="loading || statusLoading || recarregando ? 'animate-spin' : ''" /> Atualizar
          </button>
          <!-- M-580: "+ Incluir" (branco, depois do Atualizar) no lugar do "novo caso": abre o
               mesmo "Novo caso". -->
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :disabled="!canEdit"
            :title="!canEdit ? DICA_SEM_EDITAR : tab === 'flex' ? 'O caso criado à mão aparece na aba da plataforma (Mercado Livre ou Shopee), não na aba Flex.' : undefined"
            data-acao="incluir"
            @click="openNew"
          >
            <Plus class="size-4 mr-1" /> Incluir
          </button>
          <!-- O robô já faz isso de 15 em 15 min; o botão é pra quando o operador
               não quer esperar. Some na aba Flex: o Flex não passa pelos Correios. -->
          <button
            v-if="canEdit && tab !== 'flex'"
            type="button"
            class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 hover:bg-muted disabled:opacity-50"
            :disabled="atualizandoRastreio"
            title="Busca agora a posição dos pacotes dos Correios. O sistema já faz isso sozinho a cada 15 minutos."
            @click="atualizarRastreio"
          >
            <MapPin class="size-3.5" :class="atualizandoRastreio ? 'animate-pulse' : ''" />
            {{ atualizandoRastreio ? 'Buscando…' : 'Correios' }}
          </button>
          <!-- Aba Flex (13/11/2026, 2ª prévia): consulta AGORA todos os Flex na
               transportadora — no lugar do Correios (o Flex não passa pelos Correios). -->
          <button
            v-if="tab === 'flex' && podeVerFlex"
            type="button"
            class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 hover:bg-muted disabled:opacity-50"
            :disabled="consultandoTracken"
            title="Consulta agora todos os pedidos Flex no rastreio da transportadora (Tracken), um por vez — o Tracken bloqueia quem consulta rápido, então leva uns minutos. A aba Flex aberta já faz isso sozinha de 30 em 30 min."
            data-atualizar-tracken
            @click="consultarTracken()"
          >
            <Truck class="size-3.5" :class="consultandoTracken ? 'animate-pulse' : ''" />
            {{ consultandoTracken ? `Consultando ${trackenProgresso}…` : 'Atualizar Tracken' }}
          </button>
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 hover:bg-muted disabled:opacity-50"
            :disabled="exportandoExcel || loading || !filteredRows.length"
            :title="`Baixa em Excel os ${filteredRows.length} pedidos que estão aparecendo (todas as páginas, com os filtros da tela)`"
            @click="exportarExcel"
          >
            <Download class="size-3.5" :class="exportandoExcel ? 'animate-pulse' : ''" />
            {{ exportandoExcel ? 'Gerando…' : 'Excel' }}
          </button>
          <template v-if="tab === 'amazon' && canInformarAmazon">
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 hover:bg-muted"
              title="Quem recebe no Threema os avisos de prazo do Envio próprio (3 dias antes da data máxima da Amazon, previsão dos Correios vencida, prazo vencido) — e manda agora a lista dos pedidos em trânsito"
              @click="informarAmazonOpen = true"
            >
              <Megaphone class="size-3.5" /> Avisos Amazon
            </button>
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 hover:bg-muted"
              title="Textos dos e-mails que o robô manda ao comprador da Amazon (problema, atraso, entrega) e o envio de teste"
              @click="mensagensClienteOpen = true"
            >
              <Mail class="size-3.5" /> Mensagens ao cliente
            </button>
          </template>
        </template>
        <!-- Aba Status (12/11): os botões dela no cabeçalho, como nas outras abas. -->
        <template v-if="tab === 'status'">
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 hover:bg-muted disabled:opacity-50"
            :disabled="statusLoading"
            title="Recarrega as regras da aba Status"
            @click="atualizarStatus"
          >
            <RefreshCw class="size-3.5" :class="statusLoading ? 'animate-spin' : ''" /> Atualizar
          </button>
          <!-- M-560: "+ Incluir" (branco, depois do Atualizar) no lugar do "novo status": abre
               o mesmo "Novo status". -->
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :disabled="!canEdit"
            :title="canEdit ? undefined : DICA_SEM_EDITAR"
            data-acao="incluir"
            @click="openStatusForm"
          >
            <Plus class="size-4 mr-1" /> Incluir
          </button>
        </template>
        <button
          v-if="isAdmin && tab !== 'notas'"
          type="button"
          class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1 hover:bg-muted"
          title="Manda via Threema a lista dos pedidos acompanhados no painel (só admins)"
          @click="informarOpen = true"
        >
          <Megaphone class="size-3.5" /> Informar
        </button>
      </div>
    </div>

    <LogisticaFlexAnuncios
      v-if="flexAnuncios"
      :can-edit="canEdit"
      @mudou="aoMudarFlex"
    />

    <!-- ============ ABAS DE MARKETPLACE (ML/Shopee/Amazon/TikTok/Flex) ============ -->
    <template v-if="tab !== 'status' && tab !== 'notas' && !flexAnuncios">
      <!-- Sem saldo no 17track a coluna Localização inteira congela. O aviso
           fica FIXO (não é toast) porque explica o estado atual do sistema e
           depende de uma ação fora do DaVinci: comprar créditos. -->
      <div
        v-if="correiosSemSaldo"
        class="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-200"
      >
        <strong>Os Correios pararam de atualizar.</strong>
        A conta do 17track está sem saldo, então a coluna Localização mostra o que o
        marketplace informa, que costuma atrasar. Para voltar ao normal é preciso comprar
        créditos em
        <a href="https://api.17track.net" target="_blank" rel="noopener" class="underline">17track.net</a>
        (entrar na conta → Quota).
      </div>

      <!-- filtros (mesmo formato de Chamados/Conciliação) -->
      <div class="flex flex-wrap items-center gap-1.5 text-xs">
        <label v-if="tab === 'flex'" class="inline-flex h-7 items-center gap-1 rounded-md border bg-card px-2">
          <span class="font-semibold text-muted-foreground">Plataforma</span>
          <select v-model="flexPlataformaFilter" class="bg-transparent outline-none">
            <option value="">Mercado Livre e Shopee</option>
            <option value="ml">Mercado Livre</option>
            <option value="shopee">Shopee</option>
          </select>
        </label>
        <label class="inline-flex h-7 items-center gap-1 rounded-md border bg-card px-2">
          <span class="font-semibold text-muted-foreground">Conta</span>
          <select v-model="contaFilter" class="max-w-[150px] bg-transparent outline-none">
            <option value="all">Todas</option>
            <option v-for="c in contas" :key="c" :value="c">{{ c }}</option>
          </select>
        </label>
        <!-- 13/11/2026: DBA e Envio próprio numa tabela só; o filtro mostra um lado só. -->
        <label v-if="tab === 'amazon'" class="inline-flex h-7 items-center gap-1 rounded-md border bg-card px-2" title="DBA: a Amazon coleta e entrega · Envio próprio: postamos nos Correios e respondemos pela entrega">
          <span class="font-semibold text-muted-foreground">Envio</span>
          <select v-model="amazonEnvioFilter" class="bg-transparent outline-none">
            <option value="">Todos</option>
            <option value="dba">DBA ({{ amazonCounts.dba }})</option>
            <option value="proprio">Envio próprio ({{ amazonCounts.proprio }})</option>
          </select>
        </label>
        <label class="inline-flex h-7 items-center gap-1 rounded-md border bg-card px-2" title="A acompanhar: esconde os pedidos que já chegaram ao fim (resolvidos) e não pedem monitoramento">
          <span class="font-semibold text-muted-foreground">Mostrar</span>
          <select v-model="mostrarSel" class="bg-transparent outline-none">
            <option value="acompanhar">A acompanhar</option>
            <option value="tudo">Tudo</option>
          </select>
        </label>
        <label class="inline-flex h-7 items-center gap-1 rounded-md border bg-card px-2">
          <span class="font-semibold text-muted-foreground">Status Bling</span>
          <select v-model="statusBlingFilter" class="bg-transparent outline-none">
            <option value="all">Todos</option>
            <option v-for="s in statusBlings" :key="s" :value="s">{{ s }}</option>
          </select>
        </label>
        <label class="inline-flex h-7 items-center gap-1 rounded-md border bg-card px-2" title="Período da data do pedido">
          <span class="font-semibold text-muted-foreground">Período</span>
          <input
            v-model="dataInicioFilter"
            type="date"
            :max="dataFimFilter || undefined"
            title="Data inicial"
            class="bg-transparent outline-none"
          />
          <span class="text-muted-foreground">até</span>
          <input
            v-model="dataFimFilter"
            type="date"
            :min="dataInicioFilter || undefined"
            title="Data final"
            class="bg-transparent outline-none"
          />
        </label>
        <label class="inline-flex h-7 min-w-0 items-center gap-1 rounded-md border bg-card px-2">
          <Search class="size-3.5 text-muted-foreground" />
          <input v-model="search" class="w-64 bg-transparent outline-none" placeholder="buscar pedido, produto, SKU, conta, rastreio" />
        </label>
        <button v-if="filtrosAtivos" type="button" class="text-muted-foreground underline" @click="limparFiltros">limpar</button>
        <!-- M-580: à direita, a peça comum (Selecionar todos | lixeira | "6 casos · 0
             selecionados" ×), no lugar do "N de M pedidos". A janela da lixeira: "2 casos serão
             removidos do acompanhamento:", "data · Nº na plataforma · conta" de cada um com o
             chamado ligado (do servidor), a pergunta de hoje e o que acontece com o pedido e o
             chamado. -->
        <SelecaoLoteBarra :selecao="selecaoCasos">
          <template #janela="{ itens }">
            <p class="text-xs" data-texto="pergunta">{{ itens.length === 1 ? 'Remover este caso?' : 'Remover estes casos?' }}</p>
            <p class="text-xs text-muted-foreground" data-texto="efeito">{{ EFEITO_REMOVER_CASO }}</p>
          </template>
        </SelecaoLoteBarra>
      </div>
      <SelecaoLoteResultado :selecao="selecaoCasos" />

      <!-- cartões: clicar filtra a lista (clicar de novo tira o filtro) -->
      <div class="grid grid-cols-2 gap-2" :class="cartoes.length > 5 ? 'lg:grid-cols-6' : 'lg:grid-cols-5'">
        <button
          v-for="k in cartoes"
          :key="k.k"
          type="button"
          class="rounded-md border bg-card px-3 py-1.5 text-center hover:bg-muted/40 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          :class="k.k !== 'all' && cartaoFiltro === k.k ? 'ring-2 ring-primary' : ''"
          :title="k.k === 'all' ? 'mostrar todos' : cartaoFiltro === k.k ? 'tirar o filtro' : `filtrar: ${k.dica}`"
          @click="k.k === 'all' ? (cartaoFiltro = 'all') : filtrarCartao(k.k)"
        >
          <span class="block text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">{{ k.label }}</span>
          <span class="block text-xl font-bold leading-tight" :class="k.cor">{{ k.n }}</span>
          <span v-if="k.sub" class="block text-[10px] leading-tight text-muted-foreground">{{ k.sub }}</span>
        </button>
      </div>

      <!-- Status Bling dos casos: clicar numa etiqueta filtra -->
      <div v-if="statusPills.length" class="flex flex-wrap items-center gap-3 rounded-md border bg-card px-3 py-1.5 text-xs">
        <span class="text-[13px] font-bold">Status Bling dos casos</span>
        <button
          v-for="sp in statusPills"
          :key="sp.s"
          type="button"
          class="inline-flex items-center gap-1.5 rounded bg-muted px-2 py-0.5 font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          :class="statusBlingFilter === sp.s ? 'ring-2 ring-primary' : ''"
          :title="statusBlingFilter === sp.s ? 'tirar o filtro' : `filtrar: ${sp.rotulo}`"
          @click="filtrarStatusBling(sp.s)"
        >
          <span class="size-[7px] rounded-full" :class="sp.dot" />
          {{ sp.n }} {{ sp.rotulo }}
        </button>
        <span class="ml-auto hidden text-[11px] text-muted-foreground lg:inline">clique numa etiqueta ou num cartão para filtrar</span>
      </div>

      <div v-if="error" class="text-sm text-red-500">erro: {{ error }}</div>

      <!-- Desktop: tabela + Onde agir hoje / Raio-X -->
      <div class="hidden items-stretch gap-3 md:grid xl:grid-cols-[minmax(0,1fr)_340px]">
        <div class="flex min-w-0 flex-col rounded-md border bg-card">
          <div class="relative flex items-center justify-center rounded-t-md bg-[#1f3a5f] px-3 py-1.5 text-xs font-semibold text-white">
            <span>{{ tituloTabela }}</span>
            <span class="absolute right-3 hidden text-[11px] font-normal text-slate-300 2xl:block">o que a plataforma diz × o que está no Bling<template v-if="ehFlexTab"> × o que a transportadora diz</template></span>
          </div>
          <div class="overflow-x-auto">
            <!-- 12/11/2026 (Vinicius: "a localização está muito pequena"): o Produto ficou com
                 largura fixa e menor, a Divergência saiu, e a Localização é a coluna que
                 cresce com a tela (quebra em até 2 linhas em vez de cortar com "…").
                 Mesmo dia ("o pedido está cortando, preciso dele inteiro"): Pedido com 136px —
                 o nº mais longo é o da Amazon (19 caracteres = 121px na fonte mono de 10,5px,
                 TikTok 18 = 114px) + 12px de respiro. Os 12px saem da Localização.
                 13/11/2026 (Vinicius: "um espaço muito grande para localização… uma parte em
                 branco"): Bling e Nº na plataforma viraram colunas separadas, o Produto mostra o
                 SKU da venda e Produto/Status/Localização DIVIDEM a sobra da tela (27/17/22%; na
                 Amazon 22/12/18%) — a Localização mostra o texto inteiro, sem cortar. Na aba Flex
                 entra a coluna Tracken (220px).
                 Mesmo dia, 2ª prévia ("sobrou muito espaço entre produto e status… o que sobrar
                 deixa a localização"): SKU numa coluna própria ANTES do Produto; Produto 250px e
                 Status 190px fixos (Amazon 200/140); a sobra vai toda para a Localização. -->
            <!-- 13/11/2026: na aba Amazon, DBA e Envio próprio juntos — a coluna Envio
                 (96px: cabe "Envio próprio" na etiqueta) entra depois da Data; Previsão,
                 Entregar até e Suspensão ficam pra todos e saem "—" no DBA. -->
            <!-- M-580: a coluna da caixinha (32px) entra na frente; a largura mínima cresce o mesmo,
                 para as outras colunas não mudarem. -->
            <table class="w-full table-fixed border-collapse text-[11.5px]" :class="ehAmazonTab ? 'min-w-[1712px]' : ehFlexTab ? 'min-w-[1712px] [&_td]:text-center [&_th]:text-center' : 'min-w-[1492px]'">
              <colgroup>
                <col class="w-8" data-coluna="selecao"><col class="w-[46px]"><col v-if="ehAmazonTab" class="w-[96px]"><col class="w-[76px]"><col :class="ehAmazonTab ? 'w-[160px]' : 'w-[150px]'"><col :class="ehAmazonTab ? 'w-[70px]' : 'w-[84px]'">
                <!-- Aba Flex (16/11/2026): Cliente depois da Conta; sem Localização (quem diz onde está o pacote é o Tracken, que fica com a sobra). -->
                <col v-if="ehFlexTab" class="w-[150px]">
                <col class="w-[130px]"><col :class="ehAmazonTab ? 'w-[200px]' : 'w-[250px]'"><col :class="ehAmazonTab ? 'w-[140px]' : 'w-[190px]'"><col v-if="!ehFlexTab">
                <template v-if="ehAmazonTab"><col class="w-[80px]"><col class="w-[92px]"></template>
                <col v-if="ehTemuTab" class="w-[92px]">
                <col :class="ehAmazonTab ? 'w-[100px]' : 'w-[104px]'">
                <col v-if="ehFlexTab">
                <col :class="ehAmazonTab ? 'w-[110px]' : 'w-[120px]'"><col :class="ehAmazonTab ? 'w-[80px]' : 'w-[84px]'">
                <col v-if="ehAmazonTab" class="w-[100px]">
              </colgroup>
              <thead class="bg-muted text-[10px] uppercase tracking-wide text-muted-foreground">
                <tr>
                  <!-- M-580: a caixinha de seleção na 1ª coluna, com o cabeçalho vazio. -->
                  <th class="w-8 border-b px-2 py-1" rowspan="2" aria-label="Seleção" data-coluna="selecao"></th>
                  <th class="border-b px-1.5 py-1 text-center font-semibold" :colspan="ehAmazonTab ? 7 : ehFlexTab ? 7 : 6">Pedido</th>
                  <th class="border-b border-l border-l-slate-300 px-1.5 py-1 text-center font-semibold dark:border-l-slate-600" :colspan="ehAmazonTab ? 4 : ehFlexTab ? 1 : ehTemuTab ? 3 : 2">Plataforma</th>
                  <th class="border-b border-l border-l-slate-300 px-1.5 py-1 text-center font-semibold dark:border-l-slate-600">Bling</th>
                  <th v-if="ehFlexTab" class="border-b border-l border-l-slate-300 px-1.5 py-1 text-center font-semibold dark:border-l-slate-600">Transportadora</th>
                  <th class="border-b border-l border-l-slate-300 px-1.5 py-1 text-center font-semibold dark:border-l-slate-600" :colspan="ehAmazonTab ? 3 : 2">Caso</th>
                </tr>
                <tr>
                  <th class="border-b px-1.5 py-1 text-center font-semibold">Data</th>
                  <th v-if="ehAmazonTab" class="border-b px-1.5 py-1 text-center font-semibold" title="DBA: a Amazon coleta e entrega · Envio próprio: postamos nos Correios e respondemos pela entrega">Envio</th>
                  <th class="border-b px-1.5 py-1 text-center font-semibold" title="Número do pedido no Bling">Bling</th>
                  <th class="border-b px-1.5 py-1 text-center font-semibold" title="Número do pedido na plataforma (um clique seleciona para copiar)">Nº na plataforma</th>
                  <th class="border-b px-1.5 py-1 text-center font-semibold">Conta</th>
                  <th v-if="ehFlexTab" class="border-b px-1.5 py-1 text-left font-semibold" title="Nome do cliente (destinatário do pedido no Bling)">Cliente</th>
                  <th class="border-b px-1.5 py-1 text-left font-semibold" title="SKU da venda (o que saiu do estoque)">SKU</th>
                  <th class="border-b px-1.5 py-1 text-left font-semibold">Produto</th>
                  <th class="border-b border-l border-l-slate-300 px-1.5 py-1 text-left font-semibold dark:border-l-slate-600" title="Status na plataforma (passe o mouse para ver campo a campo e desde quando)">Status</th>
                  <th v-if="!ehFlexTab" class="border-b px-1.5 py-1 text-left font-semibold">Localização</th>
                  <template v-if="ehAmazonTab">
                    <th class="border-b px-1.5 py-1 text-center font-semibold" title="Previsão de entrega da transportadora (objeto de postagem do Bling)">Previsão</th>
                    <th class="border-b px-1.5 py-1 text-center font-semibold" title="Data máxima de entrega da Amazon — depois dela a Amazon reembolsa o cliente">Entregar até</th>
                  </template>
                  <th v-if="ehTemuTab" class="border-b px-1.5 py-1 text-center font-semibold" title="Data máxima de entrega da Temu — depois dela a Temu reembolsa o cliente">Entregar até</th>
                  <th class="border-b border-l border-l-slate-300 px-1.5 py-1 text-center font-semibold dark:border-l-slate-600">Status Bling</th>
                  <th v-if="ehFlexTab" class="border-b border-l border-l-slate-300 px-1.5 py-1 text-left font-semibold dark:border-l-slate-600" title="O que a transportadora do Flex (TRACKen) diz do pacote — lido de 30 em 30 min no rastreio dela">Tracken</th>
                  <th class="border-b border-l border-l-slate-300 px-1.5 py-1 text-center font-semibold dark:border-l-slate-600">Chamado</th>
                  <th class="border-b px-1.5 py-1 text-center font-semibold" title="Regra da aba Status para a combinação deste pedido">Regra</th>
                  <th v-if="ehAmazonTab" class="border-b px-1.5 py-1 text-center font-semibold" title="Suspensão da entrega no Melhor Envio (o pacote volta)">Suspensão</th>
                </tr>
              </thead>
              <tbody>
                <tr v-if="loading && !rows.length">
                  <td :colspan="(ehAmazonTab ? 16 : 12) + (ehFlexTab ? 1 : 0) + (ehTemuTab ? 1 : 0)" class="py-8 text-center text-muted-foreground">
                    <RefreshCw class="mr-1.5 inline size-4 animate-spin" /> carregando…
                  </td>
                </tr>
                <tr
                  v-for="c in pagedRows"
                  :key="c.id"
                  class="min-h-10 cursor-pointer border-b align-middle hover:bg-muted/40"
                  :class="[
                    c.id === raioId ? 'bg-blue-50 shadow-[inset_3px_0_0_hsl(var(--primary))] dark:bg-blue-950/30' : '',
                    c.id !== raioId && precisaAtencao(c) ? 'bg-red-50/70 shadow-[inset_3px_0_0_#dc2626] dark:bg-red-950/30' : '',
                  ]"
                  :title="precisaAtencao(c) ? (c.envio_flex === true ? `Pedido Flex sem regra ${plataformaRegraDe(c)} na aba Status para esta combinação` : 'Sem regra na aba Status para esta combinação') : undefined"
                  @click="abrirRaio(c)"
                >
                  <!-- M-580: a caixinha só marca (não abre o Raio-X). -->
                  <td class="px-2 py-1.5 text-center" data-coluna="selecao" @click.stop>
                    <SelecaoLoteCaixa :selecao="selecaoCasos" :item="c" />
                  </td>
                  <td class="px-1.5 py-1.5 text-center text-muted-foreground" :title="fmtDate(c.data)">{{ fmtDate(c.data).slice(0, 5) }}</td>
                  <td v-if="ehAmazonTab" class="px-1.5 py-1.5 text-center">
                    <span
                      class="inline-block whitespace-nowrap rounded border px-1.5 py-px text-[10.5px] font-bold"
                      :class="amazonSubDe(c) === 'proprio'
                        ? 'border-teal-300 bg-teal-50 text-teal-800 dark:border-teal-700 dark:bg-teal-950/40 dark:text-teal-300'
                        : 'border-slate-300 bg-slate-50 text-slate-700 dark:border-slate-600 dark:bg-slate-900/40 dark:text-slate-300'"
                      :title="AMAZON_ENVIO_TITLE[amazonSubDe(c)]"
                    >{{ AMAZON_ENVIO_LABEL[amazonSubDe(c)] }}</span>
                  </td>
                  <td class="px-1.5 py-1.5 text-center font-mono font-bold">{{ c.pedido_bling || '—' }}</td>
                  <!-- Um clique seleciona o nº da plataforma pra copiar, sem abrir o Raio-X. -->
                  <td class="truncate px-1.5 py-1.5 text-center font-mono text-[10.5px]" :title="c.pedido_marketplace || undefined"><span v-if="c.pedido_marketplace" class="cursor-text select-all" @click.stop>{{ c.pedido_marketplace }}</span><span v-else class="text-muted-foreground">—</span></td>
                  <td class="px-1.5 py-1.5 text-center">
                    <div class="truncate" :title="c.conta || ''">{{ c.conta || '—' }}</div>
                    <span
                      v-if="c.envio_flex && podeVerFlex && tab !== 'flex'"
                      class="rounded border border-violet-300 bg-violet-50 px-1 text-[10px] font-semibold text-violet-800 dark:border-violet-700 dark:bg-violet-950/40 dark:text-violet-300"
                      :title="flexSeloTitulo(c)"
                    >Flex</span>
                    <div v-if="flexAlerta(c)" class="text-[10.5px] font-medium text-rose-700 dark:text-rose-400" :title="flexAlerta(c) || ''">sem peça em {{ flexCidade(c) }}</div>
                  </td>
                  <td v-if="ehFlexTab" class="px-1.5 py-1.5" :title="c.cliente_nome || undefined">
                    <div class="line-clamp-2 break-words leading-tight">{{ c.cliente_nome || '—' }}</div>
                  </td>
                  <td class="px-1.5 py-1.5 font-mono text-[10.5px]" :title="produtoTitulo(c)">
                    <template v-if="(c.produtos || []).length">
                      <div v-for="(p, k) in (c.produtos || []).slice(0, 3)" :key="k" class="truncate" :class="k ? 'mt-1' : ''">{{ p.sku || '—' }}</div>
                    </template>
                    <span v-else class="text-muted-foreground">—</span>
                  </td>
                  <td class="px-1.5 py-1.5" :title="produtoTitulo(c)">
                    <template v-if="(c.produtos || []).length">
                      <div v-for="(p, k) in (c.produtos || []).slice(0, 3)" :key="k" class="line-clamp-2 break-words leading-tight" :class="k ? 'mt-1' : ''">{{ p.nome || '—' }}<b v-if="p.quantidade && p.quantidade > 1"> ×{{ p.quantidade }}</b></div>
                      <div v-if="(c.produtos || []).length > 3" class="text-[10px] text-muted-foreground">+{{ (c.produtos || []).length - 3 }} item(ns)</div>
                    </template>
                    <span v-else class="text-muted-foreground">—</span>
                  </td>
                  <td class="border-l border-l-slate-300 px-1.5 py-1.5 dark:border-l-slate-600" :title="statusTooltip(c) || assinatura(c)">
                    <!-- 12/11: o status inteiro (sem "…") e o botão de copiar logo depois,
                         pra colar na aba Status ao criar a regra. -->
                    <div class="break-words text-[11px] leading-tight">
                      {{ assinatura(c) || '—' }}
                      <button
                        v-if="assinatura(c)"
                        type="button"
                        class="ml-0.5 inline-flex align-[-2px] text-muted-foreground hover:text-foreground"
                        title="Copiar o status (chave) para criar a regra na aba Status"
                        aria-label="Copiar o status"
                        @click.stop="copiarChave(c)"
                      ><Copy class="size-3" /></button>
                      <button
                        v-if="podeAtualizarStatus(c)"
                        type="button"
                        class="ml-1 inline-flex align-[-2px] text-muted-foreground hover:text-foreground disabled:opacity-50"
                        :title="TITULO_ATUALIZAR_STATUS"
                        aria-label="Atualizar o status"
                        :disabled="refreshingMeli.has(c.id)"
                        @click.stop="atualizarStatusPlataforma(c)"
                      ><RefreshCw class="size-3" :class="refreshingMeli.has(c.id) ? 'animate-spin' : ''" /></button>
                    </div>
                    <div v-if="statusResumoData(c)" class="truncate text-[10px] text-muted-foreground">{{ statusResumoData(c) }}</div>
                  </td>
                  <td v-if="!ehFlexTab" class="px-1.5 py-1.5">
                    <div
                      v-if="c.volta_localizacao"
                      class="break-words text-[11px] leading-tight"
                      :class="c.volta_grave ? 'font-semibold text-rose-700 dark:text-rose-400' : ''"
                      :title="voltaTitulo(c)"
                    >↩ {{ c.volta_localizacao }}</div>
                    <div
                      v-else
                      class="break-words text-[11px] leading-tight"
                      :title="proprioSemRastreio(c) ? DESTINO_TITLE : c.localizacao || ''"
                    >{{ proprioSemRastreio(c) && c.localizacao ? `Destino: ${c.localizacao}` : c.localizacao || '—' }}</div>
                    <!-- 18/11/2026 (Vinicius: "sumiu o código de rastreio… coloca em todos, só não
                         mexe no Flex"): o rastreio tinha saído da tabela no desenho de 11/11 e só
                         aparecia no Raio-X. Volta aqui, na mesma linha da leitura dos Correios;
                         um clique copia. A aba Flex mostra o dela na coluna Tracken. -->
                    <div v-if="c.rastreio" class="mt-0.5 flex min-w-0 items-center gap-1 text-[10px]">
                      <button
                        type="button"
                        class="flex shrink-0 items-center gap-0.5 font-mono text-[10.5px] text-muted-foreground hover:text-foreground"
                        title="Rastreio — clique para copiar"
                        data-logistica-rastreio
                        @click.stop="copiarRastreio(c)"
                      ><span class="truncate">{{ c.rastreio }}</span><Copy class="size-3 shrink-0" /></button>
                      <span
                        v-if="ehCorreios(c.rastreio)"
                        class="min-w-0 truncate"
                        :class="leituraVelha(c) ? 'text-amber-700 dark:text-amber-400' : 'text-muted-foreground'"
                        :title="c.localizacao_at ? `Lido nos Correios em ${fmtDataHora(c.rastreio_lido_em || c.localizacao_at)} · último movimento do pacote em ${fmtDataHora(c.localizacao_at)}` : undefined"
                      >· {{ c.localizacao_at ? `Correios · lido ${fmtDesde(c.rastreio_lido_em || c.localizacao_at)}` : 'sem leitura dos Correios ainda' }}</span>
                    </div>
                  </td>
                  <template v-if="ehAmazonTab">
                    <td class="px-1.5 py-1.5 text-center text-[11px]">
                      <span v-if="c.entregue_em" class="text-emerald-700 dark:text-emerald-400" :title="`Entrega registrada em ${fmtDataHora(c.entregue_em)}`">entregue {{ fmtQuando(c.entregue_em) }}</span>
                      <span v-else-if="ehEnvioProprio(c) && c.previsao_correios" :class="previsaoVencida(c) ? 'font-semibold text-rose-700 dark:text-rose-400' : ''">{{ fmtDia(c.previsao_correios).slice(0, 5) }}</span>
                      <span v-else class="text-muted-foreground">—</span>
                    </td>
                    <td class="px-1.5 py-1.5 text-center text-[11px]">
                      <template v-if="ehEnvioProprio(c) && c.prazo_entrega_amazon">
                        <div :class="prazoVencido(c) ? 'font-semibold text-rose-700 dark:text-rose-400' : ''">{{ fmtDia(c.prazo_entrega_amazon).slice(0, 5) }}</div>
                        <div v-if="!c.entregue_em" class="text-[10px]" :class="prazoVencido(c) ? 'text-rose-700 dark:text-rose-400' : 'text-muted-foreground'">{{ prazoResumo(c) }}</div>
                      </template>
                      <span v-else class="text-muted-foreground">—</span>
                    </td>
                  </template>
                  <td v-if="ehTemuTab" class="px-1.5 py-1.5 text-center text-[11px]">
                    <span v-if="c.entregue_em" class="text-emerald-700 dark:text-emerald-400" :title="`Entrega registrada em ${fmtDataHora(c.entregue_em)}`">entregue {{ fmtQuando(c.entregue_em) }}</span>
                    <template v-else-if="c.prazo_entrega_amazon">
                      <div :class="prazoVencido(c) ? 'font-semibold text-rose-700 dark:text-rose-400' : ''">{{ fmtDia(c.prazo_entrega_amazon).slice(0, 5) }}</div>
                      <div class="text-[10px]" :class="prazoVencido(c) ? 'text-rose-700 dark:text-rose-400' : 'text-muted-foreground'">{{ prazoResumo(c) }}</div>
                    </template>
                    <span v-else class="text-muted-foreground">—</span>
                  </td>
                  <td class="border-l border-l-slate-300 px-1.5 py-1.5 text-center dark:border-l-slate-600">
                    <span v-if="c.status_bling" class="inline-block w-[92px] truncate rounded py-0.5 text-[11px] font-semibold" :class="corStatusBling(c.status_bling)" :title="c.status_bling">{{ c.status_bling }}</span>
                    <span v-else class="text-muted-foreground">—</span>
                  </td>
                  <td v-if="ehFlexTab" class="border-l border-l-slate-300 px-1.5 py-1.5 text-[11px] leading-tight dark:border-l-slate-600" data-tracken-celula :title="trackenTitulo(c)">
                    <template v-if="c.tracken?.achado">
                      <div class="truncate font-semibold" :class="trackenCor(c)">{{ c.tracken.status || '—' }}</div>
                      <div v-if="c.tracken.entregue_em" class="break-words text-emerald-700 dark:text-emerald-400">entregue {{ fmtDataHora(c.tracken.entregue_em) }}</div>
                      <div v-else class="line-clamp-2 break-words text-muted-foreground">{{ c.tracken.ultimo_evento }}<template v-if="c.tracken.ultimo_em"> · {{ fmtDataHora(c.tracken.ultimo_em) }}</template></div>
                      <div v-if="c.tracken.tentativas" class="font-semibold text-red-600 dark:text-red-400">{{ c.tracken.tentativas }} tentativa(s)</div>
                    </template>
                    <span v-else-if="c.tracken" class="text-muted-foreground">{{ c.tracken.erro || 'ainda não está na transportadora' }}</span>
                    <span v-else class="text-muted-foreground">—</span>
                    <!-- 30/11/2026 (311099): o cliente mudou o endereço na loja; o Bling ficou com o CEP antigo. -->
                    <div
                      v-if="avisoCepDivergente(c)"
                      class="mt-0.5 break-words text-[12px] leading-tight text-amber-700 dark:text-amber-400"
                      data-cep-divergente
                      :title="tituloCepDivergente(c)"
                    >{{ avisoCepDivergente(c) }}</div>
                    <!-- O rastreio (17/11/2026): é com ele que se busca o pedido no Tracken à mão. -->
                    <button
                      v-if="c.rastreio"
                      type="button"
                      class="mx-auto mt-0.5 flex w-fit max-w-full items-center gap-0.5 font-mono text-[10.5px] text-muted-foreground hover:text-foreground"
                      title="Rastreio — é com ele que se busca o pedido no Tracken. Clique para copiar."
                      data-tracken-rastreio
                      @click.stop="copiarRastreio(c)"
                    ><span class="truncate">{{ c.rastreio }}</span><Copy class="size-3 shrink-0" /></button>
                    <!-- Sem a coluna Localização na aba Flex, o pacote de volta (devolução) aparece aqui. -->
                    <div
                      v-if="c.volta_localizacao"
                      class="mt-0.5 break-words"
                      :class="c.volta_grave ? 'font-semibold text-rose-700 dark:text-rose-400' : 'text-muted-foreground'"
                      :title="voltaTitulo(c)"
                    >↩ {{ c.volta_localizacao }}</div>
                  </td>
                  <td class="border-l border-l-slate-300 px-1.5 py-1.5 text-center text-[11px] dark:border-l-slate-600">
                    <span
                      v-if="situacaoChamado(c)"
                      class="inline-block rounded px-2 py-0.5 text-[11px] font-semibold"
                      :class="COR_SITUACAO_CHAMADO[situacaoChamado(c)!]"
                    >{{ situacaoChamado(c) }}</span>
                    <span v-else-if="!problemaSemChamado(c) && !(ehFlexTab && podeNaoEntregue(c)) && !podeAbrirChamadoMe(c)" class="text-muted-foreground">—</span>
                    <!-- Amazon Envio próprio sem chamado (18/11/2026): abre o atendimento no Melhor Envio. -->
                    <button
                      v-if="podeAbrirChamadoMe(c)"
                      type="button"
                      class="inline-flex items-center gap-0.5 whitespace-nowrap rounded-md border border-primary/50 bg-background px-1.5 py-0.5 text-[11px] font-semibold text-primary hover:bg-primary/10"
                      title="Abre o atendimento no Melhor Envio (os motivos são os do site deles) e o chamado entra na aba Chamados"
                      data-abrir-chamado-me
                      @click.stop="abrirChamadoMe(c)"
                    ><Plus class="size-3" /> Abrir chamado</button>
                    <div v-if="problemaSemChamado(c)" class="text-[10.5px] font-bold text-red-600 dark:text-red-400" title="Status Bling Problemas e nenhum chamado aberto: ninguém está olhando este pedido">sem chamado aberto</div>
                    <!-- Aba Flex (16/11/2026): o botão do Raio-X também aqui. -->
                    <button
                      v-if="ehFlexTab && podeNaoEntregue(c)"
                      type="button"
                      class="mt-0.5 inline-flex items-center gap-0.5 whitespace-nowrap rounded border px-1.5 py-px text-[10px] font-semibold hover:bg-muted"
                      :class="c.tracken?.tentativas ? 'border-rose-300 bg-rose-50 text-rose-700 hover:bg-rose-100 dark:border-rose-700 dark:bg-rose-950/40 dark:text-rose-300' : 'text-muted-foreground'"
                      title="Não conseguiu entregar: abre o chamado na conta e manda mensagem ao cliente — você confere os dois textos antes"
                      data-nao-entregue-linha
                      @click.stop="abrirNaoEntregue(c)"
                    ><PackageX class="size-3" /> Não entregou</button>
                  </td>
                  <td class="px-1.5 py-1.5 text-center">
                    <span v-if="precisaAtencao(c)" class="rounded bg-amber-100 px-1.5 py-0.5 text-[10.5px] font-semibold text-amber-800 dark:bg-amber-950/50 dark:text-amber-300">{{ c.envio_flex === true ? 'sem regra Flex' : 'sem regra' }}</span>
                    <span v-else-if="c.acao_monitorar" class="rounded bg-blue-100 px-1.5 py-0.5 text-[10.5px] font-semibold text-blue-800 dark:bg-blue-950/50 dark:text-blue-300">monitorar</span>
                    <span v-else class="text-muted-foreground">—</span>
                  </td>
                  <td v-if="ehAmazonTab" class="truncate px-1.5 py-1.5 text-center text-[11px]" :title="c.suspensao_detalhe || ''">
                    <div
                      v-if="suspensaoResumo(c)"
                      class="truncate"
                      :class="c.suspensao_status === 'solicitada' ? 'text-emerald-700 dark:text-emerald-400' : c.suspensao_status === 'falhou' ? 'text-rose-700 dark:text-rose-400' : 'text-muted-foreground'"
                    >{{ suspensaoResumo(c) }}</div>
                    <span v-else-if="!podeSuspender(c)" class="text-muted-foreground">—</span>
                    <!-- 18/11/2026 (Vinicius: "coloca o suspender entrega também na primeira
                         tela"): o mesmo botão do Raio-X, com a mesma confirmação. -->
                    <button
                      v-if="podeSuspender(c)"
                      type="button"
                      class="mt-0.5 inline-flex items-center gap-0.5 whitespace-nowrap rounded-md border border-rose-300 bg-background px-1.5 py-0.5 text-[11px] font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-700 dark:text-rose-300 dark:hover:bg-rose-950/40"
                      title="Pede ao Melhor Envio a suspensão da entrega (o pacote volta). Não tem volta e o frete não é devolvido."
                      :disabled="suspendendo.has(c.id)"
                      data-suspender-linha
                      @click.stop="suspenderEntrega(c)"
                    ><Ban class="size-3" /> {{ suspendendo.has(c.id) ? 'Pedindo…' : 'Suspender' }}</button>
                  </td>
                </tr>
                <tr v-if="!loading && filteredRows.length === 0">
                  <td :colspan="(ehAmazonTab ? 16 : 12) + (ehFlexTab ? 1 : 0) + (ehTemuTab ? 1 : 0)" class="px-3 py-6 text-center text-muted-foreground">
                    {{ rows.length === 0 ? 'nenhum caso' : 'nenhum caso com esses filtros' }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="mt-auto border-t px-3 py-1.5 text-center text-[11px] text-muted-foreground">
            <template v-if="tab === 'flex'">Pedidos Flex saem de {{ flexLocal.cidade }} (estoque .{{ flexLocal.lote }}) e também aparecem nas abas Mercado Livre e Shopee, com o selo Flex. </template>
            Clique na linha abre o Raio-X do pedido à direita (rastreio, SKU, histórico do status, chamado e as ações). Vermelho = combinação sem regra na aba Status.
          </div>
        </div>

        <div class="flex min-w-0 flex-col gap-3">
          <!-- Raio-X da linha clicada -->
          <div v-if="raioRow" class="flex min-w-0 flex-1 flex-col rounded-md border bg-card">
            <div class="relative flex items-center justify-center rounded-t-md bg-[#1f3a5f] px-3 py-1.5 text-xs font-semibold text-white">
              <span>Raio-X · {{ raioRow.pedido_bling || raioRow.pedido_marketplace || 'pedido' }}</span>
              <button type="button" class="absolute right-2 rounded p-0.5 text-slate-300 hover:text-white" title="fechar o Raio-X" @click="raioId = null">
                <X class="size-3.5" />
              </button>
            </div>
            <div class="flex-1 space-y-3 p-3 text-xs">
              <div>
                <div class="flex flex-wrap items-center gap-1.5">
                  <b class="text-[13px]">{{ raioRow.conta || '—' }}</b>
                  <span class="text-muted-foreground">· {{ plataformaExibida(raioRow.plataforma) || '—' }} · {{ fmtDate(raioRow.data) }}</span>
                  <span
                    v-if="raioRow.envio_flex && podeVerFlex"
                    class="rounded border border-violet-300 bg-violet-50 px-1 text-[10px] font-semibold text-violet-800 dark:border-violet-700 dark:bg-violet-950/40 dark:text-violet-300"
                    :title="flexSeloTitulo(raioRow)"
                  >Flex</span>
                </div>
                <div class="mt-0.5 text-muted-foreground">Pedido na plataforma: <span class="select-all font-mono text-foreground">{{ raioRow.pedido_marketplace || '—' }}</span></div>
                <div v-if="raioRow.cliente_nome" class="text-muted-foreground">Cliente: <span class="text-foreground">{{ raioRow.cliente_nome }}</span></div>
                <div v-if="flexAlerta(raioRow)" class="mt-0.5 font-medium text-rose-700 dark:text-rose-400">Flex sem peça em {{ flexCidade(raioRow) }}: {{ flexAlerta(raioRow) }}</div>
              </div>

              <section>
                <h3 class="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Produtos</h3>
                <div v-for="(p, pi) in raioRow.produtos || []" :key="pi" class="flex gap-2">
                  <span class="min-w-0 flex-1">{{ p.nome || '—' }}<span v-if="p.quantidade && p.quantidade > 1"> ×{{ p.quantidade }}</span></span>
                  <span class="shrink-0 font-mono text-muted-foreground">{{ p.sku || '—' }}</span>
                </div>
                <div v-if="!(raioRow.produtos || []).length" class="text-muted-foreground">—</div>
              </section>

              <section>
                <h3 class="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Status na plataforma</h3>
                <template v-if="statusLinhas(raioRow).length">
                  <div v-for="(l, li) in statusLinhas(raioRow)" :key="li" class="flex gap-2 leading-snug">
                    <span
                      class="w-[118px] shrink-0 whitespace-nowrap tabular-nums text-muted-foreground"
                      :title="l.aprox ? 'Data aproximada: a plataforma não informa a hora exata deste campo' : undefined"
                    ><span class="inline-block w-2">{{ l.aprox ? '~' : '' }}</span>{{ l.quando ? l.quando.replace(',', '') : '—' }}</span>
                    <span class="min-w-0"><span class="text-muted-foreground">{{ l.rotulo }}:</span> {{ l.valor }}</span>
                  </div>
                  <div v-if="statusLinhas(raioRow).some((l) => l.aprox)" class="mt-0.5 text-[10.5px] text-muted-foreground">~ data aproximada: a plataforma não informa a hora exata deste campo.</div>
                </template>
                <div v-else class="whitespace-pre-line">{{ statusTooltip(raioRow) || assinatura(raioRow) || '—' }}</div>
                <div v-if="assinatura(raioRow)" class="mt-1 break-words text-[11px] text-muted-foreground">Chave: {{ assinatura(raioRow) }}</div>
                <div v-if="raioRow.status_lido_em" class="text-[11px] text-muted-foreground" :title="'Última consulta ao marketplace: ' + fmtDataHora(raioRow.status_lido_em)">lido {{ fmtDesde(raioRow.status_lido_em) }}</div>
                <div class="mt-1 flex flex-wrap gap-1.5">
                  <button v-if="assinatura(raioRow)" type="button" :class="RAIO_BTN" title="Copiar a chave (Status Plataforma) para colar na aba Status" @click="copiarChave(raioRow)">
                    <Copy class="size-3" /> Copiar chave
                  </button>
                  <button
                    v-if="podeAtualizarStatus(raioRow)"
                    type="button"
                    :class="RAIO_BTN"
                    :title="TITULO_ATUALIZAR_STATUS"
                    :disabled="refreshingMeli.has(raioRow.id)"
                    @click="atualizarStatusPlataforma(raioRow)"
                  >
                    <RefreshCw class="size-3" :class="refreshingMeli.has(raioRow.id) ? 'animate-spin' : ''" /> Atualizar status
                  </button>
                </div>
              </section>

              <section>
                <h3 class="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Envio</h3>
                <div
                  v-if="raioRow.volta_localizacao || raioRow.volta_rastreio"
                  :class="raioRow.volta_grave ? 'font-semibold text-rose-700 dark:text-rose-400' : ''"
                  :title="voltaTitulo(raioRow)"
                >↩ Devolução: {{ voltaTexto(raioRow) }}</div>
                <div><span class="text-muted-foreground">{{ raioRow.volta_rastreio || raioRow.volta_localizacao ? 'Rastreio (ida)' : 'Rastreio' }}:</span> <span class="select-all font-mono">{{ raioRow.rastreio || '—' }}</span></div>
                <div v-if="!raioRow.volta_localizacao || idaSeparada(raioRow)">
                  <span class="text-muted-foreground">{{ proprioSemRastreio(raioRow) ? 'Destino' : raioRow.volta_localizacao ? 'Localização (ida)' : 'Localização' }}:</span>
                  {{ raioRow.localizacao || '—' }}
                </div>
                <div
                  v-if="ehCorreios(raioRow.rastreio)"
                  class="text-[11px]"
                  :class="leituraVelha(raioRow) ? 'text-amber-700 dark:text-amber-400' : 'text-muted-foreground'"
                >{{ raioRow.localizacao_at ? `Correios · lido ${fmtDesde(raioRow.rastreio_lido_em || raioRow.localizacao_at)} · último movimento ${fmtDataHora(raioRow.localizacao_at)}` : 'sem leitura dos Correios ainda' }}</div>
                <div v-if="proprioSemRastreio(raioRow)" class="text-[11px] text-muted-foreground" :title="DESTINO_TITLE">{{ blingLidoResumo(raioRow) }}</div>
                <template v-if="isAmazon(raioRow) && raioRow.amazon_canal === 'proprio'">
                  <div>
                    <span class="text-muted-foreground">Previsão da transportadora:&nbsp;</span>
                    <span v-if="raioRow.entregue_em" class="text-emerald-700 dark:text-emerald-400">entregue {{ fmtQuando(raioRow.entregue_em) }}</span>
                    <span v-else :class="previsaoVencida(raioRow) ? 'font-semibold text-rose-700 dark:text-rose-400' : ''">{{ fmtDia(raioRow.previsao_correios) || '—' }}</span>
                  </div>
                  <div>
                    <span class="text-muted-foreground">Entregar até (Amazon):&nbsp;</span>
                    <span :class="prazoVencido(raioRow) ? 'font-semibold text-rose-700 dark:text-rose-400' : ''">{{ fmtDia(raioRow.prazo_entrega_amazon) || '—' }}</span>
                    <span v-if="raioRow.prazo_entrega_amazon && !raioRow.entregue_em" class="text-muted-foreground"> · {{ prazoResumo(raioRow) }}</span>
                  </div>
                  <div v-if="avisosResumo(raioRow)" class="text-[11px] text-muted-foreground">{{ avisosResumo(raioRow) }}</div>
                  <div v-if="(raioRow.mensagens_cliente || []).length" class="text-sky-700 dark:text-sky-400">
                    ✉ cliente:
                    <span v-for="(m, i) in raioRow.mensagens_cliente || []" :key="m.evento">
                      <span v-if="i" aria-hidden="true">· </span>{{ m.evento_label }}
                      <span class="whitespace-nowrap">{{ m.enviado_em ? fmtQuando(m.enviado_em) : '(falhou)' }}
                        <button
                          v-if="canEdit && canInformarAmazon"
                          type="button"
                          class="align-text-bottom px-0.5 text-sky-700/70 hover:text-sky-900 disabled:opacity-50 dark:text-sky-400/70 dark:hover:text-sky-200"
                          :title="`Enviar de novo ao comprador: ${m.evento_label}`"
                          :aria-label="`Enviar de novo ao comprador: ${m.evento_label}`"
                          :disabled="reenviandoMensagem.has(chaveMensagem(raioRow, m.evento))"
                          @click="reenviarMensagemCliente(raioRow, m)"
                        >
                          <RefreshCw class="inline size-3" :class="reenviandoMensagem.has(chaveMensagem(raioRow, m.evento)) ? 'animate-spin' : ''" />
                        </button>
                      </span>
                    </span>
                  </div>
                  <div
                    v-if="suspensaoResumo(raioRow)"
                    :class="raioRow.suspensao_status === 'solicitada' ? 'text-emerald-700 dark:text-emerald-400' : raioRow.suspensao_status === 'falhou' ? 'text-rose-700 dark:text-rose-400' : 'text-muted-foreground'"
                    :title="raioRow.suspensao_detalhe || ''"
                  >Suspensão: {{ suspensaoResumo(raioRow) }}</div>
                </template>
                <div class="mt-1 flex flex-wrap gap-1.5">
                  <button
                    v-if="canEdit && (ehCorreios(raioRow.rastreio) || (isAmazon(raioRow) && raioRow.amazon_canal === 'proprio'))"
                    type="button"
                    :class="RAIO_BTN"
                    :title="tituloAtualizarLocalizacao(raioRow)"
                    :disabled="refreshingRastreio.has(raioRow.id)"
                    @click="atualizarLocalizacao(raioRow)"
                  >
                    <RefreshCw class="size-3" :class="refreshingRastreio.has(raioRow.id) ? 'animate-spin' : ''" /> Atualizar localização
                  </button>
                  <button
                    v-if="podeSuspender(raioRow)"
                    type="button"
                    :class="[RAIO_BTN, 'border-rose-300 text-rose-700 hover:bg-rose-50 dark:border-rose-700 dark:text-rose-400 dark:hover:bg-rose-950/40']"
                    title="Pede ao robô que solicite no Melhor Envio a suspensão da entrega (o pacote volta). Irreversível; o frete não é devolvido."
                    :disabled="suspendendo.has(raioRow.id)"
                    @click="suspenderEntrega(raioRow)"
                  >
                    <Ban class="size-3" :class="suspendendo.has(raioRow.id) ? 'animate-pulse' : ''" />
                    {{ raioRow.suspensao_status === 'falhou' ? 'Suspender: tentar de novo' : 'Suspender entrega' }}
                  </button>
                </div>
              </section>

              <section>
                <h3 class="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Bling</h3>
                <span class="inline-block rounded px-1.5 py-0.5 text-[11px] font-semibold" :class="corStatusBling(raioRow.status_bling)">{{ raioRow.status_bling || 'sem status' }}</span>
                <div v-if="raioRow.divergencia" class="mt-1 text-amber-700 dark:text-amber-400">Divergência: {{ raioRow.divergencia }}</div>
                <div class="mt-1">
                  <span class="text-muted-foreground">Regra da aba Status:&nbsp;</span>
                  <template v-if="precisaAtencao(raioRow) && raioRow.envio_flex === true"><b class="text-amber-700 dark:text-amber-400">nenhuma</b> — pedido Flex: falta a regra <b>{{ plataformaRegraDe(raioRow) }}</b> desta combinação; decidir na aba Status.</template>
                  <template v-else-if="precisaAtencao(raioRow)"><b class="text-amber-700 dark:text-amber-400">nenhuma</b> — combinação nova; decidir na aba Status.</template>
                  <template v-else-if="raioRow.acao_resumo.length">{{ raioRow.acao_resumo.join(' · ') }}</template>
                  <template v-else>—</template>
                  <span v-if="raioRow.acao_monitorar" class="ml-1 rounded bg-blue-100 px-1 text-[10.5px] font-semibold text-blue-800 dark:bg-blue-950/50 dark:text-blue-300">monitorar</span>
                  <span v-if="raioRow.envio_flex === true && raioRow.acao_match" class="ml-1 rounded border border-violet-300 bg-violet-50 px-1 text-[10px] font-semibold text-violet-800 dark:border-violet-700 dark:bg-violet-950/40 dark:text-violet-300" title="Pedido Flex: vale a regra Flex da aba Status">{{ plataformaRegraDe(raioRow) }}</span>
                </div>
                <div class="mt-1 flex flex-wrap gap-1.5">
                  <button
                    v-if="canEdit && raioRow.pedido_bling && temStatusBlingAcao(raioRow)"
                    type="button"
                    :class="RAIO_BTN"
                    title="Alterar a situação do pedido no Bling conforme a regra da aba Status"
                    :disabled="aplicandoStatus.has(raioRow.id)"
                    @click="aplicarStatusBling(raioRow)"
                  >
                    <ArrowLeftRight class="size-3" :class="aplicandoStatus.has(raioRow.id) ? 'animate-pulse' : ''" /> Aplicar status no Bling
                  </button>
                  <button
                    v-if="canEdit && raioRow.pedido_bling && raioRow.acao_resumo.includes('Mensagem Bling')"
                    type="button"
                    :class="RAIO_BTN"
                    title="Aplicar Mensagem Bling nas Observações do pedido"
                    :disabled="aplicandoBling.has(raioRow.id)"
                    @click="aplicarMensagemBling(raioRow)"
                  >
                    <NotebookPen class="size-3" :class="aplicandoBling.has(raioRow.id) ? 'animate-pulse' : ''" /> Mensagem Bling
                  </button>
                  <button
                    v-if="canEdit && raioRow.pedido_marketplace && raioRow.acao_resumo.includes('Mensagem Threema')"
                    type="button"
                    :class="RAIO_BTN"
                    title="Enviar aviso Threema deste pedido (com pedido e conta)"
                    :disabled="refreshingMeli.has(raioRow.id)"
                    @click="enviarThreemaPedido(raioRow)"
                  >
                    <MessageCircle class="size-3" :class="refreshingMeli.has(raioRow.id) ? 'animate-pulse' : ''" /> Avisar no Threema
                  </button>
                </div>
              </section>

              <section v-if="raioRow.envio_flex === true && podeVerFlex" data-raio-tracken>
                <h3 class="mb-0.5 flex items-center gap-2 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Tracken (transportadora do Flex)
                  <button
                    type="button"
                    :class="RAIO_BTN"
                    title="Consulta agora o rastreio da transportadora do Flex deste pedido"
                    :disabled="trackenLendoIds.includes(raioRow.id)"
                    @click="consultarTracken([raioRow.id])"
                  >
                    <RefreshCw class="size-3" :class="trackenLendoIds.includes(raioRow.id) ? 'animate-spin' : ''" /> Atualizar
                  </button>
                </h3>
                <template v-if="raioRow.tracken?.achado">
                  <div>
                    <b :class="trackenCor(raioRow)">{{ raioRow.tracken.status || '—' }}</b>
                    <span class="text-muted-foreground"> · remessa {{ raioRow.tracken.remessa || '—' }}</span>
                  </div>
                  <div v-if="raioRow.tracken.previsao" class="text-muted-foreground">Previsão: {{ fmtDia(raioRow.tracken.previsao) }}</div>
                  <div v-if="raioRow.tracken.entregue_em" class="text-emerald-700 dark:text-emerald-400">
                    Entregue {{ fmtDataHora(raioRow.tracken.entregue_em) }}<template v-if="raioRow.tracken.recebedor"> · recebido por {{ raioRow.tracken.recebedor }}</template>
                  </div>
                  <div v-if="raioRow.tracken.observacao" class="text-muted-foreground">Observação da entrega: {{ raioRow.tracken.observacao }}</div>
                  <div v-if="raioRow.tracken.tentativas" class="font-semibold text-red-600 dark:text-red-400">{{ raioRow.tracken.tentativas }} tentativa(s) sem entrega</div>
                  <ol class="mt-1 space-y-0.5 border-l pl-2">
                    <li v-for="(e, k) in [...(raioRow.tracken.historico || [])].reverse()" :key="k">
                      <span class="text-muted-foreground">{{ e.em ? fmtDataHora(e.em) : '—' }}</span>
                      · {{ e.descricao }}<template v-if="e.observacao"> <span class="text-muted-foreground">({{ e.observacao }})</span></template>
                    </li>
                  </ol>
                </template>
                <div v-else-if="raioRow.tracken" class="text-muted-foreground">{{ raioRow.tracken.erro || 'A transportadora ainda não tem este pedido.' }}</div>
                <div v-else class="text-muted-foreground">Ainda não consultado — a aba Flex consulta ao abrir e de 30 em 30 min, ou clique em Atualizar.</div>
                <div v-if="raioRow.tracken?.lido_em" class="text-[10px] text-muted-foreground">conferido {{ fmtDataHora(raioRow.tracken.lido_em) }}</div>
                <div v-if="podeNaoEntregue(raioRow)" class="mt-1.5">
                  <button
                    type="button"
                    :class="[RAIO_BTN, raioRow.tracken?.tentativas ? 'border-rose-300 bg-rose-50 text-rose-700 hover:bg-rose-100 dark:border-rose-700 dark:bg-rose-950/40 dark:text-rose-300' : '']"
                    title="Abre o chamado na conta avisando que a transportadora não conseguiu entregar e manda mensagem ao cliente — você confere os dois textos antes"
                    data-nao-entregue
                    @click="abrirNaoEntregue(raioRow)"
                  >
                    <PackageX class="size-3" /> Não conseguiu entregar
                  </button>
                  <div class="mt-0.5 text-[10.5px] text-muted-foreground">Automático: quando a transportadora registra tentativa sem entrega, o sistema já abre o chamado e avisa o cliente (com a aba Flex aberta). O botão é para mandar à mão.</div>
                </div>
              </section>

              <section>
                <h3 class="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Chamado</h3>
                <span
                  v-if="situacaoChamado(raioRow)"
                  class="inline-block rounded px-2 py-0.5 text-[11px] font-semibold"
                  :class="COR_SITUACAO_CHAMADO[situacaoChamado(raioRow)!]"
                >{{ situacaoChamado(raioRow) }}</span>
                <div v-if="raioRow.chamado || raioRow.chamado_aba?.chamado"><span class="text-muted-foreground">Protocolo:</span> <span class="select-all font-mono">{{ raioRow.chamado || raioRow.chamado_aba?.chamado }}</span></div>
                <div v-if="!situacaoChamado(raioRow)" class="text-muted-foreground">sem chamado</div>
                <div v-if="problemaSemChamado(raioRow)" class="mt-1 rounded border border-red-300 bg-red-50 px-2 py-1 font-semibold text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300">
                  Status Problemas e nenhum chamado aberto — ninguém está olhando este pedido.
                </div>
                <div
                  v-if="chamadoAutoAviso(raioRow)"
                  class="text-[11px]"
                  :class="raioRow.chamado_auto_erro === 'encaminhado_ao_robo' ? 'text-amber-700 dark:text-amber-400' : 'text-rose-700 dark:text-rose-400'"
                >{{ chamadoAutoAviso(raioRow) }}</div>
                <div class="mt-1 flex flex-wrap gap-1.5">
                  <a
                    v-if="raioRow.chamado_aba && raioRow.pedido_bling"
                    :href="`/chamados?search=${encodeURIComponent(raioRow.pedido_bling)}`"
                    target="_blank"
                    rel="noopener"
                    :class="RAIO_BTN"
                    title="Ver na aba Chamados (abre em nova guia)"
                  >
                    <ExternalLink class="size-3" /> Ver na aba Chamados
                  </a>
                  <button
                    v-if="canEdit && isMl(raioRow) && raioRow.pedido_marketplace && raioRow.acao_resumo.includes('Abrir chamado')"
                    type="button"
                    :class="RAIO_BTN"
                    title="Enviar chamado direto pro Mercado Livre"
                    :disabled="sendingChamado.has(raioRow.id)"
                    @click="enviarChamado(raioRow)"
                  >
                    <Send class="size-3" :class="sendingChamado.has(raioRow.id) ? 'animate-pulse' : ''" /> Enviar chamado ao ML
                  </button>
                </div>
              </section>

              <section v-if="raioRow.observacao">
                <h3 class="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Observação</h3>
                <div class="whitespace-pre-line">{{ raioRow.observacao }}</div>
              </section>
            </div>
            <div class="flex items-center gap-1.5 border-t px-3 py-2">
              <button type="button" :class="RAIO_BTN" @click="openEdit(raioRow)">
                <NotebookPen class="size-3" /> {{ canEdit ? 'Editar caso' : 'Ver caso' }}
              </button>
              <button type="button" class="ml-auto text-[11px] text-muted-foreground underline" @click="raioId = null">fechar</button>
            </div>
          </div>

          <template v-else>
            <div class="flex min-w-0 flex-col rounded-md border bg-card">
              <div class="rounded-t-md bg-[#1f3a5f] px-3 py-1.5 text-center text-xs font-semibold text-white">Onde agir hoje</div>
              <div class="space-y-1.5 p-2">
                <div
                  v-for="a in agirItens"
                  :key="a.chave"
                  class="grid grid-cols-[12px_minmax(0,1fr)_58px] items-center gap-2 rounded-md border px-2.5 py-1.5 text-xs"
                  :class="a.grave ? 'border-red-300 bg-red-50 dark:border-red-800 dark:bg-red-950/40' : ''"
                >
                  <span class="size-[7px] rounded-full" :class="a.dot" />
                  <div class="min-w-0" :title="a.dica || undefined">
                    <div class="truncate font-bold" :class="a.grave ? 'text-red-700 dark:text-red-300' : ''" :title="a.dica ? undefined : a.titulo">{{ a.titulo }}</div>
                    <div class="truncate text-[11px] text-muted-foreground" :title="a.dica ? undefined : a.detalhe">{{ a.detalhe }}</div>
                  </div>
                  <button
                    type="button"
                    class="h-6 rounded-md border text-[11px] font-semibold hover:bg-muted"
                    :class="a.cartao && cartaoFiltro === a.cartao ? 'ring-2 ring-primary' : ''"
                    @click="agir(a)"
                  >{{ a.acao }}</button>
                </div>
                <div v-if="!agirItens.length" class="rounded-md border px-2.5 py-3 text-center text-xs text-muted-foreground">nada pra agir agora</div>
              </div>
            </div>
            <div class="flex min-w-0 flex-1 flex-col rounded-md border bg-card">
              <div class="rounded-t-md bg-[#1f3a5f] px-3 py-1.5 text-center text-xs font-semibold text-white">Raio-X</div>
              <div class="px-3 py-6 text-center text-xs text-muted-foreground">
                clique num pedido pra ver o Raio-X:<br />rastreio de ida e de volta, SKU, histórico do status, chamado e as ações
              </div>
            </div>
          </template>
        </div>
      </div>
      <!-- 16/11/2026: o quadro dos pedidos Flex sem peça só aqui (saiu de Anúncios Flex). -->
      <LogisticaFlexPedidosSemPeca
        v-if="tab === 'flex' && podeVerFlex && flexPedidosSemPeca.length"
        class="mt-3"
        :pedidos="flexPedidosSemPeca"
        :can-edit="canEdit"
        :cidade="flexLocal.cidade"
        :lote="flexLocal.lote"
        @buscar-pedido="buscarPedidoFlex"
        @mudou="aoMudarFlex"
      />
      <!-- Mobile cards -->
      <div class="md:hidden space-y-2">
        <div
          v-for="c in pagedRows"
          :key="c.id"
          class="border rounded-md p-3 space-y-2 cursor-pointer"
          :class="precisaAtencao(c) ? 'border-red-300 bg-red-50 hover:bg-red-100 dark:bg-red-950/40' : 'hover:bg-muted/20'"
          @click="openEdit(c)"
        >
          <!-- M-580: a caixinha na frente do cartão (só marca; o cartão abre o "Editar caso"). -->
          <div class="flex items-start gap-2">
            <SelecaoLoteCaixa :selecao="selecaoCasos" :item="c" />
            <div class="flex-1 min-w-0">
              <div class="font-medium truncate">{{ c.pedido_bling || '—' }}</div>
              <div class="text-xs text-muted-foreground truncate">
                {{ plataformaExibida(c.plataforma) || '—' }}
                <span
                  v-if="c.envio_flex && podeVerFlex && tab !== 'flex'"
                  class="text-[10px] px-1 py-px rounded border border-violet-300 bg-violet-50 font-semibold text-violet-800 dark:border-violet-700 dark:bg-violet-950/40 dark:text-violet-300"
                  :title="flexSeloTitulo(c)"
                >Flex</span>
                · {{ c.conta || '—' }}
              </div>
              <div v-if="flexAlerta(c)" class="text-[11px] font-medium text-rose-700 dark:text-rose-400">
                Flex sem peça em {{ flexCidade(c) }}: {{ flexAlerta(c) }}
              </div>
              <div v-if="c.produtos && c.produtos.length" class="text-xs mt-0.5 space-y-0.5">
                <div v-for="(p, pi) in c.produtos" :key="pi" class="min-w-0">
                  <span class="block truncate" :title="p.nome || ''">
                    {{ p.nome || '—' }}<span v-if="p.quantidade && p.quantidade > 1"> ×{{ p.quantidade }}</span>
                  </span>
                  <span v-if="p.sku" class="block truncate text-[10px] font-mono text-muted-foreground">{{ p.sku }}</span>
                </div>
              </div>
            </div>
            <span v-if="c.status_bling" class="text-[10px] px-1.5 py-0.5 rounded border border-primary/50 shrink-0">{{ c.status_bling }}</span>
          </div>
          <div v-if="assinatura(c)" class="flex items-start gap-1.5 text-xs text-muted-foreground break-words">
            <span class="flex-1 break-words" :title="statusTooltip(c)">
              {{ assinatura(c) }}
              <span
                v-if="statusResumoData(c)"
                class="block text-[10px] text-muted-foreground/80 mt-0.5"
              >{{ statusResumoData(c) }}</span>
              <span
                v-if="c.status_lido_em"
                class="block text-[10px] text-muted-foreground/60 whitespace-nowrap"
              >lido {{ fmtDesde(c.status_lido_em) }}</span>
            </span>
            <button class="shrink-0 hover:text-foreground" title="Copiar chave" @click.stop="copiarChave(c)">
              <Copy class="size-3.5" />
            </button>
            <button
              v-if="podeAtualizarStatus(c)"
              class="shrink-0 hover:text-foreground disabled:opacity-50"
              :title="TITULO_ATUALIZAR_STATUS"
              aria-label="Atualizar o status"
              :disabled="refreshingMeli.has(c.id)"
              @click.stop="atualizarStatusPlataforma(c)"
            >
              <RefreshCw class="size-3.5" :class="refreshingMeli.has(c.id) ? 'animate-spin' : ''" />
            </button>
          </div>
          <div class="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
            <div>
              <span class="text-muted-foreground">Data:</span> {{ fmtDate(c.data) }}
              <span v-if="ehAmazonTab" class="text-muted-foreground" :title="AMAZON_ENVIO_TITLE[amazonSubDe(c)]"> · {{ AMAZON_ENVIO_LABEL[amazonSubDe(c)] }}</span>
            </div>
            <div>
              <span class="text-muted-foreground">Rastreio:</span> {{ c.rastreio || '—' }}
              <span v-if="c.volta_rastreio" class="text-muted-foreground"> · volta: {{ c.volta_rastreio }}</span>
            </div>
            <div
              v-if="c.volta_localizacao"
              class="col-span-2"
              :class="c.volta_grave ? 'text-rose-700 dark:text-rose-400 font-medium' : ''"
            >
              <span class="text-muted-foreground">↩ Devolução:</span> {{ c.volta_localizacao }}
              <span v-if="c.volta_localizacao_em" class="text-muted-foreground"> · {{ fmtDataHora(c.volta_localizacao_em) }}</span>
            </div>
            <div v-if="!c.volta_localizacao || idaSeparada(c)">
              <span class="text-muted-foreground">{{ idaSeparada(c) ? 'Localização (ida):' : 'Localização:' }}</span>
              <template v-if="proprioSemRastreio(c) && c.localizacao">
                <span :title="DESTINO_TITLE">Destino: {{ c.localizacao }}</span>
              </template>
              <template v-else>{{ c.localizacao || '—' }}</template>
              <!-- Mesma informação de origem da tabela: no celular ela é ainda
                   mais necessária, porque não dá pra passar o mouse e ler o
                   balãozinho. -->
              <template v-if="ehCorreios(c.rastreio)">
                <span
                  v-if="c.localizacao_at"
                  :class="leituraVelha(c) ? 'text-amber-700 dark:text-amber-400' : 'text-muted-foreground'"
                >
                  · Correios, lido {{ fmtDesde(c.rastreio_lido_em || c.localizacao_at) }}
                </span>
                <span v-else class="text-muted-foreground">· sem leitura dos Correios ainda</span>
              </template>
              <button
                v-if="canEdit && (ehCorreios(c.rastreio) || (isAmazon(c) && c.amazon_canal === 'proprio'))"
                class="ml-1 inline-flex align-middle text-muted-foreground hover:text-foreground disabled:opacity-50"
                :title="tituloAtualizarLocalizacao(c)"
                :disabled="refreshingRastreio.has(c.id)"
                @click.stop="atualizarLocalizacao(c)"
              >
                <RefreshCw class="size-3.5" :class="refreshingRastreio.has(c.id) ? 'animate-spin' : ''" />
              </button>
              <div v-if="proprioSemRastreio(c)" class="text-[11px] text-muted-foreground" :title="DESTINO_TITLE">
                {{ blingLidoResumo(c) }}
              </div>
            </div>
            <div><span class="text-muted-foreground">Chamado:</span> {{ situacaoChamado(c) || '—' }}</div>
            <template v-if="ehEnvioProprio(c)">
              <div>
                <span class="text-muted-foreground">Previsão transportadora:</span>
                <span v-if="c.entregue_em" class="text-emerald-700 dark:text-emerald-400">entregue {{ fmtQuando(c.entregue_em) }}</span>
                <span v-else :class="previsaoVencida(c) ? 'text-rose-700 dark:text-rose-400 font-medium' : ''">{{ fmtDia(c.previsao_correios) || '—' }}</span>
              </div>
              <div>
                <span class="text-muted-foreground">Amazon até:</span>
                <span :class="prazoVencido(c) ? 'text-rose-700 dark:text-rose-400 font-medium' : ''">{{ fmtDia(c.prazo_entrega_amazon) || '—' }}</span>
                <span v-if="c.prazo_entrega_amazon && !c.entregue_em" class="text-muted-foreground"> · {{ prazoResumo(c) }}</span>
              </div>
              <div v-if="(c.mensagens_cliente || []).length" class="col-span-2 text-sky-700 dark:text-sky-400">
                ✉ cliente:
                <span v-for="(m, i) in c.mensagens_cliente || []" :key="m.evento">
                  <span v-if="i" aria-hidden="true">· </span>{{ m.evento_label }}
                  <span class="whitespace-nowrap">{{ m.enviado_em ? fmtQuando(m.enviado_em) : '(falhou)' }}
                    <button
                      v-if="canEdit && canInformarAmazon"
                      type="button"
                      class="align-text-bottom px-1 py-0.5 text-sky-700/70 hover:text-sky-900 dark:text-sky-400/70 dark:hover:text-sky-200 disabled:opacity-50"
                      :title="`Enviar de novo ao comprador: ${m.evento_label}`"
                      :aria-label="`Enviar de novo ao comprador: ${m.evento_label}`"
                      :disabled="reenviandoMensagem.has(chaveMensagem(c, m.evento))"
                      @click.stop="reenviarMensagemCliente(c, m)"
                    >
                      <RefreshCw class="size-3.5 inline" :class="reenviandoMensagem.has(chaveMensagem(c, m.evento)) ? 'animate-spin' : ''" />
                    </button>
                  </span>
                </span>
              </div>
              <div v-if="suspensaoResumo(c)" class="col-span-2" :class="c.suspensao_status === 'solicitada' ? 'text-emerald-700 dark:text-emerald-400' : c.suspensao_status === 'falhou' ? 'text-rose-700 dark:text-rose-400' : 'text-muted-foreground'">{{ suspensaoResumo(c) }}</div>
            </template>
          </div>
          <button
            v-if="ehEnvioProprio(c) && podeSuspender(c)"
            class="inline-flex items-center gap-1 text-xs px-2 py-1 rounded border border-rose-300 text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-700 dark:text-rose-400"
            :disabled="suspendendo.has(c.id)"
            @click.stop="suspenderEntrega(c)"
          >
            <Ban class="size-3" :class="suspendendo.has(c.id) ? 'animate-pulse' : ''" />
            Suspender entrega
          </button>
          <div
            v-if="c.divergencia"
            class="text-xs text-amber-700 dark:text-amber-400 border border-amber-300 dark:border-amber-700 rounded px-2 py-1"
          >
            <span class="font-medium">Divergência:</span> {{ c.divergencia }}
          </div>
          <button
            v-if="canEdit && isMl(c) && c.pedido_marketplace && c.acao_resumo.includes('Abrir chamado')"
            class="inline-flex items-center gap-1 text-xs px-2 py-1 rounded border hover:bg-muted/40 disabled:opacity-50"
            :disabled="sendingChamado.has(c.id)"
            @click.stop="enviarChamado(c)"
          >
            <Send class="size-3" :class="sendingChamado.has(c.id) ? 'animate-pulse' : ''" />
            enviar chamado
          </button>
          <div v-if="chamadoAutoAviso(c)" class="text-[11px] text-rose-700 dark:text-rose-400">
            {{ chamadoAutoAviso(c) }}
          </div>
          <button
            v-if="canEdit && c.pedido_bling && temStatusBlingAcao(c)"
            class="inline-flex items-center gap-1 text-xs px-2 py-1 rounded border hover:bg-muted/40 disabled:opacity-50"
            :disabled="aplicandoStatus.has(c.id)"
            @click.stop="aplicarStatusBling(c)"
          >
            <ArrowLeftRight class="size-3" :class="aplicandoStatus.has(c.id) ? 'animate-pulse' : ''" />
            Status Bling
          </button>
          <button
            v-if="canEdit && c.pedido_bling && c.acao_resumo.includes('Mensagem Bling')"
            class="inline-flex items-center gap-1 text-xs px-2 py-1 rounded border hover:bg-muted/40 disabled:opacity-50"
            :disabled="aplicandoBling.has(c.id)"
            @click.stop="aplicarMensagemBling(c)"
          >
            <NotebookPen class="size-3" :class="aplicandoBling.has(c.id) ? 'animate-pulse' : ''" />
            Mensagem Bling
          </button>
          <button
            v-if="canEdit && c.pedido_marketplace && c.acao_resumo.includes('Mensagem Threema')"
            class="inline-flex items-center gap-1 text-xs px-2 py-1 rounded border hover:bg-muted/40 disabled:opacity-50"
            :disabled="refreshingMeli.has(c.id)"
            @click.stop="enviarThreemaPedido(c)"
          >
            <MessageCircle class="size-3" :class="refreshingMeli.has(c.id) ? 'animate-pulse' : ''" />
            Enviar Threema
          </button>
        </div>
        <div v-if="!loading && filteredRows.length === 0" class="text-center text-sm text-muted-foreground py-6 border rounded-md">
          {{ rows.length === 0 ? 'nenhum caso' : 'nenhum caso com esses filtros' }}
        </div>
      </div>

      <!-- Paginação -->
      <div v-if="filteredRows.length > PAGE_SIZE" class="flex items-center justify-between gap-3 pt-1">
        <span class="text-xs text-muted-foreground">
          {{ pageStart }}–{{ pageEnd }} de {{ filteredRows.length }}
        </span>
        <div class="flex items-center gap-1">
          <Button size="sm" variant="outline" :disabled="page <= 1" @click="goToPage(page - 1)">
            <ChevronLeft class="size-4" />
          </Button>
          <span class="text-xs text-muted-foreground px-2 whitespace-nowrap">
            página {{ page }} de {{ totalPages }}
          </span>
          <Button size="sm" variant="outline" :disabled="page >= totalPages" @click="goToPage(page + 1)">
            <ChevronRight class="size-4" />
          </Button>
        </div>
      </div>
    </template>

    <!-- ============ ABA STATUS ============ -->
    <!-- ============ ABA STATUS (12/11: padrão de Chamados/Conciliação, tela inteira —
         sem "Onde agir hoje" nem Raio-X) ============ -->
    <template v-else-if="tab === 'status'">
      <!-- filtros (mesmo formato das outras abas) -->
      <div class="flex flex-wrap items-center gap-1.5 text-xs">
        <label class="inline-flex h-7 items-center gap-1 rounded-md border bg-card px-2">
          <span class="font-semibold text-muted-foreground">Plataforma</span>
          <select v-model="statusFiltroPlataforma" class="bg-transparent outline-none">
            <option value="">Todas</option>
            <option v-for="p in statusPlataformas.nomes" :key="p" :value="p.toLowerCase()">{{ plataformaRegraNome(p) || p }}</option>
            <option v-if="statusPlataformas.temGeral" value="__geral__">Geral (sem plataforma)</option>
          </select>
        </label>
        <label class="inline-flex h-7 min-w-0 items-center gap-1 rounded-md border bg-card px-2">
          <Search class="size-3.5 text-muted-foreground" />
          <input v-model="statusBusca" class="w-80 bg-transparent outline-none" placeholder="buscar status (cole o status copiado no pedido)…" />
        </label>
        <button
          v-if="statusFiltroPlataforma || statusBusca"
          type="button"
          class="text-muted-foreground underline"
          @click="statusFiltroPlataforma = ''; statusBusca = ''"
        >limpar</button>
        <!-- M-560: à direita, a peça comum (Selecionar todos | lixeira | "261 regras · 0
             selecionadas" ×), no lugar do "N de M regras". A janela da lixeira: "2 regras serão
             removidas:", "Plataforma · Status Plataforma" de cada uma e a pergunta de hoje. -->
        <SelecaoLoteBarra :selecao="selecaoStatus">
          <template #janela="{ itens }">
            <p class="text-xs" data-texto="pergunta">{{ itens.length === 1 ? 'Remover este status?' : 'Remover estes status?' }}</p>
          </template>
        </SelecaoLoteBarra>
      </div>
      <SelecaoLoteResultado :selecao="selecaoStatus" />

      <!-- cartões: regras por plataforma; clicar filtra (clicar de novo tira o filtro) -->
      <div class="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        <button
          v-for="k in statusCartoes"
          :key="k.k || 'todas'"
          type="button"
          class="rounded-md border bg-card px-3 py-1.5 text-center hover:bg-muted/40 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          :class="k.k && statusFiltroPlataforma === k.k ? 'ring-2 ring-primary' : ''"
          :title="!k.k ? 'mostrar todas' : statusFiltroPlataforma === k.k ? 'tirar o filtro' : `filtrar: ${k.label}`"
          @click="statusFiltroPlataforma = !k.k || statusFiltroPlataforma === k.k ? '' : k.k"
        >
          <span class="block text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">{{ k.label }}</span>
          <span class="block text-xl font-bold leading-tight">{{ k.n }}</span>
        </button>
      </div>

      <div v-if="statusError" class="text-sm text-red-500">erro: {{ statusError }}</div>

      <!-- Desktop: tabela inteira (edição inline por célula) -->
      <div class="hidden rounded-md border bg-card md:block">
        <div class="relative flex items-center justify-center rounded-t-md bg-[#1f3a5f] px-3 py-1.5 text-xs font-semibold text-white">
          <span>Regras da aba Status — o que o sistema faz em cada combinação</span>
          <span class="absolute right-3 hidden text-[11px] font-normal text-slate-300 xl:block">clique numa célula para editar</span>
        </div>
        <div class="overflow-x-auto">
        <table class="w-full min-w-[1100px] border-collapse text-[11.5px]">
          <thead class="bg-muted text-[10px] uppercase tracking-wide text-muted-foreground">
            <tr>
              <!-- M-560: a caixinha de seleção na 1ª coluna, com o cabeçalho vazio. -->
              <th class="w-8 border-b px-2 py-1" rowspan="2" aria-label="Seleção" data-coluna="selecao"></th>
              <th class="border-b px-2 py-1 text-center font-semibold" colspan="4">Quando vale</th>
              <th class="border-b border-l border-l-slate-300 px-2 py-1 text-center font-semibold dark:border-l-slate-600" colspan="6">O que o sistema faz</th>
            </tr>
            <tr class="whitespace-nowrap text-left">
              <th class="border-b px-2 py-1 font-semibold">Plataforma</th>
              <th class="border-b px-2 py-1 font-semibold">Status Plataforma</th>
              <th class="border-b px-2 py-1 font-semibold">Status Atual (Bling)</th>
              <th class="border-b px-2 py-1 font-semibold" :title="LOCALIZACAO_CONTEM_TITLE">Localização contém</th>
              <th class="border-b border-l border-l-slate-300 px-2 py-1 font-semibold dark:border-l-slate-600">Alterar Status Bling</th>
              <th class="border-b px-2 py-1 font-semibold">Monitorar</th>
              <th class="border-b px-2 py-1 font-semibold">Abrir Chamado</th>
              <th class="border-b px-2 py-1 font-semibold">Mensagem do Chamado</th>
              <th class="border-b px-2 py-1 font-semibold">Mensagem Bling</th>
              <th class="border-b px-2 py-1 font-semibold">Mensagem Threema</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="s in statusRowsFiltradas" :key="`${s.id}:${statusLinhaVersao[s.id] || 0}`" class="border-b align-top hover:bg-muted/40">
              <!-- M-560: a caixinha só marca (não abre nem edita a célula). -->
              <td class="px-2 py-1 text-center align-top" data-coluna="selecao" @click.stop>
                <SelecaoLoteCaixa :selecao="selecaoStatus" :item="s" />
              </td>
              <!-- Plataforma (lista: as 4 plataformas ou geral) -->
              <td class="px-2 py-1 whitespace-nowrap align-top" @click="startEdit(s, 'plataforma')">
                <select
                  v-if="isEditing(s, 'plataforma')"
                  v-model="editValue"
                  autofocus
                  class="w-40 rounded border bg-background px-1.5 py-1 text-sm"
                  @change="commitEdit(s)"
                  @blur="commitEdit(s)"
                  @keydown.esc="cancelEdit"
                >
                  <option value="">Geral (todas)</option>
                  <option v-for="p in plataformaOpcoesPara(s.plataforma)" :key="p.value" :value="p.value">{{ p.label }}</option>
                </select>
                <span v-else :class="[canEdit ? 'cursor-pointer' : '', s.plataforma ? '' : 'text-muted-foreground']">{{ plataformaRegraNome(s.plataforma) || 'Geral' }}</span>
              </td>
              <!-- Status Plataforma -->
              <td class="px-2 py-1 align-top" @click="startEdit(s, 'status_plataforma')">
                <input
                  v-if="isEditing(s, 'status_plataforma')"
                  v-model="editValue"
                  autofocus
                  class="w-64 rounded border bg-background px-1.5 py-1 text-sm"
                  @blur="commitEdit(s)"
                  @keydown.enter.prevent="commitEdit(s)"
                  @keydown.esc="cancelEdit"
                />
                <span v-else :class="[canEdit ? 'cursor-text' : '', s.status_plataforma ? 'font-medium' : 'text-muted-foreground']">{{ s.status_plataforma || '—' }}</span>
              </td>
              <!-- Status Atual (um ou mais status do Bling; a regra vale pra qualquer um) -->
              <td class="px-2 py-1 align-top">
                <StatusBlingMultiSelect
                  :model-value="statusAtuaisDe(s.status_atual)"
                  :opcoes="opcoes.status_bling_options"
                  :disabled="!canEdit || statusBusy.has(s.id)"
                  @save="(v) => patchStatusField(s.id, { status_atual: v })"
                />
              </td>
              <!-- Localização contém (condição opcional; palavras separadas por ";") -->
              <td class="px-2 py-1 align-top" :title="LOCALIZACAO_CONTEM_TITLE" @click="startEdit(s, 'localizacao_contem')">
                <input
                  v-if="isEditing(s, 'localizacao_contem')"
                  v-model="editValue"
                  autofocus
                  placeholder="ex.: apreendido; extraviado"
                  class="w-52 rounded border bg-background px-1.5 py-1 text-sm"
                  @blur="commitEdit(s)"
                  @keydown.enter.prevent="commitEdit(s)"
                  @keydown.esc="cancelEdit"
                />
                <div v-else-if="palavrasLocalizacao(s.localizacao_contem).length" class="flex flex-wrap gap-1" :class="canEdit ? 'cursor-text' : ''">
                  <span
                    v-for="w in palavrasLocalizacao(s.localizacao_contem)"
                    :key="w"
                    class="text-xs px-2 py-0.5 rounded border border-amber-400/70 bg-amber-50 text-amber-900 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-200"
                  >{{ w }}</span>
                </div>
                <span v-else class="text-muted-foreground" :class="canEdit ? 'cursor-text' : ''">—</span>
              </td>
              <!-- Alterar Status Bling (dropdown com os status conhecidos do Bling) -->
              <td class="whitespace-nowrap border-l border-l-slate-300 px-2 py-1 align-top dark:border-l-slate-600" @click="startEdit(s, 'alterar_status_bling')">
                <select
                  v-if="isEditing(s, 'alterar_status_bling')"
                  v-model="editValue"
                  autofocus
                  class="w-44 rounded border bg-background px-1.5 py-1 text-sm"
                  @change="commitEdit(s)"
                  @blur="commitEdit(s)"
                  @keydown.esc="cancelEdit"
                >
                  <option value="">— não altera —</option>
                  <option v-for="opt in opcoes.status_bling_options" :key="opt" :value="opt">{{ opt }}</option>
                </select>
                <template v-else>
                  <span v-if="s.alterar_status_bling" class="text-xs px-2 py-0.5 rounded border border-primary/50" :class="canEdit ? 'cursor-pointer' : ''">{{ s.alterar_status_bling }}</span>
                  <span v-else class="text-muted-foreground" :class="canEdit ? 'cursor-pointer' : ''">—</span>
                </template>
              </td>
              <!-- Monitoramento (toggle direto) -->
              <td class="px-3 py-1 whitespace-nowrap align-top">
                <label class="inline-flex items-center gap-1.5" :class="canEdit ? 'cursor-pointer' : ''">
                  <input
                    type="checkbox"
                    :checked="s.monitoramento"
                    :disabled="!canEdit || statusBusy.has(s.id)"
                    class="size-4"
                    @change="toggleStatusBool(s, 'monitoramento')"
                  />
                  <span :class="s.monitoramento ? 'text-emerald-500' : 'text-muted-foreground'">{{ s.monitoramento ? 'Sim' : 'Não' }}</span>
                </label>
              </td>
              <!-- Abrir Chamado (toggle direto) -->
              <td class="px-3 py-1 whitespace-nowrap align-top">
                <label class="inline-flex items-center gap-1.5" :class="canEdit ? 'cursor-pointer' : ''">
                  <input
                    type="checkbox"
                    :checked="s.abrir_chamado"
                    :disabled="!canEdit || statusBusy.has(s.id)"
                    class="size-4"
                    @change="toggleStatusBool(s, 'abrir_chamado')"
                  />
                  <span :class="s.abrir_chamado ? 'text-emerald-500' : 'text-muted-foreground'">{{ s.abrir_chamado ? 'Sim' : 'Não' }}</span>
                </label>
              </td>
              <!-- Mensagem do Chamado (textarea inline) -->
              <td class="px-2 py-1 text-xs max-w-[340px] align-top" @click="startEdit(s, 'mensagem_chamado')">
                <textarea
                  v-if="isEditing(s, 'mensagem_chamado')"
                  v-model="editValue"
                  autofocus
                  rows="3"
                  placeholder="texto, link ou foto (cole a URL)"
                  class="w-80 rounded border bg-background px-1.5 py-1 text-sm resize-y"
                  @blur="commitEdit(s)"
                  @keydown.esc="cancelEdit"
                />
                <span v-else class="break-words whitespace-pre-line" :class="[canEdit ? 'cursor-text' : '', s.mensagem_chamado ? 'text-muted-foreground' : 'text-muted-foreground/60']">{{ s.mensagem_chamado || '—' }}</span>
                <!-- Anexos de imagem -->
                <div class="mt-1.5 flex flex-wrap items-center gap-1.5" @click.stop>
                  <div v-for="a in s.anexos || []" :key="a.id" class="relative group">
                    <a :href="anexoUrl(a.id)" target="_blank" rel="noopener" :title="a.filename">
                      <img :src="anexoUrl(a.id)" :alt="a.filename" class="size-10 rounded border object-cover" />
                    </a>
                    <button
                      v-if="canEdit"
                      class="absolute -right-1 -top-1 hidden rounded-full bg-red-500 p-0.5 text-white group-hover:block disabled:opacity-50"
                      title="Remover imagem"
                      :disabled="statusBusy.has(s.id)"
                      @click="removeAnexo(s, a.id)"
                    >
                      <X class="size-3" />
                    </button>
                  </div>
                  <label
                    v-if="canEdit"
                    class="inline-flex size-10 cursor-pointer items-center justify-center rounded border border-dashed text-muted-foreground hover:text-foreground"
                    :class="statusBusy.has(s.id) ? 'pointer-events-none opacity-50' : ''"
                    title="Anexar imagem"
                  >
                    <ImagePlus class="size-4" />
                    <input type="file" accept="image/*" class="hidden" :disabled="statusBusy.has(s.id)" @change="uploadAnexo(s, $event)" />
                  </label>
                </div>
              </td>
              <!-- Mensagem Bling (textarea inline) -->
              <td class="px-2 py-1 text-xs max-w-[300px] align-top" @click="startEdit(s, 'mensagem_bling')">
                <textarea
                  v-if="isEditing(s, 'mensagem_bling')"
                  v-model="editValue"
                  autofocus
                  rows="3"
                  placeholder="texto a colar no Bling"
                  class="w-72 rounded border bg-background px-1.5 py-1 text-sm resize-y"
                  @blur="commitEdit(s)"
                  @keydown.esc="cancelEdit"
                />
                <span v-else class="break-words whitespace-pre-line" :class="[canEdit ? 'cursor-text' : '', s.mensagem_bling ? 'text-muted-foreground' : 'text-muted-foreground/60']">{{ s.mensagem_bling || '—' }}</span>
              </td>
              <!-- Mensagem Threema (textarea inline) -->
              <td class="px-2 py-1 text-xs max-w-[300px] align-top" @click="startEdit(s, 'mensagem_threema')">
                <textarea
                  v-if="isEditing(s, 'mensagem_threema')"
                  v-model="editValue"
                  autofocus
                  rows="3"
                  placeholder="mensagem p/ notificar as pessoas"
                  class="w-72 rounded border bg-background px-1.5 py-1 text-sm resize-y"
                  @blur="commitEdit(s)"
                  @keydown.esc="cancelEdit"
                />
                <span v-else class="break-words whitespace-pre-line" :class="[canEdit ? 'cursor-text' : '', s.mensagem_threema ? 'text-muted-foreground' : 'text-muted-foreground/60']">{{ s.mensagem_threema || '—' }}</span>
                <!-- Quem recebe: etiquetas de leitura (Cadastros › Envios Threema,
                     só admin muda — tarefa 16, F4/C11); o Enviar segue para
                     quem edita a Logística. -->
                <div v-if="s.mensagem_threema" class="mt-1 flex flex-wrap items-center gap-1" @click.stop>
                  <button
                    v-if="canEdit"
                    class="inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] text-primary hover:bg-primary/10 disabled:opacity-50"
                    title="Enviar Mensagem Threema para quem recebe esta regra"
                    :disabled="statusBusy.has(s.id)"
                    @click.stop="enviarThreema(s)"
                  >
                    <Send class="size-3" /> Enviar
                  </button>
                  <ThreemaRegraQuemRecebe :regra-id="s.id" :quem="quemRecebeDaRegra(threemaRegras, s.id)" />
                </div>
              </td>
            </tr>
            <tr v-if="!statusLoading && statusRowsFiltradas.length === 0">
              <td colspan="11" class="px-3 py-6 text-center text-muted-foreground">
                {{ statusRows.length ? 'nenhum status bate com o filtro' : 'nenhum status' }}
              </td>
            </tr>
          </tbody>
        </table>
        </div>
        <div class="border-t px-3 py-1.5 text-center text-[11px] text-muted-foreground">
          Clique numa célula para editar só aquele campo. Na Mensagem do Chamado dá para anexar imagem (botão de foto) ou colar uma URL.
          "Localização contém" é opcional — passe o mouse no título da coluna para ver como funciona.
        </div>
      </div>

      <!-- Mobile cards (campos editáveis diretos) -->
      <div class="md:hidden space-y-2">
        <div v-for="s in statusRowsFiltradas" :key="`${s.id}:${statusLinhaVersao[s.id] || 0}`" class="border rounded-md p-3 space-y-2">
          <!-- M-560: a caixinha na frente do cartão (no lugar da lixeira, que foi para a barra). -->
          <div class="flex items-start gap-2">
            <SelecaoLoteCaixa :selecao="selecaoStatus" :item="s" />
            <div class="flex-1 min-w-0 text-xs text-muted-foreground">Status</div>
          </div>
          <div>
            <label class="text-xs text-muted-foreground">Plataforma</label>
            <select
              :value="plataformaCanonica(s.plataforma)"
              :disabled="!canEdit || statusBusy.has(s.id)"
              class="w-full rounded border bg-background px-2 py-1 text-sm"
              @change="patchStatusField(s.id, { plataforma: ($event.target as HTMLSelectElement).value || null })"
            >
              <option value="">Geral (todas)</option>
              <option v-for="p in plataformaOpcoesPara(s.plataforma)" :key="p.value" :value="p.value">{{ p.label }}</option>
            </select>
          </div>
          <div>
            <label class="text-xs text-muted-foreground">Status Plataforma</label>
            <input
              :value="s.status_plataforma || ''"
              :disabled="!canEdit || statusBusy.has(s.id)"
              class="w-full rounded border bg-background px-2 py-1 text-sm"
              @change="patchStatusField(s.id, { status_plataforma: ($event.target as HTMLInputElement).value.trim() || null })"
            />
          </div>
          <div>
            <label class="text-xs text-muted-foreground">Status Atual</label>
            <StatusBlingMultiSelect
              :model-value="statusAtuaisDe(s.status_atual)"
              :opcoes="opcoes.status_bling_options"
              :disabled="!canEdit || statusBusy.has(s.id)"
              bloco
              @save="(v) => patchStatusField(s.id, { status_atual: v })"
            />
          </div>
          <div>
            <label class="text-xs text-muted-foreground" :title="LOCALIZACAO_CONTEM_TITLE">Localização contém</label>
            <input
              :value="s.localizacao_contem || ''"
              :disabled="!canEdit || statusBusy.has(s.id)"
              placeholder="ex.: apreendido; extraviado"
              class="w-full rounded border bg-background px-2 py-1 text-sm"
              @change="patchStatusField(s.id, { localizacao_contem: ($event.target as HTMLInputElement).value.trim() || null })"
            />
          </div>
          <div>
            <label class="text-xs text-muted-foreground">Alterar Status Bling</label>
            <select
              :value="s.alterar_status_bling || ''"
              :disabled="!canEdit || statusBusy.has(s.id)"
              class="w-full rounded border bg-background px-2 py-1 text-sm"
              @change="patchStatusField(s.id, { alterar_status_bling: ($event.target as HTMLSelectElement).value || null })"
            >
              <option value="">— não altera —</option>
              <option v-for="opt in opcoes.status_bling_options" :key="opt" :value="opt">{{ opt }}</option>
            </select>
          </div>
          <div class="flex flex-wrap items-center gap-4">
            <label class="flex items-center gap-2 text-sm">
              <input type="checkbox" :checked="s.monitoramento" :disabled="!canEdit || statusBusy.has(s.id)" class="size-4" @change="toggleStatusBool(s, 'monitoramento')" />
              Monitoramento
            </label>
            <label class="flex items-center gap-2 text-sm">
              <input type="checkbox" :checked="s.abrir_chamado" :disabled="!canEdit || statusBusy.has(s.id)" class="size-4" @change="toggleStatusBool(s, 'abrir_chamado')" />
              Abrir chamado
            </label>
          </div>
          <div>
            <label class="text-xs text-muted-foreground">Mensagem do Chamado</label>
            <textarea
              :value="s.mensagem_chamado || ''"
              :disabled="!canEdit || statusBusy.has(s.id)"
              rows="2"
              placeholder="texto, link ou foto (cole a URL)"
              class="w-full rounded border bg-background px-2 py-1 text-sm resize-y"
              @change="patchStatusField(s.id, { mensagem_chamado: ($event.target as HTMLTextAreaElement).value.trim() || null })"
            />
            <div class="mt-1.5 flex flex-wrap items-center gap-1.5">
              <div v-for="a in s.anexos || []" :key="a.id" class="relative">
                <a :href="anexoUrl(a.id)" target="_blank" rel="noopener" :title="a.filename">
                  <img :src="anexoUrl(a.id)" :alt="a.filename" class="size-12 rounded border object-cover" />
                </a>
                <button
                  v-if="canEdit"
                  class="absolute -right-1 -top-1 rounded-full bg-red-500 p-0.5 text-white disabled:opacity-50"
                  title="Remover imagem"
                  :disabled="statusBusy.has(s.id)"
                  @click="removeAnexo(s, a.id)"
                >
                  <X class="size-3" />
                </button>
              </div>
              <label
                v-if="canEdit"
                class="inline-flex size-12 cursor-pointer items-center justify-center rounded border border-dashed text-muted-foreground"
                :class="statusBusy.has(s.id) ? 'pointer-events-none opacity-50' : ''"
                title="Anexar imagem"
              >
                <ImagePlus class="size-5" />
                <input type="file" accept="image/*" class="hidden" :disabled="statusBusy.has(s.id)" @change="uploadAnexo(s, $event)" />
              </label>
            </div>
          </div>
          <div>
            <label class="text-xs text-muted-foreground">Mensagem Bling</label>
            <textarea
              :value="s.mensagem_bling || ''"
              :disabled="!canEdit || statusBusy.has(s.id)"
              rows="2"
              placeholder="texto a colar no Bling"
              class="w-full rounded border bg-background px-2 py-1 text-sm resize-y"
              @change="patchStatusField(s.id, { mensagem_bling: ($event.target as HTMLTextAreaElement).value.trim() || null })"
            />
          </div>
          <div>
            <label class="text-xs text-muted-foreground">Mensagem Threema</label>
            <textarea
              :value="s.mensagem_threema || ''"
              :disabled="!canEdit || statusBusy.has(s.id)"
              rows="2"
              placeholder="mensagem p/ notificar as pessoas"
              class="w-full rounded border bg-background px-2 py-1 text-sm resize-y"
              @change="patchStatusField(s.id, { mensagem_threema: ($event.target as HTMLTextAreaElement).value.trim() || null })"
            />
            <div v-if="s.mensagem_threema" class="mt-1 flex flex-wrap items-center gap-1">
              <button
                v-if="canEdit"
                class="inline-flex items-center gap-1 rounded border px-2 py-1 text-xs text-primary hover:bg-primary/10 disabled:opacity-50"
                :disabled="statusBusy.has(s.id)"
                @click="enviarThreema(s)"
              >
                <Send class="size-3.5" /> Enviar Threema
              </button>
              <ThreemaRegraQuemRecebe :regra-id="s.id" :quem="quemRecebeDaRegra(threemaRegras, s.id)" />
            </div>
          </div>
        </div>
        <div v-if="!statusLoading && statusRowsFiltradas.length === 0" class="text-center text-sm text-muted-foreground py-6 border rounded-md">
          {{ statusRows.length ? 'nenhum status bate com o filtro' : 'nenhum status' }}
        </div>
      </div>
    </template>

    <!-- ============ ABA NOTAS FISCAIS (17/11/2026, Novos procedimentos 7) ============ -->
    <!-- A tela Notas fiscais de antes (/notas-fiscais), com os mesmos filtros,
         colunas e o XML — e o botão PDF e a marca de pedido cancelado. -->
    <NotasFiscaisPainel v-else-if="tab === 'notas'" embutido />

    <!-- Modal "Novo status" (aba Status) -->
    <div v-if="showStatusForm" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="showStatusForm = false">
      <div class="bg-background border rounded-lg w-full max-w-lg p-5 space-y-4 max-h-[90vh] overflow-y-auto">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">Novo status</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="showStatusForm = false">
            <X class="size-4" />
          </Button>
        </div>

        <div>
          <Label>Plataforma</Label>
          <select
            v-model="statusForm.plataforma"
            class="w-full rounded-md border bg-background px-2 py-1.5 text-sm"
          >
            <option value="">Geral (todas as plataformas)</option>
            <option v-for="p in STATUS_PLATAFORMA_OPCOES" :key="p.value" :value="p.value">{{ p.label }}</option>
          </select>
        </div>
        <div>
          <Label>Status Plataforma</Label>
          <Input v-model="statusForm.status_plataforma" />
        </div>
        <div>
          <Label>Status Atual</Label>
          <StatusBlingMultiSelect
            v-model="statusForm.status_atual"
            :opcoes="opcoes.status_bling_options"
            bloco
          />
          <p class="mt-1 text-xs text-muted-foreground">
            Marque um ou mais: a regra vale pra qualquer um deles. Nenhum = qualquer status.
          </p>
        </div>
        <div>
          <Label>Localização contém</Label>
          <Input v-model="statusForm.localizacao_contem" placeholder="ex.: apreendido; extraviado" />
          <p class="mt-1 text-xs text-muted-foreground">
            Opcional. A regra só vale quando a Localização do pedido tem uma dessas palavras (separe por ";";
            maiúscula e acento não importam). Quando vale, ela passa na frente das regras sem condição deste
            Status Plataforma nos Status Atual que ela lista; nos outros, a regra sem condição continua valendo.
          </p>
        </div>
        <div>
          <Label>Alterar Status Bling</Label>
          <select
            v-model="statusForm.alterar_status_bling"
            class="w-full rounded-md border bg-background px-2 py-1.5 text-sm"
          >
            <option value="">— não altera —</option>
            <option v-for="opt in opcoes.status_bling_options" :key="opt" :value="opt">{{ opt }}</option>
          </select>
        </div>
        <div class="flex flex-wrap items-center gap-4">
          <label class="flex items-center gap-2 text-sm">
            <input v-model="statusForm.monitoramento" type="checkbox" class="size-4" />
            Monitoramento
          </label>
          <label class="flex items-center gap-2 text-sm">
            <input v-model="statusForm.abrir_chamado" type="checkbox" class="size-4" />
            Abrir chamado
          </label>
        </div>
        <div>
          <Label>Mensagem do Chamado</Label>
          <textarea
            v-model="statusForm.mensagem_chamado"
            rows="3"
            placeholder="texto ou link"
            class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y"
          />
          <p class="mt-1 text-xs text-muted-foreground">Depois de salvar, dá pra anexar imagens direto na linha.</p>
        </div>
        <div>
          <Label>Mensagem Bling</Label>
          <textarea
            v-model="statusForm.mensagem_bling"
            rows="3"
            placeholder="texto a colar no Bling"
            class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y"
          />
        </div>
        <div>
          <Label>Mensagem Threema</Label>
          <textarea
            v-model="statusForm.mensagem_threema"
            rows="3"
            placeholder="mensagem p/ notificar as pessoas"
            class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y"
          />
          <p class="mt-1 text-xs text-muted-foreground" data-quem-recebe-nova>
            Vai para a lista padrão da Mensagem da regra. Uma lista só desta regra, só admin
            escolhe, em Cadastros › Threema.
          </p>
        </div>

        <p v-if="statusFormErro" class="text-sm text-red-500" data-erro-nova-regra>{{ statusFormErro }}</p>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" @click="showStatusForm = false">Cancelar</Button>
          <Button :disabled="statusSaving" @click="saveStatusForm">
            {{ statusSaving ? 'Salvando…' : 'Salvar' }}
          </Button>
        </div>
      </div>
    </div>

    <!-- Modal: Abrir chamado no Melhor Envio (Amazon Envio próprio, 18/11/2026) -->
    <div v-if="abrirMe.open" class="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" data-abrir-me-janela @click.self="fecharAbrirMe">
      <div class="max-h-[90vh] w-full max-w-xl space-y-3 overflow-y-auto rounded-lg border bg-background p-5 text-sm">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">Abrir chamado no Melhor Envio · {{ abrirMe.linha?.pedido_bling || abrirMe.linha?.pedido_marketplace }}</h2>
          <Button class="ml-auto" size="sm" variant="ghost" :disabled="abrirMe.enviando" @click="fecharAbrirMe">
            <X class="size-4" />
          </Button>
        </div>
        <div v-if="abrirMe.linha" class="rounded-md border bg-muted/40 px-3 py-2 text-xs leading-relaxed">
          <div><span class="text-muted-foreground">{{ abrirMe.linha.conta || '—' }} · Amazon Envio próprio · pedido</span> <b class="font-mono">{{ abrirMe.linha.pedido_marketplace || '—' }}</b></div>
          <div><span class="text-muted-foreground">Correios</span> <b class="font-mono">{{ abrirMe.linha.rastreio }}</b><span v-if="abrirMe.linha.localizacao" class="text-muted-foreground"> · {{ abrirMe.linha.localizacao }}</span></div>
          <div v-if="abrirMe.linha.entregue_em || (abrirMe.linha.produtos || []).length">
            <template v-if="abrirMe.linha.entregue_em"><span class="text-muted-foreground">entregue</span> {{ fmtDataHora(abrirMe.linha.entregue_em) }}</template>
            <span v-if="(abrirMe.linha.produtos || []).length" class="text-muted-foreground"><template v-if="abrirMe.linha.entregue_em"> · </template>{{ (abrirMe.linha.produtos || []).map((p) => p.nome).filter(Boolean).join(' + ') }}</span>
          </div>
        </div>
        <div v-if="abrirMe.carregando" class="py-6 text-center text-muted-foreground"><RefreshCw class="mr-1.5 inline size-4 animate-spin" /> buscando o envio no Melhor Envio…</div>
        <template v-else-if="abrirMe.dados">
          <label class="block space-y-1">
            <span class="font-semibold">O que houve com o envio?</span>
            <span class="block text-xs text-muted-foreground">Os motivos são os do Melhor Envio (a mesma lista do "Iniciar atendimento" no site deles).</span>
            <select v-model="abrirMe.motivo" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm" data-abrir-me-motivo>
              <option value="" disabled>Escolha o motivo</option>
              <option v-for="m in abrirMe.dados.motivos" :key="m.slug" :value="m.slug">{{ m.nome }}</option>
            </select>
          </label>
          <div v-if="abrirMe.consultando" class="text-xs text-muted-foreground"><RefreshCw class="mr-1 inline size-3 animate-spin" /> consultando o Melhor Envio…</div>
          <div
            v-else-if="abrirMe.consulta && (abrirMe.consulta.titulo || abrirMe.consulta.detalhes.length)"
            class="rounded-md border px-3 py-2 text-xs"
            :class="abrirMe.consulta.liberado ? 'border-sky-200 bg-sky-50 text-sky-900 dark:border-sky-800 dark:bg-sky-950/40 dark:text-sky-200' : 'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200'"
            data-abrir-me-consulta
          >
            <div v-if="abrirMe.consulta.titulo" class="font-semibold">{{ abrirMe.consulta.titulo }}</div>
            <div v-if="abrirMe.consulta.texto" class="mt-0.5 whitespace-pre-line">{{ abrirMe.consulta.texto }}</div>
            <div v-if="abrirMe.consulta.detalhes.length" class="mt-1 grid grid-cols-2 gap-x-3 gap-y-0.5">
              <div v-for="d in abrirMe.consulta.detalhes" :key="d.chave + d.titulo"><span class="opacity-75">{{ d.titulo }}:</span> <b class="font-semibold">{{ d.valor }}</b></div>
            </div>
          </div>
          <div v-if="meComo === 'site'" class="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
            Esse motivo tem formulário próprio no Melhor Envio (campo a campo).
            <a :href="abrirMe.dados.url_site" target="_blank" rel="noopener" class="font-semibold underline">Abrir pelo site do Melhor Envio</a> — depois ele entra sozinho na aba Chamados.
          </div>
          <template v-if="meComo === 'acareacao'">
            <label class="block space-y-1">
              <span class="font-semibold">Nome de quem recebeu o pedido</span>
              <input v-model="abrirMe.recebedor" :maxlength="ME_RECEBEDOR_MAX" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm" />
            </label>
          </template>
          <label v-if="meComo === 'acareacao' || meComo === 'descricao' || meComo === 'atraso'" class="block space-y-1">
            <span class="font-semibold">{{ meComo === 'atraso' ? 'Descrição (opcional)' : 'Descrição da ocorrência' }}</span>
            <textarea v-model="abrirMe.descricao" rows="5" :maxlength="ME_DESCRICAO_MAX" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm" data-abrir-me-descricao />
            <span class="block text-right text-[11px] tabular-nums text-muted-foreground">{{ abrirMe.descricao.trim().length }}/{{ ME_DESCRICAO_MAX }}</span>
          </label>
          <div v-if="meComo === 'acareacao'" class="space-y-1 text-xs">
            <div class="flex items-center gap-2">
              <label class="inline-flex shrink-0 cursor-pointer items-center gap-1 whitespace-nowrap rounded-md border px-2 py-1 font-semibold hover:bg-muted">
                <ImagePlus class="size-3.5" /> Anexar arquivo
                <input type="file" multiple accept="image/jpeg,image/png,image/gif,application/pdf" class="hidden" @change="escolherAnexosMe" />
              </label>
              <span class="text-muted-foreground">opcional — print da conversa com o cliente, foto… (jpg, png, gif ou pdf, até 3 MB, no máximo {{ ME_ANEXOS_MAX }})</span>
            </div>
            <div v-for="(f, k) in abrirMe.anexos" :key="k" class="flex items-center gap-1">
              <span class="truncate">{{ f.name }}</span>
              <button type="button" class="text-muted-foreground hover:text-foreground" title="Tirar" @click="abrirMe.anexos.splice(k, 1)"><X class="size-3" /></button>
            </div>
          </div>
          <div v-if="meComo === 'comprovante'" class="text-xs text-muted-foreground">Pede ao Melhor Envio o comprovante de entrega deste envio (sem texto).</div>
          <div v-if="meComo && meComo !== 'site'" class="rounded-md border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
            Depois de abrir: o chamado entra na aba <b class="text-foreground">Chamados</b> ligado ao pedido {{ abrirMe.linha?.pedido_bling }}, a coluna Chamado daqui mostra
            <span class="rounded bg-blue-100 px-1.5 py-px text-[11px] font-semibold text-blue-800 dark:bg-blue-950/50 dark:text-blue-300">Aberto</span>
            e a IA de Chamado acompanha as respostas do Melhor Envio.
          </div>
        </template>
        <div v-if="abrirMe.erro" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300" data-abrir-me-erro>{{ abrirMe.erro }}</div>
        <div class="flex items-center justify-end gap-2">
          <span v-if="abrirMe.dados && meFalta && abrirMe.motivo && meComo !== 'site'" class="mr-auto text-xs text-muted-foreground">{{ meFalta }}</span>
          <Button variant="ghost" :disabled="abrirMe.enviando" @click="fecharAbrirMe">Cancelar</Button>
          <Button :disabled="abrirMe.enviando || abrirMe.carregando || !!meFalta" data-abrir-me-enviar @click="confirmarAbrirMe">
            <Send class="mr-1 size-4" />
            {{ abrirMe.enviando ? 'Abrindo…' : 'Abrir chamado no Melhor Envio' }}
          </Button>
        </div>
      </div>
    </div>

    <!-- Modal: Não conseguiu entregar (aba Flex) -->
    <div v-if="naoEntregue.open" class="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" data-nao-entregue-janela @click.self="fecharNaoEntregue">
      <div class="max-h-[90vh] w-full max-w-xl space-y-3 overflow-y-auto rounded-lg border bg-background p-5 text-sm">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">Não conseguiu entregar · {{ naoEntregue.linha?.pedido_bling || naoEntregue.linha?.pedido_marketplace }}</h2>
          <Button class="ml-auto" size="sm" variant="ghost" :disabled="naoEntregue.enviando" @click="fecharNaoEntregue">
            <X class="size-4" />
          </Button>
        </div>
        <div v-if="naoEntregue.carregando" class="py-6 text-center text-muted-foreground"><RefreshCw class="mr-1.5 inline size-4 animate-spin" /> preparando os textos…</div>
        <template v-else-if="naoEntregue.preview">
          <div class="rounded-md border bg-muted/40 px-3 py-2 text-xs">
            <div><span class="text-muted-foreground">{{ naoEntregue.linha?.conta || '—' }} · {{ naoEntregue.preview.plataforma_label }} · cliente</span> <b>{{ naoEntregue.preview.cliente_nome || 'sem nome no Bling' }}</b></div>
            <div v-if="naoEntregue.preview.motivo || naoEntregue.preview.tentativa_em">
              <span class="text-muted-foreground">Tracken:&nbsp;</span>
              <b class="text-rose-700 dark:text-rose-400">{{ naoEntregue.preview.motivo || 'tentativa sem entrega' }}</b>
              <template v-if="naoEntregue.preview.tentativa_em"> · {{ fmtDataHora(naoEntregue.preview.tentativa_em) }}</template>
              <template v-if="naoEntregue.preview.tentativas > 1"> · {{ naoEntregue.preview.tentativas }} tentativas</template>
            </div>
            <div v-else class="text-amber-700 dark:text-amber-400">O Tracken ainda não mostra tentativa sem entrega — confira o motivo e a hora no texto.</div>
          </div>
          <div v-if="naoEntregue.preview.avisos.length" class="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
            <div class="font-semibold">Já avisado antes:</div>
            <div v-for="(a, k) in naoEntregue.preview.avisos" :key="k" class="mt-0.5 line-clamp-3 break-words">{{ fmtDataHora(a.em) }} · {{ a.texto }}</div>
          </div>
          <label class="block space-y-1">
            <span class="font-semibold">Chamado na conta ({{ naoEntregue.preview.plataforma_label }})</span>
            <span class="block text-xs text-muted-foreground">{{ NAO_ENTREGUE_CHAMADO_COMO[naoEntregue.preview.chamado_acao](naoEntregue.preview) }}</span>
            <textarea v-model="naoEntregue.textoChamado" rows="5" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm" />
          </label>
          <div class="space-y-1">
            <label class="flex items-center gap-2 font-semibold">
              <input v-model="naoEntregue.mandarMensagem" type="checkbox" class="size-4" />
              Mandar mensagem ao cliente <span class="font-normal text-muted-foreground">({{ naoEntregue.preview.canal_mensagem }})</span>
            </label>
            <template v-if="naoEntregue.mandarMensagem">
              <textarea v-model="naoEntregue.textoCliente" rows="4" class="w-full rounded-md border bg-background px-2 py-1.5 text-sm" />
              <div class="flex gap-2 text-xs">
                <span v-if="naoEntregueClienteErro" class="font-semibold text-rose-700 dark:text-rose-400">{{ naoEntregueClienteErro }}</span>
                <span v-else-if="naoEntregue.preview.plataforma === 'ml'" class="text-muted-foreground">O Mercado Livre pode não deixar a conta puxar a conversa; se recusar, o chamado sai mesmo assim e a tela avisa para mandar à mão.</span>
                <span v-if="naoEntregue.preview.limite_cliente" class="ml-auto shrink-0 tabular-nums" :class="naoEntregueClienteTexto.length > naoEntregue.preview.limite_cliente ? 'font-semibold text-rose-700 dark:text-rose-400' : 'text-muted-foreground'">{{ naoEntregueClienteTexto.length }}/{{ naoEntregue.preview.limite_cliente }}</span>
              </div>
            </template>
          </div>
        </template>
        <div v-if="naoEntregue.erro" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300">{{ naoEntregue.erro }}</div>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="naoEntregue.enviando" @click="fecharNaoEntregue">Cancelar</Button>
          <Button
            :disabled="naoEntregue.enviando || naoEntregue.carregando || !naoEntregue.preview || !naoEntregue.textoChamado.trim() || !!naoEntregueClienteErro"
            data-nao-entregue-enviar
            @click="confirmarNaoEntregue"
          >
            <Send class="mr-1 size-4" />
            {{ naoEntregue.enviando ? 'Enviando…' : naoEntregue.mandarMensagem ? 'Abrir chamado e mandar mensagem' : 'Abrir chamado' }}
          </Button>
        </div>
      </div>
    </div>

    <!-- Modal: enviar a Mensagem Threema da regra. Sem escolha avulsa: vai
         para quem recebe a regra em Cadastros › Envios Threema (só admin
         muda; tarefa 16, F4/C11). -->
    <div v-if="threemaModal.open" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="threemaModal.open = false">
      <div class="bg-background border rounded-lg w-full max-w-sm p-5 space-y-4">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">Enviar Threema</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="threemaModal.open = false">
            <X class="size-4" />
          </Button>
        </div>
        <p
          v-if="threemaVaiPara"
          class="text-sm"
          :class="threemaVaiPara.tipo === 'ninguem' ? 'font-medium text-red-600 dark:text-red-400' : threemaVaiPara.tipo === 'desconhecido' ? 'text-muted-foreground' : ''"
          :data-vai-para="threemaVaiPara.tipo"
        >
          {{ threemaVaiPara.texto }}
        </p>
        <!-- emergência ou sem semente: mexer no Cadastro não muda este envio -->
        <p
          v-if="threemaQuemDoModal?.antiga"
          class="text-xs font-medium text-amber-700 dark:text-amber-400"
          data-configuracao-antiga
        >
          {{ AVISO_CONFIGURACAO_ANTIGA_DA_REGRA }}
        </p>
        <p class="text-xs text-muted-foreground">
          <template v-if="isAdmin">
            Quem recebe se escolhe em
            <NuxtLink
              v-if="threemaModal.status"
              :to="linkDaRegra(threemaModal.status.id)"
              class="text-primary hover:underline"
            >Cadastros › Threema</NuxtLink>.
          </template>
          <template v-else>Só admin muda quem recebe (Cadastros › Threema).</template>
        </p>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" @click="threemaModal.open = false">Cancelar</Button>
          <Button
            :disabled="threemaModal.sending || threemaVaiPara?.tipo === 'ninguem'"
            @click="confirmarThreemaModal"
          >
            <Send class="size-4 mr-1" />
            {{ threemaModal.sending ? 'Enviando…' : 'Enviar' }}
          </Button>
        </div>
      </div>
    </div>

    <!-- Modal create/edit caso -->
    <div v-if="modalOpen" class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" @click.self="closeModal">
      <div class="bg-background border rounded-lg w-full max-w-2xl p-5 space-y-4 max-h-[90vh] overflow-y-auto">
        <div class="flex items-center">
          <h2 class="text-lg font-semibold">{{ editingId ? 'Editar caso' : 'Novo caso' }}</h2>
          <Button class="ml-auto" size="sm" variant="ghost" @click="closeModal">
            <X class="size-4" />
          </Button>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <Label>Data</Label>
            <Input v-model="form.data" type="date" :disabled="!canEdit" />
          </div>
          <div>
            <Label>Pedido Bling</Label>
            <Input v-model="form.pedido_bling" :disabled="!canEdit" />
          </div>
          <div>
            <Label>Pedido Marketplace</Label>
            <Input v-model="form.pedido_marketplace" :disabled="!canEdit" />
          </div>
          <div>
            <Label>Plataforma</Label>
            <select
              v-model="form.plataforma"
              :disabled="!canEdit"
              data-campo="caso-plataforma"
              class="flex h-9 w-full rounded-md border bg-background px-2 py-1 text-sm disabled:opacity-50"
            >
              <option value="">—</option>
              <option v-for="p in casoPlataformaOpcoes" :key="p.value" :value="p.value">{{ p.label }}</option>
            </select>
          </div>
          <div>
            <Label>Conta</Label>
            <Input v-model="form.conta" :disabled="!canEdit" />
          </div>
          <div>
            <Label>{{ editingTemVolta ? 'Rastreio (ida)' : 'Rastreio' }}</Label>
            <Input v-model="form.rastreio" placeholder="número de rastreio" :disabled="!canEdit" />
          </div>
          <div>
            <Label>{{ rotuloLocalizacaoModal }}</Label>
            <Input v-model="form.localizacao" placeholder="ex: em trânsito / Correios" :disabled="!canEdit" />
          </div>
          <div>
            <Label>Chamado</Label>
            <Input v-model="form.chamado" placeholder="nº / referência do chamado" :disabled="!canEdit" />
          </div>
          <!-- Pacote da devolução: só leitura (lido da plataforma pelo robô das devoluções). -->
          <div
            v-if="editingTemVolta && editingRow"
            class="md:col-span-2 rounded-md border p-3 space-y-1"
            :class="editingRow.volta_grave ? 'border-rose-300 bg-rose-50 dark:border-rose-700 dark:bg-rose-950/40' : ''"
          >
            <div class="text-sm font-medium">↩ Devolução (pacote de volta)</div>
            <div
              class="text-sm"
              :class="editingRow.volta_grave ? 'text-rose-700 dark:text-rose-400 font-medium' : ''"
            >{{ editingRow.volta_localizacao || 'sem movimentação ainda' }}</div>
            <div class="text-xs text-muted-foreground">
              <span v-if="editingRow.volta_rastreio">Código da volta: {{ editingRow.volta_rastreio }}</span>
              <span v-if="editingRow.volta_localizacao_em">
                {{ editingRow.volta_rastreio ? ' · ' : '' }}último evento em {{ fmtDataHora(editingRow.volta_localizacao_em) }}</span>
            </div>
            <div v-if="editingRow.volta_grave" class="text-xs text-rose-700 dark:text-rose-400">
              Ocorrência grave: o produto pode estar perdido — veja a devolução na plataforma.
            </div>
          </div>
        </div>

        <!-- Status do Meli -->
        <div class="border rounded-md p-3 space-y-3">
          <div class="text-sm font-medium">Status do Meli</div>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div v-for="f in opcoes.field_order" :key="f">
              <Label class="text-xs">{{ opcoes.field_labels[f] || f }}</Label>
              <select
                v-model="form.meli_status[f]"
                :disabled="!canEdit"
                class="w-full rounded-md border bg-background px-2 py-1.5 text-sm"
              >
                <option value="">—</option>
                <option v-for="opt in opcoes.field_options[f] || []" :key="opt" :value="opt">{{ opt }}</option>
              </select>
            </div>
          </div>
        </div>

        <!-- Sugestão -->
        <div class="border rounded-md p-3 space-y-2">
          <div class="text-sm font-medium">Sugestão de Status Bling</div>
          <div v-if="candidatos.length === 0" class="text-xs text-muted-foreground">
            preencha os status do Meli acima pra ver os candidatos
          </div>
          <div v-else class="flex flex-wrap gap-2">
            <button
              v-for="c in candidatos"
              :key="c.status_bling"
              type="button"
              :disabled="!canEdit"
              class="text-xs px-2 py-1 rounded border hover:bg-muted/40"
              :class="form.status_bling === c.status_bling ? 'border-primary bg-primary/10' : 'border-border'"
              @click="form.status_bling = c.status_bling"
            >
              {{ c.status_bling }} <span class="text-muted-foreground">({{ c.matches }})</span>
            </button>
          </div>
          <div>
            <Label class="text-xs">Status Bling (final)</Label>
            <Input v-model="form.status_bling" placeholder="clique num candidato ou digite" :disabled="!canEdit" />
          </div>
        </div>

        <div>
          <Label>Observação</Label>
          <textarea
            v-model="form.observacao"
            rows="2"
            :disabled="!canEdit"
            class="w-full rounded-md border bg-background px-2 py-1.5 text-sm resize-y"
          />
        </div>

        <div v-if="formErr" class="text-sm text-red-500">erro: {{ formErr }}</div>
        <div v-if="canEdit" class="flex justify-end gap-2">
          <Button variant="ghost" :disabled="saving" @click="closeModal">cancelar</Button>
          <Button :disabled="saving" @click="save">
            {{ saving ? 'salvando…' : 'Salvar' }}
          </Button>
        </div>
      </div>
    </div>

    <!-- Aba Amazon: Informar (avisos de prazo do robô + lista sob demanda).
         Atalho de Cadastros › Envios Threema (tarefa 16, F2): quem recebe se
         escolhe lá, só admin; o "Enviar agora" segue para quem usa o botão. -->
    <InformarThreemaModal
      :open="informarAmazonOpen"
      contexto="logistica_amazon"
      chave="logistica.amazon_informar"
      chave-auto="logistica.amazon_prazos"
      descricao="O robô avisa no Threema, sozinho, os prazos do Envio próprio da Amazon: previsão dos Correios vencida, 3 dias antes da data máxima da Amazon e data máxima vencida sem entrega. 'Enviar agora' manda a lista dos pedidos de Envio próprio em trânsito."
      @close="informarAmazonOpen = false"
    />
    <MensagensClienteModal
      :open="mensagensClienteOpen"
      :pode-editar="canInformarAmazon"
      @close="mensagensClienteOpen = false"
    />

    <!-- Modal do botão INFORMAR (admin-only). Atalho de Cadastros › Envios
         Threema (tarefa 16, F2): quem recebe se escolhe lá. -->
    <InformarThreemaModal
      :open="informarOpen"
      contexto="logistica"
      chave="logistica.informar"
      descricao="Manda via Threema a lista dos pedidos acompanhados no painel, no formato: pedido marketplace - conta - status plataforma - status bling."
      @close="informarOpen = false"
    />

  </div>
</template>
