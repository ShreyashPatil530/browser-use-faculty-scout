"""
Email validation and deduplication for faculty records.
"""
import re
from typing import Optional

from models import FacultyData

# RFC-5321 simplified pattern — covers real-world academic emails
_EMAIL_RE = re.compile(
    r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
)

# Local-parts that belong to shared/generic mailboxes, not people
_GENERIC_LOCAL_PARTS: frozenset[str] = frozenset(
    {
        "info", "admin", "contact", "support", "help", "noreply", "no-reply",
        "webmaster", "postmaster", "hostmaster", "abuse", "hello", "office",
        "mail", "email", "cs", "department", "dept", "faculty", "staff",
        "registrar", "admissions", "it", "helpdesk", "security",
    }
)


def is_valid_email(email: str) -> bool:
    """Return True only for structurally valid, non-generic email addresses."""
    if not email:
        return False
    email = email.strip().lower()
    if not _EMAIL_RE.match(email):
        return False
    local_part = email.split("@")[0]
    return local_part not in _GENERIC_LOCAL_PARTS


def normalize_email(email: str) -> str:
    """Lowercase and strip whitespace; return empty string for falsy input."""
    return email.strip().lower() if email else ""


def validate_faculty(data: FacultyData) -> Optional[FacultyData]:
    """
    Validate and clean a FacultyData record.
    Returns None when the record is unsalvageable (e.g. no name).
    """
    name = data.name.strip()
    if len(name) < 2:
        return None

    email = normalize_email(data.email)
    if email and not is_valid_email(email):
        email = ""  # discard bad email rather than reject the whole record

    research_areas = [r.strip() for r in data.research_areas if r and r.strip()]

    return FacultyData(
        name=name,
        email=email,
        title=data.title.strip() or "Professor",
        department=data.department.strip() or "Computer Science",
        research_areas=research_areas,
        university=data.university.strip(),
        profile_url=data.profile_url.strip(),
    )


def is_duplicate(candidate: FacultyData, existing: list[FacultyData]) -> bool:
    """
    True if an equivalent record already exists.
    Checks name+university (case-insensitive) and profile_url.
    """
    cand_name = candidate.name.lower()
    cand_uni = candidate.university.lower()
    cand_url = candidate.profile_url

    for item in existing:
        if item.name.lower() == cand_name and item.university.lower() == cand_uni:
            return True
        if cand_url and item.profile_url and item.profile_url == cand_url:
            return True
    return False


def deduplicate(records: list[FacultyData]) -> list[FacultyData]:
    """Return a new list with all duplicate records removed (first occurrence wins)."""
    unique: list[FacultyData] = []
    for record in records:
        if not is_duplicate(record, unique):
            unique.append(record)
    return unique
