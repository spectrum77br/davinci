// Título limpo — cópia, para a tela do DaVinci (apps/web), da regra da Descrição do Estoque
// (apps/api/app/erp_local/static/product-title.js, tituloLimpo). M-279 (02/12/2026): a Descrição da
// Importação é o nome do produto no Estoque (nome_estoque) escrito como o Estoque escreve: sem a cor
// que o campo Cor já guarda e sem o trecho do fabricante (o parêntese "(DT - DTLG014 - DT17)") que os
// dados da China já guardam. O nome no Estoque e no Bling NÃO muda: é só como a tela escreve.
//
// A regra é a MESMA do product-title.js, linha a linha; tests/importacao-titulo-limpo.cjs roda os
// casos do ui.cjs (apps/api/erp_local_tests) aqui e confere que os dois arquivos dão o mesmo
// resultado. Mudou lá, muda aqui (e o teste avisa).
//
// tituloLimpo(nome, corNome, condicoesNomes, china) → {texto, tirouCor, tirouCondicao, tirouChina}:
//  a) do FIM saem as palavras AVULSO e SALVADO/AVARIADO (repetidas também) só das condições marcadas
//     (Avulso → AVULSO; Salvado → SALVADO e AVARIADO); "AVULSO SALVADO" com Salvado marcado sai inteiro;
//  b) a cor sai só com o campo Cor preenchido E o título dizendo essa MESMA cor (sem acento, sem
//     maiúsculas, aceitando o feminino): depois do último " - " da parte antes do primeiro " + " (o
//     texto inteiro) ou, sem " - ", a(s) última(s) palavra(s) dela; apelidos: "Tiffany" (Azul Tiffany) e
//     "Bordo" (Burgundy);
//  c) o que vem depois do " + " (os acessórios do kit) fica;
//  d) nada tirado = o nome igualzinho (nem os espaços mudam);
//  e–g) com os dados da China ({modelo, cor, fornecedor}), do parêntese do fim sai a parte que o campo
//     já guarda (comparada sem acento, maiúsculas, espaços e hífens), a sigla do fornecedor junto; sobrou
//     alguma parte, o parêntese fica só com ela; não sobrou nada, o parêntese sai.

export type ChinaTitulo = { modelo?: string | null; cor?: string | null; fornecedor?: string | null }
export type TituloLimpo = { texto: string; tirouCor: boolean; tirouCondicao: boolean; tirouChina: boolean }

export const tituloNorm = (v: unknown): string =>
  String(v ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/\s+/g, ' ').trim()

// As palavras que cada condição tira do título (a chave é o nome da condição, sem acento e minúsculo).
const TITULO_CONDICOES: Record<string, string[]> = { avulso: ['AVULSO'], salvado: ['SALVADO', 'AVARIADO'] }
// Chave = a Cor do campo; valores = os outros nomes que o título usa; os dois sem acento e minúsculos.
const TITULO_COR_APELIDOS: Record<string, string[]> = { 'azul tiffany': ['tiffany'], burgundy: ['bordo'] }
const TITULO_COND_FIM = /\s+(AVULSO|SALVADO|AVARIADO)$/i
const TITULO_PAREN_FIM = /\s*\([^()]*\)$/

// Para comparar uma parte do parêntese com o campo: tituloNorm sem espaços e sem hífens.
export const tituloChave = (v: unknown): string => tituloNorm(v).replace(/[\s-]+/g, '')

// O parêntese do fornecedor sem o que os dados da China já guardam (regras e–g): o texto novo — ''
// quando não sobra parte nenhuma — ou null quando nada sai (o parêntese fica igualzinho).
function tituloParenChina(paren: string, china: ChinaTitulo): string | null {
  const modelo = tituloChave(china?.modelo)
  const cor = tituloChave(china?.cor)
  const fornecedor = tituloChave(china?.fornecedor)
  const partes = paren.slice(1, -1).split(' - ').map((x) => x.trim())
  const fica = partes.map(() => true)
  const sigla = tituloChave(partes[0])
  const temSigla = sigla.length > 1 && fornecedor.startsWith(sigla)
  let tirou = false
  for (const [campo, comSigla] of [[modelo, temSigla], [cor, false]] as Array<[string, boolean]>) {
    const i = campo
      ? partes.findIndex((x, n) => fica[n] && (tituloChave(x) === campo || (comSigla && n > 0 && sigla + tituloChave(x) === campo)))
      : -1
    if (i >= 0) { fica[i] = false; tirou = true }
  }
  if (!tirou) return null
  if (fica[0] && temSigla) fica[0] = false
  const sobra = partes.filter((_, n) => fica[n])
  return sobra.length ? `(${sobra.join(' - ')})` : ''
}

