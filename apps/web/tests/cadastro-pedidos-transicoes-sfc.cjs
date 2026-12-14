// Run from apps/web: node tests/cadastro-pedidos-transicoes-sfc.cjs
// Cadastros › Pedidos transições (M-172, Harry 29/11/2026): sub-aba nova do grupo Cadastros com o
// quadro de transições de situação dos pedidos de venda, no molde da Categoria de venda. Trava:
//  - a sub-aba (lib/navGroups): "Pedidos transições" em /cadastros/pedidos-transicoes, entre
//    "Marcas" e "Produtos categoria" pela A–Z, com a permissão `cadastro_produtos` (ver); o texto
//    da permissão cita a sub-aba; o Histórico tem o nome da página e da rota;
//  - o desenho (itens 2, 3 e 8): título "Cadastros" (M-413) sem frase; barra btn btn-sm h-7 py-0
//    (12px/500, 28px); cabeçalho 11px/600, célula 12px, linha 32px; as ações com a mesma largura e
//    a caixinha de 16px só de ver, no meio; Status em texto; dica "Usada N vezes de … a …";
//  - a lista (as 38 da carga, montadas de models/pedido_situacao.py, no JSON do contrato §4.2) em
//    A–Z por origem e destino;
//  - o Layout (item 4): um filtro por coluna, ações "Não"/"Sim", Status "Ativa"/"Inativa",
//    "Marcar todas · Limpar", cheio na cor do tema filtrado, "Nenhuma transição com estes filtros.";
//  - o Excel: todas as linhas no .csv do molde (BOM, aspas);
//  - a janela (itens 5 e 6): Novo cadastro / Editar cadastro com Fechar no canto; as situações em
//    campo sem seta ("—" vazio) com caixinhas de escolha única (GET /situacoes, A–Z; no Editar,
//    junta a situação inativa da linha); Ações; Status "Ativa" marcada no novo; título 16px/600,
//    rótulos 11px/600, campos 28px, menu 256px; o POST/PUT com o corpo do contrato; as recusas:
//    cinza da tela (campo vazio, nada vai ao servidor) e vermelhas do servidor.
// M-543 (Harry 06/12/2026, pedido do dono; substitui a coluna "Reserva" de texto da M-541):
//  - as colunas, nesta ordem: (caixinha de seleção), Situação de origem, Situação de destino,
//    Estornar contas, Lançar contas, Estornar estoque, Lançar estoque, Retornar reserva, Lançar
//    reserva, Status; sem a coluna Ações e sem a Reserva (nem no Layout, no Excel, na janela ou
//    na ajuda);
//  - Lançar contas, Retornar reserva e Lançar reserva iguais às de estoque: o mesmo desenho na
//    tabela (só de ver), as caixinhas da janela, o mesmo POST/PUT (`lancar_contas`,
//    `retornar_reserva`, `lancar_reserva`), o filtro "Não"/"Sim" no Layout e a coluna no Excel; a
//    API sem os campos = caixinhas vazias, sem quebrar; linha nova: as três vazias;
//  - os casos do pedido que a tela mostra: (a) Atendido → Em aberto com Lançar reserva marcada e
//    Retornar vazia; (b) Em aberto → Aguardando Cancelamento com Retornar; (c) Em aberto → Em
//    digitação com as duas vazias; (d) Em aberto → Atendido (Inativa) com Retornar; (e) Lançar
//    contas vazia em todas; (f) marcar e desmarcar grava e volta igual ao reabrir; (g) Excel com
//    as três; (h) sem coluna Ações, a lixeira exclui só as 2 marcadas, + Incluir cria (o POST leva
//    as três), clicar na linha abre a edição e as caixinhas da linha não abrem;
//  - incluir e excluir como Estoque › Produtos: barra Layout | Excel | Atualizar | + Incluir
//    (branco, a janela do antigo "+ Novo cadastro"); à direita Selecionar todos | lixeira |
//    "38 transições · 0 selecionadas" com o × de limpar; a seleção é só do que está na tela; a
//    lixeira (desligada sem seleção) pergunta com a lista, exclui uma por uma, relê e diz quantas
//    saíram e quais foram recusadas (com a frase do servidor); quem não mexe não vê + Incluir,
//    seleção nem lixeira, e o clique na linha não abre nada.
// O servidor é um DUBLÊ com os JSON do contrato (a rota é da frente SIT). Nenhuma rede. Os cliques
// de verdade (linha, caixinhas, barra, janelas) rodam num DOM do jsdom.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
// O DOM antes do Vue (o runtime-dom guarda o `document` ao carregar).
const { JSDOM } = require('jsdom')
const { window } = new JSDOM('<!doctype html><html><body></body></html>')
for (const nome of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'Text', 'Comment', 'Event', 'MouseEvent', 'getComputedStyle']) {
  globalThis[nome] = nome === 'window' ? window : window[nome]
}
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const transpile = (source) => ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')

// Ícones e o Popover do reka-ui como dublês: o Popover desenha o que tem dentro (o menu aparece no
// HTML para conferir as letras).
const icones = new Proxy({}, { get: (_, nome) => ({ name: String(nome), render: () => Vue.h('i', { 'data-icone': String(nome) }) }) })
const passa = (nome) => ({ name: nome, inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() })
const reka = {
  PopoverRoot: passa('PopoverRoot'),
  PopoverAnchor: passa('PopoverAnchor'),
  PopoverTrigger: passa('PopoverTrigger'),
  PopoverPortal: passa('PopoverPortal'),
  PopoverContent: {
    name: 'PopoverContent',
    inheritAttrs: false,
    setup: (_, { slots, attrs }) => () => Vue.h('div', { ...attrs, 'data-stub': 'PopoverContent' }, slots.default?.()),
  },
}
const libs = new Map()
function requerer(nome) {
  if (nome === 'lucide-vue-next') return icones
  if (nome === 'reka-ui') return reka
  if (nome === 'vue') return Vue
  const m = /^~\/(lib|composables)\/(.+)$/.exec(nome)
  if (!m) return require(nome)
  if (!libs.has(nome)) {
    const exp = {}
    new Function('exports', 'require', transpile(ler(`../${m[1]}/${m[2]}.ts`)))(exp, requerer)
    libs.set(nome, exp)
  }
  return libs.get(nome)
}
const nav = requerer('~/lib/navGroups')
const az = (a, b) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })

// ═══════════════════════════════════════════════ a carga (a MESMA do servidor) e o dublê
// As 13 situações e as 38 transições de models/pedido_situacao.py (as da migration 0532).
const modelo = ler('../../api/app/models/pedido_situacao.py')
const blocoSit = modelo.slice(modelo.indexOf('SITUACOES_DA_CARGA: dict'), modelo.indexOf('\n}\n', modelo.indexOf('SITUACOES_DA_CARGA: dict')))
const SITUACOES = [...blocoSit.matchAll(/^\s+(\d+): "([^"]+)",/gm)].map((m) => ({ id: Number(m[1]), nome: m[2] }))
assert.equal(SITUACOES.length, 13)
const blocoTr = modelo.slice(modelo.indexOf('TRANSICOES_INICIAIS: tuple'), modelo.indexOf('\n)\n', modelo.indexOf('TRANSICOES_INICIAIS: tuple')))
const bool = (s) => s === 'True'
const CARGA = [...blocoTr.matchAll(/\((\d+), (\d+), (True|False), (True|False), (True|False), (True|False)\)/g)]
  .map((m) => [Number(m[1]), Number(m[2]), bool(m[3]), bool(m[4]), bool(m[5]), bool(m[6])])
assert.equal(CARGA.length, 38)
const sit = (id) => ({ id, nome: SITUACOES.find((s) => s.id === id).nome })
const EM_ABERTO = 6
const USOS = {
  '83955-9': { vezes: 455, primeira: '15/10/2026', ultima: '29/11/2026' },
  '83955-6': { vezes: 1, primeira: '02/11/2026', ultima: '02/11/2026' },
  '9-6': { vezes: 1462, primeira: '15/10/2026', ultima: '29/11/2026' },
  '83957-84677': { vezes: 3, primeira: '28/11/2026', ultima: '28/11/2026' },
}
// O objeto `Transicao` do contrato §4.2, com os três campos da M-543 como a carga inicial do
// pedido (item 3) os deixa: Lançar reserva = destino Em aberto (a Reserva "Ativa" da M-541);
// Retornar reserva = senão, Estornar ou Lançar estoque marcado ("Desativar"); Lançar contas vazia.
const transicao = ([o, d, ec, ee, le, ativa]) => ({
  id: `tr-${o}-${d}`,
  origem: sit(o),
  destino: sit(d),
  estornar_contas: ec,
  lancar_contas: false,
  estornar_estoque: ee,
  lancar_estoque: le,
  retornar_reserva: d !== EM_ABERTO && (ee || le),
  lancar_reserva: d === EM_ABERTO,
  ativa,
  usos: USOS[`${o}-${d}`] ?? null,
  criado_em: '2026-11-29T19:10:56-03:00',
  atualizado_em: '2026-11-29T19:10:56-03:00',
})
// Como o servidor manda: A–Z pelo nome da origem e depois do destino.
const LISTA = CARGA.map(transicao).sort((a, b) => az(a.origem.nome, b.origem.nome) || az(a.destino.nome, b.destino.nome))
// A API de antes da M-543: sem os três campos.
const NOVOS = ['lancar_contas', 'retornar_reserva', 'lancar_reserva']
const SEM_NOVOS = LISTA.map((t) => Object.fromEntries(Object.entries(t).filter(([k]) => !NOVOS.includes(k))))
const ACOES = ['estornar_contas', 'lancar_contas', 'estornar_estoque', 'lancar_estoque', 'retornar_reserva', 'lancar_reserva']
const TITULOS = ['Estornar contas', 'Lançar contas', 'Estornar estoque', 'Lançar estoque', 'Retornar reserva', 'Lançar reserva']
const SITUACOES_AZ = [...SITUACOES].sort((a, b) => az(a.nome, b.nome))
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
const porId = (id) => LISTA.find((t) => t.id === id)
const parDe = (t) => `${t.origem.nome} → ${t.destino.nome}`
// A carga confere com o quadro de 29/11 (item 3): 3 com Lançar reserva, 13 com Retornar reserva.
assert.equal(LISTA.filter((t) => t.lancar_reserva).length, 3)
assert.equal(LISTA.filter((t) => t.retornar_reserva).length, 13)

// O dublê da API. `vivo`: guarda a lista e aplica o POST, o PUT e o DELETE (o reabrir mostra o
// que foi gravado; a linha excluída some da releitura).
function dubleApi({ respostas = {}, lista = LISTA, podeEditar, vivo = false } = {}) {
  const calls = []
  let banco = vivo ? structuredClone(lista) : null
  const campos = (b) => ({
    origem: sit(b.origem_id), destino: sit(b.destino_id),
    ...Object.fromEntries(ACOES.map((c) => [c, !!b[c]])), ativa: b.ativa !== false,
  })
  const api = async (url, opts = {}) => {
    const method = opts.method || 'GET'
    calls.push({ url, method, body: opts.body })
    const r = respostas[`${method} ${url}`]
    if (typeof r === 'function') return r(opts)
    if (r instanceof Error) throw r
    if (r !== undefined) return structuredClone(r)
    if (url === '/api/pedido-transicoes' && method === 'GET') {
      const out = { transicoes: structuredClone(banco ?? (typeof lista === 'function' ? lista() : lista)) }
      if (podeEditar !== undefined) out.pode_editar = podeEditar
      return out
    }
    if (url === '/api/pedido-transicoes/situacoes') return { situacoes: structuredClone(SITUACOES_AZ) }
    const id = url.split('/').pop()
    if (method === 'DELETE') {
      if (banco) banco = banco.filter((t) => t.id !== id)
      return null
    }
    if (method === 'PUT' && banco) {
      const t = banco.find((x) => x.id === id)
      Object.assign(t, campos(opts.body))
      return structuredClone(t)
    }
    if (method === 'POST' && banco) {
      const t = { id: `tr-nova-${banco.length}`, ...campos(opts.body), usos: null }
      banco.push(t)
      banco.sort((a, b) => az(a.origem.nome, b.origem.nome) || az(a.destino.nome, b.destino.nome))
      return structuredClone(t)
    }
    return {}
  }
  return { api, calls }
}

