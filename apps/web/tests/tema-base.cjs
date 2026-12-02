// Run from apps/web: node tests/tema-base.cjs
// Tema de cada usuário — a base (M-235, pedido do dono de 02/12/2026: "deixe as sugestoes como
// escolha"; "mesmo tamanho e formato de letras em todas as tabelas"; "celula de troca e filtros
// na mesma cor -->cabeçalho e linha na mesma cor"). Confere:
//  - globals.css: o :root é o Azul; os 6 blocos [data-tema="id"] com as cores do pedido
//    (--primary = --ring = --sidebar-active-bg; --tema-cabecalho; letra branca, preta no
//    Amarelo; --tema-texto = --primary, mais escuro no Amarelo) e `bg-primary text-white`
//    preto no Amarelo; as cores em RGB (exemplo do pedido: Roxo = rgb(109,40,217));
//  - o Tailwind de verdade compilando o globals.css: text-primary pela --tema-texto (sem perder
//    text-primary-foreground), bg-primary pelo --primary, e as classes comuns (.abas-padrao,
//    .aba-padrao, .aba-ativa, .tabela-padrao com o mouse e as exceções, .nome-tabela) e a
//    impressão (cabeçalho branco, tudo como no Azul e no Dia);
//  - nenhuma tela usa as classes novas ainda (outros pedidos ligam);
//  - useTema: servidor pelo cookie (inválido, de outro usuário, login e tela pública = Azul e
//    Dia); troca na hora com cookie e PATCH só do campo; falhou, avisa e volta; vale o último
//    clique; GET confirma e corrige (falhou: fica o cookie, sem aviso);
//  - plugin tema.ts: data-tema no <html> (useHead), nada de `dark` no <html>, `theme` do
//    navegador sai; GET depois de hidratar e ao entrar;
//  - nada mais põe `dark` no <html> nem lê `theme`; Configurações não regrava o tema.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')

