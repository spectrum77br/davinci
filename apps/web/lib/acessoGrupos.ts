// Cadastros › Usuários e Grupos (08/12/2026): as permissões por grupo.
// Pedido do Marco: as permissões saem das caixinhas por pessoa (Configurações › Usuários) e passam
// a ser de grupos ("Vendas", "Estoque"…); a pessoa entra em um ou mais e abre a SOMA deles. O
// administrador segue com tudo, sem grupo. Quem ainda não entrou em grupo continua abrindo o que já
// abria. As regras e o que fica gravado: apps/api/app/services/acesso_grupos.py.
// Aqui, só as contas e os textos das duas telas (sem Vue), para o teste ler direto.

import type { Resource } from '~/composables/useCan'
import { TAGS_DE_ENVIO, tagComPonto } from '~/lib/tagsDeEnvio'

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
// 16/12/2026: `opcoes` = as opções do Filtrar da coluna que o grupo também liga e desliga (hoje, os grupos do
// Monitorar da Pedidos); a chave de cada uma é "coluna:opção" e ela vai nas `ocultas` como as colunas.
export type OpcaoDaColuna = { chave: string, rotulo: string }
export type ColunaDaTabela = { chave: string, rotulo: string, servidor: boolean, opcoes?: OpcaoDaColuna[] }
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

