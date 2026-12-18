<script setup lang="ts">
// Logística › Flex: o que fica do Flex do robô (M-1114, 18/12/2026).
//
// Até 18/12/2026 isto morava na sub-aba "Anúncios Flex" (components/LogisticaFlexAnuncios.vue), com a lista dos
// anúncios, o Aprovar e o Ligar/Desligar selecionados. Pedido do dono: o Flex só desliga no botão Flex de
// Estoque › Anúncios ("o sistema só desliga o flex se dentro desse botão for desligado"); a sub-aba, o Aprovar e o
// Desligar por anúncio saíram. Ficam aqui, embaixo da lista de Pedidos Flex (e do quadro dos Pedidos Flex sem peça):
//   • o "Sincronizar Flex" (pede uma conferência agora);
//   • o andamento da emergência (o job roda no servidor; a emergência desliga todas as tags — M-1114);
//   • as Contas (prontas e o que falta em cada uma) e o Local de saída;
//   • "Como o sistema decide": as Chaves do Flex e as Regras.
// Nada aqui chama o ML/Shopee direto: tudo passa pelo motor no servidor, que respeita o modo.
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { RefreshCw, ChevronDown } from 'lucide-vue-next'

const props = defineProps<{ canEdit: boolean }>()
const emit = defineEmits<{
  // Algo mudou (chaves, local, emergência): a página relê os avisos e o local de saída.
  (e: 'mudou'): void
}>()

const { api } = useApi()
const toasts = useToasts()

type FlexConta = {
  id: string
  nome: string | null
  plataforma: string | null
  existe: boolean
  // Shopee: o shop_id da loja (o link do anúncio: shopee.com.br/product/<loja>/<anúncio>).
  loja_id?: string | null
  // O Flex DA CONTA (o motor confere de hora em hora): true = pode ter Flex;
  // false = não pode (motivo em flex_motivo); null = ainda não conferida.
  flex_ativo: boolean | null
  flex_status: string | null
  flex_motivo: string | null
  // De onde o motoboy do Flex sai (ML, lido da assinatura): o sistema só mexe
  // na conta com a saída em São Bernardo (Eduardo, 08/10/2026). ok: true =
  // São Bernardo; false = outra cidade ou ainda não lida; null = sem trava.
  flex_origem_cep: string | null
  flex_origem_cidade: string | null
  flex_origem_ok: boolean | null
  // M-373: a tag em uso da conta e a cidade dela (só com a tag por conta valendo).
  tag?: string
  cidade?: string
  flex_lido_em: string | null
  flex_erro: string | null
  // Descoberta (ML): todos os anúncios da conta, e os que o DaVinci não conhecia.
  descoberta_em: string | null
  descoberta_ok: boolean | null
  descoberta_total: number | null
  descoberta_novos: number | null
  descoberta_erro: string | null
}
type FlexConfig = {
  modo: 'desligado' | 'observar' | 'piloto' | 'ativo' | string
  pode_escrever: boolean
  contas: FlexConta[]
  n_liga: number
  n_desliga: number
  kits: boolean
  // 13/11/2026: o sistema aprova sozinho LIGAR o anúncio que passou em tudo.
  aprovar_sozinho?: boolean
  // M-1110 (revisão de 18/12/2026): a chave FLEX_PELO_ESTOQUE — ligada, o Flex vai pelo Estoque do DaVinci (sem
  // Bling nem aprovação), com a varredura de 1 hora e o teto de ligar por conta (M-1111); os textos seguem a chave.
  flex_pelo_estoque?: boolean
  teto_ligar_por_conta?: number
  max_anuncios_por_familia: number
  teto_escritas_por_rodada: number
  shopee_canais: string[]
  shopee_escrita: boolean
  intervalo_min: number
  pedido_no_sp: boolean
  // De onde o motoboy do Flex sai (cidade como o ML mostra + lote do estoque
  // de lá) — editável por admin; o robô só mexe na conta que sai dessa cidade.
  local: { cidade: string; lote: string; atualizado_em: string | null; atualizado_por: string | null } | null
  cidade?: string
  lote?: string
  pode_alterar_local: boolean
  cidades_vistas: string[]
  lotes: string[]
  // 11/11/2026: modo, escrita da Shopee e pedido no .sp trocados na tela
  // ("tela") ou ainda do .env do servidor ("servidor").
  ajustes?: {
    modo_origem: string
    shopee_escrita_origem: string
    pedido_no_sp_origem: string
    kits_origem?: string
    contas_origem?: string
    aprovar_sozinho_origem?: string
    atualizado_em: string | null
    atualizado_por: string | null
  } | null
  pode_ajustar?: boolean
  // 12/11/2026: as contas ML/Shopee ativas para marcar nas Chaves do Flex (só
  // para quem pode trocar). `no_flex`: está na lista em que o robô mexe.
  contas_opcoes?: FlexContaOpcao[]
}
type FlexContaOpcao = { id: string; nome: string; plataforma: 'ml' | 'shopee' | string; no_flex: boolean }

const config = ref<FlexConfig | null>(null)
const erro = ref<string | null>(null)
const loading = ref(false)

async function carregarConfig() {
  loading.value = true
  try {
    config.value = await api<FlexConfig>('/api/flex/config')
    erro.value = null
  } catch (e: any) {
    erro.value = e?.data?.detail?.code || e?.message || 'erro'
  } finally {
    loading.value = false
  }
}

const sincronizando = ref(false)
const recargas: ReturnType<typeof setTimeout>[] = []
onMounted(() => {
  carregarConfig()
  retomarEmergencia()
})
onBeforeUnmount(() => {
  if (emergenciaTimer) clearTimeout(emergenciaTimer)
  if (destaqueTimer) clearTimeout(destaqueTimer)
  recargas.forEach((t) => clearTimeout(t))
})