// ═══════════════════════════════════════════════ a sub-aba (lib/navGroups)
{
  // M-692 (10/12/2026): as sub-abas viraram grupos; Pedidos transições é a aba Transições do grupo
  // Pedidos, depois de Situação (A–Z), com a mesma permissão.
  const grupos = nav.TABS_CADASTROS_GRUPO.map((t) => t.label)
  // M-731: o Atendimento no fim, depois de Venda (fora da A–Z).
  assert.deepEqual(grupos, ['Conciliação', 'Estoque', 'Financeiro', 'Marketing', 'Pedidos', 'Venda', 'Atendimento'], 'Pedidos entre Marketing e Venda (A–Z)')
  const pedidos = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Pedidos')
  assert.deepEqual(pedidos.abas.map((t) => t.label), ['Serviços', 'Situação', 'Transições'], 'Transições depois de Serviços e Situação (A–Z; M-832: a Reembolso saiu)')
  const aba = pedidos.abas.find((t) => t.label === 'Transições')
  assert.deepEqual(aba, { to: '/cadastros/pedidos-transicoes', label: 'Transições', resource: 'cadastro_produtos' })
  assert.ok(!nav.TABS_CADASTROS.some((t) => t.label === 'Pedidos transições' || t.label === 'Transições'), 'só dentro do grupo')
  const ver = { role: 'user', permissions: { cadastro_produtos: { view: true } } }
  const nao = { role: 'user', permissions: { cadastro: { view: true }, marcas: { view: true }, segmentos: { view: true } } }
  const so = (u) => nav.allowedTabs(pedidos.abas, u).map((t) => t.label)
  assert.ok(so(ver).includes('Transições'), 'quem vê Produtos vê a aba')
  assert.ok(!so(nao).includes('Transições'), 'as outras permissões de Cadastros não abrem')
  assert.ok(!so({ role: 'user', permissions: { cadastro_produtos: { edit: true } } }).includes('Transições'), 'edit sem view não abre')
  assert.ok(so({ role: 'admin' }).includes('Transições'))
  assert.ok(!nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, nao).some((g) => g.label === 'Pedidos'), 'sem a permissão, nem o grupo')
  assert.ok(nav.tabRoutes(pedidos).includes('/cadastros/pedidos-transicoes'), 'o grupo Pedidos fica marcado nela')
  // A aba Cadastros fica marcada nela também.
  const cadastros = nav.TABS_CADASTROS.find((t) => t.label === 'Cadastros')
  assert.ok(nav.tabRoutes(cadastros).includes('/cadastros/pedidos-transicoes'))
  // O texto da permissão (tela Permissões) cita a sub-aba; o recurso existe no servidor.
  const can = ler('../composables/useCan.ts')
  assert.match(can, /cadastro_produtos: 'Produtos — sub-abas [^']*Pedidos transições[^']*\(ver; criar, editar e excluir só admin\)',/)
  assert.match(ler('../../api/app/schemas/permissions.py'), /"cadastro_produtos",/)
  // O Histórico: o nome da página e o da rota (vieram da BASE).
  const nomes = ler('../../api/app/historico/nomes.py')
  // M-692: Cadastros › Pedidos › Transições (o nome de antes fica em TELAS_RENOMEADAS).
  assert.ok(nomes.includes('    "/cadastros/pedidos-transicoes": "Cadastros › Pedidos › Transições",'))
  assert.ok(nomes.includes('    "/api/pedido-transicoes": "Cadastros › Pedidos › Transições",'))
  assert.ok(nomes.includes('    "Cadastros › Pedidos transições": "Cadastros › Pedidos › Transições",'))
}

// ═══════════════════════════════════════════════ SFC: o desenho
const ARQ = '../pages/cadastro-pedidos-transicoes.vue'
const fonte = ler(ARQ)
const { descriptor, errors } = parse(fonte, { filename: ARQ })
assert.deepEqual(errors, [])
const tpl = descriptor.template.content
const script = descriptor.scriptSetup.content
{
  assert.match(script, /definePageMeta\(\{\s*path: '\/cadastros\/pedidos-transicoes',\s*middleware: \['permission'\],\s*permission: \{ resource: 'cadastro_produtos', action: 'view' \},\s*\}\)/)
  // M-413: o topo de Cadastros (título "Cadastros" + 1ª fileira) com a 2ª fileira e a barra; sem
  // RouteTabs nem PageHeader (saiu o título "Pedidos transições").
  assert.match(tpl, /^\s*<div class="space-y-4 lg:-mb-\[3px\]">\s*(<!--[\s\S]*?-->\s*)?<CadastrosTopo>\s*<CadastrosSubAbas \/>/, 'o topo com as duas fileiras')
  assert.doesNotMatch(tpl, /<RouteTabs\b|<PageHeader\b/)
  assert.doesNotMatch(script, /TABS_CADASTROS|PopoverAnchor/)
  // Nenhum texto novo cita o sistema de hoje nem diz "loja".
  assert.doesNotMatch(fonte, /bling|loja/i)
  // M-543: a Reserva de texto da M-541 saiu inteira (coluna, filtro, Excel, ajuda, janela e conta).
  assert.doesNotMatch(fonte, /reservaDe|reservaTexto|RESERVAS|cadReserva|SITUACAO_EM_ABERTO|data-campo="reserva"|data-reserva-cadastro|'Reserva'|>Reserva</)
  assert.doesNotMatch(fonte, /Fica como está|'Desativar'/)
  // M-543: sem a coluna Ações (lápis e lixeira por linha) e sem o "+ Novo cadastro".
  assert.doesNotMatch(fonte, /\bPencil\b|data-acao="editar"|data-acao="excluir"|data-acao="novo-cadastro"|>Ações<\/th>|data-coluna="acoes"/)
  assert.doesNotMatch(tpl, /Novo cadastro<\/button>|> Novo cadastro/)
  // A barra: Layout | Excel | Atualizar | + Incluir, todos btn btn-sm h-7 py-0.
  const acoes = tpl.slice(tpl.indexOf('<template #barra>'), tpl.indexOf('</CadastrosTopo>'))
  assert.ok(acoes.length > 0, 'a barra no slot do topo')
  // M-413: a barra são os botões antes do menu do Layout (o espaço e a quebra vêm do CadastrosTopo).
  const barra = acoes.slice(0, acoes.indexOf('<PopoverPortal>'))
  const ordem = ['Layout', '> Excel', '> Atualizar', '> Incluir'].map((t) => barra.indexOf(t))
  assert.ok(ordem.every((i, k) => i > 0 && (k === 0 || i > ordem[k - 1])), 'Layout, Excel, Atualizar, + Incluir')
  const botoes = [...barra.matchAll(/<button\b[^>]*>/g)].map((m) => m[0])
  assert.equal(botoes.length, 4)
  for (const b of botoes) assert.match(b, /class="btn btn-sm (btn-primary )?h-7 py-0"/, 'btn btn-sm h-7 py-0 (12px/500, 28px)')
  // M-241 (02/12/2026): filtro ligado CHEIO na cor da aba ativa (fundo e borda --primary).
  assert.match(barra, /<button\s+type="button"\s+class="btn btn-sm h-7 py-0"\s+:class="\{ 'border-primary bg-primary text-primary-foreground hover:bg-primary\/90 hover:text-primary-foreground': filtroLigado \}"\s+data-acao="layout"\s*>\s*Layout\s*<ChevronDown class="h-3 w-3 ml-1" \/>/, 'Layout ▾ cheio na cor do tema quando filtra')
  assert.doesNotMatch(barra, /border-blue-400/)
  assert.match(barra, /<button\s+class="btn btn-sm h-7 py-0"\s+:disabled="!linhas\.length"\s+title="Baixar todas as informações desta tabela"\s+data-acao="excel"\s+@click="baixarExcel"\s*>\s*<Download class="h-4 w-4 mr-1" \/> Excel/)
  // M-413: Atualizar cheio na cor do tema (o mesmo efeito e o mesmo símbolo).
  assert.match(barra, /<button class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="load">\s*<RefreshCw[^>]*\/> Atualizar/)
  assert.doesNotMatch(barra, /btn-ghost/)
  // M-543: "+ Incluir" BRANCO (sem btn-primary), só para quem mexe; abre a janela do novo cadastro.
  assert.match(barra, /<button v-if="podeEditar" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir" @click="abrirCadastro\(\)">\s*<Plus class="size-4 mr-1" \/> Incluir\s*<\/button>/, '+ Incluir branco, só para quem mexe')
  // M-543: à direita da barra (ml-auto, depois do menu do Layout): Selecionar todos | lixeira |
  // contador com o × (o × só com seleção); Selecionar todos e a lixeira só para quem mexe.
  // Revisão (06/12): o grupo termina na borda direita da tabela (a margem da direita é o que sobra
  // além dos 72rem da moldura max-w-6xl; em tela larga ele não fica solto longe da tabela) e a
  // lixeira é quadrada como a do modelo (28px; no celular, 40px, a altura dos botões lá).
  const direita = acoes.slice(acoes.indexOf('</PopoverRoot>'))
  assert.match(direita, /<div class="ml-auto mr-\[max\(0px,calc\(100%_-_72rem\)\)\] flex items-center gap-2" data-selecao>\s*<template v-if="podeEditar">\s*<label class="flex cursor-pointer items-center gap-1\.5 whitespace-nowrap text-xs font-medium">\s*<input\s+type="checkbox"\s+class="size-4 shrink-0 accent-primary"\s+:checked="todasSelecionadas"\s+:disabled="!transicoesVisiveis\.length"\s+data-acao="selecionar-todos"\s+@change="alternarTodas"\s*\/>\s*Selecionar todos\s*<\/label>/)
  assert.match(direita, /<button\s+type="button"\s+class="btn btn-sm h-7 w-7 p-0 max-lg:w-10"\s+:disabled="!selecionadas\.length"\s+title="Excluir selecionadas"\s+aria-label="Excluir selecionadas"\s+data-acao="excluir-selecionadas"\s+@click="pedirExclusao"\s*>\s*<Trash2 class="size-4" \/>\s*<\/button>\s*<\/template>/, 'a lixeira, desligada sem seleção')
  assert.match(direita, /<span class="flex items-center gap-1 whitespace-nowrap text-xs text-muted-foreground" data-contador>\s*\{\{ contador \}\}\s*<button\s+v-if="selecionadas\.length"[\s\S]*?title="Limpar seleção"[\s\S]*?@click="limparSelecao"\s*>×<\/button>/)
  // O menu do Layout: o do molde. M-413: preso no botão (sem âncora), alinhado à esquerda dele.
  assert.doesNotMatch(tpl, /PopoverAnchor/)
  assert.match(acoes, /side="bottom"\s+align="start"\s+:side-offset="4"\s+:collision-padding="8"\s+data-menu-layout/)
  assert.doesNotMatch(acoes, /align="end"/)
  assert.match(acoes, /data-menu-layout[\s\S]{0,40}class="z-\[70\] max-w-\[calc\(100vw-16px\)\][^"]*rounded-md border bg-background p-2 shadow-lg"/)
  assert.match(acoes, /class="px-1 pb-1 text-\[11px\] font-semibold">\{\{ f\.titulo \}\}/)
  // M-241: Marcar todas · Limpar na cor do tema (text-primary = --tema-texto); caixinhas accent-primary.
  assert.equal((acoes.match(/class="text-primary hover:underline"/g) || []).length, 2, 'Marcar todas · Limpar na cor do tema')
  assert.doesNotMatch(acoes, /rgb\(36,99,235\)/)
  assert.match(acoes, /type="checkbox"\s+class="size-4 shrink-0 accent-primary"\s+:checked="marcado\(f\.campo, v\)"/)
  assert.match(acoes, />Marcar todas<\/button>\s*<span class="text-muted-foreground">·<\/span>\s*<button[\s\S]{0,400}>Limpar<\/button>/)
  // A tabela. M-241 (02/12/2026): no padrão do tema (.tabela-padrao): cabeçalho e linha com o
  // mouse na cor do tema, tudo no centro e só a Situação de origem à esquerda (M-543: text-left,
  // ela não é mais a 1ª coluna), sem linha vertical, uma moldura só (0,75px, raio 4px).
  const ths = [...tpl.matchAll(/<th\b[^>]*>([^<]*)<\/th>/g)]
  assert.deepEqual(ths.map((m) => m[1]), ['', 'Situação de origem', 'Situação de destino', '{{ a.titulo }}', 'Status'])
  assert.deepEqual(ths.map((m) => m[0].replace(/>[^<]*<\/th>$/, '>')), [
    '<th v-if="podeEditar" class="px-2 py-2" aria-label="Seleção">',
    '<th class="px-2 py-2 text-left">',
    '<th class="px-2 py-2">',
    '<th v-for="a in ACOES" :key="a.campo" class="px-2 py-2">',
    '<th class="px-2 py-2">',
  ], 'cabeçalho só com o recuo (letra, cor e alinhamento da classe comum)')
  assert.match(tpl, /<thead class="sticky top-0 z-10">/, 'sem o fundo cinza')
  // M-413: rola por dentro (cabeçalho parado) só a partir de 1024px, até 100vh − 340px (M-692; eram 290) e nunca
  // menos de 240px. M-543: a moldura vai até 1152px (max-w-6xl) com as dez colunas.
  assert.match(tpl, /<div class="rounded border-\[0\.75px\] overflow-x-auto lg:overflow-auto lg:max-h-\[max\(240px,calc\(100vh-340px\)\)\] max-w-6xl" data-tabela-transicoes>/, 'uma moldura só, por fora')
  // Simetria: table-fixed; as duas situações sem largura (dividem o resto); as seis ações iguais.
  // M-543: não encolhe abaixo de 1136px (32 + 2 × 176 + 6 × 112 + 80).
  assert.match(tpl, /<table class="tabela-padrao w-full min-w-\[1136px\] table-fixed text-sm border-collapse">/)
  const cols = [...tpl.matchAll(/<col\b([^>]*)\/>/g)].map((m) => m[1].trim())
  assert.deepEqual(cols, [
    'v-if="podeEditar" class="w-8" data-coluna="selecao"',
    'data-coluna="origem"', 'data-coluna="destino"',
    'v-for="a in ACOES" :key="a.campo" class="w-[112px]" data-coluna="acao"',
    'class="w-[80px]" data-coluna="status"',
  ])
  const iLinha = tpl.indexOf('v-for="t in transicoesVisiveis"')
  const linha = tpl.slice(tpl.lastIndexOf('<tr', iLinha), tpl.indexOf('</tr>', iLinha))
  assert.ok(linha.length > 0, 'as linhas vêm de transicoesVisiveis')
  // M-543: a linha inteira abre a janela (cursor de mão só para quem mexe).
  assert.match(linha, /^<tr\s+v-for="t in transicoesVisiveis"\s+:key="t\.id"\s+class="h-8"\s+:class="\{ 'cursor-pointer': podeEditar \}"\s+:title="dicaUsos\(t\)"\s+:data-transicao="par\(t\)"\s+:tabindex="podeEditar \? 0 : undefined"\s+@click="abrirLinha\(t\)"\s+@keydown\.enter\.self="abrirLinha\(t\)"\s*>/, 'linha de 32px, dica, clique (e Enter) abre')
  // A caixinha de seleção: a 1ª, só para quem mexe; a célula segura o clique (não abre a janela).
  assert.match(linha, /<td v-if="podeEditar" class="px-2 py-1 text-center" data-coluna="selecao" @click\.stop>\s*<input\s+type="checkbox"\s+class="size-4 align-middle cursor-pointer accent-primary"\s+:checked="selecionada\(t\)"\s+:aria-label="`Selecionar \$\{par\(t\)\}`"\s+data-selecionar\s+@change="alternarSelecao\(t\)"\s*\/>\s*<\/td>/)
  assert.match(linha, /<td class="px-2 py-1 truncate text-left" data-coluna="origem">\{\{ t\.origem\.nome \}\}<\/td>/)
  assert.match(linha, /<td class="px-2 py-1 truncate" data-coluna="destino">\{\{ t\.destino\.nome \}\}<\/td>/)
  // As seis ações DO MESMO JEITO (um v-for só): caixinha de 16px só de ver (sem clique nem foco),
  // no meio da célula; o span em volta segura o clique (não abre a janela).
  assert.match(linha, /<td v-for="a in ACOES" :key="a\.campo" class="px-2 py-1" :data-coluna="a\.campo">\s*<span class="inline-flex align-middle" data-caixinha-acao @click\.stop>\s*<input\s+type="checkbox"\s+class="size-4 pointer-events-none accent-primary"\s+:checked="acaoMarcada\(t, a\.campo\)"\s+tabindex="-1"\s+aria-disabled="true"\s+:aria-label="`\$\{a\.titulo\}: \$\{simNao\(acaoMarcada\(t, a\.campo\)\)\}`"\s+@click\.prevent\s*\/>\s*<\/span>\s*<\/td>/)
  assert.equal((linha.match(/<input\b/g) || []).length, 2, 'a de seleção e a das ações (v-for)')
  assert.match(linha, /data-coluna="status"\s*>\{\{ statusTexto\(t\) \}\}<\/td>/, 'Status em texto')
  for (const td of linha.match(/<td\b[^>]*>/g)) assert.doesNotMatch(td, /border|text-xs/, td)
  assert.equal((tpl.match(/:colspan="nColunas"/g) || []).length, 3, 'as linhas de aviso ocupam todas as colunas')
  assert.match(tpl, /<tr v-else-if="!transicoesVisiveis\.length" data-aviso="sem-linhas-filtro">\s*<td :colspan="nColunas"[^>]*>Nenhuma transição com estes filtros\.<\/td>/)
  assert.doesNotMatch(tpl, /colspan="\d+"/)
  // A janela: título 16px/600 e Fechar no canto; rótulos 11px/600; campos de 28px sem seta; menu de 256px.
  const janela = tpl.slice(tpl.indexOf('data-janela="cadastro"'), tpl.indexOf('data-janela="excluir"'))
  assert.match(janela, /<h3 class="text-base font-semibold">\{\{ cadEditando \? 'Editar cadastro' : 'Novo cadastro' \}\}<\/h3>\s*<button type="button" class="p-1 hover:bg-muted rounded" title="Fechar"[^>]*@click="fecharCadastro"><X /)
  assert.equal((janela.match(/<div class="text-\[11px\] font-semibold leading-\[14px\]">/g) || []).length, 3, 'rótulos 11px/600: situação (×2 pelo v-for), Ações e Status')
  assert.match(janela, /<button\s+type="button"\s+class="mt-1 flex h-7 w-full items-center rounded border border-input bg-background px-2 text-left text-sm"/, 'campo de 28px')
  assert.match(janela, /\{\{ nomeDoCampo\(c\.campo\) \?\? '—' \}\}/, 'vazio "—"')
  assert.doesNotMatch(janela, /<select|ChevronDown|Chevron/, 'campo sem seta')
  assert.match(janela, /:data-menu-situacao="c\.campo"\s+class="z-\[70\] w-64 max-w-\[calc\(100vw-16px\)\] max-h-72 overflow-y-auto rounded-md border bg-background p-2 shadow-lg"/, 'menu de 256px, por cima da janela')
  assert.match(janela, /type="checkbox"\s+class="size-4 shrink-0"\s+:checked="valorDoCampo\(c\.campo\) === s\.id"/, 'caixinhas de escolha única')
  // As seis ações da janela (as três novas iguais às de estoque).
  assert.match(janela, /<label v-for="a in ACOES" :key="a\.campo" class="flex cursor-pointer items-center gap-2 text-xs">\s*<input v-model="cadAcoes\[a\.campo\]" type="checkbox" class="size-4 shrink-0" :data-acao-campo="a\.campo" \/>/)
  assert.match(janela, /v-model="cadAtiva" type="checkbox" class="size-4 shrink-0" data-campo="ativa" \/>\s*Ativa/)
  assert.match(janela, /<p v-if="cadAviso" class="text-xs text-muted-foreground" data-aviso="campos-vazios">/, 'campo vazio em cinza')
  assert.match(janela, /v-if="cadErro"\s+class="rounded border border-destructive\/50 bg-destructive\/10 px-3 py-2 text-xs text-destructive/, 'recusa em vermelho')
  assert.match(janela, />Cancelar<\/button>\s*<button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="cadSalvando" data-acao="salvar-cadastro" @click="salvarCadastro">[\s\S]{0,80}Salvar/, 'Cancelar | Salvar')
  // A lixeira das marcadas: a janela de sempre, com a lista; Cancelar | Excluir.
  const exc = tpl.slice(tpl.indexOf('data-janela="excluir"'))
  assert.match(exc, /<h3 class="text-base font-semibold">\{\{ excluindo\.length === 1 \? 'Excluir cadastro' : 'Excluir cadastros' \}\}<\/h3>\s*<p class="text-xs" data-texto="excluir">\{\{ textoExclusao \}\}<\/p>/)
  assert.match(exc, /<ul v-if="excluindo\.length > 1"[^>]*data-lista-excluir>\s*<li v-for="t in excluindo" :key="t\.id">\{\{ par\(t\) \}\}<\/li>/)
  assert.match(exc, />Cancelar<\/button>\s*<button\s+type="button"\s+class="btn btn-sm btn-destructive h-7 py-0"[\s\S]{0,120}data-acao="confirmar-exclusao"[\s\S]{0,400}<template v-else>Excluir<\/template>\s*<\/button>/)
}

// ═══════════════════════════════════════════════ o setup de verdade com o dublê do servidor
// M-413: o CadastrosTopo DE VERDADE (não uma caixa vazia): o título, as fileiras e a barra.
const CadastrosTopo = (() => {
  const { descriptor: d, errors: e } = parse(ler('../components/CadastrosTopo.vue'), { filename: 'CadastrosTopo.vue' })
  assert.deepEqual(e, [])
  const s = compileScript(d, { id: 'ct', inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(s.content))(requerer, mod, mod.exports)
  return mod.exports.default
})()
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')

// A página compilada com as funções que o Nuxt dá sozinho (dublês) e o dublê da API.
function fabricar({ role = 'admin', podeEditar = role === 'admin', ...opcoes } = {}) {
  const sfc = compileScript(descriptor, { id: 'pt' })
  const t = compileTemplate({ source: tpl, filename: ARQ, id: 'pt', compilerOptions: { isTS: true, bindingMetadata: sfc.bindings } })
  assert.deepEqual(t.errors, [])
  const { api, calls } = dubleApi({ podeEditar, ...opcoes })
  const ajudas = []
  const g = {
    ref: Vue.ref,
    computed: Vue.computed,
    definePageMeta: () => {},
    useAjuda: (a) => ajudas.push(a),
    useAuthStore: () => ({ user: { role } }),
    useApi: () => ({ api }),
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(sfc.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(t.code))(requerer, tmod, tmod.exports)
  return { comp: mod.exports.default, render: tmod.exports.render, calls, ajudas }
}
function registrar(a) {
  a.config.warnHandler = () => {}
  a.component('CadastrosTopo', CadastrosTopo)
  for (const n of ['RouteTabs', 'CadastrosSubAbas']) {
    a.component(n, { inheritAttrs: false, setup: (_, { slots }) => () => Vue.h('span', { 'data-stub': n }, slots.default?.()) })
  }
  return a
}

// HTML de SSR: o setup tem `await load()`: roda uma vez dentro de um app (Suspense) e guarda o
// estado; cada html() desenha de novo com esse mesmo estado.
async function pagina(opcoes = {}) {
  const { comp, render, calls, ajudas } = fabricar(opcoes)
  const app = (raiz) => registrar(Vue.createSSRApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(raiz) }) }))
  let bruto = null
  await renderToString(app({ ...comp, render, async setup(props, ctx) { bruto = await comp.setup(props, ctx); return bruto } }))
  const estado = Vue.proxyRefs(bruto)
  const filho = { ...comp, render, setup: () => bruto }
  const html = async () => semComentarios(await renderToString(app(filho)))
  return { estado, calls, html, ajudas }
}

