<script setup lang="ts">
// M-990 (Prévia 157, 16/12/2026; o dono aprovou as fotos) — Compras › Celular/Eletro/Mala › Cotação, IGUAL
// nos três departamentos. Saíram a matriz do Eletro/Mala (produto × fabricante), a tela do Celular (a
// lista com Previsto) e a barra Taxa USD→BRL/Adicional/Fretes: os números dela ficam guardados no servidor
// (import_cotacao_params) e o lote novo do Celular continua vindo preenchido. Servidor: M-988 (a lista,
// GET/POST/PATCH/DELETE /api/importacao/cotacao-itens) e M-989 (as fotos no MEGA).
//  - Barra: "Buscar por produto, descrição ou fornecedor…" (sem acento nem maiúscula) | + Incluir
//    fornecedor (só o administrador, a regra do Cadastros › Financeiro: POST
//    /api/financeiro/agentes/fornecedor) | + Incluir produto (amarelo; quem edita) | Layout ▾ (as colunas:
//    escondidas e a ordem ficam neste navegador; "Filtrar" do Fornecedor com as caixas, como na sub-aba
//    Compras) | "9 produto(s) · 4 fornecedor(es)" (os da tela).
//  - Colunas, editáveis na linha: Produto | Descrição (a setinha ▸/▾ abre e fecha uma linha embaixo com o
//    texto) | MOQ ("MOQ é a capacidade do container") | Valor USD | Fator + o link "Simular" (só com Valor
//    USD; abre a janela components/ImportacaoSimularFator.vue) | Valor R$ (o PREÇO BASE digitado; o fator
//    não mexe nele) | Fotos ("—" ou o número; abre components/ImportacaoCotacaoFotos.vue) | Fornecedor
//    (components/ImportacaoFornecedor.vue). A lixeira (quem exclui) pergunta antes, como a Cotação de antes.
//  - Grava na linha como a tela já fazia: 600 ms depois da última tecla, ou ao sair do campo, só o campo
//    mudado (PATCH), sem piscar (a resposta não apaga o que se digita em outro campo).
//  - Sem produto: "Nenhum produto na cotação" (o Celular começa vazio).
//  - Relê sozinha a cada 60 s, como a aba Lote: pula com a aba do navegador escondida, menu ou janela
//    aberta, cursor num campo ou gravação pendente (o campo que ainda espera a vez ou a gravação no ar); se
//    alguém digitou ou gravou enquanto lia, a resposta é jogada fora. Saindo da aba (ou trocando de
//    departamento), o que ainda esperava a vez grava na hora.
// M-1103 (Financeiro passo 3, 18/12/2026): a coluna, o Filtrar, a busca, a contagem e o "+" dizem "Parceiro"
// (Fornecedor e Cliente viraram o Parceiro); o "+ Incluir parceiro" cria pela rota da M-1099 (POST
// /api/financeiro/parceiros, só o administrador). Nomes internos (fornecedor, data-*) não mudam.
// As regras e os textos estão em lib/importacaoCotacao.ts.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AlertCircle, ChevronDown, ChevronRight, Plus, Search, Trash2, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import {
  CHAVE_COLUNAS_OCULTAS_COTACAO, CHAVE_ORDEM_COTACAO, COLUNA_PRODUTO, COLUNAS_LAYOUT_COTACAO,
  PLACEHOLDER_BUSCA_COTACAO, VAZIO_COTACAO, VAZIO_FILTRO_COTACAO,
  avisoDoPdf, emCentavos, filtrarCotacao, filtroFornecedorLigado, lerColunasOcultasCotacao, lerInteiro, lerNumero,
  opcoesFornecedores, perguntaExcluirItem, podeSimular, textoContagemCotacao, textoDoErro, textoFator,
  textoFotos, textoInteiro, textoReais, textoUsd, vTextoCampo as vTexto,
  type ChaveLayoutCotacao, type CotacaoItem, type Departamento, type RespostaUsarFator,
} from '~/lib/importacaoCotacao'
import type { Fornecedor } from '~/lib/importacaoPagamento'
import { useOrdemColunas } from '~/composables/useOrdemColunas'

const props = defineProps<{
  categoria: Departamento
  /** importacao.edit (inclui, digita, escolhe o fornecedor, usa o fator, envia fotos). */
  podeEditar: boolean
  /** A lixeira da linha (a mesma regra da Cotação de antes). */
  podeExcluir: boolean
  /** Só o administrador inclui fornecedor (a regra de hoje do Cadastros › Financeiro). */
  admin: boolean
  /** O `api` da página (conta as gravações para a releitura automática dela). */
  api?: (path: string, opts?: any) => Promise<any>
}>()

// ── API: as gravações contadas enquanto estão no ar (a releitura espera) ──
const { api: apiPadrao } = useApi()
const toasts = useToasts()
let gravacoesEmVoo = 0
let gravacoesIniciadas = 0
function chamar(path: string, opts: any = {}): Promise<any> {
  const base = props.api ?? apiPadrao
  if (String(opts?.method || 'GET').toUpperCase() === 'GET') return base(path, opts)
  gravacoesEmVoo++
  gravacoesIniciadas++
  return base(path, opts).finally(() => { gravacoesEmVoo-- })
}

// ── Leitura ──
const ROTA = '/api/importacao/cotacao-itens'
const itens = ref<CotacaoItem[]>([])
const lido = ref(false)
const falhou = ref(false)
const carregando = ref(false)
// Erro de gravação e o aviso do PDF que não subiu (em vermelho, acima da tabela; o X fecha).
const aviso = ref<string | null>(null)

