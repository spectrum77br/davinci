// M-550 (Harry 06/12/2026, pedido do dono; regra 18 do PADRAO-ESTETICO): a peça comum do incluir/
// excluir "como Estoque › Produtos" — a seleção das linhas (tabela, cartões ou lista), a lixeira, os
// botões extras (Arquivar, Inativar…), o contador, a janela "Excluir selecionados" e o resultado
// com os recusados. Cada tela usa a peça no seu próprio pedido (M-551 a M-580). O desenho fica em
// components/SelecaoLoteBarra.vue (a barra e a janela), SelecaoLoteCaixa.vue (a caixinha da linha
// ou do cartão) e SelecaoLoteResultado.vue (o aviso do fim). O "+ Incluir" é da tela. O servidor:
// apps/api/app/services/excluir_varios.py. COMO USAR (com exemplo): components/SelecaoLote.LEIAME.md.
//
// O contrato (o que a tela passa):
//  - `itens`: as linhas VISÍVEIS (busca, filtro, aba e página de agora); `total`: quantas há com a
//    busca e o filtro de agora (padrão: as visíveis); `singular`, `plural`, `genero` ('o' | 'a');
//  - `limparAo`: o que a pessoa troca e limpa a seleção (busca, filtro, aba, sub-aba, página). O
//    botão Atualizar chama `limpar()` antes de reler; a releitura depois de uma ação NÃO limpa;
//  - `guardarEntrePaginas`: como o Estoque — a marcada que sai da tela continua marcada e vai na
//    janela (não ponha a página no `limparAo`); sem ele, só conta e só vai o que está na tela;
//  - `excluir` e `extras` (lista, ou função/ref que devolve a lista: "Inativar" vira "Ativar" na
//    aba das inativas): cada um com `pode` (sem a permissão, desligado com a `dica`, ex. "Só
//    administrador"; sem nenhuma, as caixinhas também — ou `podeMarcar` da tela) e o jeito de
//    fazer: `lote` (a rota de lote), `umPorUm` (sem rota de lote: a ação de hoje, item por item) ou
//    `executar` (a tela faz tudo, ex. um pedido por grupo). `detalhe` (opcional, do servidor: "em
//    uso em 3 produtos"): o botão só liga depois que ele chega. A confirmação extra por item de hoje
//    só vai para o item cujo detalhe a janela mostrou (`confirmados` + `vistos`, o texto mostrado, no
//    lote; `detalheVisto` no item por item) — nunca para o item cuja consulta falhou (o motivo
//    aparece, mas com `falhou`). `podeConfirmar`: a condição extra da tela (campo de confirmação,
//    menu de destino); `resposta`: a chave dos que passaram, se não for a padrão;
//  - `aoTerminar`: a releitura da lista depois da ação.
// Nunca vai ao servidor linha que não esteja marcada e listada na janela (se a seleção perde uma
// linha com a janela aberta, a janela fecha); até 1.000 de uma vez
// (acima, a janela avisa e o botão não liga; chamada direta recusa todas sem chamar ninguém). Os que
// passam saem da seleção; os recusados ficam marcados.
import {
  computed,
  markRaw,
  nextTick,
  reactive,
  ref,
  shallowRef,
  toValue,
  watch,
  type MaybeRefOrGetter,
  type WatchSource,
} from 'vue'

export const LIMITE_LOTE = 1000
export const MOTIVO_LIMITE_LOTE = 'Mais de 1.000 de uma vez. Marque menos e tente de novo.'
export const MOTIVO_FALHA_LOTE = 'Não deu para concluir agora. Tente de novo.'
// A rota de lote que não conhece o "só conferir" (mesma frase do servidor, MOTIVO_SEM_CONFERENCIA).
export const MOTIVO_SEM_CONFERIR = 'Esta tela não tem a conferência por item.'
// As recusas que chegam só com o código (as permissões do servidor). Mesmas frases em
// apps/api/app/services/excluir_varios.py (FRASES_CODIGO).
export const FRASES_LOTE: Record<string, string> = {
  admin_only: 'Só administrador.',
  owner_only: 'Só o dono da conta.',
  forbidden: 'Sem permissão.',
  unauthenticated: 'A sessão acabou. Entre de novo.',
  not_active: 'Usuário sem acesso.',
  not_found: 'Não encontrado.',
}

