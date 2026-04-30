"""
Pydantic data models for the Faculty Research Scout.
"""
from pydantic import BaseModel, field_validator


class FacultyData(BaseModel):
    """Structured representation of a university faculty member."""

    name: str
    email: str = ""
    title: str = "Professor"
    department: str = "Computer Science"
    research_areas: list[str] = []
    university: str
    profile_url: str = ""

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name cannot be empty")
        return v

    @field_validator("research_areas", mode="before")
    @classmethod
    def parse_research_areas(cls, v) -> list[str]:
        if isinstance(v, str):
            return [item.strip() for item in v.split(",") if item.strip()]
        return [str(r).strip() for r in v if str(r).strip()] if v else []

    @field_validator("email", "title", "department", "profile_url", mode="before")
    @classmethod
    def strip_strings(cls, v) -> str:
        return str(v).strip() if v else ""


class ScoutProgress(BaseModel):
    """Tracks which universities have been scraped and all collected data."""

    completed_universities: list[str] = []
    data: list[dict] = []
