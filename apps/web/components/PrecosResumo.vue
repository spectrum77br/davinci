<script setup lang="ts">
// Tabela de Preços › Resumo (M-222, 01/12/2026; prévia 67 aprovada em 01/12).
// Uma linha por conta em cada execução das Tarefas (o servidor grava no
// disparo: GET /api/pricing/resumo, M-221). O [tab].vue chama este componente
// na sub-aba /pricing/resumo, com o departamento aberto (?dept=).
//
// Barra: Plataforma | Contas | Equipes | Data | Layout | Excel | Atualizar …
// à direita "N linha(s)". Plataforma, Contas e Equipes como na aba Contas
// (guardam o DESMARCADO; "Marcar todas · Limpar"; A–Z) e filtram na tela; a
// Data vai ao servidor como de/ate (dias de Brasília) e o Erro do Layout, só
// com uma das duas opções, como erro=true/false (o servidor corta nas linhas
// mais novas: com o filtro só lá, a linha com erro mais antiga sumiria atrás
// das sem erro). A busca é pelo slug do ?dept= (departamento): quem vê a
// Tabela de Preços sem a permissão segmentos não tem o id da raiz.
//
// Layout: Resumo, Erro (com "Filtrar": Não / Sim) e Melhoria, no molde do
// Layout da sub-aba Tabela de Preços (M-195/M-196). As colunas ficam lembradas
// neste navegador; o filtro NÃO: a tela sempre abre com Erro = Sim ("Não"
// desmarcado → "Filtro ligado" e o Layout cheio na cor do tema), e trocar de
// departamento volta para Erro = Sim (zerarFiltrosResumo, o zerar daqui; não é
// o zerarFiltrosLinhas da Tabela).
//
// Melhoria: linha com erro e sem melhoria mostra "Escreva a melhoria" (cinza);
// clique abre o campo; Enter ou sair grava (PATCH /resumo/{id}/melhoria);
// Esc desiste. Quem vê a linha escreve e edita (a cerca é do servidor).
// Linha sem erro: "—", sem campo.
//
// Visual da sub-aba Tabela de Preços (M-198): cabeçalho branco de 24px com
// 11px/600; linhas de 34px só com o traço de cima; 12px; sem linhas verticais
// e sem linhas de grupo.
//
// 04/12/2026 (pedido do Marco): o Resumo subiu com as Tarefas para a linha dos
// departamentos (ao lado de Faturamento) e deixou de ser de um departamento só:
// com `departamentos` a tela lê o resumo de cada um (a mesma rota, uma leitura
// por departamento, com a mesma Data e o mesmo Erro) e mostra todas as linhas
// juntas, com o filtro Departamento ▾ (guarda o DESMARCADO, como os outros) e
// a coluna Departamento. As linhas são as mesmas de antes — nada some e nada
// soma diferente; só deixaram de ficar separadas por botão. Sem
// `departamentos`, um só (segmentId/departamento/departamentoNome), como era.
//
// 04/12/2026 (pedido do Marco): clicar na linha ABRE, embaixo dela, a Tarefa, o
// Resumo, o detalhe do erro e a Melhoria por inteiro (com quem escreveu e
// quando) — na linha eles ficam cortados com "…". Clicar de novo fecha; várias
// podem ficar abertas. O clique na Melhoria de linha com erro continua abrindo
// o campo e também abre a linha (para ler tudo enquanto escreve).
//
// M-718 (10/12/2026, Prévia 132): o mesmo componente é a sub-aba Resumo dos Gerentes das outras
// telas (o Estoque primeiro), com `area`: só as linhas das tarefas da área (?area= na leitura; a
// Vendas, sem `area`, lê como antes). `vazio`: a frase da tabela sem linhas do Gerente da área (a
// Vendas não tem). O Layout de cada área fica guardado à parte neste navegador.
//
// M-721 (10/12/2026, Prévia 134; pedido do dono): o Layout ▾ lista as 9 colunas (Centro de custo,
// Plataforma, Conta, Equipe, Tarefa, Data e hora, Resumo, Erro, Melhoria), todas com a caixinha e o
// "Filtrar" (molde: Layout da Compras › Compras). As 6 primeiras ficam paradas (só Resumo, Erro e
// Melhoria trocam de lugar, como antes). Centro de custo, Plataforma, Conta e Equipe usam o MESMO
// filtro dos botões da barra; o Erro, o de hoje (abre em Sim, vai ao servidor); Tarefa pelo título (o
// 1º item); Data e hora por dia (das linhas que vieram: a Data da barra continua mandando o período);
// Resumo e Melhoria pelo texto ("Buscar…") e pelo vazio. Nenhum filtro fica guardado (só as colunas,
// nas mesmas chaves). O Excel sai com o filtrado e o visível.
// M-722 (10/12/2026, Prévia 134; pedido do dono): o Resumo do Gerente da Marketing (`area="marketing"`):
// a barra é Marcas ▾ | Redes sociais ▾ | Equipes ▾ | Data ▾ | Layout ▾ | Excel | Atualizar … "N linha(s)"
// e as colunas, Marcas, Redes sociais, Equipe, Tarefa, Data e hora, Resumo, Erro e Melhoria (Equipes e
// Equipe ficam mesmo vazios). A leitura é sem centro (?area=marketing); as marcas e as redes de cada
// linha vêm do servidor (as da tarefa, de hoje). Marcas ▾ e Redes sociais ▾ são os "Filtrar" das
// colunas. Nada grava no Resumo da Marketing ainda: ele nasce vazio. A Vendas não muda (`ehMkt` falso).
// M-728 (10/12/2026; pedido do dono): o Resumo do Gerente da Contas (`area="contas"`), no molde da
// Marketing (`semCentro`: uma leitura só, ?area=contas, sem o centro da Vendas): a barra é Centro de
// custo ▾ | Agente ▾ | Equipes ▾ | Data ▾ | Layout ▾ | Excel | Atualizar … "N linha(s)" e as colunas,
// Centro de custo, Agente, Equipe, Tarefa, Data e hora, Resumo, Erro e Melhoria (sem Plataforma e
// Conta). O Centro de custo (os do cadastro de centros, por linha) e o Agente ("Todos", "Fornecedores",
// "Clientes" ou os nomes) vêm do servidor com cada linha (os da tarefa, de hoje); Centro de custo ▾ e
// Agente ▾ são os "Filtrar" das colunas, pelo texto da célula. O Resumo da Contas nasce vazio.
// Vendas e Marketing não mudam (`ehContas` falso).
// M-801 (11/12/2026): o Resumo do Gerente da Valuation e o da Compras, como o da Contas sem o Centro de
// custo e sem o Agente: a barra é Equipes ▾ | Data ▾ | Layout ▾ | Excel | Atualizar e as colunas, Equipe,
// Tarefa, Data e hora, Resumo, Erro e Melhoria. Nasce vazio (nada grava nele).
// M-828 (13/12/2026, pedido do dono; vale em todas as abas Gerente, que usam este componente):
//  - Plataforma = só o SÍMBOLO (PlataformaSimbolo), com o nome ao passar o mouse (e sr-only). Filtros e
//    Excel continuam pelo nome.
//  - Tarefa = só o título (o 1º item, tituloDaTarefa), numa coluna estreita (o texto inteiro no title e
//    na linha aberta; o Excel continua com o texto inteiro).
//  - O cabeçalho "Resumo" passa a se chamar "Erro" (o conteúdo é o mesmo campo `resumo`; a chave do Layout
//    continua 'resumo', então o Layout guardado vale igual, com Visualizar e Filtrar).
//  - A coluna Erro de antes (Sim/Não, campo `erro`) sai da tela, do Layout e do Excel. A leitura NÃO
//    muda: a tela continua abrindo com Erro = Sim e mandando erro=true (filtrosLinhas/erroDaBusca), só
//    que sem o "Filtrar" dele no Layout. A chave 'erro' guardada no navegador é ignorada.
//  - Melhoria: o campo digitado na própria linha ("orientação ao gerente…"), em qualquer linha, com o
//    campo NOVO `melhoria_equipe` (o `melhoria` antigo sai da tela); grava ao sair / Enter (PATCH
//    /resumo/{id}/melhoria-equipe; vazio = limpa), Esc desfaz; no erro do servidor, o aviso e o texto
//    digitado ficam (molde: as anotações da aba Contas da Tabela de Preços). Só o administrador grava.
//  - Excluir em massa (peça comum M-550: useSelecaoLote + SelecaoLoteBarra/Caixa/Resultado, como a
//    sub-aba Tarefas): caixinha em cada linha e no cabeçalho; à direita, "Selecionar todos" (as linhas
//    da tela com o filtro de agora), a lixeira e "N linhas · N selecionadas". A lixeira manda SÓ os ids
//    marcados (POST /resumo/excluir-varios {ids}), sempre depois da janela "Excluir N linhas do Resumo?".
import { computed, onMounted, ref, watch } from 'vue'
import { AlertCircle, ChevronDown, Download, RefreshCw, Search } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { isoToday } from '~/lib/date'
import { gerarXlsx, TIPO_XLSX, type CelulaPlanilha } from '~/lib/planilhaXlsx'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { usePlataformas } from '~/composables/usePlataformas'
import { numeroLote, useSelecaoLote, type RespostaLote } from '~/composables/useSelecaoLote'
import { plataformasVendas } from '~/lib/plataformasVendas'

type DepartamentoDoResumo = { slug: string; nome: string; segmentId: string }
const props = defineProps<{
  segmentId?: string
  departamentoNome?: string
  departamento?: string
  departamentos?: DepartamentoDoResumo[]
  // M-718: a área do Gerente ('estoque'…); sem ela (ou 'vendas'), a Vendas, como antes.
  area?: string
  // M-718: a frase da tabela sem linhas (sem ela, a tabela vazia de antes).
  vazio?: string
}>()
// M-718: a área na leitura (só fora da Vendas) e o Layout guardado de cada área.
const areaDaTela = props.area && props.area !== 'vendas' ? props.area : ''
const PREFIXO_GUARDADO = areaDaTela ? `gerente.${areaDaTela}.resumo` : 'precos.resumo'
// M-722: a área sem centro de custo (Marcas e Redes sociais no lugar de Plataforma e Conta).
const ehMkt = areaDaTela === 'marketing'
// M-728: a Contas (Centro de custo e Agente no lugar de Plataforma e Conta). Ela e a Marketing não
// têm o centro da Vendas (os departamentos): `semCentro`.
const ehContas = areaDaTela === 'contas'
// M-801: a Valuation e a Compras também não têm o centro da Vendas (nem marcas, redes, centro do
// cadastro ou Agente): a lista sem centro (AREAS_SEM_CENTRO_WEB de lib/gerentes.ts, por extenso).
const ehSoTarefa = areaDaTela === 'valuation' || areaDaTela === 'compras' || areaDaTela === 'juridico'
const semCentro = ehMkt || ehContas || ehSoTarefa