function normalizar(i: any): CotacaoItem {
  return { ...i, arquivos: Number(i?.arquivos) || 0, simulador_proprio: i?.simulador_proprio ?? {} }
}
const rotaDaLista = () => `${ROTA}?categoria=${encodeURIComponent(props.categoria)}`
async function ler(): Promise<boolean> {
  carregando.value = true
  try {
    const r = await chamar(rotaDaLista())
    itens.value = Array.isArray(r) ? r.map(normalizar) : []
    lido.value = true
    falhou.value = false
    return true
  } catch {
    if (!lido.value) falhou.value = true
    return false
  } finally {
    carregando.value = false
  }
}

// ── Busca e Filtrar (não ficam guardados) ──
const busca = ref('')
const fornecedoresDesmarcados = ref<string[]>([])
const opcoesForn = computed(() => opcoesFornecedores(itens.value))
const fornecedorLigado = computed(() => filtroFornecedorLigado(itens.value, fornecedoresDesmarcados.value))
// A linha com o cursor fica na tela mesmo que o que se digita nela saia da busca (sai ao sair dela).
const emEdicao = ref<string | null>(null)
const linhas = computed(() => {
  const passam = new Set(filtrarCotacao(itens.value, { busca: busca.value, fornecedores: fornecedoresDesmarcados.value }).map((i) => i.id))
  return itens.value.filter((i) => passam.has(i.id) || i.id === emEdicao.value)
})
const contagem = computed(() => textoContagemCotacao(linhas.value))
function limparFiltro() {
  busca.value = ''
  fornecedoresDesmarcados.value = []
}
const mensagem = computed<'carregando' | 'falhou' | 'vazio' | 'filtro' | null>(() => {
  if (!lido.value) return falhou.value ? 'falhou' : 'carregando'
  if (!itens.value.length) return 'vazio'
  if (!linhas.value.length) return 'filtro'
  return null
})
function entrarNaLinha(id: string) {
  emEdicao.value = id
}
function sairDaLinha(id: string, ev: FocusEvent) {
  const para = ev.relatedTarget as HTMLElement | null
  if (para?.closest?.(`[data-linha-de="${id}"]`)) return
  if (emEdicao.value === id) emEdicao.value = null
}

// ── Layout ▾: as colunas (o Produto fica sempre); escondidas e ordem neste navegador ──
const colunasOcultas = ref<ChaveLayoutCotacao[]>([])
function mostra(chave: string): boolean {
  return chave === 'produto' || !colunasOcultas.value.includes(chave as ChaveLayoutCotacao)
}
function mostrarColuna(chave: ChaveLayoutCotacao, sim: boolean) {
  const resto = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = sim ? resto : [...resto, chave]
}
function marcarColunas(sim: boolean) {
  colunasOcultas.value = sim ? [] : COLUNAS_LAYOUT_COTACAO.map((c) => c.chave)
}
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS_LAYOUT_COTACAO, { chave: CHAVE_ORDEM_COTACAO })
const colunasVisiveis = computed(() => [COLUNA_PRODUTO, ...colunasOrdenadas.value.filter((c) => mostra(c.chave))])
const totalColunas = computed(() => colunasVisiveis.value.length + (props.podeExcluir ? 1 : 0))
function largura(px: number): Record<string, string> {
  return { width: `${px}px`, minWidth: `${px}px` }
}
const menuLayoutAberto = ref(false)
const filtroFornecedorAberto = ref(false)
const CHEIO = 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground'

// ── Descrição: a setinha abre e fecha a linha de baixo ──
const abertas = ref<string[]>([])
function alternarDescricao(id: string) {
  abertas.value = abertas.value.includes(id) ? abertas.value.filter((x) => x !== id) : [...abertas.value, id]
}

