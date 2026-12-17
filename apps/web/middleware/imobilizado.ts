// /imobilizado (Prévia 176, 17/12/2026, dono: "Caixinha ou responsável"): entra o administrador, quem tem a
// caixinha Imobilizado "ver" (vê todos os bens) e quem responde por algum bem (`imobilizado_responsavel` do /me,
// de qualquer status; vê só os dele — a API filtra). Os outros vão para o 403. Espelha a aba de
// Cadastros (lib/navGroups.ts, `ouComChave`).
export default defineNuxtRouteMiddleware(() => {
  const auth = useAuthStore()
  const u = auth.user
  if (!u) return navigateTo('/login')
  if (u.role === 'admin' || u.permissions?.imobilizado?.view === true || u.imobilizado_responsavel === true) return
  return navigateTo('/403')
})
