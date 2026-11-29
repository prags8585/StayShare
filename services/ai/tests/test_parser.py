"""Guest Request Parser: regex fallback, LLM validation, merge, dates (PDF 7.1)."""

from datetime import date

import pytest

from app.agents.parser import _clean_llm, merge, regex_parse, resolve_dates

PDF_EXAMPLE = ("I need a two-night stay in San Jose for two people, under $250 per night, with parking and a "
               "kitchen, and a rating of at least 4.5")


def test_pdf_example_regex():
    r = regex_parse(PDF_EXAMPLE)
    assert r["city"] == "San Jose" and r["nights"] == 2 and r["guests"] == 2
    assert r["max_nightly_price"] == 250 and r["min_rating"] == 4.5
    assert r["required_amenities"] == ["kitchen", "parking"]


@pytest.mark.parametrize("text,key,want", [
    ("weekend in SF for 4 people", "city", "San Francisco"),
    ("weekend in SF for 4 people", "nights", 2),
    ("3 nights for 2 nights? no: party of 5", "guests", 5),
    ("cheap place for a student in Oakland", "purpose", "budget"),
    ("business trip to LA, need a desk and wifi", "required_amenities", ["wifi", "workspace"]),
    ("a cabin in Santa Cruz with a hot tub, 4.8 stars", "min_rating", 4.8),
    ("a cabin in Santa Cruz with a hot tub, 4.8 stars", "property_types", ["CABIN"]),
    ("romantic getaway in San Diego", "guests", 2),
    ("$180 per night max in San Jose, 2 guests", "max_nightly_price", 180),
])
def test_regex_cases(text, key, want):
    assert regex_parse(text)[key] == want


def test_two_nights_is_not_two_guests():
    assert regex_parse("for 2 nights in Oakland")["guests"] is None


def test_llm_output_is_validated_field_by_field():
    cleaned = _clean_llm({"city": "Paris", "nights": 2, "guests": 400, "max_nightly_price": 250,
                          "required_amenities": ["kitchen", "jetpack"], "min_rating": 9, "property_types": ["HOUSE"],
                          "purpose": "couple"})
    assert cleaned["city"] is None and cleaned["guests"] is None and cleaned["min_rating"] is None
    assert cleaned["required_amenities"] == ["kitchen"]


def test_merge_fills_llm_gaps_from_regex_and_records_method():
    rx = regex_parse(PDF_EXAMPLE)
    llm = _clean_llm({"city": "San Jose", "nights": None, "guests": 2, "max_nightly_price": 250,
                      "required_amenities": ["parking"], "min_rating": None, "property_types": [], "purpose": None})
    out, method, conf = merge(llm, rx)
    assert method == "llm" and out["nights"] == 2 and out["min_rating"] == 4.5
    assert out["required_amenities"] == ["kitchen", "parking"] and 0 < conf < 1
    # the LLM may not add constraints the guest never wrote
    llm2 = dict(llm, property_types=["APARTMENT", "HOUSE"], required_amenities=["kitchen", "pool"])
    out3, _, _ = merge(llm2, rx)
    assert out3["property_types"] == [] and out3["required_amenities"] == ["kitchen", "parking"]
    out2, method2, _ = merge(None, rx)
    assert method2 == "regex" and out2 == rx


def test_dates():
    r = resolve_dates({"nights": 3}, "2027-02-01", None)
    assert (r["check_in"], r["check_out"], r["nights"]) == ("2027-02-01", "2027-02-04", 3)
    r = resolve_dates({"nights": None}, None, None, today=date(2027, 1, 1))
    assert r["check_in"] == "2027-01-15" and r["nights"] == 2 and r["guests"] == 1
