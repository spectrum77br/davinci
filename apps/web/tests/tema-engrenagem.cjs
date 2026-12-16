// Run from apps/web: node tests/tema-engrenagem.cjs
// Engrenagem "Tema" na barra de cima e Noite só no menu e na barra (M-236, pedido do dono de
// 02/12/2026: "deixe as sugestoes como escolha ao lado do sino como o botao de engragem e
// deixe a opçao de alterar o tema"; "4. tema menu (ja tem a opçao dia e noite)"). Confere:
//  - barra: sem lua/sol; a engrenagem logo à esquerda do sino, do mesmo tamanho; 99+ e a
//    inicial do usuário na cor do tema; sem transparência no Noite;
//  - o menu (template de verdade, Vue SSR): CORES/Escolha uma./6 cores A–Z com a amostra
//    (`data-tema` na própria amostra)/traço/TEMA DO MENU/Dia e Noite; sempre uma marcada;
//    marcar outra troca (useTema), clicar na marcada não desmarca; abre e fecha no clique,
//    fecha com Esc, clique fora e clique no quadro do ERP (iframe); escolher não fecha;
//    6px abaixo do botão, pela esquerda, sem sair da tela; vai para o <body> (fica claro);
//  - layout: no Noite, `dark` só na raiz do menu lateral e da barra (SSR), nada no resto;
//  - item ligado do menu na cor do tema (letra --primary-foreground);
//  - globals.css: dentro de `.dark` cada tema repete --primary, --primary-foreground, --ring e
//    --sidebar-active-bg; --tema-texto claro;
//  - nenhum .vue com `:global(.dark)` fora de comentário, e as regras soltas compilam presas
//    ao seletor (`.dark .x[data-v]`), não a um `.dark` solto.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate, compileStyle } = require('vue/compiler-sfc')

const web = (f) => path.resolve(__dirname, '..', f)
const ler = (f) => fs.readFileSync(web(f), 'utf8')
const semComentario = (css) => css.replace(/\/\*[\s\S]*?\*\//g, '')

function avaliar(fonte, globais = {}, requerer = require) {
  const out = ts.transpileModule(fonte, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
    reportDiagnostics: true,
  })
  assert.deepEqual(out.diagnostics, [])
  const exports = {}
  new Function('exports', 'require', ...Object.keys(globais), out.outputText)(exports, requerer, ...Object.values(globais))
  return exports
}
function sfc(arquivo, client) {
  const filename = web(arquivo)
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [])
  const script = compileScript(descriptor, { id: arquivo })
  const template = compileTemplate({
    source: descriptor.template.content, filename, id: arquivo,
    compilerOptions: { bindingMetadata: script.bindings },
  })
  assert.deepEqual(template.errors, [])
  return {
    descriptor,
    script: script.content.replaceAll('import.meta.client', String(client)),
    render: avaliar(template.code).render,
  }
}
const icone = (nome) => ({ name: nome, render: () => Vue.h('svg', { 'data-icone': nome }) })
const lucide = new Proxy({}, { get: (_, nome) => icone(String(nome)) })
const TEMA = avaliar(ler('composables/useTema.ts').replaceAll('import.meta.client', 'true'))

