// As tags de ENVIO da pessoa (M-949, 15/12/2026): `stock_tags` do /me guarda as do cadastro Tag de
// envio, sem o ponto (cd, ci, dv, pi, ra, sp). A tela mostra com o ponto (".cd"), em A–Z.

/** As seis do cadastro de hoje; a lista viva é a de GET /api/produto-cadastros/listas (tags_envio). */
export const TAGS_DE_ENVIO: readonly string[] = ['cd', 'ci', 'dv', 'pi', 'ra', 'sp']

/** As tags do CÓDIGO que cada tag de envio abre: o espelho de TAGS_DO_CODIGO, em
 *  apps/api/app/services/sku_tags.py (quem decide é o servidor; aqui só as opções do filtro). */
export const TAGS_DO_CODIGO: Record<string, readonly string[]> = {
  cd: ['cd', 'mala', 'eletro'],
  dv: ['dv', 'us'],
}

export const tagComPonto = (tag: string): string => `.${tag.replace(/^\./, '')}`

export function tagsDoCodigo(tagsDaPessoa: readonly string[] | null | undefined): string[] {
  return [...new Set((tagsDaPessoa ?? []).flatMap((t) => TAGS_DO_CODIGO[t] ?? [t]))]
}
