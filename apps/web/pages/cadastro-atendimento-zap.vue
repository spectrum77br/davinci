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
// M-858 (Prévia 152, 13/12/2026): "Se ele representar um número, ele deve aparecer." As linhas são os 36
// telefones do Cadastros › Contas › Celular (`linhas` do GET, M-855; servidor de antes: os `numeros`). Os
// 13 sem ligação com a Meta: Plataforma WhatsApp e Conexão, Última leitura, Erro, Respostas no mês, Envio
// e Testar conexão "—" (sem botão); as colunas da Meta dos 23 vêm do número (`numero_ref` → `numeros`).
// - Símbolo, logo depois da caixinha: a peça SimboloTrocarTirar (a coluna Símbolo do cadastro
//   Plataforma, M-783), 22×22. Sem imagem própria: o símbolo do WhatsApp do cadastro Plataforma +
//   "Trocar"; com imagem própria, + "Tirar" (volta ao WhatsApp). Número de marca (sac_fone da marca): o
//   logo da marca + "Trocar", sem Tirar, e esse Trocar grava o LOGO DA MARCA (o da Marcas x sites).
//   Entra no Layout; no Excel não.
// - Conta = o nome do número no DaVinci, minúsculo; sem nome, "—" cinza (nunca o nome da Meta nem o
//   telefone). O clique abre o menu de bolinhas (components/ZapContaMenu.vue): as contas que usam o
//   número no Celular, a de outro número apagada ("· já usado no final 3440"); grava na hora.
// - A–Z pelo nome; sem nome no fim, pelo número. Contador "36 números · 0 selecionados".
// - Trocar, Tirar e o menu da Conta: só quem mexe no Zap (o mesmo do Testar e do + Incluir). Nada vai à
//   Meta (a foto do perfil é a M-861, com chave própria). A lixeira continua desligada, como antes.
// - M-861: a coluna "Foto no WhatsApp" (entre Envio e Testar conexão): "Enviada 13/12 19:40", "Erro"
//   em vermelho (a frase da Meta no mouse), "Sem símbolo" e "Desligado" em cinza, "—" no número sem
//   ligação. No ligado, o link "Reenviar" (só quem mexe no Zap); enviando: "Enviando…", sem outro
//   clique. Entra no Layout e no Excel. A chave ZAP_FOTO_PERFIL_ATIVO sobe desligada ("Desligado").
import { computed, nextTick, onBeforeUnmount, reactive, ref } from 'vue'
import { AlertCircle, Download, Loader2, PlugZap, Plus, RefreshCw, Search } from 'lucide-vue-next'
import { notaDaPausa, respostasTexto, type NumeroZap, type TelaZap } from '~/components/AtendimentoZapNumeros.vue'
import { DICA_TROCAR_NUMERO, LOGO_DA_MARCA, ROTAS_LINHA, linhasDaTela, nomeDaConta, type LinhaZap } from '~/components/ZapContaMenu.vue'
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

type ChaveColuna = 'simbolo' | 'plataforma' | 'conta' | 'numero' | 'conexao' | 'ultima_leitura' | 'erro' | 'respostas' | 'envio' | 'foto' | 'testar'
const COLUNAS: ReadonlyArray<{ chave: ChaveColuna; rotulo: string }> = [
  { chave: 'simbolo', rotulo: 'Símbolo' },
  { chave: 'plataforma', rotulo: 'Plataforma' },
  { chave: 'conta', rotulo: 'Conta' },
  { chave: 'numero', rotulo: 'Número' },
  { chave: 'conexao', rotulo: 'Conexão' },
  { chave: 'ultima_leitura', rotulo: 'Última leitura' },
  { chave: 'erro', rotulo: 'Erro' },
  { chave: 'respostas', rotulo: 'Respostas no mês' },
  { chave: 'envio', rotulo: 'Envio' },
  { chave: 'foto', rotulo: 'Foto no WhatsApp' },
  { chave: 'testar', rotulo: 'Testar conexão' },
]
// Colunas sem texto: fora do "Filtrar" e do Excel.
const SEM_TEXTO: ReadonlyArray<ChaveColuna> = ['simbolo', 'testar']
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
// M-858: as linhas (os 36) e, de cada uma, o número da Meta (só os 23: `numero_ref`).
const linhas = computed(() => linhasDaTela(tela.value))
const numeroDe = (l: LinhaZap): NumeroZap | undefined =>
  (l.numero_ref ? (tela.value?.numeros || []).find((n) => n.id === l.numero_ref) : undefined)