export type GeneroLote = 'o' | 'a'
export type IdLote = string | number
export type RecusaLote = { id: string; nome: string; motivo: string }
// O detalhe de um item: o texto que a janela mostra ao lado do nome, ou um objeto da tela (o texto
// em `texto`; o resto, ex. o centro de custo e o número de produtos, para o conteúdo da janela).
// `falhou: true` = a consulta daquele item não deu (o texto é o motivo): a janela mostra, mas ele
// NUNCA vale como a confirmação extra do item (não vai em `confirmados`).
export type DetalheLote = string | ({ texto?: string | null; falhou?: boolean } & Record<string, unknown>)
export type DetalhesLote = Record<string, DetalheLote>
type ItemResposta = { id: IdLote; nome?: string | null; motivo?: string | null }
// A resposta das rotas de lote (services/excluir_varios.py): os ids que passaram (`excluidos`,
// `feitos` ou a chave do extra: "arquivados", "inativados"…), os recusados, as notas dos que
// passaram ("já estava inativa") e uma frase opcional do fim ("1 produto foi para teste E").
export type RespostaLote = {
  excluidos?: IdLote[]
  feitos?: IdLote[]
  recusados?: ItemResposta[]
  notas?: ItemResposta[]
  mensagem?: string | null
  [chave: string]: unknown
}
export type FimLote = { feitos: string[]; recusados: RecusaLote[]; notas: RecusaLote[]; mensagem?: string }
export type ContextoLote = {
  detalhes: DetalhesLote | null
  confirmados: string[] // os ids marcados cujo detalhe a janela mostrou (sem os que falharam)
  vistos: Record<string, string> // id confirmado → o texto do detalhe que a janela mostrou
  aoAndar: (feitas: number, total?: number) => void // o "N de M" (o `executar` conta como quiser)
}
export type AcaoLote<T> = {
  chave: string // 'excluir', 'arquivar', 'inativar'…
  rotulo: string // o verbo do botão ('Excluir', 'Arquivar'); na lixeira, a dica dela
  // o título da janela (padrão: "<rótulo> selecionados/as"). M-828 (13/12/2026): também uma função dos
  // itens da janela ("Excluir 3 linhas do Resumo?").
  titulo?: string | ((itens: T[]) => string)
  frase?: (itens: T[], detalhes: DetalhesLote | null) => string // a frase da janela
  lista?: boolean // os nomes marcados embaixo da frase (padrão: sim; não, se a frase já os diz)
  botao?: string | ((itens: T[]) => string) // o botão da janela (padrão: o rótulo); M-828: ou função ("Excluir 3")
  verbo?: string // a raiz do resultado: 'excluíd' → "2 excluídas" (padrão: do rótulo)
  // A chave dos que passaram na resposta da rota (padrão: 'feitos', 'excluidos' ou o verbo sem
  // acento + "os": 'arquivados', 'inativados'). Nenhuma outra lista conta como feita.
  resposta?: string
  andando?: string // "Excluindo 2 de 5…" (padrão: do rótulo)
  icone?: unknown // o símbolo do botão extra (lucide), opcional
  pode?: MaybeRefOrGetter<boolean> // a permissão (padrão: pode)
  dica?: string // a dica do botão desligado por falta de permissão (a de hoje)
  podeConfirmar?: () => boolean // a condição extra da tela para ligar o botão da janela
  aoAbrir?: (itens: T[]) => void // a janela abriu: a tela zera o campo, o menu de destino…
  detalhe?: (itens: T[]) => Promise<DetalhesLote | null | undefined>
  lote?: (ids: string[], ctx: ContextoLote) => Promise<RespostaLote | null | undefined>
  // A ação de hoje de UM item; recusa = erro (a frase do servidor). Devolver `{ nota: 'já estava
  // inativa' }` conta como feito, com a nota.
  umPorUm?: (item: T, ctx: { detalhe: DetalheLote | undefined; detalheVisto: boolean }) => Promise<unknown>
  executar?: (itens: T[], ctx: ContextoLote) => Promise<RespostaLote | null | undefined>
  andamento?: boolean // "N de M" no botão enquanto roda (item por item ou `executar`)
}
export type ResultadoLote = FimLote & { chave: string; verbo: string }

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
  podeMarcar?: MaybeRefOrGetter<boolean> // padrão: pode excluir ou usar algum extra
  excluir?: Omit<AcaoLote<T>, 'chave' | 'rotulo'> & { rotulo?: string }
  extras?: MaybeRefOrGetter<AcaoLote<T>[]>
  aoTerminar?: (r: ResultadoLote) => unknown
}