// ── Gravar na linha: 600 ms depois da última tecla, ou ao sair do campo ──
type Campo = 'produto' | 'descricao' | 'moq' | 'valor_usd' | 'valor_brl'
const ROTULO: Record<Campo, string> = {
  produto: 'o Produto', descricao: 'a Descrição', moq: 'o MOQ', valor_usd: 'o Valor USD', valor_brl: 'o Valor R$',
}
const ESPERA_MS = 600
const pendentes = new Map<string, { timer: ReturnType<typeof setTimeout>; enviar: () => void }>()
// Os números: o valor de quando a pessoa entrou no campo e se algo dele já foi ao servidor. O que não é
// número ("1,234.56") não grava o pedaço válido digitado antes ("1,23"): volta ao valor de antes.
const aoEntrar = new Map<string, number | null>()
const enviadosNoCampo = new Set<string>()
function cancelarPendente(k: string) {
  const p = pendentes.get(k)
  if (!p) return
  clearTimeout(p.timer)
  pendentes.delete(k)
}
function agendar(id: string, campo: Campo, valor: unknown) {
  const k = `${id}:${campo}`
  const antes = pendentes.get(k)
  if (antes) clearTimeout(antes.timer)
  const enviar = () => {
    pendentes.delete(k)
    enviadosNoCampo.add(k)
    void gravar(id, campo, valor)
  }
  pendentes.set(k, { timer: setTimeout(enviar, ESPERA_MS), enviar })
}
/** O que ainda espera a vez grava agora (todos da linha, ou só um campo). */
function gravarAgora(id?: string, campo?: Campo) {
  for (const [k, p] of [...pendentes]) {
    if (id && !k.startsWith(`${id}:`)) continue
    if (campo && k !== `${id}:${campo}`) continue
    clearTimeout(p.timer)
    p.enviar()
  }
}
function descartar(id: string) {
  for (const [k, p] of [...pendentes]) {
    if (!k.startsWith(`${id}:`)) continue
    clearTimeout(p.timer)
    pendentes.delete(k)
  }
}
async function gravar(id: string, campo: Campo, valor: unknown) {
  try {
    const novo = await chamar(`${ROTA}/${encodeURIComponent(id)}`, { method: 'PATCH', body: { [campo]: valor } })
    // Só o campo que gravou (o seguinte pode estar esperando a vez dele), e só se ninguém digitou de novo nele.
    const i = itens.value.find((x) => x.id === id)
    if (i && novo && typeof novo === 'object' && !pendentes.has(`${id}:${campo}`)) {
      // Produto e Descrição: o servidor devolve o texto aparado. Se é o mesmo texto que está no campo, fica o
      // digitado (o espaço ou a quebra de linha do fim não somem no meio da digitação); apara ao sair do campo.
      const atual = (i as any)[campo]
      const mesmoTexto = (campo === 'produto' || campo === 'descricao') && typeof atual === 'string'
        && atual.trim() === String(novo[campo] ?? '').trim()
      if (!mesmoTexto) (i as any)[campo] = novo[campo] ?? null
      if (novo.atualizado_em) i.atualizado_em = novo.atualizado_em
    }
  } catch (e: any) {
    aviso.value = textoDoErro(e, `Não foi possível gravar ${ROTULO[campo]}. Tente de novo.`)
  }
}

function digitarTexto(item: CotacaoItem, campo: 'produto' | 'descricao', ev: Event) {
  const v = (ev.target as HTMLInputElement | HTMLTextAreaElement).value
  item[campo] = v
  const limpo = v.trim()
  agendar(item.id, campo, limpo || (campo === 'produto' ? '' : null))
}
function sairTexto(item: CotacaoItem, campo: 'produto' | 'descricao') {
  // Ao sair do campo, o que se vê fica igual ao que foi gravado (sem os espaços das pontas).
  const v = item[campo]
  if (typeof v === 'string' && v !== v.trim()) item[campo] = v.trim() || (campo === 'produto' ? '' : null)
  gravarAgora(item.id, campo)
}

type CampoNumero = 'moq' | 'valor_usd' | 'valor_brl'
// MOQ inteiro; os valores com 2 casas (o servidor recusa mais).
function lerCampo(campo: CampoNumero, texto: string): number | null {
  if (campo === 'moq') return lerInteiro(texto)
  const n = lerNumero(texto)
  return n == null || Number.isNaN(n) ? n : emCentavos(n)
}
const ERRO_NUMERO: Record<CampoNumero, string> = {
  moq: 'MOQ: digite um número inteiro, como 2.270.',
  valor_usd: 'Valor USD: digite um valor, como 19,30.',
  valor_brl: 'Valor R$: digite um valor, como 240,00.',
}
function textoNumero(item: CotacaoItem, campo: CampoNumero): string {
  const v = item[campo]
  if (v == null) return ''
  return campo === 'moq' ? textoInteiro(v) : campo === 'valor_usd' ? textoUsd(v) : textoReais(v)
}
function entrarNumero(item: CotacaoItem, campo: CampoNumero) {
  const k = `${item.id}:${campo}`
  aoEntrar.set(k, item[campo])
  enviadosNoCampo.delete(k)
}
function digitarNumero(item: CotacaoItem, campo: CampoNumero, ev: Event) {
  const n = lerCampo(campo, (ev.target as HTMLInputElement).value)
  if (n != null && Number.isNaN(n)) {
    // No meio da digitação ("19,") ou errado ("1,234.56"): o pedaço válido de antes não grava sozinho.
    cancelarPendente(`${item.id}:${campo}`)
    return
  }
  item[campo] = n
  agendar(item.id, campo, n)
}
function sairNumero(item: CotacaoItem, campo: CampoNumero, ev: Event) {
  const el = ev.target as HTMLInputElement
  const k = `${item.id}:${campo}`
  const n = lerCampo(campo, el.value)
  if (n != null && Number.isNaN(n)) {
    aviso.value = ERRO_NUMERO[campo]
    cancelarPendente(k)
    if (aoEntrar.has(k)) {
      const antes = aoEntrar.get(k) ?? null
      item[campo] = antes
      // Um pedaço válido já tinha ido ao servidor (pausa no meio): grava de novo o valor de antes.
      if (enviadosNoCampo.has(k)) void gravar(item.id, campo, antes)
    }
  } else {
    gravarAgora(item.id, campo)
  }
  aoEntrar.delete(k)
  enviadosNoCampo.delete(k)
  el.value = textoNumero(item, campo)
}
function enter(ev: KeyboardEvent) {
  ;(ev.target as HTMLElement).blur()
}

