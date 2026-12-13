// Run from apps/web: node tests/vendas-nome-m527.cjs
// M-527 (06/12/2026, pedido do dono): o nome "Tabela de Preços" virou "Vendas" em
// tudo o que aparece na tela — menu (no mesmo lugar, entre Marketing e Conciliação),
// título, 1ª sub-aba (Vendas | Contas | Conferência; M-529: a Produtos saiu), Ajuda, permissões,
// arquivo do Excel da grade e as outras telas que citavam o nome. NÃO mudam: o
// endereço /pricing, a API /api/pricing e as chaves de permissão tabela_precos*.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const web = (rel) => path.resolve(__dirname, '..', rel)
const ler = (rel) => fs.readFileSync(web(rel), 'utf8')
// Também as formas curtas que a tela usava: "Tabela Preços" e "Tab. Preço".
const NOME_ANTIGO = /tab(?:ela|\.)?\s*(?:de\s+)?pre[çc]os?\b/i

// Os textos de um código TS/JS (strings e templates), sem os comentários.
function textosDoCodigo(codigo, arquivo) {
  const fonte = ts.createSourceFile(arquivo, codigo, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
  const out = []
  const visitar = (n) => {
    if (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n) || ts.isTemplateHead(n)
      || ts.isTemplateMiddle(n) || ts.isTemplateTail(n) || ts.isJsxText?.(n)) out.push(n.text)
    ts.forEachChild(n, visitar)
  }
  visitar(fonte)
  return out
}

// ------------------------------------------------------------------ menu
{
  const menu = ler('components/AppSidebar.vue')
  // M-797 (11/12/2026): o item aponta para /pricing, que abre no Gerente (a 1ª aba).
  const item = menu.match(/\{ to: '\/pricing', label: '([^']+)', icon: DollarSign, resource: 'tabela_precos', match: \['\/pricing', '\/faturamento'\] \}/)
  assert.ok(item, 'o item com a rota /pricing e a permissão tabela_precos')
  assert.equal(item[1], 'Vendas')
  const iMarketing = menu.indexOf("{ to: '/marketing', label: 'Marketing'")
  const iVendas = menu.indexOf("{ to: '/pricing', label: 'Vendas'")
  const iConciliacao = menu.indexOf("{ to: '/conciliacao', label: 'Conciliação'")
  assert.ok(iMarketing > 0 && iMarketing < iVendas && iVendas < iConciliacao, 'no mesmo lugar: entre Marketing e Conciliação')
}

