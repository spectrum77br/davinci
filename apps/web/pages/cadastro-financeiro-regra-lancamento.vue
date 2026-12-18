<script setup lang="ts">
// Cadastros › Cadastros › Financeiro › Regra de lançamento (M-1106, Financeiro passo 3, 18/12/2026, prévias
// 189/190 aprovadas pelo dono). As 7 junções que lançam contas no Financeiro (Contas › Pagar e Receber), do
// servidor da M-1105 (GET e PATCH /api/financeiro/juncoes). Só administrador: a aba (`adminOnly`), a página
// (middleware `admin`) e o servidor. Sem Incluir nem lixeira: as 7 são fixas.
//   - Tabela (.tabela-padrao, sem listra, no centro e a Junção à esquerda), A–Z: Junção | Tela | Valor |
//     Empresa | Categoria | Centro de custo. O que não se escolhe aqui é texto fixo ("% da Equipe",
//     "a compradora do lote", "o do lote"…); Devolução e Manutenção sem empresa: "Escolher empresa" em
//     cinza. Na DUIMP, a dica da Junção diz o parceiro ("Parceiro: nome" ou "Parceiro: nenhum").
//   - Barra: Layout (as colunas e a ordem, neste navegador) | Atualizar; à direita "7 regras".
//   - Clicar na linha (ou Enter) abre "Editar regra · Junção": só os campos daquela junção (Valor na
//     Devolução e na Manutenção; Empresa nas duas; Categoria em todas, e a de receber nos Reembolsos;
//     Centro de custo na Comissão, na Conferência e na Devolução; Parceiro na DUIMP). O Salvar manda ao
//     PATCH só o que mudou (a regra do valor vai inteira); a recusa do servidor fica na janela.
// Nada aqui lança conta: a regra vale para as próximas contas de cada tela.
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, ChevronDown, Loader2, RefreshCw, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { useOrdemColunas } from '~/composables/useOrdemColunas'

definePageMeta({
  path: '/cadastros/financeiro-regra-lancamento',
  middleware: ['admin'],
})

// A ajuda da tela (o "?" do topo).
useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Como ler a tabela',
      itens: [
        { termo: 'Junção', texto: 'a tela que lança contas no Financeiro (Contas › Pagar e Receber). Na DUIMP, passe o mouse para ver o parceiro.' },
        { termo: 'Tela', texto: 'onde a conta é lançada.' },
        { termo: 'Valor', texto: 'de onde sai o valor da conta. Na Devolução e na Manutenção, o valor desta regra.' },
        { termo: 'Empresa', texto: 'a empresa da conta. Na Devolução e na Manutenção, a escolhida aqui ("Escolher empresa" em cinza: nenhuma ainda).' },
        { termo: 'Categoria', texto: 'de Cadastros › Financeiro › Categoria. Nos Reembolsos, a da conta a pagar e a da conta a receber.' },
        { termo: 'Centro de custo', texto: 'na Comissão, na Conferência e na Devolução, o escolhido aqui; nas outras, o que vem da própria tela.' },
        { termo: 'Editar', texto: 'clique na linha (ou Enter). Só aparecem os campos que aquela junção usa; vale para as próximas contas.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Layout', texto: 'escolhe as colunas e a ordem delas (arraste a linha). Fica neste navegador.' },
        { termo: 'Atualizar', texto: 'busca as regras de novo.' },
        'As 7 regras são fixas: não há Incluir nem lixeira.',
      ],
    },
  ],
})

const ROTA = '/api/financeiro/juncoes'
const VAZIO = '—'
const SEM_EMPRESA = 'Escolher empresa'

// ── O que vem do servidor (M-1105, services/financeiro_juncoes.py) ─────
type Juncao = {
  chave: string
  nome: string
  regra: Record<string, number>
  empresa_origem: string
  empresa_padrao_id?: string | null
  empresa_padrao?: string | null // o apelido
  categoria_id?: string | null
  categoria?: string | null // "Grupo › Nome"
  categoria_receber_id?: string | null
  categoria_receber?: string | null
  centro_custo_id?: string | null
  centro_custo?: string | null
  parceiro_id?: string | null
  parceiro?: string | null
}
type Opcao = { id: string; nome: string }
type Categoria = { id: string; nome: string; parent_id: string | null; tipo: string; ativa: boolean }

