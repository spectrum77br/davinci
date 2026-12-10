// Exercita o ciclo da autorização sem credenciais ou dados financeiros reais.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { test } = require('node:test')
const ts = require('typescript')
const { JSDOM } = require('jsdom')
const dom = new JSDOM('<html><body></body></html>', { url: 'https://teste.invalid' })
for (const name of ['document', 'window', 'SVGElement', 'Element', 'sessionStorage']) global[name] = dom.window[name]
const Vue = require('vue')

test('a senha do Valuation protege as duas tabelas por pessoa e prazo', async (t) => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: Date.UTC(2030, 0, 1) })
  const auth = Vue.reactive({ user: { id: 'pessoa-a' } })
  let proximaResposta = () => 'dados fictícios'
  let quantosDesbloqueios = 0
  async function api(url, opts) {
    if (url === '/api/financeiro/valuation/unlock') {
      quantosDesbloqueios++
      if (opts.body.password !== 'senha-fictícia') throw Error('Senha incorreta.')
      return { token: 'autorizacao-ficticia', expires_in: 900 }
    }
    assert.equal(opts.headers.get('X-Valuation-Token'), 'autorizacao-ficticia')
    return proximaResposta()
  }
  const arquivo = path.join(__dirname, '../composables/useAcessoValuation.ts')
  const texto = fs.readFileSync(arquivo, 'utf8').replaceAll('import.meta.server', 'false')
  const js = ts.transpileModule(texto, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } })
  const exports = {}
  const importar = nome => nome === './useSenhaExtra' ? { mensagemDaSenhaExtra: e => e.message } : require(nome)
  new Function('exports', 'require', 'useApi', 'useAuthStore', js.outputText)(
    exports, importar, () => ({ api }), () => auth,
  )

  function abrir() {
    let trava
    const app = Vue.createApp({
      setup() {
        trava = exports.useAcessoValuation()
        return () => Vue.h('span', trava.token.value ? 'tabela' : 'senha')
      },
    })
    const el = document.createElement('div')
    app.mount(el)
    return { trava, el, fechar: () => app.unmount() }
  }
  async function digitar(trava) {
    trava.senha.value = 'senha-fictícia'
    assert.equal(await trava.desbloquear(), true)
    assert.equal(trava.senha.value, '')
  }

  const pagar = abrir()
  assert.equal(pagar.el.textContent, 'senha')
  await assert.rejects(pagar.trava.api('/api/financeiro/valuation'))
  pagar.trava.senha.value = 'errada'
  assert.equal(await pagar.trava.desbloquear(), false)
  assert.equal(pagar.trava.token.value, null)
  await digitar(pagar.trava)
  assert.equal(await pagar.trava.api('/api/financeiro/valuation'), 'dados fictícios')
  pagar.fechar()

  const receber = abrir()
  assert.equal(await receber.trava.api('/api/financeiro/valuation/estoque-bling'), 'dados fictícios')
  assert.equal(quantosDesbloqueios, 2)
  t.mock.timers.tick(15 * 60 * 1000)
  await Vue.nextTick()
  assert.equal(receber.el.textContent, 'senha')
  await digitar(receber.trava)
  let responder
  proximaResposta = () => new Promise(resolve => { responder = resolve })
  const pendente = receber.trava.api('/api/financeiro/valuation/estoque-bling')
  auth.user.id = 'pessoa-b'
  responder('lançamentos de outra pessoa')
  await assert.rejects(pendente)
  await Vue.nextTick()
  assert.equal(receber.el.textContent, 'senha')
  await digitar(receber.trava)
  proximaResposta = () => { throw { response: { status: 401 } } }
  await assert.rejects(receber.trava.api('/api/financeiro/valuation/estoque-bling'))
  assert.equal(receber.trava.token.value, null)
  receber.fechar()
})