// Os departamentos da tela: a lista de `departamentos` ou, sem ela, o único de
// segmentId/departamento. A chave é o slug (ou, sem ele, o id da raiz).
type Depto = { chave: string; slug: string; nome: string; segmentId: string }
const deptos = computed<Depto[]>(() => {
  // M-722: a Marketing não tem centro — um só "departamento" vazio (a leitura vai sem ele). M-728: a
  // Contas também (a chave é a área).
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
function nomeDoDepto(chave: string | undefined): string {
  return deptos.value.find((d) => d.chave === chave)?.nome ?? ''
}

const { api } = useApi()
const toast = useToasts()

// Uma linha do Resumo (M-221). Plataforma, conta, equipe e tarefa são a foto
// gravada no disparo. `equipes` (M-931): o número gravado e o Nome de hoje de
// Cadastros › Venda › Equipe (null = equipe excluída); o `equipe` (texto) a tela não usa mais.
type ResumoOut = {
  id: string
  // De qual departamento da tela a linha veio (a chave de `deptos`; posta aqui na leitura).
  depto?: string
  lote_id: string
  tarefa_id: string | null
  conta_id: string | null
  plataforma: string
  conta: string
  equipe: string | null
  equipes?: { numero: number; nome: string | null }[]
  tarefa: string
  executada_em: string
  modo: string
  resumo: string | null
  erro: boolean
  erro_detalhe: string | null
  melhoria: string | null
  melhoria_por_nome: string | null
  melhoria_em: string | null
  // M-828: a orientação ao gerente, digitada na linha (o campo novo; o `melhoria` de cima sai da tela).
  melhoria_equipe?: string | null
  melhoria_equipe_por_nome?: string | null
  melhoria_equipe_em?: string | null
  // M-722 (Marketing): as marcas (nomes) e as redes (códigos) da tarefa da linha.
  marcas?: string[]
  redes?: string[]
  // M-728 (Contas): os centros de custo da tarefa da linha (nomes com ", ") e o Agente ("Todos",
  // "Fornecedores", "Clientes" ou os nomes); null sem nenhum.
  centro_custo?: string | null
  agente?: string | null
}
type ResumoLista = { linhas: ResumoOut[]; cortado: boolean }

// M-769 (11/12/2026): o nome da plataforma é o do cadastro de Plataforma (M-756), pela troca da
// Vendas (lib/plataformasVendas.ts: 'mercadolivre' → o nome do ml), o mesmo da Tabela de Preços.
const { nomeNaVendas } = plataformasVendas(usePlataformas())
function rotuloPlataforma(p: string): string {
  return nomeNaVendas(p)
}
// M-722: as redes sociais da Marketing, na ordem das colunas (o espelho de lib/redesSociais.ts).
const REDES_DA_MARKETING: { valor: string; rotulo: string }[] = [
  { valor: 'instagram', rotulo: 'Instagram' },
  { valor: 'facebook', rotulo: 'Facebook' },
  { valor: 'twitter', rotulo: 'X (Twitter)' },
  { valor: 'tiktok', rotulo: 'TikTok' },
  { valor: 'youtube', rotulo: 'YouTube' },
  { valor: 'shopee', rotulo: 'Shopee Vídeo' },
]
function rotuloRede(r: string): string {
  return REDES_DA_MARKETING.find((o) => o.valor === r)?.rotulo ?? r
}
function posicaoRede(r: string): number {
  const i = REDES_DA_MARKETING.findIndex((o) => o.valor === r)
  return i < 0 ? REDES_DA_MARKETING.length : i
}
// A célula: as marcas A–Z e as redes na ordem das colunas, com vírgula ("—" sem nenhuma).
function textoMarcas(l: ResumoOut): string {
  const lista = (l.marcas ?? []).slice().sort(compararAZ)
  return lista.length ? lista.join(', ') : '—'
}
function textoRedes(l: ResumoOut): string {
  const lista = [...new Set(l.redes ?? [])].sort((a, b) => posicaoRede(a) - posicaoRede(b))
  return lista.length ? lista.map(rotuloRede).join(', ') : '—'
}
function compararAZ(a: string, b: string): number {
  return a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })
}
// M-728 (Contas): a célula é o texto que veio do servidor ("—" sem nenhum).
function textoCentro(l: ResumoOut): string {
  return (l.centro_custo || '').trim() || '—'
}
function textoAgente(l: ResumoOut): string {
  return (l.agente || '').trim() || '—'
}

// ---------------------------------------------------------------- Data e hora
// "01/12/2026 13:24", no horário de Brasília (qualquer fuso do navegador).
const FORMATO_DATA_HORA = new Intl.DateTimeFormat('pt-BR', {
  timeZone: 'America/Sao_Paulo',
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})
function textoDataHora(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  const p: Record<string, string> = {}
  for (const parte of FORMATO_DATA_HORA.formatToParts(d)) p[parte.type] = parte.value
  return `${p.day}/${p.month}/${p.year} ${p.hour}:${p.minute}`
}

// Equipe como na aba Contas (M-931): os nomes em A–Z, com o número pelo valor ("Equipe 1 / Equipe 2").
// As excluídas do cadastro são um "—" só, no fim ("Equipe 2 / —"); sem equipe, "—".
function textoEquipe(l: Pick<ResumoOut, 'equipes'>): string {
  const eq = l.equipes ?? []
  const nomes = eq.flatMap((e) => (e.nome ? [e.nome] : []))
    .sort((x, y) => x.localeCompare(y, 'pt-BR', { numeric: true, sensitivity: 'base' }))
  return (nomes.length < eq.length ? [...nomes, '—'] : nomes).join(' / ') || '—'
}

// ---------------------------------------------------------------- ordem
// Mais novas primeiro; no mesmo disparo (lote), plataforma e conta A–Z. A
// hora do lote é a mais nova das linhas dele: as contas do mesmo disparo
// ficam juntas mesmo com segundos de diferença entre elas.
function ordenarLinhas(linhas: ResumoOut[]): ResumoOut[] {
  const horaDoLote = new Map<string, number>()
  for (const l of linhas) {
    const t = Date.parse(l.executada_em) || 0
    if (t > (horaDoLote.get(l.lote_id) ?? -Infinity)) horaDoLote.set(l.lote_id, t)
  }
  return linhas.slice().sort((a, b) =>
    (horaDoLote.get(b.lote_id) ?? 0) - (horaDoLote.get(a.lote_id) ?? 0)
    || compararAZ(String(a.lote_id), String(b.lote_id))
    || compararAZ(rotuloPlataforma(a.plataforma), rotuloPlataforma(b.plataforma))
    || compararAZ(a.conta || '', b.conta || ''),
  )
}

// ---------------------------------------------------------------- Plataforma ▾ · Contas ▾ · Equipes ▾
// Como na aba Contas (M-9/M-51): guardam o que está DESMARCADO; vazio = tudo
// marcado = sem filtro. As opções saem das linhas que vieram do servidor.
const SEM_EQUIPE = 'sem'
// A equipe da linha saiu do cadastro (M-931): o número não tem mais nome.
const EQUIPE_EXCLUIDA = 'excluida'
type Opcao = { valor: string; rotulo: string }

function chaveConta(nome: string | null | undefined): string {
  return (nome || '').trim().toLocaleLowerCase('pt-BR')
}

// As chaves da linha no Equipes ▾: o número de cada equipe do cadastro, 'excluida' (uma só, para
// as que saíram dele) ou 'sem'.
function chavesEquipe(l: Pick<ResumoOut, 'equipes'>): string[] {
  const eq = l.equipes ?? []
  const chaves = eq.filter((e) => e.nome).map((e) => String(e.numero))
  if (chaves.length < eq.length) chaves.push(EQUIPE_EXCLUIDA)
  return chaves.length ? chaves : [SEM_EQUIPE]
}

function opcoesPlataforma(linhas: ResumoOut[]): Opcao[] {
  const valores = new Set<string>()
  for (const l of linhas) valores.add(l.plataforma)
  return [...valores]
    .map((valor) => ({ valor, rotulo: rotuloPlataforma(valor) }))
    .sort((a, b) => compararAZ(a.rotulo, b.rotulo))
}

// Pelo nome da conta, sem repetir ("atlas" vale para a atlas de todas as plataformas).
function opcoesContas(linhas: ResumoOut[]): Opcao[] {
  const porChave = new Map<string, string>()
  for (const l of linhas) {
    const chave = chaveConta(l.conta)
    if (!porChave.has(chave)) porChave.set(chave, (l.conta || '').trim())
  }
  return [...porChave].map(([valor, rotulo]) => ({ valor, rotulo })).sort((a, b) => compararAZ(a.rotulo, b.rotulo))
}

// Equipes pelo Nome em A–Z e, no fim, "—" (as excluídas) e "Sem equipe" (como na aba Contas).
function opcoesEquipe(linhas: ResumoOut[]): Opcao[] {
  const nomes = new Map<string, string>()
  let excluida = false
  let semEquipe = false
  for (const l of linhas) {
    for (const e of l.equipes ?? []) if (e.nome) nomes.set(String(e.numero), e.nome)
    for (const k of chavesEquipe(l)) {
      if (k === SEM_EQUIPE) semEquipe = true
      else if (k === EQUIPE_EXCLUIDA) excluida = true
    }
  }
  const out = [...nomes]
    .map(([valor, rotulo]) => ({ valor, rotulo }))
    .sort((a, b) => a.rotulo.localeCompare(b.rotulo, 'pt-BR', { numeric: true, sensitivity: 'base' }))
  if (excluida) out.push({ valor: EQUIPE_EXCLUIDA, rotulo: '—' })
  if (semEquipe) out.push({ valor: SEM_EQUIPE, rotulo: 'Sem equipe' })
  return out
}

// ---------------------------------------------------------------- Layout ▾
// Resumo, Erro (com "Filtrar") e Melhoria: as três podem sair da tela.
// M-479 (04/12/2026): na ordem de fábrica (a do "Ordem original"). Arrastando a linha no
// Layout ▾ (peça comum, M-470), elas trocam de lugar entre si; as 6 primeiras colunas da
// tabela ficam paradas. Marcar e desmarcar não mexem na ordem.
// M-721: as 6 primeiras (paradas, na ordem da tabela) também entram, com caixinha e Filtrar.
type ColunaFixa = 'departamento' | 'plataforma' | 'conta' | 'equipe' | 'tarefa' | 'data' | 'marcas' | 'redes' | 'centro' | 'agente'
// M-828 (13/12/2026): a coluna Erro (Sim/Não) saiu do Layout; o "Resumo" de antes se chama "Erro" (a
// chave continua 'resumo': o Layout guardado vale igual). O filtro 'erro' continua (só por dentro: a
// leitura com erro=true de sempre), fora das colunas.
type ColunaDaOrdem = 'melhoria' | 'resumo'
type ColunaResumo = ColunaFixa | ColunaDaOrdem
type FiltroResumo = ColunaResumo | 'erro'
type ItemLayout = { chave: ColunaDaOrdem; rotulo: string; filtro: FiltroResumo | null }
const ITENS_LAYOUT: ItemLayout[] = [
  { chave: 'resumo', rotulo: 'Erro', filtro: 'resumo' },
  { chave: 'melhoria', rotulo: 'Melhoria', filtro: 'melhoria' },
]
// M-722: a Marketing tem as suas 5 primeiras (Marcas, Redes sociais, Equipe, Tarefa, Data e hora).
// M-728: a Contas, as dela (Centro de custo, Agente, Equipe, Tarefa, Data e hora).
const COLUNAS_FIXAS: { chave: ColunaFixa; rotulo: string }[] = ehMkt
  ? [
      { chave: 'marcas', rotulo: 'Marcas' },
      { chave: 'redes', rotulo: 'Redes sociais' },
      { chave: 'equipe', rotulo: 'Equipe' },
      { chave: 'tarefa', rotulo: 'Tarefa' },
      { chave: 'data', rotulo: 'Data e hora' },
    ]
  : ehContas
  ? [
      { chave: 'centro', rotulo: 'Centro de custo' },
      { chave: 'agente', rotulo: 'Agente' },
      { chave: 'equipe', rotulo: 'Equipe' },
      { chave: 'tarefa', rotulo: 'Tarefa' },
      { chave: 'data', rotulo: 'Data e hora' },
    ]
  : semCentro
  // M-801: a Valuation e a Compras (sem Plataforma e Conta, sem Centro de custo e Agente).
  ? [
      { chave: 'equipe', rotulo: 'Equipe' },
      { chave: 'tarefa', rotulo: 'Tarefa' },
      { chave: 'data', rotulo: 'Data e hora' },
    ]
  : [
      { chave: 'departamento', rotulo: 'Centro de custo' },
      { chave: 'plataforma', rotulo: 'Plataforma' },
      { chave: 'conta', rotulo: 'Conta' },
      { chave: 'equipe', rotulo: 'Equipe' },
      { chave: 'tarefa', rotulo: 'Tarefa' },
      { chave: 'data', rotulo: 'Data e hora' },
    ]
