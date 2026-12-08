// Run from apps/web: node tests/certificacoes-inmetro.cjs
const assert = require('node:assert/strict')
const { page, row, source: anatelSource, status, render, settle } = require('./certificacoes-anatel.cjs')

const source = (values = {}) => ({
  chave: 'MAKISA|MODERNA-0069/25|UAF001-M1', cnpj: '40191104000145',
  nome_empresa: 'MAKISA TRADING LTDA', certificador: 'MODERNA CERTIFICADORA',
  numero: 'MODERNA-0069/25', modelo: 'UAF001-M1', marca: 'URANYX',
  descricao: 'Fritadeira elétrica', produto: 'Fritadeira', inicio: null, fim: null,
  situacao_certificado: 'Ativo', alertas: ['Validade não informada no ProdCert.'],
  campos_confirmados: ['modelo', 'certificado', 'numero'], ...values,
})
const linked = (values = {}) => row({
  produto: 'airfryer', modelo: 'UAF001-M1', nome_comercial: 'Nome da equipe', certificado: 'inmetro',
  numero: 'MODERNA-0069/25', inicio: '2025-03-08', fim: '2030-03-08',
  inmetro_chave: 'MAKISA|MODERNA-0069/25|UAF001-M1', inmetro_dados: source(),
  inmetro_encontrado: true, inmetro_consultado_em: '2026-09-14T19:00:00Z', ...values,
})

