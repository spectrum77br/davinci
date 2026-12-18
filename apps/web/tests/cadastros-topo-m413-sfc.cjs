// Run from apps/web: node tests/cadastros-topo-m413-sfc.cjs
// M-413 (Harry 03/12/2026, pedido do dono: "Colocar o nome cadastro em cima do cabeçalho. Usar
// enquadramento e estética da tabela de preços…"): o topo de Cadastros (components/CadastrosTopo.vue)
// nas 12 das 14 sub-abas da 2ª fileira (todas menos Marcas e Redes sociais). Trava:
//  - o CadastrosTopo sozinho, DE VERDADE (com o RouteTabs e o CadastrosSubAbas de verdade): o título
//    "Cadastros" primeiro, a 1ª fileira só com as abas que a pessoa vê, sem barra quando a tela não
//    manda barra; com a 2ª fileira e a barra, nessa ordem;
//  - as medidas do pedido (janela de 2133): título 22px/600, linha 27,5px, −0,55px (no telefone, o
//    tamanho do PageHeader de hoje); 20px do título às abas, 16 entre as fileiras e até a barra, 13
//    até a moldura (título y 80 → fileiras 127,5 e 177,5 → barra 227,5 → tabela 268,5);
//  - as 12 telas: o topo primeiro, sem RouteTabs, PageHeader nem título próprio ("Cadastros" uma
//    vez); a barra da esquerda (8px, 28px, Atualizar e + Novo cadastro cheios na cor do tema; o +
//    Novo cadastro só de quem pode); o menu do Layout preso no botão, alinhado à esquerda dele; a
//    moldura rolando por dentro só a partir de 1024px; nenhum menu solto dentro das células (a
//    rolagem não corta; o da última linha também não);
//  - as cores só pelo tema (Amarelo e Azul com --primary próprio); nada cita o Bling;
//  - PageHeader, RouteTabs, CadastrosSubAbas e o .abas-padrao sem mudança deste pedido.
// M-543 (06/12/2026): em Pedidos transições o "+ Novo cadastro" virou "+ Incluir" (branco, como
// Estoque › Produtos) e a barra ganhou, à direita (ml-auto), Selecionar todos | lixeira | contador;
// a moldura foi a 1152px (max-w-6xl) com as dez colunas. O resto da barra segue o M-413.
// M-692 (10/12/2026): as 15 sub-abas viraram 6 grupos; o CadastrosSubAbas desenha DUAS fileiras (os
// grupos e, embaixo, as abas do grupo aberto), as duas mesmo com uma aba só. São três fileiras: as
// medidas passam a título 80 → fileiras 127,5, 177,5 e 227,5 → barra 277,5 → tabela 318,5, e a
// moldura vai até 100vh − 340px (a borda de baixo fica onde estava: 50px a mais de fileira, 50px a
// menos de moldura).
// Só código e HTML de SSR; nenhuma rede.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const tplDe = (rel) => parse(ler(rel)).descriptor.template.content
const transpile = (src) => ts.transpileModule(src, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText

const nav = {}
new Function('exports', 'require', transpile(ler('lib/navGroups.ts')))(nav, require)

// ═══════════════════════════════════════════════ componentes de verdade
const requerer = (n) => {
  if (n === 'vue') return Vue
  if (n === '~/lib/navGroups') return nav
  throw new Error(`import inesperado: ${n}`)
}
// Os globais do Nuxt que o RouteTabs usa: a pessoa e a rota da vez.
let usuario = { role: 'admin', status: 'active' }
let rota = '/cadastros/lojas-celular'
const GLOBAIS = {
  useAuthStore: () => ({ user: usuario }),
  useRoute: () => ({ path: rota }),
  useState: () => Vue.ref(0),
}
function componente(rel, id) {
  const { descriptor, errors } = parse(ler(rel), { filename: rel })
  assert.deepEqual(errors, [], rel)
  const s = compileScript(descriptor, { id, inlineTemplate: true })
  const mod = { exports: {} }
  const nomes = Object.keys(GLOBAIS)
  new Function('require', 'module', 'exports', ...nomes, transpile(s.content))(requerer, mod, mod.exports, ...nomes.map((n) => GLOBAIS[n]))
  return mod.exports.default
}
const RouteTabs = componente('components/RouteTabs.vue', 'rt')
const CadastrosSubAbas = componente('components/CadastrosSubAbas.vue', 'csa')
const CadastrosTopo = componente('components/CadastrosTopo.vue', 'ctopo')

async function html(slots) {
  const app = Vue.createSSRApp({ render: () => Vue.h(CadastrosTopo, null, slots) })
  app.config.warnHandler = () => {}
  app.component('RouteTabs', RouteTabs)
  app.component('CadastrosSubAbas', CadastrosSubAbas)
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots: s }) => () => Vue.h('a', { href: p.to }, s.default?.()) })
  return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
}
// As fileiras do HTML: [{ rotulo, abas: [{ href, nome, ativa }] }]
function fileiras(h) {
  return [...h.matchAll(/<nav\b([^>]*)>([\s\S]*?)<\/nav>/g)].map((m) => ({
    attrs: m[1],
    abas: [...m[2].matchAll(/<a href="([^"]+)"([^>]*)>([^<]*)/g)].map((a) => ({ href: a[1], nome: a[3].trim(), ativa: /aba-ativa/.test(a[2]) })),
  }))
}

