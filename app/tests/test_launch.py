# rust-exception: existing FastAPI·SQLite 앱에서 동일 트랜잭션과 테스트 환경을 유지한다.
"""Keep the offline desktop, private LAN desk and the next launch distinct."""
from contextlib import closing
from io import BytesIO
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn

from app import launch
from app.main import create_app,ticket_base
from app.tests.test_api_e2e import good,service


def test_presenter_can_identify_phone_mode_without_exposing_private_address(service):
    c,_,_=service
    local=c.get("/health").json()
    assert local["ready"] and local["desk_base"]=="http://192.168.42.30:8000"
    guest=c.get("/health",headers={"host":"192.168.42.30:8000"}).json()
    assert guest=={"service":"night-relay","version":2,"ready":True}
    assert len(local["desk_id"])==32 and str(service[1].state.database.path) not in str(local)


def test_desk_reuse_needs_same_advertised_address(monkeypatch):
    class Probe:
        ip="127.0.0.1"
        def open(self,url,timeout):
            assert url=="http://127.0.0.1:8001/health" and timeout>0
            return closing(BytesIO(json.dumps(dict(service="night-relay",ready=True,desk_id=launch.desk_id(),
                            desk_base=f"http://{self.ip}:8001")).encode()))
    probe=Probe()
    monkeypatch.setattr(launch.urllib.request,"build_opener",lambda *_:probe)
    assert launch.running(8001)
    assert not launch.running(8001,"192.168.1.7")
    probe.ip="192.168.1.7"
    assert not launch.running(8001)
    assert launch.running(8001,"192.168.1.7")
    assert not launch.running(8001,"192.168.1.8")


def test_launcher_does_not_reuse_another_install_or_an_older_version(monkeypatch,tmp_path):
    status={"service":"night-relay","ready":True,"desk_base":"http://127.0.0.1:8000"}
    class Probe:
        def open(self,*_,**kw):
            return closing(BytesIO(json.dumps(status).encode()))
    monkeypatch.setattr(launch.urllib.request,"build_opener",lambda *_:Probe())
    assert not launch.running(8000)
    status["desk_id"]=launch.desk_id(tmp_path/"another"/"demo.db")
    assert not launch.running(8000)
    status["desk_id"]=launch.desk_id()
    assert launch.running(8000)
    monkeypatch.setenv("NIGHT_RELAY_DB",str(tmp_path/"custom.db"))
    assert not launch.running(8000)


def test_guest_refresh_picks_up_a_same_size_edit_without_reissuing_the_receipt(service,tmp_path,monkeypatch):
    import os
    import shutil
    from app import receipt_routes
    c,_,_=service
    test_root=tmp_path/"현장 시안"
    shutil.copytree(receipt_routes.APP/"static",test_root/"static")
    monkeypatch.setattr(receipt_routes,"APP",test_root)
    path=test_root/"static/slip.css"
    original=path.read_text(encoding="utf-8")
    path.write_text(original+"\n/* edition-a */",encoding="utf-8")
    meta=path.stat()
    r=c.post("/api/pos/issue",json={"event_id":"style-preview"}).json()
    url="/s/"+r["token"]
    assert "edition-a" in c.get(url).text
    path.write_text(original+"\n/* edition-b */",encoding="utf-8")
    os.utime(path,ns=(meta.st_atime_ns,meta.st_mtime_ns+2_000_000_000))
    updated=c.get(url).text
    assert "edition-b" in updated and "edition-a" not in updated
    assert c.post("/api/pos/resume",json={}).json()["receipt"]["token"]==r["token"]
    for asset in ("show.js","counter.css","words.js","art/cafe.webp"):
        data=c.get("/static/"+asset)
        assert data.status_code==200 and "no-cache" in data.headers["cache-control"]
        assert c.get("/static/"+asset,headers={"If-None-Match":data.headers["etag"]}).status_code==304


def test_address_lookup_offline_recovers_existing_route(monkeypatch):
    class LocalRoute:
        def __enter__(self):
            return self
        def __exit__(self,*_):
            pass
        def connect(self,route):
            pass
        def getsockname(self):
            return ("192.168.1.7",0)
    def offline(*args):
        raise socket.gaierror("offline")
    monkeypatch.setattr(launch.socket,"socket",lambda *_:LocalRoute())
    monkeypatch.setattr(launch.socket,"getaddrinfo",offline)
    assert launch.lan_address()=="192.168.1.7"