// ---------------------------------------------------------------- textos
export function numeroLote(n: number): string {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, '.')
}

// "3 cores · 0 selecionadas", "1 cor · 1 selecionada", "1.620 produtos · 2 selecionados".
export function contadorLote(total: number, marcados: number, singular: string, plural: string, genero: GeneroLote = 'o'): string {
  const linhas = `${numeroLote(total)} ${total === 1 ? singular : plural}`
  return `${linhas} · ${numeroLote(marcados)} selecionad${genero}${marcados === 1 ? '' : 's'}`
}

// A raiz do particípio do rótulo: Excluir → excluíd, Arquivar → arquivad, Remover → removid.
export function participioLote(rotulo: string): string {
  const v = (rotulo.trim().split(/\s+/)[0] || '').toLowerCase()
  if (/[ua]ir$/.test(v)) return v.replace(/ir$/, 'íd')
  if (/ar$/.test(v)) return v.replace(/ar$/, 'ad')
  if (/[ei]r$/.test(v)) return v.replace(/[ei]r$/, 'id')
  return v
}

// O gerúndio do rótulo: Excluir → Excluindo, Arquivar → Arquivando, Remover → Removendo.
export function gerundioLote(rotulo: string): string {
  const v = rotulo.trim().split(/\s+/)[0] || ''
  return /[aei]r$/i.test(v) ? v.replace(/([aei])r$/i, '$1ndo') : v
}

// "2 excluídas." ou "2 excluídas; 1 recusada:" (a lista dos recusados vem embaixo).
export function resultadoLoteTexto(r: { feitos: string[]; recusados: RecusaLote[] }, verbo = 'excluíd', genero: GeneroLote = 'o'): string {
  const n = r.feitos.length
  const saiu = `${numeroLote(n)} ${verbo}${genero}${n === 1 ? '' : 's'}`
  const m = r.recusados.length
  return m ? `${saiu}; ${numeroLote(m)} recusad${genero}${m === 1 ? '' : 's'}:` : `${saiu}.`
}

// A frase da recusa que o servidor mandou (a mesma da ação de um item de hoje).
export function erroLote(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && !Array.isArray(d)) {
    const t = d.mensagem || d.message
    if (t) return String(t)
    if (d.code) return FRASES_LOTE[d.code] || String(d.code)
  }
  if (e instanceof Error && e.message === MOTIVO_SEM_CONFERIR) return e.message
  if (typeof d === 'string' && d.trim()) return FRASES_LOTE[d] || d
  return MOTIVO_FALHA_LOTE
}

// O texto do detalhe de um item (a janela mostra ao lado do nome).
export function detalheTextoLote(d: DetalheLote | null | undefined): string {
  if (d == null) return ''
  if (typeof d === 'string') return d
  return typeof d.texto === 'string' ? d.texto : ''
}

