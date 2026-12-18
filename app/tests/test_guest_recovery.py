# rust-exception: existing FastAPI·SQLite 앱에서 동일 트랜잭션과 테스트 환경을 유지한다.
"""The shipped phone experience starts with a receipt. Keep the previous research UI on the laptop."""
import pytest
from app.tests.test_api_e2e import service,good,ASK

PHONE={"host":"192.168.42.30:8000"}


def test_old_guest_demo_is_local_only(service):
    c,_,_=service
    assert c.get("/",headers=PHONE).status_code==200
    assert "영수증을 찍어 주세요" in c.get("/?lang=ko",headers=PHONE).text
    assert c.get("/r/ORIG_01").status_code==200
    retired=c.get("/r/ORIG_01",headers=PHONE)
    assert retired.status_code==410 and "새 영수증" in retired.text
    for route in ("recommend","hold","cancel/other"):
        assert good(c.post("/api/relay/"+route,json=ASK,headers=PHONE),403)["status"]=="RECEIPT_REQUIRED"
    assert c.get("/api/relay/self",headers=PHONE).status_code==403
    assert c.get("/api/pos/health").json()["active"]==0


@pytest.mark.parametrize("language,words",[("ko","새 영수증"),("en","new receipt"),("ja","新しいレシート"),("zh","新小票")])
def test_printed_link_from_cleared_demo_is_readable(service,language,words):
    c,_,_=service
    ticket=good(c.post("/api/pos/issue",json={"event_id":"sample-old"}))["token"]
    good(c.post("/api/ops/demo/reset-all",json={"scenario":"standard"}))
    page=c.get("/s/"+ticket,headers=dict(PHONE,**{"accept-language":language}))
    assert page.status_code==404 and page.headers["content-type"].startswith("text/html")
    assert '<html lang="'+language+'">' in page.text and words in page.text
    assert ticket not in page.text and "UNKNOWN_RECEIPT" not in page.text
    assert "no-store" in page.headers["cache-control"]
    api=c.get("/api/slip/"+ticket,headers=PHONE)
    assert api.status_code==404 and api.json()["status"]=="UNKNOWN_RECEIPT"


def test_invalid_and_truncated_scans_have_language_choices(service):
    c,_,_=service
    for url in ("/s/","/s/broken","/s/---------"):
        p=c.get(url,headers={**PHONE,"accept-language":"es-ES"})
        assert p.status_code==404 and "new receipt" in p.text
        assert p.text.count("hreflang=")==4
    assert "新小票" in c.get("/s/broken?lang=zh",headers=PHONE).text
