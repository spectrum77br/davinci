// Run from apps/web: node tests/certificacoes-colunas.cjs
// M-68 (26/11/2026): colunas da aba Importação › Certificações.
// - Início sai da tela (o dado continua guardado); Fim vira Validade.
// - Certificado: só o nome, centralizado (Inmetro, Anatel, Anvisa, Isento;
//   vazio = "—" cinza); clicar abre as caixas Inmetro / Anatel / Anvisa /
//   Isento, uma por vez; desmarcar tudo deixa vazio; grava em minúsculas.
//   M-603 (07/12/2026): o Isento sai do menu (só Inmetro / Anatel / Anvisa);
//   um valor antigo 'isento' ainda aparece escrito na célula.
// - Situação oficial: só órgão + situação; manual = em branco; cadastro
//   editado = a situação da fonte; sem "Ver" (clicar no texto abre a janela);
//   "não localizado" e "observações" viram selos curtos com o texto no title.
// M-144 (28/11/2026): saem as colunas SKU e Garantia (meses); a tabela ganha
// as letras da Tabela de Preços (cabeçalho cinza claro de 11px, peso 600, sem
// maiúsculas; linhas de 34px; caixas de 12px e 24px, fundo branco, borda fina
// e raio de 4px) e larguras mínimas; Situação oficial numa linha só.
// M-207 (01/12/2026): visual da sub-aba Tabela de Preços (sem linhas verticais,
// cabeçalho branco de 24px, tudo centralizado menos Produto, sem caixinhas).
// M-610 (07/12/2026): "Certificado" → "Certificadora", "Situação oficial" →
// "Status" (Ativo / Inativo / em branco, sem cor) e "PDF do certificado" →
// "Certificado" (selo "+ PDF" / "PDF" de Importação › Lotes); linhas sem cor.
// Usa o page()/render() de certificacoes-anatel.cjs (o <script setup> de
// verdade com api falsa).
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { page, row, source, render, settle } = require('./certificacoes-anatel.cjs')

const fonte = fs.readFileSync(path.join(__dirname, '../components/CertificacoesPainel.vue'), 'utf8')
const template = fonte.split('<template>')[1]
const estilo = fonte.slice(fonte.indexOf('<style scoped>'))
// O bloco CSS de um seletor (a primeira vez que ele aparece sozinho).
const regra = (seletor) => {
  const m = estilo.match(new RegExp(`(?:^|\\n)${seletor.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')} \\{([^}]*)\\}`))
  assert.ok(m, `regra ${seletor}`)
  return m[1]
}
const semComentarios = (html) => html.replace(/<!--[\s\S]*?-->/g, '')

// Os <th> da tabela, em ordem: [texto, classe].
function cabecalhos(html) {
  const thead = html.slice(html.indexOf('<thead>'), html.indexOf('</thead>'))
  return [...thead.matchAll(/<th class="([^"]*)"[^>]*>([^<]*)<\/th>/g)].map((m) => [m[2].trim(), m[1]])
}

// A célula do Certificado de cada linha da tabela (o texto que aparece).
function certificados(html) {
  const tabela = html.slice(html.indexOf('<tbody>'))
  return [...tabela.matchAll(/class="cert-cell"[^>]*data-cert-certificado[^>]*>(<span[^>]*>[^<]*<\/span>)/g)].map((m) => m[1])
}

