"""WhatsApp Business simulator: end-to-end to a quote PDF + KYC link."""

from __future__ import annotations

import json

WA = "/api/v1/whatsapp"


def _send(client, wa_id, **kw):
    r = client.post(f"{WA}/inbound", json={"wa_id": wa_id, **kw})
    assert r.status_code == 200, r.text
    msgs = r.json()["messages"]
    for m in msgs:
        _assert_cloud_api_shape(m)
    return msgs


def _assert_cloud_api_shape(m):
    assert m["type"] in ("text", "interactive", "document")
    if m["type"] == "text":
        assert m["text"]["body"]
    elif m["type"] == "document":
        assert m["document"]["link"] and m["document"]["filename"].endswith(".pdf")
    else:
        it = m["interactive"]
        assert it["body"]["text"]
        if it["type"] == "button":
            btns = it["action"]["buttons"]
            assert 1 <= len(btns) <= 3
            for b in btns:
                assert b["type"] == "reply" and len(b["reply"]["title"]) <= 20 and b["reply"]["id"]
        else:
            assert it["type"] == "list" and len(it["action"]["button"]) <= 20
            rows = [r for s in it["action"]["sections"] for r in s["rows"]]
            assert 1 <= len(rows) <= 10
            assert all(len(r["title"]) <= 24 and r["id"] for r in rows)


def _ids(msgs):
    out = []
    for m in msgs:
        if m["type"] == "interactive":
            it = m["interactive"]
            if it["type"] == "button":
                out += [b["reply"]["id"] for b in it["action"]["buttons"]]
            else:
                out += [r["id"] for s in it["action"]["sections"] for r in s["rows"]]
    return out


def test_whatsapp_end_to_end_quote_pdf_and_kyc(client):
    wa = "919812345678"
    msgs = _send(client, wa, text="Hi")
    assert "lang:hi" in _ids(msgs) and len(_ids(msgs)) == 10
    msgs = _send(client, wa, reply_id="lang:en")
    assert any(i.startswith("bt:") for i in _ids(msgs))
    msgs = _send(client, wa, reply_id="bt:Kirana store")
    msgs = _send(client, wa, text="3 people, 1 shop, Indore")
    msgs = _send(client, wa, reply_id="need:upi_pos")
    msgs = _send(client, wa, reply_id="gst:no")
    assert {"wa:quote", "wa:change", "wa:expert"} <= set(_ids(msgs))
    assert any(m["type"] == "text" and "₹" in m["text"]["body"] for m in msgs)

    msgs = _send(client, wa, reply_id="wa:quote")
    doc = next(m for m in msgs if m["type"] == "document")
    link = doc["document"]["link"]
    qid = link.split("/quotes/")[1].split("/")[0]
    assert link.endswith(f"/api/v1/quotes/{qid}/pdf")
    pdf = client.get(f"/api/v1/quotes/{qid}/pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"].startswith("application/pdf")
    assert "wa:kyc" in _ids(msgs)
    assert any(f"/quote/?id={qid}" in json.dumps(m) for m in msgs)

    msgs = _send(client, wa, reply_id="wa:kyc")
    body = json.dumps(msgs, ensure_ascii=False)
    assert f"/kyc/?journey=" in body and f"quote={qid}" in body and "camera" in body.lower()

    msgs = _send(client, wa, text="track my order")
    assert msgs[0]["type"] == "text"

    conv = client.get(f"{WA}/conversations/{wa}").json()
    assert conv["quote_id"] == qid and conv["stage"] == "kyc"
    assert "9812345678" not in json.dumps(conv) and conv["wa_id_masked"] != wa
    j = client.get(f"/api/v1/journeys/{conv['journey_id']}").json()
    assert "quote" in json.dumps(j)


def test_whatsapp_free_text_in_regional_language(client):
    wa = "919800000001"
    _send(client, wa, text="hello")
    msgs = _send(client, wa, text="मेरी लखनऊ में किराने की दुकान है, दो लोग काम करते हैं। UPI बिलिंग चाहिए। "
                                  "GST नंबर नहीं है, बजट 2000 रुपये है।")
    assert "wa:quote" in _ids(msgs)
    conv = client.get(f"{WA}/conversations/{wa}").json()
    assert conv["language"] == "hi"
    msgs = _send(client, wa, reply_id="wa:change")
    assert "act:cheaper" in _ids(msgs)
    msgs = _send(client, wa, text="add 2 cameras")
    assert "wa:quote" in _ids(msgs)
    msgs = _send(client, wa, text="get quote")
    assert any(m["type"] == "document" for m in msgs)


def test_whatsapp_unknown_conversation_404(client):
    assert client.get(f"{WA}/conversations/910000000000").status_code == 404
