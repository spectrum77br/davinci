// As caixas de resposta por e-mail da aba Garantia (M-907, Prévia 162, 15/12/2026): o rascunho e o que
// houve com a resposta depois da fila. Moram fora do componente: trocar de caso não perde nada, e a aba
// confere as dos outros casos.
import { reactive, shallowReactive } from 'vue'
import { erroDoBalao, type Mensagem } from '~/components/AtendimentoPlataforma.vue'

// `nfChave`: a NF do botão "NF" (vai no `nf_chave` do /foto, como na Caixa).
export type AnexoDaResposta = { id: number; arquivo: File; previa: string; nfChave?: string }
// O que a pessoa mandou, até saber se saiu: o e-mail que falha volta com o texto e os arquivos.
export type Guardado = { texto: string; anexos: AnexoDaResposta[] }
// A resposta que saiu da caixa. `id`: a mensagem na conversa. `antes`: quantos e-mails nossos o caso
// tinha na hora (null = a lista ainda não tinha sido lida). `desde`: quando soubemos que ela saiu.
// `rotulo`: o caso ("US-26-0101 · Ana B."), para o aviso de quem já abriu outro.
export type Saida = Guardado & { id: string; rotulo: string; antes: number | null; estado: 'fila' | 'revisar' | 'enviada'; hora: string; desde: number }
export type Caixa = {
  texto: string
  anexos: AnexoDaResposta[]
  enviando: boolean
  erro: { texto: string; motivos: string[] } | null
  // O que falhou e não voltou sozinho, porque a pessoa já escrevia outra coisa: fica até ela trazer ou apagar.
  devolvido: Guardado | null
  saida: Saida | null
  // As respostas mandadas por esta caixa: nunca são "outra pessoa respondeu".
  minhas: string[]
  // A última resposta sem sucesso que a caixa já contou: não conta duas vezes.
  avisada: string | null
}

// Uma caixa por pessoa e conversa, fora do componente: trocar de caso ou voltar à lista não perde o
// que foi escrito, o envio que ainda está no ar continua preso ao caso dele, e quem entra depois no
// mesmo navegador não recebe o rascunho do outro.
const caixas = shallowReactive(new Map<string, Caixa>())
export function caixaDaConversa(pessoa: string | number | null | undefined, id: string): Caixa {
  const chave = `${pessoa ?? ''}:${id}`
  let c = caixas.get(chave)
  if (!c) caixas.set(chave, (c = reactive<Caixa>({ texto: '', anexos: [], enviando: false, erro: null, devolvido: null, saida: null, minhas: [], avisada: null })))
  return c
}

