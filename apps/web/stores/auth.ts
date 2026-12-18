import { defineStore } from 'pinia'
import { limparSessaoValuation } from '~/composables/useAcessoValuation'

export type AuthUser = {
  id: string
  open_id: string
  // null: a pessoa incluída só com o nome (M-950).
  email: string | null
  name: string | null
  role: 'admin' | 'user'
  status: 'pending' | 'active' | 'suspended'
  permissions: Record<string, { view?: boolean; edit?: boolean; delete?: boolean }>
  // As tags de envio que delimitam os produtos e as operações de estoque do
  // usuário (M-949), sem o ponto: cd|ci|dv|pi|ra|sp (lib/tagsDeEnvio.ts).
  stock_tags?: string[] | null
  sales_teams?: number[] | null
  // M-982/M-984 (16/12/2026): os centros de custo que a pessoa enxerga (os id de Cadastros › Centro de
  // custo) e os departamentos que eles abrem (os slugs das raízes: as abas da Vendas e da Compras).
  // null = todos (administrador e quem tem todos os centros). Quem cerca os produtos é o servidor.
  centros_custo?: string[] | null
  centros_departamentos?: string[] | null
  // Cadastros › Usuários › Histórico (25/09/2026; M-966, 16/12/2026): só vem (true) para quem está na
  // lista "Quem pode ver" ou tem o Histórico no grupo (usuarios_historico). Para os outros, inclusive
  // admin, a chave nem existe.
  historico?: boolean
  // M-966/M-968: Cadastros › Threema › Envios, só para quem está na lista "Quem pode ver" (quem tem o
  // Histórico só pelo grupo não vê os envios).
  historico_threema?: boolean
  // M-948: a senha nova desta pessoa é a longa (8 letras ou mais), e não a de 4 números. Quem decide
  // é o servidor (SENHA_LONGA_DO_ADMINISTRADOR).
  senha_longa?: boolean
  // 16/12/2026: a senha ainda é a de antes dos 4 números; o site abre a telinha da senha nova
  // (layouts/default.vue). Vem sempre, true ou false.
  pedir_senha_nova?: boolean
  // Sistema › Mudanças (17/11/2026): só vem (true) para os aprovadores das
  // mudanças pedidas pelo Claude (heisenberg e thorfinn). Para os outros a
  // chave nem existe.
  mudancas?: boolean
  // 18/12/2026: abre a tela Mudanças (a lista e o detalhe). Vem (true) para os aprovadores e para
  // quem tem a caixinha Mudanças (Ver) do cadastro — esses só veem, sem Aprovar/Recusar/Cancelar.
  // Para os outros a chave nem existe.
  mudancas_ver?: boolean
  // /atendimento, fase de observação (07/10/2026): `atendimento` = ENTRA no Atendimento
  // (M-959: quem vê alguma subaba pelos grupos, abaixo); `atendimento_mexe` =
  // responde e muda a caixa (ATENDIMENTO_USUARIOS no .env da api: hoje
  // thorfinn e heisenberg). Quem vê e não mexe lê, pede a sugestão da IA e
  // dá 👍/👎. As duas vêm sempre (true/false).
  atendimento?: boolean
  atendimento_mexe?: boolean
  // M-959 (16/12/2026): as subabas do Atendimento que a pessoa abre pelos grupos. Administrador e o dono, todas; o
  // operador de estoque, nenhuma. A E-mail e a Gerente são só do administrador e não vêm aqui.
  atendimento_abas?: ('caixa' | 'garantia' | 'metricas')[]
  // 28/10/2026: responde e cuida da conversa (toda a equipe que vê a caixa);
  // `atendimento_mexe` fica para configurar a caixa.
  atendimento_responde?: boolean
  // Módulo App Uranyx (06/10/2026): true só para admin que está em
  // APP_URANYX_USUARIOS no .env da api (hoje thorfinn e heisenberg).
  app_uranyx?: boolean
  // Admin › Celulares (09/12/2026): true só para o dono e os admins de CELULARES_USUARIOS
  // no .env da api (vem sempre, true ou false).
  celulares?: boolean
  // M-975 (16/12/2026): vê a LISTA dos celulares (quem abre ou a caixinha `celulares` Ver do grupo). O menu e a
  // página leem esta; os botões Abrir, Cadastrar, Editar e Encerrar, a `celulares`. Vem sempre, true ou false.
  celulares_ver?: boolean
  // Prévia 176 (17/12/2026): responde por algum bem do Imobilizado (de qualquer status). A aba Cadastros › Imobilizado
  // é de quem tem a caixinha `imobilizado` ou esta chave (middleware/imobilizado.ts). Vem sempre, true ou false.
  imobilizado_responsavel?: boolean
  // DaVinci ERP (18/11/2026): true só para quem o portão do /erp deixa entrar
  // (ERP_USUARIOS, ou a lista do App Uranyx enquanto vazia: thorfinn e heisenberg).
  erp?: boolean
  // M-258 (02/12/2026): o segundo nível do Estoque (antigo Produtos 2), só a aba Movimentação, com os
  // produtos das tags da pessoa (não administrador, Controle de Estoque "ver" e tag). Nunca junto com `erp`.
  erp_movimentacao?: boolean
  // 05/12/2026: a aba Produtos do Estoque só para consultar (permissão estoque_produtos).
  erp_produtos?: boolean
  // 11/12/2026: o Editar da mesma tela (a página do produto ganha o Salvar dos campos combinados).
  erp_produtos_editar?: boolean
  // Pedidos de expedição: projeção por equipe, sem acesso ao ERP completo.
  erp_pedidos_estoque?: boolean
  // 09/12/2026: Operação › Pedidos só para consultar (permissão erp_pedidos, pelos grupos): os pedidos
  // das tags de estoque e das lojas da equipe da pessoa. Nunca junto com `erp`.
  erp_pedidos?: boolean
  // M-959 (16/12/2026): a subaba Pedidos › Devolução pelos grupos (a linha Devoluções, `devolucoes` "ver"), com ou
  // sem o Pedidos acima: quem só tem ela entra na tela Pedidos e vê só esta subaba. Nunca vem para administrador.
  erp_devolucao?: boolean
  // M-1015 (17/12/2026): a subaba Pedidos › Manutenção pelos grupos (a linha Manutenção, `pedidos_manutencao` "ver", com
  // tag de estoque), com ou sem o Pedidos: quem só tem ela entra na tela Pedidos e vê só esta subaba. Nunca vem para
  // administrador.
  erp_manutencao?: boolean
  // 09/12/2026: as colunas das tabelas que os grupos da pessoa fecham (Cadastros › Usuários
  // grupos): por tabela, as desligadas e se o Layout saiu. Vem sempre; vazio para administrador
  // e para quem não tem nada fechado. Quem lê: lib/acessoGrupos (colunasDaPessoa) e a tela da tabela.
  colunas?: Record<string, { ocultas: string[]; sem_layout: boolean }>
}

