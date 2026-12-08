// Run from apps/web: node tests/certificacoes-edicao.cjs
// M-207 (01/12/2026): Importação › Certificações (e /financeiro/suprimentos,
// mesmo componente) no visual da sub-aba Tabela de Preços.
// - As células mostram texto simples (sem caixinha): vazio = "—"; Valor
//   10.000,00; Validade dd/mm/aaaa (vazia = "—"); Nome comercial numa linha,
//   cortado com "…" e inteiro no balão.
// - Clicar na célula abre o campo dela com o valor guardado (sem formatação;
//   vazio abre vazio). Enter ou sair grava; Esc desiste. Só grava (e só marca
//   campos_manuais) quando o valor mudou de verdade (10000 = 10000.00). Digitar
//   não grava a cada letra. Quem não pode editar só vê o texto.
// - O PATCH é o mesmo de antes (mesmos campos, mesmos valores).
// Usa o page()/render() de certificacoes-anatel.cjs (o <script setup> de
// verdade com api falsa).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { page, row, source, render, settle } = require('./certificacoes-anatel.cjs')

const fonte = fs.readFileSync(path.join(__dirname, '../components/CertificacoesPainel.vue'), 'utf8')
const template = fonte.split('<template>')[1]
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')
const textoDa = (c) => c.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
const SO_VE = { isAdmin: false, user: { permissions: { financeiro_suprimentos: { view: true } } } }

