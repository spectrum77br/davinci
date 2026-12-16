<script setup lang="ts">
// Tabela de Preços › Tarefas (M-219, 01/12/2026; aprovada na Prévia 66). Sub-aba
// por departamento, chamada de pages/pricing/[tab].vue: uma linha por tarefa
// (Plataforma | Conta | Tarefa | Frequência | Cobrança), lida de
// GET /api/pricing/tarefas (M-218). Desde a M-823 (12/12/2026) só o
// administrador vê, adiciona, muda e exclui (o servidor confere de novo). Os
// menus da edição e o total do "Todas (N)" das células vêm de
// GET /api/pricing/tarefas/opcoes (usuários e equipes da Cobrança, só para o
// administrador). As duas leem pelo slug do ?dept= (departamento): quem vê a
// Tabela de Preços sem a permissão segmentos não tem o id da raiz.
// Moldes, copiados da aba Contas do [tab].vue: a barra (Buscar | Plataforma ▾ |
// Contas ▾ | Layout ▾ | Excel … N tarefa(s) | Adicionar Tarefa; a M-573 trocou o fim), os filtros
// (guardam as opções DESMARCADAS: vazio = tudo marcado), o Layout lembrado
// neste navegador, o Excel (~/lib/planilhaXlsx), a edição que grava na hora com
// o verde de "gravado" e a lixeira com confirmação. A tabela no visual da
// sub-aba Tabela de Preços (M-198/M-217): cabeçalho branco de 24px, 11px/600;
// linhas de 34px só com o traço de cima; 12px; sem linha vertical nem de
// grupo; sem seta na célula.
// M-347 (03/12/2026): a Tarefa inteira (nome em negrito e um item por linha, só na
// tela; o texto gravado não muda) e editada numa caixa de várias linhas; a Plataforma
// inteira e a Conta em até 3 linhas; a linha de 34px cresce com o texto.
// M-349 (03/12/2026): Frequência sem 12x e 24x no menu; "1x por semana" com o dia, só
// quando o servidor devolve dia_da_semana; a célula e o Excel sem o fim de semana.
// 04/12/2026 (pedido do Marco): "Tarefas" subiu para a linha dos departamentos (ao lado de
// Faturamento) e deixou de ser de um departamento só: com `departamentos` a tela lê as
// tarefas de cada um (as mesmas rotas, uma leitura por departamento) e mostra todas juntas,
// com o filtro Departamento ▾ e a coluna Departamento (na tarefa nova, o departamento é a
// 1ª escolha: as plataformas e as contas do menu são as dele). A tarefa continua sendo de
// UM departamento no banco (segment_id), e o "Todas (N)" das células conta as do dela. No
// mesmo pedido o título da coluna "Cobrança" virou "Informativo" (tela, Layout e Excel;
// o campo do banco e os textos do menu não mudaram). Sem `departamentos`, um só
// (segmentId/departamento/departamentoNome), como era.
// M-502 (05/12/2026, Prévia 97; pedido do dono): a tarefa tem UM OU MAIS centros de custo
// (segment_ids, M-501). A célula Centro de custo, na nova e na gravada, é um menu de
// caixinhas como os de Plataforma e Contas ("Marcar todas · Limpar", os centros A–Z, pelo
// menos um para gravar) e mostra os nomes com vírgula ("Celular, Eletro"). Plataformas e
// contas são as da soma dos centros marcados, e o "Todas (N)" também; o menu Contas vem
// separado por centro (o nome como título). Desmarcar um centro tira o que só existia nele.
// A lista é lida UMA vez, sem o centro (a M-501 devolve cada tarefa uma vez); as opções
// continuam uma leitura por centro. O filtro Centro de custo ▾ mostra a tarefa que tem
// algum dos marcados. Com um centro só, tudo como antes.
// M-505 (05/12/2026, Prévia 98; pedido do dono): a coluna "Informativo" virou "Observação"
// (tela e Layout; a chave do Layout continua `cobranca`, para ninguém perder o Layout salvo) e
// mostra duas coisas, cada uma podendo ser ninguém: a Cobrança (Nenhuma, Plataforma, Equipes ou
// um usuário; "nenhuma" é da M-504) e o Informativo (Nenhum, Equipes ou um usuário: quem só
// recebe o aviso pelo Threema, sem cobrança — informativo_tipo/informativo_usuario_id da M-504).
// A célula tem duas linhas ("Cobrança: X" / "Informativo: Y"); o menu, um bloco para cada (uma
// escolha por bloco); gravar manda só o par do bloco mexido; o Excel ganha as duas colunas.
// M-573 (06/12/2026, pedido do dono; regra 18): incluir e excluir como Estoque › Produtos, com a
// peça comum da M-550 (composables/useSelecaoLote.ts, components/SelecaoLote*.vue). Saiu a coluna
// da lixeira (Ações): na 1ª coluna, a caixinha de seleção (cabeçalho vazio, fora do Layout e do
// Excel; o clique nela só marca, não abre a edição). Na barra, à esquerda: Buscar tarefa... |
// Centro de custo | Plataforma | Contas | Layout | Excel | + Incluir (branco; a mesma linha nova
// do "Adicionar Tarefa", que saiu — o ✓ e o ✕ dela ficam na célula da Tarefa); à direita, a peça:
// Selecionar todos | lixeira | "9 tarefas · 0 selecionadas" ×. A lixeira abre "Excluir
// selecionadas" com cada tarefa por nome · Centro de custo · Plataforma ("desconto · Celular ·
// Amazon" e "desconto · Celular · ML"), a pergunta da lixeira de hoje e o aviso de que a cobrança
// e o informativo pelo Threema delas param de sair; sem detalhe do servidor, o Excluir liga logo.
// A rota é POST /api/pricing/tarefas/excluir-varios: cada uma pela exclusão de hoje (só
// administrador; o Resumo já gravado fica). As recusadas continuam marcadas, com o motivo no aviso
// do fim. Busca e filtros limpam a seleção; nunca vai ao servidor tarefa escondida. Só o
// administrador inclui e exclui: para os outros, + Incluir, caixinhas e lixeira desligados, com a
// dica "Só administrador".
// M-718 (10/12/2026, Prévia 132): o mesmo componente é a sub-aba Tarefas dos Gerentes das outras telas
// (o Estoque primeiro), com `area`: a lista é PRÓPRIA da área (as rotas levam ?area= e o Incluir grava a
// área; a Vendas, sem `area`, lê e grava como antes, letra por letra). `vazio`: a frase da lista vazia
// do Gerente da área (a Vendas não tem). O Layout de cada área fica guardado à parte neste navegador.
// M-721 (10/12/2026, Prévia 134; pedido do dono): o Layout ▾ lista as 6 colunas na ordem da tabela
// (Centro de custo, Plataforma, Conta, Tarefa, Frequência, Observação), cada uma com a caixinha (a
// Plataforma também sai da tela agora) e o "Filtrar" (molde: Layout da Compras › Compras). Os filtros
// de Centro de custo, Plataforma e Conta são os mesmos dos botões da barra; nenhum fica guardado
// (só as colunas, como antes, nas mesmas chaves). O Excel sai com o filtrado e o visível.
// M-722 (10/12/2026, Prévia 134; pedido do dono): o Gerente da Marketing (`area="marketing"`). A tarefa
// de lá não tem centro de custo, plataforma, conta nem cobrança: as colunas são Marcas, Redes sociais,
// Tarefa, Frequência e Observação (SÓ "Informativo: …"); a barra, Buscar tarefa… | Marcas ▾ | Redes
// sociais ▾ | Layout ▾ | Excel | + Incluir (os dois botões são os mesmos "Filtrar" das colunas). As
// marcas (Cadastros › Marcas) e as redes vêm de /tarefas/opcoes?area=marketing; a linha nova e a
// edição trocam Centro de custo/Plataforma/Contas por Marcas e Redes sociais (várias de cada) e deixam
// só o Informativo (Nenhum ou um usuário). A Vendas e as outras áreas não mudam (`ehMkt` falso).
// M-728 (10/12/2026; pedido do dono): o Gerente da Contas (Financeiro › Contas › Gerente, `area="contas"`,
// só administrador). Também sem o centro da Vendas: as colunas são Centro de custo (o CADASTRO de centros,
// vários, opcional: vazio = "—"), Agente (no lugar de Plataforma e Conta, de propósito), Tarefa, Frequência
// e Observação (Cobrança: Nenhuma ou um usuário; Informativo: Nenhum ou um usuário — sem "Plataforma" e
// sem Equipes); a barra, Buscar tarefa… | Centro de custo ▾ | Agente ▾ | Layout ▾ | Excel | + Incluir (os
// dois botões são os "Filtrar" das colunas, no mesmo laço da Marketing). O Agente: primeiro o "Tipo de
// agente" (Todos (fornecedores e clientes) | Só fornecedores | Só clientes); sem nome marcado, a tarefa vale
// para todos daquele tipo (a célula mostra "Todos", "Fornecedores" ou "Clientes"); com nomes, os nomes A–Z
// (o que sumiu do cadastro, "(agente excluído)"). Os centros e os agentes (Financeiro › Fornecedor/Cliente)
// vêm de /tarefas/opcoes?area=contas. A Vendas, a Marketing e as outras áreas não mudam (`ehContas` falso).
// M-801 (11/12/2026): o Gerente da Valuation e o da Compras (`ehSoTarefa`), como a Contas sem o Centro de custo
// e sem o Agente: as colunas Tarefa, Frequência e Observação (Cobrança: Nenhuma ou um usuário; Informativo:
// Nenhum ou um usuário); a barra, Buscar tarefa… | Layout ▾ | Excel | + Incluir. `comoContas` = a Contas e elas.
// M-828 (13/12/2026, pedido do dono; vale em todas as abas Gerente): a célula Plataforma mostra só o
// SÍMBOLO de cada plataforma (PlataformaSimbolo), com o nome ao passar o mouse; "Todas (N)" vira os N
// símbolos (plataformasDaCelula). O leitor de tela lê o texto de antes ("Amazon, ML" ou "Todas (4)", sr-only;
// os símbolos ficam aria-hidden, com o nome de cada um no title). Filtros, busca e Excel continuam pelo nome.
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, Check, ChevronDown, Download, Loader2, Plus, Search, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { isoToday } from '~/lib/date'
import { gerarXlsx, TIPO_XLSX, type CelulaPlanilha } from '~/lib/planilhaXlsx'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { usePlataformas } from '~/composables/usePlataformas'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { plataformasVendas } from '~/lib/plataformasVendas'

type DepartamentoDasTarefas = { slug: string; nome: string; segmentId: string }
const props = defineProps<{
  segmentId?: string
  departamentoNome?: string
  departamento?: string
  departamentos?: DepartamentoDasTarefas[]
  // M-718: a área do Gerente ('estoque'…); sem ela (ou 'vendas'), a Vendas, como antes.
  area?: string
  // M-718: a frase da lista vazia (sem ela, a tabela vazia de antes).
  vazio?: string
}>()
// M-718: a área nas rotas (só fora da Vendas: a Vendas manda os mesmos endereços de antes).
const areaDaTela = props.area && props.area !== 'vendas' ? props.area : ''
function comArea(url: string): string {
  if (!areaDaTela) return url
  return `${url}${url.includes('?') ? '&' : '?'}area=${encodeURIComponent(areaDaTela)}`
}
// M-722: a área sem centro de custo (Marcas e Redes sociais no lugar de Centro/Plataforma/Conta).
const ehMkt = areaDaTela === 'marketing'
// M-728: a Contas — Centro de custo (do cadastro de centros) e Agente no lugar de Centro/Plataforma/Conta.
const ehContas = areaDaTela === 'contas'
// M-801: a Valuation e a Compras — só Tarefa, Frequência e Observação (sem centro nenhum e sem Agente).
// São as AREAS_SO_TAREFA_WEB de lib/gerentes.ts, escritas aqui por extenso (sem nome novo no import, que os
// testes das telas dublam; tests/gerentes-valuation-compras-m801.cjs confere).
const ehSoTarefa = areaDaTela === 'valuation' || areaDaTela === 'compras' || areaDaTela === 'juridico'
// A Cobrança da Contas (Nenhuma ou um usuário, sem Plataforma e sem Equipes): a Contas e as do M-801.
const comoContas = ehContas || ehSoTarefa
// As áreas sem o centro da Vendas (os segments): a Marketing, a Contas, a Valuation e a Compras (uma
// leitura só, sem ?dept=).
const semCentro = ehMkt || comoContas
// O Layout guardado: o da Vendas como antes; o de cada área, à parte.
const PREFIXO_GUARDADO = areaDaTela ? `gerente.${areaDaTela}.tarefas` : 'precos.tarefas'
// 'mudou': depois de criar ou excluir (o [tab].vue relê o "Tarefas (N)").
const emit = defineEmits<{ (e: 'mudou'): void }>()

const { api } = useApi()
// Incluir, mudar e excluir: só o administrador (o papel mesmo, como na rota).
const podeEditar = useIsAdmin()

// M-505: a cobrança pode ser "nenhuma" (M-504) e a tarefa tem o Informativo ("nenhum" é o padrão).
type CobrancaTipo = 'nenhuma' | 'plataforma' | 'equipe' | 'usuario'
type InformativoTipo = 'nenhum' | 'equipe' | 'usuario'
type Campo = 'departamento' | 'plataformas' | 'contas' | 'tarefa' | 'frequencia' | 'cobranca' | 'marcas' | 'redes' | 'centro' | 'agente'
// equipe = o rótulo da coluna Equipe da aba Contas ("1", "1 / 2" ou null).
// segment_id = o centro de custo da conta (M-501): a mesma loja em dois centros são duas contas.
type ContaDaTarefa = { id: string; nome: string; plataforma: string; equipe: string | null; segment_id?: string | null }
type Usuario = { id: string; nome: string }
// M-722: uma marca de Cadastros › Marcas (a tarefa da Marketing guarda o id; o nome é o de hoje).
type MarcaDaTarefa = { id: string; nome: string }
// M-728 (Contas): o centro do cadastro de centros e o agente do Financeiro › Fornecedor/Cliente (o papel
// diz qual). O tipo: todos os agentes, só os fornecedores ou só os clientes.
type CentroDaTarefa = { id: string; nome: string }
type AgenteTipo = 'todos' | 'fornecedor' | 'cliente'
type AgenteDaTarefa = { id: string; nome: string; papel: string }
type Tarefa = {
  id: string
  // M-502: os centros da tarefa (M-501), A–Z pelo nome; o segment_id é o 1º deles (o de
  // antes, que o servidor ainda devolve). Os da tela saem de centrosDaTarefa. M-722: null e [] na
  // Marketing.
  segment_id: string | null
  segment_ids?: string[]
  plataformas: string[]
  contas: ContaDaTarefa[]
  tarefa: string
  vezes_por_dia: number
  fim_de_semana: boolean
  // M-349: semanal = número (0 = segunda … 6 = domingo); null = diária. Só vem
  // quando o servidor já aceita a tarefa semanal.
  dia_da_semana?: number | null
  cobranca_tipo: CobrancaTipo
  cobranca_usuario: Usuario | null
  // M-505: o Informativo (M-504). Sem a chave (servidor de antes) vale "nenhum". Tipo
  // "usuario" sem usuário = a pessoa foi apagada (a célula mostra "—").
  informativo_tipo?: InformativoTipo
  informativo_usuario_id?: string | null
  informativo_usuario?: Usuario | null
  ativo: boolean
  criado_em: string
  criado_por_nome: string | null
  ultimo_disparo_em: string | null
  // M-722 (só na Marketing): as marcas A–Z e as redes (códigos) na ordem das colunas.
  marcas?: MarcaDaTarefa[]
  redes?: string[]
  // M-728 (só na Contas): os ids GRAVADOS (centro_custo_ids, agente_ids) e os que ainda existem no
  // cadastro (centros_custo na ordem do cadastro; agentes A–Z); o tipo do agente ("todos" sem a chave).
  centro_custo_ids?: string[]
  centros_custo?: CentroDaTarefa[]
  agente_tipo?: AgenteTipo
  agente_ids?: string[]
  agentes?: AgenteDaTarefa[]
}
type Opcoes = {
  plataformas: { valor: string; rotulo: string }[]
  contas: ContaDaTarefa[]
  usuarios: Usuario[]
  equipes: { equipe: number; nome?: string | null; nomes: string[] }[]
  // M-722 (só na Marketing): as marcas ativas A–Z e as redes sociais (código e nome).
  marcas?: MarcaDaTarefa[]
  redes?: { valor: string; rotulo: string }[]
  // M-728 (só na Contas): os centros do cadastro (na ordem dele) e os fornecedores e clientes (A–Z).
  centros_custo?: CentroDaTarefa[]
  agentes?: AgenteDaTarefa[]
}
// Uma linha da tela: a tarefa gravada ou a nova (a do "+ Incluir", no alto; M-573).
type Linha = {
  id: string
  nova: boolean
  // M-502: os centros da linha (chaves de `deptos`), A–Z; [] na nova sem escolha.
  deptos: string[]
  plataformas: string[]
  contas: ContaDaTarefa[]
  tarefa: string
  vezes: number | null
  fimDeSemana: boolean
  dia: number | null
  cobrancaTipo: CobrancaTipo | null
  cobrancaUsuario: Usuario | null
  // M-505: a nova começa em "nenhum".
  informativoTipo: InformativoTipo
  informativoUsuario: Usuario | null
  // M-722 (Marketing): as marcas e as redes da linha ([] fora dela).
  marcas: MarcaDaTarefa[]
  redes: string[]
  // M-728 (Contas): os centros (os que existem), o tipo do agente (null só fora da Contas), os ids
  // gravados dos agentes e os que existem ([] e "todos" fora dela).
  centros: CentroDaTarefa[]
  agenteTipo: AgenteTipo | null
  agenteIds: string[]
  agentes: AgenteDaTarefa[]
}

// M-722: as redes sociais da Marketing, na ordem das colunas (o espelho de lib/redesSociais.ts; o
// servidor manda as mesmas em /tarefas/opcoes — enquanto o cadastro Redes sociais, M-720, não
// estiver no ar, são estas 6).
const REDES_PADRAO: { valor: string; rotulo: string }[] = [
  { valor: 'instagram', rotulo: 'Instagram' },
  { valor: 'facebook', rotulo: 'Facebook' },
  { valor: 'twitter', rotulo: 'X (Twitter)' },
  { valor: 'tiktok', rotulo: 'TikTok' },
  { valor: 'youtube', rotulo: 'YouTube' },
  { valor: 'shopee', rotulo: 'Shopee Vídeo' },
]

// M-769 (11/12/2026): o nome da plataforma é o do cadastro de Plataforma (M-756), pela troca da
// Vendas (lib/plataformasVendas.ts: 'mercadolivre' → o nome do ml), o mesmo da aba Contas. O que
// /tarefas/opcoes traz (também do cadastro, no servidor) vale primeiro.
const { nomeNaVendas } = plataformasVendas(usePlataformas())

// As vezes por dia do menu: os horários se dividem por igual nas 24 horas, a partir
// das 09:00 (o disparo calcula igual, M-220). M-349: saíram 12 e 24 (o servidor ainda
// aceita; a tarefa gravada com elas mostra a dela, só no menu dela — vezesDoMenu).
const VEZES_POR_DIA = [1, 2, 3, 4, 6, 8]

// M-349: a semanal (dia_da_semana: 0 = segunda … 6 = domingo), sempre às 09:00.
const DIAS_DA_SEMANA = ['Segunda-feira', 'Terça-feira', 'Quarta-feira', 'Quinta-feira', 'Sexta-feira', 'Sábado', 'Domingo']
const DIAS_NA_CELULA = ['segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado', 'domingo']

// Semanal = dia_da_semana com número de 0 a 6 (o 0 vale); null ou ausente = diária.
function ehSemanal(dia: number | null | undefined): dia is number {
  return typeof dia === 'number' && Number.isInteger(dia) && dia >= 0 && dia <= 6
}

const NOVA = 'nova'

function comparar(a: string, b: string): number {
  return a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })
}

function rotuloPlataforma(p: string): string {
  return opcoes.value?.plataformas.find((o) => o.valor === p)?.rotulo ?? nomeNaVendas(p)
}

function ordenarPlataformas(lista: string[]): string[] {
  return Array.from(new Set(lista)).sort((a, b) => comparar(rotuloPlataforma(a), rotuloPlataforma(b)))
}

// 09:00 + k × (24 ÷ vezes), k = 0 … vezes − 1, na ordem a partir das 09:00.
function horarios(vezes: number): string[] {
  const passo = 24 / vezes
  return Array.from({ length: vezes }, (_, k) => `${String((9 + k * passo) % 24).padStart(2, '0')}:00`)
}

function textoHorarios(vezes: number): string {
  return `Horários: ${horarios(vezes).join(', ')}.`
}

// À direita de cada opção do menu Frequência.
function detalheVezes(vezes: number): string {
  return vezes === 1 ? 'às 09:00' : `a cada ${24 / vezes} h`
}

// M-349: a célula e o Excel não citam mais o fim de semana (ele segue no menu e no
// disparo): "2x ao dia"; a semanal, "1x por semana · segunda".
function textoFrequencia(vezes: number | null, dia: number | null | undefined, vazio = '—'): string {
  if (ehSemanal(dia)) return `1x por semana · ${DIAS_NA_CELULA[dia]}`
  if (!vezes) return vazio
  return `${vezes}x ao dia`
}

