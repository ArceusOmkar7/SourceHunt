from typing import Literal

from pydantic import BaseModel, Field


class ParsedOrder(BaseModel):
    """What the buyer asked for, as extracted from free text."""

    product: str = Field(description="The product the buyer wants, in plain words.")
    product_terms: list[str] = Field(
        default_factory=list,
        description="3 to 6 other names this product is sold under in India, "
        "e.g. for 'steel rods': TMT bars, steel round bars, mild steel rods, rebar.",
    )
    material: str | None = Field(default=None, description="Material or grade if stated.")
    process: str | None = Field(default=None, description="Manufacturing process if stated.")
    city: str | None = Field(default=None, description="Indian city if the buyer named one.")
    state: str | None = Field(default=None, description="Indian state if known.")
    quantity_per_month: str | None = None
    required_certifications: list[str] = Field(
        default_factory=list, description="Only certificates the buyer explicitly asked for."
    )
    notes: str | None = None


class ProductNames(BaseModel):
    names: list[str] = Field(default_factory=list)


class OrderRequest(ParsedOrder):
    # strict: only suppliers in/near the city; rank: whole India, city first; any: ignore city
    location_mode: Literal["strict", "rank", "any"] = "strict"

    def search_terms(self) -> list[str]:
        seen, out = set(), []
        for t in [self.product, *self.product_terms]:
            t = t.strip()
            if t and t.lower() not in seen:
                seen.add(t.lower())
                out.append(t)
        return out


class CertClaim(BaseModel):
    standard: str = Field(description="e.g. ISO 9001:2015, IATF 16949, ISI mark, BIS licence, NABL")
    number: str | None = Field(default=None, description="Certificate or licence number exactly as written.")
    issuer: str | None = Field(default=None, description="Certification body named on the page.")
    scope: str | None = None
    expiry: str | None = None


class CertList(BaseModel):
    certifications: list[CertClaim] = Field(default_factory=list)


class SupplierFacts(BaseModel):
    is_manufacturer: bool = Field(
        description="True only if this is a manufacturer's or trader's own company website, "
        "not a directory, marketplace, news article or government page."
    )
    company_name: str | None = None
    city: str | None = Field(default=None, description="City of the factory or head office as written.")
    state: str | None = None
    phone: str | None = None
    email: str | None = None
    products: list[str] = Field(default_factory=list)
    processes: list[str] = Field(default_factory=list)
    materials: list[str] = Field(default_factory=list, description="Materials and steel grades, e.g. Fe 500D, EN8.")
    equipment: list[str] = Field(default_factory=list, description="Machines, mills and in-house test labs.")
    capacity_claim: str | None = Field(default=None, description="Stated production capacity, as written.")


class SupplierExtraction(SupplierFacts):
    certifications: list[CertClaim] = Field(default_factory=list)


class LeadItem(BaseModel):
    name: str
    city: str | None = None
    state: str | None = None
    phone: str | None = None
    email: str | None = None
    website: str | None = None


class LeadList(BaseModel):
    companies: list[LeadItem] = Field(default_factory=list)


class RunRequest(BaseModel):
    order_text: str = Field(min_length=3, description="e.g. 'steel rods in Vadodara'")
    order: OrderRequest | None = Field(
        default=None, description="Optional structured order; skips the LLM parsing step."
    )
