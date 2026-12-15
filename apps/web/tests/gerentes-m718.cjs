// node tests/gerentes-m718.cjs — M-718 (10/12/2026, Prévia 132): Estoque › Gerente (Tarefas e Resumo) igual
// à Vendas, com a lista PRÓPRIA do Estoque. O DaVinci ERP mostra a página /gerente?area=estoque num quadro
// (apps/api/app/erp_local/static/gerente.js; o teste do ERP é apps/api/erp_local_tests/gerente-m718.cjs).
// Aqui, o lado do DaVinci:
//  · lib/gerentes.ts: quem vê (a mesma regra da Vendas › Gerente), as frases da lista vazia e os centros;
//  · components/GerenteArea.vue (Vue SSR): as sub-abas Tarefas | Resumo e os mesmos PrecosTarefas e
//    PrecosResumo da Vendas com area="estoque" e as frases;
//  · pages/gerente.vue sem o layout, app.vue sem o aviso de tarefa dentro do quadro;
//  · components/ErpTelas.vue: o link do sino (/erp-produtos?gerente=resumo) chega ao quadro do Estoque.
// M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — em todas as áreas, sem caixinha nenhuma (a
// "Estoque — aba Gerente" saiu do cadastro de grupos); o GerenteArea ganhou a sub-aba Chamados (as origens da área,
// tests/gerentes-so-admin-m823.cjs). M-825: + a área 'juridico'.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileScript, compileTemplate } = require('vue/compiler-sfc')

const web = (rel) => fs.readFileSync(path.resolve(__dirname, '..', rel), 'utf8')
const transpile = (source) => {
  const out = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
    reportDiagnostics: true,
  })
  assert.deepEqual(out.diagnostics, [])
  return out.outputText
}
function modulo(rel) {
  const mod = { exports: {} }
  new Function('module', 'exports', 'require', transpile(web(rel)))(mod, mod.exports, (n) => (n === 'vue' ? Vue : require(n)))
  return mod.exports
}
const sfc = (rel) => {
  const filename = path.resolve(__dirname, '..', rel)
  const { descriptor, errors } = parse(web(rel), { filename })
  assert.deepEqual(errors, [], rel)
  return { descriptor, filename }
}
const semComentarios = (s) => s.replace(/<!--[\s\S]*?-->/g, '')

