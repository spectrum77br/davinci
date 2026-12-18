// node tests/pedidos-estoque.cjs — tabela real, layout e planilha com dados de teste.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const { execFileSync } = require('node:child_process')
const { JSDOM } = require('jsdom')
const ts = require('typescript')
const { window } = new JSDOM('<div id="app"></div>', { url: 'http://localhost/', pretendToBeVisual: true })
for (const key of ['window','document','Element','HTMLElement','SVGElement','Node','localStorage','getComputedStyle']) {
  Object.defineProperty(globalThis, key, { value: key === 'window' ? window : window[key], configurable: true })
}
globalThis.requestAnimationFrame = () => 0
globalThis.cancelAnimationFrame = () => {}
// O jsdom não mede o menu. Fornece uma caixa por linha para o arrasto de verdade.
window.HTMLElement.prototype.getBoundingClientRect = function () {
  const i = this.parentElement ? [...this.parentElement.children].indexOf(this) : 0
  return { top: i * 28, bottom: (i + 1) * 28, height: 28 }
}
const Vue = require('vue')
const { parse, compileScript } = require('vue/compiler-sfc')
const read = file => fs.readFileSync(path.resolve(__dirname, '..', file), 'utf8')
const requireLocal = name => {
  if (name.endsWith('.css')) return {}
  if (name.startsWith('~/')) return compile(read(name.slice(2) + '.ts'))
  if (name === 'reka-ui') {
    const Slot = { inheritAttrs: false, setup: (_, { slots }) => () => slots.default?.() }
    return { PopoverRoot: Slot, PopoverPortal: Slot, PopoverTrigger: Slot, PopoverContent: Slot }
  }
  return require(name)
}
function compile(source, vars = {}) {
  const result = ts.transpileModule(source, { compilerOptions: {
    target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS,
  }, reportDiagnostics: true })
  assert.deepEqual(result.diagnostics, [])
  const mod = {}
  new Function('exports', 'require', ...Object.keys(vars), result.outputText)(mod, requireLocal, ...Object.values(vars))
  return mod
}
const columns = ['pedido_marketplace','quantidade','produto','disponivel']
const row = { id: 'um', pedido_marketplace: '1234', quantidade: 2, produto: 'Produto A', disponivel: 0,
  status: 'previsao', total: 'valor privado', centro_custo: 'centro privado' }
