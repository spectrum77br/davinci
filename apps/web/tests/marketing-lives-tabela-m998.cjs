// Run from apps/web: node tests/marketing-lives-tabela-m998.cjs
// M-998 (Prévia 177, aprovada pelo dono em 17/12/2026): Marketing › Lives em TABELA. A tela de
// VERDADE (components/MarketingLives.vue) montada no jsdom (tests/marketing-lives-montar.cjs), com
// as peças de verdade (Layout, os botões de filtro, a seleção) e um dublê do servidor com as regras
// da M-997. Só lives e produtos de mentira; nenhuma rede. Confere:
//  1. título "Lives" sem símbolo e sem a frase; sem "0 gravando · …";
//  2. a barra: Buscar | Plataforma | Conta | Usuário | Layout | Excel | Atualizar | + Incluir | seleção;
//  3. a tabela: as colunas ligadas e as desligadas no Layout (guardadas no navegador), a ordem
//     (início mais novo primeiro), o texto de cada célula, o "Abrir" do MEGA, o Tempo de quem está
//     gravando, o erro e o "robô sem sinal" no title da linha;
//  4. a busca e os filtros (o da barra é o mesmo do "Filtrar" do Layout; botão cheio quando ligado);
//  5. o Excel só com as linhas e colunas à vista; o Atualizar limpa a seleção e relê;
//  6. a janela: produtos do Estoque (até 8, a 1ª na cor do cabeçalho, etiquetas com ×, teclado),
//     o link do MEGA (colar; travado quando veio do gravador; inválido avisa),
//     NÚMEROS DA LIVE (o que veio da plataforma travado; o resto à mão; Tempo calculado; fim antes
//     do início avisa) e o PATCH só com o que mudou.
// M-1034 (Prévia 184, 17/12/2026): "Quem apresenta" saiu (coluna, filtro, Excel e janela) e virou o
// Usuário (a caixa com os ativos; no Incluir quem está logado, no Editar o da live; vai só quando
// mudou e a tabela mostra o nome novo); sem os textos de ajuda ("Escrito antes", "Só produtos…",
// "A gravação já começou", "veio da plataforma"), com as travas iguais.
const assert = require('node:assert/strict')
const { window, TELA, LOJAS, PRODUTOS, USUARIOS, EU, uuid, live, dubleServidor, montar, esperar, texto } = require('./marketing-lives-montar.cjs')

const tpl = TELA.descriptor.template.content
const script = TELA.descriptor.scriptSetup.content
const dormir = (ms) => new Promise((r) => setTimeout(r, ms))
const MEGA = `https://mega.nz/file/AbCdEfGh#${'k'.repeat(43)}`

// O Excel: o Blob baixado (o .xlsx vai sem compressão: o XML da planilha se lê nos bytes).
const baixados = []
URL.createObjectURL = (blob) => { baixados.push({ blob }); return `blob:${baixados.length}` }
URL.revokeObjectURL = () => {}
window.HTMLAnchorElement.prototype.click = function () {
  if (this.download) baixados[baixados.length - 1].nome = this.download
  else this.dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true }))
}
const planilha = async () => Buffer.from(await baixados[baixados.length - 1].blob.arrayBuffer()).toString('utf8')