// "Branca" é Branco e "Cinza Escura" é Cinza Escuro: palavra a palavra, igual ou com o "a" do feminino
// no lugar do "o" final. Cores diferentes ("Azul" × "Azul Escuro", "Rosa" × "Rose Gold") nunca casam.
function tituloMesmaCor(texto: string, cor: string): boolean {
  const a = tituloNorm(texto).split(' ')
  const b = tituloNorm(cor).split(' ')
  return !!b[0] && a.length === b.length
    && a.every((w, i) => w === b[i] || (w.length > 1 && w.endsWith('a') && b[i].endsWith('o') && w.slice(0, -1) === b[i].slice(0, -1)))
}

export function tituloLimpo(
  nome: unknown,
  corNome?: unknown,
  condicoesNomes?: unknown,
  china?: unknown,
): TituloLimpo {
  const original = String(nome ?? '')
  const igual: TituloLimpo = { texto: original, tirouCor: false, tirouCondicao: false, tirouChina: false }
  const cor = tituloNorm(corNome)
  const marcadas = new Set((Array.isArray(condicoesNomes) ? condicoesNomes : []).map(tituloNorm))
  const tira = new Set(Object.keys(TITULO_CONDICOES).filter((k) => marcadas.has(k)).flatMap((k) => TITULO_CONDICOES[k]))
  const daChina = (china && typeof china === 'object' ? china : null) as ChinaTitulo | null
  const comChina = !!daChina && !!(tituloChave(daChina.modelo) || tituloChave(daChina.cor))
  if (!cor && !tira.size && !comChina) return igual
  let t = original.replace(/\s+/g, ' ').trim()
  let tirouCor = false
  let tirouCondicao = false
  let tirouChina = false
  let tirouSalvado = false
  let paren = false
  // O fim do título, de trás para a frente: as palavras de condição ("… (fornecedor) AVULSO SALVADO" ou
  // "… AVULSO (fornecedor)") e UM parêntese. `fim` guarda, na ordem do título, o que volta para o fim.
  const fim: string[] = []
  for (;;) {
    let m = TITULO_COND_FIM.exec(t)
    if (m) {
      const w = m[1].toUpperCase()
      if (tira.has(w)) {
        tirouCondicao = true
        if (w !== 'AVULSO') tirouSalvado = true
      } else fim.unshift(m[1])
      t = t.slice(0, m.index)
      continue
    }
    m = paren ? null : TITULO_PAREN_FIM.exec(t)
    if (m) {
      paren = true
      let texto = m[0].trim()
      const semChina = comChina ? tituloParenChina(texto, daChina as ChinaTitulo) : null
      if (semChina !== null) { tirouChina = true; texto = semChina }
      if (texto) fim.unshift(texto)
      t = t.slice(0, m.index)
      continue
    }
    break
  }
  // M-201: com Salvado marcado e o SALVADO/AVARIADO tirado, o AVULSO do mesmo fim ("AVULSO SALVADO") sai junto.
  if (tirouSalvado) for (let i = fim.length - 1; i >= 0; i--) if (/^AVULSO$/i.test(fim[i])) fim.splice(i, 1)
  if (cor) {
    const mais = t.indexOf(' + ')
    const principal = mais < 0 ? t : t.slice(0, mais)
    const resto = mais < 0 ? '' : t.slice(mais)
    const traco = principal.lastIndexOf(' - ')
    let sem: string | null = null
    // A cor do campo e os apelidos dela (TITULO_COR_APELIDOS), cada um com o próprio número de palavras.
    const cores = [cor, ...(TITULO_COR_APELIDOS[cor] ?? [])]
    // Com " - " na parte principal a cor é o texto INTEIRO depois do último traço, ou não há cor a tirar
    // (título de duas cores, tamanho, "2 Mala 28"); a última palavra só vale para o título sem traço.
    if (traco >= 0) {
      if (cores.some((c) => tituloMesmaCor(principal.slice(traco + 3), c))) sem = principal.slice(0, traco)
    } else {
      const palavras = principal.split(' ')
      for (const c of cores) {
        const n = c.split(' ').length
        if (palavras.length > n && tituloMesmaCor(palavras.slice(-n).join(' '), c)) {
          sem = palavras.slice(0, -n).join(' ').replace(/[\s-]+$/, '')
          break
        }
      }
    }
    if (sem !== null && sem.trim()) { t = sem.trimEnd() + resto; tirouCor = true }
  }
  if ((!tirouCor && !tirouCondicao && !tirouChina) || !t.trim()) return igual
  return { texto: [t.trim(), ...fim].join(' '), tirouCor, tirouCondicao, tirouChina }
}
