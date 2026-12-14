// Run from apps/web: node tests/tema-m241-cadastros-sfc.cjs
// M-241 (02/12/2026): Cadastros (todas as abas e sub-abas), NF (Cadastros e Faturamento NF) e
// Jurídico no padrão das tabelas e das abas do tema (classes comuns do globals.css, pedido da
// base do tema): abas em botão (.abas-padrao, .aba-padrao, .aba-ativa), tabelas com
// .tabela-padrao (cabeçalho e linha com o mouse na cor do tema, sem linha vertical, uma moldura
// só por fora), e na origem saem as classes próprias de aba e tabela que venceriam as comuns.
// Só visual: este teste olha o código (e o HTML do RouteTabs), não dados nem API.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript } = require('vue/compiler-sfc')

const ler = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const tpl = (rel) => parse(ler(rel)).descriptor.template.content
const transpile = (src, module = ts.ModuleKind.CommonJS) =>
  ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module, esModuleInterop: true } }).outputText

/** As tabelas de dados de um template: [{ abre, corpo, moldura }] (a moldura = a tag de quem a envolve). */
function tabelas(t) {
  const out = []
  let i = 0
  while ((i = t.indexOf('<table', i)) >= 0) {
    const fim = t.indexOf('</table>', i)
    const abre = t.slice(i, t.indexOf('>', i) + 1)
    // a moldura: a <div> mais perto, por fora, que tem borda (no Jurídico, o cartão em volta
    // da barra do nome e da rolagem)
    const divs = [...t.slice(0, i).matchAll(/<div\b[^>]*>/g)].map((m) => m[0]).slice(-3).reverse()
    const moldura = divs.find((d) => /\bborder\b|border-\[/.test(d)) || divs[0] || ''
    out.push({ abre, corpo: t.slice(i, fim), moldura })
    i = fim
  }
  return out
}

// ═══════════════════════════════════════════════ 1) RouteTabs (as duas barras) e CadastrosSubAbas
{
  const src = ler('components/RouteTabs.vue')
  const t = tpl('components/RouteTabs.vue')
  // M-692: `mesmoComUma` (só as fileiras de Cadastros) mostra a fileira com uma aba; sem ela, some com 0 ou 1.
  assert.match(t, /<nav\s+v-if="visible\.length > \(props\.mesmoComUma \? 0 : 1\)"/, 'some com 0 ou 1 aba, como antes')
  assert.match(t, /:class="classeNav"/)
  assert.match(t, /:class="classeAba\(t\)"/)
  assert.match(src, /\['abas-padrao max-w-full flex-nowrap overflow-x-auto', props\.sub \? undefined : 'sm:flex-wrap'\]/, 'fileira do padrão; a normal quebra de linha a partir do sm, como antes; a sub, não')
  assert.match(src, /if \(!props\.legado\) return \['aba-padrao shrink-0', \{ 'aba-ativa': isActive\(t\) \}\]/, 'a ativa na cor do tema')
  assert.match(t, /:aria-current="isActive\(t\) \? 'page' : undefined"/)
  assert.match(t, /<span v-if="temPonto\(t\)" class="inline-block size-2 rounded-full bg-red-500" aria-label="tem pendência" \/>/, 'o ponto vermelho fica')
  assert.doesNotMatch(t, /border-b|bg-muted|bg-background|shadow-sm|text-muted-foreground|gap-1|gap-4|rounded px-3|py-2\.5/, 'sem o fundo cinza, o sublinhado e o traço de antes no template')
  assert.match(src, /M-241 \(02\/12\/2026\)/)
  // `legado`: o App Uranyx (outra tela, NÃO MEXER) fica com o desenho de antes.
  assert.match(src, /defineProps<\{ tabs: RouteTab\[\]; sub\?: boolean; legado\?: boolean; mesmoComUma\?: boolean \}>\(\)/)
  for (const p of ['contas', 'catalogo', 'receitas', 'apps', 'fila', 'excecoes']) {
    assert.match(ler(`pages/app-uranyx/${p}.vue`), /<RouteTabs :tabs="TABS_APP_URANYX" legado \/>/, `app-uranyx/${p}: abas de antes`)
  }
  // O desenho de verdade: o HTML do RouteTabs com a aba Cadastros ativa (grupo) e a sub-barra.
  const nav = {}
  new Function('exports', 'require', transpile(ler('lib/navGroups.ts')))(nav, require)
  const { descriptor } = parse(src, { filename: 'RouteTabs.vue' })
  const script = compileScript(descriptor, { id: 'rt', inlineTemplate: true })
  const html = async (tabs, rota, sub = false, legado = false, mesmoComUma = false) => {
    const code = transpile(script.content.replace(/^import\s+\{[^}]*\}\s+from\s+'~\/lib\/navGroups'\s*$/m, ''))
    const mod = { exports: {} }
    const requerer = (n) => (n === 'vue' ? Vue : n === 'vue/server-renderer' ? require(n) : require(n))
    new Function('require', 'module', 'exports', 'allowedTabs', 'tabPontos', 'tabRoutes', 'useAuthStore', 'useRoute', 'useState', code)(
      requerer, mod, mod.exports, nav.allowedTabs, nav.tabPontos, nav.tabRoutes,
      () => ({ user: { role: 'admin', status: 'active', historico: true } }), () => ({ path: rota }), (k) => Vue.ref(k.endsWith('tarefas') ? 2 : 0))
    const app = Vue.createSSRApp({ render: () => Vue.h(mod.exports.default, { tabs, sub, legado, mesmoComUma }) })
    app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default?.()) })
    return renderToString(app)
  }
  return (async () => {
    const h = await html(nav.TABS_CADASTROS, '/cadastros/marcas')
    const abas = [...h.matchAll(/<a href="([^"]+)" class="([^"]+)"[^>]*>/g)].map((m) => ({ to: m[1], cls: m[2] }))
    assert.equal(abas.length, nav.TABS_CADASTROS.length, 'todas as abas do admin')
    for (const a of abas) assert.ok(a.cls.split(' ').includes('aba-padrao'), a.to)
    assert.deepEqual(abas.filter((a) => a.cls.includes('aba-ativa')).length, 1, 'só uma ativa')
    assert.match(h, /<nav aria-label="Seções desta área" class="abas-padrao max-w-full flex-nowrap overflow-x-auto sm:flex-wrap">/)
    const hs = await html(nav.TABS_INTEGRACOES, '/historico', true)
    assert.match(hs, /<nav aria-label="Seções dentro desta aba" class="abas-padrao max-w-full flex-nowrap overflow-x-auto">/, 'a sub: mesma fileira, sem quebrar')
    assert.match(hs, /href="\/historico" class="aba-padrao shrink-0 aba-ativa" aria-current="page"/)
    // 09/12/2026: Tarefas é a 3ª aba de Cadastros › Usuários (a fileira de dentro).
    const hc = await html(nav.TABS_USUARIOS, '/tarefas', true)
    assert.match(hc, /href="\/tarefas" class="aba-padrao shrink-0 aba-ativa"[^>]*>Tarefas <span class="inline-block size-2 rounded-full bg-red-500"/, 'ponto vermelho dentro da aba')
    // Configurações tem uma aba só. O visual legado continua em grupos com duas ou mais abas.
    assert.doesNotMatch(await html(nav.TABS_CONFIGURACOES, '/configuracoes'), /<nav/)
    // M-692: com `mesmoComUma`, a fileira de uma aba só aparece, no mesmo desenho (Conciliação ›
    // Centro de custo); os grupos de Cadastros, no desenho da primeira fileira.
    const conc = nav.TABS_CADASTROS_GRUPO.find((g) => g.label === 'Conciliação')
    const h1 = (await html(conc.abas, '/cadastros/centro-custo', false, false, true)).replace(/<!--[\s\S]*?-->/g, '')
    assert.match(h1, /<nav aria-label="Seções desta área" class="abas-padrao max-w-full flex-nowrap overflow-x-auto sm:flex-wrap"><a href="\/cadastros\/centro-custo" class="aba-padrao shrink-0 aba-ativa" aria-current="page">Centro de custo/)
    assert.doesNotMatch(await html(conc.abas, '/cadastros/centro-custo'), /<nav/, 'sem ela, como sempre')
    const hg = await html(nav.TABS_CADASTROS_GRUPO, '/cadastros/pedidos-situacao', false, false, true)
    assert.deepEqual([...hg.matchAll(/<a href="([^"]+)" class="([^"]+)"[^>]*>([^<]+)/g)].map((m) => [m[3].trim(), m[2].includes('aba-ativa')]),
      // M-755: sem o grupo Contas; o Atendimento aparecia pela aba E-mails.
      // M-857 (13/12/2026): a E-mails saiu; sem a chave `atendimento`, sem o grupo Atendimento.
      [['Conciliação', false], ['Estoque', false], ['Financeiro', false], ['Marketing', false], ['Pedidos', true], ['Venda', false]])
    const hu = await html(nav.TABS_INTEGRACOES, '/historico', false, true)
    assert.match(hu, /<nav aria-label="Seções desta área" class="flex max-w-full flex-nowrap overflow-x-auto gap-1 rounded-md bg-muted\/40 p-1 sm:w-fit sm:flex-wrap">/)
    assert.match(hu, /class="inline-flex shrink-0 items-center gap-1\.5 text-sm whitespace-nowrap transition-colors rounded px-3 py-2\.5 sm:py-1\.5 bg-background shadow-sm" aria-current="page"/)
    assert.doesNotMatch(hu, /aba-padrao|abas-padrao|aba-ativa/)
    const hus = await html(nav.TABS_INTEGRACOES, '/historico', true, true)
    assert.match(hus, /class="flex max-w-full flex-nowrap overflow-x-auto gap-4 border-b"/, 'legado + sub: a barra sublinhada de antes')
    assert.match(hus, /class="inline-flex shrink-0 items-center gap-1\.5 text-sm whitespace-nowrap transition-colors -mb-px border-b-2 px-1 py-2\.5 sm:py-1\.5 border-primary text-foreground font-medium" aria-current="page"/)
    resto()
  })().catch((e) => { console.error(e); process.exit(1) })
}

