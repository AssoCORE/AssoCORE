"""Schemas shared by the finance routes (B0, #269)."""

from datetime import date

from pydantic import BaseModel


class FiscalYearOut(BaseModel):
    # Named after the year it starts in.
    year: int
    start: date
    # The last day, included.
    end: date