// No DOM do jsdom (os cliques de verdade).
const esperar = async () => {
  for (let i = 0; i < 6; i++) {
    await new Promise((r) => setTimeout(r, 0))
    await Vue.nextTick()
  }
}
async function montar(opcoes = {}) {
  const { comp, render, calls } = fabricar(opcoes)
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = registrar(Vue.createApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h({ ...comp, render }) }) }))
  const info = console.info
  console.info = () => {} // o aviso de "experimental" do <Suspense>
  try {
    app.mount(el)
    await esperar()
  } finally {
    console.info = info
  }
  const $ = (sel) => el.querySelector(sel)
  const clicar = async (alvo) => {
    const no = typeof alvo === 'string' ? $(alvo) : alvo
    assert.ok(no, `achou ${alvo}`)
    no.click()
    await esperar()
  }
  const linhaDe = (par) => [...el.querySelectorAll('tr[data-transicao]')].find((tr) => tr.dataset.transicao === par)
  return { el, calls, $, clicar, linhaDe, fechar: () => { app.unmount(); el.remove() } }
}

const pares = (lista) => lista.map(parDe)
// A tabela do HTML (sem os menus): o pedaço da moldura.
const tabelaDe = (h) => h.slice(h.indexOf('data-tabela-transicoes'), h.indexOf('</table>'))
// As caixinhas das ações de uma linha do HTML: { campo: marcada }.
function caixasDe(h, par) {
  const tab = tabelaDe(h)
  const i = tab.indexOf(`data-transicao="${par}"`)
  assert.ok(i > 0, par)
  const tr = tab.slice(i, tab.indexOf('</tr>', i))
  const r = {}
  for (const m of tr.matchAll(/data-coluna="([a-z_]+)"><span class="inline-flex align-middle" data-caixinha-acao(?:="")?><input type="checkbox" class="size-4 pointer-events-none accent-primary"( checked)? tabindex="-1" aria-disabled="true" aria-label="([^"]+)">/g)) {
    r[m[1]] = !!m[2]
    assert.equal(m[3], `${TITULOS[ACOES.indexOf(m[1])]}: ${m[2] ? 'Sim' : 'Não'}`)
  }
  assert.deepEqual(Object.keys(r), ACOES, `${par}: as seis, na ordem`)
  return r
}
const so = (...marcadas) => Object.fromEntries(ACOES.map((c) => [c, marcadas.includes(c)]))