// ── Parceiro da linha (a lista do Cadastros › Financeiro › Parceiro) ──
async function escolherFornecedor(item: CotacaoItem, f: Fornecedor) {
  const antes = { id: item.fornecedor_id, nome: item.fornecedor_nome }
  item.fornecedor_id = f.id
  item.fornecedor_nome = f.nome
  try {
    const novo = await chamar(`${ROTA}/${encodeURIComponent(item.id)}`, { method: 'PATCH', body: { fornecedor_id: f.id } })
    if (novo && typeof novo === 'object') {
      item.fornecedor_id = novo.fornecedor_id ?? f.id
      item.fornecedor_nome = novo.fornecedor_nome ?? f.nome
    }
  } catch (e: any) {
    item.fornecedor_id = antes.id
    item.fornecedor_nome = antes.nome
    aviso.value = textoDoErro(e, 'Não foi possível gravar o Parceiro. Tente de novo.')
  }
}

// ── + Incluir produto: a linha nasce vazia no fim e o cursor vai para o Produto ──
const raiz = ref<HTMLElement | null>(null)
const incluindo = ref(false)
async function incluirProduto() {
  if (incluindo.value || !props.podeEditar) return
  incluindo.value = true
  try {
    const novo = normalizar(await chamar(ROTA, { method: 'POST', body: { categoria: props.categoria, produto: '' } }))
    limparFiltro()
    itens.value = [...itens.value, novo]
    await nextTick()
    raiz.value?.querySelector<HTMLInputElement>(`[data-campo-produto="${novo.id}"]`)?.focus()
  } catch (e: any) {
    aviso.value = textoDoErro(e, 'Não foi possível incluir o produto. Tente de novo.')
  } finally {
    incluindo.value = false
  }
}

// ── A lixeira ──
async function excluir(item: CotacaoItem) {
  if (!props.podeExcluir) return
  if (!window.confirm(perguntaExcluirItem(item))) return
  descartar(item.id)
  try {
    await chamar(`${ROTA}/${encodeURIComponent(item.id)}`, { method: 'DELETE' })
    itens.value = itens.value.filter((x) => x.id !== item.id)
    abertas.value = abertas.value.filter((x) => x !== item.id)
  } catch (e: any) {
    aviso.value = textoDoErro(e, 'Não foi possível excluir o produto. Tente de novo.')
  }
}

// ── As janelas Simular fator e Fotos ──
const simularId = ref<string | null>(null)
const fotosId = ref<string | null>(null)
const itemSimular = computed(() => (simularId.value && itens.value.find((i) => i.id === simularId.value)) || null)
const itemFotos = computed(() => (fotosId.value && itens.value.find((i) => i.id === fotosId.value)) || null)
function abrirSimular(item: CotacaoItem) {
  if (!podeSimular(item)) return
  gravarAgora(item.id)
  simularId.value = item.id
}
function abrirFotos(item: CotacaoItem) {
  // O nome do produto digitado há pouco grava antes (a pasta das fotos sai dele).
  gravarAgora(item.id)
  fotosId.value = item.id
}
// "Usar fator": a linha volta como o servidor gravou (fator, MOQ, Valor USD, o que é só dela e as Fotos
// com o PDF a mais). O PDF que não subiu: o aviso.
function aoUsarFator(r: RespostaUsarFator) {
  const novo = r?.item ? normalizar(r.item) : null
  if (novo) {
    const i = itens.value.findIndex((x) => x.id === novo.id)
    if (i >= 0) itens.value[i] = { ...itens.value[i], ...novo }
  }
  simularId.value = null
  aviso.value = avisoDoPdf(r)
}
function aoMudarArquivos(id: string, n: number) {
  const i = itens.value.find((x) => x.id === id)
  if (i) i.arquivos = n
}
// A linha sumiu (excluída aqui ou em outro lugar): a janela dela fecha.
watch(itens, (lista) => {
  if (simularId.value && !lista.some((i) => i.id === simularId.value)) simularId.value = null
  if (fotosId.value && !lista.some((i) => i.id === fotosId.value)) fotosId.value = null
})

// ── + Incluir parceiro (só o administrador): só o nome, em minúsculas (M-985/M-986) ──
const janelaFornecedor = ref(false)
const nomeFornecedor = ref('')
const erroFornecedor = ref<string | null>(null)
const incluindoFornecedor = ref(false)
const campoNomeFornecedor = ref<HTMLInputElement | null>(null)
// Fornecedor novo: as listas da linha (lidas na 1ª vez que abrem) são montadas de novo.
const versaoFornecedores = ref(0)
async function abrirIncluirFornecedor() {
  if (!props.admin) return
  nomeFornecedor.value = ''
  erroFornecedor.value = null
  janelaFornecedor.value = true
  await nextTick()
  campoNomeFornecedor.value?.focus()
}
function fecharIncluirFornecedor() {
  if (!incluindoFornecedor.value) janelaFornecedor.value = false
}
function digitarNomeFornecedor(ev: Event) {
  const el = ev.target as HTMLInputElement
  const ini = el.selectionStart
  const fim = el.selectionEnd
  nomeFornecedor.value = el.value.toLowerCase()
  el.value = nomeFornecedor.value
  if (ini != null && fim != null) el.setSelectionRange(ini, fim)
}
async function incluirFornecedor() {
  const nome = nomeFornecedor.value.trim()
  if (!nome) {
    erroFornecedor.value = 'Digite o nome do parceiro.'
    return
  }
  incluindoFornecedor.value = true
  erroFornecedor.value = null
  try {
    const f = await chamar('/api/financeiro/parceiros', { method: 'POST', body: { nome } })
    janelaFornecedor.value = false
    versaoFornecedores.value++
    toasts.success('Parceiro incluído', `${String(f?.nome ?? nome)} já está na lista do Parceiro.`)
  } catch (e: any) {
    erroFornecedor.value = textoDoErro(e, 'Não foi possível incluir o parceiro. Tente de novo.')
  } finally {
    incluindoFornecedor.value = false
  }
}
function teclaFornecedor(ev: KeyboardEvent) {
  if (ev.key === 'Escape') fecharIncluirFornecedor()
}

