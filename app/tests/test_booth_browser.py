# rust-exception: existing pytest and FastAPI fixture drive the packaged Windows rehearsal.
"""Only the disposable test server hosts the browser checklist. Never use the user's profile."""
import asyncio
import os
from pathlib import Path
import secrets
import subprocess
import threading

import pytest
from fastapi import Request
from fastapi.responses import HTMLResponse, Response

from app.tests.test_api_e2e import service


def installed_browsers():
    for name,suffix in (("chrome","Google/Chrome/Application/chrome.exe"),
                        ("edge","Microsoft/Edge/Application/msedge.exe")):
        for root in ("ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA"):
            location=os.environ.get(root)
            if location:
                candidate=Path(location)/suffix
                if candidate.is_file():
                    yield name,candidate
                    break


def test_rehearse_edited_design_in_browser(service,tmp_path):
    c,app,_=service
    choice=next(installed_browsers(),None)
    if choice is None:
        pytest.skip("Chrome 또는 Edge가 없어 이 기기의 화면 시험을 건너뜁니다.")
    name,browser=choice
    result={}
    done=threading.Event()
    script=Path(__file__).with_name("booth-check.js").read_text(encoding="utf-8")
    root="/_temporary/"+secrets.token_hex(12)

    # These routes exist only in this isolated fixture.
    @app.get(root+"/check")
    async def check():
        return HTMLResponse('<!doctype html><meta charset="utf-8"><title>Local smoke test</title>'
            '<script defer src="check.js"></script><img width="1" height="1" alt="" src="wait">'
            '<iframe width="1420" height="940" id="screen" src="/show"></iframe>')

    @app.get(root+"/check.js")
    async def script_body():
        return Response(script,media_type="application/javascript")

    @app.get(root+"/wait")
    async def wait_for_test():
        # Keep the load event open until the real frames have finished.
        for _ in range(720):
            if done.is_set():
                break
            await asyncio.sleep(0.05)
        return Response('<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>',media_type="image/svg+xml")

    @app.post(root+"/done")
    async def report(request:Request):
        body=await request.json()
        if not done.is_set():
            result.update(body)
            done.set()
        return {"ok":True}

    profile=tmp_path/"isolated-profile"
    profile.mkdir()
    args=[str(browser),"--headless","--no-first-run","--no-default-browser-check",
          "--disable-features=msImplicitSignin","--disable-background-networking","--disable-sync",
          "--disable-extensions","--window-size=1500,1040","--lang=ko-KR","--user-data-dir="+str(profile),
          "--dump-dom",str(c.base_url).rstrip("/")+root+"/check"]
    try:
        process=subprocess.run(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            timeout=53,check=False,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    except subprocess.TimeoutExpired:
        pytest.fail(f"{name} 화면 시험 시간 초과. 시험 앱의 첫 화면과 버튼을 확인하세요.")
    assert process.returncode==0 and done.is_set(),f"{name}이 시험 화면을 열지 못했습니다."
    assert result.get("pass") is True, f"{name} 시연 경로 오류. 단계 {result.get('step')}"
    assert result["entry"]==6 and result["map"] and result["new"] and result["taps"]==2
    # Check independent database consequences, not just the browser's report.
    report=c.get("/api/pos/report").json()
    assert (report["teams"],report["attempts"],report["accepted"],report["arrivals"],report["paid"],
            report["departed"],report["net_krw"])==(1,1,1,1,1,1,18000)
    assert c.get("/api/pos/health").json()["active"]==0