def test_offline_without_interface_is_laptop_only(monkeypatch):
    def offline(*_):
        raise OSError("unavailable")
    monkeypatch.setattr(launch.socket,"socket",offline)
    monkeypatch.setattr(launch.socket,"getaddrinfo",offline)
    assert launch.lan_address() is None
    for ip in ("127.0.0.1","0.0.0.0","169.254.1.1","172.32.0.1","192.0.2.1","::1"):
        assert not launch.private(ip)
    for ip in ("10.0.0.15","172.16.1.3","172.31.255.254","192.168.1.7"):
        assert launch.private(ip)


def test_desk_rejects_unrelated_or_incomplete_service(monkeypatch):
    class Probe:
        data=b"{}"
        def open(self,*_,**kw):
            if self.data is None:
                raise OSError("probe interrupted")
            return closing(BytesIO(self.data))
    probe=Probe()
    monkeypatch.setattr(launch.urllib.request,"build_opener",lambda *_:probe)
    for probe.data in (b"", b"[]", b"{}", b"not-json",b'{"service":"night-relay","ready":true}',None):
        assert not launch.running(8001)


def test_address_menu_uses_listed_choice_only():
    typed=iter(["", "10.1.8.7", "9999999", "3", "-1", "2"])
    notes=[]
    picked=launch.pick_lan(["10.1.2.9","192.168.137.1"],lambda _:next(typed),notes.append)
    assert picked=="192.168.137.1"
    assert sum(x.startswith("목록의 번호") for x in notes)==5
    assert not launch.private("not an ip")


def test_address_menu_can_return_to_laptop():
    assert launch.pick_lan([],lambda _:"2",lambda _:None) is None
    assert launch.pick_lan(["10.1.2.9"],lambda _:"0",lambda _:None) is None


def test_address_options_are_private_and_unique(monkeypatch):
    def blocked(*_):
        raise OSError("without a default route")
    candidates=["127.0.0.1","10.8.1.9","192.168.137.1","10.8.1.9","169.254.2.4","203.0.113.7"]
    records=[(socket.AF_INET,0,0,"",(ip,0)) for ip in candidates]
    monkeypatch.setattr(launch.socket,"socket",blocked)
    monkeypatch.setattr(launch.socket,"getaddrinfo",lambda *_:records)
    assert launch.lan_addresses()==["10.8.1.9","192.168.137.1"]
    assert launch.lan_address()=="10.8.1.9"


NAME="desk.example.ts.net"


@pytest.fixture
def tunnel(tmp_path,clock):
    """The real server with two loopback listeners, as the internet launcher opens them."""
    with socket.socket() as desk,socket.socket() as gate:
        desk.bind(("127.0.0.1",0))
        gate.bind(("127.0.0.1",0))
        port=gate.getsockname()[1]
        app=create_app(tmp_path/"gate.db",clock,base="https://"+NAME,gate=port)
        server=uvicorn.Server(uvicorn.Config(app,proxy_headers=False,ws="none",log_level="error",
                                             access_log=False,timeout_graceful_shutdown=2))
        thread=threading.Thread(target=server.run,kwargs={"sockets":[desk,gate]},daemon=True)
        thread.start()
        try:
            until=time.monotonic()+8
            while not server.started and thread.is_alive() and time.monotonic()<until:
                time.sleep(.01)
            assert server.started
            with (httpx.Client(base_url=f"http://127.0.0.1:{desk.getsockname()[1]}",trust_env=False) as c,
                  httpx.Client(base_url=f"http://127.0.0.1:{port}",headers={"host":NAME},trust_env=False) as phone):
                yield c,phone,port
        finally:
            app.state.end_streams()
            server.should_exit=True
            thread.join(timeout=6)
            assert not thread.is_alive()