// ------------------------------------------------------------------ a tela
{
  const filename = web('pages/pricing/[tab].vue')
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [])
  const setup = descriptor.scriptSetup.content
  assert.match(descriptor.template.content, /^\s*<div class="space-y-4">[\s\S]*?<PageHeader title="Vendas" \/>/, 'título: Vendas')
  const tabs = setup.slice(setup.indexOf('const TABS:'), setup.indexOf('\n]', setup.indexOf('const TABS:')))
  assert.deepEqual([...tabs.matchAll(/\{ key: '([^']+)', label: '([^']+)' \}/g)].map((m) => [m[1], m[2]]),
    [['tabela', 'Vendas'], ['contas', 'Contas'], ['conferencia', 'Conferência']],
    'sub-abas Vendas | Contas | Conferência (mesma ordem; a chave tabela fica; M-529: a Produtos saiu)')
  assert.match(setup, /\n {2}titulo: 'Vendas',\n {2}conteudo: \[/, 'a Ajuda da 1ª sub-aba se chama Vendas')
  assert.match(setup, /a\.download = `vendas-\$\{department\.value\}-\$\{isoToday\(\)\}\.csv`/, 'Excel da grade: vendas-<departamento>-<data>')
  assert.doesNotMatch(setup, /tabela-precos-\$\{/)
  // O que não muda: a rota, a API e as chaves de permissão.
  assert.match(setup, /router\.push\(\{ path: `\/pricing\/\$\{t\}`/)
  assert.match(setup, /api(?:<[^>]+>)?\(`\/api\/pricing\//)
  assert.match(setup, /useCan\('tabela_precos', 'view'\)/)
}

// ------------------------------------------------------------------ permissões (Usuários)
{
  const fonte = ler('composables/useCan.ts')
  const corpo = fonte.slice(fonte.indexOf('export const RESOURCE_LABELS'))
  const rotulo = (chave) => (corpo.match(new RegExp(`\\n  ${chave}: '([^']+)',`)) || [])[1]
  assert.equal(rotulo('tabela_precos'), 'Vendas')
  assert.equal(rotulo('tabela_precos_contas'), 'Vendas — Contas')
  assert.equal(rotulo('tabela_precos_todas_contas'), 'Vendas — Ver todas as contas')
  // M-529: a sub-aba Produtos saiu; o rótulo diz para que a permissão ainda vale.
  assert.equal(rotulo('tabela_precos_produtos'), 'Vendas — Produtos (a sub-aba saiu em 06/12/2026: vale para o cadastro, as fotos e o MEGA do Estoque › Produtos)')
  // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — a caixinha saiu do cadastro de grupos e o rótulo diz.
  assert.equal(rotulo('tabela_precos_tarefas'), 'Vendas — Tarefas (saiu em 13/12/2026: o Gerente é só do administrador; não abre mais nada)')
  assert.match(rotulo('tabela_precos_concorrencia'), /^Vendas — Concorrência/)
  assert.equal(rotulo('faturamento'), 'Faturamento (desde 13/11/2026 é o botão Faturamento da tela Vendas)')
  // As chaves continuam as mesmas: quem tinha acesso segue entrando.
  for (const chave of ['tabela_precos', 'tabela_precos_contas', 'tabela_precos_produtos', 'tabela_precos_tarefas', 'tabela_precos_concorrencia', 'tabela_precos_todas_contas']) {
    assert.match(fonte, new RegExp(`\\| '${chave}'\\n`), `a chave ${chave} continua`)
  }
}

// ------------------------------------------------------------------ outras telas
{
  const dt = ler('pages/store-info.vue')
  assert.match(dt, /<dt>Vendas<\/dt><dd :class="row\.has_pricing/, 'Lojas: "Vendas: Sim/Não"')
  assert.match(dt, /\{ chave: 'has_pricing', rotulo: 'Vendas', th: 'w-20 text-center' \}/, 'Lojas: a coluna (era "Tab. Preço")')
  // A lista de telas que a Equipe da conta cerca (dica da coluna e os dois avisos): Vendas, não "Preços".
  assert.equal((dt.match(/em Pedidos, Produtos, Vendas, Logística e Faturamento/g) || []).length, 3, 'Lojas › Equipe: as telas com Vendas')
  assert.doesNotMatch(dt, /Produtos, Preços, Logística/)
  const cc = ler('pages/cadastro-centro-custo.vue')
  // M-674: a Compras entrou entre a Vendas e a Tabela de contas.
  assert.match(cc, /<th class="px-2 py-2">Vendas<\/th>\s*<th class="px-2 py-2">Compras<\/th>\s*<th class="px-2 py-2">Tabela de contas<\/th>/, 'Centro de custo: a caixinha Vendas, no mesmo lugar')
}

// ------------------------------------------------------------------ nenhuma tela mostra o nome antigo
// Procura em todo o texto que vai para a tela (template sem os comentários e as
// strings do código), em pages, components, lib, composables, utils e layouts.
{
  const pastas = ['pages', 'components', 'lib', 'composables', 'utils', 'layouts', 'middleware', 'plugins', 'stores']
  const arquivos = []
  const andar = (dir) => {
    if (!fs.existsSync(dir)) return
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      const p = path.join(dir, e.name)
      if (e.isDirectory()) andar(p)
      else if (/\.(vue|ts|js)$/.test(e.name)) arquivos.push(p)
    }
  }
  for (const d of pastas) andar(web(d))
  assert.ok(arquivos.length > 100, 'procurou nas telas')
  const achados = []
  for (const arq of arquivos) {
    const fonte = fs.readFileSync(arq, 'utf8')
    if (!NOME_ANTIGO.test(fonte)) continue
    const rel = path.relative(web('.'), arq)
    const pedacos = []
    if (arq.endsWith('.vue')) {
      const { descriptor } = parse(fonte, { filename: arq })
      if (descriptor.template) pedacos.push(descriptor.template.content.replace(/<!--[\s\S]*?-->/g, ''))
      for (const s of [descriptor.script, descriptor.scriptSetup]) if (s) pedacos.push(...textosDoCodigo(s.content, arq))
    } else {
      pedacos.push(...textosDoCodigo(fonte, arq))
    }
    for (const t of pedacos) {
      const m = t.match(new RegExp(`.{0,40}${NOME_ANTIGO.source}.{0,40}`, 'i'))
      if (m) achados.push(`${rel}: ${m[0].trim()}`)
    }
  }
  assert.deepEqual(achados, [], 'nenhum texto de tela com "Tabela de Preços"')
}

console.log('PASS: M-527 — "Tabela de Preços" virou "Vendas" (menu entre Marketing e Conciliação, título, sub-aba, Ajuda, permissões, Excel vendas-…, Lojas e Centro de custo); rota, API e chaves tabela_precos* iguais; nenhuma tela mostra o nome antigo')