async function principal() {
  // ------------------------------------------------ lib/gerentes.ts
  const G = modulo('lib/gerentes.ts')
  assert.equal(G.ehAreaGerente('estoque'), true)
  // (M-722, M-724, M-730 e M-728: Marketing, Pedidos, Atendimento e Contas ganharam o Gerente; M-801:
  // Valuation e Compras; M-825: o Jurídico.)
  assert.equal(G.ehAreaGerente('juridico'), true)
  for (const v of ['vendas', 'financeiro', 'COMPRAS', 'ESTOQUE', '', null, undefined, 'toString', '__proto__']) assert.equal(G.ehAreaGerente(v), false, String(v))

  // Quem vê (decisão do Eduardo, 10/12/2026: "quem já vê a tela"; 12/12/2026: só com a caixinha "Estoque — aba
  // Gerente"). M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — nem o ERP inteiro (`erp`), nem quem abre o
  // Estoque com a caixinha (que saiu do cadastro de grupos) veem mais. Os casos de antes ficam, todos sem o Gerente.
  const p = (extra = {}, role = 'user') => ({ role, permissions: {}, ...extra })
  const vendas = { tabela_precos: { view: true }, tabela_precos_tarefas: { view: true } }
  const caixinha = { estoque_gerente: { view: true } }
  const casos = [
    [null, [false, false, false]],
    [p({}, 'admin'), [true, true, true]],
    [p({}), [false, false, false]],
    [p({ permissions: vendas }), [false, false, false]],
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até aqui, o ERP inteiro via).
    [p({ erp: true }), [false, false, false]],
    // Eduardo 12/12: abrir o Estoque sem a caixinha não basta (até 12/12, bastava).
    [p({ erp_movimentacao: true }), [false, false, false]],
    [p({ erp_produtos: true }), [false, false, false]],
    [p({ erp_movimentacao: true, permissions: { controle_estoque: { view: true }, estoque_gerente: { view: false } } }), [false, false, false]],
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — com a caixinha também não (até aqui, via).
    [p({ erp_movimentacao: true, permissions: caixinha }), [false, false, false]],
    [p({ erp_produtos: true, permissions: caixinha }), [false, false, false]],
    [p({ erp: true, erp_movimentacao: true, permissions: { ...caixinha, ...vendas } }), [false, false, false]],
    // A caixinha sem abrir o Estoque (só o Pedidos de consulta, ou nada): não.
    [p({ permissions: caixinha }), [false, false, false]],
    [p({ erp_pedidos: true, permissions: caixinha }), [false, false, false]],
    [p({ erp_pedidos: true }), [false, false, false]],
    [p({ erp_movimentacao: 'sim', erp: 1 }), [false, false, false]],
    // Formato torto (só por gravação direta no banco) não vale.
    [p({ erp_movimentacao: true, permissions: { estoque_gerente: { view: 'true' } } }), [false, false, false]],
    [p({ erp_movimentacao: true, permissions: { estoque_gerente: true } }), [false, false, false]],
    [p({ permissions: { controle_estoque: { view: true }, estoque_produtos: { view: true } } }), [false, false, false]],
  ]
  // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador; as regras por área saíram da lib.
  for (const fora of ['GERENTE_DO_ESTOQUE', 'veOGerenteDoEstoque', 'veOsPedidos', 'veAConciliacao', 'veAMarketing', 'veOAtendimento', 'veACompras']) {
    assert.equal(G[fora], undefined, `${fora} saiu`)
  }
  for (const [pessoa, [tarefas, resumo, gerente]] of casos) {
    const nome = JSON.stringify(pessoa)
    assert.equal(G.podeVerTarefas(pessoa, 'estoque'), tarefas, `tarefas ${nome}`)
    assert.equal(G.podeVerResumo(pessoa, 'estoque'), resumo, `resumo ${nome}`)
    assert.equal(G.podeVerGerente(pessoa, 'estoque'), gerente, `gerente ${nome}`)
  }

  // As frases do pedido (item 4).
  assert.equal(G.fraseTarefasVazia('estoque'), 'Nenhuma tarefa do Estoque ainda. Use Incluir para criar a primeira.')
  assert.equal(G.fraseResumoVazio('estoque'), 'Nenhuma linha. O resumo aparece quando as tarefas do Estoque forem feitas.')

  // Os centros: as raízes ativas, sem o Catálogo, em A–Z pelo nome (a conta da Vendas); sem nada, a reserva.
  const seg = (id, name, slug, o = {}) => ({ id, parent_id: null, name, slug, active: true, ...o })
  assert.deepEqual(G.centrosDasRaizes([
    seg('m', 'Mala', 'mala'), seg('c', 'Celular', 'celular'), seg('x', 'Catálogo', 'catalogo'),
    seg('b', 'Brinquedos', 'brinquedos'), seg('e', 'Eletro', 'eletro'), seg('v', 'Velho', 'velho', { active: false }),
    seg('f', 'Regular', 'regular', { parent_id: 'c' }), seg('a', 'Ácaro', 'acaro'),
  ]), [
    { slug: 'acaro', nome: 'Ácaro', segmentId: 'a' },
    { slug: 'brinquedos', nome: 'Brinquedos', segmentId: 'b' },
    { slug: 'celular', nome: 'Celular', segmentId: 'c' },
    { slug: 'eletro', nome: 'Eletro', segmentId: 'e' },
    { slug: 'mala', nome: 'Mala', segmentId: 'm' },
  ])
  const reserva = [
    { slug: 'celular', nome: 'Celular', segmentId: '' },
    { slug: 'eletro', nome: 'Eletro', segmentId: '' },
    { slug: 'mala', nome: 'Mala', segmentId: '' },
  ]
  assert.deepEqual(G.centrosDasRaizes([]), reserva)
  assert.deepEqual(G.centrosDasRaizes(null), reserva)
  const r1 = G.centrosDasRaizes([])
  r1[0].nome = 'mexido'
  assert.equal(G.centrosDasRaizes([])[0].nome, 'Celular', 'a reserva não é mexida por quem usa')

  // A Vendas lê os centros do mesmo jeito (os dois lugares têm de andar juntos).
  const tab = web('pages/pricing/[tab].vue')
  assert.match(tab, /const DEPTS_FORA_DA_BARRA = new Set\(\['catalogo'\]\)/)
  assert.match(tab, /\.filter\(\(r\) => r\.parent_id === null && r\.active && !DEPTS_FORA_DA_BARRA\.has\(r\.slug\)\)\n\s*\.sort\(\(a, b\) => a\.name\.localeCompare\(b\.name, 'pt-BR'\)\)/)

  // ------------------------------------------------ components/GerenteArea.vue (Vue SSR)
  {
    const { descriptor, filename } = sfc('components/GerenteArea.vue')
    const script = compileScript(descriptor, { id: 'gerente-area', inlineTemplate: false })
    const tpl = compileTemplate({ source: descriptor.template.content, filename, id: 'gerente-area', compilerOptions: { bindingMetadata: script.bindings } })
    assert.deepEqual(tpl.errors, [])
    const tmod = { exports: {} }
    new Function('exports', 'require', transpile(tpl.code))(tmod.exports, (n) => (n === 'vue' ? Vue : require(n)))
    const smod = { exports: {} }
    const centros = Vue.ref([{ slug: 'celular', nome: 'Celular', segmentId: 's1' }])
    let usuario = null
    // M-722: o que cada montagem pediu ao useCentrosDasTarefas (a Marketing não lê /api/segments).
    const lerCentros = []
    new Function('module', 'exports', 'require', 'useAuthStore', 'useCentrosDasTarefas', transpile(script.content))(
      smod, smod.exports, (n) => (n === 'vue' ? Vue : n === '~/lib/gerentes' ? G : require(n)),
      () => ({ user: usuario }), (ler) => { lerCentros.push(ler); return centros },
    )
    const Componente = { ...smod.exports.default, render: tmod.exports.render }
    const stub = (qual) => Vue.defineComponent({
      props: ['area', 'departamentos', 'vazio'],
      setup: (props) => () => Vue.h('div', { 'data-stub': qual, 'data-props': JSON.stringify(props) }),
    })
    // M-823: a sub-aba Chamados monta o ChamadosPainel (dublê: as props que recebeu).
    const chamados = Vue.defineComponent({
      props: ['origens', 'modo', 'origensAbrir'],
      setup: (props) => () => Vue.h('div', { 'data-stub': 'chamados', 'data-props': JSON.stringify(props) }),
    })
    async function montar(pessoa, props) {
      usuario = pessoa
      const app = Vue.createSSRApp({ render: () => Vue.h(Componente, props) })
      app.component('PrecosTarefas', stub('tarefas'))
      app.component('PrecosResumo', stub('resumo'))
      app.component('ChamadosPainel', chamados)
      const html = semComentarios(await renderToString(app))
      const sub = [...html.matchAll(/<button[^>]*class="aba-padrao( aba-ativa)?"[^>]*>\s*([^<]*?)\s*<\/button>/g)].map((m) => [m[2], !!m[1]])
      const st = /<div data-stub="(\w+)" data-props="([^"]*)"/.exec(html)
      const props2 = st ? JSON.parse(st[2].replace(/&quot;/g, '"')) : null
      return { html, sub, stub: st?.[1] ?? null, props: props2 }
    }
    const admin = { role: 'admin', permissions: {} }
    await montar(admin, { area: 'marketing' })
    assert.deepEqual(lerCentros, [false], 'M-722: a Marketing (sem centro) não lê os centros')
    let r = await montar(admin, { area: 'estoque' })
    assert.deepEqual(lerCentros, [false, true])
    assert.match(r.html, /data-gerente data-area="estoque"/)
    // M-823: + a sub-aba Chamados depois do Resumo (o Estoque está no mapa das origens).
    assert.deepEqual(r.sub, [['Tarefas', true], ['Resumo', false], ['Chamados', false]], 'Tarefas | Resumo | Chamados; abre em Tarefas')
    assert.equal(r.stub, 'tarefas')
    assert.deepEqual(r.props, {
      area: 'estoque',
      departamentos: [{ slug: 'celular', nome: 'Celular', segmentId: 's1' }],
      vazio: 'Nenhuma tarefa do Estoque ainda. Use Incluir para criar a primeira.',
    })
    r = await montar(admin, { area: 'estoque', aba: 'resumo' })
    assert.deepEqual(r.sub, [['Tarefas', false], ['Resumo', true], ['Chamados', false]], 'o sino abre no Resumo')
    assert.equal(r.stub, 'resumo')
    assert.deepEqual(r.props, {
      area: 'estoque',
      departamentos: [{ slug: 'celular', nome: 'Celular', segmentId: 's1' }],
      vazio: 'Nenhuma linha. O resumo aparece quando as tarefas do Estoque forem feitas.',
    })
    // M-823: a sub-aba Chamados (?aba=chamados): o ChamadosPainel com as origens do Estoque.
    r = await montar(admin, { area: 'estoque', aba: 'chamados' })
    assert.deepEqual(r.sub, [['Tarefas', false], ['Resumo', false], ['Chamados', true]])
    assert.equal(r.stub, 'chamados')
    assert.deepEqual(r.props, { origens: ['estoque'], modo: 'gerente', origensAbrir: ['estoque'] })
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador — quem abre o Estoque (a Movimentação) e tem a
    // caixinha do grupo não vê mais (até aqui, via as duas sub-abas): o aviso, sem lista.
    r = await montar({ role: 'user', permissions: { estoque_gerente: { view: true } }, erp_movimentacao: true }, { area: 'estoque', aba: 'resumo' })
    assert.deepEqual(r.sub, [])
    assert.equal(r.stub, null)
    assert.match(r.html, /data-gerente-sem-acesso[^>]*>Sem acesso ao Gerente\.</)
    // Nem o ERP inteiro de quem não é administrador, nem pelo endereço da sub-aba Chamados.
    r = await montar({ role: 'user', permissions: {}, erp: true }, { area: 'estoque', aba: 'chamados' })
    assert.deepEqual(r.sub, [])
    assert.equal(r.stub, null)
    // Eduardo 12/12: sem a caixinha, o aviso, sem lista (nem pelo endereço /gerente?area=estoque).
    r = await montar({ role: 'user', permissions: { controle_estoque: { view: true } }, erp_movimentacao: true }, { area: 'estoque', aba: 'resumo' })
    assert.deepEqual(r.sub, [])
    assert.equal(r.stub, null)
    assert.match(r.html, /data-gerente-sem-acesso[^>]*>Sem acesso ao Gerente\.</)
    // Quem vê só a Vendas: o aviso, sem lista (o Gerente do Estoque é de quem abre o Estoque).
    r = await montar({ role: 'user', permissions: { tabela_precos: { view: true }, tabela_precos_tarefas: { view: true } } }, { area: 'estoque' })
    assert.deepEqual(r.sub, [])
    assert.equal(r.stub, null)
    // Nada: o aviso, sem lista.
    r = await montar({ role: 'user', permissions: {} }, { area: 'estoque', aba: 'resumo' })
    assert.deepEqual(r.sub, [])
    assert.equal(r.stub, null)
    assert.match(r.html, /data-gerente-sem-acesso[^>]*>Sem acesso ao Gerente\.</)
    r = await montar(null, { area: 'estoque' })
    assert.equal(r.stub, null)

    // M-728: a Contas também não lê os centros (o Centro de custo dela é o do cadastro de centros).
    // O GerenteArea escreve as áreas por extenso: têm de bater com AREAS_SEM_CENTRO_WEB da lib.
    // M-801: + a Valuation e a Compras. M-825: + o Jurídico.
    assert.deepEqual([...G.AREAS_SEM_CENTRO_WEB], ['marketing', 'contas', 'valuation', 'compras', 'juridico'])
    for (const area of Object.keys(G.REGRAS_GERENTE)) {
      lerCentros.length = 0
      await montar(admin, { area })
      assert.deepEqual(lerCentros, [!G.AREAS_SEM_CENTRO_WEB.includes(area)], `lerCentros ${area}`)
    }
    // M-830 (13/12/2026): + a Chamados (com centro, como a Pedidos; sem a sub-aba Chamados).
    assert.deepEqual(Object.keys(G.REGRAS_GERENTE), ['estoque', 'pedidos', 'conciliacao', 'marketing', 'atendimento', 'contas', 'valuation', 'compras', 'juridico', 'chamados'])
    // M-823: a sub-aba Chamados em cada área — só nas do mapa (a Compras e a Valuation não têm).
    for (const area of Object.keys(G.REGRAS_GERENTE)) {
      const sub = (await montar(admin, { area })).sub.map(([n]) => n)
      // Marco 14/12/2026: só o Gerente da Chamados tem a sub-aba "Casos", na frente.
      const esperado = G.temChamados(area) ? ['Tarefas', 'Resumo', 'Chamados'] : ['Tarefas', 'Resumo']
      assert.deepEqual(sub, area === 'chamados' ? ['Casos', ...esperado] : esperado, `sub-abas ${area}`)
    }

    // As sub-abas mudam só a tela (sem rota) e usam os mesmos botões da Vendas.
    const fonte = semComentarios(descriptor.template.content)
    assert.match(fonte, /data-subaba-tarefas\n\s*@click="escolhida = 'tarefas'"/)
    assert.match(fonte, /data-subaba-resumo\n\s*@click="escolhida = 'resumo'"/)
    assert.match(fonte, /data-subaba-chamados\n\s*@click="escolhida = 'chamados'"/)
  }

  // ------------------------------------------------ PrecosTarefas / PrecosResumo: a área nas rotas
  {
    const t = web('components/PrecosTarefas.vue')
    assert.match(t, /const areaDaTela = props\.area && props\.area !== 'vendas' \? props\.area : ''/)
    assert.match(t, /api<Tarefa\[\]>\(comArea\(`\/api\/pricing\/tarefas\$\{qsLista\}`\)\)/)
    assert.match(t, /api<Opcoes>\(comArea\(`\/api\/pricing\/tarefas\/opcoes\$\{consultaDepartamento\(d\)\}`\)\)/)
    assert.match(t, /PREFIXO_GUARDADO = areaDaTela \? `gerente\.\$\{areaDaTela\}\.tarefas` : 'precos\.tarefas'/)
    // A tarefa nova nasce na área da tela (sem a área, a Vendas, como antes).
    assert.match(t, /if \(areaDaTela\) corpo\.area = areaDaTela\n(?:\s*\/\/[^\n]*\n|\s*if \(temDiaDaSemana[^\n]*\n)*\s*const criada = await api<Tarefa>\('\/api\/pricing\/tarefas', \{ method: 'POST', body: corpo \}\)/)
    const r = web('components/PrecosResumo.vue')
    assert.match(r, /if \(areaDaTela\) qs\.set\('area', areaDaTela\)/)
    assert.match(r, /PREFIXO_GUARDADO = areaDaTela \? `gerente\.\$\{areaDaTela\}\.resumo` : 'precos\.resumo'/)
    // A Vendas continua sem a área (os mesmos endereços e o mesmo Layout guardado de antes).
    assert.match(web('pages/pricing/[tab].vue'), /<PrecosTarefas :departamentos="departamentosDasTarefas" \/>/)
    assert.match(web('pages/pricing/[tab].vue'), /<PrecosResumo :departamentos="departamentosDasTarefas" \/>/)
  }

  // ------------------------------------------------ pages/gerente.vue e app.vue
  {
    const { descriptor } = sfc('pages/gerente.vue')
    const s = descriptor.scriptSetup.content
    assert.match(s, /definePageMeta\(\{ layout: false \}\)/, 'sem o menu e sem a moldura do ERP (que abriria o ERP dentro do ERP)')
    assert.match(s, /const area = computed\(\(\) => \(ehAreaGerente\(route\.query\.area\) \? route\.query\.area : null\)\)/)
    const t = semComentarios(descriptor.template.content)
    assert.match(t, /<GerenteArea v-if="area" :area="area" :aba="aba" \/>/)
    assert.match(t, /<p v-else[^>]*>Área inválida\.<\/p>/)

    const app = sfc('app.vue').descriptor
    assert.match(semComentarios(app.template.content), /<TarefaNotification v-if="!paginaEmbutida" \/>/)
    const m = /const paginaEmbutida = computed\(\(\) => (route\.path[^\n]*)\)\n/.exec(app.scriptSetup.content)
    assert.ok(m)
    const embutida = new Function('route', `return ${m[1]}`)
    assert.equal(embutida({ path: '/gerente' }), true)
    assert.equal(embutida({ path: '/gerente/' }), true)
    for (const p of ['/', '/pricing/tarefas', '/erp-produtos', '/gerentes', '/x/gerente']) assert.equal(embutida({ path: p }), false, p)
  }

  // ------------------------------------------------ ErpTelas: o link do sino chega ao quadro do Estoque
  {
    const filename = path.join(__dirname, '../components/ErpTelas.vue')
    const { descriptor, errors } = parse(web('components/ErpTelas.vue'), { filename })
    assert.deepEqual(errors, [])
    compileScript(descriptor, { id: 'erp-gerente' })
    function montar(rota, quadroCarregado) {
      const enviados = []
      const navegacoes = []
      const win = { location: { origin: 'https://app.exemplo.test' }, addEventListener() {}, removeEventListener() {} }
      const corpo = new Function('ref', 'computed', 'watch', 'onMounted', 'onBeforeUnmount', 'useRoute', 'useAuthStore',
        'navigateTo', 'useApi', 'useToasts', 'window', 'useTelaErpProdutos', 'telaDasMarcas', 'MutationObserver',
        transpile(descriptor.scriptSetup.content.replace(/^import .*$/gm, '')) + '\nreturn { abertas, quadros, origem, gerenteInicial }')
      // O quadro já carregado existe ANTES da mudança de endereço (o watch não é imediato para ele).
      const m = corpo(Vue.ref, Vue.computed, Vue.watch, () => {}, () => {}, () => rota, () => ({ user: { erp: true } }),
        (...a) => navegacoes.push(a), () => ({ api: async () => ({}) }), () => ({ error() {} }), win,
        () => Vue.ref('lista'), () => 'lista', class {})
      if (quadroCarregado) m.quadros['/erp-produtos'] = { contentWindow: { postMessage: (...a) => enviados.push(a) } }
      return { m, enviados, navegacoes }
    }
    // 1ª visita ao Estoque pelo sino: o quadro nasce com o ?gerente= e o DaVinci tira o ?gerente= do endereço.
    let rota = Vue.reactive({ path: '/erp-produtos', query: { gerente: 'resumo', outro: '1' }, hash: '' })
    let r = montar(rota, false)
    assert.equal(r.m.origem('/erp-produtos'), '/erp?embed=1&gerente=resumo#products')
    assert.deepEqual(r.enviados, [])
    assert.deepEqual(r.navegacoes, [[{ path: '/erp-produtos', query: { outro: '1' }, hash: '' }, { replace: true }]])
    assert.equal(r.m.origem('/erp-pedidos'), '/erp?embed=1#orders/store', 'o Pedidos não muda')

    // Com o quadro do Estoque já carregado: a mensagem, para o ERP abrir a aba (gerente.js confere quem vê).
    rota = Vue.reactive({ path: '/erp-produtos', query: {}, hash: '' })
    r = montar(rota, true)
    assert.equal(r.m.origem('/erp-produtos'), '/erp?embed=1#products', 'sem o sino, o Estoque de sempre')
    rota.query = { gerente: 'resumo' }
    await Vue.nextTick()
    assert.deepEqual(r.enviados, [[{ tipo: 'erp-abrir-gerente', aba: 'resumo' }, 'https://app.exemplo.test']])
    assert.equal(r.m.gerenteInicial.value, '', 'o endereço do quadro não muda (não recarrega)')
    assert.equal(r.navegacoes.length, 1)
    // Valor estranho, ou fora das telas do ERP: nada. (M-724: a Pedidos tem o dela,
    // tests/erp-pedidos-gerente-m724.cjs.)
    rota.query = { gerente: '<b>x</b>' }
    await Vue.nextTick()
    rota.path = '/vendas'
    rota.query = { gerente: 'resumo' }
    await Vue.nextTick()
    assert.equal(r.enviados.length, 1)
    assert.equal(r.navegacoes.length, 1)
  }

  // ------------------------------------------------ o link do sino (API) bate com a moldura
  const servico = fs.readFileSync(path.resolve(__dirname, '../../api/app/services/gerentes.py'), 'utf8')
  assert.match(servico, /AREA_ESTOQUE: "\/erp-produtos\?gerente=resumo"/)

  // ------------------------------------------------ middleware/auth.global.ts
  // O operador de estoque (tag, sem outra permissão) fica preso às telas dele. Até 12/12 a /gerente (o quadro do
  // Gerente DENTRO do Estoque) passava para quem abria o Estoque com a caixinha. M-823 (Eduardo 12/12/2026): o Gerente
  // é só do administrador — a exceção saiu: a /gerente leva quem não é administrador à tela dele, com ou sem a caixinha.
  {
    const global = (u, rota) => {
      const params = {
        defineNuxtRouteMiddleware: (f) => f,
        useAuthStore: () => ({ user: u, fetched: true, isAuthenticated: !!u, fetchMe: async () => {} }),
        useRequestURL: () => new URL('https://app.hadken.com/'),
        navigateTo: (to) => ({ para: to }),
      }
      const exp = {}
      const nomes = Object.keys(params)
      new Function('exports', 'require', ...nomes, transpile(web('middleware/auth.global.ts')))(exp, require, ...nomes.map((n) => params[n]))
      // Como o Nuxt entrega a rota: o caminho e o ?area= separados (o quadro do ERP é /gerente?area=estoque&aba=…).
      const url = new URL(rota, 'https://local.test')
      return exp.default({ path: url.pathname, query: Object.fromEntries(url.searchParams), fullPath: rota })
    }
    // A caixinha "Estoque — aba Gerente" (permissions.estoque_gerente) gravada de antes continua não tirando a pessoa
    // das telas dela (como a estoque_produtos), mas não abre mais o quadro.
    const QUADRO = '/gerente?area=estoque&aba=tarefas'
    const caixinha = { estoque_gerente: { view: true } }
    const operador = { status: 'active', role: 'user', stock_tags: ['pi'], permissions: { controle_estoque: { view: true }, ...caixinha }, erp_movimentacao: true }
    const soProdutos = { status: 'active', role: 'user', stock_tags: ['pi'], permissions: { estoque_produtos: { view: true }, ...caixinha }, erp_produtos: true }
    const semEstoque = { status: 'active', role: 'user', stock_tags: ['pi'], permissions: { controle_estoque: { view: true }, ...caixinha } }
    const semCaixinha = { status: 'active', role: 'user', stock_tags: ['pi'], permissions: { controle_estoque: { view: true } }, erp_movimentacao: true }
    // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador (até aqui, com a caixinha, o quadro abria).
    assert.deepEqual(await global(operador, QUADRO), { para: '/controle-estoque' }, 'a Movimentação com a caixinha: a tela dele')
    assert.deepEqual(await global(operador, '/gerente?area=estoque&aba=resumo'), { para: '/controle-estoque' }, 'nem o Resumo')
    assert.deepEqual(await global(operador, '/gerente?area=estoque&aba=chamados'), { para: '/controle-estoque' }, 'nem os Chamados')
    assert.deepEqual(await global(soProdutos, QUADRO), { para: '/erp-produtos' }, 'a Produtos com a caixinha: a tela dele')
    assert.equal(await global(soProdutos, '/erp-produtos'), undefined, 'a Produtos continua')
    assert.deepEqual(await global(semCaixinha, QUADRO), { para: '/controle-estoque' }, 'sem a caixinha: desviado para a tela dele')
    assert.equal(await global(semCaixinha, '/erp-produtos'), undefined, 'sem a caixinha, o Estoque (a Movimentação) continua')
    assert.deepEqual(await global(semEstoque, QUADRO), { para: '/controle-estoque' }, 'sem o Estoque: desviado como antes')
    assert.deepEqual(await global(operador, '/gerentes'), { para: '/controle-estoque' }, 'só a /gerente')
    assert.deepEqual(await global(operador, '/tarefas'), { para: '/controle-estoque' }, 'o resto, como antes (a caixinha não tira das telas dele)')
    // A caixinha libera só o quadro do Estoque (o operador não tem o Pedidos de consulta; a /gerente sem área também volta).
    assert.deepEqual(await global(operador, '/gerente?area=pedidos&aba=tarefas'), { para: '/controle-estoque' }, 'nem o da Pedidos')
    assert.deepEqual(await global(operador, '/gerente'), { para: '/controle-estoque' }, 'nem a /gerente sem área')
    // O pessoal do estoque de hoje (o /me da produção: Controle de Estoque "ver" + tag, com o Pedidos de consulta do
    // estoque, erp_pedidos e erp_pedidos_estoque) no domínio do app: sem a caixinha, o endereço do quadro do Estoque
    // volta para a tela dele (antes abria pelo Pedidos de consulta e mostrava "Sem acesso ao Gerente."); com ela, abre.
    const armazem = { ...semCaixinha, erp_pedidos: true, erp_pedidos_estoque: true }
    assert.deepEqual(await global(armazem, QUADRO), { para: '/erp-pedidos' }, 'o armazém sem a caixinha: a tela dele')
    assert.deepEqual(await global(armazem, '/gerente?area=estoque&aba=resumo'), { para: '/erp-pedidos' })
    const armazemComCaixinha = { ...armazem, permissions: { ...armazem.permissions, ...caixinha } }
    // M-823: com a caixinha, também a tela dele (até aqui, o quadro abria).
    assert.deepEqual(await global(armazemComCaixinha, QUADRO), { para: '/erp-pedidos' }, 'o armazém com a caixinha: a tela dele')
    // O administrador abre a /gerente (não cai no desvio do operador).
    assert.equal(await global({ status: 'active', role: 'admin', stock_tags: ['pi'], permissions: {}, erp: true }, QUADRO), undefined, 'o administrador')
  }

  console.log('ok: gerentes-m718')
}

principal().catch((e) => {
  console.error(e)
  process.exit(1)
})
