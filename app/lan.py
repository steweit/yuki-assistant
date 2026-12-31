"""Opt-in IPv4 LAN access with TLS, subnet restriction and per-session auth."""
import base64
import hashlib
import ipaddress
import os
from pathlib import Path
import platform
import re
import secrets
import shlex
import shutil
import ssl
import stat
import subprocess
import tempfile
from dataclasses import dataclass

PRIVATE = tuple(ipaddress.IPv4Network(x) for x in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))
CERT_HOME = Path.home()/".yuki_lan_0621"  # reuses already trusted LAN certificate

def is_private(addr):
    return any(addr in n for n in PRIVATE)

def parse_private(raw):
    try:
        addr=ipaddress.IPv4Address(raw)
    except (ValueError,TypeError):
        raise ValueError("Indirizzo IPv4 non valido.") from None
    if not is_private(addr):
        raise ValueError("Serve un IPv4 privato (10.x, 172.16-31.x, 192.168.x).")
    return addr

def run(args, timeout=8):
    return subprocess.run([str(x) for x in args],check=True,capture_output=True,text=True,timeout=timeout).stdout

def parse_ifconfig(text):
    """macOS ifconfig -a; only active, non-point-to-point interfaces."""
    result=[]
    name=None
    for line in text.splitlines():
        if line and not line[0].isspace():
            match=re.match(r"([^:\s]+): flags=[^<]+<([^>]+)>",line)
            name=None
            if match:
                flags=set(match.group(2).split(","))
                if {"UP","RUNNING"}.issubset(flags) and not flags.intersection({"LOOPBACK","POINTOPOINT"}):
                    name=match.group(1)
        elif name:
            match=re.search(r"^\s*inet\s+(\d+\.\d+\.\d+\.\d+)\s+netmask\s+(0x[0-9a-fA-F]+|\d+\.\d+\.\d+\.\d+)",line)
            if match:
                try:
                    addr=parse_private(match.group(1))
                    mask=match.group(2)
                    if mask.startswith("0x"):
                        mask=str(ipaddress.IPv4Address(int(mask,16)))
                    network=ipaddress.IPv4Network(f"{addr}/{mask}",strict=False)
                    # Reject broad masks spilling beyond private ranges.
                    if any(network.subnet_of(n) for n in PRIVATE) and network.prefixlen<=30:
                        result.append((name,addr,network))
                except ValueError:
                    pass
    return result

def find_interface(requested="auto"):
    if platform.system()!="Darwin":
        raise RuntimeError("Il rilevamento LAN automatico di questa versione è previsto per macOS.")
    entries=parse_ifconfig(run(["/sbin/ifconfig","-a"]))
    if requested!="auto":
        ip=parse_private(requested)
        matches=[e for e in entries if e[1]==ip]
    else:
        try:
            route=run(["/sbin/route","-n","get","default"])
            match=re.search(r"^\s*interface:\s*(\S+)",route,re.M)
            matches=[e for e in entries if match and e[0]==match.group(1)]
        except (OSError,subprocess.SubprocessError):
            matches=[]
        if len(matches)!=1:
            matches=entries if len(entries)==1 else []
    if len(matches)!=1:
        choices=", ".join(f"{e[0]}: {e[1]}" for e in entries) or "nessun IPv4 privato rilevato"
        raise RuntimeError(f"Indirizzo LAN non univoco. Usa --lan IP_DEL_MAC. Disponibili: {choices}")
    return matches[0]

def check_directory(path):
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
        raise RuntimeError(f"Cartella certificati non sicura: {path} (richiede proprietario corrente e permessi 700).")

def check_file(path, private=False):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or (private and info.st_mode&0o077):
        raise RuntimeError(f"File certificato o chiave non sicuro: {path}")

