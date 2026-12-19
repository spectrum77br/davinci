<script setup lang="ts">
// Conciliação — pedido × financeiro das lojas (passo 2b, 14/10/2026).
// Desenho e decisões em docs/conciliacao-avaliacao.md; maquetes em docs/img/.
// Esta é a aba Pedidos: uma linha por pedido do Bling com as três versões do
// dinheiro (venda, fatura, extrato — o Bling saiu em 15/10: "nunca bate"), o
// resultado e a situação; o Raio-X
// do pedido selecionado fica à direita. Extrato do dia e Resumo vêm depois.
import { Download, KeyRound, Loader2, RefreshCw, Search, Upload, Wand2 } from 'lucide-vue-next'
import {
  ETAPAS,
  SITUACOES,
  diaValido,
  erroDoRateio,
  etapaCls,
  fmtDia,
  fmtDiaHora,
  fmtMoney,
  fmtPct,
  hojeISO,
  problemaDoMotivo,
  resumoOrigens,
  rotuloCriterio,
  sinal,
  sitCls,
  somaDias,
  temPedidoCancelado,
  textoDesfeito,
  tipoMov,
  urlDesfazerRateio,
  urlRateio,
  type CriterioRateio,
  type LinhaDespesa,
  type Rateio,
  type RateioRecebido,
} from '~/lib/conciliacao'
import { isoDateBrt } from '~/lib/date'
import { podeVerGerente } from '~/lib/gerentes'
import { usePlataformas } from '~/composables/usePlataformas'

definePageMeta({
  middleware: ['permission'],
  // 16/10: quem só tem Margem também entra (a Margem virou aba daqui)
  permissionAny: [
    { resource: 'conciliacao', action: 'view' },
    { resource: 'margem', action: 'view' },
  ],
})

type Loja = {
  conta: string
  // M-760: o nome de Cadastros › Contas (o servidor manda o de hoje quando não casa)
  nome?: string
  integration_id: string
  platform: string
  inicio: string
  ultimo_extrato_em: string | null
  ultimo_fatura_em: string | null
  ultimo_recalculo_em: string | null
  ultimo_erro: string | null

  modo_extrato?: string
}
type Pedido = {
  id: string
  integration_id: string
  pedido_bling: string
  numeroloja: string | null
  pack_id: string | null
  conta: string | null
  data_pedido: string | null
  situacao_bling: string | null
  bling_total: number | null
  venda_valor: number | null
  venda_tarifa: number | null
  venda_frete: number | null
  venda_cupom: number | null
  venda_afiliados: number | null
  venda_frete_pago: number | null
  venda_estorno: number | null
  venda_liquido: number | null
  venda_extras: number | null
  venda_status: string | null
  previsao_liberacao: string | null
  fatura_tarifa: number | null
  fatura_parcelamento: number | null
  fatura_frete: number | null
  fatura_bonificacao: number | null
  liberado_em: string | null
  liberado_valor: number | null
  saidas_depois: number | null
  recebido: number | null
  custo: number | null
  // de onde vem o custo (22/10): cheio | manutencao | cancelado | manual (zerado ao finalizar)
  custo_regra: string | null
  custo_zerado_por: string | null
  custo_zerado_em: string | null
  custo_zerado_motivo: string | null
  reembolso: number | null
  // ICMS DIFAL da Shopee cobrado à parte do pedido (09/11): entra no Sobrou
  imposto: number | null
  // 19/11 (tarefa 14): a parte deste pedido nas despesas rateadas entre pedidos (Ads,
  // ajustes): sai só do Sobrou e da margem, como o DIFAL
  rateio?: number | null
  sobrou: number | null
  margem: number | null
  dif_bling_venda: number | null
  dif_previsto_recebido: number | null
  situacao: string
  situacao_label: string
  // 25/11: aguardando com previsto negativo — devolvido ao comprador antes de liquidar
  devolvido_antes_de_liquidar?: boolean
  motivo: string | null
  etapa: string
  etapa_label: string
  etapa_em: string | null
  etapa_por: string | null
  etapa_motivo: string | null
  conferido: boolean
  conferido_por: string | null
  conferido_em: string | null
  // 23/11: conferido = "já vi, estou esperando" — fora do Onde agir até mudar algo ou a data
  conferido_ate: string | null
  conferido_motivo: string | null
  esperando: boolean
  observacao: string | null
}
type Resumo = {
  pedidos: number
  vendido: number
  tarifas_frete: number
  previsto: number
  recebido: number
  diferenca: number
  custo: number
  reembolso: number
  sobrou: number
  margem: number | null
  liberados: number
  // 19/11 (tarefa 14): a soma da parte rateada e quantos pedidos têm (marca RAT)
  rateio?: number
  com_rateio?: number
  por_situacao: Record<string, number>
  por_etapa: Record<string, number>
}
type Movimento = {
  id: string
  origem: string
  data: string | null
  tipo: string
  descricao: string | null
  sub_tipo: string | null
  credito: number | null
  debito: number | null
  bruto: number | null
  tarifa: number | null
  parcelamento: number | null
  frete: number | null
  descontado_da_venda: boolean | null
  original: Record<string, unknown> | null
  // reserva: true = retida (saiu e não voltou), false = par fechado; null nas outras linhas
  reserva_aberta?: boolean | null
  pagamento_id: string | null
}
type Versao = Record<string, number | string | null | undefined>
type LinhaComparativo = { chave: string; rotulo: string; previsto: number | null; real: number | null; dif: number | null; estilo: string }
type Comparativo = { linhas: LinhaComparativo[]; real_rotulo: string; rodape: string | null; comparar: boolean; nota: string | null; frete_liquido_loja: number | null }
type FretePago = { fonte: string; servico: string | null; status: string | null; rastreio: string | null; preco: number | null; desconto: number | null; conferencia: number | null; frete_pago: number | null; pago_em: string | null; postado_em: string | null; cancelado_em: string | null }
type Troca = { papel: 'antigo' | 'novo'; outro: Pedido | null; venda_inteira: number | null; falta_liberar?: boolean }
type RaioX = { pedido: Pedido; versoes: Record<'bling' | 'venda' | 'fatura' | 'extrato', Versao>; comparativo: Comparativo; movimentos: Movimento[]; frete_pago?: FretePago[]; troca?: Troca | null; rateios?: RateioRecebido[] }

const { api } = useApi()
const canEdit = useCan('conciliacao', 'edit')
// aba Margem só pra quem vê a Margem (a API dela exige margem:view)
const podeMargem = useCan('margem', 'view')
// M-723 (10/12/2026): a aba Gerente da Conciliação. M-823 (Eduardo 12/12/2026): só o administrador
// (lib/gerentes.ts); quem não é abre na 1ª visão que vê. Incluir, editar e excluir, só o administrador.
const auth = useAuthStore()
const podeGerente = computed(() => podeVerGerente(auth.user, 'conciliacao'))
const visoesVisiveis = computed(() => VISOES.filter((v) =>
  (v.key !== 'margem' || podeMargem.value) && (v.key !== 'gerente' || podeGerente.value)))
const toasts = useToasts()

// M-764 (11/12/2026, Prévia 144): as abas de plataforma seguem o cadastro Cadastros › Contas ›
// Plataforma (nome e ordem); o CÓDIGO (ml, shopee…) continua a chave (tab, ?tab=, lojas.platform).
const plataformas = usePlataformas()
// M-764: o servidor desenha a página com a lista de reserva (ele não lê o cadastro); no navegador o
// cadastro pode chegar antes de a página "acordar", e nessa hora o Vue corrige o texto mas não a
// classe nem a dica — depois de reordenar o cadastro, a aba marcada ficaria na posição errada.
// Depois de montar, as abas de plataforma e o "Sincronizar agora" são redesenhados (a :key muda).
const montado = ref(false)
onMounted(() => { montado.value = true })
type Visao = 'resumo' | 'pedidos' | 'extrato' | 'margem' | 'fechamento' | 'gerente'
// M-799 (11/12/2026, regra do dono para toda tela com Gerente): o Gerente é a 1ª visão e é nela
// que a tela abre; as demais, em ordem alfabética (Extrato do dia, Margem, Pedidos, Resumo).
const VISOES: Array<{ key: Visao; label: string; ativo: boolean }> = [
  // M-723 (10/12/2026, Prévia 135): o Gerente (Tarefas e Resumo) da Conciliação, com a lista
  // PRÓPRIA (area = 'conciliacao'). A sub-aba "Resumo" dele não é a aba Resumo daqui: o endereço
  // é ?visao=gerente&gerente=resumo (o ?visao=resumo continua sendo o Resumo da faixa).
  { key: 'gerente', label: 'Gerente', ativo: true },
  { key: 'extrato', label: 'Extrato do dia', ativo: true },
  // 16/10 (Vinicius): a Margem (antes de enviar) vira aba da Conciliação
  { key: 'margem', label: 'Margem', ativo: true },
  { key: 'pedidos', label: 'Pedidos', ativo: true },
  { key: 'resumo', label: 'Resumo', ativo: true },
  // 15/10: Fechamento do mês escondido por enquanto (pedido do Vinicius); o componente fica.
]
const tab = ref('ml')
// M-799: a tela abre no Gerente; quem não vê o Gerente abre na 1ª visão que pode ver (nesta
// ordem). Do Resumo continua se indo pro extrato do dia de uma loja ou pros pedidos dela.
const visao = ref<Visao>(visoesVisiveis.value[0]?.key || 'resumo')

// 16/10 (Vinicius): no Resumo (todos os marketplaces) nenhuma aba de marketplace fica
// marcada — "Mercado Livre em azul confunde"; clicar numa aba ali abre os Pedidos dela
function escolherMarketplace(key: string) {
  tab.value = key
  if (semMarketplace.value) visao.value = 'pedidos'
}
// Resumo (todos os marketplaces) e Margem (filtro próprio de plataforma): nenhuma aba de
// marketplace fica marcada em cima. M-723: o Gerente também (nem a conta, nem o Sincronizar).
const semMarketplace = computed(() => visao.value === 'resumo' || visao.value === 'margem' || visao.value === 'gerente')
// M-723: a sub-aba do Gerente (Tarefas, Resumo ou Chamados, M-823), no endereço para o F5 voltar a ela.
const gerenteAba = ref<'tarefas' | 'resumo' | 'chamados'>('tarefas')
const extratoDia = ref('')
const lojas = ref<Loja[]>([])
const loja = ref('')
// 19/10 (Vinicius): "quero selecionar e verificar todas as lojas" — valor do filtro Loja
// que lista todas as lojas da aba de uma vez (só na visão Pedidos; Extrato e Fechamento
// são de uma loja)
const TODAS = 'todas'
const de = ref('')
const ate = ref('')
const dataFiltro = ref<'pedido' | 'liberacao'>('pedido')
const situacao = ref('')
const etapa = ref('')
const q = ref('')
// 05/11 (botão Conciliação do histórico do chamado): pedido que veio no link em
// `?q=`. Achou, vai pra loja dele com o Raio-X aberto; não achou, avisa por quê.
const pedidoDoLink = ref('')
const avisoPedido = ref('')
const page = ref(1)
const SIZE = 100
const itens = ref<Pedido[]>([])
const total = ref(0)
const resumo = ref<Resumo | null>(null)
const loading = ref(false)
const erro = ref('')
const selecionado = ref<Pedido | null>(null)
const raiox = ref<RaioX | null>(null)
const raioxLoading = ref(false)
const sincronizando = ref(false)
const exportando = ref(false)
const salvando = ref(false)
const obsDraft = ref('')
const originalAberto = ref<string | null>(null) // movimento com a linha original do relatório aberta
// Reservas por reclamação vêm em pares (reserva −X, devolução +X) e somam zero:
// ficam escondidas por padrão no Raio-X, com um clique pra ver (15/10). 19/10 (revisão):
// só o par fechado se esconde — reserva retida (`reserva_aberta`) é dinheiro preso e
// aparece sempre (Poofy (ml) 301722: "bateu" com 182,15 retidos e a linha escondida).
const mostrarReservas = ref(false)
const reservaEscondivel = (m: Movimento) => m.tipo.startsWith('reserva_') && m.reserva_aberta !== true
const movimentosVisiveis = computed(() => {
  const todos = raiox.value?.movimentos || []
  return mostrarReservas.value ? todos : todos.filter((m) => !reservaEscondivel(m))
})
const reservasEscondidas = computed(() => (raiox.value?.movimentos || []).filter(reservaEscondivel).length)
const reservasRetidas = computed(() => (raiox.value?.movimentos || []).filter((m) => m.tipo.startsWith('reserva_') && m.reserva_aberta === true).length)
const pagamentosDoPedido = computed(() => new Set((raiox.value?.movimentos || []).map((m) => m.pagamento_id).filter(Boolean)).size)
const motivoDraft = ref('')
// 22/10 (Vinicius): ao finalizar pedido com custo, a pergunta "manter ou zerar o custo?"
const perguntaCusto = ref(false)
const caixaCusto = ref<HTMLElement | null>(null)
const custoMotivoDraft = ref('')
// 23/11 (Vinicius: "eu marco como conferido, não era pra sumir?"): conferido tira o pedido
// do "Onde agir" até mudar algo (dinheiro, situação, etapa, custo) ou chegar a data
const conferindo = ref(false)
const conferidoMotivoDraft = ref('')
const conferidoAteDraft = ref('')
const amanhaISO = () => somaDias(hojeISO(), 1) // recalcula a cada abertura (passa da meia-noite)
function abrirConferir() {
  conferidoMotivoDraft.value = ''
  conferidoAteDraft.value = somaDias(hojeISO(), 7)
  conferindo.value = true
}
async function confirmarConferido() {
  const ok = await marcar({
    conferido: true,
    conferido_motivo: conferidoMotivoDraft.value.trim() || undefined,
    conferido_ate: conferidoAteDraft.value || undefined,
  })
  if (ok) conferindo.value = false
}

