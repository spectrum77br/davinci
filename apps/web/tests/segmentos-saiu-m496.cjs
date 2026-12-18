// Run from apps/web: node tests/segmentos-saiu-m496.cjs
// M-496 (05/12/2026): a aba Segmentos saiu de Cadastros. A tabela segments fica (é o cadastro de
// Categoria de venda) e as rotas /api/segments e a permissão `segmentos` não mudam. Trava:
//  - a página e a linha da aba apagadas; a primeira fileira de Cadastros com as 10 abas (9 desde a M-1068), sem Segmentos;
//  - o endereço antigo (com ou sem barra no fim, maiúsculas, query, hash) leva a
//    /cadastros/categoria-venda pelo middleware global; os outros endereços passam;
//  - a página de destino com o middleware `permission` (sem permissão, o 403 de sempre);
//  - nenhum link nem texto de tela manda ir à aba Segmentos, e as mensagens do servidor também não;
//  - a linha "Segmentos" das permissões (tela Usuários) fica.
// Só dados FALSOS; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { parse } = require('vue/compiler-sfc')

const WEB = path.join(__dirname, '..')
const ler = (rel) => fs.readFileSync(path.join(WEB, rel), 'utf8')
const transpile = (src) =>
  ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText

// ═══════════════════════════════════════════════ a página, a linha e a aba
assert.ok(!fs.existsSync(path.join(WEB, 'pages/admin/segments.vue')), 'a página saiu (sem arquivo no lugar)')
assert.ok(!fs.existsSync(path.join(WEB, 'components/SegmentRow.vue')), 'a linha da aba saiu')
{
  const nav = {}
  new Function('exports', 'require', transpile(ler('lib/navGroups.ts')))(nav, require)
  // M-1068 (17/12/2026): a Banco virou Cadastros › Financeiro › Conta financeira (sobram 9).
  assert.deepEqual(nav.TABS_CADASTROS.map((t) => t.label), [
    'Cadastros', 'Contabilidade', 'Contas', 'Empresas', 'Imobilizado',
    'Integrações', 'Legendas', 'Threema', 'Usuários', // 08/12/2026: Usuários, só de administrador
  ], 'Cadastros: as 9 abas, sem Segmentos (M-755: E-mails foi para o Atendimento; M-1068: a Banco foi para o Financeiro)')
}

// ═══════════════════════════════════════════════ o endereço antigo
{
  const exp = {}
  const globais = {
    defineNuxtRouteMiddleware: (fn) => fn,
    navigateTo: (para, opcoes) => ({ para, ...opcoes }),
  }
  new Function('exports', 'require', ...Object.keys(globais), transpile(ler('middleware/admin-segments.global.ts')))(
    exp, require, ...Object.values(globais))
  const ir = (p, query = {}, hash = '') => exp.default({ path: p, fullPath: p, query, hash })
  const destino = { para: '/cadastros/categoria-venda', replace: true }
  for (const p of ['/admin/segments', '/admin/segments/', '/Admin/Segments', '/admin/segments//']) {
    assert.deepEqual(ir(p), destino, `${p} → Categoria de venda`)
  }
  assert.deepEqual(ir('/admin/segments', { aba: 'x' }, '#mala'), destino, 'com query e hash: o mesmo destino')
  for (const p of ['/cadastros/categoria-venda', '/admin', '/admin/segmentsx', '/admin/segments/1', '/api/segments', '/']) {
    assert.equal(ir(p), undefined, `${p}: passa`)
  }
  // O destino: a sub-aba Categoria de venda, com a permissão de sempre (sem ela, /403).
  const s = parse(ler('pages/cadastro-produtos.vue')).descriptor.scriptSetup.content
  assert.match(s, /path: '\/cadastros\/:aba\([^)]*\bcategoria-venda\b[^)]*\)'/)
  assert.match(s, /middleware: \['permission'\],\s*permission: \{ resource: 'cadastro_produtos', action: 'view' \}/)
}

