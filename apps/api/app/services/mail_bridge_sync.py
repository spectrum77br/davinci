"""Apply authoritative bridge inventories without removing stored email content.

The existing mailbox lock serializes inventory and ingestion. Only a complete,
newer inventory may rename folders or mark previously observed mail as missing.
Folder names remain inside existing encrypted content; the side table stores
mailbox-scoped message hashes, opaque folder IDs and local message UUIDs.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import func, or_, select, true
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.mail import MailMailbox, MailMessage
from app.models.mail_admin import MailLeitorPastas
from app.models.mail_atendimento import MailCaixaIndice, MailFolder, MailMessageMeta
from app.models.mail_bridge import MailBridgeIdentity
from app.schemas.mail import Ingest
from app.schemas.mail_bridge_sync import MESSAGE_ID_PATTERN, BridgeSnapshot
from app.security.cipher import decrypt_json, encrypt_json
from app.services.mail_atendimento import indice, pastas

CATALOG_KEY = "bridge_folder_catalog"
KINDS = {
    "custom": "0",
    "inbox": "1",
    "sent": "2",
    "trash": "3",
    "archive": "4",
    "spam": "5",
    "drafts": "6",
}
HEADER = re.compile(MESSAGE_ID_PATTERN)
LEGACY_SOURCE = re.compile(r"^imap(?::folder:[a-f0-9]{64})?:[0-9]+:[0-9]+$")


def identity_digest(message_id: object) -> str | None:
    if not isinstance(message_id, str) or not HEADER.fullmatch(message_id):
        return None
    return hashlib.sha256(message_id.encode("ascii")).hexdigest()


def source_digest(source_id: str, message_id: object) -> str | None:
    digest = identity_digest(message_id)
    if digest and (source_id == "tuta-bridge:" + digest or LEGACY_SOURCE.fullmatch(source_id)):
        return digest
    return None


def _recovery_proof(mailbox_id: UUID, snapshot_time: str, folder_id: str, digest: str) -> str:
    payload = f"mail-inventory-recovery-v1\n{mailbox_id}\n{snapshot_time}\n{folder_id}\n{digest}"
    return hmac.digest(get_settings().jwt_secret.encode(), payload.encode("ascii"), "sha256").hex()


def validate_recovery(mailbox: MailMailbox, body: Ingest) -> None:
    """Only the missing messages requested for this mailbox's latest full inventory."""
    from app.services.mail_central import MailError

    saved = catalog(mailbox)
    snapshot = confirmed_inventory(saved)
    if not snapshot or not body.messages or body.enrich_existing_only:
        raise MailError("bridge_recovery_not_requested", 409)
    by_name = {folder.name: folder.id for folder in snapshot.folders}
    for item in body.messages:
        digest = identity_digest(item.message_id)
        folder_id = by_name.get(item.folder)
        if not digest or not folder_id or item.source_id != "tuta-bridge:" + digest:
            raise MailError("bridge_recovery_not_requested", 409)
        expected = _recovery_proof(mailbox.id, saved["observed_at"], folder_id, digest)
        supplied = body.recovery_proofs.get(digest, "")
        if not re.fullmatch(r"[0-9a-f]{64}", supplied) or not hmac.compare_digest(
            supplied, expected
        ):
            raise MailError("bridge_recovery_not_requested", 409)


def catalog(mailbox: MailMailbox) -> dict:
    value = decrypt_json(mailbox.config_enc).get(CATALOG_KEY)
    return value if isinstance(value, dict) else {}


def confirmed_inventory(saved: dict) -> BridgeSnapshot | None:
    if saved.get("inventory_ready") is not True:
        return None
    try:
        return BridgeSnapshot.model_validate(
            {
                "version": saved.get("version"),
                "complete": True,
                "observed_at": saved.get("observed_at"),
                "folders": saved.get("folders"),
                "messages": [],
            }
        )
    except ValidationError:
        return None


