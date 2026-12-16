// A senha de acesso do DaVinci (M-978, 16/12/2026): letras e números, pelo menos 2 letras e 2
// números, de 4 a 128, sem espaço nem acento. Quem manda é o servidor (services/senha_trava: as
// fracas da lista e a senha igual ao nome também são dele); aqui só o espelho da regra, para o
// botão e a frase embaixo do campo, e as frases da tela Entrar. Até a M-978 era de 4 números, e o
// administrador podia ter a longa: as duas saíram.

/** A frase do servidor (`senha_fraca`), igual. */
export const FRASE_DA_SENHA = 'A senha precisa ter pelo menos 2 letras e 2 números (ex.: ab12).'
/** A dica embaixo do campo da senha nova. */
export const DICA_DA_SENHA = 'Mínimo de 2 letras e 2 números (ex.: ab12).'
/** O placeholder e o rótulo. */
export const SENHA_LETRAS_E_NUMEROS = 'letras e números'

/** O campo da senha nova (sem teclado numérico: tem letras). Ele é `type="text"` enquanto se
 * digita, e no celular o teclado põe a 1ª letra em maiúscula e corrige a palavra: a pessoa digita
 * "casa47", grava "Casa47" e depois não entra (a tela Entrar é type=password e não muda nada).
 * Por isso, nos três campos (Trocar senha, a janela da pessoa e o + Incluir): sem maiúscula
 * automática, sem corretor e sem sublinhado de ortografia (revisão da junção, 16/12/2026). */
export const CAMPO_DA_SENHA_NOVA = { maxlength: 128, autocapitalize: 'none', autocorrect: 'off', spellcheck: false } as const

/** O que falta na senha nova, ou '' se segue a regra. */
export function faltaNaSenha(senha: string): string {
  const letras = (senha.match(/[A-Za-z]/g) ?? []).length
  const numeros = (senha.match(/[0-9]/g) ?? []).length
  return /^[A-Za-z0-9]{4,128}$/.test(senha) && letras >= 2 && numeros >= 2 ? '' : FRASE_DA_SENHA
}

/** Para o `@input` do campo: o que foi digitado, como foi digitado (nada é tirado). */
export function campoDaSenha(e: Event): string {
  return (e.target as HTMLInputElement).value
}

/** O 429 do login: diz em quantos minutos dá para tentar de novo (`retry_after`, em segundos). */
export function fraseMuitasTentativas(segundos: unknown): string {
  const s = Number(segundos)
  if (!Number.isFinite(s) || s <= 0) return 'Muitas tentativas. Aguarde antes de tentar novamente.'
  const minutos = Math.ceil(s / 60)
  return `Muitas tentativas. Tente de novo em ${minutos} ${minutos === 1 ? 'minuto' : 'minutos'}.`
}
