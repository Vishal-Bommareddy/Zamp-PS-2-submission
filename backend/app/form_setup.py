"""What the client asks vendors for. The form and the checks both read this."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Proof = Literal["gstin", "company", "udyam", "shop_licence"]

PROOF_LABELS = {
    "gstin": "GSTIN and GST certificate",
    "company": "Company or LLP registration number",
    "udyam": "Udyam registration number",
    "shop_licence": "Shop licence",
}


class BusinessProof(BaseModel):
    """Question 1: is this a real, active business?"""
    model_config = ConfigDict(extra="forbid")
    accept: list[Proof] = Field(min_length=1)
    must: list[Proof] = []
    at_least: int = Field(1, ge=1, le=2)

    @model_validator(mode="after")
    def consistent(self):
        if len(set(self.accept)) != len(self.accept) or len(set(self.must)) != len(self.must):
            raise ValueError("An item is listed twice")
        if not set(self.must) <= set(self.accept):
            raise ValueError("A required item must also be accepted")
        if self.at_least > len(self.accept):
            raise ValueError("Asks for more items than it accepts")
        return self


class CustomItem(BaseModel):
    """Question 7: the client's own requirement. It can never approve a vendor."""
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z0-9_]{2,30}$")
    label: str = Field(min_length=2, max_length=60)
    rule: str = Field(min_length=3, max_length=300)
    required: bool = True
    if_it_fails: Literal["vendor", "review"] = "vendor"


class FormSetup(BaseModel):
    """PAN and bank proof aren't options here: they are always required."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=60)
    business_proof: BusinessProof
    check_activity: bool = True
    custom: list[CustomItem] = Field(default=[], max_length=10)

    @model_validator(mode="after")
    def unique_items(self):
        names = [c.id for c in self.custom]
        if len(set(names)) != len(names):
            raise ValueError("Two custom items have the same id")
        return self


STANDARD = FormSetup(
    name="Standard",
    business_proof=BusinessProof(accept=["gstin", "company", "udyam", "shop_licence"], must=["gstin"]),
)
FLEXIBLE = FormSetup(
    name="Flexible",
    business_proof=BusinessProof(accept=["gstin", "company", "udyam", "shop_licence"]),
)
PRESETS = {"standard": STANDARD, "flexible": FLEXIBLE}