// As caixinhas das tags da janela do usuário: as tags de envio, com o ponto (M-949).
export const TAGS_DE_ESTOQUE: { slug: string, label: string }[] = TAGS_DE_ENVIO.map((slug) => ({ slug, label: tagComPonto(slug) }))
/** ".cd, .pi": as tags de envio da pessoa, com o ponto e em A–Z. */
export function nomesDasTags(tags: readonly string[] | null | undefined): string {
  return [...(tags ?? [])].sort().map(tagComPonto).join(', ')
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

// ── A janela do grupo em árvore (M-964, Prévia 167, 16/12/2026) ───────────────
// Pedido do dono: cada aba do menu com as subabas dela, cada uma com Ver, Editar e Excluir; a caixinha da aba
// inclui todas as de baixo. O que se grava são as chaves de sempre: a de cada linha é a que a TELA usa para
// mostrar aquela subaba, então linhas com a mesma chave mudam juntas (Estoque › Anúncios e Produto x Anúncio). As
// chaves que não são subaba nenhuma (anuncios, reembolso, garantias_cpf…) não têm linha e ficam como estão.
export type Linha = {
  /** O caminho inteiro: "Cadastros › Contas › Celular". É único e serve de id. */
  id: string
  nome: string
  /** A chave que abre a subaba. Sem ela (e sem `dentro`), a linha é só para ler. */
  chave?: Resource
  /** Só abre com o Ver desta outra também (Compras › Certificações fica dentro da Compras). */
  precisa?: Resource
  /** Só o administrador abre, com ou sem grupo: sem chave, com "—" e "só administrador". */
  soAdmin?: boolean
  /** Só o Ver vale; Editar e Excluir ficam com "—". */
  soVer?: boolean
  /** Fora da conta da aba: só liga clicando nela mesma. */
  aParte?: boolean
  /** Esta outra chave também abre a subaba: com ela ligada e a própria não, a linha diz `nota`. Sem `por`, sempre. */
  abreCom?: { por?: Resource, nota: string }
  /** A tabela com colunas que o grupo pode desligar (TabelaDoGrupo.chave). */
  tabela?: string
  /** As abas da última fileira desta subaba, que abrem todas com a mesma caixinha: em cinza, ao lado do nome. */
  inclui?: string
  /** O aviso cinza fixo ao lado do nome (Mudanças: "só ver; aprovar é dos aprovadores"). */
  nota?: string
  dentro?: Linha[]
}
type Sem<T> = Omit<T, 'id' | 'dentro'> & { dentro?: Sem<Linha>[] }
const GERENTE = 'Gerente'
/** Vendas e Compras: a fileira de cima é a dos departamentos, e a permissão é a mesma nos três. Por isso, uma linha só. */
const DEPARTAMENTOS = 'Celular, Eletro, Mala'
/** Monta a aba: o caminho de cada linha, o Gerente na frente (quando a tela tem) e o resto em A–Z. */
function linha(l: Sem<Linha>, pai = ''): Linha {
  const { dentro, ...resto } = l
  const id = pai ? `${pai} › ${l.nome}` : l.nome
  if (!dentro) return { ...resto, id }
  const ordem = [...dentro].sort((a, b) => Number(b.nome === GERENTE) - Number(a.nome === GERENTE) || a.nome.localeCompare(b.nome, 'pt-BR'))
  return { ...resto, id, dentro: ordem.map((d) => linha(d, id)) }
}
const adm = (nome: string): Sem<Linha> => ({ nome, soAdmin: true })
const com = (chave: Resource, ...nomes: string[]): Sem<Linha>[] => nomes.map((nome) => ({ nome, chave }))

/** As seções e as abas na ordem do menu (M-960; da seção Retirar, só do administrador, entra só a Mudanças). */
export const ARVORE: { secao: string, abas: Linha[] }[] = ([
  ['Operação', [
    { nome: 'Estoque', dentro: [
      adm(GERENTE), adm('Conferência'), ...com('produtos', 'Anúncios', 'Produto x Anúncio'),
      { nome: 'Movimentação', chave: 'controle_estoque', tabela: 'estoque_movimentacao' },
      { nome: 'Produtos', chave: 'estoque_produtos', tabela: 'estoque_produtos' },
    ] },
    { nome: 'Marketing', dentro: [
      adm(GERENTE), ...com('marketing_criativos', 'Criativos', 'Desempenho'),
      { nome: 'Roteiros', chave: 'marketing_criativos', inclui: 'Roteiros, Personagens, Pedidos' },
      { nome: 'Lives', chave: 'marketing_lives', abreCom: { por: 'marketing_criativos', nota: 'abre com Criativos' } },
    ] },
    // "Ads" é a Conferência de antes da M-914. A Comissão (dentro do Faturamento) é só do administrador.
    { nome: 'Vendas', dentro: [
      adm(GERENTE), ...com('faturamento', 'Faturamento'),
      { nome: DEPARTAMENTOS, dentro: [{ nome: 'Ads', chave: 'marketing', inclui: 'Resumo, Horário, Conferência' }, ...com('tabela_precos', 'Contas', 'Vendas')] },
    ] },
    // M-1015 (17/12/2026): a Manutenção tem a caixinha dela (`pedidos_manutencao`); até aqui era a `erp_pedidos` da
    // Pedidos e as duas linhas mudavam juntas ("quando desmarco a flag manutenção, desmarca de pedidos. corrigir.").
    { nome: 'Pedidos', dentro: [
      adm(GERENTE), adm('Reembolsos'), ...com('devolucoes', 'Devolução'), ...com('logistica', 'Logística'), ...com('pedidos_manutencao', 'Manutenção'),
      { nome: 'Pedidos', chave: 'erp_pedidos', tabela: 'pedidos', abreCom: { por: 'controle_estoque', nota: 'abre com Estoque › Movimentação' } },
    ] },
    // Caixa, Métricas e Redes: o servidor só lê o Ver (quem vê a Caixa responde), por isso o "—".
    // M-1060 (Prévia 186, 17/12/2026): a aba Mensagens é só do administrador, como o E-mail.
    { nome: 'Atendimento', dentro: [
      adm(GERENTE), adm('E-mail'), { nome: 'Caixa', chave: 'atendimento_caixa', soVer: true }, ...com('garantias', 'Garantia'), adm('Mensagens'), { nome: 'Métricas', chave: 'atendimento_metricas', soVer: true },
      { nome: 'Redes sociais', chave: 'atendimento_redes', soVer: true }, ...com('atendimento_sites', 'Sites'), ...com('atendimento_zap', 'Zap'),
    ] },
    { nome: 'Chamados', dentro: [adm(GERENTE), ...com('chamados', 'Chamados'), { nome: 'IA de Chamado', chave: 'chamados_ia', precisa: 'chamados' }] },
  ]],
  ['Financeiro', [
    adm('Valuation'),
    // M-974 (Prévia 172, 16/12/2026, "Tudo liberado"): Pagar e Receber com as três caixinhas; o Gerente segue do
    // administrador.
    { nome: 'Contas', dentro: [adm(GERENTE), ...com('financeiro_pagar', 'Pagar'), ...com('financeiro_receber', 'Receber'), ...com('financeiro_consorcio', 'Consórcio')] },
    { nome: 'Conciliação', dentro: [adm(GERENTE), ...com('conciliacao', 'Extrato do dia', 'Pedidos', 'Resumo'), { nome: 'Margem', chave: 'margem', inclui: 'Pendentes (30d), Buscar pedido' }] },
    // M-975 (16/12/2026): o grupo só VÊ a lista (Editar e Excluir com "—"); abrir e configurar continuam do dono e do
    // admin de confiança (apps/api/app/celulares/acesso.py).
    { nome: 'Celulares', chave: 'celulares', soVer: true },
  ]],
  ['Suprimentos', [
    { nome: 'Compras', dentro: [
      adm(GERENTE), ...com('importacao', 'Lote'),
      // M-990 (16/12/2026): o Simulador (a última sub-aba, o mesmo para os três), na caixinha da Compras: Ver
      // abre, Editar grava (o servidor responde pode_editar pela mesma chave).
      { nome: DEPARTAMENTOS, dentro: [
        ...com('importacao', 'Compras', 'Cotação', 'Frete', 'Resumo', 'Simulador'), { nome: 'Certificações', chave: 'financeiro_suprimentos', precisa: 'importacao' },
      ] },
    ] },
  ]],
  ['Cadastro', [
    // As subabas e as chaves de lib/navGroups (TABS_CADASTROS). A que junta chaves diferentes abre mais uma fileira.
    { nome: 'Cadastros', dentro: [
      // M-1068 (17/12/2026): a Banco saiu da fileira; é a Conta financeira do grupo Financeiro (só administrador).
      // M-1119 (19/12/2026): a Conta financeira com as subabas Banco, Categoria e Conta financeira.
      adm('Threema'),
      { nome: 'Cadastros', dentro: [
        // Prévia 176 (17/12/2026): caixinha própria, só Ver (Editar e Excluir com "—": na tela, só o administrador grava).
        { nome: 'Atendimento', chave: 'cadastro_atendimento', soVer: true, inclui: 'Contas' }, { nome: 'Financeiro', soAdmin: true, inclui: 'Conta financeira › Banco, Conta financeira › Categoria, Conta financeira › Conta financeira, Contas › Categoria, Contas › Grupo, Contas › Tipo, Parceiro › Categoria, Parceiro › Parceiro, Regra de lançamento' },
        { nome: 'Conciliação', chave: 'cadastro_produtos', inclui: 'Centro de custo' },
        { nome: 'Estoque', chave: 'cadastro_produtos', inclui: 'Categoria, Composição, Condições, Cor, Modelo, Tag de envio' },
        { nome: 'Pedidos', chave: 'cadastro_produtos', inclui: 'Serviços, Situação, Transições' },
        { nome: 'Venda', chave: 'cadastro_produtos', inclui: 'Categoria' },
        ...com('redes_sociais', 'Marketing › Marcas x redes sociais', 'Marketing › Redes sociais'), ...com('marcas', 'Marketing › Marcas x sites'),
      ] },
      ...com('emissao_servico', 'Contabilidade'),
      { nome: 'Contas', tabela: 'contas', dentro: [...com('lojas_info', 'Contas', 'Plataforma'), ...com('cadastro', 'Celular', 'E-mail', 'Servidor')] },
      ...com('empresa', 'Empresas'), ...com('imobilizado', 'Imobilizado'),
      { nome: 'Integrações', dentro: [{ nome: 'Integrações', chave: 'integracoes', inclui: 'Integrações, Automações' }, ...com('sincronizacoes', 'Sincronizações'), ...com('alertas', 'Alertas')] },
      ...com('marketing_criativos', 'Legendas'),
      // M-966: o Histórico mostra o que todos fizeram. Por isso fica à parte: marcar a aba inteira não o dá.
      { nome: 'Usuários', soAdmin: true, dentro: [adm('Grupos'), adm('Tarefas'), adm('Usuários'), { nome: 'Histórico', chave: 'usuarios_historico', soVer: true, aParte: true }] },
    ] },
    { nome: 'Faturador', dentro: [
      // Prévia 176 (17/12/2026): o Estoque › Movimentação não abre mais o Faturador (nem o Upload NF): só a caixinha.
      { nome: 'Faturador', chave: 'nf_faturador', inclui: 'Faturador, Etiqueta, Impressão' },
      ...com('nf_faturamento', 'Faturamento NF'),
    ] },
  ]],
  ['Ouvidoria', [
    { nome: 'Jurídico', dentro: [adm(GERENTE), ...com('denuncia', 'Processos')] },
    { nome: 'Denúncia', dentro: com('denuncia', 'Anúncios e denúncias', 'Casos', 'Robô') },
  ]],
  // 18/12/2026 (Eduardo: "em mudanças libere para o usuario harry conseguir ver tbm"): a Mudanças só para VER (a lista
  // e o detalhe; Aprovar, Recusar e Cancelar seguem só dos aprovadores). Quem não é administrador e tem esta caixinha
  // pelo grupo vê o item Mudanças no fim do menu. O administrador não entra em grupo: a caixinha dele fica na janela
  // dele em Cadastros › Usuários, e só os aprovadores a mudam.
  ['Retirar', [
    { nome: 'Mudanças', chave: 'sistema_mudancas', soVer: true, nota: 'só ver; aprovar é dos aprovadores' },
  ]],
] as [string, Sem<Linha>[]][]).map(([secao, abas]) => ({ secao, abas: abas.map((a) => linha(a)) }))

/** Todas as linhas, de cima para baixo (a aba, as subabas dela…). */
export const todasAsLinhas = (linhas: readonly Linha[] = ARVORE.flatMap((s) => s.abas)): Linha[] =>
  linhas.flatMap((l) => [l, ...todasAsLinhas(l.dentro ?? [])])

/** As caixinhas que a linha junta nesta coluna: a dela mesma ou, na aba, as das subabas — sem as só do
 *  administrador, as à parte e, em Editar e Excluir, as que só têm Ver. Nenhuma = a coluna mostra "—". */
export function caixinhasDe(l: Linha, acao: Acao): Linha[] {
  if (l.dentro) return l.dentro.filter((d) => !d.aParte).flatMap((d) => caixinhasDe(d, acao))
  return l.chave && (acao === 'view' || !l.soVer) ? [l] : []
}

export type Marca = 'sim' | 'nao' | 'parte'
type MatrizLida = Readonly<Record<string, Partial<Tela> | undefined>>
/** Como a caixinha aparece: marcada, vazia ou, na aba com só algumas subabas marcadas, com o traço. */
export function marcaDa(matriz: MatrizLida, l: Linha, acao: Acao): Marca {
  const todas = caixinhasDe(l, acao)
  const n = todas.filter((c) => !!matriz[c.chave!]?.[acao] && (!c.precisa || !!matriz[c.precisa]?.view)).length
  return !n ? 'nao' : n === todas.length ? 'sim' : 'parte'
}

/** As telas que mudam ao marcar ou desmarcar a caixinha (na aba, as de todas as subabas), já com a cascata. Só as
 *  chaves destas linhas: as outras nem aparecem aqui. */
export function aoMarcar(matriz: MatrizLida, l: Linha, acao: Acao, ligar: boolean): Matriz {
  const muda: Matriz = {}
  for (const { chave, precisa } of caixinhasDe(l, acao)) {
    muda[chave!] = comCascata(matriz[chave!], acao, ligar)
    if (ligar && precisa) muda[precisa] = comCascata(muda[precisa] ?? matriz[precisa], 'view', true)
    // Sem a tela de que ela precisa, a outra sai junto: some da janela, mas continuaria abrindo pelo endereço.
    if (ligar || acao !== 'view' || !matriz[chave!]?.view) continue
    for (const { chave: outra, precisa: daqui } of todasAsLinhas()) {
      if (daqui === chave && outra && matriz[outra]?.view) muda[outra] = comCascata(matriz[outra], 'view', false)
    }
  }
  return muda
}

/** As subabas de dentro de uma subaba (Cadastros › Contas: Celular, E-mail…) ficam num quadro que o botão ao lado
 *  abre, como as colunas das tabelas: aqui, as linhas dele, de cima para baixo, com o recuo de cada uma. */
export function linhasDoQuadro(l: Linha, nivel = 0): { l: Linha, nivel: number }[] {
  return (l.dentro ?? []).flatMap((d) => [{ l: d, nivel }, ...linhasDoQuadro(d, nivel + 1)])
}
/** O botão das subabas: "todas as 7 subabas", "3 de 7 subabas" ou "nenhuma subaba" (as que o grupo VÊ; as só do
 *  administrador não contam). Com uma só que o grupo possa abrir, o nome dela (Usuários: "Histórico"). */
export function resumoDasSubabas(matriz: MatrizLida, l: Linha): string {
  const todas = linhasDoQuadro(l).map((x) => x.l).filter((x) => !!x.chave)
  const n = todas.filter((x) => marcaDa(matriz, x, 'view') === 'sim').length
  if (todas.length < 2) return todas[0]?.nome ?? 'Subabas'
  if (!n) return 'nenhuma subaba'
  return n === todas.length ? `todas as ${n} subabas` : `${n} de ${todas.length} subabas`
}

/** O aviso cinza ao lado do nome: "só administrador" ou a outra caixinha que já abre esta subaba ('' = nenhum). */
export function notaDa(matriz: MatrizLida, l: Linha): string {
  if (l.soAdmin) return 'só administrador'
  if (l.nota) return l.nota
  if (!l.abreCom || (l.chave && matriz[l.chave]?.view)) return ''
  return !l.abreCom.por || matriz[l.abreCom.por]?.view ? l.abreCom.nota : ''
}

/** O nome de cada chave pelas linhas que ela abre ("Estoque › Anúncios, Produto x Anúncio"), para a conferência de
 *  quem ganha e quem perde falar a língua da janela. A chave sem linha fica com o nome de sempre (`base`). */
export function nomesPelaArvore(base: Record<string, string>): Record<string, string> {
  const porChave = new Map<string, Map<string, string[]>>()
  for (const l of todasAsLinhas().filter((x) => x.chave)) {
    const pai = l.id.slice(0, -l.nome.length)
    const pais = porChave.get(l.chave!) ?? new Map<string, string[]>()
    porChave.set(l.chave!, pais.set(pai, [...(pais.get(pai) ?? []), l.nome]))
  }
  return { ...base, ...Object.fromEntries([...porChave].map(([chave, pais]) => [chave, [...pais].map(([pai, nomes]) => pai + nomes.join(', ')).join(' e ')])) }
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

/** As chaves da tabela na ordem dela: cada coluna e, logo depois, as opções do Filtrar dela (16/12/2026). */
export const chavesDaTabela = (tabela: TabelaDoGrupo): string[] =>
  tabela.colunas.flatMap((c) => [c.chave, ...(c.opcoes ?? []).map((o) => o.chave)])

/** Liga ou desliga uma coluna (ou uma opção do Filtrar dela) da tabela; devolve a escolha nova (as desligadas na
 *  ordem da tabela). */
export function comColuna(tabela: TabelaDoGrupo, escolha: ColunasDaTabela, chave: string, ligar: boolean): ColunasDaTabela {
  const fora = new Set(escolha.ocultas)
  if (ligar) fora.delete(chave)
  else fora.add(chave)
  return { ocultas: chavesDaTabela(tabela).filter((c) => fora.has(c)), sem_layout: escolha.sem_layout }
}

// 16/12/2026 (Eduardo: "precisa separar por layout, aí fica separado organizadamente"): no quadro das colunas, a
// tabela que tem blocos no menu Layout da tela fica nos mesmos blocos, na mesma ordem. Hoje só a Pedidos
// (apps/api/app/erp_local/static/pedidos2.js, PV_GRUPOS e pvColumns; o teste confere os nomes e as colunas).
const BLOCOS_DO_LAYOUT: Record<string, [string, string[]][]> = {
  pedidos: [
    ['Pedido', ['data', 'cliente', 'cep', 'plataforma', 'conta', 'situacao', 'total']],
    ['Estoque', ['produtos', 'sku', 'qtd', 'produtos_categoria', 'categoria_venda', 'produtos_condicoes', 'centro_custo']],
    ['Logística', ['status', 'localizacao', 'previsao_entrega', 'logistica']],
    ['Envio', ['envio', 'corte', 'imprimir', 'etiqueta', 'tag_envio', 'video_envio', 'impressao', 'nota']],
    ['Devolução', ['video_devolucao', 'devolucao']],
    ['Problemas', ['reembolso', 'chamado']],
  ],
}
export type BlocoDeColunas = { nome: string, colunas: ColunaDaTabela[] }
/** As colunas da tabela nos blocos do Layout; tabela sem blocos = um só, sem nome. Coluna que o servidor
 *  mandar e nenhum bloco tiver fica em "Outras" (nunca some do quadro). */
export function blocosDaTabela(tabela: TabelaDoGrupo): BlocoDeColunas[] {
  const blocos = BLOCOS_DO_LAYOUT[tabela.chave]
  if (!blocos) return [{ nome: '', colunas: tabela.colunas }]
  const em = new Set(blocos.flatMap(([, chaves]) => chaves))
  return [
    ...blocos.map(([nome, chaves]) => ({ nome, colunas: tabela.colunas.filter((c) => chaves.includes(c.chave)) })),
    { nome: 'Outras', colunas: tabela.colunas.filter((c) => !em.has(c.chave)) },
  ].filter((b) => b.colunas.length)
}
/** A caixinha do bloco: marcada com todas à vista; com só algumas, o traço. */
export function marcaDoBloco(bloco: BlocoDeColunas, escolha: ColunasDaTabela): Marca {
  const fora = bloco.colunas.filter((c) => escolha.ocultas.includes(c.chave)).length
  return !fora ? 'sim' : fora < bloco.colunas.length ? 'parte' : 'nao'
}
/** Liga ou desliga o bloco inteiro; os outros ficam como estão. */
export const comBloco = (tabela: TabelaDoGrupo, escolha: ColunasDaTabela, bloco: BlocoDeColunas, ligar: boolean): ColunasDaTabela =>
  bloco.colunas.reduce((e, c) => comColuna(tabela, e, c.chave, ligar), escolha)

/** O que vai para o servidor: só as tabelas das telas que o grupo abre e só o que foge do padrão. */
export function colunasParaGravar(colunas: ColunasDoGrupo, tabelas: readonly TabelaDoGrupo[], matriz: Record<string, Partial<Tela> | undefined>): ColunasDoGrupo {
  const saida: ColunasDoGrupo = {}
  for (const t of tabelas) {
    if (!matriz[t.tela]?.view) continue
    const e = escolhaDaTabela(colunas, t.chave)
    const ocultas = chavesDaTabela(t).filter((c) => e.ocultas.includes(c))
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

/** O botão da tela: "todas as 24 colunas", mais "sem Layout" quando o grupo o tira. */
export function resumoDaTabela(tabela: TabelaDoGrupo, escolha: ColunasDaTabela): string {
  const colunas = `${contagemDasColunas(tabela, escolha)} colunas`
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
/** A coluna Grupos da lista: os nomes em A–Z; "Administrador"; sem grupo, vazio (a tela põe "—"). */
export function textoDosGrupos(u: PessoaDaLista): string {
  if (u.role === 'admin') return PAPEIS.admin
  return (u.grupos ?? []).map((g) => g.nome).sort((a, b) => a.localeCompare(b, 'pt-BR')).join(', ')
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
