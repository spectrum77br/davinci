// Run from apps/web: node tests/certificacoes-sku.cjs
// M-69 (26/11/2026) pôs a coluna SKU na aba Importação › Certificações.
// M-144 (28/11/2026): a coluna sai da tabela, do Excel e dos cartões do
// celular. O vínculo continua guardado e valendo (financeiro_suprimento_skus;
// quem confere é o teste do servidor, tests/test_certificacao_sku*.py) e,
// desde a M-142, é escolhido no cadastro do produto (Produtos 2 › Certificado).
// A tela ainda recebe os códigos, só para o aviso da lixeira ("ligada a N
// produtos"), e não manda `skus` em chamada nenhuma (nem lista vazia): gravar
// outro campo nunca apaga os códigos ligados.
// Usa o page()/render() de certificacoes-anatel.cjs (o <script setup> de
// verdade com api falsa).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { page, row, status, render, settle } = require('./certificacoes-anatel.cjs')

const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const fonte = fs.readFileSync(path.join(__dirname, '../components/CertificacoesPainel.vue'), 'utf8')
const script = fonte.slice(fonte.indexOf('<script setup'), fonte.indexOf('</script>')).replace(/^\s*\/\/.*$/gm, '')
// Nenhum corpo de chamada leva `skus`.
const semSkus = (calls) => {
  for (const c of calls) {
    const corpo = c.options?.body
    if (corpo && typeof corpo === 'object' && !(corpo instanceof FormData)) {
      assert.ok(!Object.prototype.hasOwnProperty.call(corpo, 'skus'), `${c.options.method} ${c.url} sem skus`)
    }
  }
}
// Exemplo do pedido (28/11/2026): "smartphone 4G, USM003, Anatel 07197-26-18234",
// com o dg115 ligado.
const usm003 = (valores = {}) => row({
  produto: 'smartphone 4G', modelo: 'USM003', certificado: 'anatel', numero: '07197-26-18234',
  skus: ['dg115'], ...valores,
})