// O código: a peça do padrão (não outra).
assert.match(script, /useOrdemColunas\(COLUNAS_LIVES, \{ chave: 'marketing\.lives\.colunas' \}\)/)
assert.match(script, /gerarXlsx\(linhasExcelLives\(naTela\.value, colunasVisiveis\.value, agora\.value\), 'Lives'\)/)
assert.match(tpl, /<button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar"/)
assert.doesNotMatch(tpl, /recarregar/, 'o "recarregar" saiu')

const agoraMenos = (min) => new Date(Date.now() - min * 60000).toISOString()

;(async () => {
  // ─────────────── 1–5: a tabela, a barra, a busca, os filtros, o Excel
  {
    localStorage.clear()
    const lives = [
      live(1, 'gravada', {
        inicio_em: '2026-12-10T23:00:00Z', fim_em: '2026-12-11T00:30:00Z', duracao_s: 5400, link_mega: MEGA,
        metricas: { espectadores_media: 52.4, total_espectadores: 1500, seguidores_ganhos: 7, curtidas: 3, espectadores_pico: 80 },
        produtos_codigos: ['zz082', 'zz017'], produtos_lista: [PRODUTOS[0], PRODUTOS[1]], created_by_nome: 'Ana de mentira',
      }),
      live(2, 'gravando', {
        plataforma: 'shopee', link: 'https://live.shopee.com.br/share?session=2', integration_id: LOJAS[1].id, loja: LOJAS[1].nome,
        inicio_em: agoraMenos(42.5), robo_visto_em: agoraMenos(10), metricas: null, produtos: 'Mala ABS 28', created_by_nome: 'Bia de mentira',
      }),
      live(3, 'erro', { erro: 'a live não começou', loja: null, integration_id: null, created_at: '2026-12-12T12:00:00Z', created_by_nome: null }),
      live(4, 'aguardando', { created_at: '2026-12-01T12:00:00Z', created_by_nome: 'Ana de mentira' }),
    ]
    const t = montar({ servidor: dubleServidor({ lives }) })
    await esperar()

    // 1. Título sem símbolo e sem frase; sem a linha da contagem.
    assert.equal(texto(t.$('h2')), 'Lives')
    assert.equal(t.$('h2 [data-icone]'), null)
    assert.doesNotMatch(texto(t.el), /Cole o link de compartilhar|gravando ·|gravada\(s\)/)

    // 2. A barra, nesta ordem.
    const barra = t.$('[data-barra="lives"]')
    const ordem = ['[data-campo="busca-lives"]', '[data-acao="lives-plataforma"]', '[data-acao="lives-conta"]', '[data-acao="lives-usuario"]',
      '[data-acao="layout"]', '[data-acao="excel"]', '[data-acao="atualizar"]', '[data-acao="incluir"]', '[data-acao="selecionar-todos"]']
      .map((s) => [...barra.querySelectorAll('*')].indexOf(barra.querySelector(s)))
    assert.ok(ordem.every((x, k) => x >= 0 && (k === 0 || x > ordem[k - 1])), `a ordem da barra (${ordem})`)
    assert.equal(t.$('[data-campo="busca-lives"]').placeholder, 'Buscar live…')
    assert.match(t.$('[data-acao="atualizar"]').className, /btn-primary/)
    assert.doesNotMatch(t.$('[data-acao="incluir"]').className, /btn-primary/)

    // 3. As colunas ligadas (as outras desligadas no Layout) e a ordem das linhas.
    assert.deepEqual(t.cabecalhos(), ['Plataforma', 'Conta', 'Usuário', 'Descrição', 'Início', 'Fim', 'Tempo (min)',
      'Espectadores média', 'Espectadores total', 'Seguidores', 'Live'])
    const doLayout = t.$$('[data-menu-layout] [data-layout-item]').map((x) => [x.dataset.layoutItem, x.querySelector('input').checked])
    assert.deepEqual(doLayout.filter(([, v]) => !v).map(([k]) => k), ['cadastrada', 'comentarios', 'compartilhamentos', 'curtidas',
      'espectadores_pico', 'link', 'observacao', 'situacao'], 'as desligadas A–Z')
    assert.ok(!t.$('[data-menu-layout] [data-layout-item="apresentador"]'), 'M-1034: sem "Quem apresenta" no Layout')
    assert.deepEqual(t.linhas().map((l) => l.dataset.live), [uuid(2), uuid(3), uuid(1), uuid(4)], 'início mais novo primeiro (sem início: cadastro)')
    // As células.
    const c1 = (c) => texto(t.celula(uuid(1), c))
    assert.deepEqual(['conta', 'usuario', 'descricao', 'inicio', 'fim', 'tempo', 'espectadores_media', 'total_espectadores', 'seguidores'].map(c1),
      ['Loja TikTok de mentira', 'Ana de mentira', 'Mala de mentira azul 20, Mala de mentira preta 24', '10/12/2026 20:00', '10/12/2026 21:30',
        '90', '52', '1.500', '7'])
    const simbolo = t.celula(uuid(1), 'plataforma')
    assert.equal(texto(simbolo), '', 'só o símbolo')
    assert.equal(simbolo.querySelector('[title]').title, 'TikTok', 'o nome no title')
    assert.equal(simbolo.querySelector('[data-simbolo]').dataset.simbolo, 'tiktok')
    assert.equal(simbolo.querySelector('[data-simbolo]').dataset.tamanho, '16')
    const abrir = t.celula(uuid(1), 'live').querySelector('a')
    assert.equal(texto(abrir), 'Abrir')
    assert.equal(abrir.getAttribute('href'), MEGA)
    assert.equal(abrir.target, '_blank')
    assert.match(abrir.className, /text-primary/)
    assert.equal(texto(t.celula(uuid(4), 'live')), '—', 'sem link: "—"')
    assert.equal(texto(t.celula(uuid(2), 'descricao')), 'Mala ABS 28', 'live antiga: o texto de antes')
    assert.equal(texto(t.celula(uuid(2), 'tempo')), '42', 'gravando: minutos até agora')
    assert.equal(texto(t.celula(uuid(2), 'espectadores_media')), '—')
    assert.equal(texto(t.celula(uuid(3), 'conta')), '—')
    assert.match(t.celula(uuid(1), 'descricao').className, /text-left/)
    assert.equal(t.linha(uuid(3)).title, 'a live não começou', 'o erro no title')
    assert.match(t.linha(uuid(2)).title, /^O robô do Mac não dá sinal há 1\d min\./, 'o robô parado no title da gravando')
    assert.equal(t.linha(uuid(1)).title, '')
    // Ligar Situação no Layout: aparece no fim, com o texto simples; guardado neste navegador.
    await t.clicar(t.$('[data-menu-layout] [data-layout-item="situacao"] input'))
    assert.equal(t.cabecalhos().at(-1), 'Situação')
    assert.deepEqual(t.linhas().map((l) => texto(l.querySelector('[data-celula="situacao"]'))), ['Gravando', 'Erro', 'Gravada', 'Aguardando'])
    assert.ok(!localStorage.getItem('marketing.lives.colunasOcultas').split(',').includes('situacao'))
    // Excel: só as linhas e as colunas à vista (aqui todas as linhas, 12 colunas).
    await t.clicar('[data-acao="excel"]')
    assert.match(baixados.at(-1).nome, /^marketing-lives-\d{4}-\d{2}-\d{2}\.xlsx$/)
    let xml = await planilha()
    for (const v of ['Plataforma', 'Situação', 'Shopee', 'Mala de mentira azul 20, Mala de mentira preta 24', MEGA, 'Erro']) assert.ok(xml.includes(v), `no Excel: ${v}`)
    assert.ok(!xml.includes('Cadastrada em') && !xml.includes('Quem apresenta'), 'coluna desligada fora do Excel')
    assert.ok(xml.includes('<v>1500</v>'), 'número como número')

    // 4. A busca (em todos os textos) e os filtros.
    await t.digitar('[data-campo="busca-lives"]', 'preta 24')
    assert.deepEqual(t.linhas().map((l) => l.dataset.live), [uuid(1)])
    await t.digitar('[data-campo="busca-lives"]', 'BIA DE')
    assert.deepEqual(t.linhas().map((l) => l.dataset.live), [uuid(2)])
    await t.digitar('[data-campo="busca-lives"]', 'nada disso')
    assert.equal(texto(t.$('[data-vazio]')), 'Nenhuma live com este filtro.')
    await t.digitar('[data-campo="busca-lives"]', '')
    // Plataforma ▾: as opções A–Z com o símbolo; desmarcar a Shopee.
    const menuPlat = t.$('[data-menu-filtro="lives-plataforma"]')
    assert.deepEqual([...menuPlat.querySelectorAll('[data-opcao]')].map((o) => [o.dataset.opcao, texto(o), !!o.querySelector('[data-simbolo]')]),
      [['shopee', 'Shopee', true], ['tiktok', 'TikTok', true]])
    assert.doesNotMatch(t.$('[data-acao="lives-plataforma"]').className, /bg-primary/)
    for (const a of ['lives-plataforma', 'lives-conta', 'lives-usuario']) assert.match(t.$(`[data-acao="${a}"]`).className, /\bh-7\b/, `${a} na altura da barra`)
    await t.clicar(menuPlat.querySelector('[data-opcao="shopee"] input'))
    assert.deepEqual(t.linhas().map((l) => l.dataset.live), [uuid(3), uuid(1), uuid(4)])
    assert.match(t.$('[data-acao="lives-plataforma"]').className, /bg-primary/, 'botão cheio com o filtro ligado')
    assert.match(t.$('[data-acao="layout"]').className, /bg-primary/, 'o Layout também mostra')
    // O mesmo filtro no "Filtrar" da coluna Plataforma do Layout.
    const filtrarPlat = t.$('[data-menu-layout] [data-ordem-item="plataforma"] button[aria-label="Filtro ligado: Plataforma"]')
    assert.ok(filtrarPlat, 'o Layout diz "Filtro ligado" na Plataforma')
    await t.clicar(filtrarPlat)
    const quadro = t.$('[data-menu-layout] [data-quadro="plataforma"]')
    const caixaShopee = [...quadro.querySelectorAll('label')].find((l) => texto(l) === 'Shopee')?.querySelector('input')
    assert.ok(caixaShopee, 'o Filtrar da Plataforma no Layout')
    assert.equal(caixaShopee.checked, false, 'o mesmo filtro')
    await t.clicar(caixaShopee)
    assert.equal(t.linhas().length, 4, 'marcar no Layout volta na barra também')
    assert.equal(menuPlat.querySelector('[data-opcao="shopee"] input').checked, true)
    // Conta ▾ (com "(em branco)") e Usuário ▾.
    const contas = [...t.$('[data-menu-filtro="lives-conta"]').querySelectorAll('[data-opcao]')].map((o) => texto(o))
    assert.deepEqual(contas, ['Loja Shopee de mentira', 'Loja TikTok de mentira', '(em branco)'])
    await t.clicar(t.$('[data-menu-filtro="lives-usuario"] [data-acao="filtro-limpar"]'))
    assert.equal(t.linhas().length, 0)
    await t.clicar(t.$('[data-menu-filtro="lives-usuario"] [data-opcao="Ana de mentira"] input'))
    assert.deepEqual(t.linhas().map((l) => l.dataset.live), [uuid(1), uuid(4)])
    // Excel com o filtro: só as 2.
    await t.clicar('[data-acao="excel"]')
    xml = await planilha()
    assert.ok(!xml.includes('Bia de mentira') && !xml.includes('Shopee'), 'só as linhas à vista')
    // Trocar o filtro limpa a seleção; o Atualizar também e relê.
    await t.clicar(t.caixa(uuid(1)))
    assert.equal(t.contador(), '2 lives · 1 selecionada')
    await t.clicar(t.$('[data-menu-filtro="lives-usuario"] [data-acao="filtro-marcar-todas"]'))
    assert.equal(t.contador(), '4 lives · 0 selecionadas', 'o filtro limpou a seleção')
    await t.clicar(t.caixa(uuid(1)))
    const lidas = t.leituras()
    await t.clicar('[data-acao="atualizar"]')
    assert.equal(t.leituras(), lidas + 1)
    assert.equal(t.contador(), '4 lives · 0 selecionadas', 'o Atualizar limpou')
    t.fechar()
    // A coluna ligada fica guardada neste navegador.
    const t2 = montar({ servidor: dubleServidor({ lives }) })
    await esperar()
    assert.equal(t2.cabecalhos().at(-1), 'Situação')
    t2.fechar()
    localStorage.clear()
  }

  // ─────────────── 6. A janela: Incluir com produtos, MEGA e números
  {
    const servidor = dubleServidor({ lives: [live(1, 'gravada')] })
    const t = montar({ servidor })
    await esperar()
    await t.clicar('[data-acao="incluir"]')
    assert.equal(t.tituloEdicao(), 'Incluir live')
    assert.ok(t.edicao().querySelector('[data-acao="fechar"][aria-label="Fechar"]'), 'Fechar no canto')
    const rotulos = [...t.edicao().querySelectorAll('label, legend')].map((x) => texto(x).split(' ').slice(0, 2).join(' '))
    // M-1034: o rótulo Usuário (a caixa tem os nomes dentro: só a 1ª palavra conta).
    assert.ok([...t.edicao().querySelectorAll('label')].some((x) => texto(x).split(' ')[0] === 'Usuário'), 'campo Usuário')
    for (const r of ['Link da', 'Conta *', 'Descrição', 'Live (link', 'Números da', 'Início', 'Fim', 'Espectadores média',
      'Espectadores total', 'Seguidores', 'Tempo (min)', 'Observação']) assert.ok(rotulos.includes(r), `campo ${r}`)
    assert.ok(!rotulos.includes('Quem apresenta'), 'M-1034: sem "Quem apresenta"')
    assert.equal(t.edicao().querySelector('#live-apresentador'), null)
    // M-1034: o Usuário é a caixa de escolha (como a Conta), com os ativos A–Z e quem está logado já escolhido.
    assert.equal(t.campo('usuario').tagName, 'SELECT')
    assert.equal(t.campo('usuario').className, t.campo('conta').className, 'o mesmo visual da caixa Conta')
    assert.deepEqual([...t.campo('usuario').options].map((o) => [o.value, texto(o)]), USUARIOS.map((u) => [u.id, u.nome]))
    assert.equal(t.campo('usuario').value, EU.id, 'no Incluir já vem quem está logado')
    assert.ok(servidor.calls.some((c) => c.method === 'GET' && c.url === '/api/marketing/lives/usuarios'))
    await t.digitar(t.campo('link'), 'https://www.tiktok.com/@zzteste-m998/live')
    assert.equal(texto(t.edicao().querySelector('[data-plataforma-form]')), 'TikTok')
    assert.ok(t.edicao().querySelector('[data-plataforma-form] [data-simbolo="tiktok"]'), 'o símbolo da plataforma embaixo do link')
    await t.digitar(t.campo('conta'), LOJAS[0].id, 'change')
    // Produtos: digita, espera, a lista (Descrição à esquerda, código à direita, a 1ª na cor do cabeçalho).
    const caixaProduto = t.edicao().querySelector('[data-campo="busca-produto"]')
    await t.digitar(caixaProduto, 'mala')
    await dormir(300)
    await esperar()
    assert.deepEqual(servidor.calls.filter((c) => c.url === '/api/marketing/lives/produtos').map((c) => c.query), [{ q: 'mala' }])
    let opcoes = [...t.edicao().querySelectorAll('[data-lista-produtos] [data-sugestao]')]
    assert.deepEqual(opcoes.map((o) => [...o.querySelectorAll('span')].map(texto)), [['Mala de mentira azul 20', 'zz082'], ['Mala de mentira preta 24', 'zz017']])
    assert.match(opcoes[0].getAttribute('style') || '', /--tema-cabecalho/, 'a 1ª na cor do cabeçalho do tema')
    assert.equal(opcoes[1].getAttribute('style'), null)
    // A lista fecha quando o foco sai da caixa (não fica por cima do MEGA e dos números) e volta ao
    // voltar para a caixa; Esc fecha só a lista, mesmo a de "Nenhum produto…" (revisão).
    caixaProduto.dispatchEvent(new window.FocusEvent('blur'))
    await esperar()
    assert.equal(t.edicao().querySelector('[data-lista-produtos]'), null, 'fecha ao sair da caixa')
    caixaProduto.dispatchEvent(new window.FocusEvent('focus'))
    await esperar()
    assert.ok(t.edicao().querySelector('[data-lista-produtos]'), 'volta ao voltar para a caixa')
    // Teclado: seta para baixo e Enter escolhem a 2ª.
    caixaProduto.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    await esperar()
    caixaProduto.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await esperar()
    // Esc com a lista "Nenhum produto…": fecha a lista, a janela fica.
    await t.digitar(caixaProduto, 'nada disso')
    await dormir(300)
    await esperar()
    assert.equal(texto(t.edicao().querySelector('[data-lista-produtos]')), 'Nenhum produto Simples com esse texto.')
    caixaProduto.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await esperar()
    assert.equal(t.edicao().querySelector('[data-lista-produtos]'), null)
    assert.ok(t.edicao(), 'a janela continua aberta')
    // Mouse: a 1ª.
    await t.digitar(caixaProduto, 'zz0')
    await dormir(300)
    await esperar()
    opcoes = [...t.edicao().querySelectorAll('[data-lista-produtos] [data-sugestao]')]
    assert.deepEqual(opcoes.map((o) => o.dataset.sugestao), ['zz082', 'zz030'], 'a já escolhida não aparece de novo')
    opcoes[0].dispatchEvent(new window.MouseEvent('mousedown', { bubbles: true, cancelable: true }))
    await esperar()
    const etiquetas = () => [...t.edicao().querySelectorAll('[data-produtos-escolhidos] [data-produto]')]
    assert.deepEqual(etiquetas().map((e) => [e.dataset.produto, texto(e)]), [['zz017', 'Mala de mentira preta 24'], ['zz082', 'Mala de mentira azul 20']])
    assert.match(etiquetas()[0].className, /bg-muted/)
    assert.match(etiquetas()[0].className, /text-xs/)
    assert.equal(t.edicao().querySelector('[data-lista-produtos]'), null, 'a lista fecha ao escolher')
    // O × tira.
    await t.clicar(etiquetas()[1].querySelector('[data-acao="tirar-produto"]'))
    assert.deepEqual(etiquetas().map((e) => e.dataset.produto), ['zz017'])
    // M-1034: sem o texto de ajuda dos produtos.
    assert.doesNotMatch(texto(t.edicao().querySelector('[data-campo="produtos"]')), /Só produtos de composição|Escrito antes/)
    // O link do MEGA colado: inválido avisa e não deixa salvar.
    await t.digitar(t.campo('link_mega'), 'https://mega.nz/folder/AbCd#chave')
    assert.equal(texto(t.edicao().querySelector('[data-erro-campo="link_mega"]')), 'Esse é o link de uma pasta da MEGA. Abra o vídeo e copie o link do próprio vídeo')
    await t.digitar(t.campo('espectadores_media'), '1,5')
    assert.equal(texto(t.edicao().querySelector('[data-erro-campo="espectadores_media"]')), 'Só número inteiro (ex.: 1.500)')
    await t.salvar()
    assert.equal(texto(t.edicao().querySelector('[data-erro-janela]')), 'Confira os campos em vermelho.')
    assert.equal(servidor.calls.filter((c) => c.method === 'POST' && c.url === '/api/marketing/lives').length, 0)
    await t.digitar(t.campo('link_mega'), MEGA)
    await t.digitar(t.campo('espectadores_media'), '1.200')
    // Fim antes do início avisa; Tempo calculado.
    await t.digitar(t.campo('inicio_em'), '2026-12-17T20:00')
    await t.digitar(t.campo('fim_em'), '2026-12-17T19:00')
    assert.equal(texto(t.edicao().querySelector('[data-erro-campo="fim_em"]')), 'O Fim tem de ser depois do Início')
    assert.equal(t.campo('tempo').value, '')
    await t.digitar(t.campo('fim_em'), '2026-12-17T21:45')
    assert.equal(t.edicao().querySelector('[data-erro-campo="fim_em"]'), null)
    assert.equal(t.campo('tempo').value, '105')
    assert.equal(t.campo('tempo').readOnly, true, 'Tempo só leitura')
    await t.salvar()
    assert.equal(t.edicao(), null, 'cadastrou')
    const post = servidor.calls.filter((c) => c.method === 'POST' && c.url === '/api/marketing/lives').at(-1).body
    assert.deepEqual(post, {
      link: 'https://www.tiktok.com/@zzteste-m998/live', integration_id: LOJAS[0].id, observacao: '',
      produtos_codigos: ['zz017'], link_mega: MEGA, inicio_em: '2026-12-17T20:00:00', fim_em: '2026-12-17T21:45:00', espectadores_media: 1200,
    })
    const nova = servidor.banco.lives.find((l) => l.link.includes('zzteste-m998'))
    assert.equal(texto(t.celula(nova.id, 'descricao')), 'Mala de mentira preta 24')
    assert.equal(texto(t.celula(nova.id, 'espectadores_media')), '1.200')
    assert.equal(texto(t.celula(nova.id, 'usuario')), EU.nome, 'sem mudar: quem está logado')
    // M-1034: Incluir escolhendo outro Usuário manda o usuario_id; a tabela mostra o nome da resposta.
    await t.clicar('[data-acao="incluir"]')
    await t.digitar(t.campo('link'), 'https://www.tiktok.com/@zzteste-m1034/live')
    await t.digitar(t.campo('conta'), LOJAS[0].id, 'change')
    await t.digitar(t.campo('usuario'), USUARIOS[1].id, 'change')
    await t.salvar()
    assert.equal(t.edicao(), null, 'cadastrou')
    assert.deepEqual(servidor.calls.filter((c) => c.method === 'POST' && c.url === '/api/marketing/lives').at(-1).body,
      { link: 'https://www.tiktok.com/@zzteste-m1034/live', integration_id: LOJAS[0].id, usuario_id: USUARIOS[1].id, observacao: '' })
    const outra = servidor.banco.lives.find((l) => l.link.includes('zzteste-m1034'))
    assert.equal(texto(t.celula(outra.id, 'usuario')), 'Bia de mentira')
    t.fechar()
  }

  // ─────────────── 6. A janela: Editar — o que veio da plataforma travado, o resto à mão
  {
    const gravada = live(1, 'gravada', {
      produtos: 'Mala ABS 28', link_mega: MEGA,
      metricas: { espectadores_media: 61, espectadores_pico: 90 },
      da_plataforma: ['inicio_em', 'fim_em', 'duracao_s', 'espectadores_media', 'link_mega'],
    })
    const shopee = live(2, 'gravada', {
      plataforma: 'shopee', link: 'https://live.shopee.com.br/share?session=2', integration_id: LOJAS[1].id, loja: LOJAS[1].nome,
      metricas: null, link_mega: null, inicio_em: '2026-12-15T23:00:00Z', fim_em: null, duracao_s: null, da_plataforma: ['inicio_em'],
      produtos: null, produtos_codigos: ['zz030'], produtos_lista: [PRODUTOS[2]],
    })
    const arquivada = live(3, 'aguardando', { integration_id: null, loja: 'Conta que saiu de mentira' })
    const servidor = dubleServidor({ lives: [gravada, shopee, arquivada], produtosFora: true })
    const t = montar({ servidor })
    await esperar()
    await t.clicar(t.celula(uuid(1), 'conta'))
    assert.equal(t.tituloEdicao(), 'Editar live')
    // M-1034: sem "Escrito antes" e sem "veio da plataforma"; as travas continuam.
    assert.doesNotMatch(texto(t.edicao()), /Escrito antes|veio da plataforma|Só produtos de composição|A gravação já começou/)
    assert.equal(t.campo('link').disabled, true, 'gravada: o link continua travado')
    assert.equal(t.campo('usuario').value, USUARIOS[3].id, 'no Editar, o Usuário da live')
    for (const k of ['inicio_em', 'fim_em', 'espectadores_media']) {
      assert.equal(t.campo(k).disabled, true, `${k} travado`)
      assert.match(t.campo(k).className, /disabled:bg-muted/, `${k} com fundo cinza`)
      assert.equal(t.edicao().querySelector(`[data-veio="${k}"]`), null)
    }
    assert.equal(t.campo('inicio_em').value, '2026-11-03T18:00', 'o início em São Paulo (21:00 UTC)')
    assert.equal(t.campo('espectadores_media').value, '61')
    assert.equal(t.campo('link_mega').disabled, true)
    assert.equal(texto(t.edicao().querySelector('[data-veio="link_mega"]')), 'veio do gravador')
    for (const k of ['total_espectadores', 'seguidores_ganhos']) {
      assert.equal(t.campo(k).disabled, false, `${k} vazio: editável`)
      assert.equal(t.edicao().querySelector(`[data-veio="${k}"]`), null)
    }
    assert.equal(t.campo('tempo').value, '60', 'a duração do robô')
    await t.digitar(t.campo('seguidores_ganhos'), '12')
    await t.salvar()
    const patch = servidor.calls.filter((c) => c.method === 'PATCH').at(-1)
    assert.deepEqual(patch.body, { seguidores_ganhos: 12 }, 'só o que mudou; o travado não vai')
    assert.equal(t.edicao(), null)
    assert.equal(servidor.banco.lives.find((l) => l.id === uuid(1)).metricas.seguidores_ganhos, 12)
    // Live da Shopee sem números do robô: a pessoa preenche; o início do robô fica travado.
    await t.clicar(t.celula(uuid(2), 'conta'))
    assert.equal(t.campo('inicio_em').disabled, true)
    assert.equal(t.campo('fim_em').disabled, false)
    assert.equal(t.campo('link_mega').disabled, false, 'o gravador ainda não mandou: dá para colar')
    assert.deepEqual([...t.edicao().querySelectorAll('[data-produto]')].map((e) => texto(e)), ['Nécessaire de mentira'])
    // O Estoque fora: a busca avisa embaixo da caixa.
    await t.digitar(t.edicao().querySelector('[data-campo="busca-produto"]'), 'mala')
    await dormir(300)
    await esperar()
    assert.equal(texto(t.edicao().querySelector('[data-erro-produto]')), 'O Estoque não respondeu. Tente de novo em um minuto.')
    await t.digitar(t.campo('fim_em'), '2026-12-15T21:30')
    assert.equal(t.campo('tempo').value, '90', 'Tempo do Início (da plataforma) ao Fim (à mão)')
    for (const [k, v] of [['espectadores_media', '45'], ['total_espectadores', '2.300'], ['seguidores_ganhos', '4']]) await t.digitar(t.campo(k), v)
    await t.salvar()
    assert.deepEqual(servidor.calls.filter((c) => c.method === 'PATCH').at(-1).body,
      { fim_em: '2026-12-15T21:30:00', espectadores_media: 45, total_espectadores: 2300, seguidores_ganhos: 4 })
    assert.deepEqual(['espectadores_media', 'total_espectadores', 'seguidores'].map((c) => texto(t.celula(uuid(2), c))), ['45', '2.300', '4'])
    // Esvaziar um número à mão manda null.
    await t.clicar(t.celula(uuid(2), 'conta'))
    await t.digitar(t.campo('seguidores_ganhos'), '')
    await t.salvar()
    assert.deepEqual(servidor.calls.filter((c) => c.method === 'PATCH').at(-1).body, { seguidores_ganhos: null })
    // M-1034: trocar o Usuário no Editar manda só o usuario_id; a coluna mostra o nome novo.
    await t.clicar(t.celula(uuid(2), 'conta'))
    await t.digitar(t.campo('usuario'), USUARIOS[0].id, 'change')
    await t.salvar()
    assert.deepEqual(servidor.calls.filter((c) => c.method === 'PATCH').at(-1).body, { usuario_id: USUARIOS[0].id })
    assert.equal(texto(t.celula(uuid(2), 'usuario')), 'Ana de mentira')
    // A conta que saiu da lista (arquivada): fica a de antes, sem pedir de novo.
    await t.clicar(t.celula(uuid(3), 'usuario'))
    assert.equal(t.campo('conta').selectedOptions[0].textContent.trim(), 'Conta que saiu de mentira')
    await t.digitar(t.campo('observacao'), 'só a observação')
    await t.salvar()
    assert.deepEqual(servidor.calls.filter((c) => c.method === 'PATCH').at(-1).body, { observacao: 'só a observação' })
    assert.equal(servidor.banco.lives.find((l) => l.id === uuid(3)).loja, 'Conta que saiu de mentira', 'a conta continua')
    // Salvar sem mudar nada não chama o servidor.
    const antes = servidor.calls.length
    await t.clicar(t.celula(uuid(3), 'usuario'))
    await t.salvar()
    assert.equal(servidor.calls.length, antes)
    assert.equal(t.edicao(), null)
    t.fechar()
  }

  // ─────────────── o 409 do servidor aparece na janela (outra pessoa/robô mudou no meio)
  {
    const l = live(1, 'gravada', { da_plataforma: ['inicio_em', 'fim_em', 'duracao_s'], metricas: null })
    const servidor = dubleServidor({ lives: [l] })
    const t = montar({ servidor })
    await esperar()
    await t.clicar(t.celula(uuid(1), 'conta'))
    servidor.banco.lives[0].da_plataforma.push('total_espectadores') // o robô mandou enquanto a janela estava aberta
    await t.digitar(t.campo('total_espectadores'), '10')
    await t.salvar()
    assert.equal(texto(t.edicao().querySelector('[data-erro-janela]')), 'Esse dado veio da plataforma e não muda pela janela')
    t.fechar()
  }

  console.log('marketing-lives-tabela-m998: ok')
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