// ---- Textos ----
// (12/11/2026: a frase do modo saiu da barra de cima — o modo e as regras
// ficam em "Como o sistema decide", à direita.)
// Local de saída do Flex (cidade + lote). Até a configuração chegar, o de
// fábrica — os textos nunca ficam sem cidade.
const saidaCidade = computed(() => config.value?.local?.cidade || 'São Bernardo do Campo')
const saidaLote = computed(() => config.value?.local?.lote || 'sp')
// M-373: com a tag por conta valendo, o servidor manda as cidades e as tags das contas para os
// textos (e a de cada conta); senão, são as do local de saída.
const localCidade = computed(() => config.value?.cidade || saidaCidade.value)
const localLote = computed(() => config.value?.lote || saidaLote.value)
function daConta(id: string): { cidade: string; lote: string } {
  const c = config.value?.contas.find((x) => x.id === id && x.tag)
  return { cidade: c?.cidade || saidaCidade.value, lote: c?.tag || saidaLote.value }
}
const cidadesDe = (contas: { id: string }[]) => [...new Set(contas.map((c) => daConta(c.id).cidade))].join(' e ')
const modoDesligado = computed(() => !config.value || config.value.modo === 'desligado')
// "13400123,13421000" → "13400-123, 13421-000"
function cepTexto(ceps: string | null): string {
  return (ceps || '')
    .split(',')
    .filter(Boolean)
    .map((c) => (c.length === 8 ? `${c.slice(0, 5)}-${c.slice(5)}` : c))
    .join(', ')
}
function flexDaConta(c: FlexConta): { texto: string; cls: string; title: string } {
  const loja = c.plataforma === 'shopee'
  if (c.flex_ativo === true && c.flex_origem_ok === false)
    return {
      texto: c.flex_origem_cidade
        ? `Flex ativo, mas a saída é em ${c.flex_origem_cidade || '?'}${c.flex_origem_cep ? ` (CEP ${cepTexto(c.flex_origem_cep)})` : ''} — fora de ${daConta(c.id).cidade}`
        : 'Flex ativo, mas ainda não deu para ler de onde ele sai',
      cls: 'text-rose-700 dark:text-rose-400 font-medium',
      title:
        (c.flex_origem_cidade
          ? `O motoboy do Flex sai de ${daConta(c.id).cidade}: troque o endereço do Flex desta conta no painel do Mercado Livre (ou o local de saída, acima).`
          : 'O sistema lê de novo na próxima rodada.') +
        ` Até lá o sistema não mexe nos anúncios dela. Conferido ${fmtDesde(c.flex_lido_em)}.`,
    }
  if (c.flex_ativo === true)
    return {
      texto: loja
        ? 'Entrega Direta ligada na conta'
        : c.flex_origem_ok === true
          ? `Flex ativo na conta · saída em ${c.flex_origem_cidade || daConta(c.id).cidade}`
          : 'Flex ativo na conta',
      cls: 'text-emerald-700 dark:text-emerald-400',
      title: `Conferido ${fmtDesde(c.flex_lido_em)}.`,
    }
  if (c.flex_ativo === false)
    return {
      texto: loja ? 'Entrega Direta desligada na conta' : `sem Flex no ML (${c.flex_status || '?'})`,
      cls: 'text-rose-700 dark:text-rose-400 font-medium',
      title:
        (c.flex_motivo || '') +
        (loja ? ' Ligue no Seller Center primeiro.' : ' Enquanto isso o sistema não mexe nos anúncios dela.'),
    }
  return {
    texto: c.flex_erro ? 'Flex da conta não conferido (erro)' : 'Flex da conta ainda não conferido',
    cls: 'text-amber-700 dark:text-amber-400',
    title: c.flex_erro || 'O sistema confere na próxima rodada. Até lá não mexe nos anúncios dela.',
  }
}
function descobertaTexto(c: FlexConta): string {
  if (!c.descoberta_em || c.descoberta_total === null) return ''
  const novos = c.descoberta_novos ? `, ${c.descoberta_novos} fora do DaVinci (o sistema desliga)` : ''
  return `${c.descoberta_total} anúncio(s) na conta${novos} — lidos ${fmtDesde(c.descoberta_em)}${c.descoberta_ok === false ? ' (leitura incompleta)' : ''}`
}
// ---- Quadro do topo: as contas agrupadas pelo que falta para ficarem prontas ----
// (Eduardo, 08/10/2026: "arrume esse flex automático e deixe ele mais
// organizado"). Cada conta aparece UMA vez, no grupo da situação dela; o
// grupo diz o que fazer. Os nomes abrem com um clique.
type GrupoConta = {
  chave: string
  titulo: string
  acao: string
  cor: string // a bolinha do grupo
  contas: { id: string; nome: string; detalhe: string; title: string }[]
}
const STATUS_SEM_FLEX: Record<string, string> = {
  out: 'saiu do Flex',
  pending: 'aguardando o ML',
  sem_assinatura: 'nunca teve Flex',
  http_404: 'nunca teve Flex',
  http_403: 'sem acesso',
}
const gruposContas = computed<GrupoConta[]>(() => {
  const contas = config.value?.contas || []
  const cidade = localCidade.value
  const g: Record<string, GrupoConta> = {
    // 12/11/2026: a loja Shopee com a Entrega Direta ligada também é pronta
    // (antes caía em "Lojas da Shopee" e Prontas mostrava 0 com 8 prontas).
    prontas: {
      chave: 'prontas',
      titulo: 'Prontas',
      acao: `O sistema controla o Flex dos anúncios destas contas: Mercado Livre com a saída do Flex em ${cidade} e contas da Shopee com a Entrega Direta ligada.`,
      cor: 'bg-emerald-500',
      contas: [],
    },
    fora: {
      chave: 'fora',
      titulo: 'Saída do Flex em outra cidade',
      acao: '',
      cor: 'bg-rose-500',
      contas: [],
    },
    lendo: {
      chave: 'lendo',
      titulo: 'Ainda lendo de onde o Flex sai',
      acao: 'O sistema confere de novo na próxima rodada (até 15 min).',
      cor: 'bg-amber-400',
      contas: [],
    },
    sem_flex: {
      chave: 'sem_flex',
      titulo: 'Sem Flex no Mercado Livre',
      acao: 'Se quiser Flex nelas: ative o Envios Flex no painel do Mercado Livre.',
      cor: 'bg-zinc-400',
      contas: [],
    },
    erro: {
      chave: 'erro',
      titulo: 'Não deu para conferir',
      acao: 'Reconecte a conta em Integrações.',
      cor: 'bg-amber-500',
      contas: [],
    },
    shopee: {
      chave: 'shopee',
      titulo: 'Contas da Shopee sem Entrega Direta',
      acao: 'Ligue a Entrega Direta na conta, no Seller Center, e clique em Sincronizar Flex.',
      cor: 'bg-orange-400',
      contas: [],
    },
  }
  for (const c of contas) {
    if (!c.existe) continue
    const nome = c.nome || c.id.slice(0, 8)
    const info = flexDaConta(c)
    const title = [info.title, descobertaTexto(c)].filter(Boolean).join(' · ')
    const item = (detalhe: string) => ({ id: c.id, nome, detalhe, title })
    if (c.plataforma === 'shopee') {
      if (c.flex_ativo === true) g.prontas!.contas.push(item('Shopee · Entrega Direta ligada'))
      else g.shopee!.contas.push(item(c.flex_ativo === false ? 'desligada' : 'não conferida'))
    } else if (c.flex_ativo === null) {
      g.erro!.contas.push(item(c.flex_erro ? 'erro na conferência' : 'ainda não conferida'))
    } else if (c.flex_ativo === false) {
      g.sem_flex!.contas.push(item(STATUS_SEM_FLEX[c.flex_status || ''] || c.flex_status || ''))
    } else if (c.flex_origem_ok === false && c.flex_origem_cidade) {
      g.fora!.contas.push(item(`sai de ${c.flex_origem_cidade}`))
    } else if (c.flex_origem_ok === false) {
      g.lendo!.contas.push(item(''))
    } else {
      g.prontas!.contas.push(item(`Mercado Livre · saída em ${c.flex_origem_cidade || daConta(c.id).cidade}`))
    }
  }
  g.fora!.acao = `Troque o endereço do Flex para ${cidadesDe(g.fora!.contas)} no painel do Mercado Livre e clique em Sincronizar Flex.`
  // Prontas sempre aparece (mesmo com 0: é a meta); os outros, só com conta.
  return Object.values(g).filter((x) => x.chave === 'prontas' || x.contas.length)
})
const contasFantasma = computed(() => (config.value?.contas || []).filter((c) => !c.existe).length)
const gruposAbertos = ref<Set<string>>(new Set())
function alternarGrupo(chave: string) {
  const n = new Set(gruposAbertos.value)
  if (n.has(chave)) n.delete(chave)
  else n.add(chave)
  gruposAbertos.value = n
}
// Revisão de 18/12/2026: com a chave do Flex pelo Estoque (M-1110), não há Bling nem aprovação — os textos das
// Regras e do "Aprovar sozinho" dizem isso (a chave só volta a valer se a do Flex pelo Estoque for desligada).
const pelaChave = computed(() => !!config.value?.flex_pelo_estoque)
// As regras em tópicos (12/11/2026: "escreve melhor, deixa por tópico tipo
// regras, 1 tal tal, 2 tal tal") — o forte em negrito, o resto normal.
const regras = computed<{ forte: string; resto: string; antes?: string }[]>(() => {
  const c = config.value
  if (!c) return []
  const pecas = (n: number) => (n === 1 ? '1 peça' : `${n} peças`)
  const meio = Array.from({ length: Math.max(0, c.n_liga - c.n_desliga) }, (_, i) => c.n_desliga + i)
  const meioTxt = meio.length === 1 ? pecas(meio[0]!) : meio.length === 2 ? `${meio[0]} ou ${meio[1]} peças` : `${meio[0]} a ${meio[meio.length - 1]} peças`
  const out: { forte: string; resto: string; antes?: string }[] = [
    {
      forte: 'Liga',
      resto: ` sozinho com ${pecas(c.n_liga)} ou mais livres em ${localCidade.value} (estoque .${localLote.value}).`,
    },
    {
      forte: 'Desliga sozinho',
      resto: ` quando fica com menos de ${pecas(c.n_desliga)}${c.n_desliga === 1 ? ' (acabou a peça)' : ''}${c.pode_escrever ? '' : ' — no Piloto ou Ativo'}.`,
    },
  ]
  if (meio.length && meio[0]! > 0) out.push({ antes: 'Com ', forte: meioTxt, resto: ': fica como está (não liga nem desliga).' })
  // M-1114 (18/12/2026): desligar antes do saldo acabar é só no botão Flex de Estoque › Anúncios, por tag.
  out.push({
    antes: 'Para desligar antes: no botão ',
    forte: 'Flex de Estoque › Anúncios',
    resto: ', por tag (.sp, .cd) — só administrador. Enquanto a tag estiver desligada, nada volta a ligar nela.',
  })
  out.push({
    antes: 'Só nas ',
    forte: 'contas prontas',
    resto: `: Shopee com a Entrega Direta ligada na conta; Mercado Livre com a saída do Flex em ${localCidade.value}.`,
  })
  out.push(
    c.shopee_escrita
      ? { forte: 'Shopee em promoção', resto: ' não deixa mudar o envio: tire o anúncio da promoção.' }
      : { antes: 'Na ', forte: 'Shopee', resto: ' o sistema só confere: ligar e desligar é à mão no Seller Center.' },
  )
  out.push({
    forte: c.kits ? 'Kits entram' : 'Kits não entram',
    resto:
      (c.kits ? ` só com tudo no .${localLote.value} (vale o kit .${localLote.value} do Bling, com o estoque da peça mais escassa)` : '') +
      (c.max_anuncios_por_familia > 0
        ? `. No máximo ${c.max_anuncios_por_familia} anúncio(s) com Flex por família.`
        : '. Sem limite de anúncios por família.'),
  })
  out.push(
    pelaChave.value
      ? {
          antes: 'Confere sozinho a cada ',
          forte: `${c.intervalo_min} min`,
          resto: ` (ou no Sincronizar Flex)${c.pode_escrever ? `, desligando o que for preciso e ligando até ${c.teto_ligar_por_conta || 500} anúncios por conta de cada vez` : ''}. A cada 1 hora confere de novo os que devem estar ligados e liga de novo o que estiver desligado.`,
        }
      : {
          antes: 'Confere sozinho a cada ',
          forte: `${c.intervalo_min} min`,
          resto: ` (ou no Sincronizar Flex)${c.pode_escrever ? `, desligando o que for preciso e ligando até ${c.teto_escritas_por_rodada} anúncios por vez` : ''}.`,
        },
  )
  return out
})
const aprovarSozinhoDica = computed(() => {
  const c = config.value
  if (!c) return ''
  return pelaChave.value
    ? `Com o Flex pelo Estoque (ligado), o sistema já liga sozinho o Flex do anúncio com ${c.n_liga}+ peças no armazém da conta, pelo Estoque do DaVinci, sem Bling e sem aprovação: esta chave só vale se o Flex pelo Estoque for desligado.`
    : `Com SIM, o sistema liga sozinho o Flex do anúncio que passou em tudo (conta pronta, anúncio ativo, ${c.n_liga}+ peças em ${localCidade.value} conferidas no Bling).`
})
function fmtDesde(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const seg = Math.floor((Date.now() - d.getTime()) / 1000)
  if (seg < 60) return 'agora há pouco'
  if (seg < 3600) return `há ${Math.floor(seg / 60)} min`
  if (seg < 86400) return `há ${Math.floor(seg / 3600)} h`
  const dias = Math.floor(seg / 86400)
  return dias === 1 ? 'há 1 dia' : `há ${dias} dias`
}