def certificate_bundle(ip, home=None):
    """Create one IP-specific, constrained root and TLS leaf; CA key is not retained."""
    # IP is normalized before interpolation into the openssl config.
    ip=ipaddress.IPv4Address(ip)
    home=Path(home if home is not None else CERT_HOME)
    home.mkdir(mode=0o700,parents=True,exist_ok=True)
    check_directory(home)
    folder=home/str(ip)
    openssl=shutil.which("openssl")
    if not openssl:
        raise RuntimeError("openssl non trovato. Modalità LAN non avviata.")
    if not folder.exists():
        # Keep the CA key only in a private temporary directory; published files
        # are the root certificate, leaf certificate and leaf private key.
        with tempfile.TemporaryDirectory(prefix=".creazione-",dir=home) as tmp:
            tmp=Path(tmp)
            config=tmp/"openssl.cnf"
            config.write_text(f"""[req]
distinguished_name=dn
prompt=no
[dn]
CN=Yuki LAN
[root]
basicConstraints=critical,CA:TRUE,pathlen:0
keyUsage=critical,keyCertSign,cRLSign
subjectKeyIdentifier=hash
nameConstraints=critical,permitted;IP:{ip}/255.255.255.255
[leaf]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=IP:{ip}
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
""",encoding="ascii")
            def cmd(*args):
                run([openssl,*args],timeout=45)
            ca_key=tmp/"ca-key.pem"; ca=tmp/"ca.pem"; csr=tmp/"server.csr"
            new=tmp/"bundle";new.mkdir(mode=0o700)
            server_key=new/"server-key.pem"; server_cert=new/"server.pem"
            cmd("req","-new","-x509","-newkey","rsa:2048","-nodes","-sha256","-days","370",
                "-keyout",ca_key,"-out",ca,"-subj",f"/CN=Yuki LAN {ip} {secrets.token_hex(4)}",
                "-config",config,"-extensions","root")
            os.chmod(ca_key,0o600)
            cmd("req","-new","-newkey","rsa:2048","-nodes","-sha256","-keyout",server_key,
                "-out",csr,"-subj",f"/CN={ip}","-config",config)
            os.chmod(server_key,0o600)
            cmd("x509","-req","-in",csr,"-CA",ca,"-CAkey",ca_key,
                "-set_serial","0x"+secrets.token_hex(16),"-days","365","-sha256",
                "-extfile",config,"-extensions","leaf","-out",server_cert)
            cmd("verify","-CAfile",ca,"-purpose","sslserver",server_cert)
            shutil.copyfile(ca,new/"root.pem")
            cmd("x509","-in",ca,"-outform","DER","-out",new/"Yuki-LAN.cer")
            ca_key.unlink()
            if folder.exists():
                raise RuntimeError("Certificati creati da un altro processo. Ripeti l'avvio.")
            new.rename(folder)
    check_directory(folder)
    key,cert,root,public=(folder/x for x in ("server-key.pem","server.pem","root.pem","Yuki-LAN.cer"))
    for path in (cert,root,public):check_file(path)
    check_file(key,private=True)
    # No opportunistic replacement of a previously trusted certificate.
    try:
        run([openssl,"verify","-CAfile",root,"-purpose","sslserver",cert])
        if ssl.PEM_cert_to_DER_cert(root.read_text(encoding="ascii"))!=public.read_bytes():
            raise ValueError("certificato pubblico non corrispondente")
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version=ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert,key)
    except (OSError,ValueError,subprocess.SubprocessError,ssl.SSLError) as exc:
        raise RuntimeError(f"Certificato LAN non valido/scaduto. Nessuna connessione avviata. "
                           f"Rinomina la cartella {folder} per generarne uno nuovo e ri-autorizzarlo sul PC.") from exc
    fingerprint=hashlib.sha256(public.read_bytes()).hexdigest().upper()
    return context,public,fingerprint

@dataclass
class LanConfig:
    host: str
    network: ipaddress.IPv4Network
    context: ssl.SSLContext
    public_certificate: Path
    fingerprint: str
    password: str
    client: ipaddress.IPv4Address|None=None
    @property
    def authorization(self):
        return b"Basic "+base64.b64encode(("yuki:"+self.password).encode("ascii"))
    def permits(self,remote):
        try: ip=ipaddress.IPv4Address(remote)
        except ValueError:return False
        return ip in self.network and (self.client is None or ip==self.client or str(ip)==self.host)
    def announce(self,url):
        print("\nCONTROL CENTER — LAN HTTPS",flush=True)
        print("Indirizzo da aprire sul PC:",url,flush=True)
        print("Rete ammessa:",self.network,flush=True)
        if self.client:print("PC autorizzato:",self.client,flush=True)
        print("Utente: yuki",flush=True)
        print("Password di questa sessione:",self.password,flush=True)
        print("Certificato pubblico da trasferire sul PC:",self.public_certificate,flush=True)
        print("SHA-256 del certificato pubblico:",self.fingerprint,flush=True)
        print("Per aprire la cartella nel Finder: open "+shlex.quote(str(self.public_certificate.parent)),flush=True)
        print("Prima di accedere, verifica il certificato e importalo come da Leggimi. Non ignorare l'avviso TLS.",flush=True)
        print("Non condividere screenshot con password. Nessuna configurazione di rete/router viene modificata.\n",flush=True)

def prepare_lan(requested, client_ip=None):
    _,ip,network=find_interface(requested)
    client=parse_private(client_ip) if client_ip else None
    if client and client not in network:
        raise ValueError(f"Il PC autorizzato deve appartenere alla rete {network}.")
    context,public,fingerprint=certificate_bundle(ip)
    return LanConfig(str(ip),network,context,public,fingerprint,secrets.token_urlsafe(24),client)

def add_lan_arguments(parser):
    parser.add_argument("--lan",nargs="?",const="auto",metavar="IP_MAC",
                        help="Accesso HTTPS dalla sottorete IPv4 locale. Senza IP tenta il rilevamento automatico.")
    parser.add_argument("--client",metavar="IP_PC",help="Limita la modalità LAN al PC indicato (oltre al Mac stesso).")