const web = (f) => path.resolve(__dirname, '..', f)
const ler = (f) => fs.readFileSync(web(f), 'utf8')
const semComentario = (css) => css.replace(/\/\*[\s\S]*?\*\//g, '')

function transpilar(fonte) {
  const out = ts.transpileModule(fonte, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
    reportDiagnostics: true,
  })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
function avaliar(fonte, globais = {}, requerer = require) {
  const exports = {}
  const module = { exports }
  new Function('exports', 'module', 'require', ...Object.keys(globais), transpilar(fonte))(
    exports, module, requerer, ...Object.values(globais),
  )
  return module.exports
}

// hsl "H S% L%" → [r, g, b]
function rgb(hsl) {
  const [h, s, l] = hsl.replace(/%/g, '').split(/\s+/).map(Number)
  const S = s / 100, L = l / 100
  const C = (1 - Math.abs(2 * L - 1)) * S
  const X = C * (1 - Math.abs(((h / 60) % 2) - 1))
  const m = L - C / 2
  const [r, g, b] = h < 60 ? [C, X, 0] : h < 120 ? [X, C, 0] : h < 180 ? [0, C, X] : h < 240 ? [0, X, C] : h < 300 ? [X, 0, C] : [C, 0, X]
  return [r, g, b].map((v) => Math.round((v + m) * 255))
}

// Bloco `seletor { ... }` → { var: valor }
function variaveis(css, seletor) {
  const i = css.indexOf(`${seletor} {`)
  assert.ok(i >= 0, `bloco ${seletor}`)
  const corpo = css.slice(css.indexOf('{', i) + 1, css.indexOf('}', i))
  return Object.fromEntries([...corpo.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map(([, k, v]) => [k, v.trim()]))
}

const PRETO = '221.5 46.4% 11%'
const CORES = {
  amarelo: ['47.9 95.8% 53.1%', '54.9 96.7% 88%'],
  azul: ['221 83.3% 53.1%', '220 13% 91%'],
  'azul-marinho': ['214.2 52% 24.5%', '213.5 81.1% 89.6%'],
  rosa: ['333.3 71.4% 50.6%', '330 85.7% 91.8%'],
  roxo: ['263.4 70% 50.4%', '255 84.2% 92.5%'],
  verde: ['147.1 55.4% 29%', '141.8 36.7% 88.2%'],
}

// ═══════════════════════════════════════════════ globals.css (fonte)
const GLOBAIS = semComentario(ler('assets/css/globals.css'))
{
  const raiz = variaveis(GLOBAIS, ':root')
  // Sem atributo = Azul (o mesmo RGB de antes: 221 83% 53%).
  for (const v of ['--primary', '--ring', '--sidebar-active-bg', '--tema-texto']) assert.equal(raiz[v], CORES.azul[0], `:root ${v}`)
  assert.deepEqual(rgb(CORES.azul[0]), rgb('221 83% 53%'), 'Azul: nada muda na tela')
  assert.equal(raiz['--primary-foreground'], '0 0% 100%')
  assert.equal(raiz['--tema-cabecalho'], CORES.azul[1])
  assert.equal(raiz['--tema-cabecalho-texto'], PRETO)
  assert.deepEqual(rgb(PRETO), [15, 23, 41], 'preto = rgb(15,23,41)')

  let ultimo = GLOBAIS.indexOf(':root {')
  for (const [id, [primaria, cabecalho]] of Object.entries(CORES)) {
    const pos = GLOBAIS.indexOf(`[data-tema="${id}"] {`)
    assert.ok(pos > ultimo, `[data-tema="${id}"] depois do :root, na ordem A–Z`)
    ultimo = pos
    const v = variaveis(GLOBAIS, `[data-tema="${id}"]`)
    assert.equal(v['--primary'], primaria, `${id} --primary`)
    assert.equal(v['--ring'], primaria, `${id} --ring = --primary`)
    assert.equal(v['--sidebar-active-bg'], primaria, `${id} --sidebar-active-bg = --primary`)
    assert.equal(v['--tema-cabecalho'], cabecalho, `${id} --tema-cabecalho`)
    assert.equal(v['--primary-foreground'], id === 'amarelo' ? PRETO : '0 0% 100%', `${id}: letra sobre a cor`)
    assert.equal(v['--tema-texto'], id === 'amarelo' ? '35.5 91.7% 32.9%' : primaria, `${id} --tema-texto`)
  }
  assert.ok(GLOBAIS.indexOf('[data-tema="verde"] {') < GLOBAIS.indexOf('.dark {'), 'os 6 blocos antes do .dark')
  // Exemplos do pedido em RGB.
  assert.deepEqual(rgb(CORES.roxo[0]), [109, 40, 217], 'Roxo: "Pedidos 2" no menu rgb(109,40,217)')
  assert.deepEqual(rgb(CORES.azul[1]), [229, 231, 235], 'Azul: cabeçalho rgb(229,231,235)')
  assert.deepEqual(rgb(CORES.rosa[1]), [252, 216, 234], 'Rosa: cabeçalho rgb(252,216,234)')
  assert.match(GLOBAIS, /\[data-tema="amarelo"\] \.bg-primary\.text-white \{ color: hsl\(var\(--primary-foreground\)\); \}/,
    'Amarelo: `bg-primary text-white` fica com letra preta, sem editar as telas')
}

// ═══════════════════════════════════════════════ Tailwind de verdade (config + globals.css)
async function compilarCss(html) {
  const tailwind = require('tailwindcss')
  const postcss = require(require.resolve('postcss', { paths: [path.dirname(require.resolve('tailwindcss/package.json'))] }))
  const config = avaliar(ler('tailwind.config.ts')).default
  const r = await postcss([tailwind({ ...config, content: [{ raw: html }] })]).process(ler('assets/css/globals.css'), { from: web('assets/css/globals.css') })
  return semComentario(r.css)
}
// Regras (fora de @media) por seletor exato → corpo.
function regras(css) {
  const lista = []
  const re = /([^{}@]+)\{([^{}]*)\}/g
  let m
  while ((m = re.exec(css))) lista.push({ seletor: m[1].trim().replace(/\s+/g, ' '), corpo: m[2] })
  return lista
}
function corpoDe(lista, seletor) {
  const r = lista.filter((x) => x.seletor === seletor)
  assert.ok(r.length, `regra ${seletor}`)
  return r.map((x) => x.corpo).join(';')
}
function decl(corpo, prop) {
  const m = new RegExp(`(?:^|[;{\\s])${prop.replace(/[-]/g, '\\-')}:\\s*([^;]+);`).exec(corpo)
  return m ? m[1].trim() : undefined
}
function blocoMedia(css, media) {
  const i = css.indexOf(`@media ${media} {`)
  assert.ok(i >= 0, `@media ${media}`)
  let nivel = 0
  for (let j = css.indexOf('{', i); j < css.length; j++) {
    if (css[j] === '{') nivel++
    else if (css[j] === '}' && --nivel === 0) return css.slice(css.indexOf('{', i) + 1, j)
  }
  throw new Error('media sem fim')
}

async function tailwindReal() {
  const html = '<div class="text-primary text-primary-foreground text-primary/70 bg-primary text-white border-primary accent-primary bg-primary/10 dark abas-padrao aba-padrao aba-ativa tabela-padrao nome-tabela font-mono"></div>'
  const css = await compilarCss(html)
  const tudo = regras(css)
  // text-primary = letra do tema; o resto da cor continua no --primary.
  assert.equal(decl(corpoDe(tudo, '.text-primary'), 'color'), 'hsl(var(--tema-texto))')
  assert.equal(decl(corpoDe(tudo, '.text-primary\\/70'), 'color'), 'hsl(var(--tema-texto) / 0.7)')
  assert.equal(decl(corpoDe(tudo, '.text-primary-foreground'), 'color'), 'hsl(var(--primary-foreground))', 'text-primary-foreground não muda')
  assert.equal(decl(corpoDe(tudo, '.bg-primary'), 'background-color'), 'hsl(var(--primary))')
  assert.equal(decl(corpoDe(tudo, '.border-primary'), 'border-color'), 'hsl(var(--primary))')
  assert.equal(decl(corpoDe(tudo, '.accent-primary'), 'accent-color'), 'hsl(var(--primary))')
  assert.equal(decl(corpoDe(tudo, '.bg-primary\\/10'), 'background-color'), 'hsl(var(--primary) / 0.1)')
  // Os blocos de cor saem no CSS (mesmo sem tela usando).
  for (const id of Object.keys(CORES)) assert.ok(tudo.some((r) => r.seletor === `[data-tema="${id}"]`), `CSS com [data-tema="${id}"]`)

  // ---- abas
  const abas = corpoDe(tudo, '.abas-padrao')
  assert.equal(decl(abas, 'display'), 'flex')
  assert.equal(decl(abas, 'flex-wrap'), 'wrap')
  assert.equal(decl(abas, 'gap'), '8px')
  assert.equal(decl(abas, 'background-color'), 'transparent', 'sem fundo')
  assert.equal(decl(abas, 'border-bottom-width'), '0', 'sem sublinhado')
  assert.equal(decl(corpoDe(tudo, '.abas-padrao:has(> :nth-child(9))'), 'gap'), '4px', 'mais de 8 abas: 4px')
  assert.equal(decl(corpoDe(tudo, '.abas-padrao:has(> :nth-child(9)) .aba-padrao'), 'padding'), '0 11px', 'mais de 8 abas: recuo 11px')
  const aba = corpoDe(tudo, '.aba-padrao')
  for (const [p, v] of [['height', '34px'], ['border-radius', '8px'], ['padding', '0 12px'], ['font-size', '14px'], ['font-weight', '400'],
    ['border', '1px solid rgb(229, 231, 235)'], ['background-color', '#fff'], ['color', 'rgb(15, 23, 41)'], ['gap', '6px']]) {
    assert.equal(decl(aba, p), v, `.aba-padrao ${p}`)
  }
  assert.equal(decl(corpoDe(tudo, '.aba-padrao > :is(svg, span, small, b, strong)'), 'color'), 'inherit', 'ícone e contador na letra da aba')
  const ativa = corpoDe(tudo, '.aba-ativa, .aba-padrao.aba-ativa')
  assert.equal(decl(ativa, 'background-color'), 'hsl(var(--primary))')
  assert.equal(decl(ativa, 'border-color'), 'hsl(var(--primary))')
  assert.equal(decl(ativa, 'color'), 'hsl(var(--primary-foreground))')

  // ---- tabela
  const tabela = corpoDe(tudo, '.tabela-padrao')
  assert.equal(decl(tabela, 'border-width'), '0', 'zera a borda da table')
  assert.equal(decl(tabela, 'background-color'), '#fff', 'fundo branco na table, não na célula')
  const linhas = corpoDe(tudo, '.tabela-padrao > thead > tr > :is(th, td), .tabela-padrao > :is(tbody, tfoot) > tr > :is(th, td):not(:only-child)')
  for (const lado of ['top', 'right', 'left']) assert.equal(decl(linhas, `border-${lado}-width`), '0', `sem borda ${lado}`)
  assert.equal(decl(linhas, 'border-bottom'), '1px solid rgb(229, 231, 235)', 'só o traço horizontal')
  for (const p of ['width', 'padding', 'box-shadow', 'min-width', 'max-width']) {
    assert.ok(!tudo.some((r) => r.seletor.includes('tabela-padrao') && decl(r.corpo, p) !== undefined), `.tabela-padrao não mexe em ${p}`)
  }
  const cab = corpoDe(tudo, '.tabela-padrao > thead > tr > :is(th, td)')
  for (const [p, v] of [['background-color', 'hsl(var(--tema-cabecalho))'], ['color', 'hsl(var(--tema-cabecalho-texto))'], ['font-size', '11px'],
    ['font-weight', '700'], ['line-height', '14px'], ['text-transform', 'none'], ['letter-spacing', 'normal'], ['word-break', 'normal']]) {
    assert.equal(decl(cab, p), v, `cabeçalho ${p}`)
  }
  const corpo = corpoDe(tudo, '.tabela-padrao > :is(tbody, tfoot) > tr > :is(th, td):not(:only-child)')
  assert.equal(decl(corpo, 'font-size'), '12px')
  assert.match(decl(corpo, 'font-family'), /^ui-sans-serif, system-ui, sans-serif/, 'letra do sistema')
  assert.match(decl(corpoDe(tudo, '.tabela-padrao > :is(tbody, tfoot) > tr > :is(th, td):not(:only-child) .font-mono'), 'font-family'), /^ui-sans-serif/, 'font-mono também')
  // Peso zero: alinhamento, nowrap, peso e cor da célula (e da linha) vencem.
  const linhaCorpo = corpoDe(tudo, ':where(.tabela-padrao > :is(tbody, tfoot) > tr:not(:has(> :only-child)))')
  assert.equal(decl(linhaCorpo, 'color'), 'rgb(15, 23, 41)')
  assert.equal(decl(linhaCorpo, 'font-weight'), '400')
  assert.equal(decl(linhaCorpo, 'text-align'), 'center', 'no centro')
  assert.equal(decl(corpoDe(tudo, ':where(.tabela-padrao > thead > tr > :is(th, td))'), 'text-align'), 'center')
  assert.equal(decl(corpoDe(tudo, ':where(.tabela-padrao > thead > tr:only-child > :first-child), :where(.tabela-padrao > :is(tbody, tfoot) > tr > :first-child:not(:only-child))'), 'text-align'), 'left',
    '1ª coluna à esquerda (cabeçalho de 2+ linhas: centro)')
  for (const r of tudo.filter((x) => /text-align|white-space|font-weight|(^|;)\s*color/.test(x.corpo) && x.seletor.includes('tabela-padrao'))) {
    const pesoZero = r.seletor.split(/,(?![^(]*\))/).every((s) => s.trim().startsWith(':where('))
    if (decl(r.corpo, 'text-align') !== undefined || decl(r.corpo, 'white-space') !== undefined) assert.ok(pesoZero, `alinhamento/nowrap com peso zero: ${r.seletor}`)
  }
  // Mouse: só na tela, linha inteira e rótulo de 2 linhas, menos vermelha/gravada/nova/escolhida.
  const tela = regras(blocoMedia(css, 'screen'))
  const mouse = tela.find((r) => r.seletor.includes('tr:hover'))
  assert.ok(mouse, 'regra do mouse dentro de @media screen')
  assert.equal(decl(mouse.corpo, 'background-color'), 'hsl(var(--tema-cabecalho))')
  assert.match(mouse.seletor, /^\.tabela-padrao > tbody > tr:hover:not\(/)
  assert.match(mouse.seletor, /> :is\(td, th\):not\(:only-child, /, 'td e th; linha de uma célula só fica de fora')
  assert.match(mouse.seletor, /> tbody > tr:not\([^)]*\):has\(\+ tr:hover:not\([^)]*\)\) > \[rowspan="2"\]/, 'rótulo de 2 linhas')
  for (const fora of ['[aria-selected="true"]', '[class*="bg-red-"]', '[class*="bg-rose-"]', '[class*="bg-emerald-"]', '[class*="bg-blue-"]']) {
    assert.ok(mouse.seletor.split(fora).length - 1 >= 5, `mouse não pinta ${fora} (linha e célula)`)
  }
  assert.doesNotMatch(css.replace(blocoMedia(css, 'screen'), ''), /tabela-padrao[^{}]*:hover/, 'mouse só na tela')
  // M-268: cabeçalho de 2+ linhas = um bloco só (traço entre as linhas na cor do cabeçalho; o
  // rótulo de rowspan e a última linha mantêm o cinza com o corpo).
  const entreLinhas = corpoDe(tudo, '.tabela-padrao > thead > tr:not(:last-child) > :is(th, td):not([rowspan])')
  assert.equal(decl(entreLinhas, 'border-bottom-color'), 'hsl(var(--tema-cabecalho))', 'traço entre as linhas do cabeçalho na cor dele')
  assert.ok(css.indexOf('.tabela-padrao > thead > tr:not(:last-child)') > css.indexOf('border-bottom: 1px solid rgb(229, 231, 235)'), 'depois do traço cinza (vence)')
  // M-268: linha de uma célula só em 12px, só na tela, peso zero e sem aumentar quem é menor.
  const umaSoSel = ':where(.tabela-padrao > :is(tbody, tfoot) > tr > :is(th, td):only-child:not(:has(table, form, input, select, textarea)))'
  const umaSo = tela.find((r) => r.seletor === umaSoSel)
  assert.ok(umaSo, 'linha de uma célula só: regra dentro de @media screen')
  assert.equal(decl(umaSo.corpo, 'font-size'), 'min(1em, 12px)')
  for (const p of ['color', 'background-color', 'text-align', 'border', 'font-weight']) assert.equal(decl(umaSo.corpo, p), undefined, `uma célula só: não mexe em ${p}`)
  assert.ok(!css.replace(blocoMedia(css, 'screen'), '').includes(':only-child:not(:has(table, form'), 'no papel não muda')
  const nome = corpoDe(tudo, '.nome-tabela')
  for (const [p, v] of [['background-color', '#fff'], ['color', 'rgb(15, 23, 41)'], ['font-size', '16px'], ['font-weight', '600'], ['text-align', 'left']]) {
    assert.equal(decl(nome, p), v, `.nome-tabela ${p}`)
  }
  // Impressão: cabeçalho branco com letra preta; o tema e o Noite como no Azul e no Dia.
  const papel = regras(blocoMedia(css, 'print'))
  const cabPapel = papel.find((r) => r.seletor === '.tabela-padrao > thead > tr > :is(th, td)')
  assert.equal(decl(cabPapel.corpo, 'background-color'), '#fff')
  assert.equal(decl(cabPapel.corpo, 'color'), 'rgb(15, 23, 41)')
  const varsPapel = papel.find((r) => r.seletor === ':root, [data-tema], [data-tema] .dark, .dark')
  assert.ok(varsPapel, 'impressão volta as variáveis')
  const raiz = variaveis(GLOBAIS, ':root')
  for (const [k, v] of Object.entries(raiz)) if (k !== '--radius') assert.equal(decl(varsPapel.corpo, k), v, `impressão: ${k} como no Azul/Dia`)
  assert.ok(css.lastIndexOf('@media print') > css.lastIndexOf('[data-tema="verde"] .dark'), 'impressão depois de tudo')
}

// ═══════════════════════════════════════════════ nenhuma tela redefine as classes comuns
{
  const arquivos = []
  const andar = (d) => {
    for (const f of fs.readdirSync(web(d), { withFileTypes: true })) {
      const p = path.join(d, f.name)
      if (f.isDirectory()) andar(p)
      else if (f.name.endsWith('.vue')) arquivos.push(p)
    }
  }
  for (const d of ['components', 'pages', 'layouts']) andar(d)
  for (const f of arquivos) {
    // 02/12/2026: a base foi junto com as telas (M-237, M-239…M-242), que ligam as classes.
    // Fica só a garantia de que nenhuma tela as REDEFINE no próprio <style>.
    assert.doesNotMatch([...ler(f).replace(/<!--[\s\S]*?-->/g, '').matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join('\n').replace(/\/\*[\s\S]*?\*\//g, ''), /\.(abas-padrao|aba-padrao|aba-ativa|tabela-padrao|nome-tabela)\b\s*[{,]/, `${f}: as classes comuns só no globals.css`)
  }
  // Nada mais põe `dark` no <html> nem guarda o tema no navegador.
  const codigo = [...arquivos, ...fs.readdirSync(web('composables')).map((f) => `composables/${f}`), ...fs.readdirSync(web('plugins')).map((f) => `plugins/${f}`), 'app.vue']
  for (const f of codigo) {
    const fonte = ler(f)
    assert.doesNotMatch(fonte, /documentElement\.classList|classList\.(toggle|add)\(\s*['"]dark['"]/, `${f}: nada põe dark no <html>`)
    assert.doesNotMatch(fonte, /localStorage\.(getItem|setItem)\(\s*['"]theme['"]/, `${f}: sem o theme do navegador`)
    assert.doesNotMatch(fonte, /['"]color-mode['"]/, `${f}: sem o color-mode da lua`)
  }
  assert.match(ler('nuxt.config.ts'), /htmlAttrs: \{ class: '' \}/, 'o <html> sai sem classe')
}

// ═══════════════════════════════════════════════ useTema
function novoTema({ client = true, user = { id: 'u1', status: 'active' }, rota = '/erp-pedidos', estado = new Map() } = {}) {
  const auth = Vue.reactive({ user })
  const rotaAtual = Vue.shallowRef({ path: rota })
  const chamadas = []
  const respostas = []
  const avisos = []
  const cookies = []
  const api = (url, opts = {}) => {
    chamadas.push({ url, metodo: opts.method || 'GET', body: opts.body })
    const r = respostas.shift()
    if (typeof r === 'function') return r()
    return r instanceof Error ? Promise.reject(r) : Promise.resolve(r)
  }
  const fonte = ler('composables/useTema.ts').replaceAll('import.meta.client', String(client))
  const mod = avaliar(fonte, {
    useAuthStore: () => auth,
    useRouter: () => ({ currentRoute: rotaAtual }),
    useApi: () => ({ api }),
    useToasts: () => ({ error: (titulo, linhas) => avisos.push({ titulo, linhas }) }),
    useState: (k, init) => { if (!estado.has(k)) estado.set(k, Vue.ref(init())); return estado.get(k) },
    document: { set cookie(v) { cookies.push(v) } },
    window: { location: { protocol: 'https:' } },
  }, (n) => (n === 'vue' ? Vue : require(n)))
  return { mod, tema: mod.useTema(), auth, rotaAtual, chamadas, respostas, avisos, cookies, estado }
}
function adiado() {
  let resolver, rejeitar
  const promessa = new Promise((a, b) => { resolver = a; rejeitar = b })
  return { fn: () => promessa, resolver, rejeitar }
}
const esperar = () => new Promise((r) => setTimeout(r, 0))

async function composable() {
  // ---- constantes e cookie
  {
    const { mod } = novoTema()
    assert.deepEqual(mod.TEMA_CORES.map((c) => c.id), ['amarelo', 'azul', 'azul-marinho', 'rosa', 'roxo', 'verde'], 'A–Z, os ids do globals.css')
    assert.deepEqual(mod.TEMA_CORES.map((c) => c.nome), ['Amarelo', 'Azul', 'Azul-marinho', 'Rosa', 'Roxo', 'Verde'])
    assert.deepEqual(mod.TEMA_MENUS.map((m) => m.nome), ['Dia', 'Noite'])
    assert.equal(mod.TEMA_COOKIE, 'davinci_tema')
    assert.deepEqual(mod.lerCookieTema('u1:roxo:noite'), { u: 'u1', cor: 'roxo', menu: 'noite' })
    assert.deepEqual(mod.lerCookieTema('9f1c-aa:azul-marinho:dia'), { u: '9f1c-aa', cor: 'azul-marinho', menu: 'dia' })
    for (const ruim of ['u1:laranja:dia', 'u1:roxo:tarde', 'u1:roxo', 'roxo', '', null, undefined, 3, 'u 1:roxo:dia', 'u1:roxo:dia:x']) {
      assert.equal(mod.lerCookieTema(ruim), null, `cookie inválido: ${String(ruim)}`)
    }
  }
  // ---- servidor (sem piscar): pelo cookie; senão Azul e Dia
  {
    const { tema, auth, rotaAtual, chamadas, cookies } = novoTema({ client: false })
    tema.iniciar('u1:roxo:noite')
    assert.equal(tema.cor.value, 'roxo')
    assert.equal(tema.menu.value, 'noite')
    assert.equal(tema.noite.value, true)
    rotaAtual.value = { path: '/login' }
    assert.deepEqual([tema.cor.value, tema.menu.value], ['azul', 'dia'], 'login: Azul e Dia')
    rotaAtual.value = { path: '/privacidade' }
    assert.deepEqual([tema.cor.value, tema.menu.value], ['azul', 'dia'], 'tela pública: Azul e Dia')
    rotaAtual.value = { path: '/pricing/celular' }
    assert.equal(tema.cor.value, 'roxo')
    auth.user = { id: 'u2', status: 'active' }
    assert.deepEqual([tema.cor.value, tema.menu.value], ['azul', 'dia'], 'cookie de outro usuário: Azul e Dia')
    auth.user = null
    assert.deepEqual([tema.cor.value, tema.menu.value], ['azul', 'dia'], 'sem login: Azul e Dia')
    auth.user = { id: 'u1', status: 'pending' }
    assert.equal(tema.cor.value, 'azul', 'aguardando aprovação: Azul')
    auth.user = { id: 'u1', status: 'active' }
    tema.trocar('cor', 'verde')
    await tema.confirmar()
    assert.equal(tema.cor.value, 'roxo', 'o servidor nunca troca nem pergunta')
    assert.deepEqual(chamadas, [])
    assert.deepEqual(cookies, [])
  }
  {
    const { tema } = novoTema({ client: false })
    tema.iniciar('lixo')
    assert.deepEqual([tema.cor.value, tema.menu.value], ['azul', 'dia'], 'cookie inválido: Azul e Dia')
    const sem = novoTema({ client: false })
    sem.tema.iniciar(undefined)
    assert.deepEqual([sem.tema.cor.value, sem.tema.menu.value], ['azul', 'dia'], 'sem cookie: Azul e Dia')
  }
  // ---- troca: na hora, cookie, PATCH só do campo
  {
    const t = novoTema()
    t.tema.iniciar('u1:azul:dia')
    t.respostas.push({})
    t.tema.trocar('cor', 'roxo')
    assert.equal(t.tema.cor.value, 'roxo', 'muda na hora')
    assert.deepEqual(t.chamadas, [{ url: '/api/settings', metodo: 'PATCH', body: { tema_cor: 'roxo' } }], 'PATCH só do campo')
    assert.equal(t.cookies.length, 1)
    assert.match(t.cookies[0], /^davinci_tema=u1:roxo:dia; Path=\/; Max-Age=31536000; SameSite=Lax; Secure$/, 'cookie de 1 ano com usuário, cor e menu')
    await esperar()
    t.respostas.push({})
    t.tema.trocar('menu', 'noite')
    assert.equal(t.tema.noite.value, true)
    assert.deepEqual(t.chamadas[1], { url: '/api/settings', metodo: 'PATCH', body: { tema_menu: 'noite' } })
    assert.match(t.cookies[1], /^davinci_tema=u1:roxo:noite;/)
    await esperar()
    t.tema.trocar('cor', 'roxo')
    t.tema.trocar('menu', 'noite')
    t.tema.trocar('cor', 'laranja')
    t.tema.trocar('menu', 'tarde')
    assert.equal(t.chamadas.length, 2, 'clicar na marcada (ou valor fora da lista) não grava')
    assert.deepEqual(t.avisos, [])
    t.auth.user = null
    t.tema.trocar('cor', 'verde')
    assert.equal(t.chamadas.length, 2, 'sem login não grava')
  }
  // ---- falhou: avisa e volta
  {
    const t = novoTema()
    t.tema.iniciar('u1:rosa:dia')
    t.respostas.push(new Error('500'))
    t.tema.trocar('cor', 'verde')
    assert.equal(t.tema.cor.value, 'verde')
    await esperar()
    assert.equal(t.tema.cor.value, 'rosa', 'a marcação volta')
    assert.match(t.cookies.at(-1), /^davinci_tema=u1:rosa:dia;/, 'o cookie volta')
    assert.equal(t.avisos.length, 1, 'avisa')
    assert.equal(t.avisos[0].titulo, 'Tema não gravado')
    assert.match(t.avisos[0].linhas[0], /a cor .*voltou para Rosa/)
    t.respostas.push(new Error('rede'))
    t.tema.trocar('menu', 'noite')
    await esperar()
    assert.equal(t.tema.menu.value, 'dia')
    assert.match(t.avisos[1].linhas[0], /o tema do menu .*voltou para Dia/)
  }
  // ---- vale o último clique
  {
    const t = novoTema()
    t.tema.iniciar('u1:azul:dia')
    const primeiro = adiado()
    t.respostas.push(primeiro.fn, {})
    t.tema.trocar('cor', 'roxo')
    t.tema.trocar('cor', 'verde')
    t.tema.trocar('cor', 'rosa')
    assert.equal(t.tema.cor.value, 'rosa')
    assert.equal(t.chamadas.length, 1, 'um PATCH por vez')
    primeiro.rejeitar(new Error('500'))
    await esperar()
    await esperar()
    assert.deepEqual(t.chamadas.map((c) => c.body), [{ tema_cor: 'roxo' }, { tema_cor: 'rosa' }], 'o último clique sai depois do que ia')
    assert.equal(t.tema.cor.value, 'rosa', 'a falha do clique velho não desfaz o novo')
    assert.deepEqual(t.avisos, [])
    // O último falhou: volta para o que a conta tem (rosa gravou acima).
    t.respostas.push(new Error('500'))
    t.tema.trocar('cor', 'amarelo')
    await esperar()
    assert.equal(t.tema.cor.value, 'rosa')
    assert.equal(t.avisos.length, 1)
  }
  // ---- GET depois de hidratar / ao entrar: confirma e corrige; falhou: fica o cookie, sem aviso
  {
    const t = novoTema()
    t.tema.iniciar('u1:roxo:noite')
    t.respostas.push({ daily_sync_enabled: false, tema_cor: 'verde', tema_menu: 'dia' })
    await t.tema.confirmar()
    assert.deepEqual(t.chamadas, [{ url: '/api/settings', metodo: 'GET', body: undefined }])
    assert.deepEqual([t.tema.cor.value, t.tema.menu.value], ['verde', 'dia'], 'corrige pela conta')
    assert.match(t.cookies.at(-1), /^davinci_tema=u1:verde:dia;/, 'e o cookie')
    t.respostas.push(new Error('fora do ar'))
    await t.tema.confirmar()
    assert.deepEqual([t.tema.cor.value, t.tema.menu.value], ['verde', 'dia'], 'falhou: fica')
    t.respostas.push({ daily_sync_enabled: false })
    await t.tema.confirmar()
    assert.equal(t.tema.cor.value, 'verde', 'resposta sem o tema: fica')
    assert.deepEqual(t.avisos, [], 'sem erro na tela')
    // Cookie de outro usuário: o GET acerta para quem entrou.
    t.auth.user = { id: 'u2', status: 'active' }
    assert.equal(t.tema.cor.value, 'azul')
    t.respostas.push({ tema_cor: 'amarelo', tema_menu: 'noite' })
    await t.tema.confirmar()
    assert.deepEqual([t.tema.cor.value, t.tema.menu.value], ['amarelo', 'noite'])
    assert.match(t.cookies.at(-1), /^davinci_tema=u2:amarelo:noite;/)
  }
  {
    // Clique durante o GET: o campo clicado não volta para o valor velho da conta.
    const t = novoTema()
    t.tema.iniciar('u1:azul:dia')
    const get = adiado()
    t.respostas.push(get.fn, {})
    const confirmando = t.tema.confirmar()
    t.tema.trocar('cor', 'roxo')
    get.resolver({ tema_cor: 'azul', tema_menu: 'noite' })
    await confirmando
    await esperar()
    assert.deepEqual([t.tema.cor.value, t.tema.menu.value], ['roxo', 'noite'])
  }
  {
    // Sem login (tela de login) não pergunta.
    const t = novoTema({ user: null, rota: '/login' })
    await t.tema.confirmar()
    assert.deepEqual(t.chamadas, [])
  }
}

// ═══════════════════════════════════════════════ plugin tema.ts
async function plugin() {
  const fonte = ler('plugins/tema.ts')
  function rodar(client) {
    const registro = { head: [], cookies: [], ganchos: {}, removidos: [], confirmar: 0, iniciar: [] }
    const cor = Vue.ref('roxo')
    const auth = Vue.reactive({ user: null })
    const tema = { cor, iniciar: (v) => registro.iniciar.push(v), confirmar: async () => { registro.confirmar++ } }
    const fn = avaliar(fonte.replaceAll('import.meta.server', String(!client)).replaceAll('import.meta.client', String(client)), {
      defineNuxtPlugin: (f) => f,
      useTema: () => tema,
      useCookie: (nome, opcoes) => { registro.cookies.push({ nome, opcoes }); return { value: 'u1:roxo:noite' } },
      useHead: (h) => registro.head.push(h),
      useAuthStore: () => auth,
      TEMA_COOKIE: 'davinci_tema',
      localStorage: { removeItem: (k) => registro.removidos.push(k) },
    }, (n) => (n === 'vue' ? Vue : require(n))).default
    const gancho = (nome, f) => { registro.ganchos[nome] = f }
    fn({ hook: gancho, hooks: { hook: gancho, hookOnce: gancho } })
    return { registro, cor, auth }
  }
  // Servidor: lê o cookie e põe data-tema no <html> (computed, calculado ao desenhar).
  {
    const { registro, cor } = rodar(false)
    assert.deepEqual(registro.cookies.map((c) => [c.nome, c.opcoes.readonly, c.opcoes.decode('x:y')]), [['davinci_tema', true, 'x:y']])
    assert.deepEqual(registro.iniciar, ['u1:roxo:noite'])
    assert.equal(registro.head.length, 1)
    const attrs = registro.head[0].htmlAttrs
    assert.deepEqual(Object.keys(attrs), ['data-tema'], 'só o data-tema: o <html> nunca recebe dark')
    assert.equal(attrs['data-tema'], cor, 'reativo (muda na hora ao trocar)')
    assert.deepEqual(registro.removidos, [])
    assert.deepEqual(Object.keys(registro.ganchos), [])
  }
  // Navegador: tira o `theme` velho; GET depois de HIDRATAR (app:suspense:resolve, não o
  // app:mounted, que vem com o layout assíncrono ainda hidratando) e ao entrar.
  assert.doesNotMatch(fonte.replace(/^\s*\/\/.*$/gm, ''), /app:mounted/, 'o GET não sai no app:mounted (antes de hidratar)')
  assert.match(fonte, /nuxtApp\.hooks\.hookOnce\('app:suspense:resolve', /)
  {
    const { registro, auth } = rodar(true)
    assert.deepEqual(Object.keys(registro.ganchos), ['app:suspense:resolve'])
    assert.deepEqual(registro.cookies, [], 'no navegador vale o que veio do servidor')
    assert.deepEqual(registro.removidos, ['theme'], 'o theme do navegador sai (não vira Noite)')
    auth.user = { id: 'u1', status: 'active' }
    await esperar()
    assert.equal(registro.confirmar, 0, 'antes de hidratar não pergunta (nem ao entrar)')
    registro.ganchos['app:suspense:resolve']()
    assert.equal(registro.confirmar, 1, 'depois de hidratar')
    auth.user = null
    await esperar()
    auth.user = { id: 'u2', status: 'pending' }
    await esperar()
    assert.equal(registro.confirmar, 1, 'aguardando aprovação: não pergunta')
    auth.user = { id: 'u2', status: 'active' }
    await esperar()
    assert.equal(registro.confirmar, 2, 'ao entrar')
  }
}

// ═══════════════════════════════════════════════ Configurações não regrava o tema
{
  const pagina = ler('pages/configuracoes.vue')
  const f = /function doFormulario\(data: SettingsOut\): SettingsOut \{\n {2}return \{([\s\S]*?)\n {2}\}\n\}/.exec(pagina)
  assert.ok(f, 'doFormulario')
  assert.deepEqual([...f[1].matchAll(/\n {4}(\w+):/g)].map((m) => m[1]),
    ['daily_sync_enabled', 'daily_sync_time', 'sync_interval_minutes', 'low_stock_threshold', 'notify_email', 'notify_daily_sync'])
  assert.equal(pagina.match(/Object\.assign\(form, doFormulario\(data\)\)/g).length, 2, 'ao abrir e depois de salvar')
  assert.doesNotMatch(pagina, /Object\.assign\(form, data/, 'o tema da resposta não entra no formulário (nem no Salvar)')
}

;(async () => {
  await tailwindReal()
  await composable()
  await plugin()
  console.log('PASS: tema (base, M-235) — 6 cores [data-tema] (Azul = :root, Amarelo com letra preta e texto escuro), text-primary pela --tema-texto, abas/tabela/nome-tabela comuns sem tela, mouse com exceções, impressão no Azul; useTema (cookie no servidor, Azul e Dia no login/público/cookie ruim, troca com PATCH de um campo, falha volta e avisa, último clique vale, GET corrige); plugin (data-tema no html, sem dark, theme sai, GET depois de hidratar e ao entrar); Configurações não regrava o tema')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