// As linhas da tabela: o texto de cada célula (M-612: sem a da caixinha de seleção, a 1ª).
function linhasDaTabela(html) {
  const corpo = html.slice(html.indexOf('<tbody>'), html.indexOf('</tbody>'))
  return [...corpo.matchAll(/<tr class="h-\[34px\][^"]*"[^>]*>([\s\S]*?)<\/tr>/g)]
    .map((m) => [...m[1].matchAll(/<td(?![^>]*data-coluna="selecao")[^>]*>([\s\S]*?)<\/td>/g)].map((c) => textoDa(c[1])))
}

// Relê a lista (o load salva antes o que está pendente). Devolve o corpo do
// PATCH enviado ou null quando não havia nada para gravar.
async function salvar(s, calls, linhas) {
  calls.length = 0
  const lendo = s.load()
  const patch = calls[0]?.options?.method === 'PATCH' ? calls[0] : null
  if (patch) patch.resolve()
  await settle()
  assert.ok(!calls.slice(1).some((c) => c.options?.method === 'PATCH'), 'um PATCH só')
  calls.find((c) => c.url === '/api/financeiro/suprimentos').resolve(linhas)
  calls.find((c) => c.url.endsWith('/anatel/status')).resolve(null)
  calls.find((c) => c.url.endsWith('/inmetro/status')).resolve(null)
  await lendo
  return patch ? patch.options.body : null
}

async function run() {
  // ---------- texto simples, exemplos reais de 01/12/2026
  {
    const { state: s } = page(SO_VE)
    s.rows.value = [
      row({
        id: 'f109', produto: 'bateria f109', modelo: 'F109', nome_comercial: null, certificado: 'anatel',
        numero: '08214-25-18234', valor: '10000.00', fim: '2028-01-19',
        anatel_numero: '08214-25-18234', anatel_dados: source(), anatel_encontrado: true,
      }),
      row({
        id: 'a17', produto: 'bateria a17', modelo: null, nome_comercial: '', certificado: 'anatel',
        numero: null, valor: 10000, fim: null,
      }),
      row({
        id: 'uaf001', produto: 'airfryer', modelo: 'UAF001', nome_comercial: 'M1, M2, M3, M4, M5, M6, M7, M8, M9, M10',
        certificado: 'inmetro', numero: 'MODERNA-0069/25', valor: null, fim: '2032-04-30',
        inmetro_chave: 'K', inmetro_encontrado: true,
        inmetro_dados: { situacao_certificado: 'Ativo', alertas: [], campos_confirmados: [] },
      }),
    ]
    const html = semComentarios(await render(s))
    // M-610: a 8ª coluna é o Status (Ativo / Inativo; manual em branco, sem "—").
    assert.deepEqual(linhasDaTabela(html).map((l) => l.slice(0, 8)), [
      ['bateria f109', 'F109', '—', 'Anatel', '08214-25-18234', '10.000,00', '19/01/2028', 'Ativo'],
      ['bateria a17', '—', '—', 'Anatel', '—', '10.000,00', '—', ''],
      ['airfryer', 'UAF001', 'M1, M2, M3, M4, M5, M6, M7, M8, M9, M10', 'Inmetro', 'MODERNA-0069/25', '—', '30/04/2032', 'Ativo'],
    ])
    const tabela = html.slice(html.indexOf('<table'), html.indexOf('</table>'))
    // Nenhum campo aberto: sem caixinha, sem o calendário da data (M-612: só a de seleção).
    assert.doesNotMatch(tabela, /<input(?![^>]*(?:type="file"|data-selecionar))/)
    assert.doesNotMatch(tabela, /cursor-pointer/, 'quem só vê não tem a mãozinha')
    // Nome comercial comprido: numa linha, cortado com "…", inteiro no balão.
    assert.match(tabela, /<span class="mx-auto block max-w-\[240px\] truncate" title="M1, M2, M3, M4, M5, M6, M7, M8, M9, M10">/)
    // Vazio em cinza.
    assert.match(tabela, /<span class="text-muted-foreground">—<\/span>/)
    // Os cartões do celular continuam como estavam (Validade vazia = "Não informada").
    const cartoes = html.slice(html.indexOf('aria-label="Certificações por produto"'), html.indexOf('</section>'))
    assert.match(cartoes, /Não informada/)
    assert.equal(s.formatDate(null), 'Não informada')
    // Formatos.
    assert.equal(s.formatValor(10000), '10.000,00')
    assert.equal(s.formatValor('53000'), '53.000,00')
    assert.equal(s.formatValor('1234.5'), '1.234,50')
    assert.equal(s.formatValor(null), '—')
    assert.equal(s.formatValor(''), '—')
    assert.equal(s.formatValidade('2028-01-19'), '19/01/2028')
    assert.equal(s.formatValidade(null), '—')
    assert.equal(s.textoCelula('  '), '—')
    // Quem só vê: clicar não abre nada.
    s.abrirEdicao(s.rows.value[0], 'produto')
    assert.equal(s.editando.value, null)
  }

  // ---------- clicar abre o campo com o valor guardado (vazio abre vazio)
  {
    const { state: s } = page()
    s.rows.value = [row({ valor: '10000.00', nome_comercial: null })]
    const linha = s.rows.value[0]
    assert.equal(s.classeCelula(linha, 'produto'), 'cursor-pointer')
    s.abrirEdicao(linha, 'valor')
    assert.deepEqual(s.editando.value, { id: 'one', campo: 'valor' })
    assert.equal(s.valorEditado.value, '10000.00', 'sem a formatação 10.000,00')
    assert.match(s.classeCelula(linha, 'valor'), /ring-2 ring-blue-500/)
    const html = semComentarios(await render(s))
    const corpo = html.slice(html.indexOf('<tbody>'), html.indexOf('</tbody>'))
    const campos = corpo.match(/<input(?![^>]*type="(?:checkbox|file)")[^>]*>/g) || []
    assert.equal(campos.length, 1, 'só o campo clicado abre')
    assert.match(campos[0], /type="number"/)
    assert.match(campos[0], /value="10000\.00"/)
    assert.match(corpo, /<td class="px-1 py-1 text-center ring-2 ring-blue-500 ring-inset bg-background" data-celula="valor"/)
    // Clicar de novo na mesma célula não reabre (o que foi digitado fica).
    s.valorEditado.value = '9'
    s.abrirEdicao(linha, 'valor')
    assert.equal(s.valorEditado.value, '9')
    s.cancelarEdicao()
    s.abrirEdicao(linha, 'nome_comercial')
    assert.equal(s.valorEditado.value, '', 'vazio abre vazio')
    s.cancelarEdicao()
    s.abrirEdicao(linha, 'fim')
    assert.equal(s.valorEditado.value, '2028-07-30')
    s.cancelarEdicao()
    // Linha ocupada (PDF anexando/excluindo): não abre.
    s.rowBusy.one = true
    s.abrirEdicao(linha, 'produto')
    assert.equal(s.editando.value, null)
    assert.equal(s.classeCelula(linha, 'produto'), '')
    delete s.rowBusy.one
  }

  // ---------- o foco vai para o campo uma vez, quando ele aparece
  {
    const { state: s } = page()
    let focos = 0
    let selecoes = 0
    const campo = { focus() { focos++ }, select() { selecoes++ } }
    s.guardarCampo(campo)
    s.guardarCampo(campo) // o Vue chama de novo a cada letra
    assert.equal(focos, 1)
    assert.equal(selecoes, 1)
    s.guardarCampo(null)
    s.guardarCampo(campo)
    assert.equal(focos, 2, 'abriu de novo: foco de novo')
    s.guardarCampo(null)
  }

  // ---------- clicar e sair sem mudar nada: não grava nem marca campos_manuais
  {
    const { state: s, calls } = page()
    const current = row({ valor: '10000.00', nome_comercial: null })
    s.rows.value = [current]
    const linha = s.rows.value[0]
    for (const [campo, digitado] of [
      ['produto', 'Telefone'], ['modelo', 'USM003'], ['nome_comercial', ''], ['numero', '07197-26-18234'],
      ['valor', 10000], ['valor', '10000.00'], ['valor', '10000'], ['fim', '2028-07-30'],
    ]) {
      s.abrirEdicao(linha, campo)
      s.valorEditado.value = digitado
      s.gravarEdicao()
      assert.equal(s.editando.value, null, `${campo} fechou`)
    }
    assert.equal(current.campos_manuais, null)
    assert.equal(current.valor, '10000.00')
    assert.equal(await salvar(s, calls, [current]), null, 'nenhum PATCH')
  }

  // ---------- digitar não grava; Esc desiste e volta o valor de antes
  {
    const { state: s, calls } = page()
    const current = row()
    s.rows.value = [current]
    const linha = s.rows.value[0]
    s.abrirEdicao(linha, 'produto')
    s.valorEditado.value = 'T'
    s.valorEditado.value = 'Te'
    assert.equal(current.produto, 'Telefone', 'nada muda enquanto digita')
    s.cancelarEdicao()
    assert.equal(s.editando.value, null)
    // O blur que vem depois do Esc (o campo some) não grava.
    s.gravarEdicao()
    assert.equal(current.produto, 'Telefone')
    assert.equal(current.campos_manuais, null)
    assert.equal(await salvar(s, calls, [current]), null, 'nenhum PATCH')
    // Na tela não há gravação a cada letra.
    const tabela = template.slice(template.indexOf('<table'), template.indexOf('</table>'))
    assert.doesNotMatch(tabela, /@input=/)
    assert.equal((tabela.match(/@blur="gravarEdicao" @keydown\.enter\.prevent="gravarEdicao" @keydown\.escape\.prevent="cancelarEdicao"/g) || []).length, 6,
      'Produto, Modelo, Nome comercial, Número, Valor e Validade: Enter ou sair grava, Esc desiste')
    assert.equal((tabela.match(/v-if="estaEditando\(row, '\w+'\)"/g) || []).length, 6)
  }

  // ---------- Enter ou sair grava, só o que mudou, no mesmo PATCH de antes
  {
    const { state: s, calls } = page()
    const current = row()
    s.rows.value = [current]
    let linha = s.rows.value[0]
    s.abrirEdicao(linha, 'produto')
    s.valorEditado.value = 'Telefone novo'
    s.gravarEdicao()
    assert.equal(current.produto, 'Telefone novo')
    assert.deepEqual(current.campos_manuais, ['produto'])
    s.abrirEdicao(linha, 'valor')
    s.valorEditado.value = 12500.5 // o v-model do campo de número entrega número
    s.gravarEdicao()
    s.abrirEdicao(linha, 'fim')
    s.valorEditado.value = '' // apagou a data
    s.gravarEdicao()
    assert.deepEqual(await salvar(s, calls, [current]), { produto: 'Telefone novo', valor: 12500.5, fim: null })
    assert.deepEqual([...current.campos_manuais].sort(), ['fim', 'produto', 'valor'])
    // Valor apagado = null; clicar em outra célula grava a que estava aberta.
    linha = s.rows.value[0]
    s.abrirEdicao(linha, 'valor')
    s.valorEditado.value = ''
    s.abrirEdicao(linha, 'modelo')
    assert.equal(current.valor, null)
    assert.deepEqual(s.editando.value, { id: 'one', campo: 'modelo' })
    assert.equal(s.valorEditado.value, 'USM003')
    s.valorEditado.value = 'USM004'
    s.gravarEdicao()
    assert.deepEqual(await salvar(s, calls, [current]), { valor: null, modelo: 'USM004' })
  }

  // ---------- data incompleta ou número inválido: não apaga o que está guardado
  {
    const { state: s, calls } = page()
    const current = row()
    s.rows.value = [current]
    const linha = s.rows.value[0]
    s.abrirEdicao(linha, 'fim')
    s.guardarCampo({ focus() {}, select() {}, validity: { badInput: true } })
    s.valorEditado.value = ''
    s.gravarEdicao()
    s.guardarCampo(null)
    assert.equal(current.fim, '2028-07-30')
    assert.equal(current.campos_manuais, null)
    assert.match(s.errorText.value, /Validade não foi alterada/)
    assert.equal(s.editando.value, null)
    assert.equal(await salvar(s, calls, [current]), null, 'nenhum PATCH')
  }

  console.log('PASS: M-207 — células em texto simples e clique para editar (Enter/sair grava só o que mudou, Esc desiste)')
}
run().catch((error) => { console.error(error); process.exitCode = 1 })