;(async () => {
  // ─────────────── 1) o CadastrosTopo sozinho: título, 1ª fileira com as abas permitidas, sem barra
  {
    usuario = { role: 'admin', status: 'active' }
    // M-755 (11/12/2026): Celular/E-mail/Servidor subiram para a aba Contas; aqui, uma tela do grupo.
    rota = '/cadastros/centro-custo'
    const h = await html()
    assert.equal((h.match(/<h1\b/g) || []).length, 1, 'um título')
    assert.match(h, /^<div class="cadastros-topo flex flex-col gap-4" data-cadastros-topo[^>]*><div class="cadastros-topo-linha flex min-w-0 items-center gap-2 sm:mb-1"[^>]*><h1 class="cadastros-topo-titulo text-xl sm:text-\[22px\] font-semibold tracking-tight leading-tight"[^>]*>Cadastros<\/h1>/, 'o título "Cadastros" primeiro, sem símbolo nem contagem')
    const f = fileiras(h)
    assert.equal(f.length, 1, 'sozinho: só a 1ª fileira')
    assert.deepEqual(f[0].abas.map((a) => a.href), nav.allowedTabs(nav.TABS_CADASTROS, usuario).map((t) => t.to), 'administrador: todas, em A–Z')
    assert.deepEqual(f[0].abas.filter((a) => a.ativa).map((a) => a.nome), ['Cadastros'], 'a aba Cadastros marcada')
    for (const a of f[0].abas) assert.match(a.nome, /^[A-Za-zÀ-ú -]+$/, `aba sem símbolo nem contagem: ${a.nome}`)
    assert.doesNotMatch(h, /data-cadastros-barra/, 'sem barra quando a tela não manda')
    assert.doesNotMatch(h, /<svg|<i\b|\d+ cadastro/, 'título e abas sem símbolo e sem contagem')

    // Quem vê só parte: só as abas dela (Threema, só admin, fica de fora).
    usuario = { role: 'user', status: 'active', permissions: { cadastro: { view: true }, empresa: { view: true } } }
    const p = fileiras(await html())
    const esperado = nav.allowedTabs(nav.TABS_CADASTROS, usuario)
    assert.deepEqual(p[0].abas.map((a) => a.nome), esperado.map((t) => t.label))
    assert.ok(esperado.length < nav.TABS_CADASTROS.length && !esperado.some((t) => t.label === 'Threema'))
    // M-755: só com `cadastro`, a pessoa não vê a aba Cadastros; a aba Contas leva a Celular.
    assert.ok(!p[0].abas.some((a) => a.nome === 'Cadastros'))
    assert.equal(p[0].abas.find((a) => a.nome === 'Contas').href, '/cadastros/lojas-celular', 'a aba Contas leva à 1ª sub-aba que a pessoa vê')
  }
  // ─────────────── 2) com as fileiras de Cadastros e a barra: título, 1ª, 2ª (grupos), 3ª (abas do
  // grupo) e barra, nessa ordem (M-692)
  {
    // M-755: o exemplo era o grupo Contas (subiu para a aba Contas); agora, o Marketing de quem só
    // vê as redes sociais. Prévia 176 (M-995, 17/12/2026): e responde por um bem do Imobilizado, para ter a 1ª
    // fileira (Cadastros | Imobilizado); sem o bem, ver o caso logo abaixo.
    usuario = { role: 'user', status: 'active', permissions: { redes_sociais: { view: true } }, imobilizado_responsavel: true }
    rota = '/cadastros/redes-sociais-cadastro'
    const h = await html({
      default: () => Vue.h(CadastrosSubAbas),
      barra: () => [Vue.h('button', { 'data-acao': 'atualizar' }, 'Atualizar'), Vue.h('span', { 'data-contador': '' }, '3 cadastros')],
    })
    const f = fileiras(h)
    assert.equal(f.length, 3)
    assert.match(f[1].attrs, /aria-label="Sub-abas de Cadastros"/)
    assert.deepEqual(f[1].abas.map((a) => [a.nome, a.href, a.ativa]), [['Marketing', '/cadastros/redes-sociais', true]], 'o grupo que a pessoa vê, marcado (mesmo sozinho)')
    assert.match(f[2].attrs, /aria-label="Abas de Marketing"/)
    assert.deepEqual(f[2].abas.map((a) => a.nome), ['Marcas x redes sociais', 'Redes sociais'], 'as abas do grupo aberto, A–Z')
    assert.deepEqual(f[2].abas.filter((a) => a.ativa).map((a) => a.nome), ['Redes sociais'])
    const i = ['>Cadastros</h1>', 'aria-label="Seções desta área"', 'aria-label="Sub-abas de Cadastros"', 'aria-label="Abas de Marketing"', 'data-cadastros-barra'].map((t) => h.indexOf(t))
    assert.ok(i.every((x, k) => x > 0 && (k === 0 || x > i[k - 1])), 'título | 1ª fileira | 2ª fileira | 3ª fileira | barra')
    // As três no mesmo desenho (o RouteTabs normal, com o padrão do tema).
    for (const x of f) assert.match(x.attrs, /class="abas-padrao max-w-full flex-nowrap overflow-x-auto sm:flex-wrap"/)
    // Prévia 176 (M-995): sem a caixinha e sem bem, o Imobilizado sai; Cadastros é a única aba dela e a 1ª fileira,
    // de uma aba só, não aparece (o RouteTabs esconde a fileira de uma aba). Ficam a 2ª e a 3ª.
    usuario = { role: 'user', status: 'active', permissions: { redes_sociais: { view: true } } }
    const semBem = await html({ default: () => Vue.h(CadastrosSubAbas) })
    assert.equal(fileiras(semBem).length, 2)
    assert.doesNotMatch(semBem, /aria-label="Seções desta área"/)
    assert.match(fileiras(semBem)[0].attrs, /aria-label="Sub-abas de Cadastros"/)
    // O administrador: os grupos e, no grupo aberto, as abas dele; uma aba só também aparece. M-755:
    // sem Contas; o Atendimento aparece pela aba E-mails (sem a chave `atendimento`, só ela).
    usuario = { role: 'admin', status: 'active' }
    for (const [r, grupo, abas] of [
      ['/cadastros/centro-custo', 'Conciliação', ['*Centro de custo']],
      ['/cadastros/origem-fiscal', 'Estoque', ['Categoria', 'Composição', 'Condições', 'Cor', 'Modelo', '*Origem fiscal', 'Tag de envio']],
      ['/cadastros/pedidos-situacao', 'Pedidos', ['Serviços', '*Situação', 'Transições']],
      // M-789: o administrador vê também Insumos e Tipos.
      // M-857: "Marcas" virou "Marcas x sites" (A–Z depois da Marcas x redes sociais).
      ['/cadastros/redes-sociais', 'Marketing', ['Insumos', '*Marcas x redes sociais', 'Marcas x sites', 'Redes sociais', 'Tipos']],
      // M-919: o administrador vê também a Equipe.
      ['/cadastros/categoria-venda', 'Venda', ['*Categoria', 'Equipe']],
      ['/cadastros/venda-equipe', 'Venda', ['Categoria', '*Equipe']],
      // M-857: a E-mails saiu; o administrador sem a chave `atendimento` não vê mais o grupo Atendimento.
    ]) {
      rota = r
      const g = fileiras(await html({ default: () => Vue.h(CadastrosSubAbas) }))
      assert.equal(g.length, 3, r)
      assert.deepEqual(g[1].abas.map((a) => (a.ativa ? '*' : '') + a.nome), ['Conciliação', 'Estoque', 'Financeiro', 'Marketing', 'Pedidos', 'Venda'].map((n) => (n === grupo ? '*' : '') + n), r)
      assert.deepEqual(g[2].abas.map((a) => (a.ativa ? '*' : '') + a.nome), abas, r)
      for (const a of [...g[1].abas, ...g[2].abas]) assert.match(a.nome, /^[A-Za-zÀ-ú -]+$/, `sem símbolo nem contagem: ${a.nome}`)
    }
    // Fora de uma aba do grupo (ex.: Integrações, com o topo): só a fileira dos grupos, sem marcada.
    rota = '/integrations'
    const fora = fileiras(await html({ default: () => Vue.h(CadastrosSubAbas) }))
    assert.equal(fora.length, 2)
    assert.ok(fora[1].abas.every((a) => !a.ativa))
    assert.match(h, /<div class="flex min-w-0 flex-wrap items-center gap-2" data-cadastros-barra[^>]*><button data-acao="atualizar">Atualizar<\/button><span data-contador(?:="")?>3 cadastros<\/span><\/div>/, 'a barra numa linha, da esquerda, 8px, quebra se não couber')
    assert.equal((h.match(/<h1\b/g) || []).length, 1, '"Cadastros" uma vez')
  }

  // ─────────────── 2b) as outras telas de Cadastros (M-414 a M-417): sem a 2ª fileira, com a 3ª, e a
  // barra que só existe depois da senha. Com barra, o topo puxa 3px (13px até a moldura); sem, 16px.
  {
    usuario = { role: 'admin', status: 'active' }
    rota = '/integrations'
    const bt = () => Vue.h('button', null, 'Atualizar')
    const raiz = (h) => /^<div class="([^"]*)"/.exec(h)[1]
    const uma = await html({ barra: bt })
    assert.equal(fileiras(uma).length, 1, 'sem 2ª fileira')
    assert.match(uma, /<\/nav><div class="[^"]*" data-cadastros-barra[^>]*><button>Atualizar/, 'a barra logo depois da 1ª fileira')
    assert.match(raiz(uma), /(^| )-mb-\[3px\]( |$)/, 'com barra: 13px até a moldura')
    const tres = await html({ default: () => [Vue.h(RouteTabs, { tabs: nav.TABS_INTEGRACOES }), Vue.h('div', { class: 'abas-padrao', 'data-terceira': '' })], barra: bt })
    const i = ['>Cadastros</h1>', 'aria-label="Seções desta área"', 'data-terceira', 'data-cadastros-barra'].map((x) => tres.indexOf(x))
    assert.ok(i.every((x, k) => x > 0 && (k === 0 || x > i[k - 1])), 'título | fileiras | 3ª fileira | barra')
    assert.equal(fileiras(tres).length, 2)
    const sem = await html({ barra: undefined })
    assert.doesNotMatch(sem, /data-cadastros-barra|Atualizar/, 'antes da senha: a barra nem é montada')
    assert.doesNotMatch(raiz(sem), /-mb-/, 'sem barra: 16px até o conteúdo')
  }

  // ─────────────── 3) as medidas (janela de 2133)
  {
    const t = tplDe('components/CadastrosTopo.vue')
    const ph = tplDe('components/PageHeader.vue')
    const classeH1 = (s) => /<h1 class="([^"]*)"/.exec(s)[1].split(' ').filter((c) => !/^(cadastros-topo-titulo|page-header-title)$/.test(c)).join(' ')
    assert.equal(classeH1(t), classeH1(ph), 'o título com a letra do PageHeader de hoje (20px no telefone, 22px a partir do sm)')
    assert.equal(classeH1(t), 'text-xl sm:text-[22px] font-semibold tracking-tight leading-tight')
    // O Tailwind não muda o tracking-tight (−0,025em) nem o leading-tight (1,25).
    const tw = ler('tailwind.config.ts')
    assert.doesNotMatch(tw, /letterSpacing|lineHeight/)
    const fonte = 22
    const linha = fonte * 1.25
    assert.equal(linha, 27.5, 'linha 27,5px')
    assert.equal(Math.round(fonte * -0.025 * 100) / 100, -0.55, '−0,55px')
    // Os espaços: gap-4 (16px) entre título, fileiras e barra; o título com +4px (sm:mb-1) = 20px.
    assert.match(t, /<div class="cadastros-topo flex flex-col gap-4" :class="\{ '-mb-\[3px\]': \$slots\.barra \}" data-cadastros-topo>/)
    assert.match(t, /<div class="cadastros-topo-linha flex min-w-0 items-center gap-2 sm:mb-1">/)
    assert.match(t, /<div v-if="\$slots\.barra" class="flex min-w-0 flex-wrap items-center gap-2" data-cadastros-barra>/)
    // A aba de 34px (globals.css, .aba-padrao) e o botão de 28px (h-7).
    const css = ler('assets/css/globals.css')
    const aba = Number(/\.aba-padrao \{[^}]*?height: (\d+)px;/.exec(css)[1])
    assert.equal(aba, 34)
    const ys = [80]
    ys.push(ys[0] + linha + 16 + 4) // 1ª fileira
    ys.push(ys[1] + aba + 16) // 2ª fileira (os grupos)
    ys.push(ys[2] + aba + 16) // 3ª fileira (as abas do grupo, M-692)
    ys.push(ys[3] + aba + 16) // barra
    ys.push(ys[4] + 28 + 16 - 3) // tabela: os 16px do space-y-4 da página menos os 3 do topo
    assert.deepEqual(ys, [80, 127.5, 177.5, 227.5, 277.5, 318.5], 'título 80 → 127,5 → 177,5 → 227,5 → 277,5 → 318,5')
    // A moldura: com duas fileiras, 100vh − 290px (tabela em 268,5); com três, 340px a menos: a borda
    // de baixo fica no mesmo lugar (100vh − 21,5px).
    assert.equal(268.5 + 290 - 318.5, 240)
    assert.equal(318.5 - 268.5, 340 - 290)
    // Telefone deitado: o mesmo aperto do PageHeader (18px).
    const estilo = parse(ler('components/CadastrosTopo.vue')).descriptor.styles.map((s) => s.content).join('\n')
    assert.match(estilo, /@media \(max-width: 1023px\) and \(max-height: 500px\) and \(orientation: landscape\)[\s\S]*\.cadastros-topo-titulo \{ font-size: 1\.125rem; \}/)
    // A 1ª fileira é o RouteTabs normal (sem `sub` nem `legado`).
    assert.match(t, /<RouteTabs :tabs="TABS_CADASTROS" \/>/)
    assert.match(parse(ler('components/CadastrosTopo.vue')).descriptor.scriptSetup.content, /import \{ TABS_CADASTROS \} from '~\/lib\/navGroups'/)
  }

  // ─────────────── 4) as 12 telas
  const PAGINAS = {
    // M-551: nas seis sub-abas de produtos, + Incluir (branco) e a peça da M-550 à direita. M-579: na
    // Categoria de venda também ("+ Incluir" branco no lugar do + Novo cadastro, desligado para quem
    // não é administrador, e a peça dela à direita). Juntas: o + Novo cadastro saiu das sete.
    'pages/cadastro-produtos.vue': { novo: 'isAdmin', lote551: true, incluirVenda: true, barra: ['layout', 'excel', 'atualizar', 'incluir'], moldura: 'max-w-3xl' },
    // M-755 (11/12/2026): pages/cadastros/lojas.vue (Celular, E-mail e Servidor) saiu daqui: subiu para a
    // aba Contas (tests/cadastros-contas-plataforma-m755-m756.cjs; a barra da M-555 segue em
    // tests/cadastros-lojas-lote-m555.cjs).
    // M-552: + Incluir (branco) no lugar do + Novo cadastro e a peça da M-550 à direita.
    'pages/cadastro-centro-custo.vue': { novo: 'isAdmin', lote552: true, barra: ['atualizar', 'incluir'], moldura: 'max-w-3xl' },
    // M-543: + Incluir (branco) no lugar do + Novo cadastro; a seleção à direita; moldura de 1152px.
    'pages/cadastro-pedidos-transicoes.vue': { novo: 'podeEditar', incluir: true, barra: ['layout', 'excel', 'atualizar', 'incluir'], moldura: 'max-w-6xl' },
  }
  {
    // As sub-abas de cada página (definePageMeta.path) = as 14 menos Marcas e Redes sociais.
    const subabas = []
    for (const rel of Object.keys(PAGINAS)) {
      const p = /definePageMeta\(\{[\s\S]*?\bpath: '([^']+)'/.exec(ler(rel))[1]
      const m = /^\/cadastros\/:aba\(([^)]+)\)$/.exec(p)
      subabas.push(...(m ? m[1].split('|').map((a) => `/cadastros/${a}`) : [p]))
    }
    // M-533 (06/12/2026): Origem fiscal tem página e teste próprios (cadastro-origem-fiscal-sfc.cjs).
    // M-692: as abas de dentro dos grupos; Pedidos › Situação tem página e teste próprios
    // (cadastro-pedidos-situacao-m692.cjs). M-731: as do Atendimento (Contas e Zap) também
    // (cadastro-atendimento-m731.cjs). M-726: Financeiro › Fornecedor e Cliente também
    // (cadastro-financeiro-m726.cjs). M-789: Marketing › Insumos e Tipos também
    // (cadastro-marketing-insumos-m789.cjs). M-919: Venda › Equipe também (cadastro-venda-equipe.cjs).
    // M-972: Financeiro › Cliente modelo e Fornecedor modelo também (cadastro-financeiro-modelo-m972.cjs).
    // M-1103: viraram Parceiro e Parceiro modelo (as mesmas duas páginas e os mesmos dois testes).
    // M-1068: Financeiro › Conta financeira também (bancos-sfc.cjs, a página que era a aba Banco).
    // M-1094: Financeiro › Categoria também (cadastro-financeiro-categoria-m1094.cjs); pelo caminho, porque
    // Estoque › Categoria e Venda › Categoria ficam.
    // M-1106: Financeiro › Regra de lançamento também (cadastro-financeiro-regra-lancamento-m1106.cjs).
    const doPedido = nav.TABS_CADASTROS_GRUPO.flatMap((g) => g.abas)
      .filter((t) => !['Marcas x sites', 'Marcas x redes sociais', 'Redes sociais', 'Origem fiscal', 'Situação', 'Serviços', 'Parceiro', 'Parceiro modelo', 'Conta financeira', 'Regra de lançamento', 'Insumos', 'Tipos', 'Equipe'].includes(t.label) && !t.to.startsWith('/cadastros/atendimento-') && t.to !== '/email-padroes' && t.to !== '/cadastros/financeiro-categoria').map((t) => t.to)
    assert.equal(subabas.length, 9, '9 sub-abas (M-755: Celular, E-mail e Servidor subiram para a aba Contas)')
    assert.deepEqual([...subabas].sort(), [...doPedido].sort(), 'as 14 menos Marcas e Redes sociais')
  }
  for (const [rel, { novo, incluir, lote551, lote552, lote555, incluirVenda, barra, moldura }] of Object.entries(PAGINAS)) {
    const fonte = ler(rel)
    const { descriptor } = parse(fonte)
    const t = descriptor.template.content
    // O topo primeiro, com a 2ª fileira; sem título próprio ("Cadastros" uma vez, o do topo).
    assert.match(t, /^\s*<div class="space-y-4 lg:-mb-\[3px\]">\s*(<!--[\s\S]*?-->\s*)?<CadastrosTopo>\s*<CadastrosSubAbas \/>/, `${rel}: o topo primeiro`)
    assert.doesNotMatch(t, /<RouteTabs\b|<PageHeader\b|<h1\b/, `${rel}: sem outra fileira nem outro título`)
    assert.doesNotMatch(descriptor.scriptSetup.content, /TABS_CADASTROS|const titulo\b/, `${rel}: sem o título com o nome da sub-aba`)
    // A barra: na ordem do pedido, 28px; Atualizar e + Novo cadastro cheios na cor do tema, com os
    // símbolos de hoje; o + Novo cadastro só de quem pode.
    const b = t.slice(t.indexOf('<template #barra>'), t.indexOf('</template>', t.indexOf('<template #barra>')))
    assert.ok(b.length > 0, `${rel}: a barra no topo`)
    const marca = { layout: 'data-acao="layout"', excel: 'data-acao="excel"', atualizar: 'data-acao="atualizar"', 'novo-cadastro': 'data-acao="novo-cadastro"', incluir: 'data-acao="incluir"', busca: 'data-campo="busca"', contador: 'data-contador', selecao: '<SelecaoLoteBarra :selecao="selecao">' }
    const pos = barra.map((k) => b.indexOf(marca[k]))
    assert.ok(pos.every((x, k) => x > 0 && (k === 0 || x > pos[k - 1])), `${rel}: ${barra.join(' | ')}`)
    for (const btn of b.slice(0, b.indexOf('<PopoverPortal>') > 0 ? b.indexOf('<PopoverPortal>') : undefined).match(/<button\b[^>]*>/g)) {
      assert.match(btn, /class="btn btn-sm (btn-primary )?h-7 py-0"/, `${rel}: botão de 28px (12px/500): ${btn}`)
    }
    assert.match(b, /class="btn btn-sm btn-primary h-7 py-0"[^>]*data-acao="atualizar"[^>]*>\s*<RefreshCw class="size-4 mr-1"[^>]*\/> Atualizar/, `${rel}: Atualizar cheio, com o símbolo de hoje`)
    if (lote551 || lote552 || lote555) {
      let direita
      if (lote552) {
        // M-552: "+ Incluir" branco, à vista de todos (para quem não é administrador, desligado com a
        // dica); saiu o + Novo cadastro; à direita, a barra da peça da M-550, terminando na borda da
        // tabela (48rem).
        assert.match(b, /<button\s+type="button"\s+class="btn btn-sm h-7 py-0"\s+:disabled="!isAdmin"\s+:title="isAdmin \? undefined : 'Só administrador'"\s+data-acao="incluir"[^>]*>\s*<Plus class="size-4 mr-1" \/> Incluir/, `${rel}: + Incluir`)
        assert.doesNotMatch(b, /novo-cadastro|Novo cadastro/, `${rel}: saiu o + Novo cadastro`)
        direita = b.indexOf('<SelecaoLoteBarra :selecao="selecao" class="mr-[max(0px,calc(100%_-_48rem))]">')
        assert.ok(direita > b.indexOf('data-acao="incluir"'), `${rel}: a seleção à direita, depois dos botões`)
      } else if (lote555) {
        // M-555: "+ Incluir" branco, só de quem edita (como o + Novo cadastro de antes, que saiu); à
        // direita, só a barra da peça da M-550 (Selecionar todos | lixeira | contador), na largura da tela.
        assert.match(b, new RegExp(`<button v-if="${novo}" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir"[^>]*>\\s*<Plus class="size-4 mr-1" \\/> Incluir`), `${rel}: + Incluir só de quem pode`)
        assert.doesNotMatch(b, /data-acao="novo-cadastro"|\/> Novo cadastro|data-contador/, `${rel}: saiu o + Novo cadastro e o contador de antes`)
        direita = b.indexOf(marca.selecao)
      } else {
        // M-551: "+ Incluir" branco nas seis sub-abas de produtos (para quem não é administrador,
        // desligado com a dica); à direita, a barra da peça da M-550, terminando na borda da tabela
        // (48rem). M-551 + M-579: o mesmo "+ Incluir" nas sete sub-abas (abaComSelecao) e o + Novo
        // cadastro saiu de todas.
        assert.match(b, /<button\s+v-if="abaComSelecao"\s+type="button"\s+class="btn btn-sm h-7 py-0"\s+:disabled="!isAdmin"[\s\S]{0,120}data-acao="incluir"[^>]*>\s*<Plus class="size-4 mr-1" \/> Incluir/, `${rel}: + Incluir`)
        assert.equal((b.match(/data-acao="incluir"/g) || []).length, 1, `${rel}: um + Incluir só`)
        assert.doesNotMatch(t, /data-acao="novo-cadastro"/, `${rel}: saiu o + Novo cadastro`)
        direita = b.indexOf('<SelecaoLoteBarra v-if="selecao" :selecao="selecao" class="mr-[max(0px,calc(100%_-_48rem))]">')
        assert.ok(direita > b.indexOf('</PopoverRoot>'), `${rel}: a seleção à direita, depois dos botões`)
      }
      assert.doesNotMatch(b.slice(0, direita), /btn-ghost|<Button\b|ml-auto|justify-end/, `${rel}: os botões da esquerda`)
    } else if (incluir) {
      // M-543: "+ Incluir" branco (sem btn-primary), só de quem pode; à direita, só o grupo da seleção.
      assert.match(b, new RegExp(`<button v-if="${novo}" type="button" class="btn btn-sm h-7 py-0" data-acao="incluir"[^>]*>\\s*<Plus class="size-4 mr-1" \\/> Incluir`), `${rel}: + Incluir só de quem pode`)
      assert.doesNotMatch(b, /novo-cadastro|Novo cadastro/, `${rel}: saiu o + Novo cadastro`)
      const direita = b.indexOf('<div class="ml-auto mr-[max(0px,calc(100%_-_72rem))] flex items-center gap-2" data-selecao>')
      assert.ok(direita > b.indexOf('</PopoverRoot>'), `${rel}: a seleção à direita, depois dos botões`)
      assert.doesNotMatch(b.slice(0, direita), /btn-ghost|<Button\b|ml-auto|justify-end/, `${rel}: os botões da esquerda`)
      assert.equal((b.match(/ml-auto/g) || []).length, 1, `${rel}: só a seleção à direita`)
    } else {
      assert.match(b, new RegExp(`<button v-if="${novo}" class="btn btn-sm btn-primary h-7 py-0" data-acao="novo-cadastro"[^>]*>\\s*<Plus class="size-4 mr-1" \\/> Novo cadastro`), `${rel}: + Novo cadastro só de quem pode`)
      assert.doesNotMatch(b, /btn-ghost|<Button\b|ml-auto|justify-end/, `${rel}: tudo da esquerda`)
    }
    if (incluirVenda) {
      // M-579: o "+ Incluir" branco também na Categoria de venda (desligado com a dica para quem não é
      // administrador); juntas com a M-551, é o mesmo botão das sete sub-abas.
      assert.match(b, /<button\s+v-if="abaComSelecao"\s+type="button"\s+class="btn btn-sm h-7 py-0"\s+:disabled="!isAdmin"\s+:title="isAdmin \? undefined : 'Só administrador'"\s+data-acao="incluir"[^>]*>\s*<Plus class="size-4 mr-1" \/> Incluir/, `${rel}: + Incluir branco na Categoria de venda`)
      assert.match(descriptor.scriptSetup.content, /const abaComSelecao = computed\(\(\) => abaComLote\.value \|\| abaEhVenda\.value\)/, `${rel}: + Incluir também na Categoria de venda`)
      assert.ok(t.indexOf('<SelecaoLoteBarra v-if="abaEhVenda"') > t.indexOf('</PopoverRoot>'), `${rel}: a seleção à direita, depois dos botões`)
    }
    // O menu do Layout: preso no botão (sem âncora), alinhado à esquerda dele, sem sair da tela.
    assert.doesNotMatch(fonte, /PopoverAnchor/, `${rel}: sem âncora`)
    if (barra.includes('layout')) {
      assert.match(b, /<PopoverTrigger as-child>\s*<button\s+type="button"[\s\S]{0,300}data-acao="layout"/)
      assert.match(b, /<PopoverPortal>\s*<PopoverContent\s+side="bottom"\s+align="start"\s+:side-offset="4"\s+:collision-padding="8"\s+data-menu-layout\s+class="z-\[70\] max-w-\[calc\(100vw-16px\)\] max-h-\[var\(--reka-popover-content-available-height\)\] overflow-y-auto/, `${rel}: menu alinhado à esquerda, dentro da tela`)
    }
    // A moldura: 0,75px, raio 4px; a partir de 1024px rola por dentro (cabeçalho parado), até
    // 100vh − 340px (M-692: três fileiras; eram 290) e nunca menos de 240px; abaixo disso, a página
    // rola. Largura de antes.
    const cls = ['rounded', 'border-[0.75px]', 'overflow-x-auto', 'lg:overflow-auto', 'lg:max-h-[max(240px,calc(100vh-340px))]', ...(moldura ? [moldura] : [])].join(' ')
    const iMoldura = t.indexOf(`<div class="${cls}"`)
    assert.ok(iMoldura > 0, `${rel}: moldura ${cls}`)
    assert.ok(t.indexOf('<table', iMoldura) > iMoldura && t.indexOf('<table', iMoldura) - iMoldura < 200, `${rel}: a moldura em volta da tabela`)
    assert.match(t, /<thead class="sticky top-0 z-10">/, `${rel}: cabeçalho parado`)
    assert.doesNotMatch(t, /100vh-220px/, `${rel}: saiu a altura de antes`)
    // Nada que abre dentro da célula fica preso na rolagem: nenhum menu/lista solto (absolute,
    // Popover sem Portal) na tabela — dica é a do navegador (title), que a rolagem não corta.
    const tabela = t.slice(t.indexOf('<table'), t.indexOf('</table>'))
    assert.doesNotMatch(tabela, /\babsolute\b|<Popover|<Dropdown|<Tooltip|<select\b/, `${rel}: nada cortável dentro das células (nem na última linha)`)
    // Cores só pelo tema; nenhum texto novo cita o Bling.
    assert.doesNotMatch(b, /#[0-9a-fA-F]{3,6}\b|rgb\(|bg-(blue|yellow|amber|sky|indigo)-\d|text-white/, `${rel}: cores só pelo tema`)
    assert.doesNotMatch(fonte.split('\n').filter((l) => /M-413/.test(l)).join('\n'), /bling/i, `${rel}: sem citar o Bling`)
  }

  // ─────────────── 5) temas, Bling e o que NÃO muda
  {
    const topo = ler('components/CadastrosTopo.vue')
    assert.doesNotMatch(topo, /bling/i)
    assert.doesNotMatch(topo, /#[0-9a-fA-F]{3,6}\b|rgb\(|bg-(blue|yellow|amber)-\d|text-white|bg-primary/, 'o topo não pinta nada próprio')
    const css = ler('assets/css/globals.css')
    // Atualizar e + Novo cadastro (btn-primary) na cor do tema: no Amarelo e no Azul.
    assert.match(css, /\.btn-primary\s+\{ @apply bg-primary text-primary-foreground border-primary/)
    for (const tema of ['amarelo', 'azul']) {
      const bloco = new RegExp(`\\[data-tema="${tema}"\\] \\{[^}]*--primary: [^;]+;[^}]*--primary-foreground: [^;]+;`)
      assert.match(css, bloco, `${tema}: a cor do tema`)
    }
    for (const rel of ['components/PageHeader.vue', 'components/RouteTabs.vue', 'components/CadastrosSubAbas.vue', 'assets/css/globals.css']) {
      assert.doesNotMatch(ler(rel), /M-413/, `${rel}: não é deste pedido`)
    }
  }
  console.log('cadastros-topo-m413-sfc: ok')
})().catch((e) => { console.error(e); process.exit(1) })