// ── Releitura automática (60 s), como a aba Lote ──
const RELEITURA_MS = 60_000
const relendo = ref(false)
let digitacoes = 0
function notarDigitacao() {
  digitacoes++
}
function gravacaoPendente(): boolean {
  return pendentes.size > 0 || gravacoesEmVoo > 0
}
function cursorEmCampo(): boolean {
  if (typeof document === 'undefined') return false
  const el = document.activeElement as HTMLElement | null
  return !!el && (['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) || el.isContentEditable)
}
function janelaOuMenuAberto(): boolean {
  if (simularId.value || fotosId.value || janelaFornecedor.value || menuLayoutAberto.value) return true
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
  if (gravacaoPendente()) return 'gravando'
  return null
}
async function releituraAutomatica(): Promise<string> {
  const pulo = motivoParaPular()
  if (pulo) return pulo
  const antes = { digitacoes, gravacoes: gravacoesIniciadas }
  relendo.value = true
  try {
    const r = await chamar(rotaDaLista())
    if (digitacoes !== antes.digitacoes || gravacoesIniciadas !== antes.gravacoes || gravacaoPendente()
      || cursorEmCampo() || carregando.value || janelaOuMenuAberto()) return 'descartada'
    itens.value = Array.isArray(r) ? r.map(normalizar) : []
    lido.value = true
    falhou.value = false
    return 'relida'
  } catch {
    return 'erro'
  } finally {
    relendo.value = false
  }
}
let releituraTimer: ReturnType<typeof setInterval> | null = null

onMounted(() => {
  try {
    colunasOcultas.value = lerColunasOcultasCotacao(localStorage.getItem(CHAVE_COLUNAS_OCULTAS_COTACAO))
  } catch { /* navegador sem armazenamento: tudo à mostra */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_COLUNAS_OCULTAS_COTACAO, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
  void ler()
  releituraTimer = setInterval(() => { void releituraAutomatica() }, RELEITURA_MS)
  document.addEventListener('input', notarDigitacao, true)
  document.addEventListener('change', notarDigitacao, true)
})
onBeforeUnmount(() => {
  // Saindo da aba ou do departamento: o que esperava a vez grava agora (o PATCH é pelo id da linha).
  gravarAgora()
  if (releituraTimer) clearInterval(releituraTimer)
  releituraTimer = null
  document.removeEventListener('input', notarDigitacao, true)
  document.removeEventListener('change', notarDigitacao, true)
})

// Para o teste (tests/importacao-cotacao-m990.cjs).
defineExpose({ releituraAutomatica, motivoParaPular, ler })
</script>

<template>
  <div ref="raiz" class="space-y-[13px]" data-aba-cotacao>
    <!-- Barra no padrão da sub-aba Compras (tudo com 28px, da esquerda, 8px entre um e outro). -->
    <div class="flex flex-wrap items-center gap-2" data-barra-cotacao>
      <div class="relative flex-1 min-w-[200px] max-w-sm">
        <Search class="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
        <input
          v-model="busca"
          type="search"
          :placeholder="PLACEHOLDER_BUSCA_COTACAO"
          autocomplete="off"
          class="h-7 w-full border rounded pl-7 pr-2 py-0 text-sm bg-background"
          data-campo="busca-cotacao"
        />
      </div>
      <button
        v-if="admin"
        type="button"
        class="btn btn-sm h-7 py-0"
        title="Cadastrar um parceiro novo em Cadastros › Financeiro › Parceiro"
        data-acao="incluir-fornecedor"
        @click="abrirIncluirFornecedor"
      >
        <Plus class="h-4 w-4 mr-1" /> Incluir parceiro
      </button>
      <button
        v-if="podeEditar"
        type="button"
        class="btn btn-sm btn-primary h-7 py-0"
        :disabled="incluindo"
        data-acao="incluir-produto"
        @click="incluirProduto"
      >
        <Plus class="h-4 w-4 mr-1" /> Incluir produto
      </button>
      <!-- Layout ▾: as colunas (o Produto fica sempre), arrastar muda a ordem; "Filtrar" do Parceiro. -->
      <PopoverRoot :open="menuLayoutAberto" @update:open="(v: boolean) => (menuLayoutAberto = v)">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="fornecedorLigado ? CHEIO : ''"
            data-acao="layout-cotacao"
            :data-filtro-ligado="fornecedorLigado ? '1' : undefined"
            :title="fornecedorLigado ? 'Escolher as colunas e filtrar as linhas (há filtro ligado)' : 'Escolher as colunas e filtrar as linhas'"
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
            data-menu-layout-cotacao
            class="z-[70] w-64 max-w-[calc(100vw-16px)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            style="max-height: max(240px, var(--reka-popover-content-available-height))"
          >
            <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
              <button type="button" class="text-primary hover:underline" data-acao="layout-cotacao-marcar-todas" @click="marcarColunas(true)">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-cotacao-limpar" @click="marcarColunas(false)">Limpar</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-cotacao-ordem-original" @click="ordemOriginal()">Ordem original</button>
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
                      :checked="mostra(c.chave)"
                      :data-campo="`layout-cotacao-${c.chave}`"
                      @change="mostrarColuna(c.chave, ($event.target as HTMLInputElement).checked)"
                    />
                    <span class="truncate">{{ c.rotulo }}</span>
                  </label>
                  <button
                    v-if="c.filtro"
                    type="button"
                    class="ml-auto shrink-0 text-[11px] text-primary hover:underline"
                    :class="fornecedorLigado ? 'font-bold' : 'font-medium'"
                    data-filtrar="fornecedor"
                    :aria-expanded="filtroFornecedorAberto ? 'true' : 'false'"
                    @click="filtroFornecedorAberto = !filtroFornecedorAberto"
                  >
                    {{ fornecedorLigado ? 'Filtro ligado' : 'Filtrar' }}
                  </button>
                </div>
                <div
                  v-if="c.filtro && filtroFornecedorAberto"
                  class="mb-1.5 ml-7 mr-1 mt-0.5 rounded border-[0.75px] p-1.5 bg-muted/40"
                  data-caixa-filtro="fornecedor"
                >
                  <ImportacaoCaixas
                    chave="fornecedor"
                    :opcoes="opcoesForn"
                    :desmarcadas="fornecedoresDesmarcados"
                    placeholder-busca="Buscar parceiro…"
                    @update:desmarcadas="(v: string[]) => (fornecedoresDesmarcados = v)"
                  />
                </div>
              </div>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <span class="text-xs text-muted-foreground" data-contagem-cotacao>{{ contagem }}</span>
    </div>

    <div v-if="aviso" class="text-sm text-destructive flex items-center gap-2" data-aviso-cotacao>
      <AlertCircle class="size-3.5 shrink-0" /> {{ aviso }}
      <button
        type="button"
        class="inline-flex items-center rounded hover:opacity-70"
        title="Fechar o aviso"
        aria-label="Fechar o aviso"
        data-acao="fechar-aviso-cotacao"
        @click="aviso = null"
      >
        <X class="size-3.5" />
      </button>
    </div>

    <div class="moldura-cotacao border-[0.75px] rounded overflow-auto" data-moldura-cotacao>
      <table class="tabela-padrao tabela-cotacao text-xs border-collapse">
        <thead class="thead-fixo">
          <tr>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              :style="largura(c.largura)"
              :data-coluna="c.chave"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
            <th v-if="podeExcluir" class="col-lixeira" aria-label="Excluir" data-coluna="lixeira"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="mensagem">
            <td :colspan="totalColunas" class="text-muted-foreground" data-mensagem-cotacao>
              <div class="sticky left-0 w-fit px-2 py-3">
                <template v-if="mensagem === 'carregando'">Carregando…</template>
                <template v-else-if="mensagem === 'falhou'">Não foi possível ler a cotação.</template>
                <template v-else-if="mensagem === 'vazio'">{{ VAZIO_COTACAO }}</template>
                <template v-else>
                  {{ VAZIO_FILTRO_COTACAO }}
                  <button type="button" class="ml-1 underline hover:text-foreground" data-acao="limpar-filtro-cotacao" @click="limparFiltro">Limpar filtro</button>
                </template>
              </div>
            </td>
          </tr>
          <template v-for="item in linhas" :key="item.id">
            <tr
              :data-item="item.id"
              :data-linha-de="item.id"
              @focusin="entrarNaLinha(item.id)"
              @focusout="sairDaLinha(item.id, $event)"
            >
              <template v-for="c in colunasVisiveis" :key="c.chave">
                <td v-if="c.chave === 'produto'" data-celula="produto">
                  <input
                    v-texto="item.produto ?? ''"
                    type="text"
                    class="cot-campo"
                    placeholder="nome do produto"
                    autocomplete="off"
                    :disabled="!podeEditar"
                    :title="item.produto || undefined"
                    :aria-label="`Produto ${item.produto || ''}`.trim()"
                    :data-campo-produto="item.id"
                    @input="digitarTexto(item, 'produto', $event)"
                    @change="sairTexto(item, 'produto')"
                    @keydown.enter="enter"
                  />
                </td>
                <td v-else-if="c.chave === 'descricao'" data-celula="descricao">
                  <div class="desc-celula">
                    <button
                      type="button"
                      class="desc-setinha"
                      :title="abertas.includes(item.id) ? 'Fechar a descrição' : 'Abrir a descrição'"
                      :aria-label="abertas.includes(item.id) ? 'Fechar a descrição' : 'Abrir a descrição'"
                      :data-setinha="item.id"
                      :data-aberta="abertas.includes(item.id) ? '1' : undefined"
                      @click="alternarDescricao(item.id)"
                    >
                      <component :is="abertas.includes(item.id) ? ChevronDown : ChevronRight" class="size-3.5" />
                    </button>
                    <span class="desc-texto" :title="item.descricao || undefined" data-descricao-curta>{{ item.descricao || '—' }}</span>
                  </div>
                </td>
                <td v-else-if="c.chave === 'moq'" data-celula="moq">
                  <input
                    v-texto="textoNumero(item, 'moq')"
                    type="text"
                    inputmode="numeric"
                    class="cot-campo"
                    placeholder="—"
                    autocomplete="off"
                    :disabled="!podeEditar"
                    aria-label="MOQ"
                    :data-campo-moq="item.id"
                    @focus="entrarNumero(item, 'moq')"
                    @input="digitarNumero(item, 'moq', $event)"
                    @change="sairNumero(item, 'moq', $event)"
                    @keydown.enter="enter"
                  />
                </td>
                <td v-else-if="c.chave === 'valor_usd'" data-celula="valor_usd">
                  <input
                    v-texto="textoNumero(item, 'valor_usd')"
                    type="text"
                    inputmode="decimal"
                    class="cot-campo"
                    placeholder="—"
                    autocomplete="off"
                    :disabled="!podeEditar"
                    aria-label="Valor USD"
                    :data-campo-usd="item.id"
                    @focus="entrarNumero(item, 'valor_usd')"
                    @input="digitarNumero(item, 'valor_usd', $event)"
                    @change="sairNumero(item, 'valor_usd', $event)"
                    @keydown.enter="enter"
                  />
                </td>
                <td v-else-if="c.chave === 'fator'" data-celula="fator">
                  <div class="fator-celula">
                    <span data-fator>{{ textoFator(item.fator) }}</span>
                    <button
                      v-if="podeSimular(item)"
                      type="button"
                      class="link-simular text-primary hover:underline"
                      :title="`Simular o fator de ${item.produto || 'produto'}`"
                      data-acao="simular"
                      @click="abrirSimular(item)"
                    >Simular</button>
                  </div>
                </td>
                <td v-else-if="c.chave === 'valor_brl'" data-celula="valor_brl">
                  <input
                    v-texto="textoNumero(item, 'valor_brl')"
                    type="text"
                    inputmode="decimal"
                    class="cot-campo"
                    placeholder="—"
                    autocomplete="off"
                    :disabled="!podeEditar"
                    aria-label="Valor R$ (preço base)"
                    title="O preço base: o fator não mexe nele"
                    :data-campo-brl="item.id"
                    @focus="entrarNumero(item, 'valor_brl')"
                    @input="digitarNumero(item, 'valor_brl', $event)"
                    @change="sairNumero(item, 'valor_brl', $event)"
                    @keydown.enter="enter"
                  />
                </td>
                <td v-else-if="c.chave === 'fotos'" data-celula="fotos">
                  <button
                    type="button"
                    class="link-fotos text-primary hover:underline"
                    :title="`Fotos de ${item.produto || 'produto'}`"
                    data-acao="fotos"
                    @click="abrirFotos(item)"
                  >{{ textoFotos(item.arquivos) }}</button>
                </td>
                <td v-else-if="c.chave === 'fornecedor'" data-celula="fornecedor">
                  <ImportacaoFornecedor
                    :key="`${item.id}-${versaoFornecedores}`"
                    :valor="item.fornecedor_id"
                    :nome="item.fornecedor_nome"
                    :api="chamar"
                    :desligado="!podeEditar"
                    rotulo="Parceiro"
                    compacto
                    @escolher="(f: Fornecedor) => escolherFornecedor(item, f)"
                  />
                </td>
              </template>
              <td v-if="podeExcluir" class="col-lixeira">
                <button
                  type="button"
                  class="text-muted-foreground hover:text-destructive"
                  :title="`Excluir ${item.produto || 'produto'}`"
                  data-acao="excluir-item"
                  @click="excluir(item)"
                >
                  <Trash2 class="size-3" />
                </button>
              </td>
            </tr>
            <!-- A linha da Descrição (a setinha abre e fecha): o texto inteiro, que se edita aqui. -->
            <tr
              v-if="abertas.includes(item.id)"
              class="linha-descricao"
              :data-descricao-de="item.id"
              :data-linha-de="item.id"
              @focusin="entrarNaLinha(item.id)"
              @focusout="sairDaLinha(item.id, $event)"
            >
              <td :colspan="totalColunas">
                <textarea
                  v-if="podeEditar"
                  v-texto="item.descricao ?? ''"
                  rows="3"
                  class="desc-campo"
                  placeholder="Descrição do produto"
                  aria-label="Descrição"
                  :data-campo-descricao="item.id"
                  @input="digitarTexto(item, 'descricao', $event)"
                  @change="sairTexto(item, 'descricao')"
                ></textarea>
                <div v-else class="desc-leitura" data-descricao-leitura>{{ item.descricao || '—' }}</div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>

    <ImportacaoSimularFator
      v-if="itemSimular"
      :key="`simular-${itemSimular.id}`"
      :item="itemSimular"
      :departamento="categoria"
      :pode-editar="podeEditar"
      :api="chamar"
      @usado="aoUsarFator"
      @fechar="simularId = null"
    />
    <ImportacaoCotacaoFotos
      v-if="itemFotos"
      :key="`fotos-${itemFotos.id}`"
      :item="itemFotos"
      :departamento="categoria"
      :pode-editar="podeEditar"
      :api="chamar"
      @arquivos="(n: number) => aoMudarArquivos(itemFotos!.id, n)"
      @fechar="fotosId = null"
    />

    <!-- + Incluir parceiro: só o nome (o resto se completa em Cadastros › Financeiro › Parceiro). -->
    <Teleport v-if="janelaFornecedor" to="body">
      <div class="fixed inset-0 z-[80] flex items-center justify-center bg-black/40 p-4" @click.self="fecharIncluirFornecedor" @keydown="teclaFornecedor">
        <div role="dialog" aria-modal="true" aria-labelledby="incluir-fornecedor-titulo" class="janela-fornecedor rounded-lg bg-background shadow-xl" data-janela-fornecedor>
          <div class="flex items-start justify-between gap-3 border-b px-4 py-3">
            <h3 id="incluir-fornecedor-titulo" class="text-sm font-semibold">Incluir parceiro</h3>
            <button
              type="button"
              class="text-muted-foreground hover:text-foreground"
              title="Fechar"
              aria-label="Fechar"
              :disabled="incluindoFornecedor"
              @click="fecharIncluirFornecedor"
            >
              <X class="size-4" />
            </button>
          </div>
          <form class="px-4 py-3" @submit.prevent="incluirFornecedor">
            <label class="block text-xs">
              <span class="text-muted-foreground">Nome *</span>
              <input
                ref="campoNomeFornecedor"
                :value="nomeFornecedor"
                type="text"
                autocomplete="off"
                class="mt-1 h-8 w-full rounded border bg-background px-2 text-xs"
                :disabled="incluindoFornecedor"
                data-campo="nome-fornecedor"
                @input="digitarNomeFornecedor"
              />
              <span class="mt-1 block text-[11px] text-muted-foreground">Fica em letras minúsculas. O resto se completa em Cadastros › Financeiro › Parceiro.</span>
            </label>
            <div v-if="erroFornecedor" class="mt-2 text-xs text-destructive" role="alert" data-erro-fornecedor>{{ erroFornecedor }}</div>
            <div class="mt-3 flex justify-end gap-2">
              <button type="button" class="janela-botao" :disabled="incluindoFornecedor" @click="fecharIncluirFornecedor">Cancelar</button>
              <button type="submit" class="janela-botao janela-principal" :disabled="incluindoFornecedor" data-acao="confirmar-fornecedor">Incluir</button>
            </div>
          </form>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
/* A moldura da tabela rola por dentro a partir de 1024px, com o cabeçalho parado (como o Resumo). */
@media (min-width: 1024px) {
  .moldura-cotacao {
    max-height: max(240px, calc(100vh - 290px));
  }
}
/* Cor, letra, centro, traço e linha com o mouse vêm da .tabela-padrao (Produto à esquerda: a 1ª
 * coluna). Aqui só larguras, recuo, os campos e o cabeçalho parado. */
.tabela-cotacao {
  width: auto;
  min-width: 100%;
}
.tabela-cotacao th,
.tabela-cotacao td {
  padding: 2px 6px;
  vertical-align: middle;
}
.tabela-cotacao th:first-child,
.tabela-cotacao > tbody > tr:not(.linha-descricao) > td:first-child {
  padding-left: 8px;
}
.tabela-cotacao > tbody > tr {
  height: 34px;
}
.thead-fixo {
  position: sticky;
  top: 0;
  z-index: 20;
}
.col-lixeira {
  width: 32px;
  min-width: 32px;
}
/* Campos da linha como texto simples (sem fundo nem borda); a caixinha só aparece no foco. A letra e o
 * alinhamento são os da célula (12px, no centro; o Produto à esquerda). */
.cot-campo {
  width: 100%;
  border: 0;
  background: transparent;
  padding: 2px 3px;
  font-size: inherit;
  color: inherit;
  text-align: inherit;
}
.cot-campo:focus {
  outline: 1px solid hsl(var(--primary));
  background: hsl(var(--background));
}
.cot-campo:disabled {
  cursor: not-allowed;
  opacity: 1;
  background: transparent;
}
.cot-campo::placeholder {
  color: hsl(var(--muted-foreground));
}
/* Descrição: a setinha e o começo do texto, numa linha só. */
.desc-celula {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  text-align: left;
}
.desc-setinha {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 4px;
  color: hsl(var(--muted-foreground));
}
.desc-setinha:hover {
  background-color: hsl(var(--muted));
  color: hsl(var(--foreground));
}
.desc-texto {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  width: 0;
  flex: 1 1 auto;
}
.linha-descricao > td {
  padding: 6px 8px 8px 34px;
  background-color: hsl(var(--muted) / 0.35);
  border-bottom: 1px solid rgb(229, 231, 235);
}
.desc-campo {
  width: 100%;
  max-width: 720px;
  padding: 6px 8px;
  font-size: 12px;
  line-height: 1.4;
  border: 0.75px solid rgb(229, 231, 235);
  border-radius: 4px;
  background-color: hsl(var(--background));
  resize: vertical;
}
.desc-campo:focus {
  outline: 1px solid hsl(var(--primary));
  border-color: hsl(var(--primary));
}
.desc-leitura {
  max-width: 720px;
  font-size: 12px;
  white-space: pre-wrap;
  text-align: left;
}
/* Fator e o link "Simular" lado a lado. */
.fator-celula {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
/* Os links da linha na cor de letra do tema (text-primary; no Amarelo, o escuro de ler). */
.link-simular,
.link-fotos {
  font-weight: 500;
  text-underline-offset: 2px;
  cursor: pointer;
}
.link-fotos {
  min-width: 24px;
}
.janela-fornecedor {
  width: 100%;
  max-width: 420px;
  color: hsl(var(--foreground));
}
.janela-botao {
  height: 30px;
  padding: 0 12px;
  font-size: 12px;
  border: 1px solid hsl(var(--border));
  border-radius: 6px;
  background-color: hsl(var(--background));
}
.janela-principal {
  border-color: hsl(var(--primary));
  background-color: hsl(var(--primary));
  color: hsl(var(--primary-foreground));
  font-weight: 600;
}
.janela-botao:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