const MOTIVO_SERVIDOR: Record<string, string> = {
  'flex_modo=desligado': 'O Flex automático está desligado — não há o que conferir.',
  'nenhuma conta em flex_contas': 'Nenhuma conta está liberada para o Flex automático.',
  'nenhuma conta permitida ativa (ML/Shopee)': 'Nenhuma das contas liberadas está ativa no DaVinci.',
  'já há uma rodada pedida neste minuto': 'Já foi pedida uma conferência neste minuto — aguarde.',
}
function motivoServidor(m: string | null | undefined): string {
  return (m && MOTIVO_SERVIDOR[m]) || m || ''
}
// ---- Local de saída do Flex (cidade + lote) ----
const editandoLocal = ref(false)
const salvandoLocal = ref(false)
const localForm = ref({ cidade: '', lote: 'sp' })
const sugestoesCidades = computed(() => {
  const out: string[] = []
  const chave = (t: string) => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim()
  for (const c of [saidaCidade.value, ...(config.value?.cidades_vistas || []), 'São Bernardo do Campo']) {
    if (c && !out.some((o) => chave(o) === chave(c))) out.push(c)
  }
  return out
})
const ERRO_LOCAL: Record<string, string> = {
  so_admin: 'Só um admin troca o local de saída do Flex.',
  cidade_vazia: 'Informe a cidade de onde o motoboy sai.',
  cidade_longa: 'Nome de cidade comprido demais.',
  cidade_invalida: 'Digite só o nome da cidade, como o Mercado Livre mostra (sem vírgula).',
  lote_invalido: 'Escolha um dos lotes da lista.',
  formulario: 'Confira a cidade e o estoque (lote).',
  local_mudou: 'Outra pessoa trocou o local agora há pouco — a tela foi atualizada, confira e tente de novo.',
}
// "São Bernardo do Campo - SP" ≈ "sao bernardo do campo": a mesma régua do
// servidor (services/flex_local.normalizar_cidade).
function chaveCidade(t: string): string {
  return t
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .trim()
    .replace(/\s*(?:[-/,(]\s*)[a-z]{2}\)?\s*$/, '')
    .replace(/[^0-9a-z]+/g, ' ')
    .trim()
}
// Contas do ML com Flex que já saem desta cidade (pela última leitura).
function contasNaCidade(cidade: string): number {
  const alvo = chaveCidade(cidade)
  return (config.value?.contas || []).filter(
    (c) =>
      c.flex_ativo === true &&
      c.plataforma === 'ml' &&
      !!c.flex_origem_cidade &&
      c.flex_origem_cidade.split(',').every((x) => chaveCidade(x) === alvo),
  ).length
}
function abrirLocal() {
  localForm.value = { cidade: saidaCidade.value, lote: saidaLote.value }
  editandoLocal.value = true
}
async function salvarLocal() {
  const cidade = localForm.value.cidade.trim()
  const lote = localForm.value.lote
  if (!cidade) {
    toasts.error('Local de saída', ERRO_LOCAL.cidade_vazia!)
    return
  }
  if (cidade === saidaCidade.value && lote === saidaLote.value) {
    editandoLocal.value = false
    return
  }
  const naCidade = contasNaCidade(cidade)
  const aviso =
    naCidade === 0
      ? `\n\n⚠️ Nenhuma conta do Mercado Livre sai de "${cidade}" hoje (pela última leitura): ` +
        'o sistema vai parar de mexer em TODAS até o endereço do Flex delas ser essa cidade. ' +
        'Confira se o nome está igual ao do Mercado Livre (use uma das sugestões da lista).'
      : `\n\n${naCidade} conta(s) do Mercado Livre já saem dessa cidade.`
  const ok = confirm(
    `Trocar o local de saída do Flex?\n\nDe: ${saidaCidade.value} (estoque .${saidaLote.value})\n` +
      `Para: ${cidade} (estoque .${lote})\n\n` +
      'O sistema passa a contar as peças desse estoque e só mexe nas contas cuja saída do Flex ' +
      'no Mercado Livre for nessa cidade. Os anúncios das outras contas ficam como estão.' +
      aviso,
  )
  if (!ok) return
  salvandoLocal.value = true
  try {
    const r = await api<{ ligados_fora?: number | null }>('/api/flex/local', {
      method: 'PUT',
      body: { cidade, lote, cidade_antes: saidaCidade.value, lote_antes: saidaLote.value },
    })
    toasts.success('Local de saída trocado', `${cidade} · estoque .${lote}`)
    if (r?.ligados_fora)
      toasts.warning('Anúncios com Flex ligado fora do local', [
        `${r.ligados_fora} anúncio(s) continuam com Flex ligado em contas que não saem de ${cidade}.`,
        'O sistema não mexe mais neles. Se precisar, desligue pelo painel da plataforma.',
      ])
    editandoLocal.value = false
    emit('mudou')
    await carregarConfig()
  } catch (e: any) {
    const d = e?.data?.detail
    // 422 (validação do formulário) vem como lista: mensagem simples.
    const code = Array.isArray(d) ? 'formulario' : typeof d === 'object' && d ? d.code : null
    toasts.error('Local de saída', ERRO_LOCAL[code] || (typeof d === 'object' && d?.detalhe) || e?.message || 'erro')
    if (code === 'local_mudou') {
      editandoLocal.value = false
      await carregarConfig()
    }
  } finally {
    salvandoLocal.value = false
  }
}

