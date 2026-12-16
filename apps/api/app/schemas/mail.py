"""Mac worker contract: HTML is inert encrypted content; no account passwords."""

import base64
import binascii
from typing import Annotated, ClassVar, Literal
from uuid import UUID

from email_validator import validate_email
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

Header = Annotated[str, Field(max_length=998, pattern=r"^[^\r\n\x00]*$")]
ErrorCode = Annotated[str, Field(max_length=64, pattern=r"^[a-z0-9_:-]+$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# A shared Tuta account can carry many aliases (the company one has 54 plus
# the main address); the list is both "who received" and "who may reply".
MAX_ALIASES = 200


class MailboxCreate(StrictModel):
    label: str = Field(min_length=1, max_length=120)
    address: EmailStr
    aliases: list[EmailStr] = Field(default_factory=list, max_length=MAX_ALIASES)
    owner_user_id: UUID | None = None


class MailboxPatch(StrictModel):
    label: str | None = Field(default=None, min_length=1, max_length=120)
    send_enabled: bool | None = None
    # Replaces the whole list; the main address always stays in it.
    aliases: list[EmailStr] | None = Field(default=None, max_length=MAX_ALIASES)


class AttachmentIn(StrictModel):
    max_bytes: ClassVar[int] = 10 * 1024 * 1024
    filename: str = Field(min_length=1, max_length=255, pattern=r"^[^\r\n\x00]*$")
    content_type: str = Field(
        default="application/octet-stream",
        max_length=127,
        pattern=r"^[a-zA-Z0-9!#$&^_.+-]+/[a-zA-Z0-9!#$&^_.+-]+$",
    )
    data_base64: str = Field(max_length=14 * 1024 * 1024)
    content_id: str | None = Field(default=None, max_length=255)
    disposition: Literal["inline", "attachment"] = "attachment"

    @field_validator("content_id", mode="before")
    @classmethod
    def normalized_content_id(cls, value):
        if value is None:
            return None
        if not isinstance(value, str) or any(ord(c) < 32 or ord(c) > 126 for c in value):
            raise ValueError("invalid_content_id")
        value = value.strip(" ")
        if value.startswith("<") and value.endswith(">"):
            value = value[1:-1]
        if not value or any(ord(c) < 33 or c in "<>" for c in value):
            raise ValueError("invalid_content_id")
        return value

    @field_validator("data_base64")
    @classmethod
    def valid_data(cls, value: str) -> str:
        try:
            data = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error) as error:
            raise ValueError("invalid_base64") from error
        if len(data) > cls.max_bytes:
            raise ValueError("attachment_too_large")
        return value


class MessageIn(StrictModel):
    source_id: str = Field(min_length=1, max_length=191, pattern=r"^[^\x00-\x1f]*$")
    folder: str = Field(min_length=1, max_length=128)
    direction: Literal["inbound", "sent"] = "inbound"
    received_at: AwareDatetime
    subject: Header = ""
    from_address: EmailStr
    from_name: str = Field(default="", max_length=256)
    to: list[EmailStr] = Field(default_factory=list, max_length=100)
    cc: list[EmailStr] = Field(default_factory=list, max_length=100)
    reply_to: EmailStr | None = None
    message_id: Header = ""
    in_reply_to: Header | None = None
    references: list[Header] = Field(default_factory=list, max_length=50)
    text: str = Field(default="", max_length=2 * 1024 * 1024)
    html: str | None = Field(default=None, max_length=2 * 1024 * 1024)
    attachments: list[AttachmentIn] = Field(default_factory=list, max_length=10)

    @field_validator("html")
    @classmethod
    def limited_html(cls, value: str | None) -> str | None:
        if value is not None and len(value.encode("utf-8")) > 2 * 1024 * 1024:
            raise ValueError("html_too_large")
        return value

    @model_validator(mode="after")
    def unique_inline_ids(self):
        ids = [a.content_id for a in self.attachments if a.content_id is not None]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate_content_id")
        return self


class Ingest(StrictModel):
    messages: list[MessageIn] = Field(max_length=20)
    enrich_existing_only: bool = Field(default=False, strict=True)
    inventory_recovery: bool = Field(default=False, strict=True)
    recovery_proofs: dict[str, str] = Field(default_factory=dict, max_length=20)


# The bridge sends one message at a time. Allow for MIME/base64 overhead
# without changing the limits for legacy batches, v2 or outbound messages.
MAX_BRIDGE_ATTACHMENTS = 64
MAX_BRIDGE_FILE_BYTES = 25 * 1024 * 1024
MAX_BRIDGE_REQUEST_BYTES = 40 * 1024 * 1024


class BridgeAttachmentIn(AttachmentIn):
    max_bytes: ClassVar[int] = MAX_BRIDGE_FILE_BYTES
    data_base64: str = Field(max_length=4 * ((MAX_BRIDGE_FILE_BYTES + 2) // 3))

    @field_validator("data_base64")
    @classmethod
    def canonical_padding(cls, value: str) -> str:
        if len(value) % 4 or value.endswith("==="):
            raise ValueError("invalid_base64_padding")
        return value


class BridgeMessageIn(MessageIn):
    attachments: list[BridgeAttachmentIn] = Field(
        default_factory=list, max_length=MAX_BRIDGE_ATTACHMENTS
    )
    from_address: EmailStr | Literal[""]
    archived_headers: dict[Literal["from", "to", "cc", "reply-to"], Header] = Field(
        default_factory=dict
    )

    @model_validator(mode="after")
    def bridge_limits(self):
        total = sum(
            len(a.data_base64) // 4 * 3 - a.data_base64.count("=") for a in self.attachments
        )
        if total > MAX_BRIDGE_FILE_BYTES:
            raise ValueError("attachments_too_large")
        if not self.from_address and "from" not in self.archived_headers:
            raise ValueError("missing_sender")
        if self.archived_headers and self.reply_to:
            raise ValueError("archived_message_not_replyable")
        return self


class BridgeIngest(Ingest):
    messages: list[BridgeMessageIn] = Field(min_length=1, max_length=1)


class Heartbeat(StrictModel):
    state: Literal["online", "login_required", "error"]
    can_send: bool = False
    error_code: ErrorCode | None = None


class ReplyIn(StrictModel):
    request_id: UUID
    text: str = Field(min_length=1, max_length=100_000)
    from_address: EmailStr | None = None

    @field_validator("text")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("empty_or_invalid_text")
        return value


class ComposeAttachmentIn(AttachmentIn):
    @field_validator("filename")
    @classmethod
    def safe_filename(cls, value):
        if not value.strip() or not value.isprintable() or any(c in "/\\" for c in value):
            raise ValueError("invalid_filename")
        return value

    @field_validator("content_type")
    @classmethod
    def leaf_mime_type(cls, value):
        if value.lower().startswith("multipart/"):
            raise ValueError("invalid_attachment_type")
        return value


class ComposeDraftIn(StrictModel):
    action: Literal["new", "reply", "reply_all", "forward"] = "new"
    source_message_id: UUID | None = None
    from_address: EmailStr | None = None
    to: list[EmailStr] = Field(default_factory=list, max_length=100)
    cc: list[EmailStr] = Field(default_factory=list, max_length=100)
    bcc: list[EmailStr] = Field(default_factory=list, max_length=100)
    subject: Header = ""
    text: str = Field(default="", max_length=100_000)
    attachments: list[ComposeAttachmentIn] = Field(default_factory=list, max_length=10)
    source_attachment_ids: list[UUID] = Field(default_factory=list, max_length=10)

    @staticmethod
    def smtp_address(value):
        local, _, _ = str(value).rpartition("@")
        if not local.isascii() or len(local) > 64:
            raise ValueError("smtp_address_not_supported")
        return validate_email(str(value), check_deliverability=False).ascii_email

    @field_validator("from_address")
    @classmethod
    def smtp_sender(cls, value):
        return cls.smtp_address(value) if value is not None else None

    @field_validator("to", "cc", "bcc")
    @classmethod
    def smtp_recipients(cls, value):
        return [cls.smtp_address(address) for address in value]

    @field_validator("subject")
    @classmethod
    def safe_subject(cls, value):
        if any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("invalid_subject")
        return value

    @model_validator(mode="after")
    def compose_limits(self):
        if "\x00" in self.text:
            raise ValueError("invalid_text")
        if len(self.to) + len(self.cc) + len(self.bcc) > 100:
            raise ValueError("too_many_recipients")
        if len(self.attachments) + len(self.source_attachment_ids) > 10:
            raise ValueError("too_many_attachments")
        if len(set(self.source_attachment_ids)) != len(self.source_attachment_ids):
            raise ValueError("duplicate_attachment")
        if sum(len(base64.b64decode(a.data_base64)) for a in self.attachments) > 15 * 1024 * 1024:
            raise ValueError("attachments_too_large")
        if self.source_attachment_ids and (
            self.action != "forward" or self.source_message_id is None
        ):
            raise ValueError("source_attachments_require_forward")
        return self


class ComposeSendIn(ComposeDraftIn):
    request_id: UUID

    @model_validator(mode="after")
    def ready_to_send(self):
        if self.from_address is None or not (self.to or self.cc or self.bcc):
            raise ValueError("sender_and_recipient_required")
        if self.action == "new" and self.source_message_id is not None:
            raise ValueError("new_message_has_no_source")
        if self.action != "new" and self.source_message_id is None:
            raise ValueError("source_message_required")
        if not self.text.strip() and not (self.attachments or self.source_attachment_ids):
            raise ValueError("empty_message")
        return self


class OutboxResolve(StrictModel):
    """A person checked Tuta: did the ambiguous reply go out (`saiu`)?"""

    saiu: bool


class Receipt(StrictModel):
    lease_token: str = Field(min_length=20, max_length=128)
    status: Literal["sent", "failed", "uncertain"]
    message_id: Header | None = None
    error_code: ErrorCode | None = None
