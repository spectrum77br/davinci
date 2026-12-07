// M-550 (Harry 06/12/2026, pedido do dono; regra 18 do PADRAO-ESTETICO): a peça comum do incluir/
// excluir "como Estoque › Produtos" — a seleção das linhas, a lixeira, os botões extras (Arquivar,
// Inativar…), o contador, a janela "Excluir selecionados" e o resultado com os recusados. Cada tela
// usa a peça no seu próprio pedido; o desenho fica em components/SelecaoLoteBarra.vue (a barra e a
// janela) e components/SelecaoLoteResultado.vue (o aviso do fim). O "+ Incluir" é da tela.
//
// O contrato (o que a tela passa):
//  - `itens`: as linhas VISÍVEIS (busca, filtro, aba e página de agora); `total`: quantas há com a
//    busca e o filtro de agora (padrão: as visíveis); `singular`, `plural`, `genero` ('o' | 'a');
//  - `limparAo`: o que limpa a seleção quando muda (busca, filtro, aba, sub-aba, página). O botão
//    Atualizar chama `limpar()` antes de reler; a releitura depois de uma ação NÃO limpa;
//  - `guardarEntrePaginas`: como o Estoque — a página que muda não tira as marcadas (não ponha a
//    página no `limparAo`); sem ele, só fica marcado o que está na tela;
//  - `excluir` e `extras`: cada um com `pode` (permissão; sem ela o botão fica desligado com a
//    `dica`, ex. "Só administrador"; sem nenhuma, as caixinhas também) e o jeito de fazer: `lote`
//    (a rota de lote: { excluidos | feitos, recusados }) ou, sem rota de lote, `umPorUm` (a exclusão
//    de hoje, item por item). O `detalhe` opcional (ex. "em uso em 3 produtos") chega antes de ligar
//    o botão; a confirmação extra por item de hoje só vai quando o `detalheVisto` daquele item é
//    true. `podeConfirmar` é a condição extra da tela (ex. o campo de confirmação preenchido);
//  - `aoTerminar`: a releitura da lista depois da ação.
// Nunca vai ao servidor linha que não esteja marcada e listada na janela; até 1.000 de uma vez
// (acima, recusa todas sem chamar ninguém). Os que passam saem da seleção; os recusados ficam.
import { computed, markRaw, reactive, ref, shallowRef, toValue, watch, type MaybeRefOrGetter, type WatchSource } from 'vue'

export const LIMITE_LOTE = 1000
export const MOTIVO_LIMITE_LOTE = 'Mais de 1.000 de uma vez. Marque menos e tente de novo.'
export const MOTIVO_FALHA_LOTE = 'Não deu para concluir agora. Tente de novo.'

export type GeneroLote = 'o' | 'a'
export type IdLote = string | number
export type RecusaLote = { id: string; nome: string; motivo: string }
// A resposta das rotas de lote (services/excluir_varios.py): os ids que passaram e os recusados.
export type RespostaLote = {
  excluidos?: IdLote[]
  feitos?: IdLote[]
  recusados?: Array<{ id: IdLote; nome?: string | null; motivo?: string | null }>
}
export type AcaoLote<T> = {
  chave: string // 'excluir', 'arquivar', 'inativar'…
  rotulo: string // o botão da barra (na lixeira, a dica dela)
  titulo?: string // o título da janela (padrão: "<rótulo> selecionados")
  frase?: (itens: T[]) => string // a pergunta da janela
  botao?: string // o botão da janela (padrão: o rótulo)
  verbo?: string // a raiz do resultado: 'excluíd' → "2 excluídas"; 'arquivad', 'removid'…
  icone?: unknown // o símbolo do botão extra (lucide), opcional
  pode?: MaybeRefOrGetter<boolean> // a permissão (padrão: pode)
  dica?: string // a dica do botão desligado por falta de permissão
  podeConfirmar?: () => boolean // a condição extra da tela para ligar o botão da janela
  detalhe?: (itens: T[]) => Promise<Record<string, string> | null | undefined>
  lote?: (ids: string[]) => Promise<RespostaLote | null | undefined>
  umPorUm?: (item: T, ctx: { detalheVisto: boolean }) => Promise<unknown>
  andamento?: boolean // "Excluindo N de M…" no modo item por item
}
export type ResultadoLote = { chave: string; verbo: string; feitos: string[]; recusados: RecusaLote[] }