// Nomes curtos (M-348): "Plataforma", "Equipes" ou só o nome do usuário.
// M-505: "Nenhuma" e o usuário apagado (tipo "usuario" sem usuário) = "—"; `vazio` é só para
// a tarefa nova sem escolha ("— escolha —").
function textoCobranca(tipo: CobrancaTipo | null, usuario: Usuario | null, vazio = '—'): string {
  if (tipo === 'plataforma') return 'Plataforma'
  if (tipo === 'equipe') return 'Equipes'
  if (tipo === 'usuario' && usuario) return usuario.nome
  if (tipo === 'nenhuma' || tipo === 'usuario') return '—'
  return vazio
}

// M-505: o Informativo na célula e no Excel — "Equipes" ou o nome; "Nenhum" (ou sem a chave,
// servidor de antes) e o usuário apagado = "—".
function textoInformativo(tipo: InformativoTipo | null | undefined, usuario: Usuario | null | undefined): string {
  if (tipo === 'equipe') return 'Equipes'
  if (tipo === 'usuario' && usuario) return usuario.nome
  return '—'
}

// tarefas-<departamento>-<data>.xlsx, como o contas-<departamento>-<data>.xlsx da
// aba Contas (o departamento em minúsculas, sem acento). Com mais de um
// departamento na tela (04/12/2026), sem o nome: tarefas-<data>.xlsx.
function nomeArquivoExcel(departamento: string, dia: string): string {
  const slug = (departamento || '')
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .trim()
    .toLowerCase()
    .replace(/\s+/g, '-')
  return slug ? `tarefas-${slug}-${dia}.xlsx` : `tarefas-${dia}.xlsx`
}

// ------------------------------------------------------------ departamentos
// Os departamentos da tela: a lista de `departamentos` ou, sem ela, o único de
// segmentId/departamento. A chave é o slug (ou, sem ele, o id da raiz).
type Depto = { chave: string; slug: string; nome: string; segmentId: string }
const deptos = computed<Depto[]>(() => {
  // M-722: a Marketing não tem centro — um só "departamento" vazio (a lista e as opções leem só com
  // ?area=marketing; os centros da página não entram). M-728: a Contas também (o centro dela é outro, o do
  // cadastro de centros, por tarefa).
  if (semCentro) return [{ chave: areaDaTela, slug: '', nome: '', segmentId: '' }]
  if (props.departamentos) {
    return props.departamentos
      .filter((d) => d.slug || d.segmentId)
      .map((d) => ({ chave: d.slug || d.segmentId, slug: d.slug, nome: d.nome, segmentId: d.segmentId }))
  }
  const chave = props.departamento || props.segmentId || ''
  if (!chave) return []
  return [{ chave, slug: props.departamento || '', nome: props.departamentoNome || '', segmentId: props.segmentId || '' }]
})
// Mais de um: aparecem o filtro Departamento ▾ e a coluna Departamento.
const variosDeptos = computed(() => deptos.value.length > 1)

function deptoPorChave(chave: string): Depto | undefined {
  return deptos.value.find((d) => d.chave === chave)
}

function nomeDoDepto(chave: string): string {
  return deptoPorChave(chave)?.nome ?? ''
}

// M-502: os centros A–Z pelo nome — as opções do menu Centro de custo da linha.
const centrosAZ = computed(() => deptos.value.slice().sort((a, b) => comparar(a.nome, b.nome)))

// Só os centros da tela, A–Z, sem repetir.
function ordenarCentros(chaves: string[]): string[] {
  return centrosAZ.value.filter((d) => chaves.includes(d.chave)).map((d) => d.chave)
}

// "Celular, Eletro" (M-502): os nomes dos centros, com vírgula.
function textoCentros(chaves: string[], vazio = '—'): string {
  return chaves.length ? chaves.map(nomeDoDepto).join(', ') : vazio
}

// ------------------------------------------------------------------ dados
const tarefas = ref<Tarefa[]>([])
// O que os menus oferecem em cada departamento (GET /tarefas/opcoes dele).
const opcoesPorDepto = ref<Record<string, Opcoes>>({})

// Várias opções numa só: as plataformas uma vez cada e as contas somadas (M-501: a conta é de
// um centro só, então a soma não repete).
function juntarOpcoes(lista: Opcoes[]): Opcoes | null {
  if (!lista.length) return null
  if (lista.length === 1) return lista[0]
  const plataformas = new Map<string, { valor: string; rotulo: string }>()
  const contas = new Map<string, ContaDaTarefa>()
  for (const o of lista) {
    for (const p of o.plataformas) if (!plataformas.has(p.valor)) plataformas.set(p.valor, p)
    for (const c of o.contas) if (!contas.has(c.id)) contas.set(c.id, c)
  }
  return {
    plataformas: Array.from(plataformas.values()),
    contas: Array.from(contas.values()),
    usuarios: lista.find((o) => o.usuarios.length)?.usuarios ?? [],
    equipes: lista.find((o) => o.equipes.length)?.equipes ?? [],
  }
}

// As de todos juntas: os rótulos das plataformas, a conta pelo id e os usuários
// e as equipes da Cobrança (os mesmos em todo departamento). O que é DOS centros
// da linha (as plataformas e as contas do menu, o "Todas (N)") sai de opcoesDe.
const opcoes = computed<Opcoes | null>(() =>
  juntarOpcoes(deptos.value.map((d) => opcoesPorDepto.value[d.chave]).filter((o): o is Opcoes => !!o)))

// As opções dos centros de uma linha, somadas (M-502: uma linha pode ter vários); com
// um departamento só na tela, as dele.
function opcoesDe(centros: string[] = []): Opcoes | null {
  if (!variosDeptos.value) return opcoes.value
  return juntarOpcoes(centros.map((c) => opcoesPorDepto.value[c]).filter((o): o is Opcoes => !!o))
}

// M-502: centro (o segment_id da raiz) → a chave dele na tela. O id que a página manda ou,
// sem ele (quem vê a Tabela de Preços sem a permissão segmentos), o centro das contas que
// /tarefas/opcoes daquele centro devolve (cada conta traz o dela, M-501).
const chavePorCentro = computed(() => {
  const mapa = new Map<string, string>()
  for (const d of deptos.value) if (d.segmentId) mapa.set(d.segmentId, d.chave)
  for (const d of deptos.value) {
    for (const c of opcoesPorDepto.value[d.chave]?.contas ?? []) {
      if (c.segment_id && !mapa.has(c.segment_id)) mapa.set(c.segment_id, d.chave)
    }
  }
  return mapa
})

// Os centros de uma tarefa gravada na tela (chaves de `deptos`, A–Z): os segment_ids dela
// (sem eles, o segment_id). Centro fora da tela fica de fora. Com um centro só na tela,
// é ele (a lista já veio só com as tarefas dele).
function centrosDaTarefa(t: Pick<Tarefa, 'segment_id' | 'segment_ids'>): string[] {
  if (!variosDeptos.value) return deptos.value.length ? [deptos.value[0].chave] : []
  const ids = t.segment_ids?.length ? t.segment_ids : [t.segment_id]
  return ordenarCentros(ids.map((id) => chavePorCentro.value.get(id) ?? ''))
}

// O centro de uma conta (chave de `deptos`): o segment_id dela ou, sem ele, o das opções em
// que ela veio.
function centroDaConta(c: ContaDaTarefa): string | undefined {
  const pelaConta = c.segment_id ? chavePorCentro.value.get(c.segment_id) : undefined
  return pelaConta ?? deptos.value.find((d) => opcoesPorDepto.value[d.chave]?.contas.some((x) => x.id === c.id))?.chave
}
const carregando = ref(true)
const erro = ref('')

function textoErro(e: any, padrao: string): string {
  const d = e?.data?.detail
  if (typeof d === 'string' && d) return d
  return d?.mensagem || d?.message || d?.code || padrao
}

// O departamento na busca: o slug do ?dept= ou, sem ele, o id da raiz.
function consultaDepartamento(d: Depto): string {
  if (d.slug) return `?dept=${encodeURIComponent(d.slug)}`
  if (d.segmentId) return `?segment_id=${encodeURIComponent(d.segmentId)}`
  return ''
}

// Resposta de um departamento anterior ainda no ar é descartada. M-502: a lista
// numa leitura só — com vários centros na tela, sem o centro (a M-501 devolve
// cada tarefa uma vez, com os centros dela); com um só, a dele, como antes — e
// as opções, uma por centro (os menus e o "Todas (N)" somam as dos centros da
// linha). Todas ao mesmo tempo; a que falhar mostra o erro e as outras entram.
let seqCarga = 0
async function carregar() {
  const lista = deptos.value
  const minha = ++seqCarga
  if (!lista.length) {
    tarefas.value = []
    opcoesPorDepto.value = {}
    carregando.value = false
    return
  }
  carregando.value = true
  erro.value = ''
  const qsLista = variosDeptos.value ? '' : consultaDepartamento(lista[0])
  const [tar, ...ops] = await Promise.allSettled([
    api<Tarefa[]>(comArea(`/api/pricing/tarefas${qsLista}`)),
    ...lista.map((d) => api<Opcoes>(comArea(`/api/pricing/tarefas/opcoes${consultaDepartamento(d)}`))),
  ])
  if (minha !== seqCarga) return
  const porDepto: Record<string, Opcoes> = {}
  let falha = ''
  // Leitura que falhou não apaga o que já estava na tela.
  if (tar.status === 'fulfilled') tarefas.value = tar.value
  else falha = textoErro(tar.reason, 'load_failed')
  ops.forEach((op, i) => {
    if (op.status === 'fulfilled') porDepto[lista[i].chave] = op.value as Opcoes
    else if (!falha) falha = textoErro(op.reason, 'load_failed')
  })
  opcoesPorDepto.value = { ...opcoesPorDepto.value, ...porDepto }
  erro.value = falha
  carregando.value = false
}

// M-349: a semanal só aparece quando o servidor devolve dia_da_semana (alguma tarefa
// do departamento traz a chave, mesmo com null). Sem ela, nem a tela manda o campo.
const temDiaDaSemana = computed(() => tarefas.value.some((t) => 'dia_da_semana' in t))

function tarefaPorId(id: string): Tarefa | undefined {
  return tarefas.value.find((t) => t.id === id)
}

function contaPorId(id: string): ContaDaTarefa | undefined {
  return opcoes.value?.contas.find((c) => c.id === id)
}

// Linhas A–Z: pelo rótulo das plataformas e depois pela tarefa (como o servidor).
function chaveOrdem(t: Tarefa): string {
  // M-722: na Marketing, pelas marcas (A–Z).
  if (ehMkt) return (t.marcas ?? []).map((m) => m.nome).sort(comparar).join(', ')
  // M-728: na Contas, depois do centro, pelo texto da célula Agente.
  if (ehContas) return textoAgenteDaTarefa(t)
  // M-801: na Valuation e na Compras, só pela tarefa.
  if (ehSoTarefa) return ''
  return t.plataformas.map(rotuloPlataforma).sort(comparar).join(', ')
}

// Com vários departamentos: primeiro o departamento (A–Z, a ordem dos botões), depois como era.
// M-502: pelos nomes dos centros da tarefa ("Celular" antes de "Celular, Eletro", que vem
// antes de "Eletro"). Com vários na tela, a tarefa sem nenhum centro da tela não entra (a
// tela de antes lia só os da barra). M-728: na Contas, pelos centros do cadastro da tarefa (sem centro, antes).
const tarefasOrdenadas = computed(() =>
  tarefas.value
    .map((t) => ({ t, centros: ehContas ? textoCentrosCusto(t.centros_custo ?? [], '') : ehSoTarefa ? '' : textoCentros(centrosDaTarefa(t), '') }))
    .filter((x) => x.centros || !variosDeptos.value)
    .sort((a, b) =>
      comparar(a.centros, b.centros)
      || comparar(chaveOrdem(a.t), chaveOrdem(b.t))
      || comparar(a.t.tarefa, b.t.tarefa))
    .map((x) => x.t),
)

// --------------------------------------------------------------- filtros
const busca = ref('')
// Departamento ▾ (04/12/2026): guarda os DESMARCADOS, como os outros (vazio = todos).
const deptosDesmarcados = ref<string[]>([])
const plataformasDesmarcadas = ref<string[]>([])
// Contas ▾: pelo nome da conta, como na aba Contas ("atlas" vale para a atlas
// de todas as plataformas). Guarda o nome (minúsculo) DESMARCADO.
const nomesDesmarcados = ref<string[]>([])

function chaveNome(nome: string): string {
  return (nome || '').trim().toLocaleLowerCase('pt-BR')
}

function alternarNaLista(lista: string[], valor: string): string[] {
  return lista.includes(valor) ? lista.filter((v) => v !== valor) : [...lista, valor]
}

// As opções dos filtros: as plataformas e os nomes de conta das tarefas do departamento, A–Z.
const opcoesFiltroPlataforma = computed(() =>
  ordenarPlataformas(tarefas.value.flatMap((t) => t.plataformas)),
)

const opcoesFiltroContas = computed<{ valor: string; rotulo: string }[]>(() => {
  const porChave = new Map<string, string>()
  for (const t of tarefas.value) {
    for (const c of t.contas) {
      const chave = chaveNome(c.nome)
      if (!porChave.has(chave)) porChave.set(chave, (c.nome || '').trim())
    }
  }
  return Array.from(porChave, ([valor, rotulo]) => ({ valor, rotulo })).sort((x, y) => comparar(x.rotulo, y.rotulo))
})

// "Centro de custo (2)" (M-500; antes "Departamento (2)"): com filtro parcial, o botão mostra quantos estão marcados.
const rotuloFiltroDeptos = computed(() => {
  const marcados = deptos.value.filter((d) => !deptosDesmarcados.value.includes(d.chave)).length
  return marcados < deptos.value.length ? `Centro de custo (${marcados})` : 'Centro de custo'
})

// "Contas (2)": com filtro parcial, o botão mostra quantas estão marcadas.
const rotuloFiltroContas = computed(() => {
  const total = opcoesFiltroContas.value.length
  const marcadas = opcoesFiltroContas.value.filter((o) => !nomesDesmarcados.value.includes(o.valor)).length
  return marcadas < total ? `Contas (${marcadas})` : 'Contas'
})

// Uma tarefa sai pelo filtro quando TODAS as plataformas (ou contas) dela estão
// desmarcadas; a que não tem nenhuma fica. M-502: o mesmo no Centro de custo — a
// tarefa fica se tiver algum dos centros marcados.
const tarefasVisiveis = computed(() => {
  const q = busca.value.trim().toLocaleLowerCase('pt-BR')
  const pd = plataformasDesmarcadas.value
  const nd = nomesDesmarcados.value
  const dd = deptosDesmarcados.value
  // M-721: os "Filtrar" do Layout das colunas sem botão na barra (Tarefa, Frequência, Observação).
  const fc = Object.entries(filtrosColunas.value).filter(([, d]) => d.length)
  return tarefasOrdenadas.value.filter((t) => {
    const centros = centrosDaTarefa(t)
    if (dd.length && centros.every((c) => dd.includes(c))) return false
    if (pd.length && t.plataformas.length && t.plataformas.every((p) => pd.includes(p))) return false
    if (nd.length && t.contas.length && t.contas.every((c) => nd.includes(chaveNome(c.nome)))) return false
    for (const [chave, d] of fc) {
      const valores = valoresDaColuna(chave, t)
      if (valores.length && valores.every((v) => d.includes(v.valor))) return false
    }
    if (!q) return true
    if (ehMkt) {
      return [t.tarefa, ...(t.marcas ?? []).map((m) => m.nome), ...(t.redes ?? []).map(rotuloRede)]
        .some((s) => (s || '').toLocaleLowerCase('pt-BR').includes(q))
    }
    // M-728: na Contas, a tarefa, os centros e o Agente (o texto da célula e os nomes).
    if (ehContas) {
      return [t.tarefa, ...(t.centros_custo ?? []).map((c) => c.nome), textoAgenteDaTarefa(t), ...(t.agentes ?? []).map((a) => a.nome)]
        .some((s) => (s || '').toLocaleLowerCase('pt-BR').includes(q))
    }
    return [t.tarefa, ...centros.map(nomeDoDepto), ...t.plataformas.map(rotuloPlataforma), ...t.contas.map((c) => c.nome)]
      .some((s) => (s || '').toLocaleLowerCase('pt-BR').includes(q))
  })
})

// ---------------------------------------------------------------- Layout
// Plataforma sempre; as outras, lembradas neste navegador.
// 04/12/2026: a coluna "Cobrança" passou a se chamar "Informativo" (só o título:
// a chave guardada no navegador e o campo do banco continuam `cobranca`); e, com
// vários departamentos na tela, entra a coluna Departamento.
// M-505 (05/12/2026): o título agora é "Observação" (Cobrança + Informativo); a chave
// continua `cobranca` — o Layout salvo antes (até com a coluna escondida) fica igual.
// M-478 (04/12/2026): na ordem de fábrica (a do "Ordem original"). Arrastando a linha no
// Layout ▾ (peça comum, M-470), as 5 dele mudam de lugar; a Plataforma fica parada e a
// lixeira, no fim. Marcar e desmarcar não mexem na ordem.
// M-722: a Marketing tem as suas 5 (Marcas, Redes sociais, Tarefa, Frequência, Observação).
// M-728: a Contas também (Centro de custo, Agente, Tarefa, Frequência, Observação); sem Plataforma e Conta.
// M-801: a Valuation e a Compras, as 3 (Tarefa, Frequência, Observação).
const COLUNAS = ehMkt
  ? [
      { chave: 'marcas', rotulo: 'Marcas' },
      { chave: 'redes', rotulo: 'Redes sociais' },
      { chave: 'tarefa', rotulo: 'Tarefa' },
      { chave: 'frequencia', rotulo: 'Frequência' },
      { chave: 'cobranca', rotulo: 'Observação' },
    ]
  : ehContas
  ? [
      { chave: 'centro', rotulo: 'Centro de custo' },
      { chave: 'agente', rotulo: 'Agente' },
      { chave: 'tarefa', rotulo: 'Tarefa' },
      { chave: 'frequencia', rotulo: 'Frequência' },
      { chave: 'cobranca', rotulo: 'Observação' },
    ]
  : ehSoTarefa
  ? [
      { chave: 'tarefa', rotulo: 'Tarefa' },
      { chave: 'frequencia', rotulo: 'Frequência' },
      { chave: 'cobranca', rotulo: 'Observação' },
    ]
  : [
      { chave: 'departamento', rotulo: 'Centro de custo' },
      { chave: 'plataforma', rotulo: 'Plataforma' },
      { chave: 'conta', rotulo: 'Conta' },
      { chave: 'tarefa', rotulo: 'Tarefa' },
      { chave: 'frequencia', rotulo: 'Frequência' },
      { chave: 'cobranca', rotulo: 'Observação' },
    ]
const CHAVE_COLUNAS_ORDEM = `${PREFIXO_GUARDADO}.colunasOrdem`
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(COLUNAS, { chave: CHAVE_COLUNAS_ORDEM })
// As linhas do menu, marcadas ou não. M-721: a Plataforma também (com caixinha e Filtrar).
const COLUNAS_LAYOUT = computed(() => colunasOrdenadas.value.filter((c) =>
  c.chave !== 'departamento' || variosDeptos.value))
const CHAVE_COLUNAS_OCULTAS = `${PREFIXO_GUARDADO}.colunasOcultas`
// Guarda as DESMARCADAS: vazio = tudo à mostra (o começo).
const colunasOcultas = ref<string[]>([])

function mostra(chave: string): boolean {
  return !colunasOcultas.value.includes(chave)
}

// M-721: a Plataforma passou a valer (o Layout guardado antes continua igual).
function lerColunasOcultas(texto: string | null): string[] {
  const validas = new Set(COLUNAS.map((c) => c.chave))
  return (texto || '').split(',').map((s) => s.trim()).filter((s) => validas.has(s))
}

function marcarColunas(marcar: boolean) {
  colunasOcultas.value = marcar ? [] : COLUNAS_LAYOUT.value.map((c) => c.chave)
}

// Na tabela: com a linha nova aberta, todas aparecem (ela só salva com tudo
// preenchido); o Layout e o Excel seguem a escolha.
function naTela(chave: string): boolean {
  return novaAberta.value || mostra(chave)
}
// O cabeçalho e as linhas (a nova também) andam por esta lista; a caixinha de seleção (M-573)
// vem antes dela.
const colunasNaTela = computed(() => colunasOrdenadas.value.filter((c) =>
  COLUNAS_LAYOUT.value.includes(c) && naTela(c.chave)))

// A caixinha de seleção (M-573; antes, a lixeira no fim) e as que estão na tela (M-721: a
// Plataforma entre elas).
const totalColunas = computed(() => 1 + COLUNAS_LAYOUT.value.filter((c) => naTela(c.chave)).length)