// ═══════════════════════════════════════════════ barra de cima
{
  const { descriptor } = parse(ler('components/AppTopbar.vue'))
  const setup = descriptor.scriptSetup.content
  const tpl = descriptor.template.content
  assert.doesNotMatch(setup, /\b(Sun|Moon)\b/, 'o sol/lua saiu')
  assert.doesNotMatch(setup + tpl, /toggleTheme|colorMode|color-mode|localStorage|documentElement/, 'sem o tema do navegador e sem dark no <html>')
  const ajuda = tpl.indexOf('v-if="ajuda"')
  const engrenagem = tpl.indexOf('<AppTemaEngrenagem />')
  const sino = tpl.indexOf('to="/alertas"')
  assert.ok(ajuda > 0 && engrenagem > ajuda && sino > engrenagem, 'ajuda, engrenagem e sino, nessa ordem')
  assert.equal(tpl.slice(engrenagem, sino).match(/<(button|NuxtLink|a)\b/g)?.length, 1, 'a engrenagem fica logo à esquerda do sino')
  assert.equal(tpl.match(/AppTemaEngrenagem/g).length, 1, 'não há outro lugar de escolher o tema')
  // A barra define a própria letra (no Noite, clara) e fica sem transparência.
  assert.match(tpl, /<header class="app-topbar [^"]*\btext-foreground\b/)
  const estilo = compileStyle({ source: descriptor.styles[0].content, filename: 'AppTopbar.vue', id: 'data-v-barra', scoped: true }).code
  assert.match(estilo, /\.app-topbar\.dark\[data-v-barra\] \{[^}]*background-color: hsl\(var\(--background\)\);[^}]*backdrop-filter: none;/, 'Noite: barra opaca')
  // 99+ e inicial na cor do tema.
  assert.match(tpl, /class="absolute [^"]*\bbg-primary text-primary-foreground\b[^"]*"\n\s*>\{\{ unread > 99 \? '99\+' : unread \}\}/, '99+ no --primary com letra --primary-foreground')
  // Fundo nos 10% de antes (não 12%): em Azul e Dia a inicial não muda (M-235 item 6).
  // M-951 (15/12/2026): a inicial mora no botão da conta (AppConta).
  assert.match(tpl, /<AppConta \/>/)
  assert.match(ler('components/AppConta.vue'), /<span class="size-8 shrink-0 rounded-full bg-primary\/10 text-primary /, 'inicial: fundo --primary a 10%, letra --tema-texto')
}

// ═══════════════════════════════════════════════ menu lateral
{
  const tpl = parse(ler('components/AppSidebar.vue')).descriptor.template.content
  assert.match(tpl, /\? 'bg-\[hsl\(var\(--sidebar-active-bg\)\)\] text-primary-foreground'/, 'item ligado: fundo do tema, letra e ícone --primary-foreground')
  assert.doesNotMatch(tpl, /\bdark\b/, 'o menu não decide o Noite sozinho: o layout põe na raiz')
}

// ═══════════════════════════════════════════════ globals.css: dentro do .dark, a cor do tema
{
  const css = semComentario(ler('assets/css/globals.css'))
  const bloco = (sel) => {
    const i = css.indexOf(`${sel} {`)
    assert.ok(i >= 0, sel)
    return Object.fromEntries([...css.slice(i, css.indexOf('}', i)).matchAll(/(--[\w-]+):\s*([^;]+);/g)].map(([, k, v]) => [k, v.trim()]))
  }
  const dark = bloco('.dark')
  assert.equal(dark['--primary'], '217 91% 60%', 'o bloco .dark em si fica como está')
  for (const { id } of TEMA.TEMA_CORES) {
    const dia = bloco(`[data-tema="${id}"]`)
    const noite = bloco(`[data-tema="${id}"] .dark`)
    for (const v of ['--primary', '--primary-foreground', '--ring', '--sidebar-active-bg']) assert.equal(noite[v], dia[v], `${id}: ${v} no Noite = no Dia`)
    assert.equal(noite['--tema-texto'], dark['--foreground'], `${id}: --tema-texto claro no Noite`)
    assert.ok(css.indexOf(`[data-tema="${id}"] .dark {`) > css.indexOf('.dark {'), 'depois do .dark')
  }
}

// ═══════════════════════════════════════════════ layout: dark só na raiz do menu e da barra
async function layout() {
  for (const noite of [false, true]) {
    const { script, render } = sfc('layouts/default.vue', false)
    const telaCheia = Vue.ref(false)
    const comp = avaliar(script, {
      useRoute: () => Vue.reactive({ path: '/erp-pedidos', fullPath: '/erp-pedidos' }),
      useAuthStore: () => ({ user: { id: 'usuario-do-teste', erp: true } }),
      useTelaCheia: () => telaCheia,
      useTema: () => ({ noite: Vue.ref(noite) }),
    }, (n) => (n === 'vue' ? Vue : require(n))).default
    const app = Vue.createSSRApp({ ...comp, render }, {})
    app.component('AppSidebar', { render: () => Vue.h('aside', { id: 'davinci-navigation', class: 'app-sidebar' }, 'menu') })
    app.component('AppTopbar', { render: () => Vue.h('header', { class: 'app-topbar' }, 'barra') })
    app.component('AppAjudaPainel', { render: () => Vue.h('div', { class: 'ajuda' }) })
    app.component('ClientOnly', { render: () => null })
    app.component('ErpTelas', { render: () => null })
    const html = await renderToString(app)
    const comDark = [...html.matchAll(/<(\w+)[^>]*class="([^"]*)"/g)].filter(([, , c]) => c.split(/\s+/).includes('dark')).map(([, tag]) => tag)
    assert.deepEqual(comDark, noite ? ['aside', 'header'] : [], noite ? 'Noite: dark só no menu lateral e na barra' : 'Dia: nada escuro')
    assert.match(html, /<aside id="davinci-navigation" class="app-sidebar[^"]*"/)
  }
  const fonte = ler('layouts/default.vue')
  assert.match(fonte, /const \{ noite \} = useTema\(\)/)
  assert.match(fonte, /<AppSidebar\n {6}v-show="!telaCheia"\n {6}:class="\{ dark: noite \}"/)
  assert.match(fonte, /<AppTopbar v-show="!telaCheia" :class="\{ dark: noite \}" /)
}

