// Run from apps/web: node tests/cadastro-pedidos-transicoes-sfc.cjs
// Cadastros › Pedidos transições (M-172, Harry 29/11/2026): sub-aba nova do grupo Cadastros com o
// quadro de transições de situação dos pedidos de venda, no molde da Categoria de venda. Trava:
//  - a sub-aba (lib/navGroups): "Pedidos transições" em /cadastros/pedidos-transicoes, entre
//    "Marcas" e "Produtos categoria" pela A–Z, com a permissão `cadastro_produtos` (ver); o texto
//    da permissão cita a sub-aba; o Histórico tem o nome da página e da rota;
//  - o desenho (itens 2, 3 e 8): título "Pedidos transições" sem frase; barra Layout | Excel |
//    Atualizar | + Novo cadastro (btn btn-sm h-7 py-0: 12px/500, 28px); colunas Situação de origem
//    | Situação de destino | Estornar contas | Estornar estoque | Lançar estoque | Status | Ações
//    (cabeçalho 11px/600 em cinza-claro, célula 12px, linha 32px); as três ações com a mesma
//    largura e a caixinha de 16px só de ver, no meio; Status em texto; dica "Usada N vezes de … a …";
//  - mexer só administrador (`pode_editar` do GET): lápis, lixeira e + Novo cadastro somem para
//    os outros;
//  - a lista (as 38 da carga, montadas de models/pedido_situacao.py, no JSON do contrato §4.2) em
//    A–Z por origem e destino;
//  - o Layout (item 4): um filtro por coluna, ações "Não"/"Sim", Status "Ativa"/"Inativa",
//    "Marcar todas · Limpar", borda azul filtrado, "Nenhuma transição com estes filtros.";
//  - o Excel: todas as linhas no .csv do molde (BOM, aspas), sem Ações;
//  - a janela (itens 5 e 6): Novo cadastro / Editar cadastro com Fechar no canto; as situações em
//    campo sem seta ("—" vazio) com caixinhas de escolha única (GET /situacoes, A–Z; no Editar,
//    junta a situação inativa da linha); Ações (3 caixinhas); Status "Ativa" marcada no novo;
//    título 16px/600, rótulos 11px/600, campos 28px, menu 256px; o POST/PUT com o corpo do
//    contrato; as recusas: cinza da tela (campo vazio, nada vai ao servidor) e vermelhas do
//    servidor (origem = destino, par repetido, situação inválida, não encontrada, só admin);
//  - a lixeira (item 7): "Excluir cadastro", "Excluir a transição X → Y?", Cancelar | Excluir e o
//    DELETE só depois da confirmação.
// M-541 (Harry 06/12/2026): a coluna "Reserva" (só leitura, calculada pela linha) entre Lançar
// estoque e Status: destino Em aberto = "Ativa"; senão, Estornar estoque ou Lançar estoque =
// "Desativar"; senão "Fica como está". Também no Layout, no Excel, na ajuda e na janela (muda na
// hora com as caixinhas e o destino).
// O servidor é um DUBLÊ com os JSON do contrato (a rota é da frente SIT). Nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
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
const USOS = {
  '83955-9': { vezes: 455, primeira: '15/10/2026', ultima: '29/11/2026' },
  '83955-6': { vezes: 1, primeira: '02/11/2026', ultima: '02/11/2026' },
  '9-6': { vezes: 1462, primeira: '15/10/2026', ultima: '29/11/2026' },
  '83957-84677': { vezes: 3, primeira: '28/11/2026', ultima: '28/11/2026' },
}
// O objeto `Transicao` do contrato §4.2.
const transicao = ([o, d, ec, ee, le, ativa]) => ({
  id: `tr-${o}-${d}`,
  origem: sit(o),
  destino: sit(d),
  estornar_contas: ec,
  estornar_estoque: ee,
  lancar_estoque: le,
  ativa,
  usos: USOS[`${o}-${d}`] ?? null,
  criado_em: '2026-11-29T19:10:56-03:00',
  atualizado_em: '2026-11-29T19:10:56-03:00',
})
// Como o servidor manda: A–Z pelo nome da origem e depois do destino.
const LISTA = CARGA.map(transicao).sort((a, b) => az(a.origem.nome, b.origem.nome) || az(a.destino.nome, b.destino.nome))
const SITUACOES_AZ = [...SITUACOES].sort((a, b) => az(a.nome, b.nome))
const erro = (status, detail) => Object.assign(new Error(String(status)), { statusCode: status, data: { detail } })
const porId = (id) => LISTA.find((t) => t.id === id)

