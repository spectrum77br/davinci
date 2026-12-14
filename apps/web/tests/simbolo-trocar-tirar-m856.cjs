// Run from apps/web: node tests/simbolo-trocar-tirar-m856.cjs
// Prévia 152 (M-856/M-857/M-858, 13/12/2026): a peça "Símbolo/Logo com Trocar e Tirar"
// (components/SimboloTrocarTirar.vue), a MESMA para as três telas (Redes sociais, Marcas x sites e Zap). É a
// coluna Símbolo do cadastro Plataforma (M-783) virada peça. Trava:
//  - o desenho: imagem 22×22 object-contain (o logo largo até `larguraMax`), "Trocar" text-xs text-primary,
//    "Tirar" text-xs text-muted-foreground (hover vermelho) só com imagem própria, sem ponto entre eles;
//    sem imagem: o slot `vazio` ("—"); quem não edita vê só a imagem;
//  - os cliques param na peça (a linha não abre a janela de editar);
//  - Trocar confere formato e tamanho ANTES de mandar (nada vai ao servidor) e manda PUT multipart `file`
//    para a rota; deu certo → `trocou` com a resposta; recusa → `erro` com a frase do servidor;
//  - Tirar manda DELETE; `podeTirar: false` nunca mostra o Tirar (o logo da marca no Zap);
//  - a cor de fundo (`fundo`, o logo branco da 7buyers) e a imagem que não carrega (cai no "—").
const assert = require('node:assert/strict')
const Vue = require('vue')
const { renderToString } = require('vue/server-renderer')
const { pecaSimbolo, montarSimbolo, fonte } = require('./simbolo-peca.cjs')

const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const assentar = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r)) }
const recusa = (status, detail) => Object.assign(new Error(`[API] ${status}`), { data: { detail } })
const arquivo = (nome, tipo, tamanho) => ({ name: nome, type: tipo, size: tamanho })

function apiFalsa({ falhar = null } = {}) {
  const chamadas = []
  const api = async (url, { method = 'GET', body } = {}) => {
    chamadas.push([method, url, body])
    if (falhar) throw falhar
    return { id: 'x', simbolo: '/api/publico/rede/x/simbolo?v=2', url, method }
  }
  return { api, chamadas }
}

async function html(props, slots = {}) {
  const { api } = apiFalsa()
  const app = Vue.createSSRApp({ render: () => Vue.h(pecaSimbolo({ api }), props, slots) })
  app.config.warnHandler = () => {}
  return (await renderToString(app)).replace(/<!--[\s\S]*?-->/g, '')
}