// ═══════════════════════════════════════════════ engrenagem e menu
function engrenagem({ cor = 'azul', menu = 'dia', recusa = false } = {}) {
  const estado = { cor: Vue.ref(cor), menu: Vue.ref(menu), trocas: [] }
  const tema = {
    cor: estado.cor,
    menu: estado.menu,
    // Como o useTema: troca na hora (`recusa`: sem login, não troca).
    trocar: (campo, id) => { estado.trocas.push([campo, id]); if (!recusa) estado[campo].value = id },
  }
  const ouvintes = { document: [], window: [] }
  const alvo = (lista) => ({
    addEventListener: (tipo, fn, captura) => lista.push({ tipo, fn, captura: !!captura }),
    removeEventListener: (tipo, fn, captura) => {
      const i = lista.findIndex((o) => o.tipo === tipo && o.fn === fn && o.captura === !!captura)
      if (i >= 0) lista.splice(i, 1)
    },
  })
  const documento = { ...alvo(ouvintes.document), activeElement: null }
  const janela = { ...alvo(ouvintes.window), innerWidth: 1280, setTimeout: (f, ms) => setTimeout(f, ms) }
  let desmontar = () => {}
  const vue = { ...Vue, onBeforeUnmount: (f) => { desmontar = f } }
  const { script, render } = sfc('components/AppTemaEngrenagem.vue', true)
  const comp = avaliar(script, { useTema: () => tema, document: documento, window: janela }, (n) => {
    if (n === 'vue') return vue
    if (n === 'lucide-vue-next') return lucide
    if (n === '~/composables/useTema') return TEMA
    return require(n)
  }).default
  const escopo = Vue.effectScope()
  const s = escopo.run(() => comp.setup({}, { expose: () => {} }))
  const no = (dentro = []) => ({ contains: (n) => n === dentro || dentro.includes(n), focus() { documento.activeElement = this } })
  const botao = Vue.markRaw({ ...no(), getBoundingClientRect: () => ({ left: 1100, bottom: 46, top: 10, right: 1136 }) })
  botao.contains = (n) => n === botao
  const dentroDoMenu = { tag: 'input' }
  const painel = Vue.markRaw(no([dentroDoMenu]))
  s.botao.value = botao
  async function html() {
    const contexto = {}
    const app = Vue.createSSRApp({ setup: () => s, render })
    app.component('Settings', icone('Settings'))
    const barra = await renderToString(app, contexto)
    return { barra, menu: contexto.teleports?.body ?? '' }
  }
  const disparar = (lista, tipo, evento) => ouvintes[lista].filter((o) => o.tipo === tipo).forEach((o) => o.fn(evento))
  return { s, estado, ouvintes, documento, janela, botao, painel, dentroDoMenu, html, disparar, escopo, desmontar: () => desmontar() }
}