// O que cada junção mostra como texto (não se escolhe aqui) e o que se escolhe na janela.
const TELA: Record<string, string> = {
  comissao: 'Vendas › Faturamento › Comissão',
  compras: 'Compras › Fechar lote',
  conferencia: 'Estoque › Conferência',
  devolucao: 'Pedidos › Devolução',
  duimp: 'Compras › Lançar pagamento',
  manutencao: 'Pedidos › Manutenção',
  reembolsos: 'Pedidos › Reembolsos',
}
const VALOR_FIXO: Record<string, string> = {
  comissao: '% da Equipe',
  compras: 'valor do lote',
  conferencia: 'envio por armazém',
  duimp: 'valores da DI',
  reembolsos: 'valor do reembolso',
}
const EMPRESA_FIXA: Record<string, string> = {
  comissao: 'a pagadora da Equipe',
  compras: 'a compradora do lote',
  conferencia: 'a pagadora do armazém',
  duimp: 'a compradora do lote',
  reembolsos: 'a da conta do pedido',
}
const CENTRO_FIXO: Record<string, string> = {
  compras: 'o do lote',
  duimp: 'o do lote',
  manutencao: 'o das peças',
  reembolsos: 'o do reembolso',
}
const COM_VALOR = ['devolucao', 'manutencao']
const COM_EMPRESA = ['devolucao', 'manutencao']
const COM_CENTRO = ['comissao', 'conferencia', 'devolucao']
const COM_PARCEIRO = ['duimp']
const COM_RECEBER = ['reembolsos']
// As categorias que cada lado aceita (o servidor confere de novo: services/financeiro_contas.TIPOS_DA_CATEGORIA).
const TIPOS_PAGAR = ['despesa', 'fora_resultado']
const TIPOS_RECEBER = ['receita', 'fora_resultado']

const az = (a: string, b: string) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base', numeric: true })
function msgErro(e: any): string {
  const d = e?.data?.detail
  if (typeof d === 'string' && d.trim()) return d
  return d?.mensagem || d?.message || d?.code || e?.message || 'erro'
}

const { api } = useApi()
const isAdmin = useIsAdmin()

const juncoes = ref<Juncao[]>([])
const lido = ref(false)
const carregando = ref(false)
const erro = ref<string | null>(null)

async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    const r = await api<Juncao[]>(ROTA)
    juncoes.value = (Array.isArray(r) ? r : []).sort((a, b) => az(a.nome, b.nome))
    lido.value = true
  } catch (e: any) {
    lido.value = false
    erro.value = msgErro(e)
  } finally {
    carregando.value = false
  }
}