function textoDaCelula(l: LinhaZap, coluna: ChaveColuna): string {
  const n = numeroDe(l)
  switch (coluna) {
    case 'simbolo': return ''
    // Os 13 sem Meta: WhatsApp. Os 23: a plataforma da caixa do número, como antes.
    case 'plataforma': return n ? nomePlataforma(canalDe(n)?.plataforma) : plataformaInfo('whatsapp').nome
    case 'conta': return nomeDaConta(l)
    case 'numero': return l.display_phone_number || n?.display_phone_number || ''
    case 'testar': return ''
  }
  // As colunas da Meta: "—" nos números sem ligação.
  if (!n) return ''
  switch (coluna) {
    case 'conexao': return conexaoTexto(n.conexao?.codigo)
    case 'ultima_leitura': return horasDesde(n.ultimo_recebido_em, agora.value)
    case 'erro': return erroDoNumeroEmAberto(n) ? resumoDoErro(n.ultimo_erro) : ''
    case 'respostas': return (n.respostas_mes ?? 0).toLocaleString('pt-BR')
    case 'envio': return ativadoTexto(n.envio_ligado)
    case 'foto': return fotoTexto(l)
  }
  return ''
}
// ── M-861: a foto do perfil do WhatsApp na Meta ──────────────────────────────
type FotoZap = { estado: string; em: string | null; mensagem: string | null }
const fotoDe = (l: LinhaZap): FotoZap | null => ((l as LinhaZap & { foto?: FotoZap | null }).foto ?? null)
const curta = (iso: string | null) => fmtDataHora(iso).replace(',', '')
function fotoTexto(l: LinhaZap): string {
  const f = fotoDe(l)
  switch (f?.estado) {
    case 'desligado': return 'Desligado'
    case 'enviada': return `Enviada ${curta(f.em)}`
    case 'erro': return 'Erro'
    case 'sem_simbolo': return 'Sem símbolo'
    case 'enviando': return 'Enviando…'
    default: return ''
  }
}
const fotoCinza = (l: LinhaZap) => ['desligado', 'sem_simbolo'].includes(String(fotoDe(l)?.estado))
const fotoErro = (l: LinhaZap) => fotoDe(l)?.estado === 'erro'
// O Reenviar: só no número ligado, com a chave ligada, com imagem e fora do "enviando".
const fotoReenvia = (l: LinhaZap) => ['enviada', 'erro', 'nao_enviada'].includes(String(fotoDe(l)?.estado))
function dicaDaFoto(l: LinhaZap): string | undefined {
  const f = fotoDe(l)
  if (f?.estado === 'erro') return f.mensagem || 'Erro'
  if (f?.estado === 'enviada') return `Último envio que deu certo: ${fmtDataHora(f.em)}`
  if (f?.estado === 'desligado') return 'Desligado: a foto do perfil ainda não vai para a Meta (ZAP_FOTO_PERFIL_ATIVO).'
  if (f?.estado === 'sem_simbolo') return l.marca ? 'A marca não tem logo próprio: use o Trocar do logo.' : 'O número não tem símbolo próprio: use o Trocar.'
  return undefined
}
// O erro do número só está EM ABERTO com a Conexão desativada (a saúde de hoje — zap_saude.conexao —,
// não a data da última mensagem: a mesma régua de Contas, conferida na tela logada em 10/12/2026). Com a
// Conexão ativada o erro guardado já passou: "—" na coluna e, no mouse, "Já passou".
const erroDoNumeroEmAberto = (n: NumeroZap) =>
  !CONEXAO_ATIVADA.includes(String(n.conexao?.codigo ?? '')) && !!String(n.ultimo_erro ?? '').trim()
const dicaDoErroDoNumero = (n: NumeroZap) =>
  dicaDoErro({ ultimo_erro: n.ultimo_erro, ultimo_erro_em: n.ultimo_erro_em, ultimo_ok_em: n.ultimo_recebido_em }, erroDoNumeroEmAberto(n), agora.value)