async function run() {
  // ---------- cabeçalho: sem Início, Validade no lugar do Fim, Certificado centralizado
  {
    const { state: s } = page()
    s.rows.value = [row()]
    const html = semComentarios(await render(s))
    // M-69: o SKU entrou entre Produto e Modelo; M-144: saíram o SKU e a Garantia (meses).
    // M-206: "Modelo" virou "Modelo do certificado", no mesmo lugar.
    // M-610: Certificadora, Status e Certificado (o PDF).
    // M-612: a caixinha de seleção na 1ª coluna (cabeçalho vazio); saiu a última (a lixeira).
    assert.deepEqual(cabecalhos(html).map(([t]) => t), [
      '', 'Produto', 'Modelo do certificado', 'Nome comercial', 'Certificadora', 'Número', 'Valor', 'Validade',
      'Status', 'Certificado',
    ])
    assert.match(cabecalhos(html)[4][1], /\btext-center\b/, 'título da Certificadora centralizado')
    assert.equal(s.totalColunas.value, 10, 'a caixinha + 9 colunas')
    assert.doesNotMatch(html, /<th[^>]*>\s*(Início|Fim)\s*<\/th>/)
    const tabela = html.slice(html.indexOf('<table'))
    assert.doesNotMatch(tabela, /30\/07\/2026|2026-07-30/, 'a data de Início não aparece na tabela')
    assert.match(tabela, /data-celula="fim"[^>]*><span[^>]*>30\/07\/2028<\/span>/, 'a Validade aparece como texto')
    // M-207: clicar abre o campo de data com o valor guardado (continua editável).
    s.abrirEdicao(s.rows.value[0], 'fim')
    const aberto = semComentarios(await render(s)).match(/<input[^>]*type="date"[^>]*>/)
    assert.ok(aberto, 'a Validade continua editável')
    assert.match(aberto[0], /value="2028-07-30"/)
    s.cancelarEdicao()
    assert.doesNotMatch(html, /<select/, 'Certificado sem a setinha (não é mais caixa de seleção)')
    // O dado do Início continua na linha (só saiu da tela).
    assert.equal(s.rows.value[0].inicio, '2026-07-30')
    // Lista vazia: o colspan acompanha (a caixinha + 9).
    s.rows.value = []
    assert.match(await render(s), /<td colspan="10"[^>]*>\s*Nenhuma certificação/)
  }

  // ---------- M-144: letras da Tabela de Preços, só nesta tabela
  {
    const { state: s } = page()
    s.rows.value = [row(), row({ id: 'two', anatel_numero: 'X1', anatel_dados: source({ alertas: ['Modelo repetido.'] }), anatel_encontrado: true })]
    const html = semComentarios(await render(s))
    const thead = html.slice(html.indexOf('<thead>'), html.indexOf('</thead>'))
    // M-207: cabeçalho de 24px, sem maiúsculas, centralizado; só Produto à
    // esquerda (recuo 8px). M-240 (02/12/2026): a tabela no padrão do tema
    // (.tabela-padrao): cor do cabeçalho, letra 11px/700, traço e hover vêm de
    // lá; na origem saíram o fundo branco, o 11px/600 e a linha 14px próprios.
    assert.match(html, /<table class="tabela-padrao grid-table w-full text-xs border-collapse">/)
    assert.match(thead, /<thead><tr>/)
    assert.doesNotMatch(thead, /emerald|text-white|uppercase|tracking-wide|text-\[10px\]|text-\[11px\]|font-semibold|leading-\[14px\]|bg-muted|bg-background|text-foreground/)
    for (const [texto, classe] of cabecalhos(html)) {
      if (!texto) continue
      for (const c of ['h-6', 'py-0', 'align-middle', 'whitespace-nowrap']) {
        assert.ok(classe.split(/\s+/).includes(c), `${texto}: ${c}`)
      }
      const alinhamento = texto === 'Produto' ? ['text-left', 'px-2'] : ['text-center', 'px-1']
      for (const c of alinhamento) assert.ok(classe.split(/\s+/).includes(c), `${texto}: ${c}`)
    }
    // Sem linha vertical: a borda é a da .tabela-padrao (só o traço de baixo);
    // aqui nenhuma borda própria em th/td, só a linha única.
    assert.match(regra('.grid-table td'), /^\s*white-space: nowrap;\s*$/)
    assert.doesNotMatch(estilo, /\bborder(-top)?: /, 'nenhuma borda própria de célula')
    assert.doesNotMatch(estilo, /border: 1px solid hsl\(var\(--border\)\)/, 'nenhuma borda em volta de célula ou caixinha')
    // M-240 (02/12/2026): o M-240 não mexe na regra escura do selo (selos são
    // NÃO MEXER); a base do tema (M-236) é quem troca o :global(.dark) dela por
    // .dark. Fora o selo, nenhum :global(.dark) nesta tela.
    const seloEscuro = /(?:^|\n)(?::global\(\.dark\)|\.dark) \.selo-aviso \{\s*background: rgb\(120 53 15 \/ 0\.4\);\s*color: rgb\(252 211 77\);\s*\}/
    assert.match(estilo, seloEscuro, 'selo no escuro continua')
    assert.doesNotMatch(estilo.replace(seloEscuro, ''), /:global\(/, 'nenhum outro :global(.dark)')
    // Botões que eram azul fixo: cheios na cor do tema (M-240).
    assert.doesNotMatch(template, /bg-blue-600|hover:bg-blue-700/)
    assert.equal((template.match(/bg-primary text-primary-foreground hover:bg-primary\/90 hover:text-primary-foreground/g) || []).length, 3)
    // Larguras mínimas (sem espaço, a tabela rola para o lado).
    const minimo = Object.fromEntries(cabecalhos(html).map(([t, c]) => [t, (c.match(/min-w-\[(\d+)px\]/) || [])[1]]))
    assert.deepEqual(
      ['Produto', 'Modelo do certificado', 'Nome comercial', 'Número', 'Valor'].map((t) => [t, minimo[t]]),
      [['Produto', '150'], ['Modelo do certificado', '110'], ['Nome comercial', '160'], ['Número', '140'], ['Valor', '92']],
    )
    // Uma moldura só, a de fora (0,75px, raio 4px: rounded); a tabela rola para o lado.
    assert.match(template, /<div class="border-\[0\.75px\] rounded overflow-x-auto"[^>]*>\s*(<!--[\s\S]*?-->\s*)?<table class="tabela-padrao grid-table w-full/, 'a tabela rola para o lado')
    // Linhas de 34px, sem a listra alternada e sem o hover âmbar (M-240: o
    // traço e o hover são os da .tabela-padrao).
    const linhas = html.match(/<tr class="h-\[34px\][^"]*"/g) || []
    assert.equal(linhas.length, 2, 'todas as linhas com 34px')
    for (const l of linhas) {
      assert.doesNotMatch(l, /even:|hover:|border-t/, 'sem listra, hover e traço próprios')
    }
    // M-610: sem cor de fundo pela Validade (nem na tabela, nem no cartão).
    // M-611: as linhas são as que passam nos filtros do Layout.
    assert.match(template, /<tr v-for="row in linhasFiltradas" :key="row.id"\s*class="h-\[34px\]">/)
    assert.doesNotMatch(template, /rowStatusClass|bg-red-100|bg-amber-100/)
    // M-207: sem caixinhas. O Certificado é texto (sem borda e sem fundo).
    assert.doesNotMatch(estilo, /\.cell-input/)
    assert.doesNotMatch(regra('.cert-cell'), /border|background/)
    assert.doesNotMatch(regra('button.cert-cell'), /border|background/)
    assert.match(regra('.cert-cell'), /font-size: 12px;/)
    assert.doesNotMatch(estilo, /rgb\(254 252 232/, 'sem o fundo amarelado')
    // Células: 12px/400 centralizadas (recuo 4px); Produto à esquerda (recuo 8px).
    const tds = Object.fromEntries([...html.matchAll(/<td class="([^"]*)"[^>]*data-celula="(\w+)"/g)].map((m) => [m[2], m[1]]))
    assert.deepEqual(Object.keys(tds), ['produto', 'modelo', 'nome_comercial', 'numero', 'valor', 'fim'])
    assert.match(tds.produto, /^px-2 py-1 text-left\b/)
    for (const campo of ['modelo', 'nome_comercial', 'numero', 'valor', 'fim']) assert.match(tds[campo], /^px-1 py-1 text-center\b/, campo)
    assert.doesNotMatch(html.slice(html.indexOf('<table'), html.indexOf('</table>')), /text-right/, 'o Valor não fica mais à direita')
    // Situação oficial numa linha só (com o selo ao lado), centralizada.
    assert.doesNotMatch(regra('.grid-table .official-status-cell'), /white-space: normal|max-width/)
    const situacao = html.match(/<td class="official-status-cell px-1 py-1 text-center"><div class="([^"]*)">/g) || []
    assert.equal(situacao.length, 2)
    for (const d of situacao) assert.match(d, /flex flex-nowrap items-center justify-center/)
    // Os cartões do celular ficam como estavam (M-612: com a caixinha no canto, `relative`).
    assert.match(html, /<article class="relative min-w-0 rounded-xl border p-3" data-cartao-certificacao><span class="absolute left-2 top-2 z-10 inline-flex" data-caixa-selecao>/)
    assert.match(html, /<span class="rounded-md bg-muted px-2 py-1 text-xs">Anatel<\/span>/)
    // M-240 (02/12/2026): Resumo, Cotação e Frete (na Importação) também no
    // padrão do tema: saiu o cabeçalho verde.
    const importacao = fs.readFileSync(path.join(__dirname, '../pages/importacao.vue'), 'utf8')
    assert.equal((importacao.match(/<tr class="bg-emerald-800 text-white text-\[10px\] uppercase tracking-wide">/g) || []).length, 0)
  }

  // ---------- Certificado: só o nome, centralizado; vazio = "—" cinza
  {
    const { state: s } = page()
    s.rows.value = [
      row({ id: 'a', certificado: 'inmetro' }),
      row({ id: 'b', certificado: 'anatel' }),
      row({ id: 'c', certificado: 'anvisa' }),
      row({ id: 'd', certificado: 'isento' }),
      row({ id: 'e', certificado: '' }),
      row({ id: 'f', certificado: null }),
    ]
    const html = semComentarios(await render(s))
    assert.deepEqual(certificados(html), [
      '<span>Inmetro</span>', '<span>Anatel</span>', '<span>Anvisa</span>', '<span>Isento</span>',
      '<span class="text-muted-foreground">—</span>', '<span class="text-muted-foreground">—</span>',
    ])
    assert.equal((html.match(/<td class="px-1 py-1 text-center"><div><div as-child><button type="button" class="cert-cell"/g) || []).length, 6,
      'a célula é centralizada e o nome é um botão para quem edita')
    assert.equal(s.rotuloCertificado(' ANVISA '), 'Anvisa')
    assert.equal(s.rotuloCertificado(''), '')
    // O menu: caixas nesta ordem, só a do valor atual marcada. M-603: sem Isento.
    const ini = html.indexOf('data-menu-certificado')
    const menu = html.slice(ini, html.indexOf('</div>', ini))
    assert.deepEqual(
      [...menu.matchAll(/<input[^>]*data-campo="certificado-(\w+)"[^>]*>\s*(\w+)/g)].map((m) => [m[1], m[2], /\schecked(\s|>|=)/.test(m[0])]),
      [['inmetro', 'Inmetro', true], ['anatel', 'Anatel', false], ['anvisa', 'Anvisa', false]],
    )
    assert.doesNotMatch(menu, /Isento|certificado-isento/, 'M-603: o menu não oferece Isento')
    assert.deepEqual(s.CERT_OPTIONS.map((o) => o.valor), ['inmetro', 'anatel', 'anvisa'])
    // Cartão do celular também mostra o nome.
    assert.match(html, /<span class="rounded-md bg-muted px-2 py-1 text-xs">Anvisa<\/span>/)
    assert.doesNotMatch(html, /<dt class="text-muted-foreground">Início<\/dt>/, 'Início saiu do cartão do celular')
  }

  // ---------- Certificado: uma caixa por vez; desmarcar = vazio; grava em minúsculas
  {
    const { state: s, calls } = page()
    const current = row({ certificado: 'inmetro' })
    s.rows.value = [current]
    s.abrirMenuCertificado(current, true)
    assert.equal(s.menuCertificado.value, current.id)
    s.escolherCertificado(current, 'anvisa', true)
    assert.equal(current.certificado, 'anvisa', 'marcar outra troca (só uma fica marcada)')
    assert.equal(s.menuCertificado.value, null, 'o menu fecha ao escolher')
    assert.ok(current.campos_manuais.includes('certificado'))
    let loading = s.load()
    assert.equal(calls[0].options.method, 'PATCH')
    assert.deepEqual(calls[0].options.body, { certificado: 'anvisa' })
    calls[0].resolve()
    await settle()
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([current])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(null)
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(null)
    await loading
    // Desmarcar a marcada deixa vazio ('' no mesmo campo).
    s.escolherCertificado(current, 'anvisa', false)
    assert.equal(current.certificado, '')
    calls.length = 0
    loading = s.load()
    assert.deepEqual(calls[0].options.body, { certificado: '' })
    calls[0].resolve()
    await settle()
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([current])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(null)
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(null)
    await loading
    // Escolher o que já está: nada a salvar.
    current.certificado = 'inmetro'
    calls.length = 0
    s.escolherCertificado(current, 'inmetro', true)
    s.escolherCertificado(current, 'anatel', false)
    assert.equal(current.certificado, 'inmetro')
    loading = s.load()
    await settle()
    assert.equal(calls.length, 3, 'nenhum PATCH, só a releitura')
    assert.ok(!calls.some((c) => c.options?.method === 'PATCH'))
    calls.find(c => c.url === '/api/financeiro/suprimentos').resolve([current])
    calls.find(c => c.url.endsWith('/anatel/status')).resolve(null)
    calls.find(c => c.url.endsWith('/inmetro/status')).resolve(null)
    await loading
  }

  // ---------- Certificado: quem só vê não muda e não tem menu
  {
    const { state: s, calls } = page({ isAdmin: false, user: { permissions: { financeiro_suprimentos: { view: true } } } })
    const current = row({ certificado: 'anatel' })
    s.rows.value = [current]
    s.escolherCertificado(current, 'anvisa', true)
    assert.equal(current.certificado, 'anatel')
    assert.equal(calls.length, 0)
    const html = semComentarios(await render(s))
    assert.match(html, /<td class="px-1 py-1 text-center"><span class="cert-cell" data-cert-certificado><span>Anatel<\/span><\/span><\/td>/)
    assert.doesNotMatch(html, /data-menu-certificado/)
  }

  // ---------- Status (M-610; antes Situação oficial): Ativo / Inativo / em branco, sem cor
  {
    const { state: s } = page()
    const anatel = row({ id: 'a', anatel_numero: '07197-26-18234', anatel_dados: source(), anatel_encontrado: true })
    const analise = row({ id: 'b', anatel_numero: 'X2', anatel_dados: source({ situacao_requerimento: 'Em Análise - RE' }), anatel_encontrado: true })
    const manual = row({ id: 'c', produto: 'bateria a17' })
    const editado = row({
      id: 'd', anatel_numero: 'X3', anatel_dados: source(), anatel_encontrado: true,
      campos_manuais: ['numero'], numero: 'Digitado à mão',
    })
    const semSituacao = row({ id: 'e', anatel_numero: 'X4', anatel_dados: source({ situacao_requerimento: null }), anatel_encontrado: true })
    const naoLocalizado = row({ id: 'f', anatel_numero: 'X5', anatel_dados: source(), anatel_encontrado: false })
    const comObservacoes = row({ id: 'g', anatel_numero: 'X6', anatel_dados: source({ alertas: ['Modelo repetido.'] }), anatel_encontrado: true })
    const inmetro = row({
      id: 'h', certificado: 'inmetro', inmetro_chave: 'K', inmetro_encontrado: true,
      inmetro_dados: { situacao_certificado: 'Ativo', alertas: [], campos_confirmados: [] },
    })
    s.rows.value = [anatel, analise, manual, editado, semSituacao, naoLocalizado, comObservacoes, inmetro]
    assert.deepEqual(s.rows.value.map((r) => s.statusCertificacao(r)), [
      'Ativo', 'Inativo', '', 'Ativo', '', 'Ativo', 'Ativo', 'Ativo',
    ])
    // A situação da fonte, sem o órgão (manual = '').
    assert.deepEqual([anatel, manual, inmetro].map((r) => s.situacaoDaFonte(r)), ['Homologação Emitida', '', 'Ativo'])
    // As regras do pedido: sem diferenciar maiúscula, sem espaços nas pontas, parte por parte (";").
    const inm = (situacao) => s.statusCertificacao(row({
      id: 'x', certificado: 'inmetro', inmetro_chave: 'K', inmetro_encontrado: true,
      inmetro_dados: { situacao_certificado: situacao, alertas: [], campos_confirmados: [] },
    }))
    const ana = (situacao) => s.statusCertificacao(row({
      id: 'y', anatel_numero: 'Y', anatel_dados: source({ situacao_requerimento: situacao }), anatel_encontrado: true,
    }))
    assert.equal(inm(' ATIVO '), 'Ativo')
    assert.equal(inm('Suspenso; Ativo'), 'Ativo', 'alguma parte Ativo = Ativo')
    for (const v of ['Expirado', 'Vencido', 'Suspenso', 'Cancelado', 'Não-Ativo', 'Cancelado; Expirado']) assert.equal(inm(v), 'Inativo', v)
    assert.equal(ana('homologação emitida'), 'Ativo')
    for (const v of ['Suspensa', 'Em Análise', 'Em Análise - RE', 'Cancelada']) assert.equal(ana(v), 'Inativo', v)
    for (const v of [null, '', '   ', ' ; ']) {
      assert.equal(inm(v), '', `Inmetro ${JSON.stringify(v)}: em branco`)
      assert.equal(ana(v), '', `Anatel ${JSON.stringify(v)}: em branco`)
    }
    assert.equal(s.statusCertificacao(row({ id: 'z', certificado: 'anvisa' })), '', 'Anvisa (manual): em branco')
    assert.equal(s.officialSituationTitle(anatel), 'Clique para ver os dados de Anatel.')
    assert.match(s.officialSituationTitle(editado), /^Cadastro editado à mão: esta é a situação da fonte \(Anatel\)\./)
    const html = semComentarios(await render(s))
    assert.doesNotMatch(html, /Manual · sem confirmação automática|Cadastro editado · consultar fonte|Situação não informada na fonte/)
    assert.doesNotMatch(html, />\s*Ver\s*<\/button>/, 'o link "Ver" saiu')
    const celulas = [...html.matchAll(/<td class="official-status-cell px-1 py-1 text-center">([\s\S]*?)<\/td>/g)].map((m) => m[1])
    assert.equal(celulas.length, 8)
    const textoDa = (c) => c.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
    // Em branco sem "—"; os selos continuam ao lado.
    assert.deepEqual(celulas.map(textoDa), [
      'Ativo', 'Inativo', '', 'Ativo', '', 'Ativo não localizado', 'Ativo observações', 'Ativo',
    ])
    // O texto é um botão (mãozinha) que abre a janela dos dados da fonte; sem cor.
    const botoes = celulas.flatMap((c) => c.match(/<button[^>]*data-situacao-oficial[^>]*>/g) || [])
    assert.equal(botoes.length, 6)
    for (const b of botoes) assert.match(b, /class="situacao-link"/, 'texto preto simples')
    assert.doesNotMatch(celulas.join(''), /emerald|amber|muted/)
    assert.match(botoes[0], /aria-label="Ver dados de Anatel de Telefone"/)
    assert.match(template, /<button v-if="statusCertificacao\(row\)" type="button" class="situacao-link"[\s\S]*?@click="openDetails\(row\)">\{\{ statusCertificacao\(row\) \}\}<\/button>/)
    assert.doesNotMatch(fonte, /officialSituationClass\(|text-emerald-/, 'nenhuma cor no Status')
    assert.match(template, /\.situacao-link \{\s*cursor: pointer;/, 'cursor de mãozinha')
    // Selos curtos com o texto completo no title (e também abrem a janela).
    assert.match(celulas[5], /<button type="button" class="selo-aviso" data-selo-aviso="nao-localizado" title="Não localizado na última consulta\. Os dados são da consulta anterior\.">não localizado<\/button>/)
    assert.match(celulas[6], /<button type="button" class="selo-aviso" data-selo-aviso="observacoes" title="Confira as observações da fonte\.">observações<\/button>/)
    assert.match(template, /data-selo-aviso="nao-localizado"[\s\S]*?@click="openDetails\(row\)"/)
    assert.match(template, /\.selo-aviso \{[\s\S]*?background: rgb\(254 243 199\);/, 'selo laranja-claro')
    // Linha manual: célula em branco, nada clicável.
    assert.doesNotMatch(celulas[2], /<button/)
    // Celular: "Status" com Ativo / Inativo, sem cor; sem situação, a linha não aparece.
    const cartoes = html.slice(html.indexOf('aria-label="Certificações por produto"'), html.indexOf('</section>'))
    assert.equal((cartoes.match(/<dt class="text-muted-foreground">Status<\/dt>/g) || []).length, 6)
    assert.deepEqual([...cartoes.matchAll(/<dt class="text-muted-foreground">Status<\/dt><dd class="text-right">(\w+)<\/dd>/g)].map((m) => m[1]),
      ['Ativo', 'Inativo', 'Ativo', 'Ativo', 'Ativo', 'Ativo'])
    assert.doesNotMatch(cartoes, /Situação oficial/)
  }

  // ---------- Certificado (o PDF), M-610: o selo de Importação › Lotes
  {
    const celulasPdf = (html) => [...html.matchAll(/<td class="px-1 py-1 text-center" data-celula-pdf>([\s\S]*?)<\/td>/g)].map((m) => m[1])
    // Quem edita: com PDF, "PDF" (azul) com o menu Baixar / Substituir; sem PDF, "+ PDF" (tracejado).
    {
      const { state: s, downloads, baixados } = page()
      const com = row({ id: 'com' })
      const sem = row({ id: 'sem', produto: 'smartphone 4G S41 Plus', tem_pdf: false, pdf_nome: null })
      s.rows.value = [com, sem]
      const [c1, c2] = celulasPdf(semComentarios(await render(s)))
      assert.match(c1, /<button type="button" class="selo-pdf[^"]*" data-pdf="certificado"[^>]*>PDF<\/button>/)
      assert.match(c1, /data-menu-pdf/)
      assert.match(c1, /data-acao="pdf-baixar"[^>]*>[\s\S]*?Baixar\s*<\/button>/)
      assert.match(c1, /data-acao="pdf-substituir"[^>]*>[\s\S]*?Substituir\s*<\/button>/)
      assert.match(c2, /<button type="button" class="selo-pdf-vazio[^"]*" data-pdf="certificado"[^>]*>\+ PDF<\/button>/)
      assert.doesNotMatch(c2, /data-menu-pdf|>PDF</)
      for (const c of [c1, c2]) {
        assert.match(c, /<input type="file" accept="\.pdf,application\/pdf" class="hidden"/, 'a escolha do arquivo fica na célula')
        assert.doesNotMatch(c, /Sem PDF|Anexar<|Paperclip/)
      }
      // "+ PDF" e "Substituir" abrem a escolha do arquivo (o menu fecha).
      let cliques = 0
      s.guardarArquivoPdf('sem', { click: () => { cliques++ } })
      s.guardarArquivoPdf('com', { click: () => { cliques++ } })
      s.escolherPdf(sem)
      assert.equal(cliques, 1)
      s.abrirMenuPdf(com, true)
      assert.equal(s.menuPdf.value, 'com')
      s.escolherPdf(com)
      assert.equal(cliques, 2)
      assert.equal(s.menuPdf.value, null, 'o menu fecha ao escolher')
      // Linha ocupada: não abre.
      s.rowBusy.sem = true
      s.escolherPdf(sem)
      assert.equal(cliques, 2)
      delete s.rowBusy.sem
      // Baixar do menu: baixa o PDF da linha e fecha o menu.
      s.abrirMenuPdf(com, true)
      s.baixarDoMenu(com)
      assert.equal(s.menuPdf.value, null)
      await settle()
      assert.deepEqual(downloads, ['/api/financeiro/suprimentos/com/pdf'])
      assert.deepEqual(baixados, ['certificado.pdf'])
      // O "+ PDF" e o Substituir usam o mesmo attachPdf (8 MB, mesmas regras).
      assert.match(template, /<input v-if="canAttach"[\s\S]*?type="file"[\s\S]*?@change="attachPdf\(row, \$event\)" \/>/)
    }
    // Quem só vê: com PDF, "PDF" baixa direto (sem menu); sem PDF, "—".
    {
      const { state: s } = page({ isAdmin: false, user: { permissions: { financeiro_suprimentos: { view: true } } } })
      s.rows.value = [row({ id: 'com' }), row({ id: 'sem', tem_pdf: false, pdf_nome: null })]
      const [c1, c2] = celulasPdf(semComentarios(await render(s)))
      assert.match(c1, /<button type="button" class="selo-pdf[^"]*" data-pdf="certificado"[^>]*aria-label="Baixar PDF de Telefone"[^>]*>PDF<\/button>/)
      assert.doesNotMatch(c1, /data-menu-pdf|Substituir|type="file"/)
      assert.match(template, /<button v-else type="button" class="selo-pdf[^"]*" data-pdf="certificado"[\s\S]*?@click="downloadCertificate\(row\)"/)
      assert.equal(c2.trim(), '<span class="text-muted-foreground" data-pdf-vazio="certificado">—</span>')
      let cliques = 0
      s.guardarArquivoPdf('sem', { click: () => { cliques++ } })
      s.escolherPdf(s.rows.value[1])
      assert.equal(cliques, 0, 'quem só vê não anexa')
    }
    // O desenho do selo é o comum (globals.css), o mesmo de Importação › Lotes.
    const globais = fs.readFileSync(path.join(__dirname, '../assets/css/globals.css'), 'utf8')
    assert.match(globais, /\.selo-pdf \{\s*border: 1px solid rgb\(147, 197, 253\);\s*background-color: rgb\(239, 246, 255\);\s*color: rgb\(29, 78, 216\);/)
    assert.match(globais, /\.selo-pdf-vazio \{\s*border: 1px dashed rgb\(156, 163, 175\);/)
    assert.doesNotMatch(estilo, /\.selo-pdf/, 'sem cópia do selo nesta tela')
    const lotes = fs.readFileSync(path.join(__dirname, '../components/ImportacaoLotes.vue'), 'utf8')
    assert.doesNotMatch(lotes.slice(lotes.indexOf('<style')).replace(/\/\*[\s\S]*?\*\//g, ''), /\.selo-pdf/, 'Lotes usa o comum')
  }

  // ---------- nenhum texto da tela fala em "Fim"
  {
    const { state: s } = page()
    s.rows.value = [row()]
    const html = semComentarios(await render(s))
    assert.doesNotMatch(html.replace(/<dialog[\s\S]*<\/dialog>/, ''), /\bFim\b/)
  }

  // ---------- M-206: cartão do celular sem modelo; "Dados da fonte" fica como estava
  {
    const { state: s } = page()
    s.rows.value = [row({ id: 'sem', modelo: '' }), row({ id: 'com', modelo: 'USM003' })]
    const html = semComentarios(await render(s))
    const cartoes = html.slice(html.indexOf('aria-label="Certificações por produto"'), html.indexOf('</section>'))
    assert.equal((cartoes.match(/>Modelo do certificado não informado</g) || []).length, 1)
    assert.doesNotMatch(cartoes, />Modelo não informado</)
    // O texto dos órgãos na janela "Dados da fonte" não muda.
    assert.match(template, /<dt>Modelos<\/dt>/)
    assert.match(template, /<dt>Modelo<\/dt>/)
  }

  console.log('PASS: M-68 —Início fora, Validade, Certificado com caixas (Anvisa) e Situação oficial curta')
}
run().catch((error) => { console.error(error); process.exitCode = 1 })