// O detalhe que a janela mostrou de verdade: um texto não vazio ou um objeto da tela, nunca o
// motivo de uma consulta que falhou.
export function detalheVistoLote(d: DetalheLote | null | undefined): boolean {
  if (d == null) return false
  if (typeof d === 'object') return d.falhou !== true
  return d !== ''
}

// O detalhe de um item cuja consulta falhou (mostra o motivo; não confirma nada).
export function detalheFalhouLote(motivo: string): DetalheLote {
  return { texto: motivo, falhou: true }
}

const semAcento = (t: string) => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '')
// As chaves aceitas como "os que passaram", na ordem.
function chavesFeitos(acao: { resposta?: string; verbo?: string; rotulo: string }): string[] {
  const raiz = semAcento(acao.verbo ?? participioLote(acao.rotulo)).toLowerCase()
  return [...new Set([acao.resposta, 'feitos', 'excluidos', raiz ? `${raiz}os` : ''].filter((k): k is string => !!k))]
}

// ---------------------------------------------------------------- a resposta do servidor
// Só valem os ids que a janela mandou; quem não voltou em nenhuma lista conta como recusado. A
// lista dos que passaram é só a da chave da ação (`chavesFeitos`): outra lista qualquer da resposta
// ("pendentes", "avisos") nunca tira um item da seleção como se tivesse saído.
function lerResposta(r: RespostaLote, ids: string[], nomes: Map<string, string>, chaves: string[]): FimLote {
  const pedidos = new Set(ids)
  const recusa = (id: string, motivo: string, nome?: string | null): RecusaLote => ({ id, nome: nomes.get(id) || nome || id, motivo })
  const chave = chaves.find((k) => Array.isArray(r[k]))
  const lista = (chave ? (r[chave] as IdLote[]) : []).map(String)
  const feitos = [...new Set(lista)].filter((id) => pedidos.has(id))
  const vistos = new Set(feitos)
  const notas: RecusaLote[] = []
  for (const x of Array.isArray(r.notas) ? r.notas : []) {
    const id = String(x?.id)
    if (vistos.has(id) && x?.motivo && !notas.some((n) => n.id === id)) notas.push(recusa(id, String(x.motivo), x.nome))
  }
  const recusados: RecusaLote[] = []
  for (const x of Array.isArray(r.recusados) ? r.recusados : []) {
    const id = String(x?.id)
    if (!pedidos.has(id) || vistos.has(id)) continue
    vistos.add(id)
    recusados.push(recusa(id, String(x.motivo || MOTIVO_FALHA_LOTE), x.nome))
  }
  for (const id of ids) if (!vistos.has(id)) recusados.push(recusa(id, MOTIVO_FALHA_LOTE))
  const mensagem = typeof r.mensagem === 'string' && r.mensagem.trim() ? r.mensagem.trim() : undefined
  return { feitos, recusados, notas, ...(mensagem ? { mensagem } : {}) }
}