// No menu e na tabela: o Centro de custo só com mais de um na tela (como antes).
const fixasNoLayout = computed(() => COLUNAS_FIXAS.filter((c) => c.chave !== 'departamento' || variosDeptos.value))
const CHAVE_COLUNAS_ORDEM = `${PREFIXO_GUARDADO}.colunasOrdem`
const {
  lista: colunasOrdenadas,
  original: ordemOriginal,
  pegar: pegarColuna,
  classe: classeDaColuna,
  estilo: estiloDaColuna,
  dica: dicaDaAlca,
  cabecalho: cabecalhoDaColuna,
} = useOrdemColunas(ITENS_LAYOUT, { chave: CHAVE_COLUNAS_ORDEM })
const CHAVE_COLUNAS_OCULTAS = `${PREFIXO_GUARDADO}.colunasOcultas`
// Guarda as DESMARCADAS: vazio = tudo à mostra.
const colunasOcultas = ref<ColunaResumo[]>([])

function mostraColuna(chave: ColunaResumo): boolean {
  // M-722: na Marketing, só as colunas dela (Plataforma e Conta não existem lá). M-728: na Contas também.
  if (semCentro && !COLUNAS_FIXAS.some((c) => c.chave === chave) && !ITENS_LAYOUT.some((i) => i.chave === chave)) return false
  return !colunasOcultas.value.includes(chave)
}
// O cabeçalho e as linhas andam por esta lista, depois das 6 primeiras colunas.
const colunasNaTela = computed(() => colunasOrdenadas.value.filter((c) => mostraColuna(c.chave)))
function mostrarColuna(chave: ColunaResumo, mostrar: boolean) {
  const sem = colunasOcultas.value.filter((c) => c !== chave)
  colunasOcultas.value = mostrar ? sem : [...sem, chave]
}
// "Marcar todas · Limpar" do alto do menu: só as colunas (não o filtro). M-721: as 9.
function marcarColunasLayout(mostrar: boolean) {
  colunasOcultas.value = mostrar ? [] : [...fixasNoLayout.value.map((c) => c.chave), ...ITENS_LAYOUT.map((i) => i.chave)]
}
// O que veio do navegador ("erro,melhoria"): só as chaves que existem (M-721: as 6 primeiras também;
// o Layout guardado antes continua igual).
function lerColunasOcultas(texto: string | null): ColunaResumo[] {
  const validas = new Set<string>([...COLUNAS_FIXAS.map((c) => c.chave), ...ITENS_LAYOUT.map((i) => i.chave)])
  return (texto || '').split(',').map((s) => s.trim()).filter((s) => validas.has(s)) as ColunaResumo[]
}

// O "Filtrar" do Erro guarda as opções DESMARCADAS (como o da Tabela de
// Preços). Não fica lembrado: começa sempre com o "Não" desmarcado (Erro = Sim).
type OpcaoFiltro = { value: string; label: string }
const OPCOES_FILTRO: Record<'erro', OpcaoFiltro[]> = {
  erro: [
    { value: 'nao', label: 'Não' },
    { value: 'sim', label: 'Sim' },
  ],
}
function filtrosIniciais(): Record<'erro', Set<string>> {
  return { erro: new Set(['nao']) }
}
const filtrosLinhas = ref<Record<'erro', Set<string>>>(filtrosIniciais())
// O item do Layout com as opções abertas; null = nenhum.
const filtroLayoutAberto = ref<FiltroResumo | null>(null)

// M-721: o Filtrar das outras 8 colunas. Guardam os DESMARCADOS (tudo marcado = sem filtro; valor
// novo entra marcado), sem guardar no navegador. Centro de custo, Plataforma, Conta e Equipe: o
// estado do botão da barra. Tarefa, Data e hora, Resumo e Melhoria: aqui.
const filtrosColunas = ref<Record<string, string[]>>({})
// Resumo e Melhoria: o texto do "Buscar…" da caixa deles (filtra as linhas); nas outras colunas, o
// "Buscar…" da caixa só encolhe a lista de valores (buscaDoFiltro).
const buscasTexto = ref<Record<string, string>>({})
const buscaDoFiltro = ref('')
const FILTROS_DE_TEXTO: readonly FiltroResumo[] = ['resumo', 'melhoria']
const OPCOES_TEXTO: OpcaoFiltro[] = [
  { value: 'com', label: 'Com texto' },
  { value: 'vazio', label: '— (vazio)' },
]
const VAZIO_DO_FILTRO = '—'

function ehFiltroDeTexto(f: FiltroResumo): boolean {
  return FILTROS_DE_TEXTO.includes(f)
}

