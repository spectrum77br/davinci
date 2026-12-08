// Cadastros › Usuários e Usuários grupos (08/12/2026): as permissões por grupo.
// Pedido do Marco: as permissões saem das caixinhas por pessoa (Configurações › Usuários) e passam
// a ser de grupos ("Vendas", "Estoque"…); a pessoa entra em um ou mais e abre a SOMA deles. O
// administrador segue com tudo, sem grupo. Quem ainda não entrou em grupo continua abrindo o que já
// abria. As regras e o que fica gravado: apps/api/app/services/acesso_grupos.py.
// Aqui, só as contas e os textos das duas telas (sem Vue), para o teste ler direto.

export type Acao = 'view' | 'edit' | 'delete'
export type Tela = { view: boolean, edit: boolean, delete: boolean }
export type Matriz = Record<string, Tela>
export type Mudanca = { tela: string, acao: Acao }
export type Mudancas = { ganha: Mudanca[], perde: Mudanca[] }
export type PessoaDoGrupo = { id: string, nome: string, ativo: boolean }
export type Grupo = { id: number, nome: string, descricao: string, permissoes: Matriz, telas: number, pessoas: PessoaDoGrupo[] }
export type ListaDeGrupos = { grupos: Grupo[], telas: string[], fora_dos_grupos: string[] }
export type MudancaDaPessoa = Mudancas & { id: string, nome: string }

export const ACOES: Acao[] = ['view', 'edit', 'delete']
export const NOME_DA_ACAO: Record<Acao, string> = { view: 'ver', edit: 'editar', delete: 'excluir' }
export const TITULO_DA_ACAO: Record<Acao, string> = { view: 'Ver', edit: 'Editar', delete: 'Excluir' }

export const PAPEIS: Record<string, string> = { admin: 'Administrador', user: 'Usuário' }
export const STATUS: Record<string, string> = { active: 'Ativo', pending: 'Pendente', suspended: 'Suspenso' }
export const EQUIPES = [1, 2, 3] as const
export const nomeDaEquipe = (n: number | null | undefined) => (n ? `Equipe ${n}` : '')

// As tags de estoque (a mesma lista de apps/api/app/schemas/users.py, STOCK_TAGS).
export const TAGS_DE_ESTOQUE: { slug: string, label: string }[] = [
  { slug: 'ci', label: 'CI' },
  { slug: 'pi', label: 'PI' },
  { slug: 'ra', label: 'RA' },
  { slug: 'sa', label: 'SA' },
  { slug: 'sp', label: 'SP' },
  { slug: 'us', label: 'Usados' },
  { slug: 'cd', label: 'Centro de Distribuição' },
  { slug: 'fake', label: 'Fake' },
  { slug: 'mala', label: 'Mala' },
  { slug: 'eletro', label: 'Eletro' },
  { slug: 'insumos', label: 'Insumos' },
]
export function nomesDasTags(tags: readonly string[] | null | undefined): string {
  const nome = new Map(TAGS_DE_ESTOQUE.map((t) => [t.slug, t.label]))
  return (tags ?? []).map((t) => nome.get(t) ?? t).join(', ')
}

/** A cascata de sempre ao marcar ou desmarcar uma caixinha: excluir liga editar e ver; editar liga
 *  ver; tirar o ver tira os dois; tirar o editar tira o excluir. Devolve a tela nova. */
export function comCascata(tela: Partial<Tela> | undefined, acao: Acao, ligar: boolean): Tela {
  const t: Tela = { view: !!tela?.view, edit: !!tela?.edit, delete: !!tela?.delete }
  t[acao] = ligar
  if (ligar) {
    if (acao === 'delete') t.edit = true
    if (acao !== 'view') t.view = true
  } else {
    if (acao === 'view') t.edit = false
    if (acao !== 'delete') t.delete = false
  }
  return t
}

/** Quantas telas (das mostradas) a matriz liga. */
export function telasLigadas(matriz: Record<string, Partial<Tela> | boolean | undefined> | null | undefined, telas: readonly string[]): number {
  return telas.filter((t) => typeof matriz?.[t] === 'object' && !!(matriz[t] as Tela).view).length
}

/** "Chamados (ver, editar) · Produtos (ver)": as mudanças juntas por tela, na ordem em que vieram. */
export function resumoDasMudancas(lista: readonly Mudanca[], rotulos: Record<string, string>): string {
  const porTela = new Map<string, Acao[]>()
  for (const m of lista) porTela.set(m.tela, [...(porTela.get(m.tela) ?? []), m.acao])
  return [...porTela.entries()]
    .map(([tela, acoes]) => `${rotulos[tela] ?? tela} (${ACOES.filter((a) => acoes.includes(a)).map((a) => NOME_DA_ACAO[a]).join(', ')})`)
    .join(' · ')
}

export const semMudanca = (m: Mudancas | null | undefined) => !m || (!m.ganha.length && !m.perde.length)

/** Os mesmos grupos, em qualquer ordem? */
export function mesmosGrupos(a: readonly number[], b: readonly number[]): boolean {
  const sa = new Set(a)
  return sa.size === new Set(b).size && b.every((x) => sa.has(x))
}

type PessoaDaLista = { role: string, grupos?: { id: number, nome: string }[] | null }
/** A coluna Grupos da lista: os nomes; o administrador abre tudo; quem não entrou em nenhum. */
export const ADMIN_SEM_GRUPO = 'Tudo (administrador)'
export const SEM_GRUPO = 'Sem grupo'
export function textoDosGrupos(u: PessoaDaLista): string {
  if (u.role === 'admin') return ADMIN_SEM_GRUPO
  const nomes = (u.grupos ?? []).map((g) => g.nome)
  return nomes.length ? nomes.join(', ') : SEM_GRUPO
}

/** O .csv do Excel das sub-abas de Cadastros: vírgula, tudo entre aspas e o BOM para os acentos. */
export function csvDoExcel(linhas: readonly (readonly unknown[])[]): string {
  return '﻿' + linhas.map((r) => r.map((v) => `"${String(v ?? '').replace(/"/g, '""')}"`).join(',')).join('\n')
}

/** A frase de erro da API (detail.message, detail.mensagem, o texto, ou o código). */
export function erroDaApi(e: any, padrao = 'erro'): string {
  const d = e?.data?.detail
  if (typeof d === 'string') return d
  return d?.message || d?.mensagem || d?.code || e?.message || padrao
}