// ═══════════════════════════════════════════════ a sub-aba (lib/navGroups)
{
  const labels = nav.TABS_CADASTROS_GRUPO.map((t) => t.label)
  const i = labels.indexOf('Pedidos transições')
  assert.ok(i > 0, 'a sub-aba existe')
  // M-533 (06/12/2026): Origem fiscal (só de administrador) entrou entre Marcas e Pedidos transições.
  assert.deepEqual(labels.slice(i - 2, i + 2), ['Marcas', 'Origem fiscal', 'Pedidos transições', 'Produtos categoria'], 'entre Origem fiscal e Produtos categoria (A–Z)')
  assert.deepEqual([...labels].sort((a, b) => a.localeCompare(b, 'pt-BR')), labels, 'a fileira segue em A–Z')
  const aba = nav.TABS_CADASTROS_GRUPO[i]
  assert.deepEqual(aba, { to: '/cadastros/pedidos-transicoes', label: 'Pedidos transições', resource: 'cadastro_produtos' })
  assert.ok(!nav.TABS_CADASTROS.some((t) => t.label === 'Pedidos transições'), 'só na segunda fileira')
  const ver = { role: 'user', permissions: { cadastro_produtos: { view: true } } }
  const nao = { role: 'user', permissions: { cadastro: { view: true }, marcas: { view: true }, segmentos: { view: true } } }
  const so = (u) => nav.allowedTabs(nav.TABS_CADASTROS_GRUPO, u).map((t) => t.label)
  assert.ok(so(ver).includes('Pedidos transições'), 'quem vê Produtos vê a sub-aba')
  assert.ok(!so(nao).includes('Pedidos transições'), 'as outras permissões de Cadastros não abrem')
  assert.ok(!so({ role: 'user', permissions: { cadastro_produtos: { edit: true } } }).includes('Pedidos transições'), 'edit sem view não abre')
  assert.ok(so({ role: 'admin' }).includes('Pedidos transições'))
  // A aba Cadastros fica marcada nela também.
  const cadastros = nav.TABS_CADASTROS.find((t) => t.label === 'Cadastros')
  assert.ok(nav.tabRoutes(cadastros).includes('/cadastros/pedidos-transicoes'))
  // O texto da permissão (tela Permissões) cita a sub-aba; o recurso existe no servidor.
  const can = ler('../composables/useCan.ts')
  assert.match(can, /cadastro_produtos: 'Produtos — sub-abas [^']*Pedidos transições[^']*\(ver; criar, editar e excluir só admin\)',/)
  assert.match(ler('../../api/app/schemas/permissions.py'), /"cadastro_produtos",/)
  // O Histórico: o nome da página e o da rota (vieram da BASE).
  const nomes = ler('../../api/app/historico/nomes.py')
  assert.ok(nomes.includes('    "/cadastros/pedidos-transicoes": "Cadastros › Pedidos transições",'))
  assert.ok(nomes.includes('    "/api/pedido-transicoes": "Cadastros › Pedidos transições",'))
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
  // A barra: Layout | Excel | Atualizar | + Novo cadastro, todos btn btn-sm h-7 py-0.
  const acoes = tpl.slice(tpl.indexOf('<template #barra>'), tpl.indexOf('</template>', tpl.indexOf('<template #barra>')))
  assert.ok(acoes.length > 0, 'a barra no slot do topo')
  // M-413: a barra são os botões antes do menu do Layout (o espaço e a quebra vêm do CadastrosTopo).
  const barra = acoes.slice(0, acoes.indexOf('<PopoverPortal>'))
  const ordem = ['Layout', '> Excel', '> Atualizar', '> Novo cadastro'].map((t) => barra.indexOf(t))
  assert.ok(ordem.every((i, k) => i > 0 && (k === 0 || i > ordem[k - 1])), 'Layout, Excel, Atualizar, + Novo cadastro')
  const botoes = [...barra.matchAll(/<button\b[^>]*>/g)].map((m) => m[0])
  assert.equal(botoes.length, 4)
  for (const b of botoes) assert.match(b, /class="btn btn-sm (btn-ghost |btn-primary )?h-7 py-0"/, 'btn btn-sm h-7 py-0 (12px/500, 28px)')
  // M-241 (02/12/2026): filtro ligado CHEIO na cor da aba ativa (fundo e borda --primary).
  assert.match(barra, /<button\s+type="button"\s+class="btn btn-sm h-7 py-0"\s+:class="\{ 'border-primary bg-primary text-primary-foreground hover:bg-primary\/90 hover:text-primary-foreground': filtroLigado \}"\s+data-acao="layout"\s*>\s*Layout\s*<ChevronDown class="h-3 w-3 ml-1" \/>/, 'Layout ▾ cheio na cor do tema quando filtra')
  assert.doesNotMatch(barra, /border-blue-400/)
  assert.match(barra, /<button\s+class="btn btn-sm h-7 py-0"\s+:disabled="!linhas\.length"\s+title="Baixar todas as informações desta tabela"\s+data-acao="excel"\s+@click="baixarExcel"\s*>\s*<Download class="h-4 w-4 mr-1" \/> Excel/)
  // M-413: Atualizar cheio na cor do tema (o mesmo efeito e o mesmo símbolo).
  assert.match(barra, /<button class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="load">\s*<RefreshCw[^>]*\/> Atualizar/)
  assert.doesNotMatch(barra, /btn-ghost/)
  assert.match(barra, /<button v-if="podeEditar" class="btn btn-sm btn-primary h-7 py-0" data-acao="novo-cadastro" @click="abrirCadastro\(\)">\s*<Plus /, '+ Novo cadastro na cor do tema, só para quem mexe')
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
  // A tabela: as colunas do pedido, nesta ordem. M-241 (02/12/2026): no padrão do tema
  // (.tabela-padrao): cabeçalho e linha com o mouse na cor do tema, tudo no centro e só a 1ª
  // coluna à esquerda, sem linha vertical, uma moldura só (0,75px, raio 4px).
  const ths = [...tpl.matchAll(/<th\b[^>]*>([^<]*)<\/th>/g)]
  assert.deepEqual(ths.map((m) => m[1]), [
    'Situação de origem', 'Situação de destino', 'Estornar contas', 'Estornar estoque', 'Lançar estoque', 'Reserva', 'Status', 'Ações',
  ])
  for (const m of ths) assert.match(m[0], /<th class="px-2 py-2">/, 'cabeçalho só com o recuo (letra, cor e alinhamento da classe comum)')
  assert.match(tpl, /<thead class="sticky top-0 z-10">/, 'sem o fundo cinza')
  // M-413: rola por dentro (cabeçalho parado) só a partir de 1024px, até 100vh − 290px e nunca
  // menos de 240px.
  assert.match(tpl, /<div class="rounded border-\[0\.75px\] overflow-x-auto lg:overflow-auto lg:max-h-\[max\(240px,calc\(100vh-290px\)\)\] max-w-5xl" data-tabela-transicoes>/, 'uma moldura só, por fora')
  // Simetria: table-fixed; as duas situações sem largura (dividem o resto); as três ações iguais.
  // M-541: a Reserva com a largura das ações; a tabela não encolhe abaixo de 952px (840 + 112).
  assert.match(tpl, /<table class="tabela-padrao w-full min-w-\[952px\] table-fixed text-sm border-collapse">/)
  const cols = [...tpl.matchAll(/<col\b([^>]*)\/>/g)].map((m) => m[1].trim())
  assert.deepEqual(cols, [
    'data-coluna="origem"', 'data-coluna="destino"',
    'class="w-[112px]" data-coluna="acao"', 'class="w-[112px]" data-coluna="acao"', 'class="w-[112px]" data-coluna="acao"',
    'class="w-[112px]" data-coluna="reserva"',
    'class="w-[80px]" data-coluna="status"', 'class="w-20" data-coluna="acoes"',
  ])
  const linha = tpl.slice(tpl.indexOf('<tr\n            v-for="t in transicoesVisiveis"'), tpl.indexOf('</tr>', tpl.indexOf('v-for="t in transicoesVisiveis"')))
  assert.ok(linha.length > 0, 'as linhas vêm de transicoesVisiveis')
  assert.match(linha, /class="h-8"\s/, 'linha de 32px, sem hover próprio')
  assert.match(linha, /:title="dicaUsos\(t\)"/, 'a dica da linha')
  assert.equal((linha.match(/<td\s+class="px-[12] py-1[ "]/g) || []).length, 8, 'células só com o recuo')
  // M-541: a Reserva em texto simples (sem cor, selo nem símbolo; 12px no centro da .tabela-padrao),
  // entre Lançar estoque e Status.
  assert.match(linha, /<td class="px-2 py-1" data-coluna="reserva">\{\{ reservaTexto\(t\) \}\}<\/td>/, 'Reserva em texto, sem cor')
  assert.ok(linha.indexOf('data-coluna="lancar_estoque"') < linha.indexOf('data-coluna="reserva"') && linha.indexOf('data-coluna="reserva"') < linha.indexOf('data-coluna="status"'), 'Reserva entre Lançar estoque e Status')
  for (const td of linha.match(/<td\b[^>]*>/g)) assert.doesNotMatch(td, /border|text-xs|text-center|text-left/, td)
  const caixas = [...linha.matchAll(/<input\b[^>]*>/g)].map((m) => m[0])
  assert.equal(caixas.length, 3, 'uma caixinha por ação')
  for (const [k, campo] of ['estornar_contas', 'estornar_estoque', 'lancar_estoque'].entries()) {
    assert.match(caixas[k], new RegExp(`type="checkbox"\\s+class="size-4 align-middle pointer-events-none accent-primary"\\s+:checked="t\\.${campo}"\\s+tabindex="-1"\\s+aria-disabled="true"[\\s\\S]*@click\\.prevent`), `${campo}: caixinha de 16px só de ver (sem clique nem foco)`)
  }
  assert.equal((linha.match(/class="px-2 py-1" data-coluna="(estornar_contas|estornar_estoque|lancar_estoque)"/g) || []).length, 3, 'no meio da célula (centro da .tabela-padrao)')
  assert.match(linha, /data-coluna="status"\s*>\{\{ statusTexto\(t\) \}\}<\/td>/, 'Status em texto')
  assert.match(linha, /<div v-if="podeEditar" class="flex gap-0\.5 justify-center">[\s\S]*title="Editar"[\s\S]*<Pencil[\s\S]*title="Excluir"[\s\S]*<Trash2/, 'lápis e lixeira, só para quem mexe')
  assert.match(tpl, /<tr v-else-if="!transicoesVisiveis\.length" data-aviso="sem-linhas-filtro">\s*<td colspan="8"[^>]*>Nenhuma transição com estes filtros\.<\/td>/)
  assert.doesNotMatch(tpl, /colspan="7"/, 'as linhas de aviso ocupam as 8 colunas')
  // A janela: título 16px/600 e Fechar no canto; rótulos 11px/600; campos de 28px sem seta; menu de 256px.
  const janela = tpl.slice(tpl.indexOf('data-janela="cadastro"'), tpl.indexOf('data-janela="excluir"'))
  assert.match(janela, /<h3 class="text-base font-semibold">\{\{ cadEditando \? 'Editar cadastro' : 'Novo cadastro' \}\}<\/h3>\s*<button type="button" class="p-1 hover:bg-muted rounded" title="Fechar"[^>]*@click="fecharCadastro"><X /)
  assert.equal((janela.match(/<div class="text-\[11px\] font-semibold leading-\[14px\]">/g) || []).length, 4, 'rótulos 11px/600: situação (×2 pelo v-for), Ações, Reserva (M-541) e Status')
  assert.match(janela, /<div data-campo="reserva">\s*<div class="text-\[11px\] font-semibold leading-\[14px\]">Reserva<\/div>\s*<p class="mt-1 text-xs" data-reserva-cadastro>\{\{ cadReserva \}\}<\/p>/, 'a Reserva da janela, só de ver')
  assert.match(janela, /<button\s+type="button"\s+class="mt-1 flex h-7 w-full items-center rounded border border-input bg-background px-2 text-left text-sm"/, 'campo de 28px')
  assert.match(janela, /\{\{ nomeDoCampo\(c\.campo\) \?\? '—' \}\}/, 'vazio "—"')
  assert.doesNotMatch(janela, /<select|ChevronDown|Chevron/, 'campo sem seta')
  assert.match(janela, /:data-menu-situacao="c\.campo"\s+class="z-\[70\] w-64 max-w-\[calc\(100vw-16px\)\] max-h-72 overflow-y-auto rounded-md border bg-background p-2 shadow-lg"/, 'menu de 256px, por cima da janela')
  assert.match(janela, /type="checkbox"\s+class="size-4 shrink-0"\s+:checked="valorDoCampo\(c\.campo\) === s\.id"/, 'caixinhas de escolha única')
  assert.match(janela, /v-model="cadAcoes\[a\.campo\]" type="checkbox" class="size-4 shrink-0"/)
  assert.match(janela, /v-model="cadAtiva" type="checkbox" class="size-4 shrink-0" data-campo="ativa" \/>\s*Ativa/)
  assert.match(janela, /<p v-if="cadAviso" class="text-xs text-muted-foreground" data-aviso="campos-vazios">/, 'campo vazio em cinza')
  assert.match(janela, /v-if="cadErro"\s+class="rounded border border-destructive\/50 bg-destructive\/10 px-3 py-2 text-xs text-destructive/, 'recusa em vermelho')
  assert.match(janela, />Cancelar<\/button>\s*<button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="cadSalvando" data-acao="salvar-cadastro" @click="salvarCadastro">[\s\S]{0,80}Salvar/, 'Cancelar | Salvar')
  // A lixeira.
  const exc = tpl.slice(tpl.indexOf('data-janela="excluir"'))
  assert.match(exc, /<h3 class="text-base font-semibold">Excluir cadastro<\/h3>\s*<p class="text-xs" data-texto="excluir">\{\{ textoExclusao \}\}<\/p>/)
  assert.match(exc, />Cancelar<\/button>\s*<button\s+type="button"\s+class="btn btn-sm btn-destructive h-7 py-0"[\s\S]{0,120}data-acao="confirmar-exclusao"[\s\S]{0,80}Excluir\s*<\/button>/)
}

