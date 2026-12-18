from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ListingRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    platform: str
    sku: str | None = None
    product_name: str
    description: str | None = None
    requested_price: int | None = None
    category: str | None = None
    notes: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime


class ListingRequestCreate(BaseModel):
    platform: str
    sku: str | None = None
    product_name: str = Field(min_length=1)
    description: str | None = None
    requested_price: int | None = None
    category: str | None = None
    notes: str | None = None


class ListingRequestPatch(BaseModel):
    sku: str | None = None
    product_name: str | None = None
    description: str | None = None
    requested_price: int | None = None
    category: str | None = None
    notes: str | None = None
    status: str | None = None
