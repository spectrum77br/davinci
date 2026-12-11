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
// As colunas das tabelas por grupo (09/12/2026; as regras: apps/api/app/services/acesso_colunas.py).
// No grupo fica só o que foge do padrão: as colunas DESLIGADAS de cada tabela e se a pessoa fica
// sem o Layout nela. Tabela que não aparece = todas as colunas, com o Layout de sempre.
export type ColunasDaTabela = { ocultas: string[], sem_layout: boolean }
export type ColunasDoGrupo = Record<string, ColunasDaTabela>
/** `servidor`: desligada, o servidor nem envia o dado (as outras só somem da tela). */
export type ColunaDaTabela = { chave: string, rotulo: string, servidor: boolean }
/** Uma tabela com colunas que o grupo pode desligar; `tela` = a permissão que a abre. */
export type TabelaDoGrupo = { chave: string, tela: string, nome: string, colunas: ColunaDaTabela[], layout?: boolean }
export type Grupo = { id: number, nome: string, descricao: string, permissoes: Matriz, colunas: ColunasDoGrupo, telas: number, pessoas: PessoaDoGrupo[] }
export type ListaDeGrupos = { grupos: Grupo[], telas: string[], fora_dos_grupos: string[], tabelas: TabelaDoGrupo[] }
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

const TUDO_A_VISTA: ColunasDaTabela = { ocultas: [], sem_layout: false }
/** A escolha do grupo para a tabela (sem nada guardado: tudo à vista, com o Layout). */
export function escolhaDaTabela(colunas: ColunasDoGrupo | null | undefined, tabela: string): ColunasDaTabela {
  const c = colunas?.[tabela]
  return c ? { ocultas: [...(c.ocultas ?? [])], sem_layout: !!c.sem_layout } : { ...TUDO_A_VISTA, ocultas: [] }
}

/** Liga ou desliga uma coluna da tabela; devolve a escolha nova (as desligadas na ordem da tabela). */
export function comColuna(tabela: TabelaDoGrupo, escolha: ColunasDaTabela, chave: string, ligar: boolean): ColunasDaTabela {
  const fora = new Set(escolha.ocultas)
  if (ligar) fora.delete(chave)
  else fora.add(chave)
  return { ocultas: tabela.colunas.map((c) => c.chave).filter((c) => fora.has(c)), sem_layout: escolha.sem_layout }
}

/** O que vai para o servidor: só as tabelas das telas que o grupo abre e só o que foge do padrão. */
export function colunasParaGravar(colunas: ColunasDoGrupo, tabelas: readonly TabelaDoGrupo[], matriz: Record<string, Partial<Tela> | undefined>): ColunasDoGrupo {
  const saida: ColunasDoGrupo = {}
  for (const t of tabelas) {
    if (!matriz[t.tela]?.view) continue
    const e = escolhaDaTabela(colunas, t.chave)
    const ocultas = t.colunas.map((c) => c.chave).filter((c) => e.ocultas.includes(c))
    if (ocultas.length || e.sem_layout) saida[t.chave] = { ocultas, sem_layout: e.sem_layout }
  }
  return saida
}

/** Quantas colunas da tabela ficam à vista: "todas as 26" ou "23 de 26". */
export function contagemDasColunas(tabela: TabelaDoGrupo, escolha: ColunasDaTabela): string {
  const total = tabela.colunas.length
  const fora = tabela.colunas.filter((c) => escolha.ocultas.includes(c.chave)).length
  return fora ? `${total - fora} de ${total}` : `todas as ${total}`
}

/** O botão da tela: a contagem, mais "sem Layout" quando o grupo o tira. */
export function resumoDaTabela(tabela: TabelaDoGrupo, escolha: ColunasDaTabela): string {
  const colunas = contagemDasColunas(tabela, escolha)
  return escolha.sem_layout ? `${colunas} · sem Layout` : colunas
}

// A caixinha "A pessoa usa o Layout nesta tabela" da janela do grupo: a dica de sempre e, na
// tabela Pedidos, o que ela decide a mais. 11/12/2026 (Eduardo: "tem que valer ali no cadastro
// onde eu tentei; se eu cliquei ali eu libero para quem eu quiser"): para o pessoal do Controle de
// Estoque, que trabalha na tela Pedidos, a caixinha é a trava inteira (apps/api/app/services/
// erp_acesso.py, layout_liberado) — marcada, o Layout e todas as situações; desmarcada, só as
// colunas de trabalho e as três situações do armazém. Fica escrito embaixo da caixinha.
const DICA_DO_LAYOUT = 'Com o Layout, a pessoa arruma a ordem, esconde e filtra as colunas liberadas. Sem ele, ela vê as liberadas como estão.'
const LEGENDA_DO_LAYOUT: Record<string, string> = {
  pedidos: 'Marcada: a pessoa usa o Layout e vê os pedidos de todas as situações. Desmarcada: quem é do Controle de Estoque fica só com as colunas de trabalho e com os pedidos Em aberto, Em digitação e Em andamento.',
}
/** O que a caixinha do Layout decide a mais nesta tabela, escrito embaixo dela ('' = nada a mais). */
export function legendaDoLayout(tabela: Pick<TabelaDoGrupo, 'chave'>): string {
  return LEGENDA_DO_LAYOUT[tabela.chave] ?? ''
}
/** A dica da caixinha do Layout (ao passar o mouse): a legenda da tabela, ou a de sempre. */
export function dicaDoLayout(tabela: Pick<TabelaDoGrupo, 'chave'>): string {
  return legendaDoLayout(tabela) || DICA_DO_LAYOUT
}

/** Quantas colunas o grupo desliga ao todo (nas tabelas das telas que ele abre). */
export function colunasDesligadas(colunas: ColunasDoGrupo | null | undefined, tabelas: readonly TabelaDoGrupo[], matriz: Record<string, Partial<Tela> | undefined>): number {
  return Object.values(colunasParaGravar(colunas ?? {}, tabelas, matriz)).reduce((n, e) => n + e.ocultas.length, 0)
}

/** A coluna "Colunas" da lista de grupos: "Contas: sem Senha, E-mail · sem Layout"; vazio = tudo à vista. */
export function textoDasColunas(g: Pick<Grupo, 'colunas' | 'permissoes'>, tabelas: readonly TabelaDoGrupo[]): string {
  const gravado = colunasParaGravar(g.colunas ?? {}, tabelas, g.permissoes ?? {})
  return tabelas.filter((t) => gravado[t.chave]).map((t) => {
    const e = gravado[t.chave]
    const nomes = t.colunas.filter((c) => e.ocultas.includes(c.chave)).map((c) => c.rotulo)
    const partes = [...(nomes.length ? [`sem ${nomes.join(', ')}`] : []), ...(e.sem_layout ? ['sem Layout'] : [])]
    return `${t.nome}: ${partes.join(' · ')}`
  }).join('; ')
}

type PessoaComColunas = { role?: string | null, colunas?: Record<string, Partial<ColunasDaTabela> | undefined> | null } | null | undefined
/** O que os grupos da pessoa fecham nesta tabela (o `colunas` do /me). Administrador: nada. */
export function colunasDaPessoa(user: PessoaComColunas, tabela: string): ColunasDaTabela {
  const c = user && user.role !== 'admin' ? user.colunas?.[tabela] : undefined
  return { ocultas: Array.isArray(c?.ocultas) ? [...c.ocultas] : [], sem_layout: c?.sem_layout === true }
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
