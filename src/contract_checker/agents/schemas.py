"""The structured result an auditor must submit."""
from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["correct", "incorrect", "needs_review"]


class LineFinding(BaseModel):
    line_no: int
    status: Status
    billed_amount: str
    expected_amount: str | None = Field(description="null if it cannot be determined")
    reason: str
    citations: list[str] = Field(description="Sources as 'DOC_ID p.N', e.g. 'O p.47'")


class AuditReport(BaseModel):
    verdict: Status
    lines: list[LineFinding]
    summary: str = Field(description="Includes any subtotal, tax or total problem")