async function run() {
  {
    const { state: s, calls } = page()
    s.anatelStatus.value = status()
    s.inmetroStatus.value = status({ ultimo_sucesso_em: '2026-09-13T19:00:00Z' })
    const loading = s.load()
    await settle()
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([linked()])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(status())
    calls.find(c => c.url.endsWith('/inmetro/status')).reject(new Error('offline'))
    await loading
    assert.equal(s.rows.value.length, 1)
    assert.equal(s.errorText.value, null)
    assert.equal(s.anatelStatus.value.ultimo_sucesso_em, '2026-09-14T13:00:00Z')
    assert.equal(s.inmetroStatus.value.ultimo_sucesso_em, '2026-09-13T19:00:00Z', 'o Inmetro fora fica com a situação lida antes')
    // M-144: sem a frase laranja de falha.
    assert.doesNotMatch(await render(s), /atualização automática/)
  }
  {
    const { state: s, calls } = page()
    const loading = s.load()
    await settle()
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([linked()])
    calls.find(c => c.url.endsWith('/anatel/status')).reject(new Error('offline'))
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(status({ source_updated_at: null }))
    await loading
    assert.equal(s.anatelStatus.value, null, 'a Anatel fora não inventa situação')
    assert.equal(s.rows.value.length, 1)
    assert.equal(s.inmetroStatus.value.source_updated_at, null)
    assert.doesNotMatch(await render(s), /Base publicada em/)
  }
  {
    const { state: s, calls } = page()
    const current = linked()
    s.rows.value = [current]
    s.anatelStatus.value = status()
    s.scheduleSave(current, 'produto', 'Nome amigável')
    s.scheduleSave(current, 'nome_comercial', 'Nome comercial manual')
    s.scheduleSave(current, 'valor', 25000)
    const syncing = s.syncInmetro()
    await s.syncInmetro()
    await s.syncAnatel()
    await s.exportTable()
    assert.equal(calls.length, 1, 'all synchronization/export actions must wait for the same autosave')
    assert.deepEqual(calls[0].options.body, {
      produto: 'Nome amigável', nome_comercial: 'Nome comercial manual', valor: 25000,
    })
    calls[0].resolve()
    await settle()
    assert.equal(calls[1].url, '/api/financeiro/suprimentos/inmetro/sincronizar')
    assert.equal(calls[1].options.method, 'POST')
    calls[1].resolve({ status: 'ok', criados: 2, atualizados: 3, nao_localizados: 1, conflitos: 1 })
    await settle()
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([current])
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(status())
    await syncing
    assert.equal(calls.filter(c => c.url.includes('/anatel/')).length, 0)
    assert.match(s.inmetroSyncMessage.value, /2 novos registros e 3 atualizados/)
    assert.match(s.inmetroSyncMessage.value, /dados anteriores preservados/)
    assert.match(s.inmetroSyncMessage.value, /conferência/)
    assert.equal(s.synchronizingInmetro.value, false)
    assert.equal(s.rows.value[0].nome_comercial, 'Nome comercial manual')
    assert.equal(s.rows.value[0].pdf_nome, 'certificado.pdf')
    assert.equal(s.anatelStatus.value.ultimo_sucesso_em, '2026-09-14T13:00:00Z')
  }
  {
    const { state: s, calls } = page()
    const current = linked()
    s.rows.value = [current]
    s.scheduleSave(current, 'inicio', '2026-09-01')
    const syncing = s.syncInmetro()
    calls[0].reject(new Error('save failed'))
    await syncing
    assert.equal(calls.length, 1)
    assert.equal(s.rows.value[0].inicio, '2026-09-01')
    assert.match(s.inmetroSyncError.value, /não foram salvas/)
  }
  {
    const { state: s, calls } = page()
    const current = linked({ inmetro_dados: source({
      inicio: '2025-08-03', fim: '2027-08-03',
      campos_confirmados: ['modelo', 'certificado', 'numero', 'inicio', 'fim'],
    }) })
    s.rows.value = [current]
    const changes = {
      produto: 'Produto corrigido', modelo: 'Novo modelo', nome_comercial: 'Nome corrigido',
      certificado: 'isento', numero: 'NOVO-002', valor: 24500,
      inicio: '2026-09-01', fim: '2031-09-01',
    }
    const originalSource = structuredClone(current.inmetro_dados)
    for (const [field, value] of Object.entries(changes)) {
      s.scheduleSave(current, field, value)
      assert.equal(current[field], value, `linked ${field} must be editable, including confirmed dates`)
    }
    // M-612: a lixeira de cada linha saiu; na janela "Excluir selecionadas" a ligada ao
    // Inmetro avisa que será recusada (o servidor recusa com o 409 de hoje).
    assert.equal(s.detalheDaCertificacao(current), 'será recusada: atualizada pelo Inmetro')
    assert.equal(calls.length, 0, 'linked source records still cannot be deleted')
    assert.deepEqual(current.inmetro_dados, originalSource)
    const loading = s.load()
    assert.equal(calls[0].options.method, 'PATCH')
    assert.deepEqual(calls[0].options.body, changes)
    calls[0].resolve({ ...current })
    await settle()
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([{ ...current, campos_manuais: Object.keys(changes) }])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(status())
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(status())
    await loading
    for (const [field, value] of Object.entries(changes)) assert.equal(s.rows.value[0][field], value)
    s.selectedRow.value = s.rows.value[0]
    // M-68: no lugar de "Cadastro editado · consultar fonte", a situação da fonte.
    // M-610: o Status sai dela (Ativo), sem cor.
    assert.equal(s.situacaoDaFonte(s.selectedRow.value), 'Ativo')
    assert.equal(s.statusCertificacao(s.selectedRow.value), 'Ativo')
    const html = await render(s)
    // M-207: células em texto; para quem edita, clicar abre o campo.
    const celulas = html.match(/<td [^>]*data-celula="\w+"[^>]*>/g)
    assert.equal(celulas.length, 6, 'Produto, Modelo, Nome comercial, Número, Valor e Validade (M-144: sem SKU e Garantia)')
    for (const celula of celulas) assert.match(celula, /cursor-pointer/)
    const dialog = html.slice(html.indexOf('<dialog'))
    assert.match(dialog, /MODERNA-0069\/25/)
    assert.match(dialog, /UAF001-M1/)
    assert.match(dialog, /03\/08\/2025/)
    assert.doesNotMatch(dialog, /NOVO-002|Novo modelo|01\/09\/2031/)
  }
  {
    const { state: s } = page()
    for (const dados of [null, source({ campos_confirmados: [] }), source({ inicio: null, fim: null, campos_confirmados: ['inicio', 'fim'] })]) {
      const incomplete = linked({ inmetro_dados: dados })
      for (const field of ['modelo', 'certificado', 'numero', 'inicio', 'fim']) {
        const value = field === 'certificado' ? 'isento' : ['inicio', 'fim'].includes(field) ? '2026-09-01' : 'Edição manual'
        s.scheduleSave(incomplete, field, value)
        assert.equal(incomplete[field], value, 'missing source confirmation metadata must not block editing')
      }
      s.rows.value = [incomplete]
      assert.doesNotMatch(await render(s), /<input[^>]*readonly/)
    }
    assert.equal(s.isOfficialField(linked({ inmetro_dados: source({ campos_confirmados: ['produto', 'valor', 'nome_comercial'] }) }), 'nome_comercial'), false)
    const anatel = row({ anatel_numero: '071972618234', anatel_dados: anatelSource() })
    assert.equal(s.isOfficialField(anatel, 'nome_comercial'), true, 'source provenance remains separate from editing permission')
  }
  {
    const { state: s, calls } = page()
    s.rows.value = [linked()]
    s.anatelStatus.value = status()
    s.inmetroStatus.value = status()
    const syncing = s.syncInmetro()
    await settle()
    calls[0].resolve({ status: 'error', erro: 'private source detail' })
    await settle()
    calls[1].resolve(status({ erro: 'private source detail' }))
    await syncing
    assert.equal(s.rows.value.length, 1)
    assert.equal(s.errorText.value, null)
    assert.match(s.inmetroSyncError.value, /dados anteriores foram preservados/)
    assert.doesNotMatch(await render(s), /private source detail/)
  }
  {
    const { state: s, calls } = page()
    s.rows.value = [linked()]
    const syncing = s.syncInmetro()
    await settle()
    calls[0].reject(new Error('network failed'))
    await settle()
    calls[1].reject(new Error('offline'))
    await syncing
    assert.equal(s.rows.value.length, 1)
    assert.match(s.inmetroSyncError.value, /Tente atualizar novamente/)
    assert.equal(s.busy.value, false)
  }
  {
    const { state: s, calls } = page()
    const syncing = s.syncInmetro()
    await settle()
    calls[0].resolve({ status: 'busy' })
    await settle()
    calls[1].resolve(status())
    await syncing
    assert.equal(calls.length, 2)
    assert.match(s.inmetroSyncMessage.value, /já está em andamento/)
    assert.equal(s.busy.value, false)
  }
  {
    const { state: s } = page()
    const current = linked()
    s.rows.value = [current]
    s.selectedRow.value = current
    const html = await render(s)
    // M-610: "Situação oficial" virou "Status" (Ativo / Inativo).
    assert.match(html, /<th[^>]*>Status<\/th>/)
    assert.match(html, /data-situacao-oficial[^>]*>Ativo<\/button>/)
    assert.doesNotMatch(html.replace(/<!--[\s\S]*?-->/g, ''), /Situação oficial|Inmetro · Ativo/)
    assert.match(html, /UAF001-M1/)
    assert.match(html, /MODERNA CERTIFICADORA/)
    assert.match(html, /40.191.104\/0001-45/)
    // M-66: os botões "Atualizar agora" e "Atualizar Inmetro" viraram as
    // caixas Anatel e Inmetro do menu Atualizar ▾.
    assert.doesNotMatch(html.replace(/<!--[\s\S]*?-->/g, ''), /Atualizar agora|Atualizar Inmetro/)
    assert.match(html, /data-campo="atualizar-anatel"/)
    assert.match(html, /data-campo="atualizar-inmetro"/)
    assert.match(html, /<th[^>]*>Certificado<\/th>/)
    assert.equal((html.match(/readonly/g) || []).length, 0, 'all registered fields are editable')
    const dialog = html.slice(html.indexOf('<dialog'))
    assert.match(dialog, /Não informada pelo ProdCert/)
    assert.doesNotMatch(dialog, /08\/03\/2025|08\/03\/2030/, 'source details must never show manual dates as official')
    assert.match(dialog, /http:\/\/www.inmetro.gov.br\/prodcert\//)
    s.selectedRow.value = linked({ inmetro_encontrado: false })
    assert.match(await render(s), /isso não confirma cancelamento ou irregularidade/)
    assert.equal(s.statusCertificacao(s.selectedRow.value), 'Ativo', 'não localizado: o Status é o da última consulta')
  }
  {
    const { state: s, calls } = page({ isAdmin: false, user: { permissions: { financeiro_suprimentos: { view: true } } } })
    const current = linked()
    const before = structuredClone(current)
    s.rows.value = [current]
    for (const field of ['produto', 'modelo', 'nome_comercial', 'certificado', 'numero', 'valor', 'inicio', 'fim']) {
      s.scheduleSave(current, field, 'unauthorized change')
    }
    await s.syncInmetro()
    assert.equal(calls.length, 0)
    assert.deepEqual(current, before)
    const html = await render(s)
    // M-207: quem só vê só vê o texto (clicar não abre campo).
    const celulas = html.match(/<td [^>]*data-celula="\w+"[^>]*>/g)
    assert.equal(celulas.length, 6, 'Produto, Modelo, Nome comercial, Número, Valor e Validade (M-144: sem SKU e Garantia)')
    for (const celula of celulas) assert.doesNotMatch(celula, /cursor-pointer/)
    s.abrirEdicao(current, 'fim')
    assert.equal(s.editando.value, null)
    assert.doesNotMatch(html, /Atualizar Inmetro|Atualizar agora/)
    assert.doesNotMatch(html, /data-campo="atualizar-inmetro"/, 'quem só vê não consulta o Inmetro')
    assert.match(html, /data-acao="excel-certificacoes"/)
    assert.doesNotMatch(html, /Baixar tabela em PDF/)
    assert.match(html, /Ver dados de Inmetro/)
  }
  console.log('PASS: Inmetro editing, saved patches, confirmed dates, official data isolation and permission scenarios')
}
run().catch(error => { console.error(error); process.exitCode = 1 })