function arrastar(chave, alvo) {
  const item = document.querySelector(`[data-ordem-item="${chave}"]`)
  const antes = document.querySelector(`[data-ordem-item="${alvo}"]`)
  const alca = item.querySelector('.ordem-alca')
  const evento = (tipo, y) => alca.dispatchEvent(new window.PointerEvent(tipo, {
    bubbles: true, cancelable: true, button: 0, pointerId: 1, isPrimary: true, clientX: 20, clientY: y,
  }))
  evento('pointerdown', item.getBoundingClientRect().top + 14)
  evento('pointermove', antes.getBoundingClientRect().top)
  evento('pointerup', antes.getBoundingClientRect().top)
  alca.click()
}
async function abrirPlanilha(blob) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pedidos-xlsx-'))
  try {
    const arquivo = path.join(dir, 'pedidos.xlsx')
    fs.writeFileSync(arquivo, Buffer.from(await blob.arrayBuffer()))
    execFileSync('unzip', ['-t', arquivo])
    return execFileSync('unzip', ['-p', arquivo, 'xl/worksheets/sheet1.xml'], { encoding: 'utf8' })
  } finally { fs.rmSync(dir, { recursive: true, force: true }) }
}
const response = { colunas: [...columns, 'total', 'data'], data: [row] }
const calls = []
let responder = async () => response
const filename = 'components/PedidosEstoque.vue'
const { descriptor, errors } = parse(read(filename), { filename })
assert.deepEqual(errors, [])
const source = compileScript(descriptor, { id: 'pedidos-estoque', inlineTemplate: true })
const component = compile(source.content, {
  useApi: () => ({ api: (url, opts) => { calls.push({ url, opts }); return responder() } }),
}).default
const tick = async () => { await new Promise(r => setImmediate(r)); await Vue.nextTick() }
const headings = () => [...document.querySelectorAll('th')].map(el => el.textContent)
const button = text => [...document.querySelectorAll('button')].find(b => b.textContent.trim() === text)
async function run() {
  localStorage.setItem('pedidos.estoque.teste.ordem', JSON.stringify(['total','centro_custo','data','disponivel','quantidade','produto','pedido_marketplace']))
  localStorage.setItem('pedidos.estoque.teste.ocultas', JSON.stringify(['quantidade','centro_custo']))
  const app = Vue.createApp(component, { usuarioId: 'teste' })
  app.component('NuxtLink', { props: ['to'], setup: (p, { slots }) => () => Vue.h('a', { href: p.to }, slots.default()) })
  app.mount('#app')
  try {
    await tick()
    assert.deepEqual(headings(), ['Saldo disponível','Produto','Pedido marketplace'])
    assert.equal(document.querySelector('td').textContent, '0')
    button('Marcar todas').click()
    await tick()
    assert.deepEqual(headings(), ['Saldo disponível','Quantidade','Produto','Pedido marketplace'])
    const layoutKeys = [...document.querySelectorAll('[data-ordem-item]')].map(el => el.dataset.ordemItem)
    assert.deepEqual(layoutKeys, ['disponivel','quantidade','produto','pedido_marketplace'])
    arrastar('pedido_marketplace', 'disponivel')
    await tick()
    assert.deepEqual(headings(), ['Pedido marketplace','Saldo disponível','Quantidade','Produto'])
    const ordemSalva = JSON.parse(localStorage.getItem('pedidos.estoque.teste.ordem'))
    assert.deepEqual(ordemSalva.filter(k => columns.includes(k)), ['pedido_marketplace','disponivel','quantidade','produto'])
    assert.doesNotMatch(document.body.textContent, /privado|Centro de custo|Data do pedido|previsao/)
    const search = document.querySelector('input[type=search]')
    search.value = 'privado'; search.dispatchEvent(new window.Event('input')); await tick()
    assert.match(document.querySelector('tbody').textContent, /Nenhum item/)
    search.value = 'produto a'; search.dispatchEvent(new window.Event('input')); await tick()
    const product = document.querySelector('[data-ordem-item="produto"] input')
    product.click(); await tick()
    let blob
    const capture = (b) => { blob = b; return 'blob:test' }
    Object.defineProperty(URL, 'createObjectURL', { value: capture, configurable: true })
    window.HTMLAnchorElement.prototype.click = function () {}
    button('Excel').click()
    const sheet = await abrirPlanilha(blob)
    assert.match(sheet, />Saldo disponível</)
    assert.match(sheet, /<c r="A2" t="inlineStr">.*?>1234</)
    assert.match(sheet, /<c r="B2"><v>0<\/v>/)
    assert.doesNotMatch(sheet, /Produto A|privado|Centro de custo|Data do pedido/)
    responder = async () => ({ colunas: ['sku'], data: [{ id: 'novo', sku: '=SOMA(1+2)' }] })
    search.value = ''; search.dispatchEvent(new window.Event('input'))
    button('Atualizar').click(); await tick()
    assert.deepEqual(headings(), ['SKU'])
    assert.doesNotMatch(document.body.textContent, /1234/)
    button('Excel').click()
    const skuXml = await abrirPlanilha(blob)
    assert.match(skuXml, /<c r="A2" t="inlineStr">.*?>=SOMA\(1\+2\)</)
    assert.doesNotMatch(skuXml, /<f[\s>]/)
    // M-949: o vídeo pendente não tranca mais a lista: nem a recusa da API antiga vira o aviso com o atalho para o vídeo.
    responder = async () => { throw { status: 409, data: { detail: { code: 'video_pendente' } } } }
    button('Atualizar').click(); await tick()
    assert.equal(document.querySelector('table'), null)
    assert.equal(button('Excel').disabled, true)
    assert.match(document.querySelector('[role="alert"]').textContent, /Não foi possível carregar os pedidos/)
    assert.equal(document.querySelector('[role="alert"] a'), null)
    const linkVideo = 'https://mega.nz/file/Exemplo#CHAVE_DE_TESTE_1234567890123456'
    const camposDoControle = ['pedido_marketplace','loja','cliente','observacao','ship_deadline','etiqueta_em','etiqueta_impressa_em','enviado_em','previsao_impressa_em','video','chamado_atraso','etiqueta_disponivel']
    responder = async () => ({ colunas: camposDoControle, data: [{ pedido_marketplace:'MP-45', id:'45', loja:'Conta teste', cliente:'Cliente teste',
      observacao:'Separar', status:'nao_enviado', ship_deadline:'2026-12-08T16:32:00Z', etiqueta_disponivel:true, etiqueta_em:'2026-12-08T15:32:00Z',
      video: {link:linkVideo}, chamado_atraso: {chamado:'123', motivo:'fila'}, flex:true, nf_caixa:true,
      flex_saida:{cidade:'Recife',lote:'sp'}, ship_deadline_agenda:{envie_ate:'13:32',vendido_ate:'08:00'} }] })
    button('Atualizar').click(); await tick()
    assert.deepEqual(new Set([...document.querySelectorAll('[data-ordem-item]')].map(e=>e.dataset.ordemItem)), new Set(camposDoControle))
    const corpo = document.querySelector('tbody')
    assert.match(corpo.textContent, /Cliente teste/)
    assert.match(corpo.textContent, /Conta teste · Flex/)
    assert.match(corpo.textContent, /13:32/)
    assert.ok(corpo.querySelector('span[title*="Recife"]'))
    assert.ok(corpo.querySelector('span[title*="08:00"]'))
    assert.ok(corpo.querySelector('a[title*="dentro da caixa"]'))
    assert.match(corpo.textContent, /Ver vídeo/)
    assert.match(corpo.textContent, /Nº 123/)
    assert.ok(!corpo.textContent.includes(linkVideo))
    assert.equal(corpo.querySelector('a[target="_blank"]').getAttribute('href'), linkVideo)
    assert.match(corpo.querySelector('a[title*="etiqueta"]').href, /\/controle-estoque\?aba=pedidos.*pedido=MP-45/)
    button('Excel').click()
    const xmlOperacao = await abrirPlanilha(blob)
    assert.match(xmlOperacao, />Ver vídeo</)
    assert.doesNotMatch(xmlOperacao, /mega.nz|CHAVE_DE_TESTE/)
    responder = async () => ({ colunas:['video','etiqueta_disponivel'], data:[{ id:'A', video:{link:'javascript:invalid'}, etiqueta_disponivel:false }] })
    button('Atualizar').click(); await tick()
    assert.equal(document.querySelector('tbody a'), null)
    assert.match(document.querySelector('tbody').textContent, /Aguardando/)
    // Mesmo num retorno inconsistente, a restrição de equipe prevalece e a ação de etiqueta não aparece.
    responder = async () => ({ colunas:['etiqueta_disponivel'], data:[{ id:'M', etiqueta_disponivel:true, etiqueta_restrita:true }] })
    button('Atualizar').click(); await tick()
    assert.equal(document.querySelector('tbody a'), null)
    assert.match(document.querySelector('tbody').textContent, /Impressão pela equipe autorizada/)
    button('Excel').click()
    assert.match(await abrirPlanilha(blob), /Impressão pela equipe autorizada/)
    // Mesmo SKU repetido em um pedido e vendido em outro: conserva cada item e conta o pedido só uma vez.
    const itensRepetidos = [
      { id: 'venda-A-1', pedido_bling: '801', sku: 'Item.pi', produto: 'Nome da venda A', loja: 'Conta A' },
      { id: 'venda-A-2', pedido_bling: '801', sku: 'Item.pi', produto: 'Nome da venda B', loja: 'Conta A' },
      { id: 'venda-B-1', pedido_bling: '802', sku: 'Item.pi', produto: 'Nome da venda C', loja: 'Conta B' },
    ]
    const contagem = () => document.querySelector('[aria-label="Contagem da lista"]').textContent.replace(/\s+/g, ' ').trim()
    responder = async () => ({ colunas: ['pedido_bling', 'sku', 'produto', 'loja'], data: itensRepetidos })
    button('Marcar todas').click()
    button('Atualizar').click()
    await tick()
    assert.equal(document.querySelectorAll('tbody tr').length, 3)
    assert.equal(contagem(), '2 pedidos · 3 itens')
    const planilhaItens = async () => {
      button('Excel').click()
      return abrirPlanilha(blob)
    }
    const exportados = await planilhaItens()
    assert.equal((exportados.match(/>Item\.pi</g) || []).length, 3)
    for (const item of itensRepetidos) assert.ok(exportados.includes(item.produto))
    search.value = 'conta a'; search.dispatchEvent(new window.Event('input')); await tick()
    assert.equal(contagem(), '1 pedido · 2 itens')
    search.value = 'venda c'; search.dispatchEvent(new window.Event('input')); await tick()
    assert.equal(contagem(), '1 pedido · 1 item')
    search.value = ''; search.dispatchEvent(new window.Event('input'))
    // M-1056: sem a coluna "Pedido Bling". O item sem nº da plataforma mostra o nº de hoje em "Pedido marketplace"
    // (tela e Excel) e a busca pelo nº de hoje acha o item que mostra o nº da plataforma.
    responder = async () => ({ colunas: ['pedido_marketplace', 'pedido_bling', 'sku'], data: [
      { id: 'balcao', pedido_bling: '801', pedido_marketplace: null, sku: 'Balcao.pi' },
      { id: 'plataforma', pedido_bling: '802', pedido_marketplace: 'MP-802', sku: 'Plataforma.sp' },
      { id: 'shopee', pedido_bling: '314711', pedido_marketplace: '2612162AWPSD54', sku: 'Shopee.sp' },
    ] })
    button('Atualizar').click(); await tick()
    assert.ok(headings().includes('Pedido marketplace'))
    assert.ok(!headings().some(h => /Bling/.test(h)), 'sem a coluna do Bling')
    assert.ok(![...document.querySelectorAll('[data-ordem-item]')].some(e => e.dataset.ordemItem === 'pedido_bling'), 'nem no Layout')
    const colunaMp = headings().indexOf('Pedido marketplace')
    const celulaMp = sku => [...document.querySelectorAll('tbody tr')]
      .find(tr => tr.textContent.includes(sku)).querySelectorAll('td')[colunaMp].textContent.trim()
    assert.equal(celulaMp('Balcao.pi'), '801')
    assert.equal(celulaMp('Plataforma.sp'), 'MP-802')
    assert.equal(contagem(), '3 pedidos · 3 itens')
    const xmlMp = await planilhaItens()
    assert.match(xmlMp, />801</)
    assert.match(xmlMp, />MP-802</)
    assert.doesNotMatch(xmlMp, /Bling|>802<|>314711</)
    search.value = '802'; search.dispatchEvent(new window.Event('input')); await tick()
    assert.equal(document.querySelectorAll('tbody tr').length, 1)
    assert.match(document.querySelector('tbody').textContent, /MP-802/)
    // O nº de hoje acha o pedido mesmo sem aparecer em coluna nenhuma.
    search.value = '314711'; search.dispatchEvent(new window.Event('input')); await tick()
    assert.equal(document.querySelectorAll('tbody tr').length, 1)
    assert.match(document.querySelector('tbody').textContent, /2612162AWPSD54/)
    assert.doesNotMatch(document.querySelector('tbody').textContent, /314711/)
    search.value = ''; search.dispatchEvent(new window.Event('input'))
    const de = document.querySelector('[aria-label="Expedição de"]')
    const ate = document.querySelector('[aria-label="Expedição até"]')
    de.value = '2030-06-12'; de.dispatchEvent(new window.Event('input'))
    ate.value = '2030-06-10'; ate.dispatchEvent(new window.Event('input'))
    await tick()
    assert.deepEqual(calls.at(-1).opts.query, { data_inicio: '2030-06-10', data_fim: '2030-06-12' })
    const operar = new URL([...document.querySelectorAll('a')].find(a => a.textContent.trim() === 'Operar pedidos').href)
    assert.equal(operar.searchParams.get('data_inicio'), '2030-06-10')
    assert.equal(operar.searchParams.get('data_fim'), '2030-06-12')
    // Troca de grupo na mesma sessão. A política do servidor prevalece sobre o layout já salvo.
    responder = async () => ({ sem_layout: true, colunas: ['quantidade', 'produto'], data: [row] })
    button('Atualizar').click(); await tick()
    assert.equal(button('Layout'), undefined)
    assert.equal(contagem(), '1 item', 'a contagem de pedidos só aparece quando o grupo pode ver o número')
    assert.equal(document.querySelector('[data-ordem-th], [data-ordem-item]'), null)
    assert.deepEqual(headings(), ['Produto', 'Quantidade'])
    button('Excel').click()
    const xmlGrupo = await abrirPlanilha(blob)
    assert.match(xmlGrupo, />Produto<.*>Quantidade</s)
    assert.match(xmlGrupo, /Produto A/)
    assert.doesNotMatch(xmlGrupo, /1234|Saldo disponível|valor privado|centro privado/)
    let liberarAntiga
    responder = () => new Promise(resolve => { liberarAntiga = resolve })
    button('Atualizar').click()
    await tick()
    responder = async () => ({ colunas: ['sku'], data: [{ id: 'atual', sku: 'novo.pi' }] })
    const inicio = document.querySelector('[aria-label="Expedição de"]')
    inicio.value = '2026-01-01'; inicio.dispatchEvent(new window.Event('input')); await tick()
    liberarAntiga(response)
    await tick()
    assert.deepEqual(headings(), ['SKU'])
    assert.match(document.body.textContent, /novo.pi/)
    assert.doesNotMatch(document.body.textContent, /1234/)
    assert.ok(calls.every(c => c.url === '/api/estoque/pedidos/operacao' && c.opts.query.data_inicio && c.opts.query.data_fim))
  } finally { app.unmount(); window.close() }
}
run().then(() => console.log('ok pedidos-estoque')).catch(error => { console.error(error); process.exitCode = 1 })