export type OpcoesSelecaoLote<T> = {
  itens: MaybeRefOrGetter<T[]>
  idDe: (t: T) => IdLote
  nomeDe: (t: T) => string
  singular: string
  plural: string
  genero?: GeneroLote
  total?: MaybeRefOrGetter<number>
  limparAo?: WatchSource[]
  guardarEntrePaginas?: boolean
  excluir?: Omit<AcaoLote<T>, 'chave' | 'rotulo'> & { rotulo?: string }
  extras?: AcaoLote<T>[]
  aoTerminar?: (r: ResultadoLote) => unknown
}

// ---------------------------------------------------------------- textos
export function numeroLote(n: number): string {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, '.')
}

// "3 cores · 0 selecionadas", "1 cor · 1 selecionada".
export function contadorLote(total: number, marcados: number, singular: string, plural: string, genero: GeneroLote = 'o'): string {
  const linhas = `${numeroLote(total)} ${total === 1 ? singular : plural}`
  return `${linhas} · ${numeroLote(marcados)} selecionad${genero}${marcados === 1 ? '' : 's'}`
}

// "2 excluídas." ou "2 excluídas; 1 recusada:" (a lista dos recusados vem embaixo).
export function resultadoLoteTexto(r: { feitos: string[]; recusados: RecusaLote[] }, verbo = 'excluíd', genero: GeneroLote = 'o'): string {
  const n = r.feitos.length
  const saiu = `${numeroLote(n)} ${verbo}${genero}${n === 1 ? '' : 's'}`
  const m = r.recusados.length
  return m ? `${saiu}; ${numeroLote(m)} recusad${genero}${m === 1 ? '' : 's'}:` : `${saiu}.`
}

// A frase da recusa que o servidor mandou (a mesma da exclusão de um item de hoje).
export function erroLote(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && !Array.isArray(d)) {
    const t = d.message || d.mensagem || d.code
    if (t) return String(t)
  }
  if (typeof d === 'string' && d.trim()) return d
  return MOTIVO_FALHA_LOTE
}

// ---------------------------------------------------------------- a ação (lote ou item por item)
export async function rodarAcaoLote<T>(
  acao: AcaoLote<T>,
  itens: T[],
  o: {
    idDe: (t: T) => IdLote
    nomeDe: (t: T) => string
    detalhes?: Record<string, string> | null
    aoAndar?: (feitas: number) => void
  },
): Promise<{ feitos: string[]; recusados: RecusaLote[] }> {
  const ids = itens.map((t) => String(o.idDe(t)))
  const nomes = new Map(itens.map((t, i) => [ids[i], o.nomeDe(t)]))
  const recusa = (id: string, motivo: string, nome?: string | null): RecusaLote => ({ id, nome: nomes.get(id) || nome || id, motivo })
  if (ids.length > LIMITE_LOTE) return { feitos: [], recusados: ids.map((id) => recusa(id, MOTIVO_LIMITE_LOTE)) }
  if (acao.lote) {
    try {
      const r: RespostaLote = (await acao.lote(ids)) ?? {}
      const pedidos = new Set(ids)
      // Só valem os ids que a janela mandou; quem não voltou em nenhuma lista conta como recusado.
      const feitos = [...new Set((r.feitos ?? r.excluidos ?? []).map(String))].filter((id) => pedidos.has(id))
      const vistos = new Set(feitos)
      const recusados: RecusaLote[] = []
      for (const x of r.recusados ?? []) {
        const id = String(x.id)
        if (!pedidos.has(id) || vistos.has(id)) continue
        vistos.add(id)
        recusados.push(recusa(id, x.motivo || MOTIVO_FALHA_LOTE, x.nome))
      }
      for (const id of ids) if (!vistos.has(id)) recusados.push(recusa(id, MOTIVO_FALHA_LOTE))
      o.aoAndar?.(ids.length)
      return { feitos, recusados }
    } catch (e) {
      return { feitos: [], recusados: ids.map((id) => recusa(id, erroLote(e))) }
    }
  }
  if (!acao.umPorUm) return { feitos: [], recusados: ids.map((id) => recusa(id, MOTIVO_FALHA_LOTE)) }
  const feitos: string[] = []
  const recusados: RecusaLote[] = []
  for (let i = 0; i < itens.length; i++) {
    const id = ids[i]
    try {
      await acao.umPorUm(itens[i], { detalheVisto: !!o.detalhes?.[id] })
      feitos.push(id)
    } catch (e) {
      recusados.push(recusa(id, erroLote(e)))
    }
    o.aoAndar?.(i + 1)
  }
  return { feitos, recusados }
}

