import base64
import ipaddress
import json
from pathlib import Path
import ssl
import tempfile
import unittest
import urllib.request
from urllib.error import HTTPError, URLError
from unittest.mock import patch
import app.lan as lan
import interfaces.control as control

class NetworkTests(unittest.TestCase):
    def test_interface_parser(self):
        conf="""en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
    inet 192.168.3.40 netmask 0xffffff00 broadcast 192.168.3.255
    inet6 fe80::1 prefixlen 64
utun0: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1380
    inet 10.1.1.2 netmask 0xffffff00
en1: flags=8863<UP,BROADCAST,RUNNING> mtu 1500
    inet 8.8.8.8 netmask 0xffffff00
lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
    inet 127.0.0.1 netmask 0xff000000
en2: flags=8863<UP,BROADCAST,RUNNING> mtu 1500
    inet 172.20.2.3 netmask 0xffff0000
"""
        result=lan.parse_ifconfig(conf)
        self.assertEqual([(n,str(ip),str(net)) for n,ip,net in result],
                         [("en0","192.168.3.40","192.168.3.0/24"),("en2","172.20.2.3","172.20.0.0/16")])
        with patch.object(lan.platform,"system",return_value="Darwin"),patch.object(lan,"run",side_effect=[conf,"interface: en2"]):
            self.assertEqual(lan.find_interface()[0],"en2")
        with patch.object(lan.platform,"system",return_value="Darwin"),patch.object(lan,"run",return_value=conf):
            self.assertEqual(lan.find_interface("192.168.3.40")[0],"en0")
        for addr in ("8.8.8.8","0.0.0.0","127.0.0.1","169.254.1.1","100.64.1.1"):
            with self.assertRaises(ValueError):lan.parse_private(addr)
    def test_subnet_and_client(self):
        cfg=lan.LanConfig("192.168.1.20",ipaddress.IPv4Network("192.168.1.0/24"),None,None,"","pw")
        self.assertTrue(cfg.permits("192.168.1.21"));self.assertFalse(cfg.permits("192.168.2.21"))
        self.assertFalse(cfg.permits("8.8.8.8"))
        cfg.client=ipaddress.IPv4Address("192.168.1.21")
        self.assertTrue(cfg.permits("192.168.1.21"));self.assertTrue(cfg.permits("192.168.1.20"));self.assertFalse(cfg.permits("192.168.1.22"))
    def test_certificate_reuse_and_key_permissions(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            _,public,fp=lan.certificate_bundle("192.168.1.20",root)
            _,public2,fp2=lan.certificate_bundle("192.168.1.20",root)
            self.assertEqual((public,fp),(public2,fp2))
            self.assertEqual({p.name for p in public.parent.iterdir()},{"root.pem","Yuki-LAN.cer","server-key.pem","server.pem"})
            self.assertEqual((public.parent/"server-key.pem").stat().st_mode&0o777,0o600)
            self.assertEqual(public.parent.stat().st_mode&0o777,0o700)
            self.assertEqual(lan.hashlib.sha256(public.read_bytes()).hexdigest().upper(),fp)
            (public.parent/"server-key.pem").chmod(0o644)
            with self.assertRaises(RuntimeError):lan.certificate_bundle("192.168.1.20",root)
    def test_https_auth_origin_host_and_no_secret(self):
        with tempfile.TemporaryDirectory() as d:
            # TLS server uses only loopback for automated tests; CLI rejects loopback LAN.
            context,cert,fp=lan.certificate_bundle("127.0.0.1",Path(d))
            cfg=lan.LanConfig("127.0.0.1",ipaddress.IPv4Network("127.0.0.0/8"),context,cert,fp,"strong-test-password")
            state=control.ControlState()
            monitor=control.Monitor(state,0,cfg)
            with patch.object(monitor.sampler,"start"),patch.object(monitor.sampler,"close"):
                monitor.start()
                trusted=ssl.create_default_context(cafile=str(cert.parent/"root.pem"))
                opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=trusted))
                def get(path,auth=None,host=None):
                    h={}
                    if auth:h["Authorization"]=auth
                    if host:h["Host"]=host
                    return opener.open(urllib.request.Request(monitor.url+path,headers=h),timeout=4)
                def post(auth,origin,csrf,action="voice"):
                    return opener.open(urllib.request.Request(monitor.url+"/api/control",method="POST",
                        data=json.dumps({"action":action,"value":"alice"}).encode(),
                        headers={"Authorization":auth,"Origin":origin,"X-Yuki-CSRF":csrf,"Content-Type":"application/json"}),timeout=4)
                good=cfg.authorization.decode()
                try:
                    for path in ("/","/ui.css","/ui.js","/guide.js","/api/state"):
                        with self.assertRaises(HTTPError) as e:get(path)
                        self.assertEqual(e.exception.code,401)
                        with get(path,good) as r:self.assertEqual(r.status,200)
                    with self.assertRaises(HTTPError) as e:get("/api/state","Basic "+base64.b64encode(b"yuki:wrong").decode())
                    self.assertEqual(e.exception.code,401)
                    with self.assertRaises(HTTPError) as e:get("/api/state",good,"evil.example")
                    self.assertEqual(e.exception.code,403)
                    with get("/api/state",good) as r:
                        raw=r.read(); obj=json.loads(raw)
                        self.assertEqual(obj["access"]["mode"],"lan")
                        self.assertNotIn(cfg.password.encode(),raw)
                        self.assertNotIn(str(cert).encode(),raw)
                    with self.assertRaises(HTTPError) as e:post("Basic wrong",monitor.url,state.token)
                    self.assertEqual(e.exception.code,401)
                    with self.assertRaises(HTTPError) as e:post(good,monitor.url.replace("https:","http:"),state.token)
                    self.assertEqual(e.exception.code,403)
                    with self.assertRaises(HTTPError) as e:post(good,monitor.url,"wrong")
                    self.assertEqual(e.exception.code,403)
                    with post(good,monitor.url,state.token) as r:self.assertEqual(r.status,200)
                    self.assertEqual(state.preferred_voice(),"alice")
                    with self.assertRaises(HTTPError) as e:post(good,monitor.url,state.token,"exec")
                    self.assertEqual(e.exception.code,400)
                    # TLS trust validation fails without the generated root.
                    with self.assertRaises(URLError):urllib.request.urlopen(monitor.url,context=ssl.create_default_context(),timeout=3)
                finally:monitor.close()

if __name__=="__main__":unittest.main(verbosity=2)
