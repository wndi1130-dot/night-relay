# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
"""Start the desk locally, with an optional, separate listener for phones on a private LAN or a tunnel."""
import argparse
import asyncio
import ctypes
import ipaddress
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import threading
import urllib.request
import webbrowser

import uvicorn

from .catalog import APP, desk_id

PRIVATE = tuple(map(ipaddress.ip_network,["10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"]))


def private(value):
    try:
        ip=ipaddress.ip_address(value)
    except ValueError:
        return False
    return any(ip in net for net in PRIVATE)


def lan_addresses():
    options=[]
    # Local route lookup, without sending a payload.
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1",80))
            options.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        options.extend(a[4][0] for a in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET))
    except OSError:
        # The route can still be valid while DNS is unavailable on a phone hotspot.
        pass
    return list(dict.fromkeys(address for address in options if private(address)))


def lan_address():
    return next(iter(lan_addresses()),None)


def pick_lan(options,read=input,write=print):
    """The regular launcher never prompts. This is the explicit connection repair path."""
    if not options:
        return None
    write("나이트 릴레이  /  휴대폰용 사설망을 골라요.")
    write("다른 시연 창을 닫고, 두 휴대폰과 같은 개인 Wi-Fi나 핫스팟을 사용하세요.")
    for i,address in enumerate(options,start=1):
        write(f"   {i}    {address}"+("   · 자동 선택" if i==1 else ""))
    write("   0    노트북에서만 실행")
    while True:
        choice=read("주소 앞의 번호를 입력한 뒤 Enter를 누르세요.  ").strip()
        if choice=="0":
            return None
        if choice.isascii() and choice.isdecimal() and len(choice)<=3 and 1<=int(choice)<=len(options):
            return options[int(choice)-1]
        write("목록의 번호로 골라 주세요.")


TAILSCALE=Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"Tailscale"/"tailscale.exe"


def tunnel_name():
    """This computer's own public name, or None when the tunnel is not installed, signed in or allowed."""
    try:
        found=subprocess.run([TAILSCALE,"status","--json"],capture_output=True,timeout=6,stdin=subprocess.DEVNULL)
        status=json.loads(found.stdout)
        me=status["Self"]
        name=me["DNSName"].rstrip(".").lower()
        if status["BackendState"]=="Running" and name.endswith(".ts.net") and "funnel" in (me.get("CapMap") or {}):
            return name
    except (OSError,ValueError,KeyError,TypeError,AttributeError,subprocess.SubprocessError):
        pass
    return None


class Tunnel:
    """A foreground funnel on 443. Its setting lives only as long as this process; other ports stay as they are."""
    def __init__(self,port):
        self.child=subprocess.Popen([TAILSCALE,"funnel","--yes","--https=443",f"http://127.0.0.1:{port}"],
                                    stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                    text=True,encoding="utf-8",errors="replace")
        self.job=self.tie() if os.name=="nt" else None
        self.ready=threading.Event()
        self.said=[]
        threading.Thread(target=self.listen,daemon=True).start()

    def tie(self):
        # If the desk is killed, Windows must not leave the public entrance behind.
        kernel=ctypes.WinDLL("kernel32")
        kernel.CreateJobObjectW.restype=ctypes.c_void_p
        job=ctypes.c_void_p(kernel.CreateJobObjectW(None,None))
        limits=ctypes.create_string_buffer(144)           # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, x64
        struct.pack_into("<I",limits,16,0x2000)            # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        kernel.SetInformationJobObject(job,9,limits,144)
        kernel.AssignProcessToJobObject(job,ctypes.c_void_p(int(self.child._handle)))
        return job

    def listen(self):
        for line in self.child.stdout:
            self.said.append(line.strip())
            if "https://" in line and self.child.poll() is None:
                self.ready.set()

    def opened(self,wait=15):
        for _ in range(wait*5):
            if self.ready.wait(.2):
                return True
            if self.child.poll() is not None:
                return False
        return False

    def close(self):
        if self.child.poll() is None:
            self.child.terminate()
            try:
                self.child.wait(5)
            except subprocess.TimeoutExpired:
                self.child.kill()


def listen_on(host,port):
    listener=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    try:
        if os.name=="nt":
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        listener.bind((host,port))
    except OSError:
        listener.close()
        raise
    return listener


def running(port, phone_ip=None, base=None):
    try:
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/health",timeout=.7) as res:
            status=json.loads(res.read(1000))
            return (status.get("service")=="night-relay" and status.get("ready") is True and
                    status.get("desk_id")==desk_id() and
                    status.get("desk_base")==(base or f"http://{phone_ip or '127.0.0.1'}:{port}"))
    except (OSError, ValueError, AttributeError):
        return False


class DeskServer(uvicorn.Server):
    async def shutdown(self, sockets=None):
        self.config.app.state.end_streams()
        await super().shutdown(sockets=sockets)