def test_internet_visitor_never_becomes_the_presenter(tunnel):
    c,phone,port=tunnel
    closed=("/show","/ops","/ops/ledger","/merchant/DEST_01","/r/ORIG_01","/api/pos/health","/api/pos/paper",
            "/api/pos/teams.csv","/api/ops/state","/api/ops/events.csv","/api/relay/self","/docs","/s","/nothing")
    for path in closed:
        assert phone.get(path).status_code==403,path
    for path in ("/api/pos/issue","/api/pos/reopen","/api/pos/unpair","/api/ops/demo/reset-all"):
        assert phone.post(path,json={}).status_code==403,path
    # The tunnel connects from 127.0.0.1, so a forged Host must not be enough to look local.
    for host in ("127.0.0.1","localhost",f"127.0.0.1:{port}","testclient","evil.example",NAME+":8443"):
        for path in (*closed,"/","/counter"):
            r=phone.get(path,headers={"host":host,"x-forwarded-for":"127.0.0.1"})
            assert r.status_code==421,(host,path)
    for path in ("/show","/api/pos/health","/ops"):
        assert c.get(path).status_code==200
    assert good(phone.get("/health"))=={"service":"night-relay","version":2,"ready":True}
    assert good(c.get("/health"))["desk_base"]=="https://"+NAME


def test_internet_guest_and_counter_can_act(tunnel):
    c,phone,_=tunnel
    ours={"origin":"https://"+NAME}
    slip=good(c.post("/api/pos/issue",json={"event_id":"gate"}))
    assert slip["link"]=="https://"+NAME+"/s/"+slip["token"]
    page=phone.get("/s/"+slip["token"]+"?stage=1")
    assert page.status_code==200 and "secure" in page.headers["set-cookie"].lower()
    path="/api/slip/"+slip["token"]+"/browse"
    assert phone.post(path,headers={"origin":"https://evil.example"}).status_code==403
    assert phone.post(path,headers={"origin":"http://"+NAME}).status_code==403
    good(phone.post(path,headers=ours))
    pair=good(c.post("/api/pos/pair",json={"scope":"DEST_03"}))
    assert pair["link"].startswith("https://"+NAME+"/counter#")
    assert phone.get("/api/counter/state").status_code==403
    joined=phone.post("/api/counter/join",json={"key":pair["key"]},headers=ours)
    assert good(joined)["status"]=="PAIRED" and "secure" in joined.headers["set-cookie"].lower()
    session=joined.headers["set-cookie"].split("nr_counter=")[1].split(";")[0]
    assert phone.get("/api/counter/state",headers={"cookie":"nr_counter="+session}).status_code==200
    with phone.stream("GET","/api/events/stream") as feed:
        assert feed.headers["content-type"].startswith("text/event-stream")
        assert next(feed.iter_lines()).startswith("id:")


def test_internet_address_must_be_this_computers_tunnel(tmp_path):
    assert ticket_base("https://"+NAME,8123)=="https://"+NAME
    for value in ("http://"+NAME,"https://"+NAME+":8443","https://example.org","http://192.168.1.7:8001",
                  "http://127.0.0.1:8000","https://ts.net.example.org"):
        with pytest.raises(ValueError):
            create_app(tmp_path/"no.db",base=value,gate=8123)
    with pytest.raises(ValueError):
        ticket_base("https://"+NAME)


def test_tunnel_name_is_absent_without_a_signed_in_client(monkeypatch):
    def reply(status):
        return lambda *_,**kw: launch.subprocess.CompletedProcess([],0,json.dumps(status).encode())
    ok={"BackendState":"Running","Self":{"DNSName":"Desk.example.ts.net.","CapMap":{"funnel":None}}}
    monkeypatch.setattr(launch.subprocess,"run",reply(ok))
    assert launch.tunnel_name()==NAME
    for broken in ({},[],dict(ok,BackendState="Stopped"),dict(ok,Self={"DNSName":"desk.example.ts.net."}),
                   dict(ok,Self={"DNSName":"","CapMap":{"funnel":None}})):
        monkeypatch.setattr(launch.subprocess,"run",reply(broken))
        assert launch.tunnel_name() is None
    def missing(*_,**kw):
        raise FileNotFoundError
    monkeypatch.setattr(launch.subprocess,"run",missing)
    assert launch.tunnel_name() is None
