"""Complete inventories move existing mail; incomplete inputs change nothing."""

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.models import UserRole
from app.models.mail import MailAttachment, MailMessage
from app.models.mail_atendimento import MailCaixaIndice, MailFolder, MailMessageMeta
from app.models.mail_bridge import MailBridgeIdentity
from app.security.cipher import decrypt_json

BASE_FOLDERS = [
    {"id": "in", "name": "INBOX", "kind": "inbox"},
    {"id": "trash", "name": "Trash", "kind": "trash"},
    {"id": "archive", "name": "Archive", "kind": "archive"},
    {"id": "info", "name": "informativo", "kind": "custom"},
]
HEADER = "<list.element@tutabridge.local>"


@pytest.fixture
async def account(client, make_user, auth_as):
    admin = await make_user(role=UserRole.ADMIN)
    auth_as(admin)
    r = await client.post(
        "/api/mail/mailboxes", json={"label": "Bridge", "address": "test@example.com"}
    )
    assert r.status_code == 201
    b = r.json()
    return {
        "id": UUID(b["id"]),
        "url": f"/api/mail/agent/{b['id']}",
        "headers": {"Authorization": f"Bearer {b['agent_token']}"},
    }


async def ingest(client, account, *, header=HEADER, source="imap:10:1", folder="INBOX"):
    r = await client.post(
        account["url"] + "/ingest",
        headers=account["headers"],
        json={
            "messages": [
                {
                    "source_id": source,
                    "folder": folder,
                    "received_at": datetime.now(UTC).isoformat(),
                    "from_address": "sender@example.com",
                    "to": ["test@example.com"],
                    "message_id": header,
                    "subject": "Unchanged",
                    "text": "Keep original content",
                    "attachments": [
                        {
                            "filename": "keep.txt",
                            "content_type": "text/plain",
                            "data_base64": "a2VlcA==",
                        }
                    ],
                }
            ]
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def snapshot(*, folder="info", header=HEADER, folders=None, messages=None, seconds=0):
    return {
        "version": 1,
        "complete": True,
        "observed_at": (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat(),
        "folders": folders or BASE_FOLDERS,
        "messages": messages
        if messages is not None
        else [{"message_id": header, "folder_id": folder}],
    }


async def reconcile(client, account, data):
    return await client.post(account["url"] + "/reconcile", headers=account["headers"], json=data)


async def stored(db, account):
    return (
        await db.scalars(
            select(MailMessage)
            .execution_options(populate_existing=True)
            .where(MailMessage.mailbox_id == account["id"])
            .order_by(MailMessage.created_at)
        )
    ).all()


@pytest.mark.asyncio
async def test_move_rename_delete_restore_preserve_content_and_index(client, account, db):
    await ingest(client, account)
    first = (await stored(db, account))[0]
    original_id, original_source = first.id, first.source_id
    r = await reconcile(client, account, snapshot())
    assert r.status_code == 200, r.text
    assert r.json()["complete"] is True
    assert r.json()["identities_changed"] == 1
    first = (await stored(db, account))[0]
    content = decrypt_json(first.content_enc)
    assert content["folder"] == "informativo"
    assert content["text"] == "Keep original content"
    assert first.id == original_id and first.source_id == original_source
    assert (
        await db.scalar(
            select(func.count())
            .select_from(MailAttachment)
            .where(MailAttachment.message_id == first.id)
        )
        == 1
    )
    index = await db.get(MailCaixaIndice, first.id)
    assert index.fonte_em == first.updated_at
    assert (
        await db.scalar(
            select(func.count())
            .select_from(MailFolder)
            .where(MailFolder.mailbox_id == account["id"])
        )
        == 0
    )
    renamed = [dict(f, name="avisos") if f["id"] == "info" else f for f in BASE_FOLDERS]
    assert (
        await reconcile(client, account, snapshot(folders=renamed, seconds=1))
    ).status_code == 200
    assert decrypt_json((await stored(db, account))[0].content_enc)["folder"] == "avisos"
    assert (
        await reconcile(client, account, snapshot(folders=renamed, messages=[], seconds=2))
    ).status_code == 200
    c = decrypt_json((await stored(db, account))[0].content_enc)
    assert c["folder"] == "Trash" and c["tuta"]["folder_kind"] == "3"
    assert c["bridge_previous_folder"] == "avisos"
    assert (
        await reconcile(client, account, snapshot(folders=renamed, seconds=3))
    ).status_code == 200
    c = decrypt_json((await stored(db, account))[0].content_enc)
    assert c["folder"] == "avisos" and "bridge_previous_folder" not in c


@pytest.mark.asyncio
async def test_baseline_preserves_historical_and_removed_folder_archives_it(client, account, db):
    await ingest(client, account, header="<list.historical@tutabridge.local>", folder="informativo")
    assert (await reconcile(client, account, snapshot(messages=[]))).status_code == 200
    assert decrypt_json((await stored(db, account))[0].content_enc)["folder"] == "informativo"
    renamed = [dict(f, name="avisos") if f["id"] == "info" else f for f in BASE_FOLDERS]
    assert (
        await reconcile(client, account, snapshot(folders=renamed, messages=[], seconds=1))
    ).status_code == 200
    assert decrypt_json((await stored(db, account))[0].content_enc)["folder"] == "avisos"
    assert (
        await reconcile(client, account, snapshot(folders=BASE_FOLDERS[:3], messages=[], seconds=2))
    ).status_code == 200
    c = decrypt_json((await stored(db, account))[0].content_enc)
    assert c["folder"] == "Archive" and c["bridge_previous_folder"] == "avisos"
    assert len(await stored(db, account)) == 1


@pytest.mark.asyncio
async def test_snapshot_deduplicates_new_source_but_preserves_legacy_duplicates(
    client, account, db
):
    await ingest(client, account)
    # Legacy duplicate from before identities were introduced, keep its UUID/body.
    original = (await stored(db, account))[0]
    duplicate = MailMessage(
        mailbox_id=account["id"],
        source_id="imap:10:2",
        direction="inbound",
        received_at=original.received_at,
        content_enc=original.content_enc,
    )
    db.add(duplicate)
    await db.commit()
    assert (await reconcile(client, account, snapshot())).status_code == 200
    new_source = "tuta-bridge:" + hashlib.sha256(HEADER.encode()).hexdigest()
    result = await ingest(client, account, source=new_source, folder="informativo")
    assert result["accepted"] == 0 and result["duplicates"] == 1
    rows = await stored(db, account)
    assert len(rows) == 2
    assert all(decrypt_json(r.content_enc)["folder"] == "informativo" for r in rows)
    identities = (
        await db.scalars(
            select(MailBridgeIdentity).where(MailBridgeIdentity.mailbox_id == account["id"])
        )
    ).all()
    assert len(identities) == 1


@pytest.mark.asyncio
async def test_live_mailbox_counts_and_search_share_canonical_membership(client, account, db):
    url = f"/api/mail/mailboxes/{account['id']}"
    await ingest(client, account)
    original = (await stored(db, account))[0]
    db.add(
        MailMessage(
            mailbox_id=account["id"],
            source_id="imap:99:1",
            direction="inbound",
            received_at=original.received_at,
            content_enc=original.content_enc,
        )
    )
    await db.commit()
    await ingest(client, account, source="imap:10:2", header="<list.historic@tutabridge.local>")
    await ingest(client, account, source="legacy-other", header="<unknown@example.test>")

    async def check(expected, params=None):
        params = params or {}
        folders = (await client.get(url + "/pastas", params=params)).json()
        assert folders["pastas"][0]["quantidade"] == len(expected)
        assert sum(store["quantidade"] for store in folders["lojas"]) == len(expected)
        page = (await client.get(url + "/lista", params={**params, "q": "Unchanged"})).json()
        assert {row["id"] for row in page["itens"]} == expected
        return folders

    assert (await reconcile(client, account, snapshot(seconds=60))).status_code == 200
    folders = await check({str(original.id)})
    assert (await client.get(url + "/messages")).json()["items"][0]["id"] == str(original.id)
    assert len((await client.get(url + "/messages")).json()["items"]) == 1
    store_key = folders["lojas"][0]["chave"]
    folder_key = next(f["id"] for f in folders["pastas"] if f["nome"] == "informativo")
    await check({str(original.id)}, {"pasta": folder_key, "loja": store_key})

    # Recent according to its database import, even when the Mac clock is ahead.
    header = "<list.new@tutabridge.local>"
    await ingest(client, account, source="imap:10:3", header=header)
    new = next(m for m in await stored(db, account) if m.source_id == "imap:10:3")
    await check({str(original.id), str(new.id)})
    assert (
        await reconcile(client, account, snapshot(header=header, folder="trash", seconds=61))
    ).status_code == 200
    result = await check({str(new.id)})
    assert next(f for f in result["pastas"] if f["nome"] == "Lixeira")["total"] == 1
    # Missing from the Tuta, including never confirmed or duplicate mail, is retained
    # for authorized records already linked to that UUID.
    assert (await client.get(f"/api/mail/messages/{original.id}")).status_code == 200
    assert len(await stored(db, account)) == 5


@pytest.mark.asyncio
async def test_inventory_requests_only_missing_source_messages_until_ingested(client, account):
    await ingest(client, account)
    unseen = "<list.older@tutabridge.local>"
    digest = hashlib.sha256(unseen.encode()).hexdigest()
    messages = [
        {"message_id": HEADER, "folder_id": "info"},
        {"message_id": unseen, "folder_id": "in"},
    ]
    for seconds in (0, 1):
        result = await reconcile(client, account, snapshot(messages=messages, seconds=seconds))
        assert result.status_code == 200
        assert result.json()["missing_digests"] == [digest]
        assert set(result.json()["recovery_proofs"]) == {digest}
        if seconds == 0:
            previous_proofs = result.json()["recovery_proofs"]
    url = f"/api/mail/mailboxes/{account['id']}/pastas"
    assert (await client.get(url)).json()["inventario_tuta"] == {"total": 2, "pendentes": 1}
    assert (await client.get(url, params={"pasta": "s1"})).json()["inventario_tuta"] is None
    payload = {
        "message_id": unseen,
        "source_id": "tuta-bridge:" + digest,
        "folder": "INBOX",
        "received_at": datetime.now(UTC).isoformat(),
        "from_address": "sender@example.com",
    }

    async def recover(folder, proofs):
        return await client.post(
            account["url"] + "/ingest",
            headers=account["headers"],
            json={
                "inventory_recovery": True,
                "messages": [{**payload, "folder": folder}],
                "recovery_proofs": proofs,
            },
        )

    assert (await recover("INBOX", previous_proofs)).status_code == 409
    assert (await recover("informativo", result.json()["recovery_proofs"])).status_code == 409
    assert (await recover("INBOX", {})).status_code == 409
    # An old UID recovered by the bridge is idempotent and immediately clears
    # the next recovery request, independently of the folder's normal cursor.
    source = "tuta-bridge:" + digest
    recovered = await recover("INBOX", result.json()["recovery_proofs"])
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["accepted"] == 1
    assert (await ingest(client, account, header=unseen, source=source))["duplicates"] == 1
    result = await reconcile(client, account, snapshot(messages=messages, seconds=2))
    assert result.json()["missing_digests"] == []
    assert (await client.get(url)).json()["inventario_tuta"] == {"total": 2, "pendentes": 0}


@pytest.mark.asyncio
async def test_partial_unknown_duplicate_stale_inventory_are_atomic(client, account, db):
    await ingest(client, account)
    baseline = snapshot()
    assert (await reconcile(client, account, baseline)).status_code == 200
    before = (await stored(db, account))[0].content_enc
    invalids = [
        dict(snapshot(), complete=False),
        snapshot(folder="unknown"),
        snapshot(messages=[{"message_id": HEADER, "folder_id": "in"}] * 2),
    ]
    for invalid in invalids:
        r = await reconcile(client, account, invalid)
        assert r.status_code == 422, r.text
    r = await reconcile(client, account, baseline)
    assert r.status_code == 409
    r = await reconcile(client, account, snapshot(seconds=900))
    assert r.status_code == 409
    assert (await stored(db, account))[0].content_enc == before


@pytest.mark.asyncio
async def test_new_stable_ingest_is_idempotent_and_scoped(client, account, db, make_user, auth_as):
    source = "tuta-bridge:" + hashlib.sha256(HEADER.encode()).hexdigest()
    await reconcile(client, account, snapshot(messages=[]))
    assert (await ingest(client, account, source=source, folder="informativo"))["accepted"] == 1
    assert (await ingest(client, account, source=source, folder="informativo"))["duplicates"] == 1
    row = (await stored(db, account))[0]
    assert decrypt_json(row.content_enc)["tuta"]["folder_kind"] == "0"
    other = await client.post(
        "/api/mail/mailboxes", json={"label": "Other", "address": "other@example.com"}
    )
    b = other.json()
    second = {
        "url": f"/api/mail/agent/{b['id']}",
        "headers": {"Authorization": f"Bearer {b['agent_token']}"},
    }
    assert (await ingest(client, second, source=source))["accepted"] == 1
    denied = await client.post(
        second["url"] + "/reconcile", headers=account["headers"], json=snapshot()
    )
    assert denied.status_code == 401


@pytest.mark.asyncio
async def test_recurring_unchanged_snapshot_does_not_decrypt_mail_bodies(
    client, account, db, monkeypatch
):
    from app.services import mail_bridge_sync

    await ingest(client, account)
    assert (await reconcile(client, account, snapshot())).status_code == 200
    ciphertext = (await stored(db, account))[0].content_enc
    calls = []
    original = mail_bridge_sync.decrypt_json

    def observe(value):
        assert value != ciphertext, "Unchanged mailbox body should not be decrypted again"
        calls.append(value)
        return original(value)

    monkeypatch.setattr(mail_bridge_sync, "decrypt_json", observe)
    result = await reconcile(client, account, snapshot(seconds=1))
    assert result.status_code == 200, result.text
    assert result.json()["updated"] == 0 and len(calls) == 1
    assert result.json()["identities_changed"] == 0


@pytest.mark.asyncio
async def test_public_manual_folder_rename_preserves_routing_and_private_meta(client, account, db):
    await ingest(client, account, folder="informativo")
    row = (await stored(db, account))[0]
    public = MailFolder(
        mailbox_id=account["id"],
        chave="informativo",
        nome="informativo",
        tipo_tuta="0",
        plataforma_manual="ml",
        ler="corpo",
        revisada=True,
    )
    db.add(public)
    await db.flush()
    meta = MailMessageMeta(
        message_id=row.id,
        mailbox_id=account["id"],
        folder_id=public.id,
        estado="ignorado",
        motivo="original",
    )
    db.add(meta)
    await db.commit()
    folder_uuid = public.id
    assert (await reconcile(client, account, snapshot())).status_code == 200
    renamed = [dict(f, name="avisos") if f["id"] == "info" else f for f in BASE_FOLDERS]
    assert (
        await reconcile(client, account, snapshot(folders=renamed, seconds=1))
    ).status_code == 200
    await db.refresh(public)
    await db.refresh(meta)
    assert public.id == folder_uuid and public.chave == "avisos"
    assert public.plataforma_manual == "ml" and public.revisada
    assert meta.folder_id == folder_uuid and meta.estado == "ignorado" and meta.motivo == "original"


def test_trash_subfolder_kind_is_authoritative():
    from app.services.mail_bridge_sync import folder_content

    assert (
        folder_content({"id": "x", "name": "Trash/antiga", "kind": "custom"})["tuta"]["folder_kind"]
        == "3"
    )
    assert (
        folder_content({"id": "x", "name": "Trash news", "kind": "custom"})["tuta"]["folder_kind"]
        == "0"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("marked", [True, False])
async def test_rename_over_historical_name_keeps_current_sidebar_choice(
    client, account, db, marked
):
    from app.services.mail_atendimento.barra_lojas import pastas_da_barra

    current = MailFolder(
        mailbox_id=account["id"],
        chave="*problemas",
        nome="*problemas",
        tipo_tuta="0",
        na_caixa=marked,
    )
    historical = MailFolder(
        mailbox_id=account["id"],
        chave="problemas",
        nome="problemas",
        tipo_tuta="0",
        na_caixa=not marked,
        sumiu_em=datetime.now(UTC),
        categoria="informativo",
    )
    db.add_all([current, historical])
    await db.commit()

    async def observe(name, seconds):
        folders = [*BASE_FOLDERS, {"id": "stable", "name": name, "kind": "custom"}]
        result = await reconcile(
            client, account, snapshot(folders=folders, messages=[], seconds=seconds)
        )
        assert result.status_code == 200
        await db.refresh(current)
        await db.refresh(historical)

    await observe("*problemas", 0)
    await observe("problemas", 1)
    assert historical.sumiu_em is None and historical.na_caixa is marked
    assert historical.categoria == "informativo"
    assert current.sumiu_em is not None and not current.na_caixa
    sidebar = await pastas_da_barra(db)
    assert ("problemas" in sidebar.por_grupo) is marked
    assert "*problemas" not in sidebar.por_grupo
    # A later manual choice must survive both polling and the reverse rename.
    historical.na_caixa = not marked
    await db.commit()
    await observe("problemas", 2)
    assert historical.na_caixa is not marked
    await observe("*problemas", 3)
    assert current.sumiu_em is None and current.na_caixa is not marked
    assert historical.sumiu_em is not None and not historical.na_caixa


@pytest.mark.asyncio
@pytest.mark.parametrize("destination", ["alpha", "gamma"])
async def test_simultaneous_folder_renames_take_marks_from_original_ids(
    client, account, db, destination
):
    for key, marked in [("alpha", True), ("beta", False)]:
        db.add(
            MailFolder(
                mailbox_id=account["id"], chave=key, nome=key, tipo_tuta="0", na_caixa=marked
            )
        )
    await db.commit()
    for seconds, (a, b) in enumerate([("alpha", "beta"), ("beta", destination)]):
        folders = [
            *BASE_FOLDERS,
            {"id": "a", "name": a, "kind": "custom"},
            {"id": "b", "name": b, "kind": "custom"},
        ]
        assert (
            await reconcile(
                client, account, snapshot(folders=folders, messages=[], seconds=seconds)
            )
        ).status_code == 200
    selected = await db.scalars(
        select(MailFolder.chave).where(
            MailFolder.mailbox_id == account["id"], MailFolder.na_caixa.is_(True)
        )
    )
    assert selected.all() == ["beta"]


@pytest.mark.asyncio
async def test_single_bridge_import_many_files_and_recovery_replay(client, account, db):
    from app.schemas.mail import MAX_BRIDGE_ATTACHMENTS

    digest = hashlib.sha256(HEADER.encode("ascii")).hexdigest()
    result = await reconcile(client, account, snapshot())
    assert result.status_code == 200
    item = {
        "message_id": HEADER,
        "source_id": "tuta-bridge:" + digest,
        "folder": "informativo",
        "received_at": (datetime.now(UTC) - timedelta(days=3)).isoformat(),
        "from_address": "sender@example.com",
        "html": "<p>body</p>",
        "attachments": [
            {"filename": f"part{i}.txt", "data_base64": "eA==", "content_id": f"part{i}"}
            for i in range(MAX_BRIDGE_ATTACHMENTS)
        ],
    }

    async def post(*messages, **options):
        return await client.post(
            account["url"] + "/ingest",
            headers={**account["headers"], "X-DaVinci-Tuta-Single": "1"},
            json={"messages": messages, **options},
        )

    extra = {"filename": "extra.txt", "data_base64": "eA=="}
    assert (await post(dict(item, attachments=[*item["attachments"], extra]))).status_code == 422
    assert (await post(item, item)).status_code == 422
    assert (await post(dict(item, source_id="tuta-bridge:" + "0" * 64))).status_code == 422
    assert (await post(item, inventory_recovery=True)).status_code == 409
    assert not await stored(db, account)
    recovery = {"inventory_recovery": True, "recovery_proofs": result.json()["recovery_proofs"]}
    assert (await post(item, **recovery)).json()["accepted"] == 1
    assert (await post(item, **recovery)).json()["duplicates"] == 1
    assert (await post(item)).json()["duplicates"] == 1
    [message] = await stored(db, account)
    assert message.attachment_count == MAX_BRIDGE_ATTACHMENTS
    assert (
        await db.scalar(
            select(func.count())
            .select_from(MailAttachment)
            .where(MailAttachment.message_id == message.id)
        )
    ) == MAX_BRIDGE_ATTACHMENTS
    assert (await db.get(MailMessageMeta, message.id)).estado == "ignorado"
    assert (await reconcile(client, account, snapshot(seconds=1))).json()["missing_digests"] == []


@pytest.mark.asyncio
async def test_history_invalid_sender_is_read_only_and_requires_proof(client, account, db):
    from app.models.mail import MailMailbox
    from app.services.mail_central import reply_envelope

    digest = hashlib.sha256(HEADER.encode("ascii")).hexdigest()
    result = await reconcile(client, account, snapshot())
    item = {
        "source_id": "tuta-bridge:" + digest,
        "message_id": HEADER,
        "received_at": (datetime.now(UTC) - timedelta(days=3)).isoformat(),
        "from_address": "",
        "archived_headers": {"from": "unknown"},
        "folder": "informativo",
        "text": "Historical message",
    }
    payload = {"messages": [item]}
    endpoint = account["url"] + "/ingest"
    headers = {**account["headers"], "X-DaVinci-Tuta-Single": "1"}
    assert (await client.post(endpoint, headers=headers, json=payload)).status_code == 422
    payload.update(inventory_recovery=True, recovery_proofs=result.json()["recovery_proofs"])
    assert (
        await client.post(endpoint, headers=account["headers"], json=payload)
    ).status_code == 422
    item["reply_to"] = "someone@example.com"
    assert (await client.post(endpoint, headers=headers, json=payload)).status_code == 422
    item.pop("reply_to")
    assert (await client.post(endpoint, headers=headers, json=payload)).status_code == 200
    [message] = await stored(db, account)
    content = decrypt_json(message.content_enc)
    assert content["archived_headers"] == {"from": "unknown"}
    assert content["from_address"] == ""
    assert (await db.get(MailMessageMeta, message.id)).estado == "ignorado"
    mailbox = await db.get(MailMailbox, account["id"])
    envelope = reply_envelope(mailbox, message)
    assert not envelope["can_reply"] and not envelope["allowed_from_addresses"]
    assert not envelope["to"] and not envelope["from_address"]


def test_tuta_large_attachment_does_not_raise_legacy_or_send_limits():
    import base64

    from pydantic import ValidationError

    from app.schemas.mail import AttachmentIn, BridgeAttachmentIn, ComposeAttachmentIn

    raw = b"z" * (10 * 1024 * 1024 + 1)
    file = {
        "filename": "big.txt",
        "content_type": "text/plain",
        "data_base64": base64.b64encode(raw).decode(),
    }
    assert BridgeAttachmentIn(**file).filename == "big.txt"
    for model in [AttachmentIn, ComposeAttachmentIn]:
        with pytest.raises(ValidationError):
            model(**file)


def test_bridge_validates_combined_bytes_and_rejects_extra_padding(monkeypatch):
    from pydantic import ValidationError

    from app.schemas import mail

    monkeypatch.setattr(mail, "MAX_BRIDGE_FILE_BYTES", 5)
    part = {"filename": "small.bin", "data_base64": "YWJj"}
    with pytest.raises(ValidationError, match="invalid_base64"):
        mail.BridgeAttachmentIn(**{**part, "data_base64": "YWJj===="})
    with pytest.raises(ValidationError, match="attachments_too_large"):
        mail.BridgeMessageIn(
            source_id="tuta-bridge:test",
            received_at=datetime.now(UTC),
            from_address="test@example.com",
            folder="INBOX",
            attachments=[part, part],
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("destination", ["problemas", "Trash/problemas", "Spam/problemas"])
async def test_restricted_folders_follow_identity_not_reused_name(
    client, account, db, make_user, destination
):
    from app.models.mail_admin import MailLeitorPastas
    from app.services.mail_atendimento import indice, pastas
    from app.services.mail_bridge_sync import folder_content

    def key(name):
        folder = {"kind": "custom", "name": name}
        return indice.chave_da_pasta(account["id"], pastas.do_conteudo(folder_content(folder)))

    async def observe(name, other, seconds):
        folders = [
            *BASE_FOLDERS,
            {"id": "same", "name": name, "kind": "custom"},
            {"id": "other", "name": other, "kind": "custom"},
        ]
        result = await reconcile(
            client, account, snapshot(folders=folders, folder="same", seconds=seconds)
        )
        assert result.status_code == 200

    await ingest(client, account)
    await observe("*problemas", "problemas", 0)
    first, second = await make_user(role=UserRole.USER), await make_user(role=UserRole.USER)
    a = MailLeitorPastas(mailbox_id=account["id"], user_id=first.id, pastas=[key("*problemas")])
    b = MailLeitorPastas(
        mailbox_id=account["id"], user_id=second.id, pastas=[key("problemas"), "s1"]
    )
    db.add_all([a, b])
    await db.commit()
    for seconds in (1, 2):
        await observe(destination, "*problemas", seconds)
        await db.refresh(a)
        await db.refresh(b)
        assert a.pastas == ([key("problemas")] if destination == "problemas" else [])
        assert set(b.pastas) == {key("*problemas"), "s1"}
        assert (
            await db.scalar(
                select(MailCaixaIndice.pasta_chave).where(
                    MailCaixaIndice.mailbox_id == account["id"]
                )
            )
        ) == key(destination)


@pytest.mark.asyncio
async def test_atendimento_refresh_after_rename_keeps_messages_and_sidebar(client, account, db):
    await ingest(client, account)
    row = MailFolder(
        mailbox_id=account["id"],
        chave="*problemas",
        nome="*problemas",
        tipo_tuta="0",
        na_caixa=True,
    )
    db.add(row)
    await db.commit()
    for seconds, name in enumerate(["*problemas", "problemas", "problemas"]):
        folders = [*BASE_FOLDERS, {"id": "stable", "name": name, "kind": "custom"}]
        result = await reconcile(
            client, account, snapshot(folders=folders, folder="stable", seconds=seconds)
        )
        assert result.status_code == 200
        r = await client.get(f"/api/mail/mailboxes/{account['id']}/pastas")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        shown = [f for f in r.json()["pastas"] if f["nome"] in {"*problemas", "problemas"}]
        assert [(f["nome"], f["total"], f["na_caixa"], f["pasta_id"]) for f in shown] == [
            (name, 1, True, str(row.id))
        ]