function resto() {
  // A segunda fileira de Cadastros continua sendo o RouteTabs (agora em botão). M-692: os 6 grupos e,
  // embaixo, a terceira (as abas do grupo aberto), também RouteTabs.
  assert.match(ler('components/CadastrosSubAbas.vue'), /<RouteTabs :tabs="TABS_CADASTROS_GRUPO" mesmo-com-uma aria-label="Sub-abas de Cadastros" data-subabas-cadastros \/>/)
  assert.match(ler('components/CadastrosSubAbas.vue'), /<RouteTabs\s+v-if="grupo\?\.abas"\s+:tabs="grupo\.abas"\s+mesmo-com-uma/)

  // ═══════════════════════════════════════════════ 2) fileiras próprias de abas → padrão
  const fileiras = {
    'pages/nf-cadastros.vue': /<div class="abas-padrao">\s*<button\s+v-for="t in abasVisiveis"\s+:key="t\.key"\s+class="aba-padrao"\s+:class="\{ 'aba-ativa': tab === t\.key \}"/,
    'pages/integrations.vue': /<div class="abas-padrao">\s*<button\s+class="aba-padrao"\s+:class="\{ 'aba-ativa': tab === 'integracoes' \}"[\s\S]*?class="aba-padrao"\s+:class="\{ 'aba-ativa': tab === 'automacoes' \}"/,
    'components/JuridicoPainel.vue': /<div class="abas-padrao flex-1 justify-center">[\s\S]*?class="aba-padrao"\s+:class="\{ 'aba-ativa': aba === t\.k \}"[\s\S]*?\{\{ t\.l \}\} <span>\{\{ contagemAba\[t\.k\] \|\| 0 \}\}<\/span>/,
    'pages/envios-threema.vue': /<nav class="abas-padrao" aria-label="Seções do Threema">[\s\S]*?class="aba-padrao"\s+:class="\{ 'aba-ativa': aba === k \}"/,
    'pages/historico.vue': /<div class="abas-padrao" role="tablist"[\s\S]*?class="aba-padrao"\s+:aria-selected="ver === o\[0\]"\s+:class="\{ 'aba-ativa': ver === o\[0\] \}"/,
  }
  for (const [rel, re] of Object.entries(fileiras)) {
    const t = tpl(rel)
    assert.match(t, re, `${rel}: abas do padrão`)
    const fileira = t.slice(t.indexOf('abas-padrao'), t.indexOf('</', t.indexOf('aba-padrao')))
    assert.doesNotMatch(fileira, /border-b-2|-mb-px|border-primary|text-muted-foreground/, `${rel}: sem o sublinhado de antes`)
  }

  // ═══════════════════════════════════════════════ 3) tabelas de dados → .tabela-padrao
  const telas = {
    'pages/cadastros/lojas.vue': 1,
    'pages/marcas.vue': 1,
    'pages/redes-sociais.vue': 1,
    'pages/cadastro-centro-custo.vue': 1,
    'pages/cadastro-pedidos-transicoes.vue': 1,
    'pages/cadastro-produtos.vue': 1,
    'pages/store-info.vue': 1,
    'pages/companies/index.vue': 1,
    'pages/imobilizado.vue': 1,
    'pages/nf-cadastros.vue': 3,
    'pages/nf-faturamento.vue': 2,
    'components/JuridicoPainel.vue': 1,
    'pages/envios-threema.vue': 1,
    'pages/sincronizacoes.vue': 1,
    'pages/alertas.vue': 1,
    'components/HistoricoEnviosThreema.vue': 1,
    'pages/historico.vue': 1,
  }
  for (const [rel, n] of Object.entries(telas)) {
    const t = tpl(rel)
    const tabs = tabelas(t).filter((x) => x.abre.includes('tabela-padrao'))
    assert.equal(tabs.length, n, `${rel}: ${n} tabela(s) no padrão`)
    for (const { abre, corpo, moldura } of tabs) {
      // uma moldura só, por fora (0,75px, raio 4px); a table sem borda/grade própria
      assert.match(moldura, /\brounded(-t)? border-\[0\.75px\]|\brounded border-\[0\.75px\]/, `${rel}: moldura de 0,75px: ${moldura}`)
      assert.doesNotMatch(moldura, /table-card|rounded-lg|rounded-md|rounded-xl/, `${rel}: moldura única, raio 4px: ${moldura}`)
      assert.doesNotMatch(abre, /\[&_t[hd]\]:border|\bborder\b(?!-collapse)/, `${rel}: sem grade na table: ${abre}`)
      const cab = corpo.slice(corpo.indexOf('<thead'), corpo.indexOf('</thead>'))
      assert.doesNotMatch(cab, /\buppercase\b|tracking-wide|bg-muted|bg-background|text-muted-foreground|font-semibold|font-medium|border-b|border-l/, `${rel}: cabeçalho sem letra, fundo, cinza nem borda próprios`)
      for (const td of corpo.match(/<td\b[^>]*>/g) || []) {
        if (/colspan|colSpan/.test(td)) continue // linha de uma célula só (grupo, "nenhum…"): fora
        assert.doesNotMatch(td, /border-border|\bborder-[lr]\b|border-l-|font-mono|font-medium|hover:bg-/, `${rel}: célula sem linha vertical, mono, negrito nem hover próprio: ${td}`)
      }
      for (const tr of corpo.match(/<tr\b[^>]*>/g) || []) {
        assert.doesNotMatch(tr, /hover:bg-|border-t\b|border-b\b/, `${rel}: linha sem hover nem traço próprios: ${tr}`)
      }
    }
  }
  // Envios Threema, Sincronizações e Histórico: a .table-card sai (a moldura fica).
  for (const rel of ['pages/envios-threema.vue', 'pages/sincronizacoes.vue', 'pages/historico.vue', 'components/HistoricoEnviosThreema.vue']) {
    assert.doesNotMatch(tpl(rel), /class="[^"]*\btable-card\b/, `${rel}: sem .table-card`)
  }
  // A regra .table-card do globals.css não muda (NÃO MEXER).
  assert.match(ler('assets/css/globals.css'), /\.table-card \{/)

  // ═══════════════════════════════════════════════ 4) itens próprios de cada tela
  {
    // Fixas opacas (pegam a cor da linha com o mouse): Empresa e Marca com fundo próprio, sem hover.
    const comp = tpl('pages/companies/index.vue')
    assert.match(comp, /<th class="px-3 py-2 sticky left-0 z-20">Empresa<\/th>/, 'Empresa sem maiúsculas digitadas, fundo da classe comum')
    assert.doesNotMatch(comp, />EMPRESA</)
    assert.match(comp, /class="px-3 py-2 sticky left-0 z-10 bg-background"/, 'a fixa segue opaca')
    assert.doesNotMatch(comp, /shadow-\[inset_0_-1px_0/, 'sem a sombra do cabeçalho')
    assert.equal((comp.match(/text-blue-600/g) || []).length, 0, 'links e ícone em text-primary')
    assert.match(comp, /font-sans text-primary hover:bg-accent/)
    assert.match(comp, /class="text-primary hover:underline" @click="verSenhaProxy\(\)"/)
    assert.match(comp, /class="text-primary hover:underline" @click="proxySenhaVista = null"/)
    assert.doesNotMatch(comp, /<h1\b/, 'M-417: o título é o do topo de Cadastros')
  }
  {
    const si = ler('pages/store-info.vue')
    assert.doesNotMatch(si, /bg-blue-600/, 'botões azuis fixos → cor do tema')
    // M-676: só o "fechar" do Horário (a janela da Restrição fecha no X e o "Incluir" é de 28px).
    assert.equal((si.match(/class="px-2 py-1 rounded bg-primary text-primary-foreground hover:bg-primary\/90"/g) || []).length, 1)
    assert.match(si, /<tr v-if="canEdit && showAdd" class="bg-blue-50\/40 dark:bg-blue-900\/10">/, 'a linha nova fica (azul)')
    // M-444: a linha-título do grupo ocupa as colunas à vista do Layout ▾.
    // M-445: com a letra da linha de grupo do padrão (11px, negrito, cinza).
    assert.match(si, /<tr class="bg-muted\/60">\s*<td :colspan="totalColunas" class="px-3 py-1\.5 text-left text-\[11px\] font-bold/, 'a linha-título do grupo fica (nas colunas à vista)')
    // Os cinco popovers da tabela (Tipo, UF/Restrição, Horário/Sábado, desde a 0544 os tipos
    // adicionais da Impressão e, desde a M-357, o Flex, de 16px) com a caixinha na cor do tema.
    // M-676: a janela da Restrição tem 2 grupos de caixinhas de 16px (Centro de custo e Estados).
    assert.equal((si.match(/type="checkbox"\s+class="accent-primary( size-4)?"/g) || []).length, 6, 'caixinhas dos popovers na cor do tema')
    // M-444: mais as 2 do Layout ▾ (colunas e valores do "Filtrar") e a do Banco (M-446), na cor do tema.
    assert.equal((si.match(/type="checkbox"\s+class="size-4 shrink-0 accent-primary"/g) || []).length, 3, 'caixinhas do Layout e do Banco na cor do tema')
    assert.equal((si.match(/type="checkbox"/g) || []).length, 9) // M-676: + Centro de custo
    // Faturador por tipo: 12px pretos (sem os 11px nem o rótulo cinza).
    assert.match(si, /class="whitespace-nowrap leading-tight"\s*>\s*<span>\{\{ DEPT_BADGE\[d\]\?\.label \|\| d \}\}:<\/span>/)
    assert.doesNotMatch(si, /text-\[11px\] leading-tight/)
  }
  // Textos compridos à esquerda: cabeçalho junto com o corpo, em todas as telas.
  for (const [rel, re] of [
    // M-472: um laço só, na ordem do Layout ▾; a largura e o lado de cada título estão na lista de colunas.
    // 09/12/2026: sem o Layout (tirado pelo grupo da pessoa), o título não arrasta.
    ['pages/store-info.vue', /<th v-for="c in colunasVisiveis" :key="c\.chave" class="px-2 py-2" :class="c\.th" :title="c\.dica" v-bind="doGrupo\.semLayout\.value \? \{\} : cabecalhoDaColuna\(c\.chave\)">\{\{ c\.rotulo \}\}<\/th>/],
    ['pages/companies/index.vue', /<th class="px-3 py-2 text-left">obs<\/th>/],
    ['pages/redes-sociais.vue', /v-for="col in MARCA_TEXT_COLS"\s+:key="col\.key"\s+class="px-2 py-2 text-left"/],
    ['pages/sincronizacoes.vue', /<th class="px-3 py-2\.5 text-left">Erro<\/th>/],
  ]) assert.match(tpl(rel), re, `${rel}: cabeçalho do texto comprido à esquerda`)
  const cadastro = ler('pages/nf-cadastros.vue')
  for (const rotulo of ['Observação', 'Regra']) {
    assert.match(cadastro, new RegExp(`rotulo: '${rotulo}', esquerda: true`), `Faturador: ${rotulo} à esquerda`)
  }
  for (const tabela of ['layoutEtq', 'layoutImp']) {
    assert.match(tpl('pages/nf-cadastros.vue'), new RegExp(`<th v-for="c in ${tabela}\\.visiveis"[^>]+:class="\\{ 'text-left': c\\.esquerda \\}"`))
  }
  assert.match(ler('pages/store-info.vue'), /rotulo: 'End\. Envio', th: 'w-32 text-left' \},\s*\{ chave: 'return_address', rotulo: 'End\. Devolução', th: 'w-32 text-left whitespace-nowrap' \},\s*\{ chave: 'flex_tag', rotulo: 'Flex', th: 'min-w-\[70px\] text-center' \},\s*\{ chave: 'observation', rotulo: 'Obs', th: 'min-w-\[160px\] text-left' \}/)
  {
    // Empresas: o campo de edição das colunas do centro escreve no centro (Empresa e obs à esquerda).
    const comp = tpl('pages/companies/index.vue')
    assert.equal((comp.match(/border-b border-blue-500( uppercase)? text-center"/g) || []).length, 8, 'UF, CNPJ, I.E., Apelido, Responsável, Operação, Contabilidade e IP')
  }
  {
    // Alertas: Marcar todas · Limpar na cor do tema, como em Cadastros.
    const al = tpl('pages/alertas.vue')
    assert.equal((al.match(/class="text-primary hover:underline"/g) || []).length, 6)
    assert.doesNotMatch(al, /text-blue-700|dark:text-blue-300/)
  }
  for (const rel of ['pages/cadastro-produtos.vue', 'pages/cadastro-pedidos-transicoes.vue']) {
    const s = ler(rel)
    assert.match(s, /:class="\{ 'border-primary bg-primary text-primary-foreground hover:bg-primary\/90 hover:text-primary-foreground': filtroLigado \}"/, `${rel}: filtro ligado cheio`)
    assert.doesNotMatch(s, /border-blue-400|rgb\(36,99,235\)/, `${rel}: sem os azuis fixos`)
    assert.equal((s.match(/class="text-primary hover:underline"/g) || []).length, 2, `${rel}: Marcar todas · Limpar na cor do tema`)
  }
  {
    const jp = tpl('components/JuridicoPainel.vue')
    assert.match(jp, /<h1 class="text-\[22px\] font-semibold tracking-\[-0\.55px\]">Jurídico<\/h1>/)
    assert.match(jp, /<div class="nome-tabela relative flex items-center rounded-t px-3 py-1\.5">\s*<span>Processos — uma linha por processo<\/span>\s*<span class="absolute right-3 hidden text-\[11px\] font-normal 2xl:block">clique na linha abre o processo<\/span>/)
    assert.doesNotMatch(jp, /bg-\[#1f3a5f\] px-3 py-1\.5 text-xs/, 'a barra azul-escura do nome saiu (a da janela fica)')
    assert.match(jp, /:aria-selected="aberto\?\.id === p\.id \? 'true' : undefined"/, 'a linha aberta fica sem a cor do mouse')
    assert.match(jp, /<th class="py-1 pl-4 pr-1\.5" title="Quem entra com o processo">Autor<\/th>/, '16px à esquerda em Autor')
    assert.match(jp, /<th class="py-1 pl-4 pr-1\.5">Assunto<\/th>/, '16px à esquerda em Assunto')
    assert.match(jp, /<td class="pl-4 pr-1\.5">/)
    assert.match(jp, /<td class="truncate pl-4 pr-1\.5" :title="p\.assunto \|\| ''">/)
    assert.match(jp, /<col class="w-\[140px\]">[\s\S]*<col class="w-\[142px\]">/, 'Autor e Assunto com os 10px a mais (nada cortado)')
    // M-567: a caixinha de seleção na 1ª coluna (32px) — a tabela cresce o mesmo tanto.
    assert.match(jp, /min-w-\[1396px\]/)
    assert.match(jp, /<th class="px-1\.5 py-1 text-left">Última movimentação<\/th>/, 'texto comprido à esquerda')
    assert.doesNotMatch(jp.slice(jp.indexOf('<table'), jp.indexOf('</table>')), /text-\[10\.5px\]|text-\[11\.5px\]/, '2ª linha 12px como a 1ª')
    // filtros, cartões e rodapé do Jurídico ficam
    assert.match(jp, /<div class="border-t px-3 py-1\.5 text-center text-\[11px\] text-muted-foreground">Data = quando foi encaminhado/)
  }
  for (const [rel, h1] of [
    ['pages/nf-cadastros.vue', 'Faturador'],
    ['pages/nf-faturamento.vue', 'Faturamento NF'],
  ]) {
    assert.match(tpl(rel), new RegExp(`<h1 class="text-\\[22px\\] font-semibold tracking-\\[-0\\.55px\\]">${h1}</h1>`), `${rel}: título 22px/600`)
  }
  {
    const nf = tpl('pages/nf-faturamento.vue')
    assert.equal((nf.match(/type="checkbox"\s+class="accent-primary"/g) || []).length, 2, 'caixinhas na cor do tema')
  }
  {
    const et = ler('pages/envios-threema.vue')
    assert.doesNotMatch(et, /box-shadow: inset 1px 0 0|linear-gradient/, 'Ações fixa: sem o traço do lado, fundo em cor (o mouse pinta)')
    assert.match(et, /\.coluna-acoes \{[^}]*background-color: hsl\(var\(--card\)\);/)
    // só na tela: no papel o cabeçalho inteiro sai branco (a regra de impressão da base vence)
    assert.match(et, /@media screen \{\s*thead \.coluna-acoes \{\s*background-color: hsl\(var\(--tema-cabecalho\)\);\s*\}\s*\}/)
    assert.equal((et.match(/thead \.coluna-acoes/g) || []).length, 1)
  }
  // Os arquivos da base do tema não são mexidos aqui.
  for (const rel of ['assets/css/globals.css', 'tailwind.config.ts', 'components/AppTopbar.vue', 'components/AppSidebar.vue', 'layouts/default.vue']) {
    assert.doesNotMatch(ler(rel), /M-241/, `${rel} não é deste pedido`)
  }
  console.log('tema-m241-cadastros-sfc: ok')
}