async function menuDaEngrenagem() {
  const e = engrenagem({ cor: 'azul', menu: 'dia' })
  // ---- fechado: só o botão, do tamanho do sino
  {
    const { barra, menu } = await e.html()
    assert.match(barra, /^<!--\[--><button type="button" class="rounded-lg h-11 w-11 lg:h-9 lg:w-9 grid place-items-center hover:text-foreground hover:bg-muted text-muted-foreground" aria-label="Tema" title="Tema" aria-haspopup="dialog" aria-controls="davinci-tema" aria-expanded="false" data-tema-botao><svg data-icone="Settings"/, 'engrenagem "Tema", mesmo tamanho do sino')
    assert.doesNotMatch(menu, /davinci-tema/, 'fechado: sem menu')
    const sino = ler('components/AppTopbar.vue').match(/to="\/alertas"\n\s*class="relative ([^"]*)"/)[1]
    assert.ok(sino.includes('rounded-lg h-11 w-11 lg:h-9 lg:w-9 grid place-items-center'), 'mesmo tamanho do sino')
  }
  // ---- abre: 6px abaixo do botão, alinhado pela esquerda, sem sair da tela
  e.s.alternar()
  await Vue.nextTick()
  assert.equal(aberto(e), true)
  assert.deepEqual({ ...e.s.posicao.value }, { top: 52, left: 1016 }, 'abre 6px abaixo; encostado na direita, recua para caber (1280 - 256 - 8)')
  e.janela.innerWidth = 1600
  e.disparar('window', 'resize')
  assert.deepEqual({ ...e.s.posicao.value }, { top: 52, left: 1100 }, 'com espaço: alinhado pela esquerda do botão')
  e.janela.innerWidth = 300
  e.disparar('window', 'resize')
  assert.deepEqual({ ...e.s.posicao.value }, { top: 52, left: 36 }, 'janela estreita: termina 8px antes da borda direita')
  e.janela.innerWidth = 260
  e.disparar('window', 'resize')
  assert.deepEqual({ ...e.s.posicao.value }, { top: 52, left: 8 }, 'mais estreita que o menu: 8px da borda esquerda')
  e.janela.innerWidth = 1600
  e.disparar('window', 'resize')
  {
    const { barra, menu } = await e.html()
    assert.match(barra, /aria-expanded="true"/)
    assert.match(barra, /hover:bg-muted text-foreground bg-muted"/, 'aberto: botão destacado')
    assert.match(menu, /^(<!--[^>]*-->)*<div id="davinci-tema" class="tema-menu" role="dialog" aria-label="Tema" style="top:52px;left:1100px;"/, 'menu no <body> (fica claro)')
    assert.doesNotMatch(barra, /id="davinci-tema"|tema-menu/, 'o menu não fica dentro da barra')
    const texto = menu.replace(/<[^>]*>/g, '|').split('|').map((t) => t.trim()).filter(Boolean)
    assert.deepEqual(texto, ['CORES', 'Escolha uma.', 'Amarelo', 'Azul', 'Azul-marinho', 'Rosa', 'Roxo', 'Verde', 'TEMA DO MENU', 'Escolha uma.', 'Dia', 'Noite'])
    assert.ok(menu.indexOf('<hr class="tema-traco">') > menu.indexOf('Verde') && menu.indexOf('<hr') < menu.indexOf('TEMA DO MENU'), 'traço entre os grupos')
    const amostras = [...menu.matchAll(/<span class="tema-amostra" data-tema="([^"]+)" aria-hidden="true"><span class="tema-amostra-aba"><\/span><span class="tema-amostra-cabecalho"><\/span><\/span>/g)].map((m) => m[1])
    assert.deepEqual(amostras, ['amarelo', 'azul', 'azul-marinho', 'rosa', 'roxo', 'verde'], 'amostra fixa de cada cor (data-tema na amostra); Dia e Noite sem amostra')
    const marcadas = [...menu.matchAll(/<input type="checkbox" class="tema-caixa"( checked)? data-(cor|menu)="([^"]+)">/g)].map((m) => [m[2], m[3], !!m[1]])
    assert.equal(marcadas.length, 8, '6 cores + Dia e Noite')
    assert.deepEqual(marcadas.filter((m) => m[2]).map((m) => `${m[0]}:${m[1]}`), ['cor:azul', 'menu:dia'], 'abre com Azul e Dia marcados (uma em cada grupo)')
  }
  // ---- marcar: troca na hora, não fecha; clicar na marcada não desmarca
  const caixa = (checked) => ({ target: { checked } })
  {
    const ev = caixa(true)
    e.s.marcar('cor', 'roxo', ev)
    assert.deepEqual(e.estado.trocas, [['cor', 'roxo']])
    assert.equal(ev.target.checked, true)
    const marcada = caixa(false) // o navegador desmarcou
    e.s.marcar('cor', 'roxo', marcada)
    assert.equal(marcada.target.checked, true, 'clicar na marcada não desmarca')
    e.s.marcar('menu', 'noite', caixa(true))
    assert.equal(aberto(e), true, 'escolher não fecha')
    const { menu } = await e.html()
    const marcadas = [...menu.matchAll(/<input type="checkbox" class="tema-caixa" checked data-(cor|menu)="([^"]+)">/g)].map((m) => `${m[1]}:${m[2]}`)
    assert.deepEqual(marcadas, ['cor:roxo', 'menu:noite'], 'sempre uma marcada em cada grupo')
    // Falhou e voltou (useTema): a caixinha acompanha.
    e.estado.cor.value = 'azul'
    const volta = await e.html()
    assert.match(volta.menu, /checked data-cor="azul"/)
  }
  e.escopo.stop()
  {
    // A troca não aconteceu (ex. sem login): a caixa clicada não fica marcada sozinha.
    const t = engrenagem({ cor: 'azul', recusa: true })
    const ev = caixa(true)
    t.s.marcar('cor', 'verde', ev)
    assert.deepEqual(t.estado.trocas, [['cor', 'verde']])
    assert.equal(ev.target.checked, false, 'só fica marcada a que está valendo')
    t.escopo.stop()
  }
}

async function fechamentos() {
  const e = engrenagem()
  e.s.alternar()
  await Vue.nextTick()
  e.s.painel.value = e.painel // o <div> do menu (ref do template)
  // Aberto: escuta clique (na captura, antes de qualquer tela), tecla, foco da janela e tamanho.
  assert.deepEqual(e.ouvintes.document.map((o) => `${o.tipo}${o.captura ? ':captura' : ''}`).sort(), ['keydown', 'pointerdown:captura'])
  assert.deepEqual(e.ouvintes.window.map((o) => o.tipo).sort(), ['blur', 'resize'])
  // dentro do menu: não fecha
  e.disparar('document', 'pointerdown', { target: e.dentroDoMenu })
  assert.equal(aberto(e), true, 'clique dentro do menu não fecha')
  e.disparar('document', 'pointerdown', { target: e.botao })
  assert.equal(aberto(e), true, 'apertar no botão: quem decide é o clique (alterna)')
  // fora: fecha e para de escutar
  e.disparar('document', 'pointerdown', { target: { fora: true } })
  assert.equal(aberto(e), false, 'clique fora fecha')
  await Vue.nextTick()
  assert.deepEqual([e.ouvintes.document.length, e.ouvintes.window.length], [0, 0], 'fechado: para de escutar')
  // botão alterna
  e.s.alternar()
  await Vue.nextTick()
  e.s.alternar()
  assert.equal(aberto(e), false, 'clicar de novo no botão fecha')
  await Vue.nextTick()
  // Esc fecha e devolve o foco ao botão
  e.s.alternar()
  await Vue.nextTick()
  e.disparar('document', 'keydown', { key: 'Enter' })
  assert.equal(aberto(e), true)
  e.disparar('document', 'keydown', { key: 'Escape' })
  assert.equal(aberto(e), false, 'Esc fecha')
  assert.equal(e.documento.activeElement, e.botao, 'o foco volta para a engrenagem')
  await Vue.nextTick()
  // Clique no quadro do Produtos 2 / Pedidos 2: a janela perde o foco para o iframe.
  e.s.alternar()
  await Vue.nextTick()
  e.documento.activeElement = { tagName: 'BODY' }
  e.disparar('window', 'blur')
  await new Promise((r) => setTimeout(r, 5))
  assert.equal(aberto(e), true, 'trocar de aba/janela do navegador não fecha')
  e.documento.activeElement = { tagName: 'IFRAME' }
  e.disparar('window', 'blur')
  await new Promise((r) => setTimeout(r, 5))
  assert.equal(aberto(e), false, 'clique no quadro do ERP fecha')
  await Vue.nextTick()
  // Sair da tela com o menu aberto: para de escutar.
  e.s.alternar()
  await Vue.nextTick()
  e.desmontar()
  assert.deepEqual([e.ouvintes.document.length, e.ouvintes.window.length], [0, 0], 'desmontou: para de escutar')
  e.escopo.stop()
}
function aberto(e) {
  return e.s.aberto.value
}

// ═══════════════════════════════════════════════ estilo do menu (foto g1)
{
  const { descriptor } = parse(ler('components/AppTemaEngrenagem.vue'))
  const css = semComentario(descriptor.styles.map((s) => s.content).join('\n'))
  const regra = (sel) => {
    const m = [...css.matchAll(new RegExp(`(?:^|\\n)${sel.replace(/[.[\]()]/g, '\\$&')} \\{([^}]*)\\}`, 'g'))]
    assert.ok(m.length, sel)
    return m.map((x) => x[1]).join('\n')
  }
  const tem = (sel, decl) => assert.ok(regra(sel).includes(decl), `${sel}: ${decl}`)
  for (const d of ['position: fixed;', 'width: 256px;', 'padding: 8px;', 'border-radius: 8px;', 'border: 0.75px solid rgb(229, 231, 235);', 'background-color: #fff;', 'box-shadow:']) tem('.tema-menu', d)
  for (const d of ['font-size: 11px;', 'font-weight: 700;', 'color: rgb(107, 114, 128);', 'text-transform: uppercase;']) tem('.tema-titulo', d)
  for (const d of ['font-size: 12px;', 'color: rgb(107, 114, 128);']) tem('.tema-dica', d)
  tem('.tema-opcao', 'height: 24px;')
  for (const d of ['width: 16px;', 'height: 16px;', 'accent-color: hsl(var(--primary));']) tem('.tema-caixa', d)
  for (const d of ['font-size: 12px;', 'font-weight: 400;']) tem('.tema-nome', d)
  for (const d of ['margin-left: auto;', 'border-radius: 3px;', 'display: flex;']) tem('.tema-amostra', d)
  assert.match(css, /\.tema-amostra-aba,\n\.tema-amostra-cabecalho \{\n {2}width: 18px;\n {2}height: 12px;/, 'dois quadrinhos juntos de 18×12px')
  tem('.tema-amostra-aba', 'background-color: hsl(var(--primary));')
  tem('.tema-amostra-cabecalho', 'background-color: hsl(var(--tema-cabecalho));')
  const tpl = descriptor.template.content
  assert.match(tpl, /<Teleport to="body">/, 'o menu sai para o <body> e fica claro no Noite')
  assert.match(descriptor.scriptSetup.content, /posicao\.value = \{ top: Math\.round\(r\.bottom \+ 6\)/, '6px abaixo do botão')
}

// ═══════════════════════════════════════════════ `:global(.dark)` nenhum; as soltas presas ao seletor
{
  const vues = []
  const andar = (d) => {
    for (const f of fs.readdirSync(web(d), { withFileTypes: true })) {
      const p = path.join(d, f.name)
      if (f.isDirectory()) andar(p)
      else if (f.name.endsWith('.vue')) vues.push(p)
    }
  }
  for (const d of ['components', 'pages', 'layouts']) andar(d)
  vues.push('app.vue')
  for (const f of vues) {
    const { descriptor } = parse(ler(f))
    for (const estilo of descriptor.styles) {
      assert.ok(!/:global\(\s*\.dark\s*\)/.test(semComentario(estilo.content)), `${f}: sem :global(.dark) (o Vue compila para um ".dark" solto, que pintaria o menu e a barra no Noite)`)
    }
  }
  const casos = {
    'components/CertificacoesPainel.vue': ['.selo-aviso'],
    // consorcio.vue e importacao.vue: a M-239/M-240 (02/12/2026) tiraram essas regras escuras.
  }
  for (const [f, seletores] of Object.entries(casos)) {
    const { descriptor } = parse(ler(f))
    const id = 'data-v-escopo'
    const css = semComentario(compileStyle({ source: descriptor.styles.map((s) => s.content).join('\n'), filename: f, id, scoped: true }).code)
    const sels = [...css.matchAll(/([^{}]+)\{/g)].flatMap((m) => m[1].split(',').map((s) => s.trim()))
    assert.ok(!sels.includes('.dark'), `${f}: nenhuma regra num ".dark" solto`)
    for (const s of seletores) {
      const partes = s.split(' ')
      partes[partes.length - 1] += `[${id}]`
      assert.ok(sels.includes(`.dark ${partes.join(' ')}`), `${f}: .dark ${s} preso ao escopo`)
    }
  }
}

;(async () => {
  await layout()
  await menuDaEngrenagem()
  await fechamentos()
  console.log('PASS: engrenagem "Tema" (M-236) — no lugar do sol, à esquerda do sino, mesmo tamanho; menu claro no <body> com CORES/6 cores A–Z com amostra/TEMA DO MENU/Dia e Noite, sempre uma marcada, escolher não fecha; abre/fecha no clique, fora, Esc e quadro do ERP; Noite: dark só no menu lateral e na barra (SSR), barra opaca, cor do tema repetida no .dark; item ligado/99+/inicial na cor; nenhum :global(.dark)')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