// ------------------------------------------------ Filtrar do Layout (M-721)
// Cada linha do Layout ▾ tem o "Filtrar": abre embaixo dela "Buscar…", "Marcar todas · Limpar" e
// os valores que existem nas tarefas, com caixinha (uma caixa aberta por vez). Guarda os
// DESMARCADOS (tudo marcado = sem filtro; valor novo entra marcado) e não fica guardado: zera ao
// recarregar e ao trocar os centros, como os botões da barra. Centro de custo, Plataforma e Conta
// usam o MESMO estado do botão da barra (marcar num muda o outro). A tarefa sai quando TODOS os
// valores dela na coluna estão desmarcados (a que não tem nenhum fica), como nos botões; vale com
// a coluna escondida. Os valores: Tarefa = o título (o 1º item da tarefa, o nome em negrito);
// Frequência = o texto da célula; Observação = quem está na Cobrança e no Informativo
// ("Plataforma", "Equipes" ou o nome), e "—" só quando as duas estão vazias; Conta e Plataforma = cada
// um da linha.
type ValorDoFiltro = { valor: string; rotulo: string }
const VAZIO_DO_FILTRO = '—'
// Coluna -> os valores desmarcados (só as sem botão na barra).
const filtrosColunas = ref<Record<string, string[]>>({})
// A coluna com a caixa do Filtrar aberta (null = nenhuma) e a busca de dentro dela.
const filtroLayoutAberto = ref<string | null>(null)
const buscaDoFiltro = ref('')

function tituloDaTarefa(texto: string): string {
  return itensDaTarefa(texto)[0] ?? ''
}

function valoresDaColuna(chave: string, t: Tarefa): ValorDoFiltro[] {
  const um = (texto: string): ValorDoFiltro[] => [{ valor: texto || VAZIO_DO_FILTRO, rotulo: texto || VAZIO_DO_FILTRO }]
  if (chave === 'departamento') return centrosDaTarefa(t).map((c) => ({ valor: c, rotulo: nomeDoDepto(c) }))
  if (chave === 'plataforma') return t.plataformas.map((p) => ({ valor: p, rotulo: rotuloPlataforma(p) }))
  if (chave === 'conta') return t.contas.map((c) => ({ valor: chaveNome(c.nome), rotulo: (c.nome || '').trim() }))
  // M-722: cada marca e cada rede da linha (como a Conta e a Plataforma).
  if (chave === 'marcas') return (t.marcas ?? []).map((m) => ({ valor: m.id, rotulo: m.nome }))
  if (chave === 'redes') return (t.redes ?? []).map((r) => ({ valor: r, rotulo: rotuloRede(r) }))
  // M-728: cada centro da linha (sem centro, o "—", que também filtra); o Agente: com nomes, os que
  // existem; sem nome, todos os do tipo no cadastro (assim "Só clientes" esconde a tarefa só de fornecedores).
  if (chave === 'centro') {
    const centros = t.centros_custo ?? []
    return centros.length ? centros.map((c) => ({ valor: c.id, rotulo: c.nome })) : um('')
  }
  if (chave === 'agente') {
    const agentes = idsDosAgentes(t).length ? (t.agentes ?? []) : agentesDoTipo(t.agente_tipo ?? 'todos')
    return agentes.map((a) => ({ valor: a.id, rotulo: a.nome }))
  }
  if (chave === 'tarefa') return um(tituloDaTarefa(t.tarefa))
  if (chave === 'frequencia') return um(textoFrequencia(t.vezes_por_dia, t.dia_da_semana, ''))
  // M-722: a Observação da Marketing é só o Informativo ("Nenhum" = "—").
  if (chave === 'cobranca' && ehMkt) return um(textoInformativo(t.informativo_tipo, informativoUsuarioDa(t)))
  if (chave === 'cobranca') {
    // Revisão: o "—" de uma metade vazia não entra (quase toda tarefa tem o Informativo "Nenhum"; com
    // ele, desmarcar "Equipes" não tirava nada).
    const quem = [textoCobranca(t.cobranca_tipo, t.cobranca_usuario), textoInformativo(t.informativo_tipo, informativoUsuarioDa(t))]
      .filter((q) => q !== VAZIO_DO_FILTRO)
    return quem.length ? [...new Set(quem)].map((q) => ({ valor: q, rotulo: q })) : um('')
  }
  return []
}

// A–Z (números em ordem: "1x ao dia" antes de "2x ao dia"); o "—" no fim.
function compararValores(a: ValorDoFiltro, b: ValorDoFiltro): number {
  const va = a.valor === VAZIO_DO_FILTRO
  const vb = b.valor === VAZIO_DO_FILTRO
  if (va !== vb) return va ? 1 : -1
  return a.rotulo.localeCompare(b.rotulo, 'pt-BR', { sensitivity: 'base', numeric: true })
}

// As caixas de cada coluna: as da barra para Centro de custo, Plataforma e Conta; as outras, os
// valores das tarefas da tela (sem repetir).
const opcoesDoFiltro = computed<Record<string, ValorDoFiltro[]>>(() => {
  const out: Record<string, ValorDoFiltro[]> = {
    departamento: deptos.value.map((d) => ({ valor: d.chave, rotulo: d.nome })),
    plataforma: opcoesFiltroPlataforma.value.map((p) => ({ valor: p, rotulo: rotuloPlataforma(p) })),
    conta: opcoesFiltroContas.value,
  }
  // M-728 (Contas): os centros e os agentes do cadastro (não só os das tarefas); o "—" do centro no fim,
  // quando alguma tarefa não tem centro.
  if (ehContas) {
    const semNenhum = tarefasOrdenadas.value.some((t) => !(t.centros_custo ?? []).length)
    out.centro = [
      ...centrosDoCadastro.value.map((c) => ({ valor: c.id, rotulo: c.nome })),
      ...(semNenhum ? [{ valor: VAZIO_DO_FILTRO, rotulo: VAZIO_DO_FILTRO }] : []),
    ]
    out.agente = agentesDoCadastro.value.map((a) => ({ valor: a.id, rotulo: a.nome }))
  }
  for (const c of COLUNAS) {
    if (c.chave in out) continue
    const porValor = new Map<string, ValorDoFiltro>()
    for (const t of tarefasOrdenadas.value) {
      for (const v of valoresDaColuna(c.chave, t)) if (!porValor.has(v.valor)) porValor.set(v.valor, v)
    }
    out[c.chave] = [...porValor.values()].sort(compararValores)
  }
  return out
})

function desmarcadosDaColuna(chave: string): string[] {
  if (chave === 'departamento') return deptosDesmarcados.value
  if (chave === 'plataforma') return plataformasDesmarcadas.value
  if (chave === 'conta') return nomesDesmarcados.value
  return filtrosColunas.value[chave] ?? []
}

function filtrarColuna(chave: string, desmarcados: string[]) {
  if (chave === 'departamento') deptosDesmarcados.value = desmarcados
  else if (chave === 'plataforma') plataformasDesmarcadas.value = desmarcados
  else if (chave === 'conta') nomesDesmarcados.value = desmarcados
  else filtrosColunas.value = { ...filtrosColunas.value, [chave]: desmarcados }
}

function valorDoFiltroMarcado(chave: string, valor: string): boolean {
  return !desmarcadosDaColuna(chave).includes(valor)
}

function marcarValorDoFiltro(chave: string, valor: string, marcar: boolean) {
  const resto = desmarcadosDaColuna(chave).filter((v) => v !== valor)
  filtrarColuna(chave, marcar ? resto : [...resto, valor])
}

// "Marcar todas · Limpar" de dentro da caixa: os valores à vista (com busca, só os encontrados).
function marcarValoresDoFiltro(chave: string, marcar: boolean) {
  const visiveis = valoresNaCaixa(chave).map((o) => o.valor)
  const resto = desmarcadosDaColuna(chave).filter((v) => !visiveis.includes(v))
  filtrarColuna(chave, marcar ? resto : [...resto, ...visiveis])
}

// Ligado = algum valor que existe está desmarcado ("Filtro ligado" na linha do Layout).
function filtroColunaLigado(chave: string): boolean {
  const d = desmarcadosDaColuna(chave)
  return d.length > 0 && (opcoesDoFiltro.value[chave] ?? []).some((o) => d.includes(o.valor))
}

// Algum filtro ligado numa coluna do Layout: o botão fica cheio na cor do tema (como no Resumo).
const filtroLayoutLigado = computed(() => COLUNAS_LAYOUT.value.some((c) => filtroColunaLigado(c.chave)))

