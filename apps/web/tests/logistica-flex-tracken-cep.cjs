// Run from apps/web: node tests/logistica-flex-tracken-cep.cjs
// Aba Flex › Tracken com os DOIS CEPs (dono, 30/11/2026 — pedido 311099).
// O cliente mudou o endereço na Shopee depois da compra: o Bling ficou com o CEP
// antigo (02730-020) e a etiqueta saiu com o novo (02849-020). O Tracken só acha a
// remessa com o CEP da etiqueta, e a aba dizia "ainda não está na transportadora".
// - a tela busca PRIMEIRO com o CEP da entrega (o que a loja diz = o da etiqueta) e,
//   sem achar, com o do Bling; CEPs iguais = uma busca só (como antes); sem o da
//   loja, só o do Bling (como antes);
// - a linha da aba Flex mostra "CEP do Bling diferente do da entrega (Bling … ·
//   entrega …)" em 12px, discreto, quando os dois diferem;
// - a consulta mora em lib/tracken.ts (a página só passa a fila e o fetch).
// Nenhuma chamada de verdade: fetch falso.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { parse, compileTemplate } = require('vue/compiler-sfc')

const transpile = (src) =>
  ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText
const ler = (rel) => fs.readFileSync(path.resolve(__dirname, rel), 'utf8')
function loadLib(rel) {
  const exp = {}
  new Function('exports', 'require', transpile(ler(rel)))(exp, require)
  return exp
}
const T = loadLib('../lib/tracken.ts')

// Fetch falso do Tracken: acha a remessa só com o CEP da etiqueta.
function trackenFalso(cepDaRemessa, { quebra = false } = {}) {
  const corpos = []
  const f = async (url, init) => {
    assert.equal(url, T.TRACKEN_URL)
    assert.equal(init.method, 'POST')
    assert.equal(init.credentials, 'omit')
    const corpo = JSON.parse(init.body)
    corpos.push(corpo)
    if (quebra) throw new TypeError('Failed to fetch')
    const acha = corpo.cepdest.replace(/\D/g, '') === cepDaRemessa.replace(/\D/g, '')
      && (corpo.notafiscal === '261129H3YNSY25' || corpo.pedidonf === 'BR260456886286N')
    const json = acha
      ? { success: true, list: [{ codpedido: '777', sts_nome: 'ARQUIVO IMPORTADO' }] }
      : { success: false, error: 'Nenhum registro encontrado' }
    return { ok: true, status: 200, json: async () => json }
  }
  return { f, corpos }
}
function deps(fetchFalso) {
  const estado = { vezes: 0, bloqueios: 0 }
  return {
    estado,
    d: {
      vez: async () => { estado.vezes++ },
      parar: () => false,
      bloqueou: () => { estado.bloqueios++ },
      fetch: fetchFalso,
      tempoMaxMs: 1000,
    },
  }
}
const ALVO_311099 = {
  logistica_id: 'L1',
  pedido: '261129H3YNSY25',
  rastreio: 'BR260456886286N',
  cep: '02730-020', // Bling (antigo)
  cep_entrega: '02849-020', // loja (etiqueta)
}