;(async () => {
  // A lista: as 38 em A–Z por origem e destino; uma leitura só; quem mexe vem do servidor.
  {
    const { estado, calls, html } = await pagina()
    assert.deepEqual(calls.map((c) => `${c.method} ${c.url}`), ['GET /api/pedido-transicoes'], 'a tela só lê a lista ao abrir')
    assert.equal(estado.linhas.length, 38)
    assert.deepEqual(pares(estado.linhas).slice(0, 9), [
      'Aguardando Cancelamento → Atendido',
      'Aguardando Cancelamento → Cancelado',
      'Aguardando Cancelamento → Em aberto',
      'Aguardando Devolução → Entregue',
      'Aguardando Devolução → Manutenção',
      'Aguardando Devolução → Perdimento',
      'Aguardando Devolução → Problemas',
      'Aguardando Devolução → Resolvido',
      'Atendido → Em aberto',
    ])
    assert.deepEqual(pares(estado.linhas).slice(-2), ['Resolvido → Aguardando Devolução', 'Verificar Cancelamento → Cancelado'])
    assert.equal(estado.podeEditar, true)
    assert.deepEqual(estado.transicoesVisiveis, estado.linhas, 'sem filtro: todas')
    const h = await html()
    // M-413: o título é "Cadastros" (uma vez, 22px/600), sem o nome da sub-aba nem frase.
    assert.equal((h.match(/<h1\b/g) || []).length, 1, 'um título só')
    assert.match(h, /<h1 class="cadastros-topo-titulo text-xl sm:text-\[22px\] font-semibold tracking-tight leading-tight"[^>]*>Cadastros<\/h1>/, 'título "Cadastros" 22px/600')
    assert.ok(!h.includes('>Pedidos transições</h1>'), 'o nome da sub-aba não se repete')
    assert.doesNotMatch(h, /page-header/, 'sem o PageHeader e sem frase')
    assert.ok(h.indexOf('>Cadastros</h1>') < h.indexOf('data-stub="RouteTabs"') && h.indexOf('data-stub="RouteTabs"') < h.indexOf('data-stub="CadastrosSubAbas"'), 'título, 1ª e 2ª fileiras')
    {
      // M-543: Layout | Excel | Atualizar | + Incluir, e à direita Selecionar todos | lixeira | contador.
      const barraH = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('data-tabela-transicoes'))
      const ordemH = ['data-acao="layout"', 'data-acao="excel"', 'data-acao="atualizar"', 'data-acao="incluir"', 'data-acao="selecionar-todos"', 'data-acao="excluir-selecionadas"', 'data-contador'].map((t) => barraH.indexOf(t))
      assert.ok(ordemH.every((i, k) => i > 0 && (k === 0 || i > ordemH[k - 1])), 'Layout | Excel | Atualizar | + Incluir … Selecionar todos | lixeira | contador')
      assert.match(barraH, /<button type="button" class="btn btn-sm h-7 py-0" data-acao="incluir"><i data-icone="Plus" class="size-4 mr-1"><\/i> Incluir <\/button>/, '+ Incluir branco')
      assert.match(barraH, /<input type="checkbox" class="size-4 shrink-0 accent-primary" data-acao="selecionar-todos"> Selecionar todos <\/label>/, 'Selecionar todos, desmarcada')
      assert.match(barraH, /<button type="button" class="btn btn-sm h-7 w-7 p-0 max-lg:w-10" disabled title="Excluir selecionadas" aria-label="Excluir selecionadas" data-acao="excluir-selecionadas"><i data-icone="Trash2" class="size-4"><\/i><\/button>/, 'lixeira desligada sem seleção')
      assert.match(barraH, /data-contador>38 transições · 0 selecionadas <\/span>/, 'o contador, sem o ×')
      assert.doesNotMatch(barraH, /data-acao="limpar-selecao"/)
    }
    const tab = tabelaDe(h)
    // (a) do M-543: as dez colunas, nesta ordem (a 1ª é a da caixinha de seleção, sem nome).
    const thead = tab.slice(tab.indexOf('<thead'), tab.indexOf('</thead>'))
    assert.deepEqual([...thead.matchAll(/<th\b[^>]*>([^<]*)<\/th>/g)].map((m) => m[1]), [
      '', 'Situação de origem', 'Situação de destino', 'Estornar contas', 'Lançar contas', 'Estornar estoque', 'Lançar estoque', 'Retornar reserva', 'Lançar reserva', 'Status',
    ])
    assert.match(thead, /<th class="px-2 py-2" aria-label="Seleção"><\/th><th class="px-2 py-2 text-left">Situação de origem<\/th>/)
    assert.equal((tab.match(/<col\b/g) || []).length, 10)
    assert.doesNotMatch(tab, />Ações<|>Reserva</, 'sem a coluna Ações e sem a Reserva')
    const linhasHtml = [...tab.matchAll(/<tr class="h-8 cursor-pointer"[^>]*data-transicao="([^"]+)"/g)].map((m) => m[1].replace(/&gt;/g, '>'))
    assert.deepEqual(linhasHtml, pares(estado.linhas), 'as 38 na tela, na ordem, com a mão do clique')
    assert.equal((tab.match(/data-transicao="[^"]+" tabindex="0">/g) || []).length, 38, 'a linha recebe o Tab (Enter abre)')
    // Os números da carga: 36 Ativas, 1 Estornar contas, 9 Estornar estoque, 6 Lançar estoque e
    // (M-543) 0 Lançar contas, 13 Retornar reserva, 3 Lançar reserva.
    const marcadas = (campo) => (tab.match(new RegExp(`data-coluna="${campo}"><span class="inline-flex align-middle" data-caixinha-acao(="")?><input type="checkbox" class="size-4 pointer-events-none accent-primary" checked tabindex="-1" aria-disabled="true"`, 'g')) || []).length
    assert.deepEqual(Object.fromEntries(ACOES.map((c) => [c, marcadas(c)])), {
      estornar_contas: 1, lancar_contas: 0, estornar_estoque: 9, lancar_estoque: 6, retornar_reserva: 13, lancar_reserva: 3,
    })
    assert.equal((tab.match(/<input type="checkbox" class="size-4 pointer-events-none accent-primary"( checked)? tabindex="-1" aria-disabled="true"/g) || []).length, 38 * 6, 'todas só de ver')
    // A caixinha de seleção na frente de cada linha, vazia.
    assert.equal((tab.match(/<td class="px-2 py-1 text-center" data-coluna="selecao"><input type="checkbox" class="size-4 align-middle cursor-pointer accent-primary" aria-label="Selecionar [^"]+" data-selecionar(="")?><\/td><td class="px-2 py-1 truncate text-left" data-coluna="origem">/g) || []).length, 38)
    assert.equal((tab.match(/data-coluna="status">Ativa<\/td>/g) || []).length, 36)
    assert.equal((tab.match(/class="px-2 py-1 text-muted-foreground" data-coluna="status">Inativa<\/td>/g) || []).length, 2)
    const semAcao = estado.linhas.filter((t) => !t.estornar_contas && !t.estornar_estoque && !t.lancar_estoque)
    assert.equal(semAcao.length, 23, '23 sem ação de contas e estoque')
    assert.match(tab, /aria-label="Estornar contas: Sim"/)
    // A dica pelo histórico.
    assert.match(tab, /<tr class="h-8 cursor-pointer" title="Usada 455 vezes de 15\/10\/2026 a 29\/11\/2026" data-transicao="Aguardando Cancelamento → Atendido"/)
    assert.match(tab, /title="Usada 1 vez, em 02\/11\/2026" data-transicao="Aguardando Cancelamento → Em aberto"/)
    assert.match(tab, /title="Usada 1\.462 vezes de 15\/10\/2026 a 29\/11\/2026" data-transicao="Atendido → Em aberto"/)
    assert.match(tab, /title="Usada 3 vezes em 28\/11\/2026" data-transicao="Aguardando Devolução → Manutenção"/)
    assert.match(tab, /<tr class="h-8 cursor-pointer" data-transicao="Cancelado → Atendido"/, 'sem uso, sem dica')
    // (h) sem lápis nem lixeira por linha.
    assert.doesNotMatch(tab, /data-icone="(Pencil|Trash2)"|title="Editar"|title="Excluir"/)
  }
  // M-543 (a)–(e): as caixinhas novas mostram o que a API manda (a carga inicial do pedido).
  {
    const { estado, html } = await pagina()
    const h = await html()
    // (a) Atendido → Em aberto: Lançar reserva marcada, Retornar vazia (e o Estornar estoque de sempre).
    assert.deepEqual(caixasDe(h, 'Atendido → Em aberto'), so('estornar_estoque', 'lancar_reserva'))
    // (b) Em aberto → Aguardando Cancelamento: Retornar marcada.
    assert.deepEqual(caixasDe(h, 'Em aberto → Aguardando Cancelamento'), so('estornar_estoque', 'retornar_reserva'))
    // (c) Em aberto → Em digitação: as duas vazias.
    assert.deepEqual(caixasDe(h, 'Em aberto → Em digitação'), so())
    // (d) Em aberto → Atendido (Inativa): Retornar marcada.
    assert.deepEqual(caixasDe(h, 'Em aberto → Atendido'), so('lancar_estoque', 'retornar_reserva'))
    assert.match(tabelaDe(h), /data-transicao="Em aberto → Atendido"[\s\S]*?data-coluna="status">Inativa<\/td>/)
    // As outras duas para Em aberto: Lançar reserva, com ou sem caixinha de estoque.
    assert.deepEqual(caixasDe(h, 'Aguardando Cancelamento → Em aberto'), so('lancar_reserva'))
    assert.deepEqual(caixasDe(h, 'Em digitação → Em aberto'), so('estornar_estoque', 'lancar_reserva'))
    assert.deepEqual(caixasDe(h, 'Em digitação → Cancelado'), so('estornar_contas', 'estornar_estoque', 'retornar_reserva'))
    // (e) Lançar contas vazia em todas.
    for (const t of estado.linhas) assert.equal(caixasDe(h, parDe(t)).lancar_contas, false, parDe(t))
  }
  // M-543: a API ainda sem os três campos — a tela trata como vazios e não quebra (tabela, Layout,
  // Excel, janela e o PUT, que manda os três desmarcados).
  {
    const { estado, calls, html } = await pagina({ lista: SEM_NOVOS })
    assert.ok(estado.linhas.every((t) => !('lancar_reserva' in t)), 'a lista veio sem os campos')
    const h = await html()
    assert.deepEqual(caixasDe(h, 'Atendido → Em aberto'), so('estornar_estoque'))
    assert.deepEqual(caixasDe(h, 'Em aberto → Atendido'), so('lancar_estoque'))
    for (const c of NOVOS) assert.deepEqual(estado.opcoesFiltro[c], ['Não', 'Sim'])
    estado.alternarFiltro('lancar_reserva', 'Sim', false)
    assert.equal(estado.transicoesVisiveis.length, 38, 'todas "Não"')
    estado.marcarFiltro('lancar_reserva', true)
    assert.deepEqual(estado.linhasExcel().find((r) => r[0] === 'Atendido' && r[1] === 'Em aberto'), ['Atendido', 'Em aberto', 'Não', 'Não', 'Sim', 'Não', 'Não', 'Não', 'Ativa'])
    await estado.abrirLinha(estado.linhas.find((t) => t.id === 'tr-9-6'))
    assert.deepEqual({ ...estado.cadAcoes }, so('estornar_estoque'))
    await estado.salvarCadastro()
    assert.deepEqual(calls.find((c) => c.method === 'PUT').body, { origem_id: 9, destino_id: 6, ...so('estornar_estoque'), ativa: true })
  }
  // M-543 (revisão): os três campos vindo NULOS (coluna nova ainda sem valor) valem como vazios:
  // caixinha vazia, "Não" no Layout e no Excel, e o PUT manda false (nunca null).
  {
    const NULOS = LISTA.map((t) => ({ ...t, ...Object.fromEntries(NOVOS.map((c) => [c, null])) }))
    const { estado, calls, html } = await pagina({ lista: NULOS })
    assert.ok(estado.linhas.every((t) => NOVOS.every((c) => t[c] === null)), 'a lista veio com os três nulos')
    const h = await html()
    assert.deepEqual(caixasDe(h, 'Atendido → Em aberto'), so('estornar_estoque'))
    assert.deepEqual(caixasDe(h, 'Em digitação → Cancelado'), so('estornar_contas', 'estornar_estoque'))
    for (const c of NOVOS) assert.ok(estado.linhas.every((t) => estado.valorDoFiltro(t, c) === 'Não'), `${c}: "Não" no Layout`)
    assert.ok(estado.linhasExcel().slice(1).every((r) => [r[3], r[6], r[7]].every((v) => v === 'Não')), '"Não" no Excel')
    await estado.abrirLinha(estado.linhas.find((t) => t.id === 'tr-9-6'))
    assert.deepEqual({ ...estado.cadAcoes }, so('estornar_estoque'))
    await estado.salvarCadastro()
    const put = calls.find((c) => c.method === 'PUT')
    for (const c of NOVOS) assert.equal(put.body[c], false, `${c}: false, não null`)
  }
  // A tela só garante a ordem: a lista que veio fica como veio.
  {
    const invertida = [...LISTA].reverse()
    const { estado } = await pagina({ lista: invertida })
    assert.deepEqual(pares(estado.linhas), pares(LISTA))
    assert.deepEqual(estado.transicoes.map((t) => t.id), invertida.map((t) => t.id))
  }
  // Quem só vê: sem + Incluir, sem a caixinha de seleção, sem Selecionar todos e sem lixeira; o
  // contador só das linhas; clicar na linha não abre (o `pode_editar` do servidor manda; sem ele,
  // o papel).
  {
    for (const caso of [{ role: 'user' }, { role: 'user', podeEditar: undefined }, { role: 'admin', podeEditar: false }]) {
      const { estado, calls, html } = await pagina(caso)
      assert.equal(estado.podeEditar, false, JSON.stringify(caso))
      const h = await html()
      assert.doesNotMatch(h, /data-acao="(incluir|selecionar-todos|excluir-selecionadas|limpar-selecao)"|data-selecionar|data-coluna="selecao"/)
      assert.match(h, /data-acao="layout"/)
      assert.match(h, /data-acao="excel"/)
      assert.match(h, /data-acao="atualizar"/)
      assert.match(h, /data-contador>38 transições <\/span>/, 'só as linhas')
      const tab = tabelaDe(h)
      assert.equal((tab.match(/<th\b/g) || []).length, 9, 'as nove colunas, sem a da seleção')
      assert.equal((tab.match(/<col\b/g) || []).length, 9)
      assert.match(tab, /<tr class="h-8" title="Usada 455 vezes/, 'sem a mão do clique')
      assert.doesNotMatch(tab, /tabindex="0"/, 'nem o Tab na linha')
      await estado.abrirLinha(estado.linhas[0])
      assert.equal(estado.cadAberto, false, 'clicar na linha não abre')
      estado.alternarSelecao(estado.linhas[0])
      estado.pedirExclusao()
      assert.equal(estado.excluindo, null, 'a lixeira não abre')
      assert.ok(!calls.some((c) => c.method !== 'GET'))
    }
    const { estado } = await pagina({ role: 'admin', podeEditar: undefined })
    assert.equal(estado.podeEditar, true, 'sem `pode_editar`: o administrador mexe')
  }
  // Vazio e erro de leitura.
  {
    const { estado: vazio, html } = await pagina({ lista: [] })
    const h = await html()
    assert.match(h, /<td colspan="10" class="text-center py-6 text-xs text-muted-foreground">Nenhuma transição\.<\/td>/)
    assert.match(h, /<button class="btn btn-sm h-7 py-0" disabled title="Baixar todas as informações desta tabela" data-acao="excel">/, 'Excel apagado sem linhas')
    assert.match(h, /<input type="checkbox" class="size-4 shrink-0 accent-primary" disabled data-acao="selecionar-todos">/, 'Selecionar todos apagado sem linhas')
    assert.match(h, /data-contador>0 transições · 0 selecionadas /)
    vazio.alternarTodas()
    assert.equal(vazio.selecao.size, 0)
    const { estado, html: h2 } = await pagina({ respostas: { 'GET /api/pedido-transicoes': erro(403, { code: 'forbidden', resource: 'cadastro_produtos', action: 'view' }) } })
    assert.equal(estado.error, 'Você não tem permissão para esta tela.')
    assert.match(await h2(), /Você não tem permissão para esta tela\./)
  }
  // (g) Excel: todas as linhas (com ou sem filtro), na ordem da tela, com o texto da tela; as seis
  // ações na ordem das colunas; sem a seleção.
  {
    const { estado } = await pagina({ role: 'user' })
    estado.marcarFiltro('status', false)
    const tab = estado.linhasExcel()
    assert.deepEqual(tab[0], ['Situação de origem', 'Situação de destino', 'Estornar contas', 'Lançar contas', 'Estornar estoque', 'Lançar estoque', 'Retornar reserva', 'Lançar reserva', 'Status'])
    assert.equal(tab.length, 39, 'as 38, mesmo com o filtro')
    assert.deepEqual(tab[1], ['Aguardando Cancelamento', 'Atendido', 'Não', 'Não', 'Não', 'Sim', 'Sim', 'Não', 'Ativa'])
    assert.deepEqual(tab.find((r) => r[0] === 'Em digitação' && r[1] === 'Cancelado'), ['Em digitação', 'Cancelado', 'Sim', 'Não', 'Sim', 'Não', 'Sim', 'Não', 'Ativa'])
    assert.deepEqual(tab.find((r) => r[0] === 'Em aberto' && r[1] === 'Atendido'), ['Em aberto', 'Atendido', 'Não', 'Não', 'Não', 'Sim', 'Sim', 'Não', 'Inativa'])
    assert.deepEqual(tab.find((r) => r[0] === 'Atendido' && r[1] === 'Em aberto'), ['Atendido', 'Em aberto', 'Não', 'Não', 'Sim', 'Não', 'Não', 'Sim', 'Ativa'])
    assert.deepEqual(tab.find((r) => r[0] === 'Em aberto' && r[1] === 'Em digitação'), ['Em aberto', 'Em digitação', 'Não', 'Não', 'Não', 'Não', 'Não', 'Não', 'Ativa'])
    assert.ok(tab.slice(1).every((r) => r[3] === 'Não'), 'Lançar contas "Não" em todas')
    const antes = { document: globalThis.document, criar: URL.createObjectURL, soltar: URL.revokeObjectURL }
    let blob = null
    const link = { clicado: false, click() { this.clicado = true } }
    globalThis.document = { createElement: (tag) => (assert.equal(tag, 'a'), link) }
    URL.createObjectURL = (b) => { blob = b; return 'blob:falso' }
    URL.revokeObjectURL = () => {}
    try {
      estado.baixarExcel()
      assert.equal(link.clicado, true)
      assert.match(link.download, /^cadastros-pedidos-transicoes-\d{4}-\d{2}-\d{2}\.csv$/)
      assert.equal(blob.type, 'text/csv;charset=utf-8')
      const bytes = new Uint8Array(await blob.arrayBuffer())
      assert.deepEqual([...bytes.slice(0, 3)], [0xef, 0xbb, 0xbf], 'BOM para o Excel ler os acentos')
      const texto = new TextDecoder('utf-8').decode(bytes)
      const ls = texto.split('\n')
      assert.equal(ls.length, 39)
      assert.equal(ls[0], '"Situação de origem","Situação de destino","Estornar contas","Lançar contas","Estornar estoque","Lançar estoque","Retornar reserva","Lançar reserva","Status"')
      assert.equal(ls[1], '"Aguardando Cancelamento","Atendido","Não","Não","Não","Sim","Sim","Não","Ativa"')
      // sem linhas, nada é baixado
      link.clicado = false
      const { estado: vazio } = await pagina({ lista: [] })
      vazio.baixarExcel()
      assert.equal(link.clicado, false)
    } finally {
      globalThis.document = antes.document
      URL.createObjectURL = antes.criar
      URL.revokeObjectURL = antes.soltar
    }
  }
  // Layout: um filtro por coluna; as seis ações "Não"/"Sim"; Status "Ativa"/"Inativa"; as situações em A–Z.
  {
    let lista = LISTA
    const { estado, html } = await pagina({ lista: () => lista })
    const vis = () => pares(estado.transicoesVisiveis)
    assert.deepEqual(estado.FILTROS_LAYOUT.map((f) => f.titulo), ['Situação de origem', 'Situação de destino', ...TITULOS, 'Status'])
    // Larguras dos blocos: as situações 200px; os de "Não"/"Sim" e o Status 144px ("Marcar todas · Limpar" numa linha).
    assert.deepEqual(estado.FILTROS_LAYOUT.map((f) => f.largura), ['sm:w-[200px]', 'sm:w-[200px]', ...ACOES.map(() => 'sm:w-[144px]'), 'sm:w-[144px]'])
    assert.deepEqual(estado.opcoesFiltro.origem, SITUACOES_AZ.map((s) => s.nome), 'as 13 são origem de alguma')
    assert.deepEqual(estado.opcoesFiltro.destino, SITUACOES_AZ.map((s) => s.nome), 'e destino de alguma')
    for (const c of ACOES) assert.deepEqual(estado.opcoesFiltro[c], ['Não', 'Sim'])
    assert.deepEqual(estado.opcoesFiltro.status, ['Ativa', 'Inativa'])
    assert.ok(!('reserva' in estado.opcoesFiltro), 'sem o filtro da Reserva')
    assert.equal(estado.filtroLigado, false)
    // Status: só as Inativas.
    estado.alternarFiltro('status', 'Ativa', false)
    assert.deepEqual(vis(), ['Em aberto → Atendido', 'Em andamento → Em digitação'])
    assert.equal(estado.filtroLigado, true, 'filtrado: cheio na cor do tema')
    let h = await html()
    assert.match(h, /class="btn btn-sm h-7 py-0 border-primary bg-primary text-primary-foreground hover:bg-primary\/90 hover:text-primary-foreground" data-acao="layout"/)
    assert.match(h, /data-contador>2 transições · 0 selecionadas /, 'o contador conta as linhas da tela')
    // + Lançar estoque "Sim": as duas Inativas, só a que lança estoque.
    estado.alternarFiltro('lancar_estoque', 'Não', false)
    assert.deepEqual(vis(), ['Em aberto → Atendido'])
    assert.match(await html(), /data-contador>1 transição · 0 selecionadas /, 'singular')
    // + Estornar estoque "Sim": nenhuma.
    estado.marcarFiltro('estornar_estoque', false)
    estado.alternarFiltro('estornar_estoque', 'Sim', true)
    assert.deepEqual(vis(), [])
    h = await html()
    assert.match(tabelaDe(h), /<tr data-aviso="sem-linhas-filtro"><td colspan="10" class="text-center py-6 text-xs text-muted-foreground">Nenhuma transição com estes filtros\.<\/td><\/tr>/)
    // Marcar todas de cada um: tudo de volta.
    for (const f of estado.FILTROS_LAYOUT) estado.marcarFiltro(f.campo, true)
    assert.equal(estado.transicoesVisiveis.length, 38)
    assert.equal(estado.filtroLigado, false)
    // M-543: Lançar reserva "Sim" = as três que vão para Em aberto; Retornar reserva "Sim" = 13.
    estado.alternarFiltro('lancar_reserva', 'Não', false)
    assert.deepEqual(vis(), ['Aguardando Cancelamento → Em aberto', 'Atendido → Em aberto', 'Em digitação → Em aberto'])
    estado.marcarFiltro('lancar_reserva', true)
    estado.alternarFiltro('retornar_reserva', 'Não', false)
    assert.equal(estado.transicoesVisiveis.length, 13)
    estado.marcarFiltro('retornar_reserva', true)
    estado.alternarFiltro('lancar_contas', 'Não', false)
    assert.deepEqual(vis(), [], 'nenhuma com Lançar contas')
    estado.marcarFiltro('lancar_contas', true)
    // Origem e destino ao mesmo tempo (as situações da linha, como na célula).
    estado.marcarFiltro('origem', false)
    estado.alternarFiltro('origem', 'Aguardando Cancelamento', true)
    assert.deepEqual(vis(), ['Aguardando Cancelamento → Atendido', 'Aguardando Cancelamento → Cancelado', 'Aguardando Cancelamento → Em aberto'])
    estado.alternarFiltro('destino', 'Atendido', false)
    assert.deepEqual(vis(), ['Aguardando Cancelamento → Cancelado', 'Aguardando Cancelamento → Em aberto'])
    assert.equal(estado.opcoesFiltro.destino.length, 13, 'as opções de um filtro não mudam com os outros')
    // O Atualizar relê e mantém o marcado; situação nova entra marcada.
    lista = [...LISTA, { ...transicao([83955, 15, false, false, false, true]), destino: { id: 99, nome: 'Aguardando Pagamento' }, id: 'tr-nova' }]
    await estado.load()
    assert.ok(estado.opcoesFiltro.destino.includes('Aguardando Pagamento'))
    assert.equal(estado.marcado('destino', 'Aguardando Pagamento'), true)
    assert.equal(estado.marcado('destino', 'Atendido'), false, 'o desmarcado continua')
    assert.deepEqual(vis(), ['Aguardando Cancelamento → Aguardando Pagamento', 'Aguardando Cancelamento → Cancelado', 'Aguardando Cancelamento → Em aberto'])
    // O menu no HTML: os nove blocos com "Marcar todas · Limpar", na ordem das colunas.
    h = await html()
    const menu = h.slice(h.indexOf('data-menu-layout'), h.indexOf('data-tabela-transicoes'))
    assert.equal((menu.match(/>Marcar todas<\/button>/g) || []).length, 9)
    assert.equal((menu.match(/>Limpar<\/button>/g) || []).length, 9)
    assert.deepEqual([...menu.matchAll(/data-filtro="([a-z_]+)"/g)].map((m) => m[1]), ['origem', 'destino', ...ACOES, 'status'])
    for (const c of ACOES) {
      const bloco = menu.slice(menu.indexOf(`data-filtro="${c}"`), menu.indexOf('data-filtro=', menu.indexOf(`data-filtro="${c}"`) + 5))
      assert.deepEqual([...bloco.matchAll(/data-valor="([^"]+)"/g)].map((m) => m[1]), ['Não', 'Sim'], c)
    }
    assert.doesNotMatch(menu, /data-filtro="reserva"/)
  }
  // M-543: a seleção (Selecionar todos, a caixinha, o contador e o ×) — só o que está na tela.
  {
    const { estado, calls, html } = await pagina()
    const linha = (par) => estado.linhas.find((t) => parDe(t) === par)
    const a = linha('Atendido → Em aberto')
    const b = linha('Em aberto → Atendido')
    const c = linha('Em digitação → Cancelado')
    estado.alternarSelecao(a)
    estado.alternarSelecao(b)
    assert.deepEqual(pares(estado.selecionadas), ['Atendido → Em aberto', 'Em aberto → Atendido'])
    assert.equal(estado.contador, '38 transições · 2 selecionadas')
    let h = await html()
    assert.match(h, /data-contador>38 transições · 2 selecionadas <button type="button" class="inline-flex size-5 items-center justify-center rounded text-sm leading-none hover:bg-muted" title="Limpar seleção" aria-label="Limpar seleção" data-acao="limpar-selecao">×<\/button><\/span>/, 'o × com seleção')
    assert.match(h, /<button type="button" class="btn btn-sm h-7 w-7 p-0 max-lg:w-10" title="Excluir selecionadas"/, 'a lixeira liga')
    assert.match(tabelaDe(h), /checked aria-label="Selecionar Atendido → Em aberto" data-selecionar/)
    assert.equal((tabelaDe(h).match(/ checked aria-label="Selecionar /g) || []).length, 2)
    // Desmarcar uma: 1 selecionada (singular).
    estado.alternarSelecao(a)
    assert.equal(estado.contador, '38 transições · 1 selecionada')
    // O filtro que tira a linha da tela tira da seleção; voltar o filtro não marca de novo.
    estado.alternarSelecao(a)
    estado.alternarSelecao(c)
    assert.equal(estado.selecionadas.length, 3)
    estado.alternarFiltro('status', 'Inativa', false) // some "Em aberto → Atendido"
    assert.deepEqual(pares(estado.selecionadas), ['Atendido → Em aberto', 'Em digitação → Cancelado'])
    assert.equal(estado.contador, '36 transições · 2 selecionadas')
    estado.alternarFiltro('status', 'Inativa', true)
    assert.equal(estado.selecao.size, 2, 'não volta marcada')
    assert.equal(estado.contador, '38 transições · 2 selecionadas')
    // Selecionar todos: as linhas da tela (com filtro, só as filtradas); de novo, desmarca.
    estado.marcarFiltro('origem', false)
    estado.alternarFiltro('origem', 'Aguardando Devolução', true)
    assert.equal(estado.selecao.size, 0, 'as duas marcadas saíram da tela')
    assert.equal(estado.todasSelecionadas, false)
    estado.alternarTodas()
    assert.equal(estado.todasSelecionadas, true)
    assert.equal(estado.contador, '5 transições · 5 selecionadas')
    h = await html()
    assert.match(h, /<input type="checkbox" class="size-4 shrink-0 accent-primary" checked data-acao="selecionar-todos">/)
    // Revisão: as de fora da tela não entram — tirar o filtro deixa só as cinco marcadas (e o
    // Selecionar todos desmarcado); o filtro de volta, as cinco de novo todas.
    assert.equal(estado.selecao.size, 5, 'Selecionar todos guarda só as da tela')
    estado.marcarFiltro('origem', true)
    assert.equal(estado.contador, '38 transições · 5 selecionadas', 'sem o filtro, continuam só as cinco')
    assert.equal(estado.todasSelecionadas, false)
    for (const o of estado.opcoesFiltro.origem) if (o !== 'Aguardando Devolução') estado.alternarFiltro('origem', o, false)
    assert.equal(estado.contador, '5 transições · 5 selecionadas')
    estado.alternarTodas()
    assert.equal(estado.contador, '5 transições · 0 selecionadas')
    estado.marcarFiltro('origem', true)
    estado.alternarTodas()
    assert.equal(estado.contador, '38 transições · 38 selecionadas')
    // O ×: limpa tudo.
    estado.limparSelecao()
    assert.equal(estado.contador, '38 transições · 0 selecionadas')
    // Atualizar mantém a seleção do que continua na tela.
    estado.alternarSelecao(a)
    await estado.load()
    assert.deepEqual(pares(estado.selecionadas), ['Atendido → Em aberto'])
    assert.ok(!calls.some((x) => x.method !== 'GET'), 'marcar não grava nada')
  }
  // (h) a lixeira das marcadas: pergunta com a lista; exclui só as marcadas, uma por uma; relê; diz
  // quantas saíram.
  {
    const { estado, calls, html } = await pagina({ vivo: true })
    const linha = (par) => estado.linhas.find((t) => parDe(t) === par)
    // Sem seleção: a lixeira não abre.
    estado.pedirExclusao()
    assert.equal(estado.excluindo, null)
    estado.alternarSelecao(linha('Em digitação → Cancelado'))
    estado.alternarSelecao(linha('Aguardando Cancelamento → Em aberto'))
    estado.pedirExclusao()
    assert.deepEqual(pares(estado.excluindo), ['Aguardando Cancelamento → Em aberto', 'Em digitação → Cancelado'], 'na ordem da tela')
    assert.equal(estado.textoExclusao, 'Excluir as 2 transições marcadas?')
    assert.ok(!calls.some((c) => c.method === 'DELETE'), 'nada é excluído antes da confirmação')
    let h = await html()
    let jan = h.slice(h.indexOf('data-janela="excluir"'))
    assert.match(jan, /<h3 class="text-base font-semibold">Excluir cadastros<\/h3><p class="text-xs" data-texto="excluir">Excluir as 2 transições marcadas\?<\/p><ul class="max-h-48 overflow-y-auto list-disc pl-4 text-xs space-y-0\.5" data-lista-excluir(="")?><li>Aguardando Cancelamento → Em aberto<\/li><li>Em digitação → Cancelado<\/li><\/ul>/)
    assert.match(jan, /data-acao="cancelar-exclusao">Cancelar<\/button><button type="button" class="btn btn-sm btn-destructive h-7 py-0" data-acao="confirmar-exclusao">Excluir<\/button>/)
    // Cancelar não exclui e a seleção fica.
    estado.fecharExclusao()
    assert.equal(estado.excluindo, null)
    assert.ok(!calls.some((c) => c.method === 'DELETE'), 'Cancelar não exclui')
    assert.equal(estado.selecionadas.length, 2)
    // Excluir: o DELETE só das duas, uma por vez; depois relê a lista.
    estado.pedirExclusao()
    const antes = calls.length
    await estado.confirmarExclusao()
    assert.deepEqual(calls.slice(antes).map((c) => `${c.method} ${c.url}`), [
      'DELETE /api/pedido-transicoes/tr-83955-6',
      'DELETE /api/pedido-transicoes/tr-21-12',
      'GET /api/pedido-transicoes',
    ])
    assert.equal(estado.excluindo, null, 'a janela fecha')
    assert.equal(estado.linhas.length, 36)
    assert.ok(!estado.linhas.some((t) => ['tr-83955-6', 'tr-21-12'].includes(t.id)))
    assert.equal(estado.selecao.size, 0, 'as excluídas saem da seleção')
    assert.equal(estado.contador, '36 transições · 0 selecionadas')
    assert.equal(estado.textoResultado, '2 transições excluídas.')
    h = await html()
    assert.match(h, /<div class="max-w-6xl rounded border px-3 py-2 text-xs flex items-start gap-2 border-border bg-muted\/40" role="status" data-aviso="resultado-exclusao"><div class="min-w-0 flex-1"><p>2 transições excluídas\.<\/p><\/div><button type="button" class="p-0\.5 rounded hover:bg-muted" title="Fechar" data-acao="fechar-resultado">/)
    estado.fecharResultado()
    assert.doesNotMatch(await html(), /data-aviso="resultado-exclusao"/)
    // Uma só: o texto de antes ("Excluir a transição X → Y?"), sem a lista.
    estado.alternarSelecao(linha('Em aberto → Em digitação'))
    estado.pedirExclusao()
    assert.equal(estado.textoExclusao, 'Excluir a transição Em aberto → Em digitação?')
    jan = (await html()).slice((await html()).indexOf('data-janela="excluir"'))
    assert.match(jan, /<h3 class="text-base font-semibold">Excluir cadastro<\/h3><p class="text-xs" data-texto="excluir">Excluir a transição Em aberto → Em digitação\?<\/p><div class="flex justify-end gap-2">/, 'sem a lista')
    await estado.confirmarExclusao()
    assert.equal(estado.textoResultado, '1 transição excluída.')
    assert.equal(estado.linhas.length, 35)
  }
  // A lixeira com recusa: as que o servidor recusa ficam (marcadas), com a frase dele; as outras saem.
  {
    const { estado, calls, html } = await pagina({
      vivo: true,
      respostas: { 'DELETE /api/pedido-transicoes/tr-6-9': erro(404, { code: 'nao_encontrada', message: 'Transição não encontrada.' }) },
    })
    const linha = (par) => estado.linhas.find((t) => parDe(t) === par)
    for (const par of ['Em aberto → Atendido', 'Em aberto → Em digitação', 'Cancelado → Atendido']) estado.alternarSelecao(linha(par))
    estado.pedirExclusao()
    await estado.confirmarExclusao()
    assert.deepEqual(calls.filter((c) => c.method === 'DELETE').map((c) => c.url), [
      '/api/pedido-transicoes/tr-12-9', '/api/pedido-transicoes/tr-6-9', '/api/pedido-transicoes/tr-6-21',
    ], 'a recusa de uma não para as outras')
    assert.deepEqual(estado.resultadoExclusao, { excluidas: 2, recusadas: [{ id: 'tr-6-9', par: 'Em aberto → Atendido', motivo: 'Transição não encontrada.' }] })
    assert.equal(estado.textoResultado, '2 transições excluídas; 1 recusada:')
    assert.deepEqual(pares(estado.selecionadas), ['Em aberto → Atendido'], 'a recusada continua marcada')
    const h = await html()
    assert.match(h, /<div class="max-w-6xl rounded border px-3 py-2 text-xs flex items-start gap-2 border-destructive\/50 bg-destructive\/10 text-destructive" role="status" data-aviso="resultado-exclusao"><div class="min-w-0 flex-1"><p>2 transições excluídas; 1 recusada:<\/p><ul class="mt-1 list-disc space-y-0\.5 pl-4"><li>Em aberto → Atendido: Transição não encontrada\.<\/li><\/ul><\/div>/)
    // Só administrador: o servidor recusa todas; nada sai.
    const { estado: e2 } = await pagina({
      respostas: {
        'DELETE /api/pedido-transicoes/tr-6-9': erro(403, { code: 'admin_only' }),
        'DELETE /api/pedido-transicoes/tr-6-21': erro(403, { code: 'admin_only' }),
      },
    })
    for (const id of ['tr-6-9', 'tr-6-21']) e2.alternarSelecao(e2.linhas.find((t) => t.id === id))
    e2.pedirExclusao()
    await e2.confirmarExclusao()
    assert.equal(e2.textoResultado, 'Nenhuma transição excluída; 2 recusadas:')
    assert.deepEqual(e2.resultadoExclusao.recusadas.map((r) => r.motivo), ['Só o administrador cria, edita ou exclui transições.', 'Só o administrador cria, edita ou exclui transições.'])
    assert.equal(e2.selecionadas.length, 2)
    assert.equal(e2.linhas.length, 38)
    // A releitura falhou: as que saíram somem assim mesmo.
    let falha = false
    const { estado: e3 } = await pagina({ respostas: { 'GET /api/pedido-transicoes': () => { if (falha) throw erro(500, 'Internal Server Error'); return { transicoes: structuredClone(LISTA), pode_editar: true } } } })
    e3.alternarSelecao(e3.linhas.find((t) => t.id === 'tr-6-21'))
    e3.pedirExclusao()
    falha = true
    await e3.confirmarExclusao()
    assert.equal(e3.error, 'Internal Server Error')
    assert.equal(e3.linhas.length, 37)
    assert.equal(e3.selecao.size, 0)
  }
  // + Incluir: a janela começa vazia ("—"), com as seis ações vazias e Ativa; lê as situações ativas.
  {
    const { estado, calls, html } = await pagina()
    await estado.abrirCadastro()
    assert.equal(estado.cadAberto, true)
    assert.equal(estado.cadEditando, null)
    assert.deepEqual(calls.slice(1).map((c) => `${c.method} ${c.url}`), ['GET /api/pedido-transicoes/situacoes'])
    assert.deepEqual(estado.opcoesSituacao.map((s) => s.nome), SITUACOES_AZ.map((s) => s.nome), 'as ativas, em A–Z')
    assert.equal(estado.cadOrigem, null)
    assert.equal(estado.cadDestino, null)
    assert.deepEqual({ ...estado.cadAcoes }, so(), 'linha nova: as seis vazias')
    assert.equal(estado.cadAtiva, true, '"Ativa" marcada no novo')
    let h = await html()
    const jan = h.slice(h.indexOf('data-janela="cadastro"'))
    assert.match(jan, /<h3 class="text-base font-semibold">Novo cadastro<\/h3><button type="button" class="p-1 hover:bg-muted rounded" title="Fechar"/)
    assert.match(jan, /<div class="text-\[11px\] font-semibold leading-\[14px\]">Situação de origem \*<\/div>/)
    assert.match(jan, /<div class="text-\[11px\] font-semibold leading-\[14px\]">Situação de destino \*<\/div>/)
    assert.equal((jan.match(/class="mt-1 flex h-7 w-full items-center rounded border border-input bg-background px-2 text-left text-sm text-muted-foreground"[^>]*><span class="truncate">—<\/span>/g) || []).length, 2, 'os dois vazios: "—"')
    // As seis caixinhas, na ordem das colunas, todas vazias; sem a Reserva.
    const blocoAcoes = jan.slice(jan.indexOf('data-campo="acoes"'), jan.indexOf('data-campo="status"'))
    assert.deepEqual([...blocoAcoes.matchAll(/<label class="flex cursor-pointer items-center gap-2 text-xs"><input type="checkbox" class="size-4 shrink-0" data-acao-campo="([a-z_]+)"> ([^<]+?)\s*<\/label>/g)].map((m) => [m[1], m[2]]), ACOES.map((c, i) => [c, TITULOS[i]]))
    assert.match(blocoAcoes, />Ações<\/div>/)
    assert.doesNotMatch(jan, /Reserva<\/div>|data-reserva/)
    assert.match(jan, />Status<\/div><label class="mt-1 flex cursor-pointer items-center gap-2 text-xs"><input type="checkbox" class="size-4 shrink-0" data-campo="ativa" checked> Ativa\s*<\/label>/)
    assert.match(jan, />Cancelar<\/button><button type="button" class="btn btn-sm btn-primary h-7 py-0" data-acao="salvar-cadastro">\s*Salvar\s*<\/button>/)
    // O menu de cada campo: as 13, caixinha de 16px, nenhuma marcada.
    const menuOrigem = jan.slice(jan.indexOf('data-menu-situacao="origem"'), jan.indexOf('data-campo="destino"'))
    assert.deepEqual([...menuOrigem.matchAll(/data-situacao="(\d+)"/g)].map((m) => Number(m[1])), SITUACOES_AZ.map((s) => s.id))
    assert.doesNotMatch(menuOrigem, / checked/)
    // Salvar com campo vazio: a frase cinza da tela; nada vai ao servidor.
    await estado.salvarCadastro()
    assert.equal(estado.cadAviso, 'Escolha a situação de origem e a de destino.')
    assert.equal(estado.cadErro, null)
    estado.escolherSituacao('origem', 83955)
    assert.equal(estado.cadAviso, null, 'escolher apaga o aviso')
    await estado.salvarCadastro()
    assert.equal(estado.cadAviso, 'Escolha a situação de origem e a de destino.', 'falta o destino')
    assert.ok(!calls.some((c) => c.method === 'POST'), 'nada foi ao servidor')
    h = await html()
    assert.match(h, /<p class="text-xs text-muted-foreground" data-aviso="campos-vazios">Escolha a situação de origem e a de destino\.<\/p>/)
    assert.match(h.slice(h.indexOf('data-campo="origem"')), /^[^]*?<span class="truncate">Aguardando Cancelamento<\/span>/, 'o campo mostra o nome')
    // Escolha única: outra troca; a marcada de novo esvazia.
    estado.menuAberto = 'destino'
    estado.escolherSituacao('destino', 9)
    assert.equal(estado.menuAberto, null, 'escolher fecha o menu')
    estado.escolherSituacao('destino', 6)
    assert.equal(estado.cadDestino, 6)
    estado.escolherSituacao('destino', 6)
    assert.equal(estado.cadDestino, null, 'clicar na marcada esvazia')
    estado.escolherSituacao('destino', 6)
    estado.cadAcoes.lancar_estoque = true
    estado.cadAcoes.lancar_reserva = true
    h = await html()
    const mDest = h.slice(h.indexOf('data-menu-situacao="destino"'))
    assert.equal((mDest.slice(0, mDest.indexOf('data-campo="acoes"')).match(/ checked/g) || []).length, 1, 'uma só marcada')
    assert.match(mDest, /<input type="checkbox" class="size-4 shrink-0" checked data-situacao="6"><span class="truncate">Em aberto<\/span>/)
    assert.match(mDest, /data-acao-campo="lancar_reserva" checked>/)
    // Salvar: o POST com o corpo do contrato (M-543: as seis ações); fecha e relê a lista.
    await estado.salvarCadastro()
    const post = calls.find((c) => c.method === 'POST')
    assert.deepEqual(post, {
      url: '/api/pedido-transicoes',
      method: 'POST',
      body: { origem_id: 83955, destino_id: 6, ...so('lancar_estoque', 'lancar_reserva'), ativa: true },
    })
    assert.equal(estado.cadAberto, false)
    assert.deepEqual(calls.slice(-1).map((c) => `${c.method} ${c.url}`), ['GET /api/pedido-transicoes'], 'relê a lista')
  }
  // As recusas do servidor: em vermelho, a frase dele; a janela fica aberta com o que foi escolhido.
  {
    const recusas = [
      [erro(409, { code: 'mesma_situacao', message: 'Escolha situações diferentes.' }), 'Escolha situações diferentes.', [6, 6]],
      [erro(409, { code: 'transicao_repetida', message: 'Essa transição já existe.' }), 'Essa transição já existe.', [83955, 9]],
      [erro(422, { code: 'situacao_invalida', message: 'Escolha uma situação da lista.' }), 'Escolha uma situação da lista.', [6, 9]],
      [erro(422, { code: 'campos_vazios', message: 'Escolha a situação de origem e a de destino.' }), 'Escolha a situação de origem e a de destino.', [6, 9]],
      // sem `message`: a frase pelo código
      [erro(409, { code: 'transicao_repetida' }), 'Essa transição já existe.', [83955, 9]],
      [erro(403, { code: 'admin_only' }), 'Só o administrador cria, edita ou exclui transições.', [6, 15]],
      [erro(422, [{ loc: ['body', 'origem_id'], msg: 'Input should be a valid integer' }]), 'Confira os campos e tente de novo.', [6, 15]],
    ]
    for (const [resposta, frase, [o, d]] of recusas) {
      const { estado, calls, html } = await pagina({ respostas: { 'POST /api/pedido-transicoes': resposta } })
      await estado.abrirCadastro()
      estado.escolherSituacao('origem', o)
      if (o !== d) estado.escolherSituacao('destino', d)
      else estado.cadDestino = d
      await estado.salvarCadastro()
      assert.equal(calls.filter((c) => c.method === 'POST').length, 1)
      assert.equal(estado.cadErro, frase)
      assert.equal(estado.cadAviso, null)
      assert.equal(estado.cadAberto, true, 'a janela fica aberta')
      assert.deepEqual([estado.cadOrigem, estado.cadDestino], [o, d])
      assert.equal(calls.filter((c) => c.url === '/api/pedido-transicoes' && c.method === 'GET').length, 1, 'não relê')
      const h = await html()
      assert.ok(h.includes(`data-aviso="recusa"><i data-icone="AlertCircle" class="h-3.5 w-3.5 shrink-0"></i> ${frase}</div>`), frase)
    }
  }
  // Editar (clique na linha): a janela abre com a linha; a situação que ficou inativa entra nas
  // caixinhas; PUT com as seis.
  {
    const linha = porId('tr-15-21') // Em andamento → Em digitação (Estornar estoque, Inativa)
    const ativas = SITUACOES_AZ.filter((s) => s.id !== 21) // "Em digitação" ficou inativa
    const { estado, calls, html } = await pagina({ respostas: { 'GET /api/pedido-transicoes/situacoes': { situacoes: ativas } } })
    await estado.abrirLinha(estado.linhas.find((t) => t.id === linha.id))
    assert.equal(estado.cadEditando.id, 'tr-15-21')
    assert.deepEqual([estado.cadOrigem, estado.cadDestino], [15, 21])
    assert.deepEqual({ ...estado.cadAcoes }, so('estornar_estoque', 'retornar_reserva'))
    assert.equal(estado.cadAtiva, false)
    assert.ok(estado.opcoesSituacao.some((s) => s.id === 21), 'a situação da linha, mesmo inativa')
    assert.deepEqual(estado.opcoesSituacao.map((s) => s.nome), SITUACOES_AZ.map((s) => s.nome), 'em A–Z')
    assert.equal(estado.nomeDoCampo('destino'), 'Em digitação')
    let h = await html()
    assert.match(h, /<h3 class="text-base font-semibold">Editar cadastro<\/h3>/)
    assert.match(h, /data-acao-campo="estornar_estoque" checked>/)
    assert.match(h, /data-acao-campo="retornar_reserva" checked>/)
    assert.match(h, /data-acao-campo="lancar_reserva">/)
    assert.doesNotMatch(h, /data-campo="ativa" checked/, 'Ativa desmarcada (a linha é Inativa)')
    estado.cadAtiva = true
    estado.cadAcoes.estornar_estoque = false
    await estado.salvarCadastro()
    assert.deepEqual(calls.find((c) => c.method === 'PUT'), {
      url: '/api/pedido-transicoes/tr-15-21',
      method: 'PUT',
      body: { origem_id: 15, destino_id: 21, ...so('retornar_reserva'), ativa: true },
    })
    assert.equal(estado.cadAberto, false)
    // + Incluir depois do Editar: a situação inativa sai das caixinhas e a janela volta ao começo.
    await estado.abrirCadastro()
    assert.ok(!estado.opcoesSituacao.some((s) => s.id === 21))
    assert.equal(estado.cadAtiva, true)
    assert.deepEqual({ ...estado.cadAcoes }, so())
    // Linha que sumiu (outro administrador excluiu): a frase do servidor.
    const { estado: e2 } = await pagina({
      respostas: { 'PUT /api/pedido-transicoes/tr-6-9': erro(404, { code: 'nao_encontrada', message: 'Transição não encontrada.' }) },
    })
    await e2.abrirLinha(e2.linhas.find((t) => t.id === 'tr-6-9'))
    await e2.salvarCadastro()
    assert.equal(e2.cadErro, 'Transição não encontrada.')
    // As situações não vieram: a frase no menu (as da linha seguem para o Editar).
    const { estado: e3, html: h3 } = await pagina({ respostas: { 'GET /api/pedido-transicoes/situacoes': erro(500, 'Internal Server Error') } })
    await e3.abrirCadastro()
    assert.equal(e3.situacoesErro, 'Internal Server Error')
    h = await h3()
    assert.match(h, /<p class="px-1 text-xs leading-6 text-destructive">Internal Server Error<\/p>/)
    // Fechar e Cancelar não gravam.
    e3.fecharCadastro()
    assert.equal(e3.cadAberto, false)
  }
  // (f) marcar e desmarcar cada caixinha nova numa linha de teste: o PUT leva só esse campo mudado
  // e, ao reabrir (a lista relida), a janela e a tabela mostram o que foi gravado.
  {
    const { estado, calls, html } = await pagina({ vivo: true })
    const id = 'tr-6-21' // Em aberto → Em digitação: as seis vazias
    const abrir = () => estado.abrirLinha(estado.linhas.find((t) => t.id === id))
    for (const campo of NOVOS) {
      for (const valor of [true, false]) {
        await abrir()
        assert.equal(estado.cadAcoes[campo], !valor, `${campo}: antes`)
        estado.cadAcoes[campo] = valor
        await estado.salvarCadastro()
        const put = calls.filter((c) => c.method === 'PUT').at(-1)
        assert.equal(put.url, `/api/pedido-transicoes/${id}`)
        assert.deepEqual(put.body, { origem_id: 6, destino_id: 21, ...so(...(valor ? [campo] : [])), ativa: true }, `${campo} = ${valor}`)
        assert.deepEqual(calls.at(-1), { url: '/api/pedido-transicoes', method: 'GET', body: undefined }, 'relê')
        await abrir()
        assert.equal(estado.cadAcoes[campo], valor, `${campo}: reaberto igual`)
        assert.deepEqual(caixasDe(await html(), 'Em aberto → Em digitação'), so(...(valor ? [campo] : [])))
        estado.fecharCadastro()
      }
    }
  }
  // A ajuda da tela: Lançar contas, Retornar reserva e Lançar reserva com o texto do pedido; sem a
  // Reserva; sem lápis nem coluna Ações; + Incluir, Editar, Selecionar todos e Lixeira explicados.
  {
    const { ajudas } = await pagina()
    assert.equal(ajudas.length, 1)
    assert.equal(ajudas[0].titulo, 'Cadastros')
    const itens = ajudas[0].conteudo.flatMap((s) => s.itens)
    const texto = (termo) => itens.find((i) => i.termo === termo)?.texto
    assert.equal(texto('Lançar contas'), 'Ainda sem efeito; será usada pela Conciliação.')
    assert.equal(texto('Retornar reserva'), 'A transição tira a reserva de estoque do pedido.')
    assert.equal(texto('Lançar reserva'), 'A transição faz o pedido reservar o estoque.')
    assert.equal(texto('Reserva'), undefined, 'sai o item Reserva')
    const termos = itens.map((i) => i.termo)
    assert.deepEqual(termos.slice(0, 6), ['Situação de origem e Situação de destino', 'Estornar contas, Estornar estoque e Lançar estoque', 'Lançar contas', 'Retornar reserva', 'Lançar reserva', 'Status'])
    assert.deepEqual(termos.slice(6), ['+ Incluir', 'Editar', 'Selecionar todos', 'Lixeira'])
    assert.match(texto('Editar'), /clique na linha/)
    const tudo = JSON.stringify(ajudas[0])
    assert.doesNotMatch(tudo, /lápis|coluna Ações|Novo cadastro|Ativa \(o pedido passa|Fica como está/)
  }

  // ═════════════════════════════════════════════ os cliques de verdade (DOM do jsdom)
  {
    const t = await montar({ vivo: true })
    const { $, clicar, linhaDe, calls, el } = t
    const janela = () => $('[data-janela="cadastro"]')
    const contador = () => $('[data-contador]').textContent.replace(/×/g, '').replace(/\s+/g, ' ').trim()
    assert.equal(el.querySelectorAll('tr[data-transicao]').length, 38)
    assert.equal(contador(), '38 transições · 0 selecionadas')
    assert.equal($('[data-acao="excluir-selecionadas"]').disabled, true, 'lixeira desligada sem seleção')
    // A lixeira desligada não abre nada.
    await clicar('[data-acao="excluir-selecionadas"]')
    assert.equal($('[data-janela="excluir"]'), null)
    // (h) clicar na linha abre a edição (a janela do lápis de antes).
    await clicar(linhaDe('Atendido → Em aberto').querySelector('[data-coluna="destino"]'))
    assert.ok(janela(), 'a janela abriu')
    assert.equal(janela().querySelector('h3').textContent, 'Editar cadastro')
    assert.equal(janela().querySelector('[data-acao-campo="lancar_reserva"]').checked, true, '(a) Lançar reserva marcada')
    assert.equal(janela().querySelector('[data-acao-campo="retornar_reserva"]').checked, false, '(a) Retornar vazia')
    await clicar('[data-acao="fechar"]')
    assert.equal(janela(), null)
    // A célula do Status também é linha.
    await clicar(linhaDe('Em aberto → Atendido').querySelector('[data-coluna="status"]'))
    assert.ok(janela())
    await clicar('[data-acao="cancelar"]')
    // Pelo teclado: Enter na linha abre; Enter vindo da caixinha de seleção não.
    const enter = async (no) => {
      no.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
      await esperar()
    }
    await enter(linhaDe('Atendido → Em aberto').querySelector('[data-selecionar]'))
    assert.equal(janela(), null, 'Enter na caixinha não abre')
    await enter(linhaDe('Atendido → Em aberto'))
    assert.equal(janela()?.querySelector('h3').textContent, 'Editar cadastro', 'Enter na linha abre')
    await clicar('[data-acao="fechar"]')
    // A caixinha de seleção NÃO abre a janela: marca a linha.
    const tr = linhaDe('Em digitação → Cancelado')
    await clicar(tr.querySelector('[data-selecionar]'))
    assert.equal(janela(), null, 'a caixinha de seleção não abre a janela')
    assert.equal(tr.querySelector('[data-selecionar]').checked, true)
    assert.equal(contador(), '38 transições · 1 selecionada')
    // Clicar em volta da caixinha de seleção (a célula) também não abre.
    await clicar(tr.querySelector('[data-coluna="selecao"]'))
    assert.equal(janela(), null)
    // As caixinhas das ações NÃO abrem a janela e não mudam (só de ver).
    for (const campo of ACOES) {
      const caixa = tr.querySelector(`[data-coluna="${campo}"] input`)
      const antes = caixa.checked
      await clicar(caixa)
      assert.equal(janela(), null, `${campo}: não abre a janela`)
      assert.equal(caixa.checked, antes, `${campo}: não muda`)
      await clicar(tr.querySelector(`[data-coluna="${campo}"] [data-caixinha-acao]`))
      assert.equal(janela(), null, `${campo}: o span segura o clique`)
    }
    assert.ok(!calls.some((c) => c.method !== 'GET'), 'nada gravado')
    // Selecionar todos e o ×.
    await clicar('[data-acao="selecionar-todos"]')
    assert.equal(contador(), '38 transições · 38 selecionadas')
    assert.equal(el.querySelectorAll('[data-selecionar]:checked').length, 38)
    await clicar('[data-acao="selecionar-todos"]')
    assert.equal(contador(), '38 transições · 0 selecionadas')
    await clicar(linhaDe('Cancelado → Atendido').querySelector('[data-selecionar]'))
    assert.ok($('[data-acao="limpar-selecao"]'), 'o × com seleção')
    await clicar('[data-acao="limpar-selecao"]')
    assert.equal(contador(), '38 transições · 0 selecionadas')
    assert.equal($('[data-acao="limpar-selecao"]'), null)
    // (h) marcar 2 linhas e a lixeira exclui só elas.
    await clicar(linhaDe('Cancelado → Atendido').querySelector('[data-selecionar]'))
    await clicar(linhaDe('Em andamento → Em digitação').querySelector('[data-selecionar]'))
    assert.equal(contador(), '38 transições · 2 selecionadas')
    await clicar('[data-acao="excluir-selecionadas"]')
    const exc = $('[data-janela="excluir"]')
    assert.ok(exc)
    assert.deepEqual([...exc.querySelectorAll('[data-lista-excluir] li')].map((li) => li.textContent), ['Cancelado → Atendido', 'Em andamento → Em digitação'])
    assert.ok(!calls.some((c) => c.method === 'DELETE'))
    await clicar('[data-acao="confirmar-exclusao"]')
    assert.deepEqual(calls.filter((c) => c.method === 'DELETE').map((c) => c.url), ['/api/pedido-transicoes/tr-12-9', '/api/pedido-transicoes/tr-15-21'])
    assert.equal($('[data-janela="excluir"]'), null)
    assert.equal(el.querySelectorAll('tr[data-transicao]').length, 36)
    assert.equal(linhaDe('Cancelado → Atendido'), undefined)
    assert.equal(contador(), '36 transições · 0 selecionadas')
    assert.match($('[data-aviso="resultado-exclusao"]').textContent, /2 transições excluídas\./)
    await clicar('[data-acao="fechar-resultado"]')
    assert.equal($('[data-aviso="resultado-exclusao"]'), null)
    // (h) + Incluir abre a janela de novo cadastro; o POST leva as três caixinhas novas.
    await clicar('[data-acao="incluir"]')
    assert.equal(janela().querySelector('h3').textContent, 'Novo cadastro')
    for (const campo of ACOES) assert.equal(janela().querySelector(`[data-acao-campo="${campo}"]`).checked, false, `${campo}: vazia no novo`)
    await clicar(janela().querySelector('[data-menu-situacao="origem"] [data-situacao="545902"]'))
    await clicar(janela().querySelector('[data-menu-situacao="destino"] [data-situacao="83953"]'))
    for (const campo of NOVOS) await clicar(janela().querySelector(`[data-acao-campo="${campo}"]`))
    await clicar('[data-acao="salvar-cadastro"]')
    const post = calls.find((c) => c.method === 'POST')
    assert.deepEqual(post.body, { origem_id: 545902, destino_id: 83953, ...so(...NOVOS), ativa: true })
    assert.equal(janela(), null)
    // (f) a linha nova (Resolvido → Entregue) aparece com as três marcadas.
    const nova = linhaDe('Resolvido → Entregue')
    assert.ok(nova, 'a criada aparece')
    assert.deepEqual(Object.fromEntries(ACOES.map((c) => [c, nova.querySelector(`[data-coluna="${c}"] input`).checked])), so(...NOVOS))
    // Editar pela linha e desmarcar Lançar contas: o PUT leva o campo desmarcado; reaberta, igual.
    await clicar(nova.querySelector('[data-coluna="origem"]'))
    assert.equal(janela().querySelector('[data-acao-campo="lancar_contas"]').checked, true)
    await clicar(janela().querySelector('[data-acao-campo="lancar_contas"]'))
    await clicar('[data-acao="salvar-cadastro"]')
    assert.deepEqual(calls.filter((c) => c.method === 'PUT').at(-1).body, { origem_id: 545902, destino_id: 83953, ...so('retornar_reserva', 'lancar_reserva'), ativa: true })
    await clicar(linhaDe('Resolvido → Entregue').querySelector('[data-coluna="destino"]'))
    assert.deepEqual(Object.fromEntries(ACOES.map((c) => [c, janela().querySelector(`[data-acao-campo="${c}"]`).checked])), so('retornar_reserva', 'lancar_reserva'))
    await clicar('[data-acao="fechar"]')
    t.fechar()
  }
  // M-543 (revisão), cliques de verdade: filtro do Layout ligado + Selecionar todos + lixeira com
  // uma recusa do servidor NO MEIO. A linha marcada antes do filtro (fora da tela) não vai junto;
  // enquanto exclui, a janela mostra "Excluindo N de M…" e não fecha (nem pelo fundo nem pelo
  // Cancelar); a recusa não para as outras; no fim relê, a recusada continua marcada e o aviso traz
  // a frase do servidor; voltar o filtro não marca de novo a de antes.
  {
    let rejeitar = null
    const t = await montar({
      vivo: true,
      respostas: { 'DELETE /api/pedido-transicoes/tr-15-21': () => new Promise((_, rej) => { rejeitar = rej }) },
    })
    const { $, clicar, linhaDe, calls, el } = t
    const contador = () => $('[data-contador]').textContent.replace(/×/g, '').replace(/\s+/g, ' ').trim()
    const visiveis = () => [...el.querySelectorAll('tr[data-transicao]')].map((tr) => tr.dataset.transicao)
    const marcadas = () => [...el.querySelectorAll('tr[data-transicao]')].filter((tr) => tr.querySelector('[data-selecionar]').checked).map((tr) => tr.dataset.transicao)
    const deletes = () => calls.filter((c) => c.method === 'DELETE').map((c) => c.url.split('/').pop())
    // Uma marcada antes do filtro.
    await clicar(linhaDe('Cancelado → Atendido').querySelector('[data-selecionar]'))
    assert.equal(contador(), '38 transições · 1 selecionada')
    // Layout › Situação de origem: Limpar (nenhuma na tela) e depois só "Em andamento".
    await clicar('[data-menu-layout] [data-acao="origem-limpar"]')
    assert.deepEqual(visiveis(), [])
    assert.equal(contador(), '0 transições · 0 selecionadas', 'a marcada saiu da tela e da seleção')
    assert.equal($('[data-acao="selecionar-todos"]').disabled, true, 'sem linha na tela, Selecionar todos apagado')
    assert.equal($('[data-acao="excluir-selecionadas"]').disabled, true)
    await clicar('[data-menu-layout] [data-filtro="origem"] input[data-valor="Em andamento"]')
    const EM_ANDAMENTO = ['Em andamento → Aguardando Devolução', 'Em andamento → Em digitação', 'Em andamento → Entregue', 'Em andamento → Problemas']
    assert.deepEqual(visiveis(), EM_ANDAMENTO)
    assert.match($('[data-acao="layout"]').className, /\bbg-primary\b/, 'Layout cheio: filtro ligado')
    // Selecionar todos: só as quatro da tela.
    await clicar('[data-acao="selecionar-todos"]')
    assert.equal($('[data-acao="selecionar-todos"]').checked, true)
    assert.deepEqual(marcadas(), EM_ANDAMENTO)
    assert.equal(contador(), '4 transições · 4 selecionadas')
    // A lixeira: a lista são as quatro, na ordem da tela; a de fora da tela não vai.
    await clicar('[data-acao="excluir-selecionadas"]')
    const jan = () => $('[data-janela="excluir"]')
    assert.equal(jan().querySelector('[data-texto="excluir"]').textContent, 'Excluir as 4 transições marcadas?')
    assert.deepEqual([...jan().querySelectorAll('[data-lista-excluir] li')].map((li) => li.textContent), EM_ANDAMENTO)
    await clicar('[data-acao="confirmar-exclusao"]')
    // A 1ª saiu; a 2ª espera o servidor.
    assert.deepEqual(deletes(), ['tr-15-83957', 'tr-15-21'])
    assert.ok(rejeitar, 'a 2ª foi pedida')
    const confirmar = jan().querySelector('[data-acao="confirmar-exclusao"]')
    assert.match(confirmar.textContent.replace(/\s+/g, ' '), /Excluindo 2 de 4…/)
    assert.equal(confirmar.disabled, true)
    assert.equal(jan().querySelector('[data-acao="cancelar-exclusao"]').disabled, true)
    await clicar(jan()) // o fundo escuro
    await clicar('[data-acao="cancelar-exclusao"]')
    assert.ok(jan(), 'a janela fica até o fim')
    assert.equal(deletes().length, 2, 'nada mais até o servidor responder')
    // O servidor recusa a 2ª: as outras seguem, e a lista é relida no fim.
    rejeitar(erro(500, 'Internal Server Error'))
    await esperar()
    assert.deepEqual(deletes(), ['tr-15-83957', 'tr-15-21', 'tr-15-83953', 'tr-15-83960'], 'a recusa no meio não para as outras')
    assert.ok(!deletes().includes('tr-12-9'), 'a marcada fora da tela não foi excluída')
    assert.equal(`${calls.at(-1).method} ${calls.at(-1).url}`, 'GET /api/pedido-transicoes', 'relê no fim')
    assert.equal(jan(), null)
    const aviso = $('[data-aviso="resultado-exclusao"]')
    assert.match(aviso.className, /border-destructive\/50 bg-destructive\/10 text-destructive/, 'aviso em vermelho')
    assert.equal(aviso.querySelector('p').textContent, '3 transições excluídas; 1 recusada:')
    assert.deepEqual([...aviso.querySelectorAll('li')].map((li) => li.textContent), ['Em andamento → Em digitação: Internal Server Error'])
    assert.deepEqual(visiveis(), ['Em andamento → Em digitação'])
    assert.deepEqual(marcadas(), ['Em andamento → Em digitação'], 'a recusada continua marcada')
    assert.equal(contador(), '1 transição · 1 selecionada')
    assert.equal($('[data-acao="excluir-selecionadas"]').disabled, false, 'a lixeira segue ligada para tentar de novo')
    // Voltar o filtro: 35 linhas; a marcada de antes do filtro NÃO volta marcada.
    await clicar('[data-menu-layout] [data-acao="origem-marcar-todas"]')
    assert.equal(visiveis().length, 35)
    assert.ok(linhaDe('Cancelado → Atendido'), 'continua na lista')
    assert.deepEqual(marcadas(), ['Em andamento → Em digitação'])
    assert.equal(contador(), '35 transições · 1 selecionada')
    t.fechar()
  }
  // Quem só vê, no DOM: clicar na linha não abre nada.
  {
    const t = await montar({ role: 'user' })
    await t.clicar(t.linhaDe('Atendido → Em aberto').querySelector('[data-coluna="origem"]'))
    assert.equal(t.$('[data-janela="cadastro"]'), null)
    assert.equal(t.$('[data-selecionar]'), null)
    assert.equal(t.$('[data-acao="incluir"]'), null)
    t.fechar()
  }
  console.log('cadastro-pedidos-transicoes-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
