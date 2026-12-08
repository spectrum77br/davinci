// Run from apps/web: node tests/importacao-m412.cjs
// M-412 (03/12/2026) — Importação: Certificações sem o segundo título e a aba Lote com a barra e a tabela no
// lugar da Tabela de Preços. O painel das Certificações também abre em Financeiro › Suprimentos, e lá nada
// muda: o teste desenha os dois e confere que a diferença é só a do pedido (título e a
// moldura que rola por dentro). A barra, o contador, o Total e os menus da aba Lote: importacao-m280.cjs.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { parse, compileStyle } = require('vue/compiler-sfc')
const { page, row, render } = require('./certificacoes-anatel.cjs')

function estilo(rel) {
  const filename = path.resolve(__dirname, rel)
  const { descriptor } = parse(fs.readFileSync(filename, 'utf8'), { filename })
  const r = compileStyle({ source: descriptor.styles.map((s) => s.content).join('\n'), filename, id: 'data-v-x', scoped: true })
  assert.deepEqual(r.errors, [])
  return r.code.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\s+/g, ' ')
}

async function run() {
  const TITULO = '<h1 class="mr-1 text-xl font-semibold">Certificações</h1>'
  const LEITOR = { isAdmin: false, user: { permissions: { financeiro_suprimentos: { view: true } } } }
  for (const [quem, auth] of [['administrador', { isAdmin: true }], ['só vê', LEITOR]]) {
    for (const telefone of [false, true]) {
      const { state: s } = page(auth)
      s.rows.value = [row(), row({ id: 'vencida', fim: '2020-01-01' })]
      s.mobileTableMode.value = telefone // "Ver tabela" no telefone
      const desenha = async (embutido) => (await render({ ...s, embutido })).replace(/<!--[\s\S]*?-->/g, '')
      const suprimentos = await desenha(false)
      const importacao = await desenha(true)
      const caso = `${quem}${telefone ? ', tabela no telefone' : ''}`

      // Suprimentos: com o título e as mesmas classes de antes.
      assert.ok(suprimentos.startsWith('<div class="space-y-3 p-4"><div class="flex flex-wrap items-center gap-2" data-barra-certificacoes>' + TITULO), caso)
      assert.ok(suprimentos.includes(`<div class="border-[0.75px] rounded overflow-x-auto${telefone ? '' : ' hidden lg:block'}">`), caso)
      // M-612: o "+ Nova certificação" azul virou "+ Incluir" branco, igual nos dois (sem "editar", desligado).
      assert.doesNotMatch(suprimentos, /nova-certificacao/, caso)
      assert.ok(suprimentos.includes(`<button type="button" class="btn btn-sm h-7 py-0" data-acao="incluir"${auth.isAdmin ? '' : ' disabled'}`), caso)
      assert.doesNotMatch(suprimentos, /moldura-embutida|!ml-0/, caso)

      // Importação: sem título, tudo da esquerda; desfeitas as diferenças do pedido, o HTML é o mesmo.
      assert.doesNotMatch(importacao, /<h1/, `${caso}: sem o segundo título`)
      assert.match(importacao, /data-barra-certificacoes>(<div[^>]*>)+<button [^>]*data-acao="layout-certificacoes"/, `${caso}: começa no Layout`)
      const desfeito = importacao
        .replace('<div class="space-y-3 lg:space-y-[13px]">', '<div class="space-y-3 p-4">')
        .replace('data-barra-certificacoes>', 'data-barra-certificacoes>' + TITULO)
        .replace(' moldura-embutida">', '">')
      assert.equal(desfeito, suprimentos, `${caso}: só muda o que o pedido manda`)
    }
  }

  // Certificações: só embutida e só a partir de 1024px, rola por dentro, com o cabeçalho parado.
  {
    const css = estilo('../components/CertificacoesPainel.vue')
    const embutida = /@media \(min-width: 1024px\) \{ \.moldura-embutida\[data-v-x\] \{ max-height: max\(240px, calc\(100vh - 290px\)\); \} \.moldura-embutida thead\[data-v-x\] \{ position: sticky; top: 0; z-index: 20; \} \}/
    assert.match(css, embutida)
    assert.doesNotMatch(css.replace(embutida, ''), /moldura-embutida|sticky/, 'as regras comuns não mudam')
  }

  // Aba Lote: uma fileira de abas a menos, 50px a mais; o painel do lote na mesma altura.
  {
    const css = estilo('../components/ImportacaoLotes.vue')
    const altura = /@media \(min-width: 1024px\) \{ \.lotes-e-painel\[data-v-x\] \{ --altura-grade: max\(240px, calc\(100vh - 240px\)\); \} \.lotes-e-painel\[data-v-x\] > :first-child \{ max-height: var\(--altura-grade\); \} \}/
    assert.match(css, altura)
    assert.doesNotMatch(css.replace(altura, ''), /max-height/, 'em tela estreita, a página rola')
    assert.match(estilo('../components/ImportacaoLotePainel.vue'), /\.painel-lote\[data-v-x\] \{[^}]*max-height: var\(--altura-grade, /)
    // Na tela estreita, o painel acompanha a rolagem (aberto por um lote de baixo, aparece).
    assert.match(css, /@media \(max-width: 1023px\) \{ \.lotes-e-painel > \.painel-lote\[data-v-x\] \{ position: sticky; top: 64px; margin-left: -330px; \} \}/)
    assert.match(css, /\.tabela-lotes > tbody > tr\[data-v-x\] \{ height: 34px; \}/)
    assert.match(css, /\.tabela-lotes th\[data-v-x\]:first-child, \.tabela-lotes td\[data-v-x\]:first-child \{ padding-left: 8px; \}/)
  }
  // O menu Layout da aba Lote também nunca sai da tela: em janela baixa, rola por dentro.
  assert.match(fs.readFileSync(path.resolve(__dirname, '../components/ImportacaoLotes.vue'), 'utf8'),
    /data-menu-layout-lotes\s[^>]*overflow-y-auto[^>]*style="max-height: max\(240px, var\(--reka-popover-content-available-height\)\)"/)
  console.log('PASS: M-412 — Certificações sem o segundo título (Suprimentos igual a antes) e aba Lote no enquadramento')
}
run().catch((e) => { console.error(e); process.exitCode = 1 })