// ---------------------------------------------------------------------------------
// Rateio de despesa entre pedidos (tarefa 14, 19/11/2026). No Raio-X, o bloco "Rateios
// recebidos" mostra a parte deste pedido em cada rateio, com quem fez e as linhas de
// origem. Desfazer pede motivo. Se um pedido do rateio foi cancelado/devolvido/saiu da
// loja DEPOIS, a parte fica nele (decisão 6): o aviso aparece e "Refazer" = desfazer com
// motivo + abrir o diálogo já com as mesmas linhas (o pedido do aviso vem desmarcado; o
// cancelado, o que saiu da loja e o sem venda nem aparecem). Nada é redistribuído sozinho.
// Situações em que o pedido deixou de ser venda depois do rateio (o mesmo aviso do servidor).
// (o estornado só conta sem dinheiro nenhum: isso vem do servidor em este_cancelado)
const SITUACOES_AVISO_RATEIO = ['cancelado', 'fora_da_loja', 'sem_venda']
const rateiosDoPedido = computed<RateioRecebido[]>(() => raiox.value?.rateios || [])
const desfazerRateio = ref<{ id: string; refazer: boolean; motivo: string; erro: string; enviando: boolean } | null>(null)
type DialogoRateio = {
  aberto: boolean
  loja: string
  integrationId: string | null
  linhas: LinhaDespesa[]
  de: string | null
  ate: string | null
  inicio: string | null
  criterio: CriterioRateio
  descricao: string | null
  // os pedidos do rateio desfeito que ainda valem (null = não é Refazer)
  pedidosDeAntes: string[] | null
}
const rateioDialogo = ref<DialogoRateio>({ aberto: false, loja: '', integrationId: null, linhas: [], de: null, ate: null, inicio: null, criterio: 'proporcional', descricao: null, pedidosDeAntes: null })

// 17/12 (M-1083): os pedidos que deixaram de ser venda, pelo nº na plataforma quando vier
// (o Refazer segue comparando o pedidos_cancelados, o nº de hoje)
function cancelados(r: RateioRecebido): string[] {
  return r.pedidos_cancelados_plataforma?.length ? r.pedidos_cancelados_plataforma : (r.pedidos_cancelados || [])
}
function avisoDoRateio(r: RateioRecebido) {
  return temPedidoCancelado(r) || !!r.este_cancelado || SITUACOES_AVISO_RATEIO.includes(raiox.value?.pedido.situacao || '')
}
function pedirDesfazerRateio(r: RateioRecebido, refazer: boolean) {
  desfazerRateio.value = { id: r.rateio_id, refazer, motivo: '', erro: '', enviando: false }
}
// As linhas de um rateio desfeito viram as linhas do diálogo (só as que ainda existem).
function linhasDoRateio(r: Rateio): LinhaDespesa[] {
  return (r.origens || [])
    .filter((o) => o.movimento_id)
    .map((o) => ({
      id: o.movimento_id as string,
      origem: o.origem ?? null,
      tipo: o.tipo || 'outro',
      tipo_label: o.tipo_label || (o.tipo ? tipoMov(o.tipo) : null),
      data: o.data ?? null,
      descricao: o.descricao ?? o.descricao_linha ?? null,
      valor: o.valor,
    }))
}
// O dia de Brasília (AAAA-MM-DD) de uma data da API, que vem em UTC: a linha de 31/10 às
// 22:30 chega como 01/11 01:30 (cortar a string dava o dia seguinte). Dia puro passa como está.
function diaBrt(v: string | null | undefined): string {
  if (!v) return ''
  if (/^\d{4}-\d{2}-\d{2}$/.test(v)) return v
  const d = new Date(v)
  return Number.isNaN(d.getTime()) ? '' : isoDateBrt(d)
}
function abrirRefazer(r: Rateio, p: Pedido) {
  const linhas = linhasDoRateio(r)
  if (!linhas.length) {
    toasts.error?.('As linhas deste rateio sumiram do extrato: não dá para refazer com elas.')
    return
  }
  const conta = contaDoPedido(p)
  // sem o período gravado, vale o das próprias linhas (pelo dia de Brasília, como o servidor)
  const dias = linhas.map((l) => diaBrt(l.data)).filter(Boolean).sort()
  // o pedido que o servidor marcou como desfeito (estornado depois, devolvido, bateu sem
  // dinheiro...) não vem marcado de novo: é ele que disparou o aviso
  const desfeitos = new Set(r.avisos?.pedidos_cancelados || [])
  rateioDialogo.value = {
    aberto: true,
    loja: conta,
    integrationId: r.integration_id || p.integration_id,
    linhas,
    de: r.periodo_de || dias[0] || null,
    ate: r.periodo_ate || dias[dias.length - 1] || null,
    inicio: lojas.value.find((l) => l.conta === conta)?.inicio || null,
    criterio: r.criterio || 'proporcional',
    descricao: r.descricao || null,
    pedidosDeAntes: (r.partes || []).filter((x) => !x.cancelado && !desfeitos.has(x.pedido_bling)).map((x) => x.pedido_bling),
  }
}
async function confirmarDesfazerRateio() {
  const d = desfazerRateio.value
  const p = selecionado.value
  if (!d || !p || !canEdit.value || d.enviando) return
  const problema = problemaDoMotivo(d.motivo)
  if (problema) {
    d.erro = problema
    return
  }
  d.enviando = true
  d.erro = ''
  try {
    // Refazer: lê o rateio inteiro ANTES (linhas, período, critério); se a leitura
    // falhar, nada foi desfeito
    const completo = d.refazer ? await api<Rateio>(urlRateio(d.id)) : null
    // sem linha que ainda exista não há o que refazer: recusa ANTES de desfazer (nada mexido)
    if (completo && !linhasDoRateio(completo).length) {
      d.erro = 'As linhas deste rateio sumiram do extrato: não dá para refazer com elas. Use Desfazer.'
      return
    }
    const resp = await api<{ ok: boolean; dias_reabertos?: string[] }>(urlDesfazerRateio(d.id), { method: 'POST', body: { motivo: d.motivo.trim() } })
    toasts.success?.('Rateio desfeito', textoDesfeito(resp))
    desfazerRateio.value = null
    if (completo) abrirRefazer(completo, p)
    await aposRateio()
  } catch (e: any) {
    const er = erroDoRateio(e, 'Não consegui desfazer o rateio agora.')
    if (er.code === 'ja_desfeito') {
      toasts.info?.(er.texto)
      desfazerRateio.value = null
      await aposRateio()
      return
    }
    d.erro = er.texto
  } finally {
    d.enviando = false
  }
}
// O Sobrou dos pedidos mudou: relê a lista e o Raio-X do pedido aberto.
async function aposRateio() {
  await carregar()
  if (selecionado.value) await abrir(selecionado.value)
}

// Token do Melhor Envio (15/10): a operação cola aqui; fica cifrado no servidor e nunca volta pra tela.
type TokenMe = { tem_token: boolean; origem: 'painel' | 'servidor' | null; atualizado_em: string | null; atualizado_por: string | null; conta: string | null; testado_em: string | null; aviso: string | null }
const tokenMe = ref<{ aberto: boolean; status: TokenMe | null; draft: string; msg: string; erro: boolean; ocupado: boolean }>({ aberto: false, status: null, draft: '', msg: '', erro: false, ocupado: false })
async function abrirTokenMe() {
  tokenMe.value = { aberto: true, status: null, draft: '', msg: '', erro: false, ocupado: true }
  try {
    tokenMe.value.status = await api<TokenMe>('/api/conciliacao/melhor-envio/token')
  } catch (e: any) {
    tokenMe.value.msg = e?.data?.detail?.code || 'não consegui ler a situação do token'
    tokenMe.value.erro = true
  } finally {
    tokenMe.value.ocupado = false
  }
}
async function salvarTokenMe() {
  if (!tokenMe.value.draft.trim()) return
  tokenMe.value.ocupado = true
  tokenMe.value.msg = ''
  try {
    tokenMe.value.status = await api<TokenMe>('/api/conciliacao/melhor-envio/token', { method: 'PUT', body: { token: tokenMe.value.draft.trim() } })
    tokenMe.value.draft = ''
    tokenMe.value.msg = `token aceito pelo Melhor Envio · conta ${tokenMe.value.status?.conta || '—'}`
    tokenMe.value.erro = false
  } catch (e: any) {
    tokenMe.value.msg = e?.data?.detail?.mensagem || e?.data?.detail?.code || 'não consegui salvar'
    tokenMe.value.erro = true
  } finally {
    tokenMe.value.ocupado = false
  }
}
async function testarTokenMe() {
  tokenMe.value.ocupado = true
  tokenMe.value.msg = ''
  try {
    const r = await api<{ ok: boolean; conta?: string; envios_total?: number | null; envios_na_pagina?: number; mensagem?: string; http?: number }>('/api/conciliacao/melhor-envio/token/testar', { method: 'POST' })
    tokenMe.value.msg = r.ok ? `ok · conta ${r.conta || '—'} · ${r.envios_total ?? r.envios_na_pagina ?? '?'} envios na lista` : `falhou: ${r.mensagem || r.http || '?'}`
    tokenMe.value.erro = !r.ok
  } catch (e: any) {
    tokenMe.value.msg = e?.data?.detail?.code || 'não consegui testar'
    tokenMe.value.erro = true
  } finally {
    tokenMe.value.ocupado = false
  }
}
async function removerTokenMe() {
  if (!confirm('Remover o token do Melhor Envio do painel?')) return
  tokenMe.value.ocupado = true
  try {
    tokenMe.value.status = await api<TokenMe>('/api/conciliacao/melhor-envio/token', { method: 'DELETE' })
    tokenMe.value.msg = 'token removido'
    tokenMe.value.erro = false
  } catch (e: any) {
    tokenMe.value.msg = e?.data?.detail?.code || 'não consegui remover'
    tokenMe.value.erro = true
  } finally {
    tokenMe.value.ocupado = false
  }
}

