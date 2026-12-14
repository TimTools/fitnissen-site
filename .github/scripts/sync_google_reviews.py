#!/usr/bin/env python3
"""Sync Google reviews from Google Places API (New) to _data/google_reviews.json."""

# shortcut: Google Places API (New) returns at most 5 reviews; upgrade to Google Business Profile API if >5 reviews must be listed.

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_FILE = ROOT_DIR / "_data" / "google_reviews.json"

NL_MONTHS = {
    1: "januari",
    2: "februari",
    3: "maart",
    4: "april",
    5: "mei",
    6: "juni",
    7: "juli",
    8: "augustus",
    9: "september",
    10: "oktober",
    11: "november",
    12: "december",
}


def safe_https(url: str) -> str:
    """Return stripped URL only if it uses https://, otherwise empty string."""
    if not isinstance(url, str):
        return ""
    cleaned = url.strip()
    return cleaned if cleaned.startswith("https://") else ""


def format_nl_date(iso_str: str, fallback: str = "") -> str:
    """Format an ISO-8601 timestamp into Dutch 'maand jaar' (e.g. 'mei 2026')."""
    if not isinstance(iso_str, str) or not iso_str.strip():
        return fallback
    normalized = iso_str.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
        return f"{NL_MONTHS[dt.month]} {dt.year}"
    except (ValueError, KeyError):
        return fallback


def transform_place_response(payload: dict, place_id: str, today_iso: str) -> dict:
    """Convert a Google Places API (New) response into _data/google_reviews.json structure."""
    raw_reviews = payload.get("reviews") or []
    sorted_reviews = sorted(
        raw_reviews,
        key=lambda item: str(item.get("publishTime") or ""),
        reverse=True,
    )

    reviews = []
    for item in sorted_reviews:
        text_obj = item.get("text") or item.get("originalText") or {}
        text = str(text_obj.get("text") or "").strip()
        if not text:
            continue

        author_info = item.get("authorAttribution") or {}
        author = str(author_info.get("displayName") or "Google gebruiker").strip()
        try:
            star_rating = int(round(float(item.get("rating", 5))))
        except (TypeError, ValueError):
            star_rating = 5
        star_rating = max(1, min(5, star_rating))

        fallback_date = str(item.get("relativePublishTimeDescription") or "").strip()
        date_str = format_nl_date(str(item.get("publishTime") or ""), fallback=fallback_date)

        reviews.append(
            {
                "author": author,
                "rating": star_rating,
                "date": date_str,
                "text": text,
                "profile_photo_url": safe_https(author_info.get("photoUri", "")),
                "author_url": safe_https(author_info.get("uri", "")),
            }
        )

    try:
        overall_rating = round(float(payload.get("rating", 5.0)), 1)
    except (TypeError, ValueError):
        overall_rating = 5.0

    try:
        total_reviews = int(payload.get("userRatingCount", len(reviews)))
    except (TypeError, ValueError):
        total_reviews = len(reviews)

    clean_place_id = urllib.parse.quote(place_id.strip(), safe="") if place_id else ""
    write_review_url = (
        f"https://search.google.com/local/writereview?placeid={clean_place_id}"
        if clean_place_id
        else ""
    )

    return {
        "source": "google",
        "rating": overall_rating,
        "total_reviews": total_reviews,
        "google_maps_url": safe_https(payload.get("googleMapsUri", "")),
        "write_review_url": write_review_url,
        "updated_at": today_iso,
        "reviews": reviews,
    }


def run_self_test() -> None:
    """Verify URL sanitization, Dutch date formatting, and Places payload mapping."""
    assert safe_https("https://maps.google.com/?cid=123") == "https://maps.google.com/?cid=123"
    assert safe_https("http://insecure.example.com") == ""
    assert safe_https("javascript:alert(1)") == ""
    assert format_nl_date("2026-05-14T10:22:00Z") == "mei 2026"
    assert format_nl_date("invalid", fallback="onlangs") == "onlangs"

    sample_payload = {
        "rating": 4.95,
        "userRatingCount": 12,
        "googleMapsUri": "https://maps.google.com/?cid=999",
        "reviews": [
            {
                "rating": 5,
                "publishTime": "2026-04-01T08:00:00Z",
                "text": {"text": "Oudere review"},
                "authorAttribution": {
                    "displayName": "Joris Klomp",
                    "uri": "https://www.google.com/maps/contrib/1",
                    "photoUri": "http://bad-scheme.example.com/p.jpg",
                },
            },
            {
                "rating": 6,
                "publishTime": "2026-05-10T12:00:00Z",
                "originalText": {"text": "Nieuwere review"},
                "authorAttribution": {
                    "displayName": "Ton Gerrits",
                    "uri": "https://www.google.com/maps/contrib/2",
                    "photoUri": "https://lh3.googleusercontent.com/a/avatar",
                },
            },
            {
                "rating": 5,
                "publishTime": "2026-05-12T12:00:00Z",
                "text": {"text": "   "},
                "authorAttribution": {"displayName": "Zonder tekst"},
            },
        ],
    }

    result = transform_place_response(sample_payload, "ChIJTest123", "2026-05-15")
    assert result["rating"] == 5.0
    assert result["total_reviews"] == 12
    assert result["google_maps_url"] == "https://maps.google.com/?cid=999"
    assert result["write_review_url"] == "https://search.google.com/local/writereview?placeid=ChIJTest123"
    assert len(result["reviews"]) == 2
    assert result["reviews"][0]["author"] == "Ton Gerrits"
    assert result["reviews"][0]["rating"] == 5
    assert result["reviews"][0]["date"] == "mei 2026"
    assert result["reviews"][0]["profile_photo_url"] == "https://lh3.googleusercontent.com/a/avatar"
    assert result["reviews"][1]["author"] == "Joris Klomp"
    assert result["reviews"][1]["profile_photo_url"] == ""
    print("Self-test passed")


def fetch_place_details(place_id: str, api_key: str) -> dict:
    """Fetch place rating and reviews from Google Places API (New)."""
    encoded_id = urllib.parse.quote(place_id.strip(), safe="")
    url = f"https://places.googleapis.com/v1/places/{encoded_id}?languageCode=nl"
    request = urllib.request.Request(
        url,
        headers={
            "X-Goog-Api-Key": api_key.strip(),
            "X-Goog-FieldMask": "rating,userRatingCount,googleMapsUri,reviews",
        },
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> int:
    if "--self-test" in sys.argv:
        run_self_test()
        return 0

    place_id = os.environ.get("GOOGLE_PLACE_ID", "").strip()
    api_key = os.environ.get("GOOGLE_PLACES_API_KEY", "").strip()
    if not place_id or not api_key:
        print("GOOGLE_PLACE_ID or GOOGLE_PLACES_API_KEY not set; keeping existing _data/google_reviews.json.")
        return 0

    try:
        payload = fetch_place_details(place_id, api_key)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"Failed to fetch Google Places reviews: {exc}", file=sys.stderr)
        return 1

    today_iso = datetime.now(timezone.utc).date().isoformat()
    output = transform_place_response(payload, place_id, today_iso)

    if not output["reviews"] and DATA_FILE.exists():
        try:
            existing = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            if existing.get("reviews"):
                output["reviews"] = existing["reviews"]
        except (OSError, json.JSONDecodeError):
            pass

    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Synced {len(output['reviews'])} review(s) (rating={output['rating']}, total={output['total_reviews']}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