// ═══════════════════════════════════════════════ o setup de verdade com o dublê do servidor + HTML de SSR
const PageHeader = (() => {
  const { descriptor: d } = parse(ler('../components/PageHeader.vue'))
  const s = compileScript(d, { id: 'ph', inlineTemplate: true })
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(s.content))(requerer, mod, mod.exports)
  return mod.exports.default
})()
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

async function pagina({ role = 'admin', respostas = {}, lista = LISTA, podeEditar = role === 'admin' } = {}) {
  const sfc = compileScript(descriptor, { id: 'pt' })
  const t = compileTemplate({ source: tpl, filename: ARQ, id: 'pt', compilerOptions: { isTS: true, bindingMetadata: sfc.bindings } })
  assert.deepEqual(t.errors, [])
  const calls = []
  const ajudas = []
  const g = {
    ref: Vue.ref,
    computed: Vue.computed,
    definePageMeta: () => {},
    useAjuda: (a) => ajudas.push(a),
    useAuthStore: () => ({ user: { role } }),
    useApi: () => ({
      api: async (url, opts = {}) => {
        const method = opts.method || 'GET'
        calls.push({ url, method, body: opts.body })
        const r = respostas[`${method} ${url}`]
        if (typeof r === 'function') return r(opts)
        if (r instanceof Error) throw r
        if (r !== undefined) return structuredClone(r)
        if (url === '/api/pedido-transicoes' && method === 'GET') {
          const out = { transicoes: structuredClone(typeof lista === 'function' ? lista() : lista) }
          if (podeEditar !== undefined) out.pode_editar = podeEditar
          return out
        }
        if (url === '/api/pedido-transicoes/situacoes') return { situacoes: structuredClone(SITUACOES_AZ) }
        if (method === 'DELETE') return null
        return {}
      },
    }),
  }
  const nomes = Object.keys(g)
  const mod = { exports: {} }
  new Function('require', 'module', 'exports', ...nomes, transpile(sfc.content))(requerer, mod, mod.exports, ...nomes.map((n) => g[n]))
  const tmod = { exports: {} }
  new Function('require', 'module', 'exports', transpile(t.code))(requerer, tmod, tmod.exports)
  const comp = mod.exports.default
  const app = (raiz) => {
    const a = Vue.createSSRApp({ render: () => Vue.h(Vue.Suspense, null, { default: () => Vue.h(raiz) }) })
    a.config.warnHandler = () => {}
    a.component('PageHeader', PageHeader)
    a.component('CadastrosTopo', CadastrosTopo)
    for (const n of ['RouteTabs', 'CadastrosSubAbas']) {
      a.component(n, { inheritAttrs: false, setup: (_, { slots }) => () => Vue.h('span', { 'data-stub': n }, slots.default?.()) })
    }
    return a
  }
  // O setup tem `await load()` no topo: roda uma vez dentro de um app (Suspense) e guarda o estado;
  // cada html() desenha de novo com esse mesmo estado.
  let bruto = null
  await renderToString(app({ ...comp, render: tmod.exports.render, async setup(props, ctx) { bruto = await comp.setup(props, ctx); return bruto } }))
  const estado = Vue.proxyRefs(bruto)
  const filho = { ...comp, render: tmod.exports.render, setup: () => bruto }
  const html = async () => semComentarios(await renderToString(app(filho)))
  return { estado, calls, html, ajudas }
}
const pares = (lista) => lista.map((t) => `${t.origem.nome} → ${t.destino.nome}`)
// A tabela do HTML (sem os menus): o pedaço da moldura.
const tabelaDe = (h) => h.slice(h.indexOf('data-tabela-transicoes'), h.indexOf('</table>'))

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
    // M-413: o título é "Cadastros" (uma vez, 22px/600), sem o nome da sub-aba nem frase; a barra
    // Layout | Excel | Atualizar | + Novo cadastro antes da moldura.
    assert.equal((h.match(/<h1\b/g) || []).length, 1, 'um título só')
    assert.match(h, /<h1 class="cadastros-topo-titulo text-xl sm:text-\[22px\] font-semibold tracking-tight leading-tight"[^>]*>Cadastros<\/h1>/, 'título "Cadastros" 22px/600')
    assert.ok(!h.includes('>Pedidos transições</h1>'), 'o nome da sub-aba não se repete')
    assert.doesNotMatch(h, /page-header/, 'sem o PageHeader e sem frase')
    assert.ok(h.indexOf('>Cadastros</h1>') < h.indexOf('data-stub="RouteTabs"') && h.indexOf('data-stub="RouteTabs"') < h.indexOf('data-stub="CadastrosSubAbas"'), 'título, 1ª e 2ª fileiras')
    {
      const barraH = h.slice(h.indexOf('data-cadastros-barra'), h.indexOf('data-tabela-transicoes'))
      const ordemH = ['data-acao="layout"', 'data-acao="excel"', 'data-acao="atualizar"', 'data-acao="novo-cadastro"'].map((t) => barraH.indexOf(t))
      assert.ok(ordemH.every((i, k) => i > 0 && (k === 0 || i > ordemH[k - 1])), 'Layout | Excel | Atualizar | + Novo cadastro')
    }
    const tab = tabelaDe(h)
    const linhasHtml = [...tab.matchAll(/<tr class="h-8"[^>]*data-transicao="([^"]+)"/g)].map((m) => m[1].replace(/&gt;/g, '>'))
    assert.deepEqual(linhasHtml, pares(estado.linhas), 'as 38 na tela, na ordem')
    // Os números da carga: 36 Ativas, 1 Estornar contas, 9 Estornar estoque, 6 Lançar estoque.
    const marcadas = (campo) => (tab.match(new RegExp(`data-coluna="${campo}"><input type="checkbox" class="size-4 align-middle pointer-events-none accent-primary" checked tabindex="-1" aria-disabled="true"`, 'g')) || []).length
    assert.equal(marcadas('estornar_contas'), 1)
    assert.equal(marcadas('estornar_estoque'), 9)
    assert.equal(marcadas('lancar_estoque'), 6)
    assert.equal((tab.match(/<input type="checkbox" class="size-4 align-middle pointer-events-none accent-primary"( checked)? tabindex="-1" aria-disabled="true"/g) || []).length, 38 * 3, 'todas só de ver')
    assert.equal((tab.match(/data-coluna="status">Ativa<\/td>/g) || []).length, 36)
    assert.equal((tab.match(/class="px-2 py-1 text-muted-foreground" data-coluna="status">Inativa<\/td>/g) || []).length, 2)
    const semAcao = estado.linhas.filter((t) => !t.estornar_contas && !t.estornar_estoque && !t.lancar_estoque)
    assert.equal(semAcao.length, 23, '23 sem ação')
    assert.match(tab, /aria-label="Estornar contas: Sim"/)
    // A dica pelo histórico.
    assert.match(tab, /<tr class="h-8" title="Usada 455 vezes de 15\/10\/2026 a 29\/11\/2026" data-transicao="Aguardando Cancelamento → Atendido"/)
    assert.match(tab, /title="Usada 1 vez, em 02\/11\/2026" data-transicao="Aguardando Cancelamento → Em aberto"/)
    assert.match(tab, /title="Usada 1\.462 vezes de 15\/10\/2026 a 29\/11\/2026" data-transicao="Atendido → Em aberto"/)
    assert.match(tab, /title="Usada 3 vezes em 28\/11\/2026" data-transicao="Aguardando Devolução → Manutenção"/)
    assert.match(tab, /<tr class="h-8" data-transicao="Cancelado → Atendido"/, 'sem uso, sem dica')
    // Quem mexe: lápis e lixeira em cada linha e o + Novo cadastro.
    assert.equal((tab.match(/data-acao="editar"/g) || []).length, 38)
    assert.equal((tab.match(/data-acao="excluir"/g) || []).length, 38)
    assert.match(h, /data-acao="novo-cadastro"/)
  }
  // A tela só garante a ordem: a lista que veio fica como veio.
  {
    const invertida = [...LISTA].reverse()
    const { estado } = await pagina({ lista: invertida })
    assert.deepEqual(pares(estado.linhas), pares(LISTA))
    assert.deepEqual(estado.transicoes.map((t) => t.id), invertida.map((t) => t.id))
  }
  // Quem só vê: sem lápis, lixeira e + Novo cadastro (o `pode_editar` do servidor manda; sem ele, o papel).
  {
    for (const caso of [{ role: 'user' }, { role: 'user', podeEditar: undefined }, { role: 'admin', podeEditar: false }]) {
      const { estado, html } = await pagina(caso)
      assert.equal(estado.podeEditar, false, JSON.stringify(caso))
      const h = await html()
      assert.doesNotMatch(h, /data-acao="(novo-cadastro|editar|excluir)"/)
      assert.match(h, /data-acao="layout"/)
      assert.match(h, /data-acao="excel"/)
      assert.match(h, /data-acao="atualizar"/)
      assert.match(h, />Ações<\/th>/, 'a coluna fica (vazia), como no molde')
    }
    const { estado } = await pagina({ role: 'admin', podeEditar: undefined })
    assert.equal(estado.podeEditar, true, 'sem `pode_editar`: o administrador mexe')
  }
  // Vazio e erro de leitura.
  {
    const { html } = await pagina({ lista: [] })
    const h = await html()
    assert.match(h, />Nenhuma transição\.<\/td>/)
    assert.match(h, /<button class="btn btn-sm h-7 py-0" disabled title="Baixar todas as informações desta tabela" data-acao="excel">/, 'Excel apagado sem linhas')
    const { estado, html: h2 } = await pagina({ respostas: { 'GET /api/pedido-transicoes': erro(403, { code: 'forbidden', resource: 'cadastro_produtos', action: 'view' }) } })
    assert.equal(estado.error, 'Você não tem permissão para esta tela.')
    assert.match(await h2(), /Você não tem permissão para esta tela\./)
  }
  // Excel: todas as linhas (com ou sem filtro), na ordem da tela, com o texto da tela; sem Ações.
  {
    const { estado } = await pagina({ role: 'user' })
    estado.marcarFiltro('status', false)
    const tab = estado.linhasExcel()
    // M-541 (g): a Reserva antes do Status, com o texto da tela.
    assert.deepEqual(tab[0], ['Situação de origem', 'Situação de destino', 'Estornar contas', 'Estornar estoque', 'Lançar estoque', 'Reserva', 'Status'])
    assert.equal(tab.length, 39, 'as 38, mesmo com o filtro')
    assert.deepEqual(tab[1], ['Aguardando Cancelamento', 'Atendido', 'Não', 'Não', 'Sim', 'Desativar', 'Ativa'])
    assert.deepEqual(tab.find((r) => r[0] === 'Em digitação' && r[1] === 'Cancelado'), ['Em digitação', 'Cancelado', 'Sim', 'Sim', 'Não', 'Desativar', 'Ativa'])
    assert.deepEqual(tab.find((r) => r[0] === 'Em aberto' && r[1] === 'Atendido'), ['Em aberto', 'Atendido', 'Não', 'Não', 'Sim', 'Desativar', 'Inativa'])
    assert.deepEqual(tab.find((r) => r[0] === 'Atendido' && r[1] === 'Em aberto'), ['Atendido', 'Em aberto', 'Não', 'Sim', 'Não', 'Ativa', 'Ativa'])
    assert.deepEqual(tab.find((r) => r[0] === 'Em aberto' && r[1] === 'Em digitação'), ['Em aberto', 'Em digitação', 'Não', 'Não', 'Não', 'Fica como está', 'Ativa'])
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
      assert.equal(ls[0], '"Situação de origem","Situação de destino","Estornar contas","Estornar estoque","Lançar estoque","Reserva","Status"')
      assert.equal(ls[1], '"Aguardando Cancelamento","Atendido","Não","Não","Sim","Desativar","Ativa"')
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
  // Layout: um filtro por coluna; ações "Não"/"Sim"; Status "Ativa"/"Inativa"; as situações em A–Z.
  {
    let lista = LISTA
    const { estado, html } = await pagina({ lista: () => lista })
    const vis = () => pares(estado.transicoesVisiveis)
    assert.deepEqual(estado.FILTROS_LAYOUT.map((f) => f.titulo), [
      'Situação de origem', 'Situação de destino', 'Estornar contas', 'Estornar estoque', 'Lançar estoque', 'Reserva', 'Status',
    ])
    // Larguras dos blocos: as situações 200px; os de "Não"/"Sim", a Reserva e o Status 144px ("Marcar todas · Limpar" numa linha).
    assert.deepEqual(estado.FILTROS_LAYOUT.map((f) => f.largura), ['sm:w-[200px]', 'sm:w-[200px]', 'sm:w-[144px]', 'sm:w-[144px]', 'sm:w-[144px]', 'sm:w-[144px]', 'sm:w-[144px]'])
    assert.deepEqual(estado.opcoesFiltro.reserva, ['Ativa', 'Desativar', 'Fica como está'])
    assert.ok(estado.opcoesFiltro.reserva.every((v) => estado.marcado('reserva', v)), 'a Reserva começa toda marcada')
    assert.deepEqual(estado.opcoesFiltro.origem, SITUACOES_AZ.map((s) => s.nome), 'as 13 são origem de alguma')
    assert.deepEqual(estado.opcoesFiltro.destino, SITUACOES_AZ.map((s) => s.nome), 'e destino de alguma')
    for (const c of ['estornar_contas', 'estornar_estoque', 'lancar_estoque']) assert.deepEqual(estado.opcoesFiltro[c], ['Não', 'Sim'])
    assert.deepEqual(estado.opcoesFiltro.status, ['Ativa', 'Inativa'])
    assert.equal(estado.filtroLigado, false)
    // Status: só as Inativas.
    estado.alternarFiltro('status', 'Ativa', false)
    assert.deepEqual(vis(), ['Em aberto → Atendido', 'Em andamento → Em digitação'])
    assert.equal(estado.filtroLigado, true, 'filtrado: cheio na cor do tema')
    let h = await html()
    assert.match(h, /class="btn btn-sm h-7 py-0 border-primary bg-primary text-primary-foreground hover:bg-primary\/90 hover:text-primary-foreground" data-acao="layout"/)
    // + Lançar estoque "Sim": as duas Inativas, só a que lança estoque.
    estado.alternarFiltro('lancar_estoque', 'Não', false)
    assert.deepEqual(vis(), ['Em aberto → Atendido'])
    // + Estornar estoque "Sim": nenhuma.
    estado.marcarFiltro('estornar_estoque', false)
    estado.alternarFiltro('estornar_estoque', 'Sim', true)
    assert.deepEqual(vis(), [])
    h = await html()
    assert.match(tabelaDe(h), /<tr data-aviso="sem-linhas-filtro"><td colspan="8" class="text-center py-6 text-xs text-muted-foreground">Nenhuma transição com estes filtros\.<\/td><\/tr>/)
    // Marcar todas de cada um: tudo de volta.
    for (const f of estado.FILTROS_LAYOUT) estado.marcarFiltro(f.campo, true)
    assert.equal(estado.transicoesVisiveis.length, 38)
    assert.equal(estado.filtroLigado, false)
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
    // O menu no HTML: os sete blocos com "Marcar todas · Limpar" (M-541: a Reserva antes do Status).
    h = await html()
    const menu = h.slice(h.indexOf('data-menu-layout'), h.indexOf('data-tabela-transicoes'))
    assert.equal((menu.match(/>Marcar todas<\/button>/g) || []).length, 7)
    assert.equal((menu.match(/>Limpar<\/button>/g) || []).length, 7)
    for (const c of ['estornar_contas', 'estornar_estoque', 'lancar_estoque']) {
      const bloco = menu.slice(menu.indexOf(`data-filtro="${c}"`), menu.indexOf('data-filtro=', menu.indexOf(`data-filtro="${c}"`) + 5))
      assert.deepEqual([...bloco.matchAll(/data-valor="([^"]+)"/g)].map((m) => m[1]), ['Não', 'Sim'], c)
    }
    assert.ok(menu.indexOf('data-filtro="lancar_estoque"') < menu.indexOf('data-filtro="reserva"') && menu.indexOf('data-filtro="reserva"') < menu.indexOf('data-filtro="status"'), 'Reserva entre Lançar estoque e Status')
    const blocoReserva = menu.slice(menu.indexOf('data-filtro="reserva"'), menu.indexOf('data-filtro="status"'))
    assert.deepEqual([...blocoReserva.matchAll(/data-valor="([^"]+)"/g)].map((m) => m[1]), ['Ativa', 'Desativar', 'Fica como está'])
  }
  // M-541: a coluna Reserva — calculada pela própria linha (nada novo vem do servidor nem é gravado).
  {
    const { estado, calls, html, ajudas } = await pagina()
    const reservaNaTela = (h, par) => {
      const tab = tabelaDe(h)
      const i = tab.indexOf(`data-transicao="${par}"`)
      assert.ok(i > 0, par)
      return /data-coluna="reserva">([^<]*)<\/td>/.exec(tab.slice(i))[1]
    }
    let h = await html()
    // (a)–(f) os casos do pedido (linha Ativa e Inativa).
    const casos = [
      ['Em aberto → Aguardando Cancelamento', 'Desativar'], // (a) Estornar estoque
      ['Atendido → Em aberto', 'Ativa'], // (b) destino Em aberto, com caixinha
      ['Aguardando Cancelamento → Em aberto', 'Ativa'], // (c) destino Em aberto, sem caixinha
      ['Em aberto → Em digitação', 'Fica como está'], // (d) sem caixinha
      ['Em aberto → Atendido', 'Desativar'], // (e) Inativa, Lançar estoque
      ['Em digitação → Entregue', 'Fica como está'], // (f) sem caixinha
      ['Em andamento → Em digitação', 'Desativar'], // Inativa, Estornar estoque
      ['Em digitação → Cancelado', 'Desativar'], // Estornar contas e Estornar estoque
    ]
    for (const [par, esperado] of casos) {
      assert.equal(reservaNaTela(h, par), esperado, par)
      assert.equal(estado.reservaTexto(estado.linhas.find((t) => `${t.origem.nome} → ${t.destino.nome}` === par)), esperado, par)
    }
    // As contas da carga: 3 Ativa (destino Em aberto), 13 Desativar, 22 Fica como está; texto
    // simples, sem cor (a célula só com o recuo).
    const tab = tabelaDe(h)
    assert.equal((tab.match(/<td class="px-2 py-1" data-coluna="reserva">Ativa<\/td>/g) || []).length, 3)
    assert.equal((tab.match(/<td class="px-2 py-1" data-coluna="reserva">Desativar<\/td>/g) || []).length, 13)
    assert.equal((tab.match(/<td class="px-2 py-1" data-coluna="reserva">Fica como está<\/td>/g) || []).length, 22)
    assert.match(h, /<th class="px-2 py-2">Lançar estoque<\/th><th class="px-2 py-2">Reserva<\/th><th class="px-2 py-2">Status<\/th>/)
    // (f) marcar Lançar estoque na linha muda para Desativar na hora, sem reler a lista.
    const linha = estado.transicoes.find((t) => t.id === 'tr-21-83953')
    linha.lancar_estoque = true
    h = await html()
    assert.equal(reservaNaTela(h, 'Em digitação → Entregue'), 'Desativar')
    linha.lancar_estoque = false
    linha.estornar_estoque = true
    assert.equal(estado.reservaTexto(linha), 'Desativar', 'Estornar estoque também')
    linha.estornar_estoque = false
    assert.equal(estado.reservaTexto(linha), 'Fica como está')
    assert.deepEqual(calls.map((c) => `${c.method} ${c.url}`), ['GET /api/pedido-transicoes'], 'nada vai ao servidor')
    // Na janela de edição: muda com as caixinhas e com o destino, antes de salvar.
    await estado.abrirCadastro(linha)
    assert.equal(estado.cadReserva, 'Fica como está')
    estado.cadAcoes.lancar_estoque = true
    assert.equal(estado.cadReserva, 'Desativar')
    h = await html()
    assert.match(h, /<div data-campo="reserva"><div class="text-\[11px\] font-semibold leading-\[14px\]">Reserva<\/div><p class="mt-1 text-xs" data-reserva-cadastro(="")?>Desativar<\/p><\/div>/)
    estado.escolherSituacao('destino', 6) // Em aberto
    assert.equal(estado.cadReserva, 'Ativa', 'destino Em aberto, com caixinha')
    estado.cadAcoes.lancar_estoque = false
    assert.equal(estado.cadReserva, 'Ativa', 'destino Em aberto, sem caixinha')
    estado.escolherSituacao('destino', 83953) // Entregue
    assert.equal(estado.cadReserva, 'Fica como está')
    estado.cadAcoes.estornar_contas = true
    assert.equal(estado.cadReserva, 'Fica como está', 'Estornar contas não mexe na reserva')
    estado.fecharCadastro()
    assert.ok(!calls.some((c) => c.method !== 'GET'), 'nada gravado')
    // O Layout filtra pela Reserva: só "Ativa" = as três que vão para Em aberto.
    estado.marcarFiltro('reserva', false)
    estado.alternarFiltro('reserva', 'Ativa', true)
    assert.deepEqual(pares(estado.transicoesVisiveis), ['Aguardando Cancelamento → Em aberto', 'Atendido → Em aberto', 'Em digitação → Em aberto'])
    assert.equal(estado.filtroLigado, true)
    estado.marcarFiltro('reserva', true)
    assert.equal(estado.transicoesVisiveis.length, 38)
    // A ajuda da tela: o item "Reserva".
    assert.equal(ajudas.length, 1)
    assert.equal(ajudas[0].titulo, 'Cadastros')
    const itens = ajudas[0].conteudo.flatMap((s) => s.itens)
    assert.equal(
      itens.find((i) => i.termo === 'Reserva')?.texto,
      'O que a transição faz com a reserva de estoque do pedido: Ativa (o pedido passa a reservar), Desativar (a reserva sai) ou Fica como está.',
    )
  }
  // Novo cadastro: a janela começa vazia ("—"), sem ação e Ativa; lê as situações ativas.
  {
    const { estado, calls, html } = await pagina()
    await estado.abrirCadastro()
    assert.equal(estado.cadAberto, true)
    assert.equal(estado.cadEditando, null)
    assert.deepEqual(calls.slice(1).map((c) => `${c.method} ${c.url}`), ['GET /api/pedido-transicoes/situacoes'])
    assert.deepEqual(estado.opcoesSituacao.map((s) => s.nome), SITUACOES_AZ.map((s) => s.nome), 'as ativas, em A–Z')
    assert.equal(estado.cadOrigem, null)
    assert.equal(estado.cadDestino, null)
    assert.deepEqual({ ...estado.cadAcoes }, { estornar_contas: false, estornar_estoque: false, lancar_estoque: false })
    assert.equal(estado.cadAtiva, true, '"Ativa" marcada no novo')
    let h = await html()
    const jan = h.slice(h.indexOf('data-janela="cadastro"'))
    assert.match(jan, /<h3 class="text-base font-semibold">Novo cadastro<\/h3><button type="button" class="p-1 hover:bg-muted rounded" title="Fechar"/)
    assert.match(jan, /<div class="text-\[11px\] font-semibold leading-\[14px\]">Situação de origem \*<\/div>/)
    assert.match(jan, /<div class="text-\[11px\] font-semibold leading-\[14px\]">Situação de destino \*<\/div>/)
    assert.equal((jan.match(/class="mt-1 flex h-7 w-full items-center rounded border border-input bg-background px-2 text-left text-sm text-muted-foreground"[^>]*><span class="truncate">—<\/span>/g) || []).length, 2, 'os dois vazios: "—"')
    assert.match(jan, />Ações<\/div><div class="mt-1 space-y-1"><label[^>]*><input type="checkbox" class="size-4 shrink-0" data-acao-campo="estornar_contas"> Estornar contas<\/label>/)
    assert.match(jan, /data-acao-campo="estornar_estoque"> Estornar estoque</)
    assert.match(jan, /data-acao-campo="lancar_estoque"> Lançar estoque</)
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
    h = await html()
    const mDest = h.slice(h.indexOf('data-menu-situacao="destino"'))
    assert.equal((mDest.slice(0, mDest.indexOf('data-campo="acoes"')).match(/ checked/g) || []).length, 1, 'uma só marcada')
    assert.match(mDest, /<input type="checkbox" class="size-4 shrink-0" checked data-situacao="6"><span class="truncate">Em aberto<\/span>/)
    // Salvar: o POST com o corpo do contrato; fecha e relê a lista.
    await estado.salvarCadastro()
    const post = calls.find((c) => c.method === 'POST')
    assert.deepEqual(post, {
      url: '/api/pedido-transicoes',
      method: 'POST',
      body: { origem_id: 83955, destino_id: 6, estornar_contas: false, estornar_estoque: false, lancar_estoque: true, ativa: true },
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
  // Editar: a janela abre com a linha; a situação que ficou inativa entra nas caixinhas; PUT.
  {
    const linha = porId('tr-15-21') // Em andamento → Em digitação (Estornar estoque, Inativa)
    const ativas = SITUACOES_AZ.filter((s) => s.id !== 21) // "Em digitação" ficou inativa
    const { estado, calls, html } = await pagina({ respostas: { 'GET /api/pedido-transicoes/situacoes': { situacoes: ativas } } })
    await estado.abrirCadastro(estado.linhas.find((t) => t.id === linha.id))
    assert.equal(estado.cadEditando.id, 'tr-15-21')
    assert.deepEqual([estado.cadOrigem, estado.cadDestino], [15, 21])
    assert.deepEqual({ ...estado.cadAcoes }, { estornar_contas: false, estornar_estoque: true, lancar_estoque: false })
    assert.equal(estado.cadAtiva, false)
    assert.ok(estado.opcoesSituacao.some((s) => s.id === 21), 'a situação da linha, mesmo inativa')
    assert.deepEqual(estado.opcoesSituacao.map((s) => s.nome), SITUACOES_AZ.map((s) => s.nome), 'em A–Z')
    assert.equal(estado.nomeDoCampo('destino'), 'Em digitação')
    let h = await html()
    assert.match(h, /<h3 class="text-base font-semibold">Editar cadastro<\/h3>/)
    assert.match(h, /data-acao-campo="estornar_estoque" checked>/)
    assert.doesNotMatch(h, /data-campo="ativa" checked/, 'Ativa desmarcada (a linha é Inativa)')
    estado.cadAtiva = true
    estado.cadAcoes.estornar_estoque = false
    await estado.salvarCadastro()
    assert.deepEqual(calls.find((c) => c.method === 'PUT'), {
      url: '/api/pedido-transicoes/tr-15-21',
      method: 'PUT',
      body: { origem_id: 15, destino_id: 21, estornar_contas: false, estornar_estoque: false, lancar_estoque: false, ativa: true },
    })
    assert.equal(estado.cadAberto, false)
    // Novo cadastro depois do Editar: a situação inativa sai das caixinhas e a janela volta ao começo.
    await estado.abrirCadastro()
    assert.ok(!estado.opcoesSituacao.some((s) => s.id === 21))
    assert.equal(estado.cadAtiva, true)
    // Linha que sumiu (outro administrador excluiu): a frase do servidor.
    const { estado: e2 } = await pagina({
      respostas: { 'PUT /api/pedido-transicoes/tr-6-9': erro(404, { code: 'nao_encontrada', message: 'Transição não encontrada.' }) },
    })
    await e2.abrirCadastro(e2.linhas.find((t) => t.id === 'tr-6-9'))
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
  // Lixeira: pergunta antes ("Excluir cadastro", "Excluir a transição X → Y?"); DELETE só no Excluir.
  {
    const { estado, calls, html } = await pagina()
    const linha = estado.linhas.find((t) => t.id === 'tr-83955-6')
    estado.pedirExclusao(linha)
    assert.equal(estado.textoExclusao, 'Excluir a transição Aguardando Cancelamento → Em aberto?')
    assert.ok(!calls.some((c) => c.method === 'DELETE'), 'nada é excluído antes da confirmação')
    let h = await html()
    const jan = h.slice(h.indexOf('data-janela="excluir"'))
    assert.match(jan, /<h3 class="text-base font-semibold">Excluir cadastro<\/h3><p class="text-xs" data-texto="excluir">Excluir a transição Aguardando Cancelamento → Em aberto\?<\/p>/)
    assert.match(jan, /data-acao="cancelar-exclusao">Cancelar<\/button><button type="button" class="btn btn-sm btn-destructive h-7 py-0" data-acao="confirmar-exclusao"> Excluir <\/button>/)
    estado.fecharExclusao()
    assert.equal(estado.excluindo, null)
    assert.ok(!calls.some((c) => c.method === 'DELETE'), 'Cancelar não exclui')
    estado.pedirExclusao(linha)
    await estado.confirmarExclusao()
    assert.deepEqual(calls.filter((c) => c.method === 'DELETE'), [{ url: '/api/pedido-transicoes/tr-83955-6', method: 'DELETE', body: undefined }])
    assert.equal(estado.excluindo, null, 'a janela fecha')
    assert.deepEqual(calls.slice(-1).map((c) => `${c.method} ${c.url}`), ['GET /api/pedido-transicoes'], 'relê a lista')
    // Recusa (só admin / não encontrada): a frase, a janela fica.
    const { estado: e2, html: h2 } = await pagina({
      respostas: { 'DELETE /api/pedido-transicoes/tr-6-9': erro(404, { code: 'nao_encontrada', message: 'Transição não encontrada.' }) },
    })
    e2.pedirExclusao(e2.linhas.find((t) => t.id === 'tr-6-9'))
    await e2.confirmarExclusao()
    assert.equal(e2.excluirErro, 'Transição não encontrada.')
    assert.ok(e2.excluindo)
    h = await h2()
    assert.match(h, /data-aviso="recusa"><i data-icone="AlertCircle" class="h-3\.5 w-3\.5 shrink-0"><\/i> Transição não encontrada\.<\/div>/)
  }
  console.log('cadastro-pedidos-transicoes-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