def visible_in_inventory(mailbox: MailMailbox, message_id):
    """Membership shared by the mailbox list, search and all folder/store counts."""
    saved = catalog(mailbox)
    snapshot = confirmed_inventory(saved)
    if snapshot is None:
        return true()
    canonical = select(MailBridgeIdentity.canonical_message_id).where(
        MailBridgeIdentity.mailbox_id == mailbox.id,
        MailBridgeIdentity.last_seen_at.is_not(None),
        MailBridgeIdentity.missing_at.is_(None),
    )
    # Ingestion and reconciliation both lock this mailbox. Receipts written after
    # the inventory transaction are new evidence, even for mail with an old Date.
    checkpoint = snapshot.observed_at
    applied = saved.get("applied_at")
    if isinstance(applied, str):
        try:
            recorded = datetime.fromisoformat(applied)
        except ValueError:
            recorded = None
        if recorded is not None and recorded.tzinfo is not None:
            checkpoint = recorded
    new = select(MailMessage.id).where(
        MailMessage.mailbox_id == mailbox.id,
        MailMessage.created_at > checkpoint,
    )
    return message_id.in_(canonical.union_all(new))


def folder_content(folder: dict) -> dict:
    name = folder["name"]
    kind = folder["kind"]
    if kind == "custom":
        # A deleted subfolder keeps its MailSet kind; its ancestor defines the
        # special-use behavior. Never classify arbitrary names containing trash.
        if name.startswith("Trash/"):
            kind = "trash"
        elif name.startswith("Spam/"):
            kind = "spam"
    return {
        "folder": name,
        "tuta": {
            "folder_key": name,
            "folder_path": name,
            "folder_kind": KINDS[kind],
            "deleted": kind == "trash",
        },
    }


def decorate_ingest_content(mailbox: MailMailbox, source_id: str, content: dict) -> dict:
    if not source_digest(source_id, content.get("message_id")):
        return content
    for folder in catalog(mailbox).get("folders", []):
        if folder["name"] == content.get("folder"):
            parts = folder_content(folder)
            content["tuta"] = {**content.get("tuta", {}), **parts["tuta"]}
            break
    return content


async def canonical_message(session: AsyncSession, mailbox_id, source_id: str, message_id: str):
    digest = source_digest(source_id, message_id)
    if not digest:
        return None
    return await session.scalar(
        select(MailMessage)
        .join(MailBridgeIdentity, MailBridgeIdentity.canonical_message_id == MailMessage.id)
        .where(
            MailBridgeIdentity.mailbox_id == mailbox_id,
            MailBridgeIdentity.digest == digest,
            MailMessage.mailbox_id == mailbox_id,
        )
    )


async def remember_message(
    session: AsyncSession, message: MailMessage, message_id: str, mailbox: MailMailbox
):
    digest = source_digest(message.source_id, message_id)
    if digest:
        content = decrypt_json(message.content_enc)
        folder_id = next(
            (
                f["id"]
                for f in catalog(mailbox).get("folders", [])
                if f["name"] == content.get("folder")
            ),
            None,
        )
        await session.execute(
            pg_insert(MailBridgeIdentity)
            .values(
                mailbox_id=message.mailbox_id,
                digest=digest,
                canonical_message_id=message.id,
                message_ids=[str(message.id)],
                folder_id=folder_id,
            )
            .on_conflict_do_nothing(index_elements=["mailbox_id", "digest"])
        )