function tituloDaCelula(l: LinhaZap, coluna: ChaveColuna): string | undefined {
  const n = numeroDe(l)
  if (!n) return coluna === 'conexao' ? 'Sem ligação com a Meta: o número só está no Cadastros › Contas › Celular.' : undefined
  switch (coluna) {
    case 'numero': return n.verified_name || undefined
    case 'conexao': return n.conexao?.frase || undefined
    case 'ultima_leitura': return n.ultimo_recebido_em ? fmtDataHora(n.ultimo_recebido_em) : undefined
    case 'erro': return dicaDoErroDoNumero(n) || undefined
    case 'respostas': return respostasTexto(n)
    case 'envio': return notaDaPausa(n, n.envio_pausa_em ? fmtDataHora(n.envio_pausa_em) : '') || undefined
    case 'foto': return dicaDaFoto(l)
    default: return undefined
  }
}

// M-858: A–Z pelo nome (pt-BR); sem nome no fim, pelo número.
const AZ = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' })
const todos = computed(() => [...linhas.value].sort((a, b) => {
  const na = nomeDaConta(a)
  const nb = nomeDaConta(b)
  if (!!na !== !!nb) return na ? -1 : 1
  return AZ.compare(na, nb)
    || AZ.compare(a.telefone || a.display_phone_number || '', b.telefone || b.display_phone_number || '')
    || AZ.compare(a.id, b.id)
}))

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
  COLUNAS.map((c) => [c.chave, SEM_TEXTO.includes(c.chave) ? [] : opcoesDeNomes(todos.value.map((l) => textoDaCelula(l, c.chave)))]),
) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
const visiveis = computed(() => todos.value.filter((l) => {
  const n = numeroDe(l)
  return passaBusca([l.display_phone_number, l.telefone, l.display_phone_number?.replace(/\D/g, ''), nomeDaConta(l), n?.verified_name, n ? canalDe(n)?.conta : ''], busca.value)
    && COLUNAS.every((col) => SEM_TEXTO.includes(col.chave) || passaCaixas(chaveNome(textoDaCelula(l, col.chave)), filtros[col.chave], opcoes.value[col.chave] ?? []))
}))

