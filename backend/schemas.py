from typing import Any, Literal
from pydantic import BaseModel, HttpUrl, Field

class InvestigationRequest(BaseModel):
    app_name: str = Field(min_length=2, max_length=120)
    website: HttpUrl
    use_case: str = Field(default="", max_length=1000)

class TaskUpdate(BaseModel):
    status: Literal["pending", "complete"]

class Source(BaseModel):
    title: str
    url: str
    source_type: Literal["official", "secondary"] = "official"
    verification_status: Literal["verified", "partial", "unknown"] = "verified"