// ---------------------------------------------------------------- a ação (lote, item por item ou da tela)
export async function rodarAcaoLote<T>(
  acao: AcaoLote<T>,
  itens: T[],
  o: {
    idDe: (t: T) => IdLote
    nomeDe: (t: T) => string
    detalhes?: DetalhesLote | null
    aoAndar?: (feitas: number, total?: number) => void
  },
): Promise<FimLote> {
  const ids = itens.map((t) => String(o.idDe(t)))
  const nomes = new Map(itens.map((t, i) => [ids[i], o.nomeDe(t)]))
  const recusa = (id: string, motivo: string): RecusaLote => ({ id, nome: nomes.get(id) || id, motivo })
  const todosRecusados = (motivo: string): FimLote => ({ feitos: [], recusados: ids.map((id) => recusa(id, motivo)), notas: [] })
  if (ids.length > LIMITE_LOTE) return todosRecusados(MOTIVO_LIMITE_LOTE)
  if (!ids.length) return { feitos: [], recusados: [], notas: [] }
  const detalhes = o.detalhes ?? null
  // O detalhe que a janela mostrou (o motivo de uma consulta que falhou não conta).
  const visto = (id: string) => detalheVistoLote(detalhes?.[id])
  const confirmados = ids.filter(visto)
  const vistos = Object.fromEntries(confirmados.map((id) => [id, detalheTextoLote(detalhes?.[id])]))
  const ctx: ContextoLote = { detalhes, confirmados, vistos, aoAndar: (n, total) => o.aoAndar?.(n, total) }
  if (acao.lote || acao.executar) {
    try {
      const r = (await (acao.lote ? acao.lote(ids, ctx) : acao.executar!(itens, ctx))) ?? {}
      o.aoAndar?.(ids.length)
      return lerResposta(r, ids, nomes, chavesFeitos(acao))
    } catch (e) {
      return todosRecusados(erroLote(e))
    }
  }
  if (!acao.umPorUm) return todosRecusados(MOTIVO_FALHA_LOTE)
  const fim: FimLote = { feitos: [], recusados: [], notas: [] }
  for (let i = 0; i < itens.length; i++) {
    const id = ids[i]
    try {
      const r: any = await acao.umPorUm(itens[i], { detalhe: detalhes?.[id], detalheVisto: visto(id) })
      fim.feitos.push(id)
      // Só `{ nota: '…' }` é nota (o que a rota de hoje responder não aparece por engano).
      const nota = r && typeof r === 'object' && typeof r.nota === 'string' ? r.nota.trim() : ''
      if (nota) fim.notas.push(recusa(id, nota))
    } catch (e) {
      fim.recusados.push(recusa(id, erroLote(e)))
    }
    o.aoAndar?.(i + 1, itens.length)
  }
  return fim
}

// ---------------------------------------------------------------- ajudantes do servidor
type ApiLote = (url: string, opts: any) => Promise<any>

// A rota de lote da tela (services/excluir_varios.responder_lote): o `lote` e o `detalhe` prontos.
// `corpo` junta o que a tela manda a mais (ex. o destino dos produtos). O detalhe é o modo "só
// conferir" da mesma rota; os recusados dele aparecem como o detalhe do item (o motivo), sem
// confirmar nada. A resposta do "só conferir" sem `detalhes` (rota que não conhece o modo) é erro:
// a janela não liga o botão.
export function rotaDeLote<T>(o: { api: ApiLote; url: string; idDe: (t: T) => IdLote; corpo?: () => Record<string, unknown> }) {
  const extra = () => ({ ...(o.corpo?.() ?? {}) })
  return {
    lote: (ids: string[], ctx: ContextoLote): Promise<RespostaLote> =>
      o.api(o.url, { method: 'POST', body: { ...extra(), ids, confirmados: ctx.confirmados, vistos: ctx.vistos } }),
    detalhe: async (itens: T[]): Promise<DetalhesLote> => {
      const ids = itens.map((t) => String(o.idDe(t)))
      const r = await o.api(o.url, { method: 'POST', body: { ...extra(), ids, so_conferir: true } })
      if (!r || typeof r.detalhes !== 'object' || r.detalhes === null || Array.isArray(r.detalhes)) throw new Error(MOTIVO_SEM_CONFERIR)
      const d: DetalhesLote = {}
      for (const [id, v] of Object.entries(r.detalhes)) d[String(id)] = v as DetalheLote
      for (const x of r.recusados ?? []) {
        if (x?.id != null && d[String(x.id)] == null) d[String(x.id)] = detalheFalhouLote(String(x.motivo || MOTIVO_FALHA_LOTE))
      }
      return d
    },
  }
}