// ── seleção (a peça da M-550) com a lixeira desligada ────────────────────────
const selecao = useSelecaoLote<LinhaZap>({
  itens: visiveis,
  idDe: (l) => l.id,
  nomeDe: (l) => l.display_phone_number || l.id,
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

// ── Símbolo e Conta (M-858): gravam na hora pelas rotas da M-855 ──────────────
// Quem mexe no Zap (o mesmo do Testar e do + Incluir) vê Trocar, Tirar e o menu da Conta.
const podeMexer = computed(() => !!zap.value?.mexe)
const erroLinha = ref<string | null>(null)
const imagemOcupada = ref(false)
// A peça de cada linha: o número comum guarda o símbolo dele; o número de marca mostra o logo da marca
// e o Trocar grava esse logo (sem Tirar).
function simboloDaLinha(l: LinhaZap) {
  if (l.marca) {
    return {
      src: l.marca.logo_url,
      proprio: false,
      podeTirar: false,
      rota: ROTAS_LINHA.logoDaMarca(l.marca.id),
      fundo: l.marca.logo_fundo ?? null,
      ...LOGO_DA_MARCA,
      rotulo: `o logo da marca ${l.marca.nome} (número ${l.display_phone_number})`,
    }
  }
  return {
    src: l.simbolo,
    proprio: !!l.simbolo,
    podeTirar: true,
    rota: ROTAS_LINHA.simbolo(l.id),
    fundo: null,
    rotulo: `o símbolo do número ${l.display_phone_number}`,
  }
}
// A linha que o servidor devolveu entra na hora (a lista se reordena) e a tela relê tudo.
function aoGravarLinha(nova: unknown) {
  erroLinha.value = null
  const l = nova as LinhaZap | null
  if (l && typeof l === 'object' && l.id && tela.value && Array.isArray(tela.value.linhas)) {
    tela.value = { ...tela.value, linhas: tela.value.linhas.map((x) => (x.id === l.id ? { ...x, ...l } : x)) }
  }
  return zap.value?.carregar()
}
function aoMudarImagem() {
  erroLinha.value = null
  const r = zap.value?.carregar()
  relerSeEnviando()
  return r
}
// M-861: o envio da foto corre em segundo plano depois do Trocar; relê enquanto houver "Enviando…".
let releituraFoto: ReturnType<typeof setTimeout> | null = null
function relerSeEnviando(vezes = 3) {
  if (releituraFoto) clearTimeout(releituraFoto)
  releituraFoto = null
  const ligada = (tela.value?.chaves as { foto_perfil?: boolean } | undefined)?.foto_perfil === true
  if (vezes <= 0 || !ligada) return
  releituraFoto = setTimeout(async () => {
    releituraFoto = null
    await zap.value?.carregar()
    if ((tela.value?.linhas || []).some((x) => fotoDe(x)?.estado === 'enviando')) relerSeEnviando(vezes - 1)
  }, 4000)
}
onBeforeUnmount(() => { if (releituraFoto) clearTimeout(releituraFoto) })

// ── Testar conexão: o mesmo da tela de Apps da Meta (o resultado aparece lá e num aviso) ──
const testando = (n: NumeroZap) => zap.value?.ocupado === `testar:${n.id}`
function testar(n: NumeroZap) {
  return zap.value?.testar(n)
}
// M-858: só os números ligados à Meta têm o Testar (os outros: "—", sem botão).
const testandoLinha = (l: LinhaZap) => { const n = numeroDe(l); return !!n && testando(n) }
function testarLinha(l: LinhaZap) {
  const n = numeroDe(l)
  return n ? testar(n) : undefined
}

// ── M-861 Reenviar: a foto do perfil deste número (um envio por vez por linha) ──
const reenviando = ref<string | null>(null)
async function reenviarFoto(l: LinhaZap) {
  if (reenviando.value || !podeMexer.value) return
  reenviando.value = l.id
  erroLinha.value = null
  try {
    aoGravarLinha(await api<LinhaZap>(`${ROTAS_LINHA.simbolo(l.id).replace(/\/simbolo$/, '')}/foto`, { method: 'POST' }))
  } catch (e: any) {
    erroLinha.value = erroDaApi(e, 'Não consegui reenviar a foto').texto
  } finally {
    reenviando.value = null
  }
}

// ── + Incluir: abre a linha "Apps da Meta" ───────────────────────────────────
const appsAbertos = ref(false)
const appsEl = ref<HTMLDetailsElement | null>(null)
async function incluir() {
  appsAbertos.value = true
  await nextTick()
  appsEl.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

// ── Excel: o que está na tela (sem o Símbolo e sem a coluna do botão) ─────────
// A Conta é o nome escolhido ("—" sem nome).
function baixarExcel() {
  const colunas = colunasVisiveis.value.filter((c) => !SEM_TEXTO.includes(c.chave))
  if (!colunas.length || !visiveis.value.length) return
  const tabela: string[][] = [
    colunas.map((c) => c.rotulo),
    ...visiveis.value.map((l) => colunas.map((c) => textoDaCelula(l, c.chave) || VAZIO)),
  ]
  const url = URL.createObjectURL(new Blob([csvDoExcel(tabela)], { type: 'text/csv;charset=utf-8' }))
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
    <!-- M-858: a recusa do Trocar/Tirar ou do nome, em vermelho (a imagem e o nome de antes ficam). -->
    <div v-if="erroLinha" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert" data-aviso="erro-linha">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erroLinha }}
      <button type="button" class="ml-auto text-xs underline" @click="erroLinha = null">fechar</button>
    </div>

    <!-- ▸ Apps da Meta (N): fechada; dentro, a tela "Números do WhatsApp" inteira, como era. -->
    <details ref="appsEl" class="rounded border-[0.75px] bg-background px-3 py-2" data-apps-da-meta :open="appsAbertos" @toggle="appsAbertos = ($event.target as HTMLDetailsElement).open">
      <summary class="cursor-pointer select-none text-sm font-medium" data-apps-da-meta-titulo>Apps da Meta ({{ tela?.apps.length ?? 0 }})</summary>
      <div class="pt-3">
        <AtendimentoZapNumeros ref="zap" :pode-mexer="isAdmin" @carregou="(t: TelaZap) => (tela = t)" />
      </div>
    </details>

    <!-- Tabela no padrão do tema (.tabela-padrao): as colunas centralizadas e com a mesma largura; o
         Símbolo (M-858) à esquerda, com a largura da imagem + Trocar + Tirar. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))]" data-tabela-numeros>
      <table class="tabela-padrao w-full min-w-[960px] table-fixed border-collapse">
        <colgroup>
          <col class="w-8" data-coluna="selecao" />
          <col v-for="c in colunasVisiveis" :key="c.chave" :class="c.chave === 'simbolo' ? (podeMexer ? 'w-[130px]' : 'w-[64px]') : c.chave === 'foto' ? (podeMexer ? 'w-[200px]' : 'w-[140px]') : undefined" :data-coluna="c.chave" />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-[5px]"
              :class="c.chave === 'simbolo' ? 'text-left' : 'text-center'"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!visiveis.length">
            <td :colspan="colunasVisiveis.length + 1" class="py-6 text-center text-muted-foreground">
              <template v-if="!tela"><Loader2 class="mr-1.5 inline size-4 animate-spin" />Carregando...</template>
              <template v-else-if="!linhas.length">Nenhum número em Cadastros › Contas › Celular.</template>
              <template v-else>Nenhuma linha</template>
            </td>
          </tr>
          <tr v-for="l in visiveis" :key="l.id" :data-linha="l.id" :data-final="l.final" :data-meta="l.tem_meta ? 'sim' : 'nao'">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao">
              <SelecaoLoteCaixa :selecao="selecao" :item="l" />
            </td>
            <td
              v-for="col in colunasVisiveis"
              :key="col.chave"
              class="h-[34px] whitespace-nowrap px-2 py-0 tabular-nums"
              :class="col.chave === 'simbolo' ? 'text-left' : 'truncate text-center'"
              :data-celula="col.chave"
              :title="tituloDaCelula(l, col.chave)"
            >
              <!-- M-858: a peça do Símbolo do cadastro Plataforma (22×22). Sem imagem: o WhatsApp. -->
              <SimboloTrocarTirar
                v-if="col.chave === 'simbolo'"
                v-bind="simboloDaLinha(l)"
                :pode-editar="podeMexer"
                :desligado="imagemOcupada"
                :dica-trocar="DICA_TROCAR_NUMERO"
                @trocou="aoMudarImagem"
                @tirou="aoMudarImagem"
                @erro="(m: string) => (erroLinha = m)"
                @ocupado="(sim: boolean) => (imagemOcupada = sim)"
              >
                <template #vazio><PlataformaSimbolo plataforma="whatsapp" :tamanho="22" decorativo /></template>
              </SimboloTrocarTirar>
              <!-- Conta: o nome no DaVinci; o clique abre as bolinhas (só quem mexe no Zap). -->
              <ZapContaMenu
                v-else-if="col.chave === 'conta'"
                :linha="l"
                :pode-editar="podeMexer"
                @gravou="aoGravarLinha"
              />
              <!-- M-861: Foto no WhatsApp (o texto; no ligado, o Reenviar de quem mexe no Zap). -->
              <template v-else-if="col.chave === 'foto'">
                <span v-if="reenviando === l.id" class="text-muted-foreground" data-foto="enviando">Enviando…</span>
                <template v-else>
                  <span
                    :class="fotoErro(l) ? 'text-destructive' : fotoCinza(l) ? 'text-muted-foreground' : undefined"
                    :data-foto="fotoDe(l)?.estado || 'sem_meta'"
                  >{{ fotoTexto(l) || VAZIO }}</span>
                  <button
                    v-if="podeMexer && fotoReenvia(l)"
                    type="button"
                    class="ml-1.5 text-primary underline-offset-2 hover:underline disabled:opacity-50"
                    :disabled="!!reenviando"
                    :aria-label="`Reenviar a foto do WhatsApp de ${l.display_phone_number}`"
                    data-acao="reenviar-foto"
                    @click="reenviarFoto(l)"
                  >Reenviar</button>
                </template>
              </template>
              <template v-else-if="col.chave === 'testar'">
                <button
                  v-if="numeroDe(l)"
                  type="button"
                  class="inline-flex size-6 items-center justify-center rounded border border-input bg-background hover:bg-muted disabled:opacity-50"
                  :disabled="!zap?.mexe || testandoLinha(l)"
                  :title="zap?.mexe ? 'Testar conexão' : 'Só o administrador que mexe no atendimento, com o cadastro do Zap ligado no servidor'"
                  :aria-label="`Testar conexão de ${l.display_phone_number}`"
                  data-acao="testar"
                  @click="testarLinha(l)"
                >
                  <Loader2 v-if="testandoLinha(l)" class="size-3.5 animate-spin" />
                  <PlugZap v-else class="size-3.5" />
                </button>
                <template v-else>{{ VAZIO }}</template>
              </template>
              <template v-else>{{ textoDaCelula(l, col.chave) || VAZIO }}</template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
