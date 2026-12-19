"""Télécommande : une page web pour ton téléphone (même Wi-Fi que le PC).
Un code secret dans l'adresse empêche les autres appareils du réseau de
déclencher tes sons.
"""
from __future__ import annotations

import json
import os
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .soundboard import charger_pads

PORT = 7861


class _Serveur(ThreadingHTTPServer):
    # Sous Windows, SO_REUSEADDR laisse deux programmes partager le même port :
    # une ancienne session plantée et la nouvelle recevraient les clics au hasard.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True

PAGE = """<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
<title>Sosie</title><style>
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;font-family:system-ui,sans-serif;background:#0d0f14;color:#eef;padding:12px}
h1{font-size:20px;margin:4px 0 10px}
input{width:100%;padding:12px;border-radius:12px;border:0;background:#1b1f2a;color:#eef;font-size:16px;margin-bottom:10px}
.grille{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}
button{border:0;border-radius:14px;padding:18px 10px;font-size:15px;font-weight:600;color:#fff;
background:linear-gradient(135deg,#5b3df5,#2d8cf0);min-height:72px}
button:active{transform:scale(.96);filter:brightness(1.2)}
.voix{display:block;font-size:11px;font-weight:400;opacity:.75;margin-top:4px}
#stop{position:sticky;bottom:10px;width:100%;margin-top:14px;background:#e5484d}
#etat{text-align:center;font-size:13px;opacity:.7;height:18px;margin-top:8px}
</style></head><body>
<h1>🎙️ Sosie</h1>
<input id="q" placeholder="Rechercher un son…" oninput="filtrer()">
<div class="grille" id="g"></div>
<div id="etat"></div>
<button id="stop" onclick="api('couper')">⏹ Tout couper</button>
<script>
const T=new URLSearchParams(location.search).get('t');let pads=[];
const echapper=s=>String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
async function api(a,id){const r=await fetch(`/api/${a}?t=${T}`+(id?`&id=${id}`:''),{method:'POST'});
document.getElementById('etat').textContent=(await r.json()).message||'';}
function filtrer(){const q=document.getElementById('q').value.toLowerCase();
document.getElementById('g').innerHTML=pads.filter(p=>p.nom.toLowerCase().includes(q)).map(p=>
`<button onclick="api('jouer','${echapper(p.id)}')">${echapper(p.nom)}<span class="voix">${echapper(p.voix)}</span></button>`).join('');}
async function charger(){pads=await (await fetch(`/api/pads?t=${T}`)).json();filtrer();}
charger();setInterval(charger,5000);
</script></body></html>"""


def ip_locale() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.1.1", 80))   # aucun paquet n'est envoyé
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class Telecommande:
    def __init__(self, soundboard):
        self.sb = soundboard
        self.jeton = secrets.token_urlsafe(16)
        self.serveur = None
        self.echecs: dict[str, list[float]] = {}     # adresse -> heures des codes faux
        self.verrou = threading.Lock()

    def regenerer_jeton(self) -> str:
        """Nouveau code : l'ancien lien (ou un téléphone perdu) ne marche plus."""
        self.jeton = secrets.token_urlsafe(16)
        return self.adresse

    @property
    def adresse(self) -> str:
        port = self.serveur.server_address[1] if self.serveur else PORT
        return f"http://{ip_locale()}:{port}/?t={self.jeton}"

    def demarrer(self) -> str:
        if self.serveur:
            return self.adresse
        sb, tel = self.sb, self

        class Gestion(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _repondre(self, code, corps, type_="application/json"):
                donnees = corps.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", f"{type_}; charset=utf-8")
                self.send_header("Content-Length", str(len(donnees)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(donnees)

            def _autorise(self, q) -> bool:
                ip, maintenant = self.client_address[0], time.time()
                with tel.verrou:
                    recents = [t for t in tel.echecs.get(ip, []) if maintenant - t < 60]
                    if len(recents) >= 10:          # 10 codes faux en 1 min : bloqué 1 min
                        tel.echecs[ip] = recents
                        return False
                    ok = secrets.compare_digest(q.get("t", [""])[0].encode(), tel.jeton.encode())
                    if not ok:
                        recents.append(maintenant)
                    tel.echecs[ip] = recents
                    return ok

            def do_GET(self):
                u = urlparse(self.path)
                q = parse_qs(u.query)
                if not self._autorise(q):
                    return self._repondre(403, '{"message":"Code invalide"}')
                if u.path == "/":
                    return self._repondre(200, PAGE, "text/html")
                if u.path == "/api/pads":
                    pads = [{"id": p["id"], "nom": p["nom"], "voix": p.get("voix", "")} for p in charger_pads()]
                    return self._repondre(200, json.dumps(pads, ensure_ascii=False))
                self._repondre(404, '{"message":"?"}')

            def do_POST(self):
                u = urlparse(self.path)
                q = parse_qs(u.query)
                if not self._autorise(q):
                    return self._repondre(403, '{"message":"Code invalide"}')
                if u.path == "/api/jouer":
                    msg = sb.jouer(q.get("id", [""])[0])
                elif u.path == "/api/couper":
                    msg = sb.tout_couper()
                else:
                    return self._repondre(404, '{"message":"?"}')
                self._repondre(200, json.dumps({"message": msg}, ensure_ascii=False))

        # Port 7861, ou le suivant libre (une ancienne session plantée peut l'occuper)
        for port in range(PORT, PORT + 10):
            try:
                self.serveur = _Serveur(("0.0.0.0", port), Gestion)
                break
            except OSError:
                continue
        else:
            raise RuntimeError("Aucun port libre pour la télécommande (7861 à 7870).")
        threading.Thread(target=self.serveur.serve_forever, daemon=True).start()
        return self.adresse

    def qr(self):
        import qrcode
        return qrcode.make(self.adresse).get_image()