// ── O texto de cada célula ────────────────────────────────────────────
const dinheiro = new Intl.NumberFormat('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const reais = (v: unknown) => `R$ ${dinheiro.format(Number(v) || 0)}`
function textoValor(j: Juncao): string {
  if (j.chave === 'devolucao') return `${reais(j.regra?.valor_pedido)} por pedido`
  if (j.chave === 'manutencao') {
    const no = Number(j.regra?.no_prazo)
    const fora = Number(j.regra?.fora_prazo)
    return no === fora ? `${reais(no)} por peça` : `${reais(no)} no prazo · ${reais(fora)} fora`
  }
  return VALOR_FIXO[j.chave] ?? VAZIO
}
const semEmpresa = (j: Juncao) => COM_EMPRESA.includes(j.chave) && !j.empresa_padrao_id
function textoEmpresa(j: Juncao): string {
  if (COM_EMPRESA.includes(j.chave)) return j.empresa_padrao_id ? j.empresa_padrao || VAZIO : SEM_EMPRESA
  return EMPRESA_FIXA[j.chave] ?? VAZIO
}
function textoCategoria(j: Juncao): string {
  if (COM_RECEBER.includes(j.chave)) return `${j.categoria || VAZIO} (pagar) · ${j.categoria_receber || VAZIO} (receber)`
  return j.categoria || VAZIO
}
function textoCentro(j: Juncao): string {
  if (COM_CENTRO.includes(j.chave)) return j.centro_custo || VAZIO
  return CENTRO_FIXO[j.chave] ?? VAZIO
}
// A dica da Junção: na DUIMP, o parceiro.
const dicaJuncao = (j: Juncao) => (COM_PARCEIRO.includes(j.chave) ? `Parceiro: ${j.parceiro || 'nenhum'}` : undefined)

// ── Colunas (Layout ▾) ────────────────────────────────────────────────
// A Junção fica sempre na frente; as outras se escondem e mudam de ordem (neste navegador).
const COLUNAS = [
  { chave: 'tela', rotulo: 'Tela' },
  { chave: 'valor', rotulo: 'Valor' },
  { chave: 'empresa', rotulo: 'Empresa' },
  { chave: 'categoria', rotulo: 'Categoria' },
  { chave: 'centro', rotulo: 'Centro de custo' },
] as const
type Coluna = (typeof COLUNAS)[number]['chave']
function celula(j: Juncao, c: Coluna): string {
  switch (c) {
    case 'tela': return TELA[j.chave] ?? VAZIO
    case 'valor': return textoValor(j)
    case 'empresa': return textoEmpresa(j)
    case 'categoria': return textoCategoria(j)
    case 'centro': return textoCentro(j)
  }
}
const CHAVE_COLUNAS_OCULTAS = 'regrasLancamento.colunasOcultas'
const colunasOcultas = ref<string[]>([])
function mostrarColuna(chave: string, sim: boolean) {
  const resto = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = sim ? resto : [...resto, chave]
}
function marcarColunas(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS.map((c) => c.chave)
}
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS, { chave: 'regrasLancamento.colunasOrdem' })
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))
// Lido só depois de montar (no servidor não há localStorage).
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_COLUNAS_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_COLUNAS_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
})
const contador = computed(() => `${juncoes.value.length} ${juncoes.value.length === 1 ? 'regra' : 'regras'}`)

// ── Editar (a janela) ─────────────────────────────────────────────────
const aberta = ref<Juncao | null>(null)
const form = reactive({ valor_pedido: '', prazo_dias: '', no_prazo: '', fora_prazo: '', empresa: '', categoria: '', receber: '', centro: '', parceiro: '' })
const salvando = ref(false)
const erroJanela = ref<string | null>(null)
const erroListas = ref<string | null>(null)
const empresas = ref<Opcao[]>([])
const categorias = ref<Categoria[]>([])
const centros = ref<Opcao[]>([])
const parceiros = ref<Opcao[]>([])

const tem = (lista: string[]) => !!aberta.value && lista.includes(aberta.value.chave)
const temValor = computed(() => tem(COM_VALOR))
const temEmpresa = computed(() => tem(COM_EMPRESA))
const temCentro = computed(() => tem(COM_CENTRO))
const temParceiro = computed(() => tem(COM_PARCEIRO))
const temReceber = computed(() => tem(COM_RECEBER))
// O que a janela só mostra (não se escolhe nesta junção).
const soTexto = computed(() => {
  const j = aberta.value
  if (!j) return []
  const linhas: [string, string][] = [['Tela', TELA[j.chave] ?? VAZIO]]
  if (!COM_VALOR.includes(j.chave)) linhas.push(['Valor', textoValor(j)])
  if (!COM_EMPRESA.includes(j.chave)) linhas.push(['Empresa', textoEmpresa(j)])
  if (!COM_CENTRO.includes(j.chave)) linhas.push(['Centro de custo', textoCentro(j)])
  return linhas
})