// ---- Ações ----
async function sincronizar() {
  if (!props.canEdit || sincronizando.value) return
  sincronizando.value = true
  try {
    const r = await api<{ enfileirado: boolean; modo: string; motivo: string | null }>('/api/flex/sincronizar', {
      method: 'POST',
    })
    if (r.enfileirado) {
      toasts.info(
        'Conferência pedida',
        r.modo === 'observar'
          ? 'O sistema vai conferir os anúncios agora (só observando: nada muda nas plataformas).'
          : 'O sistema vai conferir os anúncios agora e aplicar o que a regra pede.',
      )
      // A rodada roda no servidor (pode levar minutos): relê algumas vezes.
      for (const ms of [15000, 45000, 120000]) recargas.push(setTimeout(() => carregarConfig(), ms))
    } else {
      toasts.warning('Nada foi pedido', motivoServidor(r.motivo))
    }
  } catch (e: any) {
    toasts.error('Não foi possível pedir a conferência', e?.data?.detail?.code || e?.message || 'erro')
  } finally {
    sincronizando.value = false
  }
}

// ---- Emergência (job no servidor, com andamento) ----
// A emergência (POST /api/flex/emergencia, só administrador desde a M-1114, pelo Gerentão: a tela não tem o botão
// desde 12/11/2026) desliga todas as tags e põe o job na fila; o servidor desliga em paralelo e grava o andamento,
// que a tela consulta a cada 2 s (também depois de recarregar a página: a última emergência em andamento continua
// aparecendo aqui).
type FlexEmergencia = {
  id: number | null
  status: 'na_fila' | 'rodando' | 'concluida' | 'falhou' | null
  modo: string
  escreve: boolean
  erro: string | null
  ja_em_andamento: boolean
  resumo: Record<string, any>
}
const emergenciaAtual = ref<FlexEmergencia | null>(null)
let emergenciaTimer: ReturnType<typeof setTimeout> | null = null
const emergenciaAndando = computed(
  () => !!emergenciaAtual.value && ['na_fila', 'rodando'].includes(emergenciaAtual.value.status || ''),
)

function avisoEmergenciaFinal(e: FlexEmergencia) {
  const r = e.resumo || {}
  if (e.status === 'falhou') {
    toasts.error('A emergência parou no meio', [e.erro || 'erro', 'Aperte de novo para continuar.'])
    return
  }
  if (!e.escreve) {
    const naoLidos = Math.max(0, (r.alvos || 0) - (r.ligados_conhecidos || 0))
    toasts.info('Simulação da emergência (nada mudou)', [
      `${r.ligados_conhecidos || 0} anúncio(s) com Flex ligado seriam desligados.`,
      naoLidos ? `${naoLidos} anúncio(s) ainda não conferidos também seriam desligados por segurança.` : '',
      r.contas_sem_flex ? `${r.contas_sem_flex} conta(s) sem Flex na plataforma ficariam de fora.` : '',
      r.botao_flex ? 'As tags ficam desligadas até um administrador ligar de novo em Estoque › Anúncios › Flex.' : '',
    ].filter(Boolean))
    return
  }
  const linhas = [
    `${r.desligados || 0} anúncio(s) desligados.`,
    r.ja_desligados ? `${r.ja_desligados} já estavam desligados.` : '',
    r.falhas ? `${r.falhas} falharam — a varredura de 1 hora desliga de novo os das tags desligadas.` : '',
    r.ocupados ? `${r.ocupados} estavam sendo mexidos pelo sistema naquele instante e NÃO foram desligados.` : '',
    r.sem_cliente ? `${r.sem_cliente} são de conta sem acesso à plataforma: desligue à mão no painel da plataforma.` : '',
    r.shopee_so_leitura
      ? `${r.shopee_so_leitura} da Shopee NÃO foram mexidos (o sistema só lê a Shopee): desligue à mão no Seller Center.`
      : '',
    r.contas_sem_flex ? `${r.contas_sem_flex} conta(s) sem Flex na plataforma ficaram de fora (não há o que desligar).` : '',
    r.restantes ? `Ainda faltam ${r.restantes}: a varredura de 1 hora desliga o resto dos das tags desligadas.` : '',
    r.botao_flex ? 'O Flex de todas as tags fica desligado até ser ligado de novo em Estoque › Anúncios › Flex.' : '',
  ].filter(Boolean)
  if (r.falhas || r.restantes || r.ocupados || r.sem_cliente || r.shopee_so_leitura)
    toasts.warning('Emergência: desligamento parcial', linhas)
  else toasts.success('Emergência: Flex desligado', linhas)
}

