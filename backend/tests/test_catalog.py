from app.core.detect import entity_type_catalog, ENTITY_META


def test_catalog_covers_all_entity_meta_plus_other():
    cat = entity_type_catalog()
    types = [c["type"] for c in cat]
    for t in ENTITY_META:
        assert t in types
    assert types[-1] == "OTHER"
    person = next(c for c in cat if c["type"] == "PERSON")
    assert person["label"] == "Name"
    assert person["tag"] == "(name)"
    assert set(cat[0].keys()) == {"type", "label", "color", "tag"}