// O detalhe pela consulta de hoje, um item por vez (tela sem rota de lote; ex. GET /{id}/uso). O
// item cuja consulta falha mostra o motivo (e não fica confirmado).
export function detalheItemPorItem<T>(idDe: (t: T) => IdLote, consultar: (t: T) => Promise<DetalheLote>) {
  return async (itens: T[]): Promise<DetalhesLote> => {
    const d: DetalhesLote = {}
    for (const t of itens) {
      try {
        d[String(idDe(t))] = await consultar(t)
      } catch (e) {
        d[String(idDe(t))] = detalheFalhouLote(erroLote(e))
      }
    }
    return d
  }
}

// ---------------------------------------------------------------- a peça
export function useSelecaoLote<T>(o: OpcoesSelecaoLote<T>) {
  const genero: GeneroLote = o.genero ?? 'o'
  const idDe = (t: T) => String(o.idDe(t))
  const nomeDe = (t: T) => o.nomeDe(t)
  const itens = computed<T[]>(() => toValue(o.itens) ?? [])
  // markRaw: as ações (com o símbolo do botão e a permissão) não viram reativas dentro da peça.
  const excluir: AcaoLote<T> | null = o.excluir ? markRaw({ chave: 'excluir', rotulo: 'Excluir', ...o.excluir }) : null
  const extras = computed<AcaoLote<T>[]>(() => markRaw((toValue(o.extras) ?? []).map((a) => markRaw(a))))
  const podeUsar = (a: AcaoLote<T> | null | undefined) => !!a && toValue(a.pode ?? true) !== false
  // Sem nenhuma das permissões, as caixinhas também ficam desligadas (a tela pode dizer outra).
  const podeMarcar = computed(() =>
    o.podeMarcar !== undefined ? toValue(o.podeMarcar) !== false : podeUsar(excluir) || extras.value.some((a) => podeUsar(a)),
  )
  const dicaMarcar = computed(() => {
    if (podeMarcar.value) return ''
    return [excluir, ...extras.value].find((a) => a && !podeUsar(a) && a.dica)?.dica || 'Sem permissão'
  })
  const verboDe = (a: AcaoLote<T>) => a.verbo ?? participioLote(a.rotulo)

  // Os marcados: id → linha (a linha guardada mostra o nome na janela quando está em outra página).
  const marcados = shallowRef<Map<string, T>>(new Map())
  const selecionados = computed<T[]>(() =>
    o.guardarEntrePaginas ? [...marcados.value.values()] : itens.value.filter((t) => marcados.value.has(idDe(t))),
  )
  const marcado = (t: T) => marcados.value.has(idDe(t))
  const todosMarcados = computed(() => itens.value.length > 0 && itens.value.every((t) => marcado(t)))

  // Enquanto a tela relê depois da ação: a releitura não limpa; o que a PESSOA desmarca nesse
  // meio tempo (×, caixinha) vale — os recusados não voltam a ser marcados por cima.
  let terminando = false
  let mexeuNoTermino = false
  function alternar(t: T) {
    if (!podeMarcar.value) return
    if (terminando) mexeuNoTermino = true
    const m = new Map(marcados.value)
    if (m.has(idDe(t))) m.delete(idDe(t))
    else m.set(idDe(t), t)
    marcados.value = m
  }
  // "Selecionar todos": marca as linhas visíveis; com todas marcadas, desmarca as visíveis.
  function alternarTodos() {
    if (!podeMarcar.value) return
    if (terminando) mexeuNoTermino = true
    const m = new Map(marcados.value)
    const todos = todosMarcados.value
    for (const t of itens.value) {
      if (todos) m.delete(idDe(t))
      else m.set(idDe(t), t)
    }
    marcados.value = m
  }
  function limpar() {
    if (terminando) mexeuNoTermino = true
    if (marcados.value.size) marcados.value = new Map()
  }
  // A lista mudou (filtro da tela, releitura, linha que saiu): sem guardar entre páginas, só fica
  // marcado o que está na tela; com guardar, a marcada pega a versão nova da linha. A lista vazia
  // (a tela que esvazia para reler) não desmarca: o que voltar continua marcado.
  // `deep: 1`: também a lista que a tela muda no lugar (splice/push no mesmo array).
  watch(itens, (lista) => {
    if (!marcados.value.size || (!lista.length && !o.guardarEntrePaginas)) return
    const naTela = new Map(lista.map((t) => [idDe(t), t]))
    const m = new Map<string, T>()
    for (const [id, t] of marcados.value) {
      if (naTela.has(id)) m.set(id, naTela.get(id) as T)
      else if (o.guardarEntrePaginas) m.set(id, t)
    }
    if (m.size !== marcados.value.size || [...m].some(([id, t]) => marcados.value.get(id) !== t)) marcados.value = m
  }, { deep: 1 })
  // A releitura depois da ação não limpa (nem se ela mexer na página).
  if (o.limparAo?.length) watch(o.limparAo, () => { if (!terminando) limpar() }, { deep: true })

  const total = computed(() => (o.total === undefined ? itens.value.length : Number(toValue(o.total)) || 0))
  const contador = computed(() => contadorLote(total.value, selecionados.value.length, o.singular, o.plural, genero))

  // ---------------------------------------------------------------- a janela
  const janelaAcao = shallowRef<AcaoLote<T> | null>(null)
  const janelaItens = shallowRef<T[]>([])
  const detalhes = shallowRef<DetalhesLote | null>(null)
  const detalheErro = ref<string | null>(null)
  const rodando = ref(false)
  const feitas = ref(0)
  const totalAndamento = ref(0)
  const resultado = shallowRef<ResultadoLote | null>(null) // o aviso do fim (SelecaoLoteResultado)
  let pedidoDetalhe = 0

  const acimaDoLimite = computed(() => janelaItens.value.length > LIMITE_LOTE)
  const detalheChegou = computed(() => !janelaAcao.value?.detalhe || detalhes.value !== null)
  const podeConfirmar = computed(() => {
    const a = janelaAcao.value
    if (!a || rodando.value || !janelaItens.value.length || acimaDoLimite.value || !podeUsar(a) || !detalheChegou.value) return false
    return a.podeConfirmar ? !!a.podeConfirmar() : true
  })
  const titulo = computed(() => {
    const a = janelaAcao.value
    if (!a) return ''
    const t = typeof a.titulo === 'function' ? a.titulo(janelaItens.value) : a.titulo
    return t ?? `${a.rotulo} selecionad${genero}s`
  })
  const frase = computed(() => {
    const a = janelaAcao.value
    const l = janelaItens.value
    if (!a || !l.length) return ''
    if (a.frase) return a.frase(l, detalhes.value)
    const alvo = l.length === 1 ? `${genero} ${o.singular} marcad${genero}` : `${genero}s ${numeroLote(l.length)} ${o.plural} marcad${genero}s`
    return `${a.rotulo} ${alvo}?`
  })
  const mostrarLista = computed(() => !!janelaAcao.value && janelaAcao.value.lista !== false)
  const textoBotao = computed(() => {
    const a = janelaAcao.value
    if (!a) return ''
    const b = typeof a.botao === 'function' ? a.botao(janelaItens.value) : a.botao
    return b ?? a.rotulo ?? ''
  })
  // Enquanto roda: "Excluindo 2 de 5…" (com andamento) ou "Excluindo…".
  const textoRodando = computed(() => {
    const a = janelaAcao.value
    if (!a) return ''
    const andando = a.andando ?? gerundioLote(a.rotulo)
    if (!a.andamento) return `${andando}…`
    const m = totalAndamento.value || janelaItens.value.length
    return `${andando} ${numeroLote(Math.min(feitas.value + 1, m))} de ${numeroLote(m)}…`.trim()
  })
  const detalheDe = (t: T) => detalhes.value?.[idDe(t)]
  const detalheTexto = (t: T) => detalheTextoLote(detalheDe(t))

  async function carregarDetalhe() {
    const a = janelaAcao.value
    if (!a?.detalhe || acimaDoLimite.value) return
    const pedido = ++pedidoDetalhe
    detalhes.value = null
    detalheErro.value = null
    try {
      const d = await a.detalhe(janelaItens.value)
      if (pedido === pedidoDetalhe && janelaAcao.value === a) detalhes.value = d ?? {}
    } catch (e) {
      if (pedido === pedidoDetalhe && janelaAcao.value === a) detalheErro.value = erroLote(e)
    }
  }

  // A janela vale só para o que continua marcado: se a seleção perde uma linha com a janela aberta
  // (limparAo pela volta do navegador, releitura que tirou a linha), a janela fecha — o conteúdo da
  // tela (linhas por pedido, campo, menu) foi montado para a lista antiga. A pessoa abre de novo e
  // vê a lista de agora. Assim o que vai ao servidor é sempre marcado E listado.
  watch(marcados, (m) => {
    if (!janelaAcao.value || rodando.value) return
    if (janelaItens.value.some((t) => !m.has(idDe(t)))) fechar()
  })

  async function abrir(a: AcaoLote<T> | null | undefined) {
    if (!a || !podeUsar(a) || !selecionados.value.length || rodando.value) return
    janelaAcao.value = a
    janelaItens.value = [...selecionados.value] // exatamente o que a janela lista
    detalhes.value = null
    detalheErro.value = null
    feitas.value = 0
    totalAndamento.value = 0
    resultado.value = null
    a.aoAbrir?.(janelaItens.value)
    await carregarDetalhe()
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
    // Só o que está listado na janela E ainda marcado.
    const lista = janelaItens.value.filter((t) => marcados.value.has(idDe(t)))
    if (!lista.length) return fechar()
    rodando.value = true
    feitas.value = 0
    totalAndamento.value = 0
    let r: FimLote
    try {
      r = await rodarAcaoLote(a, lista, {
        idDe: o.idDe,
        nomeDe: o.nomeDe,
        detalhes: detalhes.value,
        aoAndar: (n, m) => {
          feitas.value = n
          if (m) totalAndamento.value = m
        },
      })
    } finally {
      rodando.value = false
    }
    fechar()
    // Os que passaram saem da seleção; os recusados continuam marcados (se ainda na tela, ou
    // guardados entre páginas).
    const sairam = new Set(r.feitos)
    const recusados = lista.filter((t) => !sairam.has(idDe(t)))
    const naTelaAgora = new Set(itens.value.map(idDe))
    const m = new Map([...marcados.value].filter(([id]) => !sairam.has(id)))
    for (const t of recusados) if (naTelaAgora.has(idDe(t)) || o.guardarEntrePaginas) m.set(idDe(t), t)
    marcados.value = m
    resultado.value = { chave: a.chave, verbo: verboDe(a), ...r }
    terminando = true
    mexeuNoTermino = false
    try {
      await o.aoTerminar?.(resultado.value)
      await nextTick()
    } finally {
      terminando = false
      // A releitura não limpa os recusados (se a tela esvaziou a lista para reler, volta a marcar),
      // a não ser que a pessoa tenha mexido na seleção enquanto ela relia.
      if (!mexeuNoTermino) {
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
  }

  return reactive({
    singular: o.singular,
    plural: o.plural,
    genero,
    idDe,
    nomeDe,
    excluir,
    extras,
    itens,
    total,
    contador,
    podeUsar,
    podeMarcar,
    dicaMarcar,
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
    acimaDoLimite,
    rodando,
    feitas,
    podeConfirmar,
    titulo,
    frase,
    mostrarLista,
    textoBotao,
    textoRodando,
    detalheDe,
    detalheTexto,
    carregarDetalhe,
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