function semAcento(v: string): string {
  return (v || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('pt-BR').trim()
}

// Os valores da caixa aberta depois da busca dela (revisão: o "—" também sai, senão o "Limpar" de uma
// busca desmarcava junto as vazias).
function valoresNaCaixa(chave: string): ValorDoFiltro[] {
  const todos = opcoesDoFiltro.value[chave] ?? []
  const q = filtroLayoutAberto.value === chave ? semAcento(buscaDoFiltro.value) : ''
  return q ? todos.filter((o) => semAcento(o.rotulo).includes(q)) : todos
}

function alternarFiltroLayoutAberto(chave: string) {
  filtroLayoutAberto.value = filtroLayoutAberto.value === chave ? null : chave
  buscaDoFiltro.value = ''
}

// Fechar o Layout fecha também a caixa aberta.
function aoAbrirFecharLayout(aberto: boolean) {
  if (!aberto) {
    filtroLayoutAberto.value = null
    buscaDoFiltro.value = ''
  }
}

// M-722: os botões Marcas ▾ e Redes sociais ▾ da barra são os "Filtrar" das colunas (o mesmo estado):
// "Marcas (2)" com filtro parcial, como o Contas ▾. M-728: a lista é por área — na Contas, Centro de
// custo ▾ e Agente ▾ (o do Agente tem o menu dele: o Tipo de agente, a busca e os nomes); na Vendas,
// nenhum (os botões dela são os de sempre).
const FILTROS_DA_BARRA = ehMkt
  ? [
      { chave: 'marcas', rotulo: 'Marcas', marcarTodos: 'Marcar todas' },
      { chave: 'redes', rotulo: 'Redes sociais', marcarTodos: 'Marcar todas' },
    ]
  : ehContas
  ? [
      { chave: 'centro', rotulo: 'Centro de custo', marcarTodos: 'Marcar todos' },
      { chave: 'agente', rotulo: 'Agente', marcarTodos: 'Marcar todos' },
    ]
  : []

function rotuloFiltroDaBarra(chave: string, rotulo: string): string {
  const todos = opcoesDoFiltro.value[chave] ?? []
  const marcados = todos.filter((o) => valorDoFiltroMarcado(chave, o.valor)).length
  return marcados < todos.length ? `${rotulo} (${marcados})` : rotulo
}

// ----------------------------------------------------------------- textos
// M-722: as redes da Marketing (as do servidor; sem a leitura, as 6 de sempre) e o nome de cada uma.
const redesDoMenu = computed(() => (opcoes.value?.redes?.length ? opcoes.value.redes : REDES_PADRAO))

function rotuloRede(r: string): string {
  return redesDoMenu.value.find((o) => o.valor === r)?.rotulo ?? REDES_PADRAO.find((o) => o.valor === r)?.rotulo ?? r
}

// Na ordem das colunas (a do menu); a que não está no menu, no fim.
function ordenarRedes(lista: string[]): string[] {
  const ordem = redesDoMenu.value.map((o) => o.valor)
  const pos = (r: string) => (ordem.includes(r) ? ordem.indexOf(r) : ordem.length)
  return [...new Set(lista)].sort((a, b) => pos(a) - pos(b) || comparar(a, b))
}

// As marcas do menu (as ativas, A–Z) e as que a linha já tem (a desativada continua à mostra nela).
function marcasDoMenu(l: Linha): MarcaDaTarefa[] {
  const porId = new Map<string, MarcaDaTarefa>()
  for (const m of [...(opcoes.value?.marcas ?? []), ...l.marcas]) if (!porId.has(m.id)) porId.set(m.id, m)
  return [...porId.values()].sort((a, b) => comparar(a.nome, b.nome))
}

// A célula: os nomes com vírgula, A–Z; com todas as do menu (mais de uma), "Todas (N)", como a Conta.
function textoMarcas(marcas: MarcaDaTarefa[], vazio = '—'): string {
  if (!marcas.length) return vazio
  const menu = opcoes.value?.marcas ?? []
  if (menu.length > 1 && menu.every((m) => marcas.some((x) => x.id === m.id))) return `Todas (${menu.length})`
  return marcas.map((m) => m.nome).sort(comparar).join(', ')
}

function tituloMarcas(marcas: MarcaDaTarefa[]): string | undefined {
  return marcas.length ? marcas.map((m) => m.nome).sort(comparar).join(', ') : undefined
}

function textoRedes(redes: string[], vazio = '—'): string {
  if (!redes.length) return vazio
  const menu = redesDoMenu.value
  if (menu.length > 1 && menu.every((o) => redes.includes(o.valor))) return `Todas (${menu.length})`
  return ordenarRedes(redes).map(rotuloRede).join(', ')
}

function tituloRedes(redes: string[]): string | undefined {
  return redes.length ? ordenarRedes(redes).map(rotuloRede).join(', ') : undefined
}

// ------------------------------------------ Centro de custo e Agente (M-728, Contas)
// Os do cadastro, de /tarefas/opcoes?area=contas: os centros na ordem do cadastro de centros; os
// fornecedores e os clientes (Financeiro › Fornecedor/Cliente) A–Z.
const centrosDoCadastro = computed<CentroDaTarefa[]>(() => opcoes.value?.centros_custo ?? [])
const agentesDoCadastro = computed<AgenteDaTarefa[]>(() => opcoes.value?.agentes ?? [])

// O Tipo de agente: o texto do menu (o do pedido) e o da célula quando nenhum nome está marcado.
const TIPOS_DE_AGENTE: { valor: AgenteTipo; rotulo: string; celula: string }[] = [
  { valor: 'todos', rotulo: 'Todos (fornecedores e clientes)', celula: 'Todos' },
  { valor: 'fornecedor', rotulo: 'Só fornecedores', celula: 'Fornecedores' },
  { valor: 'cliente', rotulo: 'Só clientes', celula: 'Clientes' },
]
// O agente marcado que sumiu do cadastro (o cadastro não deixa excluir, mas a tela não inventa "Todos").
const AGENTE_EXCLUIDO = '(agente excluído)'
// Com "Todos", o menu separa os nomes (o mesmo nome pode ser fornecedor e cliente): o título como o
// do menu Contas da M-502.
const GRUPOS_DE_AGENTES: { papel: string; titulo: string }[] = [
  { papel: 'fornecedor', titulo: 'Fornecedores' },
  { papel: 'cliente', titulo: 'Clientes' },
]

function agentesDoTipo(tipo: AgenteTipo): AgenteDaTarefa[] {
  return tipo === 'todos' ? agentesDoCadastro.value : agentesDoCadastro.value.filter((a) => a.papel === tipo)
}

// Os ids gravados (servidor sem a chave: os que vieram com o nome).
function idsDosAgentes(t: Tarefa): string[] {
  return t.agente_ids ?? (t.agentes ?? []).map((a) => a.id)
}

// "Celular, Mala": os nomes na ordem do cadastro; sem centro, o vazio ("—").
function textoCentrosCusto(centros: CentroDaTarefa[], vazio = '—'): string {
  return centros.length ? centros.map((c) => c.nome).join(', ') : vazio
}

// A célula Agente: sem nome gravado, "Todos", "Fornecedores" ou "Clientes"; com nomes, os que existem A–Z
// e um "(agente excluído)" para cada um que sumiu — nunca o rótulo do tipo quando há nome gravado. Sem
// tipo (fora da Contas), o vazio.
function textoAgente(tipo: AgenteTipo | null, ids: string[], agentes: AgenteDaTarefa[], vazio = '—'): string {
  if (!tipo) return vazio
  if (!ids.length) return TIPOS_DE_AGENTE.find((o) => o.valor === tipo)?.celula ?? vazio
  const achados = ids.map((id) => agentes.find((a) => a.id === id))
  const nomes = achados.filter((a): a is AgenteDaTarefa => !!a).map((a) => a.nome).sort(comparar)
  return [...nomes, ...achados.filter((a) => !a).map(() => AGENTE_EXCLUIDO)].join(', ')
}

function textoAgenteDaTarefa(t: Tarefa): string {
  return textoAgente(t.agente_tipo ?? 'todos', idsDosAgentes(t), t.agentes ?? [])
}

// O menu do Agente é o mesmo na célula (l = a linha) e no Agente ▾ da barra (l = null): o Tipo de
// agente (uma escolha), "Buscar agente…", "Marcar todos · Limpar" e os nomes do tipo. A busca é uma só
// (um menu aberto por vez) e zera ao abrir ou fechar.
const buscaAgente = ref('')
// O tipo escolhido no Agente ▾ da barra. O filtro mesmo são os desmarcados do "Filtrar" da coluna Agente
// (o mesmo estado): "Só fornecedores" desmarca todos os clientes. Se algum do outro tipo voltar a ficar
// marcado (pelo Layout, ou a tarefa nova), o menu volta a "Todos".
const tipoEscolhidoNoFiltro = ref<AgenteTipo>('todos')
const tipoDoFiltroAgente = computed<AgenteTipo>(() => {
  const tipo = tipoEscolhidoNoFiltro.value
  if (tipo === 'todos') return 'todos'
  const d = desmarcadosDaColuna('agente')
  return agentesDoCadastro.value.every((a) => a.papel === tipo || d.includes(a.id)) ? tipo : 'todos'
})

function tipoNoMenuAgente(l: Linha | null): AgenteTipo {
  return l ? (l.agenteTipo ?? 'todos') : tipoDoFiltroAgente.value
}

function agenteMarcadoNoMenu(l: Linha | null, id: string): boolean {
  return l ? l.agentes.some((a) => a.id === id) : valorDoFiltroMarcado('agente', id)
}

// Os nomes à vista (do tipo e da busca): com "Todos", em dois grupos com título (o grupo vazio sai);
// com um tipo só, um grupo sem título.
function gruposDoMenuAgente(l: Linha | null): { papel: string; titulo: string; agentes: AgenteDaTarefa[] }[] {
  const tipo = tipoNoMenuAgente(l)
  const q = semAcento(buscaAgente.value)
  const achados = agentesDoTipo(tipo).filter((a) => !q || semAcento(a.nome).includes(q))
  if (tipo !== 'todos') return [{ papel: tipo, titulo: '', agentes: achados }]
  return GRUPOS_DE_AGENTES
    .map((g) => ({ ...g, agentes: achados.filter((a) => a.papel === g.papel) }))
    .filter((g) => g.agentes.length)
}

function agentesNoMenuAgente(l: Linha | null): AgenteDaTarefa[] {
  return gruposDoMenuAgente(l).flatMap((g) => g.agentes)
}

// Sem nome à vista: "Nenhum agente encontrado." (com busca) ou "Nenhum agente no cadastro.".
function semAgenteNoMenu(): string {
  return buscaAgente.value.trim() ? 'Nenhum agente encontrado.' : 'Nenhum agente no cadastro.'
}

// Na linha: troca o tipo (os nomes do outro papel saem). Na barra: "Todos" marca todos; "Só
// fornecedores" marca todos os fornecedores e desmarca os clientes (e vice-versa). O marcado não desmarca.
function escolherTipoNoMenuAgente(l: Linha | null, tipo: AgenteTipo, ev?: Event) {
  manterMarcada(ev)
  if (tipoNoMenuAgente(l) === tipo) return
  if (!l) {
    tipoEscolhidoNoFiltro.value = tipo
    filtrarColuna('agente', tipo === 'todos' ? [] : agentesDoCadastro.value.filter((a) => a.papel !== tipo).map((a) => a.id))
    return
  }
  mudarAgente(l, tipo, l.agentes.map((a) => a.id))
}

function alternarNoMenuAgente(l: Linha | null, id: string) {
  if (!l) {
    marcarValorDoFiltro('agente', id, !valorDoFiltroMarcado('agente', id))
    return
  }
  mudarAgente(l, tipoNoMenuAgente(l), alternarNaLista(l.agentes.map((a) => a.id), id))
}

// "Marcar todos · Limpar": os nomes à vista (com busca, só os achados). Na linha, "Limpar" sem busca deixa
// nenhum nome marcado = todos do tipo.
function marcarNoMenuAgente(l: Linha | null, marcar: boolean) {
  const visiveis = agentesNoMenuAgente(l).map((a) => a.id)
  if (!l) {
    const resto = desmarcadosDaColuna('agente').filter((v) => !visiveis.includes(v))
    filtrarColuna('agente', marcar ? resto : [...resto, ...visiveis])
    return
  }
  const fora = l.agentes.map((a) => a.id).filter((id) => !visiveis.includes(id))
  mudarAgente(l, tipoNoMenuAgente(l), marcar ? [...fora, ...visiveis] : fora)
}

// `centros`: os da linha — o "Todas (N)" conta as plataformas DELES, cada uma uma vez (M-502).
function textoPlataformas(lista: string[], vazio = '—', centros?: string[]): string {
  if (!lista.length) return vazio
  const todas = opcoesDe(centros)?.plataformas ?? []
  if (todas.length > 1 && todas.every((o) => lista.includes(o.valor))) return `Todas (${todas.length})`
  return lista.map(rotuloPlataforma).sort(comparar).join(', ')
}

function tituloPlataformas(lista: string[]): string | undefined {
  return lista.length ? lista.map(rotuloPlataforma).sort(comparar).join(', ') : undefined
}

// M-828 (13/12/2026, pedido do dono): no lugar dos nomes em pedaços (pedacosPlataformas, M-347), na
// célula, só o SÍMBOLO de cada plataforma (PlataformaSimbolo: a
// imagem do Cadastros › Contas ou o desenho padrão); o nome aparece ao passar o mouse (title) e fica
// para o leitor de tela (sr-only). Com "Todas (N)", os símbolos de TODAS as N (as do centro da linha,
// as mesmas do "Todas") e as da linha que estiverem fora delas; A–Z pelo nome, como o texto. O Excel,
// a busca e os filtros continuam pelo nome (textoPlataformas, rotuloPlataforma).
function plataformasDaCelula(lista: string[], centros?: string[]): { valor: string; rotulo: string }[] {
  if (!lista.length) return []
  const todas = textoPlataformas(lista, '', centros).startsWith('Todas (')
    ? (opcoesDe(centros)?.plataformas ?? []).map((o) => o.valor)
    : []
  return ordenarPlataformas([...todas, ...lista]).map((valor) => ({ valor, rotulo: rotuloPlataforma(valor) }))
}

// ------------------------------------------------- texto da tarefa (M-347)
// Só para mostrar e para abrir a caixa: o texto gravado não muda. A mesma regra de
// separar da mensagem do Threema (itens_da_tarefa, precos_tarefas_disparo.py, M-346).
// Quebra de linha: \r\n, \r ou \n.
const QUEBRA_TAREFA = /\r\n|\r|\n/
// Um número de item no meio de uma linha só: "1." (sem zero na frente), no início ou
// depois de espaço, e o ponto não seguido de dígito ("2.5%", "1.000" e "03.12" ficam).
const NUMERO_DO_ITEM = /(^|\s)([1-9][0-9]*)\.(?![0-9])/g
// A linha numerada: começa com número e ponto (sem dígito depois do ponto) e os espaços depois.
const COMECA_COM_NUMERO = /^([0-9]+)\.(?![0-9])\s*/

type ParteDaTarefa = { tipo: 'nome' | 'item' | 'texto'; numero: string; texto: string }

// Uma linha só: quebra antes de cada número de item que é o esperado (1, depois 2, 3…).
// Os fora de ordem ficam no texto: "x 2.a 1.b 3.c" → ["x 2.a", "1.b 3.c"].
function separarNumeros(linha: string): string[] {
  const cortes: number[] = []
  let esperado = 1
  for (const m of linha.matchAll(NUMERO_DO_ITEM)) {
    if (Number(m[2]) === esperado) {
      cortes.push((m.index ?? 0) + m[1].length)
      esperado += 1
    }
  }
  const limites = [0, ...cortes, linha.length]
  const pedacos: string[] = []
  for (let i = 0; i < limites.length - 1; i++) {
    const p = linha.slice(limites[i], limites[i + 1]).trim()
    if (p) pedacos.push(p)
  }
  return pedacos
}

// A linha numerada sai com um espaço só depois do ponto: "1.ativar" → "1. ativar".
function espacoDepoisDoNumero(linha: string): string {
  const m = COMECA_COM_NUMERO.exec(linha)
  if (!m) return linha
  const resto = linha.slice(m[0].length)
  return resto ? `${m[1]}. ${resto}` : `${m[1]}.`
}

// O texto em linhas: sem os espaços das pontas e sem as linhas vazias; com uma linha
// só, separada nos números ("1.", "2."…). Texto vazio: nenhuma linha.
function itensDaTarefa(texto: string): string[] {
  let linhas = (texto || '').split(QUEBRA_TAREFA).map((x) => x.trim()).filter((x) => x)
  if (linhas.length === 1) linhas = separarNumeros(linhas[0])
  return linhas.map(espacoDepoisDoNumero)
}

// Na célula: as linhas numeradas viram item ("1." e o texto recuado). Havendo alguma,
// a 1ª linha sem número é o nome (negrito); as outras sem número, texto normal. Sem
// nenhuma numerada: tudo texto normal, sem negrito.
function partesDaTarefa(texto: string): ParteDaTarefa[] {
  const itens = itensDaTarefa(texto)
  const numeros = itens.map((x) => COMECA_COM_NUMERO.exec(x))
  const algumaNumerada = numeros.some((m) => !!m)
  return itens.map((x, i): ParteDaTarefa => {
    const m = numeros[i]
    if (m) return { tipo: 'item', numero: m[1], texto: x.slice(m[0].length) }
    if (algumaNumerada && i === 0) return { tipo: 'nome', numero: '', texto: x }
    return { tipo: 'texto', numero: '', texto: x }
  })
}

// O que a caixa de editar abre: com quebras, o texto como gravado; numa linha só, já
// separado ("1. ativar…" em linhas).
function textoParaEditar(texto: string): string {
  return QUEBRA_TAREFA.test(texto || '') ? texto : itensDaTarefa(texto).join('\n')
}

// A caixa de várias linhas cresce com o texto (altura do conteúdo + a borda).
function ajustarAltura(el: HTMLTextAreaElement | null | undefined) {
  if (!el?.style) return
  el.style.height = 'auto'
  el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`
}

function crescer(ev: Event) {
  ajustarAltura(ev.target as HTMLTextAreaElement | null)
}

// As contas que o menu Conta oferece: só as das plataformas escolhidas, A–Z
// (com várias plataformas, "Amazon · atlas").
// `centros`: os da linha — só as contas DELES, somadas (M-502).
type ContaNoMenu = { conta: ContaDaTarefa; rotulo: string }
function contasDisponiveis(plataformas: string[], centros?: string[]): ContaNoMenu[] {
  const varias = plataformas.length > 1
  return (opcoesDe(centros)?.contas ?? [])
    .filter((c) => plataformas.includes(c.plataforma))
    .map((c) => ({ conta: c, rotulo: varias ? `${rotuloPlataforma(c.plataforma)} · ${c.nome}` : c.nome }))
    .sort((a, b) => comparar(a.rotulo, b.rotulo))
}

// M-502: o menu Contas separado por centro (linha com mais de um): o nome do centro como
// título e, embaixo, as contas dele como antes. Centro sem conta nas plataformas
// escolhidas não aparece. Com um centro só, a lista de antes, sem título.
function gruposDeContas(l: Linha): { chave: string; titulo: string; contas: ContaNoMenu[] }[] {
  if (!variosDeptos.value || l.deptos.length <= 1) {
    return [{ chave: l.deptos[0] ?? '', titulo: '', contas: contasDisponiveis(l.plataformas, l.deptos) }]
  }
  return l.deptos
    .map((c) => ({ chave: c, titulo: nomeDoDepto(c), contas: contasDisponiveis(l.plataformas, [c]) }))
    .filter((g) => g.contas.length)
}

function textoContas(plataformas: string[], contas: ContaDaTarefa[], vazio = '—', centros?: string[]): string {
  if (!contas.length) return vazio
  const disponiveis = contasDisponiveis(plataformas, centros)
  if (disponiveis.length > 1 && disponiveis.every((d) => contas.some((c) => c.id === d.conta.id))) {
    return `Todas (${disponiveis.length})`
  }
  return contas.map((c) => c.nome).sort(comparar).join(', ')
}

// Os nomes ao passar o mouse (com várias plataformas, "Amazon · atlas").
function tituloContas(plataformas: string[], contas: ContaDaTarefa[]): string | undefined {
  if (!contas.length) return undefined
  const varias = plataformas.length > 1
  return contas
    .map((c) => (varias ? `${rotuloPlataforma(c.plataforma)} · ${c.nome}` : c.nome))
    .sort(comparar)
    .join(', ')
}

function notaContas(plataformas: string[]): string {
  return plataformas.length === 1
    ? `Só as contas da plataforma escolhida (${rotuloPlataforma(plataformas[0])}).`
    : 'Só as contas das plataformas escolhidas.'
}

// Rodapé do menu Cobrança: as equipes de verdade (as Equipes do bloco Contas dos usuários
// ativos com Threema, M-977), em A–Z pelo Nome de Cadastros › Venda › Equipe (M-933), com o
// número pelo valor (Equipe 2 antes de Equipe 10); sem nome no cadastro, "—", no fim.
const rodapeCobranca = computed(() => {
  const partes = (opcoes.value?.equipes ?? [])
    .slice()
    .sort((a, b) => Number(!a.nome) - Number(!b.nome)
      || (a.nome || '').localeCompare(b.nome || '', 'pt-BR', { numeric: true, sensitivity: 'base' })
      || a.equipe - b.equipe)
    .map((e) => `${e.nome || '—'}: ${e.nomes.join(', ')}`)
  return 'Pelo Threema vai uma cobrança dividida por equipe. "Equipes": cada equipe recebe a sua parte'
    + (partes.length ? ` (${partes.join('; ')})` : '')
    + '.'
})

// M-505: o texto cinza no alto do menu Observação.
const NOTA_OBSERVACAO = ehMkt
  // M-722: a Marketing só tem o Informativo (sem conta, não há equipe: Nenhum ou um usuário).
  ? 'Informativo: quem só recebe o aviso pelo Threema, sem cobrança.'
  : comoContas
  // M-728: a Contas não tem plataforma nem equipe (Nenhuma/Nenhum ou um usuário em cada bloco). M-801:
  // a Valuation e a Compras também.
  ? 'Cobrança: quem faz ou cobra a tarefa (pelo Threema cobra o usuário). '
    + 'Informativo: quem só recebe o aviso pelo Threema, sem cobrança.'
  : 'Cobrança: quem faz ou cobra a tarefa (a plataforma faz sozinha; pelo Threema cobra o usuário). '
    + 'Informativo: quem só recebe o aviso pelo Threema, sem cobrança.'

// M-505: os usuários dos dois blocos do menu (ativos com Threema), A–Z.
const usuariosAZ = computed(() => (opcoes.value?.usuarios ?? []).slice().sort((a, b) => comparar(a.nome, b.nome)))

// M-505: as duas linhas da célula Observação ("Cobrança: X" / "Informativo: Y"). Na tarefa
// nova sem cobrança, "— escolha —".
function linhasObservacao(l: Linha): { cobranca: string; informativo: string } {
  return {
    cobranca: textoCobranca(l.cobrancaTipo, l.cobrancaUsuario, vazioDa(l)),
    informativo: textoInformativo(l.informativoTipo, l.informativoUsuario),
  }
}

// Ao passar o mouse: as duas linhas inteiras (o nome comprido pode ser cortado com "…").
function tituloObservacao(l: Linha): string {
  const o = linhasObservacao(l)
  if (ehMkt) return `Informativo: ${o.informativo}`
  return `Cobrança: ${o.cobranca}\nInformativo: ${o.informativo}`
}

// --------------------------------------------------------- linha nova
const novaAberta = ref(false)
const salvandoNova = ref(false)
const nova = reactive({
  // Os centros da tarefa nova (chaves de `deptos`, A–Z; M-502: um ou mais); com um só na tela, é ele.
  deptos: [] as string[],
  plataformas: [] as string[],
  conta_ids: [] as string[],
  tarefa: '',
  vezes_por_dia: null as number | null,
  fim_de_semana: false,
  dia_da_semana: null as number | null,
  cobranca_tipo: null as CobrancaTipo | null,
  cobranca_usuario_id: null as string | null,
  // M-505: o Informativo começa em "Nenhum".
  informativo_tipo: 'nenhum' as InformativoTipo,
  informativo_usuario_id: null as string | null,
  // M-722 (Marketing): as marcas e as redes da tarefa nova.
  marca_ids: [] as string[],
  redes: [] as string[],
  // M-728 (Contas): os centros (opcionais) e o Agente; o tipo nasce "todos" (o padrão do servidor), sem nome.
  centro_custo_ids: [] as string[],
  agente_tipo: 'todos' as AgenteTipo,
  agente_ids: [] as string[],
})

// Salva só com tudo preenchido (M-502: pelo menos um centro, cada um com a raiz).
// M-505: a Cobrança continua obrigatória ("Nenhuma" vale); o Informativo já nasce "Nenhum"
// e, num usuário, precisa do usuário.
const novaCompleta = computed(() => (ehMkt
  // M-722: pelo menos uma marca e uma rede, a tarefa e a frequência; o Informativo como na Vendas.
  ? nova.marca_ids.length > 0
    && nova.redes.length > 0
    && nova.tarefa.trim() !== ''
    && nova.vezes_por_dia != null
    && (nova.informativo_tipo !== 'usuario' || !!nova.informativo_usuario_id)
  : comoContas
  // M-728: o centro é opcional e o Agente já nasce "Todos"; a tarefa, a frequência e a Cobrança ("Nenhuma"
  // vale) como na Vendas, e o usuário de cada bloco quando é um usuário. M-801: a Valuation e a Compras
  // também (sem centro e sem Agente).
  ? nova.tarefa.trim() !== ''
    && nova.vezes_por_dia != null
    && nova.cobranca_tipo != null
    && (nova.cobranca_tipo !== 'usuario' || !!nova.cobranca_usuario_id)
    && (nova.informativo_tipo !== 'usuario' || !!nova.informativo_usuario_id)
  : nova.deptos.length > 0
  && nova.deptos.every((c) => !!deptoPorChave(c)?.segmentId)
  && nova.plataformas.length > 0
  && nova.conta_ids.length > 0
  && nova.tarefa.trim() !== ''
  && nova.vezes_por_dia != null
  && nova.cobranca_tipo != null
  && (nova.cobranca_tipo !== 'usuario' || !!nova.cobranca_usuario_id)
  && (nova.informativo_tipo !== 'usuario' || !!nova.informativo_usuario_id)),
)

// O centro em que a tarefa nova nasce: o único da tela ou, com o filtro
// Centro de custo ▾ num só, esse; senão a pessoa escolhe na linha.
function deptosIniciaisDaNova(): string[] {
  const marcados = deptos.value.filter((d) => !deptosDesmarcados.value.includes(d.chave))
  return marcados.length === 1 ? [marcados[0].chave] : []
}

function abrirNova() {
  if (!podeEditar.value) return
  nova.deptos = deptosIniciaisDaNova()
  nova.plataformas = []
  nova.conta_ids = []
  nova.tarefa = ''
  nova.vezes_por_dia = null
  nova.fim_de_semana = false
  nova.dia_da_semana = null
  nova.cobranca_tipo = null
  nova.cobranca_usuario_id = null
  nova.informativo_tipo = 'nenhum'
  nova.informativo_usuario_id = null
  nova.marca_ids = []
  nova.redes = []
  nova.centro_custo_ids = []
  nova.agente_tipo = 'todos'
  nova.agente_ids = []
  novaAberta.value = true
  void nextTick(() => {
    const el = document.getElementById('nova-tarefa') as HTMLTextAreaElement | null
    el?.focus()
  })
}

function fecharNova() {
  novaAberta.value = false
  if (menu.value?.id === NOVA) menu.value = null
}

async function salvarNova() {
  if (!podeEditar.value || !novaCompleta.value || salvandoNova.value) return
  salvandoNova.value = true
  try {
    // M-502: os centros vão em segment_ids (a M-501), A–Z. M-728: a Contas não tem esse centro.
    const centros = semCentro ? [] : ordenarCentros(nova.deptos)
    // M-722: a Marketing manda as marcas e as redes no lugar dos centros, das plataformas, das
    // contas e da cobrança (o servidor grava a cobrança "nenhuma").
    const corpo: Record<string, unknown> = ehMkt
      ? {
          marca_ids: nova.marca_ids,
          redes: ordenarRedes(nova.redes),
          tarefa: nova.tarefa.trim(),
          vezes_por_dia: nova.vezes_por_dia,
          fim_de_semana: nova.fim_de_semana,
          informativo_tipo: nova.informativo_tipo,
        }
      : comoContas
      // M-728: a Contas manda os centros do cadastro (podem ser nenhum) e o Agente no lugar dos centros,
      // das plataformas e das contas; a Cobrança e o Informativo como na Vendas (o usuário vai embaixo).
      // M-801: a Valuation e a Compras, o mesmo sem os centros e o Agente.
      ? {
          ...(ehContas
            ? { centro_custo_ids: nova.centro_custo_ids, agente_tipo: nova.agente_tipo, agente_ids: nova.agente_ids }
            : {}),
          tarefa: nova.tarefa.trim(),
          vezes_por_dia: nova.vezes_por_dia,
          fim_de_semana: nova.fim_de_semana,
          cobranca_tipo: nova.cobranca_tipo,
          informativo_tipo: nova.informativo_tipo,
        }
      : {
          segment_ids: centros.map((c) => deptoPorChave(c)?.segmentId),
          plataformas: nova.plataformas,
          conta_ids: nova.conta_ids,
          tarefa: nova.tarefa.trim(),
          vezes_por_dia: nova.vezes_por_dia,
          fim_de_semana: nova.fim_de_semana,
          cobranca_tipo: nova.cobranca_tipo,
          // M-505: o Informativo sempre vai ("nenhum" quando ninguém); o usuário só no "usuario".
          informativo_tipo: nova.informativo_tipo,
        }
    if (!ehMkt && nova.cobranca_tipo === 'usuario') corpo.cobranca_usuario_id = nova.cobranca_usuario_id
    if (nova.informativo_tipo === 'usuario') corpo.informativo_usuario_id = nova.informativo_usuario_id
    // M-718: a tarefa nova é da área do Gerente (a Vendas não manda o campo, como antes).
    if (areaDaTela) corpo.area = areaDaTela
    // M-349: com a chave no servidor, o dia vai junto (null na diária); sem ela, não vai.
    if (temDiaDaSemana.value) corpo.dia_da_semana = ehSemanal(nova.dia_da_semana) ? nova.dia_da_semana : null
    const criada = await api<Tarefa>('/api/pricing/tarefas', { method: 'POST', body: corpo })
    if (!tarefas.value.some((t) => t.id === criada.id)) tarefas.value.push(criada)
    // Filtros que a esconderiam voltam a ficar marcados para ela aparecer (o Centro de
    // custo só quando todos os dela estão desmarcados).
    if (centros.length && centros.every((c) => deptosDesmarcados.value.includes(c))) {
      deptosDesmarcados.value = deptosDesmarcados.value.filter((d) => !centros.includes(d))
    }
    // M-573: só troca o filtro que muda de verdade (trocar limpa a seleção da peça).
    const plataformas = plataformasDesmarcadas.value.filter((p) => !criada.plataformas.includes(p))
    if (plataformas.length !== plataformasDesmarcadas.value.length) plataformasDesmarcadas.value = plataformas
    const nomes = new Set(criada.contas.map((c) => chaveNome(c.nome)))
    const contas = nomesDesmarcados.value.filter((n) => !nomes.has(n))
    if (contas.length !== nomesDesmarcados.value.length) nomesDesmarcados.value = contas
    // M-721 (revisão): o mesmo nos Filtrar do Layout (Tarefa, Frequência, Observação; M-722: e as
    // Marcas e as Redes sociais da Marketing).
    const colunas = { ...filtrosColunas.value }
    let mudou = false
    for (const [chave, d] of Object.entries(colunas)) {
      const dela = valoresDaColuna(chave, criada).map((v) => v.valor)
      if (!dela.length || !dela.every((v) => d.includes(v))) continue
      colunas[chave] = d.filter((v) => !dela.includes(v))
      mudou = true
    }
    if (mudou) filtrosColunas.value = colunas
    fecharNova()
    emit('mudou')
  } catch (e: any) {
    erro.value = textoErro(e, 'create_failed')
  } finally {
    salvandoNova.value = false
  }
}

// As linhas da tela: a nova no alto (enquanto aberta) e as tarefas A–Z.
const linhas = computed<Linha[]>(() => {
  const out: Linha[] = []
  if (novaAberta.value) {
    out.push({
      id: NOVA,
      nova: true,
      deptos: nova.deptos,
      plataformas: nova.plataformas,
      contas: nova.conta_ids.map(contaPorId).filter((c): c is ContaDaTarefa => !!c),
      tarefa: nova.tarefa,
      vezes: nova.vezes_por_dia,
      fimDeSemana: nova.fim_de_semana,
      dia: temDiaDaSemana.value ? nova.dia_da_semana : null,
      cobrancaTipo: nova.cobranca_tipo,
      cobrancaUsuario: opcoes.value?.usuarios.find((u) => u.id === nova.cobranca_usuario_id) ?? null,
      informativoTipo: nova.informativo_tipo,
      informativoUsuario: opcoes.value?.usuarios.find((u) => u.id === nova.informativo_usuario_id) ?? null,
      marcas: nova.marca_ids
        .map((id) => opcoes.value?.marcas?.find((m) => m.id === id))
        .filter((m): m is MarcaDaTarefa => !!m),
      redes: nova.redes,
      centros: nova.centro_custo_ids
        .map((id) => centrosDoCadastro.value.find((c) => c.id === id))
        .filter((c): c is CentroDaTarefa => !!c),
      agenteTipo: ehContas ? nova.agente_tipo : null,
      agenteIds: nova.agente_ids,
      agentes: nova.agente_ids
        .map((id) => agentesDoCadastro.value.find((a) => a.id === id))
        .filter((a): a is AgenteDaTarefa => !!a),
    })
  }
  for (const t of tarefasVisiveis.value) {
    out.push({
      id: t.id,
      nova: false,
      deptos: centrosDaTarefa(t),
      plataformas: t.plataformas,
      contas: t.contas,
      tarefa: t.tarefa,
      vezes: t.vezes_por_dia,
      fimDeSemana: t.fim_de_semana,
      dia: t.dia_da_semana ?? null,
      cobrancaTipo: t.cobranca_tipo,
      cobrancaUsuario: t.cobranca_usuario,
      informativoTipo: t.informativo_tipo ?? 'nenhum',
      informativoUsuario: informativoUsuarioDa(t),
      marcas: t.marcas ?? [],
      redes: t.redes ?? [],
      centros: t.centros_custo ?? [],
      agenteTipo: ehContas ? (t.agente_tipo ?? 'todos') : null,
      agenteIds: idsDosAgentes(t),
      agentes: t.agentes ?? [],
    })
  }
  return out
})

// O usuário do Informativo de uma tarefa gravada: o que vem com o nome ou, só com o id, o da
// lista do menu. Tipo "usuario" sem id (pessoa apagada) = nenhum.
function informativoUsuarioDa(t: Tarefa): Usuario | null {
  if (t.informativo_tipo !== 'usuario') return null
  if (t.informativo_usuario) return t.informativo_usuario
  const id = t.informativo_usuario_id
  return id ? (opcoes.value?.usuarios.find((u) => u.id === id) ?? null) : null
}

// A célula vazia: "—" na tarefa gravada; "— escolha —" na nova.
function vazioDa(l: Linha): string {
  return l.nova ? '— escolha —' : '—'
}

// --------------------------------------------------- gravar (verde da Contas)
const verdes = ref<Set<string>>(new Set())

function flash(id: string, campo: Campo) {
  const k = `${id}::${campo}`
  verdes.value.add(k)
  setTimeout(() => verdes.value.delete(k), 1200)
}

function estaVerde(id: string, campo: Campo): boolean {
  return verdes.value.has(`${id}::${campo}`)
}

// Um PATCH por vez em cada tarefa (na ordem dos cliques); a resposta só entra
// se for a do último clique. Deu erro: relê a lista (o valor antigo volta) e
// mostra a recusa do servidor.
const filas = new Map<string, Promise<void>>()
const ultimos = new Map<string, number>()

// M-502: a resposta traz os centros (segment_ids); a linha passa a ser a do servidor.
function substituir(t: Tarefa) {
  const i = tarefas.value.findIndex((x) => x.id === t.id)
  if (i >= 0) tarefas.value[i] = t
}

function gravar(id: string, campo: Campo, corpo: Record<string, unknown>): Promise<void> {
  const seq = (ultimos.get(id) ?? 0) + 1
  ultimos.set(id, seq)
  const atual = (filas.get(id) ?? Promise.resolve()).then(async () => {
    try {
      const r = await api<Tarefa>(`/api/pricing/tarefas/${id}`, { method: 'PATCH', body: corpo })
      if (ultimos.get(id) === seq) {
        substituir(r)
        flash(id, campo)
      }
    } catch (e: any) {
      const texto = textoErro(e, 'save_failed')
      await carregar()
      erro.value = texto
    }
  })
  filas.set(id, atual)
  return atual
}

// ------------------------------------------------------ menus da célula
const menu = ref<{ id: string; campo: Campo } | null>(null)

function menuAberto(id: string, campo: Campo): boolean {
  return menu.value?.id === id && menu.value?.campo === campo
}

function alternarMenu(id: string, campo: Campo, aberto: boolean) {
  if (aberto) {
    if (!podeEditar.value) return
    if (editandoTarefa.value) gravarTarefa()
    menu.value = { id, campo }
  } else if (menuAberto(id, campo)) {
    menu.value = null
  }
}

// M-502: os centros da linha (pelo menos um para gravar). Desmarcar um centro tira,
// antes de gravar, as plataformas que só existiam nele e as contas dele (o servidor tira
// as contas na mesma gravação, M-501). Na gravada o último não sai: a caixa fica marcada
// e aparece a frase do servidor.
const FRASE_SEM_CENTRO = 'Escolha pelo menos um centro de custo.'

// A célula mostra "Todas (N)" (e não os nomes)?
function mostraTodas(texto: string): boolean {
  return texto.startsWith('Todas (')
}

// M-502 (revisão, 05/12/2026): marcar outro centro numa linha cuja célula mostrava "Todas (N)"
// deixa "Todas": na Plataforma entram as plataformas do centro novo; na Contas, as contas dele
// nas plataformas da linha. Ex. do pedido (teste a): "ads" no Eletro com Contas "Todas (30)" +
// Celular = "Todas (60)" na hora, sem abrir o menu Contas. Escolha parcial ("atlas, kia") fica
// como está: as contas do centro novo a pessoa marca no menu, no grupo dele.
function mudarCentros(l: Linha, lista: string[], ev?: Event) {
  const escolhidos = ordenarCentros(lista)
  const saem = l.deptos.filter((c) => !escolhidos.includes(c))
  // Com os centros de antes: a célula mostrava "Todas (N)"?
  const eramTodasPlataformas = mostraTodas(textoPlataformas(l.plataformas, '', l.deptos))
  const eramTodasContas = mostraTodas(textoContas(l.plataformas, l.contas, '', l.deptos))
  const ficam = new Set((opcoesDe(escolhidos)?.plataformas ?? []).map((o) => o.valor))
  const soDosQueSaem = new Set((opcoesDe(saem)?.plataformas ?? []).map((o) => o.valor).filter((p) => !ficam.has(p)))
  let plataformas = l.plataformas.filter((p) => !soDosQueSaem.has(p))
  if (eramTodasPlataformas) plataformas = ordenarPlataformas([...plataformas, ...ficam])
  const contaFica = (c: ContaDaTarefa) => plataformas.includes(c.plataforma) && !saem.includes(centroDaConta(c) ?? '')
  const contas = l.contas.filter(contaFica)
  const entram = eramTodasContas
    ? contasDisponiveis(plataformas, escolhidos).map((d) => d.conta).filter((c) => !contas.some((x) => x.id === c.id))
    : []
  contas.push(...entram)
  if (l.nova) {
    nova.deptos = escolhidos
    nova.plataformas = plataformas
    nova.conta_ids = contas.map((c) => c.id)
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  if (!escolhidos.length) {
    manterMarcada(ev)
    erro.value = FRASE_SEM_CENTRO
    return
  }
  const ids = escolhidos.map((c) => deptoPorChave(c)?.segmentId ?? '')
  // Sem a raiz de algum (quem não lê /api/segments) ou sem mudança, não grava.
  if (ids.some((id) => !id) || escolhidos.join('|') === l.deptos.join('|')) return
  if (erro.value === FRASE_SEM_CENTRO) erro.value = ''
  t.segment_ids = ids
  t.segment_id = ids[0]
  const corpo: Record<string, unknown> = { segment_ids: ids }
  if (plataformas.length !== t.plataformas.length || plataformas.some((p) => !t.plataformas.includes(p))) {
    t.plataformas = plataformas
    corpo.plataformas = plataformas
  }
  // Conta que entrou vai na mesma gravação (o servidor confere que é dos centros e das
  // plataformas); só saindo, o servidor tira sozinho (M-501) e as contas não vão.
  if (entram.length) corpo.conta_ids = contas.map((c) => c.id)
  t.contas = contas
  void gravar(t.id, 'departamento', corpo)
}

function alternarCentro(l: Linha, chave: string, ev?: Event) {
  mudarCentros(l, alternarNaLista(l.deptos, chave), ev)
}

function marcarCentros(l: Linha, marcar: boolean) {
  mudarCentros(l, marcar ? centrosAZ.value.map((d) => d.chave) : [])
}

// Plataforma: as que têm conta nos centros da linha (e as que a linha já tem), A–Z.
function opcoesPlataformaDa(l: Linha): { valor: string; rotulo: string }[] {
  const valores = ordenarPlataformas([...(opcoesDe(l.deptos)?.plataformas ?? []).map((o) => o.valor), ...l.plataformas])
  return valores.map((valor) => ({ valor, rotulo: rotuloPlataforma(valor) }))
}

function mudarPlataformas(l: Linha, lista: string[]) {
  const escolhidas = ordenarPlataformas(lista)
  if (l.nova) {
    nova.plataformas = escolhidas
    // Tirar uma plataforma tira as contas dela.
    nova.conta_ids = nova.conta_ids.filter((id) => {
      const c = contaPorId(id)
      return !!c && escolhidas.includes(c.plataforma)
    })
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  t.plataformas = escolhidas
  t.contas = t.contas.filter((c) => escolhidas.includes(c.plataforma))
  void gravar(t.id, 'plataformas', { plataformas: escolhidas })
}

function alternarPlataforma(l: Linha, p: string) {
  mudarPlataformas(l, alternarNaLista(l.plataformas, p))
}

function marcarPlataformas(l: Linha, marcar: boolean) {
  mudarPlataformas(l, marcar ? opcoesPlataformaDa(l).map((o) => o.valor) : [])
}

function mudarContas(l: Linha, ids: string[]) {
  if (l.nova) {
    nova.conta_ids = ids
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  t.contas = ids
    .map((id) => contaPorId(id) ?? t.contas.find((c) => c.id === id))
    .filter((c): c is ContaDaTarefa => !!c)
  void gravar(t.id, 'contas', { conta_ids: ids })
}

function alternarConta(l: Linha, id: string) {
  mudarContas(l, alternarNaLista(l.contas.map((c) => c.id), id))
}

function marcarContas(l: Linha, marcar: boolean) {
  mudarContas(l, marcar ? contasDisponiveis(l.plataformas, l.deptos).map((d) => d.conta.id) : [])
}

// M-722 (Marketing): as Marcas e as Redes sociais da linha, várias de cada (como a Plataforma). Na
// gravada vai só a lista mexida; vazia, o servidor recusa ("Escolha pelo menos uma marca.") e a lista
// volta.
function mudarMarcas(l: Linha, ids: string[]) {
  if (l.nova) {
    nova.marca_ids = ids
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  const conhecidas = marcasDoMenu(l)
  t.marcas = ids
    .map((id) => conhecidas.find((m) => m.id === id))
    .filter((m): m is MarcaDaTarefa => !!m)
    .sort((a, b) => comparar(a.nome, b.nome))
  void gravar(t.id, 'marcas', { marca_ids: ids })
}

function alternarMarca(l: Linha, id: string) {
  mudarMarcas(l, alternarNaLista(l.marcas.map((m) => m.id), id))
}

function marcarMarcas(l: Linha, marcar: boolean) {
  mudarMarcas(l, marcar ? (opcoes.value?.marcas ?? []).map((m) => m.id) : [])
}

function mudarRedes(l: Linha, lista: string[]) {
  const escolhidas = ordenarRedes(lista)
  if (l.nova) {
    nova.redes = escolhidas
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  t.redes = escolhidas
  void gravar(t.id, 'redes', { redes: escolhidas })
}

function alternarRede(l: Linha, r: string) {
  mudarRedes(l, alternarNaLista(l.redes, r))
}

function marcarRedes(l: Linha, marcar: boolean) {
  mudarRedes(l, marcar ? redesDoMenu.value.map((o) => o.valor) : [])
}

// M-728 (Contas): o Centro de custo da linha — os do cadastro (na ordem dele) e os que a linha já tem
// fora dele; vários ou nenhum ("—"). Na gravada vai só centro_custo_ids, na ordem do menu; sem mudança,
// não grava.
function centrosDoMenu(l: Linha): CentroDaTarefa[] {
  return [...centrosDoCadastro.value, ...l.centros.filter((c) => !centrosDoCadastro.value.some((x) => x.id === c.id))]
}

function mudarCentrosCusto(l: Linha, ids: string[]) {
  const escolhidos = centrosDoMenu(l).filter((c) => ids.includes(c.id))
  const novos = escolhidos.map((c) => c.id)
  if (l.nova) {
    nova.centro_custo_ids = novos
    return
  }
  const t = tarefaPorId(l.id)
  if (!t || novos.join('|') === l.centros.map((c) => c.id).join('|')) return
  t.centro_custo_ids = novos
  t.centros_custo = escolhidos
  void gravar(t.id, 'centro', { centro_custo_ids: novos })
}

function alternarCentroCusto(l: Linha, id: string) {
  mudarCentrosCusto(l, alternarNaLista(l.centros.map((c) => c.id), id))
}

function marcarCentrosCusto(l: Linha, marcar: boolean) {
  mudarCentrosCusto(l, marcar ? centrosDoMenu(l).map((c) => c.id) : [])
}

// M-728 (Contas): o Agente da linha — o tipo e os nomes que cabem nele (trocar o tipo tira os do outro
// papel; o que sumiu do cadastro não vai). Na gravada o PATCH leva os dois; sem mudança, não grava.
function mudarAgente(l: Linha, tipo: AgenteTipo, ids: string[]) {
  const achar = (id: string) => agentesDoCadastro.value.find((a) => a.id === id) ?? l.agentes.find((a) => a.id === id)
  const cabem = [...new Set(ids)]
    .map(achar)
    .filter((a): a is AgenteDaTarefa => !!a && (tipo === 'todos' || a.papel === tipo))
  const novos = cabem.map((a) => a.id)
  if (l.nova) {
    nova.agente_tipo = tipo
    nova.agente_ids = novos
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  const antes = idsDosAgentes(t)
  if ((t.agente_tipo ?? 'todos') === tipo && antes.length === novos.length && antes.every((id) => novos.includes(id))) return
  t.agente_tipo = tipo
  t.agente_ids = novos
  t.agentes = cabem.slice().sort((a, b) => comparar(a.nome, b.nome))
  void gravar(t.id, 'agente', { agente_tipo: tipo, agente_ids: novos })
}

// Frequência e Cobrança são de uma escolha: a caixa marcada não desmarca
// sozinha (clicar nela de novo deixa como está), como o Data do Resumo.
function manterMarcada(ev?: Event) {
  if (ev?.target) (ev.target as HTMLInputElement).checked = true
}

// M-349: as vezes do menu desta linha. A tarefa gravada com 12 ou 24 (que saíram do
// menu) mostra a dela, marcada, depois de "8x ao dia"; trocada por outra, some.
function vezesDoMenu(l: Linha): number[] {
  if (l.nova || l.vezes == null || ehSemanal(l.dia) || VEZES_POR_DIA.includes(l.vezes)) return VEZES_POR_DIA
  return [...VEZES_POR_DIA, l.vezes].sort((a, b) => a - b)
}

// Na semanal, "1x ao dia" não fica marcada (embora vezes_por_dia seja 1).
function vezesMarcada(l: Linha, vezes: number): boolean {
  return !ehSemanal(l.dia) && l.vezes === vezes
}

// Rodapé do menu: na semanal, o dia escolhido ("Horário: segunda-feira, 09:00.");
// na diária, os horários, como antes.
function rodapeFrequencia(l: Linha): string {
  if (ehSemanal(l.dia)) return `Horário: ${DIAS_DA_SEMANA[l.dia].toLocaleLowerCase('pt-BR')}, 09:00.`
  return l.vezes ? textoHorarios(l.vezes) : ''
}

const notaFrequencia = computed(() => (temDiaDaSemana.value
  ? 'Escolha 1x por semana ou quantas vezes por dia. Os horários do dia se dividem por igual nas 24 horas, a partir das 09:00.'
  : 'Sempre diária: escolha quantas vezes por dia. Os horários se dividem por igual nas 24 horas, a partir das 09:00.'))

// Diária. Com a chave do servidor, vai junto dia_da_semana: null (sai da semanal,
// também para "1x ao dia", que tem as mesmas vezes mas grava); sem ela, só as vezes.
function escolherVezes(l: Linha, vezes: number, ev?: Event) {
  manterMarcada(ev)
  if (l.nova) {
    nova.vezes_por_dia = vezes
    nova.dia_da_semana = null
    return
  }
  const t = tarefaPorId(l.id)
  if (!t || (!ehSemanal(t.dia_da_semana) && t.vezes_por_dia === vezes)) return
  t.vezes_por_dia = vezes
  const corpo: Record<string, unknown> = { vezes_por_dia: vezes }
  if (temDiaDaSemana.value) {
    t.dia_da_semana = null
    corpo.dia_da_semana = null
  }
  void gravar(t.id, 'frequencia', corpo)
}

// M-349: "1x por semana" (só com a chave do servidor). Marcar começa na segunda (0);
// já marcada, clicar de novo não grava nem troca o dia.
function escolherSemanal(l: Linha, ev?: Event) {
  manterMarcada(ev)
  if (!temDiaDaSemana.value) return
  if (l.nova) {
    if (ehSemanal(nova.dia_da_semana)) return
    nova.vezes_por_dia = 1
    nova.dia_da_semana = 0
    return
  }
  const t = tarefaPorId(l.id)
  if (!t || ehSemanal(t.dia_da_semana)) return
  t.vezes_por_dia = 1
  t.dia_da_semana = 0
  void gravar(t.id, 'frequencia', { vezes_por_dia: 1, dia_da_semana: 0 })
}

// O dia da semanal: um só; o já marcado não grava.
function escolherDia(l: Linha, dia: number, ev?: Event) {
  manterMarcada(ev)
  if (!temDiaDaSemana.value || !ehSemanal(dia)) return
  if (l.nova) {
    nova.vezes_por_dia = 1
    nova.dia_da_semana = dia
    return
  }
  const t = tarefaPorId(l.id)
  if (!t || t.dia_da_semana === dia) return
  t.vezes_por_dia = 1
  t.dia_da_semana = dia
  void gravar(t.id, 'frequencia', { vezes_por_dia: 1, dia_da_semana: dia })
}

function alternarFimDeSemana(l: Linha) {
  if (l.nova) {
    nova.fim_de_semana = !nova.fim_de_semana
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  t.fim_de_semana = !t.fim_de_semana
  void gravar(t.id, 'frequencia', { fim_de_semana: t.fim_de_semana })
}

// Uma escolha: "Nenhuma" (M-505), "Plataforma", "Equipes" ou um usuário.
// M-505: na gravada vai só o par da Cobrança (cobranca_tipo e cobranca_usuario_id, vazio
// fora do "usuario"); o Informativo não vai. A marcada não desmarca: para tirar, "Nenhuma".
function escolherCobranca(l: Linha, tipo: CobrancaTipo, usuario: Usuario | null = null, ev?: Event) {
  manterMarcada(ev)
  if (l.nova) {
    nova.cobranca_tipo = tipo
    nova.cobranca_usuario_id = tipo === 'usuario' && usuario ? usuario.id : null
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  if (t.cobranca_tipo === tipo && (tipo !== 'usuario' || t.cobranca_usuario?.id === usuario?.id)) return
  t.cobranca_tipo = tipo
  t.cobranca_usuario = tipo === 'usuario' ? usuario : null
  void gravar(t.id, 'cobranca', {
    cobranca_tipo: tipo,
    cobranca_usuario_id: tipo === 'usuario' && usuario ? usuario.id : null,
  })
}

// Usuário apagado (tipo "usuario" sem usuário): nada marcado no bloco.
function cobrancaMarcada(l: Linha, tipo: CobrancaTipo, usuario: Usuario | null = null): boolean {
  if (l.cobrancaTipo !== tipo) return false
  return tipo !== 'usuario' || (!!l.cobrancaUsuario && l.cobrancaUsuario.id === usuario?.id)
}

// M-505: o Informativo, uma escolha: "Nenhum", "Equipes" ou um usuário. Na gravada vai só o
// par do Informativo (informativo_tipo e informativo_usuario_id, vazio fora do "usuario").
function escolherInformativo(l: Linha, tipo: InformativoTipo, usuario: Usuario | null = null, ev?: Event) {
  manterMarcada(ev)
  const idDoUsuario = tipo === 'usuario' && usuario ? usuario.id : null
  if (l.nova) {
    nova.informativo_tipo = tipo
    nova.informativo_usuario_id = idDoUsuario
    return
  }
  const t = tarefaPorId(l.id)
  if (!t) return
  const atual = informativoUsuarioDa(t)
  if ((t.informativo_tipo ?? 'nenhum') === tipo && (tipo !== 'usuario' || (!!atual && atual.id === idDoUsuario))) return
  t.informativo_tipo = tipo
  t.informativo_usuario = tipo === 'usuario' ? usuario : null
  t.informativo_usuario_id = idDoUsuario
  void gravar(t.id, 'cobranca', { informativo_tipo: tipo, informativo_usuario_id: idDoUsuario })
}

function informativoMarcado(l: Linha, tipo: InformativoTipo, usuario: Usuario | null = null): boolean {
  if (l.informativoTipo !== tipo) return false
  return tipo !== 'usuario' || (!!l.informativoUsuario && l.informativoUsuario.id === usuario?.id)
}

// ------------------------------------------------------------- Tarefa
// Caixa de várias linhas (M-347): Enter quebra a linha; sair ou Ctrl/Cmd+Enter grava
// (um PATCH só: quem grava fecha a caixa, e o sair que vem depois não acha o que gravar);
// Esc desiste (o sair depois também não grava).
const editandoTarefa = ref<string | null>(null)
const valorTarefa = ref('')
// O que a caixa abriu: sem mudança da pessoa, não grava.
let valorAberto = ''
let campoTarefa: HTMLTextAreaElement | null = null

function guardarCampoTarefa(el: any) {
  if (el) campoTarefa = el as HTMLTextAreaElement
}

function abrirTarefa(l: Linha) {
  if (!podeEditar.value || l.nova || editandoTarefa.value === l.id) return
  if (editandoTarefa.value) gravarTarefa()
  editandoTarefa.value = l.id
  valorAberto = textoParaEditar(l.tarefa)
  valorTarefa.value = valorAberto
  void nextTick(() => {
    ajustarAltura(campoTarefa)
    campoTarefa?.focus()
    campoTarefa?.select()
  })
}

function cancelarTarefa() {
  editandoTarefa.value = null
  valorTarefa.value = ''
  valorAberto = ''
}

// Síncrono: pega o valor e fecha o campo no mesmo instante (o PATCH vai depois).
function gravarTarefa() {
  const id = editandoTarefa.value
  if (!id) return
  const texto = valorTarefa.value.trim()
  const aberto = valorAberto.trim()
  editandoTarefa.value = null
  valorTarefa.value = ''
  valorAberto = ''
  const t = tarefaPorId(id)
  if (!t || !texto || texto === aberto || texto === t.tarefa) return
  t.tarefa = texto
  void gravar(id, 'tarefa', { tarefa: texto })
}

// Ctrl/Cmd+Enter grava; o Enter sozinho só quebra a linha.
function enterNaTarefa(ev: KeyboardEvent) {
  if (ev.isComposing || !(ev.ctrlKey || ev.metaKey)) return
  ev.preventDefault()
  gravarTarefa()
}

// Na tarefa nova, Ctrl/Cmd+Enter faz o que o Enter fazia: o ✓ (salva só com tudo preenchido).
function enterNaNova(ev: KeyboardEvent) {
  if (ev.isComposing || !(ev.ctrlKey || ev.metaKey)) return
  ev.preventDefault()
  void salvarNova()
}

// ------------------------------------------ excluir várias (M-573, a peça da M-550)
// O nome da tarefa na janela e nos recusados: o nome em negrito da célula (a 1ª linha de
// itensDaTarefa: "desconto" de "desconto 1.se o produto…"; o mesmo do servidor), o centro de
// custo e a plataforma como na linha — há nomes repetidos ("desconto · Celular · Amazon" e
// "desconto · Celular · ML"). Nome comprido: cortado com "…".
function nomeCurtoDaTarefa(texto: string, limite = 80): string {
  const nome = (itensDaTarefa(texto)[0] ?? texto ?? '').replace(/\s+/g, ' ').trim()
  return nome.length <= limite ? nome : `${nome.slice(0, limite - 1).trimEnd()}…`
}

function nomeNaJanela(t: Tarefa): string {
  // M-722: na Marketing, o nome · as marcas · as redes.
  if (ehMkt) {
    return [nomeCurtoDaTarefa(t.tarefa), textoMarcas(t.marcas ?? [], ''), textoRedes(t.redes ?? [], '')]
      .filter((x) => x)
      .join(' · ')
  }
  // M-728: na Contas, o nome · os centros · o Agente.
  if (ehContas) {
    return [nomeCurtoDaTarefa(t.tarefa), textoCentrosCusto(t.centros_custo ?? [], ''), textoAgenteDaTarefa(t)]
      .filter((x) => x)
      .join(' · ')
  }
  const centros = centrosDaTarefa(t)
  return [nomeCurtoDaTarefa(t.tarefa), textoCentros(centros, ''), textoPlataformas(t.plataformas, '', centros)]
    .filter((x) => x)
    .join(' · ')
}

// A pergunta da lixeira de hoje (o mesmo texto); com várias, a da peça (a lista vem embaixo).
function fraseExcluir(itens: Tarefa[]): string {
  return itens.length === 1 ? `Excluir tarefa "${itens[0].tarefa}"?` : `Excluir as ${itens.length} tarefas marcadas?`
}

// NOVO na janela (M-573): o que muda com a exclusão.
// M-722: a Marketing só tem o informativo.
const AVISO_THREEMA = ehMkt
  ? 'O informativo pelo Threema destas tarefas para de sair.'
  : 'A cobrança e o informativo pelo Threema destas tarefas param de sair.'

const rotaExcluir = rotaDeLote<Tarefa>({ api, url: '/api/pricing/tarefas/excluir-varios', idDe: (t) => t.id })
// As linhas da peça são as da tela (busca e filtros de agora, sem a linha nova): "9 tarefas · 0
// selecionadas". Sem guardar entre páginas: a busca e os filtros limpam a seleção.
const selecao = useSelecaoLote<Tarefa>({
  itens: tarefasVisiveis,
  idDe: (t) => t.id,
  nomeDe: nomeNaJanela,
  singular: 'tarefa',
  plural: 'tarefas',
  genero: 'a',
  limparAo: [busca, deptosDesmarcados, plataformasDesmarcadas, nomesDesmarcados, filtrosColunas],
  excluir: {
    pode: podeEditar,
    dica: 'Só administrador',
    lote: rotaExcluir.lote,
    frase: fraseExcluir,
  },
  // A releitura depois do Excluir (as recusadas continuam marcadas). As que saíram somem da tela na
  // hora, como na lixeira de hoje: se a releitura cair, elas não ficam à vista como se existissem.
  aoTerminar: async (r) => {
    if (r.feitos.length) {
      const sairam = new Set(r.feitos)
      tarefas.value = tarefas.value.filter((t) => !sairam.has(t.id))
      emit('mudou')
    }
    await carregar()
  },
})

// --------------------------------------------------------------- Excel
// As linhas da tela (busca e filtros, na ordem da tabela) com as colunas à
// vista (Layout), com o texto da célula; vazio fica em branco, não "—".
// M-505: no lugar da coluna Informativo, duas — "Cobrança" e "Informativo" —, com os valores
// da célula Observação e "—" quando vazio; as duas saem quando Observação está no Layout.
function linhasExcel(): CelulaPlanilha[][] {
  const semTraco = (s: string) => (s === '—' ? '' : s)
  if (ehMkt) return linhasExcelMkt()
  if (comoContas) return linhasExcelContas()
  // Com vários departamentos, a coluna Departamento na frente. Sempre na ordem de fábrica (M-478).
  const comDepto = variosDeptos.value && mostra('departamento')
  const cab: CelulaPlanilha[] = comDepto ? ['Centro de custo'] : []
  // M-721: a Plataforma também sai pelo Layout.
  if (mostra('plataforma')) cab.push('Plataforma')
  if (mostra('conta')) cab.push('Conta')
  if (mostra('tarefa')) cab.push('Tarefa')
  if (mostra('frequencia')) cab.push('Frequência')
  if (mostra('cobranca')) cab.push('Cobrança', 'Informativo')
  const out: CelulaPlanilha[][] = [cab]
  for (const t of tarefasVisiveis.value) {
    // M-502: os centros da tarefa com vírgula ("Celular, Eletro").
    const centros = centrosDaTarefa(t)
    const l: CelulaPlanilha[] = comDepto ? [textoCentros(centros, '')] : []
    if (mostra('plataforma')) l.push(semTraco(textoPlataformas(t.plataformas, '—', centros)))
    if (mostra('conta')) l.push(semTraco(textoContas(t.plataformas, t.contas, '—', centros)))
    if (mostra('tarefa')) l.push(t.tarefa)
    if (mostra('frequencia')) l.push(semTraco(textoFrequencia(t.vezes_por_dia, t.dia_da_semana)))
    if (mostra('cobranca')) {
      l.push(textoCobranca(t.cobranca_tipo, t.cobranca_usuario), textoInformativo(t.informativo_tipo, informativoUsuarioDa(t)))
    }
    out.push(l)
  }
  return out
}

// M-722: o Excel da Marketing — Marcas, Redes sociais, Tarefa, Frequência e Informativo (a Observação
// dela), com as colunas à vista, na ordem de fábrica.
function linhasExcelMkt(): CelulaPlanilha[][] {
  const semTraco = (s: string) => (s === '—' ? '' : s)
  const cab: CelulaPlanilha[] = []
  if (mostra('marcas')) cab.push('Marcas')
  if (mostra('redes')) cab.push('Redes sociais')
  if (mostra('tarefa')) cab.push('Tarefa')
  if (mostra('frequencia')) cab.push('Frequência')
  if (mostra('cobranca')) cab.push('Informativo')
  const out: CelulaPlanilha[][] = [cab]
  for (const t of tarefasVisiveis.value) {
    const l: CelulaPlanilha[] = []
    if (mostra('marcas')) l.push((t.marcas ?? []).map((m) => m.nome).sort(comparar).join(', '))
    if (mostra('redes')) l.push(ordenarRedes(t.redes ?? []).map(rotuloRede).join(', '))
    if (mostra('tarefa')) l.push(t.tarefa)
    if (mostra('frequencia')) l.push(semTraco(textoFrequencia(t.vezes_por_dia, t.dia_da_semana)))
    if (mostra('cobranca')) l.push(textoInformativo(t.informativo_tipo, informativoUsuarioDa(t)))
    out.push(l)
  }
  return out
}

// M-728: o Excel da Contas — Centro de custo, Agente, Tarefa, Frequência, Cobrança e Informativo (as duas da
// Observação, como na Vendas), com as colunas à vista, na ordem de fábrica. Sem centro, em branco.
function linhasExcelContas(): CelulaPlanilha[][] {
  const semTraco = (s: string) => (s === '—' ? '' : s)
  const cab: CelulaPlanilha[] = []
  // M-801: a Valuation e a Compras não têm as duas (só Tarefa, Frequência e Observação).
  if (ehContas && mostra('centro')) cab.push('Centro de custo')
  if (ehContas && mostra('agente')) cab.push('Agente')
  if (mostra('tarefa')) cab.push('Tarefa')
  if (mostra('frequencia')) cab.push('Frequência')
  if (mostra('cobranca')) cab.push('Cobrança', 'Informativo')
  const out: CelulaPlanilha[][] = [cab]
  for (const t of tarefasVisiveis.value) {
    const l: CelulaPlanilha[] = []
    if (ehContas && mostra('centro')) l.push(textoCentrosCusto(t.centros_custo ?? [], ''))
    if (ehContas && mostra('agente')) l.push(textoAgenteDaTarefa(t))
    if (mostra('tarefa')) l.push(t.tarefa)
    if (mostra('frequencia')) l.push(semTraco(textoFrequencia(t.vezes_por_dia, t.dia_da_semana)))
    if (mostra('cobranca')) {
      l.push(textoCobranca(t.cobranca_tipo, t.cobranca_usuario), textoInformativo(t.informativo_tipo, informativoUsuarioDa(t)))
    }
    out.push(l)
  }
  return out
}

function exportarExcel() {
  if (!tarefasVisiveis.value.length) return
  const bytes = gerarXlsx(linhasExcel(), 'Tarefas')
  const blob = new Blob([bytes as BlobPart], { type: TIPO_XLSX })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  // O nome do departamento só quando o arquivo é de um (o único da tela ou o do filtro).
  const marcados = deptos.value.filter((d) => !deptosDesmarcados.value.includes(d.chave))
  // M-722/M-728: a área sem centro dá o nome (tarefas-marketing-… e tarefas-contas-…).
  a.download = nomeArquivoExcel(semCentro ? areaDaTela : marcados.length === 1 ? marcados[0].nome : '', isoToday())
  a.click()
  URL.revokeObjectURL(url)
}

// --------------------------------------------------------------- ciclo
// Trocar de departamento: os filtros voltam tudo marcado e nada aberto fica.
// A chave é o slug (o id da raiz chega depois de /api/segments e não relê).
watch(
  () => deptos.value.map((d) => d.chave).join('|'),
  () => {
    busca.value = ''
    deptosDesmarcados.value = []
    plataformasDesmarcadas.value = []
    nomesDesmarcados.value = []
    filtrosColunas.value = {}
    filtroLayoutAberto.value = null
    // M-728: o Tipo de agente do Agente ▾ e a busca do menu do Agente também.
    tipoEscolhidoNoFiltro.value = 'todos'
    buscaAgente.value = ''
    menu.value = null
    cancelarTarefa()
    novaAberta.value = false
    tarefas.value = []
    opcoesPorDepto.value = {}
    void carregar()
  },
)

onMounted(() => {
  try {
    colunasOcultas.value = lerColunasOcultas(localStorage.getItem(CHAVE_COLUNAS_OCULTAS))
  } catch {
    /* navegador sem armazenamento: vale só nesta visita */
  }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_COLUNAS_OCULTAS, v.join(','))
    } catch {
      /* navegador sem armazenamento: vale só nesta visita */
    }
  })
  void carregar()
})
</script>

<template>
  <div class="space-y-3">
    <!-- Barra (molde da aba Contas, tudo com 28px, h-7): Buscar | Plataforma ▾ |
         Contas ▾ | Layout ▾ | Excel. Sem Equipes e sem Vincular Integrações.
         M-573: depois do Excel, "+ Incluir" (branco; no lugar do "Adicionar Tarefa", a
         mesma linha nova; sem ser administrador, desligado com "Só administrador") e, à
         direita, a peça da M-550: Selecionar todos | lixeira | "9 tarefas · 0 selecionadas" ×
         (no lugar do "N tarefa(s)"). Sem Atualizar. -->
    <div class="flex flex-wrap items-center gap-2" data-barra-tarefas>
      <div class="relative flex-1 min-w-[200px] max-w-sm">
        <Search class="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
        <input
          v-model="busca"
          placeholder="Buscar tarefa..."
          class="h-7 border rounded pl-7 pr-2 py-0 text-sm bg-background w-full"
          data-campo="busca-tarefas"
        />
      </div>
      <!-- Departamento ▾ (04/12/2026): só com mais de um departamento na tela; no molde
           dos outros filtros (caixas de marcar, "Marcar todos · Limpar"). -->
      <PopoverRoot v-if="variosDeptos">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': deptosDesmarcados.length }"
            data-filtro-departamento
          >
            {{ rotuloFiltroDeptos }}
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-departamento
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex items-center gap-2 px-1 pb-1 text-xs">
              <button type="button" class="text-primary hover:underline" @click="deptosDesmarcados = []">Marcar todos</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="deptosDesmarcados = deptos.map((d) => d.chave)">Limpar</button>
            </div>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label
                v-for="d in deptos"
                :key="d.chave"
                class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
              >
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="!deptosDesmarcados.includes(d.chave)"
                  :data-campo="`filtro-departamento-${d.chave}`"
                  @change="deptosDesmarcados = alternarNaLista(deptosDesmarcados, d.chave)"
                />
                <span class="truncate">{{ d.nome }}</span>
              </label>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <PopoverRoot v-if="!semCentro">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': plataformasDesmarcadas.length }"
            data-filtro-plataforma
          >
            Plataforma
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-plataforma
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex items-center gap-2 px-1 pb-1 text-xs">
              <button type="button" class="text-primary hover:underline" @click="plataformasDesmarcadas = []">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="plataformasDesmarcadas = [...opcoesFiltroPlataforma]">Limpar</button>
            </div>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label
                v-for="p in opcoesFiltroPlataforma"
                :key="p"
                class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
              >
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="!plataformasDesmarcadas.includes(p)"
                  @change="plataformasDesmarcadas = alternarNaLista(plataformasDesmarcadas, p)"
                />
                {{ rotuloPlataforma(p) }}
              </label>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <PopoverRoot v-if="!semCentro">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': nomesDesmarcados.length }"
            data-filtro-contas
          >
            {{ rotuloFiltroContas }}
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-contas
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex items-center gap-2 px-1 pb-1 text-xs">
              <button type="button" class="text-primary hover:underline" @click="nomesDesmarcados = []">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" @click="nomesDesmarcados = opcoesFiltroContas.map((o) => o.valor)">Limpar</button>
            </div>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label
                v-for="o in opcoesFiltroContas"
                :key="o.valor"
                class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
              >
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="!nomesDesmarcados.includes(o.valor)"
                  @change="nomesDesmarcados = alternarNaLista(nomesDesmarcados, o.valor)"
                />
                <span class="truncate">{{ o.rotulo }}</span>
              </label>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <!-- M-722 (Marketing): Marcas ▾ e Redes sociais ▾ no lugar de Plataforma ▾ e Contas ▾, no mesmo
           molde; são os "Filtrar" das colunas Marcas e Redes sociais (marcar num muda o outro).
           M-728 (Contas): o mesmo laço com Centro de custo ▾ e Agente ▾ (os "Filtrar" das colunas). O
           Agente ▾ tem o menu do Agente: o Tipo de agente ("Só fornecedores" desmarca os clientes),
           "Buscar agente…", "Marcar todos · Limpar" e os nomes do cadastro (com "Todos", em grupos). -->
      <template v-if="semCentro">
        <PopoverRoot v-for="f in FILTROS_DA_BARRA" :key="f.chave" @update:open="buscaAgente = ''">
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': filtroColunaLigado(f.chave) }"
              :data-filtro-barra="f.chave"
            >
              {{ rotuloFiltroDaBarra(f.chave, f.rotulo) }}
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              :data-menu-filtro-barra="f.chave"
              class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
            >
              <template v-if="f.chave === 'agente'">
                <div class="flex h-6 items-center px-1 text-[11px] font-bold uppercase text-muted-foreground" data-grupo-agente="tipo">Tipo de agente</div>
                <label
                  v-for="o in TIPOS_DE_AGENTE"
                  :key="o.valor"
                  class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 text-xs hover:bg-muted/50"
                >
                  <input
                    type="checkbox"
                    class="size-4 shrink-0 accent-primary"
                    :checked="tipoNoMenuAgente(null) === o.valor"
                    :data-tipo-agente="o.valor"
                    @change="escolherTipoNoMenuAgente(null, o.valor, $event)"
                  />
                  <span>{{ o.rotulo }}</span>
                </label>
                <div class="my-1 border-t" />
                <input
                  v-model="buscaAgente"
                  type="text"
                  autocomplete="off"
                  placeholder="Buscar agente…"
                  aria-label="Buscar agente"
                  class="h-6 w-full rounded border bg-background px-1.5 text-xs"
                  data-campo="busca-agente"
                />
                <div class="flex h-6 items-center gap-2 px-1 text-xs">
                  <button type="button" class="text-primary hover:underline" data-acao="agente-marcar-todos" @click="marcarNoMenuAgente(null, true)">Marcar todos</button>
                  <span class="text-muted-foreground">·</span>
                  <button type="button" class="text-primary hover:underline" data-acao="agente-limpar" @click="marcarNoMenuAgente(null, false)">Limpar</button>
                </div>
                <div class="max-h-72 overflow-y-auto border-t pt-1">
                  <template v-for="g in gruposDoMenuAgente(null)" :key="g.papel">
                    <div
                      v-if="g.titulo"
                      class="flex h-6 items-center px-1 text-[11px] font-bold uppercase text-muted-foreground"
                      :data-grupo-agentes="g.papel"
                    >{{ g.titulo }}</div>
                    <label
                      v-for="a in g.agentes"
                      :key="a.id"
                      class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
                    >
                      <input
                        type="checkbox"
                        class="size-4 accent-primary"
                        :checked="agenteMarcadoNoMenu(null, a.id)"
                        :data-agente="a.id"
                        @change="alternarNoMenuAgente(null, a.id)"
                      />
                      <span class="truncate">{{ a.nome }}</span>
                    </label>
                  </template>
                  <p v-if="!agentesNoMenuAgente(null).length" class="px-1 py-1 text-xs text-muted-foreground" data-sem-agente>{{ semAgenteNoMenu() }}</p>
                </div>
              </template>
              <template v-else>
                <div class="flex items-center gap-2 px-1 pb-1 text-xs">
                  <button type="button" class="text-primary hover:underline" @click="filtrarColuna(f.chave, [])">{{ f.marcarTodos }}</button>
                  <span class="text-muted-foreground">·</span>
                  <button type="button" class="text-primary hover:underline" @click="filtrarColuna(f.chave, (opcoesDoFiltro[f.chave] ?? []).map((o) => o.valor))">Limpar</button>
                </div>
                <div class="max-h-72 overflow-y-auto border-t pt-1">
                  <label
                    v-for="o in opcoesDoFiltro[f.chave] ?? []"
                    :key="o.valor"
                    class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
                  >
                    <input
                      type="checkbox"
                      class="size-4 accent-primary"
                      :checked="valorDoFiltroMarcado(f.chave, o.valor)"
                      :data-opcao-barra="`${f.chave}:${o.valor}`"
                      @change="marcarValorDoFiltro(f.chave, o.valor, ($event.target as HTMLInputElement).checked)"
                    />
                    <span class="truncate">{{ o.rotulo }}</span>
                  </label>
                </div>
              </template>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
      </template>
      <!-- Layout ▾: "Marcar todas · Limpar · Ordem original" + as colunas na ordem da
           tabela. Lembrado neste navegador. M-478: arrastar a linha muda a ordem das colunas;
           "Ordem original" volta a de fábrica. M-721: as 6 colunas (a Plataforma também) com a
           caixinha e o "Filtrar" (a caixa abre embaixo da linha); com filtro ligado, o botão fica
           cheio na cor do tema, como o do Resumo. -->
      <PopoverRoot @update:open="aoAbrirFecharLayout">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="filtroLayoutLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
            data-acao="layout-tarefas"
            :data-filtro-ligado="filtroLayoutLigado ? '1' : undefined"
            :title="filtroLayoutLigado ? 'Escolher as colunas e filtrar as linhas (há filtro ligado)' : 'Escolher as colunas e filtrar as linhas'"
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
            data-menu-layout-tarefas
            class="z-[70] w-64 max-w-[calc(100vw-16px)] max-h-[var(--reka-popover-content-available-height)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
              <button type="button" class="text-primary hover:underline" data-acao="layout-tarefas-marcar-todas" @click="marcarColunas(true)">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-tarefas-limpar" @click="marcarColunas(false)">Limpar</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-tarefas-ordem-original" @click="ordemOriginal()">Ordem original</button>
            </div>
            <div
              v-for="c in COLUNAS_LAYOUT"
              :key="c.chave"
              :class="classeDaColuna(c.chave)"
              :style="estiloDaColuna(c.chave)"
              :data-ordem-item="c.chave"
            >
              <div class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" @pointerdown="pegarColuna(c.chave, $event)">
                <span class="ordem-alca" :title="dicaDaAlca" aria-hidden="true" />
                <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                  <input
                    type="checkbox"
                    class="size-4 shrink-0 accent-primary"
                    :checked="mostra(c.chave)"
                    :data-campo="`layout-tarefas-${c.chave}`"
                    @change="colunasOcultas = alternarNaLista(colunasOcultas, c.chave)"
                  />
                  <span class="truncate">{{ c.rotulo }}</span>
                </label>
                <button
                  type="button"
                  class="ml-auto shrink-0 text-[11px] text-primary hover:underline"
                  :class="filtroColunaLigado(c.chave) ? 'font-bold' : 'font-medium'"
                  :data-filtrar="c.chave"
                  :aria-expanded="filtroLayoutAberto === c.chave"
                  :aria-label="`${filtroColunaLigado(c.chave) ? 'Filtro ligado' : 'Filtrar'}: ${c.rotulo}`"
                  @click="alternarFiltroLayoutAberto(c.chave)"
                >
                  {{ filtroColunaLigado(c.chave) ? 'Filtro ligado' : 'Filtrar' }}
                </button>
              </div>
              <div
                v-if="filtroLayoutAberto === c.chave"
                class="mx-1 mb-1 rounded border-[0.75px] bg-gray-50 px-1.5 py-1 text-xs dark:bg-muted/40"
                :data-caixa-filtro="c.chave"
              >
                <input
                  v-model="buscaDoFiltro"
                  type="text"
                  autocomplete="off"
                  placeholder="Buscar..."
                  :aria-label="`Buscar em ${c.rotulo}`"
                  class="h-6 w-full rounded border bg-background px-1.5 text-xs"
                  :data-campo="`busca-filtro-${c.chave}`"
                />
                <div class="flex h-6 items-center gap-2">
                  <button type="button" class="text-primary hover:underline" :data-acao="`filtro-${c.chave}-marcar-todas`" @click="marcarValoresDoFiltro(c.chave, true)">Marcar todas</button>
                  <span class="text-muted-foreground">·</span>
                  <button type="button" class="text-primary hover:underline" :data-acao="`filtro-${c.chave}-limpar`" @click="marcarValoresDoFiltro(c.chave, false)">Limpar</button>
                </div>
                <div class="max-h-[132px] overflow-y-auto">
                  <label
                    v-for="o in valoresNaCaixa(c.chave)"
                    :key="o.valor"
                    class="flex h-6 cursor-pointer items-center gap-2"
                    :title="o.rotulo"
                  >
                    <input
                      type="checkbox"
                      class="size-4 shrink-0 accent-primary"
                      :checked="valorDoFiltroMarcado(c.chave, o.valor)"
                      :data-opcao-filtro="`${c.chave}:${o.valor}`"
                      @change="marcarValorDoFiltro(c.chave, o.valor, ($event.target as HTMLInputElement).checked)"
                    />
                    <span class="truncate">{{ o.rotulo }}</span>
                  </label>
                </div>
              </div>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <button class="btn btn-sm h-7 py-0" :disabled="!tarefasVisiveis.length" data-acao="excel-tarefas" @click="exportarExcel">
        <Download class="h-4 w-4 mr-1" /> Excel
      </button>
      <button
        type="button"
        class="btn btn-sm h-7 py-0"
        :disabled="novaAberta || !podeEditar"
        :title="podeEditar ? undefined : 'Só administrador'"
        data-acao="incluir"
        @click="abrirNova"
      >
        <Plus class="h-4 w-4 mr-1" /> Incluir
      </button>
      <SelecaoLoteBarra :selecao="selecao">
        <!-- Na janela, depois da lista: o aviso novo (M-573). -->
        <template #janela>
          <p class="text-xs text-amber-800 dark:text-amber-300" data-aviso="threema">{{ AVISO_THREEMA }}</p>
        </template>
      </SelecaoLoteBarra>
    </div>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" data-erro-tarefas>
      <AlertCircle class="h-4 w-4" /> {{ erro }}
    </div>

    <!-- M-573: o fim da lixeira — "2 excluídas" ou "1 excluída; 1 recusada:" e as recusadas com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <!-- Visual da sub-aba Tabela de Preços: moldura fina (rounded), cabeçalho
         de 24px, linhas de 34px só com o traço de cima, 12px, sem linha vertical.
         Plataforma (150px) e Tarefa à esquerda; as outras no centro.
         M-237 (02/12/2026): .tabela-padrao (globals.css): cabeçalho e linha com o
         mouse na cor do tema, letra preta de 11px/700 no cabeçalho e 12px/400 nas
         células; saíram o hover próprio e a letra cinza do "—" (a linha nova
         continua como era).
         M-347 (03/12/2026): Plataforma 150, Conta 130, Frequência 215, Cobrança 200;
         a Tarefa fica com o resto, nunca menos de 240px (tela estreita: a tabela rola
         de lado aqui dentro). Linha de no mínimo 34px, que cresce; tudo no meio.
         M-505 (05/12/2026): a Cobrança virou Observação, com 190px, à esquerda. -->
    <div class="border rounded overflow-auto max-h-[calc(100vh-320px)]">
      <table class="tabela-padrao w-full text-xs border-collapse" data-tabela-tarefas>
        <thead class="sticky top-0 bg-background z-10">
          <tr>
            <!-- M-573: a caixinha de seleção na 1ª coluna (32px, cabeçalho vazio; fora do Layout). -->
            <th class="h-6 px-2 py-0 align-middle w-8 min-w-[32px] max-w-[32px]" aria-label="Seleção" data-coluna="selecao"></th>
            <!-- M-478: as colunas na ordem da pessoa (colunasNaTela), aqui e nas linhas. -->
            <template v-for="col in colunasNaTela" :key="col.chave">
            <th v-if="col.chave === 'marcas'" class="h-6 px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px] w-[150px] min-w-[150px] max-w-[150px]" data-coluna="marcas" v-bind="cabecalhoDaColuna('marcas')">Marcas</th>
            <th v-else-if="col.chave === 'redes'" class="h-6 px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px] w-[150px] min-w-[150px] max-w-[150px]" data-coluna="redes" v-bind="cabecalhoDaColuna('redes')">Redes sociais</th>
            <!-- M-728 (Contas): Centro de custo (130px) e Agente (150px), à esquerda. -->
            <th v-else-if="col.chave === 'centro'" class="h-6 px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px] w-[130px] min-w-[130px] max-w-[130px]" data-coluna="centro" v-bind="cabecalhoDaColuna('centro')">Centro de custo</th>
            <th v-else-if="col.chave === 'agente'" class="h-6 px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px] w-[150px] min-w-[150px] max-w-[150px]" data-coluna="agente" v-bind="cabecalhoDaColuna('agente')">Agente</th>
            <th v-else-if="col.chave === 'departamento'" class="h-6 px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px] w-[110px] min-w-[110px] max-w-[110px]" data-coluna="departamento" v-bind="cabecalhoDaColuna('departamento')">Centro de custo</th>
            <th v-else-if="col.chave === 'plataforma'" class="h-6 px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px] w-[150px] min-w-[150px] max-w-[150px]" data-coluna="plataforma" v-bind="cabecalhoDaColuna('plataforma')">Plataforma</th>
            <th v-else-if="col.chave === 'conta'" class="h-6 px-2 py-0 align-middle text-center text-[11px] font-semibold leading-[14px] w-[130px] min-w-[130px] max-w-[130px]" data-coluna="conta" v-bind="cabecalhoDaColuna('conta')">Conta</th>
            <th v-else-if="col.chave === 'tarefa'" class="h-6 px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px] min-w-[240px]" data-coluna="tarefa" v-bind="cabecalhoDaColuna('tarefa')">Tarefa</th>
            <th v-else-if="col.chave === 'frequencia'" class="h-6 px-2 py-0 align-middle text-center text-[11px] font-semibold leading-[14px] w-[215px] min-w-[215px] max-w-[215px]" data-coluna="frequencia" v-bind="cabecalhoDaColuna('frequencia')">Frequência</th>
            <th v-else-if="col.chave === 'cobranca'" class="h-6 px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px] w-[190px] min-w-[190px] max-w-[190px]" data-coluna="cobranca" v-bind="cabecalhoDaColuna('cobranca')">Observação</th>
            </template>
          </tr>
        </thead>
        <tbody>
          <tr v-if="carregando && !tarefas.length && !novaAberta" class="border-t">
            <td :colspan="totalColunas" class="text-center py-6 text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <!-- M-718: a lista vazia do Gerente da área (sem nenhuma tarefa da área; com tarefa
               escondida pela busca ou pelos filtros, a tabela fica vazia como na Vendas). -->
          <tr v-else-if="vazio && !tarefas.length && !novaAberta && !erro" class="border-t" data-lista-vazia>
            <td :colspan="totalColunas" class="text-center py-6 text-muted-foreground">{{ vazio }}</td>
          </tr>
          <!-- A nova (azul-claro, no alto) e as tarefas A–Z. -->
          <tr
            v-for="l in linhas"
            :key="l.id"
            class="h-[34px] border-t align-middle"
            :class="l.nova ? 'bg-blue-50/40 dark:bg-blue-900/10' : ''"
            :data-linha-tarefa="l.nova ? 'nova' : l.id"
          >
            <!-- M-573: a caixinha só marca (o clique nela não chega à célula); a linha nova não tem. -->
            <td class="px-2 py-1 text-xs text-center w-8 min-w-[32px] max-w-[32px]" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa v-if="!l.nova && tarefaPorId(l.id)" :selecao="selecao" :item="tarefaPorId(l.id)" />
            </td>
            <template v-for="col in colunasNaTela" :key="col.chave">
            <!-- Centro de custo (04/12/2026, só com vários na tela). M-502: um ou mais, na
                 nova e na gravada, num menu de caixinhas como o da Plataforma ("Marcar
                 todas · Limpar", os centros A–Z); a célula mostra os nomes com vírgula.
                 As plataformas e as contas dos menus são as dos centros marcados. -->
            <!-- M-722 (Marketing): Marcas e Redes sociais, várias de cada, num menu de caixinhas como o da
                 Plataforma ("Marcar todas · Limpar"); a célula mostra os nomes com vírgula (com todas,
                 "Todas (N)"), inteiros ao passar o mouse. -->
            <td
              v-if="col.chave === 'marcas' || col.chave === 'redes'"
              class="px-2 py-1 text-xs text-left w-[150px] min-w-[150px] max-w-[150px]"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, col.chave as Campo), 'cursor-pointer': podeEditar }"
              :data-coluna="col.chave"
            >
              <PopoverRoot
                v-if="podeEditar"
                :open="menuAberto(l.id, col.chave as Campo)"
                @update:open="alternarMenu(l.id, col.chave as Campo, $event)"
              >
                <PopoverTrigger as-child>
                  <button
                    type="button"
                    class="block w-full text-left"
                    :class="{ 'text-muted-foreground': l.nova && !(col.chave === 'marcas' ? l.marcas : l.redes).length }"
                    :title="col.chave === 'marcas' ? tituloMarcas(l.marcas) : tituloRedes(l.redes)"
                    :data-celula="col.chave"
                  ><span class="line-clamp-3 [overflow-wrap:anywhere]">{{ col.chave === 'marcas' ? textoMarcas(l.marcas, vazioDa(l)) : textoRedes(l.redes, vazioDa(l)) }}</span></button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    :data-menu-celula="col.chave"
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-lg border bg-background p-2 text-xs shadow-lg"
                  >
                    <div class="flex h-6 items-center gap-2 px-1">
                      <button type="button" class="text-primary hover:underline" @click="col.chave === 'marcas' ? marcarMarcas(l, true) : marcarRedes(l, true)">Marcar todas</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" @click="col.chave === 'marcas' ? marcarMarcas(l, false) : marcarRedes(l, false)">Limpar</button>
                    </div>
                    <div class="max-h-72 overflow-y-auto border-t pt-1">
                      <template v-if="col.chave === 'marcas'">
                        <label
                          v-for="m in marcasDoMenu(l)"
                          :key="m.id"
                          class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                        >
                          <input
                            type="checkbox"
                            class="size-4 shrink-0 accent-primary"
                            :checked="l.marcas.some((x) => x.id === m.id)"
                            :data-marca="m.id"
                            @change="alternarMarca(l, m.id)"
                          />
                          <span class="truncate">{{ m.nome }}</span>
                        </label>
                      </template>
                      <template v-else>
                        <label
                          v-for="o in redesDoMenu"
                          :key="o.valor"
                          class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                        >
                          <input
                            type="checkbox"
                            class="size-4 shrink-0 accent-primary"
                            :checked="l.redes.includes(o.valor)"
                            :data-rede="o.valor"
                            @change="alternarRede(l, o.valor)"
                          />
                          <span class="truncate">{{ o.rotulo }}</span>
                        </label>
                      </template>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <div
                v-else
                class="line-clamp-3 [overflow-wrap:anywhere]"
                :title="col.chave === 'marcas' ? tituloMarcas(l.marcas) : tituloRedes(l.redes)"
                :data-leitura="col.chave"
              >{{ col.chave === 'marcas' ? textoMarcas(l.marcas) : textoRedes(l.redes) }}</div>
            </td>
            <!-- M-728 (Contas): Centro de custo — os centros do cadastro, vários ou nenhum ("—", também na
                 nova: é opcional), num menu de caixinhas ("Marcar todos · Limpar"); a célula mostra os nomes
                 com vírgula, na ordem do cadastro. -->
            <td
              v-else-if="col.chave === 'centro'"
              class="px-2 py-1 text-xs text-left w-[130px] min-w-[130px] max-w-[130px]"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'centro'), 'cursor-pointer': podeEditar }"
              data-coluna="centro"
            >
              <PopoverRoot
                v-if="podeEditar"
                :open="menuAberto(l.id, 'centro')"
                @update:open="alternarMenu(l.id, 'centro', $event)"
              >
                <PopoverTrigger as-child>
                  <button
                    type="button"
                    class="block w-full text-left"
                    :class="{ 'text-muted-foreground': l.nova && !l.centros.length }"
                    :title="textoCentrosCusto(l.centros, '') || undefined"
                    data-celula="centro"
                  ><span class="line-clamp-3 [overflow-wrap:anywhere]">{{ textoCentrosCusto(l.centros) }}</span></button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    data-menu-celula="centro"
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-lg border bg-background p-2 text-xs shadow-lg"
                  >
                    <div class="flex h-6 items-center gap-2 px-1">
                      <button type="button" class="text-primary hover:underline" @click="marcarCentrosCusto(l, true)">Marcar todos</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" @click="marcarCentrosCusto(l, false)">Limpar</button>
                    </div>
                    <div class="max-h-72 overflow-y-auto border-t pt-1">
                      <label
                        v-for="c in centrosDoMenu(l)"
                        :key="c.id"
                        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="l.centros.some((x) => x.id === c.id)"
                          :data-centro-custo="c.id"
                          @change="alternarCentroCusto(l, c.id)"
                        />
                        <span class="truncate">{{ c.nome }}</span>
                      </label>
                      <p v-if="!centrosDoMenu(l).length" class="px-1 py-1 text-muted-foreground" data-sem-centro>Nenhum centro no cadastro.</p>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <div v-else class="line-clamp-3 [overflow-wrap:anywhere]" :title="textoCentrosCusto(l.centros, '') || undefined" data-leitura="centro">{{ textoCentrosCusto(l.centros) }}</div>
            </td>
            <!-- M-728 (Contas): Agente — primeiro o Tipo de agente (uma escolha; a nova nasce "Todos"), depois
                 "Buscar agente…", "Marcar todos · Limpar" e os nomes do tipo (com "Todos", Fornecedores e Clientes
                 separados). Sem nome marcado, a célula mostra "Todos", "Fornecedores" ou "Clientes"; com nomes, os
                 nomes A–Z (o que sumiu, "(agente excluído)"), em até 3 linhas e inteiros ao passar o mouse. -->
            <td
              v-else-if="col.chave === 'agente'"
              class="px-2 py-1 text-xs text-left w-[150px] min-w-[150px] max-w-[150px]"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'agente'), 'cursor-pointer': podeEditar }"
              data-coluna="agente"
            >
              <PopoverRoot
                v-if="podeEditar"
                :open="menuAberto(l.id, 'agente')"
                @update:open="alternarMenu(l.id, 'agente', $event); buscaAgente = ''"
              >
                <PopoverTrigger as-child>
                  <button
                    type="button"
                    class="block w-full text-left"
                    :class="{ 'text-muted-foreground': l.nova && !l.agenteTipo }"
                    :title="textoAgente(l.agenteTipo, l.agenteIds, l.agentes, '') || undefined"
                    data-celula="agente"
                  ><span class="line-clamp-3 [overflow-wrap:anywhere]">{{ textoAgente(l.agenteTipo, l.agenteIds, l.agentes, vazioDa(l)) }}</span></button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    data-menu-celula="agente"
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-lg border bg-background p-2 text-xs shadow-lg"
                  >
                    <p class="px-1 pb-1 text-[11px] leading-snug text-muted-foreground" data-nota-agente>Sem nenhum nome marcado, a tarefa vale para todos do tipo.</p>
                    <div class="flex h-6 items-center border-t px-1 text-[11px] font-bold uppercase text-muted-foreground" data-grupo-agente="tipo">Tipo de agente</div>
                    <label
                      v-for="o in TIPOS_DE_AGENTE"
                      :key="o.valor"
                      class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                    >
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="tipoNoMenuAgente(l) === o.valor"
                        :data-tipo-agente="o.valor"
                        @change="escolherTipoNoMenuAgente(l, o.valor, $event)"
                      />
                      <span>{{ o.rotulo }}</span>
                    </label>
                    <div class="my-1 border-t" />
                    <input
                      v-model="buscaAgente"
                      type="text"
                      autocomplete="off"
                      placeholder="Buscar agente…"
                      aria-label="Buscar agente"
                      class="h-6 w-full rounded border bg-background px-1.5 text-xs"
                      data-campo="busca-agente"
                    />
                    <div class="flex h-6 items-center gap-2 px-1">
                      <button type="button" class="text-primary hover:underline" data-acao="agente-marcar-todos" @click="marcarNoMenuAgente(l, true)">Marcar todos</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" data-acao="agente-limpar" @click="marcarNoMenuAgente(l, false)">Limpar</button>
                    </div>
                    <div class="max-h-72 overflow-y-auto border-t pt-1">
                      <template v-for="g in gruposDoMenuAgente(l)" :key="g.papel">
                        <div
                          v-if="g.titulo"
                          class="flex h-6 items-center px-1 text-[11px] font-bold uppercase text-muted-foreground"
                          :data-grupo-agentes="g.papel"
                        >{{ g.titulo }}</div>
                        <label
                          v-for="a in g.agentes"
                          :key="a.id"
                          class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                        >
                          <input
                            type="checkbox"
                            class="size-4 shrink-0 accent-primary"
                            :checked="agenteMarcadoNoMenu(l, a.id)"
                            :data-agente="a.id"
                            @change="alternarNoMenuAgente(l, a.id)"
                          />
                          <span class="truncate">{{ a.nome }}</span>
                        </label>
                      </template>
                      <p v-if="!agentesNoMenuAgente(l).length" class="px-1 py-1 text-muted-foreground" data-sem-agente>{{ semAgenteNoMenu() }}</p>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <div
                v-else
                class="line-clamp-3 [overflow-wrap:anywhere]"
                :title="textoAgente(l.agenteTipo, l.agenteIds, l.agentes, '') || undefined"
                data-leitura="agente"
              >{{ textoAgente(l.agenteTipo, l.agenteIds, l.agentes) }}</div>
            </td>
            <td
              v-else-if="col.chave === 'departamento'"
              class="px-2 py-1 text-xs text-left w-[110px] min-w-[110px] max-w-[110px]"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'departamento'), 'cursor-pointer': podeEditar }"
              data-coluna="departamento"
            >
              <PopoverRoot
                v-if="podeEditar"
                :open="menuAberto(l.id, 'departamento')"
                @update:open="alternarMenu(l.id, 'departamento', $event)"
              >
                <PopoverTrigger as-child>
                  <button
                    type="button"
                    class="block w-full text-left"
                    :class="{ 'text-muted-foreground': l.nova && !l.deptos.length }"
                    :title="textoCentros(l.deptos, '') || undefined"
                    data-celula="departamento"
                  >{{ textoCentros(l.deptos, vazioDa(l)) }}</button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    data-menu-celula="departamento"
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-lg border bg-background p-2 text-xs shadow-lg"
                  >
                    <div class="flex h-6 items-center gap-2 px-1">
                      <button type="button" class="text-primary hover:underline" @click="marcarCentros(l, true)">Marcar todas</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" @click="marcarCentros(l, false)">Limpar</button>
                    </div>
                    <div class="max-h-72 overflow-y-auto border-t pt-1">
                      <label
                        v-for="d in centrosAZ"
                        :key="d.chave"
                        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="l.deptos.includes(d.chave)"
                          :data-centro="d.chave"
                          @change="alternarCentro(l, d.chave, $event)"
                        />
                        <span class="truncate">{{ d.nome }}</span>
                      </label>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <div v-else :title="textoCentros(l.deptos, '') || undefined" data-leitura="departamento">{{ textoCentros(l.deptos) }}</div>
            </td>
            <!-- Plataforma: várias; as que têm conta no departamento, A–Z. Inteira,
                 quebrando só entre os nomes (M-347). -->
            <td
              v-else-if="col.chave === 'plataforma'"
              class="px-2 py-1 text-xs text-left w-[150px] min-w-[150px] max-w-[150px]"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'plataformas'), 'cursor-pointer': podeEditar }"
              data-coluna="plataforma"
            >
              <PopoverRoot
                v-if="podeEditar"
                :open="menuAberto(l.id, 'plataformas')"
                @update:open="alternarMenu(l.id, 'plataformas', $event)"
              >
                <PopoverTrigger as-child>
                  <button
                    type="button"
                    class="block w-full text-left"
                    :class="{ 'text-muted-foreground': l.nova && !l.plataformas.length }"
                    :title="tituloPlataformas(l.plataformas)"
                    data-celula="plataformas"
                  >
                    <!-- M-828: só os símbolos (o nome no title de cada um e no sr-only); sem nenhuma, o texto de antes. -->
                    <template v-if="l.plataformas.length">
                      <span class="sr-only">{{ textoPlataformas(l.plataformas, '', l.deptos) }}</span>
                      <span class="inline-flex flex-wrap items-center gap-1 align-middle" aria-hidden="true" data-simbolos-plataforma>
                        <span
                          v-for="p in plataformasDaCelula(l.plataformas, l.deptos)"
                          :key="p.valor"
                          class="inline-flex"
                          :title="p.rotulo"
                          :data-simbolo-plataforma="p.valor"
                        ><PlataformaSimbolo :plataforma="p.valor" :tamanho="16" decorativo /></span>
                      </span>
                    </template>
                    <template v-else>{{ vazioDa(l) }}</template>
                  </button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    data-menu-celula="plataformas"
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-lg border bg-background p-2 text-xs shadow-lg"
                  >
                    <div class="flex h-6 items-center gap-2 px-1">
                      <button type="button" class="text-primary hover:underline" @click="marcarPlataformas(l, true)">Marcar todas</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" @click="marcarPlataformas(l, false)">Limpar</button>
                    </div>
                    <div class="max-h-72 overflow-y-auto border-t pt-1">
                      <label
                        v-for="o in opcoesPlataformaDa(l)"
                        :key="o.valor"
                        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="l.plataformas.includes(o.valor)"
                          :data-plataforma="o.valor"
                          @change="alternarPlataforma(l, o.valor)"
                        />
                        <span class="truncate">{{ o.rotulo }}</span>
                      </label>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <div v-else :title="tituloPlataformas(l.plataformas)" data-leitura="plataformas">
                <template v-if="l.plataformas.length">
                  <span class="sr-only">{{ textoPlataformas(l.plataformas, '', l.deptos) }}</span>
                  <span class="inline-flex flex-wrap items-center gap-1 align-middle" aria-hidden="true" data-simbolos-plataforma>
                    <span
                      v-for="p in plataformasDaCelula(l.plataformas, l.deptos)"
                      :key="p.valor"
                      class="inline-flex"
                      :title="p.rotulo"
                      :data-simbolo-plataforma="p.valor"
                    ><PlataformaSimbolo :plataforma="p.valor" :tamanho="16" decorativo /></span>
                  </span>
                </template>
                <template v-else>—</template>
              </div>
            </td>

            <!-- Conta: várias; só as das plataformas escolhidas, A–Z. Até 3 linhas e
                 "…"; inteira ao passar o mouse (M-347). -->
            <td
              v-else-if="col.chave === 'conta'"
              class="px-2 py-1 text-xs text-center w-[130px] min-w-[130px] max-w-[130px]"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'contas'), 'cursor-pointer': podeEditar }"
              data-coluna="conta"
            >
              <PopoverRoot
                v-if="podeEditar"
                :open="menuAberto(l.id, 'contas')"
                @update:open="alternarMenu(l.id, 'contas', $event)"
              >
                <PopoverTrigger as-child>
                  <button
                    type="button"
                    class="block w-full text-center"
                    :class="{ 'text-muted-foreground': l.nova && !l.contas.length }"
                    :title="tituloContas(l.plataformas, l.contas)"
                    data-celula="contas"
                  ><span class="line-clamp-3 [overflow-wrap:anywhere]">{{ textoContas(l.plataformas, l.contas, vazioDa(l), l.deptos) }}</span></button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    data-menu-celula="contas"
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-lg border bg-background p-2 text-xs shadow-lg"
                  >
                    <p class="px-1 pb-1 text-[11px] leading-snug text-muted-foreground" data-nota-contas>{{ notaContas(l.plataformas) }}</p>
                    <div class="flex h-6 items-center gap-2 px-1">
                      <button type="button" class="text-primary hover:underline" @click="marcarContas(l, true)">Marcar todas</button>
                      <span class="text-muted-foreground">·</span>
                      <button type="button" class="text-primary hover:underline" @click="marcarContas(l, false)">Limpar</button>
                    </div>
                    <!-- M-502: com mais de um centro na linha, separado por centro (o nome
                         como título: 11px, negrito, cinza, maiúsculas). -->
                    <div class="max-h-72 overflow-y-auto border-t pt-1">
                      <template v-for="g in gruposDeContas(l)" :key="g.chave">
                        <div
                          v-if="g.titulo"
                          class="flex h-6 items-center px-1 text-[11px] font-bold uppercase text-muted-foreground"
                          :data-grupo-contas="g.chave"
                        >{{ g.titulo }}</div>
                        <label
                          v-for="d in g.contas"
                          :key="d.conta.id"
                          class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                        >
                          <input
                            type="checkbox"
                            class="size-4 shrink-0 accent-primary"
                            :checked="l.contas.some((c) => c.id === d.conta.id)"
                            :data-conta="d.conta.id"
                            @change="alternarConta(l, d.conta.id)"
                          />
                          <span class="truncate">{{ d.rotulo }}</span>
                        </label>
                      </template>
                    </div>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <div v-else class="line-clamp-3 [overflow-wrap:anywhere]" :title="tituloContas(l.plataformas, l.contas)" data-leitura="contas">{{ textoContas(l.plataformas, l.contas, '—', l.deptos) }}</div>
            </td>

            <!-- Tarefa (M-347): inteira, à esquerda; o nome em negrito e um item por
                 linha ("1. ativar…"), a continuação recuada no texto do item (só na
                 tela: o texto gravado não muda). Sempre como texto, nunca HTML.
                 Editar e a nova: caixa de várias linhas que cresce com o texto. -->
            <td
              v-else-if="col.chave === 'tarefa'"
              class="w-full min-w-[240px] px-2 py-2 text-xs leading-[18px] text-left"
              :class="{
                'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'tarefa'),
                'cursor-pointer': podeEditar && !l.nova,
              }"
              data-coluna="tarefa"
              @click="abrirTarefa(l)"
            >
              <!-- M-573: a coluna da lixeira saiu; o ✓ (salva só com tudo preenchido) e o ✕ da
                   linha nova ficam aqui, ao lado da caixa. -->
              <div v-if="l.nova" class="flex items-start gap-0.5">
                <textarea
                  id="nova-tarefa"
                  v-model="nova.tarefa"
                  rows="1"
                  placeholder="Descreva a tarefa"
                  class="block w-full min-w-0 flex-1 resize-none overflow-hidden rounded border bg-background px-1.5 py-1 text-xs leading-[18px]"
                  data-campo="nova-tarefa"
                  @input="crescer"
                  @keydown.enter="enterNaNova"
                  @keydown.escape.prevent="fecharNova"
                />
                <button
                  type="button"
                  class="mt-0.5 p-1 text-emerald-600 hover:bg-emerald-50 rounded disabled:opacity-40"
                  :disabled="!novaCompleta || salvandoNova"
                  title="Salvar"
                  data-acao="salvar-tarefa"
                  @click="salvarNova"
                >
                  <Loader2 v-if="salvandoNova" class="h-3 w-3 animate-spin" />
                  <Check v-else class="h-3 w-3" />
                </button>
                <button
                  type="button"
                  class="mt-0.5 p-1 text-destructive hover:bg-destructive/10 rounded"
                  title="Desistir"
                  data-acao="desistir-tarefa"
                  @click="fecharNova"
                >
                  <X class="h-3 w-3" />
                </button>
              </div>
              <textarea
                v-else-if="editandoTarefa === l.id"
                :ref="guardarCampoTarefa"
                v-model="valorTarefa"
                rows="1"
                class="block w-full resize-none overflow-hidden rounded border bg-background px-1.5 py-1 text-xs leading-[18px] outline-none"
                data-campo="tarefa"
                @input="crescer"
                @blur="gravarTarefa"
                @keydown.enter="enterNaTarefa"
                @keydown.escape.prevent="cancelarTarefa"
              />
              <div v-else-if="!partesDaTarefa(l.tarefa).length" data-texto-tarefa>—</div>
              <div v-else class="[overflow-wrap:anywhere]" data-texto-tarefa>
                <div
                  v-for="(p, i) in partesDaTarefa(l.tarefa)"
                  :key="i"
                  :class="p.tipo === 'item' ? 'flex' : p.tipo === 'nome' ? 'font-bold' : ''"
                  :data-parte-tarefa="p.tipo"
                >
                  <template v-if="p.tipo === 'item'"><span class="shrink-0 whitespace-pre">{{ p.numero }}. </span><span class="min-w-0">{{ p.texto }}</span></template>
                  <template v-else>{{ p.texto }}</template>
                </div>
              </div>
            </td>

            <!-- Frequência: uma escolha + "Fazer aos finais de semana". M-349: sem 12x e
                 24x (a gravada com elas aparece só no menu dela); com a chave
                 dia_da_semana do servidor, "1x por semana" no alto e os dias abaixo dela
                 (recuados, em duas colunas); na semanal, sem o fim de semana. A célula
                 não cita mais o fim de semana. -->
            <td
              v-else-if="col.chave === 'frequencia'"
              class="px-2 py-1 text-xs text-center w-[215px] min-w-[215px] max-w-[215px]"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'frequencia'), 'cursor-pointer': podeEditar }"
              data-coluna="frequencia"
            >
              <PopoverRoot
                v-if="podeEditar"
                :open="menuAberto(l.id, 'frequencia')"
                @update:open="alternarMenu(l.id, 'frequencia', $event)"
              >
                <PopoverTrigger as-child>
                  <button
                    type="button"
                    class="block w-full truncate text-center"
                    :class="{ 'text-muted-foreground': l.nova && !l.vezes }"
                    :title="textoFrequencia(l.vezes, l.dia, '') || undefined"
                    data-celula="frequencia"
                  >{{ textoFrequencia(l.vezes, l.dia, vazioDa(l)) }}</button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    data-menu-celula="frequencia"
                    class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-lg border bg-background p-2 text-xs shadow-lg"
                  >
                    <p class="px-1 pb-1 text-[11px] leading-snug text-muted-foreground" data-nota-frequencia>{{ notaFrequencia }}</p>
                    <div class="border-t pt-1">
                      <template v-if="temDiaDaSemana">
                        <label class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                          <input
                            type="checkbox"
                            class="size-4 shrink-0 accent-primary"
                            :checked="ehSemanal(l.dia)"
                            data-frequencia="semanal"
                            @change="escolherSemanal(l, $event)"
                          />
                          <span>1x por semana</span>
                          <span class="ml-auto text-muted-foreground">às 09:00</span>
                        </label>
                        <div v-if="ehSemanal(l.dia)" class="grid grid-cols-2 pl-4" data-dias-semana>
                          <label
                            v-for="(nome, i) in DIAS_DA_SEMANA"
                            :key="i"
                            class="flex h-6 cursor-pointer items-center gap-1.5 rounded px-1 hover:bg-muted/50"
                          >
                            <input
                              type="checkbox"
                              class="size-4 shrink-0 accent-primary"
                              :checked="l.dia === i"
                              :data-dia="i"
                              @change="escolherDia(l, i, $event)"
                            />
                            <span class="whitespace-nowrap">{{ nome }}</span>
                          </label>
                        </div>
                      </template>
                      <label
                        v-for="v in vezesDoMenu(l)"
                        :key="v"
                        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="vezesMarcada(l, v)"
                          :data-vezes="v"
                          @change="escolherVezes(l, v, $event)"
                        />
                        <span>{{ v }}x ao dia</span>
                        <span class="ml-auto text-muted-foreground">{{ detalheVezes(v) }}</span>
                      </label>
                    </div>
                    <template v-if="!ehSemanal(l.dia)">
                      <div class="my-1 border-t" />
                      <label class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="l.fimDeSemana"
                          data-campo="fim-de-semana"
                          @change="alternarFimDeSemana(l)"
                        />
                        <span>Fazer aos finais de semana</span>
                      </label>
                    </template>
                    <p v-if="rodapeFrequencia(l)" class="mt-1 border-t px-1 pt-1 text-[11px] leading-snug text-muted-foreground" data-rodape-frequencia>{{ rodapeFrequencia(l) }}</p>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <div v-else class="truncate" :title="textoFrequencia(l.vezes, l.dia, '') || undefined">{{ textoFrequencia(l.vezes, l.dia) }}</div>
            </td>

            <!-- Observação (M-505, 05/12/2026; antes Cobrança, depois Informativo): duas linhas à
                 esquerda, sem quebrar — "Cobrança: X" e "Informativo: Y", o rótulo em cinza e o
                 valor em preto; texto simples, sem seta. O menu tem um bloco para cada (COBRANÇA:
                 Nenhuma, Plataforma, Pelo Threema: Equipes e os usuários; INFORMATIVO: Nenhum, Pelo
                 Threema: Equipes e os usuários), uma escolha por bloco: a marcada não desmarca; para
                 tirar, "Nenhuma" ou "Nenhum". O rodapé das equipes continua. -->
            <td
              v-else-if="col.chave === 'cobranca'"
              class="px-2 py-1 text-xs text-left w-[190px] min-w-[190px] max-w-[190px]"
              :class="{ 'bg-emerald-50 dark:bg-emerald-900/20': estaVerde(l.id, 'cobranca'), 'cursor-pointer': podeEditar }"
              data-coluna="cobranca"
            >
              <PopoverRoot
                v-if="podeEditar"
                :open="menuAberto(l.id, 'cobranca')"
                @update:open="alternarMenu(l.id, 'cobranca', $event)"
              >
                <PopoverTrigger as-child>
                  <button
                    type="button"
                    class="block w-full text-left"
                    :title="tituloObservacao(l)"
                    data-celula="cobranca"
                  ><span v-if="!ehMkt" class="block truncate" data-observacao="cobranca"><span class="text-muted-foreground">Cobrança:</span> <span :class="{ 'text-muted-foreground': l.nova && !l.cobrancaTipo }">{{ linhasObservacao(l).cobranca }}</span></span><span class="block truncate" data-observacao="informativo"><span class="text-muted-foreground">Informativo:</span> <span>{{ linhasObservacao(l).informativo }}</span></span></button>
                </PopoverTrigger>
                <PopoverPortal>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    :side-offset="4"
                    :collision-padding="8"
                    data-menu-celula="cobranca"
                    class="z-[70] flex w-64 max-w-[calc(100vw-16px)] max-h-[var(--reka-popover-content-available-height)] flex-col overflow-y-auto rounded-lg border bg-background p-2 text-xs shadow-lg"
                  >
                    <!-- M-505 (revisão, 05/12/2026): com os dois blocos o menu passa da altura da tela
                         (10 usuários = uns 880px) e o reka-ui não empurra nem encolhe o menu na vertical:
                         sem limite, um pedaço ficava fora da tela, sem rolar. Agora o menu inteiro cabe no
                         espaço livre do lado em que abre (a variável do reka-ui, como em store-info.vue):
                         a nota e o rodapé ficam sempre à vista e só a lista dos dois blocos encolhe e rola
                         (no mínimo 3 linhas; se nem isso couber, o menu inteiro rola). -->
                    <p class="shrink-0 px-1 pb-1 text-[11px] leading-snug text-muted-foreground" data-nota-cobranca>{{ NOTA_OBSERVACAO }}</p>
                    <div class="min-h-[72px] max-h-[60vh] overflow-y-auto border-t pt-1" data-lista-observacao>
                      <!-- COBRANÇA (título de grupo como o do menu Contas da M-502). M-722: a Marketing não
                           tem (só o bloco do Informativo, sem Equipes). M-728: a Contas tem, sem a Plataforma e
                           sem Equipes (Nenhuma ou um usuário); no Informativo também sem Equipes, e sem o rodapé. -->
                      <template v-if="!ehMkt">
                      <div class="flex h-6 items-center px-1 text-[11px] font-bold uppercase text-muted-foreground" data-grupo-observacao="cobranca">Cobrança</div>
                      <label class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="cobrancaMarcada(l, 'nenhuma')"
                          data-cobranca="nenhuma"
                          @change="escolherCobranca(l, 'nenhuma', null, $event)"
                        />
                        <span>Nenhuma</span>
                      </label>
                      <label v-if="!comoContas" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="cobrancaMarcada(l, 'plataforma')"
                          data-cobranca="plataforma"
                          @change="escolherCobranca(l, 'plataforma', null, $event)"
                        />
                        <span>Plataforma</span>
                      </label>
                      <div class="flex h-6 items-center px-1 text-[11px] text-muted-foreground">Pelo Threema</div>
                      <label v-if="!comoContas" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="cobrancaMarcada(l, 'equipe')"
                          data-cobranca="equipe"
                          @change="escolherCobranca(l, 'equipe', null, $event)"
                        />
                        <span>Equipes</span>
                      </label>
                      <label
                        v-for="u in usuariosAZ"
                        :key="u.id"
                        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="cobrancaMarcada(l, 'usuario', u)"
                          :data-cobranca-usuario="u.id"
                          @change="escolherCobranca(l, 'usuario', u, $event)"
                        />
                        <span class="truncate">{{ u.nome }}</span>
                      </label>
                      <div class="my-1 border-t" />
                      </template>
                      <!-- INFORMATIVO: quem só recebe o aviso pelo Threema, sem cobrança. -->
                      <div class="flex h-6 items-center px-1 text-[11px] font-bold uppercase text-muted-foreground" data-grupo-observacao="informativo">Informativo</div>
                      <label class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="informativoMarcado(l, 'nenhum')"
                          data-informativo="nenhum"
                          @change="escolherInformativo(l, 'nenhum', null, $event)"
                        />
                        <span>Nenhum</span>
                      </label>
                      <div class="flex h-6 items-center px-1 text-[11px] text-muted-foreground">Pelo Threema</div>
                      <label v-if="!semCentro" class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50">
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="informativoMarcado(l, 'equipe')"
                          data-informativo="equipe"
                          @change="escolherInformativo(l, 'equipe', null, $event)"
                        />
                        <span>Equipes</span>
                      </label>
                      <label
                        v-for="u in usuariosAZ"
                        :key="u.id"
                        class="flex h-6 cursor-pointer items-center gap-2 rounded px-1 hover:bg-muted/50"
                      >
                        <input
                          type="checkbox"
                          class="size-4 shrink-0 accent-primary"
                          :checked="informativoMarcado(l, 'usuario', u)"
                          :data-informativo-usuario="u.id"
                          @change="escolherInformativo(l, 'usuario', u, $event)"
                        />
                        <span class="truncate">{{ u.nome }}</span>
                      </label>
                    </div>
                    <p v-if="!semCentro" class="mt-1 shrink-0 border-t px-1 pt-1 text-[11px] leading-snug text-muted-foreground" data-rodape-cobranca>{{ rodapeCobranca }}</p>
                  </PopoverContent>
                </PopoverPortal>
              </PopoverRoot>
              <div v-else :title="tituloObservacao(l)" data-leitura="cobranca"><span v-if="!ehMkt" class="block truncate" data-observacao="cobranca"><span class="text-muted-foreground">Cobrança:</span> <span>{{ linhasObservacao(l).cobranca }}</span></span><span class="block truncate" data-observacao="informativo"><span class="text-muted-foreground">Informativo:</span> <span>{{ linhasObservacao(l).informativo }}</span></span></div>
            </td>
            </template>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
