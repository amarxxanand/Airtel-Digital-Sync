"""Catalogue product descriptions follow ?lang= (English fallback, default unchanged)."""


def test_products_description_localized(client):
    en = {p["product_id"]: p for p in client.get("/api/v1/catalogue/products").json()}
    hi = {p["product_id"]: p for p in client.get("/api/v1/catalogue/products?lang=hi").json()}
    assert en.keys() == hi.keys()
    changed = [pid for pid in en if en[pid]["description"] != hi[pid]["description"]]
    assert changed, "expected Hindi descriptions"
    assert all(hi[pid]["price_inr"] == en[pid]["price_inr"] for pid in en if "price_inr" in en[pid])
    same = {p["product_id"]: p for p in client.get("/api/v1/catalogue/products?lang=en").json()}
    assert all(same[pid]["description"] == en[pid]["description"] for pid in en)
