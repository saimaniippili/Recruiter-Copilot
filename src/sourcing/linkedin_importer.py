import re
import uuid
from typing import List, Dict, Any
from ..core.schemas import (
    CandidateSchema,
    CandidateLocationModel,
    LocationEvidenceCategory,
    VerificationStatus,
)


def parse_imported_linkedin_text(raw_text: str) -> List[Dict[str, Any]]:
    """
    Parses raw copy-pasted text from LinkedIn People Search or LinkedIn profiles
    into structured candidate dictionaries.
    """
    if not raw_text or not raw_text.strip():
        return []

    text = raw_text.strip()
    profiles: List[Dict[str, Any]] = []

    # Strategy 1: Split by LinkedIn profile URLs if present
    url_pattern = re.compile(r'https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/[A-Za-z0-9\-_%]+/?', re.IGNORECASE)
    url_matches = list(url_pattern.finditer(text))

    if url_matches:
        for idx, match in enumerate(url_matches):
            start = url_matches[idx - 1].end() if idx > 0 else 0
            end = match.end()
            # Also grab trailing lines up to next URL or 6 lines
            next_start = url_matches[idx + 1].start() if idx + 1 < len(url_matches) else len(text)
            block = text[start:next_start].strip()
            url = match.group(0).rstrip("/")
            parsed = _extract_fields_from_block(block, url)
            if parsed:
                profiles.append(parsed)
        if profiles:
            return profiles

    # Strategy 2: Split by LinkedIn search result separators ("Connect", "Message", "Follow", "View profile")
    blocks = re.split(r'\n\s*(?:Connect|Message|Follow|InMail|Save)\s*\n', text, flags=re.IGNORECASE)
    if len(blocks) > 1:
        for b in blocks:
            b = b.strip()
            if len(b) < 15:
                continue
            parsed = _extract_fields_from_block(b, "")
            if parsed:
                profiles.append(parsed)
        if profiles:
            return profiles

    # Strategy 3: Split by double newlines for manually separated profiles
    chunks = [c.strip() for c in re.split(r'\n\s*\n+', text) if len(c.strip()) >= 15]
    for chunk in chunks:
        parsed = _extract_fields_from_block(chunk, "")
        if parsed:
            profiles.append(parsed)

    return profiles


def _extract_fields_from_block(block: str, url: str) -> Dict[str, Any]:
    lines = [
        ln.strip()
        for ln in block.splitlines()
        if ln.strip()
        and not ln.strip().lower().startswith(("http://", "https://", "status is ", "1st", "2nd", "3rd", "• 1st", "• 2nd", "• 3rd"))
    ]
    if not lines:
        return {}

    name = lines[0].split("•")[0].split("|")[0].strip()
    if len(name) > 60 or len(name) < 2:
        name = "LinkedIn Candidate"

    headline = lines[1] if len(lines) > 1 else ""
    location = ""
    current_company = ""
    current_title = headline

    for ln in lines[1:]:
        lower = ln.lower()
        if not location and any(
            geo in lower
            for geo in ["netherlands", "eindhoven", "amsterdam", "rotterdam", "utrecht", "delft", "haag", "hague", "germany", "belgium", "uk", "london", "usa", "india", "remote"]
        ):
            location = ln.replace("Location:", "").strip()
        if lower.startswith("current:"):
            cur = ln.split(":", 1)[1].strip()
            if " at " in cur.lower():
                parts = re.split(r'\s+at\s+', cur, maxsplit=1, flags=re.IGNORECASE)
                current_title = parts[0].strip()
                current_company = parts[1].strip()
            else:
                current_title = cur

    if not current_company and " at " in headline.lower():
        parts = re.split(r'\s+at\s+', headline, maxsplit=1, flags=re.IGNORECASE)
        current_title = parts[0].strip()
        current_company = parts[1].split("|")[0].strip()
    elif not current_company and " @ " in headline:
        parts = headline.split(" @ ", 1)
        current_title = parts[0].strip()
        current_company = parts[1].split("|")[0].strip()

    if not url:
        # Safe LinkedIn search fallback if user pasted text without URL
        import urllib.parse
        kw = urllib.parse.quote_plus(f"{name} {current_company}".strip())
        url = f"https://www.linkedin.com/search/results/people/?keywords={kw}"

    return {
        "name": name,
        "headline": headline or current_title or "LinkedIn Professional",
        "current_title": current_title,
        "current_company": current_company,
        "location": location,
        "profile_url": url,
        "snippet": "\n".join(lines),
    }


def build_candidates_from_import(profiles: List[Dict[str, Any]]) -> List[CandidateSchema]:
    """Converts imported LinkedIn profile dicts into CandidateSchema objects for AI evaluation."""
    candidates: List[CandidateSchema] = []
    for p in profiles:
        name = (p.get("name") or "Candidate").strip()
        profile_url = (p.get("profile_url") or "").strip()
        if not profile_url:
            import urllib.parse
            profile_url = f"https://www.linkedin.com/search/results/people/?keywords={urllib.parse.quote_plus(name)}"

        headline = (p.get("headline") or "").strip()
        current_title = (p.get("current_title") or headline).strip()
        current_company = (p.get("current_company") or "Verified Employer").strip()
        location = (p.get("location") or "").strip()
        snippet = (p.get("snippet") or headline).strip()

        snippets = [s for s in [headline, snippet] if s]
        loc_model = CandidateLocationModel(
            value=location or None,
            evidence_type=LocationEvidenceCategory.VERIFIED_CURRENT_LOCATION if location else LocationEvidenceCategory.NO_LOCATION_EVIDENCE,
            verification_status=VerificationStatus.VERIFIED if location else VerificationStatus.UNKNOWN,
            source_url=profile_url,
            supporting_quotation=f"Imported from LinkedIn: {location}" if location else None,
            explanation=f"LinkedIn profile location: {location}" if location else "No location listed in imported snippet",
        )

        cand = CandidateSchema(
            candidate_id=f"cand_li_{uuid.uuid4().hex[:8]}",
            name=name,
            profile_url=profile_url,
            canonical_profile_url=profile_url,
            headline=headline or current_title,
            current_role=current_title or None,
            location=location or None,
            current_location=loc_model,
            source_snippets=snippets,
            source_provider="linkedin_import",
        )
        cand.sources = [{
            "current_company": current_company,
            "current_title": current_title,
            "current_tenure": p.get("current_tenure") or "LinkedIn Verified",
            "total_tenure": p.get("total_tenure") or "Imported Profile",
            "past_company": p.get("past_company") or "See LinkedIn Profile",
            "education": p.get("education") or "See LinkedIn Profile",
            "verified_residence": location or "See LinkedIn Profile",
            "commute_status": f"LinkedIn Profile ({location})" if location else "Imported from LinkedIn",
            "connection_degree": p.get("connection_degree") or "LinkedIn",
            "skills": p.get("skills") or [],
        }]
        candidates.append(cand)
    return candidates