async function principal() {
  // ═══════════════════════ a ordem dos CEPs
  assert.deepEqual(T.cepsDaBusca(ALVO_311099), ['02849-020', '02730-020'], 'o da entrega primeiro')
  assert.deepEqual(T.cepsDaBusca({ cep: '01001-000', cep_entrega: '01001000' }), ['01001000'], 'iguais = uma busca só')
  assert.deepEqual(T.cepsDaBusca({ cep: '06840-050', cep_entrega: null }), ['06840-050'], 'sem o da loja: o do Bling, como antes')
  assert.deepEqual(T.cepsDaBusca({ cep: '06840-050' }), ['06840-050'], 'servidor antigo (sem cep_entrega)')
  assert.deepEqual(T.cepsDaBusca({ cep: null, cep_entrega: '04538-133' }), ['04538-133'])
  assert.deepEqual(T.cepsDaBusca({ cep: null, cep_entrega: null }), [])

  // ═══════════════════════ 311099: acha com o CEP da entrega na 1ª consulta
  {
    const { f, corpos } = trackenFalso('02849020')
    const { d, estado } = deps(f)
    const r = await T.consultarUmTracken(ALVO_311099, d)
    assert.equal(r.lista.length, 1)
    assert.equal(corpos.length, 1, 'uma consulta só')
    assert.deepEqual(corpos[0], { cpfcnpj: '', notafiscal: '261129H3YNSY25', pedidonf: '', codpedido: '', cepdest: '02849-020' })
    assert.equal(estado.vezes, 1, 'cada consulta pede a vez (a fila de 13 s)')
  }

  // ═══════════════════════ a remessa está com o CEP do Bling: a 2ª busca acha
  {
    const { f, corpos } = trackenFalso('02730020')
    const { d } = deps(f)
    const r = await T.consultarUmTracken(ALVO_311099, d)
    assert.equal(r.lista.length, 1)
    assert.deepEqual(corpos.map((c) => c.cepdest), ['02849-020', '02849-020', '02849-020', '02730-020'],
      'todas as tentativas com o da entrega, depois o do Bling')
    assert.deepEqual(corpos.slice(0, 3).map((c) => [c.notafiscal, c.pedidonf]), [
      ['261129H3YNSY25', ''], ['', 'BR260456886286N'], ['', '261129H3YNSY25'],
    ])
  }

  // ═══════════════════════ nenhum dos dois acha: "ainda não está" (lista vazia)
  {
    const { f, corpos } = trackenFalso('99999999')
    const { d } = deps(f)
    const r = await T.consultarUmTracken(ALVO_311099, d)
    assert.deepEqual(r, { logistica_id: 'L1', lista: [] })
    assert.equal(corpos.length, 6)
  }

  // ═══════════════════════ CEPs iguais / só o do Bling: como antes (até 3 consultas)
  {
    const { f, corpos } = trackenFalso('99999999')
    const { d } = deps(f)
    await T.consultarUmTracken({ ...ALVO_311099, cep: '02849020', cep_entrega: '02849-020' }, d)
    assert.equal(corpos.length, 3)
    const s = trackenFalso('99999999')
    await T.consultarUmTracken({ ...ALVO_311099, cep_entrega: null }, deps(s.f).d)
    assert.deepEqual(s.corpos.map((c) => c.cepdest), ['02730-020', '02730-020', '02730-020'])
  }

  // ═══════════════════════ sem CEP nenhum, sem número; bloqueio do Tracken
  {
    const { f, corpos } = trackenFalso('02849020')
    const r = await T.consultarUmTracken({ ...ALVO_311099, cep: null, cep_entrega: null }, deps(f).d)
    assert.deepEqual(r, { logistica_id: 'L1', erro: 'sem o CEP do cliente (nem no Bling nem na loja)' })
    const r2 = await T.consultarUmTracken({ ...ALVO_311099, pedido: null, rastreio: null }, deps(f).d)
    assert.equal(r2.erro, 'pedido sem número da plataforma e sem rastreio')
    assert.equal(corpos.length, 0)
    const q = trackenFalso('02849020', { quebra: true })
    const { d, estado } = deps(q.f)
    assert.equal(await T.consultarUmTracken(ALVO_311099, d), null, 'bloqueou: nada a dizer do pedido')
    assert.equal(estado.bloqueios, 1)
    assert.equal(q.corpos.length, 1, 'para na hora (não gasta o 2º CEP no bloqueio)')
  }

  // ═══════════════════════ o texto do aviso
  assert.equal(
    T.avisoCepDivergente({ cep_divergente: { bling: '02730-020', entrega: '02849-020' } }),
    'CEP do Bling diferente do da entrega (Bling 02730-020 · entrega 02849-020)',
  )
  assert.equal(T.avisoCepDivergente({ cep_divergente: null }), '')
  assert.equal(T.avisoCepDivergente({}), '')
  // A dica: a frase da NF só quando a NF automática segura DE FATO (revisão de
  // 30/11: o ML com NF_AUTO_ML=false tem a nota pelo robô do Eduardo).
  const BASE_DICA = 'O cliente mudou o endereço na loja depois da compra: a etiqueta (e a transportadora) tem o CEP da entrega; o Bling ficou com o antigo.'
  assert.equal(
    T.tituloCepDivergente({ cep_divergente: { bling: '02730-020', entrega: '02849-020', nf_segura: true } }),
    `${BASE_DICA} A NF automática do DaVinci segura este pedido até o endereço ser corrigido no Bling.`,
  )
  assert.equal(T.tituloCepDivergente({ cep_divergente: { bling: '02730-020', entrega: '02849-020', nf_segura: false } }), BASE_DICA)
  assert.equal(T.tituloCepDivergente({ cep_divergente: { bling: '02730-020', entrega: '02849-020' } }), BASE_DICA, 'servidor antigo: sem a frase')
  assert.doesNotMatch(T.tituloCepDivergente({ cep_divergente: { bling: '1', entrega: '2' } }), /NF automática/)
  assert.equal(T.tituloCepDivergente({ cep_divergente: null }), '')

  // ═══════════════════════ a página: usa a lib e mostra o aviso na célula do Tracken
  const filename = path.resolve(__dirname, '../pages/logistica.vue')
  const { descriptor, errors } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  assert.deepEqual(errors, [])
  const tplPagina = compileTemplate({ source: descriptor.template.content, filename, id: 'logistica', compilerOptions: { isTS: true } })
  assert.deepEqual(tplPagina.errors, [], 'logistica.vue: template compila')
  const setup = descriptor.scriptSetup.content
  assert.match(setup, /from '~\/lib\/tracken'/)
  assert.doesNotMatch(setup, /const TRACKEN_URL/, 'a consulta mora na lib')
  assert.match(setup, /consultarTrackenDe\(a, \{/)
  assert.match(setup, /cep_divergente\?: \{ bling: string; entrega: string; nf_segura\?: boolean \} \| null/)
  assert.match(setup, /tituloCepDivergente/)
  // A resposta de uma ação na linha não traz o aviso: fica o que a linha tinha.
  assert.match(setup, /if \(!out\.cep_divergente && velha\?\.cep_divergente\) out = \{ \.\.\.out, cep_divergente: velha\.cep_divergente \}/)

  const tpl = descriptor.template.content
  const ini = tpl.indexOf('data-tracken-celula')
  const a = tpl.lastIndexOf('<td', ini)
  const b = tpl.indexOf('</td>', ini) + '</td>'.length
  const celula = tpl.slice(a, b)
  assert.match(celula, /text-\[12px\]/, '12px')
  assert.match(celula, /data-cep-divergente/)
  const mini = compileTemplate({
    source: `<table><tbody><tr>${celula}</tr></tbody></table>`,
    filename: 'celula-tracken.vue',
    id: 'celula-tracken',
    compilerOptions: { isTS: true },
  })
  assert.deepEqual(mini.errors, [])
  const mod = {}
  new Function('exports', 'require', transpile(mini.code))(mod, require)
  async function render(c) {
    const app = Vue.createSSRApp({
      setup: () => ({
        ehFlexTab: true,
        c,
        trackenTitulo: () => '',
        trackenCor: () => '',
        fmtDataHora: (x) => x,
        copiarRastreio: () => {},
        avisoCepDivergente: T.avisoCepDivergente,
        tituloCepDivergente: T.tituloCepDivergente,
      }),
      render: mod.render,
    })
    app.component('Copy', { render: () => Vue.h('i') })
    return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
  }
  const linha = {
    id: 'L1',
    rastreio: 'BR260456886286N',
    tracken: { achado: true, status: 'PEDIDO POSTADO', ultimo_evento: 'ARQUIVO IMPORTADO', ultimo_em: null, tentativas: 0, entregue_em: null },
    cep_divergente: { bling: '02730-020', entrega: '02849-020' },
  }
  const html = await render(linha)
  const aviso = /<div[^>]*data-cep-divergente[^>]*>([^<]*)<\/div>/.exec(html)
  assert.ok(aviso, 'o aviso aparece na linha')
  assert.equal(aviso[1], 'CEP do Bling diferente do da entrega (Bling 02730-020 · entrega 02849-020)')
  assert.match(aviso[0], /text-\[12px\]/)
  // Sem `nf_segura` (ex.: ML fora da NF automática): a dica não fala da NF.
  assert.match(aviso[0], /title="O cliente mudou o endereço na loja depois da compra/)
  assert.doesNotMatch(aviso[0], /NF automática/)
  const segura = await render({ ...linha, cep_divergente: { ...linha.cep_divergente, nf_segura: true } })
  const avisoSegura = /<div[^>]*data-cep-divergente[^>]*>/.exec(segura)
  assert.match(avisoSegura[0], /A NF automática do DaVinci segura este pedido até o endereço ser corrigido no Bling\./)
  assert.match(html, /PEDIDO POSTADO/)
  const semAviso = await render({ ...linha, cep_divergente: null })
  assert.doesNotMatch(semAviso, /data-cep-divergente/, 'CEPs iguais (ou sem o da loja): sem aviso')
  // Também quando a transportadora ainda não tem o pedido (o caso do 311099).
  const naoAchou = await render({ ...linha, tracken: { achado: false, erro: null } })
  assert.match(naoAchou, /ainda não está na transportadora/)
  assert.match(naoAchou, /data-cep-divergente/)

  console.log('logistica-flex-tracken-cep: ok')
}

principal().catch((e) => {
  console.error(e)
  process.exit(1)
})