const lojaAtual = computed(() => lojas.value.find((l) => l.conta === loja.value) || null)
// Cada aba mostra só as lojas da plataforma dela (15/10: Shopee entrou).
const lojasDaAba = computed(() => lojas.value.filter((l) => l.platform === tab.value))
// 17/11: a aba da Temu só existia enquanto houvesse loja da Temu ligada. M-764: a regra vale para
// todas — só aparece a plataforma com pelo menos uma loja (do cadastro sem loja não ganha aba
// vazia), na ordem e com o nome do cadastro; loja de plataforma fora do cadastro ganha aba com o
// código, no fim (nada some).
const marketplacesVisiveis = computed(() => {
  const comLoja = new Set(lojas.value.map((l) => l.platform).filter(Boolean))
  const abas = plataformas.lista().filter((p) => comLoja.has(p.codigo)).map((p) => ({ key: p.codigo, label: p.nome }))
  const doCadastro = new Set(abas.map((m) => m.key))
  return [...abas, ...[...comLoja].filter((c) => !doCadastro.has(c)).sort().map((c) => ({ key: c, label: c }))]
})
// M-1122 (19/12/2026, Prévia 196): o filtro Plataforma do Extrato do dia e dos Pedidos lista as
// mesmas plataformas em A–Z pelo nome. É uma CÓPIA: a ordem de marketplacesVisiveis (a do
// cadastro) continua decidindo a plataforma que vem escolhida ao abrir.
const plataformasDoFiltro = computed(() => [...marketplacesVisiveis.value].sort((a, b) => a.label.localeCompare(b.label, 'pt-BR', { sensitivity: 'base' })))
// "De" padrão com todas as lojas: o início mais antigo entre elas
const inicioDaAba = computed(() => lojasDaAba.value.map((l) => l.inicio).filter(Boolean).sort()[0] || '')
const inicioPadrao = computed(() => (loja.value === TODAS ? inicioDaAba.value : lojaAtual.value?.inicio || ''))
const lojaRotulo = computed(() => (loja.value === TODAS ? `todas as contas (${lojasDaAba.value.length})` : nomeDaConta(loja.value)))
// M-760 (11/12/2026): o nome que APARECE (menu Conta, título, coluna Conta, "conta X" no topo,
// Raio-X) é o de Cadastros › Contas, sem o "(plataforma)" — "Atlas (shopee)" vira "jlas". A
// chave da loja continua `conta` (filtro, ?loja=, links do Vigia e rotas /lojas/{conta}).
function nomeDaConta(conta: string): string {
  return lojas.value.find((l) => l.conta === conta)?.nome || conta
}
function nomeDoPedido(p: Pedido): string {
  return lojas.value.find((l) => l.integration_id === p.integration_id)?.nome || p.conta || ''
}
// A loja de uma linha da lista (com "todas as lojas" o filtro não diz qual é): a conta
// gravada no pedido, senão a loja da integração, senão o filtro
function contaDoPedido(p: Pedido): string {
  return p.conta || lojas.value.find((l) => l.integration_id === p.integration_id)?.conta || loja.value
}
// Loja lida por arquivo (16/10, KFA: a Amazon nega a API): alguém envia o CSV de
// Pagamentos › Visualizar transações › Fazer download.
const lojasUpload = computed(() => lojasDaAba.value.filter((l) => l.modo_extrato === 'upload'))
type ResultadoUpload = { loja: string; arquivo?: string; linhas: number; movimentos: number; inseridos: number; atualizados: number; ja_existiam: number; de: string | null; ate: string | null; por_tipo: Record<string, number> }
const upload = ref<{ aberto: boolean; loja: string; arquivo: File | null; msg: string; erro: boolean; ocupado: boolean; resultado: ResultadoUpload | null }>({ aberto: false, loja: '', arquivo: null, msg: '', erro: false, ocupado: false, resultado: null })
function abrirUpload() {
  upload.value = { aberto: true, loja: lojasUpload.value[0]?.conta || '', arquivo: null, msg: '', erro: false, ocupado: false, resultado: null }
  chaveScript.value.nova = ''
  lerChaveScript()
}
function escolherArquivo(e: Event) {
  const f = (e.target as HTMLInputElement).files?.[0] || null
  upload.value.arquivo = f
  upload.value.msg = ''
}
// Chave do script do Mac ("KFA Conciliação.command"): gerada aqui, aparece uma vez.
const chaveScript = ref<{ tem_chave: boolean; gerada_em?: string | null; por?: string | null; nova: string; ocupado: boolean; msg: string }>({ tem_chave: false, nova: '', ocupado: false, msg: '' })
async function lerChaveScript(): Promise<boolean> {
  try {
    const r = await api<{ tem_chave: boolean; gerada_em?: string | null; por?: string | null }>('/api/conciliacao/amazon/upload/chave')
    chaveScript.value = { ...chaveScript.value, ...r }
    return true
  } catch {
    return false
  }
}
async function gerarChaveScript() {
  // 16/10, revisão: antes gerava sem confirmar se o clique vinha antes da leitura
  // (tem_chave ainda falso) e invalidava a chave do Mac. Agora lê de novo e, se a
  // leitura falhar, pede a confirmação do mesmo jeito.
  chaveScript.value.ocupado = true
  chaveScript.value.msg = ''
  const lida = await lerChaveScript()
  if ((chaveScript.value.tem_chave || !lida) && !confirm(lida ? 'Gerar uma chave nova? A anterior deixa de valer e o script precisa da nova.' : 'Não consegui conferir se já existe uma chave. Gerar mesmo assim? Se existir, a anterior deixa de valer e o script precisa da nova.')) {
    chaveScript.value.ocupado = false
    return
  }
  try {
    const r = await api<{ chave: string }>('/api/conciliacao/amazon/upload/chave', { method: 'POST' })
    chaveScript.value.nova = r.chave
    await lerChaveScript()
  } catch (e: any) {
    chaveScript.value.msg = e?.data?.detail?.code || 'não consegui gerar'
  } finally {
    chaveScript.value.ocupado = false
  }
}
async function enviarUpload() {
  if (!upload.value.arquivo || !upload.value.loja) return
  upload.value.ocupado = true
  upload.value.msg = ''
  try {
    const fd = new FormData()
    fd.append('loja', upload.value.loja)
    fd.append('arquivo', upload.value.arquivo)
    upload.value.resultado = await api<ResultadoUpload>('/api/conciliacao/amazon/upload', { method: 'POST', body: fd })
    upload.value.msg = `arquivo lido: ${upload.value.resultado.inseridos} linha(s) nova(s), ${upload.value.resultado.atualizados} atualizada(s), ${upload.value.resultado.ja_existiam} já estavam`
    upload.value.erro = false
    upload.value.arquivo = null
    await carregarLojas()
    await carregar()
  } catch (e: any) {
    upload.value.msg = e?.data?.detail?.mensagem || e?.data?.detail?.code || 'não consegui ler o arquivo'
    upload.value.erro = true
  } finally {
    upload.value.ocupado = false
  }
}
// M-764: "Venda {nome do cadastro}" (fora do cadastro, "Venda {código}"); antes, qualquer aba
// fora de Shopee, TikTok, Amazon e Temu virava "Venda ML".
const nomeVenda = computed(() => `Venda ${plataformas.nome(tab.value)}`)
// M-764: a dica do "Sincronizar agora": ML e Temu como sempre; as demais com o nome do cadastro.
const dicaSincronizar = computed(() =>
  tab.value === 'temu'
    ? 'Pede ao robô do Mac mini pra ler a tela da Temu agora (extrato, previsto e saldo) e recalcula os pedidos desta conta'
    : tab.value === 'ml'
      ? 'Lê a fatura do ML e o extrato do Mercado Pago agora e recalcula os pedidos desta conta'
      : `Lê os dados da ${plataformas.nome(tab.value)} agora e recalcula os pedidos desta conta`)
function escolherLojaDaAba() {
  const primeira = lojasDaAba.value[0]
  if (!primeira) {
    // aba sem loja ligada: limpa a lista (17/11 — ficavam os pedidos da aba anterior
    // debaixo do cabeçalho da nova)
    loja.value = ''
    itens.value = []
    total.value = 0
    resumo.value = null
    selecionado.value = null
    raiox.value = null
    filtroAplicado.value = null
    return
  }
  if (loja.value === TODAS) {
    // "todas as lojas" vale na aba nova também; `loja` não muda, então a leitura é daqui
    de.value = inicioDaAba.value
    ate.value = ''
    page.value = 1
    carregar()
    return
  }
  if (!lojasDaAba.value.some((l) => l.conta === loja.value)) {
    loja.value = primeira.conta
    de.value = primeira.inicio
    ate.value = ''
    page.value = 1
  }
}
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / SIZE)))
const pctBateu = computed(() => {
  const r = resumo.value
  if (!r || !r.pedidos) return 0
  const ok = (r.por_situacao?.bateu || 0) + (r.por_situacao?.cancelado || 0)
  return Math.round((ok / r.pedidos) * 100)
})

function params() {
  const p: Record<string, string | number> = { loja: loja.value, data: dataFiltro.value, page: page.value, size: SIZE }
  if (loja.value === TODAS) p.plataforma = tab.value // todas as lojas DESTA aba
  if (de.value) p.de = de.value
  if (ate.value) p.ate = ate.value
  if (situacao.value) p.situacao = situacao.value
  if (etapa.value) p.etapa = etapa.value
  if (q.value.trim()) p.q = q.value.trim()
  return p
}

async function carregarLojas() {
  const r = await api<{ lojas: Loja[] }>('/api/conciliacao/lojas')
  lojas.value = r.lojas
  // M-764: a aba inicial continua 'ml' quando existir; senão, a primeira visível
  if (marketplacesVisiveis.value.length && !marketplacesVisiveis.value.some((m) => m.key === tab.value)) tab.value = marketplacesVisiveis.value[0].key
  if (!loja.value && lojasDaAba.value.length) {
    loja.value = lojasDaAba.value[0].conta
    if (!de.value) de.value = lojasDaAba.value[0].inicio
  }
}

watch(tab, () => {
  escolherLojaDaAba()
  if (visao.value === 'fechamento') visao.value = 'pedidos'
})

// 16/10, revisão: cada leitura leva um número; resposta de leitura mais velha é descartada
// (troca rápida de loja/filtro mostrava a lista de uma e os totais de outra).
let carregarSeq = 0
let raioxSeq = 0
// Filtro que a lista mostra de fato (o Excel usa este, não o que está digitado sem Enter).
const filtroAplicado = ref<Record<string, string | number> | null>(null)
async function carregar() {
  if (!loja.value) return
  const seq = ++carregarSeq
  const query = params()
  loading.value = true
  erro.value = ''
  try {
    const r = await api<{ itens: Pedido[]; total: number; resumo: Resumo }>('/api/conciliacao/pedidos', { query })
    if (seq !== carregarSeq) return
    filtroAplicado.value = query
    itens.value = r.itens
    total.value = r.total
    resumo.value = r.resumo
    if (pedidoDoLink.value) abrirPedidoDoLink()
    if (selecionado.value && !itens.value.some((i) => i.pedido_bling === selecionado.value?.pedido_bling)) {
      raioxSeq++ // Raio-X em voo de um pedido que saiu da lista não vale mais
      selecionado.value = null
      raiox.value = null
    }
  } catch (e: any) {
    if (seq !== carregarSeq) return
    erro.value = e?.data?.detail?.code || e?.message || 'erro ao carregar'
  } finally {
    if (seq === carregarSeq) loading.value = false
  }
}

function abrirPedidoDoLink() {
  const pedido = pedidoDoLink.value
  pedidoDoLink.value = ''
  // 17/12 (M-1080): o link traz a chave (?pedido=, o nº de hoje) ou só o nº na plataforma
  // (?q=); o link antigo com o nº de hoje no q (o da Chamados) continua abrindo
  const p = itens.value.find((i) => i.pedido_bling === pedido || i.numeroloja === pedido)
  if (!p) {
    const desde = inicioDaAba.value ? ` Ela só tem pedidos desde ${fmtDia(`${inicioDaAba.value}T12:00:00`)}.` : ''
    avisoPedido.value = `O pedido ${q.value || pedido} não está na Conciliação.${desde}`
    return
  }
  irParaLoja(contaDoPedido(p))
  abrir(p)
}

async function abrir(p: Pedido) {
  // 16/10, revisão: clique rápido em A e depois B mostrava o Raio-X de A com B
  // selecionado (e "Salvar observação"/"Finalizar" gravavam no B). A resposta
  // de um pedido que já não é o selecionado é descartada.
  const seq = ++raioxSeq
  selecionado.value = p
  raiox.value = null
  obsDraft.value = ''
  motivoDraft.value = ''
  perguntaCusto.value = false
  custoMotivoDraft.value = ''
  conferindo.value = false
  desfazerRateio.value = null
  raioxLoading.value = true
  try {
    const r = await api<RaioX>(`/api/conciliacao/pedidos/${encodeURIComponent(p.pedido_bling)}`, { query: { loja: contaDoPedido(p) } })
    if (seq !== raioxSeq) return
    raiox.value = r
    obsDraft.value = r.pedido.observacao || ''
    motivoDraft.value = ''
  } catch (e: any) {
    if (seq !== raioxSeq) return
    toasts.error?.(e?.data?.detail?.code || 'não consegui abrir o pedido')
    raiox.value = null
  } finally {
    if (seq === raioxSeq) raioxLoading.value = false
  }
}

async function marcar(patch: Record<string, unknown>): Promise<boolean> {
  if (!selecionado.value || !canEdit.value) return false
  // só grava no pedido cujo Raio-X está na tela
  if (raiox.value && raiox.value.pedido.pedido_bling !== selecionado.value.pedido_bling) return false
  salvando.value = true
  try {
    const r = await api<{ pedido: Pedido }>(`/api/conciliacao/pedidos/${encodeURIComponent(selecionado.value.pedido_bling)}`, {
      method: 'PATCH',
      body: { loja: contaDoPedido(selecionado.value), ...patch },
    })
    const i = itens.value.findIndex((x) => x.pedido_bling === r.pedido.pedido_bling)
    if (i >= 0) itens.value[i] = r.pedido
    selecionado.value = r.pedido
    if (raiox.value) raiox.value.pedido = r.pedido
    toasts.success?.('salvo')
    // 16/10, revisão: os cartões (por situação/etapa) e o filtro só acompanhavam no Recarregar
    await carregar()
    return true
  } catch (e: any) {
    const d = e?.data?.detail
    toasts.error?.(d?.mensagem || d?.code || 'não consegui salvar')
    return false
  } finally {
    salvando.value = false
  }
}

async function finalizar() {
  const p = selecionado.value
  if (!p) return
  const precisaMotivo = !['bateu', 'cancelado'].includes(p.situacao)
  if (precisaMotivo && !motivoDraft.value.trim()) {
    toasts.error?.('pra finalizar com pendência, escreva o motivo')
    return
  }
  if ((p.custo ?? 0) > 0.005) {
    perguntaCusto.value = true // a resposta vem pelos botões "manter" / "zerar"
    // 26/10 (Vinicius: "clico em finalizar e não acontece nada"): a pergunta abre logo
    // abaixo dos botões e, com o Raio-X comprido, ficava fora da tela — rola até ela
    await nextTick()
    caixaCusto.value?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    return
  }
  await marcar({ etapa: 'finalizado', etapa_motivo: motivoDraft.value.trim() || undefined })
}

async function finalizarComCusto(zerar: boolean) {
  if (zerar && !custoMotivoDraft.value.trim()) {
    toasts.error?.('pra zerar o custo, escreva o motivo (ex.: voltou pro estoque)')
    return
  }
  const ok = await marcar({
    etapa: 'finalizado',
    etapa_motivo: motivoDraft.value.trim() || undefined,
    ...(zerar ? { zerar_custo: true, custo_motivo: custoMotivoDraft.value.trim() } : {}),
  })
  if (!ok) return
  perguntaCusto.value = false
  custoMotivoDraft.value = ''
}