// O escolhido que não vier na lista (categoria inativa, parceiro inativo) continua como opção, selecionado.
function comAtual(lista: Opcao[], id: string | null | undefined, nome: string | null | undefined, inativo = ''): Opcao[] {
  const saida = [...lista]
  if (id && !saida.some((o) => o.id === id)) saida.push({ id, nome: `${nome || VAZIO}${inativo}` })
  return saida.sort((a, b) => az(a.nome, b.nome))
}
// As categorias ATIVAS do lado (pagar ou receber), "Grupo › Nome", A–Z.
function categoriasDo(tipos: string[]): Opcao[] {
  const nomes = new Map(categorias.value.map((c) => [c.id, c.nome]))
  return categorias.value
    .filter((c) => c.ativa && tipos.includes(c.tipo))
    .map((c) => ({ id: c.id, nome: c.parent_id && nomes.get(c.parent_id) ? `${nomes.get(c.parent_id)} › ${c.nome}` : c.nome }))
}
const opcoesEmpresa = computed(() => comAtual(empresas.value, aberta.value?.empresa_padrao_id, aberta.value?.empresa_padrao))
const opcoesCategoria = computed(() => comAtual(categoriasDo(TIPOS_PAGAR), aberta.value?.categoria_id, aberta.value?.categoria, ' (inativa)'))
const opcoesReceber = computed(() => comAtual(categoriasDo(TIPOS_RECEBER), aberta.value?.categoria_receber_id, aberta.value?.categoria_receber, ' (inativa)'))
const opcoesCentro = computed(() => comAtual(centros.value, aberta.value?.centro_custo_id, aberta.value?.centro_custo))
const opcoesParceiro = computed(() => comAtual(parceiros.value, aberta.value?.parceiro_id, aberta.value?.parceiro, ' (inativo)'))

// As listas da janela, lidas a cada abertura (os cadastros podem ter mudado); só as que a junção usa.
async function lerListas(j: Juncao) {
  erroListas.value = null
  const pedidos: [boolean, string, (r: any[]) => void][] = [
    [COM_EMPRESA.includes(j.chave), '/api/companies', (r) => { empresas.value = r.map((c) => ({ id: String(c.id), nome: String(c.apelido ?? c.nome ?? '') })) }],
    [true, '/api/financeiro/categorias', (r) => { categorias.value = r }],
    [COM_CENTRO.includes(j.chave), '/api/centros-custo', (r) => { centros.value = r.map((c) => ({ id: String(c.id), nome: String(c.nome ?? '') })) }],
    [COM_PARCEIRO.includes(j.chave), '/api/financeiro/parceiros?ativos=1', (r) => { parceiros.value = r.map((p) => ({ id: String(p.id), nome: String(p.nome ?? '') })) }],
  ]
  const lidos = await Promise.allSettled(pedidos.filter(([usa]) => usa).map(async ([, url, guardar]) => {
    const r = await api<any[]>(url)
    guardar(Array.isArray(r) ? r : [])
  }))
  const falha = lidos.find((r) => r.status === 'rejected') as PromiseRejectedResult | undefined
  if (falha) erroListas.value = `Não foi possível ler as listas: ${msgErro(falha.reason)}`
}

const noCampo = (v: unknown) => (v == null || v === '' ? '' : dinheiro.format(Number(v)))
function abrir(j: Juncao) {
  if (!isAdmin.value) return
  aberta.value = j
  Object.assign(form, {
    valor_pedido: noCampo(j.regra?.valor_pedido),
    prazo_dias: j.regra?.prazo_dias == null ? '' : String(j.regra.prazo_dias),
    no_prazo: noCampo(j.regra?.no_prazo),
    fora_prazo: noCampo(j.regra?.fora_prazo),
    empresa: j.empresa_padrao_id ?? '',
    categoria: j.categoria_id ?? '',
    receber: j.categoria_receber_id ?? '',
    centro: j.centro_custo_id ?? '',
    parceiro: j.parceiro_id ?? '',
  })
  erroJanela.value = null
  void lerListas(j)
}
function fechar() {
  if (salvando.value) return
  aberta.value = null
}

