from __future__ import annotations

from pydantic import BaseModel, Field


class ProxyItem(BaseModel):
    proxy_id: int
    proxy_code: str
    description: str
    canonical_description: str
    pack_size: str | None = None
    color: str | None = None
    segment: str | None = None
    length_category: str | None = None
    features: list[str] = Field(default_factory=list)
    normalized_description: str | None = None
    tokens: list[str] = Field(default_factory=list)
    identity_tokens: list[str] = Field(default_factory=list)
    variation_tokens: list[str] = Field(default_factory=list)
    noise_tokens: list[str] = Field(default_factory=list)
    family_signature: str | None = None
    retrieval_keys: list[str] = Field(default_factory=list)
    prog_id: int | None = None
    ndl_id: int | None = None
    prodcatg_id: int | None = None