async function sincronizar() {
  if (!loja.value || loja.value === TODAS) return
  // 16/10, revisão: loja lida por arquivo (KFA) não tem o que sincronizar pela API —
  // o /sincronizar pulava o extrato e a mensagem dizia que tinha sincronizado.
  // Pra ela, "Sincronizar" é o mesmo que o ⟳: pedir o arquivo ao robô do Mac.
  if (lojaAtual.value?.modo_extrato === 'upload') {
    sincronizando.value = true
    try {
      await buscarTransacoes(loja.value)
    } finally {
      sincronizando.value = false
    }
    return
  }
  sincronizando.value = true
  try {
    const r = await api<{ enfileirado: boolean }>(`/api/conciliacao/lojas/${encodeURIComponent(loja.value)}/sincronizar`, { method: 'POST' })
    toasts.success?.(r.enfileirado ? 'rodada enfileirada: fatura, extrato e recálculo (leva alguns minutos)' : 'já tem uma rodada na fila')
  } catch (e: any) {
    toasts.error?.(e?.data?.detail?.code || 'não consegui enfileirar')
  } finally {
    sincronizando.value = false
  }
}

async function exportar() {
  exportando.value = true
  try {
    // 16/10, revisão: o Excel sai com o filtro que a lista mostra (busca digitada sem
    // Enter não entra) e com a data local no nome (toISOString é UTC: "amanhã" depois das 21h)
    const { page: _p, size: _s, ...rest } = filtroAplicado.value || params()
    const blob = await api<Blob>('/api/conciliacao/export.xlsx', { method: 'POST', query: rest, responseType: 'blob' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    const nomeLoja = rest.loja === TODAS ? `todas-${rest.plataforma || tab.value}` : String(rest.loja || loja.value)
    a.download = `conciliacao_${nomeLoja}_${hojeISO()}.xlsx`
    a.click()
    URL.revokeObjectURL(url)
  } catch {
    toasts.error?.('não consegui gerar o Excel')
  } finally {
    exportando.value = false
  }
}

// 17/12 (M-1082): do Extrato vem a chave (nº de hoje) e o nº na plataforma; o campo de
// busca recebe o nº na plataforma (o servidor acha pelos dois)
function verPedido(pedido: string, numero?: string) {
  visao.value = 'pedidos'
  q.value = numero || pedido
  situacao.value = ''
  etapa.value = ''
  de.value = inicioPadrao.value
  ate.value = ''
  page.value = 1
  // a leitura vem do watch(visao → 'pedidos')
}

// 16/10, revisão: abrir uma loja pelo Resumo (ou pelo Fechamento) trocava a loja sem
// trocar a aba do marketplace — TikTok/Amazon com o rodapé do Mercado Pago, KFA sem
// "Enviar transações", coluna "Venda ML" — e `de` ficava da loja anterior.
function irParaLoja(conta: string) {
  const alvo = lojas.value.find((l) => l.conta === conta)
  if (alvo && alvo.platform !== tab.value) tab.value = alvo.platform
  loja.value = conta
  de.value = alvo?.inicio || ''
  ate.value = ''
  page.value = 1
}

function abrirExtrato(conta: string, dia: string) {
  irParaLoja(conta)
  extratoDia.value = dia
  visao.value = 'extrato'
}

function verPedidos(conta: string, filtro: Record<string, string>) {
  irParaLoja(conta)
  situacao.value = filtro.situacao || ''
  etapa.value = filtro.etapa || ''
  q.value = ''
  dataFiltro.value = 'pedido'
  visao.value = 'pedidos' // a leitura vem do watch(visao → 'pedidos')
}

function sincronizarLoja(conta: string) {
  irParaLoja(conta)
  sincronizar()
}
async function buscarTransacoes(conta: string) {
  try {
    const r = await api<{ enfileirado: boolean; robo_visto_em: string | null; na_fila_desde?: string | null; comando_status?: string | null }>(`/api/conciliacao/lojas/${encodeURIComponent(conta)}/buscar-transacoes`, { method: 'POST' })
    const visto = r.robo_visto_em ? new Date(r.robo_visto_em) : null
    const online = visto ? Date.now() - visto.getTime() < 5 * 60 * 1000 : false
    // 17/11: a Temu também vai pelo robô do mini, mas ele lê a tela (não baixa arquivo)
    if (lojas.value.find((l) => l.conta === conta)?.platform === 'temu') {
      if (!r.enfileirado) {
        // já estava na fila: diz desde quando e se o robô já pegou — fila parada há muito
        // tempo é robô do Mac mini sem a leitura da Temu instalada ou desligado
        const desde = r.na_fila_desde ? new Date(r.na_fila_desde) : null
        const minutos = desde ? Math.round((Date.now() - desde.getTime()) / 60000) : null
        const estado = r.comando_status === 'claimed' ? 'o robô já pegou e está lendo' : 'o robô ainda não pegou'
        toasts.info?.(`a leitura da Temu já estava na fila${minutos != null ? ` há ${minutos} min` : ''}: ${estado}${r.comando_status !== 'claimed' && minutos != null && minutos > 15 ? '. Confira se o robô do Mac mini está ligado.' : ''}`)
      }
      else if (online) toasts.success?.('pedi ao robô a leitura da Temu: o Mac mini vai abrir Finanças › Pagamentos, ler extrato, previsto e saldo e enviar (2 a 3 min)')
      else toasts.success?.(`pedi ao robô a leitura da Temu, mas o Mac mini não dá sinal${visto ? ` desde ${visto.toLocaleString('pt-BR')}` : ''}.`)
      return
    }
    if (!r.enfileirado) toasts.info?.('pedi ao robô o arquivo da Amazon: ele já tinha essa busca na fila')
    else if (online) toasts.success?.('pedi ao robô o arquivo da Amazon: o Mac mini vai abrir a Amazon, baixar e enviar (1 a 2 min)')
    else toasts.success?.(`pedi ao robô o arquivo da Amazon, mas o Mac mini não dá sinal${visto ? ` desde ${visto.toLocaleString('pt-BR')}` : ''}. Se demorar, rode o "KFA Conciliação" no Mac.`)
  } catch (e: any) {
    toasts.error?.(e?.data?.detail?.mensagem || e?.data?.detail?.code || 'não consegui pedir ao robô')
  }
}

function extrasTitulo(p: Pedido) {
  if (p.venda_extras == null) return ''
  const cupom = p.venda_cupom || 0
  const afiliados = p.venda_afiliados || 0
  const outros = Math.round((p.venda_extras - cupom - afiliados) * 100) / 100
  if (p.venda_extras < -0.005) return `a plataforma acrescentou ${fmtMoney(-p.venda_extras)} (${tab.value === 'tiktok' ? 'subsídio da TikTok no produto' : tab.value === 'amazon' ? 'devolução de tarifa / ajuste' : 'subsídio de frete, cashback'})`
  const partes: string[] = []
  if (Math.abs(cupom) > 0.005 || !afiliados) partes.push(`cupom da conta ${fmtMoney(cupom)}`)
  if (Math.abs(afiliados) > 0.005) partes.push(`afiliados ${fmtMoney(afiliados)}`)
  if (Math.abs(outros) > 0.005) partes.push(`parcelamento / outros ${fmtMoney(outros)}`)
  return partes.join(' · ')
}

function limpar() {
  avisoPedido.value = ''
  situacao.value = ''
  etapa.value = ''
  q.value = ''
  dataFiltro.value = 'pedido'
  de.value = inicioPadrao.value
  ate.value = ''
  page.value = 1
  carregar()
}

watch([loja, dataFiltro, situacao, etapa], () => {
  page.value = 1
  carregar()
})
watch(page, () => carregar())
// 16/10, revisão: a lista de Pedidos fica montada enquanto se vincula no Extrato;
// voltar pra ela relê (antes mostrava o pedido como estava antes do vínculo).
watch(visao, (v) => {
  if (v === 'pedidos') carregar()
  // Extrato e Fechamento são de uma loja só: "todas" vira a primeira da aba
  if ((v === 'extrato' || v === 'fechamento') && loja.value === TODAS) loja.value = lojasDaAba.value[0]?.conta || ''
})
// 16/10 à noite: a URL acompanha a visão/aba/loja — o F5 volta pro mesmo lugar (antes
// caía sempre na visão de entrada; desde a M-799, o Gerente)
const router = useRouter()
watch([visao, tab, loja, extratoDia, gerenteAba], ([v, t, l, d, g]) => {
  const query: Record<string, string> = { visao: v }
  if (v === 'gerente') query.gerente = g
  if (v !== 'resumo' && v !== 'margem' && v !== 'gerente') {
    query.tab = t
    if (l) query.loja = l
  }
  if (v === 'extrato' && d) query.dia = d
  const atual = useRoute().query
  if (v === 'margem' && typeof atual.pedido === 'string') query.pedido = atual.pedido
  void router.replace({ query })
})

await carregarLojas()
// Link do Vigia de Conciliação (Threema/Ouvidoria): /conciliacao?loja=&visao=extrato&dia= ou
// ?loja=&visao=pedidos&situacao=|etapa= — abre direto no lugar certo (15/10).
const q0 = useRoute().query
// M-764: o ?tab= aceita qualquer aba visível (a chave é o código)
if (typeof q0.tab === 'string' && marketplacesVisiveis.value.some((m) => m.key === q0.tab)) {
  tab.value = q0.tab
  escolherLojaDaAba()
}
if (typeof q0.loja === 'string') {
  const alvo = lojas.value.find((l) => l.conta === q0.loja)
  if (alvo) {
    tab.value = alvo.platform
    loja.value = alvo.conta
    de.value = alvo.inicio
  } else if (q0.loja === TODAS && q0.visao !== 'extrato' && q0.visao !== 'fechamento' && lojasDaAba.value.length) {
    loja.value = TODAS
    de.value = inicioDaAba.value
  }
}
if (typeof q0.situacao === 'string') situacao.value = q0.situacao
if (typeof q0.q === 'string' && q0.q.trim()) {
  q.value = q0.q.trim()
  // 17/12 (M-1080): ?pedido= é a chave (nº de hoje) e abre o pedido certo; o campo de
  // busca fica com o q (o nº na plataforma)
  pedidoDoLink.value = typeof q0.pedido === 'string' && q0.pedido.trim() ? q0.pedido.trim() : q.value
}
if (typeof q0.etapa === 'string') etapa.value = q0.etapa
if (q0.visao === 'extrato') {
  extratoDia.value = diaValido(q0.dia) ? q0.dia : '' // 16/10, revisão: valor inválido é ignorado (cai em ontem)
  visao.value = 'extrato'
} else if (q0.visao === 'pedidos') {
  visao.value = 'pedidos'
} else if (q0.visao === 'margem' && podeMargem.value) {
  visao.value = 'margem'
} else if (q0.visao === 'gerente' && podeGerente.value) {
  gerenteAba.value = q0.gerente === 'resumo' || q0.gerente === 'chamados' ? q0.gerente : 'tarefas'
  visao.value = 'gerente'
} else if (q0.visao === 'resumo') {
  // M-799: o Resumo deixou de ser a visão de entrada; o F5 e os links dele continuam nele
  visao.value = 'resumo'
}
// M-799: a entrada que cai no Extrato do dia (quem não vê o Gerente) com "todas as contas"
// vai pra 1ª loja da aba, como o watch(visao) faz ao trocar de visão
if ((visao.value === 'extrato' || visao.value === 'fechamento') && loja.value === TODAS) loja.value = lojasDaAba.value[0]?.conta || ''
await carregar()
</script>

<template>
  <div class="space-y-3">
    <div class="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-card px-3 py-2">
      <div class="flex flex-wrap items-center gap-3">
        <!-- 02/12/2026 (M-239): título da tela 22px/600; as duas fileiras de abas no padrão do
             tema (.abas-padrao/.aba-padrao/.aba-ativa, globals.css), na mesma linha, 28px entre elas -->
        <h1 class="text-[22px] font-semibold">Conciliação</h1>
        <div class="flex flex-wrap items-center gap-x-[28px] gap-y-2">
        <div :key="montado ? 'plataformas' : 'plataformas-servidor'" class="abas-padrao">
          <button
            v-for="m in marketplacesVisiveis"
            :key="m.key"
            type="button"
            class="aba-padrao"
            :class="!semMarketplace && tab === m.key && 'aba-ativa'"
            :title="semMarketplace ? 'abre os pedidos deste marketplace' : ''"
            @click="escolherMarketplace(m.key)"
          >
            {{ m.label }}
          </button>
        </div>
        <div class="abas-padrao">
          <button
            v-for="v in visoesVisiveis"
            :key="v.key"
            type="button"
            class="aba-padrao"
            :class="[visao === v.key && 'aba-ativa', !v.ativo && 'opacity-50 cursor-not-allowed']"
            :disabled="!v.ativo"
            :title="v.ativo ? '' : 'próxima fase'"
            @click="visao = v.key"
          >
            {{ v.label }}
          </button>
        </div>
        </div>
      </div>
      <div class="flex flex-wrap items-center gap-1.5 text-xs">
        <button v-if="visao === 'pedidos'" type="button" class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1.5 font-semibold hover:bg-muted" :disabled="loading" @click="carregar()">
          <RefreshCw class="size-3.5" :class="loading && 'animate-spin'" /> Recarregar
        </button>
        <button v-if="visao === 'pedidos'" type="button" class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1.5 font-semibold hover:bg-muted" :disabled="exportando" @click="exportar()">
          <Download class="size-3.5" /> Excel
        </button>
        <!-- M-1122 (19/12/2026): o menu Conta do Extrato do dia saiu daqui e foi para a barra de
             filtros dele (slot "filtros", junto do Plataforma). Os dois textos abaixo são só dos
             Pedidos; o 1º é v-if (sem ele, viraria o v-else do botão Excel). -->
        <span v-if="visao === 'pedidos' && loja === TODAS" class="text-muted-foreground"><b>{{ lojaRotulo }}</b></span>
        <span v-else-if="visao === 'pedidos' && lojaAtual" class="text-muted-foreground">conta <b>{{ nomeDaConta(loja) }}</b></span>
        <button v-if="canEdit && tab === 'amazon' && visao !== 'gerente'" type="button" class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1.5 font-semibold hover:bg-muted" title="Token do Melhor Envio (frete pago nos envios próprios)" @click="abrirTokenMe()">
          <KeyRound class="size-3.5" /> Melhor Envio
        </button>
        <button v-if="canEdit && tab === 'amazon' && lojasUpload.length && visao !== 'gerente'" type="button" class="inline-flex items-center gap-1 rounded-md border px-2.5 py-1.5 font-semibold hover:bg-muted" title="Enviar o CSV de transações da conta que a Amazon não deixa ler pela API" @click="abrirUpload()">
          <Upload class="size-3.5" /> Enviar transações
        </button>
        <button
          v-if="canEdit && !semMarketplace"
          :key="montado ? 'sincronizar' : 'sincronizar-servidor'"
          type="button"
          class="inline-flex items-center gap-1 rounded-md bg-primary px-2.5 py-1.5 font-semibold text-primary-foreground"
          :disabled="sincronizando || loja === TODAS"
          :title="loja === TODAS ? 'escolha uma conta no filtro pra sincronizar' : dicaSincronizar"
          @click="sincronizar()"
        >
          <Loader2 v-if="sincronizando" class="size-3.5 animate-spin" /><Wand2 v-else class="size-3.5" /> Sincronizar agora
        </button>
      </div>
    </div>

    <ConciliacaoResumo v-if="visao === 'resumo'" :can-edit="canEdit" @abrir-extrato="abrirExtrato" @ver-pedidos="verPedidos" @sincronizar="sincronizarLoja" @buscar-transacoes="buscarTransacoes" />

    <ConciliacaoExtrato v-if="visao === 'extrato'" v-model:dia="extratoDia" :loja="loja" :integration-id="lojaAtual?.integration_id" :plataforma="tab" :can-edit="canEdit" @ver-pedido="verPedido">
      <!-- M-1122: Plataforma e Conta na barra de filtros do Extrato do dia. Uma conta por vez (sem
           "Todas as contas"); trocar a plataforma escolhe a 1ª conta dela pelo watch(tab). -->
      <template #filtros>
        <label class="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1">
          <span class="font-semibold text-muted-foreground">Plataforma</span>
          <select v-model="tab" class="bg-transparent outline-none">
            <option v-for="m in plataformasDoFiltro" :key="m.key" :value="m.key">{{ m.label }}</option>
          </select>
        </label>
        <label v-if="lojasDaAba.length" class="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1">
          <span class="font-semibold text-muted-foreground">Conta</span>
          <select v-model="loja" class="bg-transparent outline-none">
            <option v-for="l in lojasDaAba" :key="l.conta" :value="l.conta">{{ l.nome || l.conta }}</option>
          </select>
        </label>
      </template>
    </ConciliacaoExtrato>

    <ConciliacaoFechamento v-if="visao === 'fechamento'" v-model:loja="loja" :lojas="lojas" @abrir-extrato="abrirExtrato" />

    <MargemPainel v-if="visao === 'margem'" embutido />

    <!-- M-723: o Gerente da Conciliação (a mesma tela da Vendas › Gerente, com a lista da área). -->
    <GerenteArea v-if="visao === 'gerente'" v-model:aba="gerenteAba" area="conciliacao" />

    <template v-if="visao === 'pedidos'">
    <div v-if="avisoPedido" class="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-950/20 dark:text-amber-300">{{ avisoPedido }}</div>
    <div class="flex flex-wrap items-center gap-2 text-xs">
      <!-- M-1122: Plataforma antes de Conta (A–Z pelo nome); o watch(tab) escolhe a conta -->
      <label class="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1">
        <span class="font-semibold text-muted-foreground">Plataforma</span>
        <select v-model="tab" class="bg-transparent outline-none">
          <option v-for="m in plataformasDoFiltro" :key="m.key" :value="m.key">{{ m.label }}</option>
        </select>
      </label>
      <label class="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1">
        <span class="font-semibold text-muted-foreground">Conta</span>
        <select v-model="loja" class="bg-transparent outline-none">
          <option :value="TODAS">Todas as contas</option>
          <option v-for="l in lojasDaAba" :key="l.conta" :value="l.conta">{{ l.nome || l.conta }}</option>
        </select>
      </label>
      <label class="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1">
        <span class="font-semibold text-muted-foreground">De</span>
        <input v-model="de" type="date" class="bg-transparent outline-none" @change="page = 1; carregar()" />
        <span class="font-semibold text-muted-foreground">até</span>
        <input v-model="ate" type="date" class="bg-transparent outline-none" @change="page = 1; carregar()" />
      </label>
      <div class="inline-flex items-center gap-2 rounded-md border bg-card px-2 py-1">
        <span class="font-semibold text-muted-foreground">Data</span>
        <label class="inline-flex items-center gap-1"><input v-model="dataFiltro" type="radio" value="pedido" class="accent-primary" /> do pedido</label>
        <label class="inline-flex items-center gap-1"><input v-model="dataFiltro" type="radio" value="liberacao" class="accent-primary" /> da liberação</label>
      </div>
      <label class="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1">
        <span class="font-semibold text-muted-foreground">Situação</span>
        <select v-model="situacao" class="bg-transparent outline-none">
          <option value="">Todas</option>
          <option v-for="s in SITUACOES" :key="s.key" :value="s.key">{{ s.label }}</option>
        </select>
      </label>
      <label class="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1">
        <span class="font-semibold text-muted-foreground">Etapa</span>
        <select v-model="etapa" class="bg-transparent outline-none">
          <option value="">Todas</option>
          <option v-for="e in ETAPAS" :key="e.key" :value="e.key">{{ e.label }}</option>
        </select>
      </label>
      <label class="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1">
        <Search class="size-3.5 text-muted-foreground" />
        <input v-model="q" placeholder="nº do pedido na plataforma" class="w-44 bg-transparent outline-none" @keyup.enter="page = 1; carregar()" />
      </label>
      <button type="button" class="text-muted-foreground underline" @click="limpar()">limpar</button>
      <span class="text-muted-foreground">{{ itens.length }} de {{ total }} pedidos</span>
      <span v-if="lojaAtual" class="ml-auto text-muted-foreground" :title="lojaAtual.ultimo_erro || ''">
        extrato lido {{ fmtDiaHora(lojaAtual.ultimo_extrato_em) }} · fatura {{ fmtDiaHora(lojaAtual.ultimo_fatura_em) }} · recálculo {{ fmtDiaHora(lojaAtual.ultimo_recalculo_em) }}
        <span v-if="lojaAtual.ultimo_erro" class="text-red-600">· erro: {{ lojaAtual.ultimo_erro }}</span>
      </span>
    </div>

    <div v-if="resumo" class="flex flex-wrap items-center gap-3 rounded-md border bg-card px-3 py-2 text-xs">
      <span class="text-sm font-bold">{{ lojaRotulo }} · {{ resumo.pedidos }} pedidos</span>
      <span class="inline-flex items-center gap-2">
        <span class="inline-block h-2.5 w-48 overflow-hidden rounded-full bg-muted"><span class="block h-full bg-emerald-600" :style="{ width: pctBateu + '%' }" /></span>
        <b>{{ (resumo.por_situacao.bateu || 0) + (resumo.por_situacao.cancelado || 0) }} de {{ resumo.pedidos }}</b> fechados
      </span>
      <span v-if="resumo.com_rateio" class="text-muted-foreground" title="despesa rateada entre pedidos (Ads, ajustes): já sai do Sobrou de cada um" data-resumo-rateio>{{ resumo.com_rateio }} com rateio (RAT) · {{ fmtMoney(resumo.rateio) }}</span>
      <template v-for="s in SITUACOES" :key="s.key">
        <button v-if="resumo.por_situacao[s.key]" type="button" class="rounded px-1.5 py-0.5 font-bold" :class="s.cls" @click="situacao = situacao === s.key ? '' : s.key">
          {{ resumo.por_situacao[s.key] }} {{ s.label.toLowerCase() }}
        </button>
      </template>
      <span class="ml-auto inline-flex gap-2 text-muted-foreground">
        <template v-for="e in ETAPAS" :key="e.key">
          <button v-if="resumo.por_etapa[e.key]" type="button" class="rounded px-1.5 py-0.5 font-bold" :class="e.cls" @click="etapa = etapa === e.key ? '' : e.key">
            {{ resumo.por_etapa[e.key] }} {{ e.label }}
          </button>
        </template>
      </span>
    </div>

    <div class="grid gap-3 xl:grid-cols-[1fr_460px]">
      <!-- 02/12/2026 (M-239): a barra azul-marinho virou o nome da tabela (.nome-tabela: branco,
           preto, à esquerda; o texto da direita preto); a tabela no padrão do tema (.tabela-padrao)
           com UMA moldura, a de fora. Recuo lateral 4px (9px no início de grupo, no lugar da linha
           de grupo): o selo da Conciliação cabe inteiro na largura de hoje. -->
      <div class="flex min-h-0 min-w-0 flex-col rounded border-[0.75px] bg-card">
        <div class="nome-tabela flex items-center justify-between rounded-t px-3 py-1.5">
          <span>Pedidos — uma linha por pedido</span>
          <span class="text-[11px] font-normal">o que a conta deveria receber × o que entrou de fato × quanto sobrou</span>
        </div>
        <div class="max-h-[64vh] overflow-auto">
          <table class="tabela-padrao w-full border-collapse">
            <thead class="sticky top-0 z-10">
              <tr>
                <th colspan="3" class="px-1 py-1">Identificação</th>
                <th colspan="5" class="pl-[9px] pr-1 py-1">{{ nomeVenda }}</th>
                <th colspan="2" class="pl-[9px] pr-1 py-1">Extrato (entrou de fato)</th>
                <th class="pl-[9px] pr-1 py-1">Conc.</th>
                <th colspan="4" class="pl-[9px] pr-1 py-1">Resultado de verdade</th>
                <th colspan="3" class="pl-[9px] pr-1 py-1">Situação</th>
              </tr>
              <tr>
                <th class="px-1 py-1">Data</th>
                <th class="px-1 py-1">Nº na plataforma</th>
                <th class="px-1 py-1">Conta</th>
                <th class="pl-[9px] pr-1 py-1">Valor</th>
                <th class="px-1 py-1">Tarifa</th>
                <th class="px-1 py-1">Frete</th>
                <th class="px-1 py-1" title="cupom da conta, parcelamento e qualquer outro desconto antes de liberar: valor − tarifa − frete − líquido">Extras</th>
                <th class="px-1 py-1">Líq. previsto</th>
                <th class="pl-[9px] pr-1 py-1">Liberado em</th>
                <th class="px-1 py-1">Recebido</th>
                <th class="pl-[9px] pr-1 py-1">Dif.</th>
                <th class="pl-[9px] pr-1 py-1">Custo</th>
                <th class="px-1 py-1">Reembolso</th>
                <th class="px-1 py-1">Sobrou</th>
                <th class="px-1 py-1">Margem</th>
                <th class="pl-[9px] pr-1 py-1">Conciliação</th>
                <th class="px-1 py-1">Motivo</th>
                <th class="px-1 py-1">Etapa</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="loading && !itens.length">
                <td colspan="18" class="py-8 text-center text-muted-foreground"><Loader2 class="mr-1 inline size-4 animate-spin" /> carregando…</td>
              </tr>
              <tr v-else-if="erro">
                <td colspan="18" class="py-8 text-center text-red-600">{{ erro }}</td>
              </tr>
              <tr v-else-if="!itens.length">
                <td colspan="18" class="py-8 text-center text-muted-foreground">nenhum pedido com esse filtro</td>
              </tr>
              <tr
                v-for="p in itens"
                :key="p.id"
                class="cursor-pointer"
                :aria-selected="selecionado?.pedido_bling === p.pedido_bling"
                :class="[
                  selecionado?.pedido_bling === p.pedido_bling && 'outline outline-2 -outline-offset-2 outline-primary',
                  ['recebido_a_menos', 'vencido', 'estornado_depois', 'em_disputa'].includes(p.situacao) && 'bg-red-50 dark:bg-red-950/20',
                ]"
                @click="abrir(p)"
              >
                <td class="whitespace-nowrap px-1 py-1 text-center">{{ fmtDia(p.data_pedido) }}</td>
                <td class="whitespace-nowrap px-1 py-1" data-celula-numero>{{ p.numeroloja || p.pedido_bling }}<span v-if="p.pack_id" class="ml-1 text-muted-foreground">pack</span></td>
                <td class="whitespace-nowrap px-1 py-1">{{ nomeDoPedido(p) }}</td>
                <td class="whitespace-nowrap pl-[9px] pr-1 py-1 tabular-nums">{{ fmtMoney(p.venda_valor) }}</td>
                <td class="whitespace-nowrap px-1 py-1 tabular-nums">{{ fmtMoney(p.venda_tarifa) }}</td>
                <td class="whitespace-nowrap px-1 py-1 tabular-nums">
                  <template v-if="(p.venda_frete || 0) > 0 || p.venda_frete_pago == null">{{ fmtMoney(p.venda_frete) }}</template>
                  <span v-else title="frete pago no Melhor Envio (fora da plataforma): entra no Sobrou, não no Líquido">{{ fmtMoney(p.venda_frete_pago) }} <span class="text-[9px] font-semibold text-muted-foreground">ME</span></span>
                </td>
                <td class="whitespace-nowrap px-1 py-1 tabular-nums" :title="extrasTitulo(p)">{{ fmtMoney(p.venda_extras) }}</td>
                <td class="whitespace-nowrap px-1 py-1 tabular-nums">{{ fmtMoney(p.venda_liquido) }}</td>
                <td class="whitespace-nowrap pl-[9px] pr-1 py-1" :class="!p.liberado_em && 'text-muted-foreground'">
                  <template v-if="p.liberado_em">{{ fmtDia(p.liberado_em) }}</template>
                  <template v-else-if="p.situacao === 'vencido'"><span class="text-red-600">venceu {{ fmtDia(p.previsao_liberacao) }}</span></template>
                  <template v-else-if="p.situacao === 'cancelado'">—</template>
                  <template v-else-if="p.devolvido_antes_de_liquidar"><span class="cursor-help text-amber-700" :title="p.motivo || ''">devolvido</span></template>
                  <template v-else-if="p.previsao_liberacao">prev. {{ fmtDia(p.previsao_liberacao) }}</template>
                  <template v-else>—</template>
                </td>
                <td class="whitespace-nowrap px-1 py-1 tabular-nums" :class="!p.liberado_em && 'text-muted-foreground'">
                  {{ fmtMoney(p.recebido) }}<span v-if="p.saidas_depois" class="ml-1 cursor-help font-bold text-red-600" :title="`entrou ${fmtMoney(p.liberado_valor)} · saiu depois ${fmtMoney(p.saidas_depois)} (estorno) · ficou ${fmtMoney(p.recebido)}`">↩</span>
                </td>
                <td class="whitespace-nowrap pl-[9px] pr-1 py-1 tabular-nums" :class="sinal(p.dif_previsto_recebido, { pos: 'text-emerald-700', neg: 'text-red-600' })">
                  <template v-if="p.dif_previsto_recebido !== null">{{ p.dif_previsto_recebido > 0 ? '+ ' : '' }}{{ fmtMoney(p.dif_previsto_recebido) }}</template>
                  <template v-else>—</template>
                </td>
                <td class="whitespace-nowrap pl-[9px] pr-1 py-1 tabular-nums">{{ fmtMoney(p.custo) }}</td>
                <td class="whitespace-nowrap px-1 py-1 tabular-nums" :class="p.reembolso && p.reembolso > 0 ? 'text-red-600' : ''">{{ fmtMoney(p.reembolso) }}</td>
                <td class="whitespace-nowrap px-1 py-1 tabular-nums" :class="[sinal(p.sobrou, { pos: 'text-emerald-700', neg: 'text-red-600' }), !p.liberado_em && 'text-muted-foreground']">
{{ fmtMoney(p.sobrou) }}<span v-if="p.imposto" class="ml-1 cursor-help text-[10px] font-normal text-red-600" :title="`ICMS DIFAL cobrado à parte pela Shopee: ${fmtMoney(p.imposto)} (já descontado do Sobrou)`">DIFAL</span><span v-if="p.rateio" class="ml-1 cursor-help text-[10px] font-normal text-red-600" :title="`Despesa rateada entre pedidos (Ads, ajustes): ${fmtMoney(p.rateio)} ${p.sobrou == null ? '(sai do Sobrou quando o dinheiro entrar)' : '(já descontada do Sobrou)'}`" data-marca-rat>RAT</span>
                </td>
                <td class="whitespace-nowrap px-1 py-1 tabular-nums" >{{ fmtPct(p.margem) }}</td>
                <td class="whitespace-nowrap pl-[9px] pr-1 py-1"><span class="rounded px-1.5 py-0.5 text-[10px] font-bold" :class="sitCls(p.situacao)">● {{ p.situacao_label }}</span></td>
                <td class="max-w-[220px] truncate px-1 py-1 text-left" :title="p.motivo || ''">{{ p.motivo }}</td>
                <td class="whitespace-nowrap px-1 py-1">
                  <span class="rounded px-1.5 py-0.5 text-[10px] font-bold" :class="etapaCls(p.etapa)">{{ p.etapa === 'finalizado' ? '■' : p.etapa === 'reaberto' ? '↺' : '●' }} {{ p.etapa_label }}</span>
                  <span v-if="p.conferido" class="ml-1 text-emerald-700" :title="`conferido por ${p.conferido_por} em ${fmtDiaHora(p.conferido_em)}${p.conferido_motivo ? ': ' + p.conferido_motivo : ''}`">✓</span>
                  <span v-if="p.esperando" class="ml-1 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-300" :title="p.conferido_motivo || 'conferido, esperando'">esperando<template v-if="p.conferido_ate"> até {{ fmtDia(p.conferido_ate + 'T12:00:00') }}</template></span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="flex items-center justify-between border-t px-3 py-1.5 text-[11px] text-muted-foreground">
          <span>Sobrou = Recebido (ou previsto, em cinza, enquanto não libera) − custo dos produtos − reembolsos do painel Reembolso − frete pago fora da plataforma (Melhor Envio, marcado ME) − ICMS DIFAL cobrado à parte pela Shopee (marcado DIFAL) − despesa rateada entre pedidos, como Ads e ajustes (marcado RAT). Margem = Sobrou ÷ custo.</span>
          <span class="inline-flex items-center gap-2">
            <button type="button" class="rounded border px-2 py-0.5 disabled:opacity-40" :disabled="page <= 1" @click="page--">‹</button>
            página {{ page }} de {{ totalPages }}
            <button type="button" class="rounded border px-2 py-0.5 disabled:opacity-40" :disabled="page >= totalPages" @click="page++">›</button>
          </span>
        </div>
      </div>

      <!-- 02/12/2026 (M-239): barra azul-marinho → .nome-tabela (branco, preto, à esquerda) -->
      <div class="flex min-h-0 min-w-0 flex-col rounded border-[0.75px] bg-card">
        <div class="nome-tabela flex items-center justify-between rounded-t px-3 py-1.5">
          <span>Raio-X<template v-if="selecionado"> do pedido <PlataformaSimbolo v-if="selecionado.numeroloja" :plataforma="tab" :tamanho="14" decorativo /> {{ selecionado.numeroloja || selecionado.pedido_bling }}</template></span>
          <span class="text-[11px] font-normal">o que a venda prometeu × o que entrou de fato</span>
        </div>
        <div v-if="!selecionado" class="p-6 text-center text-xs text-muted-foreground">clique num pedido pra ver as quatro versões do dinheiro e cada movimento dele</div>
        <div v-else-if="raioxLoading" class="p-6 text-center text-xs text-muted-foreground"><Loader2 class="mr-1 inline size-4 animate-spin" /> carregando…</div>
        <div v-else-if="raiox" class="space-y-2 p-2.5 text-[11px]">
          <div class="grid grid-cols-2 gap-x-3 gap-y-1 rounded border bg-muted/40 px-2 py-1.5">
            <span>{{ nomeVenda }} <b>{{ raiox.pedido.numeroloja }}</b><span v-if="raiox.pedido.pack_id"> · pack {{ raiox.pedido.pack_id }}</span></span>
            <span>Conta <b>{{ nomeDoPedido(raiox.pedido) }}</b> · vendido {{ fmtDia(raiox.pedido.data_pedido) }}</span>
            <span>Liberado {{ fmtDia(raiox.pedido.liberado_em) }}<span v-if="raiox.pedido.previsao_liberacao && !raiox.pedido.liberado_em && raiox.pedido.situacao !== 'cancelado'"> (prev. {{ fmtDia(raiox.pedido.previsao_liberacao) }})</span></span>
            <span><span class="rounded px-1.5 py-0.5 font-bold" :class="sitCls(raiox.pedido.situacao)">● {{ raiox.pedido.situacao_label }}</span> <span class="rounded px-1.5 py-0.5 font-bold" :class="etapaCls(raiox.pedido.etapa)">{{ raiox.pedido.etapa_label }}</span></span>
          </div>
          <div v-if="raiox.troca" class="rounded border border-amber-300 bg-amber-50 px-2 py-1.5 dark:border-amber-800 dark:bg-amber-950/30">
            <div class="font-bold text-amber-800 dark:text-amber-300">Troca no Mercado Livre</div>
            <template v-if="raiox.troca.outro">
              <div>
                {{ raiox.troca.papel === 'antigo' ? 'Este é o pedido do produto que voltou. O produto novo está no pedido' : 'Este é o pedido do produto novo. O produto que voltou está no pedido' }}
                <button type="button" class="font-bold underline" @click="abrir(raiox.troca.outro)">{{ raiox.troca.outro.numeroloja || raiox.troca.outro.pedido_bling }}</button>.
                A tela do ML mostra só o pagamento novo.
              </div>
              <div class="font-bold">Venda inteira: {{ fmtMoney(raiox.troca.venda_inteira) }}<span v-if="raiox.troca.falta_liberar" class="font-normal text-muted-foreground"> (conta o previsto do que ainda não liberou)</span></div>
            </template>
            <div v-else>O ML criou um pedido novo para esta troca, mas ele ainda não está no painel.</div>
          </div>
          <!-- 02/12/2026 (M-239): .tabela-padrao, UMA moldura (a de fora); negrito só no total -->
          <div class="overflow-hidden rounded border-[0.75px]">
          <table class="tabela-padrao w-full border-collapse">
            <thead>
              <tr><th class="px-1.5 py-1"></th><th class="px-1.5 py-1">Previsto<br><span class="font-normal">({{ nomeVenda.toLowerCase() }})</span></th><th class="px-1.5 py-1">Real<br><span class="font-normal">({{ raiox.comparativo.real_rotulo }})</span></th><th class="px-1.5 py-1">Dif.</th></tr>
            </thead>
            <tbody class="tabular-nums">
              <tr v-for="l in raiox.comparativo.linhas" :key="l.chave" :class="[l.estilo === 'bold' && 'font-bold', l.estilo === 'muted' && 'text-muted-foreground', raiox.comparativo.comparar && l.dif != null && Math.abs(l.dif) > 0.05 && 'bg-red-50 dark:bg-red-950/20']">
                <td class="px-1.5 py-1">{{ l.rotulo }}</td>
                <td class="px-1.5 py-1" :class="l.previsto == null && 'text-muted-foreground'">{{ fmtMoney(l.previsto) }}</td>
                <td class="px-1.5 py-1" :class="l.real == null && 'text-muted-foreground'">{{ fmtMoney(l.real) }}</td>
                <td class="whitespace-nowrap px-1.5 py-1" :class="[l.dif == null && 'text-muted-foreground', raiox.comparativo.comparar && l.dif != null && (Math.abs(l.dif) > 0.05 ? 'font-bold text-red-600' : 'text-emerald-700')]">
                  <template v-if="l.dif == null || !raiox.comparativo.comparar">—</template>
                  <template v-else>{{ fmtMoney(l.dif) }} {{ Math.abs(l.dif) > 0.05 ? '✖' : '✔' }}</template>
                </td>
              </tr>
            </tbody>
          </table>
          </div>
          <div class="pt-0.5 text-[10px] text-muted-foreground">
            <span v-if="raiox.comparativo.nota">{{ raiox.comparativo.nota }}</span>
            <span v-else-if="raiox.comparativo.rodape">{{ raiox.comparativo.rodape }}</span>
          </div>
          <template v-if="raiox.frete_pago?.length || raiox.pedido.situacao === 'falta_frete'">
            <div class="pt-1 font-bold text-[#1f3a5f] dark:text-slate-200">Frete pago fora da Amazon · Melhor Envio</div>
            <div class="rounded border border-indigo-200 bg-indigo-50/60 px-2 py-1.5 text-[11px] dark:border-indigo-900 dark:bg-indigo-950/30">
              <template v-if="raiox.frete_pago?.length">
                <div v-for="f in raiox.frete_pago" :key="f.rastreio || f.servico || ''" class="grid grid-cols-[1fr_auto] gap-x-3 tabular-nums">
                  <span>Etiqueta {{ f.servico || '—' }}<span v-if="f.rastreio" class="text-muted-foreground"> · {{ f.rastreio }}</span><span v-if="f.cancelado_em" class="text-red-600"> · cancelada</span></span><span>{{ fmtMoney(f.preco) }}</span>
                  <template v-if="(f.desconto || 0) > 0"><span class="text-muted-foreground">− desconto</span><span>{{ fmtMoney(f.desconto) }}</span></template>
                  <template v-if="(f.conferencia || 0) > 0"><span class="text-muted-foreground">+ conferência de peso (cobrado a mais)</span><span>{{ fmtMoney(f.conferencia) }}</span></template>
                </div>
                <div class="mt-1 grid grid-cols-[1fr_auto] gap-x-3 border-t border-indigo-200 pt-1 font-bold tabular-nums"><span>= Frete pago</span><span>{{ fmtMoney(raiox.pedido.venda_frete_pago) }}</span></div>
                <div class="text-[10px] text-muted-foreground">não entra no Líquido (a Amazon não desconta): entra no Sobrou</div>
              </template>
              <div v-else class="text-amber-700">o Melhor Envio ainda não trouxe o envio deste pedido — por isso ele não está "bateu"</div>
            </div>
          </template>
          <!-- 19/11 (tarefa 14): a parte deste pedido nas despesas rateadas (molde do Melhor Envio) -->
          <template v-if="rateiosDoPedido.length || raiox.pedido.rateio">
            <div class="pt-1 font-bold text-[#1f3a5f] dark:text-slate-200">Rateios recebidos</div>
            <div class="space-y-1.5 rounded border border-indigo-200 bg-indigo-50/60 px-2 py-1.5 text-[11px] dark:border-indigo-900 dark:bg-indigo-950/30" data-rateios-recebidos>
              <div v-for="r in rateiosDoPedido" :key="r.rateio_id" class="space-y-0.5 border-b border-indigo-200 pb-1.5 last:border-b-0 last:pb-0 dark:border-indigo-900" data-rateio-recebido :data-rateio="r.rateio_id">
                <div class="grid grid-cols-[1fr_auto] gap-x-3 tabular-nums"><span class="font-semibold">{{ r.descricao || 'Despesa rateada entre pedidos' }}</span><span class="font-bold text-red-600">− {{ fmtMoney(r.valor) }}</span></div>
                <div class="text-[10px] text-muted-foreground">
                  <template v-if="r.valor_total != null">{{ fmtMoney(r.valor_total) }}<template v-if="r.n_pedidos"> entre {{ r.n_pedidos }} pedido{{ r.n_pedidos === 1 ? '' : 's' }}</template> · </template><template v-if="r.criterio">{{ rotuloCriterio(r.criterio).toLowerCase() }} · </template>rateado por {{ r.criado_por || '—' }} em {{ fmtDiaHora(r.criado_em) }}<template v-if="r.origens?.length"> · {{ resumoOrigens(r.origens) }}</template>
                </div>
                <div v-if="avisoDoRateio(r)" class="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200" data-aviso-rateio-cancelado>
                  <template v-if="r.este_cancelado">Este pedido</template><template v-else-if="cancelados(r).length">{{ cancelados(r).length === 1 ? 'O pedido' : 'Os pedidos' }} {{ cancelados(r).join(', ') }}</template><template v-else>Um pedido deste rateio</template> deixou de ser venda depois do rateio (cancelado, devolvido, estornado ou saiu da conta): a parte continua nele. Para dividir de novo entre os pedidos que valem, use <b>Refazer</b>.
                </div>
                <div v-if="canEdit && desfazerRateio?.id !== r.rateio_id" class="flex flex-wrap gap-1.5 pt-0.5">
                  <button type="button" class="rounded border bg-card px-2 py-0.5 font-semibold hover:bg-muted" :disabled="salvando" data-desfazer-rateio @click="pedirDesfazerRateio(r, false)">Desfazer</button>
                  <button type="button" class="rounded border bg-card px-2 py-0.5 font-semibold hover:bg-muted" :disabled="salvando" data-refazer-rateio @click="pedirDesfazerRateio(r, true)">Refazer</button>
                </div>
                <div v-if="desfazerRateio && desfazerRateio.id === r.rateio_id" class="space-y-1.5 rounded border border-amber-300 bg-amber-50 px-2 py-1.5 dark:bg-amber-950/20" data-caixa-desfazer-rateio>
                  <div class="font-semibold">{{ desfazerRateio.refazer ? 'Refazer: o rateio é desfeito e o diálogo abre com as mesmas linhas, para escolher os pedidos de novo.' : 'Desfazer o rateio? As linhas voltam como estavam e o Sobrou dos pedidos é refeito.' }}</div>
                  <input v-model="desfazerRateio.motivo" placeholder="motivo (obrigatório, ex.: pedido cancelado depois)" class="w-full rounded border bg-background px-2 py-1 text-[11px]" data-motivo-desfazer @keyup.enter="confirmarDesfazerRateio()" />
                  <div v-if="desfazerRateio.erro" class="text-red-700 dark:text-red-300" role="alert" data-erro-desfazer>{{ desfazerRateio.erro }}</div>
                  <div class="flex flex-wrap gap-1.5">
                    <button type="button" class="rounded bg-primary px-2 py-1 font-semibold text-primary-foreground disabled:opacity-50" :disabled="desfazerRateio.enviando" data-confirmar-desfazer @click="confirmarDesfazerRateio()">{{ desfazerRateio.refazer ? 'Desfazer e refazer' : 'Desfazer rateio' }}</button>
                    <button type="button" class="px-2 py-1 text-muted-foreground hover:underline" :disabled="desfazerRateio.enviando" @click="desfazerRateio = null">cancelar</button>
                  </div>
                </div>
              </div>
              <div v-if="!rateiosDoPedido.length" class="tabular-nums">{{ fmtMoney(raiox.pedido.rateio) }} de despesa rateada para este pedido</div>
              <div class="text-[10px] text-muted-foreground">não entra no Recebido nem na situação: sai só do Sobrou e da margem (marca RAT na lista)</div>
            </div>
          </template>
          <!-- 02/12/2026 (M-239): nome da tabela (.nome-tabela) e .tabela-padrao, UMA moldura (a de fora) -->
          <div class="nome-tabela pt-1">Movimentos deste pedido</div>
          <div class="max-h-56 overflow-auto rounded border-[0.75px]">
            <table class="tabela-padrao w-full border-collapse">
              <thead><tr><th class="px-1.5 py-1">Data</th><th class="px-1.5 py-1">Origem</th><th class="px-1.5 py-1">O que foi</th><th class="px-1.5 py-1">Valor</th><th class="px-1 py-1"></th></tr></thead>
              <tbody class="tabular-nums">
                <tr v-if="!raiox.movimentos.length"><td colspan="5" class="px-1.5 py-2 text-center text-muted-foreground">nenhum movimento ainda</td></tr>
                <tr v-if="reservasEscondidas || reservasRetidas" class="border-b bg-muted/30">
                  <td colspan="5" class="px-1.5 py-1 text-muted-foreground">
                    <template v-if="reservasEscondidas">{{ reservasEscondidas }} linha(s) de reserva {{ mostrarReservas ? 'à mostra' : 'escondida(s)' }} (par fechado: foi e voltou, soma zero)
                    <button type="button" class="ml-1 underline" @click="mostrarReservas = !mostrarReservas">{{ mostrarReservas ? 'esconder' : 'mostrar' }}</button></template>
                    <b v-if="reservasRetidas" class="text-red-700 dark:text-red-400"><template v-if="reservasEscondidas"> · </template>{{ reservasRetidas }} reserva(s) retida(s): dinheiro deste pedido que saiu e ainda não voltou</b>
                    <span v-if="pagamentosDoPedido > 1" class="ml-2">· {{ pagamentosDoPedido }} pagamentos nesta venda</span>
                  </td>
                </tr>
                <template v-for="m in movimentosVisiveis" :key="m.id">
                  <tr :class="m.reserva_aberta === true ? 'font-semibold text-red-700 dark:text-red-400' : m.tipo.startsWith('reserva_') && 'text-muted-foreground'">
                    <td class="whitespace-nowrap px-1.5 py-1 text-center">{{ fmtDiaHora(m.data) }}</td>
                    <td class="whitespace-nowrap px-1.5 py-1">{{ m.origem === 'ml_fatura' ? 'fatura' : m.origem === 'shopee_carteira' ? 'carteira' : 'extrato' }}<span v-if="pagamentosDoPedido > 1 && m.pagamento_id" class="ml-1 text-[10px] text-muted-foreground" :title="'pagamento ' + m.pagamento_id">pag. …{{ String(m.pagamento_id).slice(-4) }}</span></td>
                    <td class="px-1.5 py-1">{{ tipoMov(m.tipo) }}<span v-if="m.descontado_da_venda === false && !(m.tipo === 'fatura_frete' && ((raiox.versoes.extrato.frete as number) || 0) > 0)" class="ml-1 text-muted-foreground">(cobrada à parte)</span></td>
                    <td class="whitespace-nowrap px-1.5 py-1" :class="(m.credito || 0) > 0 ? 'text-emerald-700' : 'text-red-600'">{{ (m.credito || 0) > 0 ? '+ ' + fmtMoney(m.credito) : '− ' + fmtMoney(m.debito) }}</td>
                    <td class="px-1 py-1">
                      <button type="button" class="rounded border px-1 text-[10px] text-muted-foreground hover:bg-muted" :title="m.origem === 'ml_fatura' ? 'o detalhe original da fatura do ML' : 'a linha original como veio da plataforma'" @click="originalAberto = originalAberto === m.id ? null : m.id">{{ originalAberto === m.id ? 'fechar' : 'original' }}</button>
                    </td>
                  </tr>
                  <tr v-if="originalAberto === m.id" class="border-b bg-muted/40">
                    <td colspan="5" class="px-2 py-1.5">
                      <div class="mb-1 text-[10px] font-semibold uppercase text-muted-foreground">{{ m.origem === 'ml_fatura' ? 'Detalhe original da fatura (Mercado Livre)' : m.origem === 'shopee_carteira' ? 'Lançamento original da carteira (Shopee)' : m.origem === 'tiktok_extrato' ? 'Transação original do extrato diário (TikTok)' : m.origem === 'amazon_transacoes' ? 'Transação original (Amazon, Pagamentos › Transações)' : m.origem === 'temu_extrato' ? 'Linha original (Temu, Finanças › Pagamentos › Extratos)' : 'Linha original do relatório de liberações (Mercado Pago)' }}</div>
                      <div class="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[11px]">
                        <template v-for="(v, k) in m.original || {}" :key="String(k)">
                          <span class="font-mono text-muted-foreground">{{ k }}</span><span class="break-all">{{ typeof v === 'object' ? JSON.stringify(v) : String(v) }}</span>
                        </template>
                        <span v-if="!m.original || !Object.keys(m.original).length" class="col-span-2 text-muted-foreground">sem linha original guardada</span>
                      </div>
                    </td>
                  </tr>
                </template>
              </tbody>
            </table>
          </div>
          <div class="rounded border px-2 py-1.5" :class="['recebido_a_menos', 'vencido', 'estornado_depois', 'em_disputa'].includes(raiox.pedido.situacao) ? 'border-red-300 bg-red-50 dark:bg-red-950/20' : 'border-emerald-300 bg-emerald-50 dark:bg-emerald-950/20'">
            <b>Previsto {{ fmtMoney(raiox.pedido.venda_liquido) }} · Recebido {{ fmtMoney(raiox.pedido.recebido) }} · Diferença {{ fmtMoney(raiox.pedido.dif_previsto_recebido) }}</b>
            <span v-if="raiox.pedido.motivo"> — {{ raiox.pedido.motivo }}</span><br />
            <b v-if="raiox.pedido.sobrou != null">Sobrou: {{ fmtMoney(raiox.pedido.recebido ?? 0) }} − custo {{ fmtMoney(raiox.pedido.custo) }} − reembolso {{ fmtMoney(raiox.pedido.reembolso) }}<template v-if="raiox.pedido.venda_frete_pago != null"> − frete pago (Melhor Envio) {{ fmtMoney(raiox.pedido.venda_frete_pago) }}</template><template v-if="raiox.pedido.imposto"> − ICMS DIFAL {{ fmtMoney(raiox.pedido.imposto) }}</template><template v-if="raiox.pedido.rateio"> − rateio {{ fmtMoney(raiox.pedido.rateio) }}</template> = {{ fmtMoney(raiox.pedido.sobrou) }} · margem {{ fmtPct(raiox.pedido.margem) }}</b><b v-else class="font-normal text-muted-foreground">Resultado de verdade: só depois que o dinheiro entrar<template v-if="raiox.pedido.rateio"> (o rateio de {{ fmtMoney(raiox.pedido.rateio) }} já está guardado e sai do Sobrou)</template></b>
            <div v-if="raiox.pedido.custo_regra === 'manual'" class="mt-1 text-muted-foreground">custo zerado à mão por {{ raiox.pedido.custo_zerado_por }} em {{ fmtDiaHora(raiox.pedido.custo_zerado_em) }}: {{ raiox.pedido.custo_zerado_motivo }}</div>
            <div v-else-if="raiox.pedido.custo_regra === 'manutencao'" class="mt-1 text-muted-foreground">custo zero: Bling em Manutenção (o produto ainda é nosso)</div>
            <div v-else-if="raiox.pedido.custo_regra === 'devolvido'" class="mt-1 text-muted-foreground">custo zero: o produto voltou novo ao estoque (painel Devoluções)</div>
            <div v-if="raiox.pedido.etapa_por" class="mt-1 text-muted-foreground">etapa {{ raiox.pedido.etapa_label }} por {{ raiox.pedido.etapa_por }} em {{ fmtDiaHora(raiox.pedido.etapa_em) }}<span v-if="raiox.pedido.etapa_motivo">: {{ raiox.pedido.etapa_motivo }}</span></div>
            <div v-if="raiox.pedido.conferido" class="mt-1 text-muted-foreground">
              conferido por {{ raiox.pedido.conferido_por }} em {{ fmtDiaHora(raiox.pedido.conferido_em) }}<span v-if="raiox.pedido.conferido_motivo">: {{ raiox.pedido.conferido_motivo }}</span>
              <template v-if="raiox.pedido.esperando"> · fora do "Onde agir"; volta<template v-if="raiox.pedido.conferido_ate"> em {{ fmtDia(raiox.pedido.conferido_ate + 'T12:00:00') }} ou</template> se mudar algo</template>
              <b v-else-if="['pendencia', 'reaberto'].includes(raiox.pedido.etapa)" class="text-amber-700 dark:text-amber-400"> · voltou pro "Onde agir": mudou algo depois do conferido ou chegou a data</b>
            </div>
          </div>
          <div v-if="canEdit" class="space-y-1.5">
            <textarea v-model="obsDraft" rows="2" placeholder="observação" class="w-full rounded border bg-background px-2 py-1 text-[11px]" />
            <input v-if="!['bateu', 'cancelado'].includes(raiox.pedido.situacao)" v-model="motivoDraft" placeholder="motivo pra finalizar (obrigatório quando tem pendência)" class="w-full rounded border bg-background px-2 py-1 text-[11px]" />
            <div class="flex flex-wrap gap-1.5">
              <button type="button" class="rounded border px-2 py-1 font-semibold hover:bg-muted" :disabled="salvando" @click="marcar({ observacao: obsDraft })">Salvar observação</button>
              <button v-if="!raiox.pedido.conferido" type="button" class="rounded border px-2 py-1 font-semibold hover:bg-muted" :disabled="salvando" @click="abrirConferir()">Marcar conferido</button>
              <template v-else>
                <!-- voltou pro Onde agir: confere de novo sem desmarcar (nova foto e nova data) -->
                <button v-if="!raiox.pedido.esperando && ['pendencia', 'reaberto'].includes(raiox.pedido.etapa)" type="button" class="rounded border px-2 py-1 font-semibold hover:bg-muted" :disabled="salvando" @click="abrirConferir()">Conferir de novo</button>
                <button type="button" class="rounded border px-2 py-1 font-semibold hover:bg-muted" :disabled="salvando" @click="marcar({ conferido: false })">Desmarcar conferido</button>
              </template>
              <button v-if="raiox.pedido.etapa !== 'finalizado'" type="button" class="rounded bg-primary px-2 py-1 font-semibold text-primary-foreground" :disabled="salvando" @click="finalizar()">Finalizar</button>
              <button v-else type="button" class="rounded border px-2 py-1 font-semibold hover:bg-muted" :disabled="salvando" @click="marcar({ etapa: 'reaberto', etapa_motivo: motivoDraft || 'reaberto à mão' })">Reabrir</button>
              <button v-if="raiox.pedido.custo_regra === 'manual'" type="button" class="rounded border px-2 py-1 font-semibold hover:bg-muted" :disabled="salvando" @click="marcar({ zerar_custo: false })">Desfazer custo zerado</button>
            </div>
            <div v-if="conferindo && !raiox.pedido.esperando" class="space-y-1.5 rounded border border-sky-300 bg-sky-50 px-2 py-1.5 dark:bg-sky-950/20">
              <div class="font-semibold">Conferido: sai do "Onde agir" e volta sozinho se mudar algo (dinheiro, situação, etapa ou custo) ou na data abaixo</div>
              <input v-model="conferidoMotivoDraft" maxlength="300" placeholder="o que está esperando? (ex.: celular voltando, a Shopee ainda vai liquidar)" class="w-full rounded border bg-background px-2 py-1 text-[11px]" />
              <label class="flex items-center gap-1.5 text-[11px]">olhar de novo em <input v-model="conferidoAteDraft" type="date" :min="amanhaISO()" class="rounded border bg-background px-1.5 py-0.5 text-[11px]" /></label>
              <div class="flex flex-wrap gap-1.5">
                <button type="button" class="rounded bg-primary px-2 py-1 font-semibold text-primary-foreground" :disabled="salvando" @click="confirmarConferido()">Confirmar conferido</button>
                <button type="button" class="px-2 py-1 text-muted-foreground hover:underline" :disabled="salvando" @click="conferindo = false">cancelar</button>
              </div>
            </div>
            <div v-if="perguntaCusto && raiox.pedido.etapa !== 'finalizado'" ref="caixaCusto" class="space-y-1.5 rounded border border-amber-300 bg-amber-50 px-2 py-1.5 dark:bg-amber-950/20">
              <div class="font-semibold">Custo do produto: {{ fmtMoney(raiox.pedido.custo) }} — manter ou zerar?</div>
              <input v-model="custoMotivoDraft" placeholder="motivo pra zerar (ex.: voltou pro estoque)" class="w-full rounded border bg-background px-2 py-1 text-[11px]" />
              <div class="flex flex-wrap gap-1.5">
                <button type="button" class="rounded bg-primary px-2 py-1 font-semibold text-primary-foreground" :disabled="salvando" @click="finalizarComCusto(false)">Manter custo e finalizar</button>
                <button type="button" class="rounded border px-2 py-1 font-semibold hover:bg-muted" :disabled="salvando" @click="finalizarComCusto(true)">Zerar custo e finalizar</button>
                <button type="button" class="px-2 py-1 text-muted-foreground hover:underline" :disabled="salvando" @click="perguntaCusto = false">cancelar</button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
    </template>

    <div v-if="upload.aberto" class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" @click.self="upload.aberto = false">
      <div class="w-full max-w-lg rounded-md border bg-card shadow-lg">
        <div class="flex items-center justify-between rounded-t-md bg-[#1f3a5f] px-3 py-2 text-xs font-semibold text-white">
          <span>Enviar transações da Amazon (arquivo)</span>
          <button type="button" class="text-white/80 hover:text-white" @click="upload.aberto = false">fechar</button>
        </div>
        <div class="space-y-3 p-3 text-xs">
          <div class="rounded border bg-muted/40 px-2.5 py-2 text-[11px] text-muted-foreground">
            No Seller Central da conta: <b>Pagamentos › Visualizar transações</b> › Grupo de Pagamento <b>Todos os tipos de conta</b> › período (até 600 transações por arquivo; se passar, divide por mês) › <b>Atualizar</b> › <b>Fazer download</b>. Pode enviar o mesmo período de novo: linha repetida não duplica e "Diferido" que virou "Liberado" é atualizado. O arquivo não traz os repasses pro banco.
          </div>
          <div class="grid gap-2 sm:grid-cols-2">
            <label class="space-y-1"><span class="text-[11px] font-semibold">Conta</span>
              <select v-model="upload.loja" class="w-full rounded border bg-background px-2 py-1.5"><option v-for="l in lojasUpload" :key="l.conta" :value="l.conta">{{ l.nome || l.conta }}</option></select>
            </label>
            <label class="space-y-1"><span class="text-[11px] font-semibold">Arquivo CSV</span>
              <input type="file" accept=".csv,text/csv" class="w-full rounded border bg-background px-2 py-1 text-[11px]" @change="escolherArquivo" />
            </label>
          </div>
          <div v-if="upload.msg" class="rounded px-2.5 py-1.5" :class="upload.erro ? 'bg-red-50 text-red-700' : 'bg-emerald-50 text-emerald-700'">{{ upload.msg }}</div>
          <div v-if="upload.resultado && !upload.erro" class="text-[11px] text-muted-foreground">
            {{ upload.resultado.linhas }} linhas no arquivo · {{ upload.resultado.de }} a {{ upload.resultado.ate }} · <span v-for="(n, t) in upload.resultado.por_tipo" :key="t" class="mr-2">{{ t }}: {{ n }}</span>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <button type="button" class="rounded-md bg-primary px-2.5 py-1.5 font-semibold text-primary-foreground disabled:opacity-50" :disabled="upload.ocupado || !upload.arquivo || !upload.loja" @click="enviarUpload()">Enviar</button>
            <Loader2 v-if="upload.ocupado" class="size-3.5 animate-spin text-muted-foreground" />
          </div>
          <div class="rounded border px-2.5 py-2">
            <div class="text-[11px] font-semibold">Script no Mac (baixa e envia sozinho)</div>
            <div class="text-[11px] text-muted-foreground">O "KFA Conciliação.command" abre o perfil da Amazon no AdsPower, baixa o CSV dos últimos dias e envia aqui. Ele se identifica por uma chave: gere, copie e cole no arquivo <span class="font-mono">~/.davinci/kfa.env</span> do Mac (linha <span class="font-mono">DAVINCI_UPLOAD_CHAVE=…</span>). A chave aparece uma vez só.</div>
            <div class="mt-1 flex flex-wrap items-center gap-2">
              <span v-if="chaveScript.tem_chave && !chaveScript.nova" class="text-[11px] text-muted-foreground">chave gerada em {{ chaveScript.gerada_em ? new Date(chaveScript.gerada_em).toLocaleString('pt-BR') : '—' }} por {{ chaveScript.por || '—' }}</span>
              <button type="button" class="rounded-md border px-2.5 py-1 font-semibold hover:bg-muted disabled:opacity-50" :disabled="chaveScript.ocupado" @click="gerarChaveScript()">{{ chaveScript.tem_chave ? 'Gerar chave nova' : 'Gerar chave pro script' }}</button>
              <span v-if="chaveScript.msg" class="text-[11px] text-red-700">{{ chaveScript.msg }}</span>
            </div>
            <div v-if="chaveScript.nova" class="mt-1 rounded bg-emerald-50 px-2 py-1.5 font-mono text-[11px] text-emerald-900 break-all">DAVINCI_UPLOAD_CHAVE={{ chaveScript.nova }}</div>
          </div>
        </div>
      </div>
    </div>
    <div v-if="tokenMe.aberto" class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" @click.self="tokenMe.aberto = false">
      <div class="w-full max-w-lg rounded-md border bg-card shadow-lg">
        <div class="flex items-center justify-between rounded-t-md bg-[#1f3a5f] px-3 py-2 text-xs font-semibold text-white">
          <span>Token do Melhor Envio</span>
          <button type="button" class="text-white/80 hover:text-white" @click="tokenMe.aberto = false">fechar</button>
        </div>
        <div class="space-y-3 p-3 text-xs">
          <div class="rounded border bg-muted/40 px-2.5 py-2">
            <template v-if="tokenMe.status">
              <div v-if="tokenMe.status.origem === 'painel'">Token guardado no painel · conta <b>{{ tokenMe.status.conta || '—' }}</b> · colado em {{ tokenMe.status.atualizado_em ? new Date(tokenMe.status.atualizado_em).toLocaleString('pt-BR') : '—' }} por {{ tokenMe.status.atualizado_por || '—' }}</div>
              <div v-else class="text-amber-700">{{ tokenMe.status.aviso }}</div>
            </template>
            <div v-else class="text-muted-foreground">lendo…</div>
          </div>
          <div class="space-y-1">
            <div class="text-[11px] text-muted-foreground">Cole o token gerado em Melhor Envio › Configurações › Tokens (só leitura: envios, compras, rastreio, transações, cotação). Ele é conferido no Melhor Envio e guardado criptografado; não aparece de novo nesta tela.</div>
            <input v-model="tokenMe.draft" type="password" autocomplete="off" spellcheck="false" placeholder="cole o token aqui (começa com eyJ)" class="w-full rounded border bg-background px-2 py-1.5 font-mono text-[11px]" />
          </div>
          <div v-if="tokenMe.msg" class="rounded px-2.5 py-1.5" :class="tokenMe.erro ? 'bg-red-50 text-red-700' : 'bg-emerald-50 text-emerald-700'">{{ tokenMe.msg }}</div>
          <div class="flex flex-wrap items-center gap-2">
            <button type="button" class="rounded-md bg-primary px-2.5 py-1.5 font-semibold text-primary-foreground disabled:opacity-50" :disabled="tokenMe.ocupado || !tokenMe.draft.trim()" @click="salvarTokenMe()">Salvar token</button>
            <button type="button" class="rounded-md border px-2.5 py-1.5 font-semibold hover:bg-muted disabled:opacity-50" :disabled="tokenMe.ocupado || !tokenMe.status?.tem_token" @click="testarTokenMe()">Testar</button>
            <button v-if="tokenMe.status?.origem === 'painel'" type="button" class="rounded-md border px-2.5 py-1.5 font-semibold text-red-700 hover:bg-red-50 disabled:opacity-50" :disabled="tokenMe.ocupado" @click="removerTokenMe()">Remover</button>
            <Loader2 v-if="tokenMe.ocupado" class="size-3.5 animate-spin text-muted-foreground" />
          </div>
        </div>
      </div>
    </div>
    <!-- 19/11 (tarefa 14): o Refazer do Raio-X abre o diálogo com as linhas do rateio desfeito -->
    <ConciliacaoRateio
      v-if="rateioDialogo.aberto"
      v-model:aberto="rateioDialogo.aberto"
      :loja="rateioDialogo.loja"
      :integration-id="rateioDialogo.integrationId"
      :linhas="rateioDialogo.linhas"
      :de="rateioDialogo.de"
      :ate="rateioDialogo.ate"
      :inicio="rateioDialogo.inicio"
      :criterio="rateioDialogo.criterio"
      :descricao="rateioDialogo.descricao"
      :pedidos-de-antes="rateioDialogo.pedidosDeAntes"
      :can-edit="canEdit"
      @rateado="aposRateio()"
      @recarregar="aposRateio()"
    />
  </div>
</template>