// ═══════════════════════════════════════════════ nenhum link nem texto manda ir à aba
{
  const arquivos = ['app.vue']
  const andar = (d) => {
    for (const f of fs.readdirSync(path.join(WEB, d), { withFileTypes: true })) {
      const p = path.join(d, f.name)
      if (f.isDirectory()) andar(p)
      else if (/\.(vue|ts)$/.test(f.name)) arquivos.push(p)
    }
  }
  for (const d of ['components', 'pages', 'layouts', 'lib', 'composables', 'middleware', 'plugins']) {
    if (fs.existsSync(path.join(WEB, d))) andar(d)
  }
  const semComentario = (s) => s.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:'"`\\])\/\/.*$/gm, '$1')
  const achados = []
  for (const f of arquivos) {
    const s = semComentario(ler(f))
    for (const m of s.matchAll(/.*(Segmentos|\/admin\/segments).*/g)) achados.push(`${f}: ${m[0].trim()}`)
  }
  assert.deepEqual(achados, [
    "composables/useCan.ts: segmentos: 'Segmentos',", // a linha das permissões (tela Usuários) fica
    "middleware/admin-segments.global.ts: if (to.path.toLowerCase().replace(/\\/+$/, '') !== '/admin/segments') return",
  ])
  assert.match(ler('composables/useCan.ts'), /\| 'segmentos'/, 'a permissão continua')

  // As frases novas.
  const prod = parse(ler('pages/produtos.vue')).descriptor.template.content
  assert.match(prod, /Nenhum segmento\. Cadastre em Cadastros › Cadastros › Venda categoria\./)
  assert.match(prod, /Nenhum segmento cadastrado\. Vá em Cadastros › Cadastros › Venda categoria\./)
  // Margem (M-499): o selo "especial" acende só pela Condição de venda do PRODUTO; a do segmento saiu.
  const margem = parse(ler('components/MargemPainel.vue')).descriptor.template.content
  const selo = margem.slice(margem.lastIndexOf('<span', margem.indexOf('>especial</span>')), margem.indexOf('>especial</span>'))
  assert.match(selo, /v-if="r\.data_especial"/)
  assert.match(selo, /Condição de venda ativa: o produto tem condição cadastrada para a DATA DO PEDIDO/)
  assert.doesNotMatch(selo, /segmento|Segmentos/)
}

// ═══════════════════════════════════════════════ mensagens do servidor
{
  const api = (rel) => ler(`../api/app/${rel}`)
  const textos = {
    'routers/segments.py': [/f"“\{seg\.name\}” é um centro de custo \(Cadastros › Centro de custo\) e não sai\."/],
    'services/centros_custo.py': [
      /f"“\{r\}” é o nome de um segmento antigo, que não é centro de custo\. "\s*"Escolha outro nome\.",/,
      /f"Já existe uma raiz chamada “\{r\.name\}”\. Troque o nome do centro de custo antes de "\s*"marcar a (?:Tabela de Preços|(?:tela|caixinha) Vendas)\.",/,
    ],
    'services/categorias_venda.py': [
      /f"“\{seg\.name\}” \(\{raiz\.name\}\) tem subsegmentos; tire-os antes\.",/,
      /f"Só dá para excluir a última categoria de venda de \{raiz\.name\} "\s*f"\(“\{depois\[-1\]\.name\}”\)\. Para excluir/,
    ],
  }
  for (const [rel, frases] of Object.entries(textos)) {
    const s = api(rel)
    for (const re of frases) assert.match(s, re, `${rel}: ${re}`)
    // Fora os comentários, nenhuma frase cita a aba.
    const codigo = s.replace(/"""[\s\S]*?"""/g, '').replace(/#.*$/gm, '')
    assert.doesNotMatch(codigo, /Segmentos/, `${rel}: sem citar a aba Segmentos`)
  }
}

console.log('segmentos-saiu-m496: ok')