export const useAuthStore = defineStore('auth', {
  state: () => ({
    user: null as AuthUser | null,
    fetched: false,
  }),

  getters: {
    isAuthenticated: (s) => s.user !== null,
    isAdmin: (s) => s.user?.role === 'admin',
    isActive: (s) => s.user?.status === 'active',
  },

  actions: {
    async fetchMe() {
      const config = useRuntimeConfig()
      // SSR: hit internal docker DNS (no proxy hop). Client: relative
      // URL — same-origin via Caddy on whichever host served the page.
      const base = (import.meta.server
        ? (config as any).apiUrlInternal
        : '') as string
      try {
        const r = await $fetch<AuthUser | null>(`${base}/api/auth/me`, {
          credentials: 'include',
          // SSR must propagate the user's cookies to the api
          headers: import.meta.server ? useRequestHeaders(['cookie']) : undefined,
        })
        this.user = r
      } catch {
        this.user = null
      }
      this.fetched = true
    },

    async login(nome: string, senha: string) {
      const r = await $fetch<{
        user: AuthUser
        requires_approval: boolean
      }>(`/api/auth/login`, {
        method: 'POST',
        credentials: 'include',
        body: { nome, senha },
      })
      this.user = r.user
      await this.recarregarDepoisDoLogin()
      return r
    },

    // A resposta do login não traz o que só o /me traz (ex. `historico`):
    // sem isto o menu Histórico sumia e /historico dava "não encontrada"
    // até apertar F5. Falhar aqui não atrapalha o login.
    async recarregarDepoisDoLogin() {
      limparSessaoValuation()
      if (this.user?.status !== 'active') return
      const antes = this.user
      await this.fetchMe()
      if (!this.user) this.user = antes
    },

    async requestOtp(email: string, turnstileToken?: string) {
      return $fetch<{ prefix: string; expires_at: string }>(
        `/api/auth/request`,
        {
          method: 'POST',
          credentials: 'include',
          body: { email, turnstile_token: turnstileToken },
        },
      )
    },

    async verifyOtp(email: string, code: string) {
      const r = await $fetch<{
        user: AuthUser
        requires_approval: boolean
      }>(`/api/auth/verify`, {
        method: 'POST',
        credentials: 'include',
        body: { email, code },
      })
      this.user = r.user
      await this.recarregarDepoisDoLogin()
      return r
    },

    async resendOtp(email: string) {
      return $fetch<{ prefix: string; expires_at: string }>(
        `/api/auth/resend`,
        {
          method: 'POST',
          credentials: 'include',
          body: { email },
        },
      )
    },

    async logout() {
      await $fetch(`/api/auth/logout`, {
        method: 'POST',
        credentials: 'include',
      })
      limparSessaoValuation()
      this.user = null
    },
  },
})
