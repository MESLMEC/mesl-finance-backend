from datetime import date

from pydantic import BaseModel, Field


class MyTransactionOut(BaseModel):
    """One fee payment or refund the ledger links to the caller."""

    id: int = Field(description="The ledger entry")
    kind: str = Field(description='"deposit" for a fee paid, "expense" for a refund')
    occurred_on: date = Field(description="The day it happened")
    note: str = Field(description="What it was for; empty when nothing was written")
    source: str | None = Field(description="Weekly-fee payments only; null on a refund")
    amount: int = Field(description="Signed whole BDT: positive paid in, negative refunded out")


class MyLoanOut(BaseModel):
    """One asset the caller still holds."""

    asset_id: int = Field(description="The asset")
    asset_name: str = Field(description="Its name")
    quantity: int = Field(description="Units still held (never zero)")