// ---------------------------------------------------------------- a peça
export function useSelecaoLote<T>(o: OpcoesSelecaoLote<T>) {
  const genero: GeneroLote = o.genero ?? 'o'
  const idDe = (t: T) => String(o.idDe(t))
  const itens = computed<T[]>(() => toValue(o.itens) ?? [])
  // markRaw: as ações (com o símbolo do botão e a permissão) não viram reativas dentro da peça.
  const excluir: AcaoLote<T> | null = o.excluir
    ? markRaw({ chave: 'excluir', rotulo: 'Excluir', verbo: 'excluíd', ...o.excluir })
    : null
  const extras: AcaoLote<T>[] = markRaw((o.extras ?? []).map((a) => markRaw({ ...a })))
  const podeUsar = (a: AcaoLote<T> | null) => !!a && toValue(a.pode ?? true) !== false
  // Sem nenhuma das permissões, as caixinhas também ficam desligadas.
  const podeMarcar = computed(() => podeUsar(excluir) || extras.some((a) => podeUsar(a)))

  // Os marcados: id → linha (a linha guardada mostra o nome na janela quando está em outra página).
  const marcados = shallowRef<Map<string, T>>(new Map())
  const selecionados = computed<T[]>(() =>
    o.guardarEntrePaginas ? [...marcados.value.values()] : itens.value.filter((t) => marcados.value.has(idDe(t))),
  )
  const marcado = (t: T) => marcados.value.has(idDe(t))
  const todosMarcados = computed(() => itens.value.length > 0 && itens.value.every((t) => marcado(t)))

  function alternar(t: T) {
    if (!podeMarcar.value) return
    const m = new Map(marcados.value)
    if (m.has(idDe(t))) m.delete(idDe(t))
    else m.set(idDe(t), t)
    marcados.value = m
  }
  // "Selecionar todos": marca as linhas visíveis; com todas marcadas, desmarca as visíveis.
  function alternarTodos() {
    if (!podeMarcar.value) return
    const m = new Map(marcados.value)
    const todos = todosMarcados.value
    for (const t of itens.value) {
      if (todos) m.delete(idDe(t))
      else m.set(idDe(t), t)
    }
    marcados.value = m
  }
  function limpar() {
    if (marcados.value.size) marcados.value = new Map()
  }
  // A lista mudou (filtro da tela, releitura, linha que saiu): sem guardar entre páginas, só fica
  // marcado o que está na tela; com guardar, a linha marcada pega a versão nova.
  watch(itens, (lista) => {
    if (!marcados.value.size) return
    const naTela = new Map(lista.map((t) => [idDe(t), t]))
    const m = new Map<string, T>()
    for (const [id, t] of marcados.value) {
      if (naTela.has(id)) m.set(id, naTela.get(id) as T)
      else if (o.guardarEntrePaginas) m.set(id, t)
    }
    marcados.value = m
  })
  if (o.limparAo?.length) watch(o.limparAo, () => limpar(), { deep: true })

  const total = computed(() => (o.total === undefined ? itens.value.length : Number(toValue(o.total)) || 0))
  const contador = computed(() => contadorLote(total.value, selecionados.value.length, o.singular, o.plural, genero))

  // ---------------------------------------------------------------- a janela
  const janelaAcao = shallowRef<AcaoLote<T> | null>(null)
  const janelaItens = shallowRef<T[]>([])
  const detalhes = ref<Record<string, string> | null>(null)
  const detalheErro = ref<string | null>(null)
  const rodando = ref(false)
  const feitas = ref(0)
  const resultado = shallowRef<ResultadoLote | null>(null) // o aviso do fim (SelecaoLoteResultado)
  let pedidoDetalhe = 0

  const detalheChegou = computed(() => !janelaAcao.value?.detalhe || detalhes.value !== null)
  const podeConfirmar = computed(() => {
    const a = janelaAcao.value
    if (!a || rodando.value || !janelaItens.value.length || !podeUsar(a) || !detalheChegou.value) return false
    return a.podeConfirmar ? !!a.podeConfirmar() : true
  })
  const titulo = computed(() => {
    const a = janelaAcao.value
    return a ? a.titulo ?? `${a.rotulo} selecionad${genero}s` : ''
  })
  const frase = computed(() => {
    const a = janelaAcao.value
    const l = janelaItens.value
    if (!a || !l.length) return ''
    if (a.frase) return a.frase(l)
    const alvo = l.length === 1 ? `${genero} ${o.singular} marcad${genero}` : `${genero}s ${numeroLote(l.length)} ${o.plural} marcad${genero}s`
    return `${a.rotulo} ${alvo}?`
  })
  const textoBotao = computed(() => janelaAcao.value?.botao ?? janelaAcao.value?.rotulo ?? '')
  const nomeDe = (t: T) => o.nomeDe(t)
  const detalheDe = (t: T) => detalhes.value?.[idDe(t)] ?? ''

  async function abrir(a: AcaoLote<T> | null) {
    if (!a || !podeUsar(a) || !selecionados.value.length || rodando.value) return
    janelaAcao.value = a
    janelaItens.value = [...selecionados.value] // exatamente o que a janela lista
    detalhes.value = null
    detalheErro.value = null
    feitas.value = 0
    resultado.value = null
    if (!a.detalhe) return
    const pedido = ++pedidoDetalhe
    try {
      const d = await a.detalhe(janelaItens.value)
      if (pedido === pedidoDetalhe && janelaAcao.value === a) detalhes.value = d ?? {}
    } catch (e) {
      if (pedido === pedidoDetalhe && janelaAcao.value === a) detalheErro.value = erroLote(e)
    }
  }
  function fechar() {
    if (rodando.value) return
    pedidoDetalhe++
    janelaAcao.value = null
    janelaItens.value = []
    detalhes.value = null
    detalheErro.value = null
  }

  // ---------------------------------------------------------------- o resultado
  const textoResultado = computed(() =>
    resultado.value ? resultadoLoteTexto(resultado.value, resultado.value.verbo, genero) : '',
  )
  function fecharResultado() {
    resultado.value = null
  }

  async function confirmar() {
    const a = janelaAcao.value
    if (!a || !podeConfirmar.value) return
    const lista = janelaItens.value
    rodando.value = true
    feitas.value = 0
    let r: { feitos: string[]; recusados: RecusaLote[] }
    try {
      r = await rodarAcaoLote(a, lista, { idDe: o.idDe, nomeDe: o.nomeDe, detalhes: detalhes.value, aoAndar: (n) => (feitas.value = n) })
    } finally {
      rodando.value = false
    }
    fechar()
    // Os que passaram saem da seleção; os recusados continuam marcados.
    const sairam = new Set(r.feitos)
    const m = new Map([...marcados.value].filter(([id]) => !sairam.has(id)))
    const recusados = lista.filter((t) => !sairam.has(idDe(t)))
    for (const t of recusados) m.set(idDe(t), t)
    marcados.value = m
    resultado.value = { chave: a.chave, verbo: a.verbo ?? 'excluíd', ...r }
    try {
      await o.aoTerminar?.(resultado.value)
    } finally {
      // A releitura não limpa os recusados (se a tela esvaziou a lista para reler, volta a marcar).
      const naTela = new Map(itens.value.map((t) => [idDe(t), t]))
      const m2 = new Map(marcados.value)
      for (const t of recusados) {
        const id = idDe(t)
        if (naTela.has(id)) m2.set(id, naTela.get(id) as T)
        else if (o.guardarEntrePaginas) m2.set(id, t)
      }
      marcados.value = m2
    }
  }

  return reactive({
    singular: o.singular,
    plural: o.plural,
    genero,
    idDe,
    excluir,
    extras,
    itens,
    total,
    contador,
    podeUsar,
    podeMarcar,
    selecionados,
    todosMarcados,
    marcado,
    alternar,
    alternarTodos,
    limpar,
    // a janela
    janelaAcao,
    janelaItens,
    detalhes,
    detalheErro,
    detalheChegou,
    rodando,
    feitas,
    podeConfirmar,
    titulo,
    frase,
    textoBotao,
    nomeDe,
    detalheDe,
    abrir,
    fechar,
    confirmar,
    // o fim
    resultado,
    textoResultado,
    fecharResultado,
  })
}

export type SelecaoLote<T = any> = ReturnType<typeof useSelecaoLote<T>>