async def _rename_reader_keys(
    session: AsyncSession, mailbox_id: UUID, old_by_id: dict, renames: dict[str, dict]
) -> None:
    # A restricted reader follows the same personal folder, never a replacement
    # that reuses its path. Do not convert a personal grant to all of Trash/Spam.
    def personal_key(folder: dict) -> str | None:
        item = pastas.do_conteudo(folder_content(folder))
        if item.tipo_tuta != KINDS["custom"]:
            return None
        return indice.chave_da_pasta(mailbox_id, item)

    moves = {}
    for target in renames.values():
        old, new = personal_key(old_by_id[target["id"]]), personal_key(target)
        if old:
            moves[old] = new
        if new:
            # Discard stale grants on the destination unless that folder also
            # moved in this snapshot. Resolve swaps from the original list once.
            moves.setdefault(new, None)
    if not moves:
        return
    readers = await session.scalars(
        select(MailLeitorPastas)
        .where(MailLeitorPastas.mailbox_id == mailbox_id)
        .order_by(MailLeitorPastas.user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    for reader in readers:
        if moves.keys().isdisjoint(reader.pastas):
            continue
        updated = {moves.get(key, key) for key in reader.pastas}
        # An empty list means no visible folders. Removing the row would give
        # the reader the entire mailbox.
        reader.pastas = sorted(updated - {None})


async def _rename_folders(
    session: AsyncSession,
    mailbox_id: UUID,
    folders: dict[str, MailFolder],
    renames: dict[str, dict],
    by_name: dict[str, dict],
    now: datetime,
) -> dict[str, bool]:
    # The public table is keyed by path. Capture choices by the bridge's stable
    # identity before touching any rows, including for swaps and rename chains.
    original = folders.copy()
    choices = {}
    for source, target in renames.items():
        row = original.get(source)
        name = target["name"]
        if row is None or row.sumiu_em is not None:
            # An empty folder may have no public row. A historical destination
            # belongs to a different folder and must not opt this one in.
            choices[name] = False
            continue
        kind = folder_content(target)["tuta"]["folder_kind"]
        choices.setdefault(source, False)
        choices[name] = bool(row.na_caixa and kind == KINDS["custom"] and pastas.e_criada(row))
        if name not in original and source not in by_name:
            # Ordinary rename: preserve the UUID and all existing metadata.
            del folders[source]
            row.chave = row.caminho = name
            row.nome = name.rsplit("/", 1)[-1]
            row.tipo_tuta = kind
            folders[name] = row

    for name, marked in choices.items():
        # On a collision only the sidebar choice follows the rename. A real
        # deletion/recreation (no matching ID) keeps its normal inheritance.
        if name not in folders and name in by_name and marked:
            folders[name], _ = await pastas.garantir(
                session, mailbox_id, pastas.do_conteudo(folder_content(by_name[name])), agora=now
            )
    return choices


async def reconcile(session: AsyncSession, mailbox: MailMailbox, body: BridgeSnapshot) -> dict:
    from app.services.mail_central import MailError

    now = datetime.now(UTC)
    observed = body.observed_at.astimezone(UTC)
    if observed > now + timedelta(minutes=5) or observed < now - timedelta(minutes=15):
        raise MailError("bridge_snapshot_time_invalid", 409)
    config = decrypt_json(mailbox.config_enc)
    previous = config.get(CATALOG_KEY) or {}
    previous_time = previous.get("observed_at")
    if previous_time and observed <= datetime.fromisoformat(previous_time):
        raise MailError("bridge_snapshot_stale", 409)
    if not await indice.pegar_trava(session, mailbox.id):
        raise MailError("bridge_index_busy", 409)

    folders = [f.model_dump() for f in body.folders]
    by_id = {f["id"]: f for f in folders}
    by_name = {f["name"]: f for f in folders}
    by_kind = {f["kind"]: f for f in folders if f["kind"] != "custom"}
    placements = {identity_digest(m.message_id): by_id[m.folder_id] for m in body.messages}
    old_by_id = {f["id"]: f for f in previous.get("folders", [])}
    identities = (
        await session.scalars(
            select(MailBridgeIdentity).where(MailBridgeIdentity.mailbox_id == mailbox.id)
        )
    ).all()
    identity_values = {
        i.digest: {
            "mailbox_id": mailbox.id,
            "digest": i.digest,
            "canonical_message_id": i.canonical_message_id,
            "message_ids": list(i.message_ids),
            "folder_id": i.folder_id,
            "last_seen_at": i.last_seen_at,
            "missing_at": i.missing_at,
        }
        for i in identities
    }

    def identity_state(value):
        return (
            value["last_seen_at"],
            value["missing_at"],
            value["folder_id"],
            tuple(value["message_ids"]),
        )

    previous_identity_states = {
        digest: identity_state(value) for digest, value in identity_values.items()
    }
    metas = {
        m.message_id: m
        for m in (
            await session.scalars(
                select(MailMessageMeta).where(
                    MailMessageMeta.mailbox_id == mailbox.id, MailMessageMeta.folder_id.is_not(None)
                )
            )
        ).all()
    }
    renames = {
        old["name"]: by_id[key]
        for key, old in old_by_id.items()
        if key in by_id and old["name"] != by_id[key]["name"]
    }
    query = select(MailFolder).where(MailFolder.mailbox_id == mailbox.id)
    if renames:
        # Serialize with sidebar edits while the rows change names.
        involved = set(renames) | {target["name"] for target in renames.values()}
        await session.execute(
            select(MailFolder.id)
            .where(MailFolder.mailbox_id == mailbox.id, MailFolder.chave.in_(involved))
            .order_by(MailFolder.id)
            .with_for_update()
        )
        query = query.execution_options(populate_existing=True)
    public_folders = {f.chave: f for f in (await session.scalars(query)).all()}
    choices = {}
    if renames:
        choices = await _rename_folders(session, mailbox.id, public_folders, renames, by_name, now)
        await _rename_reader_keys(session, mailbox.id, old_by_id, renames)

    bootstrap = not previous.get("inventory_ready")
    targets = {}
    candidate_ids = set()
    for digest, identity in identity_values.items():
        target, reason = placements.get(digest), None
        must_move = False
        if target is None and identity["last_seen_at"] is not None:
            target, reason = by_kind["trash"], "missing_from_source"
        elif target is None and identity["folder_id"]:
            target = by_id.get(identity["folder_id"])
            if target is None:
                target, reason = by_kind["archive"], "source_folder_removed"
        if target is not None:
            old_folder = old_by_id.get(identity["folder_id"])
            must_move = (
                target["id"] != identity["folder_id"]
                or (old_folder is not None and old_folder != target)
                or (digest in placements and identity["missing_at"] is not None)
            )
            if must_move:
                targets[digest] = (target, reason)
                candidate_ids.update(UUID(x) for x in identity["message_ids"])
            identity["folder_id"] = target["id"]
        if digest in placements:
            # This is the presence/placement transition checkpoint. The catalog's
            # observed_at records the latest full inventory, including unchanged
            # mail, so an idle mailbox does not rewrite thousands of rows.
            if identity["last_seen_at"] is None or identity["missing_at"] is not None or must_move:
                identity["last_seen_at"] = observed
            identity["missing_at"] = None
        elif identity["last_seen_at"] is not None:
            identity["missing_at"] = identity["missing_at"] or observed

    # A bootstrap scans encrypted rows in bounded pages ONCE. Subsequent passes
    # fetch only changed identities. Never load the whole mailbox's bodies.
    last_id = None
    remaining = sorted(candidate_ids)
    updated = 0
    base = None
    while bootstrap or remaining:
        query = select(MailMessage).where(MailMessage.mailbox_id == mailbox.id)
        if bootstrap:
            if last_id is not None:
                query = query.where(MailMessage.id > last_id)
            query = query.order_by(MailMessage.id).limit(250)
        else:
            query = query.where(MailMessage.id.in_(remaining[:250]))
            remaining = remaining[250:]
        rows = (await session.scalars(query)).all()
        if not rows:
            break
        last_id = rows[-1].id
        changed = []
        for message in rows:
            content = decrypt_json(message.content_enc)
            digest = source_digest(message.source_id, content.get("message_id"))
            if not digest:
                continue
            if bootstrap:
                identity = identity_values.get(digest)
                if identity is None:
                    current = by_name.get(content.get("folder"))
                    identity = identity_values[digest] = {
                        "mailbox_id": mailbox.id,
                        "digest": digest,
                        "canonical_message_id": message.id,
                        "message_ids": [],
                        "folder_id": current["id"] if current else None,
                        "last_seen_at": observed if digest in placements else None,
                        "missing_at": None,
                    }
                if identity["folder_id"] is None:
                    current = by_name.get(content.get("folder"))
                    identity["folder_id"] = current["id"] if current else None
                if str(message.id) not in identity["message_ids"]:
                    identity["message_ids"].append(str(message.id))
                target, reason = placements.get(digest), None
                if target is not None:
                    identity["folder_id"] = target["id"]
            else:
                target, reason = targets.get(digest, (None, None))
            if target is None:
                continue
            parts = folder_content(target)
            current_kind = pastas.do_conteudo(content).tipo_tuta
            if (
                content.get("folder") == parts["folder"]
                and current_kind == parts["tuta"]["folder_kind"]
                and not (digest in placements and "bridge_location_reason" in content)
            ):
                continue
            before = dict(content)
            old_tuta = content.get("tuta") if isinstance(content.get("tuta"), dict) else {}
            content["tuta"] = {**old_tuta, **parts["tuta"]}
            content["folder"] = parts["folder"]
            if reason and "bridge_previous_folder" not in content:
                content["bridge_previous_folder"] = before.get("folder")
                content["bridge_location_reason"] = reason
            elif digest in placements:
                content.pop("bridge_previous_folder", None)
                content.pop("bridge_location_reason", None)
            message.content_enc = encrypt_json(content)
            message.updated_at = now
            changed.append(message)
            meta = metas.get(message.id)
            if meta is not None:
                public = public_folders.get(target["name"])
                if public is None:
                    public, _ = await pastas.garantir(
                        session, mailbox.id, pastas.do_conteudo(content), agora=now
                    )
                    public_folders[target["name"]] = public
                meta.folder_id = public.id
        if changed:
            await session.flush()
            base = await indice.base_da_caixa(session, mailbox)
            index_rows = [indice.calcular(m, base) for m in changed]
            stmt = pg_insert(MailCaixaIndice).values(index_rows)
            await session.execute(
                stmt.on_conflict_do_update(
                    index_elements=["message_id"],
                    set_={
                        **{k: getattr(stmt.excluded, k) for k in indice._CAMPOS},
                        "indexado_em": func.now(),
                    },
                )
            )
            updated += len(changed)
        for row in rows:
            session.expunge(row)
        await asyncio.sleep(0)
        if bootstrap and len(rows) < 250:
            break

    for name, public in public_folders.items():
        # Include rows just created by the first moved message; an explicit
        # uncheck also takes precedence over same-name historical inheritance.
        if name in choices:
            public.na_caixa = choices[name]
        if name in by_name:
            public.sumiu_em = None
            public.vista_em = now
            public.tipo_tuta = folder_content(by_name[name])["tuta"]["folder_kind"]
        elif public.sumiu_em is None:
            public.sumiu_em = now
    values = [
        value
        for digest, value in identity_values.items()
        if previous_identity_states.get(digest) != identity_state(value)
    ]
    identities_changed = 0
    identity_fields = ("last_seen_at", "missing_at", "folder_id", "message_ids")
    for start in range(0, len(values), 500):
        stmt = pg_insert(MailBridgeIdentity).values(values[start : start + 500])
        result = await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["mailbox_id", "digest"],
                set_={k: getattr(stmt.excluded, k) for k in identity_fields},
                where=or_(
                    *(
                        getattr(MailBridgeIdentity, k).is_distinct_from(getattr(stmt.excluded, k))
                        for k in identity_fields
                    )
                ),
            )
        )
        identities_changed += result.rowcount
    missing_digests = sorted(placements.keys() - identity_values.keys())
    config[CATALOG_KEY] = {
        "version": 1,
        "observed_at": observed.isoformat(),
        "applied_at": (await session.scalar(select(func.clock_timestamp()))).isoformat(),
        "folders": folders,
        "inventory_ready": True,
        "source_count": len(placements),
        "pending_import_count": len(missing_digests),
    }
    mailbox.config_enc = encrypt_json(config)
    mailbox.last_sync_at = now
    await session.flush()
    return {
        "complete": True,
        "folders": len(folders),
        "messages": len(body.messages),
        # The authenticated bridge can fetch these source messages even if its
        # incremental UID cursor has already passed them.
        "missing_digests": missing_digests,
        "recovery_proofs": {
            digest: _recovery_proof(
                mailbox.id, observed.isoformat(), placements[digest]["id"], digest
            )
            for digest in missing_digests
        },
        "updated": updated,
        "identities_changed": identities_changed,
    }