async function acompanharEmergencia(id: number, avisar = true) {
  if (emergenciaTimer) clearTimeout(emergenciaTimer)
  try {
    const e = await api<FlexEmergencia>(`/api/flex/emergencia/${id}`)
    emergenciaAtual.value = e
    if (e.status === 'na_fila' || e.status === 'rodando') {
      emergenciaTimer = setTimeout(() => acompanharEmergencia(id, avisar), 2000)
      return
    }
    if (avisar) avisoEmergenciaFinal(e)
    emit('mudou')
    await carregarConfig()
  } catch {
    // Falha de rede passageira: tenta de novo um pouco depois.
    emergenciaTimer = setTimeout(() => acompanharEmergencia(id, avisar), 5000)
  }
}

async function retomarEmergencia() {
  try {
    const e = await api<FlexEmergencia | null>('/api/flex/emergencia/ultima')
    if (e && e.id && (e.status === 'na_fila' || e.status === 'rodando')) {
      emergenciaAtual.value = e
      acompanharEmergencia(e.id)
    }
  } catch {
    // Informativo: sem isso a tela continua funcionando.
  }
}

// 12/11/2026: o botão "Desligar tudo" saiu da tela. O andamento continua aparecendo se uma emergência pedida pela
// API (o Gerentão, só administrador desde a M-1114) estiver rodando. M-1114: a emergência desliga as tags e conta
// até 15.000 anúncios por vez (`total`); a de antes, até 3.000.
function andamentoTexto(e: FlexEmergencia): string {
  const r = e.resumo || {}
  if (e.status === 'na_fila') return 'Na fila do servidor — começa em instantes.'
  const total = r.total || Math.min(r.alvos || 0, 3000)
  return (
    `${e.escreve ? 'Desligando' : 'Simulando'}: ${r.processados || 0} de ${total || '…'} anúncio(s)` +
    (e.escreve ? ` · ${r.desligados || 0} desligados` : '') +
    (r.falhas ? ` · ${r.falhas} falhas` : '') +
    (r.ocupados ? ` · ${r.ocupados} ocupados` : '')
  )
}