def start():
    parser=argparse.ArgumentParser()
    parser.add_argument("--phone",action="store_true")
    parser.add_argument("--choose",action="store_true",help="Choose a private interface for the phone QR")
    parser.add_argument("--internet",action="store_true",help="Open guest and counter pages through Tailscale Funnel")
    parser.add_argument("--no-browser",action="store_true")
    parser.add_argument("--port",type=int)
    parser.add_argument("--address",help="RFC1918 interface for phone mode only")
    args=parser.parse_args()
    if args.address and (not args.phone or not private(args.address)):
        parser.error("Choose an available private IPv4 interface.")
    if args.choose and (not args.phone or args.address):
        parser.error("Use --choose together with --phone and without --address.")
    if args.internet and (not args.phone or args.choose or args.address):
        parser.error("Use --internet together with --phone only.")
    if args.port is not None and not 1024<=args.port<=65520:
        parser.error("Invalid port.")
    name=tunnel_name() if args.internet else None
    if args.internet and not name:
        print("인터넷 연결을 열 수 없어 같은 와이파이 방식으로 엽니다. Tailscale 로그인을 확인하세요.",flush=True)
    base=f"https://{name}" if name else None
    tunnel=None
    try:
        ip=(pick_lan(lan_addresses()) if args.choose else args.address or lan_address()) if args.phone and not name else None
    except (EOFError,KeyboardInterrupt):
        return
    if args.phone and not ip and not name:
        print("사설망을 사용하지 않고 노트북 체험 화면만 엽니다.",flush=True)
    start_port=args.port or (8001 if ip or name else 8000)
    socks=[]
    try:
        for port in range(start_port,start_port+10):
            desk=f"http://127.0.0.1:{port}/show"
            if running(port,ip,base):
                print("이미 열려 있는 시연대",desk,flush=True)
                if not args.no_browser:
                    webbrowser.open(desk)
                return
            try:
                for host in (["127.0.0.1",ip] if ip else ["127.0.0.1"]):
                    socks.append(listen_on(host,port))
                break
            except OSError:
                for listener in socks:
                    listener.close()
                socks.clear()
        if not socks:
            raise OSError("No free local port")
        if name:
            # The tunnel gets a listener of its own, so its visitors can never pass for this computer.
            gate=listen_on("127.0.0.1",0)
            socks.append(gate)
            print("인터넷 연결을 여는 중이에요. 최대 15초 걸려요.",flush=True)
            tunnel=Tunnel(gate.getsockname()[1])
            if not tunnel.opened():
                tunnel.close()
                socks.remove(gate)
                gate.close()
                base=None
                print("인터넷 연결을 열지 못해 같은 와이파이 방식으로 바꿨어요.",*tunnel.said[-2:],flush=True)
                ip=lan_address()
                if ip:
                    socks.append(listen_on(ip,port))
        os.environ["NIGHT_RELAY_GATE"]=str(gate.getsockname()[1]) if base else ""
        os.environ["PUBLIC_BASE_URL"]=base or f"http://{ip or '127.0.0.1'}:{port}"
        from .main import app
        print("나이트 릴레이   |   시연 전용 · 실제 결제 없음",flush=True)
        print("점주와 시연대  ",desk,flush=True)
        if base:
            print("휴대폰은 LTE·와이파이 어디서나 영수증 QR 또는 점주 연결 QR을 찍으세요.",flush=True)
            print("손님·점주 화면만 인터넷에 열려요. 이 창을 닫으면 주소도 닫혀요.",base,flush=True)
        if ip:
            print("휴대폰은 같은 사설망에서 영수증 QR 또는 점주 연결 QR을 찍으세요.",flush=True)
            print("QR에 사용한 노트북 주소",ip,flush=True)
            print("10초 이내 연결되지 않으면 노트북 손님·점주 체험을 쓰세요.",flush=True)
            print("다른 연결을 쓰려면 먼저 Ctrl+C로 종료하고 ‘휴대폰연결_주소선택’을 여세요.",flush=True)
        print("종료는 이 창에서 Ctrl+C를 누르세요.",flush=True)
        server=DeskServer(uvicorn.Config(app,host="127.0.0.1",port=port,access_log=False,log_level="warning",
                              proxy_headers=False,timeout_graceful_shutdown=3,ws="none"))
        if not args.no_browser:
            def open_tab():
                for _ in range(30):
                    if running(port,ip,base):
                        webbrowser.open(desk)
                        return
                    if server.should_exit:
                        return
                    import time
                    time.sleep(.2)
            threading.Thread(target=open_tab,daemon=True).start()
        # The default Windows overlapped socket transport can raise WSAECONNRESET from
        # shutdown() on a vanished phone and retain that connection during server shutdown.
        # Use a local selector only for this bounded, single-workstation demo server.
        if os.name=="nt":
            asyncio.run(server.serve(sockets=socks),loop_factory=asyncio.SelectorEventLoop)
        else:
            server.run(sockets=socks)
    except KeyboardInterrupt:
        pass
    finally:
        if tunnel:
            tunnel.close()
        for listener in socks:
            listener.close()


if __name__=="__main__":
    start()