;(async () => {
  // ─────────────── o desenho
  {
    // Com imagem própria, para quem edita: imagem 22×22 + Trocar + Tirar, sem ponto.
    const h = await html({ src: '/api/publico/rede/1/simbolo?v=1', proprio: true, podeEditar: true, rota: '/api/x/1/simbolo', rotulo: 'o símbolo do Instagram' })
    assert.match(h, /<img src="\/api\/publico\/rede\/1\/simbolo\?v=1" alt aria-hidden="true" class="inline-block shrink-0 object-contain" style="width:22px;height:22px;" data-simbolo="imagem">/)
    assert.equal(texto(h), 'Trocar Tirar', 'Trocar e Tirar, sem ponto e sem "da marca"')
    assert.doesNotMatch(texto(h), /·/)
    assert.match(h, /<button type="button" class="text-xs text-primary hover:underline disabled:opacity-40" aria-label="Trocar o símbolo do Instagram" data-acao="trocar">/)
    assert.match(h, /<button type="button" class="text-xs text-muted-foreground hover:text-destructive hover:underline disabled:opacity-40" aria-label="Tirar o símbolo do Instagram" data-acao="tirar">/)
    assert.match(h, /<input type="file" accept="image\/png,image\/jpeg,image\/svg\+xml,\.png,\.jpg,\.jpeg,\.svg" class="hidden" data-campo="arquivo">/, 'os formatos do Símbolo da Plataforma')
    // Sem imagem própria: "—" + Trocar (sem Tirar).
    const v = await html({ src: null, proprio: false, podeEditar: true, rota: '/api/x/1/simbolo', rotulo: 'o símbolo da Teste' })
    assert.equal(texto(v), '— Trocar')
    assert.doesNotMatch(v, /data-acao="tirar"/)
    assert.match(v, /data-simbolo="vazio"/)
    // Imagem de reserva (o logo fixo da assinatura) sem imagem própria: imagem + Trocar, sem Tirar.
    const r = await html({ src: '/logo-fixo.png', proprio: false, podeEditar: true, rota: '/api/marcas/1/logo', rotulo: 'o logo da uranyx', larguraMax: 64 })
    assert.match(r, /style="height:22px;width:auto;max-width:64px;"/, 'logo largo até 64 px')
    assert.equal(texto(r), 'Trocar')
    // Quem não edita: só a imagem (nem o campo do arquivo).
    const so = await html({ src: '/a.png', proprio: true, podeEditar: false, rota: '/api/x/1/simbolo', rotulo: 'x' })
    assert.doesNotMatch(so, /data-acao=|type="file"/)
    assert.equal(texto(so), '')
    // Sem rota (não há onde gravar): sem Trocar.
    assert.doesNotMatch(await html({ src: '/a.png', proprio: true, podeEditar: true, rotulo: 'x' }), /data-acao=/)
    // podeTirar: false (o logo da marca no Zap): Trocar, nunca Tirar.
    const z = await html({ src: '/logo.png', proprio: true, podeEditar: true, podeTirar: false, rota: '/api/marcas/1/logo', rotulo: 'o logo da charlots' })
    assert.equal(texto(z), 'Trocar')
    // O slot `vazio` (o símbolo do WhatsApp no Zap).
    const w = await html({ src: null, podeEditar: true, rota: '/api/z/1/simbolo', rotulo: 'x' }, { vazio: () => Vue.h('b', { 'data-desenho': 'whatsapp' }) })
    assert.match(w, /data-simbolo="vazio"><b data-desenho="whatsapp"><\/b><\/span>/)
    // A cor de fundo do logo branco (7buyers).
    assert.match(await html({ src: '/7.png', fundo: '#EE1C25', rotulo: 'x' }), /background-color:#EE1C25;border-radius:3px;padding:1px 2px;/)
    // A dica do Trocar (Zap).
    assert.match(await html({ src: null, podeEditar: true, rota: '/r', rotulo: 'x', dicaTrocar: 'Imagem quadrada (o WhatsApp corta).' }), /title="Imagem quadrada \(o WhatsApp corta\)\."/)
    // Desligado (outra linha gravando): os dois botões desligados.
    assert.match(await html({ src: '/a.png', proprio: true, podeEditar: true, rota: '/r', rotulo: 'x', desligado: true }), /disabled[^>]*data-acao="trocar"[\s\S]*disabled[^>]*data-acao="tirar"/)
    // Os cliques não chegam na linha; cores só pelo tema.
    assert.match(fonte, /data-acao="trocar"\s*\n\s*@click\.stop="trocar"/)
    assert.match(fonte, /data-acao="tirar"\s*\n\s*@click\.stop="tirar"/)
    assert.match(fonte, /data-campo="arquivo"\s*\n\s*@click\.stop/)
    const desenhoSemComentario = fonte.slice(fonte.indexOf('<template>')).replace(/<!--[\s\S]*?-->/g, '')
    assert.doesNotMatch(desenhoSemComentario, /#[0-9a-fA-F]{3,6}\b|rgb\(|text-white/, 'cores só pelo tema')
  }

  // ─────────────── Trocar: confere antes, manda PUT multipart e avisa
  {
    const { api, chamadas } = apiFalsa()
    const t = await montarSimbolo({ api, props: { src: null, podeEditar: true, rota: '/api/redes-sociais-cadastro/r1/simbolo', rotulo: 'o símbolo da Teste' } })
    // Formato errado: nada vai ao servidor; `erro` com a frase.
    await t.s.aoEscolher({ target: { files: [arquivo('foto.gif', 'image/gif', 1000)] } })
    assert.deepEqual(t.emitidos, [['erro', 'Envie uma imagem PNG, JPG ou SVG.']])
    // Grande demais (200 KB do Plataforma): nada vai ao servidor.
    await t.s.aoEscolher({ target: { files: [arquivo('grande.png', 'image/png', 200 * 1024 + 1)] } })
    assert.deepEqual(t.emitidos.at(-1), ['erro', 'A imagem passa de 200 KB. Envie uma menor.'])
    assert.equal(chamadas.length, 0)
    // Bom: PUT multipart com o campo `file`, e `trocou` com a resposta (a tela relê a linha).
    await t.s.aoEscolher({ target: { files: [arquivo('novo.png', 'image/png', 3000)] } })
    assert.equal(chamadas.length, 1)
    const [metodo, url, corpo] = chamadas[0]
    assert.deepEqual([metodo, url], ['PUT', '/api/redes-sociais-cadastro/r1/simbolo'])
    assert.ok(corpo instanceof FormData)
    assert.ok(corpo.has('file'), 'o arquivo vai no campo `file` (o mesmo da M-783)')
    const avisos = t.emitidos.filter(([n]) => n !== 'ocupado')
    assert.equal(avisos.at(-1)[0], 'trocou')
    assert.equal(avisos.at(-1)[1].simbolo, '/api/publico/rede/x/simbolo?v=2')
    assert.deepEqual(t.emitidos.filter(([n]) => n === 'ocupado').map(([, v]) => v), [true, false], 'ocupado liga e desliga')
    // Pela extensão, mesmo sem o tipo do navegador.
    await t.s.aoEscolher({ target: { files: [arquivo('icone.SVG', '', 900)] } })
    assert.equal(chamadas.length, 2)
  }
  {
    // O logo da marca (Marcas x sites e Zap): PNG, JPG, WebP ou GIF até 1 MB, sem SVG.
    const { api, chamadas } = apiFalsa()
    const t = await montarSimbolo({ api, props: {
      src: '/l.png', proprio: true, podeEditar: true, rota: '/api/marcas/m1/logo', rotulo: 'o logo da uranyx',
      tipos: ['image/png', 'image/jpeg', 'image/webp', 'image/gif'], extensoes: ['png', 'jpg', 'jpeg', 'webp', 'gif'], maxBytes: 1024 * 1024, formatos: 'PNG, JPG, WebP ou GIF',
    } })
    await t.s.aoEscolher({ target: { files: [arquivo('logo.svg', 'image/svg+xml', 500)] } })
    assert.deepEqual(t.emitidos.at(-1), ['erro', 'Envie uma imagem PNG, JPG, WebP ou GIF.'])
    await t.s.aoEscolher({ target: { files: [arquivo('logo.png', 'image/png', 1024 * 1024 + 1)] } })
    assert.deepEqual(t.emitidos.at(-1), ['erro', 'A imagem passa de 1 MB. Envie uma menor.'])
    await t.s.aoEscolher({ target: { files: [arquivo('logo.gif', 'image/gif', 300 * 1024)] } })
    assert.deepEqual(chamadas.map(([m, u]) => [m, u]), [['PUT', '/api/marcas/m1/logo']])
  }
  {
    // Recusa do servidor: `erro` com a mensagem (a tela mostra em vermelho); a imagem antiga fica.
    const { api } = apiFalsa({ falhar: recusa(409, { code: 'numero_de_marca', mensagem: 'Este número é da marca charlots: troque o logo na Marcas x sites.' }) })
    const t = await montarSimbolo({ api, props: { src: '/antiga.png', proprio: true, podeEditar: true, rota: '/api/atendimento/zap/numeros/z1/simbolo', rotulo: 'x' } })
    await t.s.aoEscolher({ target: { files: [arquivo('n.png', 'image/png', 10)] } })
    assert.deepEqual(t.emitidos.filter(([n]) => n !== 'ocupado'), [['erro', 'Este número é da marca charlots: troque o logo na Marcas x sites.']])
    assert.equal(t.props.src, '/antiga.png', 'a imagem antiga fica')
    assert.equal(t.s.salvando, null)
    // Só o código (sem mensagem): a tradução da tela, senão o código; o 403 em frase de gente.
    const c = await montarSimbolo({ api: async () => { throw recusa(413, { code: 'simbolo_grande' }) }, props: { podeEditar: true, rota: '/r', rotulo: 'x', erros: { simbolo_grande: 'Imagem grande demais.' } } })
    await c.s.aoEscolher({ target: { files: [arquivo('n.png', 'image/png', 10)] } })
    assert.deepEqual(c.emitidos.filter(([n]) => n !== 'ocupado').at(-1), ['erro', 'Imagem grande demais.'])
    const p = await montarSimbolo({ api: async () => { throw recusa(403, { code: 'forbidden' }) }, props: { podeEditar: true, rota: '/r', rotulo: 'x' } })
    await p.s.aoEscolher({ target: { files: [arquivo('n.png', 'image/png', 10)] } })
    assert.deepEqual(p.emitidos.filter(([n]) => n !== 'ocupado').at(-1), ['erro', 'Você não tem permissão para trocar esta imagem.'])
    // A recusa de validação (detail em lista): frase de gente, nunca a mensagem técnica.
    const v = await montarSimbolo({ api: async () => { throw Object.assign(recusa(422, [{ loc: ['body', 'file'], msg: 'Field required' }]), { message: '[PUT] "/r": 422' }) }, props: { podeEditar: true, rota: '/r', rotulo: 'x' } })
    await v.s.aoEscolher({ target: { files: [arquivo('n.png', 'image/png', 10)] } })
    assert.deepEqual(v.emitidos.filter(([n]) => n !== 'ocupado').at(-1), ['erro', 'O servidor não aceitou esta imagem. Tente outro arquivo.'])
  }

  // ─────────────── Tirar: DELETE e `tirou`; sem imagem própria / sem permissão / podeTirar false: nada
  {
    const { api, chamadas } = apiFalsa()
    const t = await montarSimbolo({ api, props: { src: '/a.png', proprio: true, podeEditar: true, rota: '/api/redes-sociais-cadastro/r1/simbolo', rotulo: 'x' } })
    await t.s.tirar()
    assert.deepEqual(chamadas.map(([m, u]) => [m, u]), [['DELETE', '/api/redes-sociais-cadastro/r1/simbolo']])
    assert.equal(t.emitidos.filter(([n]) => n !== 'ocupado')[0][0], 'tirou')
    for (const props of [
      { src: '/a.png', proprio: false, podeEditar: true, rota: '/r', rotulo: 'x' },
      { src: '/a.png', proprio: true, podeEditar: false, rota: '/r', rotulo: 'x' },
      { src: '/a.png', proprio: true, podeEditar: true, podeTirar: false, rota: '/r', rotulo: 'x' },
    ]) {
      const n = apiFalsa()
      const u = await montarSimbolo({ api: n.api, props })
      await u.s.tirar()
      assert.equal(n.chamadas.length, 0, JSON.stringify(props))
    }
    // rotaTirar manda no DELETE.
    const d = apiFalsa()
    const r = await montarSimbolo({ api: d.api, props: { src: '/a.png', proprio: true, podeEditar: true, rota: '/put', rotaTirar: '/del', rotulo: 'x' } })
    await r.s.tirar()
    assert.deepEqual(d.chamadas.map(([m, u]) => [m, u]), [['DELETE', '/del']])
    // Duas vezes seguidas: um DELETE só.
    const dd = apiFalsa()
    const rr = await montarSimbolo({ api: dd.api, props: { src: '/a.png', proprio: true, podeEditar: true, rota: '/r', rotulo: 'x' } })
    await Promise.all([rr.s.tirar(), rr.s.tirar()])
    assert.equal(dd.chamadas.length, 1)
  }

  // ─────────────── a imagem que não carrega cai no "—" e volta a tentar quando o endereço muda
  {
    const { api } = apiFalsa()
    const t = await montarSimbolo({ api, props: { src: '/quebrada.png', rotulo: 'x' } })
    assert.equal(t.s.temImagem, true)
    t.s.quebrou = true
    assert.equal(t.s.temImagem, false)
    t.props.src = '/nova.png?v=2'
    await assentar()
    assert.equal(t.s.temImagem, true)
  }

  console.log('simbolo-trocar-tirar-m856: ok')
})().catch((e) => { console.error(e); process.exit(1) })