// ---- Padrão de Chamados/Conciliação (11/11/2026) ----
// Conta pronta = o robô mexe nela: liberada, com Flex conferido e (ML) a saída
// do Flex na cidade do local. As outras aparecem em cinza, com o que falta.
const contasProntas = computed(
  () =>
    new Set(
      (config.value?.contas || [])
        .filter((c) => c.existe && c.flex_ativo === true && c.flex_origem_ok !== false)
        .map((c) => c.id),
    ),
)
// O nome do grupo de contas destacado por um instante (o "ver" de outro quadro rola até ele).
const grupoDestaque = ref<string | null>(null)
let destaqueTimer: ReturnType<typeof setTimeout> | null = null
function abrirGrupoContas(chave: string) {
  gruposAbertos.value = new Set([...gruposAbertos.value, chave])
  grupoDestaque.value = chave
  if (destaqueTimer) clearTimeout(destaqueTimer)
  destaqueTimer = setTimeout(() => (grupoDestaque.value = null), 2500)
  nextTick(() => {
    if (typeof document !== 'undefined')
      document.querySelector(`[data-flex-grupo="${chave}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  })
}
const MODO_CHIP: Record<string, { texto: string; cls: string }> = {
  desligado: { texto: 'Desligado', cls: 'bg-zinc-100 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300' },
  observar: { texto: 'Só observando', cls: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300' },
  piloto: { texto: 'Piloto', cls: 'bg-blue-100 text-blue-800 dark:bg-blue-950/50 dark:text-blue-300' },
  ativo: { texto: 'Ativo', cls: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300' },
}
const modoChip = computed(() => (config.value ? MODO_CHIP[config.value.modo] || MODO_CHIP.desligado! : { texto: 'lendo…', cls: 'bg-muted text-muted-foreground' }))
const contasProntasTotal = computed(() => {
  const todas = (config.value?.contas || []).filter((c) => c.existe)
  return { prontas: todas.filter((c) => contasProntas.value.has(c.id)).length, total: todas.length }
})

// ---- Chaves do Flex na tela (11/11/2026) ----
// Antes só no .env do servidor (só o Eduardo mexia). Troca: admin e o gerente
// (cairo SA). Nasce como está no servidor; vale na próxima rodada do robô.
const MODOS_OPCOES = [
  { v: 'desligado', t: 'Desligado — não confere nem mexe' },
  { v: 'observar', t: 'Só observando — confere e mostra, não mexe' },
  { v: 'piloto', t: 'Piloto — liga e desliga sozinho' },
  { v: 'ativo', t: 'Ativo — igual ao piloto' },
]
const editandoAjustes = ref(false)
const salvandoAjustes = ref(false)
const ajusteForm = ref({ modo: 'observar', shopee_escrita: false, pedido_no_sp: false, kits: false, aprovar_sozinho: false, contas: [] as string[] })
// As contas que podem entrar no Flex (12/11/2026: antes a lista só mudava no
// servidor). Marcadas = as que estão na lista do robô agora.
const contasOpcoes = computed(() => config.value?.contas_opcoes || [])
const contasNoFlexAgora = computed(() => contasOpcoes.value.filter((o) => o.no_flex).map((o) => o.id))
const contasOpcoesGrupos = computed(() =>
  [
    { chave: 'ml', titulo: 'Mercado Livre', contas: contasOpcoes.value.filter((o) => o.plataforma === 'ml') },
    { chave: 'shopee', titulo: 'Shopee', contas: contasOpcoes.value.filter((o) => o.plataforma === 'shopee') },
  ].filter((g) => g.contas.length),
)
function nomeOpcao(id: string) {
  const o = contasOpcoes.value.find((x) => x.id === id)
  return o ? `${o.nome.trim()} (${o.plataforma === 'ml' ? 'ML' : 'Shopee'})` : id.slice(0, 8)
}
// O que aparece fora do formulário: quantas contas de cada plataforma estão
// na lista do robô (só as que existem).
const contasNoFlexResumo = computed(() => {
  const todas = (config.value?.contas || []).filter((c) => c.existe)
  const ml = todas.filter((c) => c.plataforma === 'ml').map((c) => (c.nome || '').trim())
  const shopee = todas.filter((c) => c.plataforma === 'shopee').map((c) => (c.nome || '').trim())
  return { ml, shopee }
})
function abrirAjustes() {
  const c = config.value
  if (!c) return
  ajusteForm.value = {
    modo: c.modo,
    shopee_escrita: !!c.shopee_escrita,
    pedido_no_sp: !!c.pedido_no_sp,
    kits: !!c.kits,
    aprovar_sozinho: !!c.aprovar_sozinho,
    contas: [...contasNoFlexAgora.value],
  }
  editandoAjustes.value = true
}
function simNao(v: boolean) {
  return v ? 'SIM' : 'NÃO'
}
async function salvarAjustes() {
  const c = config.value
  if (!c) return
  const f = ajusteForm.value
  const mudancas: string[] = []
  if (f.modo !== c.modo) mudancas.push(`• Modo: ${MODO_CHIP[c.modo]?.texto || c.modo} → ${MODO_CHIP[f.modo]?.texto || f.modo}`)
  if (f.shopee_escrita !== c.shopee_escrita) mudancas.push(`• DaVinci liga/desliga na Shopee: ${simNao(c.shopee_escrita)} → ${simNao(f.shopee_escrita)}`)
  if (f.pedido_no_sp !== c.pedido_no_sp) mudancas.push(`• Pedido Flex vai para o .${localLote.value}: ${simNao(c.pedido_no_sp)} → ${simNao(f.pedido_no_sp)}`)
  if (f.kits !== !!c.kits) mudancas.push(`• Kits entram: ${simNao(!!c.kits)} → ${simNao(f.kits)}`)
  if (f.aprovar_sozinho !== !!c.aprovar_sozinho) mudancas.push(`• Aprovar sozinho: ${simNao(!!c.aprovar_sozinho)} → ${simNao(f.aprovar_sozinho)}`)
  const antesContas = new Set(contasNoFlexAgora.value)
  const depoisContas = new Set(f.contas)
  const entram = f.contas.filter((id) => !antesContas.has(id))
  const saem = contasNoFlexAgora.value.filter((id) => !depoisContas.has(id))
  if (entram.length) mudancas.push(`• Conta(s) que entram no Flex: ${entram.map(nomeOpcao).join(', ')}`)
  if (saem.length) mudancas.push(`• Conta(s) que saem do Flex: ${saem.map(nomeOpcao).join(', ')}`)
  if (!mudancas.length) {
    editandoAjustes.value = false
    return
  }
  const avisos: string[] = []
  if (f.modo === 'piloto' || f.modo === 'ativo')
    avisos.push(`Em ${f.modo}, o sistema DESLIGA sozinho o Flex dos anúncios sem peça em ${localCidade.value} (nas contas prontas) e LIGA os que passarem em tudo.`)
  if (f.shopee_escrita && (f.modo === 'piloto' || f.modo === 'ativo'))
    avisos.push('Na Shopee o sistema passa a ligar/desligar a Entrega Direta nos anúncios. Confira no Seller Center se a Shopee Xpress continuou ligada.')
  if (f.pedido_no_sp)
    avisos.push(`O robô de prioridade passa a levar todo pedido Flex para o estoque .${localLote.value}, e a NF automática espera o tipo de envio ser lido.`)
  if (entram.some((id) => contasOpcoes.value.find((o) => o.id === id)?.plataforma === 'ml'))
    avisos.push(`Conta do Mercado Livre só passa a ter Flex de verdade com o Flex ativo no ML e a saída em ${localCidade.value}. Senão ela aparece como "conta não pronta" e o sistema não mexe nela.`)
  if (saem.length)
    avisos.push('Tirar uma conta NÃO desliga o Flex que já está ligado nos anúncios dela — o sistema só para de mexer nela.')
  if (f.aprovar_sozinho && !c.aprovar_sozinho)
    avisos.push(
      pelaChave.value
        ? 'Aprovar sozinho: com o Flex pelo Estoque ligado, o sistema já liga sozinho (sem Bling e sem aprovação) — esta chave só vale se o Flex pelo Estoque for desligado. Desligar antes é no botão Flex de Estoque › Anúncios, por tag.'
        : `Aprovar sozinho: o sistema passa a LIGAR o Flex, sem esperar ninguém, em todo anúncio (Shopee e Mercado Livre) que passar nas conferências — conta pronta, anúncio ativo, ${c.n_liga}+ peças em ${localCidade.value} conferidas no Bling. Desligar antes é no botão Flex de Estoque › Anúncios, por tag.`,
    )
  if (f.kits && !c.kits)
    avisos.push(`Kits entram: o anúncio de kit (celular + fone, relógio…) passa a valer pelo kit .${localLote.value} do Bling, que tem o estoque da peça mais escassa — sem o kit .${localLote.value} cadastrado, não liga.`)
  const ok = confirm(
    `Trocar as chaves do Flex?\n\n${mudancas.join('\n')}` +
      (avisos.length ? `\n\n${avisos.join('\n\n')}` : '') +
      `\n\nVale na próxima conferência (até ${c.intervalo_min} min) ou ao clicar em Sincronizar Flex.`,
  )
  if (!ok) return
  salvandoAjustes.value = true
  try {
    await api('/api/flex/ajustes', {
      method: 'PUT',
      body: {
        ...f,
        modo_antes: c.modo,
        shopee_escrita_antes: c.shopee_escrita,
        pedido_no_sp_antes: c.pedido_no_sp,
        kits_antes: !!c.kits,
        aprovar_sozinho_antes: !!c.aprovar_sozinho,
        // Só manda as contas quando a tela tem a lista (quem pode trocar).
        ...(contasOpcoes.value.length ? { contas: f.contas, contas_antes: contasNoFlexAgora.value } : {}),
      },
    })
    toasts.success('Chaves do Flex trocadas', mudancas.map((m) => m.replace('• ', '')))
    editandoAjustes.value = false
    emit('mudou')
    await carregarConfig()
  } catch (e: any) {
    const d = e?.data?.detail
    const code = typeof d === 'object' && d && !Array.isArray(d) ? d.code : null
    const msg: Record<string, string> = {
      so_admin: 'Só um admin (ou o gerente) troca as chaves do Flex.',
      ajuste_mudou: 'Alguém trocou essas chaves agora há pouco — confira e tente de novo.',
      conta_invalida: 'Só entra no Flex conta do Mercado Livre ou da Shopee que esteja ativa.',
    }
    toasts.error('Chaves do Flex', (code && msg[code]) || (typeof d === 'object' && d?.detalhe) || e?.message || 'erro')
    if (code === 'ajuste_mudou') {
      editandoAjustes.value = false
      await carregarConfig()
    }
  } finally {
    salvandoAjustes.value = false
  }
}

defineExpose({ recarregar: carregarConfig, abrirGrupoContas })
</script>

<template>
  <!-- M-1114 (18/12/2026): o que ficou da sub-aba Anúncios Flex, embaixo da lista de Pedidos Flex (pages/logistica.vue):
       o Sincronizar Flex, o andamento da emergência, as Contas (com o Local de saída) e "Como o sistema decide". -->
  <section class="min-w-0 space-y-2.5" data-flex-painel>
    <div class="flex flex-wrap items-center gap-2 text-xs">
      <span class="text-sm font-semibold">Flex do robô</span>
      <span class="rounded px-1.5 text-[10.5px] font-semibold" :class="modoChip.cls" data-flex-modo>{{ modoChip.texto }}</span>
      <span class="text-muted-foreground" data-flex-onde-desliga>
        Ligar e desligar o Flex por tag:
        <NuxtLink to="/erp-produtos?aba=anuncios" class="font-medium text-primary underline underline-offset-2">Estoque › Anúncios › Flex</NuxtLink>
        (só administrador).
      </span>
      <button
        v-if="canEdit"
        type="button"
        class="ml-auto inline-flex items-center gap-1 rounded-md border px-2.5 py-1 font-semibold hover:bg-muted disabled:opacity-50"
        :disabled="sincronizando || modoDesligado"
        :title="modoDesligado
          ? 'O Flex automático está desligado — não há o que conferir.'
          : `Pede ao sistema para conferir todos os anúncios e as contas agora (ele já faz isso sozinho a cada ${config?.intervalo_min ?? 15} min).`"
        data-flex-sincronizar
        @click="sincronizar"
      >
        <RefreshCw class="size-3.5" :class="sincronizando ? 'animate-spin' : ''" /> Sincronizar Flex
      </button>
    </div>

    <!-- Andamento da emergência (o job roda no servidor) -->
    <div
      v-if="emergenciaAtual && emergenciaAndando"
      class="rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-900 dark:border-rose-700 dark:bg-rose-950/40 dark:text-rose-200"
      role="status"
      data-flex-emergencia
    >
      <span class="font-semibold">Emergência em andamento.</span>
      {{ andamentoTexto(emergenciaAtual) }}
    </div>

    <div v-if="erro" class="text-sm text-red-500">erro: {{ erro }}</div>

    <div class="grid items-start gap-3 lg:grid-cols-2">
        <div class="flex min-w-0 flex-col rounded-md border bg-card" data-flex-grupos>
          <div class="rounded-t-md bg-[#1f3a5f] px-3 py-1.5 text-center text-xs font-semibold text-white">
            Contas — {{ contasProntasTotal.prontas }} de {{ contasProntasTotal.total }} prontas
          </div>
          <!-- Local de saída do Flex (cidade + lote) — editável por admin -->
          <div v-if="config" class="border-b px-3 py-1.5 text-xs" data-flex-local>
            <span class="text-muted-foreground">Saída do Flex:</span>{{ ' ' }}<b>{{ saidaCidade }}</b> · estoque <b>.{{ saidaLote }}</b>
            <button
              v-if="config.pode_alterar_local && canEdit && !editandoLocal"
              type="button"
              class="ml-1 text-[11px] font-medium text-primary underline underline-offset-2"
              data-flex-local-alterar
              @click="abrirLocal"
            >alterar</button>
            <div v-if="config.local?.atualizado_por" class="text-[10.5px] text-muted-foreground">
              trocado por {{ config.local.atualizado_por }} {{ fmtDesde(config.local.atualizado_em) }}
            </div>
            <div v-if="editandoLocal" class="mt-1.5 space-y-1.5 rounded-md border bg-muted/30 p-2" data-flex-local-form>
              <label class="block text-[11px]">
                Cidade de onde o motoboy sai
                <input
                  id="flex-local-cidade"
                  v-model="localForm.cidade"
                  list="flex-local-cidades"
                  maxlength="100"
                  class="mt-0.5 block w-full rounded border bg-background px-2 py-1 text-xs"
                />
                <datalist id="flex-local-cidades">
                  <option v-for="cid in sugestoesCidades" :key="cid" :value="cid" />
                </datalist>
              </label>
              <label class="block text-[11px]">
                Estoque (lote) de lá
                <select id="flex-local-lote" v-model="localForm.lote" class="mt-0.5 block rounded border bg-background px-2 py-1 text-xs">
                  <option v-for="l in config.lotes" :key="l" :value="l" :selected="l === localForm.lote">.{{ l }}</option>
                </select>
              </label>
              <div class="flex gap-1.5">
                <button type="button" class="rounded-md bg-primary px-2.5 py-1 text-[11px] font-semibold text-primary-foreground disabled:opacity-50" :disabled="salvandoLocal" @click="salvarLocal">Salvar</button>
                <button type="button" class="rounded-md border px-2.5 py-1 text-[11px] font-semibold disabled:opacity-50" :disabled="salvandoLocal" @click="editandoLocal = false">Cancelar</button>
              </div>
              <div class="text-[10.5px] text-muted-foreground">
                A cidade é a que o Mercado Livre mostra na saída do Flex de cada conta. Ao salvar, o sistema conta as peças do
                estoque escolhido e só mexe nas contas cuja saída do Flex for nessa cidade. Vale na próxima conferência (até
                {{ config.intervalo_min }} min) ou ao clicar em Sincronizar Flex.
              </div>
            </div>
          </div>
          <div v-if="config && !config.contas.length" class="px-3 py-2 text-[11px] text-muted-foreground">Nenhuma conta liberada — o sistema não mexe em nenhuma conta.</div>
          <div
            v-for="g in gruposContas"
            :key="g.chave"
            class="border-b transition-colors last:border-b-0"
            :class="grupoDestaque === g.chave ? 'bg-amber-50 ring-2 ring-inset ring-amber-400 dark:bg-amber-950/30' : ''"
            :data-flex-grupo="g.chave"
          >
            <button
              type="button"
              class="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs hover:bg-muted/40 disabled:cursor-default disabled:hover:bg-transparent"
              :disabled="!g.contas.length"
              :title="g.acao"
              @click="alternarGrupo(g.chave)"
            >
              <span class="size-[7px] shrink-0 rounded-full" :class="g.cor" />
              <span class="min-w-0 flex-1 truncate font-semibold">{{ g.titulo }}</span>
              <span class="shrink-0 font-bold">{{ g.contas.length }}</span>
              <ChevronDown v-if="g.contas.length" class="size-3.5 shrink-0 opacity-60 transition-transform" :class="gruposAbertos.has(g.chave) ? 'rotate-180' : ''" />
            </button>
            <div v-if="gruposAbertos.has(g.chave)" class="space-y-1 px-3 pb-2 text-[11px]">
              <div class="text-muted-foreground">{{ g.acao }}</div>
              <div v-for="c in g.contas" :key="c.id" class="flex gap-2" :title="c.title">
                <span class="min-w-0 flex-1 truncate">{{ c.nome }}</span>
                <span class="shrink-0 text-muted-foreground">{{ c.detalhe }}</span>
              </div>
            </div>
          </div>
        </div>

        <div class="flex min-w-0 flex-1 flex-col rounded-md border bg-card" data-flex-regra>
          <div class="rounded-t-md bg-[#1f3a5f] px-3 py-1.5 text-center text-xs font-semibold text-white">Como o sistema decide</div>
          <div v-if="config" class="space-y-2 px-3 py-2 text-[11.5px]">
            <!-- As 3 chaves que mandam o robô escrever (11/11/2026: saíram do .env para cá) -->
            <div class="space-y-0.5 rounded-md border px-2 py-1.5" data-flex-ajustes>
              <div class="flex items-center gap-2">
                <span class="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Chaves do Flex</span>
                <button
                  v-if="config.pode_ajustar && canEdit && !editandoAjustes"
                  type="button"
                  class="ml-auto text-[11px] font-medium text-primary underline underline-offset-2"
                  data-flex-ajustes-alterar
                  @click="abrirAjustes"
                >alterar</button>
              </div>
              <template v-if="!editandoAjustes">
                <div class="flex items-center gap-1.5">
                  <span class="text-muted-foreground">Modo:</span>
                  <span class="rounded px-1.5 text-[10.5px] font-semibold" :class="modoChip.cls">{{ modoChip.texto }}</span>
                </div>
                <div>
                  <span class="text-muted-foreground">DaVinci liga/desliga na Shopee:&nbsp;</span>
                  <b :class="config.shopee_escrita ? 'text-emerald-700 dark:text-emerald-400' : ''">{{ config.shopee_escrita ? 'SIM' : 'NÃO' }}</b>
                </div>
                <div>
                  <span class="text-muted-foreground">Pedido Flex vai para o .{{ localLote }}:&nbsp;</span>
                  <b :class="config.pedido_no_sp ? 'text-emerald-700 dark:text-emerald-400' : ''">{{ config.pedido_no_sp ? 'SIM' : 'NÃO' }}</b>
                </div>
                <div :title="`Kit (celular + fone, relógio…) entra no Flex pelo kit .${localLote} do Bling — o estoque dele é o da peça mais escassa; sem o kit .${localLote} cadastrado, não liga.`">
                  <span class="text-muted-foreground">Kits entram:&nbsp;</span>
                  <b :class="config.kits ? 'text-emerald-700 dark:text-emerald-400' : ''">{{ config.kits ? 'SIM' : 'NÃO' }}</b>
                </div>
                <div data-flex-ajustes-aprovar-sozinho :title="aprovarSozinhoDica">
                  <span class="text-muted-foreground">Aprovar sozinho:&nbsp;</span>
                  <b :class="config.aprovar_sozinho ? 'text-emerald-700 dark:text-emerald-400' : ''">{{ config.aprovar_sozinho ? 'SIM' : 'NÃO' }}</b>
                </div>
                <div data-flex-ajustes-contas :title="[...contasNoFlexResumo.ml.map((n) => `${n} (ML)`), ...contasNoFlexResumo.shopee.map((n) => `${n} (Shopee)`)].join('\n')">
                  <span class="text-muted-foreground">Contas no Flex:&nbsp;</span>
                  <b>{{ contasNoFlexResumo.ml.length }}</b> do ML<template v-if="contasNoFlexResumo.ml.length"> ({{ contasNoFlexResumo.ml.join(', ') }})</template>
                  · <b>{{ contasNoFlexResumo.shopee.length }}</b> da Shopee
                </div>
                <div class="text-[10.5px] text-muted-foreground">
                  <template v-if="config.ajustes?.atualizado_por">
                    trocado por {{ config.ajustes.atualizado_por }} {{ fmtDesde(config.ajustes.atualizado_em) }}
                  </template>
                  <template v-else>como está na configuração do servidor (ninguém trocou na tela ainda)</template>
                </div>
              </template>
              <div v-else class="space-y-1.5" data-flex-ajustes-form>
                <label class="block text-[11px]">
                  Modo
                  <select v-model="ajusteForm.modo" class="mt-0.5 block w-full rounded border bg-background px-1.5 py-1 text-xs">
                    <option v-for="o in MODOS_OPCOES" :key="o.v" :value="o.v">{{ o.t }}</option>
                  </select>
                </label>
                <label class="flex items-center gap-1.5 text-[11px]">
                  <input v-model="ajusteForm.shopee_escrita" type="checkbox" />
                  DaVinci liga/desliga a Entrega Direta nos anúncios da Shopee
                </label>
                <label class="flex items-center gap-1.5 text-[11px]">
                  <input v-model="ajusteForm.pedido_no_sp" type="checkbox" />
                  Pedido Flex vai para o estoque .{{ localLote }} ({{ localCidade }})
                </label>
                <label class="flex items-center gap-1.5 text-[11px]" data-flex-ajustes-kits>
                  <input v-model="ajusteForm.kits" type="checkbox" />
                  Kits entram (só com tudo no .{{ localLote }}: vale o kit .{{ localLote }} do Bling)
                </label>
                <label class="flex items-center gap-1.5 text-[11px]" data-flex-ajustes-aprovar-sozinho-form>
                  <input v-model="ajusteForm.aprovar_sozinho" type="checkbox" />
                  Aprovar sozinho (liga o que passar em tudo)
                </label>
                <div v-if="contasOpcoesGrupos.length" class="space-y-1 rounded border px-1.5 py-1" data-flex-ajustes-contas-form>
                  <div class="text-[11px] font-medium">Contas em que o sistema mexe</div>
                  <div v-for="g in contasOpcoesGrupos" :key="g.chave" class="space-y-0.5">
                    <div class="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">{{ g.titulo }}</div>
                    <div class="grid grid-cols-2 gap-x-2 gap-y-0.5">
                      <label v-for="o in g.contas" :key="o.id" class="flex min-w-0 items-center gap-1.5 text-[11px]" :data-flex-conta-opcao="o.nome.trim()">
                        <input v-model="ajusteForm.contas" type="checkbox" :value="o.id" />
                        <span class="truncate">{{ o.nome.trim() }}</span>
                      </label>
                    </div>
                  </div>
                  <div class="text-[10.5px] text-muted-foreground">
                    Desmarcar não desliga o Flex que já está ligado na conta — o sistema só para de mexer nela.
                  </div>
                </div>
                <div class="flex gap-1.5">
                  <button type="button" class="rounded-md bg-primary px-2.5 py-1 text-[11px] font-semibold text-primary-foreground disabled:opacity-50" :disabled="salvandoAjustes" @click="salvarAjustes">Salvar</button>
                  <button type="button" class="rounded-md border px-2.5 py-1 text-[11px] font-semibold disabled:opacity-50" :disabled="salvandoAjustes" @click="editandoAjustes = false">Cancelar</button>
                </div>
                <div class="text-[10.5px] text-muted-foreground">
                  Pede confirmação antes. Vale na próxima conferência (até {{ config.intervalo_min }} min) ou ao clicar em Sincronizar Flex.
                </div>
              </div>
            </div>
            <div class="space-y-1" data-flex-regras>
              <div class="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Regras</div>
              <ol class="list-decimal space-y-1 pl-4">
                <li v-for="(r, i) in regras" :key="i">{{ r.antes || '' }}<b>{{ r.forte }}</b>{{ r.resto }}</li>
              </ol>
            </div>
            <div class="text-[10.5px] text-muted-foreground">
              <template v-if="config.ajustes?.contas_origem === 'tela'">A lista de contas é a escolhida nas Chaves do Flex.</template>
              <template v-else>A lista de contas liberadas ainda é a da configuração do servidor (troque em Chaves do Flex › alterar).</template>
              <template v-if="contasFantasma"> {{ contasFantasma }} conta(s) da lista não existem mais no DaVinci.</template>
            </div>
          </div>
        </div>
    </div>
  </section>
</template>