export const NAO_SAIU = 'O e-mail não saiu'
export const PODE_TER_SAIDO = 'O e-mail pode ter saído. Confira no Tuta e diga aqui:'
export const NA_FILA_DO_EMAIL = 'A resposta ficou salva. Esta caixa avisa quando ela sair, ou se não sair.'
// A cópia do enviado chega pelo Mac em até 2 minutos; depois deste tempo a tela para de procurar.
export const PROCURA_A_COPIA_MS = 5 * 60_000
// Só id de mensagem do banco: outro formato o servidor recusa (o mesmo da Caixa).
export const RE_UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
export function ultimaVista(mensagens: { id: string }[] | null | undefined): string | null {
  return [...(mensagens ?? [])].reverse().find((m) => RE_UUID.test(m.id))?.id ?? null
}
// A última fala da loja na conversa, se foi um e-mail que não saiu ou que pode ter saído.
export function semSucesso(mensagens: Mensagem[] | null | undefined): Mensagem | null {
  const ultima = [...(mensagens ?? [])].reverse().find((m) => m.autor === 'loja')
  return ultima?.email?.tipo === 'resposta' && ['falhou', 'revisar'].includes(ultima.status) ? ultima : null
}
// O motivo do servidor, sem repetir o "O e-mail não saiu" do título.
export const motivoDe = (m: Mensagem) => erroDoBalao(m).replace(/^O e-mail não saiu: ./, (x) => x.slice(-1).toLocaleUpperCase('pt-BR'))
const vazia = (cx: Caixa) => !cx.texto.trim() && !cx.anexos.length
export function juntar(cx: Caixa | Guardado, g: Guardado, cabem = Infinity): AnexoDaResposta[] {
  cx.texto = cx.texto.trim() ? `${cx.texto.trimEnd()}\n\n${g.texto}` : g.texto
  cx.anexos.push(...g.anexos.slice(0, cabem))
  return g.anexos.slice(cabem)
}
export function soltar(anexos: AnexoDaResposta[]) {
  for (const a of anexos) URL.revokeObjectURL(a.previa)
}
export function horaDe(instante: string | null): string {
  const d = new Date(instante || Date.now())
  return new Intl.DateTimeFormat('pt-BR', { timeZone: 'America/Sao_Paulo', hour: '2-digit', minute: '2-digit' }).format(d)
}
type LerMensagens = (conversaId: string) => Promise<Mensagem[]>
// O que houve com a resposta da caixa depois da fila. O e-mail que falhou volta para ela; se a pessoa
// já escrevia outra coisa, fica guardado ao lado. Devolve a mensagem, ou null (na fila, ou sem leitura).
export async function conferirEnvio(ler: LerMensagens, id: string, cx: Caixa): Promise<Mensagem | null> {
  const s = cx.saida
  if (!s || s.estado === 'enviada') return null
  let m: Mensagem | undefined
  try {
    m = (await ler(id)).find((x) => x.id === s.id)
  } catch {
    return null
  }
  const agora = cx.saida
  if (!m || agora?.id !== s.id || m.status === 'enviando') return null
  cx.avisada = m.id
  if (m.status === 'falhou') {
    const g = { texto: agora.texto, anexos: agora.anexos }
    cx.saida = null
    cx.erro = { texto: NAO_SAIU, motivos: [motivoDe(m)] }
    if (vazia(cx)) juntar(cx, g)
    else if (cx.devolvido) juntar(cx.devolvido, g)
    else cx.devolvido = g
  } else if (m.status === 'revisar') {
    agora.estado = 'revisar'
  } else {
    soltar(agora.anexos)
    Object.assign(agora, { anexos: [], estado: 'enviada', hora: horaDe(m.enviada_em), desde: Date.now() })
  }
  return m
}
// As respostas que ainda saem dos outros casos (`menos` é o aberto, que se confere sozinho). Quem
// enviou e passou adiante fica sabendo do que não saiu, ou do que não dá para dizer se saiu.
export async function conferirOutrasCaixas(ler: LerMensagens, pessoa: string | number | null | undefined, menos: string | null, avisar: (rotulo: string, m: Mensagem) => void) {
  const prefixo = `${pessoa ?? ''}:`
  for (const [chave, cx] of [...caixas]) {
    const id = chave.slice(prefixo.length)
    if (!chave.startsWith(prefixo) || id === menos || cx.saida?.estado !== 'fila') continue
    const { rotulo } = cx.saida
    const m = await conferirEnvio(ler, id, cx)
    if (m && ['falhou', 'revisar'].includes(m.status)) avisar(rotulo, m)
  }
}
// O selo da linha da lista: a resposta desse caso não saiu, ou ninguém sabe se saiu.
export function seloDaResposta(pessoa: string | number | null | undefined, id: string | null | undefined): string {
  const cx = id ? caixas.get(`${pessoa ?? ''}:${id}`) : undefined
  if (cx?.saida?.estado === 'revisar') return 'conferir o e-mail'
  return cx?.erro?.texto === NAO_SAIU || cx?.devolvido ? 'e-mail não saiu' : ''
}
// A resposta de outra pessoa que ainda não está nos e-mails do caso. `copia`: o e-mail nosso mais novo
// da lista. O relógio do Mac pode estar uns minutos atrás; depois de meia hora, a lista é o que há.
export function aCaminho(mensagens: Mensagem[], minhas: string[], copia: string | null | undefined, agora: number): Mensagem | null {
  return mensagens.find((m) => {
    if (m.autor !== 'loja' || m.email?.tipo !== 'resposta' || minhas.includes(m.id) || ['falhou', 'revisar'].includes(m.status)) return false
    if (m.status === 'enviando') return true
    const saiu = Date.parse(m.enviada_em || '')
    return agora - saiu < 30 * 60_000 && saiu - 2 * 60_000 > (copia ? Date.parse(copia) : 0)
  }) ?? null
}