// O que se digita no valor: "12", "12,5", "1.234,56" ou "12.00" (os limites de hoje: zero a R$ 99.999.999,99,
// até 2 casas; o prazo, inteiro de 1 a 3650). Não é número: null (nada é adivinhado).
const DINHEIRO_MAX = 99999999.99
function lerDinheiro(texto: string): number | null {
  const t = texto.trim().replace(/^R\$\s*/, '')
  let n: number | null = null
  if (/^\d{1,3}(\.\d{3})+(,\d{1,2})?$/.test(t)) n = Number(t.replace(/\./g, '').replace(',', '.'))
  else if (/^\d{1,9}([.,]\d{1,2})?$/.test(t)) n = Number(t.replace(',', '.'))
  return n != null && n <= DINHEIRO_MAX ? n : null
}
function lerDias(texto: string): number | null {
  const t = texto.trim()
  return /^\d{1,4}$/.test(t) && Number(t) >= 1 && Number(t) <= 3650 ? Number(t) : null
}
const ERRO_DINHEIRO = (rotulo: string) => `${rotulo}: digite um valor em R$, zero ou mais, com até 2 casas.`
const ERRO_DIAS = 'Prazo em dias: digite um número inteiro de 1 a 3650.'

// A regra do valor como está na janela (inteira) e se mudou; `erro` quando algum campo não é número.
function regraDaJanela(j: Juncao): { regra?: Record<string, number>; erro?: string } {
  if (j.chave === 'devolucao') {
    const v = lerDinheiro(form.valor_pedido)
    return v == null ? { erro: ERRO_DINHEIRO('Valor por pedido') } : { regra: { valor_pedido: v } }
  }
  const prazo = lerDias(form.prazo_dias)
  if (prazo == null) return { erro: ERRO_DIAS }
  const no = lerDinheiro(form.no_prazo)
  if (no == null) return { erro: ERRO_DINHEIRO('No prazo') }
  const fora = lerDinheiro(form.fora_prazo)
  if (fora == null) return { erro: ERRO_DINHEIRO('Fora do prazo') }
  return { regra: { prazo_dias: prazo, no_prazo: no, fora_prazo: fora } }
}

async function salvar() {
  const j = aberta.value
  // O Enter no campo chega aqui mesmo com o Salvar desligado: sem isto, Enter duas vezes manda duas vezes.
  if (!j || salvando.value || !isAdmin.value) return
  const body: Record<string, unknown> = {}
  if (COM_VALOR.includes(j.chave)) {
    const { regra, erro: e } = regraDaJanela(j)
    if (e || !regra) {
      erroJanela.value = e ?? null
      return
    }
    if (Object.entries(regra).some(([k, v]) => Number(j.regra?.[k]) !== v)) body.regra = regra
  }
  const muda = (campo: string, agora: string, antes: string | null | undefined) => {
    if (agora !== (antes ?? '')) body[campo] = agora || null
  }
  if (COM_EMPRESA.includes(j.chave)) muda('empresa_padrao_id', form.empresa, j.empresa_padrao_id)
  muda('categoria_id', form.categoria, j.categoria_id)
  if (COM_RECEBER.includes(j.chave)) muda('categoria_receber_id', form.receber, j.categoria_receber_id)
  if (COM_CENTRO.includes(j.chave)) muda('centro_custo_id', form.centro, j.centro_custo_id)
  if (COM_PARCEIRO.includes(j.chave)) muda('parceiro_id', form.parceiro, j.parceiro_id)
  erroJanela.value = null
  if (!Object.keys(body).length) {
    aberta.value = null
    return
  }
  salvando.value = true
  try {
    const nova = await api<Juncao>(`${ROTA}/${j.chave}`, { method: 'PATCH', body })
    const i = juncoes.value.findIndex((x) => x.chave === j.chave)
    if (nova && typeof nova === 'object' && 'chave' in nova && i >= 0) juncoes.value.splice(i, 1, nova)
    salvando.value = false
    fechar()
  } catch (e: any) {
    erroJanela.value = msgErro(e)
  } finally {
    salvando.value = false
  }
}