async function run() {
  // ---------- a coluna SKU saiu da tabela, dos cartões e do Layout
  {
    const { state: s } = page()
    s.rows.value = [usm003(), row({ id: 'two', skus: [] })]
    const html = semComentarios(await render(s))
    const thead = html.slice(html.indexOf('<thead>'), html.indexOf('</thead>'))
    const titulos = [...thead.matchAll(/<th[^>]*>([^<]*)<\/th>/g)].map((m) => m[1].trim())
    assert.ok(!titulos.includes('SKU'), 'sem o título SKU')
    // M-206: "Modelo" virou "Modelo do certificado".
    assert.deepEqual(titulos.slice(0, 2), ['Produto', 'Modelo do certificado'], 'Modelo do certificado logo depois do Produto')
    assert.doesNotMatch(html, /data-col-skus|data-cert-skus|data-cartao-skus|data-aviso-skus/)
    assert.doesNotMatch(html, /dg115/, 'o código ligado não aparece em lugar nenhum da tela')
    assert.doesNotMatch(html, /<dt class="text-muted-foreground">SKU<\/dt>/, 'nem no cartão do celular')
    assert.ok(!s.COLUNAS_LAYOUT.some((c) => c.chave === 'skus'))
    // As funções da gravação do SKU saíram junto.
    for (const nome of ['salvarSkus', 'gravarSkus', 'esperarSkus', 'skusEmVoo', 'skusSalvando', 'avisoSkus', 'textoSkus']) {
      assert.doesNotMatch(script, new RegExp(`\\b${nome}\\b`), nome)
    }
    // A tela recebe os códigos (para a lixeira) e não os muda.
    assert.deepEqual(s.rows.value[0].skus, ['dg115'])
  }

  // ---------- Excel: sem a coluna SKU
  {
    const { state: s, planilhas } = page()
    s.rows.value = [usm003({ skus: ['dg017', 'dg018'] }), row({ id: 'two', skus: [] })]
    await s.exportTable()
    assert.equal(planilhas.length, 1)
    assert.ok(!planilhas[0].linhas[0].includes('SKU'))
    assert.deepEqual(planilhas[0].linhas[0].slice(0, 2), ['Produto', 'Modelo do certificado'])
    for (const linha of planilhas[0].linhas) {
      assert.ok(!linha.some((c) => typeof c === 'string' && /dg01[78]/.test(c)), 'nenhum código ligado no Excel')
    }
  }

  // ---------- nenhuma chamada manda skus (nem lista vazia): gravar, atualizar,
  // baixar, criar e excluir
  {
    assert.doesNotMatch(script, /\bskus\s*:/, 'nenhum corpo com skus no código da tela')
    const { state: s, calls } = page()
    const current = usm003()
    s.rows.value = [current]
    for (const [campo, valor] of [['produto', 'smartphone 4G novo'], ['modelo', 'USM003'], ['nome_comercial', 'F112'],
      ['numero', '07197-26-18234'], ['valor', 123], ['fim', '2029-01-01']]) {
      s.scheduleSave(current, campo, valor)
    }
    s.escolherCertificado(current, 'anvisa', true)
    s.abrirMenuAtualizar(true)
    const atualizando = s.executarAtualizar()
    await settle()
    assert.equal(calls[0].options.method, 'PATCH')
    assert.deepEqual(calls[0].options.body, {
      produto: 'smartphone 4G novo', modelo: 'USM003', nome_comercial: 'F112', numero: '07197-26-18234',
      valor: 123, fim: '2029-01-01', certificado: 'anvisa',
    }, 'só os campos da tela, sem skus')
    calls[0].resolve({ ...current })
    await settle()
    calls.find((c) => c.url.endsWith('/anatel/sincronizar')).resolve({ status: 'ok', criados: 0, atualizados: 0, nao_localizados: 0, conflitos: 0 })
    await settle()
    calls.find((c) => c.url.endsWith('/inmetro/sincronizar')).resolve({ status: 'ok', criados: 0, atualizados: 0, nao_localizados: 0, conflitos: 0 })
    await settle()
    calls.find((c) => c.url === '/api/financeiro/suprimentos').resolve([usm003({ skus: ['dg115', 'dg116'] })])
    calls.find((c) => c.url.endsWith('/anatel/status')).resolve(status())
    calls.find((c) => c.url.endsWith('/inmetro/status')).resolve(status())
    await atualizando
    assert.deepEqual(s.rows.value[0].skus, ['dg115', 'dg116'], 'a releitura traz os códigos ligados como estão')
    await s.exportTable()
    const criando = s.addRow()
    await settle()
    assert.deepEqual(calls.at(-1).options, { method: 'POST', body: { certificado: '' } })
    calls.at(-1).resolve(row({ id: 'nova', skus: [] }))
    await criando
    semSkus(calls)
  }

  // ---------- lixeira: com código ligado, avisa a quantos produtos e só exclui se confirmar
  {
    let resposta = false
    const { state: s, calls, perguntas } = page({ isAdmin: true }, { confirm: () => resposta })
    const ligada = usm003({ id: 'usm003', skus: ['dg115', 'dg116'] })
    s.rows.value = [ligada]
    await s.removeRow(ligada)
    assert.deepEqual(perguntas, ['Esta certificação está ligada a 2 produtos. Excluir esta certificação?'])
    assert.equal(calls.length, 0, 'não confirmou: nada é excluído')
    assert.equal(s.rows.value.length, 1)
    resposta = true
    const excluindo = s.removeRow(ligada)
    await settle()
    assert.equal(calls.length, 1)
    assert.equal(calls[0].url, '/api/financeiro/suprimentos/usm003')
    assert.deepEqual(calls[0].options, { method: 'DELETE' }, 'a mesma exclusão de sempre no servidor')
    calls[0].resolve()
    await excluindo
    assert.equal(s.rows.value.length, 0)
    // Um código: "1 produto". USM003 com 24 códigos (28/11/2026): "24 produtos".
    assert.equal(s.perguntaExcluir(usm003({ skus: ['dg115'] })), 'Esta certificação está ligada a 1 produto. Excluir esta certificação?')
    const vinteQuatro = Array.from({ length: 24 }, (_, i) => `dg${String(100 + i)}`)
    assert.equal(s.perguntaExcluir(usm003({ skus: vinteQuatro })), 'Esta certificação está ligada a 24 produtos. Excluir esta certificação?')
  }

  // ---------- lixeira: sem código ligado, como hoje
  {
    const { state: s, calls, perguntas } = page()
    for (const skus of [[], undefined]) {
      const solta = row({ id: 'solta', skus })
      s.rows.value = [solta]
      perguntas.length = 0
      calls.length = 0
      const excluindo = s.removeRow(solta)
      await settle()
      assert.deepEqual(perguntas, ['Excluir esta certificação?'])
      assert.deepEqual(calls[0].options, { method: 'DELETE' })
      calls[0].resolve()
      await excluindo
    }
    // Ligada à Anatel/Inmetro: continua sem lixeira (e sem pergunta).
    const automatica = usm003({ anatel_numero: '07197-26-18234' })
    s.rows.value = [automatica]
    perguntas.length = 0
    calls.length = 0
    await s.removeRow(automatica)
    assert.equal(perguntas.length, 0)
    assert.equal(calls.length, 0)
  }

  console.log('PASS: M-144 — coluna SKU fora da tela e do Excel, nenhuma chamada com skus, lixeira avisa "ligada a N produtos"')
}
run().catch((error) => { console.error(error); process.exitCode = 1 })