function semAcento(v: string | null | undefined): string {
  return (v || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('pt-BR').trim()
}

// O título da tarefa: o 1º item, com a MESMA conta da sub-aba Tarefas (PrecosTarefas.vue:
// itensDaTarefa, separarNumeros e espacoDepoisDoNumero, copiados letra por letra; o teste confere
// que as duas dão o mesmo título).
const QUEBRA_TAREFA = /\r\n|\r|\n/
const NUMERO_DO_ITEM = /(^|\s)([1-9][0-9]*)\.(?![0-9])/g
const COMECA_COM_NUMERO = /^([0-9]+)\.(?![0-9])\s*/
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
function espacoDepoisDoNumero(linha: string): string {
  const m = COMECA_COM_NUMERO.exec(linha)
  if (!m) return linha
  const resto = linha.slice(m[0].length)
  return resto ? `${m[1]}. ${resto}` : `${m[1]}.`
}
function itensDaTarefa(texto: string): string[] {
  let linhas = (texto || '').split(QUEBRA_TAREFA).map((x) => x.trim()).filter((x) => x)
  if (linhas.length === 1) linhas = separarNumeros(linhas[0])
  return linhas.map(espacoDepoisDoNumero)
}
function tituloDaTarefa(texto: string | null | undefined): string {
  return itensDaTarefa(texto || '')[0] ?? ''
}

// O dia da linha no horário de Brasília: 'AAAA-MM-DD' (ordem) e 'DD/MM/AAAA' (o que a caixa mostra).
function diaDaLinha(iso: string | null | undefined): { valor: string; rotulo: string } {
  const t = textoDataHora(iso)
  if (t === '—') return { valor: VAZIO_DO_FILTRO, rotulo: VAZIO_DO_FILTRO }
  const [d, m, a] = t.slice(0, 10).split('/')
  return { valor: `${a}-${m}-${d}`, rotulo: t.slice(0, 10) }
}

// M-828: a Melhoria é a orientação ao gerente (`melhoria_equipe`), em qualquer linha.
function textoDaMelhoria(l: ResumoOut): string {
  return l.melhoria_equipe || ''
}

// Os valores da linha na coluna (as chaves do filtro).
function valoresDaLinha(f: FiltroResumo, l: ResumoOut): string[] {
  if (f === 'departamento') return [l.depto ?? '']
  if (f === 'plataforma') return [l.plataforma]
  if (f === 'conta') return [chaveConta(l.conta)]
  if (f === 'equipe') return chavesEquipe(l)
  // M-722: cada marca e cada rede da linha ("—" sem nenhuma: a linha nunca some sem valor).
  if (f === 'marcas') return l.marcas?.length ? l.marcas : [VAZIO_DO_FILTRO]
  if (f === 'redes') return l.redes?.length ? l.redes : [VAZIO_DO_FILTRO]
  // M-728: o texto da célula ("—" sem nenhum: a linha nunca some sem valor).
  if (f === 'centro') return [textoCentro(l)]
  if (f === 'agente') return [textoAgente(l)]
  if (f === 'tarefa') return [tituloDaTarefa(l.tarefa) || VAZIO_DO_FILTRO]
  if (f === 'data') return [diaDaLinha(l.executada_em).valor]
  if (f === 'resumo') return [(l.resumo || '').trim() ? 'com' : 'vazio']
  if (f === 'melhoria') return [textoDaMelhoria(l).trim() ? 'com' : 'vazio']
  return [l.erro ? 'sim' : 'nao']
}

// Tarefa e Data e hora: os valores das linhas que vieram (Tarefa A–Z, "—" no fim; dias do mais novo).
const opcoesDasLinhas = computed<Record<'tarefa' | 'data', OpcaoFiltro[]>>(() => {
  const tarefas = new Map<string, string>()
  const dias = new Map<string, string>()
  for (const l of linhasOrdenadas.value) {
    const t = tituloDaTarefa(l.tarefa) || VAZIO_DO_FILTRO
    if (!tarefas.has(t)) tarefas.set(t, t)
    const d = diaDaLinha(l.executada_em)
    if (!dias.has(d.valor)) dias.set(d.valor, d.rotulo)
  }
  const vazioNoFim = (a: string, b: string) => (a === VAZIO_DO_FILTRO ? 1 : 0) - (b === VAZIO_DO_FILTRO ? 1 : 0)
  return {
    tarefa: [...tarefas.keys()].sort((a, b) => vazioNoFim(a, b) || compararAZ(a, b)).map((v) => ({ value: v, label: v })),
    data: [...dias].sort(([a], [b]) => vazioNoFim(a, b) || b.localeCompare(a)).map(([value, label]) => ({ value, label })),
  }
})

// M-722: as Marcas (A–Z) e as Redes sociais (na ordem das colunas) das linhas que vieram; "—" no fim.
const opcoesMarcasRedes = computed<Record<'marcas' | 'redes', OpcaoFiltro[]>>(() => {
  const marcas = new Set<string>()
  const redes = new Set<string>()
  for (const l of linhasOrdenadas.value) {
    for (const v of valoresDaLinha('marcas', l)) marcas.add(v)
    for (const v of valoresDaLinha('redes', l)) redes.add(v)
  }
  const vazioNoFim = (a: string, b: string) => (a === VAZIO_DO_FILTRO ? 1 : 0) - (b === VAZIO_DO_FILTRO ? 1 : 0)
  return {
    marcas: [...marcas].sort((a, b) => vazioNoFim(a, b) || compararAZ(a, b)).map((v) => ({ value: v, label: v })),
    redes: [...redes]
      .sort((a, b) => vazioNoFim(a, b) || posicaoRede(a) - posicaoRede(b))
      .map((v) => ({ value: v, label: v === VAZIO_DO_FILTRO ? v : rotuloRede(v) })),
  }
})

// M-728: o Centro de custo e o Agente das linhas que vieram (o texto da célula), A–Z; "—" no fim.
const opcoesCentroAgente = computed<Record<'centro' | 'agente', OpcaoFiltro[]>>(() => {
  const vazioNoFim = (a: string, b: string) => (a === VAZIO_DO_FILTRO ? 1 : 0) - (b === VAZIO_DO_FILTRO ? 1 : 0)
  const da = (f: 'centro' | 'agente') => [...new Set(linhasOrdenadas.value.flatMap((l) => valoresDaLinha(f, l)))]
    .sort((a, b) => vazioNoFim(a, b) || compararAZ(a, b))
    .map((v) => ({ value: v, label: v }))
  return { centro: da('centro'), agente: da('agente') }
})

// M-722: os botões Marcas ▾ e Redes sociais ▾ da barra (os "Filtrar" das colunas): "Marcas (2)" com
// filtro parcial, como o Contas ▾. M-728: na Contas, Centro de custo ▾ e Agente ▾ (o mesmo laço).
type FiltroDaBarra = 'marcas' | 'redes' | 'centro' | 'agente'
const FILTROS_DA_BARRA: { chave: FiltroDaBarra; rotulo: string }[] = ehMkt
  ? [
      { chave: 'marcas', rotulo: 'Marcas' },
      { chave: 'redes', rotulo: 'Redes sociais' },
    ]
  : ehContas
  ? [
      { chave: 'centro', rotulo: 'Centro de custo' },
      { chave: 'agente', rotulo: 'Agente' },
    ]
  : []
function rotuloFiltroDaBarra(f: FiltroDaBarra, rotulo: string): string {
  const todas = opcoesDaColuna(f)
  const marcadas = todas.filter((o) => opcaoFiltroMarcada(f, o.value)).length
  return marcadas < todas.length ? `${rotulo} (${marcadas})` : rotulo
}

// As caixas de cada coluna.
function opcoesDaColuna(f: FiltroResumo): OpcaoFiltro[] {
  const deOpcao = (lista: Opcao[]) => lista.map((o) => ({ value: o.valor, label: o.rotulo }))
  if (f === 'erro') return OPCOES_FILTRO.erro
  if (f === 'departamento') return deptos.value.map((d) => ({ value: d.chave, label: d.nome }))
  if (f === 'plataforma') return deOpcao(plataformasPresentes.value)
  if (f === 'conta') return deOpcao(contasPresentes.value)
  if (f === 'equipe') return deOpcao(equipesPresentes.value)
  if (f === 'tarefa' || f === 'data') return opcoesDasLinhas.value[f]
  if (f === 'marcas' || f === 'redes') return opcoesMarcasRedes.value[f]
  if (f === 'centro' || f === 'agente') return opcoesCentroAgente.value[f]
  return OPCOES_TEXTO
}

// O que está desmarcado na coluna (o estado da barra, nas que têm botão).
function desmarcadosDa(f: FiltroResumo): string[] {
  if (f === 'erro') return [...filtrosLinhas.value.erro]
  if (f === 'departamento') return deptosDesmarcados.value
  if (f === 'plataforma') return plataformasDesmarcadas.value
  if (f === 'conta') return contasDesmarcadas.value
  if (f === 'equipe') return equipesDesmarcadas.value
  return filtrosColunas.value[f] ?? []
}

// Grava os desmarcados da coluna. O Erro, como antes: só relê quando muda o que vai ao servidor.
function filtrarColuna(f: FiltroResumo, desmarcados: string[]) {
  if (f === 'erro') {
    const antes = erroDaBusca(filtrosLinhas.value.erro)
    filtrosLinhas.value = { ...filtrosLinhas.value, erro: new Set(desmarcados) }
    if (erroDaBusca(filtrosLinhas.value.erro) !== antes) void carregar()
  } else if (f === 'departamento') deptosDesmarcados.value = desmarcados
  else if (f === 'plataforma') plataformasDesmarcadas.value = desmarcados
  else if (f === 'conta') contasDesmarcadas.value = desmarcados
  else if (f === 'equipe') equipesDesmarcadas.value = desmarcados
  else filtrosColunas.value = { ...filtrosColunas.value, [f]: desmarcados }
}

// Os valores da caixa aberta depois da busca dela (Resumo e Melhoria: as duas caixas, sempre). Revisão:
// o "—" também sai com a busca, senão o "Limpar" de uma busca desmarcava junto as vazias.
function opcoesNaCaixa(f: FiltroResumo): OpcaoFiltro[] {
  const todas = opcoesDaColuna(f)
  if (ehFiltroDeTexto(f) || f === 'erro') return todas
  const q = filtroLayoutAberto.value === f ? semAcento(buscaDoFiltro.value) : ''
  return q ? todas.filter((o) => semAcento(o.label).includes(q)) : todas
}

function opcaoFiltroMarcada(f: FiltroResumo, valor: string): boolean {
  return !desmarcadosDa(f).includes(valor)
}
function marcarOpcaoFiltro(f: FiltroResumo, valor: string, marcar: boolean) {
  const resto = desmarcadosDa(f).filter((v) => v !== valor)
  filtrarColuna(f, marcar ? resto : [...resto, valor])
}
// "Marcar todas · Limpar" de dentro da caixa do filtro (com busca, só os valores encontrados).
function marcarTodasDoFiltro(f: FiltroResumo, marcar: boolean) {
  const visiveis = opcoesNaCaixa(f).map((o) => o.value)
  const resto = desmarcadosDa(f).filter((v) => !visiveis.includes(v))
  filtrarColuna(f, marcar ? resto : [...resto, ...visiveis])
}

// Resumo e Melhoria: o texto digitado no "Buscar…" da caixa.
function buscarTexto(f: FiltroResumo, texto: string) {
  buscasTexto.value = { ...buscasTexto.value, [f]: texto }
}

// Passa nos Filtrar das colunas que não estão na barra (Tarefa, Data e hora, Resumo, Melhoria). A
// linha sai quando todos os valores dela estão desmarcados. Resumo e Melhoria: com "Buscar…", só as
// linhas com o texto (as vazias saem); sem ele, "Com texto" e "— (vazio)".
function passaNasColunas(l: ResumoOut): boolean {
  for (const [f, d] of Object.entries(filtrosColunas.value)) {
    if (d.length && valoresDaLinha(f as FiltroResumo, l).every((v) => d.includes(v))) return false
  }
  for (const f of FILTROS_DE_TEXTO) {
    const q = semAcento(buscasTexto.value[f])
    if (!q) continue
    const texto = f === 'resumo' ? l.resumo : textoDaMelhoria(l)
    if (!semAcento(texto).includes(q)) return false
  }
  return true
}
// O Erro que vai ao servidor: só "Sim" → 'true'; só "Não" → 'false'; as duas
// (ou nenhuma) → nada (a tela filtra o resto).
function erroDaBusca(desmarcadas: Set<string>): 'true' | 'false' | null {
  const sim = !desmarcadas.has('sim')
  const nao = !desmarcadas.has('nao')
  if (sim && !nao) return 'true'
  if (nao && !sim) return 'false'
  return null
}
// Ligado = alguma opção que existe está desmarcada ("Filtro ligado"); Resumo e Melhoria também com
// texto no "Buscar…".
function filtroLinhaLigado(f: FiltroResumo): boolean {
  if (ehFiltroDeTexto(f) && semAcento(buscasTexto.value[f])) return true
  const d = desmarcadosDa(f)
  return d.length > 0 && opcoesDaColuna(f).some((o) => d.includes(o.value))
}
// Algum filtro ligado: o botão Layout fica cheio na cor do tema (M-237). M-721: nas 9 colunas. M-828: o
// Erro (Sim/Não) não está mais no Layout, então não acende o botão (a leitura com erro=true continua).
const filtroLayoutLigado = computed(() => [...fixasNoLayout.value.map((c) => c.chave), ...ITENS_LAYOUT.map((i) => i.chave)]
  .some((f) => filtroLinhaLigado(f)))

function alternarFiltroLayoutAberto(f: FiltroResumo) {
  filtroLayoutAberto.value = filtroLayoutAberto.value === f ? null : f
  buscaDoFiltro.value = ''
}
// Fechar o menu fecha também a caixa de opções aberta.
function aoAbrirFecharLayout(aberto: boolean) {
  if (!aberto) {
    filtroLayoutAberto.value = null
    buscaDoFiltro.value = ''
  }
}

// O zerar do Resumo: volta para Erro = Sim (o padrão de quando a tela abre). M-721: e os Filtrar
// de Tarefa, Data e hora, Resumo e Melhoria (os da barra, quem zera é a troca de centros).
function zerarFiltrosResumo() {
  filtrosLinhas.value = filtrosIniciais()
  filtrosColunas.value = {}
  buscasTexto.value = {}
  buscaDoFiltro.value = ''
  filtroLayoutAberto.value = null
}

// ---------------------------------------------------------------- filtros na tela
type FiltrosTela = {
  plataformas: string[]
  contas: string[]
  equipes: string[]
  erro: Set<string>
}
// Plataforma, Contas, Equipes e o Erro do Layout juntam (e); vale com a coluna
// Erro escondida. Conta com duas equipes passa se qualquer uma estiver marcada.
function filtrarLinhas(linhas: ResumoOut[], f: FiltrosTela): ResumoOut[] {
  return linhas.filter((l) => {
    if (f.plataformas.includes(l.plataforma)) return false
    if (f.contas.length && f.contas.includes(chaveConta(l.conta))) return false
    if (f.equipes.length && !chavesEquipe(l).some((k) => !f.equipes.includes(k))) return false
    if (f.erro.has(l.erro ? 'sim' : 'nao')) return false
    return true
  })
}

// ---------------------------------------------------------------- Data ▾
// Uma escolha por vez; "Período" no molde do Personalizado do Faturamento.
type EscolhaData = 'todas' | 'hoje' | 'ontem' | 'dias7' | 'dias30' | 'periodo'
const OPCOES_DATA: { valor: EscolhaData; rotulo: string }[] = [
  { valor: 'todas', rotulo: 'Todas as datas' },
  { valor: 'hoje', rotulo: 'Hoje' },
  { valor: 'ontem', rotulo: 'Ontem' },
  { valor: 'dias7', rotulo: 'Últimos 7 dias' },
  { valor: 'dias30', rotulo: 'Últimos 30 dias' },
  { valor: 'periodo', rotulo: 'Período' },
]

// 'AAAA-MM-DD' menos n dias (conta de calendário, sem fuso).
function diasAntes(iso: string, n: number): string {
  const [a, m, d] = iso.split('-').map(Number)
  return new Date(Date.UTC(a, m - 1, d - n)).toISOString().slice(0, 10)
}

function periodoInvalidoEm(de: string, ate: string): boolean {
  return !de || !ate || de > ate
}

// de/ate (dias de Brasília, inclusivos) de cada escolha; "Todas as datas" sem
// nenhum. "Últimos 7 dias" = hoje e os 6 de antes.
function intervaloDaData(escolha: EscolhaData, hoje: string, de: string, ate: string): { de?: string; ate?: string } {
  switch (escolha) {
    case 'hoje': return { de: hoje, ate: hoje }
    case 'ontem': {
      const ontem = diasAntes(hoje, 1)
      return { de: ontem, ate: ontem }
    }
    case 'dias7': return { de: diasAntes(hoje, 6), ate: hoje }
    case 'dias30': return { de: diasAntes(hoje, 29), ate: hoje }
    case 'periodo': return { de, ate }
    default: return {}
  }
}

const escolhaData = ref<EscolhaData>('todas')
const periodoDe = ref<string>(`${isoToday().slice(0, 7)}-01`)
const periodoAte = ref<string>(isoToday())
const periodoInvalido = computed(() => escolhaData.value === 'periodo' && periodoInvalidoEm(periodoDe.value, periodoAte.value))

// A caixa marcada não desmarca sozinha: sempre há uma escolha.
function escolherData(e: EscolhaData, ev?: Event) {
  if (ev?.target) (ev.target as HTMLInputElement).checked = true
  if (escolhaData.value === e) return
  escolhaData.value = e
  if (e !== 'periodo' || !periodoInvalido.value) void carregar()
}
function aplicarPeriodo() {
  escolhaData.value = 'periodo'
  if (!periodoInvalido.value) void carregar()
}

// ---------------------------------------------------------------- dados
const linhas = ref<ResumoOut[]>([])
const cortado = ref(false)
const carregando = ref(false)
const erroCarga = ref<string | null>(null)
// M-718: já leu ao menos uma vez (a frase da tabela vazia não aparece antes da primeira leitura).
const lido = ref(false)
let seqCarga = 0

function textoDoErro(e: any): string {
  const d = e?.data?.detail
  if (typeof d === 'string' && d.trim()) return d
  if (Array.isArray(d) && d.length) return d.map((x: any) => x?.msg).filter(Boolean).join(' ') || 'erro'
  return d?.mensagem || d?.message || d?.code || e?.message || 'erro'
}

async function carregar() {
  const seq = ++seqCarga
  const lista = deptos.value
  if (!lista.length) {
    linhas.value = []
    cortado.value = false
    carregando.value = false
    return
  }
  carregando.value = true
  erroCarga.value = null
  try {
    const intervalo = intervaloDaData(escolhaData.value, isoToday(), periodoDe.value, periodoAte.value)
    const erro = erroDaBusca(filtrosLinhas.value.erro)
    // Uma leitura por departamento (o slug do ?dept= ou, sem ele, o id da raiz),
    // todas com a mesma Data e o mesmo Erro; as linhas entram juntas.
    const respostas = await Promise.all(lista.map((d) => {
      // M-722: a Marketing lê sem centro (só ?area=marketing). M-728: a Contas também (?area=contas).
      const qs = new URLSearchParams(semCentro ? {} : d.slug ? { dept: d.slug } : { segment_id: d.segmentId })
      if (intervalo.de) qs.set('de', intervalo.de)
      if (intervalo.ate) qs.set('ate', intervalo.ate)
      if (erro) qs.set('erro', erro)
      if (areaDaTela) qs.set('area', areaDaTela)
      return api<ResumoLista>(`/api/pricing/resumo?${qs.toString()}`)
    }))
    if (seq !== seqCarga) return
    linhas.value = respostas.flatMap((res, i) => (res?.linhas ?? []).map((l) => ({ ...l, depto: lista[i].chave })))
    // O teto do servidor é por departamento: basta um cortar para avisar.
    cortado.value = respostas.some((res) => !!res?.cortado)
    lido.value = true
  } catch (e: any) {
    if (seq !== seqCarga) return
    linhas.value = []
    cortado.value = false
    erroCarga.value = textoDoErro(e)
  } finally {
    if (seq === seqCarga) carregando.value = false
  }
}

// Departamento ▾ (04/12/2026): guarda os DESMARCADOS (vazio = todos).
const deptosDesmarcados = ref<string[]>([])
const rotuloFiltroDeptos = computed(() => {
  const marcados = deptos.value.filter((d) => !deptosDesmarcados.value.includes(d.chave)).length
  return marcados < deptos.value.length ? `Centro de custo (${marcados})` : 'Centro de custo'
})
const plataformasDesmarcadas = ref<string[]>([])
const contasDesmarcadas = ref<string[]>([])
const equipesDesmarcadas = ref<string[]>([])
const buscaContas = ref('')

// Marca/desmarca uma opção do filtro (devolve a lista nova).
function alternarNaLista(lista: string[], valor: string): string[] {
  return lista.includes(valor) ? lista.filter((v) => v !== valor) : [...lista, valor]
}

const linhasOrdenadas = computed(() => ordenarLinhas(linhas.value))
const plataformasPresentes = computed(() => opcoesPlataforma(linhas.value))
const contasPresentes = computed(() => opcoesContas(linhas.value))
const equipesPresentes = computed(() => opcoesEquipe(linhas.value))

// Lista do Contas ▾ depois da busca do próprio menu.
const contasBuscadas = computed(() => {
  const q = buscaContas.value.trim().toLocaleLowerCase('pt-BR')
  return q ? contasPresentes.value.filter((o) => o.valor.includes(q)) : contasPresentes.value
})
// "Contas (2)": com filtro parcial, o botão mostra quantas estão marcadas.
const rotuloContas = computed(() => {
  const total = contasPresentes.value.length
  const marcadas = contasPresentes.value.filter((o) => !contasDesmarcadas.value.includes(o.valor)).length
  return marcadas < total ? `Contas (${marcadas})` : 'Contas'
})
// "Marcar todas" / "Limpar" valem para a lista à vista (com busca, só as encontradas).
function marcarContas(marcar: boolean) {
  const visiveis = contasBuscadas.value.map((o) => o.valor)
  contasDesmarcadas.value = marcar
    ? contasDesmarcadas.value.filter((v) => !visiveis.includes(v))
    : Array.from(new Set([...contasDesmarcadas.value, ...visiveis]))
}

// O Departamento ▾ tira as linhas dos desmarcados antes dos outros filtros.
const linhasDosDeptos = computed(() => {
  const dd = deptosDesmarcados.value
  return dd.length ? linhasOrdenadas.value.filter((l) => !dd.includes(l.depto ?? '')) : linhasOrdenadas.value
})
const linhasFiltradas = computed(() => filtrarLinhas(linhasDosDeptos.value, {
  plataformas: plataformasDesmarcadas.value,
  contas: contasDesmarcadas.value,
  equipes: equipesDesmarcadas.value,
  erro: filtrosLinhas.value.erro,
}).filter(passaNasColunas))

// Trocar de departamento: Erro = Sim de novo (zerar próprio) e Plataforma,
// Contas e Equipes tudo marcado (as opções são do departamento). A Data fica.
// A chave é o slug (o id da raiz chega depois de /api/segments e não relê).
watch(() => deptos.value.map((d) => d.chave).join('|'), () => {
  zerarFiltrosResumo()
  deptosDesmarcados.value = []
  plataformasDesmarcadas.value = []
  contasDesmarcadas.value = []
  equipesDesmarcadas.value = []
  buscaContas.value = ''
  abertas.value = new Set()
  linhas.value = []
  cortado.value = false
  void carregar()
})

// Atualizar: busca de novo, como em Cadastros › Lojas (os filtros ficam). M-828: e limpa a seleção (o
// padrão da peça de excluir em massa, SelecaoLote.LEIAME.md).
function atualizar() {
  selecao.limpar()
  void carregar()
}

// ---------------------------------------------------------------- Abrir a linha
// Clicar na linha abre o texto inteiro embaixo dela; clicar de novo fecha.
// Guarda os ids abertos (várias de uma vez). Soltar o mouse depois de
// selecionar um texto da linha (para copiar) não abre nem fecha.
const abertas = ref<Set<string>>(new Set())
function temTextoSelecionado(): boolean {
  if (typeof window === 'undefined' || typeof window.getSelection !== 'function') return false
  return String(window.getSelection() ?? '') !== ''
}
function alternarLinha(id: string) {
  if (temTextoSelecionado()) return
  const s = new Set(abertas.value)
  if (s.has(id)) s.delete(id)
  else s.add(id)
  abertas.value = s
}
// A linha aberta ocupa a tabela inteira: as 5 colunas fixas, o Departamento
// (com vários na tela) e as do Layout que estiverem à mostra.
// M-721: as 6 primeiras também saem pelo Layout. M-828: + a coluna da caixinha de seleção.
const nColunas = computed(() =>
  1 + fixasNoLayout.value.filter((c) => mostraColuna(c.chave)).length + ITENS_LAYOUT.filter((item) => mostraColuna(item.chave)).length)
// "por israel em 01/12/2026 14:00" embaixo da melhoria inteira. M-828: a da equipe (`melhoria_equipe`).
function quemEscreveuMelhoria(l: ResumoOut): string {
  return [
    l.melhoria_equipe_por_nome ? `por ${l.melhoria_equipe_por_nome}` : '',
    l.melhoria_equipe_em ? `em ${textoDataHora(l.melhoria_equipe_em)}` : '',
  ].filter(Boolean).join(' ')
}

// ---------------------------------------------------------------- Melhoria (M-828)
// O campo digitado na própria linha, sempre à mostra (em branco: "orientação ao gerente…"), em
// qualquer linha (com ou sem erro). Molde: as anotações da aba Contas da Tabela de Preços
// (gravarAnotacao): grava ao sair do campo, o Enter tira o foco, o Esc volta ao gravado. Vazio = limpa
// (o servidor apaga). Igual ao gravado: nada vai ao servidor. Só o administrador grava (o servidor
// recusa os outros com admin_only): para os outros, o campo é só leitura.
const podeEditar = useIsAdmin()
// O que está sendo digitado (id → texto), sem redesenhar a tabela a cada tecla: o campo mostra o
// rascunho quando há um, então nenhum redesenho no meio (outra linha que gravou, a releitura) apaga o
// que a pessoa digitou; no erro do servidor ele continua no campo até gravar ou desistir (Esc).
const rascunhosMelhoria = new Map<string, string>()
// A linha cuja gravação falhou: id → o aviso do servidor (borda vermelha e o aviso no title).
const errosMelhoria = ref<Record<string, string>>({})
// Uma gravação por vez em cada linha: a resposta velha não passa por cima da nova.
const pedidosMelhoria = new Map<string, number>()
// O verde de "gravado" da aba Contas (1,2 s).
const gravadas = ref<Set<string>>(new Set())
function piscarGravada(id: string) {
  gravadas.value = new Set([...gravadas.value, id])
  setTimeout(() => {
    const s = new Set(gravadas.value)
    s.delete(id)
    gravadas.value = s
  }, 1200)
}

// O texto do campo: o rascunho (digitado e ainda não gravado) ou o gravado.
function valorMelhoria(l: ResumoOut): string {
  return rascunhosMelhoria.get(l.id) ?? l.melhoria_equipe ?? ''
}
function digitarMelhoria(l: ResumoOut, ev: Event) {
  rascunhosMelhoria.set(l.id, (ev.target as HTMLInputElement).value)
}
function semErroMelhoria(id: string) {
  if (!(id in errosMelhoria.value)) return
  const { [id]: _fora, ...resto } = errosMelhoria.value
  errosMelhoria.value = resto
}
// A dica do campo: o aviso do servidor, "Só administrador" ou quem escreveu e quando.
function tituloMelhoria(l: ResumoOut): string | undefined {
  const erro = errosMelhoria.value[l.id]
  if (erro) return `Não salvou: ${erro}`
  if (!podeEditar.value) return 'Só administrador'
  const quem = quemEscreveuMelhoria(l)
  return l.melhoria_equipe ? [l.melhoria_equipe, quem].filter(Boolean).join(' — ') : undefined
}
// O aviso do servidor em português (as recusas que vêm só com o código).
function avisoMelhoria(e: any): string {
  const code = e?.data?.detail?.code
  if (code === 'resumo_not_found') return 'Esta linha não existe mais. Clique em Atualizar.'
  if (code === 'admin_only') return 'Só administrador.'
  return textoDoErro(e)
}

// Sair do campo (ou o Enter, que tira o foco): grava o texto, sem os espaços das pontas.
async function gravarMelhoria(l: ResumoOut, ev: Event) {
  const id = l.id
  if (!podeEditar.value) {
    rascunhosMelhoria.delete(id)
    return
  }
  const el = ev.target as HTMLInputElement
  const texto = el.value.trim()
  if (texto === (l.melhoria_equipe ?? '').trim()) {
    rascunhosMelhoria.delete(id)
    semErroMelhoria(id)
    el.value = l.melhoria_equipe ?? ''
    return
  }
  rascunhosMelhoria.set(id, el.value)
  const pedido = (pedidosMelhoria.get(id) ?? 0) + 1
  pedidosMelhoria.set(id, pedido)
  try {
    const nova = await api<ResumoOut>(`/api/pricing/resumo/${encodeURIComponent(id)}/melhoria-equipe`, {
      method: 'PATCH',
      body: { melhoria_equipe: texto },
    })
    if (pedidosMelhoria.get(id) !== pedido) return
    // Só sai o rascunho se a pessoa não digitou outra coisa enquanto gravava.
    if ((rascunhosMelhoria.get(id) ?? '').trim() === texto) rascunhosMelhoria.delete(id)
    semErroMelhoria(id)
    const i = linhas.value.findIndex((x) => x.id === id)
    if (i >= 0) {
      // A resposta não traz o departamento da tela: fica o que a linha já tinha. M-722: nem as
      // marcas e as redes da Marketing (ficam as da linha). M-728: nem o Centro de custo e o Agente da
      // Contas (ficam os da linha). Sem resposta, só o texto gravado.
      const { depto, marcas, redes, centro_custo, agente } = linhas.value[i]
      linhas.value[i] = nova
        ? { ...nova, depto, ...(ehMkt ? { marcas, redes } : {}), ...(ehContas ? { centro_custo, agente } : {}) }
        : { ...linhas.value[i], melhoria_equipe: texto || null }
    }
    piscarGravada(id)
  } catch (e: any) {
    if (pedidosMelhoria.get(id) !== pedido) return
    const aviso = avisoMelhoria(e)
    errosMelhoria.value = { ...errosMelhoria.value, [id]: aviso }
    toast.error('Não salvou a melhoria', aviso)
  }
}

// Esc: volta ao gravado (o rascunho e o aviso saem) e sai do campo sem gravar.
function desfazerMelhoria(l: ResumoOut, ev: Event) {
  const el = ev.target as HTMLInputElement
  rascunhosMelhoria.delete(l.id)
  semErroMelhoria(l.id)
  el.value = l.melhoria_equipe ?? ''
  el.blur()
}

// ---------------------------------------------------------------- Excluir em massa (M-828)
// A peça comum (M-550), como a sub-aba Tarefas: as linhas da peça são as da TELA (os filtros de agora),
// então "Selecionar todos" marca só as que aparecem. Trocar um filtro limpa a seleção; o Atualizar
// também. A lixeira manda SÓ os ids marcados e listados na janela (nunca filtro, tarefa, conta ou
// "tudo"); até 1.000 de uma vez (acima, a janela avisa e o botão não liga — a peça já faz). Só o
// administrador (o servidor confere de novo).
// O nome da linha na janela e nos recusados: "ML · atlas · anuncio · 13/12/2026 10:00" (sem
// Plataforma e Conta nas áreas sem elas).
function nomeDaLinha(l: ResumoOut): string {
  return [
    semCentro ? '' : rotuloPlataforma(l.plataforma),
    semCentro ? '' : (l.conta || '').trim(),
    tituloDaTarefa(l.tarefa),
    textoDataHora(l.executada_em),
  ].filter((x) => x && x !== '—').join(' · ')
}
// "Excluir 3 linhas do Resumo?" / "Excluir 1 linha do Resumo?" (o N = os ids que vão).
function tituloExcluir(n: number): string {
  return `Excluir ${numeroLote(n)} ${n === 1 ? 'linha' : 'linhas'} do Resumo?`
}
const AVISO_EXCLUIR = 'Atenção: excluir pode afetar o trabalho do gerente.'
const TEXTO_EXCLUIR = 'Some o erro e a orientação escrita na Melhoria destas linhas. Se o erro continuar, o gerente aponta de novo na próxima rodada.'
const selecao = useSelecaoLote<ResumoOut>({
  itens: linhasFiltradas,
  idDe: (l) => l.id,
  nomeDe: nomeDaLinha,
  singular: 'linha',
  plural: 'linhas',
  genero: 'a',
  limparAo: [deptosDesmarcados, plataformasDesmarcadas, contasDesmarcadas, equipesDesmarcadas, filtrosColunas, buscasTexto, filtrosLinhas, escolhaData],
  excluir: {
    pode: podeEditar,
    dica: 'Só administrador',
    titulo: (itens) => tituloExcluir(itens.length),
    // A janela diz tudo no slot (o aviso amarelo e o texto); sem a lista dos nomes.
    frase: () => '',
    lista: false,
    botao: (itens) => `Excluir ${numeroLote(itens.length)}`,
    // Só os ids (o contrato responder_lote; sem o "só conferir").
    lote: (ids) => api<RespostaLote>('/api/pricing/resumo/excluir-varios', { method: 'POST', body: { ids } }),
  },
  // As que saíram somem na hora (se a releitura cair, não ficam à vista como se existissem); depois,
  // a releitura (os recusados continuam marcados, com o motivo no SelecaoLoteResultado).
  aoTerminar: async (r) => {
    if (r.feitos.length) {
      const sairam = new Set(r.feitos)
      linhas.value = linhas.value.filter((l) => !sairam.has(l.id))
    }
    await carregar()
  },
})

// ---------------------------------------------------------------- Excel
// As linhas da tela (com os filtros) e as colunas à vista, sempre na ordem de
// fábrica (M-479).
// Sem equipe fica em branco (não "—"). M-828: sem a coluna Erro (Sim/Não); o "Resumo" sai com o nome
// "Erro" (o mesmo texto); a Melhoria é a `melhoria_equipe`, em qualquer linha; a Plataforma, o nome em
// texto; a Tarefa, o texto inteiro (como antes).
// `departamentoDe` (04/12/2026): com vários departamentos na tela, a coluna
// Departamento na frente (como na tela).
function linhasExcel(
  rows: ResumoOut[],
  mostra: (c: ColunaResumo) => boolean,
  departamentoDe?: ((l: ResumoOut) => string) | null,
): CelulaPlanilha[][] {
  const semTraco = (s: string) => (s === '—' ? '' : s)
  // M-721: as 6 primeiras também saem pelo Layout (o Centro de custo, só com `departamentoDe`).
  const comDepto = !!departamentoDe && mostra('departamento')
  const cab: CelulaPlanilha[] = []
  if (comDepto) cab.push('Centro de custo')
  // M-722 (Marketing): Marcas e Redes sociais no lugar de Plataforma e Conta.
  if (ehMkt && mostra('marcas')) cab.push('Marcas')
  if (ehMkt && mostra('redes')) cab.push('Redes sociais')
  // M-728 (Contas): Centro de custo e Agente no lugar de Plataforma e Conta.
  if (ehContas && mostra('centro')) cab.push('Centro de custo')
  if (ehContas && mostra('agente')) cab.push('Agente')
  if (mostra('plataforma')) cab.push('Plataforma')
  if (mostra('conta')) cab.push('Conta')
  if (mostra('equipe')) cab.push('Equipe')
  if (mostra('tarefa')) cab.push('Tarefa')
  if (mostra('data')) cab.push('Data e hora')
  if (mostra('resumo')) cab.push('Erro')
  if (mostra('melhoria')) cab.push('Melhoria')
  const out: CelulaPlanilha[][] = [cab]
  for (const l of rows) {
    const linha: CelulaPlanilha[] = []
    if (comDepto) linha.push(departamentoDe!(l))
    if (ehMkt && mostra('marcas')) linha.push(semTraco(textoMarcas(l)))
    if (ehMkt && mostra('redes')) linha.push(semTraco(textoRedes(l)))
    if (ehContas && mostra('centro')) linha.push(semTraco(textoCentro(l)))
    if (ehContas && mostra('agente')) linha.push(semTraco(textoAgente(l)))
    if (mostra('plataforma')) linha.push(rotuloPlataforma(l.plataforma))
    if (mostra('conta')) linha.push(l.conta || '')
    if (mostra('equipe')) linha.push(semTraco(textoEquipe(l)))
    if (mostra('tarefa')) linha.push(l.tarefa || '')
    if (mostra('data')) linha.push(semTraco(textoDataHora(l.executada_em)))
    if (mostra('resumo')) linha.push(l.resumo || '')
    if (mostra('melhoria')) linha.push(l.melhoria_equipe || '')
    out.push(linha)
  }
  return out
}

// "Celular" → "celular" (nome do arquivo, como o contas-<departamento>-<data>.xlsx).
function slugDepartamento(nome: string): string {
  const s = (nome || '').normalize('NFD').replace(/[̀-ͯ]/g, '').trim().toLowerCase()
    .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
  return s || 'departamento'
}

function exportarExcel() {
  if (!linhasFiltradas.value.length) return
  const bytes = gerarXlsx(
    linhasExcel(linhasFiltradas.value, mostraColuna, variosDeptos.value ? (l) => nomeDoDepto(l.depto) : null),
    'Resumo',
  )
  const blob = new Blob([bytes as BlobPart], { type: TIPO_XLSX })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  // O nome do departamento só quando o arquivo é de um (o único da tela ou o do filtro).
  const marcados = deptos.value.filter((d) => !deptosDesmarcados.value.includes(d.chave))
  a.download = marcados.length === 1
    ? `resumo-${slugDepartamento(marcados[0].nome)}-${isoToday()}.xlsx`
    : `resumo-${isoToday()}.xlsx`
  // M-722: o da Marketing (sem centro). M-728: o da Contas (resumo-contas-<data>.xlsx).
  if (semCentro) a.download = `resumo-${areaDaTela}-${isoToday()}.xlsx`
  a.click()
  URL.revokeObjectURL(url)
}

// ---------------------------------------------------------------- navegador
// As colunas do Layout ficam lembradas (lidas só depois de montar: no
// servidor não há localStorage). O filtro do Erro não.
function lerPreferencia(chave: string): string | null {
  try {
    return localStorage.getItem(chave)
  } catch {
    return null
  }
}
function gravarPreferencia(chave: string, valor: string) {
  try {
    localStorage.setItem(chave, valor)
  } catch {
    /* navegador sem armazenamento: vale só nesta visita */
  }
}

onMounted(() => {
  colunasOcultas.value = lerColunasOcultas(lerPreferencia(CHAVE_COLUNAS_OCULTAS))
  watch(colunasOcultas, (v) => gravarPreferencia(CHAVE_COLUNAS_OCULTAS, v.join(',')))
  void carregar()
})
</script>

<template>
  <div class="space-y-3" data-precos-resumo>
    <!-- Barra (M-222): Plataforma | Contas | Equipes | Data | Layout | Excel |
         Atualizar … à direita "N linha(s)". Sem busca e sem botões à direita.
         Tudo com 28px (h-7), como a barra da aba Contas. -->
    <div class="flex flex-wrap items-center gap-2" data-barra-resumo>
      <!-- Departamento ▾ (04/12/2026): só com mais de um departamento na tela. -->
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
      <!-- Plataforma ▾ (como na aba Contas). M-722: a Marketing não tem. M-728: nem a Contas. -->
      <PopoverRoot v-if="!semCentro">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': plataformasPresentes.some((o) => plataformasDesmarcadas.includes(o.valor)) }"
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
              <button type="button" class="text-primary hover:underline" data-acao="plataforma-marcar-todas" @click="plataformasDesmarcadas = []">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="plataforma-limpar" @click="plataformasDesmarcadas = plataformasPresentes.map((o) => o.valor)">Limpar</button>
            </div>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label
                v-for="o in plataformasPresentes"
                :key="o.valor"
                class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
              >
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="!plataformasDesmarcadas.includes(o.valor)"
                  :data-plataforma="o.valor"
                  @change="plataformasDesmarcadas = alternarNaLista(plataformasDesmarcadas, o.valor)"
                />
                {{ o.rotulo }}
              </label>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <!-- Contas ▾ (como na aba Contas): pelo nome; filtro parcial "Contas (2)". M-722: a Marketing não tem.
           M-728: nem a Contas. -->
      <PopoverRoot v-if="!semCentro">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': contasPresentes.some((o) => contasDesmarcadas.includes(o.valor)) }"
            data-filtro-contas
          >
            {{ rotuloContas }}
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
            <div class="relative px-1 pb-1">
              <Search class="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
              <input
                v-model="buscaContas"
                placeholder="Buscar conta…"
                class="h-7 w-full border rounded pl-7 pr-2 text-sm bg-background"
                data-campo="resumo-contas-busca"
              />
            </div>
            <div class="flex items-center gap-2 px-1 pb-1 text-xs">
              <button type="button" class="text-primary hover:underline" data-acao="contas-marcar-todas" @click="marcarContas(true)">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="contas-limpar" @click="marcarContas(false)">Limpar</button>
            </div>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label
                v-for="o in contasBuscadas"
                :key="o.valor"
                class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
              >
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="!contasDesmarcadas.includes(o.valor)"
                  :data-conta="o.valor"
                  @change="contasDesmarcadas = alternarNaLista(contasDesmarcadas, o.valor)"
                />
                <span class="truncate">{{ o.rotulo }}</span>
              </label>
              <p v-if="buscaContas.trim() && !contasBuscadas.length" class="px-1 py-1 text-[11px] text-muted-foreground">
                Nenhuma conta encontrada.
              </p>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <!-- M-722 (Marketing): Marcas ▾ e Redes sociais ▾, no molde do Plataforma ▾; são os "Filtrar"
           das colunas Marcas e Redes sociais (marcar num muda o outro). M-728 (Contas): Centro de
           custo ▾ e Agente ▾, o mesmo laço. -->
      <template v-if="semCentro">
        <PopoverRoot v-for="f in FILTROS_DA_BARRA" :key="f.chave">
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="filtroLinhaLigado(f.chave) ? 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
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
              <div class="flex items-center gap-2 px-1 pb-1 text-xs">
                <button type="button" class="text-primary hover:underline" @click="filtrarColuna(f.chave, [])">Marcar todas</button>
                <span class="text-muted-foreground">·</span>
                <button type="button" class="text-primary hover:underline" @click="filtrarColuna(f.chave, opcoesDaColuna(f.chave).map((o) => o.value))">Limpar</button>
              </div>
              <div class="max-h-72 overflow-y-auto border-t pt-1">
                <label
                  v-for="o in opcoesDaColuna(f.chave)"
                  :key="o.value"
                  class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
                >
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    :checked="opcaoFiltroMarcada(f.chave, o.value)"
                    :data-opcao-barra="`${f.chave}:${o.value}`"
                    @change="marcarOpcaoFiltro(f.chave, o.value, ($event.target as HTMLInputElement).checked)"
                  />
                  <span class="truncate">{{ o.label }}</span>
                </label>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
      </template>
      <!-- Equipes ▾ (como na aba Contas): os nomes em A–Z e, no fim, "—" (excluída) e "Sem equipe". -->
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': equipesPresentes.some((o) => equipesDesmarcadas.includes(o.valor)) }"
            data-filtro-equipe
          >
            Equipes
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-equipe
            class="z-[70] w-64 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex items-center gap-2 px-1 pb-1 text-xs">
              <button type="button" class="text-primary hover:underline" data-acao="equipes-marcar-todas" @click="equipesDesmarcadas = []">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="equipes-limpar" @click="equipesDesmarcadas = equipesPresentes.map((o) => o.valor)">Limpar</button>
            </div>
            <div class="max-h-72 overflow-y-auto border-t pt-1">
              <label
                v-for="o in equipesPresentes"
                :key="o.valor"
                class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
              >
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  :checked="!equipesDesmarcadas.includes(o.valor)"
                  :data-equipe="o.valor"
                  @change="equipesDesmarcadas = alternarNaLista(equipesDesmarcadas, o.valor)"
                />
                {{ o.rotulo }}
              </label>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <!-- Data ▾: uma escolha, em caixinhas; "Período" (de … até …) no molde
           do Personalizado do Faturamento. Vai ao servidor como de/ate. -->
      <PopoverRoot>
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'border-primary bg-primary font-medium text-primary-foreground hover:bg-primary hover:text-primary-foreground': escolhaData !== 'todas' }"
            data-filtro-data
          >
            Data
            <ChevronDown class="h-3 w-3 ml-1" />
          </button>
        </PopoverTrigger>
        <PopoverPortal>
          <PopoverContent
            side="bottom"
            align="start"
            :side-offset="4"
            :collision-padding="8"
            data-menu-data
            class="z-[70] w-72 max-w-[calc(100vw-16px)] rounded-md border bg-background p-2 shadow-lg"
          >
            <p class="px-1 pb-1 text-[11px] text-muted-foreground" data-nota-data>Escolha uma.</p>
            <div class="border-t pt-1">
              <template v-for="o in OPCOES_DATA" :key="o.valor">
                <label class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50">
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    :checked="escolhaData === o.valor"
                    :data-data="o.valor"
                    @change="escolherData(o.valor, $event)"
                  />
                  {{ o.rotulo }}
                </label>
                <div
                  v-if="o.valor === 'periodo'"
                  class="flex flex-wrap items-center gap-1 pl-7 text-xs"
                  :class="{ 'opacity-50': escolhaData !== 'periodo' }"
                >
                  <span class="text-muted-foreground">de</span>
                  <input v-model="periodoDe" type="date" aria-label="Data inicial" class="h-7 border rounded px-1 bg-background text-xs" data-campo="periodo-de" @change="aplicarPeriodo" />
                  <span class="text-muted-foreground">até</span>
                  <input v-model="periodoAte" type="date" aria-label="Data final" class="h-7 border rounded px-1 bg-background text-xs" data-campo="periodo-ate" @change="aplicarPeriodo" />
                </div>
              </template>
            </div>
            <p v-if="periodoInvalido" class="px-1 pt-1 text-[11px] text-destructive">A data inicial precisa ser antes da final.</p>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <!-- Layout ▾ (molde do Layout da sub-aba Tabela de Preços, M-195/M-196):
           "Marcar todas · Limpar · Ordem original" das colunas; Resumo, Erro (com
           "Filtrar") e Melhoria; opções 12px em linhas de 24px, caixinha azul de
           16px. Com filtro ligado (a tela abre com Erro = Sim) o botão fica cheio na
           cor do tema (M-237, 02/12/2026: fundo e borda; antes só a borda azul).
           M-479: arrastar a linha muda a ordem das colunas (a caixa aberta do Filtrar
           vai junto); "Ordem original" volta a de fábrica. -->
      <PopoverRoot @update:open="aoAbrirFecharLayout">
        <PopoverTrigger as-child>
          <button
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="filtroLayoutLigado ? 'border-primary bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground' : ''"
            data-acao="layout-resumo"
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
            data-menu-layout-resumo
            class="z-[70] w-64 max-w-[calc(100vw-16px)] max-h-[var(--reka-popover-content-available-height)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
          >
            <div class="flex h-6 items-center gap-[6px] whitespace-nowrap px-1 text-xs">
              <button type="button" class="text-primary hover:underline" data-acao="layout-marcar-todas" @click="marcarColunasLayout(true)">Marcar todas</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-limpar" @click="marcarColunasLayout(false)">Limpar</button>
              <span class="text-muted-foreground">·</span>
              <button type="button" class="text-primary hover:underline" data-acao="layout-ordem-original" @click="ordemOriginal()">Ordem original</button>
            </div>
            <!-- M-721: as 6 primeiras colunas (paradas: sem alça, fora da ordem), com caixinha e Filtrar.
                 A busca da caixa delas encolhe a lista de valores. -->
            <div data-layout-fixas>
              <div v-for="c in fixasNoLayout" :key="c.chave">
                <div class="flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" :data-layout-fixa="c.chave">
                  <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      class="size-4 shrink-0 accent-primary"
                      :checked="mostraColuna(c.chave)"
                      :data-campo="`layout-${c.chave}`"
                      @change="mostrarColuna(c.chave, ($event.target as HTMLInputElement).checked)"
                    />
                    <span class="truncate">{{ c.rotulo }}</span>
                  </label>
                  <button
                    type="button"
                    class="ml-auto shrink-0 text-[11px] text-primary hover:underline"
                    :class="filtroLinhaLigado(c.chave) ? 'font-bold' : 'font-medium'"
                    :data-filtrar="c.chave"
                    :aria-expanded="filtroLayoutAberto === c.chave"
                    @click="alternarFiltroLayoutAberto(c.chave)"
                  >
                    {{ filtroLinhaLigado(c.chave) ? 'Filtro ligado' : 'Filtrar' }}
                  </button>
                </div>
                <div
                  v-if="filtroLayoutAberto === c.chave"
                  class="mx-1 mb-1 rounded border-[0.75px] bg-gray-50 px-1.5 py-1 dark:bg-muted/40"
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
                  <div class="flex h-6 items-center gap-2 text-xs">
                    <button type="button" class="text-primary hover:underline" :data-acao="`filtro-${c.chave}-marcar-todas`" @click="marcarTodasDoFiltro(c.chave, true)">Marcar todas</button>
                    <span class="text-muted-foreground">·</span>
                    <button type="button" class="text-primary hover:underline" :data-acao="`filtro-${c.chave}-limpar`" @click="marcarTodasDoFiltro(c.chave, false)">Limpar</button>
                  </div>
                  <div class="max-h-[132px] overflow-y-auto">
                    <label
                      v-for="o in opcoesNaCaixa(c.chave)"
                      :key="o.value"
                      class="flex h-6 cursor-pointer items-center gap-2 text-xs"
                      :title="o.label"
                    >
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="opcaoFiltroMarcada(c.chave, o.value)"
                        :data-opcao-filtro="`${c.chave}:${o.value}`"
                        @change="marcarOpcaoFiltro(c.chave, o.value, ($event.target as HTMLInputElement).checked)"
                      />
                      <span class="truncate">{{ o.label }}</span>
                    </label>
                  </div>
                </div>
              </div>
            </div>
            <div
              v-for="item in colunasOrdenadas"
              :key="item.chave"
              :class="classeDaColuna(item.chave)"
              :style="estiloDaColuna(item.chave)"
              :data-ordem-item="item.chave"
            >
              <div class="ordem-linha flex h-6 items-center gap-2 rounded px-1 text-xs hover:bg-muted/50" :data-layout-item="item.chave" @pointerdown="pegarColuna(item.chave, $event)">
                <span class="ordem-alca" :title="dicaDaAlca" aria-hidden="true" />
                <label class="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                  <input
                    type="checkbox"
                    class="size-4 shrink-0 accent-primary"
                    :checked="mostraColuna(item.chave)"
                    :data-campo="`layout-${item.chave}`"
                    @change="mostrarColuna(item.chave, ($event.target as HTMLInputElement).checked)"
                  />
                  <span class="truncate">{{ item.rotulo }}</span>
                </label>
                <button
                  v-if="item.filtro"
                  type="button"
                  class="ml-auto shrink-0 text-[11px] text-primary hover:underline"
                  :class="filtroLinhaLigado(item.filtro) ? 'font-bold' : 'font-medium'"
                  :data-filtrar="item.filtro"
                  :aria-expanded="filtroLayoutAberto === item.filtro"
                  @click="alternarFiltroLayoutAberto(item.filtro)"
                >
                  {{ filtroLinhaLigado(item.filtro) ? 'Filtro ligado' : 'Filtrar' }}
                </button>
              </div>
              <div
                v-if="item.filtro && filtroLayoutAberto === item.filtro"
                class="mx-1 mb-1 rounded border-[0.75px] bg-gray-50 px-1.5 py-1 dark:bg-muted/40"
                :data-caixa-filtro="item.filtro"
              >
                <!-- M-721: Resumo e Melhoria filtram pelo texto digitado (o Erro, como antes, sem busca). -->
                <input
                  v-if="ehFiltroDeTexto(item.filtro)"
                  :value="buscasTexto[item.filtro] ?? ''"
                  type="text"
                  autocomplete="off"
                  placeholder="Buscar..."
                  :aria-label="`Buscar em ${item.rotulo}`"
                  class="h-6 w-full rounded border bg-background px-1.5 text-xs"
                  :data-campo="`busca-filtro-${item.filtro}`"
                  @input="buscarTexto(item.filtro, ($event.target as HTMLInputElement).value)"
                />
                <div class="flex h-6 items-center gap-2 text-xs">
                  <button type="button" class="text-primary hover:underline" :data-acao="`filtro-${item.filtro}-marcar-todas`" @click="marcarTodasDoFiltro(item.filtro, true)">Marcar todas</button>
                  <span class="text-muted-foreground">·</span>
                  <button type="button" class="text-primary hover:underline" :data-acao="`filtro-${item.filtro}-limpar`" @click="marcarTodasDoFiltro(item.filtro, false)">Limpar</button>
                </div>
                <div
                  v-for="o in opcoesNaCaixa(item.filtro)"
                  :key="o.value"
                  class="flex h-6 items-center gap-2 text-xs"
                >
                  <label class="flex min-w-0 cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      class="size-4 shrink-0 accent-primary"
                      :checked="opcaoFiltroMarcada(item.filtro, o.value)"
                      :data-opcao-filtro="`${item.filtro}:${o.value}`"
                      @change="marcarOpcaoFiltro(item.filtro, o.value, ($event.target as HTMLInputElement).checked)"
                    />
                    <span class="truncate">{{ o.label }}</span>
                  </label>
                </div>
              </div>
            </div>
          </PopoverContent>
        </PopoverPortal>
      </PopoverRoot>
      <!-- Excel: as linhas da tela (com os filtros) e as colunas à vista. -->
      <button class="btn btn-sm h-7 py-0" :disabled="!linhasFiltradas.length" data-acao="excel-resumo" @click="exportarExcel">
        <Download class="h-4 w-4 mr-1" /> Excel
      </button>
      <!-- Atualizar: busca de novo, como em Cadastros › Lojas (o ícone gira enquanto carrega). -->
      <button class="btn btn-sm h-7 py-0" :disabled="carregando" data-acao="atualizar-resumo" @click="atualizar">
        <RefreshCw class="h-4 w-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
      </button>
      <!-- M-828: à direita, como na sub-aba Tarefas: "Selecionar todos" (as linhas da tela), a lixeira e
           "N linhas · N selecionadas" (no lugar do "N linha(s)"). A janela: o título "Excluir N linhas do
           Resumo?", o aviso amarelo, o texto e [Cancelar] [Excluir N]. -->
      <SelecaoLoteBarra :selecao="selecao" :data-cortado="cortado ? '1' : undefined">
        <template #janela>
          <p
            class="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-200"
            data-aviso="gerente"
          >{{ AVISO_EXCLUIR }}</p>
          <p class="text-xs" data-aviso="excluir-resumo">{{ TEXTO_EXCLUIR }}</p>
        </template>
      </SelecaoLoteBarra>
    </div>

    <!-- M-828: o fim da lixeira — "2 excluídas" ou "1 excluída; 1 recusada:" e as recusadas com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" />

    <div v-if="erroCarga" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2">
      <AlertCircle class="h-4 w-4" /> {{ erroCarga }}
    </div>

    <!-- Tabela no visual da sub-aba Tabela de Preços (M-198): moldura fina com
         raio de 4px, cabeçalho branco, nenhuma linha vertical e cada linha só
         com o traço de cima. Larguras fixas (table-fixed); Tarefa e Resumo
         dividem o resto e cortam com "…" (inteiro ao passar o mouse e, desde
         04/12/2026, ao clicar na linha: abre embaixo dela).
         M-237 (02/12/2026): .tabela-padrao (globals.css): cabeçalho e linha com o
         mouse na cor do tema, letra preta (11px/700 no cabeçalho, 12px/400 nas
         células); saiu o hover próprio. "Escreva a melhoria" continua cinza. -->
    <div class="border rounded overflow-auto max-h-[calc(100vh-320px)]" :aria-busy="carregando" data-tabela-resumo>
      <table class="tabela-padrao w-full min-w-[1000px] table-fixed text-xs border-collapse">
        <thead class="sticky top-0 bg-background z-10">
          <!-- Cabeçalho: 24px (h-6), 11px, peso 600, linha de 14px; Plataforma,
               Tarefa, Resumo e Melhoria à esquerda, como o conteúdo; as outras no centro. -->
          <tr>
            <!-- M-828: a caixinha de seleção na 1ª coluna (fora do Layout): marca/desmarca as linhas da tela. -->
            <th class="h-6 w-8 px-2 py-0 align-middle text-center" data-coluna="selecao">
              <input
                type="checkbox"
                class="size-4 align-middle accent-primary"
                :class="selecao.podeMarcar ? 'cursor-pointer' : 'cursor-not-allowed'"
                :checked="selecao.todosMarcados"
                :disabled="!selecao.podeMarcar || !selecao.itens.length"
                :title="selecao.podeMarcar ? 'Selecionar todas as linhas da tela' : selecao.dicaMarcar"
                aria-label="Selecionar todas as linhas da tela"
                data-acao="selecionar-todos-cabecalho"
                @change="selecao.alternarTodos()"
              />
            </th>
            <!-- M-721: as 6 primeiras também saem pelo Layout (mostraColuna). -->
            <th v-if="variosDeptos && mostraColuna('departamento')" class="h-6 w-[100px] px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px]" data-coluna="departamento">Centro de custo</th>
            <th v-if="ehMkt && mostraColuna('marcas')" class="h-6 w-[150px] px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px]" data-coluna="marcas">Marcas</th>
            <th v-if="ehMkt && mostraColuna('redes')" class="h-6 w-[150px] px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px]" data-coluna="redes">Redes sociais</th>
            <!-- M-728: Centro de custo e Agente só na Contas (Plataforma e Conta saem pelo mostraColuna). -->
            <th v-if="ehContas && mostraColuna('centro')" class="h-6 w-[150px] px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px]" data-coluna="centro">Centro de custo</th>
            <th v-if="ehContas && mostraColuna('agente')" class="h-6 w-[150px] px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px]" data-coluna="agente">Agente</th>
            <!-- M-828: Plataforma = só o símbolo (coluna mais estreita); Tarefa = só o título (estreita). -->
            <th v-if="mostraColuna('plataforma')" class="h-6 w-[80px] px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px]" data-coluna="plataforma">Plataforma</th>
            <th v-if="mostraColuna('conta')" class="h-6 w-[110px] px-2 py-0 align-middle text-center text-[11px] font-semibold leading-[14px]" data-coluna="conta">Conta</th>
            <th v-if="mostraColuna('equipe')" class="h-6 w-[110px] px-2 py-0 align-middle text-center text-[11px] font-semibold leading-[14px]" data-coluna="equipe">Equipe</th>
            <th v-if="mostraColuna('tarefa')" class="h-6 w-[130px] px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px]" data-coluna="tarefa">Tarefa</th>
            <th v-if="mostraColuna('data')" class="h-6 w-[130px] px-2 py-0 align-middle text-center text-[11px] font-semibold leading-[14px]" data-coluna="data">Data e hora</th>
            <!-- M-479: estas na ordem da pessoa (colunasNaTela), aqui e nas linhas. M-828: o "Resumo" se
                 chama "Erro" (a chave continua 'resumo') e a coluna Erro (Sim/Não) saiu. -->
            <template v-for="col in colunasNaTela" :key="col.chave">
            <th v-if="col.chave === 'resumo'" class="h-6 px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px]" data-coluna="resumo" v-bind="cabecalhoDaColuna('resumo')">Erro</th>
            <th v-else-if="col.chave === 'melhoria'" class="h-6 w-[230px] px-2 py-0 align-middle text-left text-[11px] font-semibold leading-[14px]" data-coluna="melhoria" v-bind="cabecalhoDaColuna('melhoria')">Melhoria</th>
            </template>
          </tr>
        </thead>
        <tbody>
          <!-- Linhas de 34px, só com o traço de cima; 12px. Clicar na linha (ou
               Enter com ela em foco) abre e fecha o texto inteiro embaixo dela. -->
          <template v-for="l in linhasFiltradas" :key="l.id">
          <tr
            class="h-[34px] border-t cursor-pointer"
            tabindex="0"
            :aria-expanded="abertas.has(l.id)"
            data-linha-resumo
            @click="alternarLinha(l.id)"
            @keydown.enter.self.prevent="alternarLinha(l.id)"
          >
            <!-- M-828: a caixinha só marca (o clique nela não abre a linha). -->
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="l" />
            </td>
            <td v-if="variosDeptos && mostraColuna('departamento')" class="px-2 py-1 text-left" data-coluna="departamento">
              <div class="truncate">{{ nomeDoDepto(l.depto) || '—' }}</div>
            </td>
            <td v-if="ehMkt && mostraColuna('marcas')" class="px-2 py-1 text-left" data-coluna="marcas">
              <div class="truncate" :title="textoMarcas(l)">{{ textoMarcas(l) }}</div>
            </td>
            <td v-if="ehMkt && mostraColuna('redes')" class="px-2 py-1 text-left" data-coluna="redes">
              <div class="truncate" :title="textoRedes(l)">{{ textoRedes(l) }}</div>
            </td>
            <td v-if="ehContas && mostraColuna('centro')" class="px-2 py-1 text-left" data-coluna="centro">
              <div class="truncate" :title="textoCentro(l)">{{ textoCentro(l) }}</div>
            </td>
            <td v-if="ehContas && mostraColuna('agente')" class="px-2 py-1 text-left" data-coluna="agente">
              <div class="truncate" :title="textoAgente(l)">{{ textoAgente(l) }}</div>
            </td>
            <!-- M-828: só o símbolo; o nome ao passar o mouse (title) e para o leitor de tela (sr-only). -->
            <td v-if="mostraColuna('plataforma')" class="px-2 py-1 text-left" data-coluna="plataforma">
              <span class="inline-flex align-middle" :title="rotuloPlataforma(l.plataforma)" :data-simbolo-plataforma="l.plataforma">
                <PlataformaSimbolo :plataforma="l.plataforma" :tamanho="16" decorativo />
                <span class="sr-only">{{ rotuloPlataforma(l.plataforma) }}</span>
              </span>
            </td>
            <td v-if="mostraColuna('conta')" class="px-2 py-1 text-center">
              <div class="truncate" :title="l.conta">{{ l.conta }}</div>
            </td>
            <td v-if="mostraColuna('equipe')" class="px-2 py-1 text-center">
              <div class="truncate" :title="textoEquipe(l)">{{ textoEquipe(l) }}</div>
            </td>
            <!-- M-828: só o título (o 1º item do texto da tarefa); o texto inteiro ao passar o mouse e na linha aberta. -->
            <td v-if="mostraColuna('tarefa')" class="px-2 py-1 text-left" data-coluna="tarefa">
              <div class="truncate" :title="l.tarefa">{{ tituloDaTarefa(l.tarefa) || '—' }}</div>
            </td>
            <td v-if="mostraColuna('data')" class="px-2 py-1 text-center tabular-nums whitespace-nowrap">{{ textoDataHora(l.executada_em) }}</td>
            <template v-for="col in colunasNaTela" :key="col.chave">
            <!-- M-828: a coluna "Erro" (o texto do resumo, como antes). -->
            <td v-if="col.chave === 'resumo'" class="px-2 py-1 text-left" data-coluna="resumo">
              <div class="truncate" :title="l.resumo || undefined">{{ l.resumo || '—' }}</div>
            </td>
            <!-- M-828: a Melhoria digitada na linha (qualquer linha): grava ao sair ou com Enter, Esc
                 desfaz; no erro do servidor, borda vermelha, o aviso no title e o texto continua. -->
            <td
              v-else-if="col.chave === 'melhoria'"
              class="px-1 py-1 text-left"
              :class="gravadas.has(l.id) ? 'bg-emerald-50 dark:bg-emerald-950' : ''"
              data-coluna="melhoria"
              @click.stop
            >
              <input
                :value="valorMelhoria(l)"
                type="text"
                placeholder="orientação ao gerente…"
                :readonly="!podeEditar"
                class="h-6 w-full min-w-0 rounded border bg-transparent px-1 text-xs"
                :class="errosMelhoria[l.id]
                  ? 'border-destructive ring-1 ring-destructive'
                  : podeEditar ? 'border-transparent focus:border-input focus:bg-background' : 'cursor-default border-transparent'"
                :title="tituloMelhoria(l)"
                :aria-label="`Melhoria: orientação ao gerente (${nomeDaLinha(l)})`"
                :aria-invalid="errosMelhoria[l.id] ? 'true' : undefined"
                data-campo="melhoria-equipe"
                @input="digitarMelhoria(l, $event)"
                @blur="gravarMelhoria(l, $event)"
                @keydown.enter.prevent="($event.target as HTMLInputElement).blur()"
                @keydown.escape.prevent="desfazerMelhoria(l, $event)"
              />
            </td>
            </template>
          </tr>
          <!-- A linha aberta: uma célula só, da largura da tabela (sem a cor do
               mouse e sem traço, pela .tabela-padrao). Tarefa, Resumo, o detalhe
               do erro e a Melhoria por inteiro, quebrando linha; dá para
               selecionar e copiar (o clique aqui não fecha). -->
          <tr v-if="abertas.has(l.id)" data-detalhe-resumo>
            <td :colspan="nColunas" class="px-2 pt-1 pb-3 text-left text-xs font-normal bg-muted/40">
              <dl class="grid max-w-[1100px] grid-cols-[64px_minmax(0,1fr)] gap-x-3 gap-y-1.5">
                <dt class="text-[11px] font-semibold leading-4 text-muted-foreground">Tarefa</dt>
                <dd class="whitespace-pre-wrap break-words leading-4" data-detalhe="tarefa">{{ l.tarefa }}</dd>
                <!-- M-828: o texto do resumo com o nome novo da coluna ("Erro"); o detalhe técnico do erro,
                     "Detalhe"; a Melhoria é a da equipe (`melhoria_equipe`), quando tem. -->
                <dt class="text-[11px] font-semibold leading-4 text-muted-foreground">Erro</dt>
                <dd class="whitespace-pre-wrap break-words leading-4" data-detalhe="resumo">{{ l.resumo || '—' }}</dd>
                <template v-if="l.erro && l.erro_detalhe">
                  <dt class="text-[11px] font-semibold leading-4 text-muted-foreground">Detalhe</dt>
                  <dd class="whitespace-pre-wrap break-words leading-4" data-detalhe="erro">{{ l.erro_detalhe }}</dd>
                </template>
                <template v-if="l.melhoria_equipe">
                  <dt class="text-[11px] font-semibold leading-4 text-muted-foreground">Melhoria</dt>
                  <dd class="whitespace-pre-wrap break-words leading-4" data-detalhe="melhoria">{{ l.melhoria_equipe }}<span v-if="quemEscreveuMelhoria(l)" class="block text-[11px] text-muted-foreground">{{ quemEscreveuMelhoria(l) }}</span></dd>
                </template>
              </dl>
            </td>
          </tr>
          </template>
          <!-- M-718: a leitura sem nenhuma linha do Gerente da área (depois da primeira leitura; com
               linhas escondidas pelos filtros do Layout, a tabela fica vazia como na Vendas). -->
          <tr v-if="vazio && lido && !linhas.length && !carregando && !erroCarga" class="border-t" data-resumo-vazio>
            <td :colspan="nColunas" class="px-2 py-6 text-center text-xs text-muted-foreground">{{ vazio }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
