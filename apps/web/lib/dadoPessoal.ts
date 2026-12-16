// CPF, telefone, CEP e e-mail que o cliente escreveu num texto livre (o Defeito da Garantia, M-905):
// quem não vê o dado inteiro na ficha também não vê aqui. O que não é dado pessoal fica: pedido, NF,
// IMEI, data, preço e nome de produto ("A17 Pro Max 12.128"). Sem "olhar para trás" nas expressões:
// o navegador antigo nem carregaria a tela.
const TRACO = '[-\\u2010-\\u2015\\u2212]'
// Entre um número e outro, do jeito que a pessoa digita: "(11) 98888 - 7777", "11 988 887 777".
const SOLTO = '[\\s.()\\-\\u2010-\\u2015\\u2212]{0,3}'
const FIM = `(?!\\d|${TRACO}\\d)`

const EMAIL = /([^\s@<>()[\],;:]+)(?:@([\w-]+(?:\.[\w-]+)*)|(?:\s?@\s?|\s+arroba\s+)([\w-]+(?:\.[\w-]+)+))/gi
const CPF = new RegExp(`(^|\\D)(\\d{3}[.,\\s]?\\d{3}[.,\\s]?\\d{3}(?:\\s?(?:${TRACO}|/)\\s?|[.,\\s]?)\\d{2})(?![\\d/])`, 'g')
const CEP = new RegExp(`(^|\\D)(\\d{2})(?:\\.?(\\d{3})\\s?${TRACO}\\s?|(\\d{3})\\s)\\d{3}(?![\\dA-Za-z]|\\s\\d)`, 'g')
const CEP_DITO = /(cep\D{0,5})(\d{2})\.?(\d{3})\D?\d{3}(?!\d)/gi
const COM_DDD = new RegExp(`(^|[^\\d(+])[(+]{0,2}(?:55${SOLTO})?0?[1-9][1-9]${SOLTO}(?:9(?:${SOLTO}\\d){8}|[2-5](?:${SOLTO}\\d){7})${FIM}\\)?`, 'g')
const CELULAR = new RegExp(`(^|\\D)9(?:${SOLTO}\\d){8}${FIM}`, 'g')
const FIXO = new RegExp(`(^|\\D)([2-9]\\d{3})(\\s?${TRACO}\\s?|\\s)(\\d{4})(?![\\dA-Za-z]|${TRACO}\\d|\\s\\d{3})`, 'g')
const OITO = /(^|\D)(\d{8})(?!\d)/g
const E_CODIGO = /(?:\bnf-?e?|nota|pedido|protocolo|s[eé]rie|serial|c[oó]digo|imei|sku)\W*(?:fiscal\W*)?(?:n[º°o.]?\W*)?$/i

// Os dois últimos números do CPF conferem os outros: é como se separa um CPF solto de um celular.
function ehCpf(n: string): boolean {
  const digito = (ate: number) => {
    let soma = 0
    for (let i = 0; i < ate; i++) soma += Number(n[i]) * (ate + 1 - i)
    return ((soma * 10) % 11) % 10
  }
  return !/^(\d)\1+$/.test(n) && digito(9) === Number(n[9]) && digito(10) === Number(n[10])
}
const ehAno = (n: string) => /^(?:19|20)\d\d$/.test(n)
const ehData = (n: string) => /^(?:0[1-9]|[12]\d|3[01])(?:0[1-9]|1[0-2])20\d\d$/.test(n)
// "529.982.247-25" e "529 982 247 25" têm o desenho do CPF, mesmo com um número errado.
const desenhoDeCpf = (n: string) => new RegExp(`(?:${TRACO}|/)\\s?\\d\\d$`).test(n) || /^\d{3}[.,\s]\d{3}[.,\s]\d{3}/.test(n)

export function semDadoPessoal(texto: string | null | undefined): string {
  return (texto || '')
    .replace(EMAIL, (_, quem: string, junto?: string, solto?: string) => `${quem.slice(0, quem.length > 3 ? 3 : 1)}•••@${junto || solto}`)
    .replace(CPF, (tudo: string, antes: string, n: string) => (desenhoDeCpf(n) || ehCpf(n.replace(/\D/g, '')) ? `${antes}•••.•••.•••-••` : tudo))
    .replace(CEP_DITO, '$1$2$3-•••')
    .replace(CEP, '$1$2$3$4-•••')
    .replace(COM_DDD, '$1•••')
    .replace(CELULAR, '$1•••')
    .replace(FIXO, (tudo: string, antes: string, a: string, sep: string, b: string) => (ehAno(a) && (ehAno(b) || !sep.trim()) ? tudo : `${antes}•••`))
    .replace(OITO, (tudo: string, antes: string, n: string, onde: number, todo: string) => (ehData(n) || E_CODIGO.test(todo.slice(0, onde + antes.length)) ? tudo : `${antes}•••`))
}
