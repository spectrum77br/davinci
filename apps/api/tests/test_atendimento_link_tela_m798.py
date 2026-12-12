"""M-798 (11/12/2026): o `/atendimento` puro abre no Gerente; os links do servidor que querem a
Caixa dizem `?tab=caixa`, e os de uma conversa continuam com `?conversa=` (que abre a Caixa)."""

from uuid import UUID

from app.services.atendimento import alertas_sensiveis, sync


def test_link_geral_do_aviso_de_prazos_abre_a_caixa():
    assert sync._link_da_tela().endswith("/atendimento?tab=caixa")


def test_link_de_uma_conversa_continua_com_conversa():
    cid = UUID("11111111-2222-3333-4444-555555555555")
    assert sync._link_da_tela(cid).endswith(f"/atendimento?conversa={cid}")
    assert alertas_sensiveis._link(cid) == sync._link_da_tela(cid)