await carregar()
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- O topo de Cadastros: o título, as três fileiras (Cadastros › Cadastros › Financeiro) e a barra. -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <template #barra>
        <!-- Layout ▾: as caixinhas das colunas (a Junção fica sempre) e a ordem, arrastando a linha. -->
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button type="button" class="btn btn-sm h-7 py-0" data-acao="layout" title="Escolher as colunas e a ordem delas">
              Layout
              <ChevronDown class="ml-1 h-3 w-3" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-layout
              class="z-[70] max-h-[var(--reka-popover-content-available-height)] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            >
              <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
                <button type="button" class="text-primary hover:underline" data-acao="layout-marcar-todas" @click="marcarColunas(true)">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" data-acao="layout-limpar" @click="marcarColunas(false)">Limpar</button>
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
                  <div class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" :data-layout-item="c.chave" @pointerdown="pegarColuna(c.chave, $event)">
                    <span class="ordem-alca" :title="dicaDaAlca" aria-hidden="true"></span>
                    <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="!colunasOcultas.includes(c.chave)"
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
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="carregar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <span class="ml-auto whitespace-nowrap text-xs text-muted-foreground" data-contador>{{ contador }}</span>
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>

    <!-- Tabela no padrão do tema (.tabela-padrao, sem listra), uma moldura só: cabeçalho de 24px, linhas de
         34px, a Junção à esquerda e o resto no centro. Clicar na linha (Tab até ela e Enter) abre a janela. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))]" data-tabela-regras>
      <table class="tabela-padrao w-full text-sm border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-6 px-2 py-0 align-middle whitespace-nowrap text-left" data-coluna="juncao">Junção</th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-6 px-2 py-0 align-middle whitespace-nowrap text-center"
              :data-coluna="c.chave"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!juncoes.length">
            <td :colspan="colunasVisiveis.length + 1" class="py-6 text-center text-xs text-muted-foreground" data-vazio>
              <Loader2 v-if="carregando" class="inline h-4 w-4 animate-spin" />
              {{ carregando ? 'Carregando…' : lido ? 'Nenhuma regra.' : 'Nenhuma linha.' }}
            </td>
          </tr>
          <tr
            v-for="j in juncoes"
            :key="j.chave"
            class="h-[34px]"
            :class="{ 'cursor-pointer': isAdmin }"
            :tabindex="isAdmin ? 0 : undefined"
            :data-linha="j.chave"
            @click="abrir(j)"
            @keydown.enter.self="abrir(j)"
          >
            <td class="px-2 py-1 text-left whitespace-nowrap" data-celula="juncao">
              <span v-if="dicaJuncao(j)" class="underline decoration-dotted underline-offset-2" :title="dicaJuncao(j)">{{ j.nome }}</span>
              <template v-else>{{ j.nome }}</template>
            </td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="px-2 py-1 text-center"
              :class="{ 'text-muted-foreground': c.chave === 'empresa' && semEmpresa(j) }"
              :data-celula="c.chave"
            >{{ celula(j, c.chave) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Editar regra · Junção: só os campos que a junção usa; o resto, texto. -->
    <div
      v-if="aberta"
      class="fixed inset-0 z-50 !mt-0 flex items-center justify-center bg-black/40 p-4"
      data-janela="regra"
      @click.self="fechar"
    >
      <div class="max-h-[92vh] w-full max-w-sm overflow-y-auto rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm" data-texto="titulo">Editar regra · {{ aberta.nome }}</h3>
          <button type="button" class="p-1 hover:bg-muted rounded" title="Fechar" @click="fechar"><X class="h-4 w-4" /></button>
        </div>
        <div v-if="erroJanela" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2" role="alert" data-aviso="erro">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ erroJanela }}
        </div>
        <p v-if="erroListas" class="text-[11px] text-destructive" role="alert" data-aviso="listas-erro">{{ erroListas }}</p>
        <div class="space-y-1 rounded border bg-muted/40 px-3 py-2 text-xs" data-so-leitura>
          <p v-for="[rotulo, texto] in soTexto" :key="rotulo" class="break-words"><span class="font-semibold">{{ rotulo }}:</span> {{ texto }}</p>
        </div>
        <!-- Valor: Devolução (por pedido) e Manutenção (prazo, no prazo e fora do prazo). -->
        <template v-if="temValor">
          <label v-if="aberta.chave === 'devolucao'" class="block text-xs text-muted-foreground">
            Valor por pedido
            <span class="mt-1 flex items-center gap-1.5">
              <span class="text-sm text-foreground">R$</span>
              <input v-model="form.valor_pedido" type="text" inputmode="decimal" placeholder="0,00" class="w-28 text-right text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="valor_pedido" @keydown.enter="salvar" />
            </span>
          </label>
          <template v-else>
            <label class="block text-xs text-muted-foreground">
              Prazo em dias
              <input v-model="form.prazo_dias" type="text" inputmode="numeric" placeholder="30" class="mt-1 block w-28 text-right text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="prazo_dias" @keydown.enter="salvar" />
            </label>
            <div class="flex gap-3">
              <label class="block text-xs text-muted-foreground">
                No prazo
                <span class="mt-1 flex items-center gap-1.5">
                  <span class="text-sm text-foreground">R$</span>
                  <input v-model="form.no_prazo" type="text" inputmode="decimal" placeholder="0,00" class="w-24 text-right text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="no_prazo" @keydown.enter="salvar" />
                </span>
              </label>
              <label class="block text-xs text-muted-foreground">
                Fora do prazo
                <span class="mt-1 flex items-center gap-1.5">
                  <span class="text-sm text-foreground">R$</span>
                  <input v-model="form.fora_prazo" type="text" inputmode="decimal" placeholder="0,00" class="w-24 text-right text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="fora_prazo" @keydown.enter="salvar" />
                </span>
              </label>
            </div>
          </template>
        </template>
        <label v-if="temEmpresa" class="block text-xs text-muted-foreground">
          Empresa
          <select v-model="form.empresa" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="empresa">
            <option v-if="!form.empresa" value="" disabled>{{ SEM_EMPRESA }}</option>
            <option v-for="o in opcoesEmpresa" :key="o.id" :value="o.id">{{ o.nome }}</option>
          </select>
        </label>
        <label class="block text-xs text-muted-foreground">
          {{ temReceber ? 'Categoria (pagar)' : 'Categoria' }}
          <select v-model="form.categoria" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="categoria">
            <option v-if="!form.categoria" value="" disabled>Escolher categoria</option>
            <option v-for="o in opcoesCategoria" :key="o.id" :value="o.id">{{ o.nome }}</option>
          </select>
        </label>
        <label v-if="temReceber" class="block text-xs text-muted-foreground">
          Categoria (receber)
          <select v-model="form.receber" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="categoria_receber">
            <option v-if="!form.receber" value="" disabled>Escolher categoria</option>
            <option v-for="o in opcoesReceber" :key="o.id" :value="o.id">{{ o.nome }}</option>
          </select>
        </label>
        <label v-if="temCentro" class="block text-xs text-muted-foreground">
          Centro de custo
          <select v-model="form.centro" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="centro">
            <option value="">{{ VAZIO }}</option>
            <option v-for="o in opcoesCentro" :key="o.id" :value="o.id">{{ o.nome }}</option>
          </select>
        </label>
        <label v-if="temParceiro" class="block text-xs text-muted-foreground">
          Parceiro
          <select v-model="form.parceiro" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="parceiro">
            <option value="">{{ VAZIO }}</option>
            <option v-for="o in opcoesParceiro" :key="o.id" :value="o.id">{{ o.nome }}</option>
          </select>
        </label>
        <p class="text-[11px] text-muted-foreground">Vale para as próximas contas desta tela; as já lançadas não mudam.</p>
        <div class="flex justify-end gap-2">
          <Button size="sm" variant="ghost" :disabled="salvando" @click="fechar">Cancelar</Button>
          <Button size="sm" :disabled="salvando || !isAdmin" data-acao="salvar-regra" @click="salvar">
            <Loader2 v-if="salvando" class="size-4 mr-1 animate-spin" /> Salvar
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
